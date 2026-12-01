"""Tests for hap_radio_proxy.py: its DNS answers, the TuneIn pass-through and the https relay.

Everything runs on loopback. This test process plays the player (127.0.0.1), a small fake server
plays TuneIn and another one a station. The real ports 53 and 80 are never touched.
"""

import http.client
import socket
import struct
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import hap_client
import hap_radio_proxy as proxy_mod
import mock_hap
from hap_intercept import QTYPE_A, QTYPE_AAAA, parse_question

PLAYER = "127.0.0.1"
# The address the proxy tells the player to use. Never contacted: it only appears in answers and
# in the Host header of loopback requests. (Not a TEST-NET address: some PCs' web filters cut
# loopback connections whose Host names one.)
OUR_IP = "10.0.2.10"
UPSTREAM = "198.51.100.53"  # TEST-NET-2: never actually asked, `forward` is faked

TUNE_ANSWER = b"https://stream.example/live.mp3\nhttp://plain.example/live.aac\n"
BROWSE_ANSWER = (
    b'<?xml version="1.0"?><opml version="1"><body><outline text="Local"/></body></opml>'
)
STREAM = bytes(range(256)) * 80  # 20 kB of "audio"


@pytest.fixture(autouse=True)
def english(monkeypatch):
    monkeypatch.setattr(proxy_mod, "_LANG", "en")


@pytest.fixture
def started():
    """Start servers on daemon threads; shut every one down after the test."""
    servers = []

    def start(server):
        servers.append(server)
        # A short poll, so that shutting down at the end doesn't wait half a second per server.
        threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True).start()
        return server

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def get(port, target, host=proxy_mod.TUNEIN_HOST, headers=None):
    """One GET to the proxy on loopback, with the Host header the player would send."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    try:
        conn.request("GET", target, headers={"Host": host, **(headers or {})})
        reply = conn.getresponse()
        return reply.status, {k.lower(): v for k, v in reply.getheaders()}, reply.read()
    finally:
        conn.close()


def a_reply(query, address, *, via_cname=False):
    """A resolver's answer to `query`, optionally with a CNAME before the A record."""
    header = query[:2] + struct.pack("!HHHHH", 0x8180, 1, 2 if via_cname else 1, 0, 0)
    question = query[12:]
    a_record = struct.pack("!HHIH", QTYPE_A, 1, 60, 4) + socket.inet_aton(address)
    if not via_cname:
        return header + question + b"\xc0\x0c" + a_record
    target = b"\x03cdn\x07example\x00"
    cname = b"\xc0\x0c" + struct.pack("!HHIH", 5, 1, 60, len(target)) + target
    cname_at = 12 + len(question) + 12  # where `target` starts, for the pointer below
    pointer = struct.pack("!H", 0xC000 | cname_at)
    return header + question + cname + pointer + a_record


# ---------- looking TuneIn up ----------


def test_build_query_asks_one_question():
    query = proxy_mod.build_query("opml.radiotime.com")
    assert parse_question(query) == ("opml.radiotime.com", QTYPE_A)
    assert proxy_mod.question_end(query) == len(query)


def test_first_a_record_follows_a_cname_and_compression():
    query = proxy_mod.build_query("opml.radiotime.com")
    assert proxy_mod.first_a_record(a_reply(query, "203.0.113.7"), query) == "203.0.113.7"
    reply = a_reply(query, "203.0.113.8", via_cname=True)
    assert proxy_mod.first_a_record(reply, query) == "203.0.113.8"


def test_first_a_record_refuses_a_reply_to_another_query_or_a_broken_one():
    query = proxy_mod.build_query("opml.radiotime.com")
    other = bytes([query[0] ^ 0xFF, query[1]]) + query[2:]
    assert proxy_mod.first_a_record(a_reply(other, "203.0.113.7"), query) is None
    assert proxy_mod.first_a_record(a_reply(query, "203.0.113.7")[:-3], query) is None
    assert proxy_mod.first_a_record(b"", query) is None


