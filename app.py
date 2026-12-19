import asyncio
import html
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from aiohttp import web
from pyrogram import Client, filters, idle
from pyrogram.types import BotCommand

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(message)s",
)
log = logging.getLogger("Universalbot")

TOKEN = os.getenv("BOT_TOKEN", "").strip()
API_ID = int(os.getenv("API_ID", "0") or 0)
API_HASH = os.getenv("API_HASH", "").strip()
MAX_FILE_SIZE_MB = max(1, int(os.getenv("MAX_FILE_SIZE_MB", "4096")))
MAX_TOTAL_SIZE = MAX_FILE_SIZE_MB * 1024 * 1024
MAX_PARTS = max(2, min(30, int(os.getenv("MAX_PARTS", "20"))))
SEND_TIMEOUT = max(60, int(os.getenv("SEND_TIMEOUT_SECONDS", "1200")))
STAGING_TTL = max(600, int(os.getenv("STAGING_TTL_SECONDS", "21600")))

if not TOKEN or not API_ID or not API_HASH:
    raise RuntimeError("Configura BOT_TOKEN, API_ID y API_HASH.")

bot = Client("universalbot", api_id=API_ID, api_hash=API_HASH, bot_token=TOKEN)
sessions = {}
session_locks = {}


def session_key(message):
    return (message.chat.id, message.from_user.id if message.from_user else message.chat.id)


def natural_key(value):
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", value)]


def video_from_message(message):
    if message.video:
        return message.video
    if message.document and (message.document.mime_type or "").lower().startswith("video/"):
        return message.document
    return None


async def get_session(key):
    session = sessions.get(key)
    if session and time.monotonic() - session["updated"] > STAGING_TTL:
        shutil.rmtree(session["folder"], ignore_errors=True)
        sessions.pop(key, None)
        session = None
    if session is None:
        folder = tempfile.mkdtemp(prefix="universalbot_merge_")
        session = {"folder": folder, "parts": [], "updated": time.monotonic()}
        sessions[key] = session
    return session


