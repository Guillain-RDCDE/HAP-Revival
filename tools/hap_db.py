#!/usr/bin/env python3
"""
The player's whole library in one download, the way Sony's own app gets it.

The HAP keeps its catalogue in SQLite (`hdd_browse.db`, see docs/09-disk-layout.md)
and hands a copy to any client that asks the `database` service:

    POST /sony/database  downloadByDiff
         {"uri": "database:<udn>?dbType=hdd&dbSerial=<s>&originalVersion=<v>"}
    -> {"dbType": "hdd", "type": "all",  "location": ".../database/storage/hdd_browse.db"}
    -> {"dbType": "hdd", "type": "diff", "location": ".../database/storage/hdd_history.db"}
    -> {"dbType": "hdd", "type": "none", "location": ""}          (already up to date)

`type: "all"` is the whole catalogue (about 60 MB for an 80 000-track library, 15 s
on the LAN); `"diff"` is a small SQLite file of the player's last SQL statements,
replayed here onto the cached copy. Measured 2026-12-02, research/notes/
2026-12-02-database-download.md. Compare with `hap_library.py harvest`: 92 minutes
for the same library over the REST API.

The answers the REST API gives (`/sony/contentdb/v100`) are rebuilt from the cached
file by `Catalog`, in the same shapes as `hap_library`, so a client can switch
between the two.

The cache is kept in ~/.hap-revival/, outside the repository: it is the owner's
library and must never be committed.

Requires: Python 3.10+, stdlib only.

Usage:
    python tools/hap_db.py <ip> sync              # download or update the cache
    python tools/hap_db.py <ip> status            # local and player versions
    python tools/hap_db.py <ip> counts
    python tools/hap_db.py <ip> albums --limit 20
    python tools/hap_db.py <ip> album-tracks 9907
    python tools/hap_db.py <ip> artists
    python tools/hap_db.py <ip> artist-albums 2885
    python tools/hap_db.py <ip> playlists
    python tools/hap_db.py <ip> playlist-tracks 1
    python tools/hap_db.py <ip> favorites
    python tools/hap_db.py <ip> thumbnail 9907 cover.jpg
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import posixpath
import re
import sqlite3
import sys
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from urllib.error import HTTPError, URLError

import hap_update

from hap_client import (
    DEFAULT_CLIENT_ID,
    RpcReply,
    rpc_post,
    upnp_description,
    upnp_field,
)
from hap_common import API_PORT, UPNP_PORT, USER_CACHE_DIR, http_open, safe_name
from hap_library import Page, decode_payload

DB_TYPE_HDD = "hdd"

#: What a client with no copy sends: the app's empty serial becomes "0", and its
#: missing modify number stays -1 (CommonControl.updateLocalDatabase).
NO_SERIAL = "0"
NO_VERSION = -1

# The RPCs answer in well under a second; the file itself takes ~15 s for 60 MB.
# Generous anyway: the player is slow when it is busy, and someone may be listening.
DEFAULT_TIMEOUT_SEC = 120.0
DOWNLOAD_TIMEOUT_SEC = 300.0

# A sync is at most: one full download, then one call that confirms nothing moved
# while it was being read. A third round only happens when the library changed
# under the download, which is the case the loop exists for.
MAX_SYNC_ROUNDS = 3

#: Ranges fetched at once for the catalogue file (see DatabaseClient.fetch).
DOWNLOAD_STREAMS = 2

CACHE_DIR = USER_CACHE_DIR

# Tables and columns, by Sony's own numbers (CommonDao.java: OBJECTID 0x3601,
# DEFINE table 0xF0FF, SQLSTATEMENT 0xF080, SQLTEXTPARAM 0xF081):
#   FTF0FF  PROP3601 id, PROPFFF0 int, PROPFFF1 text; id 0 = version, id 1 = serial
#   FTF080  PROP3601 history id, PROPC031 SQL, PROPC034 auto-sync flag   (diff file)
#   FTF081  PROP3601 order, PROPC030 history id, PROPC032 text, PROPC033 blob

# A diff may only change rows. Anything else in it is refused, not executed.
_ALLOWED_DIFF_SQL = re.compile(r"\s*(INSERT|UPDATE|DELETE|REPLACE)\b", re.IGNORECASE)

#: `PROP304B` -> the REST API's `codec_type` (checked on one track of each, live).
CODEC_TYPES: dict[int, str] = {
    49: "flac",
    81: "mp3",
    97: "aac",
    65: "alac",
    129: "wma",
    17: "wav",
    33: "aiff",
    # DSD (a HAP-S1, 0019404R): the REST track keeps the library's rate, the DSD
    # rate / 32 (hap_media.dsd_rate_hz), and so does this copy.
    145: "dsf",
    146: "dsdiff",
    0: "",
}

#: `PROP087E` -> `favorite_type`. 1 is "favorite": the 399 rows with it are the 399
#: tracks `services/favorite/tracks` lists. 2 for "dislike" is Sony's third value
#: and has not been seen on a real player.
FAVORITE_TYPES: dict[int, str] = {0: "normal", 1: "favorite", 2: "dislike"}

CONTENTDB = "/sony/contentdb/v100"


class DatabaseSyncError(Exception):
    """The player did not hand over its database, or what it sent is unusable."""


# ---------------------------------------------------------------- the protocol


def database_uri(uuid_short: str, db_type: str, serial: str, version: int) -> str:
    """The `uri` of checkSameDatabase and downloadByDiff, built as the app builds it.

    The player reads `dbType` from the query string. Without it — the URI that
    the 2026-05 tests sent, mangled by the shell — it answers `dbType: ""` with an
    empty `location`, which is the bug those notes chased.
    """
    return f"database:{uuid_short}?dbType={db_type}&dbSerial={serial}&originalVersion={version}"


@dataclass
class DatabaseClient:
    """The player's `database` service, and the files it points at."""

    host: str
    port: int = API_PORT
    upnp_port: int = UPNP_PORT
    timeout: float = DEFAULT_TIMEOUT_SEC
    download_timeout: float = DOWNLOAD_TIMEOUT_SEC
    client_id: str = DEFAULT_CLIENT_ID
    #: Byte ranges downloaded side by side (1: one plain GET).
    streams: int = DOWNLOAD_STREAMS
    _uuid: str | None = None

    def uuid_short(self) -> str:
        """The UDN from `hap.xml`, minus `uuid:`, as the app strips it (`substring(5)`)."""
        if self._uuid is None:
            xml = upnp_description(self.host, port=self.upnp_port, timeout=self.timeout)
            udn = upnp_field(xml, "UDN")
            if not udn:
                raise DatabaseSyncError("no <UDN> in the player's hap.xml")
            self._uuid = udn.removeprefix("uuid:")
        return self._uuid

    def _call(self, method: str, serial: str, version: int, db_type: str) -> dict:
        uri = database_uri(self.uuid_short(), db_type, serial, version)
        reply: RpcReply = rpc_post(
            self.host,
            "database",
            method,
            "1.0",
            [{"uri": uri}],
            port=self.port,
            timeout=self.timeout,
            client_id=self.client_id,
        )
        if not reply.ok or not isinstance(reply.body, dict):
            raise DatabaseSyncError(f"{method}: {reply.error or reply.rpc_error or reply.body}")
        result = reply.body.get("result")
        if not isinstance(result, list) or not result or not isinstance(result[0], dict):
            raise DatabaseSyncError(f"{method}: no result in {reply.body}")
        return result[0]

    def check_same(self, serial: str, version: int, db_type: str = DB_TYPE_HDD) -> dict:
        """`{isSameVersion, isSameName, type}`; `type` is what downloadByDiff would send."""
        return self._call("checkSameDatabase", serial, version, db_type)

    def download_by_diff(self, serial: str, version: int, db_type: str = DB_TYPE_HDD) -> dict:
        """`{dbType, type, location}`. Only says where the file is: see `fetch`."""
        return self._call("downloadByDiff", serial, version, db_type)

    def fetch(self, location: str, dest: Path) -> tuple[int, float]:
        """GET `location` into `dest`, through a `.part` file. Returns (bytes, seconds).

        In `streams` byte ranges side by side when the player offers ranges (it
        does: `Accept-Ranges: bytes`), which measured 13.5 s instead of 15.2 s for
        61 MB on 2026-12-03 — the player's own disk is the limit beyond two. One
        plain stream otherwise.
        """
        if not location:
            raise DatabaseSyncError("the player gave no location")
        part = dest.with_name(dest.name + ".part")
        part.parent.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        try:
            size = self._fetch_ranges(location, part) if self.streams > 1 else None
            if size is None:
                size = self._fetch_whole(location, part)
        except (HTTPError, URLError, OSError, http.client.HTTPException) as e:
            part.unlink(missing_ok=True)
            raise DatabaseSyncError(f"download of {location} failed: {e}") from e
        except DatabaseSyncError:
            part.unlink(missing_ok=True)
            raise
        os.replace(part, dest)
        return size, time.monotonic() - started

    def _fetch_whole(self, location: str, part: Path) -> int:
        size = 0
        with http_open(location, timeout=self.download_timeout) as resp, part.open("wb") as f:
            expected = resp.headers.get("Content-Length")
            while chunk := resp.read(1 << 16):
                f.write(chunk)
                size += len(chunk)
        if expected is not None and int(expected) != size:
            raise DatabaseSyncError(f"{location}: got {size} of {expected} bytes")
        return size

    def _fetch_ranges(self, location: str, part: Path) -> int | None:
        """The file in `streams` ranges into `part`; None when the server has no ranges."""
        probe = _ranged(location, "bytes=0-0")
        with http_open(probe, timeout=self.timeout) as resp:
            resp.read()
            match = re.fullmatch(r"bytes 0-0/(\d+)", resp.headers.get("Content-Range", ""))
            if resp.status != 206 or match is None:
                return None
        total = int(match.group(1))
        if total < (1 << 20):
            return None  # small: one request is quicker than several
        step = -(-total // self.streams)
        spans = [(lo, min(lo + step, total) - 1) for lo in range(0, total, step)]
        with part.open("wb") as f:
            f.truncate(total)
        errors: list[BaseException] = []

        def get(span: tuple[int, int]) -> None:
            lo, hi = span
            req = _ranged(location, f"bytes={lo}-{hi}")
            try:
                with http_open(req, timeout=self.download_timeout) as resp, part.open("r+b") as f:
                    if resp.status != 206:
                        raise DatabaseSyncError(
                            f"{location}: range {lo}-{hi} answered {resp.status}"
                        )
                    f.seek(lo)
                    got = 0
                    while chunk := resp.read(1 << 16):
                        f.write(chunk)
                        got += len(chunk)
                if got != hi - lo + 1:
                    raise DatabaseSyncError(f"{location}: range {lo}-{hi} got {got} bytes")
            except BaseException as e:  # reported below, in the caller's thread
                errors.append(e)

        threads = [threading.Thread(target=get, args=(span,), daemon=True) for span in spans]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        if errors:
            raise errors[0]
        return total


def _ranged(url: str, span: str) -> urllib.request.Request:
    return urllib.request.Request(url, headers={"Range": span})  # noqa: S310 - opened only by http_open


# ---------------------------------------------------------------- the local copy


def cache_path(host: str) -> Path:
    """Where the copy of one player's catalogue is kept."""
    return CACHE_DIR / f"hdd_browse-{safe_name(host)}.db"


def _connect(path: Path, *, readonly: bool) -> sqlite3.Connection:
    mode = "ro" if readonly else "rw"
    uri = f"file:{urllib.parse.quote(str(path))}?mode={mode}"
    db = sqlite3.connect(uri, uri=True)
    db.text_factory = lambda raw: decode_payload(raw)
    return db


def local_state(path: Path) -> tuple[str, int]:
    """(dbSerial, originalVersion) of a cached copy; ("0", -1) when there is none.

    Row 0 of the define table holds the modify number, row 1 the serial — the
    player's creation timestamp of its database (TableInfoDao.java).
    """
    if not path.exists():
        return NO_SERIAL, NO_VERSION
    db = _connect(path, readonly=True)
    try:
        rows = dict(
            (r[0], (r[1], r[2]))
            for r in db.execute("SELECT PROP3601, PROPFFF0, PROPFFF1 FROM FTF0FF")
        )
    except sqlite3.DatabaseError:
        return NO_SERIAL, NO_VERSION
    finally:
        db.close()
    version = rows.get(0, (None, None))[0]
    serial = rows.get(1, (None, None))[1]
    return (serial or NO_SERIAL), (int(version) if version is not None else NO_VERSION)


def check_database(path: Path) -> None:
    """Raise unless `path` is a sound SQLite file with the catalogue's define table."""
    try:
        db = _connect(path, readonly=True)
        try:
            ok = db.execute("PRAGMA quick_check").fetchone()[0]
            db.execute("SELECT count(*) FROM FTF0FF").fetchone()
        finally:
            db.close()
    except sqlite3.DatabaseError as e:
        raise DatabaseSyncError(f"{path.name} is not a usable database: {e}") from e
    if ok != "ok":
        raise DatabaseSyncError(f"{path.name} failed its integrity check: {ok}")


def _deny_schema_changes(action: int, *_args: object) -> int:
    if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_PRAGMA):
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def apply_diff(db_path: Path, history_path: Path) -> int:
    """Replay the player's history file onto the cached copy. Returns statements applied.

    As `CommonControl.diffDbSync` does: every statement with a history id above
    the copy's version, in order, each with its parameters in order (a blob when
    there is one, else the text); then the copy's version becomes the last id.
    All in one transaction: a failure leaves the copy as it was.
    """
    serial, version = local_state(db_path)
    hist = _connect(history_path, readonly=True)
    try:
        hist_serial = hist.execute("SELECT PROPFFF1 FROM FTF0FF WHERE PROP3601 = 1").fetchone()
        if not hist_serial or hist_serial[0] != serial:
            raise DatabaseSyncError("the diff is for another database serial")
        statements = hist.execute(
            "SELECT PROP3601, PROPC031 FROM FTF080 WHERE ? < PROP3601 ORDER BY PROP3601",
            (version,),
        ).fetchall()
        work = []
        for hid, sql in statements:
            params = [
                blob if blob else text
                for text, blob in hist.execute(
                    "SELECT PROPC032, PROPC033 FROM FTF081 WHERE PROPC030 = ? ORDER BY PROP3601",
                    (hid,),
                )
            ]
            work.append((hid, sql or "", params))
    except sqlite3.DatabaseError as e:
        raise DatabaseSyncError(f"unreadable diff: {e}") from e
    finally:
        hist.close()

    db = _connect(db_path, readonly=False)
    db.set_authorizer(_deny_schema_changes)
    try:
        with db:
            for hid, sql, params in work:
                if not _ALLOWED_DIFF_SQL.match(sql):
                    raise DatabaseSyncError(f"diff {hid}: refusing a statement: {sql[:60]!r}")
                db.execute(sql, params)
            if work:
                db.execute("UPDATE FTF0FF SET PROPFFF0 = ? WHERE PROP3601 = 0", (work[-1][0],))
    except sqlite3.DatabaseError as e:
        raise DatabaseSyncError(f"diff did not apply: {e}") from e
    finally:
        db.close()
    return len(work)


