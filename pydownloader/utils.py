# Small utility subset from Pyro.DL by Jean Diaz (MIT License).
import os
import re
import unicodedata
import urllib.parse


def slugify(value, allow_unicode=False):
    value = str(value)
    ext = str(value).split(".")[-1]
    value = str(value).split(".")[0]
    if allow_unicode:
        value = unicodedata.normalize("NFKC", value)
    else:
        value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    value = re.sub(r"[^\w\s-]", "", value.lower())
    return re.sub(r"[-\s]+", "-", value).strip("-_") + "." + ext


def req_file_size(req):
    try:
        return int(req.headers["content-length"])
    except Exception:
        return 0


def get_url_file_name(url, req):
    try:
        if "Content-Disposition" in req.headers:
            name = str(req.headers["Content-Disposition"]).replace("attachment; ", "")
            name = name.replace("filename=", "").replace('"', "")
            return name
        urlfix = urllib.parse.unquote(url, encoding="utf-8", errors="replace")
        return str(urlfix).split("/")[-1] or "archivo"
    except Exception:
        urlfix = urllib.parse.unquote(url, encoding="utf-8", errors="replace")
        return str(urlfix).split("/")[-1] or "archivo"


def get_file_size(file):
    return os.stat(file).st_size
