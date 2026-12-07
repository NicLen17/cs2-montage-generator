"""Sugerencias de temas: los shorts más vistos del nicho en los últimos días, con la API de YouTube Data v3.

    python -m clipper trends                 usa CLIPPER_TREND_QUERY (por defecto "cs2")
    python -m clipper trends --q "cs2 awp" --days 7

Necesita YOUTUBE_API_KEY (una clave de API de Google Cloud con "YouTube Data API v3" habilitada; solo lectura, no
hace falta OAuth). Cuota: search.list cuesta 100 unidades y videos.list 1, sobre 10.000 por día: ~95 búsquedas diarias.
Son sugerencias para inspirarse: el tema que se elige tiene que aportar algo propio, no copiar el video.

Google Trends no tiene API oficial pública: no se usa.
"""
import datetime as dt
from . import config

SEARCH = 'https://www.googleapis.com/youtube/v3/search'
VIDEOS = 'https://www.googleapis.com/youtube/v3/videos'


def youtube(q=None, days=7, n=15, lang='es'):
    import requests
    key = config.get('YOUTUBE_API_KEY')
    if not key:
        raise RuntimeError('Falta YOUTUBE_API_KEY (en el entorno o en .env) para buscar tendencias.')
    q = q or config.get('CLIPPER_TREND_QUERY', 'cs2')
    after = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ')
    r = requests.get(SEARCH, params=dict(part='snippet', q=q, type='video', order='viewCount', videoDuration='short',
                                         publishedAfter=after, maxResults=min(50, n * 2), relevanceLanguage=lang, key=key), timeout=20)
    if r.status_code != 200:
        raise RuntimeError(f'YouTube respondió {r.status_code}: {r.text[:300]}')
    items = r.json().get('items', [])
    ids = [i['id']['videoId'] for i in items if i.get('id', {}).get('videoId')]
    stats = {}
    if ids:
        r2 = requests.get(VIDEOS, params=dict(part='statistics', id=','.join(ids), key=key), timeout=20)
        if r2.ok:
            stats = {v['id']: v.get('statistics', {}) for v in r2.json().get('items', [])}
    out = []
    for i in items:
        vid = i['id'].get('videoId')
        sn = i.get('snippet', {})
        out.append(dict(title=sn.get('title', ''), channel=sn.get('channelTitle', ''), published=sn.get('publishedAt', ''),
                        views=int(stats.get(vid, {}).get('viewCount', 0)), url=f'https://youtube.com/shorts/{vid}'))
    return sorted(out, key=lambda x: -x['views'])[:n]
