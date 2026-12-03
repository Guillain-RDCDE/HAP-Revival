"""hap_db: the library in one download (database service, downloadByDiff).

Everything runs against a small synthetic catalogue built here with the real
table and column names, and a loopback stand-in for the player that answers the
way the real one did on 2026-12-02 (research/notes/2026-12-02-database-download.md).
No owner's library is ever involved.
"""

import json
import sqlite3
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import hap_db

SERIAL = "20191008090815"
UDN = "00000000-0000-1010-8000-0000000000AA"


# ---------------------------------------------------------------- fixtures


def build_catalog(path, version=100, serial=SERIAL):
    """A catalogue with two albums, three artists, one playlist and a favourite."""
    db = sqlite3.connect(str(path))
    db.executescript(
        """
        CREATE TABLE FT0002 (PROP3601 INTEGER PRIMARY KEY, PROP7020 TEXT, PROP7007 TEXT,
            PROP3047 INTEGER, PROP2053 INTEGER, PROP10A3 INTEGER, PROP6844 INTEGER,
            PROP3046 INTEGER, PROP087E INTEGER, PROP58DF INTEGER, PROP304B INTEGER,
            PROP3048 INTEGER, PROP10DE INTEGER, PROP304C INTEGER, PROPB2BB INTEGER,
            PROP7052 INTEGER, PROP7045 INTEGER);
        CREATE TABLE FT000A (PROP3601 INTEGER PRIMARY KEY, PROP7020 TEXT, PROP6844 INTEGER,
            PROP7055 TEXT, PROP7065 TEXT, PROP78D9 BLOB, PROPAA10 INTEGER);
        CREATE TABLE FT5202 (PROP3601 INTEGER PRIMARY KEY, PROP7020 TEXT, PROP7065 TEXT);
        CREATE TABLE FT4502 (PROP3601 INTEGER PRIMARY KEY, PROP7020 TEXT);
        CREATE TABLE FT6F02 (PROP3601 INTEGER PRIMARY KEY, PROP7020 TEXT);
        CREATE TABLE FT0000 (PROP3601 INTEGER PRIMARY KEY, PROP7020 TEXT);
        CREATE TABLE FTF003 (PROP3601 INTEGER PRIMARY KEY, PROP7020 TEXT, PROP106E INTEGER,
            PROPAA70 INTEGER);
        CREATE TABLE FTF004 (PROP3601 INTEGER, PROP3006 INTEGER, PROP2053 INTEGER);
        CREATE TABLE FTF0FF (PROP3601 INTEGER PRIMARY KEY, PROPFFF0 INTEGER, PROPFFF1 TEXT);
        INSERT INTO FT5202 VALUES (1, 'Miles Davis', 'davis miles'),
                                  (2, 'Bill Evans', 'evans bill'), (3, 'Portishead', 'portishead');
        INSERT INTO FT4502 VALUES (0, ''), (7, 'Jazz');
        INSERT INTO FT000A VALUES (10, 'Kind of Blue', 1959, 'Miles Davis', 'kind of blue',
                                   X'FFD8FFE000', 1),
                                  (11, 'Dummy', 1994, 'Portishead', 'dummy', NULL, 0);
        -- album 10 stored out of order, two discs, as the player keeps them
        INSERT INTO FT0002 VALUES
          (102, 'Flamenco Sketches', 'c.flac', 560, 1, 2, 1959, 0, 0, 1, 49, 96000, 24, 4000000,
           10, 1, 7),
          (100, 'So What', 'a.flac', 562, 1, 1, 1959, 3, 1, 1, 49, 44100, 16, 1000000, 10, 1, 7),
          (101, 'Blue in Green', 'b.flac', 337, 2, 1, 1959, 0, 0, 1, 49, 44100, 16, 900000,
           10, 2, 7),
          (200, 'Mysterons', 'd.mp3', 306, 1, 1, 1994, 1, 0, 1, 81, 44100, 16, 320000, 11, 3, 0),
          (201, 'Broken', 'e.wma', 10, 2, 1, 1994, 0, 0, 0, 0, 0, 0, 0, 11, 3, 0);
        INSERT INTO FTF003 VALUES (1, 'Evening', 2, 5);
        INSERT INTO FTF004 VALUES (200, 1, 0), (100, 1, 1);
        -- the play order, set with each play (0: never played)
        ALTER TABLE FT0002 ADD COLUMN PROPAA0E INTEGER DEFAULT 0;
        UPDATE FT0002 SET PROPAA0E = 7 WHERE PROP3601 = 200;
        UPDATE FT0002 SET PROPAA0E = 9 WHERE PROP3601 = 100;
        """
    )
    db.executemany(
        "INSERT INTO FTF0FF VALUES (?, ?, ?)",
        [(0, version, ""), (1, 0, serial), (256, 0, "ver 14.00")],
    )
    db.commit()
    db.close()
    return path


