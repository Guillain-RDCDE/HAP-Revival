"""A whole album or playlist as the play queue, and editing a user playlist.

The recipe is Sony's Android app's (HDD Audio Remote 4.3.1), confirmed on a
real HAP-Z1ES on 2026-12-02 — research/notes/2026-12-02-album-queue-and-playlist-edit.md.
These tests drive `hap_client` and the web UI against the mock, which behaves
like the real player: a quick-play alone gives a one-track queue, the fill
call gives the whole list, a stale playlist version is refused.
"""

import json
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import hap_playlists
import pytest

import hap_client
import hap_library
import mock_hap
import webui
from webui import HAPHandler

MAHLER = mock_hap.DEMO_TRACKS[0]


def _extra(track_id: int, number: int) -> mock_hap.Track:
    """Another movement of the demo Mahler album, so it has several tracks."""
    return mock_hap.Track(
        track_id,
        f"Symphony No. 2 — movement {number}",
        MAHLER.artist,
        MAHLER.album,
        MAHLER.composer,
        f"0{number} - movement.flac",
        "flac",
        96000,
        24,
        4608000,
        600.0,
        "storage:internal",
        MAHLER.accent,
        track_number=number,
    )


# The demo track is movement 5; add 1 and 3 so the album has three, in a
# different id order than track order.
EXTRA = [_extra(163801, 1), _extra(163650, 3)]
MOVE5 = mock_hap.Track(
    MAHLER.id,
    MAHLER.title,
    MAHLER.artist,
    MAHLER.album,
    MAHLER.composer,
    MAHLER.file_name,
    MAHLER.codec,
    MAHLER.frequency,
    MAHLER.bandwidth,
    MAHLER.bitrate,
    MAHLER.duration,
    MAHLER.storage,
    MAHLER.accent,
    track_number=5,
)
ALBUM_ORDER = [163801, 163650, MAHLER.id]  # movements 1, 3, 5


