"""HAP Manager's Spotify tab (formerly HAP List): its helpers, then the tab
itself inside the real window, without showing it.

Every action that would reach the network is replaced; the worker thread is
kept and the queue drained, as in test_hap_gui_app.py. Skipped where there is
no tkinter or no display; runs under `xvfb-run` in CI.
"""

import gc
import os
import time
from pathlib import Path

import pytest

tk = pytest.importorskip("tkinter")

import hap_gui  # noqa: E402
import hap_list  # noqa: E402
import hap_list_gui as g  # noqa: E402

import hap_settings  # noqa: E402

EXPORTIFY_HEADER = (
    '"Track URI","Track Name","Album Name","Artist Name(s)","Release Date","Duration (ms)"\n'
)

# ---------- helpers ----------


def test_table_rows_and_sorting():
    song = {"title": "Bone", "artists": ["Map Of Africa"]}
    track = {"trackid": 1, "name": "Bone", "artist": {"name": "Map Of Africa"}}
    results = [(song, "sure", track, 1.0), ({"title": "Zz", "artists": ["A"]}, "missing", None, 0)]
    rows = g.table_rows(results)
    assert rows[0] == (1, "sure", "Bone", "Map Of Africa", "Map Of Africa — Bone")
    assert rows[1][4] == ""
    assert [r[0] for r in g.sort_rows(rows, 2, True)] == [2, 1]
    assert [r[0] for r in g.sort_rows(rows, 0, False)] == [1, 2]


def test_harvest_age_is_none_without_a_harvest():
    assert g.harvest_age("") is None
    assert g.harvest_age("10.255.255.1") is None


def _csv(folder: Path, name: str, body: str, age: float = 0.0) -> Path:
    path = folder / name
    path.write_bytes(body.encode("utf-8"))
    if age:
        then = time.time() - age
        os.utime(path, (then, then))
    return path


def test_an_exportify_csv_is_recognised_by_its_header(tmp_path):
    good = _csv(tmp_path, "a.csv", EXPORTIFY_HEADER + '"spotify:track:1","Bone","X","Map"\n')
    assert g.looks_like_exportify(good)
    bom = _csv(tmp_path, "b.csv", "\ufeffTrack Name,Artist Name(s)\nBone,Map\n")
    assert g.looks_like_exportify(bom)
    assert not g.looks_like_exportify(_csv(tmp_path, "c.csv", "date,amount\n1,2\n"))
    assert not g.looks_like_exportify(tmp_path / "missing.csv")


def test_the_watcher_picks_only_a_new_complete_exportify_file(tmp_path):
    since = time.time()
    _csv(tmp_path, "old.csv", EXPORTIFY_HEADER, age=3600)
    _csv(tmp_path, "bank.csv", "date,amount\n")
    _csv(tmp_path, "empty.csv", "")
    (tmp_path / "Road trip.csv.crdownload").write_bytes(EXPORTIFY_HEADER.encode())
    seen: set[str] = set()
    assert g.new_exportify_csv(tmp_path, since, seen) is None
    assert str(tmp_path / "bank.csv") in seen, "a rejected file is not reopened every second"
    done = _csv(tmp_path, "Road_trip.csv", EXPORTIFY_HEADER + '"u","Bone","A","Map"\n')
    assert g.new_exportify_csv(tmp_path, since, seen) == done
    assert g.new_exportify_csv(tmp_path / "absent", since) is None


def test_a_list_dropped_on_the_icon_is_found_in_the_arguments(tmp_path):
    lst = _csv(tmp_path, "liked.csv", EXPORTIFY_HEADER)
    assert g.list_path_from_args(["-psn_0_123", str(tmp_path / "x.exe"), str(lst)]) == lst
    assert g.list_path_from_args([str(tmp_path / "nope.csv")]) is None
    assert g.list_path_from_args([]) is None


def test_downloads_dir_is_a_path():
    assert isinstance(g.downloads_dir(), Path)


# ---------- the window ----------


@pytest.fixture(scope="module")
def _window(tmp_path_factory):
    cfg = tmp_path_factory.mktemp("cfg")
    original = hap_gui.CONFIG_PATH
    hap_gui.CONFIG_PATH = cfg / "hap_sync.json"
    try:
        window = hap_gui.App(tab="spotify")
    except tk.TclError:  # pragma: no cover - headless
        hap_gui.CONFIG_PATH = original
        pytest.skip("no display")
    window.root.withdraw()
    try:
        yield window
    finally:
        for obj in (window.spotify, window):
            for name in [n for n, v in vars(obj).items() if isinstance(v, tk.Variable)]:
                delattr(obj, name)
        gc.collect()
        window.root.destroy()
        hap_gui.CONFIG_PATH = original


@pytest.fixture
def _app(_window):
    return _window.spotify


