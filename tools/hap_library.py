#!/usr/bin/env python3
"""
Read the HAP's music library over its REST API — artists, albums, tracks, and
the metadata the front panel shows, straight off the device.

This is the network counterpart to `library_browser.py` / `library_audit.py`,
which read the same catalog from `hdd_browse.db` and therefore need the disk out
of the machine. Everything here works over the LAN, on a running player.

Two facts about `/sony/contentdb/v100` shape every design decision below, both
measured 2026-08-29 (see research/notes/2026-08-29-contentdb-was-never-dead.md):

  **Unfiltered collections are slow — around 40-90 s — and the cost is fixed.**
  `?limit=2` costs about as much as `?limit=5000`. It looks like the price of
  `paging.total`, which has to count the whole table. So: ask for big pages, and
  cache the result. `MAX_LIMIT` is 5000; 10000 is refused with a 400.

  **Anything scoped by id is fast — well under a second.** `albums/{id}/tracks`,
  `artists/{id}/albums`, `tracks/{id}` all answer immediately. Drill-down
  browsing needs no cache at all; only the four root listings do.

The daemon also handles one request at a time, so nothing here is concurrent,
and a caller must not run these alongside other requests to the same player.

Requires: Python 3.10+, stdlib only.

Usage:
    python tools/hap_library.py <ip> artists
    python tools/hap_library.py <ip> albums --limit 20
    python tools/hap_library.py <ip> artist-albums 1089
    python tools/hap_library.py <ip> album-tracks 10633
    python tools/hap_library.py <ip> track 148136
    python tools/hap_library.py <ip> playlists
    python tools/hap_library.py <ip> favorites
    python tools/hap_library.py <ip> count
    python tools/hap_library.py <ip> harvest          # ~90 min, cached on disk
    python tools/hap_library.py <ip> search dvorak    # searches the cache

The harvest is written to ~/.hap-revival/library-<host>.json and stays on this
machine — it is your own library metadata, and it is deliberately kept outside
the repository so it cannot be committed by accident.
"""

from __future__ import annotations

import argparse
import codecs
import json
import sys
import time
import unicodedata
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

import hap_update

from hap_common import API_PORT, USER_CACHE_DIR, http_open, read_json_dict, safe_name, write_json

BASE_PATH = "/sony/contentdb/v100"

# Generous on purpose. A cold root listing can take 90 s; the 6 s this repo used
# to default to is why the whole API was recorded as dead for months.
DEFAULT_TIMEOUT_SEC = 120.0

# The device answers 400 for anything above this. 5000 works, 10000 does not;
# the exact ceiling in between was not worth the minutes it would cost to find.
MAX_LIMIT = 5000

# Root listings are expensive and almost never change. Scoped lookups are cheap,
# so they are not cached at all.
ROOT_CACHE_TTL_SEC = 900.0

# A harvest asks for 5000 rows at a time — about 5 MB — and how long that takes
# depends on what else the player is doing. Measured between 52 s and over 120 s
# for the same request on the same day, so the interactive ceiling above is too
# tight here, and a single slow page must not throw away a run that has already
# spent four minutes on artists and albums.
HARVEST_TIMEOUT_SEC = 420.0
HARVEST_RETRIES = 3
HARVEST_RETRY_PAUSE_SEC = 10.0

# Response envelopes: the collection key the device uses for each resource.
COLLECTION_KEYS = ("tracks", "albums", "artists", "genres", "playlists")


# Where a harvested catalog is kept. Outside the repo on purpose: it is the
# user's own music metadata, and it must never end up in a commit.
CACHE_DIR = USER_CACHE_DIR


class LibraryError(Exception):
    """Any failure reaching or parsing the library API."""


def _latin1_fallback(exc: UnicodeError):
    """Decode one stray non-UTF-8 byte as Latin-1 instead of losing it."""
    if isinstance(exc, UnicodeDecodeError):
        return exc.object[exc.start : exc.end].decode("latin-1"), exc.end
    raise exc


codecs.register_error("hap_mixed", _latin1_fallback)


