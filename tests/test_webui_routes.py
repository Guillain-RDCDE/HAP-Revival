"""The web UI's HTTP surface, driven end to end against the mock device.

A real `ThreadingHTTPServer` on loopback serves `HAPHandler`, whose `hap`
points at a `mock_hap` instance on another loopback port. No hardware, no push
subscription (the watcher is never started), nothing leaves the machine.
"""

import json
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import ThreadingHTTPServer

import pytest

import hap_client
import hap_library
import mock_hap
import webui
from webui import HAPHandler


@pytest.fixture
def device():
    server = mock_hap.make_server("127.0.0.1", 0, quiet=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    mock_hap.STATE = mock_hap.DeviceState()
    for tr in mock_hap.DEMO_TRACKS:
        tr.favorite_type = "normal"
    try:
        yield server.server_address
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def ui(device, monkeypatch):
    host, port = device
    HAPHandler.hap = hap_client.HAP(host, port=port, timeout=10)
    HAPHandler.library = hap_library.Library(host, port=port, timeout=10)
    HAPHandler.push = None
    HAPHandler.copy = None
    HAPHandler.desk = None
    # Each test gets its own: a mock on a recycled port must not inherit cached state.
    monkeypatch.setattr(HAPHandler, "state_cache", webui.StateCache())
    monkeypatch.setattr(HAPHandler, "last_played", None)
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
        HAPHandler.copy = None


def get(base, path, headers=None):
    req = urllib.request.Request(base + path, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def post(base, path, payload=None, raw=None):
    body = raw if raw is not None else json.dumps(payload or {}).encode("utf-8")
    req = urllib.request.Request(
        base + path, data=body, method="POST", headers={"Content-Type": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raw_body = e.read().decode("utf-8")
        try:
            return e.code, json.loads(raw_body)
        except json.JSONDecodeError:
            return e.code, raw_body


# ---------- the page and its assets ----------


def test_index_is_rendered_from_the_template_with_the_cover_accent(ui):
    status, headers, body = get(ui, "/", {"Accept-Language": "fr-FR,fr;q=0.9"})
    text = body.decode("utf-8")
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert headers["Cache-Control"].startswith("no-store")
    assert '<html lang="fr">' in text and '"__DEFAULT_LANG__"' not in text
    assert "__ACCENT_R__" not in text and "__I18N_JSON__" not in text
    # The first demo track's accent and cover are baked into the first paint.
    accent = mock_hap.DEMO_TRACKS[0].accent
    assert f"rgb({accent[0]}, {accent[1]}, {accent[2]})" in text
    assert "cover_art/" in text
    assert "/sw.js" in text and "/manifest.webmanifest" in text


def test_local_browser_inherits_desktop_language(ui, monkeypatch):
    monkeypatch.setattr(ThreadingHTTPServer, "desktop_lang", "zh", raising=False)
    headers = {"Accept-Language": "en"}
    assert '<html lang="zh">' in get(ui, "/", headers)[2].decode()
    assert '<html lang="de">' in get(ui, "/?lang=de", headers)[2].decode()
    monkeypatch.setattr(webui, "is_local_client", lambda addr: False)
    assert '<html lang="en">' in get(ui, "/", headers)[2].decode()


def test_index_language_query_wins_over_the_header(ui):
    _, _, body = get(ui, "/index.html?lang=de", {"Accept-Language": "fr"})
    assert '<html lang="de">' in body.decode("utf-8")


def test_index_still_renders_when_the_player_is_unreachable(ui):
    HAPHandler.hap = hap_client.HAP("127.0.0.1", port=1, timeout=1)
    status, _, body = get(ui, "/")
    assert status == 200
    assert f"rgb({webui.FALLBACK_ACCENT[0]}," in body.decode("utf-8")


def test_manifest_and_service_worker_are_served(ui):
    status, headers, body = get(ui, "/manifest.webmanifest")
    assert status == 200 and "manifest+json" in headers["Content-Type"]
    manifest = json.loads(body)
    assert manifest["display"] == "standalone"
    assert [i["src"] for i in manifest["icons"]] == [
        "/pwa/icon-192.png",
        "/pwa/icon-512.png",
        "/pwa/icon-maskable-512.png",
    ]
    status, headers, body = get(ui, "/sw.js")
    assert status == 200 and headers["Service-Worker-Allowed"] == "/"
    assert b'startsWith("/api/")' in body, "the worker must never cache device state"


def test_icons_are_served_and_traversal_is_refused(ui):
    status, headers, body = get(ui, "/pwa/icon-192.png")
    assert status == 200 and headers["Content-Type"] == "image/png"
    assert body.startswith(b"\x89PNG")
    assert get(ui, "/pwa/../webui.py")[0] == 404
    assert get(ui, "/pwa/nope.png")[0] == 404
    assert webui.pwa_icon_path("../hap_client.py") is None
    assert webui.pwa_icon_path("icon-512.png") is not None


def test_unknown_paths_are_404(ui):
    assert get(ui, "/nothing")[0] == 404
    assert post(ui, "/api/nothing")[0] == 404


# ---------- state ----------


def test_state_carries_every_section(ui):
    status, _, body = get(ui, "/api/state")
    assert status == 200
    state = json.loads(body)
    assert set(state) == {"now_playing", "system", "sound", "sleep_timer", "volume"}
    np = state["now_playing"]
    assert np["state"] == "PLAYING" and np["artist"] == "Gustav Mahler"
    assert np["sample_rate_hz"] == 96000 and 0 <= np["progress"] <= 1
    assert state["system"]["model"] == "HAP-Z1ES" and state["system"]["power"] == "active"
    assert state["sound"]["dsee"] == "auto"
    assert state["sleep_timer"]["candidate_sec"][0] == 600
    assert state["volume"]["maxVolume"] == -1, "a Z1ES has no volume stage"


def test_state_degrades_per_section_when_the_player_is_gone():
    state = webui.build_state(hap_client.HAP("127.0.0.1", port=1, timeout=1))
    assert state["now_playing"]["state"] == "STOPPED"
    assert all("error" in section for section in state.values())


# ---------- actions ----------


def test_transport_actions_drive_the_device(ui):
    assert post(ui, "/api/toggle-playback") == (200, {"ok": True})
    assert json.loads(get(ui, "/api/state")[2])["now_playing"]["state"] == "PAUSED_PLAYBACK"
    assert post(ui, "/api/resume") == (200, {"ok": True})
    assert json.loads(get(ui, "/api/state")[2])["now_playing"]["state"] == "PLAYING"
    assert post(ui, "/api/next")[0] == 200
    assert json.loads(get(ui, "/api/state")[2])["now_playing"]["title"] == "So What"
    assert post(ui, "/api/previous")[0] == 200
    assert post(ui, "/api/seek", {"position_sec": 120})[0] == 200
    assert json.loads(get(ui, "/api/state")[2])["now_playing"]["position_sec"] >= 120
    assert post(ui, "/api/play-track", {"track_id": mock_hap.DEMO_TRACKS[2].id})[0] == 200
    assert json.loads(get(ui, "/api/state")[2])["now_playing"]["title"] == "Teardrop"
    assert post(ui, "/api/set-sound", {"target": "dsee", "value": "off"})[0] == 200
    assert json.loads(get(ui, "/api/state")[2])["sound"]["dsee"] == "off"
    assert post(ui, "/api/set-sleep-timer", {"status": "on", "sleep_sec": 1800})[0] == 200
    assert json.loads(get(ui, "/api/state")[2])["sleep_timer"]["sleep_sec"] == 1800
    assert post(ui, "/api/set-volume", {"volume": 10})[0] == 200
    assert post(ui, "/api/mute-toggle")[0] == 200
    assert post(ui, "/api/standby")[0] == 200
    assert json.loads(get(ui, "/api/state")[2])["system"]["power"] == "standby"
    assert post(ui, "/api/wake")[0] == 200
    assert json.loads(get(ui, "/api/state")[2])["system"]["power"] == "active"


def test_bad_bodies_are_400(ui):
    status, payload = post(ui, "/api/seek", raw=b"{not json")
    assert status == 400 and "invalid JSON" in payload["error"]
    status, payload = post(ui, "/api/seek", raw=b"[1, 2]")
    assert status == 400 and "object" in payload["error"]
    status, payload = post(ui, "/api/play-track", {})
    assert status == 400 and "bad params" in payload["error"]
    status, payload = post(ui, "/api/seek", {"position_sec": "far"})
    assert status == 400


def test_power_confirmation_reads_the_player_without_a_full_refresh(ui):
    timeout = HAPHandler.hap.timeout
    for action, expected in [("standby", "standby"), ("wake", "active")]:
        assert post(ui, "/api/" + action)[0] == 200
        assert json.loads(get(ui, "/api/power")[2]) == {"power": expected}
    assert HAPHandler.hap.timeout == timeout


def test_unreachable_power_is_not_standby(ui, monkeypatch):
    def offline(self):
        raise hap_client.HAPError("Timeout")

    monkeypatch.setattr(hap_client.HAP, "power_status", offline)
    assert get(ui, "/api/power")[0] == 503


def test_a_device_error_is_500(ui):
    HAPHandler.hap = hap_client.HAP("127.0.0.1", port=1, timeout=1)
    status, payload = post(ui, "/api/pause")
    assert status == 500 and "error" in payload


def test_favorite_follows_the_current_hdd_track(ui):
    status, payload = post(ui, "/api/set-favorite", {"value": "favorite"})
    assert (status, payload) == (200, {"ok": True})
    assert mock_hap.DEMO_TRACKS[0].favorite_type == "favorite"
    assert json.loads(get(ui, "/api/state")[2])["now_playing"]["favorite_type"] == "favorite"
    mock_hap.STATE.skip(3)  # the Spotify stream: not in the HDD library
    status, payload = post(ui, "/api/set-favorite", {"value": "normal"})
    assert status == 400 and "HDD" in payload["error"]


def test_favorite_rejects_a_click_from_the_previous_track(ui):
    first, second = mock_hap.DEMO_TRACKS[:2]
    mock_hap.STATE.skip(1)
    assert post(ui, "/api/set-favorite", {"trackid": first.id, "value": "favorite"})[0] == 400
    assert first.favorite_type == second.favorite_type == "normal"
    assert post(ui, "/api/set-favorite", {"trackid": second.id, "value": "favorite"})[0] == 200
    assert second.favorite_type == "favorite"


def test_panel_screen_and_keys_go_through_the_proxy(ui):
    status, headers, body = get(ui, "/api/panel/screen")
    assert status == 200 and headers["Content-Type"] == "image/png"
    assert body.startswith(b"\x89PNG") and headers["Cache-Control"] == "no-store"
    assert post(ui, "/api/panel/key", {"key": "enter"}) == (200, {"pressed": "enter"})
    status, payload = post(ui, "/api/panel/key", {"key": "rm -rf"})
    assert status == 400 and payload["error"] == "unknown key"


def test_modes_without_a_queue_and_stale_changes(ui):
    mock_hap.STATE.queue = []
    assert json.loads(get(ui, "/api/playback-modes")[2]) == {"shuffle": "off", "repeat": "off"}
    path = "/api/playback-mode"
    change = {"field": "shuffle", "previous": "off", "mode": "album"}
    assert post(ui, path, change)[0] == 200
    assert post(ui, path, {**change, "mode": "folder"})[0] == 400
    assert post(ui, path, {"field": "repeat", "previous": "off", "mode": "one"})[0] == 200
    assert post(ui, path, {"field": "repeat", "previous": "one", "mode": "folder"})[0] == 400
    assert json.loads(get(ui, "/api/playback-modes")[2]) == {"shuffle": "album", "repeat": "one"}
    assert not mock_hap.STATE.queue


def test_mode_write_needs_device_confirmation(ui, monkeypatch):
    monkeypatch.setattr(HAPHandler.hap, "set_shuffle", lambda mode: None)
    change = {"field": "shuffle", "previous": "off", "mode": "track"}
    assert post(ui, "/api/playback-mode", change)[0] == 500


def test_panel_screen_reports_an_unreachable_player(ui):
    HAPHandler.hap = hap_client.HAP("127.0.0.1", port=1, timeout=1)
    status, _, body = get(ui, "/api/panel/screen")
    assert status == 502 and "error" in json.loads(body)


def test_panel_key_reports_an_unreachable_player(ui):
    HAPHandler.hap = hap_client.HAP("127.0.0.1", port=1, timeout=1)
    status, payload = post(ui, "/api/panel/key", {"key": "enter"})
    assert status == 500 and "front panel unreachable" in payload["error"]


# ---------- library ----------


def test_library_listings_and_drill_down(ui):
    status, _, body = get(ui, "/api/library/artists?limit=1")
    assert status == 200
    page = json.loads(body)
    assert page["has_more"] is True and page["total"] == 3 and len(page["items"]) == 1
    artist = page["items"][0]
    _, _, body = get(ui, f"/api/library/artists/{artist['artistid']}/albums")
    albums = json.loads(body)["items"]
    assert albums and albums[0]["name"]
    _, _, body = get(ui, f"/api/library/albums/{albums[0]['albumid']}/tracks")
    assert json.loads(body)["items"][0]["trackid"]
    # A real player always lists its four automatic playlists (ids -1..-4).
    items = json.loads(get(ui, "/api/library/playlists")[2])["items"]
    assert [p["name"] for p in items] == list(mock_hap.AUTO_PLAYLISTS)
    assert json.loads(get(ui, "/api/library/favorites")[2])["items"] == []
    assert json.loads(get(ui, "/api/library/genres")[2])["items"][0]["name"] == "Demo"
    assert json.loads(get(ui, "/api/library/tracks?offset=abc&limit=zzz")[2])["offset"] == 0
    assert get(ui, "/api/library/nonsense")[0] == 404
    assert get(ui, "/api/library/albums/x/tracks")[0] == 400


def test_library_is_503_without_a_library_object(ui):
    HAPHandler.library = None
    assert get(ui, "/api/library/artists")[0] == 503
    assert post(ui, "/api/library/harvest")[0] == 500


def test_library_device_errors_are_502(ui):
    HAPHandler.library = hap_library.Library("127.0.0.1", port=1, timeout=1)
    status, _, body = get(ui, "/api/library/artists")
    assert status == 502 and "error" in json.loads(body)


def test_search_offers_the_harvest_then_uses_it(ui):
    _, _, body = get(ui, "/api/library/search?q=miles")
    first = json.loads(body)
    assert first["ready"] is False and first["harvesting"] is False

    status, payload = post(ui, "/api/library/harvest")
    assert status == 200 and payload["started"] is True
    for _ in range(100):
        if not webui.HARVEST.running:
            break
        import time

        time.sleep(0.05)
    assert webui.HARVEST.data is not None, webui.HARVEST.error
    assert post(ui, "/api/library/harvest")[1]["started"] in (True, False)

    _, _, body = get(ui, "/api/library/search?q=miles")
    hit = json.loads(body)
    assert hit["ready"] is True
    assert [a["name"] for a in hit["results"]["artists"]] == ["Miles Davis"]
    assert json.loads(get(ui, "/api/library/search?q=")[2])["results"]["artists"] == []


def test_fix_reports_what_is_missing_then_lists_findings(ui, tmp_path, monkeypatch):
    _, _, body = get(ui, "/api/fix?kind=cover")
    assert json.loads(body) == {"ready": False, "needs": ["library", "shares"], "items": []}

    harvest = {
        "host": HAPHandler.library.host,
        "artists": [],
        "albums": [
            {"albumid": 1, "name": "Album", "number_of_tracks": 1, "album_artist": {"name": "X"}}
        ],
        "tracks": [
            {
                "trackid": 1,
                "name": "t",
                "filename": "01 - a.flac",
                "duration": 10,
                "album": {"albumid": 1, "name": "Album"},
                "artist": {"name": "X"},
                "codec": {"codec_type": "flac", "sample_rate": 44100, "bit_width": 16},
            }
        ],
    }
    index = {"host": harvest["host"], "shares": {"HAP_Internal": [["/X/Album", "01 - a.flac", 1]]}}
    webui.HARVEST.data = harvest
    monkeypatch.setattr(webui.hap_fixit, "load_index", lambda host: index)
    monkeypatch.setattr(webui.hap_fixit, "load_sync_maps", lambda path=None: {})
    monkeypatch.setattr(webui.hap_fixit, "load_local_index", lambda host: None)

    _, _, body = get(ui, "/api/fix?kind=cover")
    data = json.loads(body)
    assert data["ready"] is True and data["total"] == 1 and data["located"] == 1
    assert data["items"][0]["title"] == "Album"
    assert data["items"][0]["paths"][0].startswith("\\\\")

    opened = []
    monkeypatch.setattr(webui.hap_fixit, "open_folder", lambda p: opened.append(p))
    status, payload = post(ui, "/api/fix/open", {"path": data["items"][0]["paths"][0]})
    assert status == 200 and opened == [data["items"][0]["paths"][0]]
    status, payload = post(ui, "/api/fix/open", {"path": "C:\\Windows"})
    assert status == 400 and payload["error"] == "unknown path"
    monkeypatch.setattr(webui.hap_fixit, "open_in_editor", lambda p: "Mp3tag.exe")
    status, payload = post(ui, "/api/fix/open", {"path": data["items"][0]["paths"][0], "editor": 1})
    assert (status, payload) == (200, {"editor": "Mp3tag.exe"})


def test_fix_open_is_refused_from_another_machine(ui, monkeypatch):
    monkeypatch.setattr(webui, "is_local_client", lambda address: False)
    status, _payload = post(ui, "/api/fix/open", {"path": "x"})
    assert status == 403
    monkeypatch.undo()
    assert webui.is_local_client("127.0.0.1") and webui.is_local_client("::1")
    assert not webui.is_local_client("10.0.0.9")


# ---------- CLI ----------


def test_main_wires_the_handler_and_serves(monkeypatch, capsys, device):
    host, port = device

    class Server:
        def __init__(self, address, handler):
            self.address, self.closed = address, False

        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            self.closed = True

    servers = []

    def fake_server(address, handler):
        servers.append(Server(address, handler))
        return servers[-1]

    monkeypatch.setattr(webui, "RemoteServer", fake_server)
    monkeypatch.setattr(webui.hap_library, "load_harvest", lambda h: {"counts": {"tracks": 3}})
    syncs = []
    monkeypatch.setattr(webui.hap_weblib.LibraryCopy, "start_sync", lambda self: syncs.append(1))
    started = []
    monkeypatch.setattr(webui.PushWatcher, "start", lambda self: started.append(self.ip))
    # The mock lives on an ephemeral port; point both client classes at it.
    real, real_lib = hap_client.HAP, hap_library.Library
    monkeypatch.setattr(webui, "HAP", lambda ip: real(ip, port=port, timeout=10))
    monkeypatch.setattr(
        webui.hap_library, "Library", lambda ip: real_lib(ip, port=port, timeout=10)
    )

    assert webui.main([host, "--port", "0", "--notify-port", "0"]) == 0
    out = capsys.readouterr().out
    assert "Connected: HAP-Z1ES firmware 0019404R" in out and "Stopping" in out
    assert "Library search index loaded from cache" in out
    assert started == [host] and servers[0].closed and servers[0].address == ("127.0.0.1", 0)
    assert syncs == [1], "the catalogue copy is brought up to date at start-up"
    assert HAPHandler.copy is not None and HAPHandler.copy.host == host

    assert webui.main([host, "--port", "0", "--no-push"]) == 0
    assert "Push notifications disabled" in capsys.readouterr().out
    assert len(started) == 1

    # An applied update stops the server and `main` starts again on the new code.
    import hap_update

    restarted = []
    monkeypatch.setattr(hap_update, "restart_self", lambda: restarted.append(1))

    def stop_for_update(self):
        HAPHandler.restart_pending = True

    monkeypatch.setattr(Server, "serve_forever", stop_for_update)
    assert webui.main([host, "--port", "0", "--no-push"]) == 0
    assert restarted == [1] and not HAPHandler.restart_pending
    assert "starting again" in capsys.readouterr().out

    monkeypatch.setattr(webui, "HAP", lambda ip: real(ip, port=1, timeout=1))
    assert webui.main(["127.0.0.1", "--port", "0", "--no-push"]) == 0
    assert "could not connect" in capsys.readouterr().err


def test_main_demo_starts_the_mock(monkeypatch, capsys):
    class Server:
        def serve_forever(self):
            raise KeyboardInterrupt

        def server_close(self):
            pass

    monkeypatch.setattr(webui, "RemoteServer", lambda address, handler: Server())
    import mock_hap

    spawned = []
    monkeypatch.setattr(
        mock_hap, "serve_in_thread", lambda bind, port: spawned.append((bind, port))
    )
    monkeypatch.setattr(webui, "HAP", lambda ip: hap_client.HAP(ip, port=1, timeout=1))
    demo = []
    monkeypatch.setattr(webui, "load_demo_library", lambda: demo.append(1))
    HAPHandler.copy = None
    assert webui.main(["--demo", "--no-push"]) == 0
    assert demo == [1] and HAPHandler.copy is None, "the mock has no database: REST"
    assert spawned == [("127.0.0.1", 60200)]
    assert "Demo mode" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        webui.main(["--no-push"])  # neither an ip nor --demo


def test_parser_defaults():
    args = webui.build_parser().parse_args(["--demo"])
    assert args.port == webui.DEFAULT_HTTP_PORT and args.ip is None and args.demo
    with pytest.raises(SystemExit):
        webui.build_parser().parse_args(["--port", "x"])


# ---------- updates ----------


def _release(version="9.9.9"):
    import hap_update

    return hap_update.Release(
        version, f"hap-sync-v{version}", f"https://github.com/x/y/releases/tag/hap-sync-v{version}"
    )


def test_update_route_reports_the_check_and_who_may_apply(ui, monkeypatch):
    import hap_update

    status, _headers, body = get(ui, "/api/update")
    data = json.loads(body)
    assert status == 200 and data["disabled"] and not data["available"]
    assert data["current"] == hap_update.VERSION and data["kind"] in ("git", "source")
    assert not data["can_apply"] and data["releases_url"].startswith("https://github.com/")

    forced = []

    def fake_check(force=False):
        forced.append(force)
        return hap_update.Status(current="0.1.0", latest=_release("9.9.9"))

    monkeypatch.setattr(hap_update, "check", fake_check)
    monkeypatch.setattr(hap_update, "install_kind", lambda root=None: "git")
    data = json.loads(get(ui, "/api/update?force=1")[2])
    assert data["available"] and data["can_apply"] and data["latest"]["version"] == "9.9.9"
    assert forced == [True]
    monkeypatch.setattr(hap_update, "install_kind", lambda root=None: "frozen")
    assert not json.loads(get(ui, "/api/update")[2])["can_apply"]
    monkeypatch.setattr(hap_update, "install_kind", lambda root=None: "git")
    monkeypatch.setattr(webui, "is_local_client", lambda address: False)
    assert not json.loads(get(ui, "/api/update")[2])["can_apply"]


def test_update_apply_pulls_then_restarts_the_server(ui, monkeypatch):
    import hap_update

    monkeypatch.setattr(
        hap_update,
        "check",
        lambda force=False: hap_update.Status(current="0.1.0", latest=_release()),
    )
    launched = []
    monkeypatch.setattr(
        hap_update,
        "apply",
        lambda status, progress=None, launch=True: (
            launched.append(launch) or hap_update.Result("git", "Fast-forward", restart=True)
        ),
    )
    scheduled = []
    monkeypatch.setattr(webui, "schedule_restart", lambda server: scheduled.append(server))
    status, payload = post(ui, "/api/update/apply", {})
    assert status == 200 and payload["applied"] and payload["restart"]
    assert payload["message"] == "Fast-forward" and launched == [False] and len(scheduled) == 1

    monkeypatch.setattr(
        hap_update,
        "apply",
        lambda status, progress=None, launch=True: hap_update.Result(
            "git", "0.1.0 is the latest release"
        ),
    )
    status, payload = post(ui, "/api/update/apply", {})
    assert status == 200 and not payload["restart"] and len(scheduled) == 1

    def refuse(status, progress=None, launch=True):
        raise hap_update.UpdateError("the clone has local changes")

    monkeypatch.setattr(hap_update, "apply", refuse)
    status, payload = post(ui, "/api/update/apply", {})
    assert status == 500 and "local changes" in payload["error"]

    monkeypatch.setattr(webui, "is_local_client", lambda address: False)
    assert post(ui, "/api/update/apply", {})[0] == 403


def test_schedule_restart_stops_the_server_and_flags_main(monkeypatch):
    import types

    timers = []
    monkeypatch.setattr(
        webui.threading,
        "Timer",
        lambda delay, fn: timers.append((delay, fn)) or types.SimpleNamespace(start=lambda: None),
    )
    server = types.SimpleNamespace(shutdown=lambda: None)
    try:
        webui.schedule_restart(server, delay=0.1)
        assert HAPHandler.restart_pending and timers == [(0.1, server.shutdown)]
    finally:
        HAPHandler.restart_pending = False


def test_page_carries_the_version_and_the_banner(ui):
    import hap_update

    body = get(ui, "/")[2].decode("utf-8")
    assert f'const APP_VERSION = "{hap_update.VERSION}";' in body
    assert 'id="update-banner"' in body and "web.update.btn" in body
    assert "__VERSION__" not in body


def test_start_server_serves_on_the_next_free_port(device, monkeypatch):
    """HAP Manager's Player tab starts the remote this way, on a thread."""
    monkeypatch.setattr(webui, "HARVEST", webui.HarvestState())
    taken = ThreadingHTTPServer(("127.0.0.1", 0), HAPHandler)
    busy_port = taken.server_address[1]
    try:
        server, thread = webui.start_server(
            "127.0.0.1", bind="127.0.0.1", port=busy_port, tries=50, push=False
        )
        try:
            port = server.server_address[1]
            assert port != busy_port and thread.is_alive()
            status, _h, body = get(f"http://127.0.0.1:{port}", "/manifest.webmanifest")
            assert status == 200 and body
        finally:
            server.shutdown()
            server.server_close()
        with pytest.raises(OSError, match="no free port"):
            webui.start_server("127.0.0.1", bind="127.0.0.1", port=busy_port, tries=1, push=False)
    finally:
        taken.server_close()
        HAPHandler.library = None


# ---------- the catalogue copy: library, home and search from the player's database ----------


@pytest.fixture
def copy_ui(ui, tmp_path):
    """The web UI with a ready catalogue copy (test_hap_db's synthetic catalogue)."""
    import hap_weblib
    from test_hap_db import build_catalog

    path = build_catalog(tmp_path / "copy.db")
    HAPHandler.copy = hap_weblib.LibraryCopy(HAPHandler.hap.ip, path, port=HAPHandler.hap.port)
    HAPHandler.covers = hap_weblib.CoverCache()
    return ui


def test_status_says_where_the_library_comes_from(ui, copy_ui):
    data = json.loads(get(copy_ui, "/api/library/status")[2])
    assert data["source"] == "database" and data["counts"]["albums"] == 2
    HAPHandler.copy = None
    assert json.loads(get(ui, "/api/library/status")[2]) == {"source": "rest"}


def test_library_routes_answer_from_the_copy(copy_ui):
    def items(path):
        status, _, body = get(copy_ui, path)
        assert status == 200, path
        return json.loads(body)

    assert [a["albumid"] for a in items("/api/library/albums")["items"]] == [11, 10]
    assert items("/api/library/albums/10")["name"] == "Kind of Blue"
    assert [t["trackid"] for t in items("/api/library/albums/10/tracks")["items"]] == [
        100,
        101,
        102,
    ]
    assert items("/api/library/artists/1")["name"] == "Miles Davis"
    assert [t["trackid"] for t in items("/api/library/artists/1/tracks")["items"]] == [100, 102]
    assert [a["albumid"] for a in items("/api/library/artists/2/albums")["items"]] == [10]
    assert items("/api/library/tracks/100")["album"]["albumid"] == 10
    assert [p["name"] for p in items("/api/library/playlists")["items"]] == ["Evening"]
    assert [t["trackid"] for t in items("/api/library/playlists/1/tracks")["items"]] == [200, 100]
    assert [t["trackid"] for t in items("/api/library/playlists/-4/tracks")["items"]] == [100, 200]
    assert [t["trackid"] for t in items("/api/library/favorites")["items"]] == [100]
    assert items("/api/library/genres")["total"] == 2
    assert len(items("/api/library/tracks")["items"]) == 5
    assert get(copy_ui, "/api/library/albums/999")[0] == 404
    assert get(copy_ui, "/api/library/albums/x")[0] == 400
    assert get(copy_ui, "/api/library/nothing")[0] == 404


def test_home_shelves_from_the_copy(copy_ui):
    def ids(section):
        return [
            t["trackid"]
            for t in json.loads(get(copy_ui, "/api/library/home/" + section)[2])["items"]
        ]

    assert ids("recent") == [100, 200]
    assert ids("added")[:2] == [201, 200]
    assert ids("most") == [100, 200]
    assert ids("favorites") == [100]
    assert ids("hires") == [102]
    assert get(copy_ui, "/api/library/home/other")[0] == 404


def test_home_shelves_without_a_copy_are_the_players_lists(ui):
    status, _, body = get(ui, "/api/library/home/recent")
    assert status == 200 and "items" in json.loads(body)
    assert json.loads(get(ui, "/api/library/home/hires")[2])["items"] == []
    assert get(ui, "/api/library/home/other")[0] == 404


def test_search_is_instant_on_the_copy(copy_ui):
    data = json.loads(get(copy_ui, "/api/library/search?q=miles")[2])
    assert data["ready"] and data["source"] == "database"
    assert [a["name"] for a in data["results"]["artists"]] == ["Miles Davis"]
    empty = json.loads(get(copy_ui, "/api/library/search?q=")[2])
    assert empty["results"] == {"artists": [], "albums": [], "tracks": []}


def test_cover_falls_back_to_the_thumbnail_and_refuses_other_hosts(copy_ui):
    status, headers, body = get(copy_ui, "/api/cover?a=10")
    assert (
        status == 200 and headers["Content-Type"] == "image/jpeg" and body.startswith(b"\xff\xd8")
    )
    assert "max-age" in headers["Cache-Control"]
    assert get(copy_ui, "/api/cover?a=11")[0] == 404, "no thumbnail, no cover"
    foreign = urllib.parse.quote("http://example.com/x/cover_art/1", safe="")
    assert get(copy_ui, "/api/cover?u=" + foreign)[0] == 404


def test_cover_is_fetched_from_the_player_once(copy_ui, monkeypatch):
    cover = mock_hap.DEMO_TRACKS[0].cover_id
    url = (
        f"http://{HAPHandler.hap.ip}:{HAPHandler.hap.port}/sony/avContent/storage/cover_art/{cover}"
    )
    status, headers, body = get(copy_ui, "/api/cover?u=" + urllib.parse.quote(url, safe=""))
    assert status == 200 and headers["Content-Type"].startswith("image/") and body
    monkeypatch.setattr(webui.hap_weblib, "http_open", lambda *a, **k: pytest.fail("refetched"))
    assert get(copy_ui, "/api/cover?u=" + urllib.parse.quote(url, safe=""))[2] == body


def test_sync_route_starts_the_copy_and_needs_one(ui, copy_ui, monkeypatch):
    monkeypatch.setattr(HAPHandler.copy, "start_sync", lambda: True)
    status, payload = post(copy_ui, "/api/library/sync")
    assert status == 200 and payload["started"] and payload["source"] == "database"
    HAPHandler.copy = None
    assert post(ui, "/api/library/sync")[0] == 400


def test_a_broken_copy_answers_an_error_not_a_crash(copy_ui, monkeypatch):
    import sqlite3

    def broken(*_a, **_k):
        raise sqlite3.OperationalError("no such column: PROPAA0E")

    monkeypatch.setattr(webui.hap_db.Catalog, "recently_played", broken)
    status, _, body = get(copy_ui, "/api/library/home/recent")
    assert status == 502 and "PROPAA0E" in json.loads(body)["error"]


def test_a_new_track_playing_is_counted_once_in_the_copy(copy_ui, monkeypatch):
    plays = []
    monkeypatch.setattr(HAPHandler.copy, "record_play", plays.append)
    monkeypatch.setattr(HAPHandler, "last_played", None)
    handler = HAPHandler.__new__(HAPHandler)

    def seen(uri, state="PLAYING"):
        handler._note_play({"uri": uri, "state": state})

    seen("audio:track?id=1")  # playing when the server started: already counted
    seen("audio:track?id=1")
    seen("audio:track?id=2")
    seen("audio:track?id=2", "PAUSED_PLAYBACK")
    seen("audio:track?id=2")
    seen("radio:x")
    seen("audio:track?id=3")
    assert plays == [2, 3]
    monkeypatch.setattr(HAPHandler, "last_played", None)
    seen("", "STOPPED")
    seen("audio:track?id=4")
    assert plays == [2, 3, 4], "nothing was playing at start: the first track counts"


def test_a_favourite_goes_into_the_copy_without_a_download(copy_ui, monkeypatch):
    marks, syncs = [], []
    monkeypatch.setattr(HAPHandler.copy, "mark_favorite", lambda t, v: marks.append((t, v)))
    monkeypatch.setattr(HAPHandler.copy, "start_sync", lambda: syncs.append(1))
    monkeypatch.setattr(HAPHandler.copy, "request_sync", lambda: syncs.append(1))
    track = next(t for t in mock_hap.DEMO_TRACKS if not t.streaming)
    post(copy_ui, "/api/play-track", {"track_id": track.id})
    status, _ = post(copy_ui, "/api/set-favorite", {"value": "favorite"})
    assert status == 200 and marks == [(track.id, "favorite")] and syncs == []


def test_a_playlist_edit_asks_for_one_sync_later(copy_ui, monkeypatch):
    asked = []
    monkeypatch.setattr(HAPHandler.copy, "request_sync", lambda: asked.append(1))
    monkeypatch.setattr(HAPHandler.hap, "remove_from_playlist", lambda *a, **k: 3)
    status, payload = post(copy_ui, "/api/playlist/remove", {"playlist_id": 1, "position": 0})
    assert status == 200 and payload["version"] == 3 and asked == [1]


def test_text_answers_are_gzipped_for_browsers_that_ask(ui):
    import gzip

    status, headers, body = get(ui, "/", {"Accept-Encoding": "gzip, deflate"})
    assert status == 200 and headers["Content-Encoding"] == "gzip"
    page = gzip.decompress(body).decode("utf-8")
    assert "<html" in page and len(body) < len(page.encode()) / 2
    plain = get(ui, "/")[1]
    assert "Content-Encoding" not in plain
    assert "Content-Encoding" not in get(ui, "/pwa/icon-192.png", {"Accept-Encoding": "gzip"})[1]
    assert not webui.should_compress("application/json", b"x" * 10, "gzip"), "too small"
    assert not webui.should_compress("application/json", b"x" * 5000, "br"), "not asked"


def test_a_connection_serves_several_requests(ui):
    import http.client

    host, port = ui.removeprefix("http://").split(":")
    conn = http.client.HTTPConnection(host, int(port), timeout=10)
    try:
        for path in ("/api/state", "/api/library/status", "/nothing", "/api/state"):
            conn.request("GET", path)
            resp = conn.getresponse()
            resp.read()
            assert resp.status in (200, 404) and resp.version == 11
        conn.request("POST", "/api/pause", body=b"{}", headers={"Content-Type": "application/json"})
        assert conn.getresponse().status == 200
    finally:
        conn.close()


# ---------- the cover editor's routes ----------


class FakeDesk:
    revision = 7

    def __init__(self):
        self.calls = []

    def snapshot(self):
        return {"available": True, "items": [{"id": 0}], "revision": self.revision}

    def candidates(self, index, text):
        if index == 9:
            raise webui.hap_coverdesk.DeskError("offline")
        return [{"group": "g", "q": text, "id": index}]

    def image(self, index):
        if index:
            raise webui.hap_coverdesk.DeskError("no_cover")
        return b"\xff\xd8\xffjpeg"

    def start_check(self, refresh):
        self.calls.append(("check", refresh))

    def stop(self):
        self.calls.append(("stop",))

    def choose(self, index, group, found):
        self.calls.append(("choose", index, group, found))

    def set_custom(self, index, jpeg):
        if jpeg == b"bad":
            raise webui.hap_coverdesk.DeskError("not_jpeg")
        self.calls.append(("custom", index, jpeg))

    def start_apply(self, ids, where, lang="en"):
        self.calls.append(("apply", ids, where, lang))
        return len(ids)

    def set_where(self, where):
        if where not in ("player", "files", "both"):
            raise webui.hap_coverdesk.DeskError("where")
        self.calls.append(("where", where))


def test_cover_editor_routes(ui, monkeypatch):
    import base64

    assert json.loads(get(ui, "/api/covers")[2]) == {
        "available": False,
        "reason": "no_desk",
        "items": [],
    }
    desk = FakeDesk()
    monkeypatch.setattr(HAPHandler, "desk", desk)
    snap = json.loads(get(ui, "/api/covers")[2])
    assert snap["available"] and snap["can_edit"], "the test client is this machine"
    found = json.loads(get(ui, "/api/covers/candidates?id=0&q=dummy")[2])
    assert found["items"][0]["q"] == "dummy"
    assert get(ui, "/api/covers/candidates?id=9")[0] == 502
    assert get(ui, "/api/covers/candidates?id=x")[0] == 400
    status, headers, body = get(ui, "/api/covers/image?id=0")
    assert (
        status == 200 and headers["Content-Type"] == "image/jpeg" and body.startswith(b"\xff\xd8")
    )
    assert get(ui, "/api/covers/image?id=1")[0] == 404
    assert post(ui, "/api/covers/check", {"refresh": True}) == (200, {"ok": True, "revision": 7})
    post(ui, "/api/covers/stop")
    post(ui, "/api/covers/choose", {"id": 2, "group": "rg", "found": "A — B"})
    jpeg = base64.b64encode(b"\xff\xd8\xff").decode()
    post(ui, "/api/covers/custom", {"id": 3, "jpeg": jpeg})
    assert post(ui, "/api/covers/custom", {"id": 3, "jpeg": "%%%"})[0] == 400
    bad = base64.b64encode(b"bad").decode()
    assert post(ui, "/api/covers/custom", {"id": 3, "jpeg": bad}) == (400, {"error": "not_jpeg"})
    assert post(ui, "/api/covers/where", {"where": "nowhere"}) == (400, {"error": "where"})
    assert post(ui, "/api/covers/where", {"where": "files"})[0] == 200
    status, payload = post(ui, "/api/covers/apply", {"ids": [1, 2], "where": "files", "lang": "fr"})
    assert status == 200 and payload["started"] == 2
    assert desk.calls == [
        ("check", True),
        ("stop",),
        ("choose", 2, "rg", "A — B"),
        ("custom", 3, b"\xff\xd8\xff"),
        ("where", "files"),
        ("apply", [1, 2], "files", "fr"),
    ]


def test_covers_change_only_from_this_machine(ui, monkeypatch):
    monkeypatch.setattr(HAPHandler, "desk", FakeDesk())
    monkeypatch.setattr(webui, "is_local_client", lambda address: False)
    assert post(ui, "/api/covers/apply", {"ids": [1]})[0] == 403
    assert post(ui, "/api/covers/check")[0] == 403
    assert json.loads(get(ui, "/api/covers")[2])["can_edit"] is False
    assert get(ui, "/api/covers")[0] == 200, "looking is fine from a phone"
