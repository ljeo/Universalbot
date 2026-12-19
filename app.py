import asyncio, html, logging, mimetypes, os, re, shutil, subprocess, tempfile, threading, time, zipfile

# Pyrogram 2.0 expects a current event loop during import (Python 3.14 no longer creates one automatically).
asyncio.set_event_loop(asyncio.new_event_loop())
from pathlib import Path
from urllib.parse import unquote, urlparse
import aiohttp, requests, rarfile, user_agent
from aiohttp import web
from bs4 import BeautifulSoup
from pyrogram import Client, filters, idle
from pyrogram.types import Message, BotCommand

logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"), format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("Universalbot")
TOKEN=os.getenv("BOT_TOKEN","").strip()
API_ID=int(os.getenv("API_ID","0") or 0)
API_HASH=os.getenv("API_HASH","").strip()
LIMIT_MB=max(1,int(os.getenv("MAX_FILE_SIZE_MB","4096")))
LIMIT=LIMIT_MB*1024*1024
SEND_TIMEOUT_SECONDS=max(60,int(os.getenv("SEND_TIMEOUT_SECONDS","1200")))
EXTRACT_LIMIT=min(LIMIT*2,8*1024**3)
OWNER=int(os.getenv("OWNER_ID","0") or 0)
if not OWNER:
    ids=[x.strip() for x in os.getenv("ALLOWED_USERS","").split(",") if x.strip().isdigit()]
    OWNER=int(ids[0]) if ids else 0
if not TOKEN or not API_ID or not API_HASH: raise RuntimeError("Configura BOT_TOKEN, API_ID y API_HASH.")
bot=Client("universalbot",api_id=API_ID,api_hash=API_HASH,bot_token=TOKEN)
locks={}
welcome=None
WELCOME_DIR=Path("welcome_media")
WELCOME_DIR.mkdir(parents=True, exist_ok=True)
progress_times={}
progress_lock=threading.Lock()
URL_RE=re.compile(r"https?://[^\s<>]+",re.I)

def clean_name(value):
    name=Path(unquote(str(value or "archivo")).replace("\\","/")).name
    return (re.sub(r"[^\w.() -]+","_",name,flags=re.UNICODE).strip(" .")[:180] or "archivo")

def guard(size):
    if size and size>LIMIT: raise ValueError(f"Archivo mayor al límite configurado ({LIMIT_MB} MB).")

async def _edit_progress_message(msg,text):
    try:
        await msg.edit_text(text)
    except Exception:
        log.debug("No se pudo actualizar el progreso",exc_info=True)

def update_progress(loop,msg,done,total):
    key=(msg.chat.id,msg.id); now=time.monotonic()
    with progress_lock:
        if now-progress_times.get(key,0)<4: return
        progress_times[key]=now
    text=f"⬇️ Descargando {min(100,int(done*100/total))}% ({done//1048576}/{total//1048576} MB)" if total else f"⬇️ Descargando {done//1048576} MB"
    try:
        asyncio.run_coroutine_threadsafe(_edit_progress_message(msg,text),loop)
    except Exception:
        log.debug("No se pudo programar la actualización del progreso",exc_info=True)

def resolve_drive(url, session):
    host=(urlparse(url).hostname or "").lower()
    if host not in ("drive.google.com","docs.google.com"):
        return url
    match=re.search(r"/file/d/([\w-]+)|/uc\?.*?[?&]id=([\w-]+)|[?&]id=([\w-]+)",url)
    if not match:
        raise RuntimeError("Solo se admiten archivos individuales públicos de Google Drive, no carpetas.")
    file_id=next((x for x in match.groups() if x),None)
    if not file_id:
        raise RuntimeError("No pude identificar el archivo de Google Drive.")
    response=session.get("https://drive.usercontent.google.com/download",
                         params={"id":file_id,"export":"download"},stream=True,timeout=(25,60))
    if response.status_code>=400:
        response.raise_for_status()
    content_type=response.headers.get("Content-Type","").lower()
    if "text/html" in content_type:
        body=response.text
        soup=BeautifulSoup(body,"html.parser")
        form=soup.find("form")
        if not form:
            response.close()
            raise RuntimeError("Google Drive requiere permisos o no permitió descargar el archivo.")
        action=form.get("action") or "https://drive.usercontent.google.com/download"
        params={x.get("name"):x.get("value","") for x in form.select("input[type=hidden][name]")}
        response.close()
        response=session.get(action,params=params,stream=True,timeout=(25,60))
        response.raise_for_status()
    return response


