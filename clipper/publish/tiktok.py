"""TikTok Content Posting API (Direct Post). Fase 2: solo arma el pedido.

Cuando se implemente: app registrada en developers.tiktok.com con el producto Content Posting API y el scope
video.publish, login del usuario con OAuth (Login Kit). Antes de la auditoría de la app, lo que se publica queda
visible solo para el dueño (SELF_ONLY) y hay límite de usuarios.
"""
from .base import Uploader, UploadPlan


class TikTokUploader(Uploader):
    platform = 'tiktok'
    env = ('TIKTOK_CLIENT_KEY', 'TIKTOK_CLIENT_SECRET', 'TIKTOK_ACCESS_TOKEN')
    max_title, max_desc, max_seconds = 2200, 2200, 600

    def plan(self, clip):
        caption = ' '.join(x for x in [clip.get('title') or '', ' '.join(clip.get('hashtags') or [])] if x)[:self.max_title]
        return UploadPlan(
            platform=self.platform, title=caption, description='', tags=self.tags(clip), video=clip.get('video') or '',
            privacy='SELF_ONLY',
            endpoint='POST https://open.tiktokapis.com/v2/post/publish/video/init/ (source FILE_UPLOAD, después PUT por partes)',
            notes=['Consultar antes creator_info/query: privacidades permitidas y duración máxima del creador.',
                   'App sin auditar: solo SELF_ONLY (privado).',
                   'Marcar el contenido generado por IA (is_aigc) cuando corresponda.'])
