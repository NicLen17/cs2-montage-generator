"""Auto-clipper: parseo del guion, armado de escenas, subtítulos, ducking, costos, cola y panel. Sin red ni render."""
import json, os, sys
import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from clipper import audio, pricing, scenes  # noqa: E402
from clipper.script import ScriptError, parse_script  # noqa: E402

GOOD = {
    'title': '3 errores que te hacen perder duelos',
    'description': 'Consejos de mira.',
    'hashtags': ['cs2', '#CS2', '#aim tips', ''],
    'scenes': [
        {'narration': '¿Perdés duelos fáciles?', 'visual': 'una muerte', 'keywords': ['gaming']},
        {'narration': 'Error uno: mirar el piso. Subí la mira.', 'visual': 'mira baja', 'keywords': 'aim, crosshair'},
        {'narration': 'Contalo en los comentarios.', 'visual': 'cierre', 'keywords': []},
    ],
}


# ------------------------------------------------------------------ guion

def test_parse_dict_y_normaliza_hashtags():
    s = parse_script(GOOD, topic='duelos')
    assert s.title.startswith('3 errores') and s.topic == 'duelos'
    assert s.hashtags == ['#cs2', '#aimtips']                      # sin repetidos, sin vacíos, con # y en minúscula
    assert s.scenes[1].keywords == ['aim', 'crosshair']            # keywords como texto separado por comas
    assert len(s.scenes) == 3 and s.words == 3 + 8 + 4


@pytest.mark.parametrize('wrap', [
    lambda j: j,
    lambda j: '```json\n' + j + '\n```',
    lambda j: 'Acá va el guion:\n' + j + '\nEspero que sirva.',
])
def test_parse_texto_del_modelo(wrap):
    s = parse_script(wrap(json.dumps(GOOD, ensure_ascii=False)))
    assert s.scenes[0].narration == '¿Perdés duelos fáciles?'


def test_escenas_como_texto_y_espacios():
    s = parse_script({'title': 'x', 'scenes': ['  hola   mundo  ', {'text': 'otra'}]})
    assert [sc.narration for sc in s.scenes] == ['hola mundo', 'otra']


@pytest.mark.parametrize('bad, msg', [
    ('no hay json acá', 'JSON'),
    ('{"title": "x", "scenes": [', 'JSON'),
    ({'title': 'x'}, 'escenas'),
    ({'title': 'x', 'scenes': []}, 'escenas'),
    ({'title': 'x', 'scenes': [{'visual': 'algo'}]}, 'narración'),
    ({'scenes': [{'narration': 'hola'}]}, 'título'),
    ({'title': 'x', 'scenes': ['a'] * 20}, 'Demasiadas'),
])
def test_errores_claros(bad, msg):
    with pytest.raises(ScriptError, match=msg):
        parse_script(bad)


def test_avisos_de_gancho_y_duracion():
    s = parse_script({'title': 't', 'scenes': [{'narration': ' '.join(['palabra'] * 12)}]})
    iss = ' '.join(s.issues())
    assert 'gancho' in iss and 'corta' in iss
    larga = parse_script({'title': 't', 'scenes': [{'narration': 'Hook corto'}] + [{'narration': ' '.join(['x'] * 40)}] * 5})
    assert any('larga' in i for i in larga.issues()) and not any('gancho' in i for i in larga.issues())


def test_ejemplo_del_repo_es_valido():
    with open(os.path.join(ROOT, 'clipper', 'examples', 'errores_duelos.json'), encoding='utf-8') as fh:
        s = parse_script(fh.read())
    assert 30 <= s.estimated_seconds() <= 60 and s.scenes[0].words <= 8 and not s.issues()


# ------------------------------------------------------------------ escenas

def _voices(durs):
    out = []
    for d in durs:
        n = 4
        out.append(dict(duration=d, words=[dict(w=f'w{k}', s=round(d * k / n, 3), e=round(d * (k + 0.8) / n, 3)) for k in range(n)]))
    return out


def test_linea_de_tiempo_contigua():
    s = parse_script(GOOD)
    v = _voices([1.8, 4.0, 2.5])
    tl = scenes.build_timeline(s, v, [dict(type='image', path='x')] * 3, seed=1)
    sc = tl['scenes']
    assert sc[0]['start'] == 0 and sc[-1]['end'] == tl['duration']
    for a, b in zip(sc, sc[1:]):
        assert a['end'] == b['start'] == b['voice_at']                 # el corte cae justo donde empieza la frase
    assert sc[0]['voice_at'] == scenes.LEAD
    expected = scenes.LEAD + sum(x['duration'] for x in v) + scenes.GAP * 2 + scenes.TAIL
    assert tl['duration'] == pytest.approx(expected, abs=1e-3)
    # palabras en tiempo absoluto, en orden y dentro de su escena
    w = scenes.all_words(tl)
    assert [x['s'] for x in w] == sorted(x['s'] for x in w)
    assert all(s_['voice_at'] <= x['s'] < s_['end'] for s_ in sc for x in s_['words'])