async def send_video(message, path, status):
    path = Path(path)
    probe = await asyncio.to_thread(
        subprocess.run,
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height:format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=30,
    )
    if probe.returncode:
        raise RuntimeError("FFprobe no pudo leer el vídeo resultante.")
    data = json.loads(probe.stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        raise RuntimeError("El resultado no contiene una pista de vídeo.")
    width = int(streams[0].get("width") or 0)
    height = int(streams[0].get("height") or 0)
    duration = max(1, int(float((data.get("format") or {}).get("duration") or 0)))
    thumb = path.with_name("merged_thumb.jpg")
    result = await asyncio.to_thread(
        subprocess.run,
        ["ffmpeg", "-y", "-ss", str(min(1, duration - 1)), "-i", str(path),
         "-frames:v", "1", "-vf", "scale=320:320:force_original_aspect_ratio=decrease",
         "-q:v", "5", str(thumb)],
        capture_output=True, timeout=45,
    )
    if result.returncode or not thumb.exists() or thumb.stat().st_size > 200 * 1024:
        thumb.unlink(missing_ok=True)
        raise RuntimeError("No se pudo crear una miniatura compatible.")
    try:
        async def progress(current, total):
            if total:
                try:
                    await status.edit_text(
                        f"📤 Enviando vídeo unido: {min(100, int(current * 100 / total))}%"
                    )
                except Exception:
                    pass

        await asyncio.wait_for(
            message.reply_video(
                str(path), caption="🎬 Vídeo unido correctamente",
                duration=duration, width=width, height=height,
                thumb=str(thumb), supports_streaming=True, progress=progress,
            ),
            timeout=SEND_TIMEOUT,
        )
    except asyncio.TimeoutError as exc:
        raise TimeoutError("Telegram tardó demasiado en recibir el vídeo.") from exc
    finally:
        thumb.unlink(missing_ok=True)


def merge_parts(parts, folder):
    folder = Path(folder)
    ordered = sorted(parts, key=lambda item: natural_key(item["name"]))
    listing = folder / "concat_list.txt"
    output = folder / "video_unido.mp4"
    lines = []
    for item in ordered:
        # Los nombres locales son generados por el bot, no por el usuario.
        local = Path(item["path"]).resolve()
        escaped = str(local).replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")

    command = [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
        "-f", "concat", "-safe", "0", "-i", str(listing),
        "-c", "copy", "-movflags", "+faststart", str(output),
    ]
    result = subprocess.run(command, capture_output=True, text=True, timeout=7200)
    if result.returncode or not output.exists() or output.stat().st_size == 0:
        output.unlink(missing_ok=True)
        # Si los segmentos tienen pequeñas diferencias de codificación,
        # se intenta una segunda pasada normalizando vídeo y audio.
        fallback = [
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "concat", "-safe", "0", "-i", str(listing),
            "-map", "0:v:0", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
            str(output),
        ]
        result = subprocess.run(fallback, capture_output=True, text=True, timeout=14400)
    if result.returncode or not output.exists() or output.stat().st_size == 0:
        detail = (result.stderr or "FFmpeg no pudo unir los segmentos.")[-1200:]
        raise RuntimeError(detail)
    return output


@bot.on_message(filters.command("start"))
async def start(_, message):
    await message.reply_text(
        "¡Hola! 🎬\n\nEnvíame las partes de un vídeo como archivos de vídeo. "
        "Cuando termines, escribe /unir y las combinaré en un solo MP4.\n\n"
        "Usa /estado para ver las partes recibidas o /cancelar para borrarlas."
    )


@bot.on_message(filters.command("help"))
async def help_cmd(_, message):
    await message.reply_text(
        "🎬 **Bot para unir partes de vídeo**\n\n"
        "1. Envíame todas las partes del mismo vídeo como mensajes de vídeo "
        "(también acepta documentos con formato de vídeo).\n"
        "2. Envíalas en el orden correcto o usa nombres como pelicula.part1, "
        "pelicula.part2, etc.\n"
        "3. Escribe /unir. El bot las ordenará por nombre y generará un MP4.\n\n"
        f"Máximo: {MAX_PARTS} partes y {MAX_FILE_SIZE_MB} MB en total.\n"
        "Comandos: /start, /help, /estado, /unir, /cancelar."
    )


@bot.on_message(filters.command("id"))
async def id_cmd(_, message):
    await message.reply_text(
        f"Tu ID: {message.from_user.id if message.from_user else message.chat.id}"
    )


@bot.on_message(filters.command("estado"))
async def status_cmd(_, message):
    key = session_key(message)
    session = sessions.get(key)
    if not session or not session["parts"]:
        return await message.reply_text("Todavía no has enviado partes.")
    total = sum(item["size"] for item in session["parts"])
    names = "\n".join(
        f"{i}. {html.escape(item['name'])}"
        for i, item in enumerate(sorted(session["parts"], key=lambda x: natural_key(x["name"])), 1)
    )
    await message.reply_text(
        f"📼 Partes recibidas: {len(session['parts'])}/{MAX_PARTS}\n"
        f"📦 Tamaño total: {total / 1024 / 1024:.1f} MB\n\n{names}"
    )


@bot.on_message(filters.command("cancelar"))
async def cancel_cmd(_, message):
    key = session_key(message)
    session = sessions.pop(key, None)
    if session:
        shutil.rmtree(session["folder"], ignore_errors=True)
        await message.reply_text("🗑️ Partes temporales eliminadas.")
    else:
        await message.reply_text("No tienes partes guardadas.")


@bot.on_message(filters.command("unir"))
async def merge_cmd(_, message):
    key = session_key(message)
    lock = session_locks.setdefault(key, asyncio.Lock())
    if lock.locked():
        return await message.reply_text("⏳ Ya hay una unión en curso.")
    async with lock:
        session = sessions.get(key)
        if not session or len(session["parts"]) < 2:
            return await message.reply_text(
                "Necesito al menos 2 partes. Envíame los vídeos y después escribe /unir."
            )
        status = await message.reply_text("🧩 Preparando las partes…")
        folder = session["folder"]
        try:
            await status.edit_text("🎞️ Uniéndolas con FFmpeg…")
            output = await asyncio.to_thread(merge_parts, session["parts"], folder)
            if output.stat().st_size > MAX_TOTAL_SIZE:
                raise ValueError(
                    f"El vídeo final supera el límite configurado de {MAX_FILE_SIZE_MB} MB."
                )
            await status.edit_text("✅ Unión terminada. Enviando el vídeo…")
            await send_video(message, output, status)
            await status.edit_text("✅ Vídeo enviado.")
        except Exception as exc:
            log.exception("Error al unir vídeos para %s", key)
            try:
                await status.edit_text("❌ No se pudo unir el vídeo.\n" + html.escape(str(exc)[:1200]))
            except Exception:
                pass
        finally:
            sessions.pop(key, None)
            shutil.rmtree(folder, ignore_errors=True)


@bot.on_message(filters.video | filters.document)
async def receive_part(_, message):
    media = video_from_message(message)
    if not media:
        return
    key = session_key(message)
    lock = session_locks.setdefault(key, asyncio.Lock())
    if lock.locked():
        return await message.reply_text("⏳ Espera a que termine la operación actual.")
    async with lock:
        size = int(media.file_size or 0)
        if size > MAX_TOTAL_SIZE:
            return await message.reply_text(
                f"Este vídeo supera el límite de {MAX_FILE_SIZE_MB} MB."
            )
        session = await get_session(key)
        if len(session["parts"]) >= MAX_PARTS:
            return await message.reply_text(f"Has alcanzado el máximo de {MAX_PARTS} partes.")
        current_size = sum(item["size"] for item in session["parts"])
        if current_size + size > MAX_TOTAL_SIZE:
            return await message.reply_text(
                f"El conjunto supera el límite de {MAX_FILE_SIZE_MB} MB."
            )
        original_name = getattr(media, "file_name", None) or f"parte_{len(session['parts']) + 1:03d}.mp4"
        suffix = Path(original_name).suffix.lower()
        if suffix not in {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".ts", ".mpeg", ".mpg"}:
            suffix = ".mp4"
        destination = Path(session["folder"]) / f"segment_{len(session['parts']) + 1:03d}{suffix}"
        status = await message.reply_text("⬇️ Guardando parte…")
        try:
            saved = await bot.download_media(message, file_name=str(destination))
            if not saved or not Path(saved).exists():
                raise RuntimeError("Telegram no entregó el archivo descargado.")
            actual_size = Path(saved).stat().st_size
            if current_size + actual_size > MAX_TOTAL_SIZE:
                Path(saved).unlink(missing_ok=True)
                raise ValueError(f"El conjunto supera el límite de {MAX_FILE_SIZE_MB} MB.")
            session["parts"].append({
                "name": original_name,
                "path": str(Path(saved)),
                "size": actual_size,
            })
            session["updated"] = time.monotonic()
            await status.edit_text(
                f"✅ Parte guardada ({len(session['parts'])}/{MAX_PARTS}). "
                "Envía la siguiente o escribe /unir."
            )
        except Exception as exc:
            log.exception("No se pudo guardar una parte")
            await status.edit_text("❌ No pude guardar esta parte: " + html.escape(str(exc)[:800]))


async def health_server():
    async def health(_):
        return web.Response(text="Universalbot merge service is running")
    app = web.Application()
    app.router.add_get("/", health)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", int(os.getenv("PORT", "10000"))).start()
    return runner


async def main():
    runner = None
    started = False
    try:
        await bot.start()
        started = True
        runner = await health_server()
        await bot.set_bot_commands([
            BotCommand("start", "Iniciar el bot"),
            BotCommand("help", "Cómo unir vídeos"),
            BotCommand("estado", "Ver partes recibidas"),
            BotCommand("unir", "Unir las partes en un vídeo"),
            BotCommand("cancelar", "Borrar las partes recibidas"),
            BotCommand("id", "Mostrar tu ID de Telegram"),
        ])
        log.info("Universalbot de unión de vídeos iniciado")
        await idle()
    finally:
        if started and bot.is_connected:
            await bot.stop()
        if runner:
            await runner.cleanup()


if __name__ == "__main__":
    loop = asyncio.get_event_loop()
    try:
        loop.run_until_complete(main())
    finally:
        loop.close()
