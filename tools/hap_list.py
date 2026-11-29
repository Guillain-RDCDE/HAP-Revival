#!/usr/bin/env python3
"""
HAP List — your streaming lists, rebuilt from the music on your HAP.

The HAP can no longer stream (Sony switched Spotify off on 17 November 2026),
but most of what you listened to may already be on its disk. HAP List takes a
list exported from a streaming service, finds each song on the player despite
differences in spelling, versions and tags, and rebuilds it there:

- ``favorites``: your liked songs become the player's Favourites
  (same engine as ``spotify_to_favorites.py``);
- ``playlist``: a playlist becomes a real playlist on the player, same name,
  same order, minus the songs that are not on the disk.

Nothing is written without ``--apply``. Every run writes a report: what was
found, and a checklist of what is missing, to go and find.

    python tools/hap_list.py <ip> playlist "Road trip.csv" --catalog hdd_browse.db
    python tools/hap_list.py <ip> playlist "Road trip.csv" --catalog hdd_browse.db --apply
    python tools/hap_list.py <ip> favorites liked.csv --catalog hdd_browse.db --apply

A playlist HAP List made is replaced on the next run (same name). A playlist
of yours with the same name is left alone unless ``--replace`` is given.

The input formats are those of ``spotify_to_favorites.py`` (Exportify CSV,
JSON, or a ``n ¦ title ¦ artist|artist ¦ album ¦ m:ss`` text file). Nothing in
the matching is specific to Spotify: any service that exports title, artist
and duration will do. Stdlib only.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import spotify_to_favorites as engine
from hap_playlists import PlaylistError, Playlists

from hap_common import API_PORT, USER_CACHE_DIR
from hap_library import Library

#: Which playlists HAP List made, per player: {host: {name: playlist id}}.
REGISTRY_NAME = "hap-list-playlists.json"


def _registry_path() -> Path:
    return USER_CACHE_DIR / REGISTRY_NAME


def load_registry() -> dict:
    try:
        data = json.loads(_registry_path().read_bytes().decode("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_registry(reg: dict) -> None:
    USER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _registry_path().write_bytes(json.dumps(reg, indent=1, ensure_ascii=False).encode("utf-8"))


def match_songs(songs: list[dict], tracks: list[dict]) -> list[tuple]:
    """(song, verdict, track, score) for each song, in the list's order."""
    idx = engine.build_index(tracks)
    words = engine.word_index(idx)
    return [(s, *engine.match(s, idx, words)) for s in songs]


def playlist_tracks(results: list[tuple], strict: bool = False) -> list[int]:
    """Track ids for the playlist, in order, each track once."""
    wanted = {"sure"} | (set() if strict else {"likely"})
    out: list[int] = []
    for _, verdict, track, _ in results:
        if verdict in wanted and track and int(track["trackid"]) not in out:
            out.append(int(track["trackid"]))
    return out


def missing_markdown(name: str, results: list[tuple]) -> str:
    """A checklist of the songs that are not on the player, by artist."""
    missing = [s for s, verdict, _, _ in results if verdict == "missing"]
    lines = [f"# {name}: not on the HAP", "", f"{len(missing)} of {len(results)} songs.", ""]
    for s in sorted(
        missing, key=lambda s: (engine._fold(", ".join(s["artists"])), engine._fold(s["title"]))
    ):
        album = f" — *{s['album']}*" if s.get("album") else ""
        lines.append(f"- [ ] {', '.join(s['artists'])} — {s['title']}{album}")
    return "\n".join(lines) + "\n"


def _safe_file_name(name: str) -> str:
    return "".join(c if c.isalnum() or c in " -_." else "_" for c in name).strip() or "playlist"


# ---------- the engine, shared by the command line and the window ----------


class HapListError(Exception):
    """Something the owner must decide or fix; the message says what."""


class ForeignPlaylist(HapListError):
    """The player has a same-named playlist that HAP List did not make."""


@dataclass
class Analysis:
    name: str
    results: list[tuple]
    ids: list[int]
    counts: dict[str, int]
    report: Path
    missing: Path


def load_tracks(host: str, port: int, timeout: float, catalog: str | None = None) -> list[dict]:
    """The player's catalogue: a copy of hdd_browse.db, or the last harvest."""
    lib = Library(host, port=port, timeout=timeout)
    tracks = engine._load_tracks(lib, argparse.Namespace(host=host, catalog=catalog))
    if not tracks:
        raise HapListError(
            f"No catalogue: read the player's catalogue first "
            f"(python tools/hap_library.py {host} harvest), or use a copy of hdd_browse.db"
        )
    return tracks


def analyse(list_path: Path, tracks: list[dict], name: str = "", strict: bool = False) -> Analysis:
    """Match a list against the catalogue and write the two reports. Nothing goes to the player."""
    name = name or Path(list_path).stem
    results = match_songs(engine.read_spotify(Path(list_path)), tracks)
    counts = {v: sum(1 for r in results if r[1] == v) for v in ("sure", "likely", "missing")}
    USER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    report = USER_CACHE_DIR / f"hap-list-{_safe_file_name(name)}-{stamp}.csv"
    engine._write_report(report, results)
    missing = USER_CACHE_DIR / f"hap-list-{_safe_file_name(name)}-missing.md"
    missing.write_bytes(missing_markdown(name, results).encode("utf-8"))
    return Analysis(name, results, playlist_tracks(results, strict), counts, report, missing)