@pytest.fixture
def device(monkeypatch):
    tracks = [MOVE5, *mock_hap.DEMO_TRACKS[1:], *EXTRA]
    monkeypatch.setattr(mock_hap, "DEMO_TRACKS", tracks)
    mock_hap.STATE = mock_hap.DeviceState()
    server = mock_hap.make_server("127.0.0.1", 0, quiet=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield server.server_address
    finally:
        server.shutdown()
        server.server_close()
        mock_hap.STATE = mock_hap.DeviceState()


@pytest.fixture
def hap(device, monkeypatch):
    host, port = device
    monkeypatch.setattr(hap_client.HAP, "write_pause_sec", 0)
    return hap_client.HAP(host, port=port, timeout=10)


def _album_id() -> int:
    return mock_hap._album_id(MAHLER.album)


def _queue(device) -> list[int]:
    host, port = device
    url = f"http://{host}:{port}/sony/contentplayer/v100/playqueue/tracks"
    with urllib.request.urlopen(url, timeout=10) as r:
        return [t["trackid"] for t in json.loads(r.read())["tracks"]]


# ---------- playing a whole list ----------


def test_the_player_lists_album_tracks_out_of_order(hap):
    rows = hap._fetch(f"audio/albums/{_album_id()}/tracks", 100)
    assert [r["trackid"] for r in rows] != ALBUM_ORDER
    assert hap.album_track_ids(_album_id()) == ALBUM_ORDER


def test_play_album_queues_the_whole_album(hap, device):
    reply = hap.play_album(_album_id())
    assert reply["count"] == 3 and reply["start_index"] == 0
    assert reply["uri"].startswith("audio:playinglist?id=")
    np = hap.now_playing()
    assert np.uri == "audio:track?id=163801"
    assert (np.list_count, np.list_index, np.playback_control_mode) == (3, 0, "track")
    assert _queue(device) == ALBUM_ORDER
    hap.next_track()
    assert hap.now_playing().uri == "audio:track?id=163650"


def test_play_album_from_a_chosen_track(hap, device):
    hap.play_album(_album_id(), start_track_id=MAHLER.id)
    np = hap.now_playing()
    assert np.title == MAHLER.title and np.list_index == 2 and np.list_count == 3
    hap.previous_track()
    assert hap.now_playing().uri == "audio:track?id=163650"
    with pytest.raises(ValueError):
        hap.play_album(_album_id(), start_track_id=999)


def test_a_quick_play_alone_is_a_one_track_queue(hap, device):
    """What made albums look impossible: listCount is not a queue."""
    hap.call(
        "avContent",
        "createPlayingListAndQuickPlay",
        "1.0",
        [{"uri": "audio:track?id=163801", "listIndex": 0, "listCount": 3}],
    )
    assert hap.now_playing().list_count == 1 and _queue(device) == [163801]
    # And the album uri is accepted and plays nothing: queue id 0.
    reply = hap.call(
        "avContent", "createPlayingListAndQuickPlay", "1.0", [{"uri": "audio:album?id=1"}]
    )
    assert reply["uri"] == "audio:playinglist?id=0"


def test_play_tracks_refuses_an_empty_list_or_a_bad_start(hap):
    with pytest.raises(ValueError):
        hap.play_tracks([])
    with pytest.raises(ValueError):
        hap.play_tracks([1, 2], start_index=2)


def test_play_playlist_keeps_the_playlist_order(hap, device):
    pid = hap_playlists.Playlists(*device, timeout=10).create("Test")
    order = [164120, MAHLER.id, 163902]  # Teardrop, Mahler, So What
    pl = mock_hap.STATE.playlists[pid]
    pl["tracks"] = list(order)
    hap.play_playlist(pid, start_track_id=MAHLER.id)
    assert _queue(device) == order
    np = hap.now_playing()
    assert np.list_index == 1 and np.uri == f"audio:track?id={MAHLER.id}"


# ---------- editing a user playlist ----------


@pytest.fixture
def playlist(hap, device):
    """A user playlist holding the album, created in one call as the app does."""
    reply = hap.call(
        "avContent",
        "createPlaylist",
        "1.0",
        [{"name": "HAP-Revival test"}],
        send_client_id=False,
        data="trackIds=163801,163650,163756&positions=0,1,2",
    )
    pid, version = hap_playlists.parse_list_uri(reply["uri"])
    assert version == 0 and hap.playlist_track_ids(pid) == ALBUM_ORDER
    return pid


def test_remove_from_playlist(hap, playlist):
    assert hap.remove_from_playlist(playlist, 1, track_id=163650) == 1
    assert hap.playlist_track_ids(playlist) == [163801, MAHLER.id]
    assert hap.playlist_version(playlist) == 1


def test_move_in_playlist(hap, playlist):
    assert hap.move_in_playlist(playlist, 0, 2, track_id=163801) == 1
    assert hap.playlist_track_ids(playlist) == [163650, MAHLER.id, 163801]
    hap.move_in_playlist(playlist, 2, 0)
    assert hap.playlist_track_ids(playlist) == ALBUM_ORDER


def test_an_edit_on_a_changed_playlist_is_refused(hap, playlist):
    with pytest.raises(ValueError, match="changed"):
        hap.remove_from_playlist(playlist, 0, track_id=MAHLER.id)
    with pytest.raises(ValueError):
        hap.remove_from_playlist(playlist, 3)
    # A stale version: the real player answers [1, "Any"] and changes nothing.
    hap.remove_from_playlist(playlist, 0)
    with pytest.raises(hap_client.HAPMethodError) as exc:
        hap.remove_from_playlist(playlist, 0, version=0)
    assert exc.value.code == 1
    assert hap.playlist_track_ids(playlist) == [163650, MAHLER.id]
    with pytest.raises(ValueError):
        hap.remove_from_playlist(-1, 0)


# ---------- the mock's updatePlaylist, against what the real player did ----------


def test_one_type_with_several_ids_adds_them_all(hap, playlist):
    """`types=4&trackIds=a,b` (the app) and `types=4&ids=a,b` both append all."""
    for key in ("trackIds", "ids"):
        version = hap.playlist_version(playlist)
        hap._edit_playlist(playlist, version, f"types=4&{key}=164120,163902&positions=0,1")
    assert hap.playlist_track_ids(playlist)[3:] == [164120, 163902, 164120, 163902]


def test_clear_and_rewrite_in_one_call(hap, playlist):
    """The app's Save after editing a playlist: clear, then re-insert in order."""
    hap._edit_playlist(playlist, 0, "types=2,0,0&trackIds=-1,163756,163801&positions=-1,0,1")
    assert hap.playlist_track_ids(playlist) == [MAHLER.id, 163801]


def test_the_play_queue_is_edited_the_same_way(hap, device):
    hap.play_album(_album_id())
    np = hap.now_playing()
    queue_id = np.playlist_uri.rsplit("=", 1)[1]
    version = np.playlist_modified_version

    def edit(data: str) -> int:
        reply = hap.call(
            "avContent",
            "updatePlaylist",
            "1.0",
            [{"uri": f"audio:list?id={queue_id}&originalVersion={version}"}],
            data=data,
        )
        return hap_playlists.parse_list_uri(reply["uri"])[1]

    version = edit("types=1&trackIds=-1&positions=2")
    assert _queue(device) == [163801, 163650]
    version = edit("types=1,0&trackIds=-1,163801&positions=0,1")
    assert _queue(device) == [163650, 163801]
    version = edit("types=4&trackIds=164120&positions=0")
    assert _queue(device) == [163650, 163801, 164120]
    # The playing track (163801) followed its move.
    assert hap.now_playing().uri == "audio:track?id=163801"
    with pytest.raises(hap_client.HAPMethodError):
        hap.call(
            "avContent",
            "updatePlaylist",
            "1.0",
            [{"uri": f"audio:list?id={queue_id}&originalVersion=0"}],
            data="types=2&trackIds=-1&positions=-1",
        )


# ---------- the web UI ----------


@pytest.fixture
def ui(hap, device, monkeypatch):
    HAPHandler.hap = hap
    HAPHandler.library = hap_library.Library(*device, timeout=10)
    HAPHandler.push = None
    monkeypatch.setattr(webui, "HARVEST", webui.HarvestState())
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), HAPHandler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    h, p = httpd.server_address[:2]
    try:
        yield f"http://{h}:{p}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        HAPHandler.library = None


