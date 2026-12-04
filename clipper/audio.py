"""Audio del short: voz por escena en su lugar, música de fondo con ducking bajo la voz y nivel final para redes.

Música (ver docs/musica-y-derechos.md):
  generated  (por defecto) una base instrumental generada acá: no tiene dueño, no dispara Content ID.
  <archivo>  una pista tuya. Tenés que tener derecho a usarla: si al lado hay un .txt con el mismo nombre (licencia o
             crédito), su primera línea va a la descripción. Sin ese archivo el clip queda con un aviso.
  none       sin música.
"""
import os, subprocess
import numpy as np

SR = 48000


def read_mono(path, sr=SR):
    import soundfile as sf
    x, r = sf.read(path, dtype='float32', always_2d=True)
    x = x.mean(axis=1)
    if r != sr:
        raise ValueError(f'{path}: se esperaba {sr} Hz')
    return x


def decode(path, sr=SR, channels=2):
    """Cualquier archivo de audio -> float32 (n, channels) con ffmpeg."""
    r = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-f', 'f32le', '-ac', str(channels), '-ar', str(sr), '-'],
                       capture_output=True)
    if r.returncode:
        raise RuntimeError(f'No se pudo leer la música {path}: {r.stderr.decode(errors="replace")[-300:]}')
    return np.frombuffer(r.stdout, np.float32).reshape(-1, channels).copy()


def voice_track(timeline, voices, sr=SR):
    n = int(round(timeline['duration'] * sr)) + sr
    out = np.zeros(n, np.float32)
    for sc, v in zip(timeline['scenes'], voices):
        x = read_mono(v['path'], sr)
        a = int(round(sc['voice_at'] * sr))
        out[a:a + len(x)] += x[:max(0, n - a)]
    return out[:int(round(timeline['duration'] * sr))]


def envelope(x, sr=SR, attack=0.02, release=0.15):
    """Seguidor de envolvente (pico) con ataque y liberación, en bloques de 10 ms."""
    hop = sr // 100
    nb = int(np.ceil(len(x) / hop))
    pk = np.abs(np.pad(x, (0, nb * hop - len(x)))).reshape(nb, hop).max(axis=1)
    ga, gr = np.exp(-1 / (attack * 100)), np.exp(-1 / (release * 100))
    env = np.zeros(nb, np.float32); e = 0.0
    for i, p in enumerate(pk):
        g = ga if p > e else gr
        e = g * e + (1 - g) * p
        env[i] = e
    return np.repeat(env, hop)[:len(x)]


def duck_gain(voice, sr=SR, depth_db=-13.0, thresh=0.02):
    """Ganancia de la música (1 = sin bajar) según cuánto suena la voz: baja depth_db cuando hay voz."""
    env = envelope(voice, sr)
    amt = np.clip((20 * np.log10(env / thresh + 1e-9) + 12) / 12, 0, 1)    # entera desde thresh, nada 12 dB debajo
    return (10 ** (depth_db * amt / 20)).astype(np.float32)


def lufs_approx(x, sr=SR):
    """Sonoridad aproximada (RMS con ventanas de 400 ms y compuerta a -70): alcanza para dejar el nivel parejo."""
    m = x.mean(axis=1) if x.ndim > 1 else x
    hop = int(0.4 * sr)
    blocks = [m[i:i + hop] for i in range(0, len(m) - hop, hop)] or [m]
    ms = np.array([np.mean(b ** 2) for b in blocks]) + 1e-12
    ms = ms[10 * np.log10(ms) > -70] if np.any(10 * np.log10(ms) > -70) else ms
    return float(-0.691 + 10 * np.log10(np.mean(ms)))