@dataclass
class SyncResult:
    """What one `sync` did. `kind` is the last answer: "none" means up to date."""

    kind: str
    serial: str
    version: int
    downloaded_bytes: int = 0
    download_seconds: float = 0.0
    applied: int = 0
    rounds: int = 0
    #: True when the player moved on during the download and another full copy
    #: was not fetched (`max_full`): the copy is a few plays behind, not broken.
    behind: bool = False


#: One sync at a time per program: HAP Manager's Covers tab and the web remote it
#: serves may both ask, and two downloads would write the same `.new` file.
_SYNC_LOCK = threading.Lock()


def sync(
    client: DatabaseClient, path: Path, progress=None, max_full: int | None = None
) -> SyncResult:
    """Bring the cached copy at `path` up to date with the player (one sync at a time)."""
    with _SYNC_LOCK:
        return _sync(client, path, progress, max_full)


def _sync(
    client: DatabaseClient, path: Path, progress=None, max_full: int | None = None
) -> SyncResult:
    """Bring the cached copy at `path` up to date with the player.

    The app's loop (CommonControl.updateLocalDatabase), plus one confirming call
    after a download, so a library that changed while the file was being read is
    caught: "all" replaces the file, "diff"/"diffAuto" are replayed onto it (and a
    diff that cannot be replayed falls back to a full copy), "none" ends it.

    `max_full` caps the full downloads of one call. The player offers no diff in
    practice (its history file is empty, seen 2026-12-03), so a track that ends
    during a 15 s download would cost a second 61 MB copy just for a play count;
    with `max_full=1` the copy stays that little behind (`behind`) until next time.
    """
    say = progress or (lambda _msg: None)
    out = SyncResult(kind="", serial=NO_SERIAL, version=NO_VERSION)
    force_full = False
    fulls = 0
    for _ in range(MAX_SYNC_ROUNDS):
        out.rounds += 1
        serial, version = (NO_SERIAL, NO_VERSION) if force_full else local_state(path)
        answer = client.download_by_diff(serial, version)
        kind = str(answer.get("type", ""))
        location = str(answer.get("location", ""))
        out.kind = kind
        if kind == "none":
            break
        if kind == "all":
            if max_full is not None and fulls >= max_full:
                out.behind = True
                break
            fulls += 1
            say(f"full copy: {location}")
            tmp = path.with_name(path.name + ".new")
            size, secs = client.fetch(location, tmp)
            try:
                check_database(tmp)
            except DatabaseSyncError:
                tmp.unlink(missing_ok=True)
                raise
            os.replace(tmp, path)
            out.downloaded_bytes += size
            out.download_seconds += secs
            force_full = False
            continue
        if kind in ("diff", "diffAuto"):
            say(f"diff: {location}")
            hist = path.with_name(path.name + ".history")
            size, secs = client.fetch(location, hist)
            out.downloaded_bytes += size
            out.download_seconds += secs
            try:
                out.applied += apply_diff(path, hist)
            except DatabaseSyncError as e:
                say(f"diff not applied ({e}); asking for a full copy")
                force_full = True
            finally:
                hist.unlink(missing_ok=True)
            continue
        raise DatabaseSyncError(f"unexpected answer from downloadByDiff: {answer}")
    out.serial, out.version = local_state(path)
    return out


