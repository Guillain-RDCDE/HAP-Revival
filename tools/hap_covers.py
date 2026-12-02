#!/usr/bin/env python3
"""
hap_covers — a front cover for every album folder, before HAP Sync copies it.

Sony switches Gracenote off for the HAP-Z1ES and the HAP-S1 on 28 February 2027,
and with it the player's own way of fetching album covers. What still works is
what is in the album folder: the indexer shows a `cover.jpg` / `folder.jpg` /
`front.jpg` sitting next to the tracks, or art embedded in the files.

So HAP Sync gains one step. For each album folder it is about to copy (and, on
request, each album already on the player) that has neither a cover image nor
embedded art, it

1. reads the artist and the album from the tags (album artist first), or from
   the folder names (`Artist/Album (1994)/`) when the tags say nothing;
2. asks MusicBrainz for that album, and keeps the answer only when both the
   artist and the title match once case, accents and punctuation are set aside
   (a near miss or two albums of the same name are logged, never guessed);
3. takes its front cover from the Cover Art Archive, at the archive's 500-pixel
   size, which is already a JPEG (the project has no image library to resize
   with, and 500 px is plenty for the player's screen and its app);
4. saves it as `cover.jpg` in the album folder, or, if you prefer, only on the
   player's copy.

It never touches an audio file and never replaces an image that is already
there. An analysis (`plan`, `sync --dry-run`, the Analyze button) looks albums
up but writes no cover anywhere.

MusicBrainz asks for one request per second at most, and for a User-Agent that
says who is calling: both are kept here (one second between two requests to the
same host, a project User-Agent with no personal address). Every request has a
timeout; when the internet cannot be reached the step stops quietly for the run
and the sync goes on. Answers are cached in `.hap_sync_cache/covers.json` (and
the images in `.hap_sync_cache/covers/`), so a second run asks nothing again;
an album that found no cover is asked again after 30 days.

Tags are read with the standard library only: FLAC, MP3 (ID3v2 and v1), M4A /
ALAC, DSF, WAV and AIFF. Other formats fall back on the folder names.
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
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, NamedTuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit, urlunsplit
from urllib.request import Request

import hap_update

from hap_common import http_open, read_json_dict, write_json
from hap_library import _fold
from hap_media import COVER_NAMES, is_audio

#: Who is asking, as MusicBrainz wants it: a name, a version, and where to find the project.
USER_AGENT = f"HAP-Revival/{hap_update.VERSION} ( https://github.com/{hap_update.REPO} )"
MB_SEARCH_URL = "https://musicbrainz.org/ws/2/release-group/"
CAA_INDEX_URL = "https://coverartarchive.org/release-group/{id}"
#: Seconds before a request is given up. Generous: the archive redirects to archive.org.
TIMEOUT_SEC = 20.0
#: At most one request per second to each host (MusicBrainz's rule; the archive gets the same).
MIN_INTERVAL_SEC = 1.0
#: After a 503 (MusicBrainz busy) or a 429, wait this long before the single retry.
RETRY_PAUSE_SEC = 2.0
#: The name a found cover is saved under: the first one the player's indexer looks for.
COVER_FILE = "cover.jpg"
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
CACHE_VERSION = 1

#: What happened to one album folder.
STATUSES = ("added", "would_add", "no_match", "uncertain", "no_art", "no_info", "offline", "error")
#: The statuses that leave an album without a cover, for the summary line.
SKIPPED = ("no_match", "uncertain", "no_art", "no_info", "offline", "error")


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


def search_url(artist: str, album: str) -> str:
    def phrase(text: str) -> str:
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'

    query = f"releasegroup:{phrase(clean_album(album))} AND artist:{phrase(artist)}"
    return f"{MB_SEARCH_URL}?query={quote(query)}&fmt=json&limit={SEARCH_LIMIT}"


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
        return "uncertain", None, ""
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
        return "uncertain", None, f"{names[0] if names else '?'} — {best.get('title')}"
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
    """A one-off failure (busy service, bad answer): the album is skipped, not cached."""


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
        raise Transient(f"HTTP {e.code} from {urlsplit(url).hostname}") from e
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

    def wait(self) -> None:
        now = self.clock()
        if now < self._next:
            self.sleep(self._next - now)
            now = self._next
        self._next = now + self.interval


class Lookup(NamedTuple):
    status: str  # 'match' | 'no_match' | 'uncertain' | 'no_art'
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
        self.entries[key] = {**look._asdict(), "when": int(self.now())}
        self._unsaved += 1
        if self._unsaved >= SAVE_EVERY:
            self.save()

    def save(self) -> None:
        if not self._unsaved:
            return
        with contextlib.suppress(OSError):
            write_json(
                self.cache_path, {"version": CACHE_VERSION, "albums": self.entries}, atomic=True
            )
            self._unsaved = 0

    # -- network

    def _get(self, url: str, accept: str) -> bytes:
        if self.offline:
            raise Offline("offline")
        host = urlsplit(url).hostname or ""
        limiter = self.limiters.setdefault(
            host, RateLimiter(MIN_INTERVAL_SEC, self.clock, self.sleep)
        )
        for attempt in (1, 2):
            limiter.wait()
            try:
                return self.fetch(url, accept)
            except Offline:
                self.offline = True
                raise
            except Transient:
                if attempt == 2:
                    raise
                self.sleep(RETRY_PAUSE_SEC)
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
            look = Lookup("match" if url else "no_art", str(group["id"]), found, url or "")
        self._remember(key, look)
        return look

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


# ---------------------------------------------------------------- albums


def has_cover(names: Iterable[str]) -> bool:
    """Does a folder holding these file names already have a cover image the player reads?"""
    return any(n.lower() in COVER_NAMES for n in names)


@dataclass
class Album:
    """One album folder that has no cover image yet."""

    rel: str  # folder relative to the map root, POSIX separators
    local: list[str] = field(default_factory=list)  # absolute paths of its local audio files
    remote: list[tuple[str, int]] = field(default_factory=list)  # (rel, size) on the player
    local_dir: str | None = None  # the folder on this machine, if it is here


def albums_to_cover(
    local: Iterable[tuple[str, str]],
    remote: dict[str, int],
    sending: Iterable[str],
    existing: bool,
) -> list[Album]:
    """The album folders that need a cover.

    `local` is every (rel, path) of the map's source folder, `remote` the player's
    index, `sending` the files about to be copied. A folder counts when it holds a
    track about to be copied (or, with `existing`, a track already on the player)
    and neither copy of it has a cover image. Tracks at the very root of a share
    have no album folder and are left alone.
    """
    local_by_dir: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for rel, path in local:
        local_by_dir[posixpath.dirname(rel)].append((posixpath.basename(rel), path))
    remote_by_dir: dict[str, list[tuple[str, int]]] = defaultdict(list)
    for rel, size in remote.items():
        remote_by_dir[posixpath.dirname(rel)].append((rel, size))
    wanted = {posixpath.dirname(r) for r in sending if is_audio(r)}
    if existing:
        wanted |= {d for d, files in remote_by_dir.items() if any(is_audio(r) for r, _ in files)}
    out = []
    for d in sorted(wanted, key=str.lower):
        if not d:
            continue
        names = [n for n, _ in local_by_dir.get(d, [])]
        names += [posixpath.basename(r) for r, _ in remote_by_dir.get(d, [])]
        if has_cover(names):
            continue
        tracks = sorted(p for n, p in local_by_dir.get(d, []) if is_audio(n))
        out.append(
            Album(
                rel=d,
                local=tracks,
                remote=sorted((r, s) for r, s in remote_by_dir.get(d, []) if is_audio(r)),
                local_dir=os.path.dirname(tracks[0]) if tracks else None,
            )
        )
    return out


class CoverResult(NamedTuple):
    """What the cover step did for one album folder."""

    rel: str
    status: str  # one of STATUSES
    artist: str = ""
    album: str = ""
    detail: str = ""  # MusicBrainz's name for it when found; the reason when not
    upload: str = ""  # local file to send to the player as <rel>/cover.jpg ('' for none)
    size: int = 0
    in_source: bool = False  # saved in the source folder (else: only for the player's copy)


@dataclass
class CoverOptions:
    """How the cover step runs.

    mode      'source': save cover.jpg in the source album folder (the sync then carries
              it); 'player': leave your folders alone, send it to the player's copy only.
    existing  also albums already on the player, not only those about to be copied.
    dry_run   look albums up, write nothing (the plan says what would be added).
    """

    mode: str
    finder: CoverFinder
    existing: bool = False
    dry_run: bool = False
    on_event: Callable[..., None] | None = None
    should_cancel: Callable[[], bool] | None = None


def write_cover(folder: str, data: bytes) -> str | None:
    """Save `data` as cover.jpg in `folder`; None (nothing written) when the folder has
    gained a cover image meanwhile. Written under a temporary name, then renamed."""
    if has_cover(os.listdir(folder)):
        return None
    target = os.path.join(folder, COVER_FILE)
    tmp = os.path.join(folder, "." + COVER_FILE + ".hapsync_part")
    try:
        with open(tmp, "wb") as fh:
            fh.write(data)
        if os.path.exists(target):  # never replace an image, even one that just appeared
            return None
        os.replace(tmp, target)
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp)
    return target


def _sample_tags(album: Album, open_remote: Callable[[str, int], Any] | None) -> list[Tags]:
    if album.local:
        return [read_file_tags(p) for p in album.local[:SAMPLE_TRACKS]]
    if open_remote is None:
        return []
    return [
        read_tags(open_remote(rel, size), rel, size) for rel, size in album.remote[:SAMPLE_TRACKS]
    ]


def cover_album(  # noqa: C901 - one early return per way an album can end up without a cover
    album: Album, opts: CoverOptions, open_remote: Callable[[str, int], Any] | None = None
) -> CoverResult | None:
    """Find, fetch and place the cover of one album; None when it needs none (embedded art)."""
    rel = album.rel
    try:
        tags = _sample_tags(album, open_remote)
    except Exception as e:  # an SMB read of the player's copy failed
        return CoverResult(rel, "error", detail=f"cannot read the tracks on the player ({e})")
    info = album_identity(tags, rel)
    if info.picture:
        return None
    if not info.artist or not info.album:
        return CoverResult(rel, "no_info", info.artist, info.album)
    r = CoverResult(rel, "", info.artist, info.album)
    try:
        look = opts.finder.lookup(info.artist, info.album)
    except Offline:
        return r._replace(status="offline")
    except (Transient, NotFound) as e:
        return r._replace(status="error", detail=str(e))
    if look.status != "match":
        return r._replace(status=look.status, detail=look.detail or look.found)
    r = r._replace(detail=look.found)
    if opts.dry_run:
        return r._replace(
            status="would_add", in_source=opts.mode == "source" and bool(album.local_dir)
        )
    try:
        data = opts.finder.image(look)
    except Offline:
        return r._replace(status="offline")
    except NotFound:
        return r._replace(status="no_art")
    except Transient as e:
        return r._replace(status="error", detail=str(e))
    if opts.mode == "source" and album.local_dir:
        try:
            saved = write_cover(album.local_dir, data)
        except OSError as e:
            return r._replace(status="error", detail=f"cannot write in {album.local_dir} ({e})")
        if saved is None:
            return None  # a cover appeared meanwhile: nothing to do
        return r._replace(status="added", upload=saved, size=len(data), in_source=True)
    return r._replace(status="added", upload=str(opts.finder.image_path(look)), size=len(data))


def run(
    albums: list[Album], opts: CoverOptions, open_remote: Callable[[str, int], Any] | None = None
) -> list[CoverResult]:
    """The cover step over a list of album folders.

    `opts.on_event(kind, **data)` reports 'cover_lookup' (i, total, rel) before each
    album, 'cover_result' (result) after it, and 'covers_offline' once, the first
    time the internet cannot be reached. `opts.should_cancel()` is polled between albums.
    """
    emit = opts.on_event or (lambda *a, **k: None)
    results: list[CoverResult] = []
    told_offline = False
    try:
        for i, album in enumerate(albums, 1):
            if opts.should_cancel and opts.should_cancel():
                break
            emit("cover_lookup", i=i, total=len(albums), rel=album.rel)
            r = cover_album(album, opts, open_remote)
            if r is None:
                continue
            if r.status == "offline" and not told_offline:
                told_offline = True
                emit("covers_offline")
            results.append(r)
            emit("cover_result", result=r)
    finally:
        opts.finder.save()
    return results


def summary(results: Iterable[CoverResult]) -> dict[str, int]:
    """{'added', 'would_add', 'skipped', 'uncertain'} counts for a summary line."""
    results = list(results)
    return {
        "added": sum(r.status == "added" for r in results),
        "would_add": sum(r.status == "would_add" for r in results),
        "skipped": sum(r.status in SKIPPED for r in results),
        "uncertain": sum(r.status == "uncertain" for r in results),
    }


def describe(r: CoverResult) -> str:
    """One English line for a result (the CLI's log and the plan file)."""
    who = f"{r.artist} — {r.album}" if r.artist or r.album else ""
    if r.status == "added":
        where = "saved in your folder" if r.in_source else "for the HAP's copy only"
        return f"+ {r.rel}/{COVER_FILE}  ({r.detail}) — {where}"
    if r.status == "would_add":
        where = "in your folder" if r.in_source else "on the HAP's copy only"
        return f"? {r.rel}: would get {COVER_FILE} {where} ({r.detail})"
    reason = {
        "no_match": f"no MusicBrainz album matches {who}",
        "uncertain": f"not sure: the closest MusicBrainz album is {r.detail}"
        if r.detail
        else f"MusicBrainz has several albums called {who}",
        "no_art": f"MusicBrainz knows {r.detail or who} but has no front cover for it",
        "no_info": "no artist or album in the tags or the folder names",
        "offline": "MusicBrainz could not be reached",
        "error": r.detail,
    }.get(r.status, r.status)
    return f"· {r.rel}: no cover — {reason}"
