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
import threading
import time
import urllib.parse
from collections import OrderedDict
from collections.abc import Callable, Iterator
from pathlib import Path

import hap_db
from hap_common import http_open

#: How many covers stay in memory (a full-size cover is 20-150 kB).
COVER_CACHE_SIZE = 300
#: Covers fetched from the player at once: it serves one request at a time, and
#: the remote's own controls must not wait behind a wall of artwork.
COVER_FETCHES = 2
COVER_TIMEOUT_SEC = 20.0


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
        self._running = False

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
            result = hap_db.sync(self._client_factory(), self.path, progress=self._note)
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


class CoverCache:
    """Album covers fetched from the player once, then served from memory.

    Only URLs on the player itself are fetched: the page names the cover by the
    URL the catalogue gave it, and a request for any other host is refused, so
    this can never be used to make the server fetch something else.
    """

    def __init__(self, size: int = COVER_CACHE_SIZE, fetches: int = COVER_FETCHES) -> None:
        self.size = size
        self._items: OrderedDict[str, tuple[str, bytes]] = OrderedDict()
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
            self._items[url] = (content_type, body)
            self._items.move_to_end(url)
            while len(self._items) > self.size:
                self._items.popitem(last=False)

    def fetch(self, url: str) -> tuple[str, bytes] | None:
        """The cover at `url`, from memory or from the player; None if it has none."""
        hit = self.get(url)
        if hit is not None:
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
        return ctype, body
