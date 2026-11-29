#!/usr/bin/env python3
"""
Spotify list -> HAP favourites.

Since Sony switched Spotify off on the HAP (17 November 2026), the music you
used to stream is, for a lot of it, already on the player's disk -- under a
slightly different name. This tool reads a Spotify track list (Liked Songs or
any playlist), finds each song in the player's harvested catalogue, and marks
the matches as favourites on the player.

Input, any of: a CSV exported from Spotify (Exportify format: "Track Name",
"Artist Name(s)", "Album Name", "Duration (ms)"); a JSON list of
``{"title", "artists": [...], "album", "duration_ms"}``; or a .txt with one
``n ¦ title ¦ artist|artist ¦ album ¦ m:ss`` line per song.

The catalogue comes from a harvest (``hap_library.py <ip> harvest``, ~90 min)
or, much faster, from a copy of the player's ``hdd_browse.db`` (``--catalog``):
its ids are the REST track ids, so an older copy still works for every track
it knows.

    python tools/hap_library.py <ip> harvest                      # once, ~90 min
    python tools/spotify_to_favorites.py <ip> liked.csv --catalog hdd_browse.db
    python tools/spotify_to_favorites.py <ip> liked.csv            # dry run + report
    python tools/spotify_to_favorites.py <ip> liked.csv --apply    # mark favourites
    python tools/spotify_to_favorites.py <ip> --undo <journal.json>

Three verdicts per song:

- ``sure``: same title once cleaned (remaster/live/feat. noise removed) and
  one of the Spotify artists found in the track's artist, album artist or
  file name.
- ``likely``: tolerant on purpose. Title nearly equal (>= 0.8, or one title
  inside the other) with the artist roughly found (>= 0.6: shared words,
  near spelling, file name), or same title of 2+ words and same duration
  (+-2 s) whatever the artist tag says.
  Marked by default; ``--strict`` keeps only the sure ones.
- ``missing``: not on the disk.

When several files match (compilations, duplicates), only ONE is marked:
artist match first, then closest duration, then best resolution.

Every write is journalled; ``--undo`` puts back ``normal`` on exactly the
tracks this tool changed, never on the ones that were favourites before.
Stdlib only.
"""

from __future__ import annotations

import argparse
import csv
import difflib
import json
import re
import sys
import time
from pathlib import Path

from hap_common import USER_CACHE_DIR
from hap_library import Library, LibraryError, _fold, load_harvest

NOISE = re.compile(
    r"\b(remaster\w*|\d{4} remaster\w*|remasteris\w*|live|version|edit|mono|stereo|mix|deluxe|"
    r"bonus|single|radio|album|original|acoustic|demo|feat\.?|ft\.?|featuring|with|"
    r"bande originale|from|soundtrack|explicit|versione|vers)\b"
)


#: Tolerance. A Spotify artist counts as found from this score up (0..1).
ARTIST_OK = 0.6
#: Words that say nothing about who plays ("Booker T. & the M.G.'s").
ARTIST_STOPWORDS = {
    "the",
    "and",
    "les",
    "des",
    "his",
    "her",
    "orchestra",
    "orchestre",
    "band",
    "trio",
    "quartet",
    "ensemble",
    "group",
    "sound",
    "music",
}
#: Part numbers: "Hermit Part III" is not "Hermit Part II".
NUMERALS = {
    "i",
    "ii",
    "iii",
    "iv",
    "v",
    "vi",
    "vii",
    "viii",
    "ix",
    "x",
    "1",
    "2",
    "3",
    "4",
    "5",
    "6",
    "7",
    "8",
    "9",
    "10",
}
#: A looser title is accepted with the same artist AND the same length (+-2 s).
TITLE_WITH_DURATION = 0.55
#: Near-title threshold (0..1) for the "likely" verdict.
TITLE_NEAR = 0.8


def clean_title(title: str) -> str:
    """Fold a title down to the words that identify the song."""
    t = _fold(title)
    # "(Remastered 2011)", "[Live]", "(feat. X)" -> dropped if they look like noise.
    t = re.sub(r"[(\[][^)\]]*[)\]]", lambda m: "" if NOISE.search(m.group(0)) else m.group(0), t)
    # "Song - 2011 Remaster", "Song - Live at ...", "Song / version" -> dropped.
    t = re.sub(r"\s[-–/]\s.*$", lambda m: "" if NOISE.search(m.group(0)) else m.group(0), t)
    t = re.sub(r"\b(feat\.?|ft\.?|featuring)\s.*$", "", t)
    t = t.replace("&", " and ")
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())


