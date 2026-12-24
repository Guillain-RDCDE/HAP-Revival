#!/usr/bin/env python3
"""
hap_sync — a HAP-aware replacement for FreeFileSync, dedicated to the HAP-Z1ES / HAP-S1.

It transfers music from your PC to the HAP over the device's SMB1 share and keeps it in
sync incrementally (copies only what's new or changed) — while doing what a generic sync
tool can't: skipping junk that would pollute the library (`.ffs_tmp`, `Thumbs.db`, `._*`…),
skipping formats the HAP can't play, preserving the `<Artist>/<Album>/` layout, and (option)
waking the device first.

It speaks SMB1 directly via `pysmb`, so you do NOT have to enable the insecure SMB1 client
in Windows. Anonymous access (the HAP allows guest read/write).

The HAP exposes two shares — `HAP_Internal` (the built-in disk) and `HAP_External` (a USB
drive) — and you feed each from a different PC folder. hap_sync handles both in one run via
a small config file:

    # hap_sync.json  (next to this script, or pass --config PATH)
    {
      "host": "192.168.1.28",
      "mac":  "80:56:F2:85:0E:27",
      "maps": [
        {"local": "D:/Music/Internal", "share": "HAP_Internal"},
        {"local": "D:/Music/External", "share": "HAP_External"}
      ]
    }

Usage:
    python tools/hap_sync.py plan            # dry-run: show exactly what would transfer
    python tools/hap_sync.py sync            # do it (only new/changed files)
    python tools/hap_sync.py sync --only HAP_External
    python tools/hap_sync.py sync --all      # include formats flagged as unsupported
    python tools/hap_sync.py sync --refresh  # re-scan the HAP instead of using the cache
    python tools/hap_sync.py refresh         # rebuild the cached remote index
    python tools/hap_sync.py covers          # which albums lack a cover; add them (asks where)
    python tools/hap_sync.py list HAP_Internal
    python tools/hap_sync.py wake
    python tools/hap_sync.py check

Caching: listing a 60-70k-file SMB1 share takes minutes, so the remote file index is
cached on disk (a `.hap_sync_cache/` folder next to your config). The first run scans
the device; after that, `plan`/`sync` read the cache (instant) and a `sync` folds the
files it just uploaded into the cache — so steady-state runs never re-scan. Pass
`--refresh` (or run `refresh`) to force a full re-listing if the HAP changed by other means.

Local copies (backup disks): a map can also point at a local folder instead of a share,
with `"dest"` in place of `"share"`. The HAP maps always run first; the local ones follow,
as many as you like. A local copy carries every format (only junk is left out) and
compares size and modification time. What it does with files that are no longer in the
source is set per map with `"delete"`:

    {"local": "D:/Music/External", "dest": "F:/Backup/External", "delete": "mirror"}

    keep    never delete anything (the default)
    list    show the extra files in the plan, delete nothing
    mirror  delete them, so the copy matches the source exactly

A mirror holds its deletions back when the source is empty, or when they would remove
more than half of the copy: that is a wrong or unplugged source far more often than a
real clean-up. `sync --allow-mass-delete` lets them through once you have checked.

Album covers: Sony switches Gracenote off on 28 February 2027, and with it the player's
own way of fetching covers. The player shows only art embedded in the files' tags. `covers`
counts the albums that already have it, looks the others up on MusicBrainz, lists them,
then asks once where to put the covers: on the HAP only (your files untouched), in your
files (a backup is kept first; the next sync carries them), or both. `--apply` and `--yes`
answer for it; `"covers_apply"` in the config is the default answer. See hap_covers.py
(looking up) and hap_embed.py (writing the art into FLAC, MP3, M4A and DSF files).

Never deletes anything on the HAP (add/update only). Requires: pip install pysmb
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import os
import shutil
import stat
import sys
import tempfile
import time
import unicodedata
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any, NamedTuple

import hap_update

import hap_covers
import hap_db
import hap_embed
from hap_common import (
    API_PORT,
    SmbConnectError,
    connect_smb,
    force_utf8_stdio,
    human_size,
    local_timestamp,
    read_json_dict,
    safe_name,
    send_wol,
    tcp_port_open,
    write_json,
)
from hap_media import classify

#: How often the slow remote listing reports progress, in files found.
PROGRESS_EVERY = 1000
#: `list` shows at most this many paths; the count line says how many there are.
LIST_PREVIEW = 200

#: What a local copy does with files that are no longer in its source.
DELETE_MODES = ("keep", "list", "mirror")
#: A mirror holds its deletions back above this share of the copy...
MASS_DELETE_RATIO = 0.5
#: ...once the copy holds at least this many files (a tiny copy may legitimately empty out).
MASS_DELETE_MIN = 20
#: FAT and exFAT store modification times to the nearest 2 seconds.
MTIME_SLACK = 2.0
#: Where `covers` puts the art: the player's copies only, your files, or both.
COVER_TARGETS = ("player", "files", "both")
#: A local copy is written under this suffix, then renamed: an interrupted copy never
#: leaves a truncated file under the real name.
PART_SUFFIX = ".hapsync_part"
#: What a system keeps at the root of a disk (index, trash, repairs), often closed to
#: everyone. Never music: one that cannot be read says nothing about the library.
SYSTEM_FOLDERS = frozenset(
    {
        ".spotlight-v100",
        ".temporaryitems",
        ".fseventsd",
        ".trashes",
        ".documentrevisions-v100",
        "system volume information",
        "$recycle.bin",
        "lost+found",
        "@eadir",
        "#recycle",
    }
)
#: The only one of them found in every folder (a Synology NAS's thumbnails).
SYSTEM_ANYWHERE = "@eadir"
#: The mark of a Windows junction in `os.lstat` (`os.path.isjunction` needs Python 3.12).
JUNCTION_TAG = 0xA0000003


class SmbError(RuntimeError):
    """The SMB session could not be opened, or pysmb is missing."""


class LocalFile(NamedTuple):
    """One file under a mapped local folder."""

    rel: str  # path relative to the map root, POSIX separators (what the share sees)
    path: str  # absolute local path
    size: int
    kind: str  # 'audio' | 'sidecar' | 'unsupported'
    mtime: float = 0.0  # only local copies compare it; the HAP index has sizes only


class DestFile(NamedTuple):
    """One file already in a local destination folder."""

    rel: str
    path: str
    size: int
    mtime: float
    file_id: tuple[int, int] = (0, 0)  # (device, inode): two names, one file?


class PlanEntry(NamedTuple):
    """One file the plan says should go to the HAP, and why."""

    rel: str
    path: str
    size: int
    status: str  # 'new' (absent on the HAP) | 'changed' (present, byte size differs)


class Job(NamedTuple):
    """One upload: which share, which file."""

    share: str
    rel: str
    path: str
    size: int


# ---------- config ----------


def default_config_path() -> Path:
    return Path(__file__).resolve().parent / "hap_sync.json"


def load_config_tolerant(path: str | os.PathLike) -> dict:
    """Read hap_sync.json if present, else an empty skeleton.

    Unlike `load_config` this never raises on a missing or partial file: the GUI
    is how a config gets *created*, so it must start from nothing.
    """
    cfg: dict = {"host": "", "mac": "", "maps": []}
    data = read_json_dict(Path(path))  # None on a missing or corrupt file: neither blocks startup
    if data:
        cfg.update({k: data.get(k, cfg[k]) for k in ("host", "mac", "maps")})
        if data.get("covers_apply") in COVER_TARGETS:
            cfg["covers_apply"] = data["covers_apply"]
    return cfg


def save_config(
    path: str | os.PathLike,
    host: str,
    mac: str,
    maps: list[dict],
    *,
    covers_apply: str | None = None,
) -> Path:
    """Write hap_sync.json in the shape `load_config` reads. `covers_apply` (where the
    covers went last time) is written only when given.

    Whatever else the file holds is kept: HAP Manager stores its other tabs'
    settings (the Spotify tab's, under "spotify") in this same file.
    """
    data: dict = read_json_dict(Path(path)) or {}
    data.update({"host": host, "mac": mac, "maps": maps})
    if covers_apply in COVER_TARGETS:
        data["covers_apply"] = covers_apply
    return write_json(Path(path), data, indent=2)


#: Set once the owner has said where covers go (HAP Manager asks before the first
#: Apply). Until then `covers_apply` is only a default, not their answer.
COVERS_CHOSEN_KEY = "covers_where_chosen"


def covers_choice(path: str | os.PathLike) -> str:
    """Where the owner said covers go ("player", "files", "both"), or "" if never asked."""
    data = read_json_dict(Path(path)) or {}
    where = data.get("covers_apply")
    return where if data.get(COVERS_CHOSEN_KEY) is True and where in COVER_TARGETS else ""


def remember_covers_choice(path: str | os.PathLike, where: str) -> None:
    """Keep the owner's answer; everything else in the file stays as it is."""
    if where not in COVER_TARGETS:
        raise ValueError(f"where must be one of {', '.join(COVER_TARGETS)}")
    data: dict = read_json_dict(Path(path)) or {}
    data["covers_apply"] = where
    data[COVERS_CHOSEN_KEY] = True
    write_json(Path(path), data, indent=2)


def load_config(path: str | os.PathLike | None) -> dict:
    """Read hap_sync.json. Raises FileNotFoundError / ValueError with a readable message."""
    target = Path(path) if path else default_config_path()
    if not target.exists():
        raise FileNotFoundError(
            f"config not found: {target}\n"
            "Create a hap_sync.json (see the header of this file for the format)."
        )
    cfg = read_json_dict(target)
    if cfg is None:
        raise ValueError(f"config is not valid JSON: {target}")
    if not cfg.get("host") or not cfg.get("maps"):
        raise ValueError("config must contain 'host' and a non-empty 'maps' list")
    for m in cfg["maps"]:
        if not m.get("local") or bool(m.get("share")) == bool(m.get("dest")):
            raise ValueError(
                "each map needs 'local' and either 'share' (a HAP share) or 'dest' (a local folder)"
            )
        if m.get("delete", "keep") not in DELETE_MODES:
            raise ValueError(f"'delete' must be one of {', '.join(DELETE_MODES)}")
    if cfg.get("covers_apply") not in (None, "", *COVER_TARGETS):
        raise ValueError(f"'covers_apply' must be one of {', '.join(COVER_TARGETS)}")
    cfg["_path"] = str(target.resolve())
    return cfg


def is_local_map(m: dict) -> bool:
    """A map feeding a local folder (a backup disk) rather than a HAP share."""
    return bool(m.get("dest"))


def map_target(m: dict) -> str:
    """Where a map sends its files: the share name, or the destination folder."""
    return m.get("dest") or m.get("share", "")


# ---------- remote-index cache ----------
# Listing a 60-70k-file SMB1 share takes minutes, so we cache the remote index
# (relative-path -> size) per (host, share) and reuse it. After a sync we fold the
# files we just uploaded straight into the cache, so steady-state runs never re-scan.
# Use `--refresh` (or the `refresh` command) to force a full re-listing.


def cache_dir(cfg: dict, create: bool = True) -> Path:
    """`.hap_sync_cache/` next to the config file (or in the cwd without one)."""
    cfg_path = cfg.get("_path")
    base = Path(cfg_path).parent if cfg_path else Path.cwd()
    d = base / ".hap_sync_cache"
    if create:
        d.mkdir(parents=True, exist_ok=True)
    return d


def cache_file(cfg: dict, share: str) -> Path:
    return cache_dir(cfg) / (safe_name(f"{cfg['host']}__{share}") + ".json")


def load_cache(cfg: dict, share: str) -> dict | None:
    data = read_json_dict(cache_file(cfg, share))
    if data is None or not isinstance(data.get("files"), dict):
        return None  # absent or corrupt: rescan
    return data


def save_cache(cfg: dict, share: str, files: dict) -> None:
    data = {"host": cfg["host"], "share": share, "built": local_timestamp(), "files": files}
    write_json(cache_file(cfg, share), data, atomic=True)


# What HAP Sync itself did to the player's copies, per (host, share):
#   embedded  rel -> [local size, local mtime, size on the HAP]: the HAP's copy got its cover
#             without the source file changing (covers --apply player). The plan treats that
#             pair as in sync, so the next sync does not copy the coverless file back over it.
#   art       rel -> [size, picture, artist, album artist, album]: tags read over the share,
#             so the next audit does not read them again.


def cover_state_file(cfg: dict, share: str) -> Path:
    return cache_dir(cfg, create=False) / (safe_name(f"covers-{cfg['host']}__{share}") + ".json")


def load_cover_state(cfg: dict, share: str) -> dict:
    data = read_json_dict(cover_state_file(cfg, share)) or {}
    return {k: data[k] if isinstance(data.get(k), dict) else {} for k in ("embedded", "art")}


def save_cover_state(cfg: dict, share: str, state: dict) -> None:
    write_json(cover_state_file(cfg, share), state, atomic=True)


def embedded_matches(record, local_size: int, local_mtime: float, remote_size: int | None) -> bool:
    """Does an `embedded` record still describe this local file and its copy on the HAP?"""
    if not isinstance(record, list) or len(record) != 3:
        return False
    size, mtime, on_hap = record
    return size == local_size and abs(mtime - local_mtime) <= MTIME_SLACK and on_hap == remote_size


# ---------- SMB ----------


class Smb:
    """Anonymous SMB1 connection to the HAP, with reconnect-on-error.

    A long recursive listing can desync pysmb's SMB1 session (a failed `listPath`
    can leave the socket mid-message), which then breaks the next `storeFile`. We
    reconnect on any error and use a *fresh* connection for the upload phase.

    Raises SmbError (never SystemExit) so a GUI can report the failure in a dialog.
    """

    def __init__(self, host: str):
        self.host = host
        self.conn: Any = None
        self.open()

    def open(self) -> None:
        try:
            self.conn, _port = connect_smb(self.host, "hap-sync")
        except ImportError as exc:
            raise SmbError("pysmb is required.  Install it with:  pip install pysmb") from exc
        except SmbConnectError as exc:
            raise SmbError(str(exc)) from exc

    def reconnect(self) -> None:
        self.close()
        self.open()

    def close(self) -> None:
        if self.conn is None:
            return
        with contextlib.suppress(Exception):
            self.conn.close()
        self.conn = None


class LazySmb:
    """Open the SMB connection only when a live scan/upload actually needs it."""

    def __init__(self, host: str):
        self.host = host
        self._smb: Smb | None = None
        # One index per share for the whole run: two maps feeding the same share then
        # share one dict, so the uploads of both are folded into the cache that is saved.
        self.remotes: dict[str, tuple[dict[str, int], str]] = {}

    @property
    def smb(self) -> Smb:
        if self._smb is None:
            self._smb = Smb(self.host)
        return self._smb

    def close(self) -> None:
        if self._smb is not None:
            self._smb.close()
            self._smb = None


def remote_index(
    smb: Smb, share: str, on_progress: Callable[[int], None] | None = None
) -> tuple[dict[str, int], int]:
    """(map of remote 'relative/path' -> size, number of dirs we couldn't read).

    Listing a 60-70k-file SMB1 share takes minutes, so `on_progress(file_count)` fires
    every ~1000 files found — lets a GUI show a live count instead of a frozen window.
    """
    out: dict[str, int] = {}
    skipped = 0
    stack = ["/"]
    last_reported = 0
    while stack:
        d = stack.pop()
        try:
            entries = smb.conn.listPath(share, d)
        except Exception:
            smb.reconnect()
            try:
                entries = smb.conn.listPath(share, d)
            except Exception:
                skipped += 1
                continue
        for f in entries:
            if f.filename in (".", ".."):
                continue
            p = d.rstrip("/") + "/" + f.filename
            if f.isDirectory:
                stack.append(p)
            else:
                out[p.lstrip("/")] = f.file_size
        if on_progress and len(out) - last_reported >= PROGRESS_EVERY:
            last_reported = len(out)
            on_progress(len(out))
    if on_progress:
        on_progress(len(out))
    return out, skipped


def _is_system_folder(rel: str) -> bool:
    """Is `rel` one of SYSTEM_FOLDERS, or inside one?"""
    parts = rel.casefold().rstrip("/").split("/")
    return parts[0] in SYSTEM_FOLDERS or SYSTEM_ANYWHERE in parts


def local_index(
    root: str,
    include_unsupported: bool,
    unreadable: list[str] | None = None,
    unseen: list[str] | None = None,
) -> tuple[list[LocalFile], dict[str, int]]:
    """Every file under `root` worth transferring, plus how many were skipped and why.

    Junk is always left out; unsupported formats only when `include_unsupported`.
    `unreadable` collects the folders (and files) that are there but could not be read;
    `unseen`, as relative paths, those that need not worry anyone: a link whose target is
    not there, a system folder.
    """
    unreadable = [] if unreadable is None else unreadable
    unseen = [] if unseen is None else unseen
    files: list[LocalFile] = []
    skipped = {"junk": 0, "unsupported": 0}

    # os.walk's order (a folder's files, then each sub-folder in turn), but with the
    # size and date the directory listing already holds: on Windows `DirEntry.stat()`
    # costs no extra call, where `os.stat` per file took 7 s of a 20 s cover check
    # for 96 000 files (2026-12-04), and much more on a cold disk.
    def visit(dirpath: str, prefix: str) -> None:
        try:
            with os.scandir(dirpath) as it:
                entries = list(it)
        except OSError:
            system = _is_system_folder(prefix)
            (unseen if system else unreadable).append(prefix.rstrip("/") if system else dirpath)
            return
        subdirs = []
        for entry in entries:
            try:
                if entry.is_dir():
                    if not entry.is_symlink():  # os.walk does not follow links either
                        subdirs.append(entry)
                    continue
            except OSError:
                unreadable.append(entry.path)
                continue
            kind = classify(entry.name)
            if kind == "junk":
                skipped["junk"] += 1
                continue
            if kind == "unsupported" and not include_unsupported:
                skipped["unsupported"] += 1
                continue
            try:
                st = entry.stat()
            except FileNotFoundError:
                unseen.append(prefix + entry.name)
                continue
            except OSError:
                unreadable.append(entry.path)
                continue
            ap = os.path.join(dirpath, entry.name)
            files.append(LocalFile(prefix + entry.name, ap, st.st_size, kind, st.st_mtime))
        for d in subdirs:
            visit(os.path.join(dirpath, d.name), prefix + d.name + "/")

    visit(root, "")
    return files, skipped


def nfc(rel: str) -> str:
    """`rel` with each accented letter as one character. Unicode also allows two, the letter
    then its accent (NFD, what many files that went through a Mac carry): both read the same."""
    return unicodedata.normalize("NFC", rel)


def path_key(rel: str) -> str:
    """How two relative paths are compared in a local folder: Windows and macOS ignore case,
    so `Album/A.flac` and `album/a.flac` are the same file there, not a copy plus an orphan.
    macOS also ignores how an accent is written (see `nfc`). Windows and Linux do not: there
    the two spellings really are two files."""
    if sys.platform == "darwin":
        return nfc(rel).casefold()
    return rel.casefold() if os.name == "nt" else rel


def loose_key(rel: str) -> str:
    """The same for every way some disk may write one path (case, accents, a dot at the end
    of a folder). Only good for finding names to compare on the disk itself."""
    return "/".join(part.rstrip(". ") for part in nfc(rel).casefold().split("/"))


def _disk_path(root: str, rel: str) -> str:
    return os.path.join(root, *rel.split("/"))


def _names_in(folder: str) -> set[str]:
    return set(os.listdir(folder))


def _same_entry(listed: str, path: str, names_in: Callable[[str], set[str]] = _names_in) -> bool:
    """Is `path` another way to write the listed name `listed`, so that deleting one deletes
    the other? False for two files, and for two names of one file (a hard link): those are
    two entries, and one can go without the other. A doubt says True.

    The folder is listed each time, right before a deletion; a scan passes a `names_in` that
    remembers, or a folder of thousands of files would be listed thousands of times."""
    if not os.path.samefile(listed, path):
        return False
    if not os.path.samefile(os.path.dirname(listed), os.path.dirname(path)):
        return False
    folder, a = os.path.split(listed)
    b = os.path.basename(path)
    if a == b:
        return True
    names = names_in(folder)
    if a not in names:
        return True
    if b in names:
        return False
    # The disk lists `path` under some other name: `listed`, or a hard link beside it?
    return loose_key(a) == loose_key(b) or not any(
        n != a and loose_key(n) == loose_key(b) and os.path.samefile(path, os.path.join(folder, n))
        for n in names
    )


def dest_index(root: str) -> dict[str, DestFile]:
    """Every file already under a local destination, keyed by `path_key`. Nothing is
    filtered: junk left in a copy is part of what a mirror cleans up."""
    out: dict[str, DestFile] = {}
    for dirpath, _dirs, names in os.walk(root):
        for fn in names:
            ap = os.path.join(dirpath, fn)
            rel = os.path.relpath(ap, root).replace(os.sep, "/")
            try:
                st = os.stat(ap)
            except OSError:
                continue
            out[path_key(rel)] = DestFile(rel, ap, st.st_size, st.st_mtime, (st.st_dev, st.st_ino))
    return out


def ensure_dirs(smb: Smb, share: str, rel: str, made: set[str]) -> None:
    """Create every parent folder of `rel` on the share (once per session)."""
    parts = rel.split("/")[:-1]
    cur = ""
    for p in parts:
        cur = f"{cur}/{p}"
        if cur in made:
            continue
        with contextlib.suppress(Exception):
            smb.conn.createDirectory(share, cur)
        made.add(cur)


# ---------- planning ----------


def get_remote(
    cfg: dict, lazy: LazySmb, share: str, refresh: bool, on_progress=None
) -> tuple[dict[str, int], str]:
    """Return (index dict, source label). Uses the cache unless refresh; rebuilds + saves on miss.
    `on_progress(file_count)` is forwarded to the live SMB listing (no-op on a cache hit)."""
    memo = getattr(lazy, "remotes", None)
    if memo is not None and share in memo:
        return memo[share]
    result = None
    if not refresh:
        c = load_cache(cfg, share)
        if c is not None:
            result = c["files"], f"cache {c['built']}"
    if result is None:
        idx, skipped = remote_index(lazy.smb, share, on_progress=on_progress)
        save_cache(cfg, share, idx)
        src = f"live scan, {len(idx)} files" + (f", {skipped} dirs unreadable" if skipped else "")
        result = idx, src
    if memo is not None:
        memo[share] = result
    return result


def player_names(local: Iterable[LocalFile], remote: Iterable[str]) -> list[LocalFile]:
    """`local`, each file under the name the player already has for it.

    The player keeps the two spellings of an accent (see `nfc`) as two files. So a track, or
    the folder a new track goes into, that is already there in the other spelling keeps the
    player's: sent under ours, it would show twice. Two local files never get the same name."""
    files = list(local)
    there: set[str] = set()
    spelled: dict[str, str] = {}
    for rel in remote:
        while rel and rel not in there:  # the file, then each of its folders
            there.add(rel)
            spelled.setdefault(nfc(rel), rel)
            rel = rel.rpartition("/")[0]

    def on_player(rel: str) -> str:
        if rel in there:
            return rel
        known = spelled.get(nfc(rel))
        if known is not None:
            return known
        folder, slash, name = rel.rpartition("/")
        return on_player(folder) + slash + name if slash else rel

    taken = {f.rel for f in files}
    out: list[LocalFile] = []
    for f in files:
        rel = on_player(f.rel)
        if rel != f.rel and rel not in taken:
            taken.add(rel)
            f = f._replace(rel=rel)
        out.append(f)
    return out


def plan_entries(
    local: Iterable[LocalFile], remote: dict[str, int], embedded: dict | None = None
) -> list[PlanEntry]:
    """Which local files are absent from the HAP, or present with a different size.

    A file whose HAP copy got its cover from `covers --apply player` differs in size on
    purpose: `embedded` (see `load_cover_state`) records it, and it is not 'changed'.

    The entries carry the player's own spelling of each name (see `player_names`)."""
    todo: list[PlanEntry] = []
    embedded = embedded or {}
    for f in player_names(local, remote):
        rsize = remote.get(f.rel)
        if rsize is None:
            todo.append(PlanEntry(f.rel, f.path, f.size, "new"))
        elif rsize != f.size and not embedded_matches(embedded.get(f.rel), f.size, f.mtime, rsize):
            todo.append(PlanEntry(f.rel, f.path, f.size, "changed"))
    return todo


def plan_local_entries(local: Iterable[LocalFile], dest: dict[str, DestFile]) -> list[PlanEntry]:
    """Which source files are absent from a local copy, or differ in size or date.

    Unlike the HAP, a local folder gives us modification times, and copies keep them
    (`shutil.copy2`), so a re-tag that happens to keep the byte size is still caught.
    """
    todo: list[PlanEntry] = []
    for f in local:
        d = dest.get(path_key(f.rel))
        if d is None:
            todo.append(PlanEntry(f.rel, f.path, f.size, "new"))
        elif d.size != f.size or abs(d.mtime - f.mtime) > MTIME_SLACK:
            todo.append(PlanEntry(f.rel, f.path, f.size, "changed"))
    return todo


def _adopt_other_spellings(files: list[LocalFile], dest: dict[str, DestFile], root: str) -> None:
    """File each entry of the copy under the wanted name its disk also answers to.

    `path_key` goes by the system, but the disk decides: a USB stick under Linux ignores case.
    Without this, such a file would be both copied again and called extra, on every run."""
    wanted = {path_key(f.rel) for f in files}
    extra: dict[str, list[str]] = {}
    for key, d in dest.items():
        if key not in wanted:
            extra.setdefault(loose_key(d.rel), []).append(key)
    names_in = functools.cache(_names_in)
    for f in files if extra else ():
        if path_key(f.rel) in dest:
            continue
        keys = extra.get(loose_key(f.rel), [])
        for key in keys:
            with contextlib.suppress(OSError):  # not in the copy under this name: a new file
                if _same_entry(dest[key].path, _disk_path(root, f.rel), names_in):
                    dest[path_key(f.rel)] = dest.pop(key)
                    keys.remove(key)
                    break


def _to_compare(
    wanted: Iterable[str], dest: dict[str, DestFile], orphans: list[DestFile]
) -> list[str]:
    """The wanted names that could lead to one of the `orphans`: see `_wanted_check`.

    Among them, any with the same file behind it: a link, or a folder the copy shows under two
    names (a bind mount, a Windows junction)."""
    if not orphans:
        return []
    listed = {d.rel: d for d in dest.values()}
    close = {loose_key(d.rel) for d in orphans}
    ids = {d.file_id for d in orphans}

    def may_lead_there(rel: str) -> bool:
        d = listed.get(rel)
        if d is None or loose_key(rel) in close:
            return True
        return d.file_id in ids

    return [rel for rel in wanted if may_lead_there(rel)]


def _inside(a: str, b: str) -> bool:
    """Is folder `a` the same as, or inside, folder `b`? The disk has the last word: one
    folder can be written two ways (case, accents, a link)."""
    na, nb = os.path.normcase(os.path.abspath(a)), os.path.normcase(os.path.abspath(b))
    if na == nb or na.startswith(nb.rstrip(os.sep) + os.sep):
        return True
    real = Path(os.path.realpath(a))
    for folder in (real, *real.parents):
        with contextlib.suppress(OSError):  # not created yet
            if os.path.samefile(folder, b):
                return True
    return False


def local_map_problem(m: dict) -> str | None:
    """Why a local-copy map cannot run, or None. One of:

    - 'source_missing'   the source folder is not there
    - 'dest_unreachable' the destination's drive is not there (a backup disk unplugged)
    - 'overlap'          one folder is inside the other: copying would feed on itself
    """
    src, dest = os.path.abspath(m["local"]), os.path.abspath(m["dest"])
    if not os.path.isdir(src):
        return "source_missing"
    if not os.path.isdir(dest) and not os.path.isdir(os.path.splitdrive(dest)[0] + os.sep):
        return "dest_unreachable"
    if _inside(src, dest) or _inside(dest, src):
        return "overlap"
    return None


def mass_delete(files: int, dest: int, orphans: int) -> bool:
    """Would a mirror's deletions look like a wrong source rather than a clean-up?"""
    if not orphans:
        return False
    if files == 0:
        return True
    return dest >= MASS_DELETE_MIN and orphans > MASS_DELETE_RATIO * dest


def scan_local_map(
    m: dict, on_scan=None, new_only: bool = False, allow_mass_delete: bool = False
) -> dict | None:
    """Build the plan for one local copy: what to copy, and what is extra in the copy."""
    problem = local_map_problem(m)
    if problem is not None:
        what = {
            "source_missing": f"local folder not found: {os.path.abspath(m['local'])}",
            "dest_unreachable": f"destination not reachable (disk unplugged?): {m['dest']}",
            "overlap": f"source and destination are inside each other: {m['local']} / {m['dest']}",
        }[problem]
        print(f"  ! {what}")
        return None
    local_root, dest_root = os.path.abspath(m["local"]), os.path.abspath(m["dest"])
    mode = m.get("delete", "keep")
    # A backup carries every format; only junk is left out.
    unreadable: list[str] = []
    unseen: list[str] = []
    files, skipped = local_index(local_root, True, unreadable, unseen)
    dest = dest_index(dest_root) if os.path.isdir(dest_root) else {}
    _adopt_other_spellings(files, dest, dest_root)
    wanted = {path_key(f.rel) for f in files}
    orphans = sorted((d for k, d in dest.items() if k not in wanted), key=lambda d: d.rel.lower())
    s = {
        "kind": "local",
        "local": local_root,
        "dest": dest_root,
        "target": dest_root,
        "delete": mode,
        "remote": {d.rel: d.size for d in dest.values()},
        "source": "local folder",
        "todo": plan_local_entries(files, dest),
        "orphans": orphans if mode != "keep" else [],
        "compare": _to_compare([*(f.rel for f in files), *unseen], dest, orphans)
        if mode == "mirror"
        else [],
        "unseen": unseen,  # what the copy has under these names stays
        "held": mode == "mirror"
        and not allow_mass_delete
        and mass_delete(len(files), len(dest), len(orphans)),
        # What could not be read may hold any file of the copy: nothing is deleted.
        "unreadable": unreadable,
        "skipped": skipped,
        "new_only": new_only,
    }
    (on_scan or print_scan)(s)
    return s


def is_local_scan(s: dict) -> bool:
    return s.get("kind") == "local"


def scan_target(s: dict) -> str:
    """The share name, or the destination folder of a local copy."""
    return s.get("target") or s["share"]


def deletions(s: dict) -> list[DestFile]:
    """The files a sync will delete: only a mirror's, and only when not held back."""
    if not is_local_scan(s) or s.get("delete") != "mirror":
        return []
    if s.get("held") or s.get("unreadable"):
        return []
    return s["orphans"]


def pending(s: dict) -> int:
    """Copies plus deletions still to do for one scan."""
    return len(actionable(s)) + len(deletions(s))


def scan_map(
    cfg: dict,
    lazy: LazySmb,
    m: dict,
    include_unsupported: bool,
    refresh: bool,
    on_scan=None,
    on_progress=None,
    new_only: bool = False,
    allow_mass_delete: bool = False,
) -> dict | None:
    """Build the transfer plan for one map. `on_scan(s)` reports the result (defaults to
    printing it for the CLI; the GUI passes its own callback). `on_progress(file_count)` is
    forwarded to the remote listing so a GUI can show progress during the slow SMB1 scan.
    `new_only` records the add-only intent so the display and the transfer both honor it.
    A map with a `dest` is a local copy and goes to `scan_local_map` (no SMB involved)."""
    if is_local_map(m):
        return scan_local_map(
            m, on_scan=on_scan, new_only=new_only, allow_mass_delete=allow_mass_delete
        )
    local_root = os.path.abspath(m["local"])
    share = m["share"]
    if not os.path.isdir(local_root):
        print(f"  ! local folder not found: {local_root}")
        return None
    remote, source = get_remote(cfg, lazy, share, refresh, on_progress=on_progress)
    files, skipped = local_index(local_root, include_unsupported)
    s = {
        "kind": "hap",
        "local": local_root,
        "share": share,
        "target": share,
        "remote": remote,
        "source": source,
        "todo": plan_entries(files, remote, load_cover_state(cfg, share)["embedded"]),
        "skipped": skipped,
        "new_only": new_only,
    }
    (on_scan or print_scan)(s)
    return s


def _as_entries(todo: Iterable) -> list[PlanEntry]:
    """Plan entries as PlanEntry objects; plain 4-tuples (older callers, tests) are wrapped."""
    return [t if isinstance(t, PlanEntry) else PlanEntry(*t) for t in todo]


def actionable(s: dict) -> list[PlanEntry]:
    """The todo entries that will actually transfer. With `new_only`, 'changed' files (already
    on the HAP, just different bytes) are kept as-is and skipped — only genuinely new files go."""
    todo = _as_entries(s["todo"])
    if s.get("new_only"):
        return [t for t in todo if t.status == "new"]
    return todo


def split_plan(todo: Iterable[PlanEntry]) -> tuple[list[PlanEntry], list[PlanEntry]]:
    """(changed, new), each sorted by path, case-insensitively."""
    entries = _as_entries(todo)
    changed = sorted((t for t in entries if t.status == "changed"), key=lambda t: t.rel.lower())
    new = sorted((t for t in entries if t.status == "new"), key=lambda t: t.rel.lower())
    return changed, new


def describe_changed(entry: PlanEntry, remote: dict[str, int], where: str = "HAP") -> str:
    """`local 5.1 MB vs HAP 5.0 MB, Δ+12.0 KB` — so a re-tag and a re-rip look different."""
    rsize = remote.get(entry.rel)
    if rsize is None:
        return human_size(entry.size)
    delta = entry.size - rsize
    if delta == 0 and where != "HAP":
        return f"{human_size(entry.size)}, date differs"
    sign = "+" if delta >= 0 else "-"
    return (
        f"local {human_size(entry.size)} vs {where} {human_size(rsize)}, "
        f"Δ{sign}{human_size(abs(delta))}"
    )


def _where(s: dict) -> str:
    return "copy" if is_local_scan(s) else "HAP"


def orphan_heading(s: dict) -> str | None:
    """The plan's line above the files that are in a local copy but no longer in its source."""
    orphans = s.get("orphans") or []
    if not orphans:
        return None
    n = len(orphans)
    if s.get("delete") == "list":
        return f"EXTRA ({n}) — in the copy, not in the source; listed only, nothing is deleted:"
    if s.get("unreadable"):
        return (
            f"EXTRA ({n}) — NOTHING IS DELETED: {len(s['unreadable'])} folder(s) or "
            f"file(s) of the source could not be read ({s['unreadable'][0]}), so what is extra "
            "is not certain. Make it readable, or choose a more precise source folder. The "
            "copies go on as usual:"
        )
    if s.get("held"):
        return (
            f"EXTRA ({n} of {len(s['remote'])} files) — deletion HELD BACK: that is more than "
            "half the copy (or the source is empty), so the source may be wrong. Check it, then "
            "run `hap_sync sync --allow-mass-delete`, or delete by hand:"
        )
    return f"EXTRA ({n}) — in the copy, not in the source; will be DELETED (mirror):"


def print_scan(s: dict) -> None:
    todo, remote = s["todo"], s["remote"]
    tot = sum(t[2] for t in todo)
    where = _where(s)
    print(f"  {s['local']}  ->  {scan_target(s)}   [{s['source']}]")
    print(
        f"    {'copy' if is_local_scan(s) else 'remote'} has {len(remote)} files; "
        f"to transfer: {len(todo)} ({human_size(tot)})"
        f"   [skipped junk={s['skipped']['junk']}, unsupported={s['skipped']['unsupported']}]"
    )
    changed, new = split_plan(todo)
    # CHANGED = path already on the HAP but the byte size differs (usually a re-tag). Show both
    # sizes + the delta so it's obvious whether the audio really changed or it's just metadata.
    if changed:
        tag = (
            f"SKIPPED, kept as-is on the {where} (--new-only)"
            if s.get("new_only")
            else f"already on the {where}, bytes differ"
        )
        print(f"    CHANGED ({len(changed)}) — {tag}:")
        for entry in changed:
            print(f"      ~ {entry.rel}  ({describe_changed(entry, remote, where)})")
    if new:
        print(f"    NEW ({len(new)}):")
        for entry in new:
            print(f"      + {entry.rel}  ({human_size(entry.size)})")
    heading = orphan_heading(s)
    if heading:
        print(f"    {heading}")
        for d in s["orphans"]:
            print(f"      - {d.rel}  ({human_size(d.size)})")


def plan_file_lines(s: dict) -> list[str]:
    """The complete plan for one map, as text: nothing hidden behind a display cap."""
    todo, remote = s["todo"], s["remote"]
    actionable_entries = actionable(s)
    xfer = sum(t.size for t in actionable_entries)
    changed, new = split_plan(todo)
    where = _where(s)
    lines = [
        f"Transfer plan   {s['local']}  ->  {scan_target(s)}",
        f"{'copy' if is_local_scan(s) else 'remote library'}: {len(remote)} files | "
        f"would transfer: {len(actionable_entries)} ({human_size(xfer)})"
        + ("  [new-only: changed files listed below are skipped]" if s.get("new_only") else ""),
        "",
    ]
    if changed:
        lines.append(f"CHANGED ({len(changed)}) — already on the {where}, bytes differ:")
        lines += [f"~ {e.rel}  ({describe_changed(e, remote, where)})" for e in changed]
        lines.append("")
    if new:
        lines.append(f"NEW ({len(new)}):")
        lines += [f"+ {e.rel}  ({human_size(e.size)})" for e in new]
    heading = orphan_heading(s)
    if heading:
        lines += ["", heading]
        lines += [f"- {d.rel}  ({human_size(d.size)})" for d in s["orphans"]]
    return lines


def write_plan_file(s: dict, folder: str | os.PathLike) -> Path:
    """Save `plan_file_lines(s)` as `hap_plan_<target>.txt` in `folder`; returns the path."""
    path = Path(folder) / f"hap_plan_{safe_name(scan_target(s))}.txt"
    path.write_text("\n".join(plan_file_lines(s)) + "\n", encoding="utf-8")
    return path


def selected_maps(cfg: dict, only: str | None) -> list[dict]:
    """The maps to act on: all of them, or just the one feeding `only` (a share or a dest)."""
    return [m for m in cfg["maps"] if not only or map_target(m) == only]


def scan_all(cfg: dict, lazy: LazySmb, args: argparse.Namespace) -> list[dict]:
    new_only = getattr(args, "new_only", False)
    allow_mass_delete = getattr(args, "allow_mass_delete", False)
    # The HAP comes first: keeping the player up to date is the point; copies follow.
    maps = sorted(selected_maps(cfg, getattr(args, "only", None)), key=is_local_map)
    scans = []
    for m in maps:
        s = scan_map(
            cfg,
            lazy,
            m,
            args.all,
            args.refresh,
            new_only=new_only,
            allow_mass_delete=allow_mass_delete,
        )
        if s is not None:
            scans.append(s)
    return scans


def jobs_for(scans: Iterable[dict]) -> list[Job]:
    """The HAP uploads; local copies are done by `sync_local`, one scan at a time."""
    return [
        Job(s["share"], t.rel, t.path, t.size)
        for s in scans
        if not is_local_scan(s)
        for t in actionable(s)
    ]


def plan_totals(scans: Iterable[dict]) -> tuple[int, int]:
    """(files to transfer or copy, files a mirror will delete), across every scan."""
    scans = list(scans)
    return sum(len(actionable(s)) for s in scans), sum(len(deletions(s)) for s in scans)


# ---------- transfer ----------


def transfer(
    smb: Smb, jobs: list[Job], index_by_share: dict, on_event=None, should_cancel=None
) -> tuple[int, int]:
    """Upload `jobs` over a fresh SMB1 session.

    Each successful upload is folded into `index_by_share[share]` (the cache map) so the
    caller can persist it and skip these files next run. `on_event(kind, **data)` fires for
    progress — kinds: 'file_done' / 'file_failed' / 'cancelled' (the CLI prints them, the GUI
    drives a progress bar). `should_cancel()` is polled between files for cooperative abort.
    Returns (done, failed). Same retry-on-fresh-connection logic the CLI always used.
    """
    on_event = on_event or (lambda *a, **k: None)
    total = len(jobs)
    made: set[str] = set()
    done = failed = 0
    for i, job in enumerate((j if isinstance(j, Job) else Job(*j) for j in jobs), 1):
        if should_cancel and should_cancel():
            on_event("cancelled", i=i, total=total)
            break
        # A fresh session per file: the HAP's SMB1 stack desyncs if a single connection is
        # reused across many stores, so we never let it live long enough to drift.
        smb.reconnect()
        made.clear()
        ensure_dirs(smb, job.share, job.rel, made)
        ok = False
        for attempt in (1, 2):  # retry once on a fresh connection
            try:
                with open(job.path, "rb") as fp:
                    smb.conn.storeFile(job.share, "/" + job.rel, fp)
                ok = True
                break
            except Exception as e:
                if attempt == 1:
                    smb.reconnect()
                    made.clear()
                    ensure_dirs(smb, job.share, job.rel, made)
                else:
                    failed += 1
                    on_event(
                        "file_failed", i=i, total=total, share=job.share, rel=job.rel, error=str(e)
                    )
        if ok:
            done += 1
            index_by_share[job.share][job.rel] = job.size  # fold into the cache
            on_event("file_done", i=i, total=total, share=job.share, rel=job.rel, size=job.size)
    return done, failed


def unreachable_shares(smb: Smb, shares: Iterable[str]) -> list[str]:
    """The shares the HAP does not serve right now.

    The plan comes from the cache, so it can list fifty files for `HAP_External` while
    the USB disk is not mounted (the HAP waits for a confirmation on its front screen).
    Without this check every one of those uploads fails on its own, fifty times over.
    """
    bad = []
    for share in shares:
        try:
            smb.conn.listPath(share, "/")
        except Exception:
            smb.reconnect()
            try:
                smb.conn.listPath(share, "/")
            except Exception:
                bad.append(share)
    return bad


def _copy_file(src: str, dst: str) -> None:
    """Copy with its dates, under a temporary name first (see PART_SUFFIX)."""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    part = dst + PART_SUFFIX
    shutil.copy2(src, part)
    os.replace(part, dst)


def _is_folder_link(path: str) -> bool:
    st = os.lstat(path)
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_reparse_tag", 0) == JUNCTION_TAG


def _prune_empty_dirs(root: str, start: str) -> None:
    """Remove `start` and its parents while they are empty, stopping at `root` or at a link:
    Windows removes a link to a folder even when that folder is full, and with it the name
    its files are wanted under."""
    root = os.path.normcase(os.path.abspath(root))
    d = os.path.abspath(start)
    while os.path.normcase(d) != root and _inside(d, root):
        try:
            if _is_folder_link(d):
                return
            os.rmdir(d)  # fails, harmlessly, as soon as the folder still holds something
        except OSError:
            return
        d = os.path.dirname(d)


def _source_may_have(s: dict, rel: str, lookalikes: Iterable[str]) -> bool:
    """Is `rel` in the source, or can we not tell? The plan may be old by now, and a folder
    that could not be read left all its files out of it: neither makes a file extra."""
    if classify(rel.rpartition("/")[2]) == "junk":
        return False  # never copied: junk in a copy is there to be cleaned up
    source = s["local"]
    path = _disk_path(source, rel)
    try:
        if stat.S_ISDIR(os.lstat(path).st_mode):
            return False
    except (FileNotFoundError, NotADirectoryError):
        return not os.path.isdir(source)  # the source's disk is gone, not the file
    except OSError:
        return True
    # A source that ignores case still answers to `Album` once it is renamed `ALBUM`: that is
    # the wanted file, and the old name is extra as long as the new one is in the copy.
    for other in lookalikes:
        with contextlib.suppress(OSError):
            if _same_entry(_disk_path(source, other), path) and os.path.isfile(
                _disk_path(s["dest"], other)
            ):
                return False
    return True


def _wanted_check(s: dict) -> Callable[[DestFile], bool]:
    """The last look before a mirror deletes a file: is it, after all, one we want?

    Names are not enough. Depending on its disk, one file answers to several names (case,
    accents, a dot at the end of a folder), so what was just copied may be the very file the
    plan calls extra. The disk is asked, once the copies are done. A doubt keeps the file.
    """
    by_id: dict[tuple[int, int], list[str]] = {}
    by_name: dict[str, list[str]] = {}
    for rel in s.get("compare", ()):
        by_name.setdefault(loose_key(rel), []).append(rel)
        path = _disk_path(s["dest"], rel)
        with contextlib.suppress(OSError):  # its copy failed
            st = os.stat(path)
            by_id.setdefault((st.st_dev, st.st_ino), []).append(path)

    unseen = {loose_key(rel) for rel in s.get("unseen", ())}

    def under_unseen(rel: str) -> bool:
        parts = loose_key(rel).split("/")
        return any("/".join(parts[:n]) in unseen for n in range(1, len(parts) + 1))

    def leads_to(path: str, d: DestFile) -> bool:
        if os.path.islink(path):
            return os.path.samefile(path, d.path)
        return _same_entry(d.path, path)

    def wanted(d: DestFile) -> bool:
        if unseen and under_unseen(d.rel):
            return True
        lookalikes = by_name.get(loose_key(d.rel), [])
        if _source_may_have(s, d.rel, lookalikes):
            return True
        if not os.path.lexists(d.path):
            return False  # already gone: the deletion will say so
        try:
            st = os.stat(d.path)
            # By name too: some disks (FAT) number their files afresh each time.
            paths = [_disk_path(s["dest"], rel) for rel in lookalikes]
            paths += by_id.get((st.st_dev, st.st_ino), [])
            return any(leads_to(path, d) for path in paths)
        except OSError:
            return True  # e.g. the new spelling could not be copied: keep the old one

    return wanted


def sync_local(s: dict, on_event=None, should_cancel=None) -> tuple[int, int, int]:
    """Carry out one local-copy scan: copy what is new or changed, then, for a mirror,
    delete what is no longer in the source. Copies come first, so an interrupted run
    never leaves the copy with less than it had. Nothing is deleted before `_wanted_check`.

    `on_event(kind, **data)` reports 'file_done' / 'file_failed' / 'file_deleted' /
    'file_kept' / 'delete_failed' / 'cancelled', with `share` set to the destination folder so the
    same display code serves both kinds of target. Returns (copied, failed, deleted).
    """
    on_event = on_event or (lambda *a, **k: None)
    dest = s["dest"]
    copies, removals = actionable(s), deletions(s)
    total = len(copies) + len(removals)
    done = failed = deleted = 0
    i = 0
    for entry in copies:
        i += 1
        if should_cancel and should_cancel():
            on_event("cancelled", i=i, total=total)
            return done, failed, deleted
        try:
            _copy_file(entry.path, os.path.join(dest, *entry.rel.split("/")))
        except OSError as e:
            failed += 1
            on_event("file_failed", i=i, total=total, share=dest, rel=entry.rel, error=str(e))
            continue
        done += 1
        on_event("file_done", i=i, total=total, share=dest, rel=entry.rel, size=entry.size)
    wanted = _wanted_check(s) if removals else None
    for d in removals:
        i += 1
        if should_cancel and should_cancel():
            on_event("cancelled", i=i, total=total)
            break
        if wanted is not None and wanted(d):
            on_event("file_kept", i=i, total=total, share=dest, rel=d.rel)
            continue
        try:
            os.remove(d.path)
        except OSError as e:
            failed += 1
            on_event("delete_failed", i=i, total=total, share=dest, rel=d.rel, error=str(e))
            continue
        deleted += 1
        _prune_empty_dirs(dest, os.path.dirname(d.path))
        on_event("file_deleted", i=i, total=total, share=dest, rel=d.rel, size=d.size)
    return done, failed, deleted


# ---------- album covers ----------
# The audit (hap_covers) finds the albums whose files carry no picture and the cover
# MusicBrainz has for them; `apply_covers` writes it into the files (hap_embed), where
# the owner chose: the HAP's copies, their own files, or both.


class CoverAudit(NamedTuple):
    """What `audit_covers` found, and what `apply_covers` needs to act on it."""

    albums: list  # every album folder checked (hap_covers.AuditAlbum)
    missing: list  # the ones without a cover, with what was found for each
    remotes: dict  # share -> the HAP's file index (updated as covers are applied)
    states: dict  # share -> load_cover_state()
    finder: hap_covers.CoverFinder


#: The cover state is written every this many files read on the share, so a check
#: that is stopped or cut off keeps what it learned (it used to be written only at
#: the end of a share: an interrupted first check started again from nothing).
COVER_STATE_SAVE_EVERY = 25


def _smb_reader_factory(lazy: LazySmb, share: str, state: dict, save=None):
    """read_remote(rel, size) -> Tags for the audit: the cached answer, else the share.

    `save()` is called every COVER_STATE_SAVE_EVERY new answers."""
    broken: list[str] = []
    unsaved = [0]

    def read_remote(rel: str, size: int) -> hap_covers.Tags:
        hit = state["art"].get(rel)
        if isinstance(hit, list) and len(hit) == 5 and hit[0] == size:
            return hap_covers.Tags(hit[2], hit[3], hit[4], bool(hit[1]))
        if broken:  # one failed connection is enough: do not wait on it for every album
            raise SmbError(broken[0])
        try:
            conn = lazy.smb.conn
        except SmbError as e:
            broken.append(str(e))
            raise
        tags = hap_covers.read_tags(hap_covers.SmbReader(conn, share, "/" + rel, size), rel, size)
        state["art"][rel] = [size, tags.picture, tags.artist, tags.album_artist, tags.album]
        unsaved[0] += 1
        if save is not None and unsaved[0] >= COVER_STATE_SAVE_EVERY:
            unsaved[0] = 0
            with contextlib.suppress(OSError):
                save()
        return tags

    return read_remote


def player_cover_index(cfg: dict, on_event=None, client=None) -> dict[int, dict[str, bool]]:
    """Which album folders the player already shows with a cover, from its own catalogue.

    The catalogue (`hap_db`) is brought up to date first: an answer of "nothing
    changed" when it is current, a small diff, or one 60 MB copy (15 s) the first
    time. {} when the player does not hand it over: the check then reads the files,
    as it always did.
    """
    emit = on_event or (lambda *a, **k: None)
    host = cfg.get("host") or ""
    if not host:
        return {}
    path = hap_db.cache_path(host)
    emit("covers_catalogue")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # A short answer time: a sleeping player must not hold the check for minutes.
        hap_db.sync(client or hap_db.DatabaseClient(host, timeout=15.0), path, max_full=1)
    except Exception as e:  # player busy or asleep, old firmware: an older copy still helps
        emit("covers_catalogue_failed", error=str(e))
    if not path.exists():
        return {}
    try:
        return hap_db.folder_art(path)
    except Exception as e:  # a damaged copy: read the files instead
        emit("covers_catalogue_failed", error=str(e))
        return {}


def audit_covers(
    cfg: dict,
    lazy: LazySmb,
    maps: list[dict],
    refresh: bool = False,
    on_event=None,
    should_cancel=None,
    finder: hap_covers.CoverFinder | None = None,
    player_art: dict[int, dict[str, bool]] | None = None,
) -> CoverAudit:
    """Check the covers of every album of the HAP maps. Writes nothing but caches.

    `player_art` (`player_cover_index`) settles at once every album folder the
    player already shows with a cover; only the others are read. Without it, the
    first tracks of every album are read, as before.
    """
    finder = finder or hap_covers.CoverFinder(cache_dir(cfg))
    albums: list = []
    remotes: dict = {}
    states: dict = {}
    readers: dict = {}
    for m in maps:
        if is_local_map(m) or not os.path.isdir(m["local"]):
            continue
        share = m["share"]
        if share not in remotes:
            remotes[share] = get_remote(cfg, lazy, share, refresh)[0]
            states[share] = load_cover_state(cfg, share)

            def save(share=share) -> None:
                save_cover_state(cfg, share, states[share])

            readers[share] = _smb_reader_factory(lazy, share, states[share], save)
        files, _skipped = local_index(os.path.abspath(m["local"]), include_unsupported=False)
        files = player_names(files, remotes[share])  # one album, however its accents are written
        albums += hap_covers.album_folders(share, ((f.rel, f.path) for f in files), remotes[share])
    missing: list = []
    for share in remotes:
        state = states[share]

        def on_hap(rel: str, size: int, state=state) -> bool:
            if rel in state["embedded"] and state["embedded"][rel][2] == size:
                return True
            hit = state["art"].get(rel)
            return isinstance(hit, list) and len(hit) == 5 and hit[0] == size and bool(hit[1])

        mine = [a for a in albums if a.target == share]
        shown = hap_db.match_share(player_art, remotes[share]) if player_art else {}

        def player_shows(a, shown=shown) -> bool:
            return bool(a.remote) and shown.get(hap_db.folder_key(a.rel), False)

        try:
            missing += hap_covers.audit(
                mine,
                finder,
                readers[share],
                on_hap,
                on_event=on_event,
                should_cancel=should_cancel,
                player_shows=player_shows if shown else None,
            )
        finally:
            with contextlib.suppress(OSError):
                save_cover_state(cfg, share, state)
    report = CoverAudit(albums, missing, remotes, states, finder)
    if not (should_cancel and should_cancel()):
        with contextlib.suppress(OSError):
            save_cover_summary(cfg, report)
    return report


def cover_summary_file(cfg: dict, create: bool = False) -> Path:
    return cache_dir(cfg, create=create) / "covers-last-check.json"


def save_cover_summary(cfg: dict, report: CoverAudit) -> None:
    """The last finished check, in words, so the Covers tab shows it at once next time."""
    n = hap_covers.counts(report.albums, report.missing)
    rows = [
        {
            "rel": a.rel,
            "artist": a.artist,
            "album": a.album,
            "status": a.status,
            "detail": a.detail,
            "found": a.found,
        }
        for a in report.missing
    ]
    data = {"when": local_timestamp(), "have": n["have"], "missing": rows}
    write_json(cover_summary_file(cfg, create=True), data, atomic=True)


def load_cover_summary(cfg: dict) -> dict | None:
    """The last finished check ({when, have, missing: [rows]}), or None."""
    data = read_json_dict(cover_summary_file(cfg))
    if not data or not isinstance(data.get("missing"), list):
        return None
    return data


def smb_replace(smb: Smb, share: str, rel: str, path: str, exists: bool) -> None:
    """Put the local file `path` on the share as `rel`, never leaving a half file there:
    upload under a temporary name, move the old file aside, rename, then delete the old
    one. A fresh connection per file and one retry, as `transfer` does."""
    final, tmp, old = "/" + rel, "/" + rel + PART_SUFFIX, "/" + rel + ".hapsync_old"
    for attempt in (1, 2):
        try:
            smb.reconnect()
            ensure_dirs(smb, share, rel, set())
            with open(path, "rb") as fp:
                smb.conn.storeFile(share, tmp, fp)
            break
        except Exception:
            if attempt == 2:
                with contextlib.suppress(Exception):
                    smb.conn.deleteFiles(share, tmp)
                raise
    if exists:
        smb.conn.rename(share, final, old)
    try:
        smb.conn.rename(share, tmp, final)
    except Exception:
        if exists:
            with contextlib.suppress(Exception):
                smb.conn.rename(share, old, final)
        with contextlib.suppress(Exception):
            smb.conn.deleteFiles(share, tmp)
        raise
    if exists:
        with contextlib.suppress(Exception):
            smb.conn.deleteFiles(share, old)


def _download(smb: Smb, share: str, rel: str, path: str) -> None:
    for attempt in (1, 2):
        try:
            smb.reconnect()
            with open(path, "wb") as fp:
                smb.conn.retrieveFile(share, "/" + rel, fp)
            return
        except Exception:
            if attempt == 2:
                raise


class CoverApplyResult(NamedTuple):
    albums: int  # albums that got their cover
    files: int  # files rewritten (yours and the HAP's)
    failed: int  # files that could not be
    backup: str  # where your originals were copied ('' when none was)
    #: Every file rewritten: ("files", the path of yours) or ("player", "<share>/<rel>").
    changed: list = []  # a NamedTuple default, never mutated


def _apply_album(a, jpeg: bytes, where: str, ctx: dict) -> tuple[int, int]:
    """Embed `jpeg` in one album's tracks. Returns (files done, files failed)."""
    share, remote, state = a.target, ctx["remotes"][a.target], ctx["states"][a.target]
    done = failed = 0
    local_rels = {rel for rel, _ in a.local}

    def hap(path: str, rel: str) -> None:
        smb_replace(ctx["lazy"].smb, share, rel, path, rel in remote)
        remote[rel] = os.path.getsize(path)

    for rel, path in a.local:
        try:
            if hap_covers.read_file_tags(path).picture:
                continue
            if where in ("files", "both"):
                backup = os.path.join(ctx["backup"], safe_name(share), *rel.split("/"))
                hap_embed.embed_in_place(path, jpeg, backup=backup)
                state["embedded"].pop(rel, None)
                ctx["changed"].append(("files", path))
                if where == "both":
                    hap(path, rel)
                    ctx["changed"].append(("player", f"{share}/{rel}"))
            else:  # the HAP's copy only: embed into a staged copy, send that
                staged = os.path.join(ctx["staging"], "track" + os.path.splitext(rel)[1])
                hap_embed.embed_file(path, staged, jpeg)
                try:
                    hap(staged, rel)
                finally:
                    os.remove(staged)
                ctx["changed"].append(("player", f"{share}/{rel}"))
                st = os.stat(path)
                state["embedded"][rel] = [st.st_size, st.st_mtime, remote[rel]]
            done += 1
            ctx["emit"]("cover_file", rel=rel, share=share)
        except Exception as e:  # one track's failure must not stop the others
            failed += 1
            ctx["emit"]("cover_file_failed", rel=rel, share=share, error=str(e))
    for rel, _size in a.remote:
        if rel in local_rels or where == "files":
            continue
        down = os.path.join(ctx["staging"], "down" + os.path.splitext(rel)[1])
        staged = os.path.join(ctx["staging"], "track" + os.path.splitext(rel)[1])
        try:
            _download(ctx["lazy"].smb, share, rel, down)
            if hap_covers.read_file_tags(down).picture:
                continue
            hap_embed.embed_file(down, staged, jpeg)
            hap(staged, rel)
            ctx["changed"].append(("player", f"{share}/{rel}"))
            t = hap_covers.read_file_tags(staged)
            state["art"][rel] = [remote[rel], True, t.artist, t.album_artist, t.album]
            done += 1
            ctx["emit"]("cover_file", rel=rel, share=share)
        except Exception as e:  # one track's failure must not stop the others
            failed += 1
            ctx["emit"]("cover_file_failed", rel=rel, share=share, error=str(e))
        finally:
            for p in (down, staged):
                with contextlib.suppress(OSError):
                    os.remove(p)
    return done, failed


def apply_covers(
    cfg: dict,
    lazy: LazySmb,
    report: CoverAudit,
    chosen: list,
    where: str,
    on_event=None,
    should_cancel=None,
) -> CoverApplyResult:
    """Embed each chosen album's cover, one file at a time.

    where   'player': the HAP's copies only. Your files stay as they are; the plan
                      remembers the pair so the next sync does not copy them back.
            'files':  your files (each original copied first to
                      `.hap_sync_cache/cover-backups/<date>/`); the next sync sends them.
            'both':   your files as above, and the HAP's copies now.
    An album only on the HAP has no file of yours: 'files' skips it ('cover_not_local').
    Events: 'cover_album' (i, total, album), 'cover_file' / 'cover_file_failed',
    'cover_not_local' (album), 'cover_album_failed' (album, error), 'cancelled'.
    """
    if where not in COVER_TARGETS:
        raise ValueError(f"where must be one of {', '.join(COVER_TARGETS)}")
    emit = on_event or (lambda *a, **k: None)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    backup = str(cache_dir(cfg) / "cover-backups" / stamp)
    albums_done = files = failed = 0
    with tempfile.TemporaryDirectory(dir=cache_dir(cfg), prefix="staging-") as staging:
        ctx = {
            "lazy": lazy,
            "remotes": report.remotes,
            "states": report.states,
            "backup": backup,
            "staging": staging,
            "emit": emit,
            "changed": [],
        }
        for i, a in enumerate(chosen, 1):
            if should_cancel and should_cancel():
                emit("cancelled", i=i, total=len(chosen))
                break
            emit("cover_album", i=i, total=len(chosen), album=a)
            if where == "files" and not a.local:
                emit("cover_not_local", album=a)
                continue
            try:
                # The owner's own image (the cover editor), else the archive's.
                jpeg = a.custom or report.finder.image(a.look)
            except (hap_covers.Offline, hap_covers.Transient, hap_covers.NotFound) as e:
                emit("cover_album_failed", album=a, error=str(e) or "offline")
                failed += 1
                continue
            d, f = _apply_album(a, jpeg, where, ctx)
            files, failed = files + d, failed + f
            albums_done += 1 if d and not f else 0
            share = a.target
            with contextlib.suppress(OSError):
                save_cover_state(cfg, share, report.states[share])
                if where != "files":
                    save_cache(cfg, share, report.remotes[share])
        changed = ctx["changed"]
    used = os.path.isdir(backup)
    return CoverApplyResult(albums_done, files, failed, backup if used else "", changed)


def cover_change_roots(cfg: dict, result: CoverApplyResult) -> tuple[list[str], list[str]]:
    """(your music folders touched, the HAP's shares touched), for the sentence that
    says where the files changed."""
    mine: list[str] = []
    shares: list[str] = []
    roots = [os.path.abspath(m["local"]) for m in cfg.get("maps") or [] if m.get("local")]
    for place, path in result.changed:
        if place == "files":
            full = os.path.abspath(path)
            root = next(
                (r for r in roots if full == r or full.startswith(r.rstrip(os.sep) + os.sep)),
                os.path.dirname(full),
            )
            if root not in mine:
                mine.append(root)
        else:
            share = path.split("/", 1)[0]
            if share not in shares:
                shares.append(share)
    return mine, shares


def write_cover_changes(cfg: dict, result: CoverApplyResult, mine: str, player: str) -> str:
    """The full list of rewritten files, next to the settings; returns its path ('' if none).

    `mine` and `player` are the two headings, in the owner's language."""
    if not result.changed:
        return ""
    lines: list[str] = []
    for place, title in (("files", mine), ("player", player)):
        paths = [p for kind, p in result.changed if kind == place]
        if not paths:
            continue
        if place == "player":
            title += f" (//{cfg.get('host', '')}/)"
        lines += [title, *paths, ""]
    out = cache_dir(cfg) / f"cover-changes-{time.strftime('%Y%m%d-%H%M%S')}.txt"
    out.write_bytes("\n".join(lines).encode("utf-8"))
    return str(out)


# ---------- commands ----------


def cmd_plan(cfg: dict, args: argparse.Namespace) -> int:
    lazy = LazySmb(cfg["host"])
    new_only = getattr(args, "new_only", False)
    try:
        total, removals = plan_totals(scan_all(cfg, lazy, args))
        print(
            f"\nPlan: {total} file(s) would transfer"
            + (f", {removals} would be deleted from local copies (mirror)" if removals else "")
            + ". Run `sync` to do it."
            + ("  (--new-only: 'changed' files are kept as-is on the HAP)" if new_only else "")
            + "\n(remote index came from the on-disk cache where shown; "
            "use --refresh to re-scan)"
        )
    finally:
        lazy.close()
    return 0


def _print_event(kind: str, **d) -> None:
    where = f"{d.get('share')}:/{d.get('rel')}"
    if kind == "file_done":
        print(f"  [{d['i']}/{d['total']}] {where}  ({human_size(d['size'])})")
    elif kind == "file_failed":
        print(f"  [{d['i']}/{d['total']}] FAILED {where} — {d['error']}")
    elif kind == "file_deleted":
        print(f"  [{d['i']}/{d['total']}] deleted {where}")
    elif kind == "file_kept":
        print(f"  [{d['i']}/{d['total']}] kept {where} — the source may still have it")
    elif kind == "delete_failed":
        print(f"  [{d['i']}/{d['total']}] FAILED to delete {where} — {d['error']}")


def cmd_sync(cfg: dict, args: argparse.Namespace) -> int:
    lazy = LazySmb(cfg["host"])
    try:
        scans = scan_all(cfg, lazy, args)
        jobs = jobs_for(scans)
        local_work = [s for s in scans if is_local_scan(s) and pending(s)]
        if not jobs and not local_work:
            print("\nNothing to transfer — already in sync.")
            return 0
        if args.dry_run:
            total, removals = plan_totals(scans)
            print(
                f"\n[dry-run] {total} file(s) would transfer"
                + (f", {removals} would be deleted" if removals else "")
                + ". Drop --dry-run to do it."
            )
            return 0
        done = failed = deleted = 0
        if jobs:
            smb = lazy.smb
            smb.reconnect()  # a long listing can desync SMB1 — upload on a fresh connection
            for share in unreachable_shares(smb, sorted({j.share for j in jobs})):
                skipped = [j for j in jobs if j.share == share]
                jobs = [j for j in jobs if j.share != share]
                failed += len(skipped)
                print(
                    f"\n! {share} is not served by the HAP right now: its {len(skipped)} file(s) "
                    "are skipped. A USB disk the HAP has not mounted yet does this: look for a "
                    "mount prompt on the HAP's front screen, confirm it, then run sync again."
                )
            if jobs:
                print(f"\nTransferring {len(jobs)} file(s)…")
                index_by_share = {s["share"]: s["remote"] for s in scans if not is_local_scan(s)}
                d, f = transfer(smb, jobs, index_by_share, on_event=_print_event)
                done, failed = done + d, failed + f
                for share, idx in index_by_share.items():
                    save_cache(cfg, share, idx)  # the next run won't re-scan what we just sent
        for s in local_work:
            print(f"\nCopying to {s['dest']}…")
            d, f, rm = sync_local(s, on_event=_print_event)
            done, failed, deleted = done + d, failed + f, deleted + rm
        print(
            f"\nDone: {done} transferred, {failed} failed"
            + (f", {deleted} deleted from local copies" if deleted else "")
            + ".  (cache updated)"
        )
        if jobs:
            print("The HAP auto-reindexes files dropped on the share within seconds.")
        return 1 if failed else 0
    finally:
        lazy.close()


def cmd_list(cfg: dict, args: argparse.Namespace) -> int:
    lazy = LazySmb(cfg["host"])
    try:
        idx, source = get_remote(cfg, lazy, args.share, args.refresh)
        for p in sorted(idx)[:LIST_PREVIEW]:
            print(f"  {human_size(idx[p]):>9}  {p}")
        print(f"\n{len(idx)} files on {args.share}.  [{source}]")
    finally:
        lazy.close()
    return 0


def cmd_refresh(cfg: dict, args: argparse.Namespace) -> int:
    lazy = LazySmb(cfg["host"])
    try:
        shares = {
            m["share"] for m in selected_maps(cfg, getattr(args, "only", None)) if m.get("share")
        }
        for share in sorted(shares):
            _idx, source = get_remote(cfg, lazy, share, refresh=True)
            print(f"  {share}: {source}  -> cached")
    finally:
        lazy.close()
    return 0


def cmd_wake(cfg: dict, _args: argparse.Namespace) -> int:
    try:
        send_wol(cfg.get("mac", ""))
    except ValueError:
        print("error: set a valid 'mac' in the config to use wake", file=sys.stderr)
        return 2
    print(f"Magic packet sent to {cfg.get('mac')}")
    return 0


def cmd_check(cfg: dict, args: argparse.Namespace) -> int:
    """Full SMB access diagnosis via smb_doctor: the authoritative pysmb transfer probe plus,
    on Windows, the native-path SMB-hardening checks. `--fix` applies any remediations."""
    import smb_doctor

    host = cfg["host"]
    findings = smb_doctor.diagnose(host)
    print("\n".join(smb_doctor.format_report(findings)))

    # Bonus line: the ScalarWebAPI port the control app uses (not part of the SMB picture).
    mark = "✓" if tcp_port_open(host, API_PORT) else "·"
    print(f"{mark} ScalarWebAPI (control app) port {API_PORT}")

    s = smb_doctor.summary(findings)
    print()
    print("Transfer (this tool): " + ("WORKS" if s["transfer_ok"] else "NOT WORKING"))
    if s["fixable"]:
        print(
            f"{s['fixable']} fixable native-Windows issue(s)"
            + (" — admin required." if s["needs_admin"] else ".")
        )
        if getattr(args, "fix", False):
            changed, msg = smb_doctor.apply_fixes(findings, on_log=print)
            print(msg)
            return 0 if changed else 1
        print("Re-run `hap_sync check --fix` to apply them.")
    return 0 if s["transfer_ok"] else 1


#: The three answers to "where should the covers go?", as the CLI words them.
COVER_CHOICES = {
    "p": ("player", "On the HAP only — your files stay exactly as they are."),
    "f": ("files", "In your files — a backup is kept first; the next sync sends them to the HAP."),
    "b": ("both", "Both — your files (backup first), and the HAP's copies now."),
}


def _print_audit_event(kind: str, **d) -> None:
    if kind == "covers_catalogue":
        print("Reading the player's catalogue (which albums it already shows with a cover)…")
    elif kind == "covers_catalogue_failed":
        print(f"! The player's catalogue is not available ({d.get('error')}): reading the files.")
    elif kind == "cover_check" and d["i"] == 1:
        print(f"Checking the covers of {d['total']} album folder(s)…")
    elif kind == "cover_lookup" and d["i"] == 1:
        print(f"Looking up {d['total']} album(s) on MusicBrainz (one per second)…")
    elif kind == "covers_offline":
        print("! MusicBrainz cannot be reached (offline?): only what is already known is listed.")


def _print_apply_event(kind: str, **d) -> None:
    if kind == "cover_album":
        a = d["album"]
        print(f"  [{d['i']}/{d['total']}] {a.target}:/{a.rel}  ({a.found})")
    elif kind == "cover_file_failed":
        print(f"      FAILED {d['rel']} — {d['error']}")
    elif kind == "cover_not_local":
        print("      only on the HAP, not in your files: skipped (choose 'player' or 'both')")
    elif kind == "cover_album_failed":
        print(f"      FAILED — {d['error']}")


def print_cover_report(report: CoverAudit, include_uncertain: bool) -> list:
    """The audit in plain words; returns the albums that would get a cover."""
    n = hap_covers.counts(report.albums, report.missing)
    if not n["missing"]:
        print(f"\nAll {n['have']} albums already have a cover. Nothing to do.")
        return []
    print(f"\n{n['have']} album(s) already have a cover. {n['missing']} don't:")
    order = {s: i for i, s in enumerate(hap_covers.STATUSES)}
    for i, a in enumerate(sorted(report.missing, key=lambda a: order.get(a.status, 99)), 1):
        print(f"  {i:>3}. {a.target}:/{a.rel} — {hap_covers.describe(a)}")
    chosen = [
        a for a in report.missing if a.ticked_by_default or (include_uncertain and a.applicable)
    ]
    left = sum(a.status == "uncertain" and a.applicable for a in report.missing)
    if left and not include_uncertain:
        print(f"  ({left} uncertain album(s) left out: add --include-uncertain to take them too)")
    return chosen


def _print_cover_changes(cfg: dict, r: CoverApplyResult) -> None:
    """Which files changed, where, and the file listing them all."""
    mine, shares = cover_change_roots(cfg, r)
    n_mine = sum(1 for kind, _ in r.changed if kind == "files")
    if n_mine:
        print(f"{n_mine} file(s) changed in your music: {', '.join(mine)}")
    if len(r.changed) - n_mine:
        print(f"{len(r.changed) - n_mine} file(s) changed on the HAP: {', '.join(shares)}")
    listing = write_cover_changes(cfg, r, "Your files", "On the HAP")
    if listing:
        print(f"The full list of the files changed: {listing}")


def cmd_covers(cfg: dict, args: argparse.Namespace, ask: Callable[[str], str] = input) -> int:
    lazy = LazySmb(cfg["host"])
    try:
        maps = selected_maps(cfg, getattr(args, "only", None))
        player_art = player_cover_index(cfg, on_event=_print_audit_event)
        report = audit_covers(
            cfg, lazy, maps, args.refresh, on_event=_print_audit_event, player_art=player_art
        )
        chosen = print_cover_report(report, args.include_uncertain)
        if not chosen:
            return 0
        where = args.apply or cfg.get("covers_apply") or ""
        interactive = sys.stdin is not None and sys.stdin.isatty()
        if not args.apply and not args.yes:
            if not interactive and ask is input:
                print("\nNothing written. Run again with --apply player|files|both (and --yes).")
                return 0
            print(f"\nWhere should the covers of these {len(chosen)} album(s) go?")
            for key, (_target, text) in COVER_CHOICES.items():
                print(f"  [{key}] {text}")
            print("  [n] Nothing for now.")
            default = next((k for k, v in COVER_CHOICES.items() if v[0] == where), "n")
            answer = (ask(f"Your choice [{default}]: ").strip().lower() or default)[:1]
            if answer not in COVER_CHOICES:
                print("Nothing written.")
                return 0
            where = COVER_CHOICES[answer][0]
        elif not where:
            print("\nNothing written: say where with --apply player|files|both.")
            return 2
        elif not args.yes:
            if not interactive and ask is input:
                print("\nNothing written: add --yes to confirm without a prompt.")
                return 0
            reply = ask(f"Add the cover to {len(chosen)} album(s) ({where})? [y/N] ")
            if reply.strip().lower()[:1] != "y":
                print("Nothing written.")
                return 0
        print(f"\nAdding covers ({where})…")
        r = apply_covers(cfg, lazy, report, chosen, where, on_event=_print_apply_event)
        print(f"\nDone: {r.albums} album(s), {r.files} file(s) updated, {r.failed} failed.")
        if r.backup:
            print(f"Your original files were copied to {r.backup}")
        _print_cover_changes(cfg, r)
        if where == "files":
            print("Run `hap_sync sync` to send your updated files to the HAP.")
        return 1 if r.failed else 0
    finally:
        lazy.close()


COMMANDS: dict[str, Callable[[dict, argparse.Namespace], int]] = {
    "plan": cmd_plan,
    "sync": cmd_sync,
    "list": cmd_list,
    "refresh": cmd_refresh,
    "wake": cmd_wake,
    "check": cmd_check,
    "covers": cmd_covers,
}


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="hap_sync", description="HAP-aware music sync (replaces FreeFileSync for the HAP)."
    )
    hap_update.add_version_flag(ap)
    ap.add_argument("--config", help="path to hap_sync.json")
    sub = ap.add_subparsers(dest="cmd")
    for name in ("plan", "sync"):
        p = sub.add_parser(name)
        p.add_argument(
            "--only", help="limit to one share (e.g. HAP_External) or one local destination"
        )
        p.add_argument("--all", action="store_true", help="include unsupported formats too")
        p.add_argument(
            "--refresh",
            action="store_true",
            help="re-scan the HAP instead of using the cached index",
        )
        p.add_argument(
            "--new-only",
            action="store_true",
            help="add only files missing from the HAP; never overwrite a file that "
            "is already there (skip 'changed')",
        )
        p.add_argument(
            "--allow-mass-delete",
            action="store_true",
            help="let a mirror delete even when that removes more than half of the copy",
        )
        if name == "sync":
            p.add_argument("--dry-run", action="store_true")
    pl = sub.add_parser("list")
    pl.add_argument("share")
    pl.add_argument("--refresh", action="store_true", help="re-scan instead of using the cache")
    pr = sub.add_parser("refresh", help="rebuild the on-disk remote-index cache")
    pr.add_argument("--only", help="limit to one share")
    pv = sub.add_parser(
        "covers", help="which albums lack a cover; add it inside the files (asks where)"
    )
    pv.add_argument("--only", help="limit to one share")
    pv.add_argument("--refresh", action="store_true", help="re-scan the HAP first")
    pv.add_argument(
        "--apply",
        choices=COVER_TARGETS,
        help="where the covers go: 'player' (the HAP's copies only), 'files' (yours, "
        "backed up first) or 'both'; without it, you are asked",
    )
    pv.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    pv.add_argument(
        "--include-uncertain",
        action="store_true",
        help="also apply the closest candidate for albums MusicBrainz is not sure about",
    )
    sub.add_parser("wake")
    pc = sub.add_parser("check", help="diagnose SMB access (and optionally fix Windows issues)")
    pc.add_argument(
        "--fix",
        action="store_true",
        help="apply fixes for any native-Windows SMB problems (asks for admin)",
    )
    return ap


def main(argv: list[str] | None = None) -> int:
    force_utf8_stdio()
    ap = build_parser()
    args = ap.parse_args(argv)
    hap_update.notice_at_exit()
    if not args.cmd:
        ap.print_help()
        return 2
    try:
        cfg = load_config(args.config)
    except (FileNotFoundError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    try:
        return COMMANDS[args.cmd](cfg, args)
    except SmbError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