# ---------------------------------------------------------------- covers, per folder


def folder_key(rel: str) -> str:
    """How a folder path is compared between the player's catalogue and a share listing."""
    return unicodedata.normalize("NFC", rel.strip("/")).casefold()


def folder_art(path: Path) -> dict[int, dict[str, bool]]:
    """Which album folders the player shows with a cover, from a cached catalogue.

    {import type: {folder_key(folder): has a cover}}. The import type is one per
    share (0 and 131073 on the reference player; `match_share` says which is
    which). The player keeps one 46 px thumbnail per album, taken from the art
    embedded in its files, so a folder counts as covered when every album of its
    tracks has one. An album the player groups across several folders (two
    "Greatest Hits" by the same artist) cannot vouch for any of them: those
    folders are False, and the caller reads their files as before.

    Reading this takes well under a second for 80 000 tracks, where reading three
    files of each of 2 000 albums takes many minutes.
    """
    db = _connect(Path(path), readonly=True)
    try:
        names: dict[int, str] = {}
        ids: dict[int, str] = {}
        for fid, name, id_path in db.execute("SELECT PROP3601, PROP7020, PROP7023 FROM FT0000"):
            names[fid] = name or ""
            ids[fid] = id_path or ""
        thumbs = {
            aid
            for (aid,) in db.execute(
                "SELECT PROP3601 FROM FT000A WHERE PROPAA10 = 1 AND length(PROP78D9) > 0"
            )
        }
        rows = db.execute("SELECT PROP1086, PROP3006, PROPB2BB FROM FT0002").fetchall()
    finally:
        db.close()
    album_folders: dict[int, set[int]] = {}
    for _imp, folder, album in rows:
        album_folders.setdefault(album, set()).add(folder)
    paths: dict[int, str | None] = {}

    def folder_path(fid: int) -> str | None:
        if fid not in paths:
            parts = [int(x) for x in ids.get(fid, "").strip("/").split("/") if x]
            ok = fid in ids and parts and all(p in names for p in parts)
            paths[fid] = folder_key("/".join(names[p] for p in parts)) if ok else None
        return paths[fid]

    out: dict[int, dict[str, bool]] = {}
    for imp, folder, album in rows:
        key = folder_path(folder)
        if key is None:
            continue
        covered = album in thumbs and len(album_folders[album]) == 1
        per = out.setdefault(int(imp), {})
        per[key] = per.get(key, True) and covered
    return out


