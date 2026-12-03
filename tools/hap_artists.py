#!/usr/bin/env python3
"""
Artist photos for the HAP Revival artist base: found on Wikidata and Wikimedia Commons.

    artists = album_artists(catalog_path)        # from the library copy (hap_db)
    finder = PhotoFinder(cache_dir)
    found = finder.find(artists)                 # Wikidata, then Wikimedia Commons
    finder.thumbnail(found["Portishead"])        # a 120-pixel JPEG, cached

How a photo is found. Wikidata is asked, by batches of names, for the people and
bands whose label is that name, that have a MusicBrainz artist id (P434: so a
musician, not a namesake) and an image (P18); among several, the one most
Wikipedias write about. Commons then gives each image's 120-pixel thumbnail, its
author and its licence: the apps show the credit, as the licences require. About
half of a real library's album artists have one (measured 2026-12-03: 107 of the
200 most present, 200 names in 13 s).

The photos are then cropped around the face and published as the HAP Revival
artist base, which the apps read (tools/artistbase/: fetch_sources.py, facecrop,
build_base.py). They are not put on the player: a file dropped there to carry
them stalled its database update for an hour (2026-12-03, see the research note).

Stdlib only.
"""

from __future__ import annotations

import contextlib
import html
import http.client
import json
import re
import sqlite3
import threading
import time
import urllib.parse
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

import hap_update

from hap_common import http_open, read_json_dict, write_json

USER_AGENT = f"HAP-Revival/{hap_update.VERSION} ( https://github.com/{hap_update.REPO} )"
SPARQL_URL = "https://query.wikidata.org/sparql"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"
#: Names per Wikidata query (each name is tried in three label languages).
BATCH = 80
#: Files per Commons query (its limit).
COMMONS_BATCH = 50
#: The thumbnail width asked of Commons: one of its standard steps, about 5 kB.
THUMB_WIDTH = 120
#: Label languages tried for a name: English, the language-neutral label, French.
LANGUAGES = ("en", "mul", "fr")
#: Album artists that are not one artist.
NOT_ARTISTS = {"various artists", "various", "va", "artistes divers", "divers", "compilation", ""}
TIMEOUT_SEC = 60.0
#: A name with no photo is asked again after this long (Wikidata keeps growing).
NEGATIVE_TTL_SEC = 30 * 24 * 3600
CACHE_VERSION = 1
#: Thumbnails fetched at once (Wikimedia asks for restraint; four is polite).
FETCHES = 4
#: An image larger than this is not a thumbnail.
MAX_IMAGE_BYTES = 8 * 1024 * 1024


class PhotoError(Exception):
    """Wikidata or Commons could not be reached, or answered nonsense."""


@dataclass
class Found:
    name: str  # as the library writes it
    file: str  # the Commons file name, without "File:"
    item: str = ""  # the Wikidata item, Q...
    thumb_url: str = ""
    page: str = ""  # the file's page on Commons
    author: str = ""
    license: str = ""


def album_artists(catalog: Path) -> list[tuple[str, int]]:
    """(name, number of albums) of every album artist in the library copy, most albums first."""
    db = sqlite3.connect(f"file:{catalog}?mode=ro", uri=True)
    try:
        rows = db.execute(
            "SELECT PROP7055, count(*) FROM FT000A GROUP BY PROP7055 "
            "ORDER BY count(*) DESC, PROP7055"
        ).fetchall()
    finally:
        db.close()
    return [(str(n), int(c)) for n, c in rows if n and str(n).strip().lower() not in NOT_ARTISTS]


def _literal(name: str) -> str:
    return '"' + name.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def sparql_query(names: Iterable[str]) -> str:
    values = " ".join(f"{_literal(n)}@{lang}" for n in names for lang in LANGUAGES)
    return (
        "SELECT ?name ?item ?img (COUNT(DISTINCT ?sl) AS ?links) WHERE { "
        f"VALUES ?name {{ {values} }} "
        "?item rdfs:label ?name ; wdt:P434 ?mb ; wdt:P18 ?img . "
        "OPTIONAL { ?sl schema:about ?item . } "
        "} GROUP BY ?name ?item ?img"
    )


