"""`hap_sync covers`: the audit over a HAP map, then the three places a cover can go —
the HAP's copies, your files (backed up first), or both — against a fake SMB share.
No network: MusicBrainz is the fake from test_hap_covers."""

import io
import os
import unicodedata
from pathlib import Path

import pytest
from test_hap_covers import JPEG, FakeNet, _flac

import hap_covers as hc
import hap_sync as core

SHARE = "HAP_Internal"


class FakeConn:
    """A share in a dict: what HAP Sync's SMB calls do, and nothing more."""

    def __init__(self, files=None):
        self.files: dict[str, bytes] = dict(files or {})
        self.stored: list[str] = []
        self.fail_rename = False

    def storeFile(self, share, path, fp):
        self.files[path] = fp.read()
        self.stored.append(path)

    def retrieveFile(self, share, path, fp):
        fp.write(self.files[path])

    def retrieveFileFromOffset(self, share, path, fp, offset, max_length):
        fp.write(self.files[path][offset : offset + max_length])

    def rename(self, share, old, new):
        if self.fail_rename and old.endswith(core.PART_SUFFIX):
            raise OSError("rename refused")
        if new in self.files:
            raise OSError("exists")
        self.files[new] = self.files.pop(old)

    def deleteFiles(self, share, path):
        self.files.pop(path, None)

    def createDirectory(self, share, path):
        pass


class FakeSmb:
    def __init__(self, conn):
        self.conn = conn

    def reconnect(self):
        pass

    def close(self):
        pass


@pytest.fixture
def world(tmp_path, monkeypatch):
    """A source folder, a HAP holding the same album, a config, a fake MusicBrainz."""
    music = tmp_path / "music"
    album = music / "Portishead" / "Dummy (1994)"
    album.mkdir(parents=True)
    tracks = {"01.flac": _flac("Portishead", "Dummy"), "02.flac": _flac("Portishead", "Dummy")}
    for name, data in tracks.items():
        (album / name).write_bytes(data)
    conn = FakeConn({f"/Portishead/Dummy (1994)/{n}": d for n, d in tracks.items()})
    cfg = {
        "host": "1.2.3.4",
        "maps": [{"local": str(music), "share": SHARE}],
        "_path": str(tmp_path / "hap_sync.json"),
    }
    remote = {p.lstrip("/"): len(d) for p, d in conn.files.items()}
    monkeypatch.setattr(core, "get_remote", lambda *a, **k: (remote, "cache"))
    lazy = core.LazySmb(cfg["host"])
    lazy._smb = FakeSmb(conn)
    net = FakeNet()

    class World:
        pass

    w = World()
    w.music, w.album, w.conn, w.cfg, w.lazy, w.net, w.remote = (
        music,
        album,
        conn,
        cfg,
        lazy,
        net,
        remote,
    )
    w.finder = net.finder(tmp_path)
    w.tracks = tracks
    return w


def _audit(w):
    return core.audit_covers(w.cfg, w.lazy, w.cfg["maps"], finder=w.finder)


def _plan(w):
    return core.scan_map(w.cfg, w.lazy, w.cfg["maps"][0], False, False, on_scan=lambda s: None)[
        "todo"
    ]


def test_audit_finds_the_album_without_art(world):
    report = _audit(world)
    [a] = report.missing
    assert (a.rel, a.status, a.found) == ("Portishead/Dummy (1994)", "found", "Portishead — Dummy")
    assert hc.counts(report.albums, report.missing)["have"] == 0
    assert world.conn.stored == [], "the audit writes nothing"


def test_files_target_backs_up_then_lets_the_sync_carry_them(world):
    report = _audit(world)
    r = core.apply_covers(world.cfg, world.lazy, report, report.missing, "files")
    assert (r.albums, r.files, r.failed) == (1, 2, 0)
    for name, before in world.tracks.items():
        assert hc.read_file_tags(str(world.album / name)).picture
        backup = os.path.join(r.backup, SHARE, "Portishead", "Dummy (1994)", name)
        assert Path(backup).read_bytes() == before
    assert world.conn.stored == [], "the HAP is left to the next sync"
    assert {t.status for t in _plan(world)} == {"changed"}, "the sync sends them"


