"""Render del short: 1080x1920, voz + música y subtítulos quemados palabra por palabra.

Cómo se arma cada cuadro:
  1. la base de la escena: un video decodificado por ffmpeg ya en vertical (si es horizontal, como el gameplay de CS2,
     el mismo diseño que engine/short.py: fondo desenfocado y el cuadro en el medio) o una imagen;
  2. el movimiento de cámara (Ken Burns) con una transformación afín de precisión subpíxel, sin los saltos de zoompan;
     al empezar cada escena un "golpe" corto de zoom marca el corte;
  3. el subtítulo: el grupo de palabras que se está diciendo, con la palabra que suena en el color de acento.
Los cuadros van crudos a un solo ffmpeg que codifica con el codificador del motor (engine/encoders.py: AMF, NVENC,
QSV o x264) y suma el audio ya mezclado.
"""
import os, subprocess, sys
import numpy as np
import cv2
from PIL import Image, ImageDraw, ImageFont, ImageFilter

from . import config
from .scenes import chunk_words, active

sys.path.insert(0, config.ENGINE)
import encoders  # noqa: E402  (motor de video del repo)

W, H = 1080, 1920
SUB_Y = 1330                      # centro del subtítulo (encima de la zona de botones de TikTok/Shorts)
FG_Y = 0.40                       # centro vertical del cuadro horizontal dentro del vertical
ACCENT = (66, 185, 245)           # BGR del acento del editor (#F5B942)
FONT = os.path.join(config.FONTS, 'montserrat-latin-800-normal.woff')


def smooth(x):
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


def read_image(path):
    data = np.fromfile(path, np.uint8)                    # cv2.imread no abre rutas con acentos en Windows
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if img is None:
        raise RuntimeError(f'No se pudo abrir la imagen {path}')
    return img


def cover(img, w, h):
    ih, iw = img.shape[:2]
    s = max(w / iw, h / ih)
    r = cv2.resize(img, (int(np.ceil(iw * s)), int(np.ceil(ih * s))), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)
    y, x = (r.shape[0] - h) // 2, (r.shape[1] - w) // 2
    return r[y:y + h, x:x + w]


def probe_size(path):
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height',
                        '-of', 'csv=p=0:s=x', path], capture_output=True, text=True)
    try:
        w, h = r.stdout.strip().split('x')[:2]
        return int(w), int(h)
    except ValueError:
        return 1920, 1080


class ImageSource:
    """Imagen a 1.5x del cuadro final: el zoom de Ken Burns muestrea de una imagen más grande y no se ablanda."""
    def __init__(self, path):
        self.img = cover(read_image(path), int(W * 1.5), int(H * 1.5))
        self.scale = 1.5

    def frame(self):
        return self.img

    def close(self):
        pass


class VideoSource:
    def __init__(self, path, start, dur, fps):
        w, h = probe_size(path)
        if w > h * 0.8:            # horizontal: fondo desenfocado + cuadro en el medio (como engine/short.py fit)
            fw = 1240              # un poco más ancho que el cuadro: recorta los costados y gana tamaño
            fc = (f'[0:v]fps={fps},split[a][b];'
                  f'[a]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=28:2,eq=brightness=-0.12:saturation=1.1[bg];'
                  f'[b]scale={fw}:-2,crop={W}:ih[fg];'
                  f'[bg][fg]overlay=(W-w)/2:{int(H * FG_Y)}-h/2,format=bgr24[v]')
        else:
            fc = f'[0:v]fps={fps},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},format=bgr24[v]'
        cmd = ['ffmpeg', '-v', 'error', '-ss', f'{start:.3f}', '-t', f'{dur + 0.5:.3f}', '-i', path, '-filter_complex', fc,
               '-map', '[v]', '-an', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-']
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=W * H * 3 * 2)
        self.last = np.zeros((H, W, 3), np.uint8)
        self.scale = 1.0

    def frame(self):
        b = self.p.stdout.read(W * H * 3)
        if len(b) == W * H * 3:
            self.last = np.frombuffer(b, np.uint8).reshape(H, W, 3)
        return self.last                                 # si el tramo se acaba antes, queda el último cuadro

    def close(self):
        try:
            self.p.stdout.close(); self.p.kill(); self.p.wait(timeout=5)
        except Exception:
            pass


