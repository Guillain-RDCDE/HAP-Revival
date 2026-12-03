"""HAP Manager's entry point: --selftest (no window, nothing written to the
player) and the arguments the window takes."""

import hap_manager

import discover
import hap_settings


def _no_network(monkeypatch, scan):
    seen = {}

    def find_hap(prefixes=None, last_known="", **kw):
        seen["last_known"] = last_known
        return scan

    monkeypatch.setattr(discover, "local_subnet_prefixes", lambda: ["192.168.1."])
    monkeypatch.setattr(discover, "find_hap", find_hap)
    return seen


def test_selftest_reports_the_player_and_writes_the_file(monkeypatch, tmp_path, capsys):
    cfg = tmp_path / "hap_sync.json"
    hap_settings.remember_player(cfg, "192.168.1.28")
    monkeypatch.setattr(hap_settings, "config_path", lambda **kw: cfg)
    found = discover.FoundHap("192.168.1.28", "HAP-Z1ES", "80:56:F2:85:0E:27")
    seen = _no_network(monkeypatch, discover.LanScan(["192.168.1."], [], found, "last"))
    monkeypatch.setattr(hap_manager, "program_checks", lambda: [("translations", True, "x")])
    assert hap_manager.selftest() == 0
    assert seen["last_known"] == "192.168.1.28", "the saved address is tried first"
    out = capsys.readouterr().out
    assert "player: HAP-Z1ES at 192.168.1.28, MAC 80:56:F2:85:0E:27" in out
    assert "the saved address" in out and "192.168.1.0/24" in out
    assert (tmp_path / hap_manager.SELFTEST_FILE).read_text(encoding="utf-8") in out


def test_selftest_without_a_player_or_with_a_broken_bundle(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(hap_settings, "config_path", lambda **kw: tmp_path / "hap_sync.json")
    seen = _no_network(monkeypatch, discover.LanScan(["192.168.1."], ["192.168.1.5"], None))
    monkeypatch.setattr(hap_manager, "program_checks", lambda: [])
    assert hap_manager.selftest(use_last=False) == 1
    assert seen["last_known"] == ""
    assert "NOT FOUND" in capsys.readouterr().out
    _no_network(monkeypatch, discover.LanScan(["192.168.1."], [], None, blocked=True))
    hap_manager.selftest()
    assert "blocking local network" in capsys.readouterr().out
    monkeypatch.setattr(hap_manager, "program_checks", lambda: [("web remote files", False, "")])
    assert hap_manager.selftest(host="10.0.0.1") == 2


def test_the_program_checks_find_everything_in_a_source_tree():
    checks = {what: ok for what, ok, _detail in hap_manager.program_checks()}
    assert checks["translations"] and checks["web remote files"]


def test_main_runs_the_selftest_without_tk(monkeypatch):
    calls = []
    monkeypatch.setattr(
        hap_manager, "selftest", lambda host, use_last=True: calls.append((host, use_last)) or 0
    )
    assert hap_manager.main(["--selftest", "--host", "10.0.0.9", "--no-last", "-psn_0_42"]) == 0
    assert calls == [("10.0.0.9", False)]
