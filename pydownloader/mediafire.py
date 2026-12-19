# Adapted from Pyro.DL by Jean Diaz (MIT License), with resilient HTML parsing.
import html
import re
from urllib.parse import urlsplit

import bs4
import requests
import user_agent


def _file_id(url):
    parsed = urlsplit(url if "://" in url else "https://" + url)
    host = (parsed.hostname or "").lower()
    if not (host == "mediafire.com" or host.endswith(".mediafire.com")):
        raise Exception("No se encontro ningun link de descarga")

    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2:
        raise Exception("Invalid mediafire download url")

    if parts[0] in ("file", "view"):
        return parts[1]
    # MediaFire download subdomains commonly use /<file-id>/<filename>.
    if host.startswith("download"):
        return parts[0]
    raise Exception("Invalid mediafire download url")


def _valid_download_url(value):
    if not value:
        return None
    value = html.unescape(value).replace("\\/", "/").strip()
    if value.startswith("//"):
        value = "https:" + value
    if value.startswith("/"):
        value = "https://www.mediafire.com" + value
    parsed = urlsplit(value)
    host = (parsed.hostname or "").lower()
    if parsed.scheme in ("http", "https") and (
        host == "mediafire.com" or host.endswith(".mediafire.com")
    ):
        return value
    return None


def get(url):
    unique_id = _file_id(url)
    session = requests.Session()
    session.headers.update({
        "User-Agent": user_agent.generate_user_agent(),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    })

    response = session.get(
        f"https://www.mediafire.com/file/{unique_id}/",
        timeout=(20, 40),
        allow_redirects=True,
    )
    response.raise_for_status()
    soup = bs4.BeautifulSoup(response.text, "html.parser")

    # Original Pyro.DL selector first, then alternate markup used by MediaFire.
    button = soup.find("a", attrs={"id": "downloadButton"})
    if button:
        candidate = _valid_download_url(button.get("href"))
        if candidate:
            return candidate

    for selector in (
        'a[data-href]',
        'a[data-url]',
        'a[href*="download"]',
        'a[aria-label*="Download"]',
        'a[title*="Download"]',
    ):
        for anchor in soup.select(selector):
            for attr in ("href", "data-href", "data-url"):
                candidate = _valid_download_url(anchor.get(attr))
                if candidate:
                    return candidate

    # Some page variants embed the CDN URL in script/JSON rather than an anchor.
    patterns = (
        r"""https?:\\?/\\?/download[0-9]*\.mediafire\.com\\?/[^\s"'<>\\]+""",
        r"""https?://download[0-9]*\.mediafire\.com/[^\s"'<>]+""",
    )
    for pattern in patterns:
        match = re.search(pattern, response.text)
        if match:
            candidate = _valid_download_url(match.group(0))
            if candidate:
                return candidate

    raise Exception(
        "MediaFire no mostró un enlace público de descarga en su página "
        f"(HTTP {response.status_code})."
    )
