#!/usr/bin/env python3
"""
hap_covers — which albums lack a cover, and which cover MusicBrainz has for them.

Sony switches Gracenote off for the HAP-Z1ES and the HAP-S1 on 28 February 2027,
and with it the player's own way of fetching album covers. The player shows only
artwork embedded in the files' tags (a loose `cover.jpg` is ignored, as measured on
a real unit, see hap_fixit.py), so a missing cover has to go *into* the files.

This module is the looking part; hap_embed.py writes, hap_sync.py drives both.

1. **The audit** reads the first tracks of every album folder (the local copy, or
   the player's over the share when it has no local copy) and counts the albums that
   already carry a picture. Most libraries prepared with care do: those are left alone.
2. For each album without one, it reads the artist and the album from the tags
   (album artist first), or from the folder names (`Artist/Album (1994)/`), and asks
   MusicBrainz. An answer is **found** only when the artist and the title both match
   once case, accents and punctuation are set aside; a near miss or two albums of the
   same name are **uncertain** (the closest candidate is shown, for the owner to tick
   or not); otherwise **not found**.
3. The cover is the Cover Art Archive's 500-pixel front thumbnail, already a JPEG
   (the project has no image library to resize with; 500 px suits the player).

MusicBrainz asks for one request per second at most, and for a User-Agent that says
who is calling: both are kept (one second between two requests to the same host, a
project User-Agent with no personal address). Every request has a timeout. A 503 or
429 ("slow down") is retried after 2, 5 then 10 seconds, or the server's Retry-After;
then that album is skipped for this run. With no internet the audit says so once and
lists what it knows. Answers are cached in `.hap_sync_cache/covers.json` (the images
in `.hap_sync_cache/covers/`), so a second run asks nothing again; an album that found
nothing is asked again after 30 days.

Tags are read with the standard library only: FLAC, MP3 (ID3v2 and v1), M4A / ALAC,
DSF, WAV and AIFF.
"""

from __future__ import annotations

import contextlib
import difflib
import io
import json
import os
import posixpath
import re
import struct
import threading
import time
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import Request

import hap_update

from hap_common import http_open, read_json_dict, write_json
from hap_library import _fold
from hap_media import is_audio

#: Who is asking, as MusicBrainz wants it: a name, a version, and where to find the project.
USER_AGENT = f"HAP-Revival/{hap_update.VERSION} ( https://github.com/{hap_update.REPO} )"
MB_SEARCH_URL = "https://musicbrainz.org/ws/2/release-group/"
CAA_INDEX_URL = "https://coverartarchive.org/release-group/{id}"
#: The archive's own small front image of a release group (a redirect; 404 when none).
CAA_THUMB_URL = "https://coverartarchive.org/release-group/{id}/front-250"
#: Choices offered for one album in the cover editor.
CANDIDATE_LIMIT = 15
#: The exact search is enough when it gives this many choices.
ENOUGH_CANDIDATES = 4
#: Albums looked up at once. MusicBrainz still gets one request a second (the
#: limiter is shared); the archive's index, another host, is fetched meanwhile.
LOOKUP_WORKERS = 3
#: Seconds before a request is given up. Generous: the archive redirects to archive.org.
TIMEOUT_SEC = 20.0
#: At most one request per second to each host (MusicBrainz's rule; the archive gets the same).
MIN_INTERVAL_SEC = 1.0
#: After a 503 (MusicBrainz busy) or a 429, wait this long before each retry, then give up
#: on that album for this run. A longer Retry-After from the server is honoured (up to a minute).
BACKOFF_SEC = (2.0, 5.0, 10.0)
RETRY_AFTER_MAX_SEC = 60.0
#: An image larger than this is not a 500-pixel thumbnail; it is refused.
MAX_IMAGE_BYTES = 15 * 1024 * 1024
#: An album that found no cover is asked again after this long (the archive keeps growing).
NEGATIVE_TTL_SEC = 30 * 24 * 3600
#: How many tracks of an album are read for its tags and embedded art.
SAMPLE_TRACKS = 3
#: Search results considered per album.
SEARCH_LIMIT = 10
#: Below a perfect match, this close (0..1) on both artist and title is logged as uncertain.
NEAR_MISS = 0.8
#: The cache is written every this many new answers, and at the end of the step.
SAVE_EVERY = 25
CACHE_VERSION = 2
#: Report progress through the library every this many albums.
PROGRESS_EVERY = 25

#: What the audit says about one album folder. 'has_art': nothing to do. 'found' and
#: 'uncertain' come with a cover to apply; the others are listed with their reason.
STATUSES = (
    "has_art",
    "found",
    "uncertain",
    "not_found",
    "no_info",
    "unsupported",
    "offline",
    "error",
    "custom",  # a cover the owner gave in the cover editor
)


# ---------------------------------------------------------------- tags


class Tags(NamedTuple):
    """What one audio file says about its album."""

    artist: str = ""
    album_artist: str = ""
    album: str = ""
    picture: bool = False


#: The longest text frame worth reading; anything longer is not an artist or an album name.
_TEXT_LIMIT = 64 * 1024


def _syncsafe(b: bytes) -> int:
    return (b[0] << 21) | (b[1] << 14) | (b[2] << 7) | b[3]


