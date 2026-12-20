import asyncio
import html
import ipaddress
import logging
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
import imageio_ffmpeg
from aiohttp import web
from pyrogram import Client, filters, idle
from pyrogram.types import BotCommand
from pyrogram.handlers import MessageHandler
from yt_dlp import YoutubeDL
from source_router import DIRECT_VIDEO_EXTENSIONS, resolve_source
from public_extractors import resolve_public_video_url
from manual_verification import try_manual_verification

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("Universalbot")

TOKEN = os.getenv("BOT_TOKEN", "").strip()
API_ID = int(os.getenv("API_ID", "0") or 0)
API_HASH = os.getenv("API_HASH", "").strip()
MAX_FILE_SIZE_MB = max(50, int(os.getenv("MAX_FILE_SIZE_MB", "1900")))
MAX_FILE_SIZE = MAX_FILE_SIZE_MB * 1024 * 1024
SEND_TIMEOUT = max(120, int(os.getenv("SEND_TIMEOUT_SECONDS", "1800")))

if not TOKEN or not API_ID or not API_HASH:
    raise RuntimeError("Configura BOT_TOKEN, API_ID y API_HASH.")

bot = None
active_jobs = {}


def user_key(message):
    return (message.chat.id, message.from_user.id if message.from_user else message.chat.id)


async def safe_edit(message, text):
    try:
        await message.edit_text(text, disable_web_page_preview=True)
    except Exception:
        pass


async def validate_url(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Envíame un enlace web que empiece por http:// o https://.")
    if parsed.username or parsed.password:
        raise ValueError("No se admiten enlaces que incluyan credenciales.")
    host = parsed.hostname.rstrip(".").lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise ValueError("Ese dominio local no está permitido.")
    try:
        addresses = await asyncio.to_thread(
            socket.getaddrinfo, host, parsed.port or (443 if parsed.scheme == "https" else 80),
            0, socket.SOCK_STREAM,
        )
        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])
            if not ip.is_global:
                raise ValueError("No se permiten direcciones privadas o locales.")
    except socket.gaierror as exc:
        raise ValueError("No se pudo encontrar el servidor del enlace.") from exc
    return url


def download_video(url, folder, loop, status):
    folder = Path(folder)
    last_update = {"time": 0.0}

    def progress_hook(data):
        state = data.get("status")
        now = time.monotonic()
        if state == "downloading" and now - last_update["time"] >= 4:
            last_update["time"] = now
            percent = (data.get("_percent_str") or "").strip()
            speed = (data.get("_speed_str") or "").strip()
            eta = (data.get("_eta_str") or "").strip()
            text = f"⬇️ Descargando: {percent}"
            if speed:
                text += f"\n🚀 Velocidad: {speed}"
            if eta:
                text += f"\n⏱️ Tiempo restante estimado: {eta}"
            asyncio.run_coroutine_threadsafe(safe_edit(status, text), loop)
        elif state == "finished":
            asyncio.run_coroutine_threadsafe(
                safe_edit(status, "🛠️ Descarga terminada. Preparando el vídeo…"), loop
            )

    def size_filter(info, *, incomplete=False):
        size = info.get("filesize") or info.get("filesize_approx")
        if size and size > MAX_FILE_SIZE:
            return f"El vídeo supera el límite de {MAX_FILE_SIZE_MB} MB."
        return None

    options = {
        "format": "bv*+ba/b",
        # Use the FFmpeg binary bundled by imageio-ffmpeg; no apt-get required.
        "ffmpeg_location": imageio_ffmpeg.get_ffmpeg_exe(),
        "outtmpl": str(folder / "%(title).180B [%(id)s].%(ext)s"),
        "noplaylist": True,
        "merge_output_format": "mp4",
        "windowsfilenames": True,
        "restrictfilenames": False,
        "no_warnings": True,
        "quiet": True,
        "progress_hooks": [progress_hook],
        "match_filter": size_filter,
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
        "overwrites": False,
    }
    with YoutubeDL(options) as ydl:
        code = ydl.download([url])
    if code:
        raise RuntimeError("El descargador no pudo completar el enlace.")
    candidates = [
        item for item in folder.iterdir()
        if item.is_file() and item.suffix.lower() not in {".part", ".ytdl", ".json", ".txt"}
        and item.stat().st_size > 0
    ]
    if not candidates:
        raise RuntimeError("La página no entregó ningún archivo de vídeo compatible.")
    result = max(candidates, key=lambda item: item.stat().st_size)
    if result.stat().st_size > MAX_FILE_SIZE:
        raise RuntimeError(f"El vídeo final supera el límite de {MAX_FILE_SIZE_MB} MB.")
    return result


