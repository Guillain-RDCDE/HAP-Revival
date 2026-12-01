#!/usr/bin/env python3
"""
hap_radio_proxy.py — bring the HAP's https radio stations back, from another machine on your LAN.

The player still finds its stations through TuneIn's public API at `opml.radiotime.com`, in plain
HTTP. What broke is the streams: most stations now stream over https, and the player's 2019-era
certificate store and TLS stack can no longer open many of them
(docs/18-community-findings.md). This tool mends that from any machine that stays on:

  DNS   (udp/53)  Answers `opml.radiotime.com` with this machine's address, and forwards every
                  other lookup to a real resolver, unchanged.
  HTTP  (tcp/80)  Passes the player's TuneIn requests on to the real `opml.radiotime.com`, and
                  rewrites the https stream addresses in each `Tune.ashx` answer into plain-http
                  addresses on this machine. `/relay/<token>` then opens the https stream here,
                  with a modern TLS stack, and passes it on to the player as plain http.

Only the player is answered (plus any address given with --allow), and a relay token maps only an
address this tool handed out itself, so it is neither an open resolver nor an open relay.

It does not bring back the radio entry in the player's own menu: since 30 November 2026 Sony's list
of music services is empty. Browse and play with `hap_client.py radio-browse` / `play-station`,
or with the player's own `HAP_app.html`.

Point only the player at it: give the player this machine's address as its DNS server, in its
DHCP reservation on your router or in the player's own network settings, then switch the player
off and on again. docs/22-keep-radio-working.md has the steps, and how to undo them.

Usage:
    python tools/hap_radio_proxy.py <hap-ip>
    python tools/hap_radio_proxy.py <hap-ip> --listen 192.168.1.20 --upstream 192.168.1.1

Stdlib only. Ports udp/53 and tcp/80 must be free on this machine and open in its firewall; on
Linux, ports below 1024 need root.
"""

from __future__ import annotations

import argparse
import contextlib
import http.client
import ipaddress
import re
import secrets
import socket
import socketserver
import struct
import sys
import threading
import time
import urllib.parse
from collections import OrderedDict
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.request import Request

import hap_update

from hap_client import HAP, HAPError
from hap_common import force_utf8_stdio, http_open
from hap_intercept import (
    DNS_PORT,
    HTTP_PORT,
    QTYPE_A,
    build_a_answer,
    build_empty_answer,
    forward_upstream,
    parse_question,
)

try:  # local sibling module; keep the tool importable even if it's absent
    import i18n
except ImportError:  # pragma: no cover
    i18n = None  # type: ignore[assignment]

TUNEIN_HOST = "opml.radiotime.com"
RELAY_PATH = "/relay/"
USER_AGENT = f"HAP-Revival/{hap_update.VERSION} radio proxy"

#: How long TuneIn, and a station being relayed, may keep us waiting.
UPSTREAM_TIMEOUT_SEC = 15
#: How long the player may take to answer the start-up questions.
PLAYER_TIMEOUT_SEC = 10
#: TuneIn's address is looked up again after this long.
TUNEIN_ADDRESS_TTL_SEC = 300
#: A Browse or Tune answer is a few kilobytes. Anything bigger is not TuneIn.
MAX_ANSWER_BYTES = 1 << 20
RELAY_CHUNK_BYTES = 16384
#: Stream addresses kept for the relay. A station has one to four.
MAX_TOKENS = 512
#: Streams relayed to one client at once. The player opens two per station (a short probe, then
#: the real connection), so four leaves room for a change of station.
MAX_RELAYS_PER_CLIENT = 4
#: Unknown addresses remembered (and reported once each).
MAX_REFUSED = 256

#: The player's own request headers that are not passed on to TuneIn.
HOP_HEADERS = frozenset(
    {"host", "connection", "proxy-connection", "keep-alive", "accept-encoding", "te", "upgrade"}
)
#: The stream's reply headers the player reads: its codec, and the ICY song titles.
STREAM_HEADERS = (
    "Content-Type",
    "icy-metaint",
    "icy-name",
    "icy-genre",
    "icy-br",
    "icy-description",
    "icy-url",
)
#: A stream address in a Tune.ashx answer: M3U lines, or JSON with escaped slashes.
STREAM_URL_RE = re.compile(rb"https?:(?://|\\/\\/)[^\s\"'<>]+")

# Active output language, resolved once in main(); None until then.
_LANG: str | None = None
_OUT = threading.Lock()


