"""Costo estimado de cada paso, en dólares. Son precios de lista: revisalos contra tu plan y cambialos por entorno.

    CLIPPER_PRICE_<MODELO>_IN / _OUT   USD por millón de tokens (p. ej. CLIPPER_PRICE_CLAUDE_SONNET_5_5_IN=2)
    CLIPPER_PRICE_ELEVENLABS           USD por 1000 caracteres de voz
    CLIPPER_PRICE_IMAGE                USD por imagen generada
"""
from . import config

# USD por millón de tokens (entrada, salida). Precios de lista de la API de Anthropic (noviembre de 2026).
LLM = {
    'claude-sonnet-5-5': (2.0, 10.0),
    'claude-opus-5-5': (4.0, 20.0),
    'claude-haiku-5-5': (0.10, 0.50),
    'claude-fable-5-2': (8.0, 40.0),
    'manual': (0.0, 0.0),
}
TTS_PER_1K_CHARS = {'edge': 0.0, 'elevenlabs': 0.30}   # ElevenLabs: aproximado según el plan; edge-tts es gratis
IMAGE = {'pexels': 0.0, 'own': 0.0, 'card': 0.0, 'imagegen': 0.04}


def _env_float(key, default):
    v = config.get(key)
    try:
        return float(v) if v is not None else default
    except ValueError:
        return default


def llm_cost(model, input_tokens, output_tokens):
    base = model.split('@')[0]
    pin, pout = LLM.get(base, (None, None))
    key = 'CLIPPER_PRICE_' + base.upper().replace('-', '_').replace('.', '_')
    pin = _env_float(key + '_IN', pin if pin is not None else 0.0)
    pout = _env_float(key + '_OUT', pout if pout is not None else 0.0)
    return round(input_tokens / 1e6 * pin + output_tokens / 1e6 * pout, 6)


def tts_cost(provider, chars):
    per = TTS_PER_1K_CHARS.get(provider, 0.0)
    if provider == 'elevenlabs':
        per = _env_float('CLIPPER_PRICE_ELEVENLABS', per)
    return round(chars / 1000 * per, 6)


def image_cost(provider, n=1):
    per = IMAGE.get(provider, 0.0)
    if provider == 'imagegen':
        per = _env_float('CLIPPER_PRICE_IMAGE', per)
    return round(per * n, 6)
