#!/usr/bin/env python3
"""
Discover Sony HAP-Z1ES / HAP-S1 devices on the local network and probe their
ScalarWebAPI surface.

No write operations. Outputs to research/captures/discover-<timestamp>.json.

Usage:
    python tools/discover.py                 # default: full sweep
    python tools/discover.py --quick         # SSDP only, no API probe
    python tools/discover.py --target IP     # skip SSDP, probe a known IP

Requires: Python 3.10+, stdlib only.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import json
import re
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone

import hap_update

from hap_client import (
    HAP,
    HAPError,
    HAPTransportError,
    RpcReply,
    rpc_post,
    upnp_description,
    upnp_field,
)
from hap_common import API_PORT, normalize_mac, save_capture, tcp_port_open

TOOL_NAME = "HAP-Revival/tools/discover.py"

SSDP_MULTICAST = ("239.255.255.250", 1900)
SSDP_TIMEOUT_SEC = 4
# Deliberately short, unlike everywhere else in this repo: discovery sweeps a
# whole subnet and only calls fast system/audio methods. Never point this at
# /sony/contentdb/v100 — those need 90 s (docs/16-gotchas.md §7).
HTTP_TIMEOUT_SEC = 6

# Methods we know about, keyed by (service, method) -> (version, params).
# Pulled from research/api-method-catalog.md. Read-only methods only.
KNOWN_METHODS: list[tuple[str, str, str, list]] = [
    ("system", "getSystemInformation", "1.2", []),
    ("system", "getPowerStatus", "1.1", []),
    ("system", "getInterfaceInformation", "1.0", []),
    ("system", "getStorageList", "1.0", []),
    ("audio", "getVolumeInformation", "1.1", []),
    ("audio", "getSoundSettings", "1.1", [{"target": ""}]),
    ("avContent", "getPlayingContentInfo", "1.2", []),
    ("avContent", "getCurrentExternalTerminalsStatus", "1.0", []),
    ("avContent", "getPlaybackModeSettings", "1.0", [{"target": ""}]),
    ("avContent", "getSchemeList", "1.0", []),
]

# The fields worth lifting out of hap.xml into the report.
UPNP_FIELDS = ("modelName", "friendlyName", "X_HAP_Version")


def ssdp_message() -> bytes:
    """The M-SEARCH datagram, asking every device on the LAN to answer."""
    return (
        "M-SEARCH * HTTP/1.1\r\n"
        f"HOST: {SSDP_MULTICAST[0]}:{SSDP_MULTICAST[1]}\r\n"
        'MAN: "ssdp:discover"\r\n'
        "MX: 3\r\n"
        "ST: ssdp:all\r\n\r\n"
    ).encode("ascii")


def parse_ssdp_headers(text: str) -> dict[str, str]:
    """Lower-cased header map from one SSDP response."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            out[k.strip().lower()] = v.strip()
    return out


def collect_ssdp(responses: list[tuple[str, bytes]]) -> list[dict]:
    """Fold raw (ip, datagram) pairs into one record per HAP device."""
    seen_ips: dict[str, dict] = {}
    for ip, data in responses:
        text = data.decode("ascii", errors="replace")
        if "Sony-HAP" not in text:
            continue
        headers = parse_ssdp_headers(text)
        device = seen_ips.setdefault(ip, {"ip": ip, "headers": headers, "services": []})
        st = headers.get("st", "")
        if st and st not in device["services"]:
            device["services"].append(st)
    return list(seen_ips.values())


