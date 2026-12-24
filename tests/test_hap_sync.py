"""Pure-logic tests for the sync engine: what reaches the HAP, how a plan is
built from a local tree and a remote index, how the cache round-trips, and the
CLI's error handling. The SMB session itself needs a device and is not here."""

import contextlib
import json
import os
import random
import shutil
import sys
import unicodedata

import pytest

import hap_sync as core

# ---------- local_index ----------


def _build_tree(root):
    files = {
        "Artist/Album/01 - a.flac": b"x" * 10,
        "Artist/Album/02 - b.mp3": b"y" * 20,
        "Artist/Album/cover.jpg": b"img",
        "Artist/Album/Thumbs.db": b"junk",
        "Artist/Album/._a.flac": b"junk",
        "Artist/Album/movie.mkv": b"video",
        "Artist/Album/notes.ffs_tmp": b"tmp",
    }
    for rel, data in files.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return root


def test_local_index_skips_junk_and_unsupported(tmp_path):
    root = _build_tree(tmp_path)
    files, skipped = core.local_index(str(root), include_unsupported=False)
    rels = {f.rel for f in files}
    assert "Artist/Album/01 - a.flac" in rels
    assert "Artist/Album/02 - b.mp3" in rels
    assert "Artist/Album/cover.jpg" in rels  # sidecar is carried, not skipped
    # junk never appears
    assert not any("Thumbs.db" in r or "._a.flac" in r or "ffs_tmp" in r for r in rels)
    # unsupported excluded by default
    assert "Artist/Album/movie.mkv" not in rels
    assert skipped["junk"] == 3  # Thumbs.db, ._a.flac, notes.ffs_tmp
    assert skipped["unsupported"] == 1  # movie.mkv


def test_local_index_can_include_unsupported(tmp_path):
    root = _build_tree(tmp_path)
    files, skipped = core.local_index(str(root), include_unsupported=True)
    assert "Artist/Album/movie.mkv" in {f.rel for f in files}
    assert skipped["unsupported"] == 0
    assert skipped["junk"] == 3  # junk is ALWAYS skipped


def test_local_index_uses_posix_separators_and_real_sizes(tmp_path):
    root = _build_tree(tmp_path)
    files, _ = core.local_index(str(root), include_unsupported=False)
    assert all("\\" not in f.rel for f in files)  # forward slashes for SMB
    flac = next(f for f in files if f.rel.endswith("a.flac"))
    assert flac.size == 10 and flac.kind == "audio"
    assert flac.path.endswith("a.flac")


# ---------- planning ----------


def _local(rel, size):
    return core.LocalFile(rel, "/abs/" + rel, size, "audio")


def test_plan_entries_finds_new_and_changed_only():
    remote = {"a.flac": 10, "b.flac": 20}
    local = [_local("a.flac", 10), _local("b.flac", 25), _local("c.flac", 5)]
    todo = core.plan_entries(local, remote)
    assert [(t.rel, t.status) for t in todo] == [("b.flac", "changed"), ("c.flac", "new")]


def _scan(todo, new_only):
    return {"todo": todo, "new_only": new_only}


def test_actionable_returns_all_by_default():
    todo = [("a", "/a", 1, "new"), ("b", "/b", 2, "changed")]
    assert core.actionable(_scan(todo, new_only=False)) == todo


def test_actionable_new_only_drops_changed():
    todo = [("a", "/a", 1, "new"), ("b", "/b", 2, "changed"), ("c", "/c", 3, "new")]
    got = core.actionable(_scan(todo, new_only=True))
    assert [t.rel for t in got] == ["a", "c"]


def test_split_plan_sorts_case_insensitively():
    todo = [("b.flac", "/b", 1, "new"), ("A.flac", "/a", 1, "new"), ("z.flac", "/z", 1, "changed")]
    changed, new = core.split_plan(todo)
    assert [t.rel for t in new] == ["A.flac", "b.flac"]
    assert [t.rel for t in changed] == ["z.flac"]


def test_describe_changed_shows_both_sizes_and_the_delta():
    entry = core.PlanEntry("x.flac", "/x", 2048, "changed")
    assert core.describe_changed(entry, {"x.flac": 1024}) == "local 2.0 KB vs HAP 1.0 KB, Δ+1.0 KB"
    assert core.describe_changed(entry, {"x.flac": 2100}).endswith("Δ-52 B")
    assert core.describe_changed(entry, {}) == "2.0 KB"


def test_jobs_for_flattens_every_scan():
    scans = [
        {
            "share": "HAP_Internal",
            "todo": [("a", "/a", 1, "new"), ("b", "/b", 2, "changed")],
            "new_only": True,
        },
        {"share": "HAP_External", "todo": [("c", "/c", 3, "new")], "new_only": False},
    ]
    assert core.jobs_for(scans) == [
        core.Job("HAP_Internal", "a", "/a", 1),
        core.Job("HAP_External", "c", "/c", 3),
    ]


def test_scan_map_builds_the_plan_from_the_cache(tmp_path, capsys):
    root = _build_tree(tmp_path / "music")
    cfg = {"host": "1.2.3.4", "maps": [], "_path": str(tmp_path / "hap_sync.json")}
    core.save_cache(
        cfg, "HAP_Internal", {"Artist/Album/01 - a.flac": 10, "Artist/Album/cover.jpg": 99}
    )

    class NeverOpened:
        @property
        def smb(self):
            raise AssertionError("a cache hit must not open SMB")

    s = core.scan_map(
        cfg,
        NeverOpened(),
        {"local": str(root), "share": "HAP_Internal"},
        include_unsupported=False,
        refresh=False,
    )
    assert s["source"].startswith("cache ")
    statuses = {t.rel: t.status for t in s["todo"]}
    assert statuses == {"Artist/Album/02 - b.mp3": "new", "Artist/Album/cover.jpg": "changed"}
    out = capsys.readouterr().out
    assert "CHANGED (1)" in out and "NEW (1)" in out and "Δ-96 B" in out