def decode_payload(raw: bytes) -> str:
    """Decode a response body, tolerating the player's mixed encodings.

    The player does not re-encode tags: it hands back whatever bytes the catalog
    holds. Most of a response is valid UTF-8, but a track or artist imported
    with Latin-1 tags carries raw high bytes in the middle of it — measured
    2026-08-29 on a 343 KB artist page where exactly one name, `Zé Roberto`
    (artistid 16712), had a bare 0xE9. `json.loads` on the bytes raises
    `UnicodeDecodeError` and the whole page is lost over one character.

    Strict UTF-8 first, so nothing is guessed when nothing needs to be; the
    fallback applies only to the bytes that actually fail, and Latin-1 is the
    right guess for them because it is what those tags were written in.
    """
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("utf-8", "hap_mixed")


def _fold(text: str) -> str:
    """Lowercase and strip accents, so `dvorak` finds `Dvořák`."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def cache_path(host: str) -> Path:
    """Where this host's harvested catalog lives."""
    return CACHE_DIR / f"library-{safe_name(host)}.json"


def save_harvest(harvest: dict, path: Path | None = None) -> Path:
    """Write a harvest to disk. Stays on this machine; nothing is uploaded."""
    target = path or cache_path(harvest.get("host", "unknown"))
    payload = dict(harvest)
    payload["saved_at"] = time.time()
    return write_json(target, payload)


def load_harvest(host: str, path: Path | None = None) -> dict | None:
    """Read a previously saved harvest, or None if there isn't one."""
    return read_json_dict(path or cache_path(host))


@dataclass
class Page:
    """One page of a collection, plus what the device says about the rest."""

    items: list[dict]
    total: int = 0
    offset: int = 0
    limit: int = 0
    next_url: str = ""

    def __len__(self) -> int:
        return len(self.items)

    def __iter__(self):
        return iter(self.items)


