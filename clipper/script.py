"""Guion del short: formato, parseo y validación, y los proveedores que lo escriben.

Un guion es JSON con escenas, y cada escena trae el texto que se narra y una descripción de lo que se ve:

    {"title": "...", "description": "...", "hashtags": ["#cs2", ...],
     "scenes": [{"narration": "...", "visual": "...", "keywords": ["awp", "mirage"]}, ...]}

La primera escena es el gancho: tiene que entrar en ~2 s (pocas palabras). La duración se estima por palabras y se
confirma después con la voz real.

Proveedores:
  anthropic  Claude API (modelo CLIPPER_MODEL, claude-sonnet-5-5 por defecto) con salida JSON forzada por esquema.
  file       un guion escrito a mano (o por Claude Code) en un .json: `python -m clipper make "tema" --script g.json`.
"""
import json, re
from dataclasses import dataclass, field, asdict

WORDS_PER_SEC = 2.7          # narración en español a ritmo de short (edge-tts con +8 %): ~2.6-2.9 palabras por segundo
HOOK_MAX_WORDS = 6           # ~2 s con la voz de edge-tts (7 palabras ya dieron 3.2 s)
MIN_SEC, MAX_SEC = 30, 60


class ScriptError(ValueError):
    pass


@dataclass
class Scene:
    narration: str
    visual: str = ''
    keywords: list = field(default_factory=list)

    @property
    def words(self):
        return len(self.narration.split())


@dataclass
class Script:
    title: str
    description: str
    hashtags: list
    scenes: list
    topic: str = ''

    @property
    def words(self):
        return sum(s.words for s in self.scenes)

    def estimated_seconds(self, wps=WORDS_PER_SEC):
        return round(self.words / wps, 1)

    def issues(self):
        """Avisos (no frenan el render): cosas que conviene revisar antes de aprobar."""
        out = []
        if self.scenes and self.scenes[0].words > HOOK_MAX_WORDS:
            out.append(f'El gancho tiene {self.scenes[0].words} palabras: para entrar en 2 s conviene {HOOK_MAX_WORDS} o menos.')
        est = self.estimated_seconds()
        if est < MIN_SEC - 3:
            out.append(f'Duración estimada {est:.0f} s: corta para un short de {MIN_SEC}-{MAX_SEC} s.')
        if est > MAX_SEC + 3:
            out.append(f'Duración estimada {est:.0f} s: larga para un short de {MIN_SEC}-{MAX_SEC} s.')
        if len(self.title) > 100:
            out.append('El título pasa los 100 caracteres (límite de YouTube).')
        return out

    def to_dict(self):
        return asdict(self)


def _extract_json(text):
    """Saca el objeto JSON de una respuesta: admite ```json ... ```, texto antes o después, o el JSON solo."""
    text = text.strip()
    m = re.search(r'```(?:json)?\s*(.*?)```', text, re.S)
    if m:
        text = m.group(1).strip()
    if not text.startswith('{'):
        a, b = text.find('{'), text.rfind('}')
        if a < 0 or b <= a:
            raise ScriptError('La respuesta no trae un objeto JSON.')
        text = text[a:b + 1]
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise ScriptError(f'El guion no es JSON válido: {e}') from None


def _tag(t):
    t = re.sub(r'[^\wáéíóúñü]', '', str(t).strip().lstrip('#'), flags=re.I)
    return f'#{t.lower()}' if t else ''


def _clean(s):
    return re.sub(r'\s+', ' ', str(s or '')).strip()


