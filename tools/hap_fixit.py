#!/usr/bin/env python3
r"""
Turn the library audit into something you can act on: every finding, with the
real folder it lives in, ready to open in Explorer or a tag editor.

The audit tells you 274 albums have no cover art. It cannot tell you *where*
they are, and that is the whole difficulty: the REST catalog returns an empty
`filepath` on every track, album folders are not named after the album tag
(`Dummy (1994)` on disk, `Dummy` in the tag), and many albums have no album
artist at all. Matching on names resolves almost nothing — measured 0 out of 12.

**Matching on `filename` resolves 97%.** Every track carries the exact file name,
so indexing both SMB shares once and voting per album finds the folder: 267 of
274 albums, 7 ambiguous, none missed. The seven ambiguous ones are albums that
genuinely exist twice on disk, which is worth knowing in its own right.

A tie is reported as ambiguous and never resolved by picking one. Saying "your
album is here" when it is in three places is worse than saying nothing.

**About cover art specifically.** Several albums the player reports as coverless
already have a `cover.jpg` or `folder.jpg` sitting in the folder. The HAP reads
artwork **embedded in the file tags**, not loose images — so the fix is to write
that image into the tags, which is exactly what a tag editor does. This tool
reports the loose image when it finds one, because it means the artwork is
already to hand.

**Edit your own copy, not the player's.** Writing tags over SMB1 to a 2014 box
that handles one request at a time is slow; writing them on your own disk is not,
and the next sync carries the fix across. So when the album is also on this
machine, that copy is what the buttons open. Rows with a local copy are marked ▪.

Finding it works two ways, and you need neither if you have no local library:

1. **Prefix swap** — for folders you sync to the shares, the mapping HAP Sync
   already stores in `hap_sync.json` turns `HAP_Internal/Artist/Album` into
   `D:\FLAC\Internal\Artist\Album` directly. Nothing to scan. Measured on a
   mirrored setup: **628 of 628** located findings also existed locally.
2. **File names**, via `scan-local` — for a library filed differently from the
   player, or under different folder names. Same trick that locates albums on the
   player: index the local folders once (seconds, it is a local disk) and vote.
   Use it when route 1 finds nothing.

With neither, everything still works; the buttons simply open the player's own
copy over the network.

Requires: `pip install pysmb` for indexing. Everything else is stdlib.

Usage:
    python tools/hap_fixit.py <ip> index              # crawl both shares, ~4 min
    python tools/hap_fixit.py <ip> scan-local D:\Music   # optional, see below
    python tools/hap_fixit.py <ip> report             # what needs fixing, where
    python tools/hap_fixit.py <ip> report --html f.html
    python tools/hap_fixit.py <ip> open 3             # open finding 3's folder
    python tools/hap_fixit.py <ip> edit 3             # ... in your tag editor

Needs a library harvest first:
    python tools/hap_library.py <ip> harvest
"""

from __future__ import annotations

import argparse
import collections
import html
import os
import subprocess
import sys
import time
from pathlib import Path

import hap_update

import hap_library
import i18n
import library_audit
from hap_common import (
    SHARES,
    USER_CACHE_DIR,
    SmbConnectError,
    connect_smb,
    force_utf8_stdio,
    read_json_dict,
    safe_name,
    write_json,
)
from hap_media import is_audio, is_image

# How much of an album has to be in one folder before that folder is "the" one.
MATCH_THRESHOLD = 0.5


# ---------------------------------------------------------------- share index


def index_path(host: str) -> Path:
    return USER_CACHE_DIR / f"shares-{safe_name(host)}.json"


def crawl_shares(host: str, progress=None) -> dict:
    """Walk both music shares and record every file. About two minutes each.

    Uses pysmb rather than a native Windows path: the player only speaks SMB1,
    which modern Windows disables, and a stale mapped drive to the same host is
    enough to make the native path prompt for a password (see smb_doctor.py).
    """
    out: dict = {"host": host, "shares": {}, "indexed_at": time.time()}
    for share in SHARES:
        # A fresh connection per share, deliberately. Reusing one across both
        # silently lost 90% of the second share: a long recursive listing
        # desyncs pysmb's SMB1 session, after which every listPath fails and the
        # per-folder error handling below swallows it. Measured — 5 931 files
        # instead of 66 716. hap_sync.py documents the same trap.
        try:
            conn, _port = connect_smb(host, "hap-fixit", timeout=30)
        except ImportError as e:
            raise RuntimeError("pysmb is required to index the shares: pip install pysmb") from e
        except SmbConnectError as e:
            raise RuntimeError(str(e)) from e
        files: list[list] = []
        failures = 0
        try:
            try:
                roots = [e.filename for e in _ls(conn, share, "/") if e.isDirectory]
            except Exception:
                out["shares"][share] = []
                continue
            for i, artist in enumerate(roots, 1):
                failures += _walk(conn, share, "/" + artist, files, depth=2)
                if progress:
                    progress(share, i, len(roots), len(files))
        finally:
            conn.close()
        if failures:
            # Never report a partial index as a complete one.
            out.setdefault("warnings", []).append(
                f"{share}: {failures} folder(s) could not be listed"
            )
        out["shares"][share] = files
    return out