def build_history(path, entries, serial=SERIAL):
    """The player's diff file: `entries` are (history id, sql, [(text, blob), ...])."""
    db = sqlite3.connect(str(path))
    db.executescript(
        """
        CREATE TABLE FTF080 (PROP3601 INTEGER PRIMARY KEY, PROPC031 TEXT, PROPC034 INTEGER);
        CREATE TABLE FTF081 (PROP3601 INTEGER PRIMARY KEY, PROPC030 INTEGER, PROPC032 TEXT,
                             PROPC033 BLOB);
        CREATE TABLE FTF0FF (PROP3601 INTEGER PRIMARY KEY, PROPFFF0 INTEGER, PROPFFF1 TEXT);
        """
    )
    db.executemany(
        "INSERT INTO FTF0FF VALUES (?, ?, ?)", [(0, 1, ""), (1, 0, serial), (256, 0, "ver 4.00")]
    )
    n = 0
    for hid, sql, params in entries:
        db.execute("INSERT INTO FTF080 VALUES (?, ?, 0)", (hid, sql))
        for text, blob in params:
            n += 1
            db.execute("INSERT INTO FTF081 VALUES (?, ?, ?, ?)", (n, hid, text, blob))
    db.commit()
    db.close()
    return path


PLAY_100 = (101, "UPDATE FT0002 SET PROP3046=PROP3046+1 WHERE PROP3601=?", [("100", None)])
NEW_PLAYLIST = (
    102,
    "INSERT INTO FTF003(PROP3601, PROP7020, PROP106E, PROPAA70) VALUES(?,?,?,?)",
    [("2", None), ("Morning", None), ("0", None), ("0", None)],
)
NEW_COVER = (
    103,
    "UPDATE FT000A SET PROP78D9=? WHERE PROP3601=?",
    [(None, b"\xff\xd8new"), ("11", None)],
)


# ---------------------------------------------------------------- protocol


def test_uri_is_built_as_the_app_builds_it():
    assert hap_db.database_uri(UDN, "hdd", "0", -1) == (
        f"database:{UDN}?dbType=hdd&dbSerial=0&originalVersion=-1"
    )


def test_local_state_of_no_copy_is_what_the_app_sends_first(tmp_path):
    assert hap_db.local_state(tmp_path / "none.db") == ("0", -1)


def test_local_state_reads_the_define_table(tmp_path):
    path = build_catalog(tmp_path / "c.db", version=738049)
    assert hap_db.local_state(path) == (SERIAL, 738049)


# ---------------------------------------------------------------- diff


def test_diff_replays_only_what_is_newer(tmp_path):
    path = build_catalog(tmp_path / "c.db", version=101)
    hist = build_history(tmp_path / "h.db", [PLAY_100, NEW_PLAYLIST, NEW_COVER])
    assert hap_db.apply_diff(path, hist) == 2, "101 is already in the copy"
    db = sqlite3.connect(str(path))
    assert db.execute("SELECT PROP3046 FROM FT0002 WHERE PROP3601=100").fetchone() == (3,)
    assert db.execute("SELECT PROP7020 FROM FTF003 WHERE PROP3601=2").fetchone() == ("Morning",)
    assert db.execute("SELECT PROP78D9 FROM FT000A WHERE PROP3601=11").fetchone() == (
        b"\xff\xd8new",
    )
    db.close()
    assert hap_db.local_state(path) == (SERIAL, 103)


