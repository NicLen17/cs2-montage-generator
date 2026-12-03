"""Fase 2 (solo diseño): subir clips aprobados a YouTube, TikTok e Instagram detrás de una interfaz común.

Nada de esto publica todavía: `upload()` arma y devuelve el pedido que se mandaría (dry run). Requisitos de cada API
en docs/clipper-publicacion.md.

    from clipper.publish import uploader
    up = uploader('youtube'); print(up.check()); print(up.upload(clip, dry_run=True))
"""
from .base import Uploader, UploadPlan, NotReady
from .youtube import YouTubeUploader
from .tiktok import TikTokUploader
from .instagram import InstagramUploader

UPLOADERS = {u.platform: u for u in (YouTubeUploader, TikTokUploader, InstagramUploader)}


def uploader(platform):
    if platform not in UPLOADERS:
        raise ValueError(f'Plataforma desconocida: {platform} (hay: {", ".join(UPLOADERS)})')
    return UPLOADERS[platform]()