def parse_script(raw, topic=''):
    """str (respuesta del modelo o archivo) o dict -> Script validado. Lanza ScriptError con un mensaje claro."""
    d = _extract_json(raw) if isinstance(raw, str) else raw
    if not isinstance(d, dict):
        raise ScriptError('El guion tiene que ser un objeto JSON.')
    scenes_raw = d.get('scenes')
    if not isinstance(scenes_raw, list) or not scenes_raw:
        raise ScriptError('El guion no tiene escenas ("scenes").')
    scenes = []
    for i, s in enumerate(scenes_raw, 1):
        if isinstance(s, str):
            s = {'narration': s}
        if not isinstance(s, dict):
            raise ScriptError(f'La escena {i} no es un objeto.')
        nar = _clean(s.get('narration') or s.get('text') or s.get('voiceover'))
        if not nar:
            raise ScriptError(f'La escena {i} no tiene narración.')
        kw = s.get('keywords') or []
        if isinstance(kw, str):
            kw = [k for k in re.split(r'[,;]', kw)]
        scenes.append(Scene(narration=nar, visual=_clean(s.get('visual') or s.get('visual_description')),
                            keywords=[_clean(k) for k in kw if _clean(k)][:6]))
    if len(scenes) > 14:
        raise ScriptError(f'Demasiadas escenas ({len(scenes)}): un short de 30-60 s lleva entre 3 y 12.')
    title = _clean(d.get('title'))
    if not title:
        raise ScriptError('El guion no tiene título ("title").')
    tags = d.get('hashtags') or []
    if isinstance(tags, str):
        tags = tags.split()
    seen, clean = set(), []
    for t in tags:
        t = _tag(t)
        if t and t not in seen:
            seen.add(t); clean.append(t)
    return Script(title=title, description=_clean(d.get('description')), hashtags=clean[:15], scenes=scenes,
                  topic=_clean(d.get('topic')) or topic)


# ----------------------------------------------------------------------------------------------- proveedores

SCHEMA = {
    'type': 'object',
    'properties': {
        'title': {'type': 'string', 'description': 'Título del short, máximo 70 caracteres, sin clickbait falso.'},
        'description': {'type': 'string', 'description': 'Descripción de 1-3 frases para YouTube/TikTok.'},
        'hashtags': {'type': 'array', 'items': {'type': 'string'}, 'description': '5 a 10 hashtags con #.'},
        'scenes': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': {
                    'narration': {'type': 'string', 'description': 'Lo que dice la voz en esta escena.'},
                    'visual': {'type': 'string', 'description': 'Qué se ve en pantalla durante la escena.'},
                    'keywords': {'type': 'array', 'items': {'type': 'string'},
                                 'description': '1-3 palabras clave en inglés para buscar imagen o video de stock.'},
                },
                'required': ['narration', 'visual', 'keywords'],
                'additionalProperties': False,
            },
        },
    },
    'required': ['title', 'description', 'hashtags', 'scenes'],
    'additionalProperties': False,
}

SYSTEM = """Sos guionista de videos cortos verticales (YouTube Shorts, TikTok, Reels) del nicho {niche}.
Escribís en {lang_name} neutro y natural, como habla un jugador que sabe del tema, no como un locutor.

Reglas del guion:
- Duración total de 30 a 60 segundos narrados: entre 85 y 150 palabras en total.
- La primera escena es el gancho: como máximo {hook} palabras, tiene que enganchar en los primeros 2 segundos
  (una pregunta, una afirmación fuerte o un dato que sorprenda). Nada de saludos ni "en este video".
- 4 a 8 escenas. Cada escena es una idea; frases cortas, fáciles de leer como subtítulo.
- Aportá algo concreto: un dato verificable, un consejo que se pueda aplicar o una opinión con argumento. Si no estás
  seguro de un dato (fechas, cifras, nombres), no lo inventes: reformulá sin el dato.
- Cerrá con una frase que invite a comentar o a seguir, sin pedir "like" de forma genérica.
- Nada de letras de canciones ni frases de marcas registradas como eslogan.
- "visual": describí qué conviene mostrar (gameplay propio, primer plano de un arma, mapa, texto en pantalla).
  Las imágenes salen de clips propios del canal o de bancos de stock: describí cosas que se puedan conseguir.
- "keywords": 1 a 3 palabras en inglés para buscar stock (por ejemplo "sniper rifle", "gaming setup").
"""

