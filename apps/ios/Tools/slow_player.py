#!/usr/bin/env python3
"""A demo player as big and as slow as the owner's real one, for timing the app.

tools/mock_hap.py answers at once and holds a handful of tracks. The real
HAP-Z1ES this app is built for holds 5,832 albums, 17,549 artists and about
80,000 tracks, and it is slow in a very particular way (measured 2026-12-02):

- an unfiltered root listing costs a fixed price per request, whatever its
  page size: playlists 49 s, albums 96 s, artists 190 s for the whole list;
- anything scoped by id (an album's tracks, one album, favourites, a playlist's
  tracks) answers in about 0.2 s, and so does a cover;
- it answers ONE request at a time: the others wait behind it.

It also serves the player's database service, which is how the app reads the
library now (research/notes/2026-12-02-database-download.md): `downloadByDiff`
and `checkSameDatabase` on /sony/database, the whole `hdd_browse.db` (a
synthetic one of the real size, in the real schema, with 46 px thumbnails) at
the measured ~4.2 MB/s with byte ranges, `hdd_history.db` diffs, and `hap.xml`
on port 60100. `GET /_add?n=10` makes ten new albums appear on the "player", as
after a sync from the computer: the next diff carries them.

This server reproduces the slowness on top of demo_player.py (whose fifteen pretty
albums stay, so Now Playing and the favourites look right) and adds a synthetic
library of the real size, with album ids spread over a sparse range as on the
player. `--scale 0.1` divides every delay by ten for quick runs.

    python3 apps/ios/Tools/slow_player.py                 # real delays, 127.0.0.1:60200
    python3 apps/ios/Tools/slow_player.py --scale 0.1

`GET /_stats` (not delayed, not serialised) answers what it served: the number
of requests per kind, the longest a request held the line, and how many
requests arrived while another was being served (anything above 0 means the
client broke the serialisation rule). `GET /_reset` clears the counters.

Nothing here talks to a real player.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
import threading
import time
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[2] / "tools"))

import demo_player  # noqa: E402
import mock_hap  # noqa: E402
from hap_png import COLOR_RGB, encode_png  # noqa: E402

ALBUMS = 5833
ARTISTS = 22096
TRACKS = 79964
ARTIST_BASE = 100  # synthetic artist ids start above the demo's own
FIRST_ID = 1001  # synthetic album ids start here; the demo's own albums are 1..~20
ID_SPAN = 10600  # ids spread over FIRST_ID..FIRST_ID+ID_SPAN, sparse like the player's

#: Measured seconds for the whole of each root listing at 5,000 rows a page.
ROOT_COST = {"albums": 96.0, "artists": 190.0, "playlists": 49.0, "tracks": 5400.0}
SCOPED = 0.2
COVER = 0.2
RPC = 0.05
DB_RATE = 4.2e6  # bytes per second, measured on the real player
SERIAL = "20191008090815"
UDN = "00000000-0000-1010-8000-5CF3709E0001"
SCHEMA = HERE / "db-schema"
PORT = 60200
COLD_LISTS = 0.0  # --cold-lists: a REST list of tracks, cold
PREPARE = 0.0  # --prepare: the player's own wait before a full download's first byte
_PREPARED = False


class Stats:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self.counts: dict[str, int] = {}
        self.longest = 0.0
        self.longest_path = ""
        self.inflight = 0
        self.peak = 0
        self.log: list[tuple[float, float, str]] = []
        self.t0 = time.monotonic()


STATS = Stats()
LINE = threading.Lock()  # the player's single request line
SCALE = 1.0


def _rng(seed: int) -> random.Random:
    return random.Random(seed * 7919 + 17)


class Library:
    """The synthetic part of the catalogue, built once."""

    def __init__(self) -> None:
        rng = random.Random(42)
        ids = sorted(rng.sample(range(FIRST_ID, FIRST_ID + ID_SPAN), ALBUMS - 20))
        self.album_ids = ids
        self.album_set = set(ids)
        self.artist_names = [f"Artist {i:05d}" for i in range(1, ARTISTS + 1)]
        self.db_path = Path("/tmp/hap-slow-player/hdd_browse.db")
        self.history: list[tuple[int, str, list]] = []
        self.version = 738049
        per_album = (TRACKS - 100) // len(ids)
        self.tracks_per_album = per_album
        self.album_artist = {aid: 1 + rng.randrange(ARTISTS // 3) for aid in ids}
        self.cover_variants = [self._cover(i) for i in range(8)]
        self.removed: set[int] = set()
        self.added: list[int] = []

    @staticmethod
    def _cover(i: int, size: int = 600) -> bytes:
        rng = random.Random(i)
        a = [rng.randrange(40, 230) for _ in range(3)]
        b = [rng.randrange(0, 90) for _ in range(3)]
        rows = bytearray()
        for y in range(size):
            t = y / (size - 1)
            px = bytes(int(a[c] * (1 - t) + b[c] * t) for c in range(3))
            rows += px * size
        return encode_png(size, size, bytes(rows), color_type=COLOR_RGB)

    def exists(self, aid: int) -> bool:
        return (aid in self.album_set or aid in self.added) and aid not in self.removed

    def album_json(self, aid: int, host: str) -> dict:
        base = f"http://{host}{mock_hap.CONTENTDB_BASE}"
        artist = self.album_artist.get(aid, 1)
        n = self.tracks_per_album + (aid % 5) - 2
        return {
            "albumid": aid,
            "name": f"Album {aid:05d}",
            "url": f"{base}/audio/albums/{aid}",
            "release_date": str(1960 + aid % 60),
            "number_of_tracks": n,
            "duration": n * 240,
            "album_artist": {"name": self.artist_names[artist - 1]},
            "image": {"url": f"http://{host}/sony/avContent/storage/cover_art/{aid:08X}"},
        }

    def tracks_json(self, aid: int, host: str) -> list[dict]:
        base = f"http://{host}{mock_hap.CONTENTDB_BASE}"
        album = self.album_json(aid, host)
        rng = _rng(aid)
        out = []
        for i in range(album["number_of_tracks"]):
            tid = 5_000_000 + aid * 100 + i + 1
            artist = album_artist = self.album_artist.get(aid, 1)
            if rng.random() < 0.2:  # guests: this is how 17,549 artists come about
                artist = 1 + rng.randrange(ARTISTS)
            out.append({
                "trackid": tid,
                "name": f"Track {i + 1} of {album['name']}",
                "duration": 240,
                "track_number": i + 1,
                "disk_number": 1,
                "release_date": album["release_date"],
                "favorite_type": "normal",
                "playable": "true",
                "codec": {"codec_type": "flac", "sample_rate": 96000, "bit_width": 24, "bit_rate": 0},
                "artist": {"artistid": ARTIST_BASE + artist, "name": self.artist_names[artist - 1],
                           "url": f"{base}/audio/artists/{artist}"},
                "album": {"albumid": aid, "name": album["name"], "url": album["url"],
                          "release_date": album["release_date"],
                          "number_of_tracks": album["number_of_tracks"], "duration": album["duration"],
                          "album_artist": {"name": self.artist_names[album_artist - 1]},
                          "image": album["image"]},
            })
        out.reverse()  # the player answers an album's tracks in no particular order
        return out

    def all_album_ids(self) -> list[int]:
        return [a for a in self.album_ids + self.added if a not in self.removed]


LIB: Library

THUMBS: list[bytes] = []


def _thumb(i: int) -> bytes:
    rng = random.Random(1000 + i)
    a = [rng.randrange(40, 230) for _ in range(3)]
    rows = bytearray()
    for y in range(46):
        rows += bytes(int(c * (1 - y / 60)) for c in a) * 46
    return encode_png(46, 46, bytes(rows), color_type=COLOR_RGB)


def _album_row(aid: int, name: str, artist: str, year: int, thumb: bytes | None) -> tuple:
    return (aid, year, thumb, 1 if thumb else 0, name, artist, name.lower(), name[:1].upper())


ALBUM_SQL = ("INSERT INTO FT000A(PROP3601, PROP6844, PROP78D9, PROPAA10, PROP7020, PROP7055, PROP7065, PROP7221) "
             "VALUES(?,?,?,?,?,?,?,?)")
TRACK_SQL = ("INSERT INTO FT0002(PROP3601, PROP304B, PROP3046, PROP3047, PROP3048, PROP304C, PROP1086, PROP7045, "
             "PROP7052, PROP706F, PROP7070, PROP10E7, PROP08E8, PROP08E9, PROP08EA, PROP58DF, PROP7020, PROP2053, "
             "PROP6844, PROP087E, PROP10DE, PROPB2BB, PROP207B, PROP7065, PROP7221, PROP7007, PROP10A3) "
             "VALUES(?,?,0,?,?,?,0,1,?,0,0,0,0,0,0,1,?,?,?,?,?,?,0,?,?,?,?)")


def _track_row(tid, title, seconds, rate, bits, bitrate, artist_id, number, year, fav, album_id, codec, disc=1):
    return (tid, codec, seconds, rate, bitrate, artist_id, title, number, year, fav, bits, album_id,
            title.lower(), title[:1].upper(), f"{number:02d} {title}.flac", disc)


def build_db(path: Path) -> None:
    """The player's hdd_browse.db, real schema, real size, synthetic content."""
    import sqlite3
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    db = sqlite3.connect(str(path))
    db.executescript((SCHEMA / "hdd_browse.schema.sql").read_text())
    THUMBS.extend(_thumb(i) for i in range(8))
    codec_ids = {"flac": 49, "mp3": 81, "dsd": 0, "aac": 97}
    with db:
        db.execute("INSERT INTO FT4502(PROP3601, PROP7020, PROP1086, PROP7065, PROP7221) VALUES(1,'Demo',0,'demo','D')")
        # The demo player's own library first: Now Playing and favourites point at it.
        demo_albums = {}
        for t in mock_hap._library_tracks():
            aid = mock_hap._album_id(t.album)
            if aid not in demo_albums:
                demo_albums[aid] = t
                db.execute(ALBUM_SQL, _album_row(aid, t.album, t.artist, int(getattr(t, "year", "2014")),
                                                 THUMBS[aid % 8]))
        demo_artists = {}
        for t in mock_hap._library_tracks():
            rid = mock_hap._artist_id(t.artist)
            if rid not in demo_artists:
                demo_artists[rid] = t.artist
                db.execute("INSERT INTO FT5202(PROP3601, PROP7020, PROP1086, PROP7065, PROP7221) VALUES(?,?,0,?,?)",
                           (rid, t.artist, t.artist.lower(), t.artist[:1].upper()))
        siblings: dict[str, int] = {}
        for t in mock_hap._library_tracks():
            siblings[t.album] = siblings.get(t.album, 0) + 1
            db.execute(TRACK_SQL, _track_row(
                t.id, t.title, int(t.duration), t.frequency, t.bandwidth, t.bitrate, mock_hap._artist_id(t.artist),
                siblings[t.album], int(getattr(t, "year", "2014")), 1 if t.favorite_type == "favorite" else 0,
                mock_hap._album_id(t.album), codec_ids.get(t.codec, 49)))
        db.executemany("INSERT INTO FT5202(PROP3601, PROP7020, PROP1086, PROP7065, PROP7221) VALUES(?,?,0,?,?)",
                       [(ARTIST_BASE + i + 1, n, n.lower(), n[:1]) for i, n in enumerate(LIB.artist_names)])
        n_tracks = 0
        for aid in LIB.album_ids:
            a = LIB.album_json(aid, "x")
            db.execute(ALBUM_SQL, _album_row(aid, a["name"], a["album_artist"]["name"], int(a["release_date"]),
                                             THUMBS[aid % 8] if aid % 19 else None))
            rows = []
            for tj in LIB.tracks_json(aid, "x"):
                rows.append(_track_row(tj["trackid"], tj["name"], 240, 96000, 24, 0, tj["artist"]["artistid"],
                                       tj["track_number"], int(a["release_date"]), 0, aid, 49))
            db.executemany(TRACK_SQL, rows)
            n_tracks += len(rows)
        db.execute("INSERT INTO FTF003(PROP3601, PROP7020, PROP106E, PROPAA70) VALUES(1, 'Late Night Hi-Res', 3, 5)")
        db.executemany("INSERT INTO FTF004 VALUES(?,?,?)", [(200016, 1, 0), (200017, 1, 1), (200009, 1, 2)])
        # Play counts and the play order (PROPAA0E), as the player records them.
        recent = [200012, 200001, 200021, 163902, 200031, 200008, 200040, 200017]
        for order, tid in enumerate(reversed(recent), 1):
            db.execute("UPDATE FT0002 SET PROP3046 = PROP3046 + ?, PROPAA0E = ? WHERE PROP3601 = ?", (order, 1000 + order, tid))
        rng = random.Random(7)
        for aid in rng.sample(LIB.album_ids, 300):
            db.execute("UPDATE FT0002 SET PROP3046 = ? WHERE PROPB2BB = ?", (rng.randrange(1, 40), aid))
        db.executemany("INSERT INTO FTF0FF VALUES(?,?,?)", [(0, LIB.version, ""), (1, 0, SERIAL), (256, 0, "ver 14.00")])
        # The real file also holds folders, composers, sort and reading columns: 61 MB in all.
        # A table nobody reads brings this one to the same size, so the download takes as long.
        db.execute("CREATE TABLE FT0000_pad (PROP3601 INTEGER PRIMARY KEY, data BLOB)")
        db.executemany("INSERT INTO FT0000_pad VALUES(?, randomblob(65536))", [(i,) for i in range(500)])
    db.execute("VACUUM")
    db.close()
    print(f"hdd_browse.db: {path.stat().st_size / 1e6:.1f} MB, {n_tracks} synthetic tracks", flush=True)


