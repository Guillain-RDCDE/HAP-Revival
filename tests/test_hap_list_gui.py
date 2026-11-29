"""HAP List's window: its helpers, then the window itself without showing it.

Every action that would reach the network is replaced; the worker thread is
kept and the queue drained, as in test_hap_gui_app.py. Skipped where there is
no tkinter or no display; runs under `xvfb-run` in CI.
"""

import gc
import json
import time
from pathlib import Path

import pytest

tk = pytest.importorskip("tkinter")

import hap_gui  # noqa: E402
import hap_list  # noqa: E402
import hap_list_gui as g  # noqa: E402

# ---------- helpers ----------


def test_settings_borrow_the_player_from_hap_sync(tmp_path):
    sync = tmp_path / "hap_sync.json"
    sync.write_bytes(json.dumps({"host": "192.168.1.28"}).encode())
    s = g.load_settings(tmp_path / "hap_list.json", sync)
    assert s["host"] == "192.168.1.28"
    assert s["mode"] == "playlist"


def test_settings_round_trip(tmp_path):
    path = tmp_path / "hap_list.json"
    g.save_settings({"host": "h", "mode": "favorites", "junk": 1}, path)
    s = g.load_settings(path, tmp_path / "none.json")
    assert (s["host"], s["mode"]) == ("h", "favorites")
    assert "junk" not in s


def test_settings_survive_a_broken_file(tmp_path):
    path = tmp_path / "hap_list.json"
    path.write_bytes(b"{not json")
    assert g.load_settings(path, tmp_path / "none.json")["host"] == ""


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


def test_hap_sync_finds_hap_list(tmp_path):
    (tmp_path / "hap_list_gui.py").write_bytes(b"")
    cmd = hap_gui.hap_list_command(tmp_path, frozen=False)
    assert cmd is not None and cmd[-1].endswith("hap_list_gui.py")
    assert hap_gui.hap_list_command(tmp_path, frozen=True) is None, "no HapList.exe there"
    (tmp_path / "HapList.exe").write_bytes(b"")
    assert hap_gui.hap_list_command(tmp_path, frozen=True) == [str(tmp_path / "HapList.exe")]


# ---------- the window ----------


@pytest.fixture(scope="module")
def _app(tmp_path_factory):
    cfg = tmp_path_factory.mktemp("cfg")
    original = (g.CONFIG_PATH, g.HAP_SYNC_CONFIG)
    g.CONFIG_PATH, g.HAP_SYNC_CONFIG = cfg / "hap_list.json", cfg / "hap_sync.json"
    try:
        instance = g.App()
    except tk.TclError:  # pragma: no cover - headless
        g.CONFIG_PATH, g.HAP_SYNC_CONFIG = original
        pytest.skip("no display")
    instance.root.withdraw()
    try:
        yield instance
    finally:
        for name in [n for n, v in vars(instance).items() if isinstance(v, tk.Variable)]:
            delattr(instance, name)
        gc.collect()
        instance.root.destroy()
        g.CONFIG_PATH, g.HAP_SYNC_CONFIG = original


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


def test_every_label_follows_the_language(app):
    app._set_language("fr")
    assert app.analyse_btn.cget("text") == "Analyser"
    assert app.tree.heading("found")["text"] == "Sur le lecteur"
    app._set_language("en")
    assert app.analyse_btn.cget("text") == "Analyse"