def _post(base, path, payload):
    req = urllib.request.Request(
        base + path, data=json.dumps(payload).encode("utf-8"), method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_web_ui_plays_an_album_and_a_playlist(ui, hap, device, playlist):
    assert _post(ui, "/api/play-album", {"album_id": _album_id()}) == (200, {"ok": True})
    assert _queue(device) == ALBUM_ORDER
    status, _ = _post(ui, "/api/play-playlist", {"playlist_id": playlist, "track_id": 163650})
    assert status == 200 and hap.now_playing().list_index == 1
    assert _post(ui, "/api/play-album", {})[0] == 400
    assert _post(ui, "/api/play-album", {"album_id": _album_id(), "track_id": 1})[0] == 400


def test_web_ui_lists_album_tracks_in_play_order(ui):
    with urllib.request.urlopen(f"{ui}/api/library/albums/{_album_id()}/tracks", timeout=10) as r:
        items = json.loads(r.read())["items"]
    assert [t["trackid"] for t in items] == ALBUM_ORDER


def test_web_ui_edits_a_playlist(ui, hap, playlist):
    payload = {"playlist_id": playlist, "position": 0, "to": 1, "track_id": 163801}
    assert _post(ui, "/api/playlist/move", payload) == (200, {"ok": True, "version": 1})
    assert hap.playlist_track_ids(playlist) == [163650, 163801, MAHLER.id]
    payload = {"playlist_id": playlist, "position": 2, "track_id": MAHLER.id}
    assert _post(ui, "/api/playlist/remove", payload)[0] == 200
    assert hap.playlist_track_ids(playlist) == [163650, 163801]
    stale = {"playlist_id": playlist, "position": 0, "track_id": MAHLER.id}
    status, reply = _post(ui, "/api/playlist/remove", stale)
    assert status == 400 and "changed" in reply["error"]


@pytest.mark.parametrize("start", [0, 1])
def test_web_favorites_queue_keeps_display_order_across_albums(ui, hap, device, start):
    ids = [164120, MAHLER.id, 163902]
    mock_hap.STATE.repeat["track"] = "all"
    params = {"track_ids": ids, "start_index": start}
    assert _post(ui, "/api/play-tracks", params) == (200, {"ok": True})
    assert _queue(device) == ids
    assert hap.now_playing().list_index == start
    assert hap.now_playing().uri == f"audio:track?id={ids[start]}"
    hap.next_track()
    assert hap.now_playing().uri == f"audio:track?id={ids[start + 1]}"
    assert mock_hap.STATE.repeat["track"] == "all"


def test_web_queue_preserves_shuffle_and_the_selected_occurrence(ui, hap, monkeypatch):
    calls = []
    monkeypatch.setattr(hap, "play_tracks", lambda ids, start: calls.append((ids, start)))
    mock_hap.STATE.shuffle["track"] = "on"
    ids = [MAHLER.id, 163902, MAHLER.id]
    assert _post(ui, "/api/play-tracks", {"track_ids": ids, "start_index": 2})[0] == 200
    assert calls == [(ids, 2)]
    assert mock_hap.STATE.shuffle["track"] == "on"


def test_web_queue_rejects_invalid_selection_before_playback(ui, device):
    original = _queue(device)
    for ids, start in [
        ([], 0),
        ("123", 0),
        ([True], 0),
        ([1.5], 0),
        ([0], 0),
        ([MAHLER.id, None], 0),
        ([MAHLER.id], -1),
        ([MAHLER.id], True),
        ([MAHLER.id], 1),
        ([MAHLER.id] * (hap_library.MAX_LIMIT + 1), 0),
    ]:
        assert _post(ui, "/api/play-tracks", {"track_ids": ids, "start_index": start})[0] == 400
    assert _queue(device) == original