def test_player_target_leaves_your_files_and_does_not_loop(world):
    report = _audit(world)
    r = core.apply_covers(world.cfg, world.lazy, report, report.missing, "player")
    assert (r.files, r.failed, r.backup) == (2, 0, "")
    for name, before in world.tracks.items():
        assert (world.album / name).read_bytes() == before, "your file is untouched"
        on_hap = world.conn.files[f"/Portishead/Dummy (1994)/{name}"]
        tags = hc.read_tags(io.BytesIO(on_hap), name, len(on_hap))
        assert tags.picture and len(on_hap) == world.remote[f"Portishead/Dummy (1994)/{name}"]
    assert not any(p.endswith((core.PART_SUFFIX, ".hapsync_old")) for p in world.conn.files)
    assert _plan(world) == [], "the next sync does not copy the coverless file back"
    assert _audit(world).missing == [], "and the next audit counts it as done"
    # Re-tag the source: now it really changed, and the sync sends it again.
    (world.album / "01.flac").write_bytes(_flac("Portishead", "Dummy", album_artist="P"))
    assert [t.rel for t in _plan(world)] == ["Portishead/Dummy (1994)/01.flac"]


def test_both_targets_update_your_files_and_the_hap_now(world):
    report = _audit(world)
    r = core.apply_covers(world.cfg, world.lazy, report, report.missing, "both")
    assert (r.files, r.failed) == (2, 0) and r.backup
    for name in world.tracks:
        mine = (world.album / name).read_bytes()
        assert world.conn.files[f"/Portishead/Dummy (1994)/{name}"] == mine
    assert _plan(world) == []


def test_an_album_only_on_the_hap(world):
    data = _flac("Air", "Moon Safari")
    world.conn.files["/Air/Moon Safari/01.flac"] = data
    world.remote["Air/Moon Safari/01.flac"] = len(data)
    world.net.groups = [
        {"id": "rg-2", "title": "Moon Safari", "artist-credit": [{"name": "Air"}]},
        {"id": "rg-1", "title": "Dummy", "artist-credit": [{"name": "Portishead"}]},
    ]
    report = _audit(world)
    air = next(a for a in report.missing if a.rel == "Air/Moon Safari")
    assert air.status == "found" and not air.local
    events = []
    core.apply_covers(
        world.cfg, world.lazy, report, [air], "files", on_event=lambda k, **d: events.append(k)
    )
    assert "cover_not_local" in events and world.conn.files["/Air/Moon Safari/01.flac"] == data
    r = core.apply_covers(world.cfg, world.lazy, report, [air], "player")
    assert r.files == 1
    on_hap = world.conn.files["/Air/Moon Safari/01.flac"]
    assert hc.read_tags(io.BytesIO(on_hap), "01.flac", len(on_hap)).picture
    state = core.load_cover_state(world.cfg, SHARE)
    assert state["art"]["Air/Moon Safari/01.flac"][:2] == [len(on_hap), True]


def test_a_failed_rename_puts_the_old_file_back(world):
    world.conn.fail_rename = True
    report = _audit(world)
    r = core.apply_covers(world.cfg, world.lazy, report, report.missing, "player")
    assert r.failed == 2 and r.files == 0
    for name, before in world.tracks.items():
        assert world.conn.files[f"/Portishead/Dummy (1994)/{name}"] == before
    assert not any(p.endswith((core.PART_SUFFIX, ".hapsync_old")) for p in world.conn.files)


def test_cli_reports_then_asks_where(world, monkeypatch, capsys):
    monkeypatch.setattr(core.hap_covers, "CoverFinder", lambda *a, **k: world.finder)
    monkeypatch.setattr(core, "LazySmb", lambda host: world.lazy)
    args = core.build_parser().parse_args(["covers"])
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return "p"

    assert core.cmd_covers(world.cfg, args, ask=ask) == 0
    out = capsys.readouterr().out
    assert "0 album(s) already have a cover. 1 don't:" in out
    assert "found: Portishead — Dummy" in out and "[p] On the HAP only" in out
    assert "Done: 1 album(s), 2 file(s) updated, 0 failed." in out
    assert world.conn.stored and asked