def add_albums(n: int, host: str) -> list[int]:
    """New albums on the player: applied to its database and logged in its history."""
    import sqlite3
    top = max(LIB.all_album_ids())
    new = list(range(top + 1, top + 1 + n))
    LIB.added.extend(new)
    db = sqlite3.connect(str(LIB.db_path))
    with db:
        for aid in new:
            a = LIB.album_json(aid, host)
            stmts = [(ALBUM_SQL, list(_album_row(aid, a["name"], a["album_artist"]["name"],
                                                 int(a["release_date"]), THUMBS[aid % 8])))]
            for tj in LIB.tracks_json(aid, host):
                stmts.append((TRACK_SQL, list(_track_row(
                    tj["trackid"], tj["name"], 240, 96000, 24, 0, tj["artist"]["artistid"], tj["track_number"],
                    int(a["release_date"]), 0, aid, 49))))
            for sql, params in stmts:
                db.execute(sql, params)
                LIB.version += 1
                LIB.history.append((LIB.version, sql, params))
        db.execute("UPDATE FTF0FF SET PROPFFF0 = ? WHERE PROP3601 = 0", (LIB.version,))
    db.close()
    return new


def history_db() -> bytes:
    """hdd_history.db: the last 61 statements, as the player keeps them."""
    import sqlite3
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "h.db"
        db = sqlite3.connect(str(p))
        db.executescript((SCHEMA / "hdd_history.schema.sql").read_text())
        n = 0
        with db:
            db.executemany("INSERT INTO FTF0FF VALUES(?,?,?)", [(0, 1, ""), (1, 0, SERIAL), (256, 0, "ver 4.00")])
            for hid, sql, params in LIB.history[-61:]:
                db.execute("INSERT INTO FTF080 VALUES(?,?,0)", (hid, sql))
                for v in params:
                    n += 1
                    if isinstance(v, bytes):
                        db.execute("INSERT INTO FTF081 VALUES(?,?,?,?)", (n, hid, None, v))
                    else:
                        db.execute("INSERT INTO FTF081 VALUES(?,?,?,?)", (n, hid, None if v is None else str(v), None))
        db.close()
        return p.read_bytes()


