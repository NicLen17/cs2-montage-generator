"""De un tema a un MP4 vertical en la cola de aprobación: guion -> voz -> visuales -> escenas -> audio -> render.

Cada clip queda en output/clipper/<id>/:
  video.mp4      1080x1920 con voz, música y subtítulos
  thumb.jpg      un cuadro del gancho
  script.json    el guion (escenas, narración, visual) y los avisos
  timeline.json  escenas con tiempos, palabras y asset de cada una
  subs.srt       subtítulos aparte (para subir como pista)
  meta.json      título, descripción y hashtags propuestos, tiempos de cada paso, costo y créditos
y un renglón en la base (estado "pendiente") hasta que alguien lo aprueba, lo regenera o lo descarta en el panel.
"""
import json, os, random, re, time, traceback, unicodedata

from . import audio, config, db, pricing, render, scenes, script as script_mod, tts as tts_mod, visuals


def slug(s, n=32):
    s = unicodedata.normalize('NFKD', s).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '-', s.lower()).strip('-')[:n] or 'clip'


def new_id(topic):
    return time.strftime('%Y%m%d-%H%M%S') + '-' + slug(topic, 24)


def description_text(sc, music_info, assets):
    """Descripción final: la del guion + hashtags + créditos (música y stock)."""
    parts = [sc.description] if sc.description else []
    credits = sorted({a['credit'] for a in assets if a.get('credit')})
    if music_info.get('credit'):
        credits.insert(0, 'Música: ' + music_info['credit'])
    if credits:
        parts.append('\n'.join(credits))
    if sc.hashtags:
        parts.append(' '.join(sc.hashtags))
    return '\n\n'.join(parts)


