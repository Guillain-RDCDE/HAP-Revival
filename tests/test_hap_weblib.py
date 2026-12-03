"""hap_weblib: the web remote's catalogue copy and its cover cache.

The copy is synced against test_hap_db's loopback stand-in for the player's
`database` service; covers against a tiny loopback image server. Nothing
leaves the machine and no owner's library is involved.
"""

import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import hap_weblib
import pytest
from test_hap_db import FakePlayer, build_catalog, make_server

import hap_db


@pytest.fixture
def player(tmp_path):
    p = FakePlayer(tmp_path)
    server = make_server(p)
    port = server.server_address[1]
    p.factory = lambda: hap_db.DatabaseClient("127.0.0.1", port=port, upnp_port=port, timeout=10)
    yield p
    server.shutdown()
    server.server_close()


def wait_idle(copy, seconds=10.0):
    end = time.monotonic() + seconds
    while copy.syncing and time.monotonic() < end:
        time.sleep(0.02)
    assert not copy.syncing


def test_a_copy_already_on_disk_is_ready_at_once(tmp_path):
    copy = hap_weblib.LibraryCopy("10.0.0.5", build_catalog(tmp_path / "c.db"))
    assert copy.ready and copy.status == "ready"
    state = copy.to_dict()
    assert state["source"] == "database" and state["counts"]["tracks"] == 5
    with copy.open() as cat:
        assert cat.album(10)["image"]["url"].startswith("http://10.0.0.5:60200/")


def test_no_copy_means_rest(tmp_path):
    copy = hap_weblib.LibraryCopy("10.0.0.5", tmp_path / "none.db")
    assert not copy.ready and copy.to_dict() == {
        "source": "rest",
        "status": "none",
        "syncing": False,
        "message": "",
        "synced_at": 0.0,
        "revision": 0,
    }
    (tmp_path / "junk.db").write_bytes(b"not a database")
    assert not hap_weblib.LibraryCopy("10.0.0.5", tmp_path / "junk.db").ready


def test_sync_downloads_the_copy_in_the_background(player, tmp_path):
    copy = hap_weblib.LibraryCopy(
        "127.0.0.1", tmp_path / "sub" / "copy.db", client_factory=player.factory
    )
    assert copy.start_sync()
    wait_idle(copy)
    assert copy.ready and copy.status == "ready" and copy.revision == 1 and copy.synced_at
    # Up to date: nothing downloaded, the revision (what pages reload on) stays.
    assert copy.start_sync()
    wait_idle(copy)
    assert copy.revision == 1 and copy.status == "ready"


def test_a_failed_sync_keeps_serving_the_old_copy(tmp_path):
    def unreachable():
        return hap_db.DatabaseClient("127.0.0.1", port=1, upnp_port=1, timeout=1)

    fresh = hap_weblib.LibraryCopy("127.0.0.1", tmp_path / "none.db", client_factory=unreachable)
    fresh.start_sync()
    wait_idle(fresh)
    assert fresh.status == "error" and fresh.message and not fresh.ready

    old = hap_weblib.LibraryCopy(
        "127.0.0.1", build_catalog(tmp_path / "c.db"), client_factory=unreachable
    )
    old.start_sync()
    wait_idle(old)
    assert old.status == "error" and old.ready, "the copy on disk still answers"


# ---------------------------------------------------------------- covers


@pytest.fixture
def image_server():
    hits = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def do_GET(self):
            hits.append(self.path)
            if "missing" in self.path:
                self.send_response(404)
                self.end_headers()
                return
            body, ctype = (
                (b"<html>", "text/html") if "page" in self.path else (b"\xff\xd8jpeg", "image/jpeg")
            )
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", hits
    server.shutdown()
    server.server_close()


def test_only_the_players_own_covers_are_fetched():
    allowed = hap_weblib.CoverCache.allowed
    assert allowed(
        "http://10.0.0.5:60200/sony/contentdb/v100/audio/albums/images/cover_art/A1", "10.0.0.5"
    )
    assert not allowed("http://10.0.0.6:60200/x/cover_art/A1", "10.0.0.5"), "another host"
    assert not allowed("http://10.0.0.5:60200/sony/system", "10.0.0.5"), "not a cover"
    assert not allowed("file:///etc/passwd?cover_art/", "10.0.0.5")
    assert not allowed("http://10.0.0.5@evil.example/cover_art/x", "10.0.0.5")


def test_a_cover_is_fetched_once_then_served_from_memory(image_server):
    base, hits = image_server
    cache = hap_weblib.CoverCache(size=2)
    assert cache.fetch(base + "/cover_art/1") == ("image/jpeg", b"\xff\xd8jpeg")
    assert cache.fetch(base + "/cover_art/1") == ("image/jpeg", b"\xff\xd8jpeg")
    assert hits == ["/cover_art/1"]
    assert cache.fetch(base + "/cover_art/missing") is None
    assert cache.fetch(base + "/cover_art/page") is None, "not an image"
    cache.fetch(base + "/cover_art/2")
    cache.fetch(base + "/cover_art/3")
    assert cache.get(base + "/cover_art/1") is None, "the oldest went first"
    assert cache.get(base + "/cover_art/3") is not None