def _ls(conn, share: str, path: str):
    return [e for e in conn.listPath(share, path) if e.filename not in (".", "..")]


def _walk(conn, share: str, path: str, files: list, depth: int) -> int:
    """Collect files under `path`, descending at most `depth` levels.

    Two levels is what real libraries need: <Artist>/<Album>/ plus the occasional
    <Artist>/<Album>/CD02 or /Face A. Deeper than that has not been observed, and
    an unbounded walk over SMB1 is slow enough to matter.

    Returns the number of folders that could not be listed — one bad folder must
    not stop the crawl, but a silent partial index is worse than a slow one.
    """
    try:
        entries = _ls(conn, share, path)
    except Exception:
        return 1
    failures = 0
    for e in entries:
        if e.isDirectory:
            if depth > 0:
                failures += _walk(conn, share, f"{path}/{e.filename}", files, depth - 1)
        else:
            files.append([path, e.filename, e.file_size])
    return failures


def save_index(index: dict, path: Path | None = None) -> Path:
    return write_json(path or index_path(index["host"]), index)


def load_index(host: str, path: Path | None = None) -> dict | None:
    return read_json_dict(path or index_path(host))


# ------------------------------------------------------------------- the join


class Locator:
    """Finds the folder an album lives in, by voting on its file names."""

    def __init__(self, index: dict):
        self.host = index.get("host", "")
        self.where: dict[str, set[str]] = collections.defaultdict(set)
        self.contents: dict[str, list[str]] = collections.defaultdict(list)
        for share, files in (index.get("shares") or {}).items():
            for folder, name, _size in files:
                key = f"{share}{folder}"
                self.where[name].add(key)
                self.contents[key].append(name)

    def locate(self, filenames: list[str]) -> tuple[list[str], int]:
        """Return (candidate folders, how many of the files each holds).

        More than one candidate means the album is on the disk more than once.
        """
        votes: collections.Counter = collections.Counter()
        for name in filenames:
            for folder in self.where.get(name, ()):
                votes[folder] += 1
        if not votes:
            return [], 0
        best = votes.most_common(1)[0][1]
        if best < max(1, len(filenames) * MATCH_THRESHOLD):
            return [], best
        return sorted(f for f, n in votes.items() if n == best), best

    def loose_images(self, folder: str) -> list[str]:
        return [f for f in self.contents.get(folder, ()) if is_image(f)]

    def audio_count(self, folder: str) -> int:
        return sum(1 for f in self.contents.get(folder, ()) if is_audio(f))


def unc(host: str, folder: str) -> str:
    r"""`HAP_Internal/Portishead/Dummy (1994)` -> `\\host\HAP_Internal\...`."""
    return "\\\\" + host + "\\" + folder.replace("/", "\\")


# --------------------------------------------------------------- the findings


def load_sync_maps(path: Path | None = None) -> dict[str, str]:
    r"""Read `hap_sync.json` and return `{share: local folder}`.

    The same file HAP Sync and `hap_sync.py` use, so the two stay in step: if
    the user syncs `D:\FLAC\Internal` to `HAP_Internal`, the album at
    `HAP_Internal/Superpoze/…` is the one at `D:\FLAC\Internal\Superpoze\…`.
    """
    target = path or (Path(__file__).resolve().parent / "hap_sync.json")
    cfg = read_json_dict(target)
    if cfg is None:
        return {}
    maps = {}
    for entry in cfg.get("maps") or []:
        share, local = entry.get("share"), entry.get("local")
        if share and local:
            maps[share] = local
    return maps


def to_local(folder: str, maps: dict[str, str]) -> str:
    """`HAP_Internal/A/B` -> `D:\\FLAC\\Internal\\A\\B`, or '' if not mapped."""
    share, _, rest = folder.partition("/")
    root = maps.get(share)
    if not root:
        return ""
    return str(Path(root) / rest.replace("/", os.sep)) if rest else root