def test_load_config_tolerant_never_raises(tmp_path):
    empty = {"host": "", "mac": "", "maps": []}
    assert core.load_config_tolerant(tmp_path / "absent.json") == empty
    (tmp_path / "bad.json").write_bytes(b"{nope")
    assert core.load_config_tolerant(tmp_path / "bad.json")["host"] == ""
    path = core.save_config(
        tmp_path / "hap_sync.json",
        "1.2.3.4",
        "80:56:F2:85:0E:27",
        [{"local": "D:/x", "share": "HAP_Internal"}],
    )
    cfg = core.load_config_tolerant(path)
    assert cfg["host"] == "1.2.3.4" and cfg["maps"][0]["share"] == "HAP_Internal"
    assert core.load_config(path)["mac"] == "80:56:F2:85:0E:27", "the same file the CLI reads"


def test_plan_file_lists_everything(tmp_path):
    s = {
        "local": "D:/Music",
        "share": "HAP_Internal",
        "source": "cache",
        "remote": {"a.flac": 5},
        "new_only": True,
        "todo": [("a.flac", "/a", 10, "changed"), ("b.flac", "/b", 20, "new")],
        "skipped": {"junk": 0, "unsupported": 0},
    }
    lines = core.plan_file_lines(s)
    assert lines[0] == "Transfer plan   D:/Music  ->  HAP_Internal"
    assert "would transfer: 1 (20 B)" in lines[1] and "new-only" in lines[1]
    assert "CHANGED (1)" in lines[3] and lines[4].startswith("~ a.flac")
    assert "NEW (1)" in lines[6] and lines[7] == "+ b.flac  (20 B)"
    path = core.write_plan_file(s, tmp_path)
    assert path == tmp_path / "hap_plan_HAP_Internal.txt"
    assert path.read_text(encoding="utf-8").splitlines() == lines


def test_scan_map_reports_a_missing_local_folder(tmp_path, capsys):
    cfg = {"host": "1.2.3.4", "maps": [], "_path": str(tmp_path / "hap_sync.json")}
    assert (
        core.scan_map(
            cfg, None, {"local": str(tmp_path / "nope"), "share": "HAP_Internal"}, False, False
        )
        is None
    )
    assert "not found" in capsys.readouterr().out


def test_selected_maps_filters_on_share():
    cfg = {"maps": [{"share": "HAP_Internal"}, {"share": "HAP_External"}]}
    assert [m["share"] for m in core.selected_maps(cfg, None)] == ["HAP_Internal", "HAP_External"]
    assert [m["share"] for m in core.selected_maps(cfg, "HAP_External")] == ["HAP_External"]


# ---------- cache ----------


def test_cache_round_trips_next_to_the_config(tmp_path):
    cfg = {"host": "192.168.1.28", "_path": str(tmp_path / "hap_sync.json")}
    core.save_cache(cfg, "HAP_Internal", {"A/B/c.flac": 123})
    loaded = core.load_cache(cfg, "HAP_Internal")
    assert loaded["files"] == {"A/B/c.flac": 123}
    assert loaded["host"] == "192.168.1.28" and loaded["built"]
    assert core.cache_file(cfg, "HAP_Internal").parent == tmp_path / ".hap_sync_cache"
    assert core.load_cache(cfg, "HAP_External") is None


def test_a_corrupt_cache_means_rescan(tmp_path):
    cfg = {"host": "h", "_path": str(tmp_path / "hap_sync.json")}
    core.cache_file(cfg, "HAP_Internal").write_bytes(b"{broken")
    assert core.load_cache(cfg, "HAP_Internal") is None
    core.cache_file(cfg, "HAP_Internal").write_bytes(b'{"files": "not a dict"}')
    assert core.load_cache(cfg, "HAP_Internal") is None


# ---------- config ----------


def test_load_config_reads_and_validates(tmp_path):
    path = tmp_path / "hap_sync.json"
    path.write_bytes(
        b"\xef\xbb\xbf"
        + json.dumps(
            {"host": "1.2.3.4", "maps": [{"local": "D:/x", "share": "HAP_Internal"}]}
        ).encode()
    )
    cfg = core.load_config(path)
    assert cfg["host"] == "1.2.3.4" and cfg["_path"] == str(path.resolve())

    with pytest.raises(FileNotFoundError):
        core.load_config(tmp_path / "absent.json")
    path.write_text('{"host": "1.2.3.4"}', encoding="utf-8")
    with pytest.raises(ValueError, match="maps"):
        core.load_config(path)
    path.write_text("not json", encoding="utf-8")
    with pytest.raises(ValueError, match="valid JSON"):
        core.load_config(path)


# ---------- transfer (with a fake SMB session) ----------


class FakeConn:
    def __init__(self, fail_once_on=()):
        self.stored = []
        self.dirs = []
        self.fail_once_on = set(fail_once_on)

    def createDirectory(self, share, path):
        self.dirs.append((share, path))

    def storeFile(self, share, path, fp):
        if path in self.fail_once_on:
            self.fail_once_on.discard(path)
            raise OSError("desynced")
        self.stored.append((share, path, fp.read()))


class FakeSmb:
    def __init__(self, conn):
        self.conn = conn
        self.reconnects = 0

    def reconnect(self):
        self.reconnects += 1


