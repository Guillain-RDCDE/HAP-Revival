#!/usr/bin/env python3
"""
The web remote's library: the player's own catalogue, copied, as the apps do it.

The phone apps download the player's SQLite catalogue once (about 15 s for an
80 000-track library, see hap_db.py) and answer every screen from it: the home
shelves, an album, an artist, search as you type. The REST API needs 40-90 s for
a root listing and has no search at all, so the web remote does the same:

    LibraryCopy(ip).start_sync()   # in the background, at start-up
    with copy.open() as catalog:   # per request: sqlite connections are per thread
        catalog.albums(0, 200)

Until a copy exists (first start, player asleep, a mock device that has no
`database` service) `ready` is False and the server falls back to the REST API,
as before. Album covers go through `CoverCache`, which fetches each one from the
player once and keeps it, so a page full of tiles never queues forty requests on
a device that serves one at a time.

Stdlib only.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import sqlite3
import threading
import time
import urllib.parse
from collections import OrderedDict
from collections.abc import Callable, Iterator
from pathlib import Path

import hap_db
from hap_common import USER_CACHE_DIR, http_open, safe_name

#: A sync after an edit waits this long for the next edit (see request_sync).
SYNC_DEBOUNCE_SEC = 8.0
#: The copy is refreshed this often in the background. The remote's own plays and
#: favourites are written into it as they happen; this catches the rest.
SYNC_EVERY_SEC = 2 * 3600

#: How much cover art stays in memory.
COVER_MEMORY_BYTES = 64 * 1024 * 1024
#: Covers fetched from the player at once. It overlaps requests (6 covers: 486 ms
#: one after another, 308 ms side by side), but the remote's own controls must
#: never queue behind a wall of artwork.
COVER_FETCHES = 4
COVER_TIMEOUT_SEC = 20.0
#: How long a cover kept on disk is trusted (the player gives no validator).
COVER_MAX_AGE_SEC = 30 * 24 * 3600


def cover_folder(host: str) -> Path:
    """Where one player's covers are kept between runs (the owner's data, not the repo's)."""
    return USER_CACHE_DIR / "covers" / safe_name(host)