def local_index_path(host: str) -> Path:
    return USER_CACHE_DIR / f"local-{safe_name(host)}.json"


def scan_local(roots, progress=None) -> dict:
    """Index local music folders by file name, exactly as the shares are indexed.

    For the tidy case — local folders that mirror the shares — this is not
    needed: swapping the path prefix finds the album directly. It exists for
    everyone else. A library filed differently from the player, or renamed along
    the way, still matches on file names, which is the same trick that locates
    albums on the player itself.

    Local disks are fast: a full walk is seconds, against minutes over SMB1.
    """
    out: dict = {"roots": {}, "indexed_at": time.time()}
    for root in roots:
        base = Path(root)
        if not base.is_dir():
            continue
        files: list[list] = []
        for dirpath, _dirs, names in os.walk(base):
            for name in names:
                if is_audio(name) or is_image(name):
                    files.append([dirpath, name, 0])
            if progress:
                progress(str(base), len(files))
        out["roots"][str(base)] = files
    return out


def save_local_index(index: dict, host: str, path: Path | None = None) -> Path:
    return write_json(path or local_index_path(host), index)


def load_local_index(host: str, path: Path | None = None) -> dict | None:
    return read_json_dict(path or local_index_path(host))


def local_locator(local_index: dict | None) -> Locator | None:
    """A Locator over local folders. Keys come out as absolute paths."""
    if not local_index or not local_index.get("roots"):
        return None
    files: list[list] = []
    for rows in local_index["roots"].values():
        files.extend(rows)
    # share "" so Locator's f"{share}{folder}" key is the absolute folder itself.
    return Locator({"host": "", "shares": {"": files}})


def resolve_local(
    folders: list[str], filenames: list[str], maps: dict[str, str], local: Locator | None
) -> list[str]:
    """Where this album lives on this machine, or [].

    Two routes, cheapest first. **Prefix swap** covers the tidy case — local
    folders that mirror the shares — exactly and with no scanning. **File-name
    voting** covers everyone else: a library filed under different folder names
    still matches, because the file names are the same on both sides.
    """
    swapped = []
    for folder in folders:
        candidate = to_local(folder, maps)
        if candidate and Path(candidate).is_dir():
            swapped.append(candidate)
    if swapped:
        return swapped
    if local is None or not filenames:
        return []
    found, _ = local.locate(filenames)
    return [f for f in found if Path(f).is_dir()]


class Finding:
    """One thing to fix, and where it is — on the player and on your own disk.

    Editing the player's copy over SMB1 works but is slow, and the player is a
    2014 box doing one request at a time. When the album is also in a synced
    source folder, that local copy is the one to edit: a tag editor writes to it
    at disk speed, and the next sync carries it over. Measured on a real setup,
    **274 of 274** coverless albums resolved to a local folder.
    """

    def __init__(
        self,
        kind: str,
        title: str,
        detail: str,
        folders: list[str],
        host: str,
        maps: dict[str, str] | None = None,
        local: list[str] | None = None,
    ):
        self.kind = kind
        self.title = title
        self.detail = detail
        self.folders = folders
        self.host = host
        self.maps = maps or {}
        # Resolved once by build_findings. Kept as a plain list rather than a
        # property: the GUI asks every row whether it is local, and a property
        # that hits the filesystem would stat the disk hundreds of times per
        # redraw. `local=None` means "work it out from maps", for direct callers.
        self._local = local

    @property
    def paths(self) -> list[str]:
        """The player's own copies, as UNC paths."""
        return [unc(self.host, f) for f in self.folders]

    @property
    def path(self) -> str:
        return self.paths[0] if self.paths else ""

    @property
    def local_paths(self) -> list[str]:
        """The folders on this machine holding the same album."""
        if self._local is None:
            self._local = resolve_local(self.folders, [], self.maps, None)
        return self._local

    @property
    def local_path(self) -> str:
        found = self.local_paths
        return found[0] if found else ""

    @property
    def best_path(self) -> str:
        """Where to send an editor: the local copy if there is one."""
        return self.local_path or self.path

    @property
    def is_local(self) -> bool:
        return bool(self.local_path)

    @property
    def ambiguous(self) -> bool:
        return len(self.folders) > 1


