# Universalbot — unión de vídeos

Bot de Telegram dedicado a recibir varias partes de un mismo vídeo y unirlas en un único archivo MP4 mediante FFmpeg.

## Funciones

- Recibe vídeos enviados como vídeo de Telegram o como documento con MIME de vídeo.
- Mantiene una lista temporal independiente por chat y usuario.
- Ordena las partes por nombre de forma natural (por ejemplo, `parte1`, `parte2`, `parte10`). Si los nombres son iguales, conserva el orden de llegada.
- Une las partes al recibir el comando `/unir`.
- Primero intenta unir sin volver a codificar para conservar la calidad; si FFmpeg detecta incompatibilidades, intenta una segunda pasada con H.264 y AAC.
- Envía el resultado como vídeo reproducible en Telegram.
- `/estado` muestra las partes recibidas y `/cancelar` borra los archivos temporales.

## Uso

1. Abre el bot y envía `/start`.
2. Envía todas las partes de una misma película o vídeo. No mezcles partes de vídeos diferentes en la misma tanda.
3. Cuando termines, escribe `/unir`.
4. El bot ordena las partes, las combina y envía un único MP4.
5. Para empezar otra unión, envía las nuevas partes. Usa `/cancelar` si quieres descartar una tanda antes de unirla.

Comandos: `/start`, `/help`, `/estado`, `/unir`, `/cancelar`, `/id`.

## Límites y notas

- `MAX_FILE_SIZE_MB`: tamaño máximo total de las partes y del vídeo final (por defecto 4096 MB).
- `MAX_PARTS`: número máximo de partes por tanda (por defecto 20; máximo permitido 30).
- `STAGING_TTL_SECONDS`: tiempo que se conservan las partes sin actividad (por defecto 6 horas).
- Los archivos temporales se guardan en el disco del servicio y se eliminan al terminar, cancelar o expirar la tanda.
- En Render Free el almacenamiento es efímero: un reinicio puede borrar las partes pendientes.
- La unión sin recodificación funciona mejor cuando todas las partes proceden del mismo vídeo y tienen los mismos parámetros. Si son incompatibles, el bot intenta recodificarlas; algunos archivos muy distintos pueden seguir sin poder combinarse.
- Los límites de subida de Telegram y los recursos disponibles en Render pueden impedir procesar archivos grandes.

## Despliegue en Render

1. Crea o conserva el servicio Web Service conectado a este repositorio.
2. Render instala FFmpeg mediante `render.yaml` y ejecuta `python app.py`.
3. Configura `BOT_TOKEN`, `API_ID` y `API_HASH`.
4. Despliega y comprueba la ruta raíz `/`.

## Variables de entorno

| Variable | Obligatoria | Valor por defecto | Descripción |
|---|---:|---:|---|
| `BOT_TOKEN` | Sí | — | Token del bot de Telegram |
| `API_ID` | Sí | — | API ID de Telegram |
| `API_HASH` | Sí | — | API Hash de Telegram |
| `MAX_FILE_SIZE_MB` | No | `4096` | Límite total en MB |
| `MAX_PARTS` | No | `20` | Máximo de partes (2–30) |
| `STAGING_TTL_SECONDS` | No | `21600` | Caducidad de partes pendientes |
| `SEND_TIMEOUT_SECONDS` | No | `1200` | Tiempo máximo para enviar el resultado |
| `PORT` | No | `10000` | Puerto del health check |

No compartas tokens en chats o repositorios.
