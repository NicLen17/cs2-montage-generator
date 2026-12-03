# Auto-clipper: shorts semiautomáticos con aprobación

Arma shorts verticales (YouTube Shorts, TikTok, Reels) a partir de un tema: guion, voz, visuales, subtítulos y música.
Cada clip queda en una **cola de aprobación**, y desde ahí se aprueba, se regenera o se descarta.
**No publica nada:** la subida a las plataformas es de la fase 2 (ver [clipper-publicacion.md](clipper-publicacion.md)).

Sirve para medir si un canal secundario de shorts rinde: guarda cuánto tardó y cuánto costó cada clip, y se pueden
cargar las vistas para calcular el costo por cada 1000 vistas.

```
tema ─▶ guion (Claude) ─▶ voz (edge-tts / ElevenLabs) ─▶ visuales (clips propios / Pexels / imagen / placa)
     ─▶ escenas + subtítulos palabra por palabra ─▶ música con ducking ─▶ MP4 1080x1920 ─▶ cola ─▶ aprobar / regenerar / descartar
```

## Instalación

Usa el mismo entorno que el motor (Python, ffmpeg y el codificador de la placa de `engine/encoders.py`). Además:

```bash
python -m pip install anthropic edge-tts requests
```

(o `pip install -e ".[clipper]"`). Para las claves, copiá `.env.example` a `.env` y completá solo lo que uses. `.env` no
va al repo. Sin ninguna clave igual anda: el guion lo escribís vos (o Claude Code) en un `.json`, la voz es edge-tts
(gratis), los visuales salen de tus clips o de placas generadas y la música se genera acá.

## Uso

```bash
python -m clipper make "por qué el AWP es tan fuerte en Inferno"   # guion con Claude (ANTHROPIC_API_KEY)
python -m clipper make "errores de mira" --script clipper/examples/errores_duelos.json   # guion propio, sin LLM
python -m clipper panel                                            # cola de aprobación en el navegador
python -m clipper list                                             # la cola en la terminal
python -m clipper approve <id>  |  discard <id>  |  regen <id> --feedback "gancho más corto"
python -m clipper stats                                            # tiempos, costos, aprobación, vistas
python -m clipper views <id> 12500 --url https://youtube.com/shorts/...   # cargar vistas a mano
python -m clipper trends --q "cs2 awp"                             # temas sugeridos (YOUTUBE_API_KEY)
python -m clipper publish <id> --platform tiktok                   # fase 2: muestra el pedido, no sube
```

El panel también está en el editor web (`python engine/ui/server.py`, botón **Shorts**, o `/clipper.html`). Desde ahí se
crean clips nuevos, se ven con su título, descripción, hashtags, avisos, duración, tiempo de generación y costo, y se
decide cada uno. **Regenerar** acepta un comentario ("gancho más corto", "menos técnico") que se le pasa al guionista.
Con guion propio, regenerar reusa el mismo texto y cambia los visuales y los movimientos de cámara.

Cada clip queda en `output/clipper/<id>/`: `video.mp4`, `thumb.jpg`, `script.json`, `timeline.json`, `subs.srt` (para
subir como pista de subtítulos) y `meta.json` (textos, tiempos por paso, costos, créditos). La cola y las métricas
están en `output/clipper/clipper.db` (SQLite).

## Cada paso

| Paso | Por defecto | Alternativas | Archivo |
|---|---|---|---|
| Guion | Claude API, `claude-sonnet-5-5`, salida JSON con esquema | `--script guion.json`; `CLIPPER_MODEL` | `clipper/script.py` |
| Voz | edge-tts `es-AR-TomasNeural` (gratis, trae el tiempo de cada palabra) | ElevenLabs (`--tts elevenlabs`) | `clipper/tts.py` |
| Visuales | `own,pexels,card`: el primero que da algo | `imagegen` (API compatible con `/v1/images/generations`) | `clipper/visuals.py` |
| Escenas | cada escena dura su frase; Ken Burns con semilla fija | `--seed` | `clipper/scenes.py` |
| Subtítulos | grupos de 1 a 3 palabras, la que suena en amarillo | | `clipper/scenes.py`, `clipper/render.py` |
| Música | base generada acá (sin derechos de terceros) | `--music pista.mp3` o `--music none` | `clipper/audio.py` |
| Render | 1080x1920, 30 fps, codificador de la placa, −14 LUFS | `CLIPPER_FPS`, `CLIPPER_BITRATE` | `clipper/render.py` |
| Cola y métricas | SQLite | | `clipper/db.py` |