def generated_music(duration, sr=SR, seed=0, bpm=96):
    """Base instrumental simple: acordes suaves, bajo y un pulso de bombo. Original y sin derechos de terceros."""
    rng = np.random.default_rng(seed)
    n = int(duration * sr) + sr
    t = np.arange(n) / sr
    out = np.zeros((n, 2), np.float32)
    beat = 60 / bpm
    bar = beat * 4
    roots = [[57, 60, 64], [53, 57, 60], [48, 52, 55], [55, 59, 62]]       # Am F C G
    if rng.random() < .5:
        roots = [[50, 53, 57], [46, 50, 53], [53, 57, 60], [48, 52, 55]]   # Dm Bb F C
    f = lambda m: 440 * 2 ** ((m - 69) / 12)
    for b in range(int(n / sr / bar) + 1):
        chord = roots[b % 4]
        a, z = int(b * bar * sr), min(n, int((b + 1) * bar * sr))
        tt = t[a:z] - b * bar
        env = np.minimum(1, tt / 0.6) * np.exp(-tt * 0.25)
        pad = sum(np.sin(2 * np.pi * f(m) * tt + k) + 0.3 * np.sin(4 * np.pi * f(m) * tt) for k, m in enumerate(chord))
        bass = np.sin(2 * np.pi * f(chord[0] - 24) * tt) * np.exp(-((tt % beat) * 3.0))
        out[a:z, 0] += (pad * 0.05 + bass * 0.16) * env
        out[a:z, 1] += (pad * 0.05 + bass * 0.16) * env
    for k in range(int(n / sr / beat) + 1):                                  # bombo en cada negra, hi-hat en las corcheas
        a = int(k * beat * sr); z = min(n, a + int(0.25 * sr))
        tt = t[a:z] - k * beat
        kick = np.sin(2 * np.pi * (45 + 90 * np.exp(-tt * 30)) * tt) * np.exp(-tt * 12) * 0.35
        out[a:z] += kick[:, None]
        for h in (0, 0.5):
            a2 = int((k + h) * beat * sr); z2 = min(n, a2 + int(0.04 * sr))
            if a2 < n:
                out[a2:z2] += (rng.normal(0, 1, z2 - a2) * np.exp(-np.arange(z2 - a2) / sr * 120) * 0.03)[:, None]
    return out[:int(duration * sr)]


def music_track(spec, duration, sr=SR, seed=0):
    """Devuelve (audio (n,2) o None, info dict para metadatos)."""
    if spec in (None, '', 'none'):
        return None, dict(source='none')
    if spec == 'generated':
        return generated_music(duration, sr, seed), dict(source='generated', credit='', license='generada por el clipper')
    if not os.path.isfile(spec):
        raise FileNotFoundError(f'No existe la música {spec}')
    x = decode(spec, sr)
    n = int(duration * sr)
    if len(x) < n:
        x = np.tile(x, (int(np.ceil(n / len(x))), 1))
    x = x[:n]
    lic = os.path.splitext(spec)[0] + '.txt'
    credit = open(lic, encoding='utf-8').readline().strip() if os.path.isfile(lic) else ''
    return x, dict(source='file', file=os.path.basename(spec), credit=credit,
                   license='ver ' + os.path.basename(lic) if credit else 'SIN LICENCIA REGISTRADA: revisá los derechos antes de publicar')


def mix(timeline, voices, music_spec='generated', seed=0, out_wav=None, sr=SR, target_lufs=-14.0, music_db=-17.0):
    v = voice_track(timeline, voices, sr)
    n = len(v)
    music, info = music_track(music_spec, n / sr, sr, seed)
    out = np.repeat(v[:, None], 2, axis=1)
    if music is not None:
        music = music[:n]
        m_l = lufs_approx(music, sr)
        music = music * 10 ** ((target_lufs + music_db - m_l) / 20)          # la música queda ~17 dB debajo del objetivo
        fade = np.ones(n, np.float32); fi, fo = int(0.4 * sr), int(1.2 * sr)
        fade[:fi] = np.linspace(0, 1, fi); fade[-fo:] = np.linspace(1, 0, fo)
        music = music * (duck_gain(v, sr) * fade)[:, None]
        out = out + music
    v_l = lufs_approx(np.repeat(v[:, None], 2, axis=1), sr)
    out *= 10 ** ((target_lufs - v_l) / 20)                                  # la voz manda el nivel
    peak = float(np.max(np.abs(out))) or 1.0
    if peak > 0.97:
        out *= 0.97 / peak
    if out_wav:
        import soundfile as sf
        sf.write(out_wav, out, sr, subtype='PCM_16')
    return out, info