class LibraryCopy:
    """One player's catalogue copy and the background sync that keeps it fresh."""

    def __init__(
        self,
        host: str,
        path: Path | None = None,
        *,
        port: int = hap_db.API_PORT,
        client_factory: Callable[[], hap_db.DatabaseClient] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.path = Path(path) if path else hap_db.cache_path(host)
        self._client_factory = client_factory or (lambda: hap_db.DatabaseClient(host, port=port))
        self._has_copy = self._usable()
        self.status = "ready" if self._has_copy else "none"
        self.message = ""
        self.synced_at = 0.0
        self.revision = 0  # bumped each time the copy changes, so pages can reload
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._running = False
        self._timer: threading.Timer | None = None

    # ---- state

    def _usable(self) -> bool:
        if not self.path.is_file():
            return False
        try:
            hap_db.check_database(self.path)
        except hap_db.DatabaseSyncError:
            return False
        return True

    @property
    def ready(self) -> bool:
        """A sound copy is on disk: serve from it, even while a newer one is fetched."""
        return self._has_copy

    @property
    def syncing(self) -> bool:
        return self._running

    def to_dict(self) -> dict:
        out: dict = {
            "source": "database" if self.ready else "rest",
            "status": self.status,
            "syncing": self._running,
            "message": self.message,
            "synced_at": self.synced_at,
            "revision": self.revision,
        }
        if self.ready:
            with contextlib.suppress(Exception), self.open() as cat:
                out["counts"] = cat.counts()
        return out

    # ---- reading

    @contextlib.contextmanager
    def open(self) -> Iterator[hap_db.Catalog]:
        """A catalogue on the copy for this thread; closed on the way out."""
        cat = hap_db.Catalog(self.path, host=self.host, port=self.port)
        try:
            yield cat
        finally:
            cat.close()

    # ---- syncing

    def start_sync(self) -> bool:
        """Bring the copy up to date in the background. False if one is already running."""
        with self._lock:
            if self._running:
                return False
            self._running = True
        if self.status == "none":
            self.status = "syncing"
        threading.Thread(target=self._run, daemon=True, name="library-sync").start()
        return True

    def _run(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # One full copy per sync at most: the player offers no diff, so a play
            # during the download must not cost a second 61 MB copy.
            result = hap_db.sync(self._client_factory(), self.path, progress=self._note, max_full=1)
            if result.downloaded_bytes or result.applied:
                self.revision += 1
            self._has_copy = True
            self.status = "ready"
            self.message = ""
            self.synced_at = time.time()
        except Exception as e:  # a sync failure must never take the server down
            self.status = "error"
            self.message = str(e)
        finally:
            self._running = False

    def _note(self, msg: str) -> None:
        self.message = msg

    def request_sync(self, delay: float = SYNC_DEBOUNCE_SEC) -> None:
        """Sync once things have settled: each call within `delay` pushes it back.

        Editing a playlist is several writes in a row; each used to cost a full
        copy (15 s, the player offers no diff). Now the last one does.
        """
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            self._timer = threading.Timer(delay, self.start_sync)
            self._timer.daemon = True
            self._timer.start()

    def start_periodic(self, every: float = SYNC_EVERY_SEC) -> None:
        """Sync every `every` seconds in the background (new albums, edits made elsewhere)."""

        def loop() -> None:
            while True:
                time.sleep(every)
                self.start_sync()

        threading.Thread(target=loop, daemon=True, name="library-periodic").start()

    # ---- what the remote itself changed, written straight into the copy
    #
    # The player would only tell by a full download, so the copy follows what this
    # remote sees, as the player records it: its own statement for a play is
    # `UPDATE FT0002 SET PROP3046=PROP3046+1,PROPAA0E=? ...` (LibraryReader notes).
    # Recently Played, Most Played and the favourites stay current without one.

    def _write(self, sql: str, args: tuple) -> bool:
        if not self._has_copy:
            return False
        with self._write_lock:
            try:
                db = sqlite3.connect(f"file:{self.path}?mode=rw", uri=True, timeout=5)
                try:
                    with db:
                        changed = db.execute(sql, args).rowcount
                finally:
                    db.close()
            except sqlite3.Error:
                return False  # a copy from another firmware: the next sync will do
        return changed > 0

    def record_play(self, track_id: int) -> bool:
        """Count one play of `track_id` and make it the most recent."""
        return self._write(
            "UPDATE FT0002 SET PROP3046 = coalesce(PROP3046, 0) + 1, "
            "PROPAA0E = (SELECT coalesce(max(PROPAA0E), 0) + 1 FROM FT0002) WHERE PROP3601 = ?",
            (int(track_id),),
        )

    def mark_favorite(self, track_id: int, kind: str) -> bool:
        """Set the favourite mark the player keeps (`favorite`, `normal` or `dislike`)."""
        value = {v: k for k, v in hap_db.FAVORITE_TYPES.items()}.get(kind)
        if value is None:
            return False
        return self._write(
            "UPDATE FT0002 SET PROP087E = ? WHERE PROP3601 = ?", (value, int(track_id))
        )


class CoverCache:
    """Album covers fetched from the player once, then served from memory or disk.

    Only URLs on the player itself are fetched: the page names the cover by the
    URL the catalogue gave it, and a request for any other host is refused, so
    this can never be used to make the server fetch something else.

    Memory holds the most recent `max_bytes` of covers (they run from 24 kB to
    3.7 MB, 91 kB typical, measured on 144 albums); `folder`, when given, keeps
    every cover across restarts for `max_age` seconds — the player sends no
    validator (no ETag, no Last-Modified), so age is the only way to notice a
    cover that was replaced.
    """

    def __init__(
        self,
        max_bytes: int = COVER_MEMORY_BYTES,
        fetches: int = COVER_FETCHES,
        folder: Path | None = None,
        max_age: float = COVER_MAX_AGE_SEC,
    ) -> None:
        self.max_bytes = max_bytes
        self.folder = Path(folder) if folder else None
        self.max_age = max_age
        self._items: OrderedDict[str, tuple[str, bytes]] = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()
        self._gate = threading.Semaphore(fetches)

    @staticmethod
    def allowed(url: str, host: str) -> bool:
        parts = urllib.parse.urlsplit(url)
        return parts.scheme == "http" and parts.hostname == host and "/cover_art/" in parts.path

    def get(self, url: str) -> tuple[str, bytes] | None:
        with self._lock:
            hit = self._items.get(url)
            if hit is not None:
                self._items.move_to_end(url)
            return hit

    def put(self, url: str, content_type: str, body: bytes) -> None:
        with self._lock:
            old = self._items.pop(url, None)
            if old is not None:
                self._bytes -= len(old[1])
            self._items[url] = (content_type, body)
            self._bytes += len(body)
            while self._bytes > self.max_bytes and len(self._items) > 1:
                _, (_, dropped) = self._items.popitem(last=False)
                self._bytes -= len(dropped)

    # ---- disk

    def _path(self, url: str) -> Path | None:
        if self.folder is None:
            return None
        return self.folder / hashlib.sha256(url.encode("utf-8")).hexdigest()[:32]

    def _load(self, url: str) -> tuple[str, bytes] | None:
        path = self._path(url)
        try:
            if path is None or time.time() - path.stat().st_mtime > self.max_age:
                return None
            raw = path.read_bytes()
        except OSError:
            return None
        ctype, _, body = raw.partition(b"\n")
        if not body or not ctype.startswith(b"image/"):
            return None
        return ctype.decode("ascii", "replace"), body

    def _save(self, url: str, ctype: str, body: bytes) -> None:
        path = self._path(url)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(ctype.encode("ascii", "replace") + b"\n" + body)
            os.replace(tmp, path)
        except OSError:
            pass  # a full or read-only disk only costs a refetch

    # ---- the one entry point

    def fetch(self, url: str) -> tuple[str, bytes] | None:
        """The cover at `url`, from memory, disk or the player; None if it has none."""
        hit = self.get(url) or self._load(url)
        if hit is not None:
            self.put(url, *hit)
            return hit
        with self._gate:
            hit = self.get(url)  # another request may have fetched it meanwhile
            if hit is not None:
                return hit
            try:
                with http_open(url, timeout=COVER_TIMEOUT_SEC) as r:
                    body = r.read()
                    ctype = r.headers.get("Content-Type") or "image/jpeg"
            except OSError:
                return None
        if not body or not ctype.startswith("image/"):
            return None
        self.put(url, ctype, body)
        self._save(url, ctype, body)
        return ctype, body