def http_download(url,folder,progress):
    session=requests.Session()
    session.headers["User-Agent"]=user_agent.generate_user_agent()
    parsed=urlparse(url)
    if parsed.scheme not in ("http","https"):
        raise ValueError("Enlace HTTP/HTTPS no válido.")
    host=(parsed.hostname or "").lower()
    response=None
    try:
        if "mediafire.com" in host:
            # Método del módulo pydownloader/mediafire.py de Pyro.DL:
            # reconstruye la página canónica por ID, evitando el redirect
            # de enlaces compartidos hacia /file?action=check.
            mediafire_parts=[part for part in parsed.path.split("/") if part]
            file_match=re.search(r"/file/([^/?#]+)",parsed.path)
            if file_match:
                file_id=file_match.group(1)
            elif host.startswith("download") and len(mediafire_parts)>=2:
                file_id=mediafire_parts[1]
            else:
                raise RuntimeError("No pude identificar el ID del archivo de MediaFire.")
            page=session.get(f"https://www.mediafire.com/file/{file_id}/",timeout=(20,40))
            page.raise_for_status()
            button=BeautifulSoup(page.text,"html.parser").select_one("#downloadButton")
            if not button or not button.get("href"):
                raise RuntimeError("MediaFire no mostró un enlace público de descarga para ese archivo.")
            url=button["href"]
        if "drive.google.com" in host or "docs.google.com" in host:
            response=resolve_drive(url,session)
        else:
            response=session.get(url,stream=True,allow_redirects=True,timeout=(25,60))
            response.raise_for_status()
        size=int(response.headers.get("Content-Length","0") or 0)
        guard(size)
        content_type=response.headers.get("Content-Type","").lower()
        if "text/html" in content_type:
            raise RuntimeError("El enlace devolvió una página web, no un archivo descargable.")
        disposition=response.headers.get("Content-Disposition","")
        filename_match=re.search(r"filename\*?=(?:UTF-8'')?[\"']?([^;\"']+)",disposition,re.I)
        raw_name=unquote(filename_match.group(1)) if filename_match else Path(urlparse(response.url).path).name
        filename=clean_name(raw_name or "archivo")
        if not Path(filename).suffix:
            filename+=mimetypes.guess_extension(content_type.split(";")[0]) or ".bin"
        target=Path(folder)/filename
        downloaded=0
        last_report=time.monotonic()
        with target.open("wb") as output:
            for chunk in response.iter_content(chunk_size=256*1024):
                if not chunk:
                    continue
                downloaded+=len(chunk)
                guard(downloaded)
                output.write(chunk)
                now=time.monotonic()
                if progress and now-last_report>=1:
                    progress(downloaded,size)
                    last_report=now
        if progress:
            progress(downloaded,size)
        if downloaded==0:
            raise RuntimeError("El servidor no entregó ningún dato.")
        return target
    finally:
        if response is not None:
            response.close()
        session.close()

def safe_member(name):
    p=Path(name.replace("\\","/"))
    if p.is_absolute() or ".." in p.parts or (p.parts and ":" in p.parts[0]): raise ValueError("Ruta no segura dentro del comprimido.")
    return p

def extract_archive(archive,folder,password):
    dest=Path(folder)/"extraido"; dest.mkdir(exist_ok=True); total=0; output=[]
    if archive.suffix.lower()==".zip":
        with zipfile.ZipFile(archive) as z:
            infos=z.infolist()
            if len(infos)>500: raise ValueError("ZIP con demasiados archivos.")
            for i in infos:
                safe_member(i.filename)
                if ((i.external_attr>>16)&0o170000)==0o120000: raise ValueError("No se permiten enlaces simbólicos.")
                total+=i.file_size
                if total>EXTRACT_LIMIT: raise ValueError("Contenido descomprimido demasiado grande.")
            for i in infos:
                if i.is_dir(): continue
                try: z.extract(i,dest,pwd=password.encode() if password else None)
                except RuntimeError as e: raise ValueError("Contraseña ZIP incorrecta o necesaria.") from e
                p=dest/safe_member(i.filename)
                if p.is_file(): output.append(p)
    elif archive.suffix.lower()==".rar":
        with rarfile.RarFile(archive) as z:
            infos=z.infolist()
            if len(infos)>500: raise ValueError("RAR con demasiados archivos.")
            for i in infos:
                safe_member(i.filename)
                if getattr(i,"is_symlink",lambda:False)(): raise ValueError("No se permiten enlaces simbólicos en RAR.")
                total+=i.file_size
                if total>EXTRACT_LIMIT: raise ValueError("Contenido descomprimido demasiado grande.")
            for i in infos:
                if i.isdir(): continue
                try: z.extract(i,path=dest,pwd=password)
                except rarfile.RarWrongPassword as e: raise ValueError("Contraseña RAR incorrecta.") from e
                p=dest/safe_member(i.filename)
                if p.is_file(): output.append(p)
    return output