def make(topic, script_path=None, llm=None, model=None, tts=None, voice=None, visuals_order=None, music=None,
         clips_dir=None, seed=None, parent=None, feedback=None, log=print):
    st = config.settings()
    seed = random.randrange(1 << 30) if seed is None else seed
    cid = new_id(topic)
    folder = os.path.join(config.home(), cid)
    os.makedirs(folder, exist_ok=True)
    t0 = time.time(); steps = {}
    llm = 'file' if script_path else (llm or st['llm'])
    providers = dict(llm=llm, model=model or st['model'], tts=tts or st['tts'], voice=voice or st['voice'],
                     visuals=visuals_order or st['visuals'], clips_dir=clips_dir or st['clips_dir'], music=music or st['music'], seed=seed)
    db.upsert(dict(id=cid, created=t0, topic=topic, status='generando', parent=parent, folder=folder,
                   providers=providers, feedback=feedback))
    log(f'Clip {cid}')

    def step(name):
        steps[name] = round(time.time() - step.t, 2); step.t = time.time()
    step.t = time.time()
    try:
        # 1. guion
        w = script_mod.writer(llm, path=script_path, model=providers['model'], niche=st['niche'], lang=st['lang'])
        sc, usage = w.write(topic, feedback)
        cost = pricing.llm_cost(usage['model'], usage['input_tokens'], usage['output_tokens'])
        db.add_cost(cid, 'guion', f"{usage['provider']}:{usage['model']}", usage['input_tokens'] + usage['output_tokens'], 'tokens', cost)
        warnings = sc.issues()
        log(f'  guion: "{sc.title}", {len(sc.scenes)} escenas, ~{sc.estimated_seconds():.0f} s estimados')
        step('guion')

        # 2. voz
        t = tts_mod.provider(providers['tts'], voice=providers['voice'], rate=st['rate'])
        voices = tts_mod.synth_scenes(t, sc.scenes, folder, st['lang'])
        chars = sum(v['chars'] for v in voices)
        db.add_cost(cid, 'voz', f"{t.name}:{t.voice}", chars, 'caracteres', pricing.tts_cost(t.name, chars))
        log(f'  voz: {sum(v["duration"] for v in voices):.1f} s ({t.name}, {t.voice})')
        step('voz')

        # 3. visuales (cada escena dura su frase + la pausa; la última, un poco más)
        provs = visuals.providers(providers['visuals'], seed, providers['clips_dir'])
        assets = []
        for i, (s, v) in enumerate(zip(sc.scenes, voices)):
            need = v['duration'] + scenes.GAP + (scenes.TAIL if i == len(voices) - 1 else 0) + (scenes.LEAD if i == 0 else 0)
            a = visuals.pick(provs, s, need, folder, i)
            assets.append(a)
            db.add_cost(cid, 'visual', a['source'], 1, 'asset', a.get('cost_usd', 0.0))
        log('  visuales: ' + ', '.join(a['source'] for a in assets))
        step('visuales')

        # 4. escenas + audio
        tl = scenes.build_timeline(sc, voices, assets, seed)
        if tl['duration'] < script_mod.MIN_SEC - 3 or tl['duration'] > script_mod.MAX_SEC + 3:
            warnings.append(f'La voz dura {tl["duration"]:.1f} s (objetivo {script_mod.MIN_SEC}-{script_mod.MAX_SEC} s).')
        if tl['scenes'][0]['words'] and tl['scenes'][0]['words'][-1]['e'] > 2.6:
            warnings.append(f'El gancho termina a los {tl["scenes"][0]["words"][-1]["e"]:.1f} s: la idea es que entre en ~2 s.')
        wav = os.path.join(folder, 'mix.wav')
        _, music_info = audio.mix(tl, voices, providers['music'], seed, wav)
        if music_info.get('source') == 'file' and not music_info.get('credit'):
            warnings.append('La música no tiene licencia registrada (falta el .txt al lado del archivo): revisá los derechos.')
        step('audio')

        # 5. render
        mp4, thumb = os.path.join(folder, 'video.mp4'), os.path.join(folder, 'thumb.jpg')
        _, chunks = render.render(tl, wav, mp4, st['fps'], st['bitrate'], thumb=thumb, title=sc.title, log=log)
        os.remove(wav)
        for v in voices:
            try:
                os.remove(v['path'])
            except OSError:
                pass
        step('render')

        desc = description_text(sc, music_info, assets)
        with open(os.path.join(folder, 'subs.srt'), 'w', encoding='utf-8') as fh:
            fh.write(scenes.to_srt(chunks))
        json.dump(dict(sc.to_dict(), warnings=warnings, estimated_seconds=sc.estimated_seconds()),
                  open(os.path.join(folder, 'script.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        json.dump(tl, open(os.path.join(folder, 'timeline.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        total = round(time.time() - t0, 1)
        clip = db.get(cid)
        cost = round(sum(c['usd'] for c in clip['costs']), 6)
        meta = dict(id=cid, topic=topic, title=sc.title, description=desc, hashtags=sc.hashtags, duration=tl['duration'],
                    gen_seconds=total, steps=steps, cost_usd=cost, costs=clip['costs'], providers=providers, music=music_info,
                    assets=[{k: a.get(k) for k in ('source', 'path', 'start', 'credit', 'license', 'url')} for a in assets],
                    warnings=warnings, parent=parent, feedback=feedback)
        json.dump(meta, open(os.path.join(folder, 'meta.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        db.upsert(dict(id=cid, status='pendiente', title=sc.title, description=desc, hashtags=sc.hashtags, video=mp4,
                       thumb=thumb, duration=tl['duration'], gen_seconds=total, cost_usd=cost, steps=steps, warnings=warnings))
        if parent:
            db.set_status(parent, 'regenerado')
        log(f'Listo en {total:.0f} s, costo estimado US$ {cost:.4f}: {mp4}')
        for wmsg in warnings:
            log('  aviso: ' + wmsg)
        return cid
    except Exception as e:
        db.upsert(dict(id=cid, status='error', error=f'{type(e).__name__}: {e}', steps=steps,
                       gen_seconds=round(time.time() - t0, 1)))
        with open(os.path.join(folder, 'error.txt'), 'w', encoding='utf-8') as fh:
            fh.write(traceback.format_exc())
        raise


def regenerate(clip_id, feedback=None, log=print, **kw):
    """Otra versión del mismo tema (otra semilla: otros visuales y movimientos; con LLM, otro guion)."""
    old = db.get(clip_id)
    if not old:
        raise KeyError(f'No existe el clip {clip_id}')
    prov = old.get('providers') or {}
    script_path = None
    if prov.get('llm') == 'file':                      # guion manual: se reusa el mismo, cambian visuales y movimientos
        script_path = os.path.join(old['folder'], 'script.json')
    return make(old['topic'], script_path=script_path, llm=prov.get('llm'), model=prov.get('model'), tts=prov.get('tts'),
                voice=prov.get('voice'), visuals_order=prov.get('visuals'), clips_dir=prov.get('clips_dir'), music=prov.get('music'), parent=clip_id,
                feedback=feedback or None, log=log, **kw)
