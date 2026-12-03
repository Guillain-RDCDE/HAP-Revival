#!/usr/bin/env python3
"""
HAP Manager — one program for the Sony HAP-Z1ES / HAP-S1, on Windows and macOS.

Formerly two programs: HAP Sync (copy the music, fix the covers) and HAP List
(rebuild Spotify lists on the player). One window now, with tabs: Player,
Music, Covers, Spotify, Repairs. The window itself lives in hap_gui.py; this
file starts it, and answers --selftest.

    python tools/hap_manager.py                    # the window
    python tools/hap_manager.py --tab spotify      # opened on a tab
    python tools/hap_manager.py list.csv           # a list opened on the Spotify tab
    python tools/hap_manager.py --selftest         # no window: find the player, print, exit

--selftest is for support and for the build check. It writes nothing to the
player: it checks that the program is complete (translations, web remote
files, Tk, pysmb), then looks for the player the way "Find the player" does,
prints what it found and saves the same text to `hap-manager-selftest.txt`
next to the settings. Exit code 0 when a player answered, 1 when none did,
2 when the program itself is incomplete. A windowed .exe has no console, so
the file is the way to read the answer there.
"""

from __future__ import annotations

import argparse
import contextlib
import os
import platform
import sys
import time
from pathlib import Path

import hap_update

import discover
import hap_settings
import i18n
from hap_common import API_PORT

APP_NAME = hap_settings.APP_NAME
TABS = ("player", "music", "covers", "spotify", "repairs")
SELFTEST_FILE = "hap-manager-selftest.txt"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="hap_manager", description=__doc__.split("\n\n")[0].strip()
    )
    hap_update.add_version_flag(parser)
    parser.add_argument("--tab", choices=TABS, help="open the window on this tab")
    parser.add_argument(
        "--selftest",
        action="store_true",
        help="no window: check the program, find the player, print what was found, exit",
    )
    parser.add_argument("--host", help="--selftest: the address to try first")
    parser.add_argument(
        "--no-last",
        action="store_true",
        help="--selftest: ignore the saved address and sweep the network",
    )
    parser.add_argument("files", nargs="*", help="a list file to open on the Spotify tab")
    return parser


def _bundle_dir() -> Path:
    return Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))


def program_checks() -> list[tuple[str, bool, str]]:
    """(what, ok, detail) for every part a frozen build could have left out."""
    out: list[tuple[str, bool, str]] = []
    n = len(i18n.EN)
    out.append(
        ("translations", len(i18n.CATALOGS) == len(i18n.LANGUAGES) and n > 100, f"{n} strings")
    )
    base = _bundle_dir()
    web = [base / "web" / "index.html", base / "pwa"]
    out.append(("web remote files", all(p.exists() for p in web), str(base)))
    try:
        import tkinter

        detail = f"Tk {tkinter.TkVersion}"
        ok = True
    except ImportError as e:  # pragma: no cover - depends on the Python
        detail, ok = str(e), False
    out.append(("window toolkit", ok, detail))
    try:
        import smb  # noqa: F401

        out.append(("SMB (pysmb)", True, "present"))
    except ImportError:
        out.append(("SMB (pysmb)", False, "missing: the music copy cannot run"))
    return out


def selftest(host: str = "", *, use_last: bool = True, out_dir: Path | None = None) -> int:
    """Check the program, look for the player, report. Never writes to the player."""
    cfg_path = hap_settings.config_path()
    saved = hap_settings.load(cfg_path)
    last = (host or (saved.get("host", "") if use_last else "")).strip()
    lines = [
        f"{APP_NAME} {hap_update.VERSION} selftest",
        f"program: {'frozen' if getattr(sys, 'frozen', False) else 'source'}, "
        f"Python {platform.python_version()}, {platform.system()} {platform.machine()}",
        f"settings: {cfg_path} ({'present' if cfg_path.exists() else 'not created yet'})",
    ]
    broken = False
    for what, ok, detail in program_checks():
        lines.append(f"{what}: {'ok' if ok else 'PROBLEM'} ({detail})")
        broken = broken or not ok
    prefixes = discover.local_subnet_prefixes()
    lines.append("networks swept: " + (", ".join(p + "0/24" for p in prefixes) or "none"))
    if last:
        lines.append(f"address tried first: {last}")
    started = time.monotonic()
    scan = discover.find_hap(prefixes=prefixes, last_known=last)
    took = time.monotonic() - started
    found = scan.found
    if found:
        how = "the saved address" if scan.via == "last" else f"a sweep ({scan.rounds} round(s))"
        lines.append(
            f"player: {found.model} at {found.ip}"
            + (f", MAC {found.mac}" if found.mac else "")
            + f", found through {how} in {took:.1f} s"
        )
    else:
        lines.append(
            f"player: NOT FOUND after {took:.1f} s; port {API_PORT} open on: "
            + (", ".join(scan.candidates) or "no host")
        )
        if scan.blocked:
            lines.append("macOS is blocking local network access for this program.")
    text = "\n".join(lines) + "\n"
    target = (out_dir or cfg_path.parent) / SELFTEST_FILE
    with contextlib.suppress(OSError):
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(text.encode("utf-8"))
    if sys.stdout is not None:
        with contextlib.suppress(OSError, ValueError):
            sys.stdout.write(text + f"(also written to {target})\n")
            sys.stdout.flush()
    if broken:
        return 2
    return 0 if found else 1


def main(argv: list[str] | None = None) -> int:
    # macOS hands a Finder-launched app a "-psn_..." argument: ignore what we do not know.
    args, _unknown = build_parser().parse_known_args(argv)
    if args.selftest:
        return selftest(args.host or "", use_last=not args.no_last)

    import hap_gui
    import hap_list_gui

    app = hap_gui.App(tab=args.tab)
    dropped = hap_list_gui.list_path_from_args(args.files)
    if dropped is not None:
        app.open_file(dropped)
    if os.environ.get("HAP_GUI_SMOKE"):  # headless construction check — build, render once, exit
        app.root.withdraw()
        app.root.update()
        app.root.destroy()
        print("smoke OK")
        return 0
    app.run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
