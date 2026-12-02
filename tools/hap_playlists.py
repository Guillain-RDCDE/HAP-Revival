#!/usr/bin/env python3
"""
User playlists on the HAP: list, read, create, fill, delete.

Sony's phone app had playlist editing; the methods behind it are still on the
player, and the player's own built-in web page (``HAP_app.html``, served on
port 60100) uses them. That page is where the recipe below comes from, and it
was confirmed on a real HAP-Z1ES (19404R) on 2026-11-29:

- ``avContent.createPlaylist`` v1.0, ``params: [{"name": "..."}]`` and a
  top-level ``"data": ""`` next to ``params``. Answers
  ``{"uri": "database:list?id=N&originalVersion=0"}``. User playlists are
  numbered from 1; the four automatic ones (Newly Added, Most Played, Least
  Played, Recently Played) are -1..-4.
- ``avContent.updatePlaylist`` v1.0, ``params: [{"uri": "database:list?id=N&originalVersion=V"}]``,
  ``"data": "types=4&ids=<track>&positions=<n>"``: inserts ONE track, answers
  the playlist's new version (V+1).
  **A repeated type (``types=4,4&ids=a,b``) is accepted, bumps the version,
  and adds nothing.** One ``types=4`` with several ids does add them all
  (2026-12-02), but tracks go in one call each here, as Sony's own page does,
  which is what makes `fill` resumable. Removing and moving tracks:
  ``HAP.remove_from_playlist`` / ``HAP.move_in_playlist`` in hap_client.py.
- ``avContent.deletePlaylist`` v1.0, ``params: [{"uri": "database:list?id=N&originalVersion=0"}]``.
- Reading goes through the REST library API: ``audio/playlists`` (with each
  list's ``version``) and ``audio/playlists/N/tracks``.

**Pace the writes.** Sony's page waits 400 ms between two tracks. Sent back to
back, the player took four tracks, then dropped the connection and restarted
its services (about a minute without an API). With a pause it took 41 tracks
in a row at about one per second. So `fill` pauses, and if the player drops
out anyway it waits for it to come back, reads the playlist again, and goes on
from where the player actually is.

Stdlib only.
"""

from __future__ import annotations

import json
import time
import urllib.parse
from dataclasses import dataclass
from urllib.error import HTTPError, URLError
from urllib.request import Request

from hap_common import API_PORT, http_open
from hap_library import Library, LibraryError


class PlaylistError(Exception):
    """The player refused or did not answer a playlist call."""


@dataclass
class Playlist:
    playlist_id: int
    name: str
    tracks: int
    version: int

    @property
    def automatic(self) -> bool:
        """The player's own lists (Newly Added…), which cannot be edited."""
        return self.playlist_id < 0


def list_uri(playlist_id: int, version: int = 0) -> str:
    return f"database:list?id={int(playlist_id)}&originalVersion={int(version)}"


def parse_list_uri(uri: str) -> tuple[int, int]:
    """``database:list?id=N&originalVersion=M`` -> (N, M)."""
    q = urllib.parse.parse_qs(uri.split("?", 1)[1] if "?" in uri else "")
    try:
        return int(q["id"][0]), int(q.get("originalVersion", ["0"])[0])
    except (KeyError, ValueError) as e:
        raise PlaylistError(f"unexpected playlist uri {uri!r}") from e