def _first_value(text: str) -> str:
    """The first of several NUL-separated values, trimmed."""
    return text.split("\x00", 1)[0].strip()


def _id3_text(body: bytes) -> str:
    """Decode an ID3v2 text frame body (encoding byte + text)."""
    if not body:
        return ""
    enc, data = body[0], body[1:]
    codec = {0: "latin-1", 1: "utf-16", 2: "utf-16-be", 3: "utf-8"}.get(enc, "latin-1")
    if codec.startswith("utf-16") and len(data) % 2:
        data = data[:-1]
    return _first_value(data.decode(codec, "replace"))


#: ID3v2 frame ids for each field, by major version.
_ID3_FIELDS = {
    2: {"TP1": "artist", "TP2": "album_artist", "TAL": "album"},
    3: {"TPE1": "artist", "TPE2": "album_artist", "TALB": "album"},
}
_ID3_PICTURES = {"PIC", "APIC"}


def _id3v2(f, start: int = 0) -> Tags | None:
    """Tags from an ID3v2 tag at `start`, or None when there is none.

    Frames are visited by seeking over them, so a large embedded picture is never read.
    """
    f.seek(start)
    head = f.read(10)
    if len(head) < 10 or head[:3] != b"ID3" or head[3] not in (2, 3, 4):
        return None
    major, flags = head[3], head[5]
    end = start + 10 + _syncsafe(head[6:10])
    pos = start + 10
    if flags & 0x40 and major >= 3:  # an extended header comes first
        f.seek(pos)
        ext = f.read(4)
        if len(ext) < 4:
            return None
        pos += _syncsafe(ext) if major == 4 else int.from_bytes(ext, "big") + 4
    id_len, hdr_len = (3, 6) if major == 2 else (4, 10)
    fields = _ID3_FIELDS[2 if major == 2 else 3]
    found: dict[str, str] = {}
    picture = False
    while pos + hdr_len <= end:
        f.seek(pos)
        fh = f.read(hdr_len)
        fid = fh[:id_len]
        if len(fh) < hdr_len or not re.fullmatch(rb"[A-Z0-9]+", fid):
            break  # padding, or the end of what can be trusted
        if major == 2:
            size = int.from_bytes(fh[3:6], "big")
        elif major == 4:
            size = _syncsafe(fh[4:8])
        else:
            size = int.from_bytes(fh[4:8], "big")
        name = fid.decode("ascii")
        if name in _ID3_PICTURES:
            picture = True
        elif name in fields and fields[name] not in found and size <= _TEXT_LIMIT:
            fmt = fh[9] if major >= 3 else 0
            compressed = fmt & (0x08 if major == 4 else 0x80)
            body = f.read(size)
            if major == 4 and fmt & 0x01:  # a data-length indicator precedes the text
                body = body[4:]
            if not compressed:
                found[fields[name]] = _id3_text(body)
        pos += hdr_len + size
    return Tags(
        found.get("artist", ""), found.get("album_artist", ""), found.get("album", ""), picture
    )


def _id3v1(f, size: int) -> Tags:
    """Artist and album from the 128-byte ID3v1 tag at the end of an MP3, if any."""
    if size < 128:
        return Tags()
    f.seek(size - 128)
    t = f.read(128)
    if t[:3] != b"TAG":
        return Tags()

    def text(b: bytes) -> str:
        return b.split(b"\x00", 1)[0].decode("latin-1").strip()

    return Tags(artist=text(t[33:63]), album=text(t[63:93]))


def _merge(a: Tags, b: Tags) -> Tags:
    """`a`, with its empty fields filled from `b`."""
    return Tags(
        a.artist or b.artist,
        a.album_artist or b.album_artist,
        a.album or b.album,
        a.picture or b.picture,
    )


def _mp3_tags(f, size: int) -> Tags:
    tags = _id3v2(f, 0) or Tags()
    if not (tags.album and (tags.artist or tags.album_artist)):
        tags = _merge(tags, _id3v1(f, size))
    return tags


def _vorbis_comments(block: bytes) -> dict[str, str]:
    """A FLAC VORBIS_COMMENT block as {lower-case key: first value}."""
    out: dict[str, str] = {}
    pos = 0

    def u32() -> int:
        nonlocal pos
        (v,) = struct.unpack_from("<I", block, pos)
        pos += 4
        return v

    vendor = u32()
    pos += vendor  # skip the vendor string
    for _ in range(u32()):
        n = u32()
        entry = block[pos : pos + n].decode("utf-8", "replace")
        pos += n
        key, sep, value = entry.partition("=")
        if sep and key.lower() not in out:
            out[key.lower()] = value.strip()
    return out


def _flac_tags(f) -> Tags:
    if f.read(4) != b"fLaC":
        return Tags()
    comments: dict[str, str] = {}
    picture = False
    while True:
        head = f.read(4)
        if len(head) < 4:
            break
        kind, length = head[0] & 0x7F, int.from_bytes(head[1:], "big")
        if kind == 6:  # PICTURE
            picture = True
            f.seek(length, 1)
        elif kind == 4 and length <= 16 * _TEXT_LIMIT:  # VORBIS_COMMENT
            with contextlib.suppress(struct.error):
                comments = _vorbis_comments(f.read(length))
        else:
            f.seek(length, 1)
        if head[0] & 0x80:  # the last metadata block
            break
    picture = picture or "metadata_block_picture" in comments or "coverart" in comments
    return Tags(
        comments.get("artist", ""),
        comments.get("albumartist") or comments.get("album artist", ""),
        comments.get("album", ""),
        picture,
    )