def _t(key: str, **kwargs: object) -> str:
    """Translate one line. Degrades to the key if i18n.py is unavailable."""
    if i18n is None:
        return key
    return i18n.t(key, _LANG, **kwargs)


def say(key: str, **kwargs: object) -> None:
    """A line for the owner, in their language."""
    with _OUT:
        print(_t(key, **kwargs), flush=True)


def debug(message: str) -> None:
    """A detail for whoever is debugging: English, on stderr."""
    with _OUT:
        print(message, file=sys.stderr, flush=True)


# ---------------------------------------------------------------------------
# Looking TuneIn up, without ever asking ourselves
# ---------------------------------------------------------------------------


def build_query(name: str, qtype: int = QTYPE_A) -> bytes:
    """A recursive DNS query for one name."""
    labels = [label for label in name.split(".") if label]
    qname = b"".join(bytes([len(label)]) + label.encode("ascii") for label in labels) + b"\x00"
    header = secrets.token_bytes(2) + struct.pack("!HHHHH", 0x0100, 1, 0, 0, 0)
    return header + qname + struct.pack("!HH", qtype, 1)


def _skip_name(packet: bytes, offset: int) -> int:
    """The offset just past a name, compressed or not."""
    while offset < len(packet):
        length = packet[offset]
        if length & 0xC0 == 0xC0:
            return offset + 2
        if length == 0:
            return offset + 1
        offset += 1 + length
    raise ValueError("truncated name")


def question_end(packet: bytes) -> int:
    """Where a query's question ends. An answer repeats the question and nothing after it: an
    EDNS record that a forwarding router adds must not be copied into the reply."""
    return _skip_name(packet, 12) + 4


def first_a_record(reply: bytes, query: bytes) -> str | None:
    """The first IPv4 address in `reply`, if it answers `query` (same id); otherwise None."""
    if len(reply) < 12 or reply[:2] != query[:2]:
        return None
    questions, answers = struct.unpack("!HH", reply[4:8])
    try:
        offset = 12
        for _ in range(questions):
            offset = _skip_name(reply, offset) + 4
        for _ in range(answers):
            offset = _skip_name(reply, offset)
            rtype, _klass, _ttl, length = struct.unpack("!HHIH", reply[offset : offset + 10])
            offset += 10
            if rtype == QTYPE_A and length == 4:
                return socket.inet_ntoa(reply[offset : offset + 4])
            offset += length
    except (ValueError, struct.error, OSError):
        return None
    return None


def resolve_a(name: str, upstream: str) -> str:
    """Look `name` up at `upstream` directly, not through this machine's own resolver: were that
    one ever pointed at this proxy, TuneIn's name would come straight back to us."""
    query = build_query(name)
    address = first_a_record(forward_upstream(query, upstream) or b"", query)
    if address is None:
        raise OSError(f"{upstream} gave no address for {name}")
    return address


# ---------------------------------------------------------------------------
# The relay's tokens, and what both servers share
# ---------------------------------------------------------------------------


class RelayTokens:
    """Stream addresses this proxy handed out, by token. Only these are ever fetched."""

    def __init__(self, limit: int = MAX_TOKENS) -> None:
        self.limit = limit
        self._by_url: OrderedDict[str, str] = OrderedDict()
        self._by_token: dict[str, str] = {}
        self._lock = threading.Lock()

    def issue(self, url: str) -> str:
        """The token for `url`: the same one each time, so tuning a station twice gives the
        player the same address."""
        with self._lock:
            token = self._by_url.get(url)
            if token is not None:
                self._by_url.move_to_end(url)
                return token
            token = secrets.token_urlsafe(12)
            self._by_url[url] = token
            self._by_token[token] = url
            while len(self._by_url) > self.limit:
                _old_url, old_token = self._by_url.popitem(last=False)
                self._by_token.pop(old_token, None)
            return token

    def url(self, token: str) -> str | None:
        with self._lock:
            return self._by_token.get(token)


