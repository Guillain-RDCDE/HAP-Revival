"""Simulated libraries and listeners for the smart lists, and the shared test vectors.

Everything here is generated from SplitMix64, so the same code always gives the
same files. The files in tests/fixtures/smart_lists/ are what the Swift and
Kotlin ports must reproduce; test_smart_lists.py checks that this module still
generates them byte for byte, and that the engine still answers them.

    python tests/smart_lists_scenarios.py --write    # regenerate the vectors

Regenerate only on purpose (a tunable or a recipe changed), and say so in the
commit: the ports must then follow.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "tools"))

import smart_lists as sl  # noqa: E402

FIXTURES = HERE / "fixtures" / "smart_lists"
DAY = sl.DAY

# 2 December 2026, 12:00 in Paris.
NOW = int(datetime(2026, 12, 2, 11, 0, tzinfo=timezone.utc).timestamp())
# Paris left summer time on 25 October 2026 at 01:00 UTC.
DST_END = int(datetime(2026, 10, 25, 1, 0, tzinfo=timezone.utc).timestamp())


def paris_tz(t: int) -> int:
    """UTC offset of Paris in minutes, good enough for 2024-2026."""
    year = datetime.fromtimestamp(t, timezone.utc).year
    starts = {2024: (3, 31), 2025: (3, 30), 2026: (3, 29)}
    ends = {2024: (10, 27), 2025: (10, 26), 2026: (10, 25)}
    s = int(datetime(year, *starts[year], 1, 0, tzinfo=timezone.utc).timestamp())
    e = int(datetime(year, *ends[year], 1, 0, tzinfo=timezone.utc).timestamp())
    return 120 if s <= t < e else 60


def at_local(day_offset: int, hour: int, minute: int = 0) -> int:
    """Epoch second of `hour:minute` Paris time, `day_offset` days from NOW's date."""
    noon = NOW + day_offset * DAY
    guess = noon - 12 * 3600 + hour * 3600 + minute * 60
    # NOW is noon at +60; correct for summer time on that day.
    return guess - (paris_tz(guess) - 60) * 60


# ---------------------------------------------------------------------------
# The library: seven families of artists, enrichment for most of them
# ---------------------------------------------------------------------------

FAMILIES = [
    # name, artists, years, MusicBrainz tags (shared + one varying), file genre, duration range
    (
        "Variété",
        12,
        (1980, 1989),
        {"variété française": 10, "pop": 3},
        ["synthpop", "chanson française", "new wave"],
        "Variété française",
        (180, 280),
    ),
    (
        "Chanson",
        8,
        (1958, 1969),
        {"chanson française": 10, "variété française": 2},
        ["french", "cabaret", "yé-yé"],
        "Chanson",
        (140, 220),
    ),
    (
        "Jazz Quintet",
        12,
        (1955, 1966),
        {"jazz": 10},
        ["hard bop", "cool jazz", "modal jazz"],
        "Jazz",
        (300, 600),
    ),
    (
        "Orchestre",
        10,
        (1965, 1999),
        {"classical": 10},
        ["baroque", "romantic", "classical period"],
        "Classical",
        (240, 900),
    ),
    (
        "Rock Band",
        12,
        (1990, 1999),
        {"alternative rock": 10, "rock": 6},
        ["grunge", "britpop", "indie rock"],
        "Rock",
        (180, 300),
    ),
    (
        "Electro",
        10,
        (2000, 2015),
        {"electronic": 10},
        ["house", "techno", "ambient"],
        "Electronic",
        (240, 480),
    ),
    (
        "Rap",
        8,
        (1994, 2008),
        {"hip hop": 10, "rap": 6},
        ["french hip hop", "boom bap", "conscious hip hop"],
        "Hip-Hop",
        (180, 300),
    ),
]


