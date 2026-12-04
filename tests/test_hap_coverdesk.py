"""hap_coverdesk: the cover editor's session, over the same fake share and fake
MusicBrainz as test_hap_sync_covers. No network, no player."""

import io
import json
from pathlib import Path

import hap_coverdesk
import pytest
from test_hap_covers import JPEG, FakeNet, _flac, _group
from test_hap_sync_covers import SHARE, FakeConn, FakeSmb

import hap_covers as hc
import hap_sync as core


@pytest.fixture
def desk(tmp_path, monkeypatch):
    music = tmp_path / "music"
    tracks = {}
    for artist, album in (("Portishead", "Dummy"), ("Nobody", "Nothing")):
        folder = music / artist / album
        folder.mkdir(parents=True)
        data = _flac(artist, album)
        (folder / "01.flac").write_bytes(data)
        tracks[f"/{artist}/{album}/01.flac"] = data
    conn = FakeConn(tracks)
    config = tmp_path / "hap_sync.json"
    config.write_text(
        json.dumps({"host": "1.2.3.4", "maps": [{"local": str(music), "share": SHARE}]})
    )
    remote = {p.lstrip("/"): len(d) for p, d in conn.files.items()}
    monkeypatch.setattr(core, "get_remote", lambda *a, **k: (remote, "cache"))

    class Lazy(core.LazySmb):
        def __init__(self, host):
            super().__init__(host)
            self._smb = FakeSmb(conn)

    monkeypatch.setattr(core, "LazySmb", Lazy)
    net = FakeNet(
        groups=[_group("rg-1", "Dummy", "Portishead"), _group("rg-2", "Third", "Portishead")]
    )
    d = hap_coverdesk.CoverDesk(config)
    d.finder_factory = lambda cache: net.finder(tmp_path)
    d.conn, d.net, d.music = conn, net, music
    return d


def checked(desk):
    desk.start_check()
    assert hap_coverdesk.wait_idle(desk)
    return desk.snapshot()


def test_the_check_lists_each_album_with_what_was_found(desk):
    snap = checked(desk)
    assert snap["available"] and snap["checked"] and snap["counts"]["missing"] == 2
    by_album = {a["album"]: a for a in snap["items"]}
    dummy = by_album["Dummy"]
    assert dummy["status"] == "found" and dummy["ticked"] and dummy["applicable"]
    assert dummy["thumb"] == hc.CAA_THUMB_URL.format(id="rg-1")
    assert dummy["formats"] == ["flac"] and dummy["local"]
    assert not by_album["Nothing"]["applicable"], "MusicBrainz found nothing like it"
    assert desk.conn.stored == [], "a check writes nothing"


def test_one_job_at_a_time_and_a_config_is_needed(desk, tmp_path):
    desk.job = "check"
    with pytest.raises(hap_coverdesk.DeskError, match="busy"):
        desk.start_check()
    desk.job = ""
    empty = hap_coverdesk.CoverDesk(tmp_path / "none.json")
    assert empty.availability() == (False, "no_host")
    with pytest.raises(hap_coverdesk.DeskError, match="no_host"):
        empty.start_check()
    (tmp_path / "host.json").write_text(json.dumps({"host": "1.2.3.4", "maps": []}))
    assert hap_coverdesk.CoverDesk(tmp_path / "host.json").availability() == (False, "no_maps")


def test_other_choices_and_choosing_one(desk):
    snap = checked(desk)
    nothing = next(a for a in snap["items"] if a["album"] == "Nothing")
    found = desk.candidates(nothing["id"])
    assert [c["group"] for c in found] == ["rg-1", "rg-2"]
    assert found[0]["thumb"].endswith("/rg-1/front-250") and found[0]["artist"] == "Portishead"
    assert [c["group"] for c in desk.candidates(nothing["id"], "free words")] == ["rg-1", "rg-2"]
    desk.choose(nothing["id"], "rg-2", "Portishead — Third")
    item = desk.snapshot()["items"][nothing["id"]]
    assert item["status"] == "found" and item["applicable"] and item["group"] == "rg-2"
    desk.net.index = "404"
    with pytest.raises(hap_coverdesk.DeskError, match="no_art"):
        desk.choose(nothing["id"], "rg-9")
    with pytest.raises(hap_coverdesk.DeskError, match="unknown"):
        desk.candidates(99)


