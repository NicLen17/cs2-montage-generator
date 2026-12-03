"""Visuales por escena: cada proveedor devuelve un asset (imagen o tramo de video) o None si no puede.

Se prueban en el orden de CLIPPER_VISUALS (por defecto own,pexels,card) hasta que uno da algo:

  own       clips propios del canal (CLIPPER_CLIPS_DIR, por defecto entrada/). Si existe catalog/clips.json usa las
            kills ya verificadas para que el tramo muestre acción. Lo más seguro frente a la política de contenido
            repetitivo de YouTube: es material original del canal.
  pexels    videos verticales de Pexels (PEXELS_API_KEY, gratis, licencia Pexels: uso libre, crédito opcional).
  imagegen  imagen generada (CLIPPER_IMAGEGEN_URL compatible con /v1/images/generations, CLIPPER_IMAGEGEN_KEY,
            CLIPPER_IMAGEGEN_MODEL). Cuesta por imagen: CLIPPER_PRICE_IMAGE.
  card      placa gráfica generada acá (degradé + palabra clave). Siempre anda: es el último respaldo.

Asset: dict(type='video'|'image', path, start, source, credit, license, cost_usd).
"""
import base64, glob, hashlib, json, os, random, subprocess
from . import config, pricing

W, H = 1080, 1920


def probe_duration(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', path],
                       capture_output=True, text=True)
    try:
        return float(r.stdout.strip())
    except ValueError:
        return 0.0


class Provider:
    name = 'base'

    def get(self, scene, need, folder, i):
        """scene: Scene; need: segundos que tiene que durar; folder: carpeta del clip; i: número de escena."""
        raise NotImplementedError


class OwnClips(Provider):
    name = 'own'

    def __init__(self, clips_dir, seed=0):
        self.dir = clips_dir
        self.rng = random.Random(seed)
        self.used = set()
        self.files = sorted(glob.glob(os.path.join(clips_dir, '*.mp4'))) if clips_dir and os.path.isdir(clips_dir) else []
        self.catalog = {}
        for cat in (config.get('CLIPPER_CATALOG'), os.path.join(os.path.dirname(os.path.abspath(clips_dir or '.')), 'catalog', 'clips.json'),
                    os.path.join(config.ROOT, 'catalog', 'clips.json')):
            if cat and os.path.isfile(cat):
                try:
                    d = json.load(open(cat, encoding='utf-8'))
                    for v in (d.values() if isinstance(d, dict) else d):
                        if isinstance(v, dict) and v.get('file'):
                            self.catalog[v['file']] = v
                except (OSError, ValueError):
                    pass
                break
        self._dur = {}

    def duration(self, f):
        if f not in self._dur:
            c = self.catalog.get(os.path.basename(f))
            self._dur[f] = float(c['duration']) if c and c.get('duration') else probe_duration(f)
        return self._dur[f]

    def get(self, scene, need, folder, i):
        if not self.files:
            return None
        pool = [f for f in self.files if f not in self.used and self.duration(f) >= need + 0.5] or \
               [f for f in self.files if self.duration(f) >= need + 0.5]
        if not pool:
            return None
        # preferir clips con kills verificadas: el tramo termina un poco después de una kill
        with_kills = [f for f in pool if (self.catalog.get(os.path.basename(f)) or {}).get('kills')]
        f = self.rng.choice(with_kills or pool)
        self.used.add(f)
        d = self.duration(f)
        kills = [k for k in (self.catalog.get(os.path.basename(f)) or {}).get('kills', []) if k >= need * 0.6]
        if kills:
            k = self.rng.choice(kills)
            start = max(0.0, min(d - need - 0.2, k - need * 0.6))
        else:
            start = self.rng.uniform(min(d * 0.15, max(0.0, d - need - 0.2)), max(0.0, d - need - 0.2))
        return dict(type='video', path=f, start=round(start, 3), source='own', credit='', license='propio', cost_usd=0.0)