def test_movimientos_no_se_repiten_y_son_deterministas():
    s = parse_script({'title': 't', 'scenes': [{'narration': f'frase {i}'} for i in range(8)]})
    v = _voices([2.0] * 8); a = [dict(type='image', path='x')] * 8
    t1 = scenes.build_timeline(s, v, a, seed=5); t2 = scenes.build_timeline(s, v, a, seed=5)
    kinds = [x['motion']['kind'] for x in t1['scenes']]
    assert kinds == [x['motion']['kind'] for x in t2['scenes']]
    assert all(k1 != k2 for k1, k2 in zip(kinds, kinds[1:]))
    for x in t1['scenes']:                                             # el encuadre nunca deja ver el borde
        m = x['motion']
        for z, dx, dy in ((m['z0'], m['x0'], m['y0']), (m['z1'], m['x1'], m['y1'])):
            assert 0.5 / z + max(abs(dx), abs(dy)) <= 0.5 + 0.021


def test_timeline_necesita_una_voz_y_un_visual_por_escena():
    with pytest.raises(ValueError):
        scenes.build_timeline(parse_script(GOOD), _voices([1, 2]), [{}] * 3)


# ------------------------------------------------------------------ subtítulos

def W(w, s, e, scene=0):
    return dict(w=w, s=s, e=e, scene=scene)


def test_chunks_cortos_y_en_pausas():
    ws = [W('Error', 0, .3), W('uno:', .35, .6), W('mirar', .65, .9), W('el', .95, 1.0), W('piso', 1.05, 1.4),
          W('Subí', 2.2, 2.5), W('la', 2.55, 2.6), W('mira', 2.65, 3.0)]
    ch = scenes.chunk_words(ws, narration='Error uno: mirar el piso. Subí la mira.')
    texts = [' '.join(x['w'] for x in c['words']) for c in ch]
    assert texts == ['Error uno:', 'mirar el piso', 'Subí la mira']   # corta en ":" , en "." y nunca pasa de 3 palabras
    assert all(len(c['words']) <= 3 for c in ch)
    assert ch[0]['end'] == ch[1]['start']                              # sin parpadeo entre golpes seguidos
    assert ch[1]['end'] == pytest.approx(1.4)                          # la pausa larga no se rellena


def test_chunks_no_cruzan_escenas_y_puntuacion_del_texto():
    ws = [W('hola', 0, .2, 0), W('che', .25, .4, 0), W('nueva', .5, .7, 1)]
    assert [len(c['words']) for c in scenes.chunk_words(ws)] == [2, 1]
    # el TTS no trae la coma: sale del texto narrado
    ws = [W('Sí', 0, .2), W('claro', .25, .5), W('que', .55, .6), W('no', .65, .8)]
    ch = scenes.chunk_words(ws, narration='Sí, claro que no')
    assert [' '.join(x['w'] for x in c['words']) for c in ch] == ['Sí', 'claro que no']


def test_palabra_activa_y_srt():
    ws = [W('a', 0, .2), W('b', .3, .5), W('c', .6, .9)]
    ch = scenes.chunk_words(ws)
    assert scenes.active(ch, .1)[1] == 0 and scenes.active(ch, .4)[1] == 1 and scenes.active(ch, .7)[1] == 2
    assert scenes.active(ch, 5)[0] is None
    srt = scenes.to_srt(ch)
    assert srt.startswith('1\n00:00:00,000 --> 00:00:01,150\na b c')


# ------------------------------------------------------------------ audio y costos

def test_ducking_baja_la_musica_solo_con_voz():
    sr = 48000
    v = np.zeros(sr * 4, np.float32)
    v[sr:2 * sr] = 0.3 * np.sin(2 * np.pi * 220 * np.arange(sr) / sr)
    g = audio.duck_gain(v, sr)
    assert g[int(0.5 * sr)] == pytest.approx(1.0, abs=1e-3)           # sin voz: música entera
    assert 20 * np.log10(g[int(1.5 * sr)]) < -12                       # con voz: ~-13 dB
    assert g[int(3.8 * sr)] == pytest.approx(1.0, abs=0.02)            # se recupera al rato de terminar la voz


def test_musica_generada_y_nivel():
    m = audio.generated_music(4.0, seed=1)
    assert m.shape == (4 * 48000, 2) and np.isfinite(m).all() and np.abs(m).max() < 1.5
    assert -40 < audio.lufs_approx(m) < 0


