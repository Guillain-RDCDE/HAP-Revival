#!/usr/bin/env python3
"""
HAP Manager's settings: one file for every tab.

The file is `hap_sync.json`, the very file `hap_sync.py` reads, so the window
and the command line stay interchangeable. The Music and Covers tabs keep the
keys they always had (host, mac, maps, covers_apply); the Spotify tab keeps
its own under "spotify". Writing one part never drops another.

Where it lives:

- run from source: next to this file, in tools/ (as before);
- `HAPManager.exe` (Windows): next to the exe, so the folder carries it;
- `HAP Manager.app` (macOS): ~/Library/Application Support/HAP Manager, since
  a signed app must not write inside itself.

Upgrading is silent. HAP List used to keep `hap_list.json` next to it: the
first start folds it into the "spotify" section and renames the old file
`hap_list.json.migrated`, so nothing is lost and nothing is read twice.
"""

from __future__ import annotations

import contextlib
import sys
from pathlib import Path

from hap_common import read_json_dict, write_json

APP_NAME = "HAP Manager"
CONFIG_NAME = "hap_sync.json"
LEGACY_LIST_NAME = "hap_list.json"
SPOTIFY = "spotify"

#: The Spotify tab's settings and their defaults (HAP List's, unchanged).
SPOTIFY_DEFAULTS: dict = {
    "list": "",
    "mode": "playlist",
    "name": "",
    "catalog_mode": "harvest",
    "catalog": "",
    "replace": False,
}


def app_dir(
    frozen: bool | None = None,
    platform: str | None = None,
    executable: str | None = None,
    home: Path | None = None,
) -> Path:
    """The folder that holds the settings file (and the sync caches next to it)."""
    frozen = bool(getattr(sys, "frozen", False)) if frozen is None else frozen
    if not frozen:
        return Path(__file__).resolve().parent
    if (platform or sys.platform) == "darwin":
        return (home or Path.home()) / "Library" / "Application Support" / APP_NAME
    return Path(executable or sys.executable).resolve().parent


def config_path(**kw) -> Path:
    return app_dir(**kw) / CONFIG_NAME


def load(path: Path) -> dict:
    """The whole file as a dict; {} when it is missing or unreadable."""
    return read_json_dict(Path(path)) or {}


def load_spotify(path: Path) -> dict:
    """The Spotify tab's settings, defaults filled in, unknown keys dropped."""
    saved = load(path).get(SPOTIFY)
    out = dict(SPOTIFY_DEFAULTS)
    if isinstance(saved, dict):
        out.update({k: saved[k] for k in out if k in saved})
    return out


def save_section(path: Path, name: str, values: dict) -> Path:
    """Replace one section, keeping everything else in the file."""
    data = load(path)
    data[name] = values
    return write_json(Path(path), data, indent=2)


def remember_player(path: Path, host: str, mac: str = "") -> Path | None:
    """Store the address that just worked (and its MAC when known)."""
    host = (host or "").strip()
    if not host:
        return None
    data = load(path)
    data.setdefault("maps", [])
    data["host"] = host
    if mac:
        data["mac"] = mac
    elif "mac" not in data:
        data["mac"] = ""
    return write_json(Path(path), data, indent=2)


def migrate(path: Path) -> bool:
    """Fold HAP List's `hap_list.json` (same folder) into the shared file, once.

    Returns True when something was migrated. The player address HAP List knew
    is used only when the shared file has none.
    """
    path = Path(path)
    legacy = path.with_name(LEGACY_LIST_NAME)
    old = read_json_dict(legacy)
    if old is None:
        return False
    data = load(path)
    if not isinstance(data.get(SPOTIFY), dict):
        data[SPOTIFY] = {k: old[k] for k in SPOTIFY_DEFAULTS if k in old}
    if old.get("host") and not data.get("host"):
        data["host"] = str(old["host"])
    data.setdefault("host", "")
    data.setdefault("mac", "")
    data.setdefault("maps", [])
    try:
        write_json(path, data, indent=2)
    except OSError:
        return False
    with contextlib.suppress(OSError):
        legacy.replace(legacy.with_name(LEGACY_LIST_NAME + ".migrated"))
    return True