def database_rpc(method: str, uri: str) -> dict:
    import urllib.parse
    q = urllib.parse.parse_qs(uri.partition("?")[2])
    serial = (q.get("dbSerial") or [""])[0]
    try:
        version = int((q.get("originalVersion") or ["-1"])[0])
    except ValueError:
        version = -1
    db_type = (q.get("dbType") or [""])[0]
    oldest = LIB.history[-61][0] - 1 if len(LIB.history) >= 61 else (LIB.history[0][0] - 1 if LIB.history else LIB.version)
    if db_type != "hdd":
        kind, loc = "none", ""
    elif serial != SERIAL or version < oldest or version > LIB.version:
        kind, loc = "all", "hdd_browse.db"
    elif version == LIB.version:
        kind, loc = "none", ""
    else:
        kind, loc = "diff", "hdd_history.db"
    if method == "checkSameDatabase":
        return {"isSameVersion": kind == "none", "type": kind, "isSameName": serial == SERIAL}
    return {"dbType": db_type, "type": kind,
            "location": f"http://127.0.0.1:{PORT}/sony/database/storage/{loc}" if loc else ""}


def _page(items: list, key: str, query: dict, host: str, path: str) -> dict:
    return mock_hap._page(items, key, query, host, path)


def _delay(seconds: float) -> None:
    if seconds > 0:
        time.sleep(seconds * SCALE)