def warp(src, scale, z, x, y):
    """Zoom z (1 = el cuadro justo) centrado y corrido x, y (fracción del cuadro), salida W x H."""
    sh, sw = src.shape[:2]
    s = z / scale                                        # de píxeles de la fuente a píxeles de salida
    cx, cy = sw / 2 + x * sw, sh / 2 + y * sh
    M = np.float32([[s, 0, W / 2 - s * cx], [0, s, H / 2 - s * cy]])
    return cv2.warpAffine(src, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)


class Subtitles:
    """Sprites del subtítulo por (grupo, palabra activa): mayúsculas, borde negro, sombra y la palabra que suena en acento."""
    def __init__(self, chunks, size=88, max_w=940):
        self.chunks, self.size, self.max_w = chunks, size, max_w
        self.cache = {}

    def _font(self, size):
        return ImageFont.truetype(FONT, size)

    def _layout(self, words, size):
        font = self._font(size); d = ImageDraw.Draw(Image.new('L', (1, 1)))
        space = d.textlength(' ', font=font)
        lines, cur, cw = [], [], 0
        for w in words:
            tw = d.textlength(w, font=font)
            if cur and cw + space + tw > self.max_w:
                lines.append(cur); cur, cw = [], 0
            cur.append((w, tw)); cw += (space if len(cur) > 1 else 0) + tw
        if cur:
            lines.append(cur)
        return font, space, lines

    def sprite(self, ci, k):
        key = (ci, k)
        if key in self.cache:
            return self.cache[key]
        words = [w['w'].upper() for w in self.chunks[ci]['words']]
        size = self.size
        font, space, lines = self._layout(words, size)
        while len(lines) > 2 and size > 50:
            size -= 8; font, space, lines = self._layout(words, size)
        lh = int(size * 1.18); pad = 30
        cw, ch = W, lh * len(lines) + pad * 2
        txt = Image.new('RGBA', (cw, ch), (0, 0, 0, 0)); d = ImageDraw.Draw(txt)
        shadow = Image.new('L', (cw, ch), 0); ds = ImageDraw.Draw(shadow)
        idx = 0
        for li, line in enumerate(lines):
            lw = sum(tw for _, tw in line) + space * (len(line) - 1)
            x = (cw - lw) / 2; y = pad + li * lh
            for w, tw in line:
                col = (245, 185, 66, 255) if idx == k else (255, 255, 255, 255)
                ds.text((x + 6, y + 10), w, font=font, fill=170, stroke_width=9)
                d.text((x, y), w, font=font, fill=col, stroke_width=9, stroke_fill=(0, 0, 0, 255))
                x += tw + space; idx += 1
        shadow = shadow.filter(ImageFilter.GaussianBlur(9))
        base = Image.new('RGBA', (cw, ch), (0, 0, 0, 0)); base.putalpha(shadow)
        base.alpha_composite(txt)
        a = np.asarray(base).astype(np.float32)
        rgb = a[..., [2, 1, 0]]; al = a[..., 3:4] / 255.0          # a BGR
        self.cache[key] = (rgb, al)
        return self.cache[key]

    def draw(self, frame, t):
        c, k = active(self.chunks, t)
        if c is None:
            return frame
        ci = self.chunks.index(c)
        rgb, al = self.sprite(ci, k)
        pop = smooth((t - c['start']) / 0.09)                       # aparece con un "pop" corto
        sc = 0.86 + 0.14 * pop
        if sc < 0.999:
            nw, nh = int(rgb.shape[1] * sc), int(rgb.shape[0] * sc)
            rgb = cv2.resize(rgb, (nw, nh)); al = cv2.resize(al, (nw, nh))[..., None]
        h, w = rgb.shape[:2]
        x0, y0 = (W - w) // 2, SUB_Y - h // 2
        roi = frame[y0:y0 + h, x0:x0 + w].astype(np.float32)
        frame[y0:y0 + h, x0:x0 + w] = (roi * (1 - al) + rgb * al).astype(np.uint8)
        return frame


