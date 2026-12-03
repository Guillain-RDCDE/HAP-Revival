#!/usr/bin/env python3
"""Build the app's built-in demo library (HAPRevival/Resources/DemoLibrary/).

The demo mode ("Try without a player") runs an imaginary HAP inside the app,
with no network (HAPKit/Sources/HAPKit/DemoPlayer.swift). It serves this
library exactly as a real player serves its own:

- hdd_browse.db  the player's database, in the player's own schema
                 (Tools/db-schema/hdd_browse.schema.sql), with 46 px thumbnails;
- covers/        the full-size covers, A<album id in hex>.jpg (800 px);
- demo.json      each album's accent colour and what is playing at start.

Every artist, album and track name below is invented, and every cover is
abstract art drawn by Tools/make_demo_covers.swift: no photograph, no
lettering, nothing taken from a real record.

    python3 apps/ios/Tools/make_demo_library.py
"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "HAPRevival" / "Resources" / "DemoLibrary"
SCHEMA = HERE / "db-schema" / "hdd_browse.schema.sql"
SERIAL = "20261202000000"
VERSION = 5000

# (album id, title, artist, year, codec, sample rate, bits, bitrate, accent, cover style, [(title, seconds)])
ALBUMS = [
    (1001, "Lanternes sur l'eau", "Céleste Varenne", 2019, "flac", 96000, 24, 0, (214, 140, 74), "sun",
     [("Quai des heures douces", 254), ("Lanterne rouge", 301), ("Petit matin à Honfleur", 228),
      ("Sous les tilleuls", 276), ("La dernière barque", 342)]),
    (1004, "Northern Glass", "Halden Ensemble", 2021, "dsd", 2822400, 1, 0, (60, 110, 160), "bands",
     [("Fjord Light", 412), ("Glass Harbour", 365), ("Aurora, Slowly", 498), ("Coldwater Hymn", 287)]),
    (1007, "Midnight at the Orrery", "Theo Brandt Trio", 2017, "dsd", 5644800, 1, 0, (40, 52, 110), "rings",
     [("Orrery", 433), ("Brass Moons", 389), ("Clockwork Waltz", 301), ("The Ninth Planet Blues", 521)]),
    (1010, "Copper Skies", "Ines Morow", 2022, "flac", 192000, 24, 0, (200, 96, 60), "mountains",
     [("Copper Skies", 263), ("Dust and Velvet", 241), ("Paper Planes Over Lisbon", 219), ("Late Train South", 287),
      ("Embers", 305)]),
    (1013, "Kumo no Michi", "Aoi Kisaragi", 2020, "flac", 96000, 24, 0, (120, 150, 190), "waves",
     [("Morning Mist", 238), ("Kumo no Michi", 301), ("Summer Festival", 276), ("Bamboo Rain", 264)]),
    (1016, "Slow Tides", "Mareld", 2016, "flac", 44100, 16, 0, (70, 140, 140), "waves",
     [("Low Water", 312), ("Saltmarsh", 284), ("Tidal Clock", 355)]),
    (1019, "Paper Lanterns", "The Wren Assembly", 2015, "mp3", 44100, 16, 320000, (230, 180, 90), "grid",
     [("Paper Lanterns", 214), ("Kite Weather", 198), ("Windmill Song", 233), ("Goodnight, Harbour", 251)]),
    (1022, "Études pour un soir", "Lucien Arbogast", 2018, "flac", 96000, 24, 0, (150, 140, 120), "bauhaus",
     [("Étude n° 1 — Crépuscule", 182), ("Étude n° 2 — Pluie fine", 147), ("Étude n° 3 — Lampe de chevet", 203),
      ("Étude n° 4 — Minuit", 256)]),
    (1025, "Atlas of Small Rooms", "Juniper Vale", 2023, "aac", 44100, 16, 256000, (180, 110, 150), "bauhaus",
     [("Kitchen Radio", 201), ("Hallway", 188), ("The Attic", 246), ("Window Seat", 222)]),
    (1028, "Solstice Variations", "Orchestre Lumière Nord", 2014, "dsd", 2822400, 1, 0, (190, 160, 80), "sun",
     [("Variation I — Aube", 312), ("Variation II — Zénith", 401), ("Variation III — Crépuscule", 377),
      ("Variation IV — Nuit blanche", 455)]),
    (1031, "Blue Hour Sessions", "Nadia Okafor Quintet", 2019, "flac", 88200, 24, 0, (40, 80, 150), "rings",
     [("Blue Hour", 402), ("Rue Oberkampf, 2 a.m.", 365), ("Soft Engines", 330), ("Night Ferry", 418)]),
    (1034, "Driftwood", "Sven Aalto", 2012, "flac", 44100, 16, 0, (140, 110, 80), "bands",
     [("Driftwood", 233), ("North Shore", 251), ("Pine Smoke", 207)]),
    (1037, "Cathedral of Rain", "Elara Voss", 2021, "flac", 48000, 24, 0, (90, 90, 120), "mountains",
     [("Cathedral of Rain", 388), ("Lumen", 267), ("Vesper Bells", 301)]),
    (1040, "Tangerine Static", "Polaroid Weather", 2024, "mp3", 44100, 16, 320000, (240, 130, 50), "grid",
     [("Tangerine Static", 197), ("Cassette Summer", 213), ("Neon Laundromat", 186), ("Rewind", 204)]),
    (1043, "Nocturnes en bleu", "Céleste Varenne", 2023, "flac", 192000, 24, 0, (50, 70, 140), "waves",
     [("Nocturne en bleu", 297), ("Rue des Saules", 265), ("Lune d'hiver", 318)]),
    (1046, "Low Light", "Theo Brandt Trio", 2020, "flac", 96000, 24, 0, (110, 72, 60), "rings",
     [("Low Light", 377), ("Basement Clock", 342), ("Last Set", 455)]),
    (1049, "Meridian", "Halden Ensemble", 2024, "flac", 352800, 24, 0, (110, 160, 150), "sun",
     [("Meridian I", 345), ("Meridian II", 298)]),
]

CODEC_IDS = {"flac": 49, "mp3": 81, "aac": 97, "dsd": 0}
FAVOURITES = {("Copper Skies", 1), ("Northern Glass", 3), ("Blue Hour Sessions", 1), ("Lanternes sur l'eau", 2),
              ("Kumo no Michi", 2), ("Midnight at the Orrery", 1), ("Cathedral of Rain", 1)}
# (album, track number) -> play count; the last ones listed were played last.
PLAYS = [("Slow Tides", 2, 3), ("Paper Lanterns", 1, 4), ("Blue Hour Sessions", 2, 6), ("Northern Glass", 1, 9),
         ("Lanternes sur l'eau", 1, 7), ("Midnight at the Orrery", 3, 5), ("Kumo no Michi", 2, 8),
         ("Copper Skies", 1, 12)]
PLAYLISTS = [(1, "Late Night Hi-Res", [("Midnight at the Orrery", 1), ("Northern Glass", 3), ("Blue Hour Sessions", 4),
                                       ("Nocturnes en bleu", 1), ("Copper Skies", 5)]),
             (2, "Sunday Morning", [("Kumo no Michi", 1), ("Lanternes sur l'eau", 3), ("Slow Tides", 1),
                                    ("Driftwood", 2)])]
START = {"album": 1010, "index": 1, "position": 84}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        spec = [{"id": a[0], "accent": list(a[8]), "style": a[9], "seed": a[0] * 31 + len(a[1])} for a in ALBUMS]
        (Path(tmp) / "spec.json").write_text(json.dumps(spec))
        subprocess.run(["swift", str(HERE / "make_demo_covers.swift"), str(Path(tmp) / "spec.json"), tmp], check=True)
        covers = OUT / "covers"
        covers.mkdir(exist_ok=True)
        for old in covers.glob("*.jpg"):
            old.unlink()
        for f in (Path(tmp) / "covers").glob("*.jpg"):
            (covers / f.name).write_bytes(f.read_bytes())
        thumbs = {a[0]: (Path(tmp) / "thumbs" / f"{a[0]}.png").read_bytes() for a in ALBUMS}

    db_path = OUT / "hdd_browse.db"
    if db_path.exists():
        db_path.unlink()
    db = sqlite3.connect(str(db_path))
    db.executescript(SCHEMA.read_text())
    artists: dict[str, int] = {}
    track_ids: dict[tuple[str, int], int] = {}
    with db:
        db.execute("INSERT INTO FT4502(PROP3601, PROP7020, PROP1086, PROP7065, PROP7221) VALUES(1,'Demo',0,'demo','D')")
        tid = 30001
        for aid, title, artist, year, codec, rate, bits, bitrate, _accent, _style, songs in ALBUMS:
            if artist not in artists:
                artists[artist] = len(artists) + 1
                db.execute("INSERT INTO FT5202(PROP3601, PROP7020, PROP1086, PROP7065, PROP7221) VALUES(?,?,0,?,?)",
                           (artists[artist], artist, artist.lower(), artist[:1].upper()))
            db.execute("INSERT INTO FT000A(PROP3601, PROP6844, PROP78D9, PROPAA10, PROP7020, PROP7055, PROP7065, PROP7221) "
                       "VALUES(?,?,?,?,?,?,?,?)", (aid, year, thumbs[aid], 1, title, artist, title.lower(), title[:1].upper()))
            for n, (song, seconds) in enumerate(songs, 1):
                rate_bitrate = bitrate or rate * max(bits, 1) * 2
                fav = 1 if (title, n) in FAVOURITES else 0
                ext = {"dsd": "dsf", "mp3": "mp3", "aac": "m4a"}.get(codec, "flac")
                db.execute(
                    "INSERT INTO FT0002(PROP3601, PROP304B, PROP3046, PROP3047, PROP3048, PROP304C, PROP1086, PROP7045, "
                    "PROP7052, PROP706F, PROP7070, PROP10E7, PROP08E8, PROP08E9, PROP08EA, PROP58DF, PROP7020, PROP2053, "
                    "PROP6844, PROP087E, PROP10DE, PROPB2BB, PROP207B, PROP7065, PROP7221, PROP7007, PROP10A3) "
                    "VALUES(?,?,0,?,?,?,0,1,?,0,0,0,0,0,0,1,?,?,?,?,?,?,0,?,?,?,1)",
                    (tid, CODEC_IDS[codec], seconds, rate, rate_bitrate, artists[artist], song, n, year, fav, bits, aid,
                     song.lower(), song[:1].upper(), f"{n:02d} {song}.{ext}"))
                track_ids[(title, n)] = tid
                tid += 1
        for order, (album, n, count) in enumerate(PLAYS, 1):
            db.execute("UPDATE FT0002 SET PROP3046 = ?, PROPAA0E = ? WHERE PROP3601 = ?", (count, 100 + order, track_ids[(album, n)]))
        for pid, name, entries in PLAYLISTS:
            db.execute("INSERT INTO FTF003(PROP3601, PROP7020, PROP106E, PROPAA70, PROP7065, PROP7221) VALUES(?,?,?,?,?,?)",
                       (pid, name, len(entries), 3, name.lower(), name[:1].upper()))
            db.executemany("INSERT INTO FTF004 VALUES(?,?,?)", [(track_ids[e], pid, i) for i, e in enumerate(entries)])
        db.executemany("INSERT INTO FTF0FF VALUES(?,?,?)", [(0, VERSION, ""), (1, 0, SERIAL), (256, 0, "ver 14.00")])
    db.execute("VACUUM")
    db.close()
    meta = {"accents": {str(a[0]): list(a[8]) for a in ALBUMS}, "start": START}
    (OUT / "demo.json").write_text(json.dumps(meta, indent=1) + "\n")
    total = sum(f.stat().st_size for f in OUT.rglob("*") if f.is_file())
    print(f"{len(ALBUMS)} albums, {len(artists)} artists, {len(track_ids)} tracks; {total / 1e6:.1f} MB in {OUT}")


if __name__ == "__main__":
    main()