def build_library() -> tuple[list[dict], dict, dict[str, list[str]]]:
    """Tracks (fixture rows), enrichment, and the artist keys of each family."""
    rng = sl.SplitMix64(sl.fnv1a64("library"))
    tracks: list[dict] = []
    enrichment: dict = {"artists": {}}
    families: dict[str, list[str]] = {}
    tid, album_id = 100000, 5000
    for fam, n_artists, (y0, y1), tags, extra, genre, (d0, d1) in FAMILIES:
        families[fam] = []
        for i in range(1, n_artists + 1):
            name = f"{fam} {i:02d}"
            key = sl.artist_key(name)
            families[fam].append(key)
            n_albums = 3 if i == 1 else 2
            for a in range(n_albums):
                album_id += 1
                year = y0 + rng.below(y1 - y0 + 1)
                # Two artists in three have a genre tag in their files.
                file_genre = genre if rng.below(3) else ""
                for no in range(1, 9):
                    tid += 1
                    artist = name
                    if fam == "Rap" and no == 5:
                        artist = f"{name} feat. Rap {(i % n_artists) + 1:02d}"
                    tracks.append(
                        {
                            "tid": tid,
                            "title": f"Song {a + 1}.{no}",
                            "artist": artist,
                            "album_id": album_id,
                            "album": f"{name} album {a + 1}",
                            "genre": file_genre,
                            "year": year,
                            "duration": d0 + rng.below(d1 - d0 + 1),
                            "track_no": no,
                        }
                    )
            # Three artists in four are known to MusicBrainz.
            if rng.below(4):
                t = dict(tags)
                t[extra[rng.below(len(extra))]] = 3 + rng.below(6)
                enrichment["artists"][key] = {
                    "name": name,
                    "status": "matched",
                    "mbid": f"mbid-{key.replace(' ', '-')}",
                    "tags": t,
                    "similar": [],
                    "fetched": NOW - 10 * DAY,
                }
    # ListenBrainz: a few similar artists inside each family.
    for keys in families.values():
        known = [k for k in keys if k in enrichment["artists"]]
        for k in known:
            others = [o for o in known if o != k]
            picks = sorted({others[rng.below(len(others))] for _ in range(4)})
            enrichment["artists"][k]["similar"] = [
                {"mbid": f"mbid-{o.replace(' ', '-')}", "name": o, "score": 1000 - 100 * j}
                for j, o in enumerate(picks)
            ]
    # One compilation per family, six artists each.
    for fam in families:
        album_id += 1
        for no in range(1, 7):
            tid += 1
            name = f"{fam} {no:02d}"
            tracks.append(
                {
                    "tid": tid,
                    "title": f"Hit {no}",
                    "artist": name,
                    "album_id": album_id,
                    "album": f"Best of {fam}",
                    "album_artist": "Various Artists",
                    "genre": "",
                    "year": FAMILIES[[f[0] for f in FAMILIES].index(fam)][2][1],
                    "duration": 200,
                    "track_no": no,
                }
            )
    return tracks, enrichment, families


# ---------------------------------------------------------------------------
# A simulated player: counters and Recently Played, as the real one keeps them
# ---------------------------------------------------------------------------


class SimPlayer:
    def __init__(self, catalog: sl.Catalog) -> None:
        self.catalog = catalog
        self.counters: dict[int, int] = {}
        self.recent: list[int] = []

    def play(self, tid: int) -> None:
        self.counters[tid] = self.counters.get(tid, 0) + 1
        if tid in self.recent:
            self.recent.remove(tid)
        self.recent.insert(0, tid)
        del self.recent[100:]

    def read(self, at: int, tz: int) -> sl.Reading:
        most = sorted(self.counters, key=lambda t: (-self.counters[t], t))[:100]
        return sl.Reading(
            at=at,
            tz=tz,
            recent=[(t, self.counters[t]) for t in self.recent],
            counts={t: self.counters[t] for t in most},
        )


def album_session(catalog: sl.Catalog, start: int, album_id: int) -> list[tuple[int, int]]:
    """An album played through: (start time, trackid) per track."""
    out, t = [], start
    for tid in catalog.by_album[album_id]:
        out.append((t, tid))
        t += catalog.tracks[tid].duration
    return out


def albums_of(catalog: sl.Catalog, key: str) -> list[int]:
    return sorted(
        {
            catalog.tracks[t].album_id
            for t in catalog.by_artist[key]
            if not catalog.tracks[t].album.startswith("Best of")
        }
    )


def _pick(rng: sl.SplitMix64, items: list):
    return items[rng.below(len(items))]


def live(catalog: sl.Catalog, events: list[tuple[int, int]]) -> list[sl.Play]:
    events = sorted(events)
    plays = []
    for i, (t, tid) in enumerate(events):
        end = events[i + 1][0] if i + 1 < len(events) else t + catalog.tracks[tid].duration
        p = sl.live_plays(catalog, [(t, tid), (end, tid)], paris_tz(t))[0]
        plays.append(p)
    return plays


# ---------------------------------------------------------------------------
# The listeners
# ---------------------------------------------------------------------------


