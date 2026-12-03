"""Configuración del auto-clipper: variables de entorno, con `.env` en la raíz del repo como respaldo.

Las claves (ANTHROPIC_API_KEY, ELEVENLABS_API_KEY, PEXELS_API_KEY, YOUTUBE_API_KEY, ...) solo se leen de acá: nunca se
escriben en el código ni en los archivos que genera el clipper. Ver `.env.example`.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(ROOT, 'engine')
FONTS = os.path.join(ENGINE, 'assets', 'fonts')
_loaded = False


def load_dotenv(path=None):
    """Lee KEY=valor de `.env` sin pisar variables que ya estén definidas en el entorno."""
    global _loaded
    path = path or os.path.join(ROOT, '.env')
    _loaded = True
    if not os.path.isfile(path):
        return
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            k, v = line.split('=', 1)
            k, v = k.strip(), v.strip().strip('"').strip("'")
            if k and k not in os.environ:
                os.environ[k] = v


def get(key, default=None):
    if not _loaded:
        load_dotenv()
    v = os.environ.get(key)
    return default if v in (None, '') else v


def has(key):
    return get(key) is not None


def home():
    """Carpeta de datos del clipper: un clip por subcarpeta y la base clipper.db (output/clipper/ por defecto)."""
    d = get('CLIPPER_HOME') or os.path.join(ROOT, 'output', 'clipper')
    os.makedirs(d, exist_ok=True)
    return d


def settings():
    """Valores por defecto de cada paso (todos se pueden cambiar por entorno o por la línea de comandos)."""
    return dict(
        llm=get('CLIPPER_LLM', 'anthropic'),
        model=get('CLIPPER_MODEL', 'claude-sonnet-5-5'),
        lang=get('CLIPPER_LANG', 'es'),
        niche=get('CLIPPER_NICHE', 'Counter-Strike 2 (CS2)'),
        tts=get('CLIPPER_TTS', 'edge'),
        voice=get('CLIPPER_VOICE', 'es-AR-TomasNeural'),
        rate=get('CLIPPER_VOICE_RATE', '+8%'),
        visuals=[x.strip() for x in get('CLIPPER_VISUALS', 'own,pexels,card').split(',') if x.strip()],
        clips_dir=get('CLIPPER_CLIPS_DIR', os.path.join(ROOT, 'entrada')),
        music=get('CLIPPER_MUSIC', 'generated'),
        fps=int(get('CLIPPER_FPS', '30')),
        bitrate=int(get('CLIPPER_BITRATE', '12')),
    )