def build_findings(
    harvest: dict,
    index: dict,
    top: int = 0,
    maps: dict[str, str] | None = None,
    local_index: dict | None = None,
    lang: str | None = None,
) -> list[Finding]:
    """Join the audit's findings to real folders. Ordered worst-first.

    `maps` is `{share: local folder}` from hap_sync.json; omit it to read the
    file, pass `{}` to work only against the player. `local_index` is an optional
    `scan_local()` result, which finds the local copy even when the folders are
    not named like the player's — omit it to load a cached one.
    """
    loc = Locator(index)
    host = harvest.get("host") or index.get("host", "")
    audit = library_audit.RestAudit(harvest)
    maps = load_sync_maps() if maps is None else maps
    if local_index is None:
        local_index = load_local_index(host)
    local = local_locator(local_index)

    by_album: dict = collections.defaultdict(list)
    for t in harvest.get("tracks") or []:
        by_album[(t.get("album") or {}).get("albumid")].append(t)

    findings: list[Finding] = []

    for alb in audit.albums_missing_cover():
        names = [t.get("filename") or "" for t in by_album.get(alb["id"], [])]
        folders, _ = loc.locate([n for n in names if n])
        tracks_txt = i18n.t("fix.d.tracks", lang, n=alb["trks"])
        if not folders:
            findings.append(
                Finding(
                    "cover",
                    alb["name"] or "?",
                    f"{tracks_txt} · {i18n.t('fix.d.not_found', lang)}",
                    [],
                    host,
                    maps,
                    [],
                )
            )
            continue
        images = loc.loose_images(folders[0])
        parts = [tracks_txt]
        if images:
            # The artwork is already there — it just is not in the tags, which
            # is the only place the player looks.
            parts.append(i18n.t("fix.d.loose_image", lang, img=images[0]))
        else:
            parts.append(i18n.t("fix.d.no_image", lang))
        if len(folders) > 1:
            parts.append(i18n.t("fix.d.copies", lang, n=len(folders)))
        findings.append(
            Finding(
                "cover",
                alb["name"] or "?",
                " · ".join(parts),
                folders,
                host,
                maps,
                resolve_local(folders, [n for n in names if n], maps, local),
            )
        )

    for dup in audit.duplicates():
        names = [
            t.get("filename") or ""
            for t in harvest.get("tracks") or []
            if t.get("name") == dup["title"]
        ]
        clean = [n for n in names if n][:4]
        folders, _ = loc.locate(clean)
        findings.append(
            Finding(
                "duplicate",
                f"{dup['title']} ×{dup['n']}",
                f"{dup['artist'] or '?'} — {dup['album'] or '?'}",
                folders,
                host,
                maps,
                resolve_local(folders, clean, maps, local),
            )
        )

    report = library_audit.build_report(audit, 9999)
    for bad in report.get("corrupt") or []:
        findings.append(
            Finding(
                "corrupt",
                bad["title"] or "?",
                f"{bad['artist'] or '?'} · {i18n.t('fix.d.corrupt', lang)}",
                [],
                host,
                maps,
                [],
            )
        )

    order = {"cover": 0, "corrupt": 1, "duplicate": 2}
    findings.sort(key=lambda f: (order.get(f.kind, 9), f.title.lower()))
    return findings[:top] if top else findings


# ----------------------------------------------------------------- actions


def find_editor() -> str:
    """Locate a tag editor. Mp3tag first — it is the Windows standard for FLAC."""
    from_env = os.environ.get("HAP_TAG_EDITOR", "")
    if from_env and Path(from_env).is_file():
        return from_env
    candidates = [
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Mp3tag" / "Mp3tag.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
        / "Mp3tag"
        / "Mp3tag.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Mp3tag" / "Mp3tag.exe",
        Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
        / "MusicBrainz Picard"
        / "picard.exe",
    ]
    for c in candidates:
        if c.is_file():
            return str(c)
    return ""


def open_folder(path: str) -> None:
    """Show a folder in the system file manager."""
    # The platform's own folder opener, the path as one argument, no shell.
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.run(["open", path], check=False)  # noqa: S603, S607
    else:
        subprocess.run(["xdg-open", path], check=False)  # noqa: S603, S607


def open_in_editor(path: str, editor: str = "") -> str:
    """Open a folder in the tag editor. Returns the editor used, or ''."""
    exe = editor or find_editor()
    if not exe:
        return ""
    # Mp3tag takes a folder as `/fp:<path>`; anything else gets it positionally.
    args = [exe, f"/fp:{path}"] if "mp3tag" in Path(exe).name.lower() else [exe, path]
    subprocess.Popen(args)  # noqa: S603 - the editor the user configured, no shell
    return exe