def test_transfer_uploads_and_folds_into_the_cache(tmp_path):
    src = tmp_path / "a.flac"
    src.write_bytes(b"audio")
    conn = FakeConn()
    index = {"HAP_Internal": {}}
    events = []
    jobs = [core.Job("HAP_Internal", "Artist/Album/a.flac", str(src), 5)]

    done, failed = core.transfer(
        FakeSmb(conn), jobs, index, on_event=lambda kind, **d: events.append((kind, d))
    )

    assert (done, failed) == (1, 0)
    assert conn.stored == [("HAP_Internal", "/Artist/Album/a.flac", b"audio")]
    assert ("HAP_Internal", "/Artist") in conn.dirs
    assert ("HAP_Internal", "/Artist/Album") in conn.dirs
    assert index["HAP_Internal"] == {"Artist/Album/a.flac": 5}
    assert events[0][0] == "file_done" and events[0][1]["i"] == 1


def test_transfer_retries_once_then_counts_a_failure(tmp_path):
    src = tmp_path / "a.flac"
    src.write_bytes(b"audio")
    conn = FakeConn(fail_once_on={"/a.flac"})
    smb = FakeSmb(conn)
    index = {"HAP_Internal": {}}
    done, failed = core.transfer(smb, [core.Job("HAP_Internal", "a.flac", str(src), 5)], index)
    assert (done, failed) == (1, 0), "one retry on a fresh session must succeed"
    assert smb.reconnects == 2

    class AlwaysFails(FakeConn):
        def storeFile(self, share, path, fp):
            raise OSError("dead")

    events = []
    done, failed = core.transfer(
        FakeSmb(AlwaysFails()),
        [core.Job("HAP_Internal", "a.flac", str(src), 5)],
        index,
        on_event=lambda kind, **d: events.append(kind),
    )
    assert (done, failed) == (0, 1)
    assert events == ["file_failed"]


def test_transfer_honours_cancellation(tmp_path):
    src = tmp_path / "a.flac"
    src.write_bytes(b"audio")
    events = []
    jobs = [core.Job("HAP_Internal", f"{i}.flac", str(src), 5) for i in range(3)]
    done, _ = core.transfer(
        FakeSmb(FakeConn()),
        jobs,
        {"HAP_Internal": {}},
        on_event=lambda kind, **d: events.append(kind),
        should_cancel=lambda: len(events) >= 1,
    )
    assert done == 1
    assert events == ["file_done", "cancelled"]


# ---------- the session ----------


def test_smb_raises_smb_error_not_system_exit(monkeypatch):
    # The GUI shows this in a dialog; SystemExit would have killed its worker.
    monkeypatch.setitem(sys.modules, "smb", None)
    monkeypatch.setitem(sys.modules, "smb.SMBConnection", None)
    with pytest.raises(core.SmbError, match="pysmb"):
        core.Smb("127.0.0.1")


def test_lazy_smb_opens_only_on_demand(monkeypatch):
    opened = []

    class FakeSession:
        def __init__(self, host):
            opened.append(host)

        def close(self):
            pass

    monkeypatch.setattr(core, "Smb", FakeSession)
    lazy = core.LazySmb("1.2.3.4")
    assert opened == []
    first, second = lazy.smb, lazy.smb
    assert first is second
    assert opened == ["1.2.3.4"], "one session, opened once"
    lazy.close()


# ---------- CLI ----------


def test_main_without_a_command_prints_help(capsys):
    assert core.main([]) == 2
    assert "usage" in capsys.readouterr().out


def test_main_reports_a_missing_config(tmp_path, capsys):
    assert core.main(["--config", str(tmp_path / "none.json"), "plan"]) == 2
    assert "config not found" in capsys.readouterr().err


