import asyncio, html, logging, mimetypes, os, re, shutil, tempfile, threading, time, zipfile

# Pyrogram 2.0 expects a current event loop during import (Python 3.14 no longer creates one automatically).
asyncio.set_event_loop(asyncio.new_event_loop())
from pathlib import Path
from urllib.parse import unquote, urlparse
import aiohttp, requests, rarfile
from aiohttp import web
from bs4 import BeautifulSoup
from pyrogram import Client, filters, idle
from pyrogram.types import Message
from yt_dlp import YoutubeDL

logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"), format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("Universalbot")
TOKEN=os.getenv("BOT_TOKEN","").strip()
API_ID=int(os.getenv("API_ID","0") or 0)
API_HASH=os.getenv("API_HASH","").strip()
LIMIT_MB=max(1,int(os.getenv("MAX_FILE_SIZE_MB","4096")))
LIMIT=LIMIT_MB*1024*1024
EXTRACT_LIMIT=min(LIMIT*2,8*1024**3)
OWNER=int(os.getenv("OWNER_ID","0") or 0)
if not OWNER:
    ids=[x.strip() for x in os.getenv("ALLOWED_USERS","").split(",") if x.strip().isdigit()]
    OWNER=int(ids[0]) if ids else 0
if not TOKEN or not API_ID or not API_HASH: raise RuntimeError("Configura BOT_TOKEN, API_ID y API_HASH.")
bot=Client("universalbot",api_id=API_ID,api_hash=API_HASH,bot_token=TOKEN)
locks={}
welcome=None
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

def http_download(url,folder,progress):
    s=requests.Session(); s.headers["User-Agent"]="Mozilla/5.0 Universalbot/1.0"
    if urlparse(url).scheme not in ("http","https"): raise ValueError("Enlace HTTP/HTTPS no válido.")
    host=(urlparse(url).hostname or "").lower()
    if "mediafire.com" in host:
        page=s.get(url,timeout=30); page.raise_for_status()
        button=BeautifulSoup(page.text,"html.parser").select_one("#downloadButton")
        if not button or not button.get("href"): raise RuntimeError("No encontré enlace público de descarga en MediaFire.")
        url=button["href"]
    if "drive.google.com" in (urlparse(url).hostname or ""):
        m=re.search(r"/file/d/([\w-]+)|[?&]id=([\w-]+)",url)
        if not m: raise RuntimeError("Solo se admiten archivos públicos de Drive, no carpetas.")
        fid=next(x for x in m.groups() if x)
        r=s.get("https://drive.usercontent.google.com/download",params={"id":fid,"export":"download"},stream=True,timeout=45); r.raise_for_status()
        if "text/html" in r.headers.get("Content-Type","").lower():
            form=BeautifulSoup(r.text,"html.parser").find("form")
            if not form: raise RuntimeError("Drive requiere permisos o no permitió descargar.")
            action=form.get("action") or "https://drive.usercontent.google.com/download"
            params={x.get("name"):x.get("value","") for x in form.select("input[type=hidden][name]")}
            r.close(); r=s.get(action,params=params,stream=True,timeout=45); r.raise_for_status()
    else:
        r=s.get(url,stream=True,allow_redirects=True,timeout=(25,60)); r.raise_for_status()
    size=int(r.headers.get("Content-Length","0") or 0); guard(size)
    disp=r.headers.get("Content-Disposition","")
    m=re.search(r'filename="?([^;"]+)',disp,re.I)
    filename=clean_name(m.group(1).strip('"') if m else Path(urlparse(r.url).path).name)
    if not Path(filename).suffix: filename+=mimetypes.guess_extension(r.headers.get("Content-Type","").split(";")[0]) or ".bin"
    target=Path(folder)/filename; count=0
    with target.open("wb") as out:
        for chunk in r.iter_content(256*1024):
            if chunk:
                count+=len(chunk); guard(count); out.write(chunk)
                if progress: progress(count,size)
    r.close(); return target

