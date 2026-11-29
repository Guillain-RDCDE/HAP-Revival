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


def _load_catalogue(args: argparse.Namespace) -> list[dict]:
    lib = Library(args.host, port=args.port, timeout=args.timeout)
    return engine._load_tracks(lib, args)


def cmd_playlist(args: argparse.Namespace) -> int:
    name = args.name or Path(args.list).stem
    tracks = _load_catalogue(args)
    if not tracks:
        print(
            f"No catalogue: run  python tools/hap_library.py {args.host} harvest, or use --catalog",
            file=sys.stderr,
        )
        return 2
    results = match_songs(engine.read_spotify(Path(args.list)), tracks)
    ids = playlist_tracks(results, args.strict)
    counts = {v: sum(1 for r in results if r[1] == v) for v in ("sure", "likely", "missing")}
    print(
        f"{name!r}: {len(results)} songs, {counts['sure']} sure, {counts['likely']} likely, "
        f"{counts['missing']} not on the disk -> {len(ids)} tracks."
    )

    USER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    engine._write_report(USER_CACHE_DIR / f"hap-list-{_safe_file_name(name)}-{stamp}.csv", results)
    missing_md = USER_CACHE_DIR / f"hap-list-{_safe_file_name(name)}-missing.md"
    missing_md.write_bytes(missing_markdown(name, results).encode("utf-8"))
    print(f"Missing songs: {missing_md}")

    pl = Playlists(args.host, port=args.port, timeout=args.timeout)
    registry = load_registry()
    ours = registry.get(args.host, {})
    try:
        same_name = pl.find(name)
    except PlaylistError as e:
        print(f"Could not list the player's playlists: {e}", file=sys.stderr)
        return 1
    foreign = [p for p in same_name if ours.get(name) != p.playlist_id]
    if foreign and not args.replace:
        print(
            f"The player already has a playlist {name!r} that HAP List did not make. "
            "Rename the list (--name), or pass --replace to overwrite it.",
            file=sys.stderr,
        )
        return 3
    if not args.apply:
        verb = "replace" if same_name else "create"
        print(f"Dry run: would {verb} {name!r} with {len(ids)} tracks. Add --apply to write it.")
        return 0

    def created(pid: int) -> None:
        # Recorded before the first track goes in: a run that fails halfway
        # leaves a playlist that the next run knows it may replace.
        registry.setdefault(args.host, {})[name] = pid
        save_registry(registry)

    def progress(done: int, total: int) -> None:
        if done % 25 == 0 or done == total:
            print(f"  {done}/{total}", flush=True)

    try:
        for p in same_name:
            pl.delete(p.playlist_id)
        pid = pl.write(name, ids, progress=progress, created=created)
        written = pl.track_ids(pid)
    except PlaylistError as e:
        print(f"The player refused: {e}", file=sys.stderr)
        return 1
    if written != ids:
        print(
            f"Written, but the player reads back {len(written)} of {len(ids)} tracks.",
            file=sys.stderr,
        )
        return 1
    print(f"Playlist {name!r} on the player: {len(written)} tracks, read back in order.")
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