def test_diff_for_another_serial_is_refused(tmp_path):
    path = build_catalog(tmp_path / "c.db", version=100)
    hist = build_history(tmp_path / "h.db", [PLAY_100], serial="20200101000000")
    with pytest.raises(hap_db.DatabaseSyncError, match="serial"):
        hap_db.apply_diff(path, hist)


def test_a_diff_that_is_not_row_changes_is_refused_whole(tmp_path):
    path = build_catalog(tmp_path / "c.db", version=100)
    hist = build_history(tmp_path / "h.db", [PLAY_100, (102, "DROP TABLE FT0002", [])])
    with pytest.raises(hap_db.DatabaseSyncError, match="refusing"):
        hap_db.apply_diff(path, hist)
    db = sqlite3.connect(str(path))
    assert db.execute("SELECT PROP3046 FROM FT0002 WHERE PROP3601=100").fetchone() == (3,), (
        "the first statement was rolled back with the rest"
    )
    db.close()
    assert hap_db.local_state(path) == (SERIAL, 100)


# ---------------------------------------------------------------- queries


@pytest.fixture
def catalog(tmp_path):
    cat = hap_db.Catalog(build_catalog(tmp_path / "c.db"), host="10.0.0.5")
    yield cat
    cat.close()


def test_counts(catalog):
    counts = catalog.counts()
    assert counts["tracks"] == 5 and counts["albums"] == 2 and counts["artists"] == 3
    assert counts["playlists"] == 1 and counts["playlist_tracks"] == 2
    assert counts["thumbnails"] == 1


def test_album_shape_matches_the_rest_api(catalog):
    album = catalog.album(10)
    assert album == {
        "albumid": 10,
        "name": "Kind of Blue",
        "release_date": "1959",
        "number_of_tracks": 3,
        "duration": 562 + 337 + 560,
        "album_artist": {"name": "Miles Davis"},
        "url": "http://10.0.0.5:60200/sony/contentdb/v100/audio/albums/10",
        "tracks_url": "http://10.0.0.5:60200/sony/contentdb/v100/audio/albums/10/tracks",
        "image": {
            "url": "http://10.0.0.5:60200/sony/contentdb/v100/audio/albums/images/cover_art/A000000A"
        },
    }
    assert catalog.album(999) is None


def test_album_tracks_come_in_disc_then_track_order(catalog):
    page = catalog.album_tracks(10)
    assert [t["trackid"] for t in page] == [100, 101, 102]
    assert page.total == 3


def test_track_shape_matches_the_rest_api(catalog):
    track = catalog.track(100)
    assert track["name"] == "So What" and track["filename"] == "a.flac"
    assert track["release_date"] == "1959" and track["number_of_plays"] == 3
    assert track["favorite_type"] == "favorite" and track["playable"] == "true"
    assert track["codec"] == {
        "codec_type": "flac",
        "sample_rate": 44100,
        "bit_width": 16,
        "bit_rate": 1000000,
    }
    assert track["artist"]["artistid"] == 1 and track["artist"]["name"] == "Miles Davis"
    assert track["album"]["albumid"] == 10 and track["album"]["number_of_tracks"] == 3
    assert track["genre"]["name"] == "Jazz"
    broken = catalog.track(201)
    assert broken["playable"] == "false" and broken["codec"]["codec_type"] == ""


def test_without_a_host_there_are_no_urls(tmp_path):
    cat = hap_db.Catalog(build_catalog(tmp_path / "c.db"))
    try:
        assert "url" not in cat.album(10) and "image" not in cat.album(10)
        assert "url" not in cat.track(100)
    finally:
        cat.close()