def get_video_metadata(path):
    """Obtiene duración/dimensiones y crea una miniatura JPEG compatible con Telegram."""
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height:format=duration",
         "-of", "json", str(path)],
        capture_output=True, text=True, timeout=30
    )
    if probe.returncode != 0:
        raise RuntimeError("No se pudieron leer los metadatos del vídeo con ffprobe.")
    import json
    data = json.loads(probe.stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        raise RuntimeError("El archivo no contiene una pista de vídeo válida.")
    width = int(streams[0].get("width") or 0)
    height = int(streams[0].get("height") or 0)
    duration = max(1, int(float((data.get("format") or {}).get("duration") or 0)))
    if not width or not height:
        raise RuntimeError("El vídeo no tiene dimensiones válidas.")
    thumb = path.with_name(path.stem + "_thumb.jpg")
    seek = max(0, min(duration - 1, 1))
    result = subprocess.run(
        ["ffmpeg", "-y", "-ss", str(seek), "-i", str(path),
         "-frames:v", "1", "-vf", "scale=320:320:force_original_aspect_ratio=decrease",
         "-q:v", "5", str(thumb)],
        capture_output=True, timeout=45
    )
    if result.returncode != 0 or not thumb.exists() or thumb.stat().st_size == 0:
        thumb.unlink(missing_ok=True)
        raise RuntimeError("No se pudo generar la miniatura del vídeo.")
    if thumb.stat().st_size > 200 * 1024:
        thumb.unlink(missing_ok=True)
        raise RuntimeError("La miniatura generada supera el límite de Telegram.")
    return duration, width, height, thumb


async def send_file(message,path,status):
    p=Path(path); mime=mimetypes.guess_type(p.name)[0] or ""
    last_report=0.0
    async def upload_progress(current,total):
        nonlocal last_report
        now=time.monotonic()
        if now-last_report<8 and current<total:
            return
        last_report=now
        percent=min(100,int(current*100/total)) if total else 0
        text=f"📤 Enviando a Telegram: {percent}% ({current//1048576}/{(total or 0)//1048576} MB)"
        try:
            await status.edit_text(text)
        except Exception:
            log.debug("No se pudo actualizar el progreso de envío",exc_info=True)
    async def send():
        if mime.startswith("video/") and p.stat().st_size<2*1024**3:
            duration, width, height, thumb = await asyncio.to_thread(get_video_metadata, p)
            try:
                return await message.reply_video(
                    str(p), caption=html.escape(p.name), duration=duration,
                    width=width, height=height, thumb=str(thumb),
                    supports_streaming=True, progress=upload_progress
                )
            finally:
                thumb.unlink(missing_ok=True)
        return await message.reply_document(str(p),caption=html.escape(p.name),progress=upload_progress)
    try:
        await asyncio.wait_for(send(),timeout=SEND_TIMEOUT_SECONDS)
    except asyncio.TimeoutError as exc:
        raise TimeoutError(f"Telegram tardó demasiado en recibir el archivo. Se canceló el envío tras {SEND_TIMEOUT_SECONDS//60} minutos; inténtalo de nuevo.") from exc

@bot.on_message(filters.command("start"))
async def start(_,m):
    greeting="¡Hola! 👋\\nEnvíame un enlace de MediaFire, Google Drive o HTTP/HTTPS. Usa /help para más información."
    if welcome and Path(welcome).exists():
        try:
            if welcome.lower().endswith((".gif",".mp4")): await m.reply_animation(welcome,caption=greeting)
            else: await m.reply_photo(welcome,caption=greeting)
            return
        except Exception: log.exception("No se pudo enviar bienvenida multimedia")
    await m.reply_text(greeting)

@bot.on_message(filters.command("help"))
async def help_cmd(_,m):
    await m.reply_text("📥 Universalbot\\n\\nEnvía un enlace público de MediaFire, Google Drive o HTTP/HTTPS. Extrae ZIP/RAR. Para archivos con contraseña, escribe URL | contraseña.\\n\\nComandos: /start, /help, /id, /setwelcome, /clearwelcome. Descargas abiertas a todos; solo el propietario configura la bienvenida.")

@bot.on_message(filters.command("id"))
async def id_cmd(_,m):
    await m.reply_text(f"Tu ID: {m.from_user.id if m.from_user else m.chat.id}")

@bot.on_message(filters.command("setwelcome"))
async def setwelcome(_,m):
    global welcome
    if not OWNER or not m.from_user or m.from_user.id!=OWNER:
        return await m.reply_text("⛔ Comando reservado al propietario.")
    media=m.reply_to_message
    if not media or not (media.photo or media.animation or media.video):
        return await m.reply_text("Responde directamente a una foto, GIF o vídeo con /setwelcome.")
    try:
        for old_file in WELCOME_DIR.glob("welcome*"):
            old_file.unlink(missing_ok=True)
        saved=await bot.download_media(media,file_name=str(WELCOME_DIR / "welcome"))
        if not saved:
            return await m.reply_text("❌ No pude guardar el archivo de bienvenida.")
        welcome=saved
        await m.reply_text("✅ Bienvenida configurada. Se mostrará al usar /start.")
    except Exception:
        log.exception("No se pudo guardar la bienvenida")
        await m.reply_text("❌ Ocurrió un error al guardar la bienvenida.")

@bot.on_message(filters.command("clearwelcome"))
async def clearwelcome(_,m):
    global welcome
    if not OWNER or not m.from_user or m.from_user.id!=OWNER:
        return await m.reply_text("⛔ Comando reservado al propietario.")
    for old_file in WELCOME_DIR.glob("welcome*"):
        old_file.unlink(missing_ok=True)
    welcome=None
    await m.reply_text("✅ Bienvenida eliminada.")

@bot.on_message(filters.text & ~filters.command(["start","help","id","setwelcome","clearwelcome"]))
async def download(_,m):
    raw=(m.text or "").strip(); match=URL_RE.search(raw)
    if not match: return
    url=match.group(0).rstrip(".,);]}>"); password=raw.split("|",1)[1].strip() if "|" in raw else None
    uid=m.from_user.id if m.from_user else m.chat.id
    lock=locks.setdefault(uid,asyncio.Lock())
    if lock.locked(): return await m.reply_text("⏳ Ya tienes una descarga en curso.")
    async with lock:
        status=await m.reply_text("🔎 Preparando descarga…"); folder=tempfile.mkdtemp(prefix="universalbot_"); loop=asyncio.get_running_loop()
        try:
            def progress(done,total): update_progress(loop,status,done,total)
            await status.edit_text("⬇️ Descargando archivo…")
            path=await asyncio.to_thread(http_download,url,folder,progress)
            guard(path.stat().st_size)
            if path.suffix.lower() in (".zip",".rar"):
                await status.edit_text("📦 Extrayendo archivo…")
                items=await asyncio.to_thread(extract_archive,path,folder,password)
                if not items: await status.edit_text("El comprimido no contiene archivos.")
                else:
                    await status.edit_text(f"✅ Extracción lista: {len(items)} archivo(s). Enviando…")
                    for item in items:
                        if item.stat().st_size<=LIMIT: await send_file(m,item,status)
            else:
                await status.edit_text("✅ Descarga lista. Enviando…"); await send_file(m,path,status)
            await status.delete()
        except Exception as e:
            log.exception("Fallo de descarga o envío para %s",uid)
            detail=str(e) or e.__class__.__name__
            try:
                await status.edit_text("❌ No se pudo completar la descarga/envío.\\n"+html.escape(detail[:1200]))
            except Exception:
                log.exception("No se pudo mostrar el error al usuario")
        finally:
            shutil.rmtree(folder,ignore_errors=True)
            with progress_lock: progress_times.pop((status.chat.id,status.id),None)

async def health_server():
    async def health(_): return web.Response(text="Universalbot is running")
    application=web.Application(); application.router.add_get("/",health)
    runner=web.AppRunner(application); await runner.setup()
    await web.TCPSite(runner,"0.0.0.0",int(os.getenv("PORT","10000"))).start()
    return runner

async def main():
    runner=None
    bot_started=False
    try:
        # Iniciar Telegram antes del servidor HTTP: si Telegram falla al arrancar,
        # no dejamos un servidor aiohttp abierto ni intentamos detener un cliente apagado.
        await bot.start()
        bot_started=True
        runner=await health_server()
        await bot.set_bot_commands([
            BotCommand("start", "Iniciar el bot"),
            BotCommand("help", "Ver ayuda y funciones"),
            BotCommand("id", "Mostrar tu ID de Telegram"),
            BotCommand("setwelcome", "Configurar bienvenida (solo propietario)"),
            BotCommand("clearwelcome", "Eliminar bienvenida (solo propietario)")
        ])
        log.info("Universalbot iniciado. OWNER_ID=%s", OWNER if OWNER else "NO CONFIGURADO")
        await idle()
    finally:
        # Limpieza independiente: un error al cerrar Telegram no debe impedir
        # cerrar aiohttp ni ocultar la causa original del apagado.
        if bot_started:
            try:
                if bot.is_connected:
                    await bot.stop()
            except Exception:
                log.exception("Error al detener el cliente de Telegram")
        if runner is not None:
            try:
                await runner.cleanup()
            except Exception:
                log.exception("Error al cerrar el servidor HTTP")

if __name__=="__main__":
    loop=asyncio.get_event_loop()
    try:
        loop.run_until_complete(main())
    finally:
        loop.close()