def variete80s(catalog, families) -> dict:
    """Six weeks of 80s French variété, a little 90s rock; the app opened at
    13:00 and 23:30, so every play is reconstructed from the player's lists."""
    rng = sl.SplitMix64(sl.fnv1a64("variete80s"))
    player = SimPlayer(catalog)
    favourites = families["Variété"][:4]
    rock = families["Rock Band"][:2]
    state = sl.CollectorState()
    plays: list[sl.Play] = []
    first = True
    for day in range(-42, 0):
        sessions = []
        for _ in range(1 + rng.below(2)):
            hour = 9 + rng.below(13)
            artist = _pick(rng, rock) if rng.below(5) == 0 else _pick(rng, favourites)
            sessions += album_session(
                catalog, at_local(day, hour), _pick(rng, albums_of(catalog, artist))
            )
        for read_at in (at_local(day, 13), at_local(day, 23, 30)):
            for _, tid in sorted(s for s in sessions if s[0] < read_at):
                player.play(tid)
            sessions = [s for s in sessions if s[0] >= read_at]
            reading = player.read(read_at, paris_tz(read_at))
            if first:
                state = sl.CollectorState(read_at - DAY, {})
                first = False
            new, state = sl.reconcile(catalog, state, reading)
            plays += new
    return {"description": variete80s.__doc__, "plays": plays}


def jazz_evening_classical_weekend(catalog, families) -> dict:
    """Ten weeks, every play logged live by the app: jazz on weekday evenings,
    classical on weekend afternoons, some electronic on weekday mornings."""
    rng = sl.SplitMix64(sl.fnv1a64("jazz_classical"))
    jazz = families["Jazz Quintet"][:5]
    classical = families["Orchestre"][:4]
    electro = families["Electro"][:3]
    events: list[tuple[int, int]] = []
    for day in range(-70, 0):
        weekday = sl.local_time(at_local(day, 12), 60).weekday()
        if weekday >= 5:
            for start in (14, 16):
                key = _pick(rng, classical)
                events += album_session(
                    catalog,
                    at_local(day, start, rng.below(30)),
                    _pick(rng, albums_of(catalog, key)),
                )
        else:
            key = _pick(rng, jazz)
            events += album_session(
                catalog, at_local(day, 20, rng.below(40)), _pick(rng, albums_of(catalog, key))
            )
            if rng.below(3) == 0:
                key = _pick(rng, electro)
                events += album_session(
                    catalog, at_local(day, 8), _pick(rng, albums_of(catalog, key))
                )
    return {"description": jazz_evening_classical_weekend.__doc__, "plays": live(catalog, events)}


def time_capsule(catalog, families) -> dict:
    """Two and a half years: 90s rock until 400 days ago, then nothing but hip hop
    for the last five months. Logged live."""
    rng = sl.SplitMix64(sl.fnv1a64("time_capsule"))
    rock = families["Rock Band"][:4]
    rap = families["Rap"][:4]
    events: list[tuple[int, int]] = []
    for day in range(-900, 0, 3):
        if -900 <= day < -400:
            key = _pick(rng, rock)
        elif day >= -150:
            key = _pick(rng, rap)
        else:
            continue
        events += album_session(
            catalog, at_local(day, 18 + rng.below(4)), _pick(rng, albums_of(catalog, key))
        )
    return {"description": time_capsule.__doc__, "plays": live(catalog, events)}


def cold_start(catalog, families) -> dict:
    """The first day: only the counters the player kept before we watched, and
    one reading of Recently Played. No times."""
    rng = sl.SplitMix64(sl.fnv1a64("cold_start"))
    player = SimPlayer(catalog)
    pool = families["Chanson"][:3] + families["Rock Band"][:3] + families["Electro"][:2]
    for _ in range(60):
        key = _pick(rng, pool)
        for _, tid in album_session(catalog, 0, _pick(rng, albums_of(catalog, key))):
            player.play(tid)
    counters = dict(player.counters)
    rows = [
        sl.Track(**{**vars(t), "plays": counters.get(t.tid, 0)}) for t in catalog.tracks.values()
    ]
    seeded = sl.Catalog(rows)
    reading = player.read(NOW - 3600, 60)
    plays, _ = sl.start_collecting(seeded, reading)
    return {"description": cold_start.__doc__, "plays": plays}


SCENARIOS = {
    "variete80s": variete80s,
    "jazz_evening_classical_weekend": jazz_evening_classical_weekend,
    "time_capsule": time_capsule,
    "cold_start": cold_start,
}

RADIO_SEEDS = {
    "variete80s": {"track": None, "artist": "variete 01"},
    "jazz_evening_classical_weekend": {"track": "first of jazz quintet 02", "artist": None},
    "time_capsule": {"track": None, "artist": "rap 01"},
    "cold_start": {"track": None, "artist": "chanson 01"},
}


# ---------------------------------------------------------------------------
# The vectors
# ---------------------------------------------------------------------------


