"""Armado de escenas: de guion + voz + visuales a una línea de tiempo, y los subtítulos palabra por palabra.

Funciones puras (sin ffmpeg ni red): las prueba tests/test_clipper.py.

Línea de tiempo:
  - la voz de cada escena va una detrás de otra con una pausa corta (GAP); la primera arranca en LEAD (0.05 s),
    así el gancho suena desde el primer cuadro;
  - cada escena se ve desde que empieza su frase hasta que empieza la siguiente (el corte cae con la voz);
  - la última se queda TAIL segundos más para cerrar.
Cada escena lleva un movimiento de cámara (Ken Burns: acercar, alejar o paneo) elegido con una semilla fija.
"""
import random, re

LEAD, GAP, TAIL = 0.05, 0.22, 0.9
MOTIONS = ('in', 'out', 'left', 'right', 'up')


def motion(kind, rng):
    """Zoom y desplazamiento (fracción del cuadro) al principio y al final de la escena."""
    a = rng.uniform(1.04, 1.08); b = rng.uniform(1.14, 1.20)
    if kind == 'in':
        return dict(kind=kind, z0=a, z1=b, x0=0.0, x1=rng.uniform(-.02, .02), y0=0.0, y1=rng.uniform(-.02, .02))
    if kind == 'out':
        return dict(kind=kind, z0=b, z1=a, x0=rng.uniform(-.02, .02), x1=0.0, y0=rng.uniform(-.02, .02), y1=0.0)
    d = 0.045
    if kind == 'left':
        return dict(kind=kind, z0=b, z1=b, x0=d, x1=-d, y0=0.0, y1=0.0)
    if kind == 'right':
        return dict(kind=kind, z0=b, z1=b, x0=-d, x1=d, y0=0.0, y1=0.0)
    return dict(kind=kind, z0=b, z1=b, x0=0.0, x1=0.0, y0=d, y1=-d)


def build_timeline(script, voices, assets, seed=0, lead=LEAD, gap=GAP, tail=TAIL):
    """script: Script; voices: [{duration, words:[{w,s,e}]}] por escena; assets: [dict] por escena.
    Devuelve dict(duration, scenes=[{i, start, end, voice_at, voice_dur, narration, words(abs), asset, motion}])."""
    if not (len(script.scenes) == len(voices) == len(assets)):
        raise ValueError('Cada escena necesita su voz y su visual.')
    rng = random.Random(seed)
    t, starts = lead, []
    for v in voices:
        starts.append(t)
        t += v['duration'] + gap
    total = round(starts[-1] + voices[-1]['duration'] + tail, 3)
    scenes, last = [], None
    for i, (sc, v, a) in enumerate(zip(script.scenes, voices, assets)):
        start = 0.0 if i == 0 else round(starts[i], 3)
        end = total if i == len(voices) - 1 else round(starts[i + 1], 3)
        kind = rng.choice([m for m in MOTIONS if m != last]); last = kind
        words = [dict(w=w['w'], s=round(starts[i] + w['s'], 3), e=round(starts[i] + w['e'], 3), scene=i) for w in v['words']]
        scenes.append(dict(i=i, start=start, end=end, voice_at=round(starts[i], 3), voice_dur=round(v['duration'], 3),
                           narration=sc.narration, keywords=sc.keywords, words=words, asset=a, motion=motion(kind, rng)))
    return dict(duration=total, scenes=scenes)


def all_words(timeline):
    return [w for s in timeline['scenes'] for w in s['words']]


_PUNCT_END = re.compile(r'[.,;:!?…]$')


def chunk_words(words, max_words=3, max_chars=16, max_gap=0.45, narration=None):
    """Agrupa las palabras en golpes de subtítulo cortos (1 a 3 palabras). Corta en pausas, al cambiar de escena y,
    si se pasa `narration` (texto con puntuación), después de cada signo de puntuación.
    Devuelve [{words, start, end}]: cada grupo se ve desde su primera palabra hasta que empieza el siguiente."""
    punct_after = set()
    if narration:
        toks = narration.split(); j = 0
        for k, w in enumerate(words):         # alinear palabras del TTS con las del texto (pueden diferir en signos)
            core = re.sub(r'\W', '', w['w']).lower()
            while j < len(toks) and core and core not in re.sub(r'\W', '', toks[j]).lower():
                j += 1
            if j < len(toks) and _PUNCT_END.search(toks[j]):
                punct_after.add(k)
            if j < len(toks):
                j += 1
    chunks, cur = [], []

    def close():
        if cur:
            chunks.append(dict(words=list(cur), start=cur[0]['s'], end=cur[-1]['e']))
            cur.clear()

    for k, w in enumerate(words):
        if cur:
            gap = w['s'] - cur[-1]['e']
            chars = sum(len(x['w']) for x in cur) + len(cur) + len(w['w'])
            if (len(cur) >= max_words or chars > max_chars or gap > max_gap or w.get('scene') != cur[-1].get('scene')
                    or _PUNCT_END.search(cur[-1]['w'])):
                close()
        cur.append(w)
        if k in punct_after:
            close()
    close()
    for a, b in zip(chunks, chunks[1:]):          # que no queden huecos chicos entre un golpe y el siguiente
        if b['start'] - a['end'] < 0.35:
            a['end'] = b['start']
    if chunks:
        chunks[-1]['end'] += 0.25
    return chunks


def active(chunks, t):
    """(grupo, índice de la palabra que suena) en el instante t, o (None, -1)."""
    for c in chunks:
        if c['start'] <= t < c['end']:
            k = 0
            for j, w in enumerate(c['words']):
                if t >= w['s']:
                    k = j
            return c, k
    return None, -1


def _ts(t):
    h, r = divmod(t, 3600); m, s = divmod(r, 60)
    return f'{int(h):02d}:{int(m):02d}:{int(s):02d},{int(round((s % 1) * 1000)) % 1000:03d}'


def to_srt(chunks):
    """Subtítulos en SRT (para subir como pista aparte en YouTube/TikTok)."""
    out = []
    for i, c in enumerate(chunks, 1):
        out.append(f'{i}\n{_ts(c["start"])} --> {_ts(c["end"])}\n{" ".join(w["w"] for w in c["words"])}\n')
    return '\n'.join(out)
