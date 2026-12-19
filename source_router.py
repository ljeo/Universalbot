"""Simple source routing for public, authorized video downloads.

This module deliberately excludes YouTube and Crunchyroll. It does not
circumvent authentication, DRM, paywalls, CAPTCHA, or access controls.
"""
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


def resolve_source(url: str) -> str:
    """Return 'direct' or 'extractor', rejecting excluded platforms."""
    parsed = urlsplit(url)
    host = (parsed.hostname or "").rstrip(".").lower()

    if any(host == domain or host.endswith("." + domain) for domain in BLOCKED_DOMAINS):
        raise ValueError("Esta fuente está desactivada en Universalbot.")

    if parsed.path.lower().endswith(tuple(DIRECT_VIDEO_EXTENSIONS)):
        return "direct"

    # yt-dlp handles only its supported public extractors; it is not an
    # access-control bypass and may reject unsupported or protected pages.
    return "extractor"