def test_cli_with_apply_and_yes_does_not_ask(world, monkeypatch, capsys):
    monkeypatch.setattr(core.hap_covers, "CoverFinder", lambda *a, **k: world.finder)
    monkeypatch.setattr(core, "LazySmb", lambda host: world.lazy)
    args = core.build_parser().parse_args(["covers", "--apply", "files", "--yes"])
    assert core.cmd_covers(world.cfg, args, ask=lambda p: pytest.fail("asked")) == 0
    out = capsys.readouterr().out
    assert "Your original files were copied to" in out and "Run `hap_sync sync`" in out


def test_cli_answer_no_writes_nothing(world, monkeypatch, capsys):
    monkeypatch.setattr(core.hap_covers, "CoverFinder", lambda *a, **k: world.finder)
    monkeypatch.setattr(core, "LazySmb", lambda host: world.lazy)
    args = core.build_parser().parse_args(["covers"])
    assert core.cmd_covers(world.cfg, args, ask=lambda p: "n") == 0
    assert "Nothing written." in capsys.readouterr().out
    assert world.conn.stored == []
    assert not hc.read_file_tags(str(world.album / "01.flac")).picture


def test_config_remembers_where_covers_go(tmp_path):
    path = core.save_config(
        tmp_path / "hap_sync.json",
        "1.2.3.4",
        "",
        [{"local": "D:/x", "share": SHARE}],
        covers_apply="both",
    )
    assert core.load_config_tolerant(path)["covers_apply"] == "both"
    assert core.load_config(path)["covers_apply"] == "both"
    path.write_text(path.read_text().replace('"both"', '"elsewhere"'))
    with pytest.raises(ValueError, match="covers_apply"):
        core.load_config(path)
    assert "covers_apply" not in core.load_config_tolerant(path)


def test_jpeg_fixture_is_a_jpeg():
    assert hc.is_jpeg(JPEG)


def test_the_owners_answer_is_kept_apart_from_the_default(tmp_path):
    path = tmp_path / "hap_sync.json"
    assert core.covers_choice(path) == ""
    core.save_config(path, "1.2.3.4", "", [], covers_apply="player")
    assert core.covers_choice(path) == "", "a default is not an answer"
    core.remember_covers_choice(path, "files")
    assert core.covers_choice(path) == "files"
    core.save_config(path, "1.2.3.5", "", [])  # HAP Manager saving its settings
    assert core.covers_choice(path) == "files"
    with pytest.raises(ValueError):
        core.remember_covers_choice(path, "moon")


def test_apply_lists_every_file_it_changed(world):
    report = _audit(world)
    r = core.apply_covers(world.cfg, world.lazy, report, report.missing, "both")
    mine = sorted(p for kind, p in r.changed if kind == "files")
    hap = sorted(p for kind, p in r.changed if kind == "player")
    assert mine == sorted(str(world.album / n) for n in world.tracks)
    assert hap == sorted(f"{SHARE}/Portishead/Dummy (1994)/{n}" for n in world.tracks)
    assert core.cover_change_roots(world.cfg, r) == ([str(world.music)], [SHARE])


@pytest.mark.parametrize("where", ["player", "both"])
def test_a_cover_leaves_no_double_of_an_accented_album(world, where):
    """Your files and the player can write one accent two ways (NFD / NFC): one album."""
    data = _flac("Portishead", "Dummy")
    nfd = unicodedata.normalize("NFD", "Portishead/Été/01.flac")
    mine = world.music / nfd
    mine.parent.mkdir()
    mine.write_bytes(data)
    world.conn.files["/Portishead/Été/01.flac"] = data
    world.remote["Portishead/Été/01.flac"] = len(data)
    report = _audit(world)
    [a] = [a for a in report.albums if a.rel != "Portishead/Dummy (1994)"]
    assert a.rel == "Portishead/Été" and a.local and a.remote
    before = sorted(world.conn.files)
    r = core.apply_covers(world.cfg, world.lazy, report, [a], where)
    assert (r.files, r.failed) == (1, 0)
    assert sorted(world.conn.files) == before, "the player's own name is the one rewritten"
    assert _plan(world) == []