def _plain(text: str) -> str:
    """Commons' author field is HTML: keep its words."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text or "")).split())


def http_fetch(url: str, data: bytes | None = None, accept: str = "application/json") -> bytes:
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = Request(url, data=data, headers=headers)  # noqa: S310 - opened only by hap_common.http_open
    try:
        with http_open(req, TIMEOUT_SEC) as r:
            body = r.read(MAX_IMAGE_BYTES + 1)
    except (HTTPError, URLError, OSError, http.client.HTTPException) as e:
        raise PhotoError(f"{urllib.parse.urlsplit(url).hostname}: {e}") from e
    if len(body) > MAX_IMAGE_BYTES:
        raise PhotoError("answer too large")
    return body


class PhotoFinder:
    """Wikidata + Commons, with an on-disk cache of answers and thumbnails.

    `fetch(url, data, accept) -> bytes` does the HTTP (tests pass a fake).
    """

    def __init__(
        self,
        cache_dir: str | Path,
        fetch: Callable[..., bytes] | None = None,
        now: Callable[[], float] = time.time,
        width: int = THUMB_WIDTH,
    ) -> None:
        self.width = width
        suffix = "" if width == THUMB_WIDTH else f"-{width}"
        self.cache_path = Path(cache_dir) / f"artist-photos{suffix}.json"
        self.image_dir = Path(cache_dir) / "artist-photos"
        self.fetch = fetch or http_fetch
        self.now = now
        data = read_json_dict(self.cache_path) or {}
        names = data.get("names") if data.get("version") == CACHE_VERSION else None
        self.entries: dict[str, dict] = names if isinstance(names, dict) else {}
        self._lock = threading.Lock()

    def save(self) -> None:
        with self._lock, contextlib.suppress(OSError):
            write_json(
                self.cache_path,
                {"version": CACHE_VERSION, "names": dict(self.entries)},
                atomic=True,
            )

    def _cached(self, name: str) -> Found | bool | None:
        """A Found, None (known to have none, still fresh), or False (ask)."""
        e = self.entries.get(name)
        if not isinstance(e, dict):
            return False
        if not e.get("file"):
            return None if self.now() - float(e.get("when", 0)) < NEGATIVE_TTL_SEC else False
        return Found(**{k: e.get(k, "") for k in Found.__dataclass_fields__})

    def find(
        self,
        names: list[str],
        progress: Callable[[int, int], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ) -> dict[str, Found]:
        """{name: Found} for the names that have a photo."""
        out: dict[str, Found] = {}
        todo = []
        for n in names:
            hit = self._cached(n)
            if hit is False:
                todo.append(n)
            elif hit is not None:
                out[n] = hit
        done = len(names) - len(todo)
        for i in range(0, len(todo), BATCH):
            if should_cancel and should_cancel():
                break
            batch = todo[i : i + BATCH]
            found = self._wikidata(batch)
            meta = self._commons([f.file for f in found.values()])
            for n in batch:
                f = found.get(n)
                m = meta.get(f.file) if f else None
                if f and m:
                    f.thumb_url, f.page, f.author, f.license = m
                    out[n] = f
                    self.entries[n] = {**f.__dict__, "when": int(self.now())}
                else:
                    self.entries[n] = {"file": "", "when": int(self.now())}
            done += len(batch)
            if progress:
                progress(done, len(names))
            self.save()
        return out

    def _wikidata(self, names: list[str]) -> dict[str, Found]:
        body = urllib.parse.urlencode({"query": sparql_query(names), "format": "json"}).encode()
        try:
            rows = json.loads(self.fetch(SPARQL_URL, body, "application/sparql-results+json"))
            rows = rows["results"]["bindings"]
        except (ValueError, KeyError, TypeError) as e:
            raise PhotoError("unexpected answer from Wikidata") from e
        best: dict[str, tuple[int, Found]] = {}
        for r in rows:
            try:
                name = r["name"]["value"]
                links = int(r["links"]["value"])
                file = urllib.parse.unquote(r["img"]["value"].rsplit("/", 1)[-1])
                item = r["item"]["value"].rsplit("/", 1)[-1]
            except (KeyError, ValueError, TypeError):
                continue
            if name not in best or links > best[name][0]:
                best[name] = (links, Found(name, file.replace("_", " "), item))
        return {n: f for n, (_, f) in best.items()}

    def _commons(self, files: list[str]) -> dict[str, tuple[str, str, str, str]]:
        """{file: (thumbnail URL, page, author, licence)}."""
        out: dict[str, tuple[str, str, str, str]] = {}
        unique = list(dict.fromkeys(files))
        for i in range(0, len(unique), COMMONS_BATCH):
            titles = "|".join("File:" + f for f in unique[i : i + COMMONS_BATCH])
            query = urllib.parse.urlencode(
                {
                    "action": "query",
                    "format": "json",
                    "prop": "imageinfo",
                    "iiprop": "url|extmetadata",
                    "iiurlwidth": self.width,
                    "iiextmetadatafilter": "LicenseShortName|Artist",
                    "titles": titles,
                }
            )
            try:
                data = json.loads(self.fetch(f"{COMMONS_API}?{query}", None, "application/json"))
                pages = data["query"]["pages"].values()
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                raise PhotoError("unexpected answer from Commons") from e
            for p in pages:
                info = (p.get("imageinfo") or [None])[0]
                if not info or not info.get("thumburl"):
                    continue
                meta = info.get("extmetadata") or {}
                out[str(p.get("title", ""))[5:]] = (
                    str(info["thumburl"]),
                    str(info.get("descriptionurl", "")),
                    _plain(meta.get("Artist", {}).get("value", "")),
                    _plain(meta.get("LicenseShortName", {}).get("value", "")),
                )
        return out

    def image_path(self, f: Found) -> Path:
        safe = re.sub(r"[^0-9A-Za-z._-]", "_", f.file)[:120]
        return self.image_dir / f"{self.width}-{safe}"

    def thumbnail(self, f: Found) -> bytes:
        """The 120-pixel image, from the cache or Commons."""
        path = self.image_path(f)
        with contextlib.suppress(OSError):
            return path.read_bytes()
        host = urllib.parse.urlsplit(f.thumb_url).hostname or ""
        if not (host == "upload.wikimedia.org" or host.endswith(".wikimedia.org")):
            raise PhotoError("not a Wikimedia address")
        data = self.fetch(f.thumb_url, None, "image/*")
        if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"):
            raise PhotoError("not an image")
        with contextlib.suppress(OSError):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return data