async def download_direct_video(url, folder, status):
    """Download a public direct video URL without passing it through yt-dlp."""
    parsed = urlsplit(url)
    suffix = Path(parsed.path).suffix.lower()
    timeout = aiohttp.ClientTimeout(total=None, connect=30, sock_read=90)
    headers = {
        "User-Agent": "Mozilla/5.0 (compatible; Universalbot/1.0)",
        "Accept": "video/*,application/octet-stream;q=0.9,*/*;q=0.8",
    }
    downloaded = 0
    last_update = 0.0
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        async with session.get(url, allow_redirects=True) as response:
            if response.status in {401, 403, 404}:
                raise RuntimeError(
                    f"El servidor rechazó el enlace directo (HTTP {response.status}). "
                    "Necesitas un enlace público que permita la descarga."
                )
            response.raise_for_status()
            content_type = response.headers.get("Content-Type", "").lower()
            if not (content_type.startswith("video/") or
                    "application/octet-stream" in content_type or
                    "binary/octet-stream" in content_type):
                raise RuntimeError(
                    "El enlace no devolvió un archivo de vídeo. "
                    f"Tipo recibido: {content_type or 'desconocido'}."
                )
            length = response.content_length
            if length and length > MAX_FILE_SIZE:
                raise RuntimeError(f"El vídeo supera el límite de {MAX_FILE_SIZE_MB} MB.")
            mime = content_type.split(";", 1)[0].strip()
            mime_suffix = {
                "video/mp4": ".mp4", "video/webm": ".webm",
                "video/quicktime": ".mov", "video/x-matroska": ".mkv",
                "video/x-msvideo": ".avi", "video/mpeg": ".mpeg",
                "video/ogg": ".ogv", "video/mp2t": ".ts",
                "video/3gpp": ".3gp", "video/x-flv": ".flv",
                "video/x-ms-wmv": ".wmv",
            }.get(mime, "")
            disposition = response.headers.get("Content-Disposition", "")
            filename_match = re.search(r"""filename\*?=(?:UTF-8'')?"?([^";]+)""", disposition, re.I)
            name_suffix = Path(filename_match.group(1)).suffix.lower() if filename_match else ""
            chosen_suffix = suffix if suffix in DIRECT_VIDEO_EXTENSIONS else (
                name_suffix if name_suffix in DIRECT_VIDEO_EXTENSIONS else mime_suffix
            )
            if not chosen_suffix:
                raise RuntimeError("El servidor confirma un vídeo, pero no indica un formato reconocible.")
            target = Path(folder) / ("video" + chosen_suffix)
            with target.open("wb") as output:
                async for chunk in response.content.iter_chunked(1024 * 1024):
                    downloaded += len(chunk)
                    if downloaded > MAX_FILE_SIZE:
                        raise RuntimeError(f"El vídeo supera el límite de {MAX_FILE_SIZE_MB} MB.")
                    output.write(chunk)
                    now = time.monotonic()
                    if now - last_update >= 4:
                        last_update = now
                        if length:
                            percent = downloaded * 100 / length
                            await safe_edit(status, f"⬇️ Descargando vídeo directo: {percent:.1f}%")
                        else:
                            mb = downloaded / (1024 * 1024)
                            await safe_edit(status, f"⬇️ Descargando vídeo directo: {mb:.1f} MB")
    if downloaded == 0:
        raise RuntimeError("El servidor devolvió un archivo vacío.")
    return target


