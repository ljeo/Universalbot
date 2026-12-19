# Downloader flow based on Pyro.DL by Jean Diaz (MIT License).
# YouTube support is intentionally omitted from Universalbot.
import os
import time
import requests
from . import googledrive, mediafire
from .utils import req_file_size, get_url_file_name, slugify


class Downloader:
    def __init__(self, destpath="", max_size=0):
        self.filename = ""
        self.stoping = False
        self.destpath = destpath
        self.max_size = max_size
        if self.destpath:
            os.makedirs(self.destpath, exist_ok=True)

    async def download_url(self, url="", progressfunc=None, args=None):
        self.url = url
        self.progressfunc = progressfunc
        self.args = args
        req = None

        if "mediafire" in url.lower():
            try:
                url = mediafire.get(url)
            except Exception as exc:
                raise RuntimeError(f"MediaFire: {exc}") from exc
        elif "drive.google" in url.lower():
            try:
                info = googledrive.get_info(url)
                self.filename = slugify(info["file_name"])
                url = info["file_url"]
            except Exception as exc:
                raise RuntimeError(f"Google Drive: {exc}") from exc

        if req is None:
            req = requests.get(url, allow_redirects=True, stream=True)

        return await self._process_download(url, req, progressfunc=progressfunc, args=args)

    async def _process_download(self, url, req, progressfunc=None, args=None):
        if req is None:
            return None
        if req.status_code != 200:
            raise RuntimeError(f"El servidor respondió HTTP {req.status_code}: {req.url}")

        file_size = req_file_size(req)
        if self.max_size and file_size and file_size > self.max_size:
            req.close()
            raise ValueError("El archivo supera el límite configurado.")
        file_name = get_url_file_name(url, req)
        if self.filename:
            file_name = self.filename
        else:
            self.filename = file_name

        # Prevent remote Content-Disposition/path values from escaping destpath.
        file_name = os.path.basename(str(file_name).replace("\\", "/")) or "archivo"
        target = os.path.join(self.destpath, file_name)
        chunk_por = 0
        time_start = time.time()
        time_total = 0
        size_per_second = 0

        try:
            with open(target, "wb") as file_wr:
                for chunk in req.iter_content(chunk_size=1024):
                    if self.stoping:
                        break
                    if not chunk:
                        continue
                    chunk_por += len(chunk)
                    if self.max_size and chunk_por > self.max_size:
                        raise ValueError("El archivo supera el límite configurado.")
                    size_per_second += len(chunk)
                    tcurrent = time.time() - time_start
                    time_total += tcurrent
                    time_start = time.time()
                    if time_total >= 1:
                        if progressfunc:
                            await progressfunc(self, file_name, chunk_por, file_size, size_per_second, args)
                        time_total = 0
                        size_per_second = 0
                    file_wr.write(chunk)
        except Exception:
            try:
                os.remove(target)
            except OSError:
                pass
            raise
        finally:
            req.close()

        if self.stoping:
            try:
                os.remove(target)
            except OSError:
                pass
            return None
        return target