def test_main_wake_uses_the_configured_mac(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "hap_sync.json"
    cfg.write_text(
        json.dumps(
            {
                "host": "h",
                "mac": "80:56:F2:85:0E:27",
                "maps": [{"local": "x", "share": "HAP_Internal"}],
            }
        )
    )
    sent = []
    monkeypatch.setattr(core, "send_wol", lambda mac: sent.append(mac))
    assert core.main(["--config", str(cfg), "wake"]) == 0
    assert sent == ["80:56:F2:85:0E:27"]

    cfg.write_text(json.dumps({"host": "h", "maps": [{"local": "x", "share": "HAP_Internal"}]}))
    monkeypatch.undo()  # the real sender validates the (missing) MAC before sending
    assert core.main(["--config", str(cfg), "wake"]) == 2
    assert "valid 'mac'" in capsys.readouterr().err


def test_main_plan_reports_an_smb_failure_as_an_error(tmp_path, monkeypatch, capsys):
    root = _build_tree(tmp_path / "music")
    cfg = tmp_path / "hap_sync.json"
    cfg.write_text(
        json.dumps({"host": "h", "maps": [{"local": str(root), "share": "HAP_Internal"}]})
    )

    def boom(host):
        raise core.SmbError("SMB connection to h failed")

    monkeypatch.setattr(core, "Smb", boom)
    assert core.main(["--config", str(cfg), "plan"]) == 2
    assert "SMB connection to h failed" in capsys.readouterr().err


def test_main_plan_from_cache_counts_the_files(tmp_path, monkeypatch, capsys):
    root = _build_tree(tmp_path / "music")
    cfg_path = tmp_path / "hap_sync.json"
    cfg_path.write_text(
        json.dumps({"host": "h", "maps": [{"local": str(root), "share": "HAP_Internal"}]})
    )
    core.save_cache({"host": "h", "_path": str(cfg_path)}, "HAP_Internal", {})
    assert core.main(["--config", str(cfg_path), "plan"]) == 0
    assert "Plan: 3 file(s) would transfer" in capsys.readouterr().out

    assert core.main(["--config", str(cfg_path), "sync", "--dry-run"]) == 0
    assert "[dry-run] 3 file(s)" in capsys.readouterr().out


# ---------- local copies (backup disks) ----------


def _write(root, rel, data, mtime=None):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    if mtime is not None:
        os.utime(p, (mtime, mtime))
    return p


def _local_map(src, dest, mode="keep"):
    return {"local": str(src), "dest": str(dest), "delete": mode}


def _quiet(_s):
    pass


def test_load_config_accepts_local_maps_and_rejects_bad_ones(tmp_path):
    path = tmp_path / "hap_sync.json"

    def with_maps(maps):
        path.write_text(json.dumps({"host": "h", "maps": maps}), encoding="utf-8")
        return core.load_config(path)

    cfg = with_maps([{"local": "D:/x", "dest": "F:/y", "delete": "mirror"}])
    assert core.is_local_map(cfg["maps"][0]) and core.map_target(cfg["maps"][0]) == "F:/y"
    with pytest.raises(ValueError, match="either 'share'"):
        with_maps([{"local": "D:/x", "share": "HAP_Internal", "dest": "F:/y"}])
    with pytest.raises(ValueError, match="either 'share'"):
        with_maps([{"local": "D:/x"}])
    with pytest.raises(ValueError, match="'delete'"):
        with_maps([{"local": "D:/x", "dest": "F:/y", "delete": "wipe"}])


def test_a_local_copy_carries_every_format_and_compares_dates(tmp_path):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _build_tree(src)
    _write(src, "Artist/Album/01 - a.flac", b"x" * 10, mtime=2_000_000)
    _write(dest, "Artist/Album/01 - a.flac", b"y" * 10, mtime=1_000_000)  # same size, older
    _write(dest, "Artist/Album/02 - b.mp3", b"y" * 20)
    _write(dest, "Gone/old.flac", b"old")

    s = core.scan_local_map(_local_map(src, dest, "list"), on_scan=_quiet)
    statuses = {t.rel: t.status for t in s["todo"]}
    assert statuses["Artist/Album/01 - a.flac"] == "changed", "a same-size re-tag is caught"
    assert statuses["Artist/Album/movie.mkv"] == "new", "a backup keeps unsupported formats"
    assert "Artist/Album/Thumbs.db" not in statuses, "junk is still left out"
    assert [d.rel for d in s["orphans"]] == ["Gone/old.flac"]
    assert core.deletions(s) == [], "the list mode never deletes"
    assert core.scan_local_map(_local_map(src, dest), on_scan=_quiet)["orphans"] == []


def test_sync_local_copies_then_mirrors(tmp_path):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "A/B/1.flac", b"new audio", mtime=1_500_000)
    _write(src, "A/B/cover.jpg", b"img")
    for i in range(3):
        _write(dest, f"A/B/{i}.extra", b"e")
    _write(dest, "Old/Album/x.flac", b"old")

    s = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet)
    assert not s["held"] and core.pending(s) == 6
    events = []
    done, failed, deleted = core.sync_local(s, on_event=lambda kind, **d: events.append(kind))
    assert (done, failed, deleted) == (2, 0, 4)
    assert (dest / "A/B/1.flac").read_bytes() == b"new audio"
    assert (dest / "A/B/1.flac").stat().st_mtime == pytest.approx(1_500_000), "dates are kept"
    assert not (dest / "Old").exists(), "folders emptied by the mirror are removed"
    assert dest.exists(), "the destination itself stays"
    assert events.count("file_done") == 2 and events.count("file_deleted") == 4
    assert not list(dest.rglob("*" + core.PART_SUFFIX))

    again = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet)
    assert core.pending(again) == 0, "a second run has nothing left to do"


def test_a_mirror_holds_back_a_mass_deletion(tmp_path):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "keep.flac", b"k")
    for i in range(core.MASS_DELETE_MIN):
        _write(dest, f"other/{i}.flac", b"o")

    s = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet)
    assert s["held"] and core.deletions(s) == []
    assert "HELD BACK" in "\n".join(core.plan_file_lines(s))
    s = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet, allow_mass_delete=True)
    assert not s["held"] and len(core.deletions(s)) == core.MASS_DELETE_MIN

    empty = tmp_path / "empty"
    empty.mkdir()
    s = core.scan_local_map(_local_map(empty, dest, "mirror"), on_scan=_quiet)
    assert s["held"], "an empty source never wipes a copy, however small"


def test_local_map_problems_are_named(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    assert core.local_map_problem(_local_map(tmp_path / "nope", tmp_path / "d")) == "source_missing"
    assert core.local_map_problem(_local_map(src, src / "backup")) == "overlap"
    assert core.local_map_problem(_local_map(src, tmp_path / "new" / "dest")) is None, (
        "a destination folder that does not exist yet is created"
    )


def test_the_hap_comes_first_and_local_scans_upload_nothing(tmp_path):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "a.flac", b"a")
    cfg = {
        "host": "h",
        "_path": str(tmp_path / "hap_sync.json"),
        "maps": [_local_map(src, dest), {"local": str(src), "share": "HAP_Internal"}],
    }
    core.save_cache(cfg, "HAP_Internal", {})
    args = core.build_parser().parse_args(["plan"])
    scans = core.scan_all(cfg, core.LazySmb("h"), args)
    assert [core.scan_target(s) for s in scans] == ["HAP_Internal", str(dest)]
    assert core.jobs_for(scans) == [core.Job("HAP_Internal", "a.flac", str(src / "a.flac"), 1)]
    assert core.plan_totals(scans) == (2, 0)
    assert core.write_plan_file(scans[1], tmp_path).name.startswith("hap_plan_")


def test_two_maps_on_one_share_share_one_index(tmp_path):
    cfg = {"host": "h", "_path": str(tmp_path / "hap_sync.json")}
    core.save_cache(cfg, "HAP_Internal", {"x": 1})
    lazy = core.LazySmb("h")
    first, _ = core.get_remote(cfg, lazy, "HAP_Internal", refresh=False)
    second, _ = core.get_remote(cfg, lazy, "HAP_Internal", refresh=True)
    assert first is second, "the second map must fold its uploads into the same dict"