def clean_artist(name: str) -> str:
    t = _fold(name).replace("&", " and ")
    t = re.sub(r"^the\s+", "", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(t.split())


# ---------- reading the Spotify list ----------


def _col(row: dict, *names: str) -> str:
    for n in names:
        for k, v in row.items():
            if k and k.strip().lower() == n.lower():
                return (v or "").strip()
    return ""


def read_spotify(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".txt":
        # "n ¦ title ¦ artist|artist ¦ album ¦ m:ss", as read off the web player.
        songs = []
        for line in text.splitlines():
            parts = [x.strip() for x in line.split("¦")]
            if len(parts) < 5:
                continue
            m, _, sec = parts[4].partition(":")
            songs.append(
                {
                    "title": parts[1],
                    "artists": [a for a in parts[2].split("|") if a],
                    "album": parts[3],
                    "duration": int(m) * 60 + int(sec) if m.isdigit() and sec.isdigit() else 0,
                }
            )
        return songs
    if path.suffix.lower() == ".json":
        items = json.loads(text)
        return [
            {
                "title": i.get("title", ""),
                "artists": list(i.get("artists") or []),
                "album": i.get("album", ""),
                "duration": int(i.get("duration_ms") or 0) / 1000,
            }
            for i in items
        ]
    songs = []
    for row in csv.DictReader(text.splitlines()):
        title = _col(row, "Track Name", "Title", "Name", "Titre")
        if not title:
            continue
        artists = _col(row, "Artist Name(s)", "Artist Name", "Artist", "Artists", "Artiste")
        ms = _col(row, "Duration (ms)", "Track Duration (ms)", "duration_ms")
        songs.append(
            {
                "title": title,
                "artists": [a.strip() for a in re.split(r"[,;]", artists) if a.strip()],
                "album": _col(row, "Album Name", "Album"),
                "duration": int(ms) / 1000 if ms.isdigit() else 0,
            }
        )
    return songs


# ---------- matching ----------


def _artist_hay(track: dict) -> str:
    return (
        " "
        + " ".join(
            clean_artist(x)
            for x in (
                (track.get("artist") or {}).get("name", ""),
                ((track.get("album") or {}).get("album_artist") or {}).get("name", ""),
                track.get("filename", ""),
                (track.get("album") or {}).get("name", ""),
            )
        )
        + " "
    )


def artist_score(song: dict, track: dict) -> float:
    """0..1: how well one of the Spotify artists shows up on the track.

    Tolerant on purpose: "Lee Scratch Perry" vs "Lee Perry", "Johhny Osbourne"
    vs "Johnny Osbourne", an artist only present in the file name -- all count.
    """
    hay = _artist_hay(track)
    tag = clean_artist((track.get("artist") or {}).get("name", ""))
    best = 0.0
    for a in song["artists"]:
        ca = clean_artist(a)
        if not ca:
            continue
        if f" {ca} " in hay:
            return 1.0
        words = [w for w in ca.split() if len(w) > 2 and w not in ARTIST_STOPWORDS]
        if words:
            best = max(best, sum(f" {w} " in hay for w in words) / len(words))
        if tag:
            # Near spelling only ("Johhny" / "Johnny"): two unrelated names
            # easily reach 0.6 with difflib, so this path needs 0.85.
            r = difflib.SequenceMatcher(None, ca, tag).ratio()
            if r >= 0.85:
                best = max(best, r)
    return best


def _artist_found(song: dict, track: dict) -> bool:
    return artist_score(song, track) >= ARTIST_OK


def _dur_ok(song: dict, track: dict, tol: float) -> bool:
    return (
        bool(song["duration"] and track.get("duration"))
        and abs(song["duration"] - float(track["duration"])) <= tol
    )


def _rank(song: dict, track: dict) -> tuple:
    codec = track.get("codec") or {}
    dur = song["duration"] and track.get("duration")
    gap = abs(song["duration"] - float(track["duration"])) if dur else 999
    return (
        _artist_found(song, track),
        -gap,
        (codec.get("codec_type") or "") == "flac",
        int(codec.get("sample_rate") or 0),
        int(codec.get("bit_width") or 0),
    )


def title_keys(name: str) -> list[str]:
    """The cleaned title, plus the part after a leading "Something - " if any.

    Compilations often tag the title as "Piero Umiliani - Cinque Bambole" or
    "Diva - Promenade sentimentale"; the second key is what the song is called.
    """
    keys = [clean_title(name)]
    if " - " in name:
        rest = clean_title(name.split(" - ", 1)[1])
        if rest and rest not in keys:
            keys.append(rest)
    return [k for k in keys if k]


def build_index(tracks: list[dict]) -> dict[str, list[dict]]:
    idx: dict[str, list[dict]] = {}
    for t in tracks:
        for key in title_keys(t.get("name", "")):
            idx.setdefault(key, []).append(t)
    return idx


def _inner_titles(title: str) -> list[str]:
    """What a title holds in brackets, when that is a name, not noise:
    "Hellé (Ballade)" is the track called "Ballade" of the film Hellé."""
    out = []
    for m in re.finditer(r"[(\[]([^)\]]+)[)\]]", _fold(title)):
        if not NOISE.search(m.group(0)):
            k = clean_title(m.group(1))
            if k:
                out.append(k)
    return out


def word_index(idx: dict[str, list[dict]]) -> dict[str, list[str]]:
    """Title words, plus "@artist" entries, to find near titles quickly."""
    keys_by_word: dict[str, list[str]] = {}
    for k, tracks in idx.items():
        for w in set(k.split()):
            if len(w) > 2:
                keys_by_word.setdefault(w, []).append(k)
        for t in tracks:
            a = clean_artist((t.get("artist") or {}).get("name", ""))
            if a:
                keys_by_word.setdefault("@" + a, []).append(k)
    return keys_by_word


def title_score(a: str, b: str) -> float:
    """0..1 between two cleaned titles; one title inside the other counts high."""
    wa, wb = set(a.split()), set(b.split())
    if (wa ^ wb) and (wa ^ wb) <= NUMERALS:
        return 0.0  # same words, another part number
    r = difflib.SequenceMatcher(None, a, b).ratio()
    short, long_ = sorted((a, b), key=len)
    # One title inside the other, but never a lone word ("Sunny", "Nostalgia").
    if len(short.split()) >= 2 and f" {short} " in f" {long_} ":
        r = max(r, 0.9)
    return r


def _is_prefix(a: str, b: str) -> bool:
    """One cleaned title starts the other, word for word."""
    short, long_ = sorted((a, b), key=len)
    if not short or short == long_ or not f"{long_} ".startswith(f"{short} "):
        return False
    # "hermit" / "hermit part iii": what is left is a part number, another track.
    return not set(long_[len(short) :].split()) <= NUMERALS | {"part", "pt"}


def _near(song: dict, key: str, idx: dict, keys_by_word: dict) -> tuple | None:
    """Best (score, rank, track) among near titles, or None."""
    # Near titles: among titles sharing a word, plus every title by the same artist.
    pool = {k for w in key.split() if len(w) > 2 for k in keys_by_word.get(w, [])}
    for a in song["artists"]:
        pool.update(keys_by_word.get("@" + clean_artist(a), []))
    scored = []
    for k in pool:
        r = title_score(key, k)
        prefix = _is_prefix(key, k)
        if r < TITLE_NEAR and not prefix and r < TITLE_WITH_DURATION:
            continue
        for t in idx[k]:
            a = artist_score(song, t)
            if a < ARTIST_OK:
                continue
            if r >= TITLE_NEAR:
                scored.append((r, _rank(song, t), t))
            elif prefix and a == 1.0 and _dur_ok(song, t, 25):
                # "Kaira 1970" / "Kaira", "Niamos - S2 Club Mix" / "Niamos ! Season 2
                # club mix": a one-word title, only from the very same artist, and
                # at a similar length ("Nostalgia" 3:28 is not "Nostalgia dell'isola"
                # 1:35, "Hermit Part III" 4:05 is not "Hermit" 4:47).
                scored.append((0.85, _rank(song, t), t))
            elif r >= TITLE_WITH_DURATION and _dur_ok(song, t, 2):
                # "Solos de guitare" / "Solos de guitares avec Papa et Sekou
                # Diabate": close title, same artist, same length to the second.
                scored.append((0.8, _rank(song, t), t))
    return max(scored, key=lambda s: (s[0], s[1])) if scored else None


def match(song: dict, idx: dict[str, list[dict]], keys_by_word: dict[str, list[str]]) -> tuple:
    key = clean_title(song["title"])
    exact = idx.get(key, [])
    if exact:
        best = max(exact, key=lambda t: _rank(song, t))
        if _artist_found(song, best):
            return "sure", best, 1.0
        # Same title, other artist tag: only if the durations agree and the
        # title is not a generic one-worder ("Intro", "home", "Sunny").
        if len(key.split()) >= 2 and _dur_ok(song, best, 2):
            return "likely", best, 1.0
    # The name in brackets ("Hellé (Ballade)"), with the artist.
    for inner in _inner_titles(song["title"]):
        found = [t for t in idx.get(inner, []) if _artist_found(song, t)]
        if found:
            return "likely", max(found, key=lambda t: _rank(song, t)), 0.9
    near = _near(song, key, idx, keys_by_word)
    if near:
        return "likely", near[2], near[0]
    return "missing", None, 0.0


def _track_label(t: dict) -> str:
    return (
        f"{(t.get('artist') or {}).get('name', '')} - {t.get('name', '')} "
        f"[{(t.get('album') or {}).get('name', '')}] #{t.get('trackid')}"
    )


def tracks_from_catalog(db_path: str) -> list[dict]:
    """Track dicts, shaped like a REST harvest, from a copy of hdd_browse.db.

    The catalogue ids (PROP3601) are the REST `trackid`s, so a copy taken off
    the disk earlier is enough: no 90-minute harvest. Tracks added since the
    copy are simply not seen.
    """
    from hap_catalog import open_catalog

    db = open_catalog(db_path)
    rows = db.execute(
        """SELECT t.PROP3601 AS id, t.PROP7020 AS title, t.PROP7007 AS file,
                  t.PROP3047 AS dur, t.PROP304B AS codec, t.PROP3048 AS rate,
                  t.PROP10DE AS bits, ar.PROP7020 AS artist,
                  al.PROP7020 AS album, al.PROP7055 AS album_artist
           FROM FT0002 t
           LEFT JOIN FT5202 ar ON ar.PROP3601 = t.PROP7052
           LEFT JOIN FT000A al ON al.PROP3601 = t.PROPB2BB"""
    ).fetchall()
    from hap_catalog import codec_name

    return [
        {
            "trackid": r["id"],
            "name": r["title"] or "",
            "filename": r["file"] or "",
            "duration": r["dur"] or 0,
            "artist": {"name": r["artist"] or ""},
            "album": {
                "name": r["album"] or "",
                "album_artist": {"name": str(r["album_artist"] or "")},
            },
            "codec": {
                "codec_type": codec_name(r["codec"]).lower(),
                "sample_rate": r["rate"] or 0,
                "bit_width": r["bits"] or 0,
            },
        }
        for r in rows
    ]


# ---------- main ----------


def _undo(lib: Library, journal_path: str) -> int:
    journal = json.loads(Path(journal_path).read_bytes().decode("utf-8"))
    for tid in journal["marked"]:
        lib.set_favorite(int(tid), "normal")
    print(f"{len(journal['marked'])} favourites removed (the ones this tool had added).")
    return 0


def _load_tracks(lib: Library, args: argparse.Namespace) -> list[dict]:
    if not args.catalog:
        return (load_harvest(args.host) or {}).get("tracks") or []
    tracks = tracks_from_catalog(args.catalog)
    # The copy does not know today's favourites: ask the player (a fast call).
    try:
        already = {t["trackid"] for t in lib.favorites(0, 2000).items}
    except LibraryError as e:
        print(f"(could not read current favourites: {e}; assuming none)", file=sys.stderr)
        already = set()
    for t in tracks:
        if t["trackid"] in already:
            t["favorite_type"] = "favorite"
    return tracks


def _write_report(path: Path, results: list[tuple]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(
            [
                "verdict",
                "spotify_title",
                "spotify_artists",
                "spotify_album",
                "hap_track",
                "hap_trackid",
                "score",
            ]
        )
        for s, v, t, sc in results:
            w.writerow(
                [
                    v,
                    s["title"],
                    ", ".join(s["artists"]),
                    s["album"],
                    _track_label(t) if t else "",
                    t.get("trackid") if t else "",
                    f"{sc:.2f}",
                ]
            )


def _apply(lib: Library, host: str, todo: list[dict], journal: Path, progress=None) -> int:
    marked: list[int] = []
    failed: list[tuple[int, str]] = []
    already = 0
    seen: set[int] = set()

    def save() -> None:
        payload = {"host": host, "marked": marked, "failed": failed}
        journal.write_bytes(json.dumps(payload, indent=1).encode("utf-8"))

    for t in todo:
        if t["trackid"] in seen:
            continue
        seen.add(t["trackid"])
        if t.get("favorite_type") == "favorite":
            already += 1
            continue
        try:
            lib.set_favorite(int(t["trackid"]), "favorite")
            marked.append(t["trackid"])
        except LibraryError as e:
            failed.append((t["trackid"], str(e)))
        # Saved after every track: the player takes ~30 s per write, so a run
        # cut short must still be undoable, and a rerun skips what is done.
        save()
        print(f"{len(seen)}/{len(todo)} {_track_label(t)}", flush=True)
        if progress:
            progress(len(seen), len(todo))
    save()
    print(
        f"{len(marked)} favourites added, {already} were already favourites, {len(failed)} failed."
    )
    print(f"Undo: python tools/spotify_to_favorites.py {host} --undo {journal}")
    return 0 if not failed else 1


def run(args: argparse.Namespace) -> int:
    lib = Library(args.host, timeout=args.timeout)
    USER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    if args.undo:
        return _undo(lib, args.undo)

    tracks = _load_tracks(lib, args)
    if not tracks:
        print(
            f"No catalogue: run  python tools/hap_library.py {args.host} harvest, or use --catalog",
            file=sys.stderr,
        )
        return 2
    idx = build_index(tracks)
    keys_by_word = word_index(idx)
    songs = read_spotify(Path(args.spotify))
    results = [(s, *match(s, idx, keys_by_word)) for s in songs]

    stamp = time.strftime("%Y%m%d-%H%M%S")
    report = USER_CACHE_DIR / f"spotify-match-{stamp}.csv"
    _write_report(report, results)
    counts = {v: sum(1 for r in results if r[1] == v) for v in ("sure", "likely", "missing")}
    print(
        f"{len(songs)} Spotify songs: {counts['sure']} sure, {counts['likely']} likely, "
        f"{counts['missing']} not on the disk."
    )
    print(f"Report: {report}")
    if not args.apply:
        print("Dry run: nothing written to the player. Add --apply to mark the favourites.")
        return 0

    wanted = {"sure"} | (set() if args.strict else {"likely"})
    todo = [t for _, v, t, _ in results if v in wanted and t]
    return _apply(lib, args.host, todo, USER_CACHE_DIR / f"spotify-favorites-journal-{stamp}.json")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Mark a Spotify list as favourites on a Sony HAP.")
    p.add_argument("host")
    p.add_argument("spotify", nargs="?", help="Spotify list: CSV (Exportify), JSON or .txt")
    p.add_argument("--apply", action="store_true", help="write the favourites (default: dry run)")
    p.add_argument(
        "--strict",
        action="store_true",
        help="mark only the 'sure' matches (default: sure + likely)",
    )
    p.add_argument("--undo", metavar="JOURNAL", help="remove the favourites a previous run added")
    p.add_argument(
        "--catalog",
        metavar="HDD_BROWSE_DB",
        help="use a copy of the player's hdd_browse.db instead of a harvest",
    )
    p.add_argument("--timeout", type=float, default=120.0)
    args = p.parse_args(argv)
    if not args.undo and not args.spotify:
        p.error("give a Spotify CSV/JSON file, or --undo <journal>")
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