_MP4_FIELDS = {b"\xa9ART": "artist", b"aART": "album_artist", b"\xa9alb": "album"}
_MP4_CONTAINERS = (b"moov", b"udta", b"ilst")


def _mp4_tags(f, size: int) -> Tags:  # noqa: C901 - one branch per atom kind
    """Tags from an MP4 / M4A file: moov > udta > meta > ilst."""
    found: dict[str, str] = {}
    picture = False

    def walk(start: int, end: int, in_ilst: bool) -> None:
        nonlocal picture
        pos = start
        while pos + 8 <= end:
            f.seek(pos)
            h = f.read(8)
            if len(h) < 8:
                return
            asize, kind, hdr = int.from_bytes(h[:4], "big"), h[4:8], 8
            if asize == 1:
                asize, hdr = int.from_bytes(f.read(8), "big"), 16
            elif asize == 0:
                asize = end - pos
            if asize < hdr:
                return
            body, stop = pos + hdr, min(pos + asize, end)
            if in_ilst:
                if kind == b"covr":
                    picture = True
                elif kind in _MP4_FIELDS and stop - body <= _TEXT_LIMIT:
                    f.seek(body)
                    d = f.read(stop - body)
                    if d[4:8] == b"data":
                        n = int.from_bytes(d[:4], "big")
                        found[_MP4_FIELDS[kind]] = d[16:n].decode("utf-8", "replace").strip()
            elif kind in _MP4_CONTAINERS:
                walk(body, stop, kind == b"ilst")
            elif kind == b"meta":
                f.seek(body)
                full_box = f.read(4) == b"\x00\x00\x00\x00"  # iTunes' meta has version+flags
                walk(body + 4 if full_box else body, stop, False)
            pos += asize

    walk(0, size, False)
    return Tags(
        found.get("artist", ""), found.get("album_artist", ""), found.get("album", ""), picture
    )


def _chunked_id3(f, size: int, big_endian: bool) -> Tags:
    """The ID3 chunk of a WAV (RIFF, little-endian) or AIFF (FORM, big-endian) file."""
    order = "big" if big_endian else "little"
    pos = 12
    while pos + 8 <= size:
        f.seek(pos)
        h = f.read(8)
        if len(h) < 8:
            break
        n = int.from_bytes(h[4:8], order)
        if h[:4].lower() == b"id3 ":
            return _id3v2(f, pos + 8) or Tags()
        pos += 8 + n + (n & 1)
    return Tags()


def _dsf_tags(f) -> Tags:
    h = f.read(28)
    if len(h) < 28 or h[:4] != b"DSD ":
        return Tags()
    pointer = int.from_bytes(h[20:28], "little")
    return (_id3v2(f, pointer) if pointer else None) or Tags()


def read_tags(f, name: str, size: int) -> Tags:
    """What one audio file says about its album. `f` is any seekable binary reader.

    A file that cannot be parsed gives empty tags: the folder names take over.
    """
    ext = os.path.splitext(name.lower())[1]
    try:
        if ext == ".flac":
            return _flac_tags(f)
        if ext in (".mp3", ".aac"):
            return _mp3_tags(f, size)
        if ext in (".m4a", ".alac"):
            return _mp4_tags(f, size)
        if ext == ".dsf":
            return _dsf_tags(f)
        head = f.read(12)
        if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
            return _chunked_id3(f, size, big_endian=False)
        if head[:4] == b"FORM" and head[8:12] in (b"AIFF", b"AIFC"):
            return _chunked_id3(f, size, big_endian=True)
    except (OSError, ValueError, struct.error, IndexError, UnicodeError):
        pass
    return Tags()


def read_file_tags(path: str) -> Tags:
    """`read_tags` on a local file."""
    try:
        with open(path, "rb") as f:
            return read_tags(f, path, os.fstat(f.fileno()).st_size)
    except OSError:
        return Tags()


class SmbReader:
    """A read-only, seekable view of one file on the player's share.

    Reads go out in 64 KB blocks, so parsing a tag header costs one or two SMB
    requests instead of one per field.
    """

    BLOCK = 64 * 1024

    def __init__(self, conn: Any, share: str, path: str, size: int):
        self.conn, self.share, self.path, self.size = conn, share, path, size
        self._pos = 0
        self._start = -1
        self._data = b""

    def seek(self, offset: int, whence: int = 0) -> int:
        base = {0: 0, 1: self._pos, 2: self.size}[whence]
        self._pos = max(0, base + offset)
        return self._pos

    def tell(self) -> int:
        return self._pos

    def read(self, n: int = -1) -> bytes:
        if n < 0:
            n = self.size - self._pos
        out = bytearray()
        while n > 0 and self._pos < self.size:
            if not self._start <= self._pos < self._start + len(self._data):
                buf = io.BytesIO()
                self.conn.retrieveFileFromOffset(self.share, self.path, buf, self._pos, self.BLOCK)
                self._start, self._data = self._pos, buf.getvalue()
                if not self._data:
                    break
            chunk = self._data[self._pos - self._start : self._pos - self._start + n]
            out += chunk
            self._pos += len(chunk)
            n -= len(chunk)
        return bytes(out)