def test_unreachable_shares_names_the_unmounted_disk():
    class Conn:
        def listPath(self, share, path):
            if share == "HAP_External":
                raise OSError("Unable to connect to shared device")
            return []

    smb = FakeSmb(Conn())
    assert core.unreachable_shares(smb, ["HAP_Internal", "HAP_External"]) == ["HAP_External"]
    assert smb.reconnects == 1, "one retry on a fresh session before giving up"


def test_main_sync_skips_a_share_the_hap_does_not_serve(tmp_path, monkeypatch, capsys):
    root = _build_tree(tmp_path / "music")
    cfg_path = tmp_path / "hap_sync.json"
    cfg_path.write_text(
        json.dumps({"host": "h", "maps": [{"local": str(root), "share": "HAP_External"}]})
    )
    core.save_cache({"host": "h", "_path": str(cfg_path)}, "HAP_External", {})

    class Dead(FakeConn):
        def listPath(self, share, path):
            raise OSError("Unable to connect to shared device")

    class Session(FakeSmb):
        def __init__(self, host):
            super().__init__(Dead())

        def close(self):
            pass

    monkeypatch.setattr(core, "Smb", Session)
    assert core.main(["--config", str(cfg_path), "sync"]) == 1
    out = capsys.readouterr().out
    assert out.count("HAP_External is not served") == 1 and "FAILED" not in out
    assert "Done: 0 transferred, 3 failed" in out


def test_main_sync_mirrors_a_local_copy_without_touching_the_hap(tmp_path, monkeypatch, capsys):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "a.flac", b"a")
    _write(dest, "b.flac", b"b")
    cfg_path = tmp_path / "hap_sync.json"
    cfg_path.write_text(json.dumps({"host": "h", "maps": [_local_map(src, dest, "mirror")]}))
    monkeypatch.setattr(core, "Smb", lambda host: pytest.fail("no SMB for a local copy"))
    assert core.main(["--config", str(cfg_path), "plan"]) == 0
    assert "1 would be deleted" in capsys.readouterr().out
    assert core.main(["--config", str(cfg_path), "sync"]) == 0
    out = capsys.readouterr().out
    assert "Done: 1 transferred, 0 failed, 1 deleted" in out
    assert sorted(p.name for p in dest.iterdir()) == ["a.flac"]


# ---------- one accent, two spellings (NFC / NFD) ----------


def _nfd(rel):
    return unicodedata.normalize("NFD", rel)


ACCENTED = ["Beyoncé/Déjà vu.flac", "Björk/Jóga.flac"]


def _names(root):
    return sorted(core.nfc(p.relative_to(root).as_posix()) for p in root.rglob("*") if p.is_file())


def test_a_mirror_never_loses_a_file_to_the_spelling_of_an_accent(tmp_path):
    """On macOS the two spellings are one file: nothing to do. On Windows and Linux they are
    two: the copy takes the source's. Either way the whole library is there afterwards."""
    src, dest = tmp_path / "src", tmp_path / "dest"
    names = ACCENTED + [f"Miles/{i:02}.flac" for i in range(30)]
    for name in names:
        _write(src, _nfd(name), core.nfc(name).encode(), mtime=1_500_000)
        _write(dest, core.nfc(name), core.nfc(name).encode(), mtime=1_500_000)

    s = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet)
    if sys.platform == "darwin":
        assert s["todo"] == [] and s["orphans"] == []
    _done, failed, _deleted = core.sync_local(s)
    assert failed == 0 and _names(dest) == sorted(names)
    for name in names:
        assert (dest / _nfd(name)).read_bytes() == core.nfc(name).encode()
    again = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet)
    assert core.pending(again) == 0


@pytest.mark.skipif(sys.platform == "darwin", reason="one file there, whatever the spelling")
def test_two_spellings_are_two_files_where_the_disk_says_so(tmp_path):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "é.flac", b"composed")
    _write(src, _nfd("é.flac"), b"decomposed!")
    s = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet)
    assert core.sync_local(s) == (2, 0, 0)
    assert (dest / "é.flac").read_bytes() == b"composed"
    assert (dest / _nfd("é.flac")).read_bytes() == b"decomposed!"


@pytest.mark.skipif(sys.platform != "darwin", reason="needs a disk that ignores the spelling")
def test_the_last_look_alone_saves_the_file(tmp_path, monkeypatch):
    """A disk may match names in ways `path_key` does not know: the plan is then wrong."""
    monkeypatch.setattr(core, "path_key", lambda rel: rel)
    monkeypatch.setattr(core, "_adopt_other_spellings", lambda *a: None)
    src, dest = tmp_path / "src", tmp_path / "dest"
    for name in ACCENTED:
        _write(src, _nfd(name), b"same")
        _write(dest, core.nfc(name), b"same")
    s = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet, allow_mass_delete=True)
    assert len(core.deletions(s)) == 2
    events = []
    assert core.sync_local(s, on_event=lambda kind, **d: events.append(kind)) == (2, 0, 0)
    assert events.count("file_kept") == 2 and _names(dest) == sorted(ACCENTED)


def _link(link, target, is_dir=False):
    try:
        link.symlink_to(target, target_is_directory=is_dir)
    except OSError:
        pytest.skip("no right to create links here")


def _mirror(src, dest):
    """Scan and sync; returns (what sync_local says, what it kept)."""
    s = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet, allow_mass_delete=True)
    kept = []
    result = core.sync_local(
        s, on_event=lambda kind, **d: kept.append(d["rel"]) if kind == "file_kept" else None
    )
    return result, kept


