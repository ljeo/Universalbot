# Universalbot — descargador por enlaces

Bot de Telegram que identifica el tipo de enlace y descarga vídeos públicos que tengas derecho a guardar. Los entrega como vídeo de Telegram.

## Uso

1. Abre el bot y envía `/start`.
2. Pega un enlace de vídeo de una página compatible.
3. El bot elige entre descarga directa o un extractor de yt-dlp.
4. Recibes el archivo como vídeo en el chat.

Comandos: `/start`, `/ayuda`, `/cancelar`.

## Enrutamiento de fuentes

- `source_router.py` identifica enlaces directos y enruta páginas públicas a su extractor correspondiente.
- `public_extractors.py` resuelve archivos de vídeo públicos de Wikimedia Commons (API pública de MediaWiki) e Internet Archive (endpoint público de metadatos), sin credenciales.
- Los enlaces de YouTube y Crunchyroll se rechazan expresamente; no forman parte de este bot.
- No se integran extractores de sitios que requieran eludir DRM, suscripciones, inicios de sesión, CAPTCHA o controles de acceso.
- Para otras páginas públicas compatibles se usa yt-dlp como extractor genérico. La compatibilidad depende de sus extractores y puede cambiar. Consulta [la lista oficial de extractores](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md).
- No se requiere una API key externa para el enrutamiento básico ni para yt-dlp. AniWorld-Downloader incluye una API JSON opcional para controlar su propia aplicación; no hace falta para nuestro bot y no la vamos a desplegar.
- Se incorpora una arquitectura de extractores modulares inspirada en la separación por fuentes. No se copian extractores de AniWorld/SerienStream ni de hosters de terceros. Solo se procesan archivos públicos cuando tienes permiso para descargarlos.
- No se requiere una API key para Wikimedia Commons ni Internet Archive: ambos resolvers consultan endpoints públicos.
- FFmpeg prepara/combina audio y vídeo cuando hace falta.

## Límites

- El tamaño máximo predeterminado es 1900 MB por vídeo.
- Los límites de Telegram, el almacenamiento efímero y los recursos de Render Free pueden impedir procesar archivos grandes.
- Render Free utiliza almacenamiento efímero; los archivos temporales se borran al terminar y también pueden perderse al reiniciar.
- No todas las páginas son compatibles. Un error HTTP 403 significa que el servidor no autorizó esa descarga; el bot no intenta saltarse esa restricción.
- Usa únicamente enlaces y contenido que tengas derecho a descargar.

## Render

Variables obligatorias:
- `BOT_TOKEN`
- `API_ID`
- `API_HASH`

Variables opcionales:
- `MAX_FILE_SIZE_MB`: límite por vídeo en MB (1900 por defecto).
- `SEND_TIMEOUT_SECONDS`: tiempo máximo de envío (1800 por defecto).
- `PORT`: puerto del health check (Render lo proporciona automáticamente).

El despliegue instala las dependencias Python y ejecuta `python app.py`. No instala Deno ni necesita cookies de YouTube.

## Pruebas

Ejecuta `python -m unittest discover -s tests -v` para probar el enrutamiento sin acceder a páginas externas.