def route_contentdb(handler, path: str, query: dict) -> tuple[float, dict | None] | None:
    """(delay, payload) for the routes this server owns; None to fall through to the demo."""
    host = handler._host()
    parts = [p for p in path.split("/") if p]
    limit = int(query.get("limit", ["200"])[0])
    root_pages = lambda total: max(1, -(-total // 5000))  # noqa: E731

    if parts == ["audio", "albums"]:
        demo = mock_hap.contentdb_get(path, {"limit": ["5000"]}, host)["albums"]
        items = demo + [LIB.album_json(a, host) for a in LIB.all_album_ids()]
        return ROOT_COST["albums"] / root_pages(len(items)), _page(items, "albums", query, host, path)
    if parts == ["audio", "artists"]:
        demo = mock_hap.contentdb_get(path, {"limit": ["5000"]}, host)["artists"]
        offset = int(query.get("offset", ["0"])[0])
        window = []
        for i in range(offset, min(offset + limit, ARTISTS)):
            window.append({"artistid": ARTIST_BASE + i + 1, "name": LIB.artist_names[i], "number_of_tracks": 5})
        total = ARTISTS
        payload = {"artists": (demo if offset == 0 else []) + window,
                   "paging": {"offset": offset, "limit": limit, "total": total,
                              "next": "x" if offset + limit < total else "", "previous": ""}}
        return ROOT_COST["artists"] / root_pages(total), payload
    if parts == ["audio", "playlists"]:
        return ROOT_COST["playlists"], None  # the demo's own list, after the delay
    if parts == ["audio", "tracks"]:
        return ROOT_COST["tracks"] / root_pages(TRACKS), None
    if len(parts) == 4 and parts[:2] == ["audio", "albums"] and parts[3] == "tracks" and parts[2].isdigit():
        aid = int(parts[2])
        if aid >= FIRST_ID:
            if not LIB.exists(aid):
                return SCOPED, {}
            return SCOPED, _page(LIB.tracks_json(aid, host), "tracks", query, host, path)
        return SCOPED, None
    if len(parts) == 3 and parts[:2] == ["audio", "albums"] and parts[2].isdigit():
        aid = int(parts[2])
        if aid >= FIRST_ID:
            return SCOPED, ({"albums": [LIB.album_json(aid, host)]} if LIB.exists(aid) else {})
        return SCOPED, None
    if COLD_LISTS and len(parts) == 4 and parts[:2] == ["audio", "playlists"] and parts[3] == "tracks":
        if parts[2] != "-1":
            return COLD_LISTS, None
    if len(parts) == 4 and parts[:2] == ["audio", "playlists"] and parts[3] == "tracks" and parts[2] == "-1":
        # Newly Added: the demo's newest, then the synthetic library's newest albums.
        payload = mock_hap.contentdb_get(path, {"limit": ["5000"]}, host) or {"tracks": []}
        newest = sorted(LIB.all_album_ids(), reverse=True)[:12]
        extra = [LIB.tracks_json(a, host)[0] for a in newest]
        items = extra + payload.get("tracks", [])
        return (COLD_LISTS or SCOPED), _page(items, "tracks", query, host, path)
    return SCOPED, None


def install() -> None:
    demo_get = mock_hap.MockHandler.do_GET
    demo_post = mock_hap.MockHandler.do_POST

    def serialised(kind: str, path: str, work) -> None:
        arrived = time.monotonic()
        with LINE:
            start = time.monotonic()
            if start - arrived > 0.05:  # it had to wait: the client sent two at once
                with STATS.lock:
                    STATS.peak += 1
            try:
                work()
            finally:
                held = time.monotonic() - start
                with STATS.lock:
                    STATS.counts[kind] = STATS.counts.get(kind, 0) + 1
                    STATS.log.append((start - STATS.t0, held, path))
                    if held > STATS.longest:
                        STATS.longest, STATS.longest_path = held, path

    def do_get(handler) -> None:
        path_q = handler.path
        if path_q.startswith("/_stats"):
            with STATS.lock:
                body = {"counts": STATS.counts, "longest_s": round(STATS.longest, 2),
                        "longest_path": STATS.longest_path, "overlaps": STATS.peak,
                        "requests": len(STATS.log),
                        "log": [(round(a, 2), round(b, 2), p) for a, b, p in STATS.log[-400:]]}
            handler._send_json(200, body)
            return
        if path_q.startswith("/_reset"):
            with STATS.lock:
                STATS.reset()
            handler._send_json(200, {"ok": True})
            return
        if path_q.startswith("/_add"):  # /_add?n=10: ten new albums appear, as after a sync
            n = int(path_q.partition("n=")[2] or "10")
            with LINE:
                new = add_albums(n, handler._host())
            handler._send_json(200, {"added": new, "version": LIB.version})
            return

        if path_q.startswith("/sony/database/storage/"):
            name = path_q.rsplit("/", 1)[-1]

            def storage() -> None:
                if name == "hdd_history.db":
                    _delay(0.15)
                    handler._send(200, "application/octet-stream", history_db())
                    return
                if name != "hdd_browse.db":
                    handler.send_error(404)
                    return
                global _PREPARED
                if not _PREPARED and PREPARE > 0:
                    time.sleep(PREPARE)  # unscaled: it is the scenario being shown
                    _PREPARED = True
                data = LIB.db_path.read_bytes()
                etag = f'"{LIB.version:x}-{len(data):x}"'
                rng = handler.headers.get("Range")
                if_range = handler.headers.get("If-Range")
                if rng and rng.startswith("bytes=") and (not if_range or if_range == etag):
                    a, _, b = rng[6:].partition("-")
                    start = int(a)
                    end = min(int(b) if b else len(data) - 1, len(data) - 1)
                    body = data[start:end + 1]
                    _delay(0.05 + len(body) / DB_RATE)
                    handler._send(206, "application/octet-stream", body, {
                        "Content-Range": f"bytes {start}-{end}/{len(data)}", "ETag": etag, "Accept-Ranges": "bytes"})
                    return
                _delay(0.1 + len(data) / DB_RATE)
                handler._send(200, "application/octet-stream", data, {"ETag": etag, "Accept-Ranges": "bytes"})

            serialised("db", path_q, storage)
            return

        if "/cover_art/" in path_q:
            cid = path_q.rsplit("/", 1)[-1].split("?", 1)[0]

            def cover() -> None:
                _delay(COVER)
                try:
                    aid = int(cid, 16)
                except ValueError:
                    aid = 0
                if aid >= FIRST_ID:
                    handler._send(200, "image/png", LIB.cover_variants[zlib.crc32(cid.encode()) % 8])
                else:
                    demo_get(handler)

            serialised("cover", path_q, cover)
            return

        if path_q.startswith(mock_hap.CONTENTDB_BASE):
            rest = path_q[len(mock_hap.CONTENTDB_BASE):]
            path, _, q = rest.partition("?")
            import urllib.parse
            query = urllib.parse.parse_qs(q)
            delay, payload = route_contentdb(handler, path.strip("/"), query)
            kind = "root" if delay > 1 else "scoped"

            def answer() -> None:
                _delay(delay)
                if payload is None:
                    demo_get(handler)
                else:
                    handler._send(200, "application/json", json.dumps(payload).encode())

            serialised(kind, path_q, answer)
            return

        serialised("other", path_q, lambda: demo_get(handler))

    def do_post(handler) -> None:
        if handler.path.rstrip("/") == "/sony/database":
            length = int(handler.headers.get("Content-Length", "0"))
            req = json.loads(handler.rfile.read(length) or b"{}")

            def db_answer() -> None:
                _delay(0.15)
                uri = ((req.get("params") or [{}])[0] or {}).get("uri", "")
                result = database_rpc(req.get("method", ""), uri)
                handler._send_json(200, {"id": req.get("id", 1), "result": [result]})

            serialised("dbrpc", handler.path, db_answer)
            return

        def answer() -> None:
            _delay(RPC)
            demo_post(handler)

        serialised("rpc", handler.path, answer)

    mock_hap.MockHandler.do_GET = do_get
    mock_hap.MockHandler.do_POST = do_post


class UpnpHandler(mock_hap.BaseHTTPRequestHandler):
    """Port 60100: hap.xml, for the UDN the database service is asked with."""

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        body = (f'<?xml version="1.0"?><root><device><friendlyName>HAP-Z1ES</friendlyName>'
                f"<UDN>uuid:{UDN}</UDN></device></root>").encode()
        self.send_response(200 if self.path.startswith("/hap.xml") else 404)
        self.send_header("Content-Type", "text/xml")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def main() -> int:
    global LIB, SCALE
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--port", type=int, default=60200)
    p.add_argument("--upnp-port", type=int, default=60100, help="hap.xml (0: none; the app then uses its saved UDN)")
    p.add_argument("--bind", default="127.0.0.1")
    p.add_argument("--scale", type=float, default=1.0, help="multiply every delay (0.1 = ten times faster)")
    p.add_argument("--cold-lists", type=float, default=0.0,
                   help="seconds a REST list of tracks takes (a cold contentdb list: 20–57 s on the real player)")
    p.add_argument("--prepare", type=float, default=0.0,
                   help="seconds the player takes before the first byte of a full database download")
    a = p.parse_args()
    SCALE = a.scale
    global PORT
    PORT = a.port
    global PREPARE, COLD_LISTS
    PREPARE = a.prepare
    COLD_LISTS = a.cold_lists
    mock_hap.STATE = mock_hap.DeviceState(mock_hap.MODELS[0])
    demo_player.build()
    LIB = Library()
    # One file per port: two mocks can run side by side.
    LIB.db_path = Path(f"/tmp/hap-slow-player-{a.port}/hdd_browse.db")
    build_db(LIB.db_path)
    install()
    if a.upnp_port:
        upnp = mock_hap.ThreadingHTTPServer((a.bind, a.upnp_port), UpnpHandler)
        threading.Thread(target=upnp.serve_forever, daemon=True).start()
    server = mock_hap.make_server(a.bind, a.port)
    print(f"slow player: {ALBUMS} albums, {ARTISTS} artists, ~{TRACKS} tracks, delays x{SCALE}, "
          f"http://{a.bind}:{a.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