def test_a_copy_whose_disk_takes_two_names_for_one_settles(tmp_path):
    """`R.E.M.` and `R.E.M` are one folder on some disks; a link plays that part here."""
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "R.E.M./x.flac", b"re-tagged")
    _write(dest, "R.E.M/x.flac", b"old")
    _write(dest, "Gone/y.flac", b"gone")
    _link(dest / "R.E.M.", dest / "R.E.M", is_dir=True)
    assert _mirror(src, dest) == ((1, 0, 1), [])
    assert (dest / "R.E.M" / "x.flac").read_bytes() == b"re-tagged"
    assert not (dest / "Gone").exists(), "a real extra still goes"
    assert _mirror(src, dest) == ((0, 0, 0), []), "nothing is copied again"


def test_a_renamed_folder_goes_even_if_the_source_answers_to_its_old_name(tmp_path):
    """A source that ignores case still finds `Album` once it is `ALBUM`; same stand-in."""
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "R.E.M./x.flac", b"music", mtime=1_500_000)
    _link(src / "R.E.M", src / "R.E.M.", is_dir=True)
    _write(dest, "R.E.M/x.flac", b"music", mtime=1_500_000)
    assert _mirror(src, dest) == ((1, 0, 1), [])
    assert _names(dest) == ["R.E.M./x.flac"]
    _write(dest, "R.E.M/x.flac", b"left by an earlier sync")
    assert _mirror(src, dest) == ((0, 0, 1), [])
    assert _mirror(src, dest) == ((0, 0, 0), [])


@pytest.mark.parametrize("extra", ["Old/x.flac", "A/other.flac"])
def test_an_extra_hard_link_goes_and_the_wanted_name_stays(tmp_path, extra):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "A/x.flac", b"music", mtime=1_500_000)
    wanted = _write(dest, "A/x.flac", b"music", mtime=1_500_000)
    (dest / extra).parent.mkdir(exist_ok=True)
    try:
        os.link(wanted, dest / extra)
    except OSError:
        pytest.skip("no hard links on this disk")
    assert _mirror(src, dest) == ((0, 0, 1), [])
    assert _names(dest) == ["A/x.flac"] and wanted.read_bytes() == b"music"


def test_a_file_that_a_wanted_link_leads_to_is_kept(tmp_path):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "A/x.flac", b"music", mtime=1_500_000)
    target = _write(dest, "Store/1.flac", b"music", mtime=1_500_000)
    (dest / "A").mkdir()
    _link(dest / "A" / "x.flac", target)
    assert _mirror(src, dest) == ((0, 0, 0), ["Store/1.flac"])
    assert (dest / "A" / "x.flac").read_bytes() == b"music"


def test_the_old_spelling_stays_when_the_new_one_could_not_be_copied(tmp_path, monkeypatch):
    src, dest = tmp_path / "src", tmp_path / "dest"
    monkeypatch.setattr(core, "path_key", lambda rel: rel)
    _write(src, _nfd("é.flac"), b"re-tagged")
    old = _write(dest, "é.flac", b"music")
    s = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet)

    def disk_full(_src, _dst):
        raise OSError("disk full")

    monkeypatch.setattr(core, "_copy_file", disk_full)
    assert core.sync_local(s) == (0, 1, 0)
    assert old.read_bytes() == b"music"


def test_a_file_back_in_the_source_or_a_source_gone_deletes_nothing(tmp_path):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "a.flac", b"a", mtime=1_500_000)
    _write(dest, "a.flac", b"a", mtime=1_500_000)
    _write(dest, "b.flac", b"b")
    s = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet)
    _write(src, "b.flac", b"b")  # after the plan
    assert core.sync_local(s) == (0, 0, 0) and (dest / "b.flac").exists()
    (src / "b.flac").unlink()
    src.rename(tmp_path / "unplugged")
    assert core.sync_local(s) == (0, 0, 0) and (dest / "b.flac").exists()
    (tmp_path / "unplugged").rename(src)
    assert core.sync_local(s) == (0, 0, 1) and not (dest / "b.flac").exists()


def _unreadable(monkeypatch, *folders):
    real = os.scandir

    def scandir(path):
        if str(path) in {str(f) for f in folders}:
            raise PermissionError("denied")
        return real(path)

    monkeypatch.setattr(core.os, "scandir", scandir)


def test_a_folder_the_scan_could_not_read_stops_every_deletion(tmp_path, monkeypatch):
    """Its files may be in the copy under any name its disk accepts (`Album` for `ALBUM`), so
    nothing is called extra for sure. The rest is still copied."""
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "ALBUM/1.flac", b"m", mtime=1_500_000)
    _write(src, "B/new.flac", b"n")
    _write(dest, "Other name/1.flac", b"m", mtime=1_500_000)
    _unreadable(monkeypatch, src / "ALBUM")
    s = core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet, allow_mass_delete=True)
    assert [d.rel for d in s["orphans"]] == ["Other name/1.flac"] and core.deletions(s) == []
    text = "\n".join(core.plan_file_lines(s))
    assert "Make it readable, or choose a more precise source folder" in text
    assert "NOTHING IS DELETED" in text and str(src / "ALBUM") in text
    assert core.sync_local(s) == (1, 0, 0)
    assert _names(dest) == ["B/new.flac", "Other name/1.flac"]
    monkeypatch.undo()
    assert _mirror(src, dest) == ((1, 0, 1), []), "readable again: the clean-up is done"


