"""The LAN sweep behind the GUI's "Auto-detect" (now in discover.py, so it can
be exercised without tkinter), plus the SMB session and remote listing in
hap_sync with pysmb replaced by a fake."""

import sys
import threading
import types

import pytest

import discover
import hap_sync as core
import mock_hap

# ---------- subnet discovery ----------


@pytest.fixture(autouse=True)
def _no_privacy_probe(monkeypatch, request):
    """The macOS Local Network check opens real sockets: off, except where tested."""
    if "privacy" not in request.node.name:
        monkeypatch.setattr(discover, "local_network_blocked", lambda *a, **k: False)


def test_local_subnet_prefixes_skip_loopback_and_link_local(monkeypatch):
    monkeypatch.setattr(discover, "primary_lan_ip", lambda: "192.168.1.50")
    monkeypatch.setattr(discover, "os_interfaces", lambda: [])
    monkeypatch.setattr(
        discover.socket,
        "gethostbyname_ex",
        lambda name: (name, [], ["127.0.0.1", "169.254.3.3", "10.0.0.7", "192.168.1.50"]),
    )
    assert discover.local_subnet_prefixes() == ["192.168.1.", "10.0.0."]


def test_local_subnet_prefixes_survive_resolver_failures(monkeypatch):
    monkeypatch.setattr(discover, "primary_lan_ip", lambda: None)
    monkeypatch.setattr(discover, "os_interfaces", lambda: [])

    def boom(name):
        raise OSError("no resolver")

    monkeypatch.setattr(discover.socket, "gethostbyname_ex", boom)
    assert discover.local_subnet_prefixes() == []


def test_primary_lan_ip_is_an_address_or_none():
    ip = discover.primary_lan_ip()
    assert ip is None or ip.count(".") == 3


def test_scan_subnets_finds_the_open_port(monkeypatch):
    probed = []

    def fake_probe(host, port, timeout):
        probed.append(host)
        return host == "192.168.1.28"

    monkeypatch.setattr(discover, "tcp_port_open", fake_probe)
    progress = []
    found = discover.scan_subnets(["192.168.1."], on_progress=lambda d, t: progress.append((d, t)))
    assert found == ["192.168.1.28"]
    assert len(probed) == 254
    assert progress[-1] == (254, 254) and len(progress) > 10, "progress is reported as it goes"
    assert discover.scan_subnets([]) == []