@dataclass
class Library:
    """Read-mostly view of one player's music library."""

    host: str
    port: int = API_PORT
    timeout: float = DEFAULT_TIMEOUT_SEC
    # Starting deadline for a harvest page; it doubles on each retry. Separate
    # from `timeout` because a harvest is a batch job and can afford to wait,
    # while an interactive call should fail while somebody is still watching.
    timeout_for_harvest: float = HARVEST_TIMEOUT_SEC
    _cache: dict[str, tuple[float, Page]] = field(default_factory=dict, repr=False)

    # ---------- transport ----------

    def _url(self, path: str, **params: object) -> str:
        query = {k: v for k, v in params.items() if v is not None}
        url = f"http://{self.host}:{self.port}{BASE_PATH}/{path.lstrip('/')}"
        return f"{url}?{urllib.parse.urlencode(query)}" if query else url

    def _get_json(self, url: str) -> dict:
        try:
            with http_open(url, timeout=self.timeout) as resp:
                raw = resp.read()
        except HTTPError as e:
            # The device answers 400 for an out-of-range limit, and its body is
            # a bare {"error_code": 400, "description": "Bad Request"}.
            raise LibraryError(f"HTTP {e.code} on {url}") from e
        except (URLError, OSError) as e:
            raise LibraryError(f"{e} on {url}") from e
        try:
            data = json.loads(decode_payload(raw))
        except json.JSONDecodeError as e:
            raise LibraryError(f"not JSON from {url}: {raw[:120]!r}") from e
        if not isinstance(data, dict):
            raise LibraryError(f"unexpected payload from {url}: {type(data).__name__}")
        return data

    @staticmethod
    def _unpack(data: dict) -> Page:
        """Pull the collection and paging out of a response envelope.

        Collections come back under their own key (`tracks`, `albums`, …); a
        single-object lookup uses the same plural key with one element, except
        `genres/{id}`, which answers with a singular `genre` object instead.
        """
        items: list[dict] = []
        for key in COLLECTION_KEYS:
            value = data.get(key)
            if isinstance(value, list):
                items = value
                break
        else:
            for key in ("genre", "album", "artist", "track", "playlist"):
                value = data.get(key)
                if isinstance(value, dict):
                    items = [value]
                    break

        paging = data.get("paging") or {}
        return Page(
            items=items,
            total=int(paging.get("total", len(items)) or 0),
            offset=int(paging.get("offset", 0) or 0),
            limit=int(paging.get("limit", len(items)) or 0),
            next_url=str(paging.get("next", "") or ""),
        )

    def fetch(self, path: str, **params: object) -> Page:
        """One request, no caching. `path` is relative to /sony/contentdb/v100."""
        limit = params.get("limit")
        if isinstance(limit, int) and limit > MAX_LIMIT:
            raise LibraryError(
                f"limit={limit} exceeds what the device accepts (max {MAX_LIMIT}); "
                "it answers 400 rather than clamping"
            )
        return self._unpack(self._get_json(self._url(path, **params)))

    # ---------- root listings (slow: cached) ----------

    def _root(self, path: str, offset: int, limit: int, refresh: bool) -> Page:
        key = f"{path}:{offset}:{limit}"
        hit = self._cache.get(key)
        if hit and not refresh and (time.monotonic() - hit[0]) < ROOT_CACHE_TTL_SEC:
            return hit[1]
        page = self.fetch(path, offset=offset, limit=limit)
        self._cache[key] = (time.monotonic(), page)
        return page

    def artists(self, offset: int = 0, limit: int = 200, refresh: bool = False) -> Page:
        return self._root("audio/artists", offset, limit, refresh)

    def albums(self, offset: int = 0, limit: int = 200, refresh: bool = False) -> Page:
        return self._root("audio/albums", offset, limit, refresh)

    def genres(self, offset: int = 0, limit: int = 200, refresh: bool = False) -> Page:
        return self._root("audio/genres", offset, limit, refresh)

    def tracks(self, offset: int = 0, limit: int = 200, refresh: bool = False) -> Page:
        return self._root("audio/tracks", offset, limit, refresh)

    def playlists(self, refresh: bool = False) -> Page:
        return self._root("audio/playlists", 0, 200, refresh)

    def forget_playlists(self) -> None:
        """Drop the cached playlist listing, after a playlist was edited."""
        self._cache.pop("audio/playlists:0:200", None)

    # ---------- scoped lookups (fast: never cached) ----------

    def artist(self, artist_id: int) -> dict | None:
        page = self.fetch(f"audio/artists/{int(artist_id)}")
        return page.items[0] if page.items else None

    def album(self, album_id: int) -> dict | None:
        page = self.fetch(f"audio/albums/{int(album_id)}")
        return page.items[0] if page.items else None

    def track(self, track_id: int) -> dict | None:
        page = self.fetch(f"audio/tracks/{int(track_id)}")
        return page.items[0] if page.items else None

    def genre(self, genre_id: int) -> dict | None:
        page = self.fetch(f"audio/genres/{int(genre_id)}")
        return page.items[0] if page.items else None

    def artist_albums(self, artist_id: int, offset: int = 0, limit: int = 200) -> Page:
        return self.fetch(f"audio/artists/{int(artist_id)}/albums", offset=offset, limit=limit)

    def album_tracks(self, album_id: int, offset: int = 0, limit: int = 200) -> Page:
        return self.fetch(f"audio/albums/{int(album_id)}/tracks", offset=offset, limit=limit)

    def playlist_tracks(self, playlist_id: int, offset: int = 0, limit: int = 200) -> Page:
        return self.fetch(f"audio/playlists/{int(playlist_id)}/tracks", offset=offset, limit=limit)

    def favorites(self, offset: int = 0, limit: int = 200) -> Page:
        return self.fetch("services/favorite/tracks", offset=offset, limit=limit)

    # ---------- whole-collection walk ----------

    def iter_all(self, path: str, limit: int = MAX_LIMIT, **params: object):
        """Yield every item of a collection, following the device's own paging.

        At `limit=5000` a 78 369-track library is 16 requests. Follows
        `paging.next` rather than incrementing an offset, so
        it stops exactly where the device says the collection ends.
        """
        offset = 0
        seen = 0
        while True:
            page = self.fetch(path, offset=offset, limit=limit, **params)
            if not page.items:
                return
            yield from page.items
            seen += len(page.items)
            if not page.next_url or (page.total and seen >= page.total):
                return
            offset += len(page.items)

    # ---------- whole-library harvest ----------

    def harvest(self, progress=None, with_tracks: bool = True) -> dict:
        """Pull the entire library into one dict, following the device's paging.

        **How long depends on your library, and the number below is not yours.**
        Measured 5512 s — 92 minutes — for 17 317 artists + 5740 albums +
        78 369 tracks. Page size is capped at 5000, so it is the number of
        requests that costs rather than the bytes; and because an unfiltered
        request pays for counting the whole table, a larger catalogue is charged
        twice: more pages, each of them slower. An earlier estimate of 11 minutes
        came from extrapolating one cold page and was wrong by a factor of seven,
        which is why nothing here quotes a duration as a constant. `progress`
        exists so a caller can estimate from the pages this player has actually
        returned, and the per-page deadline doubles on retry rather than being
        a fixed ceiling calibrated on somebody else's collection.

        `progress(kind, seen, total)` is called after each page, for a UI.
        """
        out: dict = {
            "host": self.host,
            "artists": [],
            "albums": [],
            "tracks": [],
        }
        wanted = ["artists", "albums"] + (["tracks"] if with_tracks else [])
        was = self.timeout
        self.timeout = self.timeout_for_harvest
        try:
            self._harvest_into(out, wanted, progress)
        finally:
            self.timeout = was
        out["counts"] = {k: len(out[k]) for k in ("artists", "albums", "tracks")}
        return out

    def _harvest_into(self, out: dict, wanted: list[str], progress) -> None:
        for kind in wanted:
            offset = 0
            while True:
                page = self._fetch_page_with_retry(kind, offset, progress)
                if not page.items:
                    break
                out[kind].extend(page.items)
                if progress:
                    progress(kind, len(out[kind]), page.total)
                offset += len(page.items)
                if not page.next_url or offset >= page.total:
                    break

    def _fetch_page_with_retry(self, kind: str, offset: int, progress) -> Page:
        """One harvest page, retried with a doubling deadline.

        A slow page is not a dead one: the first attempt at a 5 MB page has timed
        out on a player that answered the same request in 52 s an hour earlier,
        and giving up there would discard everything already collected.

        **The deadline doubles on each retry rather than staying put.** Every
        number in this module was measured against one 78 369-track library, and
        the per-request cost is not a property of the page — it is the cost of
        `paging.total` counting the table, so it grows with the library. A fixed
        ceiling is therefore a guess about somebody else's collection. Doubling
        removes the guess: a library several times larger simply takes a second
        or third attempt, and says so, instead of failing.
        """
        last: LibraryError | None = None
        base = self.timeout
        for attempt in range(1, HARVEST_RETRIES + 1):
            self.timeout = base * (2 ** (attempt - 1))
            try:
                return self.fetch(f"audio/{kind}", offset=offset, limit=MAX_LIMIT)
            except LibraryError as e:
                last = e
                if attempt < HARVEST_RETRIES:
                    if progress:
                        # Say the new deadline: on a very large library this is
                        # the difference between "it is working" and "it hung".
                        progress(f"{kind} (retry {attempt}, {base * 2**attempt:.0f}s)", offset, 0)
                    time.sleep(HARVEST_RETRY_PAUSE_SEC)
            finally:
                self.timeout = base
        raise last if last else LibraryError("harvest failed for an unknown reason")

    def search(self, harvest: dict, query: str, limit: int = 60) -> dict:
        """Substring search over a harvest. Case- and accent-insensitive.

        The device has no search endpoint, and asking it per keystroke would be
        unusable at 30 s a request — so the whole catalog is matched locally.
        """
        needle = _fold(query)
        if not needle:
            return {"artists": [], "albums": [], "tracks": []}
        found: dict[str, list] = {}
        for kind in ("artists", "albums", "tracks"):
            hits = []
            for item in harvest.get(kind) or []:
                if needle in _fold(item.get("name", "")):
                    hits.append(item)
                    if len(hits) >= limit:
                        break
            found[kind] = hits
        return found

    # ---------- the one write ----------

    def set_favorite(self, track_id: int, kind: str = "favorite") -> None:
        """Mark a track `favorite`, `dislike`, or `normal`.

        The only write this API exposes. Documented in the 2016 Crestron module;
        POST body shape is theirs.
        """
        if kind not in ("favorite", "dislike", "normal"):
            raise LibraryError(f"unknown favorite_type {kind!r}")
        body = json.dumps({"track": {"trackid": int(track_id), "favorite_type": kind}}).encode(
            "utf-8"
        )
        url = self._url(f"audio/tracks/{int(track_id)}")
        # No Content-Type on purpose: the player parses JSON without one, and
        # sending it makes a browser client fail its preflight (docs/16-gotchas.md).
        try:
            with http_open(_post(url, body), timeout=self.timeout):
                return
        except (HTTPError, URLError, OSError) as e:
            raise LibraryError(f"{e} on {url}") from e