def test_artists_albums_playlists_favorites(catalog):
    artists = catalog.artists()
    assert [a["name"] for a in artists] == ["Miles Davis", "Bill Evans", "Portishead"]
    assert artists.items[0]["number_of_tracks"] == 2
    assert [a["albumid"] for a in catalog.artist_albums(2)] == [10]
    assert [a["albumid"] for a in catalog.albums()] == [11, 10], "by sort name"
    assert catalog.albums(offset=1, limit=1).items[0]["albumid"] == 10
    playlists = catalog.playlists()
    assert playlists.items[0]["playlistid"] == 1 and playlists.items[0]["version"] == 5
    assert [t["trackid"] for t in catalog.playlist_tracks(1)] == [200, 100]
    assert [t["trackid"] for t in catalog.favorites()] == [100]
    assert catalog.genres().total == 2


def test_home_lists_are_computed_from_the_copy(catalog):
    assert [t["trackid"] for t in catalog.newly_added()] == [201, 200, 102, 101, 100]
    assert [t["trackid"] for t in catalog.newly_added(limit=2)] == [201, 200]
    assert [t["trackid"] for t in catalog.recently_played()] == [100, 200], "last played first"
    assert [t["trackid"] for t in catalog.most_played()] == [100, 200], "never played left out"
    assert [t["trackid"] for t in catalog.hi_res()] == [102], "above 48 kHz or 16 bits"


def test_artist_and_their_tracks_in_album_order(catalog):
    assert catalog.artist(1)["name"] == "Miles Davis" and catalog.artist(99) is None
    assert [t["trackid"] for t in catalog.artist_tracks(1)] == [100, 102]


def test_search_matches_names_and_artists(catalog):
    found = catalog.search("miles")
    assert [a["name"] for a in found["artists"]] == ["Miles Davis"]
    assert [a["albumid"] for a in found["albums"]] == [10], "an album matches by its artist"
    assert {t["trackid"] for t in found["tracks"]} == {100, 102}, "a track by its artist"
    assert catalog.search("SKETCH")["tracks"][0]["trackid"] == 102, "case does not matter"
    assert catalog.search("  ") == {"artists": [], "albums": [], "tracks": []}
    assert catalog.search("%")["tracks"] == [], "LIKE wildcards are taken literally"


def test_thumbnail(catalog):
    assert catalog.thumbnail(10) == b"\xff\xd8\xff\xe0\x00"
    assert catalog.thumbnail(11) is None


# ---------------------------------------------------------------- a stand-in player


class FakePlayer:
    """Answers like the real player: the location only when `dbType` is in the URI."""

    def __init__(self, tmp_path):
        self.full = build_catalog(tmp_path / "player_full.db", version=100)
        self.history = None
        self.requests = []

    def version(self):
        return hap_db.local_state(self.full)


