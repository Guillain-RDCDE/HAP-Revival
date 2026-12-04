"""The cover check, fast: the player's own catalogue says which album folders it
already shows with a cover, so only the others are read; what a check learns is
kept as it goes; the last check is remembered for the Covers tab.

The catalogue here is a small SQLite file shaped like the player's `hdd_browse.db`
(the tables and columns `hap_db.folder_art` reads, numbered as Sony numbers them)."""

import sqlite3

import pytest
from conftest import REAL_PLAYER_COVER_INDEX
from test_hap_sync_covers import FakeConn, FakeSmb, world  # noqa: F401  (fixture; F811 below)

import hap_covers as hc
import hap_db
import hap_sync as core

INTERNAL, EXTERNAL = 0, 131073


def make_catalogue(path, tracks, thumbs):
    """tracks: (import type, folder names, file name, album id); thumbs: album ids with art."""
    db = sqlite3.connect(path)
    db.executescript(
        """
        CREATE TABLE FT0000 (PROP3601 INTEGER PRIMARY KEY, PROP3006 INTEGER,
            PROP1086 INTEGER, PROP7020 TEXT, PROP7023 TEXT);
        CREATE TABLE FT000A (PROP3601 INTEGER PRIMARY KEY, PROP78D9 BLOB,
            PROPAA10 INTEGER, PROP7020 TEXT);
        CREATE TABLE FT0002 (PROP3601 INTEGER PRIMARY KEY, PROP1086 INTEGER,
            PROP3006 INTEGER, PROPB2BB INTEGER, PROP7007 TEXT);
        """
    )
    folders: dict[tuple, int] = {}
    next_id = [100]

    def folder(names: tuple) -> int:
        if names not in folders:
            parent = folder(names[:-1]) if len(names) > 1 else 1
            next_id[0] += 1
            fid = next_id[0]
            ids = [folders[names[:i]] for i in range(1, len(names))] + [fid]
            path_ids = "/" + "/".join(str(i) for i in ids) + "/"
            db.execute(
                "INSERT INTO FT0000 VALUES (?,?,?,?,?)", (fid, parent, 0, names[-1], path_ids)
            )
            folders[names] = fid
        return folders[names]

    albums = {t[3] for t in tracks}
    for aid in albums:
        art = b"\xff\xd8jpeg" if aid in thumbs else None
        db.execute("INSERT INTO FT000A VALUES (?,?,?,?)", (aid, art, int(art is not None), "x"))
    for n, (imp, names, name, aid) in enumerate(tracks, 1):
        db.execute("INSERT INTO FT0002 VALUES (?,?,?,?,?)", (n, imp, folder(names), aid, name))
    db.commit()
    db.close()


@pytest.fixture
def catalogue(tmp_path):
    path = tmp_path / "hdd_browse.db"
    make_catalogue(
        path,
        [
            (INTERNAL, ("Portishead", "Dummy (1994)"), "01.flac", 1),
            (INTERNAL, ("Portishead", "Dummy (1994)"), "02.flac", 1),
            (INTERNAL, ("Björk", "Post"), "01.flac", 2),  # no thumbnail
            (INTERNAL, ("Various", "Hits 1"), "01.flac", 3),  # one album, two folders
            (INTERNAL, ("Various", "Hits 2"), "01.flac", 3),
            (EXTERNAL, ("Air", "Moon Safari"), "01.flac", 4),
        ],
        thumbs={1, 3, 4},
    )
    return path


def test_folder_art_says_which_folders_show_a_cover(catalogue):
    art = hap_db.folder_art(catalogue)
    assert art[INTERNAL] == {
        "portishead/dummy (1994)": True,
        "björk/post": False,
        # The player groups "Hits" across two folders: neither can be vouched for.
        "various/hits 1": False,
        "various/hits 2": False,
    }
    assert art[EXTERNAL] == {"air/moon safari": True}


def test_match_share_picks_the_import_type_by_its_folders(catalogue):
    art = hap_db.folder_art(catalogue)
    internal = hap_db.match_share(art, ["Portishead/Dummy (1994)/01.flac", "loose.flac"])
    assert internal is art[INTERNAL]
    assert hap_db.match_share(art, ["AIR/Moon Safari/01.flac"]) is art[EXTERNAL]
    assert hap_db.match_share(art, ["Nobody/Nothing/01.flac"]) == {}


def test_a_folder_the_player_shows_with_a_cover_is_never_read(world, catalogue, monkeypatch):  # noqa: F811
    read = []
    real = hc.read_file_tags
    monkeypatch.setattr(hc, "read_file_tags", lambda p: read.append(p) or real(p))
    art = hap_db.folder_art(catalogue)
    report = core.audit_covers(
        world.cfg, world.lazy, world.cfg["maps"], finder=world.finder, player_art=art
    )
    assert report.missing == [] and read == []
    assert [a.status for a in report.albums] == ["has_art"]


