"""YouTube Data API v3 (videos.insert, subida reanudable). Fase 2: solo arma el pedido.

Cuando se implemente: OAuth 2.0 de escritorio (scope youtube.upload) con un token guardado fuera del repo; un Short es
un video vertical de hasta 3 minutos (acá limitado a 60 s). Mientras el proyecto de Google Cloud no pase la auditoría,
los videos subidos por la API quedan privados.
"""
from .base import Uploader, UploadPlan


class YouTubeUploader(Uploader):
    platform = 'youtube'
    env = ('YOUTUBE_CLIENT_SECRETS', 'YOUTUBE_TOKEN_FILE')
    max_title, max_desc, max_seconds = 100, 5000, 180

    def plan(self, clip):
        title = (clip.get('title') or '')[:self.max_title]
        desc = (clip.get('description') or '')[:self.max_desc]
        return UploadPlan(
            platform=self.platform, title=title, description=desc, tags=self.tags(clip)[:30], video=clip.get('video') or '',
            privacy='private',
            endpoint='POST https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status',
            notes=['Cuota: videos.insert cuesta 1600 unidades sobre 10.000 diarias (~6 subidas por día).',
                   'Proyecto sin auditar: el video queda privado aunque se pida público.',
                   'Marcar "contenido alterado o sintético" si la voz o las imágenes son generadas y parecen reales.'])