@pytest.mark.parametrize("folder", [".Spotlight-V100", "$RECYCLE.BIN", "A/@eaDir"])
def test_a_system_folder_nobody_can_read_does_not_stop_the_mirror(tmp_path, monkeypatch, folder):
    """A whole disk as the source: there is always one."""
    src, dest = tmp_path / "src", tmp_path / "dest"
    for root in (src, dest):
        _write(root, "A/1.flac", b"m", mtime=1_500_000)
        _write(root, f"{folder}/x.db", b"index")
    _write(dest, "Gone/2.flac", b"g")
    _unreadable(monkeypatch, src / folder)
    assert _mirror(src, dest) == ((0, 0, 1), [f"{folder}/x.db"])
    assert _names(dest) == sorted(["A/1.flac", f"{folder}/x.db"])


def test_the_name_of_a_system_folder_deeper_in_the_music_is_no_excuse(tmp_path, monkeypatch):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "Artist/lost+found/1.flac", b"m")
    _write(dest, "Gone/2.flac", b"g")
    _unreadable(monkeypatch, src / "Artist" / "lost+found")
    assert _mirror(src, dest) == ((0, 0, 0), []) and (dest / "Gone" / "2.flac").exists()


def test_a_broken_link_keeps_its_old_copy_and_stops_nothing_else(tmp_path):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "A/1.flac", b"m", mtime=1_500_000)
    _write(dest, "A/1.flac", b"m", mtime=1_500_000)
    _link(src / "A" / "x.flac", tmp_path / "unplugged" / "x.flac")
    _link(src / "Linked", tmp_path / "unplugged", is_dir=True)
    _link(src / "R.E.M..flac", tmp_path / "unplugged" / "r.flac")
    kept = ["A/x.flac", "Linked/y.flac", "r.e.m..flac"]  # the last: spelled another way
    for name in [*kept, "Gone/2.flac"]:
        _write(dest, name, b"old")
    result, said = _mirror(src, dest)
    assert result == (0, 0, 1) and sorted(said) == sorted(kept)
    assert _names(dest) == sorted(["A/1.flac", *kept])


def test_a_broken_link_keeps_a_copy_shown_under_two_names(tmp_path, monkeypatch):
    src, dest = tmp_path / "src", tmp_path / "dest"
    (src / "A").mkdir(parents=True)
    _link(src / "A" / "x.flac", tmp_path / "unplugged")
    _write(dest, "B/x.flac", b"old")
    _link(dest / "A", dest / "B", is_dir=True)
    _follow_links(monkeypatch)
    assert _mirror(src, dest)[0] == (0, 0, 0) and (dest / "A" / "x.flac").exists()


def _follow_links(monkeypatch):
    """Have the copy listed as with a bind mount: the folder shows under both names."""
    real = os.walk
    monkeypatch.setattr(core.os, "walk", lambda root: real(root, followlinks=True))


def test_a_folder_the_copy_shows_under_two_names_loses_nothing(tmp_path, monkeypatch):
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "A/x.flac", b"music", mtime=1_500_000)
    _write(dest, "B/x.flac", b"music", mtime=1_500_000)
    _link(dest / "A", dest / "B", is_dir=True)
    _follow_links(monkeypatch)
    for _ in range(2):
        assert _mirror(src, dest) == ((0, 0, 0), ["B/x.flac"])
    assert (dest / "A" / "x.flac").read_bytes() == b"music"


def _windows_rmdir(monkeypatch):
    """Windows' `rmdir` takes a link to a folder away, however full the folder. Elsewhere it
    refuses: every system then checks what only Windows would lose."""
    real = os.rmdir
    monkeypatch.setattr(
        core.os, "rmdir", lambda path: os.unlink(path) if os.path.islink(path) else real(path)
    )


@pytest.mark.parametrize("kind", ["link", "junction"])
def test_cleaning_up_behind_a_deletion_leaves_a_linked_folder(tmp_path, monkeypatch, kind):
    """`A` leads to `B`. Once the extra `A/old.flac` is gone, `A` must not be taken for an
    empty folder: `A/x.flac` is wanted."""
    src, dest = tmp_path / "src", tmp_path / "dest"
    _write(src, "A/x.flac", b"music", mtime=1_500_000)
    _write(dest, "B/x.flac", b"music", mtime=1_500_000)
    _write(dest, "B/old.flac", b"old")
    if kind == "link":
        _link(dest / "A", dest / "B", is_dir=True)
    elif sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(dest / "B"), str(dest / "A"))
    else:
        pytest.skip("junctions are Windows'")
    _follow_links(monkeypatch)  # Python before 3.12 walks through junctions by itself
    if sys.platform != "win32":
        _windows_rmdir(monkeypatch)
    _mirror(src, dest)
    assert (dest / "A" / "x.flac").read_bytes() == b"music"
    assert not (dest / "B" / "old.flac").exists()


def test_a_big_folder_is_listed_once_by_the_scan(tmp_path, monkeypatch):
    src, dest = tmp_path / "src", tmp_path / "dest"
    names = [f"{i} é.flac" for i in range(40)]
    for name in names:
        _write(src, _nfd(name), b"m", mtime=1_500_000)
        _write(dest, name, b"m", mtime=1_500_000)
    monkeypatch.setattr(core, "path_key", lambda rel: rel)
    listed = []
    real = os.listdir
    monkeypatch.setattr(core.os, "listdir", lambda path: listed.append(path) or real(path))
    core.scan_local_map(_local_map(src, dest, "mirror"), on_scan=_quiet)
    assert len(listed) <= 1


