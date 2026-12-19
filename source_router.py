""""Route public, authorized video URLs to the appropriate downloader."""
from urllib.parse import urlsplit

DIRECT_VIDEO_EXTENSIONS = {
    ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".mpeg", ".mpg",
}

BLOCKED_DOMAINS = {
    "youtube.com",
    "youtu.be",
    "youtube-nocookie.com",
    "crunchyroll.com",
    "crunchyroll.ca",
}


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").rstrip(".").lower()


def resolve_source(url: str) -> str:
    """Return a resolver name, rejecting excluded platforms."""
    parsed = urlsplit(url)
    host = _host(url)

    if any(host == domain or host.endswith("." + domain) for domain in BLOCKED_DOMAINS):
        raise ValueError("Esta fuente está desactivada en Universalbot.")

    if parsed.path.lower().endswith(tuple(DIRECT_VIDEO_EXTENSIONS)):
        return "direct"
    if host == "commons.wikimedia.org":
        return "wikimedia"
    if host == "archive.org" or host.endswith(".archive.org"):
        return "archive"

    # yt-dlp is the generic fallback for its supported public extractors.
    return "extractor"