# ---------------------------------------------------------------- names and matching


#: Words that only say which edition it is, when they fill a whole bracket: `(2011 Remaster)`,
#: `[Deluxe Edition]`, `(Disc 1)`. "Version" is not one: `(Taylor's Version)` is another album.
_EDITION_WORDS = frozenset(
    {
        "remaster",
        "remastered",
        "remasterise",
        "remasterisee",
        "digital",
        "digitally",
        "deluxe",
        "expanded",
        "edition",
        "special",
        "anniversary",
        "bonus",
        "track",
        "tracks",
        "disc",
        "disk",
        "cd",
        "reissue",
        "limited",
        "collector",
        "collectors",
        "s",
    }
)
_BRACKET = re.compile(r"\s*[(\[{]([^)\]}]*)[)\]}]")
_DASH_SUFFIX = re.compile(r"\s+[-–]\s+([^-–]+)$")
_NUMBER = re.compile(r"\d+(?:st|nd|rd|th)?")
#: A disc folder inside an album: `CD1`, `Disc 2`, `disk_3`.
_DISC_DIR = re.compile(r"^(?:cd|dis[ck])[\s_.-]*\d+$", re.IGNORECASE)
#: A year in front of a folder name: `1994 - Dummy`, `(1994) Dummy`.
_YEAR_PREFIX = re.compile(r"^[(\[]?\d{4}[)\]]?\s*(?:[-–.]\s*)?")


def norm(text: str) -> str:
    """How two names are compared: no case, no accents, no punctuation, `&` = `and`,
    and no leading `The`."""
    t = _fold(text).replace("&", " and ")
    words = re.sub(r"[\W_]+", " ", t).split()
    if len(words) > 1 and words[0] == "the":
        words = words[1:]
    return " ".join(words)


def _is_edition(text: str) -> bool:
    words = norm(text).split()
    return bool(words) and all(w in _EDITION_WORDS or _NUMBER.fullmatch(w) for w in words)


def clean_album(title: str) -> str:
    """The album title without its edition notes: `Dummy (2011 Remaster)` → `Dummy`."""
    t = _BRACKET.sub(lambda m: "" if _is_edition(m.group(1)) else m.group(0), title)
    t = _DASH_SUFFIX.sub(lambda m: "" if _is_edition(m.group(1)) else m.group(0), t)
    return t.strip() or title.strip()


def folder_names(rel_dir: str) -> tuple[str, str]:
    """(artist, album) guessed from `Artist/Album (1994)` — a disc folder is skipped."""
    parts = [p for p in rel_dir.split("/") if p]
    if parts and _DISC_DIR.match(parts[-1]):
        parts = parts[:-1]
    if not parts:
        return "", ""
    album = _YEAR_PREFIX.sub("", parts[-1]).strip() or parts[-1]
    artist = parts[-2] if len(parts) >= 2 else ""
    return artist, clean_album(album)


class AlbumInfo(NamedTuple):
    artist: str
    album: str
    picture: bool  # embedded art in at least one sampled track
    source: str  # 'tags' | 'folders' | 'tags+folders'


def _most_common(values: Iterable[str]) -> str:
    counts = Counter(v for v in values if v)
    return counts.most_common(1)[0][0] if counts else ""


def album_identity(tags: list[Tags], rel_dir: str) -> AlbumInfo:
    """Who and what an album folder is: the tags first, the folder names to fill gaps.

    Without an album artist, the track artist counts only when every sampled track
    agrees on it: a compilation is better skipped than credited to its first singer.
    """
    album = _most_common(t.album for t in tags)
    artist = _most_common(t.album_artist for t in tags)
    if not artist:
        artists = {t.artist for t in tags if t.artist}
        artist = artists.pop() if len(artists) == 1 else ""
    from_tags = bool(album and artist)
    f_artist, f_album = folder_names(rel_dir)
    source = "tags" if from_tags else ("tags+folders" if album or artist else "folders")
    return AlbumInfo(artist or f_artist, album or f_album, any(t.picture for t in tags), source)


def search_query(artist: str, album: str) -> str:
    """The exact search: this title by this artist, each as a quoted phrase."""

    def phrase(text: str) -> str:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    return f"releasegroup:{phrase(clean_album(album))} AND artist:{phrase(artist)}"


def search_url(artist: str, album: str) -> str:
    return (
        f"{MB_SEARCH_URL}?query={quote(search_query(artist, album))}&fmt=json&limit={SEARCH_LIMIT}"
    )


def credit_names(group: dict) -> list[str]:
    """Every way a release group's artist can be written: the full credit, then each artist."""
    credits = group.get("artist-credit") or []
    full = "".join(
        str(c.get("name") or (c.get("artist") or {}).get("name") or "")
        + str(c.get("joinphrase") or "")
        for c in credits
        if isinstance(c, dict)
    )
    names = [full]
    for c in credits:
        if isinstance(c, dict):
            names += [str(c.get("name") or ""), str((c.get("artist") or {}).get("name") or "")]
    return [n for n in names if n]