def _random_tree(root, rng, links):
    """A few folders and files whose names some disks tell apart and others do not. Links to
    folders only sit at the top, and only lead to real ones: no loops."""
    folders = ["Album", "ALBUM", "é", _nfd("é"), "É", "R.E.M", "R.E.M.", "Z"]
    names = ["a.flac", "A.flac", "é.flac", _nfd("é.flac"), "b.flac"]
    root.mkdir(exist_ok=True)
    made = []
    for i in range(rng.randrange(1, 9)):
        path = root / rng.choice(folders) / rng.choice(names)
        if os.path.lexists(path):
            continue
        # A name may be taken by a dead link, or links refused here: that file is left out.
        with contextlib.suppress(OSError):
            path.parent.mkdir(exist_ok=True)
            kind = rng.random() if links and made else 1
            if kind < 0.2:
                os.link(rng.choice(made), path)
            elif kind < 0.35:
                path.symlink_to(rng.choice(made))
            else:
                path.write_bytes(b"." * rng.randrange(1, 400))
                os.utime(path, (1_500_000 + i * 100,) * 2)
                made.append(path)
    if links and made:
        target = rng.choice(made).parent
        link = root / rng.choice(folders)
        if not os.path.lexists(link) and not target.is_symlink():
            with contextlib.suppress(OSError):
                link.symlink_to(target, target_is_directory=True)


@pytest.mark.parametrize("key", ["this system's", "as spelled"])
def test_no_wanted_file_ever_leaves_the_copy(tmp_path, monkeypatch, key):
    """Random trees, one rule: a file of the source that the copy has, it still has after."""
    if key == "as spelled":
        monkeypatch.setattr(core, "path_key", lambda rel: rel)
    for seed in range(150):
        rng = random.Random(seed)  # noqa: S311 - a repeatable tree, not a secret
        src, dest = tmp_path / f"s{seed}", tmp_path / f"d{seed}"
        _random_tree(src, rng, links=rng.random() < 0.5)
        if rng.random() < 0.5:
            with contextlib.suppress(OSError):
                shutil.copytree(src, dest)
        _random_tree(dest, rng, links=rng.random() < 0.6)
        wanted = [f.rel for f in core.local_index(str(src), include_unsupported=True)[0]]
        links = [p for p in src.glob("*/*") if p.is_symlink() and not p.parent.is_symlink()]
        if links and rng.random() < 0.5:  # its target goes: what the copy has of it stays
            broken = rng.choice(sorted(links))
            broken.unlink()
            broken.symlink_to(tmp_path / "unplugged")
        with monkeypatch.context() as m:
            if rng.random() < 0.3:
                _unreadable(m, rng.choice([p for p in src.iterdir() if p.is_dir()]))
            if rng.random() < 0.3:
                _follow_links(m)
            if sys.platform != "win32":
                _windows_rmdir(m)
            for _ in range(3):
                had = {rel for rel in wanted if (dest / rel).is_file()}
                _mirror(src, dest)
                lost = sorted(rel for rel in had if not (dest / rel).is_file())
                assert not lost, f"seed {seed}"


def test_an_overlap_is_seen_through_another_way_to_write_the_folder(tmp_path):
    music = tmp_path / "Björk" / "Music"
    music.mkdir(parents=True)
    if sys.platform == "darwin":
        other = tmp_path / _nfd("Björk")
    else:
        other = tmp_path / "other"
        _link(other, tmp_path / "Björk", is_dir=True)
    # Mirrored into its own parent, the music would be "extra" there, and deleted.
    assert core.local_map_problem(_local_map(music, other, "mirror")) == "overlap"
    assert core.local_map_problem(_local_map(other, music, "mirror")) == "overlap"
    assert core.local_map_problem(_local_map(other, music / "new", "mirror")) == "overlap"


def test_the_player_keeps_its_own_spelling_of_a_name():
    remote = dict.fromkeys(ACCENTED, 10)
    local = [_local(_nfd(n), 10) for n in ACCENTED]
    assert core.plan_entries(local, remote) == [], "the same tracks, not new ones"
    retagged = [_local(_nfd("Björk/Jóga.flac"), 12), _local(_nfd("Björk/Début.flac"), 5)]
    assert [(t.rel, t.status) for t in core.plan_entries(retagged, remote)] == [
        ("Björk/Jóga.flac", "changed"),
        ("Björk/" + _nfd("Début.flac"), "new"),  # into the folder already there
    ]


def test_two_local_spellings_never_share_a_name_on_the_player():
    both = [_local("é.flac", 10), _local(_nfd("é.flac"), 20)]
    for files in (both, both[::-1]):
        [entry] = core.plan_entries(files, {"é.flac": 10})
        assert (entry.rel, entry.status) == (_nfd("é.flac"), "new")
    assert core.plan_entries(both, {"é.flac": 10, _nfd("é.flac"): 20}) == []
    folders = [_local("é/a.flac", 1), _local(_nfd("é") + "/a.flac", 2)]
    todo = core.plan_entries(folders, {"é/b.flac": 1})
    assert len({t.rel for t in todo}) == 2


def test_syncing_an_accented_library_leaves_no_double_on_the_player(tmp_path):
    """The whole way, from the scan to a share that, like the player, keeps both spellings."""
    src = tmp_path / "src"
    for name in ACCENTED:
        _write(src, _nfd(name), b"re-tagged")
    cfg = {"host": "h", "maps": [], "_path": str(tmp_path / "hap_sync.json")}
    core.save_cache(cfg, "HAP_Internal", {ACCENTED[0]: 9, ACCENTED[1]: 5})
    m = {"local": str(src), "share": "HAP_Internal"}
    s = core.scan_map(cfg, core.LazySmb("h"), m, False, False, on_scan=_quiet)
    conn = FakeConn()
    assert core.transfer(FakeSmb(conn), core.jobs_for([s]), {"HAP_Internal": s["remote"]}) == (1, 0)
    assert conn.stored == [("HAP_Internal", "/" + ACCENTED[1], b"re-tagged")]
    assert sorted(s["remote"]) == sorted(ACCENTED)
    assert core.plan_entries(core.local_index(str(src), False)[0], s["remote"]) == []
