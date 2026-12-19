"""Route public, authorized video URLs to the appropriate downloader."""
from urllib.parse import urlsplit

DIRECT_VIDEO_EXTENSIONS = {
    ".mp4", ".m4v", ".mov", ".webm", ".mkv", ".avi", ".mpeg", ".mpg",
    ".ogv", ".ts", ".3gp", ".flv", ".wmv", ".m2ts",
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

    # Page URLs on known libraries need their metadata resolver even when
    # their page path happens to end with a media-looking suffix.
    if host == "commons.wikimedia.org":
        return "wikimedia"
    if host == "archive.org" or host.endswith(".archive.org"):
        return "archive"
    if parsed.path.lower().endswith(tuple(DIRECT_VIDEO_EXTENSIONS)):
        return "direct"

    # yt-dlp is the generic fallback for its supported public extractors.
    return "extractor"