def prepare_video_metadata(video, folder):
    """Create a Telegram thumbnail and read duration/dimensions with FFmpeg."""
    video = Path(video)
    thumbnail = Path(folder) / "thumbnail.jpg"
    ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()
    command = [
        ffmpeg, "-hide_banner", "-loglevel", "info", "-ss", "1",
        "-i", str(video), "-frames:v", "1", "-vf", "scale=320:-2",
        "-q:v", "4", "-y", str(thumbnail),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=90)
    diagnostic = (result.stderr or "") + (result.stdout or "")
    duration_match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", diagnostic)
    duration = 0
    if duration_match:
        hours, minutes, seconds = duration_match.groups()
        duration = int(round(int(hours) * 3600 + int(minutes) * 60 + float(seconds)))
    size_match = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", diagnostic, re.S)
    width, height = (int(size_match.group(1)), int(size_match.group(2))) if size_match else (None, None)
    if not thumbnail.exists() or thumbnail.stat().st_size == 0:
        retry = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-i", str(video),
            "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "4", "-y", str(thumbnail),
        ]
        subprocess.run(retry, capture_output=True, text=True, timeout=90)
    return thumbnail if thumbnail.exists() and thumbnail.stat().st_size else None, duration, width, height


async def run_download(message, url, status):
    key = user_key(message)
    folder = tempfile.mkdtemp(prefix="universalbot_anime_")
    try:
        await safe_edit(status, "🔎 Revisando el enlace y buscando el vídeo…")
        await validate_url(url)
        source_type = resolve_source(url)
        if source_type in {"wikimedia", "archive"}:
            await safe_edit(status, "🔎 Buscando el archivo público en la biblioteca…")
            resolved_url = await resolve_public_video_url(url)
            if not resolved_url:
                raise RuntimeError("No se pudo resolver el vídeo público de esa página.")
            # Validate the final host too, not only the submitted page URL.
            await validate_url(resolved_url)
            video = await download_direct_video(resolved_url, folder, status)
        elif source_type == "direct":
            video = await download_direct_video(url, folder, status)
        else:
            loop = asyncio.get_running_loop()
            try:
                video = await asyncio.to_thread(download_video, url, folder, loop, status)
            except Exception as extractor_error:
                error_text = str(extractor_error).lower()
                video = None

                # OK.ru sometimes serves its player through the public embed URL
                # even when the regular video page cannot expose player metadata.
                parsed_url = urlsplit(url)
                host = (parsed_url.hostname or "").lower()
                ok_match = re.search(r"/video/(\d+)", parsed_url.path)
                is_ok_host = host == "ok.ru" or host.endswith(".ok.ru") or host == "odnoklassniki.ru" or host.endswith(".odnoklassniki.ru")
                player_error = "extract player" in error_text or "extraer el reproductor" in error_text
                if is_ok_host and ok_match and player_error:
                    embed_url = f"https://ok.ru/videoembed/{ok_match.group(1)}"
                    try:
                        await safe_edit(status, "🔁 La página principal de OK.ru falló. Probando su reproductor público alternativo…")
                        video = await asyncio.to_thread(download_video, embed_url, folder, loop, status)
                    except Exception as embed_error:
                        log.warning("Falló también la ruta pública de inserción de OK.ru: %s", embed_error)

                if video is None:
                    manual_url = None
                    if "403" in error_text or "cloudflare" in error_text or "captcha" in error_text:
                        manual_url = await try_manual_verification(message, url, status)
                    if manual_url:
                        await validate_url(manual_url)
                        video = await download_direct_video(manual_url, folder, status)
                    else:
                        try:
                            video = await download_direct_video(url, folder, status)
                        except Exception:
                            raise extractor_error
        await safe_edit(status, "🛠️ Preparando miniatura y duración…")
        try:
            thumbnail, duration, width, height = await asyncio.to_thread(
                prepare_video_metadata, video, folder
            )
        except Exception:
            log.exception("No se pudo generar la miniatura o leer los metadatos del vídeo")
            thumbnail, duration, width, height = None, 0, None, None
        await safe_edit(status, "✅ Descarga terminada. Enviando el vídeo a Telegram…")
        await asyncio.wait_for(
            message.reply_video(
                str(video),
                caption=f"🎬 {html.escape(video.stem[:900])}",
                duration=duration or None,
                width=width or None,
                height=height or None,
                thumb=str(thumbnail) if thumbnail else None,
                supports_streaming=True,
            ),
            timeout=SEND_TIMEOUT,
        )
        await safe_edit(status, "✅ Vídeo enviado correctamente.")
    except asyncio.TimeoutError:
        await safe_edit(status, "⌛ Se agotó el tiempo de espera. Prueba con otro enlace o una calidad menor.")
    except Exception as exc:
        log.exception("Error descargando enlace para %s", key)
        detail = str(exc).strip() or "Error desconocido."
        await safe_edit(status, "❌ No se pudo descargar ese enlace.\n" + html.escape(detail[:1200]))
    finally:
        shutil.rmtree(folder, ignore_errors=True)
        active_jobs.pop(key, None)