@pytest.fixture
def app(_app, monkeypatch, tmp_path):
    _app._set_language("en")
    _app.busy = False
    _app.analysis = None
    for kind in ("showwarning", "showinfo", "showerror"):
        monkeypatch.setattr(g.messagebox, kind, lambda *a, **k: None)
    monkeypatch.setattr(g.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(hap_list, "USER_CACHE_DIR", tmp_path / "cache")
    liked = tmp_path / "Road trip.txt"
    liked.write_bytes(
        "1 ¦ Teardrop ¦ Massive Attack ¦ Mezzanine ¦ 5:30\n2 ¦ Nope ¦ X ¦ Y ¦ 1:00\n".encode()
    )
    _app.host_var.set("10.0.0.9")
    _app.list_var.set(str(liked))
    _app.name_var.set("Road trip")
    _app.catalog_mode_var.set("harvest")
    tracks = [
        {
            "trackid": 164120,
            "name": "Teardrop",
            "artist": {"name": "Massive Attack"},
            "album": {"name": "Mezzanine"},
            "filename": "",
            "duration": 330,
        }
    ]
    monkeypatch.setattr(hap_list, "load_tracks", lambda *a, **k: tracks)
    return _app


def drain(app, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        app.root.update()
        if not app.busy:
            return
        time.sleep(0.01)
    raise AssertionError("the job never finished")


def test_analyse_fills_the_table_and_writes_nothing(app):
    app.on_analyse()
    drain(app)
    assert app.analysis is not None
    assert len(app.tree.get_children()) == 2
    assert "1 found" in app.summary_var.get() and "1 missing" in app.summary_var.get()
    assert "disabled" not in app.apply_btn.state()
    assert Path(app.analysis.missing).is_file()


def test_apply_playlist_calls_the_engine(app, monkeypatch):
    seen = {}

    def fake_apply(host, port, timeout, name, ids, replace=False, progress=None):
        seen.update(host=host, name=name, ids=ids)
        return len(ids)

    monkeypatch.setattr(hap_list, "apply_playlist", fake_apply)
    app.on_analyse()
    drain(app)
    app.on_apply()
    drain(app)
    assert seen == {"host": "10.0.0.9", "name": "Road trip", "ids": [164120]}


def test_apply_favorites_calls_the_engine(app, monkeypatch):
    seen = {}

    def fake_fav(host, port, timeout, results, strict=False, progress=None):
        seen["n"] = len(results)
        return 0, Path("journal.json")

    monkeypatch.setattr(hap_list, "apply_favorites", fake_fav)
    app.mode_var.set("favorites")
    app.on_analyse()
    drain(app)
    app.on_apply()
    drain(app)
    app.mode_var.set("playlist")
    assert seen == {"n": 2}


def test_an_engine_error_reaches_the_status_line(app, monkeypatch):
    def boom(*a, **k):
        raise hap_list.HapListError("No catalogue: read the player's catalogue first")

    monkeypatch.setattr(hap_list, "load_tracks", boom)
    app.on_analyse()
    drain(app)
    assert app.status_var.get().startswith("No catalogue")
    assert app.analysis is None


def test_every_label_follows_the_language(app, _window):
    _window._set_language("fr")
    assert app.analyse_btn.cget("text") == "Analyser"
    assert app.tree.heading("found")["text"] == "Sur le lecteur"
    _window._set_language("en")
    assert app.analyse_btn.cget("text") == "Analyse"


def test_the_player_is_the_player_tabs(app, _window):
    _window.host_var.set("192.168.1.28")
    assert app.host_var.get() == "192.168.1.28"
    _window.show_tab("music")
    app._show_player()
    assert _window.notebook.select() == str(_window._tab_frames["player"])


def test_exportify_opens_the_page_and_the_watcher_loads_the_file(app, monkeypatch, tmp_path):
    opened = []
    monkeypatch.setattr(g.webbrowser, "open", lambda url: opened.append(url))
    monkeypatch.setattr(g, "downloads_dir", lambda: tmp_path)
    app.on_exportify()
    assert opened == [g.EXPORTIFY_URL] and app.watching
    assert str(tmp_path) in app.watch_var.get()
    app._watch_tick()
    assert app.watching, "nothing yet: keep watching"
    _csv(tmp_path, "Road trip.csv", EXPORTIFY_HEADER + '"u","Teardrop","M","Massive Attack"\n')
    app._watch_tick()
    assert not app.watching
    assert app.list_var.get() == str(tmp_path / "Road trip.csv")
    assert app.name_var.get() == "Road trip"
    assert "Downloads" in app.watch_var.get() and "Analyse" in app.watch_var.get()


def test_the_watcher_gives_up_after_a_while(app, tmp_path):
    app.start_watch(tmp_path, now=time.time() - g.WATCH_SECONDS - 1)
    app._watch_tick()
    assert not app.watching and "Stopped watching" in app.watch_var.get()


def test_the_tab_settings_go_to_the_shared_file(app):
    app.mode_var.set("favorites")
    app.save()
    saved = hap_settings.load(hap_gui.CONFIG_PATH)
    assert saved["spotify"]["mode"] == "favorites"
    assert saved["spotify"]["list"] == app.list_var.get()
    app.mode_var.set("playlist")