def _ratio(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a, b).ratio()


def choose_group(artist: str, album: str, groups: list[dict]) -> tuple[str, dict | None, str]:
    """(status, release group, detail) for an album among MusicBrainz's search results.

    'match' only when the title and one of the credited names are the same once
    normalised. Two such albums (a self-titled band with two self-titled records)
    are 'uncertain', unless exactly one of them is an album rather than a single or
    an EP. A close but imperfect best candidate is 'uncertain' too, and named in the
    detail ("Artist — Title") so the owner can check it; anything else is 'no_match'.
    An uncertain answer still carries its best candidate, for the owner to accept or not.
    """
    a, t = norm(artist), norm(clean_album(album))
    if not a or not t:
        return "no_match", None, ""
    exact = []
    for g in groups:
        if not isinstance(g, dict) or not g.get("id"):
            continue
        same_title = norm(clean_album(str(g.get("title") or ""))) == t
        if same_title and a in {norm(n) for n in credit_names(g)}:
            exact.append(g)
    if len(exact) == 1:
        return "match", exact[0], ""
    if exact:
        albums = [g for g in exact if str(g.get("primary-type") or "").lower() == "album"]
        if len(albums) == 1:
            return "match", albums[0], ""
        return "uncertain", (albums or exact)[0], ""
    best, best_score = None, 0.0
    for g in groups:
        if not isinstance(g, dict):
            continue
        rt = _ratio(t, norm(clean_album(str(g.get("title") or ""))))
        ra = max((_ratio(a, norm(n)) for n in credit_names(g)), default=0.0)
        if min(rt, ra) > best_score:
            best, best_score = g, min(rt, ra)
    if best is not None and best_score >= NEAR_MISS:
        names = credit_names(best)
        return "uncertain", best, f"{names[0] if names else '?'} — {best.get('title')}"
    return "no_match", None, ""