**Guion.** JSON con `title`, `description`, `hashtags` y `scenes` (`narration`, `visual`, `keywords`). La primera escena
es el gancho: hasta 6 palabras para que entre en ~2 s. Además, el título se muestra arriba durante los primeros 3 s,
así el gancho se lee desde el primer cuadro. El total va de 85 a 150 palabras (30 a 60 s). `parse_script` acepta la
respuesta con o sin bloque de código y avisa si el gancho o la duración se pasan. El ejemplo
`clipper/examples/errores_duelos.json` sirve de plantilla.

**Visuales.** `own` toma tramos de tus clips (`CLIPPER_CLIPS_DIR`, por defecto `entrada/`). Si existe `catalog/clips.json`
(ver la skill `clip-catalog`), elige tramos que terminan poco después de una kill verificada y no repite clip dentro de
un short. El gameplay horizontal va como en `engine/short.py`: fondo desenfocado y el cuadro en el medio. `pexels`
busca videos verticales con las `keywords` de cada escena y guarda el crédito en la descripción. `card` es una placa con
degradé y la palabra clave: es el respaldo que siempre anda.

**Música y derechos** ([musica-y-derechos.md](musica-y-derechos.md)). Por defecto, una base instrumental generada en el
momento: es original y no dispara Content ID. Si usás una pista propia, dejá al lado un `.txt` con el mismo nombre y el
crédito o la licencia en la primera línea: va a la descripción. Sin ese archivo, el clip queda con un aviso en la cola.
La música baja unos 13 dB cuando habla la voz (ducking) y vuelve en las pausas largas.

## Métricas y costos

`python -m clipper stats` (y la franja de arriba del panel) muestra: clips por estado, porcentaje de aprobación,
tiempo de generación promedio, costo por clip, costo por clip aprobado y, con vistas cargadas, el costo por cada
1000 vistas. El detalle por paso y proveedor queda en la tabla `costs`.

Los precios están en `clipper/pricing.py` (precios de lista: Claude Sonnet 5.5 a US$ 2 / 10 por millón de tokens de
entrada / salida, edge-tts y Pexels gratis, ElevenLabs ~US$ 0.30 cada 1000 caracteres). Se cambian por entorno
(`CLIPPER_PRICE_...`) para que coincidan con tu plan. Estimación (sin medir: no había clave de API en esta PC): un guion de
~120 palabras con Sonnet son ~1000 tokens de entrada y entre 1000 y 5000 de salida contando el razonamiento, o sea
entre US$ 0.01 y 0.05 por clip. Con edge-tts y clips propios, ese es todo el costo. El costo real de cada clip queda
en la base con los tokens que devuelve la API.

Medido en esta PC (Ryzen 5 7600X, RX 7900 XT): un short de 38 s con 6 escenas de gameplay propio sale en ~30-50 s
(voz ~8 s, render ~25 s).

## Para no caer en "contenido repetitivo"

YouTube desmonetiza el contenido producido en masa con poca variación (política de contenido no auténtico, 2025). Por
eso el clipper es semiautomático:

- nada sale sin que una persona lo apruebe;
- el guionista tiene que aportar un dato, un consejo o una opinión con argumento, sin inventar datos;
- los visuales preferidos son tus propios clips (material original del canal);
- el panel muestra los avisos (gancho largo, duración, música sin licencia) antes de decidir.

Conviene variar formatos y temas, y revisar cada guion como si fuera tuyo. Si usás voz o imágenes generadas que
parecen reales, marcalo al subir (YouTube y TikTok tienen la casilla).

## Pruebas

```bash
python -m pytest tests/test_clipper.py
```

Cubren el parseo del guion (bloques de código, campos faltantes, hashtags), el armado de escenas (cortes contiguos,
palabras en tiempo absoluto, encuadres sin bordes), los subtítulos (grupos, puntuación, palabra activa, SRT), el
ducking, los costos, la cola con su resumen, los planes de subida de la fase 2 y la API del panel. No usan red ni
renderizan.

## Qué falta (siguientes pasos)

- Fase 2: subir de verdad ([clipper-publicacion.md](clipper-publicacion.md)) y leer las vistas por API en lugar de cargarlas a mano.
- Elegir clips propios por contenido (arma, mapa, tipo de kill del catálogo) según las `keywords` de cada escena.
- Ajustar el ritmo de la voz por escena para que el gancho entre en 2 s sin depender de la cantidad de palabras.