def make_server(player):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def _send(self, code, body, ctype="application/octet-stream"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/hap.xml":
                xml = f"<root><device><UDN>uuid:{UDN}</UDN></device></root>"
                return self._send(200, xml.encode(), "text/xml")
            name = self.path.rsplit("/", 1)[-1]
            src = {"hdd_browse.db": player.full, "hdd_history.db": player.history}.get(name)
            if src is None:
                return self._send(404, b"")
            return self._send(200, src.read_bytes())

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            player.requests.append((body, {k.lower(): v for k, v in self.headers.items()}))
            uri = body["params"][0]["uri"]
            _, _, query = uri.partition("?")
            q = dict(urllib.parse.parse_qsl(query, keep_blank_values=True))
            base = f"http://127.0.0.1:{self.server.server_address[1]}/sony/database/storage/"
            serial, version = player.version()
            if q.get("dbType") != "hdd":
                kind, loc = "all", ""  # the 2026-05 symptom
            elif q.get("dbSerial") == serial and int(q["originalVersion"]) == version:
                kind, loc = "none", ""
            elif player.history is not None and q.get("dbSerial") == serial:
                kind, loc = "diff", base + "hdd_history.db"
            else:
                kind, loc = "all", base + "hdd_browse.db"
            result = {"dbType": q.get("dbType", ""), "type": kind, "location": loc}
            self._send(200, json.dumps({"result": [result], "id": 1}).encode(), "application/json")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def player(tmp_path):
    p = FakePlayer(tmp_path)
    server = make_server(p)
    port = server.server_address[1]
    p.client = hap_db.DatabaseClient("127.0.0.1", port=port, upnp_port=port, timeout=10)
    yield p
    server.shutdown()
    server.server_close()


def test_first_sync_downloads_the_whole_catalogue_then_confirms(player, tmp_path):
    cache = tmp_path / "cache" / "copy.db"
    result = hap_db.sync(player.client, cache)
    assert result.kind == "none" and result.rounds == 2
    assert (result.serial, result.version) == (SERIAL, 100)
    assert result.downloaded_bytes == player.full.stat().st_size
    first_uri = player.requests[0][0]["params"][0]["uri"]
    assert first_uri == f"database:{UDN}?dbType=hdd&dbSerial=0&originalVersion=-1"
    assert player.requests[0][1]["x-hap-device-id"], "sent as the app sends it"
    assert not list(cache.parent.glob("*.part")) and not list(cache.parent.glob("*.new"))


def test_second_sync_replays_the_diff(player, tmp_path):
    cache = tmp_path / "copy.db"
    hap_db.sync(player.client, cache)
    # The player moves on: a play and a new playlist, and offers them as a diff.
    hist = build_history(tmp_path / "player_hist.db", [PLAY_100, NEW_PLAYLIST])
    hap_db.apply_diff(player.full, hist)
    player.history = hist
    result = hap_db.sync(player.client, cache)
    assert result.kind == "none" and result.applied == 2
    assert result.version == 102
    assert result.downloaded_bytes == hist.stat().st_size, "only the small file"
    cat = hap_db.Catalog(cache)
    try:
        assert cat.track(100)["number_of_plays"] == 4
        assert [p["name"] for p in cat.playlists()] == ["Evening", "Morning"]
    finally:
        cat.close()


def test_a_diff_that_does_not_apply_falls_back_to_a_full_copy(player, tmp_path):
    cache = tmp_path / "copy.db"
    hap_db.sync(player.client, cache)
    bad = build_history(tmp_path / "bad.db", [(101, "DROP TABLE FT0002", [])])
    hap_db.apply_diff(player.full, build_history(tmp_path / "ok.db", [PLAY_100]))
    player.history = bad
    result = hap_db.sync(player.client, cache)
    assert result.kind == "none" and result.version == 101 and result.rounds == 3
    cat = hap_db.Catalog(cache)
    try:
        assert cat.track(100)["number_of_plays"] == 4
    finally:
        cat.close()


def test_without_dbtype_the_player_gives_no_location(player):
    """The 2026-05 failure, reproduced: the shell ate `<udn>?dbType` from the URI."""
    with pytest.raises(hap_db.DatabaseSyncError, match="no location"):
        player.client.fetch("", player.full.with_name("x.db"))
    answer = hap_db.rpc_post(
        "127.0.0.1",
        "database",
        "downloadByDiff",
        "1.0",
        [{"uri": "database:=hdd&dbSerial=0&originalVersion=0"}],
        port=player.client.port,
        timeout=10,
    ).body["result"][0]
    assert answer == {"dbType": "", "type": "all", "location": ""}


def test_a_corrupt_download_is_not_installed(player, tmp_path):
    cache = build_catalog(tmp_path / "copy.db", version=1)
    player.full.write_bytes(b"not a database at all" * 100)
    with pytest.raises(hap_db.DatabaseSyncError):
        hap_db.sync(player.client, cache)
    assert hap_db.local_state(cache) == (SERIAL, 1), "the old copy is kept"


# ---------------------------------------------------------------- CLI


def test_cli_reads_the_cached_copy(tmp_path, capsys):
    path = build_catalog(tmp_path / "c.db")
    assert hap_db.main(["10.0.0.5", "--db", str(path), "album-tracks", "10"]) == 0
    out = capsys.readouterr().out
    assert "3 of 3" in out and "So What" in out
    assert hap_db.main(["10.0.0.5", "--db", str(path), "counts"]) == 0
    assert json.loads(capsys.readouterr().out)["albums"] == 2
    thumb = tmp_path / "t.jpg"
    assert hap_db.main(["10.0.0.5", "--db", str(path), "thumbnail", "10", str(thumb)]) == 0
    assert thumb.read_bytes().startswith(b"\xff\xd8")
    assert hap_db.main(["10.0.0.5", "--db", str(tmp_path / "missing.db"), "albums"]) == 1


def test_cli_sync_against_the_stand_in(player, tmp_path, capsys, monkeypatch):
    cache = tmp_path / "copy.db"
    port = str(player.client.port)
    # The CLI reads hap.xml on the UPnP port; point it at the stand-in.
    real = hap_db.DatabaseClient

    def on_stand_in(host, port, **_k):
        return real(host, port=port, upnp_port=port, timeout=10)

    monkeypatch.setattr(hap_db, "DatabaseClient", on_stand_in)
    assert hap_db.main(["127.0.0.1", "--port", port, "--db", str(cache), "sync"]) == 0
    assert "none: serial 20191008090815, version 100" in capsys.readouterr().out


# ---------------------------------------------------------------- faster, fewer downloads


def test_a_library_that_moves_during_the_download_is_not_fetched_twice(player, tmp_path):
    """The player offers no diff: a play during the 15 s download means "all" again."""
    real_fetch = player.client.fetch

    def fetch_then_play(location, dest):
        got = real_fetch(location, dest)
        build_catalog(player.full.with_name("next.db"), version=101)
        player.full.with_name("next.db").replace(player.full)  # a track ended meanwhile
        return got

    player.client.fetch = fetch_then_play
    capped = hap_db.sync(player.client, tmp_path / "a.db", max_full=1)
    assert capped.behind and capped.version == 100 and capped.downloaded_bytes > 0
    build_catalog(player.full.with_name("next.db"), version=100)
    player.full.with_name("next.db").replace(player.full)
    again = hap_db.sync(player.client, tmp_path / "b.db")
    assert not again.behind and again.rounds == 3, "uncapped: the second copy is fetched"


@pytest.fixture
def ranged_server(tmp_path):
    """A file server that honours Range, as the player's does."""
    blob = bytes(range(256)) * 9000  # 2.3 MB
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def do_GET(self):
            rng = self.headers.get("Range")
            seen.append(rng)
            if self.path.endswith("/plain") or rng is None:
                body, code = blob, 200
            else:
                lo, hi = (int(x) for x in rng.split("=")[1].split("-"))
                body, code = blob[lo : hi + 1], 206
            self.send_response(code)
            if code == 206:
                self.send_header("Content-Range", f"bytes {lo}-{hi}/{len(blob)}")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", blob, seen
    server.shutdown()
    server.server_close()


def test_the_catalogue_comes_down_in_ranges_side_by_side(ranged_server, tmp_path):
    base, blob, seen = ranged_server
    client = hap_db.DatabaseClient("127.0.0.1", streams=2)
    size, _secs = client.fetch(base + "/db", tmp_path / "x.db")
    assert size == len(blob) and (tmp_path / "x.db").read_bytes() == blob
    assert seen[0] == "bytes=0-0" and len(seen) == 3, "a probe, then two ranges"
    seen.clear()
    client.fetch(base + "/plain", tmp_path / "y.db")
    assert (tmp_path / "y.db").read_bytes() == blob, "no ranges: one plain GET"
    assert seen == ["bytes=0-0", None]
    assert not (tmp_path / "y.db.part").exists()