# ------------------------------------------------------------------ rendering


def _counts_line(findings: list[Finding], lang: str | None = None) -> str:
    kinds = collections.Counter(f.kind for f in findings)
    return i18n.t(
        "fix.r.counts", lang, cover=kinds["cover"], dup=kinds["duplicate"], corrupt=kinds["corrupt"]
    )


def print_report(findings: list[Finding], top: int) -> None:
    print("=" * 72)
    print("  " + i18n.t("fix.r.title").upper())
    print("=" * 72)
    print("  " + _counts_line(findings))
    located = sum(1 for f in findings if f.folders)
    print("  " + i18n.t("fix.r.located", n=located, total=len(findings)))
    print()
    local = sum(1 for f in findings if f.is_local)
    if local:
        print("  " + i18n.t("fix.r.local_count", n=local))
    print()
    for i, f in enumerate(findings[:top], 1):
        flag = "  ?" if f.ambiguous else ("  ✗" if not f.folders else "   ")
        print(f"{i:>4}.{flag} [{i18n.t('fix.r.kind.' + f.kind)}] {f.title}")
        print(f"        {f.detail}")
        # The local copy first: it is the one to edit.
        for p in f.local_paths:
            print(f"     ▪  {p}")
        for p in f.paths:
            print(f"        {p}")
    if len(findings) > top:
        print("\n  " + i18n.t("fix.r.more", n=len(findings) - top))
    print("=" * 72)


def render_html(findings: list[Finding], host: str, lang: str | None = None) -> str:
    e = html.escape
    copy, copied = e(i18n.t("fix.r.copy", lang)), e(i18n.t("web.fix.copied", lang))

    def button(path: str) -> str:
        return f'<button onclick="cp(this)" data-p="{e(path)}" data-done="{copied}">{copy}</button>'

    rows = []
    for i, f in enumerate(findings, 1):
        rendered = [
            f'<div class="p local"><span class="tag">{e(i18n.t("fix.r.local", lang))}</span>'
            f"<code>{e(p)}</code>"
            f"{button(p)}</div>"
            for p in f.local_paths
        ] + [f'<div class="p"><code>{e(p)}</code>{button(p)}</div>' for p in f.paths]
        paths = (
            "".join(rendered) or f'<div class="p none">{e(i18n.t("fix.d.not_found", lang))}</div>'
        )
        rows.append(
            f'<tr class="{e(f.kind)}"><td class="n">{i}</td>'
            f'<td><span class="k">{e(i18n.t("fix.r.kind." + f.kind, lang))}</span> '
            f"<b>{e(f.title)}</b>"
            f'<div class="d">{e(f.detail)}</div>{paths}</td></tr>'
        )
    return f"""<!doctype html><meta charset="utf-8">
<title>{e(i18n.t("fix.r.title", lang))}</title>
<style>
 body{{font:14px/1.5 -apple-system,Segoe UI,sans-serif;background:#111;color:#eee;
      margin:0;padding:32px;max-width:1100px}}
 h1{{font-size:20px;margin:0 0 4px}} .sub{{color:#999;margin-bottom:24px}}
 table{{border-collapse:collapse;width:100%}}
 td{{border-bottom:1px solid #262626;padding:10px 8px;vertical-align:top}}
 td.n{{color:#666;width:48px;text-align:right}}
 .k{{font-size:10px;text-transform:uppercase;letter-spacing:.08em;color:#111;
     background:#c8a44a;border-radius:8px;padding:2px 7px}}
 tr.duplicate .k{{background:#6f9ad4}} tr.corrupt .k{{background:#d46f6f}}
 .d{{color:#999;font-size:12px;margin:4px 0}}
 .p{{display:flex;gap:8px;align-items:center;margin-top:3px}}
 .p code{{background:#1c1c1c;padding:3px 7px;border-radius:4px;font-size:12px;
          word-break:break-all}}
 .p.none{{color:#a66}}
 .p.local code{{background:#12331e;color:#bfe6cd}}
 .tag{{font-size:10px;text-transform:uppercase;letter-spacing:.06em;color:#7fbf95;
       border:1px solid #2f5c40;border-radius:8px;padding:1px 6px}}
 button{{background:#2a2a2a;color:#ddd;border:0;border-radius:4px;padding:3px 9px;
         font-size:11px;cursor:pointer}} button:hover{{background:#3a3a3a}}
</style>
<h1>{e(i18n.t("fix.r.title", lang))} — {e(host)}</h1>
<div class="sub">{e(_counts_line(findings, lang))} ·
{e(i18n.t("fix.r.located", lang, n=sum(1 for f in findings if f.folders), total=len(findings)))}<br>
{e(i18n.t("fix.r.embedded_note", lang))}<br>
{e(i18n.t("fix.r.local_note", lang))}</div>
<table>{"".join(rows)}</table>
<script>
function cp(b){{navigator.clipboard.writeText(b.dataset.p);
 const t=b.textContent;b.textContent=b.dataset.done;setTimeout(()=>b.textContent=t,900);}}
</script>"""