def test_identify_confirms_a_hap_and_rejects_anything_else(monkeypatch):
    server = mock_hap.make_server("127.0.0.1", 0, quiet=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        host, port = server.server_address
        found = discover.identify(host, port)
        assert found is not None
        assert found.model == "HAP-Z1ES" and found.mac == "04:5D:4B:DE:AD:BE"
        monkeypatch.setattr(mock_hap, "system_information", lambda: {"model": "BRAVIA"})
        assert discover.identify(host, port) is None
    finally:
        server.shutdown()
        server.server_close()
    assert discover.identify("127.0.0.1", 1) is None


def test_identify_treats_an_odd_shaped_answer_as_not_a_hap(monkeypatch):
    class WeirdHAP:
        def __init__(self, ip, port=0, timeout=0):
            pass

        def system_info(self):
            raise AttributeError("'list' object has no attribute 'get'")

    monkeypatch.setattr(discover, "HAP", WeirdHAP)
    assert discover.identify("1.2.3.4") is None


def test_identify_falls_back_to_arp_for_the_mac(monkeypatch):
    class Info:
        model, mac = "HAP-S1", ""

    class FakeHAP:
        def __init__(self, ip, port=0, timeout=0):
            pass

        def system_info(self):
            return Info()

    monkeypatch.setattr(discover, "HAP", FakeHAP)
    monkeypatch.setattr(discover, "arp_mac", lambda ip: "80:56:F2:85:0E:27")
    assert discover.identify("1.2.3.4").mac == "80:56:F2:85:0E:27"


def test_arp_mac_parses_the_table(monkeypatch):
    class Done:
        stdout = "Interface: 192.168.1.50\n  192.168.1.28   80-56-f2-85-0e-27   dynamic\n"

    monkeypatch.setattr(discover.subprocess, "run", lambda *a, **k: Done())
    assert discover.arp_mac("192.168.1.28") == "80:56:F2:85:0E:27"
    Done.stdout = "No ARP Entries Found"
    assert discover.arp_mac("192.168.1.28") == ""

    def missing(*a, **k):
        raise FileNotFoundError("arp")

    monkeypatch.setattr(discover.subprocess, "run", missing)
    assert discover.arp_mac("192.168.1.28") == ""


def _fake_sweep(monkeypatch, open_hosts, rounds=None):
    """probe_hosts answering for `open_hosts`; `rounds` lists the hosts asked each round."""

    def fake(hosts, port, timeout, on_progress=None):
        if rounds is not None:
            rounds.append(list(hosts))
        if on_progress:
            on_progress(len(hosts), len(hosts))
        return [h for h in hosts if h in open_hosts]

    monkeypatch.setattr(discover, "probe_hosts", fake)


def test_find_hap_stops_at_the_first_confirmed_player(monkeypatch):
    _fake_sweep(monkeypatch, {"10.0.0.2", "10.0.0.3", "10.0.0.4"})
    asked = []

    def fake_identify(ip, port, attempts=1):
        asked.append(ip)
        return discover.FoundHap(ip, "HAP-Z1ES", "") if ip == "10.0.0.3" else None

    monkeypatch.setattr(discover, "identify", fake_identify)
    seen = []
    scan = discover.find_hap(prefixes=["10.0.0."], on_candidates=seen.append)
    assert scan.found.ip == "10.0.0.3" and scan.via == "scan" and scan.rounds == 1
    assert asked == ["10.0.0.2", "10.0.0.3"], "the fourth host is never asked"
    assert seen == [["10.0.0.2", "10.0.0.3", "10.0.0.4"]]


def test_find_hap_without_subnets_or_candidates(monkeypatch):
    monkeypatch.setattr(discover, "local_subnet_prefixes", lambda: [])
    scan = discover.find_hap()
    assert scan.prefixes == [] and scan.candidates == [] and scan.found is None
    _fake_sweep(monkeypatch, set())
    scan = discover.find_hap(prefixes=["10.0.0."])
    assert scan.candidates == [] and scan.found is None and scan.via == ""


def test_find_hap_asks_the_last_known_address_first(monkeypatch):
    rounds = []
    _fake_sweep(monkeypatch, set(), rounds)
    monkeypatch.setattr(
        discover, "check_address", lambda ip, port, timeout: discover.FoundHap(ip, "HAP-S1", "")
    )
    scan = discover.find_hap(prefixes=["10.0.0."], last_known="192.168.1.28")
    assert scan.found.ip == "192.168.1.28" and scan.via == "last"
    assert rounds == [], "no sweep when the last address still answers"


def test_find_hap_sweeps_the_old_subnet_first_when_the_last_address_moved(monkeypatch):
    rounds = []
    _fake_sweep(monkeypatch, {"192.168.1.40"}, rounds)
    monkeypatch.setattr(discover, "check_address", lambda ip, port, timeout: None)
    monkeypatch.setattr(
        discover,
        "identify",
        lambda ip, port, attempts=1: discover.FoundHap(ip, "HAP-Z1ES", ""),
    )
    scan = discover.find_hap(prefixes=["10.0.0.", "192.168.1."], last_known="192.168.1.28")
    assert scan.prefixes == ["192.168.1.", "10.0.0."]
    assert rounds[0][0] == "192.168.1.1"
    assert scan.found.ip == "192.168.1.40" and scan.via == "scan"


def test_find_hap_retries_only_the_silent_hosts(monkeypatch):
    rounds = []
    answers = iter([["10.0.0.5"], ["10.0.0.9"]])

    def fake(hosts, port, timeout, on_progress=None):
        rounds.append(list(hosts))
        return next(answers)

    monkeypatch.setattr(discover, "probe_hosts", fake)
    monkeypatch.setattr(
        discover,
        "identify",
        lambda ip, port, attempts=1: (
            discover.FoundHap(ip, "HAP-Z1ES", "") if ip == "10.0.0.9" else None
        ),
    )
    scan = discover.find_hap(prefixes=["10.0.0."])
    assert scan.found.ip == "10.0.0.9" and scan.rounds == 2
    assert len(rounds[0]) == 254 and len(rounds[1]) == 253
    assert "10.0.0.5" not in rounds[1]


def test_find_hap_gives_up_after_the_retry_round(monkeypatch):
    rounds = []
    _fake_sweep(monkeypatch, set(), rounds)
    scan = discover.find_hap(prefixes=["10.0.0."], retries=1)
    assert scan.found is None and scan.rounds == 2 and len(rounds) == 2
    rounds.clear()
    discover.find_hap(prefixes=["10.0.0."], retries=0)
    assert len(rounds) == 1


def test_check_address_probes_twice_then_identifies(monkeypatch):
    probes = []

    def probe(host, port, timeout):
        probes.append(timeout)
        return len(probes) == 2  # silent once, then answers

    monkeypatch.setattr(discover, "tcp_port_open", probe)
    monkeypatch.setattr(
        discover, "identify", lambda ip, port, attempts=1: discover.FoundHap(ip, "HAP-S1", "")
    )
    assert discover.check_address(" 10.0.0.7 ", timeout=1.5).ip == "10.0.0.7"
    assert probes == [1.5, 3.0], "the second probe waits longer"
    probes.clear()
    monkeypatch.setattr(discover, "tcp_port_open", lambda *a: False)
    assert discover.check_address("10.0.0.7") is None
    assert discover.check_address("") is None


def test_identify_retries_a_late_answer_but_not_a_wrong_device(monkeypatch):
    calls = []

    class Info:
        model, mac = "HAP-Z1ES", "04:5d:4b:de:ad:be"

    class FlakyHAP:
        def __init__(self, ip, port=0, timeout=0):
            calls.append(timeout)

        def system_info(self):
            if len(calls) == 1:
                raise discover.HAPTransportError("timed out")
            return Info()

    monkeypatch.setattr(discover, "HAP", FlakyHAP)
    monkeypatch.setattr(discover.time, "sleep", lambda s: None)
    assert discover.identify("1.2.3.4", attempts=2).model == "HAP-Z1ES"
    assert len(calls) == 2
    calls.clear()
    assert discover.identify("1.2.3.4", attempts=1) is None, "one attempt, one failure"


# ---------- interfaces: which subnets are worth sweeping ----------

IPCONFIG_EN = """
Windows IP Configuration

Wireless LAN adapter Wi-Fi:

   Connection-specific DNS Suffix  . : home
   Link-local IPv6 Address . . . . . : fe80::1c2b:3a4d:5e6f:7081%12
   IPv4 Address. . . . . . . . . . . : 192.168.1.100
   Subnet Mask . . . . . . . . . . . : 255.255.255.0
   Default Gateway . . . . . . . . . : fe80::1%12
                                       192.168.1.1

Unknown adapter Tailscale:

   IPv4 Address. . . . . . . . . . . : 100.110.182.6
   Subnet Mask . . . . . . . . . . . : 255.255.255.255
   Default Gateway . . . . . . . . . :

Ethernet adapter Ethernet 3:

   Autoconfiguration IPv4 Address. . : 169.254.77.12
   Subnet Mask . . . . . . . . . . . : 255.255.0.0
   Default Gateway . . . . . . . . . :
"""

IPCONFIG_FR = """
Carte réseau sans fil Wi-Fi :

   Adresse IPv4. . . . . . . . . . . . . .: 192.168.1.100(préféré)
   Masque de sous-réseau. . . . . . . . . : 255.255.255.0
   Passerelle par défaut. . . . . . . . . : 192.168.1.1
"""

IFCONFIG_MAC = """
lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384
	inet 127.0.0.1 netmask 0xff000000
en0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500
	inet 192.168.1.14 netmask 0xffffff00 broadcast 192.168.1.255
utun4: flags=8051<UP,POINTOPOINT,RUNNING,MULTICAST> mtu 1280
	inet 100.84.252.12 --> 100.84.252.12 netmask 0xffffffff
"""

IP_ADDR_LINUX = """
2: eth0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500
    inet 10.1.2.3/16 brd 10.1.255.255 scope global eth0
"""


def test_parse_interfaces_reads_ipconfig_in_any_language():
    assert discover.parse_interfaces(IPCONFIG_EN) == [
        ("192.168.1.100", 24),
        ("100.110.182.6", 32),
        ("169.254.77.12", 16),
    ]
    assert discover.parse_interfaces(IPCONFIG_FR) == [("192.168.1.100", 24)]


def test_parse_interfaces_reads_ifconfig_and_ip_addr():
    assert discover.parse_interfaces(IFCONFIG_MAC) == [
        ("127.0.0.1", 8),
        ("192.168.1.14", 24),
        ("100.84.252.12", 32),
    ]
    assert discover.parse_interfaces(IP_ADDR_LINUX) == [("10.1.2.3", 16)]
    assert discover.parse_interfaces("") == []


def test_the_owners_pc_sweeps_only_its_real_network(monkeypatch):
    """Wi-Fi, Tailscale /32 and link-local adapters: only the Wi-Fi /24 is swept."""
    monkeypatch.setattr(discover, "primary_lan_ip", lambda: "192.168.1.100")
    monkeypatch.setattr(discover, "os_interfaces", lambda: discover.parse_interfaces(IPCONFIG_EN))
    monkeypatch.setattr(
        discover.socket,
        "gethostbyname_ex",
        lambda name: (name, [], ["100.110.182.6", "169.254.77.12", "192.168.1.100"]),
    )
    assert discover.local_subnet_prefixes() == ["192.168.1."]


def test_vpn_ranges_are_kept_when_they_are_all_there_is(monkeypatch):
    monkeypatch.setattr(discover, "primary_lan_ip", lambda: "100.70.1.2")
    monkeypatch.setattr(discover, "os_interfaces", lambda: [])
    monkeypatch.setattr(discover.socket, "gethostbyname_ex", lambda name: (name, [], []))
    assert discover.local_subnet_prefixes() == ["100.70.1."]


def test_private_networks_come_first(monkeypatch):
    monkeypatch.setattr(discover, "primary_lan_ip", lambda: None)
    monkeypatch.setattr(
        discover, "os_interfaces", lambda: [("85.1.2.3", 24), ("10.0.0.7", 24), ("172.20.1.1", 16)]
    )
    monkeypatch.setattr(discover.socket, "gethostbyname_ex", lambda name: (name, [], []))
    assert discover.local_subnet_prefixes() == ["10.0.0.", "172.20.1.", "85.1.2."]


def test_os_interfaces_survives_a_missing_tool(monkeypatch):
    def missing(*a, **k):
        raise FileNotFoundError("ifconfig")

    monkeypatch.setattr(discover.subprocess, "run", missing)
    assert discover.os_interfaces() == []


def test_privacy_block_is_told_from_a_missing_host(monkeypatch):
    results = iter([])

    class FakeSocket:
        def __init__(self, *a):
            pass

        def settimeout(self, t):
            pass

        def connect_ex(self, addr):
            return next(results)

        def close(self):
            pass

    monkeypatch.setattr(discover.socket, "socket", FakeSocket)
    unreachable = discover.errno.EHOSTUNREACH
    results = iter([unreachable, unreachable, unreachable])
    assert discover.local_network_blocked("192.168.1.", platform="darwin")
    results = iter([discover.errno.ETIMEDOUT, unreachable, 0])
    assert not discover.local_network_blocked("192.168.1.", platform="darwin")
    assert not discover.local_network_blocked("192.168.1.", platform="win32")
    assert not discover.local_network_blocked("", platform="darwin")


def test_a_failed_sweep_reports_the_privacy_block(monkeypatch):
    _fake_sweep(monkeypatch, set())
    monkeypatch.setattr(discover, "local_network_blocked", lambda prefix, port: True)
    assert discover.find_hap(prefixes=["10.0.0."], retries=0).blocked


def test_mask_bits():
    assert discover._mask_bits("255.255.255.0") == 24
    assert discover._mask_bits("0xffffff00") == 24
    assert discover._mask_bits("255.0.255.0") is None
    assert discover._mask_bits("nonsense") is None


# ---------- hap_sync's SMB session, with pysmb faked ----------


class Entry:
    def __init__(self, name, is_dir, size=1):
        self.filename, self.isDirectory, self.file_size = name, is_dir, size


class FakeConnection:
    """A pysmb SMBConnection whose behaviour the test chooses via class attributes."""

    connect_on = {139}
    fail_paths: set = set()
    tree = {
        "/": [Entry(".", True), Entry("..", True), Entry("Artist", True)],
        "/Artist": [Entry("Album", True), Entry("loose.flac", False, 7)],
        "/Artist/Album": [Entry("01.flac", False, 10), Entry("cover.jpg", False, 2)],
    }
    instances: list = []

    def __init__(self, user, pwd, client, server, use_ntlm_v2=False, is_direct_tcp=False):
        self.direct = is_direct_tcp
        self.closed = False
        FakeConnection.instances.append(self)

    def connect(self, host, port, timeout=0):
        return port in self.connect_on

    def listPath(self, share, path):  # pysmb's spelling
        if path in self.fail_paths:
            raise OSError("desynced")
        return self.tree[path]

    def close(self):
        self.closed = True


@pytest.fixture
def fake_pysmb(monkeypatch):
    mod = types.ModuleType("smb.SMBConnection")
    mod.SMBConnection = FakeConnection
    pkg = types.ModuleType("smb")
    pkg.SMBConnection = mod
    monkeypatch.setitem(sys.modules, "smb", pkg)
    monkeypatch.setitem(sys.modules, "smb.SMBConnection", mod)
    FakeConnection.instances = []
    FakeConnection.connect_on = {139}
    FakeConnection.fail_paths = set()
    return FakeConnection


def test_smb_prefers_netbios_then_direct_tcp(fake_pysmb):
    smb = core.Smb("1.2.3.4")
    assert smb.conn is not None and smb.conn.direct is False, "139 first"
    fake_pysmb.connect_on = {445}
    smb.reconnect()
    assert smb.conn.direct is True and fake_pysmb.instances[0].closed
    smb.close()
    assert smb.conn is None
    smb.close()  # idempotent


def test_smb_reports_a_host_that_answers_on_neither_port(fake_pysmb):
    fake_pysmb.connect_on = set()
    with pytest.raises(core.SmbError, match=r"SMB connection to 1\.2\.3\.4 failed"):
        core.Smb("1.2.3.4")


def test_remote_index_walks_the_share(fake_pysmb):
    smb = core.Smb("1.2.3.4")
    progress = []
    index, skipped = core.remote_index(smb, "HAP_Internal", on_progress=progress.append)
    assert index == {
        "Artist/loose.flac": 7,
        "Artist/Album/01.flac": 10,
        "Artist/Album/cover.jpg": 2,
    }
    assert skipped == 0 and progress == [3]


def test_remote_index_reconnects_then_skips_an_unreadable_folder(fake_pysmb):
    smb = core.Smb("1.2.3.4")
    fake_pysmb.fail_paths = {"/Artist/Album"}
    index, skipped = core.remote_index(smb, "HAP_Internal")
    assert index == {"Artist/loose.flac": 7}
    assert skipped == 1
    assert len(fake_pysmb.instances) >= 2, "a failed listing reopens the session"


def test_ensure_dirs_creates_each_parent_once(fake_pysmb):
    created = []
    smb = core.Smb("1.2.3.4")
    smb.conn.createDirectory = lambda share, path: created.append(path)
    made: set = set()
    core.ensure_dirs(smb, "HAP_Internal", "A/B/c.flac", made)
    core.ensure_dirs(smb, "HAP_Internal", "A/B/d.flac", made)
    assert created == ["/A", "/A/B"]


def test_get_remote_scans_live_and_caches(fake_pysmb, tmp_path):
    cfg = {"host": "1.2.3.4", "_path": str(tmp_path / "hap_sync.json")}

    def run(refresh):
        # One LazySmb per run: within a run, a share is indexed once (see LazySmb.remotes).
        lazy = core.LazySmb("1.2.3.4")
        try:
            return core.get_remote(cfg, lazy, "HAP_Internal", refresh=refresh)
        finally:
            lazy.close()

    index, source = run(refresh=False)
    assert source.startswith("live scan, 3 files")
    assert core.load_cache(cfg, "HAP_Internal")["files"] == index
    _, source = run(refresh=False)
    assert source.startswith("cache ")
    fake_pysmb.fail_paths = {"/Artist"}
    _, source = run(refresh=True)
    assert "1 dirs unreadable" in source


def test_cli_list_and_refresh_commands(fake_pysmb, tmp_path, capsys):
    import json

    cfg = tmp_path / "hap_sync.json"
    cfg.write_text(
        json.dumps({"host": "1.2.3.4", "maps": [{"local": str(tmp_path), "share": "HAP_Internal"}]})
    )
    assert core.main(["--config", str(cfg), "refresh"]) == 0
    assert "HAP_Internal: live scan, 3 files  -> cached" in capsys.readouterr().out
    assert core.main(["--config", str(cfg), "list", "HAP_Internal"]) == 0
    out = capsys.readouterr().out
    assert "3 files on HAP_Internal" in out and "Artist/Album/01.flac" in out
    # --only names a share no map feeds: nothing to refresh, and nothing claimed.
    assert core.main(["--config", str(cfg), "refresh", "--only", "HAP_External"]) == 0
    assert capsys.readouterr().out.strip() == ""


def test_cli_sync_transfers_through_the_fake_session(fake_pysmb, tmp_path, capsys):
    import json

    music = tmp_path / "music" / "Artist" / "Album"
    music.mkdir(parents=True)
    (music / "02.flac").write_bytes(b"new audio")
    (music / "01.flac").write_bytes(b"0123456789")  # same size as on the share
    cfg = tmp_path / "hap_sync.json"
    cfg.write_text(
        json.dumps(
            {
                "host": "1.2.3.4",
                "maps": [{"local": str(tmp_path / "music"), "share": "HAP_Internal"}],
            }
        )
    )
    stored = []
    fake_pysmb.createDirectory = lambda self, share, path: None
    fake_pysmb.storeFile = lambda self, share, path, fp: stored.append((share, path, fp.read()))
    assert core.main(["--config", str(cfg), "sync"]) == 0
    out = capsys.readouterr().out
    assert stored == [("HAP_Internal", "/Artist/Album/02.flac", b"new audio")]
    assert "Done: 1 transferred, 0 failed" in out
    cached = core.load_cache({"host": "1.2.3.4", "_path": str(cfg)}, "HAP_Internal")
    assert cached["files"]["Artist/Album/02.flac"] == 9
    assert core.main(["--config", str(cfg), "sync"]) == 0
    assert "already in sync" in capsys.readouterr().out


def test_cli_check_uses_smb_doctor(fake_pysmb, tmp_path, capsys, monkeypatch):
    import json

    import smb_doctor

    cfg = tmp_path / "hap_sync.json"
    cfg.write_text(
        json.dumps({"host": "1.2.3.4", "maps": [{"local": str(tmp_path), "share": "HAP_Internal"}]})
    )
    monkeypatch.setattr(
        smb_doctor,
        "diagnose",
        lambda host: [
            smb_doctor.Finding("pysmb", "transfer", smb_doctor.OK),
            smb_doctor.Finding(
                "signing", "signing", smb_doctor.PROBLEM, fix_cmd="Set-X", needs_admin=True
            ),
        ],
    )
    monkeypatch.setattr(core, "tcp_port_open", lambda host, port, timeout=3.0: True)
    assert core.main(["--config", str(cfg), "check"]) == 0
    out = capsys.readouterr().out
    assert "Transfer (this tool): WORKS" in out and "admin required" in out
    assert "✓ ScalarWebAPI" in out
    monkeypatch.setattr(smb_doctor, "apply_fixes", lambda findings, on_log=None: (True, "done"))
    assert core.main(["--config", str(cfg), "check", "--fix"]) == 0
    assert "done" in capsys.readouterr().out
