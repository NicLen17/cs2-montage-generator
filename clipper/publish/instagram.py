"""Instagram Graph API (Reels por Content Publishing). Fase 2: solo arma el pedido.

Cuando se implemente: cuenta profesional de Instagram (business o creator), app de Meta con los permisos
instagram_business_basic + instagram_business_content_publish (login con Instagram) o instagram_content_publish
(login con Facebook, cuenta vinculada a una página), y revisión de la app para usarla con cuentas que no sean de
prueba. El video tiene que estar en una URL pública (o subirse por el endpoint de subida reanudable).
"""
from .base import Uploader, UploadPlan


class InstagramUploader(Uploader):
    platform = 'instagram'
    env = ('INSTAGRAM_USER_ID', 'INSTAGRAM_ACCESS_TOKEN')
    max_title, max_desc, max_seconds = 2200, 2200, 900

    def plan(self, clip):
        caption = '\n\n'.join(x for x in [clip.get('title') or '', ' '.join(clip.get('hashtags') or [])] if x)[:self.max_title]
        return UploadPlan(
            platform=self.platform, title=caption, description='', tags=self.tags(clip), video=clip.get('video') or '',
            privacy='public',
            endpoint='POST https://graph.instagram.com/<version>/<IG_USER_ID>/media (media_type=REELS) -> /media_publish',
            notes=['Límite: 100 publicaciones por API en 24 h (consultar content_publishing_limit).',
                   'El contenedor tarda en procesar: consultar status_code hasta FINISHED antes de media_publish.'])