def _allowed_image_url(url: str) -> str | None:
    """The URL over https, if it points at the Cover Art Archive or archive.org; else None."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https"):
        return None
    if host not in ("coverartarchive.org", "archive.org") and not host.endswith(".archive.org"):
        return None
    return urlunsplit(("https", parts.netloc, parts.path, parts.query, ""))


def front_image_url(index: dict) -> str | None:
    """The 500-pixel front thumbnail from a Cover Art Archive index."""
    for img in index.get("images") or []:
        if not isinstance(img, dict):
            continue
        if not (img.get("front") or "Front" in (img.get("types") or [])):
            continue
        thumbs = img.get("thumbnails") or {}
        url = thumbs.get("500") or thumbs.get("large")
        if url:
            return _allowed_image_url(str(url))
    return None


def is_jpeg(data: bytes) -> bool:
    return data[:3] == b"\xff\xd8\xff"


# ---------------------------------------------------------------- HTTP


class Offline(Exception):
    """The internet (or the service) cannot be reached: stop asking for this run."""


class NotFound(Exception):
    """The service answered 404."""


class Transient(Exception):
    """A one-off failure (busy service, bad answer): the album is skipped, not cached.

    `throttled` is set for a 503 or a 429 (MusicBrainz's "slow down"), with the
    server's Retry-After in seconds when it sent one."""

    def __init__(self, message: str, throttled: bool = False, retry_after: float | None = None):
        super().__init__(message)
        self.throttled, self.retry_after = throttled, retry_after


def _retry_after(headers: Any) -> float | None:
    try:
        return float((headers or {}).get("Retry-After"))
    except (TypeError, ValueError):
        return None


def http_get(url: str, accept: str, timeout: float = TIMEOUT_SEC) -> bytes:
    """GET `url` with the project's User-Agent and a timeout; the body, at most
    MAX_IMAGE_BYTES. Raises Offline, NotFound or Transient — nothing else."""
    req = Request(url, headers={"User-Agent": USER_AGENT, "Accept": accept})  # noqa: S310 - opened only by hap_common.http_open
    try:
        with http_open(req, timeout) as resp:
            data = resp.read(MAX_IMAGE_BYTES + 1)
    except HTTPError as e:
        if e.code == 404:
            raise NotFound(url) from e
        throttled = e.code in (429, 503)
        raise Transient(
            f"HTTP {e.code} from {urlsplit(url).hostname}",
            throttled=throttled,
            retry_after=_retry_after(e.headers) if throttled else None,
        ) from e
    except (URLError, OSError) as e:  # DNS, refused, timeout: no network, or the site is down
        raise Offline(str(getattr(e, "reason", e))) from e
    if len(data) > MAX_IMAGE_BYTES:
        raise Transient(f"answer too large from {urlsplit(url).hostname}")
    return data


class RateLimiter:
    """At most one call per `interval` seconds."""

    def __init__(
        self,
        interval: float = MIN_INTERVAL_SEC,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.interval, self.clock, self.sleep = interval, clock, sleep
        self._next = float("-inf")
        self._lock = threading.Lock()

    def wait(self) -> None:
        # Several lookups may run at once (see LOOKUP_WORKERS): each takes its slot
        # under the lock, then sleeps outside it.
        with self._lock:
            now = self.clock()
            start = max(now, self._next)
            self._next = start + self.interval
        if start > now:
            self.sleep(start - now)


class Lookup(NamedTuple):
    status: str  # 'match' | 'no_match' | 'uncertain' (a candidate, maybe) | 'no_art'
    group: str = ""  # MusicBrainz release-group id
    found: str = ""  # "Artist — Title" as MusicBrainz writes it
    image_url: str = ""
    detail: str = ""


class CoverFinder:
    """MusicBrainz + the Cover Art Archive, with a rate limit per host and an on-disk cache.

    `fetch(url, accept) -> bytes` does the HTTP (tests pass a fake); `clock`, `sleep`
    and `now` drive the rate limit and the cache's age.
    """

    def __init__(
        self,
        cache_dir: str | os.PathLike,
        fetch: Callable[[str, str], bytes] | None = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        now: Callable[[], float] = time.time,
    ):
        self.cache_path = Path(cache_dir) / "covers.json"
        self.image_dir = Path(cache_dir) / "covers"
        self.fetch = fetch or http_get
        self.clock, self.sleep, self.now = clock, sleep, now
        data = read_json_dict(self.cache_path) or {}
        albums = data.get("albums") if data.get("version") == CACHE_VERSION else None
        self.entries: dict[str, dict] = albums if isinstance(albums, dict) else {}
        self.limiters: dict[str, RateLimiter] = {}
        self.offline = False
        self._unsaved = 0
        self._lock = threading.RLock()
        self._searches: dict[str, list[dict]] = {}

    # -- cache

    @staticmethod
    def key(artist: str, album: str) -> str:
        return f"{norm(artist)}\x1f{norm(clean_album(album))}"

    def _cached(self, key: str) -> Lookup | None:
        e = self.entries.get(key)
        if not isinstance(e, dict) or e.get("status") not in (
            "match",
            "no_match",
            "uncertain",
            "no_art",
        ):
            return None
        if e["status"] != "match" and self.now() - float(e.get("when", 0)) > NEGATIVE_TTL_SEC:
            return None
        return Lookup(
            e["status"],
            e.get("group", ""),
            e.get("found", ""),
            e.get("image_url", ""),
            e.get("detail", ""),
        )

    def _remember(self, key: str, look: Lookup) -> None:
        with self._lock:
            self.entries[key] = {**look._asdict(), "when": int(self.now())}
            self._unsaved += 1
            if self._unsaved >= SAVE_EVERY:
                self.save()

    def save(self) -> None:
        with self._lock:
            if not self._unsaved:
                return
            with contextlib.suppress(OSError):
                write_json(
                    self.cache_path,
                    {"version": CACHE_VERSION, "albums": dict(self.entries)},
                    atomic=True,
                )
                self._unsaved = 0

    # -- network

    def _get(self, url: str, accept: str) -> bytes:
        if self.offline:
            raise Offline("offline")
        host = urlsplit(url).hostname or ""
        with self._lock:
            limiter = self.limiters.setdefault(
                host, RateLimiter(MIN_INTERVAL_SEC, self.clock, self.sleep)
            )
        for pause in (*BACKOFF_SEC, None):
            limiter.wait()
            try:
                return self.fetch(url, accept)
            except Offline:
                self.offline = True
                raise
            except Transient as e:
                if pause is None or not e.throttled:
                    raise
                wait = max(pause, min(e.retry_after or 0.0, RETRY_AFTER_MAX_SEC))
                self.sleep(wait)
        raise Transient(url)  # pragma: no cover - the loop always returns or raises

    def _json(self, url: str) -> dict:
        try:
            data = json.loads(self._get(url, "application/json").decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            raise Transient(f"unreadable answer from {urlsplit(url).hostname}") from e
        if not isinstance(data, dict):
            raise Transient(f"unexpected answer from {urlsplit(url).hostname}")
        return data

    def lookup(self, artist: str, album: str) -> Lookup:
        """The album's release group and front-cover URL, from the cache or the network.

        Raises Offline (nothing cached; the caller stops for this run) or Transient.
        """
        key = self.key(artist, album)
        hit = self._cached(key)
        if hit is not None:
            return hit
        groups = self._json(search_url(artist, album)).get("release-groups") or []
        status, group, detail = choose_group(
            artist, album, groups if isinstance(groups, list) else []
        )
        if group is None:
            look = Lookup(status, detail=detail)
        else:
            names = credit_names(group)
            found = f"{names[0] if names else artist} — {group.get('title', album)}"
            try:
                index = self._json(CAA_INDEX_URL.format(id=quote(str(group["id"]), safe="")))
                url = front_image_url(index)
            except NotFound:
                url = None
            if status == "match" and not url:
                status = "no_art"
            look = Lookup(status, str(group["id"]), found, url or "", detail)
        self._remember(key, look)
        return look

    # -- the cover editor: other choices, and a choice made by hand

    def search(self, text: str, limit: int = CANDIDATE_LIMIT) -> list[dict]:
        """Release groups for free text ("artist album"), best first, for the owner to pick.

        Each: {group, title, artist, year, type, thumb} — `thumb` is the archive's
        250-pixel front image, which the browser loads itself (404 when it has none).
        """
        text = " ".join(text.split())
        if not text:
            return []
        with self._lock:
            hit = self._searches.get(text)
        if hit is not None:
            return hit
        url = f"{MB_SEARCH_URL}?query={quote(text)}&fmt=json&limit={int(limit)}"
        groups = self._json(url).get("release-groups") or []
        out = []
        for g in groups if isinstance(groups, list) else []:
            if not isinstance(g, dict) or not g.get("id"):
                continue
            names = credit_names(g)
            gid = str(g["id"])
            out.append(
                {
                    "group": gid,
                    "title": str(g.get("title") or ""),
                    "artist": names[0] if names else "",
                    "year": str(g.get("first-release-date") or "")[:4],
                    "type": str(g.get("primary-type") or ""),
                    "thumb": CAA_THUMB_URL.format(id=quote(gid, safe="")),
                }
            )
        with self._lock:
            self._searches[text] = out
        return out

    def candidates(self, artist: str, album: str) -> list[dict]:
        """Other choices for one album: its exact search first, then a looser one."""
        seen: set[str] = set()
        out: list[dict] = []
        queries = []
        if artist and album:
            queries.append(search_query(artist, album))
        queries.append(f"{artist} {clean_album(album)}".strip())
        for q in queries:
            for c in self.search(q):
                if c["group"] not in seen:
                    seen.add(c["group"])
                    out.append(c)
            if len(out) >= ENOUGH_CANDIDATES:
                break  # a search costs a second of MusicBrainz: the loose one only if needed
        return out

    def choose(self, group: str, found: str = "") -> Lookup:
        """The cover of one release group, picked by hand (raises NotFound when it has none)."""
        index = self._json(CAA_INDEX_URL.format(id=quote(str(group), safe="")))
        url = front_image_url(index)
        if not url:
            raise NotFound(f"no front cover for {group}")
        return Lookup("match", str(group), found, url)

    def image_path(self, look: Lookup) -> Path:
        return self.image_dir / f"{re.sub(r'[^0-9A-Za-z-]', '_', look.group)}.jpg"

    def image(self, look: Lookup) -> bytes:
        """The cover's JPEG bytes, from the image cache or the archive."""
        path = self.image_path(look)
        with contextlib.suppress(OSError):
            data = path.read_bytes()
            if is_jpeg(data):
                return data
        url = _allowed_image_url(look.image_url)
        if url is None:
            raise Transient("the cover's address is not the Cover Art Archive's")
        data = self._get(url, "image/jpeg")
        if not is_jpeg(data):
            raise Transient("the archive did not send a JPEG")
        with contextlib.suppress(OSError):
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_name(path.name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, path)
        return data


# ---------------------------------------------------------------- the audit


@dataclass
class AuditAlbum:
    """One album folder of a HAP map: where its tracks are, and what the audit found."""

    target: str  # the share it belongs to
    rel: str  # folder relative to the map root, POSIX separators
    local: list[tuple[str, str]] = field(default_factory=list)  # (rel, abs path), audio only
    remote: list[tuple[str, int]] = field(default_factory=list)  # (rel, size) on the player
    artist: str = ""
    album: str = ""
    status: str = ""  # one of STATUSES ('' until checked)
    detail: str = ""  # the candidate's name, the reason, or the unsupported extension
    look: Lookup | None = None
    custom: bytes | None = None  # a JPEG the owner gave in the cover editor

    @property
    def applicable(self) -> bool:
        """Is there a cover to apply? (found, uncertain with a candidate's, or the owner's)"""
        if self.custom:
            return self.status != "unsupported"
        return self.status in ("found", "uncertain") and bool(self.look and self.look.image_url)

    @property
    def ticked_by_default(self) -> bool:
        return self.status in ("found", "custom") and self.applicable

    @property
    def found(self) -> str:
        """MusicBrainz's name for it, when it has one."""
        return self.look.found if self.look else ""


def album_folders(
    target: str, local: Iterable[tuple[str, str]], remote: dict[str, int]
) -> list[AuditAlbum]:
    """Every folder holding audio, on this machine or on the player, sorted by path.

    Tracks at the root of a share have no album folder and are left out.
    """
    by_dir: dict[str, AuditAlbum] = {}

    def album(rel: str) -> AuditAlbum | None:
        d = posixpath.dirname(rel)
        if not d:
            return None
        return by_dir.setdefault(d, AuditAlbum(target, d))

    for rel, path in local:
        a = album(rel) if is_audio(rel) else None
        if a is not None:
            a.local.append((rel, path))
    for rel, size in remote.items():
        a = album(rel) if is_audio(rel) else None
        if a is not None:
            a.remote.append((rel, size))
    for a in by_dir.values():
        a.local.sort()
        a.remote.sort()
    return [by_dir[d] for d in sorted(by_dir, key=str.lower)]


def check_art(
    album: AuditAlbum,
    read_remote: Callable[[str, int], Tags] | None = None,
    embedded_on_player: Callable[[str, int], bool] | None = None,
) -> None:
    """Does the album already show a cover? Sets `status` to 'has_art' or leaves it ''
    (missing), and fills the artist and album the lookup will use.

    The local copy decides when there is one: its first tracks are read. The player's
    copy counts when HAP Sync embedded the art there itself (`embedded_on_player`), or
    when the album is only on the player (then its tracks are read over the share).
    """
    from hap_embed import can_embed

    tags = [read_file_tags(p) for _rel, p in album.local[:SAMPLE_TRACKS]]
    has = bool(tags) and all(t.picture for t in tags)
    if not has and album.remote and embedded_on_player is not None:
        sample = album.remote[:SAMPLE_TRACKS]
        has = all(embedded_on_player(rel, size) for rel, size in sample)
    if not has and not album.local and album.remote and read_remote is not None:
        tags = [read_remote(rel, size) for rel, size in album.remote[:SAMPLE_TRACKS]]
        has = bool(tags) and all(t.picture for t in tags)
    info = album_identity(tags, album.rel)
    album.artist, album.album = info.artist, info.album
    if has:
        album.status = "has_art"
        return
    names = [rel for rel, _ in album.local] + [rel for rel, _ in album.remote]
    odd = sorted({os.path.splitext(n.lower())[1] for n in names if not can_embed(n)})
    if odd:
        album.status, album.detail = "unsupported", ", ".join(odd)


def look_up(album: AuditAlbum, finder: CoverFinder) -> None:
    """Find the cover of an album without one; sets its status and `look`."""
    if not album.artist or not album.album:
        album.status = "no_info"
        return
    try:
        look = finder.lookup(album.artist, album.album)
    except Offline:
        album.status = "offline"
        return
    except (Transient, NotFound) as e:
        album.status, album.detail = "error", str(e)
        return
    album.look = look
    if look.status == "match":
        album.status = "found"
    elif look.status == "uncertain":
        album.status, album.detail = "uncertain", look.detail
    else:
        album.status = "not_found"
        album.detail = "no_art" if look.status == "no_art" else "no_match"


def audit(
    albums: list[AuditAlbum],
    finder: CoverFinder,
    read_remote: Callable[[str, int], Tags] | None = None,
    embedded_on_player: Callable[[str, int], bool] | None = None,
    on_event: Callable[..., None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    player_shows: Callable[[AuditAlbum], bool] | None = None,
) -> list[AuditAlbum]:
    """Check every album's art, then look up the ones without. Writes nothing (but the
    lookup cache). Returns the albums missing a cover, in path order.

    `player_shows(album)`: True when the player's own catalogue already shows a cover
    for it; such an album is settled without reading a single file.

    `on_event(kind, **data)`: 'cover_check' (i, total, rel) every PROGRESS_EVERY albums,
    'cover_lookup' (i, total, rel), 'covers_offline' once, 'cover_result' (album).
    """
    emit = on_event or (lambda *a, **k: None)
    missing: list[AuditAlbum] = []
    for i, a in enumerate(albums, 1):
        if should_cancel and should_cancel():
            return missing
        if i == 1 or i % PROGRESS_EVERY == 0:
            emit("cover_check", i=i, total=len(albums), rel=a.rel)
        if player_shows is not None and player_shows(a):
            a.status = "has_art"
            continue
        try:
            check_art(a, read_remote, embedded_on_player)
        except Exception as e:  # an SMB read of the player's copy failed
            a.status, a.detail = "error", f"cannot read the tracks on the player ({e})"
        if a.status != "has_art":
            missing.append(a)
    told_offline = [False]
    lock = threading.Lock()

    def one(i: int, a: AuditAlbum) -> None:
        if should_cancel and should_cancel():
            return
        if not a.status:  # unsupported or unreadable: nothing to look up
            emit("cover_lookup", i=i, total=len(missing), rel=a.rel)
            look_up(a, finder)
        with lock:
            if a.status == "offline" and not told_offline[0]:
                told_offline[0] = True
                emit("covers_offline")
            emit("cover_result", album=a)

    try:
        with ThreadPoolExecutor(LOOKUP_WORKERS, thread_name_prefix="cover-lookup") as pool:
            for future in [pool.submit(one, i, a) for i, a in enumerate(missing, 1)]:
                future.result()
    finally:
        finder.save()
    return missing


def counts(albums: list[AuditAlbum], missing: list[AuditAlbum]) -> dict[str, int]:
    """{'albums', 'have', 'missing', <each status>: n} for the summary sentence."""
    out = {"albums": len(albums), "missing": len(missing)}
    out["have"] = out["albums"] - out["missing"]
    for status in STATUSES[1:]:
        out[status] = sum(a.status == status for a in missing)
    return out


def describe(a: AuditAlbum) -> str:
    """One English line for an album missing its cover (the CLI's report)."""
    who = f"{a.artist} — {a.album}" if a.artist or a.album else ""
    return {
        "found": f"found: {a.found}",
        "uncertain": f"uncertain: the closest is {a.found}"
        if a.detail
        else f"uncertain: MusicBrainz has several albums called {who}",
        "not_found": f"MusicBrainz knows {a.found} but has no cover for it"
        if a.detail == "no_art"
        else f"not found on MusicBrainz ({who})",
        "no_info": "no artist or album name in the tags or the folder names",
        "unsupported": f"format not supported ({a.detail})",
        "offline": "MusicBrainz could not be reached",
        "error": f"error: {a.detail}",
    }.get(a.status, a.status)