def ssdp_search() -> list[dict]:
    """Send SSDP M-SEARCH and collect responses. Returns one dict per HAP device."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
    sock.settimeout(SSDP_TIMEOUT_SEC)
    responses: list[tuple[str, bytes]] = []
    try:
        sock.sendto(ssdp_message(), SSDP_MULTICAST)
        deadline = time.time() + SSDP_TIMEOUT_SEC
        while time.time() < deadline:
            try:
                data, (ip, _port) = sock.recvfrom(4096)
            except TimeoutError:
                break
            responses.append((ip, data))
    finally:
        sock.close()
    return collect_ssdp(responses)


# ---------------------------------------------------------------- LAN scan
#
# What the GUI's "Find the player" uses. SSDP is deliberately not: multicast is
# unreliable on multi-homed Windows and the HAP ignored M-SEARCH in testing.
# Instead the last address that worked is asked first, then every local /24 is
# probed for the API port, and each host that answers is asked who it is.
#
# Tolerant on purpose. A HAP that is busy playing answers late, and a PC with
# Wi-Fi, a VPN and a few link-local adapters sends hundreds of probes at once,
# so a short timeout lost the player on a real network while the same code from
# a shell found it every time. Hence: a 1.5 s probe, a second round for the
# hosts that stayed silent, a second try at identifying a candidate, and no time
# wasted on /32 VPN addresses that have no neighbours to find.

SCAN_PROBE_TIMEOUT_SEC = 1.5
#: Extra sweeps of the hosts that stayed silent, when the first one found no HAP.
SCAN_RETRY_ROUNDS = 1
SCAN_MAX_WORKERS = 256
#: getSystemInformation on a player that is busy streaming can take a few seconds.
IDENTIFY_TIMEOUT_SEC = 6
IDENTIFY_ATTEMPTS = 2
_MAC_RE = re.compile(r"([0-9A-Fa-f]{2}(?:[-:][0-9A-Fa-f]{2}){5})")
_IPV4_RE = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d{1,3}){3})(?![\d.])")
_IFCONFIG_RE = re.compile(
    r"inet\s+(?:addr:)?(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d{1,2}))?"
    r"(?:.*?(?:netmask|Mask:?)\s*(0x[0-9a-fA-F]{8}|\d{1,3}(?:\.\d{1,3}){3}))?"
)

Progress = Callable[[int, int], None]


def primary_lan_ip() -> str | None:
    """The local IPv4 the OS would use to reach the Internet (no packet is sent)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return None
    finally:
        sock.close()


def _mask_bits(mask: str) -> int | None:
    """255.255.255.0 or 0xffffff00 -> 24; None for something that is not a mask."""
    try:
        value = int(mask, 16) if mask.lower().startswith("0x") else _dotted_to_int(mask)
    except ValueError:
        return None
    bits = bin(value).count("1")
    # A real netmask is ones then zeros.
    return bits if value == ((0xFFFFFFFF << (32 - bits)) & 0xFFFFFFFF) else None


def _dotted_to_int(text: str) -> int:
    parts = [int(p) for p in text.split(".")]
    if len(parts) != 4 or any(not 0 <= p <= 255 for p in parts):
        raise ValueError(text)
    return (parts[0] << 24) | (parts[1] << 16) | (parts[2] << 8) | parts[3]


def parse_interfaces(text: str) -> list[tuple[str, int | None]]:
    """(address, prefix length) for every IPv4 in `ipconfig`, `ifconfig` or `ip addr` output.

    `ipconfig` is translated on Windows ("Subnet Mask", "Masque de sous-réseau",
    ...), so its lines are read by shape, not by label: an address followed by a
    dotted netmask is one interface. Gateways and other unpaired addresses are
    left out. `ifconfig` and `ip addr` carry the mask on the address's own line.
    """
    out: list[tuple[str, int | None]] = []
    if re.search(r"^\s*inet\s", text, re.MULTILINE):
        for m in _IFCONFIG_RE.finditer(text):
            ip, cidr, mask = m.group(1), m.group(2), m.group(3)
            bits = int(cidr) if cidr else (_mask_bits(mask) if mask else None)
            out.append((ip, bits))
        return out
    pending: str | None = None
    for quad in _IPV4_RE.findall(text):
        bits = _mask_bits(quad) if quad.startswith("255.") else None
        if bits is None:
            pending = quad
        elif pending:
            if all(ip != pending for ip, _b in out):
                out.append((pending, bits))
            pending = None
    return out