def test_costos():
    assert pricing.llm_cost('claude-sonnet-5-5', 1_000_000, 100_000) == pytest.approx(2.0 + 1.0)
    assert pricing.llm_cost('manual', 10, 10) == 0
    assert pricing.tts_cost('edge', 5000) == 0
    assert pricing.tts_cost('elevenlabs', 2000) == pytest.approx(0.6)


def test_costo_configurable_por_entorno(monkeypatch):
    monkeypatch.setenv('CLIPPER_PRICE_ELEVENLABS', '0.18')
    monkeypatch.setenv('CLIPPER_PRICE_CLAUDE_SONNET_5_5_OUT', '20')
    assert pricing.tts_cost('elevenlabs', 1000) == pytest.approx(0.18)
    assert pricing.llm_cost('claude-sonnet-5-5', 0, 1_000_000) == pytest.approx(20)


# ------------------------------------------------------------------ cola, métricas y publicación (fase 2)

@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('CLIPPER_HOME', str(tmp_path))
    return tmp_path


def test_cola_y_resumen(home):
    from clipper import db
    db.upsert(dict(id='20261203-120000-a', created=1, topic='a', status='pendiente', title='A', hashtags=['#a'], gen_seconds=40, cost_usd=0.01, duration=40))
    db.upsert(dict(id='20261203-120001-b', created=2, topic='b', status='pendiente', title='B', gen_seconds=60, cost_usd=0.03, duration=50))
    db.add_cost('20261203-120000-a', 'guion', 'anthropic:claude-sonnet-5-5', 1200, 'tokens', 0.01)
    db.set_status('20261203-120000-a', 'aprobado')
    db.upsert(dict(id='20261203-120000-a', views=1000))
    c = db.get('20261203-120000-a')
    assert c['status'] == 'aprobado' and c['hashtags'] == ['#a'] and c['costs'][0]['units'] == 1200
    assert [x['id'] for x in db.list_clips()] == ['20261203-120001-b', '20261203-120000-a']
    s = db.summary()
    assert s['clips'] == 2 and s['approval_rate'] == 0.5 and s['mean_gen_seconds'] == 50
    assert s['cost_per_approved_usd'] == pytest.approx(0.04) and s['cost_per_1k_views_usd'] == pytest.approx(0.04)
    with pytest.raises(ValueError):
        db.set_status('20261203-120000-a', 'publicado-ya')


def test_publicacion_es_solo_un_plan():
    from clipper.publish import uploader, NotReady
    clip = dict(id='x', status='pendiente', title='T' * 150, description='d', hashtags=['#cs2'], video='v.mp4', duration=40)
    for p in ('youtube', 'tiktok', 'instagram'):
        up = uploader(p)
        plan = up.upload(clip, dry_run=True)
        assert plan['platform'] == p and any('aprobado' in n for n in plan['notes'])
        with pytest.raises(NotReady):
            up.upload(dict(clip, status='aprobado'), dry_run=False)
    assert len(uploader('youtube').upload(clip)['title']) == 100


def test_panel_api(home):
    import threading, urllib.request, urllib.error
    sys.path.insert(0, os.path.join(ROOT, 'engine', 'ui'))
    import server
    from http.server import ThreadingHTTPServer
    from clipper import db
    cid = '20261203-120000-prueba'
    (home / cid).mkdir()
    (home / cid / 'thumb.jpg').write_bytes(b'jpg')
    db.upsert(dict(id=cid, created=1, topic='t', status='pendiente', title='T', folder=str(home / cid)))
    srv = ThreadingHTTPServer(('127.0.0.1', 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f'http://127.0.0.1:{srv.server_address[1]}'

    def call(method, path, body=None):
        req = urllib.request.Request(base + path, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()
    try:
        code, b = call('GET', '/api/clipper?status=pendiente')
        d = json.loads(b)
        assert code == 200 and d['clips'][0]['id'] == cid and d['stats']['clips'] == 1
        assert call('GET', f'/media/_clipper/{cid}/thumb.jpg') == (200, b'jpg')
        assert call('GET', f'/media/_clipper/{cid}/..%2F..%2Fclipper.db')[0] == 400
        assert call('POST', '/api/clipper/no-existe/approve', {})[0] == 404
        assert call('POST', f'/api/clipper/{cid}/approve', {})[0] == 200 and db.get(cid)['status'] == 'aprobado'
        assert call('POST', f'/api/clipper/{cid}/discard', {})[0] == 200 and db.get(cid)['status'] == 'descartado'
        assert call('POST', '/api/clipper/make', {'topic': ''})[0] == 400
        with urllib.request.urlopen(base + '/clipper.html') as r:
            assert b'cola de aprobaci' in r.read()
    finally:
        srv.shutdown()