def test_resolve_a_asks_the_upstream_itself(monkeypatch):
    asked = []

    def fake_forward(packet, upstream):
        asked.append(upstream)
        return a_reply(packet, "203.0.113.9")

    monkeypatch.setattr(proxy_mod, "forward_upstream", fake_forward)
    assert proxy_mod.resolve_a("opml.radiotime.com", "9.9.9.9") == "203.0.113.9"
    assert asked == ["9.9.9.9"]
    monkeypatch.setattr(proxy_mod, "forward_upstream", lambda packet, upstream: None)
    with pytest.raises(OSError):
        proxy_mod.resolve_a("opml.radiotime.com", "9.9.9.9")


# ---------- DNS ----------


def _proxy(**kwargs):
    kwargs.setdefault("forward", lambda packet: b"forwarded:" + packet)
    return proxy_mod.RadioProxy(OUR_IP, {PLAYER}, UPSTREAM, **kwargs)


def test_tunein_lookup_is_answered_with_this_machine(capsys):
    proxy = _proxy()
    query = proxy_mod.build_query("opml.radiotime.com")
    assert proxy_mod.first_a_record(proxy.answer_dns(query, PLAYER), query) == OUR_IP
    proxy.answer_dns(query, PLAYER)
    out = capsys.readouterr().out
    assert out.count("is now using this proxy") == 1, "said once, not on every lookup"


def test_tunein_ipv6_lookup_gets_no_address():
    query = proxy_mod.build_query("opml.radiotime.com", QTYPE_AAAA)
    reply = _proxy().answer_dns(query, PLAYER)
    assert reply[:2] == query[:2]
    assert struct.unpack("!H", reply[6:8])[0] == 0, "no answer records"


def test_an_edns_query_gets_a_well_formed_answer():
    # A forwarding router (--allow) adds an EDNS record after the question.
    query = proxy_mod.build_query("opml.radiotime.com")
    opt = b"\x00" + struct.pack("!HHIH", 41, 4096, 0, 0)
    edns = query[:10] + struct.pack("!H", 1) + query[12:] + opt
    assert proxy_mod.first_a_record(_proxy().answer_dns(edns, PLAYER), edns) == OUR_IP


def test_other_lookups_are_forwarded_untouched():
    query = proxy_mod.build_query("ssm1.internet.sony.tv")
    assert _proxy().answer_dns(query, PLAYER) == b"forwarded:" + query


def test_only_the_player_is_answered(capsys):
    proxy = _proxy()
    query = proxy_mod.build_query("opml.radiotime.com")
    assert proxy.answer_dns(query, "192.0.2.99") is None
    assert proxy.answer_dns(proxy_mod.build_query("example.com"), "192.0.2.99") is None
    out = capsys.readouterr().out
    assert out.count("Ignoring 192.0.2.99") == 1, "an unknown address is reported once"


def test_the_dns_server_answers_over_udp(started):
    server = started(proxy_mod.DNSServer(("127.0.0.1", 0), _proxy()))
    query = proxy_mod.build_query("opml.radiotime.com")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(10)
        sock.sendto(query, server.server_address)
        reply, _ = sock.recvfrom(512)
    assert proxy_mod.first_a_record(reply, query) == OUR_IP


# ---------- the TuneIn pass-through ----------