class RadioProxy:
    """Who may ask, where lookups go, and the relay's tokens: what both servers share."""

    def __init__(
        self,
        our_ip: str,
        allowed: set[str],
        upstream: str,
        *,
        forward: Callable[[bytes], bytes | None] | None = None,
        resolve: Callable[[str], str] | None = None,
        tunein_port: int = HTTP_PORT,
    ) -> None:
        self.our_ip = our_ip
        self.allowed = set(allowed)
        self.upstream = upstream
        self.forward = forward or (lambda packet: forward_upstream(packet, upstream))
        self.resolve = resolve or (lambda host: resolve_a(host, upstream))
        self.tunein_port = tunein_port
        self.tokens = RelayTokens()
        self.tunein_requests = 0
        self._lock = threading.Lock()
        self._tunein_seen = threading.Condition(self._lock)
        self._seen: set[str] = set()
        self._refused: set[str] = set()
        self._relays: dict[str, int] = {}
        self._tunein_address: tuple[float, str] | None = None

    # ---- who may ask ----

    def allows(self, client: str) -> bool:
        """True for the player; anyone else is refused, and reported once."""
        if client in self.allowed:
            return True
        with self._lock:
            first = client not in self._refused and len(self._refused) < MAX_REFUSED
            if first:
                self._refused.add(client)
        if first:
            say("proxy.refused", ip=client)
        return False

    # ---- DNS ----

    def answer_dns(self, packet: bytes, client: str) -> bytes | None:
        """The reply to one query, or None to stay silent."""
        if not self.allows(client):
            return None
        question = parse_question(packet)
        if question is None:
            return None
        name, qtype = question
        if name.lower().rstrip(".") != TUNEIN_HOST:
            return self.forward(packet)
        with self._lock:
            first = client not in self._seen
            self._seen.add(client)
        if first:
            say("proxy.seen", ip=client)
        query = packet[: question_end(packet)]
        if qtype == QTYPE_A:
            return build_a_answer(query, self.our_ip)
        return build_empty_answer(query)  # no IPv6 address, so the player stays on IPv4

    # ---- TuneIn ----

    def tunein_address(self) -> str:
        now = time.monotonic()
        with self._lock:
            if self._tunein_address and self._tunein_address[0] > now:
                return self._tunein_address[1]
        address = self.resolve(TUNEIN_HOST)
        with self._lock:
            self._tunein_address = (now + TUNEIN_ADDRESS_TTL_SEC, address)
        return address

    def fetch_tunein(self, target: str, headers: dict[str, str]) -> tuple[int, str, bytes]:
        """Ask the real TuneIn for `target` (path and query), as the player asked us."""
        with self._tunein_seen:
            self.tunein_requests += 1
            self._tunein_seen.notify_all()
        conn = http.client.HTTPConnection(
            self.tunein_address(), self.tunein_port, timeout=UPSTREAM_TIMEOUT_SEC
        )
        try:
            sent = {k: v for k, v in headers.items() if k.lower() not in HOP_HEADERS}
            sent.update({"Host": TUNEIN_HOST, "Accept-Encoding": "identity", "Connection": "close"})
            conn.request("GET", target, headers=sent)
            reply = conn.getresponse()
            body = reply.read(MAX_ANSWER_BYTES + 1)
            if len(body) > MAX_ANSWER_BYTES:
                raise OSError(f"TuneIn answered more than {MAX_ANSWER_BYTES} bytes")
            return reply.status, reply.getheader("Content-Type", "text/plain"), body
        finally:
            conn.close()

    def wait_for_tunein(self, after: int, timeout: float) -> bool:
        """True once more than `after` TuneIn requests have come through, within `timeout`."""
        with self._tunein_seen:
            return self._tunein_seen.wait_for(lambda: self.tunein_requests > after, timeout)

    def rewrite_tune(self, body: bytes) -> tuple[bytes, int]:
        """`body` with every https stream address swapped for a relay address here."""
        swapped = 0

        def swap(match: re.Match) -> bytes:
            nonlocal swapped
            raw = match.group(0)
            if not raw.startswith(b"https"):
                return raw  # plain http plays as it is
            url = raw.replace(b"\\/", b"/").replace(b"&amp;", b"&").decode("utf-8", "replace")
            swapped += 1
            return f"http://{self.our_ip}{RELAY_PATH}{self.tokens.issue(url)}".encode()

        return STREAM_URL_RE.sub(swap, body), swapped

    # ---- relay slots ----

    def take_relay(self, client: str) -> bool:
        with self._lock:
            busy = self._relays.get(client, 0)
            if busy >= MAX_RELAYS_PER_CLIENT:
                return False
            self._relays[client] = busy + 1
            return True

    def give_relay(self, client: str) -> None:
        with self._lock:
            left = self._relays.get(client, 1) - 1
            if left > 0:
                self._relays[client] = left
            else:
                self._relays.pop(client, None)


