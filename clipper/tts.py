"""Voz: TTS intercambiable detrás de una interfaz.

Cada proveedor implementa synth(text, out_wav) -> dict(path, duration, words=[{w, s, e}], chars), con el audio en WAV
mono 48 kHz y el tiempo de cada palabra en segundos (para los subtítulos palabra por palabra).

  edge        edge-tts (voces neurales de Microsoft Edge): gratis, sin clave. Da el tiempo de cada palabra.
  elevenlabs  API de ElevenLabs (ELEVENLABS_API_KEY, ELEVENLABS_VOICE_ID): paga por carácter; endpoint with-timestamps.

Si un proveedor no da los tiempos de las palabras, se alinean con faster-whisper (ya lo usa engine/words.py).
"""
import asyncio, base64, os, subprocess
import numpy as np

from . import config

SR = 48000


class TTSError(RuntimeError):
    pass


def to_wav(src, dst, sr=SR):
    r = subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-ac', '1', '-ar', str(sr), '-c:a', 'pcm_s16le', dst],
                       capture_output=True, text=True)
    if r.returncode:
        raise TTSError(f'ffmpeg no pudo convertir la voz: {r.stderr[-300:]}')
    return dst


def wav_duration(path):
    import soundfile as sf
    info = sf.info(path)
    return info.frames / info.samplerate


def trim_silence(path, thresh_db=-45, pad=0.04):
    """Recorta el silencio del principio y del final (edge-tts deja ~100 ms) y devuelve cuánto se sacó adelante."""
    import soundfile as sf
    x, sr = sf.read(path, dtype='float32')
    if x.ndim > 1:
        x = x.mean(axis=1)
    thr = 10 ** (thresh_db / 20)
    idx = np.flatnonzero(np.abs(x) > thr)
    if not len(idx):
        return 0.0
    a = max(0, idx[0] - int(pad * sr)); b = min(len(x), idx[-1] + int(pad * sr))
    sf.write(path, x[a:b], sr, subtype='PCM_16')
    return a / sr


class TTS:
    name = 'base'
    voice = ''

    def synth(self, text, out_wav):
        raise NotImplementedError


class EdgeTTS(TTS):
    name = 'edge'

    def __init__(self, voice='es-AR-TomasNeural', rate='+8%'):
        self.voice, self.rate = voice, rate

    def synth(self, text, out_wav):
        try:
            import edge_tts
        except ImportError:
            raise TTSError('Falta edge-tts: python -m pip install edge-tts') from None
        mp3 = out_wav[:-4] + '.mp3'
        words = []

        async def run():
            c = edge_tts.Communicate(text, self.voice, rate=self.rate, boundary='WordBoundary')
            with open(mp3, 'wb') as fh:
                async for ch in c.stream():
                    if ch['type'] == 'audio':
                        fh.write(ch['data'])
                    elif ch['type'] == 'WordBoundary':      # offset y duración en unidades de 100 ns
                        s = ch['offset'] / 1e7
                        words.append(dict(w=ch['text'], s=round(s, 3), e=round(s + ch['duration'] / 1e7, 3)))
        try:
            asyncio.run(run())
        except Exception as e:                               # red, voz inexistente, servicio caído
            raise TTSError(f'edge-tts falló: {type(e).__name__}: {e}') from None
        to_wav(mp3, out_wav)
        os.remove(mp3)
        cut = trim_silence(out_wav)
        for w in words:
            w['s'] = round(max(0.0, w['s'] - cut), 3); w['e'] = round(max(0.0, w['e'] - cut), 3)
        return dict(path=out_wav, duration=wav_duration(out_wav), words=words, chars=len(text))


class ElevenLabsTTS(TTS):
    """https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/with-timestamps: audio en base64 + tiempo de cada carácter."""
    name = 'elevenlabs'
    URL = 'https://api.elevenlabs.io/v1/text-to-speech/{voice}/with-timestamps'

    def __init__(self, voice=None, model='eleven_multilingual_v2'):
        self.voice = voice or config.get('ELEVENLABS_VOICE_ID')
        self.model = config.get('ELEVENLABS_MODEL', model)

    def synth(self, text, out_wav):
        import requests
        key = config.get('ELEVENLABS_API_KEY')
        if not key:
            raise TTSError('Falta ELEVENLABS_API_KEY (en el entorno o en .env).')
        if not self.voice:
            raise TTSError('Falta ELEVENLABS_VOICE_ID: el id de la voz a usar.')
        r = requests.post(self.URL.format(voice=self.voice), params={'output_format': 'mp3_44100_128'},
                          headers={'xi-api-key': key, 'Content-Type': 'application/json'},
                          json={'text': text, 'model_id': self.model}, timeout=120)
        if r.status_code != 200:
            raise TTSError(f'ElevenLabs respondió {r.status_code}: {r.text[:300]}')
        d = r.json()
        mp3 = out_wav[:-4] + '.mp3'
        with open(mp3, 'wb') as fh:
            fh.write(base64.b64decode(d['audio_base64']))
        to_wav(mp3, out_wav)
        os.remove(mp3)
        al = d.get('alignment') or d.get('normalized_alignment') or {}
        words = chars_to_words(al.get('characters', []), al.get('character_start_times_seconds', []),
                               al.get('character_end_times_seconds', []))
        return dict(path=out_wav, duration=wav_duration(out_wav), words=words, chars=len(text))


def chars_to_words(chars, starts, ends):
    """Alineación por carácter (ElevenLabs) -> palabras con inicio y fin."""
    words, cur, s0, e0 = [], '', None, None
    for c, s, e in zip(chars, starts, ends):
        if c.isspace():
            if cur:
                words.append(dict(w=cur, s=round(s0, 3), e=round(e0, 3)))
            cur, s0 = '', None
            continue
        if s0 is None:
            s0 = s
        cur += c; e0 = e
    if cur:
        words.append(dict(w=cur, s=round(s0, 3), e=round(e0, 3)))
    return words


def align_words(wav, lang='es'):
    """Respaldo para proveedores sin tiempos por palabra: faster-whisper con word_timestamps."""
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        raise TTSError('El proveedor de voz no dio el tiempo de las palabras y falta faster-whisper para alinearlas.') from None
    model = WhisperModel(config.get('CLIPPER_WHISPER_MODEL', 'small'), device='cpu', compute_type='int8')
    segs, _ = model.transcribe(wav, language=lang, word_timestamps=True)
    return [dict(w=w.word.strip(), s=round(w.start, 3), e=round(w.end, 3)) for seg in segs for w in seg.words]


def provider(name, **kw):
    if name == 'edge':
        return EdgeTTS(voice=kw.get('voice') or 'es-AR-TomasNeural', rate=kw.get('rate') or '+8%')
    if name == 'elevenlabs':
        return ElevenLabsTTS(voice=kw.get('voice') if kw.get('voice') and 'Neural' not in kw.get('voice') else None)
    raise TTSError(f'Proveedor de voz desconocido: {name}')


def synth_scenes(tts, scenes, folder, lang='es'):
    """Una toma de voz por escena (los cortes de escena caen justo donde empieza cada frase)."""
    out = []
    for i, sc in enumerate(scenes):
        wav = os.path.join(folder, f'voice_{i:02d}.wav')
        r = tts.synth(sc.narration, wav)
        if not r['words']:
            r['words'] = align_words(wav, lang)
        out.append(r)
    return out