class Pexels(Provider):
    name = 'pexels'
    VIDEOS = 'https://api.pexels.com/videos/search'
    PHOTOS = 'https://api.pexels.com/v1/search'

    def __init__(self, seed=0):
        self.key = config.get('PEXELS_API_KEY')
        self.rng = random.Random(seed)
        self.cache = os.path.join(config.home(), '_cache', 'pexels')

    def _download(self, url, ext):
        os.makedirs(self.cache, exist_ok=True)
        dst = os.path.join(self.cache, hashlib.sha1(url.encode()).hexdigest()[:16] + ext)
        if not os.path.exists(dst):
            import requests
            with requests.get(url, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(dst + '.part', 'wb') as fh:
                    for ch in r.iter_content(1 << 20):
                        fh.write(ch)
            os.replace(dst + '.part', dst)
        return dst

    def get(self, scene, need, folder, i):
        if not self.key:
            return None
        import requests
        q = ' '.join(scene.keywords[:2]) or scene.visual[:60]
        if not q:
            return None
        hdr = {'Authorization': self.key}
        try:
            r = requests.get(self.VIDEOS, headers=hdr, params=dict(query=q, orientation='portrait', size='medium', per_page=8), timeout=20)
            vids = [v for v in r.json().get('videos', []) if v.get('duration', 0) >= need] if r.ok else []
            if vids:
                v = self.rng.choice(vids[:5])
                files = [f for f in v.get('video_files', []) if f.get('height') and f.get('file_type') == 'video/mp4']
                f = min(files, key=lambda f: abs(f['height'] - H)) if files else None
                if f:
                    path = self._download(f['link'], '.mp4')
                    return dict(type='video', path=path, start=0.0, source='pexels', credit=f"Video: {v.get('user', {}).get('name', '')} (Pexels)",
                                license='Pexels', url=v.get('url'), cost_usd=0.0)
            r = requests.get(self.PHOTOS, headers=hdr, params=dict(query=q, orientation='portrait', per_page=8), timeout=20)
            photos = r.json().get('photos', []) if r.ok else []
            if photos:
                p = self.rng.choice(photos[:5])
                path = self._download(p['src'].get('large2x') or p['src']['original'], '.jpg')
                return dict(type='image', path=path, start=0.0, source='pexels', credit=f"Foto: {p.get('photographer', '')} (Pexels)",
                            license='Pexels', url=p.get('url'), cost_usd=0.0)
        except (requests.RequestException, ValueError, KeyError):
            return None
        return None


class ImageGen(Provider):
    """Adaptador para una API de imágenes compatible con POST /v1/images/generations (respuesta con b64_json).
    Sin probar contra un servicio real: configurá URL, clave y modelo y revisá la primera imagen a mano."""
    name = 'imagegen'

    def __init__(self):
        self.url = config.get('CLIPPER_IMAGEGEN_URL')
        self.key = config.get('CLIPPER_IMAGEGEN_KEY')
        self.model = config.get('CLIPPER_IMAGEGEN_MODEL', 'gpt-image-1')
        self.size = config.get('CLIPPER_IMAGEGEN_SIZE', '1024x1536')

    def get(self, scene, need, folder, i):
        if not (self.url and self.key):
            return None
        import requests
        prompt = f'Vertical 9:16 image for a gaming short video. {scene.visual}. No text, no logos, no real people.'
        try:
            r = requests.post(self.url, headers={'Authorization': f'Bearer {self.key}'},
                              json=dict(model=self.model, prompt=prompt, size=self.size, n=1), timeout=180)
            r.raise_for_status()
            b64 = r.json()['data'][0]['b64_json']
        except (requests.RequestException, ValueError, KeyError, IndexError):
            return None
        path = os.path.join(folder, f'gen_{i:02d}.png')
        with open(path, 'wb') as fh:
            fh.write(base64.b64decode(b64))
        return dict(type='image', path=path, start=0.0, source='imagegen', credit='', license='generada',
                    cost_usd=pricing.image_cost('imagegen'))


class Card(Provider):
    """Placa generada: degradé oscuro con el acento del editor y la palabra clave grande arriba."""
    name = 'card'
    PALETTES = [((18, 20, 26), (245, 185, 66)), ((14, 18, 30), (127, 180, 255)), ((22, 16, 20), (239, 83, 80)),
                ((14, 22, 18), (95, 208, 138))]

    def __init__(self, seed=0):
        self.rng = random.Random(seed)

    def get(self, scene, need, folder, i):
        import numpy as np
        from PIL import Image, ImageDraw, ImageFont, ImageFilter
        bg, acc = self.PALETTES[(i + self.rng.randrange(4)) % 4]
        yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
        cx, cy = self.rng.uniform(.2, .8) * W, self.rng.uniform(.15, .45) * H
        r = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / (H * .75)
        glow = np.clip(1 - r, 0, 1) ** 2.2
        img = np.zeros((H, W, 3), np.float32)
        for c in range(3):
            img[..., c] = bg[c] + (acc[c] - bg[c]) * glow * .55
        stripes = ((xx + yy * .6) // 90 % 2 == 0) * 5.0                   # rayas diagonales muy suaves
        img += stripes[..., None]
        img += np.random.default_rng(self.rng.randrange(1 << 30)).normal(0, 3, img.shape)   # grano
        im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))
        word = (scene.keywords[0] if scene.keywords else (scene.visual.split() or ['']) [0]).upper()[:14]
        if word:
            d = ImageDraw.Draw(im)
            size = 190
            font = ImageFont.truetype(os.path.join(config.FONTS, 'montserrat-latin-800-normal.woff'), size)
            while d.textlength(word, font=font) > W * .72 and size > 70:
                size -= 10; font = ImageFont.truetype(os.path.join(config.FONTS, 'montserrat-latin-800-normal.woff'), size)
            tw = d.textlength(word, font=font)
            sh = Image.new('L', im.size, 0); ImageDraw.Draw(sh).text(((W - tw) / 2, H * .30), word, font=font, fill=200)
            im.paste((0, 0, 0), mask=sh.filter(ImageFilter.GaussianBlur(18)))
            d.text(((W - tw) / 2, H * .30), word, font=font, fill=acc)
        path = os.path.join(folder, f'card_{i:02d}.png')
        im.save(path)
        return dict(type='image', path=path, start=0.0, source='card', credit='', license='generada', cost_usd=0.0)


def providers(names, seed=0, clips_dir=None):
    out = []
    for n in names:
        if n == 'own':
            out.append(OwnClips(clips_dir or config.settings()['clips_dir'], seed))
        elif n == 'pexels':
            out.append(Pexels(seed))
        elif n == 'imagegen':
            out.append(ImageGen())
        elif n == 'card':
            out.append(Card(seed))
        else:
            raise ValueError(f'Proveedor de visuales desconocido: {n}')
    if not any(isinstance(p, Card) for p in out):
        out.append(Card(seed))                # siempre hay un respaldo
    return out


def pick(provs, scene, need, folder, i):
    for p in provs:
        a = p.get(scene, need, folder, i)
        if a:
            return a
    raise RuntimeError('Ningún proveedor de visuales devolvió nada.')