def _post(url: str, body: bytes) -> Request:
    """A POST request object, kept out of the class so tests can see it."""
    return Request(url, data=body, method="POST")  # noqa: S310 - opened only by hap_common.http_open


# ---------- CLI ----------


def _fmt_track(t: dict) -> str:
    codec = t.get("codec") or {}
    spec = ""
    if codec:
        rate = codec.get("sample_rate", 0)
        spec = (
            f"  [{codec.get('codec_type', '?')} {rate / 1000:g}kHz/"
            f"{codec.get('bit_width', '?')}bit]"
        )
    artist = (t.get("artist") or {}).get("name", "")
    return f"  {t.get('trackid'):>7}  {t.get('name', '')[:44]:<44} {artist[:24]:<24}{spec}"


def _fmt_row(item: dict) -> str:
    for key in ("albumid", "artistid", "genreid", "playlistid"):
        if key in item:
            count = item.get("number_of_tracks", "")
            return f"  {item[key]:>7}  {item.get('name', '')[:52]:<52} {count:>6} pistes"
    return f"  {item}"


def _common_options(with_defaults: bool) -> argparse.ArgumentParser:
    """The paging flags, as a parent parser.

    They are attached on both sides of the subcommand so `... albums --limit 5`
    and `... --limit 5 albums` do the same thing. Only the top-level copy
    carries defaults: a subparser's defaults would overwrite a value given
    before the subcommand, so there they are suppressed and only set when typed.
    """
    dflt = (lambda v: v) if with_defaults else (lambda v: argparse.SUPPRESS)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--limit", type=int, default=dflt(30))
    common.add_argument("--offset", type=int, default=dflt(0))
    common.add_argument("--json", action="store_true", default=dflt(False), help="dump raw JSON")
    common.add_argument(
        "--timeout",
        type=float,
        default=dflt(DEFAULT_TIMEOUT_SEC),
        metavar="SEC",
        help=f"seconds to wait for one request (default {DEFAULT_TIMEOUT_SEC:.0f}). "
        "Raise it on a very large library: the cost of a request is the cost "
        "of counting your whole catalogue.",
    )
    common.add_argument(
        "--harvest-timeout",
        type=float,
        default=dflt(HARVEST_TIMEOUT_SEC),
        metavar="SEC",
        help=f"starting deadline for one harvest page (default "
        f"{HARVEST_TIMEOUT_SEC:.0f}); doubles on each retry.",
    )
    return common


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read a HAP music library over REST.", parents=[_common_options(True)]
    )
    hap_update.add_version_flag(parser)
    parser.add_argument("host", help="player IP or hostname")
    sub = parser.add_subparsers(dest="cmd", required=True)
    common = [_common_options(False)]
    for name in ("artists", "albums", "genres", "tracks", "playlists", "favorites", "count"):
        sub.add_parser(name, parents=common)
    for name in ("artist-albums", "album-tracks", "playlist-tracks", "track"):
        p = sub.add_parser(name, parents=common)
        p.add_argument("id", type=int)
    sub.add_parser("harvest", parents=common)
    p = sub.add_parser("search", parents=common)
    p.add_argument("query")
    return parser


