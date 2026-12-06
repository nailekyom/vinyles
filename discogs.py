"""Recherche de disques et de pochettes via l'API Discogs."""
import os
import re
from urllib.parse import urlparse

import requests

API = "https://api.discogs.com"
USER_AGENT = "VinylesPerso/1.0"
IMAGE_HOSTS = {"i.discogs.com", "img.discogs.com"}
_NUMBER_SUFFIX = re.compile(r"\s*\(\d+\)$")  # « Nirvana (2) » -> « Nirvana »


class DiscogsError(Exception):
    pass


def _token():
    return os.environ.get("DISCOGS_TOKEN", "").strip()


def configured():
    return bool(_token())


def _clean(name):
    return _NUMBER_SUFFIX.sub("", (name or "").strip())


def _image_allowed(url):
    parsed = urlparse(url or "")
    return parsed.scheme == "https" and parsed.hostname in IMAGE_HOSTS


def _query(query, kind):
    params = {"q": query, "type": kind, "per_page": 15}
    # Le filtre de format fausse les résultats sur les « masters » (on obtient des lives
    # au lieu de l'album) : on ne l'applique qu'aux éditions.
    if kind == "release":
        params["format"] = "Vinyl"
    try:
        response = requests.get(
            f"{API}/database/search",
            params=params,
            headers={"User-Agent": USER_AGENT, "Authorization": f"Discogs token={_token()}"},
            timeout=10,
        )
    except requests.RequestException as exc:
        raise DiscogsError("Discogs est injoignable pour le moment.") from exc
    if response.status_code == 401:
        raise DiscogsError("Le jeton Discogs est refusé : vérifie DISCOGS_TOKEN.")
    if response.status_code == 429:
        raise DiscogsError("Trop de recherches d'affilée, réessaie dans une minute.")
    if not response.ok:
        raise DiscogsError(f"Discogs a répondu avec une erreur ({response.status_code}).")
    return response.json().get("results", [])


def search(query):
    """Cherche d'abord les « masters » (un résultat par album), sinon les éditions."""
    items = _query(query, "master") or _query(query, "release")
    results = []
    seen = set()
    for item in items:
        artist, _, title = (item.get("title") or "").partition(" - ")
        if not title:
            artist, title = "", artist
        cover = item.get("cover_image") or ""
        thumb = item.get("thumb") or ""
        cover = cover if _image_allowed(cover) and not cover.endswith("spacer.gif") else ""
        thumb = thumb if _image_allowed(thumb) and not thumb.endswith("spacer.gif") else cover
        year = str(item.get("year") or "")
        labels = item.get("label") or [""]
        key = (_clean(artist).lower(), title.strip().lower(), year)
        if key in seen:
            continue
        seen.add(key)
        results.append({
            "artist": _clean(artist),
            "title": title.strip(),
            "year": int(year) if year.isdigit() else None,
            "label": _clean(labels[0]),
            "genre": ", ".join((item.get("genre") or [])[:2]),
            "cover": cover,
            "thumb": thumb,
        })
    return results


def download_image(url, max_bytes):
    """Télécharge une pochette Discogs (uniquement depuis les serveurs d'images Discogs)."""
    if not _image_allowed(url):
        raise ValueError("Adresse de pochette non autorisée.")
    data = bytearray()
    try:
        with requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=15,
                          stream=True, allow_redirects=False) as response:
            response.raise_for_status()
            for chunk in response.iter_content(64 * 1024):
                data.extend(chunk)
                if len(data) > max_bytes:
                    raise ValueError("Pochette trop lourde.")
    except requests.RequestException as exc:
        raise ValueError("Impossible de télécharger la pochette depuis Discogs.") from exc
    return bytes(data)