class Title:
    """El título arriba (sobre el fondo desenfocado) en los primeros segundos: el gancho se lee desde el cuadro 1,
    antes de que la voz termine la primera frase."""
    def __init__(self, text, until=3.0, size=58, y=165):
        self.until, self.y = until, y
        self.rgba = None
        text = (text or '').strip().upper()
        if not text:
            return
        font = ImageFont.truetype(FONT, size); d = ImageDraw.Draw(Image.new('L', (1, 1)))
        words, lines, cur = text.split(), [], ''
        for w in words:
            if cur and d.textlength(cur + ' ' + w, font=font) > 960:
                lines.append(cur); cur = w
            else:
                cur = (cur + ' ' + w).strip()
        lines.append(cur)
        lh = int(size * 1.2); ch = lh * len(lines) + 48
        im = Image.new('RGBA', (W, ch), (0, 0, 0, 0)); dr = ImageDraw.Draw(im)
        boxw = max(d.textlength(l, font=font) for l in lines) + 56
        dr.rounded_rectangle(((W - boxw) / 2, 0, (W + boxw) / 2, ch), 18, fill=(18, 20, 26, 215))
        for i, l in enumerate(lines):
            dr.text(((W - d.textlength(l, font=font)) / 2, 22 + i * lh), l, font=font, fill=(245, 185, 66, 255) if i == 0 else (255, 255, 255, 255))
        a = np.asarray(im).astype(np.float32)
        self.rgb, self.al = a[..., [2, 1, 0]], a[..., 3:4] / 255.0

    def draw(self, frame, t):
        if not hasattr(self, 'rgb') or t >= self.until:
            return frame
        k = 1 - smooth((t - (self.until - 0.4)) / 0.4)
        h = self.rgb.shape[0]; y0 = self.y - h // 2
        roi = frame[y0:y0 + h].astype(np.float32)
        al = self.al * k
        frame[y0:y0 + h] = (roi * (1 - al) + self.rgb * al).astype(np.uint8)
        return frame


def render(timeline, audio_wav, out_mp4, fps=30, bitrate=12, thumb=None, title=None, log=print):
    """Escribe el MP4 y, si se pide, la miniatura (un cuadro del gancho). Devuelve la cantidad de cuadros."""
    chunks = []
    for sc in timeline['scenes']:
        chunks += chunk_words(sc['words'], narration=sc['narration'])
    subs = Subtitles(chunks)
    top = Title(title)
    total = int(round(timeline['duration'] * fps))
    enc = encoders.video_encoder_args('final', bitrate)
    cmd = ['ffmpeg', '-v', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{W}x{H}', '-r', str(fps), '-i', '-',
           '-i', audio_wav, '-map', '0:v', '-map', '1:a', *enc, '-c:a', 'aac', '-b:a', '192k', '-ar', '48000',
           '-shortest', '-movflags', '+faststart', out_mp4]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    scenes = timeline['scenes']
    si, src = -1, None
    thumb_at = int(min(1.2, scenes[0]['end'] - 0.1) * fps)
    try:
        for f in range(total):
            t = f / fps
            while si + 1 < len(scenes) and t >= scenes[si + 1]['start']:
                if src:
                    src.close()
                si += 1
                sc = scenes[si]; a = sc['asset']
                src = (VideoSource(a['path'], a.get('start', 0.0), sc['end'] - sc['start'], fps) if a['type'] == 'video'
                       else ImageSource(a['path']))
            sc = scenes[si]; m = sc['motion']
            p_ = smooth((t - sc['start']) / max(0.01, sc['end'] - sc['start']))
            z = m['z0'] + (m['z1'] - m['z0']) * p_
            x = m['x0'] + (m['x1'] - m['x0']) * p_
            y = m['y0'] + (m['y1'] - m['y0']) * p_
            dt = t - sc['start']
            if si > 0 and dt < 0.22:                               # golpe de zoom en el corte
                z *= 1 + 0.07 * (1 - smooth(dt / 0.22))
            fr = warp(src.frame(), src.scale, z, x, y)
            if si > 0 and dt < 0.08:                               # destello muy corto
                fr = cv2.addWeighted(fr, 1.0, fr, 0.0, 40 * (1 - dt / 0.08))
            fr = top.draw(subs.draw(np.ascontiguousarray(fr), t), t)
            if thumb and f == thumb_at:
                cv2.imencode('.jpg', fr, [cv2.IMWRITE_JPEG_QUALITY, 90])[1].tofile(thumb)
            p.stdin.write(fr.tobytes())
            if f and f % (fps * 10) == 0:
                log(f'  render {t:.0f}/{timeline["duration"]:.0f} s')
    finally:
        if src:
            src.close()
        p.stdin.close()
        err = p.stderr.read().decode(errors='replace')
        p.wait()
    if p.returncode:
        raise RuntimeError(f'ffmpeg falló al codificar: {err[-500:]}')
    return total, chunks
