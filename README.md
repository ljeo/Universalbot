# Universalbot — descargador por enlaces

Bot de Telegram que recibe enlaces HTTP(S) de páginas compatibles con yt-dlp, descarga un vídeo público y lo devuelve como vídeo de Telegram.

## Uso

1. Abre el bot y envía `/start`.
2. Pega el enlace de un episodio o vídeo de una página compatible.
3. Espera a que se descargue y se prepare el archivo.
4. El bot enviará el vídeo en el chat.

Comandos: `/start`, `/ayuda`, `/cancelar`.

## Compatibilidad y límites

- Usa yt-dlp, sus extractores y los componentes EJS para los retos JavaScript de YouTube; no todas las páginas ni todos los enlaces funcionan.
- El servicio instala Deno como runtime JavaScript para mejorar la extracción de YouTube.
- YouTube puede bloquear IPs de servidores en la nube. Deno y una versión reciente de yt-dlp no garantizan que YouTube permita la descarga.
- Está pensado para contenido accesible públicamente y que tengas derecho a descargar.
- No evita DRM, suscripciones, inicios de sesión ni otros controles de acceso.
- FFmpeg se instala en Render para combinar audio y vídeo cuando hace falta.
- El tamaño máximo predeterminado es 1900 MB por vídeo, pero los límites de Telegram, el almacenamiento efímero y los recursos del plan gratuito de Render pueden ser insuficientes incluso para vídeos de 1 GB. Para archivos grandes puede hacer falta un plan con más disco y memoria.
- En Render Free el disco es efímero; los archivos temporales se borran al terminar y también pueden perderse al reiniciar.
- Una descarga a gran tamaño puede agotar el espacio o el tiempo disponible en el servicio gratuito.

## Render

El archivo `render.yaml` instala FFmpeg, instala las dependencias y ejecuta `python app.py`.

Variables obligatorias:
- `BOT_TOKEN`: token creado con @BotFather.
- `API_ID`: API ID de Telegram.
- `API_HASH`: API Hash de Telegram.

Variables opcionales:
- `MAX_FILE_SIZE_MB`: límite por vídeo en MB (1900 por defecto).
- `SEND_TIMEOUT_SECONDS`: tiempo máximo de envío (1800 por defecto).
- `YOUTUBE_COOKIES_FILE`: ruta opcional al archivo de cookies de YouTube montado como Secret File en Render (por ejemplo, `/etc/secrets/youtube_cookies.txt`). Déjalo sin configurar si no vas a usar cookies.
- `PORT`: puerto del health check (Render lo proporciona automáticamente).

### Cookies opcionales de YouTube en Render

1. Exporta las cookies de YouTube en formato Netscape desde tu propio navegador, solo si decides usar una sesión autenticada.
2. En Render, abre el servicio `universalbot` y añade el archivo desde **Secret Files**, por ejemplo con el nombre `youtube_cookies.txt`.
3. Configura la variable `YOUTUBE_COOKIES_FILE` con la ruta exacta que Render muestra para ese archivo, por ejemplo `/etc/secrets/youtube_cookies.txt`.
4. Guarda los cambios y despliega de nuevo.

Las cookies equivalen a una sesión iniciada: no las compartas, no las subas a GitHub y revoca la sesión si sospechas que se han filtrado. Incluso con cookies, YouTube puede seguir bloqueando la IP de Render. No se recomienda usar una cuenta que contenga información sensible.

No publiques tokens ni cookies en el repositorio, en incidencias ni en el chat.