def run_engine(catalog: sl.Catalog, enrichment: dict, plays: list[sl.Play], radio: dict) -> dict:
    """The engine's answer, in the shape stored in the fixtures."""
    lists, engine, _ = sl.build_lists(catalog, plays, enrichment, NOW, 60)
    if radio.get("track"):
        lists.append(engine.radio(seed_tid=radio["track"]))
    if radio.get("artist"):
        lists.append(engine.radio(seed_artist=radio["artist"]))
    top = sl._ranked(engine.artist_aff)[:15]
    return {
        "artist_affinity_top": [[a, round(engine.artist_aff[a], 6)] for a in top],
        "clusters": [
            {"medoid": c.medoid, "members": c.members, "mass": round(c.mass, 6)}
            for c in engine.clusters
        ],
        "lists": [lst.to_json() for lst in lists if lst],
    }


def primitives() -> dict:
    rng = sl.SplitMix64(42)
    cands = [(i, float(1 + (i % 5))) for i in range(1, 41)]
    return {
        "fnv1a64": {
            s: str(sl.fnv1a64(s)) for s in ["", "a", "daily_mix_1|2026-12-02", "Variété française"]
        },
        "splitmix64_seed_42_first_8": [str(rng.next_u64()) for _ in range(8)],
        "below_seed_7_n_1000_first_8": _belows(7, 1000, 8),
        "q9": {str(x): sl.q9(x) for x in [0.0, 0.1234567894, 0.1234567895, 1.0, 2.5e-10]},
        "micro": {str(x): sl.micro(x) for x in [0.0, 0.4999994, 0.0000005, 1.25, -3.0]},
        "fold": {
            s: sl.fold(s) for s in ["Variété Française", "  AC/DC ", "Björk", "Hip-Hop", "Œuvre"]
        },
        "artist_key": {
            s: sl.artist_key(s)
            for s in [
                "The Beatles",
                "Rap 03 feat. Rap 05",
                "Simon & Garfunkel",
                "A ft. B",
                "X; Y",
                "Daft Punk/Pharrell",
            ]
        },
        "weighted_sample": {
            "candidates": cands,
            "n": 10,
            "seed": "sample|test",
            "result": sl.weighted_sample(cands, 10, sl.SplitMix64(sl.fnv1a64("sample|test"))),
        },
        "day_key": {
            str(NOW): sl.day_key(NOW, 60),
            str(NOW + 13 * 3600): sl.day_key(NOW + 13 * 3600, 60),
        },
        "week_key": {str(NOW): sl.week_key(NOW, 60)},
    }


def _belows(seed: int, n: int, k: int) -> list[int]:
    r = sl.SplitMix64(seed)
    return [r.below(n) for _ in range(k)]


def reconcile_vectors(catalog: sl.Catalog) -> dict:
    """A player and its readings, step by step, with the plays each step yields."""
    player = SimPlayer(catalog)
    a = catalog.by_album[sorted(catalog.by_album)[0]]
    b = catalog.by_album[sorted(catalog.by_album)[1]]
    steps = []
    state = sl.CollectorState()
    live_events: list[sl.Play] = []

    def step(note: str, at: int, playing: tuple | None = None) -> None:
        nonlocal state
        reading = player.read(at, 60)
        if playing:
            reading.playing_tid, reading.playing, reading.position = playing[0], True, playing[1]
        new, state = sl.reconcile(catalog, state, reading, live_events)
        steps.append(
            {
                "note": note,
                "reading": {
                    "at": reading.at,
                    "tz": reading.tz,
                    "recent": reading.recent,
                    "counts": {str(k): v for k, v in sorted(reading.counts.items())},
                    "playing_tid": reading.playing_tid,
                    "playing": reading.playing,
                    "position": reading.position,
                },
                "live": [p.to_json() for p in live_events],
                "plays": [p.to_json() for p in new],
                "state_after": {"last_read": state.last_read, "counters": len(state.counters)},
            }
        )

    t0 = NOW - 10 * DAY
    for tid in a[:3]:
        player.play(tid)
    step("first reading: counters become seeds, Recently Played gets times walked back", t0)
    for tid in a[3:]:
        player.play(tid)
    step("an album finished between two readings", t0 + 3 * 3600)
    for tid in b[:4]:
        player.play(tid)
    step("reading while the 4th track plays, 100 s in", t0 + 5 * 3600, playing=(b[3], 100))
    live_events = sl.live_plays(catalog, [(t0 + 6 * 3600, b[4]), (t0 + 6 * 3600 + 400, b[5])], 60)
    player.play(b[4])
    player.play(b[5])
    player.play(a[0])
    step(
        "two plays seen live, one not: no double count, the live ones anchor the times",
        t0 + 7 * 3600,
    )
    live_events = []
    for _ in range(3):
        player.play(b[0])
    step("one track played three times: one placed, two by the counter only", t0 + 30 * 3600)
    player.counters[b[0]] = 1
    step(
        "a counter went down (the player's database was rebuilt): its value is new plays",
        t0 + 31 * 3600,
    )
    return {"steps": steps}


