import asyncio
import logging
import os
import re
from urllib.parse import urlsplit

import aiohttp

log = logging.getLogger("Universalbot.manual_verification")
PORTAL_URL = os.getenv("CAPTCHA_PORTAL_URL", "").rstrip("/")
PORTAL_SECRET = os.getenv("CAPTCHA_PORTAL_SECRET", "").strip()
ALLOWED_HOSTS = ("animeflv.", "jkanime.")


async def try_manual_verification(message, page_url, status):
    """Offer a time-limited, user-operated browser session after a Cloudflare/403 failure."""
    if not PORTAL_URL or not PORTAL_SECRET:
        return None
    host = (urlsplit(page_url).hostname or "").lower()
    if not re.fullmatch(r"(?:www\\.)?(?:animeflv|jkanime)\\.[a-z]{2,}", host):
        return None

    timeout = aiohttp.ClientTimeout(total=20)
    headers = {"X-Portal-Secret": PORTAL_SECRET}
    async with aiohttp.ClientSession(timeout=timeout, headers=headers) as session:
        try:
            async with session.post(
                f"{PORTAL_URL}/api/sessions", json={"url": page_url}
            ) as response:
                if response.status != 200:
                    log.warning("Portal session creation returned HTTP %s", response.status)
                    return None
                data = await response.json()
        except Exception:
            log.exception("Could not create manual verification session")
            return None

        session_id = data["id"]
        try:
            await status.edit_text(
                "🧩 La página ha bloqueado la extracción automática.\n\n"
                "Abre este enlace y completa manualmente la comprobación si aparece. "
                "No automatizamos ni saltamos el CAPTCHA. La sesión caduca en 10 minutos:\n"
                + data["url"],
                disable_web_page_preview=True,
            )
            deadline = asyncio.get_running_loop().time() + 8 * 60
            while asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(5)
                try:
                    async with session.post(
                        f"{PORTAL_URL}/api/sessions/{session_id}/result"
                    ) as response:
                        if response.status == 200:
                            result = await response.json()
                            for candidate in result.get("mediaUrls", []):
                                parsed = urlsplit(candidate)
                                if parsed.scheme == "https" and parsed.hostname:
                                    return candidate
                except Exception:
                    log.exception("Manual verification status check failed")
                    return None
            await status.edit_text("⌛ La verificación manual ha caducado. Envía el enlace otra vez para probar de nuevo.")
            return None
        finally:
            try:
                async with session.delete(f"{PORTAL_URL}/api/sessions/{session_id}") as _:
                    pass
            except Exception:
                log.warning("Could not close manual verification session")
