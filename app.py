import asyncio
import html
import ipaddress
import logging
import os
import re
import shutil
import socket
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

from aiohttp import web
from pyrogram import Client, filters, idle
from pyrogram.types import BotCommand
from pyrogram.handlers import MessageHandler
from yt_dlp import YoutubeDL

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
        if item.is_file() and item.suffix.lower() not in {".part", ".ytdl", ".json"}
        and item.stat().st_size > 0
    ]
    if not candidates:
        raise RuntimeError("La página no entregó ningún archivo de vídeo compatible.")
    result = max(candidates, key=lambda item: item.stat().st_size)
    if result.stat().st_size > MAX_FILE_SIZE:
        raise RuntimeError(f"El vídeo final supera el límite de {MAX_FILE_SIZE_MB} MB.")
    return result


async def run_download(message, url, status):
    key = user_key(message)
    folder = tempfile.mkdtemp(prefix="universalbot_anime_")
    try:
        await safe_edit(status, "🔎 Revisando el enlace y buscando el vídeo…")
        await validate_url(url)
        loop = asyncio.get_running_loop()
        video = await asyncio.to_thread(download_video, url, folder, loop, status)
        await safe_edit(status, "✅ Descarga terminada. Enviando el vídeo a Telegram…")
        await asyncio.wait_for(
            message.reply_video(
                str(video),
                caption=f"🎬 {html.escape(video.stem[:900])}",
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
        "🍥 **Bot descargador de anime y vídeo**\n\n"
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


async def main():
    global bot
    # Create Pyrogram inside the active asyncio loop to keep its dispatcher
    # bound to the same loop throughout startup and shutdown.
    bot = Client("universalbot", api_id=API_ID, api_hash=API_HASH, bot_token=TOKEN)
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
    try:
        await idle()
    finally:
        for task in list(active_jobs.values()):
            task.cancel()
        await bot.stop()
        await runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