# ---------------------------------------------------------------------------
# The two servers
# ---------------------------------------------------------------------------


class DNSHandler(socketserver.BaseRequestHandler):
    """One query: answered, forwarded, or ignored."""

    def handle(self) -> None:
        packet, sock = self.request
        reply = self.server.proxy.answer_dns(packet, self.client_address[0])  # type: ignore[attr-defined]
        if reply:
            with contextlib.suppress(OSError):
                sock.sendto(reply, self.client_address)


class DNSServer(socketserver.ThreadingUDPServer):
    daemon_threads = True

    def __init__(self, address: tuple[str, int], proxy: RadioProxy) -> None:
        super().__init__(address, DNSHandler)
        self.proxy = proxy


class ProxyHandler(BaseHTTPRequestHandler):
    """The player's TuneIn requests, and the streams relayed to it."""

    server_version = "hap-radio-proxy"

    def log_message(self, fmt: str, *args: object) -> None:
        """Silence the default request log; the proxy says what matters itself."""

    @property
    def proxy(self) -> RadioProxy:
        return self.server.proxy  # type: ignore[attr-defined]

    def do_GET(self) -> None:
        client = self.client_address[0]
        if not self.proxy.allows(client):
            self.send_error(403)
            return
        host, target = self._target()
        if target.startswith(RELAY_PATH):
            self._relay(client, target[len(RELAY_PATH) :].partition("?")[0])
        elif host == TUNEIN_HOST:
            self._pass_through(target)
        else:
            self.send_error(404)

    def _target(self) -> tuple[str, str]:
        """(host, path?query) of this request, from an origin-form or absolute-form target."""
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        target = self.path
        if target.startswith(("http://", "https://")):
            parts = urllib.parse.urlsplit(target)
            host = (parts.hostname or host).lower()
            target = parts.path + (f"?{parts.query}" if parts.query else "")
        return host, target or "/"

    def _send(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        with contextlib.suppress(OSError):
            self.wfile.write(body)

    def _pass_through(self, target: str) -> None:
        try:
            status, content_type, body = self.proxy.fetch_tunein(target, dict(self.headers))
        except (OSError, http.client.HTTPException) as exc:
            debug(f"tunein: {target.partition('?')[0]}: {exc}")
            self.send_error(502)
            return
        route, _, query = target.partition("?")
        if status == 200 and route.lower().endswith("/tune.ashx"):
            body, swapped = self.proxy.rewrite_tune(body)
            station = urllib.parse.parse_qs(query).get("id", ["?"])[0]
            station = re.sub(r"[^A-Za-z0-9]", "", station)[:20] or "?"
            if swapped:
                say("proxy.tune_relayed", station=station, count=swapped)
            else:
                say("proxy.tune_direct", station=station)
        self._send(status, content_type, body)

    def _relay(self, client: str, token: str) -> None:
        url = self.proxy.tokens.url(token)
        if url is None:
            self.send_error(404)
            return
        if not self.proxy.take_relay(client):
            self.send_error(503)
            return
        try:
            self._stream(url)
        finally:
            self.proxy.give_relay(client)

    def _stream(self, url: str) -> None:
        """Open the station's stream here and pass it on, bytes untouched (ICY titles included)."""
        headers = {"User-Agent": self.headers.get("User-Agent") or USER_AGENT}
        icy = self.headers.get("Icy-MetaData")
        if icy:
            headers["Icy-MetaData"] = icy
        request = Request(url, headers=headers)  # noqa: S310 - opened only by hap_common.http_open
        try:
            upstream = http_open(request, timeout=UPSTREAM_TIMEOUT_SEC)
        except (OSError, http.client.HTTPException, ValueError) as exc:
            debug(f"relay: {urllib.parse.urlsplit(url).netloc}: {exc}")
            self.send_error(502)
            return
        with upstream:
            self.send_response(200)
            for name in STREAM_HEADERS:
                value = upstream.headers.get(name)
                if value:
                    self.send_header(name, value)
            if not upstream.headers.get("Content-Type"):
                self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Connection", "close")
            self.end_headers()
            # The player hanging up, or the station dropping, ends the relay.
            with contextlib.suppress(OSError, http.client.HTTPException):
                while chunk := upstream.read1(RELAY_CHUNK_BYTES):
                    self.wfile.write(chunk)


class ProxyHTTPServer(ThreadingHTTPServer):
    def __init__(self, address: tuple[str, int], proxy: RadioProxy) -> None:
        super().__init__(address, ProxyHandler)
        self.proxy = proxy


# ---------------------------------------------------------------------------
# Start-up
# ---------------------------------------------------------------------------


def is_ipv4(value: str) -> bool:
    try:
        ipaddress.IPv4Address(value)
    except ValueError:
        return False
    return True


def address_facing(player: str) -> str | None:
    """This machine's address on its route to the player: the one the player can reach."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect((player, DNS_PORT))  # nothing is sent; this only picks the route
            return sock.getsockname()[0]
        except OSError:
            return None


def describe_player(hap: HAP) -> bool:
    """Say which player answers at the address given. False if none does."""
    try:
        info = hap.system_info()
    except HAPError:
        say("proxy.player_unreachable", ip=hap.ip)
        return False
    say("proxy.player", ip=hap.ip, model=info.model or "?", version=info.version or "?")
    return True


def check_route(proxy: RadioProxy, hap: HAP, wait_sec: float = 3.0) -> bool | None:
    """Ask the player to browse TuneIn's top level (it only reads) and see whether its request
    to TuneIn came through here. None if the player could not be asked."""
    before = proxy.tunein_requests
    try:
        hap.radio_browse("/")
    except HAPError:
        return None
    return proxy.wait_for_tunein(before, wait_sec)


def open_servers(our_ip: str, proxy: RadioProxy) -> list[socketserver.BaseServer] | None:
    """Both servers, bound to this machine's LAN address; None (and said why) if one can't be."""
    servers: list[socketserver.BaseServer] = []
    for factory, port, kind in ((DNSServer, DNS_PORT, "udp"), (ProxyHTTPServer, HTTP_PORT, "tcp")):
        try:
            servers.append(factory((our_ip, port), proxy))
        except OSError as exc:
            for server in servers:
                server.server_close()
            say("proxy.cannot_listen", where=f"{our_ip} {kind}/{port}", error=exc)
            return None
    return servers


def wait_forever() -> None:
    while True:
        time.sleep(1)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0].strip())
    hap_update.add_version_flag(parser)
    parser.add_argument("ip", help="HAP device IP address (the only client answered)")
    parser.add_argument(
        "--listen",
        default="",
        metavar="ADDRESS",
        help="this machine's LAN address, which the player will use "
        "(default: the one on the route to the player)",
    )
    parser.add_argument(
        "--allow",
        action="append",
        default=[],
        metavar="ADDRESS",
        help="also answer this address, e.g. a second player; repeatable",
    )
    parser.add_argument(
        "--upstream",
        default="1.1.1.1",
        metavar="ADDRESS",
        help="resolver for every other lookup, and for TuneIn's own address (default: 1.1.1.1)",
    )
    parser.add_argument(
        "--lang",
        help="Output language: en, fr, ja, de, es, it (default: auto from OS locale / HAP_LANG).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    # Translated output (Français, 日本語, …) must render on a cp1252 console too.
    force_utf8_stdio()
    args = build_parser().parse_args(argv)
    hap_update.notice_at_exit()
    global _LANG
    if i18n is not None:
        _LANG = i18n.detect_lang(override=args.lang)

    for value in (args.ip, args.upstream, *args.allow, *([args.listen] if args.listen else [])):
        if not is_ipv4(value):
            say("proxy.bad_address", value=value)
            return 2
    our_ip = args.listen or address_facing(args.ip)
    if not our_ip:
        say("proxy.no_listen", ip=args.ip)
        return 2

    hap = HAP(args.ip, timeout=PLAYER_TIMEOUT_SEC)
    player_answers = describe_player(hap)
    proxy = RadioProxy(our_ip, {args.ip, *args.allow}, args.upstream)
    servers = open_servers(our_ip, proxy)
    if servers is None:
        return 1
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    say("proxy.listening", ip=our_ip, upstream=args.upstream)

    route = check_route(proxy, hap) if player_answers else None
    if route:
        say("proxy.route_ok", ip=args.ip)
    else:
        if route is False:
            # Not proof it isn't set up: a player pointed here moments ago may still remember
            # TuneIn's real address. It shows up ("is now using this proxy") once it asks again.
            say("proxy.route_unseen")
        elif player_answers:
            say("proxy.check_skipped")
        say("proxy.next_step", ip=our_ip)

    try:
        wait_forever()
    except KeyboardInterrupt:
        say("proxy.stopping")
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