def os_interfaces() -> list[tuple[str, int | None]]:
    """Every IPv4 address of this machine with its prefix length, from the OS's own tool."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    if sys.platform.startswith("win"):
        commands = [["ipconfig"]]
    else:
        commands = [["ifconfig"], ["/sbin/ifconfig"], ["ip", "-4", "addr"]]
    for cmd in commands:
        try:
            # The OS network tool, an argument list, no shell.
            done = subprocess.run(  # noqa: S603
                cmd,
                capture_output=True,
                timeout=5,
                creationflags=flags,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        text = done.stdout.decode("utf-8", "replace") if done.stdout else ""
        if text:
            return parse_interfaces(text)
    return []


def _in(ip: str, net: str, bits: int) -> bool:
    try:
        return (_dotted_to_int(ip) >> (32 - bits)) == (_dotted_to_int(net) >> (32 - bits))
    except ValueError:
        return False


def is_vpnish(ip: str) -> bool:
    """Tailscale and other carrier-grade-NAT ranges (100.64.0.0/10), and benchmark nets."""
    return _in(ip, "100.64.0.0", 10) or _in(ip, "198.18.0.0", 15)


def is_private(ip: str) -> bool:
    return _in(ip, "192.168.0.0", 16) or _in(ip, "10.0.0.0", 8) or _in(ip, "172.16.0.0", 12)


def _never_scanned(ip: str) -> bool:
    return (
        ip.startswith(("127.", "169.254.", "0."))
        or _in(ip, "224.0.0.0", 3)  # multicast and reserved
    )


def local_subnet_prefixes() -> list[str]:
    """The /24 prefixes (e.g. '192.168.1.') worth sweeping for a HAP, best first.

    Covers multi-homed machines. Never loopback or link-local; never an address
    with a /32 or /31 mask (a VPN tunnel: there is nobody next to it); and the
    VPN-ish 100.64/10 range only when there is nothing else to try. Private
    networks come before the rest, the one the OS routes through first of all.
    """
    masks: dict[str, int | None] = {}
    primary = primary_lan_ip()
    if primary:
        masks[primary] = None
    for ip, bits in os_interfaces():
        if masks.get(ip) is None:
            masks[ip] = bits
    with contextlib.suppress(OSError):
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            masks.setdefault(ip, None)
    usable = [
        ip
        for ip, bits in masks.items()
        if not _never_scanned(ip) and not (bits is not None and bits >= 31)
    ]
    real = [ip for ip in usable if not is_vpnish(ip)]
    chosen = real or usable
    ordered = sorted(chosen, key=lambda ip: (ip != primary, not is_private(ip), chosen.index(ip)))
    prefixes: list[str] = []
    for ip in ordered:
        prefix = ip.rsplit(".", 1)[0] + "."
        if prefix not in prefixes:
            prefixes.append(prefix)
    return prefixes


def probe_hosts(
    hosts: list[str],
    port: int = API_PORT,
    timeout: float = SCAN_PROBE_TIMEOUT_SEC,
    on_progress: Progress | None = None,
) -> list[str]:
    """The hosts among `hosts` with `port` open, probed concurrently, in input order.

    High concurrency on purpose: most probes hit dead virtual/VPN subnets and
    block for the full timeout, so width matters more than per-probe speed.
    `on_progress(done, total)` is called from worker threads as probes finish.
    """
    if not hosts:
        return []
    done = [0]
    lock = threading.Lock()
    step = max(1, len(hosts) // 50)

    def probe(host: str) -> bool:
        is_open = tcp_port_open(host, port, timeout)
        if on_progress is not None:
            with lock:
                done[0] += 1
                n = done[0]
            if n % step == 0 or n == len(hosts):
                on_progress(n, len(hosts))
        return is_open

    with ThreadPoolExecutor(max_workers=min(SCAN_MAX_WORKERS, len(hosts))) as ex:
        answers = list(ex.map(probe, hosts))
    return [h for h, is_open in zip(hosts, answers, strict=True) if is_open]


def scan_subnets(
    prefixes: list[str],
    port: int = API_PORT,
    timeout: float = SCAN_PROBE_TIMEOUT_SEC,
    on_progress: Progress | None = None,
) -> list[str]:
    """Every host in the given /24s with `port` open."""
    hosts = [p + str(i) for p in prefixes for i in range(1, 255)]
    return probe_hosts(hosts, port, timeout, on_progress)


def arp_mac(ip: str) -> str:
    """`ip`'s MAC from the OS ARP table, or '' — the fallback when the API has none."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)  # keep a windowed .exe console-free
    try:
        # The OS arp tool from PATH, an argument list, no shell.
        out = subprocess.run(  # noqa: S603
            ["arp", "-a", ip],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=4,
            creationflags=flags,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    m = _MAC_RE.search(out)
    return normalize_mac(m.group(1)) if m else ""


@dataclass
class FoundHap:
    ip: str
    model: str
    mac: str  # '' when neither the API nor ARP knew it


@dataclass
class LanScan:
    """What `find_hap` saw: the subnets it swept, the hosts that answered, the HAP if any.

    `via` says how the HAP was found: "last" (the address it had last time),
    "scan" (the sweep), or "" when it was not.
    """

    prefixes: list[str] = field(default_factory=list)
    candidates: list[str] = field(default_factory=list)
    found: FoundHap | None = None
    via: str = ""
    rounds: int = 0
    #: macOS refused every local connection: "Local Network" is off for this app.
    blocked: bool = False


def identify(
    ip: str,
    port: int = API_PORT,
    timeout: float = IDENTIFY_TIMEOUT_SEC,
    attempts: int = 1,
) -> FoundHap | None:
    """Ask a host who it is; a HAP answers getSystemInformation with its model.

    `attempts` > 1 asks again after a transport error (a busy player answering
    late), never after a clear "not a HAP".
    """
    for attempt in range(max(1, attempts)):
        try:
            info = HAP(ip, port=port, timeout=timeout).system_info()
        except HAPTransportError:
            if attempt + 1 < attempts:
                time.sleep(0.3)
                continue
            return None
        except (HAPError, AttributeError, TypeError, ValueError):
            # Not a HAP, or something on that port answering with a shape the
            # client cannot read. Either way: keep scanning.
            return None
        if "HAP" not in (info.model or "").upper():
            return None
        return FoundHap(ip, info.model, normalize_mac(info.mac) or arp_mac(ip))
    return None  # pragma: no cover - the loop always returns


def local_network_blocked(prefix: str, port: int = API_PORT, platform: str | None = None) -> bool:
    """True when macOS's Local Network privacy setting is blocking this program.

    A blocked program gets "no route to host" (EHOSTUNREACH) at once for every
    address on its own network, where a real missing host takes a while to
    fail. Two neighbours failing that way, instantly, is the tell.
    """
    if (platform or sys.platform) != "darwin" or not prefix:
        return False
    instant = 0
    for last in ("2", "3", "4"):
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(1.0)
        started = time.monotonic()
        try:
            err = sock.connect_ex((prefix + last, port))
        except OSError as e:
            err = e.errno or 0
        finally:
            sock.close()
        if err == errno.EHOSTUNREACH and time.monotonic() - started < 0.1:
            instant += 1
    return instant >= 2


def check_address(
    ip: str, port: int = API_PORT, timeout: float = SCAN_PROBE_TIMEOUT_SEC
) -> FoundHap | None:
    """Is there a HAP at this one address? A port probe (twice), then identify (twice)."""
    ip = (ip or "").strip()
    if not ip:
        return None
    if not (tcp_port_open(ip, port, timeout) or tcp_port_open(ip, port, timeout * 2)):
        return None
    return identify(ip, port, attempts=IDENTIFY_ATTEMPTS)


def find_hap(
    port: int = API_PORT,
    on_candidates: Callable[[list[str]], None] | None = None,
    prefixes: list[str] | None = None,
    *,
    last_known: str = "",
    timeout: float = SCAN_PROBE_TIMEOUT_SEC,
    retries: int = SCAN_RETRY_ROUNDS,
    on_progress: Progress | None = None,
) -> LanScan:
    """Find a HAP: the last known address first, then a sweep of the LAN.

    The sweep stops at the first host that confirms it is a HAP. When the first
    round finds none, the hosts that stayed silent are probed again (`retries`
    rounds): a player busy streaming may miss one probe, rarely two.
    """
    scan = LanScan()
    if last_known:
        scan.found = check_address(last_known, port, timeout)
        if scan.found:
            scan.via = "last"
            return scan
    scan.prefixes = local_subnet_prefixes() if prefixes is None else list(prefixes)
    if last_known and "." in last_known:
        own = last_known.rsplit(".", 1)[0] + "."
        if own in scan.prefixes:  # the player's old subnet first
            scan.prefixes.remove(own)
            scan.prefixes.insert(0, own)
    if not scan.prefixes:
        return scan
    remaining = [p + str(i) for p in scan.prefixes for i in range(1, 255)]
    asked: set[str] = {last_known} if last_known else set()
    for _round in range(1 + max(0, retries)):
        scan.rounds += 1
        fresh = probe_hosts(remaining, port, timeout, on_progress)
        scan.candidates += fresh
        if on_candidates and fresh:
            on_candidates(fresh)
        for ip in fresh:
            if ip in asked:
                continue
            asked.add(ip)
            scan.found = identify(ip, port, attempts=IDENTIFY_ATTEMPTS)
            if scan.found:
                scan.via = "scan"
                return scan
        answered = set(fresh)
        remaining = [h for h in remaining if h not in answered]
        if not remaining:
            break
    scan.blocked = local_network_blocked(scan.prefixes[0], port)
    return scan


def fetch_hap_xml(ip: str) -> str | None:
    try:
        return upnp_description(ip, timeout=HTTP_TIMEOUT_SEC)
    except HAPTransportError as e:
        print(f"  [hap.xml] error: {e}", file=sys.stderr)
        return None


def jsonrpc_call(
    ip: str,
    service: str,
    method: str,
    version: str,
    params: list,
    port: int = API_PORT,
) -> RpcReply:
    """POST one JSON-RPC call with discovery's short timeout."""
    return rpc_post(ip, service, method, version, params, port=port, timeout=HTTP_TIMEOUT_SEC)


def probe_device(ip: str) -> dict:
    """Run the standard probe sequence on one HAP device."""
    result: dict = {"ip": ip, "timestamp": datetime.now(timezone.utc).isoformat()}

    print(f"[{ip}] Fetching hap.xml ...")
    hap_xml = fetch_hap_xml(ip)
    result["hap_xml"] = hap_xml

    if hap_xml:
        for key in UPNP_FIELDS:
            value = upnp_field(hap_xml, key)
            if value:
                result[key] = value

    print(f"[{ip}] Probing JSON-RPC methods ...")
    api_results: list[dict] = []
    for service, method, version, params in KNOWN_METHODS:
        reply = jsonrpc_call(ip, service, method, version, params)
        api_results.append(
            {
                "service": service,
                "method": method,
                "version": version,
                "params": params,
                "response": reply.as_dict(),
            }
        )
        marker = "OK " if reply.ok else "ERR"
        snippet = json.dumps(reply.body if reply.error is None else reply.error)[:120]
        print(f"  [{marker}] {service}.{method} v{version} -> {snippet}")
    result["api_probe"] = api_results

    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    hap_update.add_version_flag(parser)
    parser.add_argument(
        "--target",
        help="Skip SSDP. Probe this IP address directly.",
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="SSDP only, no JSON-RPC probe.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    hap_update.notice_at_exit()

    devices: list[dict] = []

    if args.target:
        print(f"Probing direct target {args.target} ...")
        devices.append(probe_device(args.target))
    else:
        print(f"Sending SSDP M-SEARCH ({SSDP_TIMEOUT_SEC}s window) ...")
        found = ssdp_search()
        if not found:
            print("No HAP devices found via SSDP. Try --target <ip> to probe directly.")
            return 1
        print(f"Found {len(found)} HAP device(s): {[d['ip'] for d in found]}")
        for d in found:
            if args.quick:
                devices.append({"ip": d["ip"], "services": d["services"], "headers": d["headers"]})
            else:
                devices.append(probe_device(d["ip"]))

    out = save_capture("discover", {"devices": devices}, tool=TOOL_NAME)
    print(f"\nReport saved: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