# ----------------------------------------------------------------------- CLI


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Locate and act on what the audit found.")
    hap_update.add_version_flag(ap)
    ap.add_argument("host", help="player IP or hostname")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("index", help="crawl both SMB shares (~4 min)")
    loc = sub.add_parser(
        "scan-local",
        help="index local music folders, so albums are found even when your "
        "folders are not named like the player's",
    )
    loc.add_argument("folders", nargs="*", help="folders to scan (default: those in hap_sync.json)")
    rep = sub.add_parser("report", help="findings with their real folders")
    rep.add_argument("--top", type=int, default=40)
    rep.add_argument("--html", metavar="FILE")
    rep.add_argument("--kind", choices=("cover", "duplicate", "corrupt"))
    for name in ("open", "edit"):
        p = sub.add_parser(name)
        p.add_argument("number", type=int, help="a number from `report`")
    return ap


def main(argv: list[str] | None = None) -> int:  # noqa: C901 - one branch per subcommand
    args = build_parser().parse_args(argv)
    hap_update.notice_at_exit()
    force_utf8_stdio()

    if args.cmd == "index":
        started = time.time()

        def note(share, i, total, files):
            if i % 100 == 0 or i == total:
                print(
                    f"  {share} {i}/{total} folders, {files} files ({time.time() - started:.0f}s)"
                )

        try:
            index = crawl_shares(args.host, progress=note)
        except (RuntimeError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        where = save_index(index)
        counts = {s: len(f) for s, f in index["shares"].items()}
        print(f"\n{counts} → {where}")
        return 0

    if args.cmd == "scan-local":
        roots = args.folders or sorted(set(load_sync_maps().values()))
        if not roots:
            print(
                "error: no folders given and none configured in hap_sync.json.\n"
                "Usage: python tools/hap_fixit.py <ip> scan-local D:\\Music",
                file=sys.stderr,
            )
            return 2
        print("Scanning: " + ", ".join(roots))
        index = scan_local(roots)
        counts = {r: len(f) for r, f in index["roots"].items()}
        if not any(counts.values()):
            print("error: nothing found in those folders.", file=sys.stderr)
            return 1
        where = save_local_index(index, args.host)
        print(f"{counts} → {where}")
        return 0

    harvest = hap_library.load_harvest(args.host)
    if harvest is None:
        print(
            f"error: no library harvest for {args.host}. Run:\n"
            f"    python tools/hap_library.py {args.host} harvest",
            file=sys.stderr,
        )
        return 2
    index = load_index(args.host)
    if index is None:
        print(
            f"error: the shares have not been indexed. Run:\n"
            f"    python tools/hap_fixit.py {args.host} index",
            file=sys.stderr,
        )
        return 2

    findings = build_findings(harvest, index)

    if args.cmd == "report":
        if args.kind:
            findings = [f for f in findings if f.kind == args.kind]
        if args.html:
            Path(args.html).write_bytes(render_html(findings, args.host).encode("utf-8"))
            print(f"HTML report written to {args.html}")
        print_report(findings, args.top)
        return 0

    if not 1 <= args.number <= len(findings):
        print(f"error: pick a number between 1 and {len(findings)}", file=sys.stderr)
        return 2
    target = findings[args.number - 1]
    if not target.folders:
        print("error: that one was never located on either share", file=sys.stderr)
        return 2
    if target.ambiguous:
        print(f"note: {len(target.folders)} copies exist; opening the first.")
    # The synced local copy when there is one: editing it is a local write, and
    # the next sync carries it to the player.
    where = target.best_path
    if args.cmd == "open":
        open_folder(where)
    else:
        used = open_in_editor(where)
        if not used:
            print("error: no tag editor found. Set HAP_TAG_EDITOR to its .exe.", file=sys.stderr)
            return 1
        print(used)
    print(f"  {where}")
    print("  " + i18n.t("fix.r.local_hint" if target.is_local else "fix.r.player_hint"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