class Playlists:
    """Playlist calls against one player."""

    def __init__(self, host: str, port: int = API_PORT, timeout: float = 120.0) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.library = Library(host, port=port, timeout=timeout)

    # ---------- the JSON-RPC writes ----------

    def _call(self, method: str, params: list, data: str | None = None) -> list:
        envelope: dict = {"method": method, "id": 1, "params": params, "version": "1.0"}
        if data is not None:
            envelope["data"] = data
        url = f"http://{self.host}:{self.port}/sony/avContent"
        req = Request(
            url,
            data=json.dumps(envelope).encode("utf-8"),
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        try:
            with http_open(req, timeout=self.timeout) as r:
                reply = json.loads(r.read().decode("utf-8", errors="replace"))
        except (HTTPError, URLError, OSError, json.JSONDecodeError) as e:
            raise PlaylistError(f"{method}: {e}") from e
        if "error" in reply:
            raise PlaylistError(f"{method}: {reply['error']}")
        return reply.get("result") or []

    def create(self, name: str) -> int:
        """A new, empty playlist. Returns its id."""
        result = self._call("createPlaylist", [{"name": name}], data="")
        if not result or "uri" not in result[0]:
            raise PlaylistError(f"createPlaylist: no uri in {result!r}")
        return parse_list_uri(result[0]["uri"])[0]

    def add(self, playlist_id: int, version: int, track_id: int, position: int) -> int:
        """Insert one track at `position`. Returns the playlist's new version."""
        data = f"types=4&ids={int(track_id)}&positions={int(position)}"
        result = self._call("updatePlaylist", [{"uri": list_uri(playlist_id, version)}], data=data)
        if not result or "uri" not in result[0]:
            raise PlaylistError(f"updatePlaylist: no uri in {result!r}")
        return parse_list_uri(result[0]["uri"])[1]

    def delete(self, playlist_id: int) -> None:
        if int(playlist_id) < 0:
            raise PlaylistError("the player's automatic playlists cannot be deleted")
        self._call("deletePlaylist", [{"uri": list_uri(playlist_id)}])

    #: Pause between two tracks; Sony's own page uses 0.4 s.
    pause = 0.5
    #: How long to wait for a player that dropped out to answer again.
    comeback_sec = 300.0

    def write(self, name: str, track_ids: list[int], progress=None, created=None) -> int:
        """Create `name` and fill it, in order. Returns the new playlist's id.

        `created(pid)` is called as soon as the playlist exists, before any
        track goes in, so a caller can record it even if the filling fails.
        `progress(done, total)` is called after each track.
        """
        pid = self.create(name)
        if created:
            created(pid)
        self.fill(pid, track_ids, progress)
        return pid

    def fill(self, playlist_id: int, track_ids: list[int], progress=None) -> None:
        """Append `track_ids` to a playlist that holds a prefix of them (or nothing).

        Paced, and resumable: if the player drops out, wait for it, read the
        playlist back, and go on from there.
        """
        have = self.track_ids(playlist_id)
        if have != track_ids[: len(have)]:
            raise PlaylistError(
                f"playlist {playlist_id} holds tracks this list does not start with"
            )
        version = self.version(playlist_id)
        pos = len(have)
        retried = False
        while pos < len(track_ids):
            try:
                version = self.add(playlist_id, version, track_ids[pos], pos)
            except PlaylistError:
                if retried:
                    raise
                retried = True
                self.wait_until_back()
                have = self.track_ids(playlist_id)
                pos, version = len(have), self.version(playlist_id)
                continue
            retried = False
            pos += 1
            if progress:
                progress(pos, len(track_ids))
            if self.pause and pos < len(track_ids):
                time.sleep(self.pause)

    def wait_until_back(self) -> None:
        """Poll the player until its API answers, or give up."""
        deadline = time.monotonic() + self.comeback_sec
        while time.monotonic() < deadline:
            try:
                self.all()
                return
            except PlaylistError:
                time.sleep(10)
        raise PlaylistError(f"the player did not come back within {self.comeback_sec:.0f} s")

    def version(self, playlist_id: int) -> int:
        for p in self.all():
            if p.playlist_id == int(playlist_id):
                return p.version
        raise PlaylistError(f"no playlist {playlist_id} on the player")

    # ---------- the REST reads ----------

    def all(self) -> list[Playlist]:
        try:
            page = self.library.fetch("audio/playlists", offset=0, limit=1000)
        except LibraryError as e:
            raise PlaylistError(str(e)) from e
        return [
            Playlist(
                int(p.get("playlistid", 0)),
                str(p.get("name", "")),
                int(p.get("number_of_tracks", 0) or 0),
                int(p.get("version", 0) or 0),
            )
            for p in page.items
        ]

    def find(self, name: str) -> list[Playlist]:
        """User playlists called exactly `name` (the player allows duplicates)."""
        return [p for p in self.all() if not p.automatic and p.name == name]

    def track_ids(self, playlist_id: int) -> list[int]:
        try:
            page = self.library.fetch(
                f"audio/playlists/{int(playlist_id)}/tracks", offset=0, limit=5000
            )
        except LibraryError as e:
            raise PlaylistError(str(e)) from e
        return [int(t["trackid"]) for t in page.items if "trackid" in t]