def main(argv: list[str] | None = None) -> int:  # noqa: C901 - one branch per subcommand
    args = build_parser().parse_args(argv)
    hap_update.notice_at_exit()

    lib = Library(args.host, timeout=args.timeout, timeout_for_harvest=args.harvest_timeout)

    if args.cmd == "harvest":
        started = time.time()

        def show(kind: str, seen: int, total: int) -> None:
            spent = time.time() - started
            # Estimate from what this player has actually done, not from a
            # number measured on somebody else's library. The cost per request
            # grows with the catalogue, so a printed constant would be a lie on
            # any collection but the one it was measured on.
            eta = ""
            if total and seen and seen < total:
                remaining = spent / seen * (total - seen)
                eta = f", ~{remaining / 60:.0f} min left for {kind}"
            print(f"  {kind:<8} {seen:>6} / {total:<6} ({spent:.0f}s{eta})")

        print(
            f"Harvesting {args.host}. Time depends on the size of your library — "
            f"a 78 000-track one took 92 minutes.\n"
            f"Each page waits up to {int(lib.timeout_for_harvest)}s and doubles that "
            f"on a retry, so a much larger library is slower, not broken."
        )
        try:
            data = lib.harvest(progress=show)
        except LibraryError as e:
            print(f"error: {e}", file=sys.stderr)
            return 1
        where = save_harvest(data)
        print(f"\n{data['counts']} → {where}")
        return 0

    if args.cmd == "search":
        data = load_harvest(args.host)
        if data is None:
            print(
                f"no catalog cached for {args.host}. Run:\n"
                f"    python tools/hap_library.py {args.host} harvest",
                file=sys.stderr,
            )
            return 1
        hits = lib.search(data, args.query, limit=args.limit)
        for kind in ("artists", "albums", "tracks"):
            rows = hits[kind]
            if not rows:
                continue
            print(f"\n-- {kind} ({len(rows)})")
            for item in rows:
                print(_fmt_track(item) if "trackid" in item else _fmt_row(item))
        if not any(hits.values()):
            print("aucun résultat")
        return 0

    try:
        if args.cmd == "count":
            for what, fn in (
                ("pistes", lib.tracks),
                ("albums", lib.albums),
                ("artistes", lib.artists),
                ("genres", lib.genres),
            ):
                start = time.time()
                page = fn(0, 1)
                print(f"{what:>9}: {page.total:>7}   ({time.time() - start:.1f}s)")
            return 0

        if args.cmd == "track":
            item = lib.track(args.id)
            print(json.dumps(item, indent=2, ensure_ascii=False) if item else "introuvable")
            return 0

        lookup = {
            "artists": lambda: lib.artists(args.offset, args.limit),
            "albums": lambda: lib.albums(args.offset, args.limit),
            "genres": lambda: lib.genres(args.offset, args.limit),
            "tracks": lambda: lib.tracks(args.offset, args.limit),
            "playlists": lib.playlists,
            "favorites": lambda: lib.favorites(args.offset, args.limit),
            "artist-albums": lambda: lib.artist_albums(args.id, args.offset, args.limit),
            "album-tracks": lambda: lib.album_tracks(args.id, args.offset, args.limit),
            "playlist-tracks": lambda: lib.playlist_tracks(args.id, args.offset, args.limit),
        }
        page = lookup[args.cmd]()
    except LibraryError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(page.items, indent=2, ensure_ascii=False))
        return 0

    print(f"{len(page)} sur {page.total} (offset {page.offset})")
    for item in page:
        print(_fmt_track(item) if "trackid" in item else _fmt_row(item))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
