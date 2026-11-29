"""Tests for HAP List and the playlist client, against the mock player.

The mock reproduces what a real HAP-Z1ES did on 2026-11-29: one track per
updatePlaylist call goes in; several in one call are accepted and add nothing.
"""

import threading

import hap_list
import hap_playlists
import pytest
import spotify_to_favorites as engine

import mock_hap


@pytest.fixture
def player(monkeypatch, tmp_path):
    mock_hap.STATE = mock_hap.DeviceState()
    server = mock_hap.make_server("127.0.0.1", 0, quiet=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(hap_list, "USER_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(hap_playlists.Playlists, "pause", 0)
    harvest = {
        "tracks": [
            {
                "trackid": t.id,
                "name": t.title,
                "artist": {"name": t.artist},
                "album": {"name": t.album, "album_artist": {"name": ""}},
                "filename": t.file_name,
                "duration": t.duration,
                "codec": {},
            }
            for t in mock_hap.DEMO_TRACKS
            if not t.streaming
        ]
    }
    monkeypatch.setattr(engine, "load_harvest", lambda host: harvest)
    try:
        yield server.server_address
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def liked(tmp_path):
    f = tmp_path / "Road trip.txt"
    f.write_bytes(
        "1 ¦ Teardrop ¦ Massive Attack ¦ Mezzanine ¦ 5:30\n"
        "2 ¦ Absent song ¦ Nobody ¦ X ¦ 3:00\n"
        "3 ¦ So What ¦ Miles Davis ¦ Kind of Blue ¦ 9:22\n".encode()
    )
    return f


def run(player, *argv):
    host, port = player
    return hap_list.main([host, *argv, "--port", str(port)])


# ---------- the playlist client ----------


def test_create_fill_read_delete(player):
    host, port = player
    pl = hap_playlists.Playlists(host, port=port, timeout=10)
    pid = pl.write("Test", [164120, 163902])
    assert pid == 1
    assert pl.track_ids(pid) == [164120, 163902]
    (found,) = pl.find("Test")
    assert (found.tracks, found.version) == (2, 2)
    pl.delete(pid)
    assert pl.find("Test") == []


def test_the_four_automatic_lists_are_listed_and_protected(player):
    host, port = player
    pl = hap_playlists.Playlists(host, port=port, timeout=10)
    auto = [p for p in pl.all() if p.automatic]
    assert [p.name for p in auto] == list(mock_hap.AUTO_PLAYLISTS)
    with pytest.raises(hap_playlists.PlaylistError):
        pl.delete(-1)


def test_several_tracks_in_one_call_add_nothing(player):
    """The real player's trap, kept in the mock so nobody 'optimises' it back."""
    host, port = player
    pl = hap_playlists.Playlists(host, port=port, timeout=10)
    pid = pl.create("Batch")
    pl._call(
        "updatePlaylist",
        [{"uri": hap_playlists.list_uri(pid, 0)}],
        data="types=4,4&ids=164120,163902&positions=0,1",
    )
    assert pl.track_ids(pid) == []


def test_parse_list_uri():
    assert hap_playlists.parse_list_uri("database:list?id=7&originalVersion=3") == (7, 3)
    with pytest.raises(hap_playlists.PlaylistError):
        hap_playlists.parse_list_uri("audio:track?nothing")


# ---------- HAP List ----------


def test_dry_run_writes_nothing_but_the_reports(player, liked, tmp_path):
    assert run(player, "playlist", str(liked)) == 0
    assert mock_hap.STATE.playlists == {}
    md = (tmp_path / "cache" / "hap-list-Road trip-missing.md").read_bytes().decode()
    assert "- [ ] Nobody — Absent song" in md
    assert "Teardrop" not in md


def test_apply_builds_the_playlist_in_order(player, liked):
    assert run(player, "playlist", str(liked), "--apply") == 0
    (pl,) = mock_hap.STATE.playlists.values()
    assert pl["name"] == "Road trip"
    assert pl["tracks"] == [164120, 163902]


def test_rerun_replaces_its_own_playlist(player, liked):
    assert run(player, "playlist", str(liked), "--apply") == 0
    assert run(player, "playlist", str(liked), "--apply") == 0
    assert [p["name"] for p in mock_hap.STATE.playlists.values()] == ["Road trip"]


def test_a_same_named_playlist_of_the_owner_is_left_alone(player, liked):
    host, port = player
    hap_playlists.Playlists(host, port=port, timeout=10).write("Road trip", [163756])
    assert run(player, "playlist", str(liked), "--apply") == 3
    (pl,) = mock_hap.STATE.playlists.values()
    assert pl["tracks"] == [163756]
    assert run(player, "playlist", str(liked), "--apply", "--replace") == 0
    (pl,) = mock_hap.STATE.playlists.values()
    assert pl["tracks"] == [164120, 163902]


def test_name_option(player, liked):
    assert run(player, "playlist", str(liked), "--name", "Été", "--apply") == 0
    assert [p["name"] for p in mock_hap.STATE.playlists.values()] == ["Été"]


def test_playlist_tracks_keeps_order_and_drops_repeats():
    t1, t2 = {"trackid": 1}, {"trackid": 2}
    results = [
        ({}, "sure", t2, 1),
        ({}, "missing", None, 0),
        ({}, "likely", t1, 0.9),
        ({}, "sure", t2, 1),
    ]
    assert hap_list.playlist_tracks(results) == [2, 1]
    assert hap_list.playlist_tracks(results, strict=True) == [2]


def test_fill_resumes_after_the_player_drops_out(player, monkeypatch):
    """The real player dropped the connection after four quick writes."""
    host, port = player
    pl = hap_playlists.Playlists(host, port=port, timeout=10)
    pl.pause = 0
    real_add = hap_playlists.Playlists.add
    calls = {"n": 0}

    def flaky_add(self, *a):
        calls["n"] += 1
        if calls["n"] == 3:
            raise hap_playlists.PlaylistError("Remote end closed connection without response")
        return real_add(self, *a)

    monkeypatch.setattr(hap_playlists.Playlists, "add", flaky_add)
    monkeypatch.setattr(hap_playlists.Playlists, "wait_until_back", lambda self: None)
    pid = pl.write("Flaky", [164120, 163902, 163756])
    assert pl.track_ids(pid) == [164120, 163902, 163756]


def test_a_failed_run_is_still_recorded_as_ours(player, liked, monkeypatch):
    real_fill = hap_playlists.Playlists.fill
    broken = {"on": True}

    def maybe_broken_fill(self, *a, **k):
        if broken["on"]:
            raise hap_playlists.PlaylistError("player gone")
        return real_fill(self, *a, **k)

    monkeypatch.setattr(hap_playlists.Playlists, "fill", maybe_broken_fill)
    assert run(player, "playlist", str(liked), "--apply") == 1
    broken["on"] = False
    # The half-made playlist is ours: the next run replaces it without --replace.
    assert run(player, "playlist", str(liked), "--apply") == 0
    (pl,) = mock_hap.STATE.playlists.values()
    assert pl["tracks"] == [164120, 163902]