def test_your_own_image(desk):
    snap = checked(desk)
    nothing = next(a for a in snap["items"] if a["album"] == "Nothing")
    with pytest.raises(hap_coverdesk.DeskError, match="not_jpeg"):
        desk.set_custom(nothing["id"], b"GIF89a")
    desk.set_custom(nothing["id"], JPEG)
    item = desk.snapshot()["items"][nothing["id"]]
    assert item["status"] == "custom" and item["applicable"] and item["ticked"]
    assert item["thumb"].startswith("/api/covers/image?id=")
    assert desk.image(nothing["id"]) == JPEG


def test_apply_puts_the_chosen_covers_on_the_player(desk):
    snap = checked(desk)
    ids = {a["album"]: a["id"] for a in snap["items"]}
    desk.set_custom(ids["Nothing"], JPEG)
    with pytest.raises(hap_coverdesk.DeskError, match="where"):
        desk.start_apply(list(ids.values()), "moon")
    assert desk.start_apply(list(ids.values()), "player") == 2
    assert hap_coverdesk.wait_idle(desk)
    after = desk.snapshot()
    assert after["outcome"]["albums"] == 2 and after["outcome"]["failed"] == 0
    assert {a["applied"] for a in after["items"]} == {"done"}
    for path in ("/Portishead/Dummy/01.flac", "/Nobody/Nothing/01.flac"):
        data = desk.conn.files[path]
        assert hc.read_tags(io.BytesIO(data), "x.flac", len(data)).picture, path
    assert (desk.music / "Nobody" / "Nothing" / "01.flac").read_bytes() == _flac(
        "Nobody", "Nothing"
    )
    with pytest.raises(hap_coverdesk.DeskError, match="nothing"):
        desk.start_apply([99], "player")


def test_adopting_hap_managers_report(desk):
    lazy = core.LazySmb("1.2.3.4")
    cfg = desk.config()
    report = core.audit_covers(cfg, lazy, desk.maps(cfg), finder=desk.net.finder(desk.music.parent))
    desk.adopt(report)
    snap = desk.snapshot()
    assert snap["checked"] and len(snap["items"]) == 2 and snap["counts"]["missing"] == 2


def test_where_is_asked_once_and_kept_with_the_settings(desk):
    snap = checked(desk)
    assert snap["where"] == ""  # never answered: the page asks before applying
    with pytest.raises(hap_coverdesk.DeskError, match="where"):
        desk.set_where("moon")
    desk.set_where("files")
    assert desk.snapshot()["where"] == "files"
    saved = json.loads(desk.config_path.read_text())
    assert saved["covers_apply"] == "files" and saved[core.COVERS_CHOSEN_KEY] is True
    assert saved["host"] == "1.2.3.4", "the rest of the settings is kept"


def test_apply_says_which_files_changed_and_where(desk):
    snap = checked(desk)
    ids = {a["album"]: a["id"] for a in snap["items"]}
    desk.set_custom(ids["Nothing"], JPEG)
    assert desk.start_apply([ids["Nothing"]], "files", "fr") == 1
    assert hap_coverdesk.wait_idle(desk)
    out = desk.snapshot()["outcome"]
    assert core.covers_choice(desk.config_path) == "files", "applying is an answer too"
    lines = out["lines"]
    assert lines[0].startswith("Terminé : 1 album(s), 1 fichier(s)")
    assert lines[1] == f"1 fichier(s) modifié(s) dans votre musique : {desk.music}"
    listing = next(ln for ln in lines if "liste complète" in ln).split(" : ", 1)[1]
    assert lines[-1].startswith("Cliquez sur Synchroniser"), "files: the sync sends them on"
    text = Path(listing).read_text(encoding="utf-8").splitlines()
    assert text[0] == "Vos fichiers"
    assert text[1] == str(desk.music / "Nobody" / "Nothing" / "01.flac")
    # In your files only: the player's copy is untouched.
    data = desk.conn.files["/Nobody/Nothing/01.flac"]
    assert not hc.read_tags(io.BytesIO(data), "x.flac", len(data)).picture


def test_change_lines_on_the_player(tmp_path):
    cfg = {"host": "1.2.3.4", "maps": [], "_path": str(tmp_path / "hap_sync.json")}
    r = core.CoverApplyResult(1, 2, 0, "", [("player", f"{SHARE}/A/01.flac")] * 2)
    lines = hap_coverdesk.change_lines(cfg, r, "en")
    assert f"2 file(s) changed on the HAP: {SHARE}" in lines
    listing = next(ln for ln in lines if "full list" in ln).split(": ", 1)[1]
    assert Path(listing).read_text(encoding="utf-8").startswith("On the HAP (//1.2.3.4/)\n")
    none = core.CoverApplyResult(0, 0, 0, "", [])
    assert "No file was changed." in hap_coverdesk.change_lines(cfg, none, "en")
