# Universalbot

Bot de Telegram para descargar enlaces públicos de YouTube, MediaFire, Google Drive y enlaces HTTP/HTTPS directos. También extrae archivos ZIP/RAR de forma segura.

## Funciones

- Descargas con cola independiente por usuario y mensajes de progreso.
- YouTube mediante yt-dlp; admite configuración opcional de cookies de Netscape mediante la variable privada `YOUTUBE_COOKIES`.
- Enlaces públicos de MediaFire y archivos públicos de Google Drive.
- Descargas HTTP/HTTPS directas.
- Extracción segura de ZIP y RAR, incluyendo archivos protegidos con contraseña (envía el enlace seguido de `|` y la contraseña).
- Vídeos enviados como vídeo cuando Telegram y el tamaño lo permiten; otros archivos como documentos.
- `/start`, `/help`, `/id`, `/setwelcome` y `/clearwelcome`.
- Cualquier usuario puede descargar. Solo el propietario puede cambiar el mensaje multimedia de bienvenida.

## Despliegue en Render

1. Crea un servicio **Web Service** desde este repositorio.
2. Render detectará `render.yaml`; el comando de inicio es `python app.py`.
3. Configura `BOT_TOKEN`, `API_ID` y `API_HASH`.
4. Opcional: `OWNER_ID`, `MAX_FILE_SIZE_MB` y `YOUTUBE_COOKIES`.
5. Despliega y comprueba la ruta raíz `/`.

Render Free puede suspender servicios inactivos y tiene almacenamiento efímero. Los archivos temporales se eliminan al terminar cada tarea. Los límites de Telegram, el espacio y la memoria del plan pueden impedir archivos grandes.

## Variables

| Variable | Obligatoria | Descripción |
|---|---:|---|
| `BOT_TOKEN` | Sí | Token del bot de Telegram |
| `API_ID` | Sí | API ID de Telegram |
| `API_HASH` | Sí | API Hash de Telegram |
| `OWNER_ID` | No | ID del propietario; si se omite, se usa el primer ID de `ALLOWED_USERS` |
| `ALLOWED_USERS` | No | Compatibilidad; no restringe las descargas |
| `MAX_FILE_SIZE_MB` | No | Máximo de descarga (por defecto 4096 MB) |
| `YOUTUBE_COOKIES` | No | Contenido de un archivo Netscape cookies.txt; configúralo solo como variable privada |

No compartas tokens ni cookies en chats o repositorios.

## Uso

Envía un enlace público al bot. Para archivos ZIP/RAR con contraseña, usa:

```
https://ejemplo.com/archivo.rar | mi_contraseña
```

El soporte depende de que el enlace sea público y de las restricciones del proveedor. No se admiten carpetas privadas de Drive ni enlaces que requieran iniciar sesión.