def test_without_the_catalogue_the_files_are_read_as_before(world):  # noqa: F811
    report = core.audit_covers(world.cfg, world.lazy, world.cfg["maps"], finder=world.finder)
    assert [a.rel for a in report.missing] == ["Portishead/Dummy (1994)"]


def test_a_finished_check_is_remembered_for_next_time(world):  # noqa: F811
    assert core.load_cover_summary(world.cfg) is None
    core.audit_covers(world.cfg, world.lazy, world.cfg["maps"], finder=world.finder)
    data = core.load_cover_summary(world.cfg)
    assert data["have"] == 0 and data["when"]
    [row] = data["missing"]
    assert row["rel"] == "Portishead/Dummy (1994)" and row["artist"] == "Portishead"


def test_a_stopped_check_does_not_replace_the_last_one(world):  # noqa: F811
    core.audit_covers(world.cfg, world.lazy, world.cfg["maps"], finder=world.finder)
    before = core.load_cover_summary(world.cfg)
    core.audit_covers(
        world.cfg, world.lazy, world.cfg["maps"], finder=world.finder, should_cancel=lambda: True
    )
    assert core.load_cover_summary(world.cfg) == before


def test_what_the_share_reads_teach_is_saved_as_it_goes(tmp_path, monkeypatch):
    """Albums only on the player are read over the share; a check cut off after
    those reads must not lose them (the state used to be written at the very end)."""
    music = tmp_path / "music"
    music.mkdir()
    conn = FakeConn()
    from test_hap_covers import _flac

    for i in range(5):
        conn.files[f"/Only/Album {i}/01.flac"] = _flac("Only", f"Album {i}")
    remote = {p.lstrip("/"): len(d) for p, d in conn.files.items()}
    cfg = {
        "host": "1.2.3.4",
        "maps": [{"local": str(music), "share": "HAP_Internal"}],
        "_path": str(tmp_path / "hap_sync.json"),
    }
    monkeypatch.setattr(core, "get_remote", lambda *a, **k: (remote, "cache"))
    monkeypatch.setattr(core, "COVER_STATE_SAVE_EVERY", 2)
    lazy = core.LazySmb(cfg["host"])
    lazy._smb = FakeSmb(conn)
    saved_sizes = []
    real_save = core.save_cover_state

    def spy(cfg_, share, state):
        saved_sizes.append(len(state["art"]))
        real_save(cfg_, share, state)

    monkeypatch.setattr(core, "save_cover_state", spy)
    from test_hap_covers import FakeNet

    core.audit_covers(cfg, lazy, cfg["maps"], finder=FakeNet().finder(tmp_path))
    assert saved_sizes[:2] == [2, 4]  # during the reads, not only at the end
    assert len(core.load_cover_state(cfg, "HAP_Internal")["art"]) == 5


class FakeDatabase:
    """The player's `database` service: hands over `source` as its whole catalogue."""

    def __init__(self, source, fail=False):
        self.source, self.fail = source, fail

    def download_by_diff(self, serial, version):
        if self.fail:
            raise hap_db.DatabaseSyncError("asleep")
        if serial != hap_db.NO_SERIAL:
            return {"type": "none", "location": ""}
        return {"type": "all", "location": "http://player/hdd_browse.db"}

    def fetch(self, location, dest):
        dest.write_bytes(self.source.read_bytes())
        return dest.stat().st_size, 0.1


def test_player_cover_index_brings_the_catalogue_up_to_date(catalogue, monkeypatch):
    monkeypatch.setattr(hap_db, "local_state", lambda p: ("0", -1) if not p.exists() else ("7", 1))
    monkeypatch.setattr(hap_db, "check_database", lambda p: None)
    events = []
    cfg = {"host": "1.2.3.4"}
    art = REAL_PLAYER_COVER_INDEX(
        cfg, on_event=lambda k, **d: events.append(k), client=FakeDatabase(catalogue)
    )
    assert art[EXTERNAL] == {"air/moon safari": True}
    assert hap_db.cache_path("1.2.3.4").exists()
    assert events == ["covers_catalogue"]


def test_player_cover_index_falls_back_quietly(tmp_path):
    events = []
    art = REAL_PLAYER_COVER_INDEX(
        {"host": "1.2.3.4"},
        on_event=lambda k, **d: events.append(k),
        client=FakeDatabase(tmp_path / "none", fail=True),
    )
    assert art == {}
    assert events == ["covers_catalogue", "covers_catalogue_failed"]
    assert REAL_PLAYER_COVER_INDEX({"host": ""}) == {}
