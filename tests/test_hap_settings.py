"""HAP Manager's one settings file: where it lives, what it keeps, and the
silent move of HAP List's old settings into it."""

import json
from pathlib import Path

import hap_settings
import hap_sync as core


def test_the_file_lives_next_to_the_program_except_in_a_mac_app(tmp_path):
    assert hap_settings.app_dir(frozen=False) == Path(hap_settings.__file__).resolve().parent
    exe = tmp_path / "HAP Manager" / "HAPManager.exe"
    assert hap_settings.app_dir(frozen=True, platform="win32", executable=str(exe)) == exe.parent
    mac = hap_settings.app_dir(frozen=True, platform="darwin", home=tmp_path)
    assert mac == tmp_path / "Library" / "Application Support" / "HAP Manager"
    assert hap_settings.config_path(frozen=False).name == "hap_sync.json"


def test_hap_list_settings_are_migrated_once(tmp_path):
    cfg = tmp_path / "hap_sync.json"
    cfg.write_bytes(json.dumps({"host": "", "mac": "", "maps": [{"local": "D:/M"}]}).encode())
    legacy = tmp_path / "hap_list.json"
    legacy.write_bytes(
        json.dumps({"host": "192.168.1.28", "list": "liked.csv", "mode": "favorites"}).encode()
    )
    assert hap_settings.migrate(cfg)
    data = hap_settings.load(cfg)
    assert data["host"] == "192.168.1.28", "HAP List's address fills an empty one"
    assert data["maps"] == [{"local": "D:/M"}], "the music settings are untouched"
    assert hap_settings.load_spotify(cfg)["mode"] == "favorites"
    assert hap_settings.load_spotify(cfg)["catalog_mode"] == "harvest", "defaults filled in"
    assert not legacy.exists() and (tmp_path / "hap_list.json.migrated").exists()
    assert not hap_settings.migrate(cfg), "nothing left to migrate"


def test_migration_never_overrides_the_music_tabs_address(tmp_path):
    cfg = tmp_path / "hap_sync.json"
    cfg.write_bytes(json.dumps({"host": "10.0.0.5"}).encode())
    (tmp_path / "hap_list.json").write_bytes(json.dumps({"host": "10.0.0.9"}).encode())
    hap_settings.migrate(cfg)
    assert hap_settings.load(cfg)["host"] == "10.0.0.5"


def test_migration_from_nothing_creates_a_file_the_cli_can_read(tmp_path):
    cfg = tmp_path / "hap_sync.json"
    (tmp_path / "hap_list.json").write_bytes(json.dumps({"host": "10.0.0.9"}).encode())
    assert hap_settings.migrate(cfg)
    assert core.load_config_tolerant(cfg)["host"] == "10.0.0.9"
    (tmp_path / "hap_list.json").write_bytes(b"{broken")
    assert not hap_settings.migrate(cfg)


def test_each_part_keeps_the_others(tmp_path):
    cfg = tmp_path / "hap_sync.json"
    hap_settings.save_section(cfg, "spotify", {"list": "a.csv", "junk": 1})
    core.save_config(cfg, "10.0.0.9", "AA", [{"local": "D:/M", "share": "HAP_Internal"}])
    assert hap_settings.load(cfg)["spotify"]["list"] == "a.csv", "a sync save keeps the tab's"
    assert "junk" not in hap_settings.load_spotify(cfg)
    hap_settings.remember_player(cfg, "10.0.0.10")
    data = hap_settings.load(cfg)
    assert (data["host"], data["mac"]) == ("10.0.0.10", "AA"), "the MAC stays when unknown"
    assert data["maps"][0]["share"] == "HAP_Internal"
    hap_settings.remember_player(cfg, "10.0.0.11", "BB")
    assert hap_settings.load(cfg)["mac"] == "BB"
    assert hap_settings.remember_player(cfg, "  ") is None


def test_a_missing_or_broken_file_reads_as_empty(tmp_path):
    assert hap_settings.load(tmp_path / "none.json") == {}
    (tmp_path / "bad.json").write_bytes(b"[1, 2]")
    assert hap_settings.load_spotify(tmp_path / "bad.json") == hap_settings.SPOTIFY_DEFAULTS
    first = tmp_path / "new" / "hap_sync.json"
    hap_settings.remember_player(first, "10.0.0.9")
    assert core.load_config_tolerant(first)["host"] == "10.0.0.9"
