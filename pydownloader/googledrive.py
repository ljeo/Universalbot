# Adapted verbatim from Pyro.DL by Jean Diaz (MIT License).
import requests
from bs4 import BeautifulSoup


def get_direct_url(file_id):
    url = "https://docs.google.com/uc?export=download"
    session = requests.Session()
    response = session.get(url, params={"id": file_id}, stream=True)
    try:
        if response.url:
            return response.url
    except Exception:
        pass
    return None


def get_confirm_token(response):
    for key, value in response.cookies.items():
        if key.startswith("download_warning"):
            return value
    return None


def get_info(url):
    req = requests.get(url)
    soup = BeautifulSoup(req.text, "html.parser")
    title = soup.find("meta", {"property": "og:title"})
    if title is None or not title.get("content"):
        raise RuntimeError("No se pudo leer el nombre del archivo de Google Drive.")
    file_name = title["content"]
    file_id = url.split("/")[-2]
    file_url = get_direct_url(file_id)
    if not file_url:
        raise RuntimeError("Google Drive no proporcionó un enlace de descarga.")
    return {"file_name": file_name, "file_id": file_id, "file_url": file_url}