LANG_NAMES = {'es': 'español', 'en': 'English', 'pt': 'português'}


class ScriptWriter:
    """Interfaz: write(topic, feedback=None) -> (Script, usage). usage = dict(provider, model, input_tokens, output_tokens)."""
    name = 'base'

    def write(self, topic, feedback=None):
        raise NotImplementedError


class FileScriptWriter(ScriptWriter):
    name = 'file'

    def __init__(self, path):
        self.path = path

    def write(self, topic, feedback=None):
        with open(self.path, encoding='utf-8') as fh:
            return parse_script(fh.read(), topic), dict(provider='file', model='manual', input_tokens=0, output_tokens=0)


class AnthropicScriptWriter(ScriptWriter):
    """Claude API con salida estructurada (output_config.format = json_schema). Necesita ANTHROPIC_API_KEY."""
    name = 'anthropic'

    def __init__(self, model='claude-sonnet-5-5', niche='Counter-Strike 2 (CS2)', lang='es', fallback=True):
        self.model, self.niche, self.lang, self.fallback = model, niche, lang, fallback

    def prompt(self, topic, feedback=None):
        p = f'Tema del short: {topic}'
        if feedback:
            p += f'\n\nEsta es una nueva versión. Corregí esto de la anterior: {feedback}'
        return p

    def write(self, topic, feedback=None):
        try:
            import anthropic
        except ImportError:
            raise ScriptError('Falta la librería anthropic: python -m pip install anthropic') from None
        from . import config
        if not (config.has('ANTHROPIC_API_KEY') or config.has('ANTHROPIC_AUTH_TOKEN')):
            raise ScriptError('Falta ANTHROPIC_API_KEY (en el entorno o en .env). Sin clave: --script guion.json')
        client = anthropic.Anthropic()
        kw = dict(
            model=self.model, max_tokens=16000,
            system=SYSTEM.format(niche=self.niche, lang_name=LANG_NAMES.get(self.lang, self.lang), hook=HOOK_MAX_WORDS),
            messages=[{'role': 'user', 'content': self.prompt(topic, feedback)}],
            output_config={'effort': 'medium', 'format': {'type': 'json_schema', 'schema': SCHEMA}},
        )
        try:
            if self.fallback:
                # si el modelo rechaza el pedido, la API lo reintenta en otro modelo dentro de la misma llamada
                r = client.beta.messages.create(betas=['server-side-fallback-2026-07-01'], fallbacks='default', **kw)
            else:
                r = client.messages.create(**kw)
        except anthropic.AuthenticationError:
            raise ScriptError('La clave de Anthropic no es válida.') from None
        except anthropic.RateLimitError:
            raise ScriptError('Límite de uso de la API de Anthropic: probá en un rato.') from None
        except anthropic.APIStatusError as e:
            raise ScriptError(f'Error de la API de Anthropic ({e.status_code}): {e.message}') from None
        except anthropic.APIConnectionError:
            raise ScriptError('No se pudo conectar con la API de Anthropic.') from None
        if r.stop_reason == 'refusal':
            raise ScriptError('El modelo no quiso escribir este guion: probá con otro tema.')
        if r.stop_reason == 'max_tokens':
            raise ScriptError('El guion quedó cortado (max_tokens).')
        text = next((b.text for b in r.content if b.type == 'text'), '')
        usage = dict(provider='anthropic', model=getattr(r, 'model', self.model),
                     input_tokens=r.usage.input_tokens, output_tokens=r.usage.output_tokens)
        return parse_script(text, topic), usage


def writer(name, **kw):
    if name == 'file':
        return FileScriptWriter(kw['path'])
    if name == 'anthropic':
        return AnthropicScriptWriter(model=kw.get('model', 'claude-sonnet-5-5'), niche=kw.get('niche', ''), lang=kw.get('lang', 'es'))
    raise ScriptError(f'Proveedor de guion desconocido: {name}')
