# Fase 2: publicar clips aprobados (diseño)

Todavía no se publica nada. Los adaptadores de `clipper/publish/` (`youtube.py`, `tiktok.py`, `instagram.py`) comparten
una interfaz (`Uploader`): `check()` dice qué configuración falta y `upload(clip, dry_run=True)` devuelve el pedido que
se mandaría, con avisos. Sin `dry_run` lanzan `NotReady`.

```bash
python -m clipper publish <id> --platform youtube
```

Reglas para cuando se implemente:

- Solo se suben clips en estado `aprobado`. El adaptador lo vuelve a comprobar.
- Los tokens de OAuth van fuera del repo (ruta en `.env`) y nunca en `clipper.db` ni en los `meta.json`.
- La subida guarda en la base `published_url` y, más adelante, las vistas que lea de la API de cada plataforma.
- Hay que respetar el límite diario de cada plataforma con una cola: no reintentar en un bucle.

Requisitos a diciembre de 2026, tomados de la documentación de cada plataforma. Cambian seguido: revisalos antes de
implementar.

## YouTube: Data API v3 (`videos.insert`)

| | |
|---|---|
| Cuenta | Cualquier canal. Proyecto de Google Cloud con YouTube Data API v3 habilitada. |
| Autenticación | OAuth 2.0 (app de escritorio), scope `https://www.googleapis.com/auth/youtube.upload`. Una clave de API sola no alcanza para subir. |
| Cuota | 10.000 unidades por día por proyecto. `videos.insert` cuesta 1600: **~6 subidas por día**. Se puede pedir más cuota con un formulario (pasa por la auditoría). |
| Auditoría | Los proyectos sin verificar (creados después de julio de 2020) suben los videos **en privado**, aunque se pida público, hasta pasar la auditoría de cumplimiento de la API. |
| Shorts | Video vertical o cuadrado de hasta 3 minutos. No hay un parámetro "short": YouTube lo detecta por formato y duración. |
| Otros | Casilla de contenido alterado o sintético (`status.containsSyntheticMedia`) si la voz o las imágenes generadas parecen reales. |

Docs: https://developers.google.com/youtube/v3/docs/videos/insert · https://developers.google.com/youtube/v3/determine_quota_cost

## TikTok: Content Posting API (Direct Post)

| | |
|---|---|
| Cuenta | Cuenta de TikTok común. App registrada en developers.tiktok.com con el producto **Content Posting API** y Login Kit. |
| Autenticación | OAuth del usuario, scope `video.publish` (Direct Post) o `video.upload` (lo deja en borradores para publicarlo a mano desde la app). |
| Auditoría | Hasta que TikTok audita la app, lo que se publica queda **visible solo para el dueño (`SELF_ONLY`)** y hay un tope de usuarios por día. La auditoría pide que la app muestre al usuario las opciones de privacidad que devuelve `creator_info/query`, sin elegirlas por él. |
| Límites | Topes de publicaciones por usuario y por día, y duración máxima según el creador (`max_video_post_duration_sec` en `creator_info/query`). |
| Flujo | `POST /v2/post/publish/video/init/` (subida por partes desde archivo o desde URL de un dominio verificado) y después consultar el estado. |
| Otros | Marcar el contenido generado por IA (`is_aigc`). |

Docs: https://developers.tiktok.com/doc/content-posting-api-get-started

**Recomendación para empezar:** `video.upload` (borradores). Evita la auditoría de Direct Post y deja la última
revisión en la app, que encaja con el paso de aprobación humana.

## Instagram: Graph API, publicación de Reels

| | |
|---|---|
| Cuenta | **Cuenta profesional** de Instagram (empresa o creador). Con "Instagram Login" no hace falta una página de Facebook. Con "Facebook Login", la cuenta tiene que estar vinculada a una página. |
| Autenticación | App de Meta con `instagram_business_basic` + `instagram_business_content_publish` (Instagram Login) o `instagram_basic` + `instagram_content_publish` + `pages_read_engagement` (Facebook Login). |
| Revisión | Para usarla con cuentas que no sean de prueba de la app, los permisos pasan por la revisión de apps de Meta (con video de demostración) y la verificación del negocio. |
| Límites | 100 publicaciones por API cada 24 h por cuenta (`GET /<IG_ID>/content_publishing_limit`). |
| Flujo | `POST /<IG_ID>/media` con `media_type=REELS` y `video_url` (una URL pública) o subida reanudable. Después se consulta `status_code` hasta `FINISHED` y se llama `POST /<IG_ID>/media_publish`. |
| Video | MP4 H.264 + AAC, 9:16 recomendado, hasta 15 minutos por API. Para el feed de Reels conviene menos de 90 s. |

Docs: https://developers.facebook.com/docs/instagram-platform/content-publishing

**Problema práctico:** el video tiene que estar en una URL pública (o usar la subida reanudable). Para una PC local
hace falta un almacenamiento temporal (por ejemplo, un bucket con link firmado que venza en minutos).

## Orden sugerido

1. **YouTube**: la API más simple. Mientras no esté auditado, sube en privado y se publica a mano desde YouTube Studio. Eso ya ahorra el paso de subir.
2. **TikTok en borradores** (`video.upload`): sin auditoría, la publicación final se hace en la app.
3. **Instagram**: necesita cuenta profesional, revisión de la app y una URL pública para el video.
4. Recién con eso andando, pedir las auditorías (YouTube y TikTok Direct Post) si la métrica de vistas por costo lo justifica.