def write_plan_vectors() -> dict:
    lists = [
        sl.SmartList("daily_mix_1", "Daily Mix 1", "", "daily", [1, 2, 3]),
        sl.SmartList("daily_mix_2", "Daily Mix 2", "", "daily", [4, 5, 6]),
        sl.SmartList("on_repeat", "On Repeat", "", "daily", [7, 8]),
    ]
    registry = {
        "daily_mix_1": {"id": 3, "name": "Daily Mix 1", "tids": [1, 2, 3], "version": 3},
        "daily_mix_2": {"id": 4, "name": "Daily Mix 2", "tids": [4, 5, 9], "version": 3},
        "on_repeat": {"id": 5, "name": "On Repeat", "tids": [7, 8], "version": 2},
        "evening": {"id": 6, "name": "Evening", "tids": [10, 11], "version": 2},
    }
    on_player = {
        3: {"name": "Daily Mix 1", "version": 3},
        4: {"name": "Daily Mix 2", "version": 3},
        5: {"name": "On Repeat", "version": 3},
        6: {"name": "Evening", "version": 2},
    }
    return {
        "lists": [lst.to_json() for lst in lists],
        "registry": registry,
        "on_player": {str(k): v for k, v in on_player.items()},
        "plan": sl.write_plan(lists, registry, on_player),
    }


def resolve_radio(catalog: sl.Catalog, families, seed: dict) -> dict:
    track = seed.get("track")
    if isinstance(track, str):
        key = track.removeprefix("first of ")
        track = catalog.by_artist[key][0]
    return {"track": track, "artist": seed.get("artist")}


def generate() -> dict[str, str]:
    """Every fixture file, name -> text."""
    rows, enrichment, families = build_library()
    catalog = sl.Catalog.from_fixture(rows)
    files = {
        "library.json": _dump({"tracks": rows, "enrichment": enrichment, "families": families}),
        "primitives.json": _dump(primitives()),
        "reconcile.json": _dump({"tracks": "library.json", **reconcile_vectors(catalog)}),
        "write_plan.json": _dump(write_plan_vectors()),
    }
    for name, build in SCENARIOS.items():
        sc = build(catalog, families)
        radio = resolve_radio(catalog, families, RADIO_SEEDS[name])
        body = {
            "description": " ".join(sc["description"].split()),
            "library": "library.json",
            "now": NOW,
            "tz": 60,
            "radio": radio,
            "plays": [p.to_json() for p in sc["plays"]],
            "expected": run_engine(catalog, enrichment, sc["plays"], radio),
        }
        files[f"scenario_{name}.json"] = _dump(body)
    return files


def _dump(data) -> str:
    """One JSON value per line for long arrays, so a diff shows what moved."""
    return _render(data, 0) + "\n"


def _render(v, depth: int) -> str:
    pad = " " * depth
    if isinstance(v, dict) and v:
        inner = ",\n".join(
            f"{pad} {json.dumps(k, ensure_ascii=False)}: {_render(x, depth + 1).lstrip()}"
            for k, x in v.items()
        )
        return pad + "{\n" + inner + "\n" + pad + "}"
    if isinstance(v, list) and v and any(isinstance(x, (dict, list)) for x in v):
        inner = ",\n".join(
            pad + " " + json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in v
        )
        return pad + "[\n" + inner + "\n" + pad + "]"
    return pad + json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def load_library() -> tuple[sl.Catalog, dict, dict]:
    data = json.loads((FIXTURES / "library.json").read_text("utf-8"))
    return sl.Catalog.from_fixture(data["tracks"]), data["enrichment"], data["families"]


def load_scenario(name: str) -> dict:
    return json.loads((FIXTURES / f"scenario_{name}.json").read_text("utf-8"))


if __name__ == "__main__":
    if "--write" not in sys.argv:
        print(__doc__)
        raise SystemExit(2)
    FIXTURES.mkdir(parents=True, exist_ok=True)
    for name, text in generate().items():
        (FIXTURES / name).write_text(text, encoding="utf-8")
        print(f"{name}: {len(text):,} bytes")