def youtube_download(url,folder,progress):
    cookies=os.getenv("YOUTUBE_COOKIES","").strip(); cookie_file=None
    if cookies:
        cookie_file=Path(folder)/"cookies.txt"; cookie_file.write_text(cookies,encoding="utf-8")
        try: cookie_file.chmod(0o600)
        except OSError: pass
    def hook(d):
        if d.get("status")=="downloading" and progress: progress(d.get("downloaded_bytes",0),d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
    opts={"outtmpl":str(Path(folder)/"%(title).140B [%(id)s].%(ext)s"),"format":"bestvideo*+bestaudio/best","merge_output_format":"mp4","noplaylist":True,"max_filesize":LIMIT,"quiet":True,"no_warnings":True,"progress_hooks":[hook],"retries":3,"fragment_retries":3,"socket_timeout":30}
    if cookie_file: opts["cookiefile"]=str(cookie_file)
    with YoutubeDL(opts) as ydl:
        info=ydl.extract_info(url,download=True)
        for item in info.get("requested_downloads") or []:
            p=item.get("filepath")
            if p and Path(p).exists(): return Path(p)
        p=Path(ydl.prepare_filename(info))
        if p.exists(): return p
        if p.with_suffix(".mp4").exists(): return p.with_suffix(".mp4")
        files=[x for x in Path(folder).iterdir() if x.is_file() and x.name!="cookies.txt"]
        if files: return max(files,key=lambda x:x.stat().st_size)
    raise RuntimeError("YouTube no generó ningún archivo.")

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

async def send_file(message,path):
    p=Path(path); mime=mimetypes.guess_type(p.name)[0] or ""
    if mime.startswith("video/") and p.stat().st_size<2*1024**3:
        await message.reply_video(str(p),caption=html.escape(p.name),supports_streaming=True)
    else: await message.reply_document(str(p),caption=html.escape(p.name))

@bot.on_message(filters.command("start"))
async def start(_,m):
    greeting="¡Hola! 👋\\nEnvíame un enlace de YouTube, MediaFire, Google Drive o HTTP/HTTPS. Usa /help para más información."
    if welcome and Path(welcome).exists():
        try:
            if welcome.lower().endswith((".gif",".mp4")): await m.reply_animation(welcome,caption=greeting)
            else: await m.reply_photo(welcome,caption=greeting)
            return
        except Exception: log.exception("No se pudo enviar bienvenida multimedia")
    await m.reply_text(greeting)

@bot.on_message(filters.command("help"))
async def help_cmd(_,m):
    await m.reply_text("📥 Universalbot\\n\\nEnvía un enlace público de YouTube, MediaFire, Google Drive o HTTP/HTTPS. Extrae ZIP/RAR. Para archivos con contraseña, escribe URL | contraseña.\\n\\nComandos: /start, /help, /id, /setwelcome, /clearwelcome. Descargas abiertas a todos; solo el propietario configura la bienvenida.")

@bot.on_message(filters.command("id"))
async def id_cmd(_,m):
    await m.reply_text(f"Tu ID: {m.from_user.id if m.from_user else m.chat.id}")

@bot.on_message(filters.command("setwelcome"))
async def setwelcome(_,m):
    global welcome
    if not OWNER or not m.from_user or m.from_user.id!=OWNER: return await m.reply_text("Comando reservado al propietario.")
    media=m.reply_to_message
    if not media or not (media.photo or media.animation or media.video): return await m.reply_text("Responde a una foto, GIF o vídeo con /setwelcome.")
    saved=await bot.download_media(media,file_name="welcome_media/welcome")
    if not saved: return await m.reply_text("No pude guardar el archivo.")
    welcome=saved; await m.reply_text("✅ Bienvenida actualizada.")

@bot.on_message(filters.command("clearwelcome"))
async def clearwelcome(_,m):
    global welcome
    if not OWNER or not m.from_user or m.from_user.id!=OWNER: return await m.reply_text("Comando reservado al propietario.")
    if welcome: Path(welcome).unlink(missing_ok=True)
    welcome=None; await m.reply_text("✅ Bienvenida eliminada.")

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
            host=(urlparse(url).hostname or "").lower()
            isyt=any(x in host for x in ("youtube.com","youtu.be","youtube-nocookie.com"))
            def progress(done,total): update_progress(loop,status,done,total)
            if isyt:
                await status.edit_text("🎞️ Descargando YouTube…")
                path=await asyncio.to_thread(youtube_download,url,folder,progress)
            else:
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
                        if item.stat().st_size<=LIMIT: await send_file(m,item)
            else:
                await status.edit_text("✅ Descarga lista. Enviando…"); await send_file(m,path)
            await status.delete()
        except Exception as e:
            log.exception("Fallo de descarga para %s",uid)
            detail=str(e) or e.__class__.__name__
            if any(x in detail for x in ("Sign in to confirm","LOGIN_REQUIRED","HTTP Error 403")):
                detail+="\\nYouTube puede requerir cookies actuales. Configura YOUTUBE_COOKIES como variable privada en Render; no las envíes por chat."
            await status.edit_text("❌ No se pudo descargar.\\n"+html.escape(detail[:1200]))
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
    runner=await health_server()
    try:
        await bot.start(); log.info("Universalbot iniciado."); await idle()
    finally:
        await bot.stop(); await runner.cleanup()

if __name__=="__main__":
    loop=asyncio.get_event_loop()
    try:
        loop.run_until_complete(main())
    finally:
        loop.close()