async def start(_, message):
    await message.reply_text(
        "🍥 **Bot descargador de vídeo**\n\n"
        "Envíame el enlace de un episodio o vídeo de una página compatible y trataré de descargarlo "
        "para enviártelo aquí como vídeo.\n\n"
        "Usa /ayuda para ver cómo funciona."
    )


async def help_cmd(_, message):
    await message.reply_text(
        "📥 **Cómo usarlo**\n\n"
        "1. Copia el enlace de un episodio o vídeo de una página compatible.\n"
        "2. Pega el enlace aquí en el chat.\n"
        "3. Espera mientras se descarga y se prepara el archivo.\n"
        "4. El bot te lo enviará como vídeo.\n\n"
        f"Límite configurado: {MAX_FILE_SIZE_MB} MB por vídeo.\n\n"
        "Comandos: /start, /ayuda, /cancelar.\n\n"
        "⚠️ No todas las páginas son compatibles. No descarga contenido protegido con DRM, "
        "ni evita inicios de sesión, suscripciones o controles de acceso. Usa enlaces cuyo "
        "contenido tengas derecho a descargar."
    )


async def cancel_cmd(_, message):
    key = user_key(message)
    task = active_jobs.get(key)
    if task and not task.done():
        await message.reply_text("⏳ La descarga ya está en marcha. Por seguridad, espera a que termine antes de iniciar otra.")
    else:
        await message.reply_text("No tienes ninguna descarga activa.")


async def link_handler(_, message):
    text = (message.text or "").strip()
    match = re.search(r"https?://\S+", text)
    if not match:
        return
    url = match.group(0).rstrip(").,;]}>")
    key = user_key(message)
    current = active_jobs.get(key)
    if current and not current.done():
        return await message.reply_text("⏳ Ya tienes una descarga en curso. Espera a que termine o usa /cancelar.")
    status = await message.reply_text("🔎 Recibí el enlace. Preparando la descarga…")
    task = asyncio.create_task(run_download(message, url, status))
    active_jobs[key] = task


async def health(_):
    return web.json_response({"status": "ok", "service": "Universalbot anime downloader"})


async def keep_service_awake():
    """Send an external HTTP request periodically so Render Free sees inbound traffic."""
    url = os.getenv("KEEPALIVE_URL", "https://universalbot-gjlx.onrender.com/").strip()
    interval = max(300, int(os.getenv("KEEPALIVE_INTERVAL_SECONDS", "600")))
    timeout = aiohttp.ClientTimeout(total=30)
    await asyncio.sleep(60)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        while True:
            try:
                async with session.get(url, allow_redirects=True) as response:
                    log.info("Keep-alive request to %s returned HTTP %s", url, response.status)
            except Exception:
                log.exception("Keep-alive request failed")
            await asyncio.sleep(interval)


async def main():
    global bot
    # Create Pyrogram inside the active asyncio loop to keep its dispatcher
    # bound to the same loop throughout startup and shutdown.
    bot = Client("universalbot", api_id=API_ID, api_hash=API_HASH, bot_token=TOKEN, max_concurrent_transmissions=4)
    bot.add_handler(MessageHandler(start, filters.command("start")))
    bot.add_handler(MessageHandler(help_cmd, filters.command(["ayuda", "help"])))
    bot.add_handler(MessageHandler(cancel_cmd, filters.command("cancelar")))
    bot.add_handler(MessageHandler(
        link_handler,
        filters.text & ~filters.command(["start", "ayuda", "help", "cancelar"]),
    ))
    log.info("Iniciando cliente de Telegram…")
    await bot.start()
    log.info("Cliente de Telegram conectado correctamente.")
    await bot.set_bot_commands([
        BotCommand("start", "Iniciar el bot"),
        BotCommand("ayuda", "Cómo descargar"),
        BotCommand("cancelar", "Cancelar la descarga"),
    ])
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "10000")))
    await site.start()
    log.info("Universalbot anime downloader iniciado.")
    keepalive_task = asyncio.create_task(keep_service_awake())
    try:
        await idle()
    finally:
        keepalive_task.cancel()
        await asyncio.gather(keepalive_task, return_exceptions=True)
        for task in list(active_jobs.values()):
            task.cancel()
        await bot.stop()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
