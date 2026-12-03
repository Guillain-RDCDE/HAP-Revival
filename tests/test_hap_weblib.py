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
    jpeg = ("image/jpeg", b"\xff\xd8jpeg")
    cache = hap_weblib.CoverCache(max_bytes=2 * len(jpeg[1]))
    assert cache.fetch(base + "/cover_art/1") == jpeg
    assert cache.fetch(base + "/cover_art/1") == jpeg
    assert hits == ["/cover_art/1"]
    assert cache.fetch(base + "/cover_art/missing") is None
    assert cache.fetch(base + "/cover_art/page") is None, "not an image"
    cache.fetch(base + "/cover_art/2")
    cache.fetch(base + "/cover_art/3")
    assert cache.get(base + "/cover_art/1") is None, "over the byte budget: the oldest went first"
    assert cache.get(base + "/cover_art/3") is not None


def test_covers_are_kept_on_disk_across_restarts(image_server, tmp_path, monkeypatch):
    base, hits = image_server
    url = base + "/cover_art/7"
    assert hap_weblib.CoverCache(folder=tmp_path).fetch(url)[1] == b"\xff\xd8jpeg"
    again = hap_weblib.CoverCache(folder=tmp_path)  # a new run of the server
    assert again.fetch(url) == ("image/jpeg", b"\xff\xd8jpeg")
    assert hits == ["/cover_art/7"], "the second run read the disk"
    stale = hap_weblib.CoverCache(folder=tmp_path, max_age=-1)
    assert stale.fetch(url) is not None and len(hits) == 2, "too old: asked again"
    assert hap_weblib.cover_folder("192.168.1.28").name == "192.168.1.28"


def test_a_cover_folder_that_cannot_be_written_only_costs_a_refetch(image_server, tmp_path):
    base, _hits = image_server
    blocker = tmp_path / "file"
    blocker.write_text("x")
    cache = hap_weblib.CoverCache(folder=blocker / "covers")  # a folder under a file
    assert cache.fetch(base + "/cover_art/8") is not None


# ---------------------------------------------------------------- the remote's own changes


def test_a_play_is_counted_in_the_copy_as_the_player_does(tmp_path):
    copy = hap_weblib.LibraryCopy("10.0.0.5", build_catalog(tmp_path / "c.db"))
    assert copy.record_play(101)
    with copy.open() as cat:
        assert [t["trackid"] for t in cat.recently_played()] == [101, 100, 200]
        assert cat.track(101)["number_of_plays"] == 1
    assert copy.record_play(100)
    with copy.open() as cat:
        assert cat.recently_played()[0]["trackid"] == 100
        assert cat.track(100)["number_of_plays"] == 4
    assert not copy.record_play(999), "not in the copy"


def test_a_favourite_is_marked_in_the_copy(tmp_path):
    copy = hap_weblib.LibraryCopy("10.0.0.5", build_catalog(tmp_path / "c.db"))
    assert copy.mark_favorite(200, "favorite")
    assert copy.mark_favorite(100, "normal")
    with copy.open() as cat:
        assert [t["trackid"] for t in cat.favorites()] == [200]
    assert not copy.mark_favorite(200, "love"), "not one of the player's marks"


def test_no_copy_no_write(tmp_path):
    copy = hap_weblib.LibraryCopy("10.0.0.5", tmp_path / "none.db")
    assert not copy.record_play(100) and not copy.mark_favorite(100, "favorite")


def test_a_copy_without_the_play_order_column_is_left_alone(tmp_path):
    import sqlite3

    path = build_catalog(tmp_path / "c.db")
    db = sqlite3.connect(path)
    db.execute("ALTER TABLE FT0002 DROP COLUMN PROPAA0E")
    db.commit()
    db.close()
    assert not hap_weblib.LibraryCopy("10.0.0.5", path).record_play(100)


def test_syncs_asked_in_a_row_become_one(tmp_path, monkeypatch):
    copy = hap_weblib.LibraryCopy("10.0.0.5", build_catalog(tmp_path / "c.db"))
    started = []
    monkeypatch.setattr(copy, "start_sync", lambda: started.append(time.monotonic()))
    for _ in range(5):
        copy.request_sync(delay=0.2)
    time.sleep(0.6)
    assert len(started) == 1


def test_the_sync_takes_one_full_copy_at_most(player, tmp_path, monkeypatch):
    seen = {}
    real = hap_db.sync

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(hap_weblib.hap_db, "sync", spy)
    copy = hap_weblib.LibraryCopy("127.0.0.1", tmp_path / "copy.db", client_factory=player.factory)
    copy.start_sync()
    wait_idle(copy)
    assert seen["max_full"] == 1 and copy.ready


def test_periodic_sync_runs_in_the_background(tmp_path, monkeypatch):
    copy = hap_weblib.LibraryCopy("10.0.0.5", build_catalog(tmp_path / "c.db"))
    started = []
    monkeypatch.setattr(copy, "start_sync", lambda: started.append(1))
    copy.start_periodic(every=0.05)
    time.sleep(0.3)
    assert len(started) >= 2
