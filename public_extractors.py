"""Extract public video files from Wikimedia Commons and Internet Archive.

Only public metadata endpoints and openly downloadable files are used. This
module does not authenticate, bypass DRM, or defeat access controls.
"""
from __future__ import annotations

import re
from urllib.parse import quote, unquote, urlsplit

import aiohttp

VIDEO_EXTENSIONS = {".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".mpeg", ".mpg"}
USER_AGENT = "Universalbot/1.0 (public-media resolver)"


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().rstrip(".")


def _commons_title(url: str) -> str:
    path = unquote(urlsplit(url).path)
    marker = "/wiki/"
    if marker not in path:
        raise ValueError("No se reconoce la página de Wikimedia Commons.")
    title = path.split(marker, 1)[1]
    if title.startswith("Special:Redirect/file/"):
        title = "File:" + title.split("/file/", 1)[1]
    elif not title.startswith("File:"):
        raise ValueError("Abre una página de archivo de Wikimedia Commons.")
    title = title.split("#", 1)[0].replace("_", " ")
    if not title or "/" in title:
        raise ValueError("El nombre del archivo de Wikimedia Commons no es válido.")
    return title


async def _commons_video(url: str, session: aiohttp.ClientSession) -> str:
    title = _commons_title(url)
    api = "https://commons.wikimedia.org/w/api.php"
    params = {
        "action": "query",
        "titles": title,
        "prop": "imageinfo",
        "iiprop": "url|size|mime",
        "format": "json",
    }
    async with session.get(api, params=params) as response:
        response.raise_for_status()
        data = await response.json(content_type=None)
    pages = data.get("query", {}).get("pages", {})
    for page in pages.values():
        for info in page.get("imageinfo", []):
            media_url = info.get("url", "")
            ext = "." + media_url.split("?", 1)[0].rsplit(".", 1)[-1].lower()
            mime = (info.get("mime") or "").lower()
            if ext in VIDEO_EXTENSIONS and (mime.startswith("video/") or ext):
                return media_url
    raise RuntimeError("Wikimedia Commons no ofrece un archivo de vídeo descargable en esa página.")


async def _archive_video(url: str, session: aiohttp.ClientSession) -> str:
    parts = [part for part in urlsplit(url).path.split("/") if part]
    if not parts:
        raise ValueError("Falta el identificador del elemento de Internet Archive.")
    identifier = unquote(parts[0])
    if identifier in {"details", "download", "metadata", "services"}:
        if len(parts) < 2:
            raise ValueError("No se reconoce el identificador del elemento de Internet Archive.")
        identifier = unquote(parts[1])
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,120}", identifier):
        raise ValueError("El identificador de Internet Archive no es válido.")

    endpoint = f"https://archive.org/metadata/{quote(identifier, safe='')}"
    async with session.get(endpoint) as response:
        response.raise_for_status()
        data = await response.json(content_type=None)

    files = data.get("files", [])
    candidates = []
    for item in files:
        name = item.get("name", "")
        ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in VIDEO_EXTENSIONS:
            continue
        if item.get("private") == "true" or item.get("private") is True:
            continue
        if item.get("source") == "original" or item.get("format"):
            candidates.append(item)
    if not candidates:
        raise RuntimeError("Internet Archive no ofrece un vídeo público compatible para ese elemento.")

    # Prefer common streaming-friendly formats and avoid thumbnails/derivatives.
    priority = {".mp4": 0, ".webm": 1, ".m4v": 2, ".mov": 3, ".mkv": 4}
    candidates.sort(key=lambda item: (
        priority.get("." + item["name"].rsplit(".", 1)[-1].lower(), 9),
        int(item.get("size", 0) or 0) * -1,
    ))
    filename = candidates[0]["name"]
    return f"https://archive.org/download/{quote(identifier, safe='')}/{quote(filename, safe='/')}"


async def resolve_public_video_url(url: str) -> str | None:
    """Resolve supported public library pages to a direct video URL."""
    host = _host(url)
    timeout = aiohttp.ClientTimeout(total=30, connect=10)
    headers = {"User-Agent": USER_AGENT}
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        if host == "commons.wikimedia.org":
            return await _commons_video(url, session)
        if host == "archive.org" or host.endswith(".archive.org"):
            return await _archive_video(url, session)
    return None
