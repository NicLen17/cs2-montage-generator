"""Interfaz común de los adaptadores de subida."""
from dataclasses import dataclass, field, asdict

from .. import config


class NotReady(RuntimeError):
    """Falta configuración o la subida real todavía no está implementada (fase 2)."""


@dataclass
class UploadPlan:
    platform: str
    title: str
    description: str
    tags: list
    video: str
    privacy: str
    endpoint: str
    notes: list = field(default_factory=list)
    missing: list = field(default_factory=list)

    def to_dict(self):
        return asdict(self)


class Uploader:
    platform = 'base'
    env = ()                    # variables de entorno que hacen falta
    max_title = 100
    max_desc = 5000
    max_seconds = 60

    def check(self):
        """Qué falta para poder subir (lista vacía = la configuración está; la subida real sigue sin implementar)."""
        return [k for k in self.env if not config.has(k)]

    def plan(self, clip):
        raise NotImplementedError

    def upload(self, clip, dry_run=True):
        """clip: renglón de la base (db.get). Con dry_run devuelve el pedido armado; sin dry_run, NotReady."""
        p = self.plan(clip)
        p.missing = self.check()
        if (clip.get('duration') or 0) > self.max_seconds:
            p.notes.append(f'El clip dura {clip["duration"]:.0f} s: el máximo para {self.platform} acá es {self.max_seconds} s.')
        if clip.get('status') != 'aprobado':
            p.notes.append('El clip no está aprobado: nunca se publica sin aprobación humana.')
        if dry_run:
            return p.to_dict()
        raise NotReady(f'La subida a {self.platform} es de la fase 2 y no está implementada. Ver docs/clipper-publicacion.md.')

    @staticmethod
    def tags(clip):
        return [h.lstrip('#') for h in (clip.get('hashtags') or [])]
