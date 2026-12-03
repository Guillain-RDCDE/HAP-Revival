#!/usr/bin/env python3
"""tools/mock_hap.py with a bigger demo library, for the iOS app's screenshots.

The stock mock has three library tracks, which is right for testing the tools
and too small to show what shelves and grids look like. This adds a few dozen
tracks over fifteen albums (PCM, hi-res, DSD, lossy), fills the player's
automatic playlists, marks some favourites, creates one user playlist and
draws nicer covers. Everything else — every shape, every quirk — is the mock's.

    python3 apps/ios/Tools/demo_player.py            # 127.0.0.1:60200
    python3 apps/ios/Tools/demo_player.py --port 60250

Nothing here talks to a real player.
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "tools"))

import mock_hap  # noqa: E402
from hap_png import COLOR_RGB, encode_png  # noqa: E402

# (album, artist, year, codec, rate, bits, accent, [(title, seconds)])
ALBUMS = [
    ("Random Access Memories", "Daft Punk", "2013", "flac", 88200, 24, (214, 168, 74),
     [("Give Life Back to Music", 274), ("Instant Crush", 337), ("Get Lucky", 369), ("Contact", 381)]),
    ("Sunday at the Village Vanguard", "Bill Evans Trio", "1961", "dsd", 2822400, 1, (40, 92, 150),
     [("Gloria's Step", 361), ("My Man's Gone Now", 382), ("Solar", 535)]),
    ("In Rainbows", "Radiohead", "2007", "flac", 44100, 16, (226, 92, 60),
     [("15 Step", 237), ("Nude", 255), ("Weird Fishes/Arpeggi", 318), ("Reckoner", 290)]),
    ("Sleep", "Max Richter", "2015", "flac", 96000, 24, (70, 84, 140),
     [("Dream 1 (before the wind)", 422), ("Path 5 (delta)", 393), ("Space 11 (invisible)", 478)]),
    ("Come Away with Me", "Norah Jones", "2002", "dsd", 2822400, 1, (190, 120, 90),
     [("Don't Know Why", 186), ("Seven Years", 145), ("Come Away with Me", 198)]),
    ("The Dark Side of the Moon", "Pink Floyd", "1973", "flac", 192000, 24, (30, 30, 46),
     [("Speak to Me", 67), ("Time", 413), ("Money", 382), ("Us and Them", 469)]),
    ("Head Hunters", "Herbie Hancock", "1973", "flac", 96000, 24, (236, 120, 40),
     [("Chameleon", 941), ("Watermelon Man", 389), ("Sly", 610)]),
    ("Goldberg Variations (1981)", "Glenn Gould", "1982", "flac", 96000, 24, (160, 150, 120),
     [("Aria", 182), ("Variation 1", 66), ("Variation 25", 382)]),
    ("Moon Safari", "Air", "1998", "flac", 44100, 16, (110, 180, 210),
     [("La femme d'argent", 428), ("Sexy Boy", 298), ("Kelly Watch the Stars", 225)]),
    ("Rumours", "Fleetwood Mac", "1977", "flac", 96000, 24, (180, 150, 110),
     [("Dreams", 257), ("Go Your Own Way", 223), ("The Chain", 271)]),
    ("re:member", "Ólafur Arnalds", "2018", "flac", 48000, 24, (90, 130, 120),
     [("re:member", 276), ("saman", 172), ("ypsilon", 214)]),
    ("async", "Ryuichi Sakamoto", "2017", "flac", 96000, 24, (120, 120, 128),
     [("andata", 278), ("solari", 230), ("ZURE", 302)]),
    ("Blue Train", "John Coltrane", "1957", "dsd", 5644800, 1, (30, 70, 170),
     [("Blue Train", 643), ("Moment's Notice", 551), ("Lazy Bird", 420)]),
    ("Vespertine", "Björk", "2001", "mp3", 44100, 16, (220, 220, 230),
     [("Hidden Place", 328), ("Cocoon", 271), ("Pagan Poetry", 314)]),
]

_COVERS: dict[int, bytes] = {}


def fancy_cover(accent: tuple[int, int, int], seed: int, size: int = 320) -> bytes:
    """A diagonal gradient with a soft disc and rings — reads as 'album art' at any size."""
    r0, g0, b0 = accent
    light = tuple(min(255, c + 70) for c in accent)
    dark = tuple(max(0, int(c * 0.25)) for c in accent)
    cx = size * (0.3 + 0.4 * ((seed * 37) % 100) / 100)
    cy = size * (0.3 + 0.4 * ((seed * 61) % 100) / 100)
    radius = size * (0.22 + 0.12 * ((seed * 13) % 100) / 100)
    pixels = bytearray()
    for y in range(size):
        for x in range(size):
            t = (x + y) / (2 * size - 2)
            r = light[0] * (1 - t) + dark[0] * t
            g = light[1] * (1 - t) + dark[1] * t
            b = light[2] * (1 - t) + dark[2] * t
            d = math.hypot(x - cx, y - cy)
            if d < radius:
                k = 0.55 + 0.45 * (1 - d / radius)
                r, g, b = r * (1 - k) + 250 * k, g * (1 - k) + 245 * k, b * (1 - k) + 235 * k
            elif int(d) % 18 < 2 and d < radius * 2.6:
                r, g, b = r * 0.82, g * 0.82, b * 0.82
            pixels += bytes((int(r) & 255, int(g) & 255, int(b) & 255))
    return encode_png(size, size, bytes(pixels), color_type=COLOR_RGB)


def build() -> None:
    tid = 200001
    extra: list[mock_hap.Track] = []
    for album, artist, year, codec, rate, bits, accent, songs in ALBUMS:
        for i, (title, seconds) in enumerate(songs, 1):
            ext = {"dsd": "dsf", "mp3": "mp3"}.get(codec, "flac")
            bitrate = 320000 if codec == "mp3" else rate * bits * 2
            t = mock_hap.Track(tid, title, artist, album, artist, f"{i:02d} - {title}.{ext}", codec, rate,
                               bits, bitrate, float(seconds), "storage:internal", accent)
            t.year = year
            extra.append(t)
            tid += 1
    # The demo queue the mock plays through stays its own four tracks first,
    # so "now playing" opens on the 24/96 Mahler as in the web UI's demo.
    mock_hap.DEMO_TRACKS.extend(extra)

    for i, t in enumerate(mock_hap.DEMO_TRACKS):
        if not t.streaming:
            cover = fancy_cover(t.accent, i // 3 + len(t.album))
            _COVERS[t.id] = cover
            t.cover_png = (lambda c=cover: c)

    favourites = {200003, 200005, 200012, 200016, 200021, 200025, 200031, 200036, 163902}
    for t in mock_hap.DEMO_TRACKS:
        if t.id in favourites:
            t.favorite_type = "favorite"

    by_album: dict[str, list[mock_hap.Track]] = {}
    for t in mock_hap._library_tracks():
        by_album.setdefault(t.album, []).append(t)

    original_track_json = mock_hap._track_json

    def track_json(t, host):
        out = original_track_json(t, host)
        siblings = by_album.get(t.album, [t])
        out["track_number"] = siblings.index(t) + 1
        year = getattr(t, "year", "2014")
        out["release_date"] = year
        out["album"]["release_date"] = year
        out["album"]["number_of_tracks"] = len(siblings)
        return out

    original_album_json = mock_hap._album_json

    def album_json(name, host):
        out = original_album_json(name, host)
        out["release_date"] = getattr(by_album.get(name, [None])[0], "year", "2014")
        return out

    mock_hap._track_json = track_json
    mock_hap._album_json = album_json

    # The player's four automatic lists, filled, plus one of the owner's.
    lib = [t.id for t in mock_hap._library_tracks()]
    autos = {
        -1: ("Newly Added", list(reversed(lib))[:24]),
        -2: ("Most Played", lib[3:40:3]),
        -3: ("Least Played", lib[1:30:4]),
        -4: ("Recently Played", [200012, 200001, 200021, 163902, 200031, 200008, 200040, 200017]),
    }
    with mock_hap.STATE.lock:
        for pid, (name, ids) in autos.items():
            mock_hap.STATE.playlists[pid] = {"name": name, "tracks": ids, "version": 0}
        mock_hap.STATE.playlists[1] = {"name": "Late Night Hi-Res", "tracks": [200016, 200017, 200009, 163756, 200033], "version": 5}
        mock_hap.STATE.playlists[2] = {"name": "Sunday Morning", "tracks": [200027, 200013, 200028], "version": 3}
        mock_hap.STATE.next_playlist_id = 3

    def playlists_json(host):
        out = []
        with mock_hap.STATE.lock:
            for pid in sorted(mock_hap.STATE.playlists, key=lambda p: (p > 0, abs(p))):
                pl = mock_hap.STATE.playlists[pid]
                out.append(mock_hap._playlist_json(pid, pl["name"], len(pl["tracks"]), pl["version"], host))
        return out

    mock_hap._playlists_json = playlists_json

    # The stock mock reports the track id as the album id; a real player gives
    # the library's album id, which is what the app navigates with.
    original_now_playing = mock_hap.now_playing

    def now_playing(host):
        out = original_now_playing(host)
        t = mock_hap.STATE.current()
        if not t.streaming and "albumID" in out:
            out["albumID"] = f"audio:album?id={mock_hap._album_id(t.album)}"
        return out

    mock_hap.now_playing = now_playing

    # A real player serves album art under contentdb too
    # (`audio/albums/images/cover_art/<id>`); the stock mock routes that path to
    # its library handler and answers 404. Serve the cover first.
    original_get = mock_hap.MockHandler.do_GET

    def do_get(handler):
        if handler.path.startswith(mock_hap.CONTENTDB_BASE) and "/cover_art/" in handler.path:
            cid = handler.path.rsplit("/", 1)[-1].split("?", 1)[0]
            for t in mock_hap.DEMO_TRACKS:
                if t.cover_id == cid:
                    handler._send(200, "image/png", t.cover_png())
                    return
        original_get(handler)

    mock_hap.MockHandler.do_GET = do_get


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--port", type=int, default=60200)
    p.add_argument("--bind", default="127.0.0.1")
    p.add_argument("--model", choices=mock_hap.MODELS, default=mock_hap.MODELS[0])
    a = p.parse_args()
    mock_hap.STATE = mock_hap.DeviceState(a.model)
    build()
    server = mock_hap.make_server(a.bind, a.port)
    print(f"demo {a.model} with {len(mock_hap._library_tracks())} library tracks on http://{a.bind}:{a.port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