def same_named(pl: Playlists, host: str, name: str, replace: bool) -> list:
    """The player's playlists called `name`; raises if one is not ours and `replace` is off."""
    try:
        found = pl.find(name)
    except PlaylistError as e:
        raise HapListError(f"Could not list the player's playlists: {e}") from e
    ours = load_registry().get(host, {}).get(name)
    if any(p.playlist_id != ours for p in found) and not replace:
        raise ForeignPlaylist(
            f"The player already has a playlist {name!r} that HAP List did not make. "
            "Choose another name, or allow replacing it."
        )
    return found


def apply_playlist(
    host: str,
    port: int,
    timeout: float,
    name: str,
    ids: list[int],
    replace: bool = False,
    progress=None,
) -> int:
    """(Re)build playlist `name` on the player. Returns the number of tracks read back."""
    pl = Playlists(host, port=port, timeout=timeout)
    found = same_named(pl, host, name, replace)

    def created(pid: int) -> None:
        # Recorded before the first track goes in: a run that fails halfway
        # leaves a playlist that the next run knows it may replace.
        registry = load_registry()
        registry.setdefault(host, {})[name] = pid
        save_registry(registry)

    try:
        for p in found:
            pl.delete(p.playlist_id)
        pid = pl.write(name, ids, progress=progress, created=created)
        written = pl.track_ids(pid)
    except PlaylistError as e:
        raise HapListError(f"The player refused: {e}") from e
    if written != ids:
        raise HapListError(
            f"Written, but the player reads back {len(written)} of {len(ids)} tracks."
        )
    return len(written)


def apply_favorites(
    host: str, port: int, timeout: float, results: list[tuple], strict: bool = False, progress=None
) -> tuple[int, Path]:
    """Mark the found songs as favourites. Returns (exit code, undo journal)."""
    wanted = {"sure"} | (set() if strict else {"likely"})
    todo = [t for _, v, t, _ in results if v in wanted and t]
    USER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    journal = USER_CACHE_DIR / f"spotify-favorites-journal-{time.strftime('%Y%m%d-%H%M%S')}.json"
    lib = Library(host, port=port, timeout=timeout)
    return engine._apply(lib, host, todo, journal, progress=progress), journal


# ---------- the command line ----------


def cmd_playlist(args: argparse.Namespace) -> int:
    try:
        tracks = load_tracks(args.host, args.port, args.timeout, args.catalog)
        a = analyse(Path(args.list), tracks, args.name or "", args.strict)
        print(
            f"{a.name!r}: {len(a.results)} songs, {a.counts['sure']} sure, "
            f"{a.counts['likely']} likely, {a.counts['missing']} not on the disk "
            f"-> {len(a.ids)} tracks."
        )
        print(f"Missing songs: {a.missing}")
        if not args.apply:
            pl = Playlists(args.host, port=args.port, timeout=args.timeout)
            verb = "replace" if same_named(pl, args.host, a.name, args.replace) else "create"
            print(
                f"Dry run: would {verb} {a.name!r} with {len(a.ids)} tracks. "
                "Add --apply to write it."
            )
            return 0

        def progress(done: int, total: int) -> None:
            if done % 25 == 0 or done == total:
                print(f"  {done}/{total}", flush=True)

        n = apply_playlist(
            args.host, args.port, args.timeout, a.name, a.ids, args.replace, progress
        )
    except ForeignPlaylist as e:
        print(f"{e} (--name, or --replace)", file=sys.stderr)
        return 3
    except HapListError as e:
        print(str(e), file=sys.stderr)
        return 2 if str(e).startswith("No catalogue") else 1
    print(f"Playlist {a.name!r} on the player: {n} tracks, read back in order.")
    return 0


def cmd_favorites(args: argparse.Namespace) -> int:
    argv = [args.host, args.list, "--timeout", str(args.timeout)]
    if args.catalog:
        argv += ["--catalog", args.catalog]
    if args.apply:
        argv.append("--apply")
    if args.strict:
        argv.append("--strict")
    return engine.main(argv)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="hap_list",
        description="Rebuild your streaming lists on a Sony HAP from the music on its disk.",
    )
    p.add_argument("host", help="player IP or hostname")
    sub = p.add_subparsers(dest="cmd", required=True)
    for cmd, help_ in (
        ("playlist", "a list becomes a playlist on the player"),
        ("favorites", "liked songs become the player's Favourites"),
    ):
        s = sub.add_parser(cmd, help=help_)
        s.add_argument("list", help="exported list: CSV (Exportify), JSON or .txt")
        s.add_argument(
            "--catalog", metavar="HDD_BROWSE_DB", help="a copy of the player's hdd_browse.db"
        )
        s.add_argument(
            "--apply", action="store_true", help="write to the player (default: dry run)"
        )
        s.add_argument("--strict", action="store_true", help="only the 'sure' matches")
        s.add_argument("--timeout", type=float, default=120.0)
        s.add_argument("--port", type=int, default=API_PORT, help=argparse.SUPPRESS)
        if cmd == "playlist":
            s.add_argument("--name", help="playlist name on the player (default: the file name)")
            s.add_argument(
                "--replace",
                action="store_true",
                help="overwrite a same-named playlist not made by HAP List",
            )
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return cmd_playlist(args) if args.cmd == "playlist" else cmd_favorites(args)


if __name__ == "__main__":
    raise SystemExit(main())