class FakeTuneIn(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        FakeTuneIn.seen.append((self.path, dict(self.headers)))
        if self.path.startswith("/Tune.ashx"):
            body, content_type = TUNE_ANSWER, "audio/x-mpegurl"
        elif self.path.startswith("/Browse.ashx"):
            body, content_type = BROWSE_ANSWER, "text/xml"
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def tunein(started):
    FakeTuneIn.seen = []
    return started(ThreadingHTTPServer(("127.0.0.1", 0), FakeTuneIn)).server_address[1]


@pytest.fixture
def proxy_port(started, tunein):
    proxy = _proxy(resolve=lambda host: "127.0.0.1", tunein_port=tunein)
    server = started(proxy_mod.ProxyHTTPServer(("127.0.0.1", 0), proxy))
    return server.server_address[1], proxy


def test_tune_answers_get_their_https_streams_relayed(proxy_port, capsys):
    port, proxy = proxy_port
    status, headers, body = get(port, "/Tune.ashx?id=s123&partnerId=x&formats=mp3,aac")
    assert status == 200 and headers["content-type"] == "audio/x-mpegurl"
    relayed, plain = body.decode().splitlines()
    assert relayed.startswith(f"http://{OUR_IP}/relay/")
    assert proxy.tokens.url(relayed.rsplit("/", 1)[1]) == "https://stream.example/live.mp3"
    assert plain == "http://plain.example/live.aac", "plain http plays as it is"
    path, sent = FakeTuneIn.seen[-1]
    assert path == "/Tune.ashx?id=s123&partnerId=x&formats=mp3,aac", "the query goes on untouched"
    assert sent["Host"] == "opml.radiotime.com" and sent["Accept-Encoding"] == "identity"
    assert "Station s123: https streams relayed through this machine: 1." in capsys.readouterr().out


def test_other_tunein_answers_pass_through_byte_for_byte(proxy_port):
    port, _ = proxy_port
    status, headers, body = get(port, "/Browse.ashx?c=local")
    assert (status, headers["content-type"], body) == (200, "text/xml", BROWSE_ANSWER)


def test_an_absolute_form_request_is_understood(proxy_port):
    port, _ = proxy_port
    status, _, body = get(port, "http://opml.radiotime.com/Browse.ashx", host="ignored.example")
    assert (status, body) == (200, BROWSE_ANSWER)


def test_other_hosts_are_not_proxied(proxy_port):
    port, _ = proxy_port
    assert get(port, "/Browse.ashx", host="example.com")[0] == 404
    assert len(FakeTuneIn.seen) == 0


def test_tunein_unreachable_is_a_502(started, tunein):
    def no_address(host):
        raise OSError("no route")

    server = started(proxy_mod.ProxyHTTPServer(("127.0.0.1", 0), _proxy(resolve=no_address)))
    assert get(server.server_address[1], "/Browse.ashx")[0] == 502


def test_an_unknown_client_is_refused(started, tunein):
    proxy = proxy_mod.RadioProxy(OUR_IP, {"192.0.2.99"}, UPSTREAM, resolve=lambda h: "127.0.0.1")
    server = started(proxy_mod.ProxyHTTPServer(("127.0.0.1", 0), proxy))
    assert get(server.server_address[1], "/Browse.ashx")[0] == 403
    assert len(FakeTuneIn.seen) == 0


def test_rewrite_tune_handles_escaped_json_and_entities():
    proxy = _proxy()
    body = b'{"url":"https:\\/\\/a.example\\/x?u=1&amp;v=2","alt":"http:\\/\\/b.example\\/y"}'
    new, swapped = proxy.rewrite_tune(body)
    assert swapped == 1
    token = new.decode().split("/relay/")[1].split('"')[0]
    assert proxy.tokens.url(token) == "https://a.example/x?u=1&v=2"
    assert b"http:\\/\\/b.example\\/y" in new


# ---------- the relay ----------


class FakeStation(BaseHTTPRequestHandler):
    seen: list = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        FakeStation.seen.append(dict(self.headers))
        self.send_response(200)
        self.send_header("Content-Type", "audio/aacp")
        if self.headers.get("Icy-MetaData") == "1":
            self.send_header("icy-metaint", "16000")
        self.send_header("icy-name", "Test FM")
        self.end_headers()
        self.wfile.write(STREAM)


@pytest.fixture
def station(started):
    FakeStation.seen = []
    port = started(ThreadingHTTPServer(("127.0.0.1", 0), FakeStation)).server_address[1]
    return f"http://127.0.0.1:{port}/live"


def test_a_relayed_stream_arrives_whole_with_its_icy_headers(proxy_port, station):
    port, proxy = proxy_port
    token = proxy.tokens.issue(station)
    status, headers, body = get(
        port,
        f"/relay/{token}",
        host=OUR_IP,
        headers={"Icy-MetaData": "1", "User-Agent": "NSPlayer/12.0.0"},
    )
    assert status == 200 and body == STREAM
    assert headers["content-type"] == "audio/aacp"
    assert headers["icy-metaint"] == "16000" and headers["icy-name"] == "Test FM"
    sent = {name.lower(): value for name, value in FakeStation.seen[-1].items()}
    assert sent["icy-metadata"] == "1" and sent["user-agent"] == "NSPlayer/12.0.0"


def test_only_addresses_the_proxy_handed_out_are_relayed(proxy_port, station):
    port, _ = proxy_port
    assert get(port, "/relay/not-a-token", host=OUR_IP)[0] == 404
    assert FakeStation.seen == []


def test_a_station_that_doesnt_answer_is_a_502(proxy_port):
    port, proxy = proxy_port
    with socket.socket() as probe:  # a port nothing listens on
        probe.bind(("127.0.0.1", 0))
        dead = probe.getsockname()[1]
    token = proxy.tokens.issue(f"http://127.0.0.1:{dead}/live")
    assert get(port, f"/relay/{token}", host=OUR_IP)[0] == 502


def test_relays_per_client_are_capped():
    proxy = _proxy()
    assert all(proxy.take_relay(PLAYER) for _ in range(proxy_mod.MAX_RELAYS_PER_CLIENT))
    assert not proxy.take_relay(PLAYER)
    proxy.give_relay(PLAYER)
    assert proxy.take_relay(PLAYER)


def test_tokens_are_stable_per_address_and_bounded():
    tokens = proxy_mod.RelayTokens(limit=2)
    first = tokens.issue("https://a.example/1")
    assert tokens.issue("https://a.example/1") == first, "tuning twice gives the same address"
    tokens.issue("https://a.example/2")
    tokens.issue("https://a.example/3")
    assert tokens.url(first) is None, "the oldest address is forgotten past the limit"
    assert tokens.url(tokens.issue("https://a.example/3")) == "https://a.example/3"


# ---------- start-up ----------


class FakeHAP:
    """Stands in for hap_client.HAP: browsing either goes through the proxy, or nowhere."""

    def __init__(self, ip, proxy_port=None, fail=False):
        self.ip = ip
        self.proxy_port = proxy_port
        self.fail = fail

    def system_info(self):
        if self.fail:
            raise hap_client.HAPTransportError("no answer")
        return hap_client.SystemInfo(*(["HAP-S1"] + [""] * 2 + ["0019404R"] + [""] * 7))

    def radio_browse(self, path="/"):
        if self.fail:
            raise hap_client.HAPTransportError("no answer")
        if self.proxy_port:  # what a player pointed at the proxy does
            get(self.proxy_port, "/Browse.ashx?partnerId=x")
        return []


def test_check_route_sees_the_players_request_come_through(proxy_port):
    port, proxy = proxy_port
    assert proxy_mod.check_route(proxy, FakeHAP(PLAYER, proxy_port=port), wait_sec=5) is True


def test_check_route_notices_a_player_that_goes_elsewhere(proxy_port):
    _, proxy = proxy_port
    assert proxy_mod.check_route(proxy, FakeHAP(PLAYER), wait_sec=0.2) is False
    assert proxy_mod.check_route(proxy, FakeHAP(PLAYER, fail=True), wait_sec=0.2) is None


def test_describe_player_reads_the_mock_s1(started, capsys, monkeypatch):
    monkeypatch.setattr(mock_hap, "STATE", mock_hap.DeviceState("HAP-S1"))
    port = started(mock_hap.make_server("127.0.0.1", 0)).server_address[1]
    assert proxy_mod.describe_player(hap_client.HAP("127.0.0.1", port=port, timeout=10))
    assert "The player at 127.0.0.1: HAP-S1, firmware 0019404R." in capsys.readouterr().out


def test_address_facing_picks_the_route_to_the_player():
    assert proxy_mod.address_facing("127.0.0.1") == "127.0.0.1"


def test_main_refuses_an_address_that_is_not_ipv4(capsys):
    assert proxy_mod.main(["not-an-address", "--lang", "en"]) == 2
    assert "Not an IPv4 address: not-an-address" in capsys.readouterr().out


class FakeServer:
    def serve_forever(self):
        pass

    def shutdown(self):
        pass

    def server_close(self):
        pass


def _interrupt():
    raise KeyboardInterrupt


def test_main_starts_checks_and_stops(monkeypatch, capsys):
    monkeypatch.setattr(proxy_mod, "HAP", lambda ip, timeout: FakeHAP(ip))
    monkeypatch.setattr(proxy_mod, "open_servers", lambda ip, proxy: [FakeServer(), FakeServer()])
    monkeypatch.setattr(proxy_mod, "wait_forever", _interrupt)
    monkeypatch.setattr(proxy_mod, "check_route", lambda proxy, hap: False)
    assert proxy_mod.main([PLAYER, "--listen", OUR_IP, "--lang", "en"]) == 0
    out = capsys.readouterr().out
    assert "The player at 127.0.0.1: HAP-S1, firmware 0019404R." in out
    assert f"Listening on {OUR_IP}" in out
    # Seen on a real S1: a player pointed here moments ago may still remember TuneIn's real
    # address, so an unseen request is explained, not taken as proof the setup is missing.
    assert "didn't come through this proxy" in out
    assert f"If you haven't yet, give the player {OUR_IP} as its DNS server" in out
    assert "Stopping." in out


def test_main_when_the_player_cant_be_asked(monkeypatch, capsys):
    monkeypatch.setattr(proxy_mod, "HAP", lambda ip, timeout: FakeHAP(ip))
    monkeypatch.setattr(proxy_mod, "open_servers", lambda ip, proxy: [FakeServer()])
    monkeypatch.setattr(proxy_mod, "wait_forever", _interrupt)
    monkeypatch.setattr(proxy_mod, "check_route", lambda proxy, hap: None)
    assert proxy_mod.main([PLAYER, "--listen", OUR_IP, "--lang", "en"]) == 0
    out = capsys.readouterr().out
    assert "the route couldn't be checked" in out
    assert "didn't come through this proxy" not in out


def test_main_reports_a_working_route(monkeypatch, capsys):
    monkeypatch.setattr(proxy_mod, "HAP", lambda ip, timeout: FakeHAP(ip))
    monkeypatch.setattr(proxy_mod, "open_servers", lambda ip, proxy: [FakeServer()])
    monkeypatch.setattr(proxy_mod, "wait_forever", _interrupt)
    monkeypatch.setattr(proxy_mod, "check_route", lambda proxy, hap: True)
    assert proxy_mod.main([PLAYER, "--listen", OUR_IP, "--lang", "en"]) == 0
    out = capsys.readouterr().out
    assert "reaches TuneIn through this proxy" in out
    assert "as its DNS server" not in out


def test_main_says_when_a_port_is_taken(monkeypatch, capsys):
    def taken(address, proxy):
        raise OSError("address already in use")

    monkeypatch.setattr(proxy_mod, "HAP", lambda ip, timeout: FakeHAP(ip, fail=True))
    monkeypatch.setattr(proxy_mod, "DNSServer", taken)
    assert proxy_mod.main([PLAYER, "--listen", OUR_IP, "--lang", "en"]) == 1
    out = capsys.readouterr().out
    assert "No answer from the player at 127.0.0.1" in out
    assert f"Can't listen on {OUR_IP} udp/53: address already in use" in out