def match_share(art: dict[int, dict[str, bool]], remote: Iterable[str]) -> dict[str, bool]:
    """The `folder_art` part that describes one share, given the share's file paths.

    The import type whose folders the share's files sit in most wins; {} when none
    does (another player's catalogue, or an empty share).
    """
    folders = {folder_key(posixpath.dirname(rel)) for rel in remote if "/" in rel}
    best: dict[str, bool] = {}
    best_hits = 0
    for per in art.values():
        hits = sum(1 for f in folders if f in per)
        if hits > best_hits:
            best, best_hits = per, hits
    return best


# ---------------------------------------------------------------- queries


def _year(value: object) -> str:
    return str(int(value or 0))


@dataclass
class Catalog:
    """The REST API's answers, read from a cached `hdd_browse.db`.

    Same shapes as `hap_library.Library` (`Page`s of dicts keyed like
    `/sony/contentdb/v100`). The `url` fields are filled in when `host` is given,
    so a client can still fetch full-size cover art from the player.
    """

    path: Path
    host: str = ""
    port: int = API_PORT

    def __post_init__(self) -> None:
        self.db = _connect(Path(self.path), readonly=True)
        self.db.row_factory = sqlite3.Row

    def close(self) -> None:
        self.db.close()

    def _base(self) -> str:
        return f"http://{self.host}:{self.port}{CONTENTDB}" if self.host else ""

    def _rows(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        return self.db.execute(sql, args).fetchall()

    # ---- builders

    def _album(self, r: sqlite3.Row) -> dict:
        base = self._base()
        out = {
            "albumid": r["id"],
            "name": r["name"],
            "release_date": _year(r["year"]),
            "number_of_tracks": r["n"] or 0,
            "duration": r["dur"] or 0,
            "album_artist": {"name": r["album_artist"] or ""},
        }
        if base:
            out["url"] = f"{base}/audio/albums/{r['id']}"
            out["tracks_url"] = f"{base}/audio/albums/{r['id']}/tracks"
            out["image"] = {"url": f"{base}/audio/albums/images/cover_art/A{r['id']:07X}"}
        return out

    def _artist(self, r: sqlite3.Row) -> dict:
        out = {"artistid": r["id"], "name": r["name"], "number_of_tracks": r["n"] or 0}
        if self._base():
            out["url"] = f"{self._base()}/audio/artists/{r['id']}"
        return out

    def _track(self, r: sqlite3.Row) -> dict:
        base = self._base()
        album = {
            "albumid": r["album_id"],
            "name": r["album_name"] or "",
            "release_date": _year(r["album_year"]),
            "number_of_tracks": r["album_n"] or 0,
            "duration": r["album_dur"] or 0,
            "album_artist": {"name": r["album_artist"] or ""},
        }
        artist = {"artistid": r["artist_id"], "name": r["artist_name"] or ""}
        genre = {"genreid": r["genre_id"], "name": r["genre_name"] or ""}
        out = {
            "trackid": r["id"],
            "name": r["name"],
            "filename": r["filename"] or "",
            "duration": r["duration"],
            "track_number": r["track_number"],
            "disk_number": r["disk_number"],
            "release_date": _year(r["year"]),
            "number_of_plays": r["plays"],
            "favorite_type": FAVORITE_TYPES.get(r["rating"], "normal"),
            "playable": "true" if r["playable"] else "false",
            "codec": {
                "codec_type": CODEC_TYPES.get(r["codec"], ""),
                "sample_rate": r["sample_rate"],
                "bit_width": r["bit_width"],
                "bit_rate": r["bit_rate"],
            },
            "artist": artist,
            "album": album,
            "genre": genre,
        }
        if base:
            out["url"] = f"{base}/audio/tracks/{r['id']}"
            album["url"] = f"{base}/audio/albums/{r['album_id']}"
            album["image"] = {"url": f"{base}/audio/albums/images/cover_art/A{r['album_id']:07X}"}
            artist["url"] = f"{base}/audio/artists/{r['artist_id']}"
            genre["url"] = f"{base}/audio/genres/{r['genre_id']}"
        return out

    _ALBUM_SQL = (
        "SELECT a.PROP3601 id, a.PROP7020 name, a.PROP6844 year, a.PROP7055 album_artist, "
        "s.n, s.dur FROM FT000A a LEFT JOIN (SELECT PROPB2BB aid, count(*) n, "
        "sum(PROP3047) dur FROM FT0002 GROUP BY PROPB2BB) s ON s.aid = a.PROP3601 "
    )
    _ARTIST_SQL = (
        "SELECT r.PROP3601 id, r.PROP7020 name, s.n FROM FT5202 r LEFT JOIN "
        "(SELECT PROP7052 rid, count(*) n FROM FT0002 GROUP BY PROP7052) s "
        "ON s.rid = r.PROP3601 "
    )
    _TRACK_SQL = (
        "SELECT t.PROP3601 id, t.PROP7020 name, t.PROP7007 filename, t.PROP3047 duration, "
        "t.PROP2053 track_number, t.PROP10A3 disk_number, t.PROP6844 year, "
        "t.PROP3046 plays, t.PROP087E rating, t.PROP58DF playable, t.PROP304B codec, "
        "t.PROP3048 sample_rate, t.PROP10DE bit_width, t.PROP304C bit_rate, "
        "t.PROPB2BB album_id, a.PROP7020 album_name, a.PROP6844 album_year, "
        "a.PROP7055 album_artist, "
        "(SELECT count(*) FROM FT0002 x WHERE x.PROPB2BB = t.PROPB2BB) album_n, "
        "(SELECT sum(PROP3047) FROM FT0002 x WHERE x.PROPB2BB = t.PROPB2BB) album_dur, "
        "t.PROP7052 artist_id, r.PROP7020 artist_name, "
        "t.PROP7045 genre_id, g.PROP7020 genre_name "
        "FROM FT0002 t LEFT JOIN FT000A a ON a.PROP3601 = t.PROPB2BB "
        "LEFT JOIN FT5202 r ON r.PROP3601 = t.PROP7052 "
        "LEFT JOIN FT4502 g ON g.PROP3601 = t.PROP7045 "
    )

    def _page(self, rows: list[dict], offset: int, limit: int, total: int) -> Page:
        return Page(items=rows, total=total, offset=offset, limit=limit)

    def _count(self, sql: str, args: tuple = ()) -> int:
        return int(self.db.execute(sql, args).fetchone()[0])

    # ---- the API

    def counts(self) -> dict[str, int]:
        tables = {
            "tracks": "FT0002",
            "albums": "FT000A",
            "artists": "FT5202",
            "genres": "FT4502",
            "composers": "FT6F02",
            "folders": "FT0000",
            "playlists": "FTF003",
            "playlist_tracks": "FTF004",
        }
        # Table names from the fixed dict above, never from input.
        out = {k: self._count(f"SELECT count(*) FROM {t}") for k, t in tables.items()}  # noqa: S608
        out["thumbnails"] = self._count("SELECT count(*) FROM FT000A WHERE length(PROP78D9) > 0")
        return out

    def albums(self, offset: int = 0, limit: int = 200) -> Page:
        rows = self._rows(
            self._ALBUM_SQL + "ORDER BY a.PROP7065, a.PROP3601 LIMIT ? OFFSET ?",
            (limit, offset),
        )
        total = self._count("SELECT count(*) FROM FT000A")
        return self._page([self._album(r) for r in rows], offset, limit, total)

    def album(self, album_id: int) -> dict | None:
        rows = self._rows(self._ALBUM_SQL + "WHERE a.PROP3601 = ?", (int(album_id),))
        return self._album(rows[0]) if rows else None

    def artists(self, offset: int = 0, limit: int = 200) -> Page:
        rows = self._rows(
            self._ARTIST_SQL + "ORDER BY r.PROP7065, r.PROP3601 LIMIT ? OFFSET ?",
            (limit, offset),
        )
        total = self._count("SELECT count(*) FROM FT5202")
        return self._page([self._artist(r) for r in rows], offset, limit, total)

    def artist_albums(self, artist_id: int, offset: int = 0, limit: int = 200) -> Page:
        where = "WHERE a.PROP3601 IN (SELECT PROPB2BB FROM FT0002 WHERE PROP7052 = ?) "
        rows = self._rows(
            self._ALBUM_SQL + where + "ORDER BY a.PROP6844, a.PROP7065 LIMIT ? OFFSET ?",
            (int(artist_id), limit, offset),
        )
        total = self._count(
            "SELECT count(DISTINCT PROPB2BB) FROM FT0002 WHERE PROP7052 = ?", (int(artist_id),)
        )
        return self._page([self._album(r) for r in rows], offset, limit, total)

    def tracks(self, offset: int = 0, limit: int = 200) -> Page:
        rows = self._rows(self._TRACK_SQL + "ORDER BY t.PROP3601 LIMIT ? OFFSET ?", (limit, offset))
        total = self._count("SELECT count(*) FROM FT0002")
        return self._page([self._track(r) for r in rows], offset, limit, total)

    def track(self, track_id: int) -> dict | None:
        rows = self._rows(self._TRACK_SQL + "WHERE t.PROP3601 = ?", (int(track_id),))
        return self._track(rows[0]) if rows else None

    def album_tracks(self, album_id: int, offset: int = 0, limit: int = 200) -> Page:
        """In album order — disc, then track number — which the REST API does not give."""
        rows = self._rows(
            self._TRACK_SQL + "WHERE t.PROPB2BB = ? ORDER BY t.PROP10A3, t.PROP2053, t.PROP3601 "
            "LIMIT ? OFFSET ?",
            (int(album_id), limit, offset),
        )
        total = self._count("SELECT count(*) FROM FT0002 WHERE PROPB2BB = ?", (int(album_id),))
        return self._page([self._track(r) for r in rows], offset, limit, total)

    def playlists(self) -> Page:
        """The owner's playlists. The four automatic ones (ids -1..-4) are not in the file."""
        base = self._base()
        items = []
        for r in self._rows(
            "SELECT PROP3601 id, PROP7020 name, PROP106E n, PROPAA70 version "
            "FROM FTF003 ORDER BY PROP3601"
        ):
            item = {
                "playlistid": r["id"],
                "name": r["name"],
                "number_of_tracks": r["n"],
                "version": r["version"],
                "type": "playlist",
            }
            if base:
                item["url"] = f"{base}/audio/playlists/{r['id']}"
                item["tracks_url"] = f"{base}/audio/playlists/{r['id']}/tracks"
            items.append(item)
        return self._page(items, 0, len(items), len(items))

    def playlist_tracks(self, playlist_id: int, offset: int = 0, limit: int = 200) -> Page:
        rows = self._rows(
            self._TRACK_SQL + "JOIN FTF004 p ON p.PROP3601 = t.PROP3601 "
            "WHERE p.PROP3006 = ? ORDER BY p.PROP2053 LIMIT ? OFFSET ?",
            (int(playlist_id), limit, offset),
        )
        total = self._count("SELECT count(*) FROM FTF004 WHERE PROP3006 = ?", (int(playlist_id),))
        return self._page([self._track(r) for r in rows], offset, limit, total)

    def favorites(self, offset: int = 0, limit: int = 200) -> Page:
        rows = self._rows(
            self._TRACK_SQL + "WHERE t.PROP087E = 1 ORDER BY t.PROP3601 LIMIT ? OFFSET ?",
            (limit, offset),
        )
        total = self._count("SELECT count(*) FROM FT0002 WHERE PROP087E = 1")
        return self._page([self._track(r) for r in rows], offset, limit, total)

    def genres(self, offset: int = 0, limit: int = 200) -> Page:
        rows = self._rows(
            "SELECT PROP3601 id, PROP7020 name FROM FT4502 ORDER BY PROP3601 LIMIT ? OFFSET ?",
            (limit, offset),
        )
        total = self._count("SELECT count(*) FROM FT4502")
        items = [{"genreid": r["id"], "name": r["name"]} for r in rows]
        return self._page(items, offset, limit, total)

    # ---- what the apps' home screen and search are made of
    #
    # The player computes its automatic lists (Newly Added, Most Played, Recently
    # Played) over REST, and a cold request takes minutes on a large library. The
    # copy has what they are made of: the play count (PROP3046), the play order
    # (PROPAA0E, set with each play) and the track id, which grows with each import
    # (the schema has no date added). Same queries as the Android app's LibraryReader.

    def _tracks_where(self, tail: str, args: tuple = ()) -> list[dict]:
        return [self._track(r) for r in self._rows(self._TRACK_SQL + tail, args)]

    def newly_added(self, limit: int = 200) -> list[dict]:
        """The newest imports first."""
        return self._tracks_where("ORDER BY t.PROP3601 DESC LIMIT ?", (int(limit),))

    def recently_played(self, limit: int = 100) -> list[dict]:
        """The most recently played first; empty when the copy holds no play order."""
        return self._tracks_where(
            "WHERE t.PROPAA0E > 0 ORDER BY t.PROPAA0E DESC LIMIT ?", (int(limit),)
        )

    def most_played(self, limit: int = 100) -> list[dict]:
        """Played at least once, the most played first."""
        return self._tracks_where(
            "WHERE t.PROP3046 > 0 ORDER BY t.PROP3046 DESC, t.PROPAA0E DESC LIMIT ?",
            (int(limit),),
        )

    def hi_res(self, limit: int = 500) -> list[dict]:
        """Above 48 kHz or 16 bits (DSD included), the newest imports first."""
        return self._tracks_where(
            "WHERE t.PROP3048 > 48000 OR t.PROP10DE > 16 ORDER BY t.PROP3601 DESC LIMIT ?",
            (int(limit),),
        )

    def artist(self, artist_id: int) -> dict | None:
        rows = self._rows(self._ARTIST_SQL + "WHERE r.PROP3601 = ?", (int(artist_id),))
        return self._artist(rows[0]) if rows else None

    def artist_tracks(self, artist_id: int, limit: int = 1000) -> list[dict]:
        """Every track of one artist, album by album, in album order."""
        return self._tracks_where(
            "WHERE t.PROP7052 = ? ORDER BY a.PROP6844, a.PROP7065, t.PROPB2BB, t.PROP10A3, "
            "t.PROP2053 LIMIT ?",
            (int(artist_id), int(limit)),
        )

    def search(self, query: str, limit: int = 40) -> dict[str, list[dict]]:
        """Artists, albums and tracks whose name holds `query` (case-insensitive).

        Instant on the copy, where the REST API has no search at all. An album also
        matches by its artist, a track by its artist, as in the apps.
        """
        text = query.replace("%", "").replace("_", "").strip()
        if not text:
            return {"artists": [], "albums": [], "tracks": []}
        like = f"%{text}%"
        n = int(limit)
        artists = self._rows(self._ARTIST_SQL + "WHERE r.PROP7020 LIKE ? LIMIT ?", (like, n))
        albums = self._rows(
            self._ALBUM_SQL + "WHERE a.PROP7020 LIKE ? OR a.PROP7055 LIKE ? "
            "ORDER BY a.PROP7065 LIMIT ?",
            (like, like, n),
        )
        return {
            "artists": [self._artist(r) for r in artists],
            "albums": [self._album(r) for r in albums],
            "tracks": self._tracks_where(
                "WHERE t.PROP7020 LIKE ? OR r.PROP7020 LIKE ? LIMIT ?", (like, like, n)
            ),
        }

    def thumbnail(self, album_id: int) -> bytes | None:
        """The album's small cover (a 46×46 JPEG on firmware 19404R), or None."""
        row = self.db.execute(
            "SELECT PROP78D9 FROM FT000A WHERE PROP3601 = ?", (int(album_id),)
        ).fetchone()
        return bytes(row[0]) if row and row[0] else None


# ---------------------------------------------------------------- CLI


def _fmt(item: dict) -> str:
    if "trackid" in item:
        disc = item["disk_number"]
        return (
            f"{item['trackid']:>8}  {disc}-{item['track_number']:<3} {item['name']}  "
            f"— {item['artist']['name']}  [{item['codec']['codec_type']}]"
        )
    for key in ("albumid", "artistid", "playlistid", "genreid"):
        if key in item:
            extra = item.get("number_of_tracks", "")
            return f"{item[key]:>8}  {item['name']}  {extra}"
    return json.dumps(item, ensure_ascii=False)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    hap_update.add_version_flag(parser)
    parser.add_argument("host", help="the player's IP address")
    parser.add_argument("--port", type=int, default=API_PORT)
    parser.add_argument("--db", type=Path, help="cached copy to use (default: per host)")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="print the items as JSON")
    common.add_argument("--offset", type=int, default=0)
    common.add_argument("--limit", type=int, default=50)
    sub = parser.add_subparsers(dest="cmd")
    for name in (
        "sync",
        "status",
        "counts",
        "albums",
        "artists",
        "playlists",
        "favorites",
        "genres",
        "tracks",
    ):
        sub.add_parser(name, parents=[common])
    for name in ("album-tracks", "artist-albums", "playlist-tracks", "track", "album"):
        sub.add_parser(name, parents=[common]).add_argument("id", type=int)
    thumb = sub.add_parser("thumbnail")
    thumb.add_argument("id", type=int)
    thumb.add_argument("out", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    hap_update.notice_at_exit()
    if not args.cmd:
        parser.print_usage()
        return 2
    path = args.db or cache_path(args.host)
    client = DatabaseClient(args.host, port=args.port)

    try:
        if args.cmd == "sync":
            result = sync(client, path, progress=print)
            print(
                f"{result.kind}: serial {result.serial}, version {result.version}, "
                f"{result.downloaded_bytes} bytes in {result.download_seconds:.1f}s, "
                f"{result.applied} statements replayed → {path}"
            )
            return 0
        if args.cmd == "status":
            serial, version = local_state(path)
            answer = client.check_same(serial, version)
            print(f"local: serial {serial}, version {version} ({path})")
            print(f"player: {answer}")
            return 0
    except DatabaseSyncError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    if not path.exists():
        print(
            f"no copy for {args.host} yet. Run:\n    python tools/hap_db.py {args.host} sync",
            file=sys.stderr,
        )
        return 1
    cat = Catalog(path, host=args.host, port=args.port)
    try:
        if args.cmd == "counts":
            print(json.dumps(cat.counts(), indent=2))
            return 0
        if args.cmd == "thumbnail":
            data = cat.thumbnail(args.id)
            if data is None:
                print("no thumbnail", file=sys.stderr)
                return 1
            args.out.write_bytes(data)
            print(f"{len(data)} bytes → {args.out}")
            return 0
        if args.cmd in ("track", "album"):
            item = cat.track(args.id) if args.cmd == "track" else cat.album(args.id)
            print(json.dumps(item, indent=2, ensure_ascii=False) if item else "not found")
            return 0 if item else 1
        pages = {
            "albums": lambda: cat.albums(args.offset, args.limit),
            "artists": lambda: cat.artists(args.offset, args.limit),
            "tracks": lambda: cat.tracks(args.offset, args.limit),
            "genres": lambda: cat.genres(args.offset, args.limit),
            "playlists": cat.playlists,
            "favorites": lambda: cat.favorites(args.offset, args.limit),
            "album-tracks": lambda: cat.album_tracks(args.id, args.offset, args.limit),
            "artist-albums": lambda: cat.artist_albums(args.id, args.offset, args.limit),
            "playlist-tracks": lambda: cat.playlist_tracks(args.id, args.offset, args.limit),
        }
        page = pages[args.cmd]()
    finally:
        cat.close()
    if args.json:
        print(json.dumps(page.items, indent=2, ensure_ascii=False))
        return 0
    print(f"{len(page)} of {page.total} (offset {page.offset})")
    for item in page:
        print(_fmt(item))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
