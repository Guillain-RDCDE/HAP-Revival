#!/usr/bin/env python3
"""
Smart lists: Daily Mix, Discover Weekly, On Repeat… built from your own disk.

This is the reference engine of docs/23-smart-lists.md. The iOS and Android
apps will run the same engine on the phone; this file is what their ports are
checked against, through the JSON test vectors in tests/fixtures/smart_lists/.
So everything here is deterministic: a seeded generator we define ourselves
(SplitMix64, seeds from FNV-1a), integer weighted sampling, and every score
rounded before it is compared. Same inputs, same lists, in any language.

What the player gives us (research/notes/2026-12-02-listening-data.md):
a play counter per track (`number_of_plays`), the last 100 tracks played in
order (playlist -4), the 100 most played (-2), no timestamps. So plays are
reconstructed by diffing successive readings (`reconcile`), and logged exactly
while the app listens to the player's notifications (`live_plays`).

Nothing in here writes to the player. `dry-run` reads (GETs only, one at a
time) and prints.

Usage:
    python tools/smart_lists.py dry-run --host 192.168.1.28
    python tools/smart_lists.py dry-run --host 192.168.1.28 --read-recent
    python tools/smart_lists.py dry-run --catalog library.json --radio-artist "some artist"
    python tools/smart_lists.py dry-run --host 192.168.1.28 --enrich 50

`--read-recent` reads Recently Played and Most Played from the player and
keeps the readings in ~/.hap-revival/smart-lists-<host>.json, so successive
runs reconstruct the plays in between. `--enrich N` asks MusicBrainz and
ListenBrainz about your N most played artists (1 request a second, cached in
~/.hap-revival/smart-lists-enrichment.json).

Requires: Python 3.10+, stdlib only.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
import unicodedata
import urllib.parse
from collections import Counter
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request

import hap_update

from hap_common import USER_CACHE_DIR, http_open, read_json_dict, write_json

ENGINE_VERSION = 1
DAY = 86400

# ---------------------------------------------------------------------------
# Tunables. Every one of them is part of the contract with the ports: change
# one, regenerate the test vectors, and the ports must follow.
# ---------------------------------------------------------------------------

#: A reconstructed play whose time is known within this many seconds is "timed"
#: and may feed the time-of-day lists; within DATED_BRACKET it is "dated".
TIMED_BRACKET = 4 * 3600
DATED_BRACKET = 36 * 3600
#: A live play cut before this many seconds (and before half the track) is a skip.
SKIP_SEC = 30
#: Silence longer than this between two plays starts a new listening session.
SESSION_GAP = 30 * 60

TASTE_TAU_DAYS = 120.0  # how fast a play stops counting for taste
SEED_WEIGHT = 0.5  # a play known only from the counter, of unknown age
SKIP_WEIGHT = -0.5
FAV_BONUS = 1.5

# Artist similarity: weights of its five components (they sum to 1).
W_TAG, W_ERA, W_CO, W_LB, W_ALB = 0.40, 0.15, 0.20, 0.15, 0.10
ERA_SCALE = 10.0  # years
SUBTAG_FACTOR = 0.5  # "cool jazz" also counts, half, as "jazz"
STOP_TOKENS = frozenset({"music", "musique", "and", "the", "of", "de", "la", "le", "les", "et"})
COMPILATION_MAX_ARTISTS = 30
#: Credits that name no artist. They never make a taste nor a neighbour.
NO_ARTIST = frozenset(
    {
        "",
        "various artists",
        "various",
        "va",
        "v a",
        "divers",
        "artistes divers",
        "compilation",
        "unknown artist",
        "unknown",
        "artiste inconnu",
    }
)

MIN_TASTE_AFFINITY = 1.0
MAX_TASTE_ARTISTS = 200
MAX_CLUSTERS = 6
INIT_MAX_SIM = 0.25  # a new taste must be this far from the ones found
ASSIGN_MIN_SIM = 0.20
MIN_CLUSTER_SHARE = 0.08
CENTROID_MEMBERS = 20
DISCOVERY_MIN_SIM = 0.20
MIN_DISCOVERY_SEC = 60

SIZES = {
    "daily_mix": 25,
    "discover_weekly": 30,
    "on_repeat": 30,
    "evening": 25,
    "weekend": 25,
    "time_capsule": 30,
    "decade": 25,
    "radio": 25,
}
DW_MEMORY_DAYS = 56  # a Discover Weekly track is not offered again for 8 weeks
SLOT_MIN_PLAYS = 15
SLOT_WINDOW_DAYS = 90
SLOT_MIN_LIFT = 1.2
SLOT_MIN_CONTRAST = 0.25  # how different the moment's tastes must be from the rest
ON_REPEAT_DAYS = 30
ON_REPEAT_TAU_DAYS = 14.0
MIN_LIST = 10  # a list with fewer tracks is not offered

USER_AGENT = f"HAP-Revival/{hap_update.VERSION} ( https://github.com/Guillain-RDCDE/HAP-Revival )"


# ---------------------------------------------------------------------------
# Portable primitives: what the ports must reproduce bit for bit.
# ---------------------------------------------------------------------------

MASK64 = (1 << 64) - 1


def fnv1a64(text: str) -> int:
    """FNV-1a, 64 bits, over the UTF-8 bytes. Seeds every list."""
    h = 0xCBF29CE484222325
    for b in text.encode("utf-8"):
        h ^= b
        h = (h * 0x100000001B3) & MASK64
    return h


class SplitMix64:
    """The generator. Tiny, and identical in Swift (UInt64) and Kotlin (ULong)."""

    def __init__(self, seed: int) -> None:
        self.state = seed & MASK64

    def next_u64(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        return z ^ (z >> 31)

    def below(self, n: int) -> int:
        """Uniform-enough integer in [0, n). n is far below 2**64."""
        return self.next_u64() % n


def q9(x: float) -> int:
    """A score as an integer, for every comparison: floor(x * 1e9 + 0.5).

    exp() may differ by one ulp between platforms; rounding to 9 decimals
    before comparing makes that invisible.
    """
    return math.floor(x * 1e9 + 0.5)


def micro(x: float) -> int:
    """A sampling weight as a non-negative integer: floor(x * 1e6 + 0.5)."""
    return max(0, math.floor(x * 1e6 + 0.5))


def fold(text: str) -> str:
    """Lower case, no accents, words separated by single spaces."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[^0-9a-z]+", " ", text)
    return " ".join(text.split())


_FEAT = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+|\s*[;/]\s*", re.IGNORECASE)


def artist_key(name: str) -> str:
    """The artist a track is counted for: the first credited, folded.

    `feat.`, `;` and `/` separate credits; `&`, `and`, `et` do not (a duo is
    one artist). A leading "the" goes.
    """
    first = _FEAT.split(name or "", maxsplit=1)[0]
    key = fold(first)
    if key.startswith("the "):
        key = key[4:]
    return key


def weighted_sample(
    candidates: list[tuple[int, float]],
    n: int,
    rng: SplitMix64,
    accept=None,
) -> list[int]:
    """Draw up to n distinct ids, each with probability proportional to its weight.

    Integer arithmetic only, so every port draws the same ids: weights become
    `micro()` integers, candidates are taken in ascending id order, and each
    draw is `rng.below(total)` walked along the cumulative sums. `accept(id)`
    can refuse a drawn id (a cap reached); a refused id is removed and the draw
    does not count.
    """
    items = sorted(candidates)
    weights = [micro(w) for _, w in items]
    total = sum(weights)
    out: list[int] = []
    while len(out) < n and total > 0:
        r = rng.below(total)
        i = 0
        while r >= weights[i]:
            r -= weights[i]
            i += 1
        total -= weights[i]
        weights[i] = 0
        if accept is None or accept(items[i][0]):
            out.append(items[i][0])
    return out


def local_time(t: int, tz_minutes: int) -> datetime:
    """Wall-clock time of an epoch second, at a UTC offset in minutes."""
    return datetime.fromtimestamp(t + tz_minutes * 60, timezone.utc)


def day_key(now: int, tz: int) -> str:
    return local_time(now, tz).date().isoformat()


def week_key(now: int, tz: int) -> str:
    y, w, _ = local_time(now, tz).isocalendar()
    return f"{y}-W{w:02d}"


def day_start(now: int, tz: int) -> int:
    """Epoch second of the last local midnight."""
    lt = local_time(now, tz)
    return now - (lt.hour * 3600 + lt.minute * 60 + lt.second)


def week_start(now: int, tz: int) -> int:
    """Epoch second of the last local Monday, 00:00."""
    return day_start(now, tz) - local_time(now, tz).weekday() * DAY


# ---------------------------------------------------------------------------
# The catalogue
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Track:
    tid: int
    title: str
    artist: str
    album_id: int
    album: str
    genre: str = ""
    year: int = 0
    duration: int = 0
    track_no: int = 0
    disc: int = 1
    plays: int = 0  # the player's counter, as last read
    fav: int = 0  # 1 favourite, -1 disliked
    playable: bool = True
    album_artist: str = ""

    @property
    def akey(self) -> str:
        return artist_key(self.artist)


def _year(value: object) -> int:
    m = re.match(r"\s*(\d{4})", str(value or ""))
    return int(m.group(1)) if m else 0


def track_from_rest(t: dict) -> Track:
    """A track object of the player's REST library API (a harvest row)."""
    album = t.get("album") or {}
    genre = t.get("genre") or {}
    fav = {"favorite": 1, "dislike": -1}.get(str(t.get("favorite_type", "")), 0)
    return Track(
        tid=int(t["trackid"]),
        title=str(t.get("name", "")),
        artist=str((t.get("artist") or {}).get("name", "")),
        album_id=int(album.get("albumid", 0) or 0),
        album=str(album.get("name", "")),
        genre="" if int(genre.get("genreid", 0) or 0) == 0 else str(genre.get("name", "")),
        year=_year(t.get("release_date")) or _year(album.get("release_date")),
        duration=int(t.get("duration", 0) or 0),
        track_no=int(t.get("track_number", 0) or 0),
        disc=int(t.get("disk_number", 1) or 1),
        plays=int(t.get("number_of_plays", 0) or 0),
        fav=fav,
        playable=str(t.get("playable", "true")) != "false",
        album_artist=str((album.get("album_artist") or {}).get("name", "")),
    )


def track_from_fixture(t: dict) -> Track:
    return Track(**t)


class Catalog:
    """The library, indexed by artist and album. Ids always in ascending order."""

    def __init__(self, tracks: list[Track]) -> None:
        self.tracks: dict[int, Track] = {t.tid: t for t in sorted(tracks, key=lambda t: t.tid)}
        self.by_artist: dict[str, list[int]] = {}
        self.by_album: dict[int, list[int]] = {}
        self.names: dict[str, str] = {}
        for t in self.tracks.values():
            self.by_artist.setdefault(t.akey, []).append(t.tid)
            self.by_album.setdefault(t.album_id, []).append(t.tid)
            self.names.setdefault(t.akey, t.artist)

    @classmethod
    def from_harvest(cls, harvest: dict) -> Catalog:
        return cls([track_from_rest(t) for t in harvest.get("tracks", []) if "trackid" in t])

    @classmethod
    def from_fixture(cls, rows: list[dict]) -> Catalog:
        return cls([track_from_fixture(r) for r in rows])

    def __len__(self) -> int:
        return len(self.tracks)


# ---------------------------------------------------------------------------
# Plays: reconstructed from the player's readings, or logged live
# ---------------------------------------------------------------------------


@dataclass
class Play:
    """One play of one track.

    kind: `live` (seen happen, exact start), `recent` (placed by its rank in
    Recently Played), `counter` (a counter went up, time known only within
    the bracket), `seed` (counted before we were watching: no time at all).
    t is the estimated start (epoch s), lo/hi the bracket it is known to be
    in (None: unbounded), tz the UTC offset in minutes at that time.
    """

    tid: int
    kind: str
    t: int | None = None
    lo: int | None = None
    hi: int | None = None
    tz: int = 0
    skip: bool = False

    @property
    def quality(self) -> str:
        if self.kind == "live":
            return "timed"
        if self.t is None or self.lo is None or self.hi is None:
            return "undated"
        width = self.hi - self.lo
        if width <= TIMED_BRACKET:
            return "timed"
        return "dated" if width <= DATED_BRACKET else "undated"

    def to_json(self) -> dict:
        return {k: v for k, v in asdict(self).items() if v is not None and v is not False}

    @classmethod
    def from_json(cls, d: dict) -> Play:
        return cls(**d)


@dataclass
class Reading:
    """What one visit to the player gave.

    recent: Recently Played (-4), most recent first, as (trackid, counter).
    counts: other counters read at the same time (Most Played, an album).
    """

    at: int
    tz: int
    recent: list[tuple[int, int]]
    counts: dict[int, int] = field(default_factory=dict)
    playing_tid: int | None = None
    playing: bool = False
    position: int = 0  # seconds into the playing track


@dataclass
class CollectorState:
    last_read: int | None = None
    counters: dict[int, int] = field(default_factory=dict)

    def to_json(self) -> dict:
        return {
            "last_read": self.last_read,
            "counters": {str(k): v for k, v in self.counters.items()},
        }

    @classmethod
    def from_json(cls, d: dict) -> CollectorState:
        return cls(
            d.get("last_read"), {int(k): int(v) for k, v in (d.get("counters") or {}).items()}
        )


def start_collecting(catalog: Catalog, reading: Reading) -> tuple[list[Play], CollectorState]:
    """The first reading. Everything counted so far becomes `seed` plays,
    except the latest play of each Recently Played track, placed back in time
    by duration from the reading (its lower bound unknown)."""
    counters = {tid: t.plays for tid, t in catalog.tracks.items() if t.plays > 0}
    counters.update(reading.counts)
    counters.update(dict(reading.recent))
    recent_ids = [tid for tid, _ in reading.recent]
    plays: list[Play] = []
    cursor = reading.at
    for tid in recent_ids:
        cursor -= _duration(catalog, tid)
        plays.append(Play(tid, "recent", t=cursor, lo=None, hi=reading.at, tz=reading.tz))
    in_recent = set(recent_ids)
    for tid in sorted(counters):
        n = counters[tid] - (1 if tid in in_recent else 0)
        plays.extend(Play(tid, "seed") for _ in range(max(0, n)))
    return plays, CollectorState(reading.at, counters)


def _duration(catalog: Catalog, tid: int) -> int:
    t = catalog.tracks.get(tid)
    return t.duration if t and t.duration > 0 else 240


def reconcile(
    catalog: Catalog, state: CollectorState, reading: Reading, live: list[Play] = ()
) -> tuple[list[Play], CollectorState]:
    """The plays between the previous reading and this one.

    Counter differences say how many times each track was played; Recently
    Played says in which order the latest of those plays came; durations,
    walked back from the reading (or from a live play, which is exact), say
    roughly when. Plays already logged live are not counted twice. A counter
    that went down was reset: its whole value is new plays.
    """
    if state.last_read is None:
        return start_collecting(catalog, reading)
    lo, hi = state.last_read, reading.at
    in_bracket = [p for p in live if p.kind == "live" and p.t is not None and lo <= p.t <= hi]
    live_n = Counter(p.tid for p in in_bracket)
    live_t: dict[int, int] = {}
    for p in in_bracket:
        live_t[p.tid] = max(live_t.get(p.tid, p.t), p.t)

    counts = dict(reading.counts)
    counts.update(dict(reading.recent))
    remaining: dict[int, int] = {}
    for tid in sorted(counts):
        known = state.counters.get(tid, 0)
        n = counts[tid]
        delta = n - known if n >= known else n
        remaining[tid] = max(0, delta - live_n[tid])

    plays = _place_recent(catalog, reading, remaining, live_t, lo, hi)
    mid = (lo + hi) // 2
    for tid in sorted(remaining):
        plays.extend(
            Play(tid, "counter", t=mid, lo=lo, hi=hi, tz=reading.tz) for _ in range(remaining[tid])
        )
    counters = dict(state.counters)
    counters.update(counts)
    return plays, CollectorState(hi, counters)


def _place_recent(
    catalog: Catalog,
    reading: Reading,
    remaining: dict[int, int],
    live_t: dict[int, int],
    lo: int,
    hi: int,
) -> list[Play]:
    """Walk Recently Played from the newest entry, back in time."""
    cursor = hi
    if reading.playing and reading.recent and reading.recent[0][0] == reading.playing_tid:
        cursor = hi - reading.position + _duration(catalog, reading.playing_tid)
    plays: list[Play] = []
    for tid, _ in reading.recent:
        if tid in live_t:
            cursor = live_t[tid]
            continue
        if remaining.get(tid, 0) < 1:
            break  # older than the previous reading: so is everything after it
        cursor -= _duration(catalog, tid)
        plays.append(Play(tid, "recent", t=max(cursor, lo), lo=lo, hi=hi, tz=reading.tz))
        remaining[tid] -= 1
    return plays


def live_plays(
    catalog: Catalog, events: list[tuple[int, int]], tz: int, until: int | None = None
) -> list[Play]:
    """Plays from `playingtrackChanged` events: (time, trackid), in order.

    A track left before SKIP_SEC and before half its length is a skip. The
    last one is judged at `until` (or not judged: it is still playing).
    """
    plays = []
    for i, (t, tid) in enumerate(events):
        end = events[i + 1][0] if i + 1 < len(events) else until
        skip = False
        if end is not None:
            listened = end - t
            skip = listened < SKIP_SEC and listened * 2 < _duration(catalog, tid)
        plays.append(Play(tid, "live", t=t, lo=t, hi=t, tz=tz, skip=skip))
    return plays


# ---------------------------------------------------------------------------
# What we know about artists: tags, era, who is listened with whom
# ---------------------------------------------------------------------------


def _add_tag(vec: dict[str, float], tag: str, w: float) -> None:
    if not tag or w <= 0:
        return
    vec[tag] = max(vec.get(tag, 0.0), w)
    words = tag.split()
    if len(words) > 1:
        for word in words:
            if word not in STOP_TOKENS and len(word) > 1:
                vec[word] = max(vec.get(word, 0.0), w * SUBTAG_FACTOR)


def _normalise(vec: dict[str, float]) -> dict[str, float]:
    norm = math.sqrt(sum(v * v for v in vec.values()))
    return {k: v / norm for k, v in vec.items()} if norm > 0 else {}


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(v * b[k] for k, v in a.items() if k in b)


def _median_year(years: list[int]) -> int:
    ys = sorted(y for y in years if y > 0)
    return ys[(len(ys) - 1) // 2] if ys else 0


def era_sim(y1: int, y2: int, scale: float = ERA_SCALE) -> float:
    if y1 <= 0 or y2 <= 0:
        return 0.0
    return math.exp(-(((y1 - y2) / scale) ** 2))


def sessions(catalog: Catalog, plays: list[Play]) -> list[list[Play]]:
    """Listening sessions: plays with a time, split by SESSION_GAP of silence."""
    timed = sorted(
        (p for p in plays if p.t is not None and p.kind != "seed" and not p.skip),
        key=lambda p: (p.t, p.tid),
    )
    out: list[list[Play]] = []
    end = None
    for p in timed:
        if end is None or p.t - end > SESSION_GAP:
            out.append([])
        out[-1].append(p)
        end = max(end or 0, p.t + _duration(catalog, p.tid))
    return out


class Profiles:
    """Pairwise artist similarity, from five signals (docs/23, "Taste").

    tag: MusicBrainz tags and the files' own genre tags, cosine.
    era: median release year, Gaussian over ERA_SCALE years.
    co: listened in the same sessions, cosine over sessions.
    lb: ListenBrainz similar artists, scaled to the best one.
    alb: on the same compilations.
    """

    def __init__(self, catalog: Catalog, enrichment: dict, plays: list[Play]) -> None:
        self.catalog = catalog
        artists = enrichment.get("artists", {}) if enrichment else {}
        self.tags: dict[str, dict[str, float]] = {}
        self.year: dict[str, int] = {}
        for key, tids in catalog.by_artist.items():
            self.tags[key] = self._tag_vector(key, tids, artists.get(key) or {})
            self.year[key] = _median_year([catalog.tracks[t].year for t in tids])
        self.lb = self._lb_edges(artists)
        self.co = self._co_edges(plays)
        self.alb = self._album_edges()
        self.index: dict[str, list[str]] = {}
        for key in sorted(self.tags):
            for tag in self.tags[key]:
                self.index.setdefault(tag, []).append(key)
        self._cache: dict[tuple[str, str], float] = {}

    def _tag_vector(self, key: str, tids: list[int], enriched: dict) -> dict[str, float]:
        vec: dict[str, float] = {}
        tags = {fold(k): v for k, v in (enriched.get("tags") or {}).items() if v and v > 0}
        top = max(tags.values(), default=0)
        for tag in sorted(tags):
            _add_tag(vec, tag, tags[tag] / top)
        genres = Counter(fold(self.catalog.tracks[t].genre) for t in tids)
        for g in sorted(genres):
            if g and g not in ("other", "unknown", "misc"):
                _add_tag(vec, g, genres[g] / len(tids))
        return _normalise(vec)

    def _lb_edges(self, artists: dict) -> dict[str, dict[str, float]]:
        by_mbid = {v["mbid"]: k for k, v in sorted(artists.items()) if v.get("mbid")}
        edges: dict[str, dict[str, float]] = {}
        for key in sorted(artists):
            similar = artists[key].get("similar") or []
            best = max((s.get("score", 0) for s in similar), default=0)
            for s in similar:
                other = by_mbid.get(s.get("mbid")) or artist_key(s.get("name", ""))
                if best <= 0 or other == key or other not in self.tags:
                    continue
                w = s.get("score", 0) / best
                for a, b in ((key, other), (other, key)):
                    edges.setdefault(a, {})[b] = max(edges.get(a, {}).get(b, 0.0), w)
        return edges

    def _co_edges(self, plays: list[Play]) -> dict[str, dict[str, float]]:
        n: Counter = Counter()
        pairs: Counter = Counter()
        for s in sessions(self.catalog, plays):
            keys = sorted(
                {self.catalog.tracks[p.tid].akey for p in s if p.tid in self.catalog.tracks}
            )
            n.update(keys)
            for i, a in enumerate(keys):
                for b in keys[i + 1 :]:
                    pairs[(a, b)] += 1
        edges: dict[str, dict[str, float]] = {}
        for (a, b), nab in sorted(pairs.items()):
            w = min(1.0, nab / 2) * nab / math.sqrt(n[a] * n[b])
            edges.setdefault(a, {})[b] = w
            edges.setdefault(b, {})[a] = w
        return edges

    def _album_edges(self) -> dict[str, dict[str, float]]:
        shared: Counter = Counter()
        for album_id in sorted(self.catalog.by_album):
            keys = sorted({self.catalog.tracks[t].akey for t in self.catalog.by_album[album_id]})
            if not 3 <= len(keys) <= COMPILATION_MAX_ARTISTS:
                continue
            for i, a in enumerate(keys):
                for b in keys[i + 1 :]:
                    shared[(a, b)] += 1
        edges: dict[str, dict[str, float]] = {}
        for (a, b), c in sorted(shared.items()):
            w = min(1.0, c / 2)
            edges.setdefault(a, {})[b] = w
            edges.setdefault(b, {})[a] = w
        return edges

    def sim(self, a: str, b: str) -> float:
        if a == b:
            return 1.0
        pair = (a, b) if a < b else (b, a)
        cached = self._cache.get(pair)
        if cached is not None:
            return cached
        s = (
            W_TAG * _cosine(self.tags.get(a, {}), self.tags.get(b, {}))
            + W_ERA * era_sim(self.year.get(a, 0), self.year.get(b, 0))
            + W_CO * self.co.get(a, {}).get(b, 0.0)
            + W_LB * self.lb.get(a, {}).get(b, 0.0)
            + W_ALB * self.alb.get(a, {}).get(b, 0.0)
        )
        self._cache[pair] = s
        return s

    def neighbours(self, a: str) -> set[str]:
        """Artists that share anything with `a` but its era (era alone stays below
        every threshold, so it is never worth scoring)."""
        out: set[str] = set()
        for tag in self.tags.get(a, {}):
            out.update(self.index.get(tag, ()))
        for edges in (self.co, self.lb, self.alb):
            out.update(edges.get(a, {}))
        out.discard(a)
        return out - NO_ARTIST

    def centroid(self, members: list[str], weights: dict[str, float]) -> dict[str, float]:
        """Similarity of every reachable artist to a weighted group of artists."""
        top = members[:CENTROID_MEMBERS]
        total = sum(weights[m] for m in top)
        reach: set[str] = set(top)
        for m in top:
            reach |= self.neighbours(m)
        out = {}
        for c in sorted(reach):
            out[c] = sum(weights[m] * self.sim(c, m) for m in top) / total if total > 0 else 0.0
        return out

    def transition(self, x: Track, y: Track) -> float:
        """How smoothly y follows x: genre first, then era."""
        tag = _cosine(self.tags.get(x.akey, {}), self.tags.get(y.akey, {}))
        return 0.6 * tag + 0.4 * era_sim(x.year, y.year)


# ---------------------------------------------------------------------------
# Taste: affinities and clusters
# ---------------------------------------------------------------------------


def play_weight(p: Play, now: int) -> float:
    if p.kind == "seed" or p.t is None:
        return SEED_WEIGHT
    age = max(0, now - p.t) / DAY
    decay = math.exp(-age / TASTE_TAU_DAYS)
    return (SKIP_WEIGHT if p.skip else 1.0) * decay


def track_affinity(catalog: Catalog, plays: list[Play], now: int) -> dict[int, float]:
    aff: dict[int, float] = {}
    for p in plays:
        if p.tid in catalog.tracks:
            aff[p.tid] = aff.get(p.tid, 0.0) + play_weight(p, now)
    for tid, t in catalog.tracks.items():
        if t.fav == 1:
            aff[tid] = aff.get(tid, 0.0) + FAV_BONUS
    return {tid: max(0.0, a) for tid, a in sorted(aff.items()) if catalog.tracks[tid].fav >= 0}


def artist_affinity(catalog: Catalog, aff: dict[int, float]) -> dict[str, float]:
    out: dict[str, float] = {}
    for tid in sorted(aff):
        key = catalog.tracks[tid].akey
        out[key] = out.get(key, 0.0) + aff[tid]
    return out


@dataclass
class Cluster:
    medoid: str
    members: list[str]
    mass: float


def _ranked(weights: dict[str, float]) -> list[str]:
    return sorted(weights, key=lambda k: (-q9(weights[k]), k))


def taste_clusters(prof: Profiles, aff: dict[str, float]) -> list[Cluster]:
    """Up to MAX_CLUSTERS tastes: weighted k-medoids with a deterministic start.

    Start from the most played artist; each further medoid is the artist with
    the most affinity that is not like any medoid so far (similarity at most
    INIT_MAX_SIM). Then assign and re-centre until stable, and drop the tastes
    that carry less than MIN_CLUSTER_SHARE of the affinity.
    """
    taste = [a for a in _ranked(aff) if aff[a] >= MIN_TASTE_AFFINITY and a not in NO_ARTIST]
    taste = taste[:MAX_TASTE_ARTISTS]
    if not taste:
        return []
    medoids = [taste[0]]
    while len(medoids) < MAX_CLUSTERS:
        best = None
        for a in taste:
            if a in medoids:
                continue
            closest = max(prof.sim(a, m) for m in medoids)
            if closest > INIT_MAX_SIM:
                continue
            key = (-q9(aff[a] * (1 - closest)), a)
            best = key if best is None or key < best else best
        if best is None:
            break
        medoids.append(best[1])
    for _ in range(8):
        groups = _assign(prof, taste, medoids)
        new = [_recentre(prof, aff, groups[m]) for m in medoids]
        if new == medoids:
            break
        medoids = new
    return _prune(prof, aff, taste, medoids)


def _assign(prof: Profiles, taste: list[str], medoids: list[str]) -> dict[str, list[str]]:
    groups: dict[str, list[str]] = {m: [] for m in medoids}
    for a in taste:
        best = max(medoids, key=lambda m: (q9(prof.sim(a, m)), -medoids.index(m)))
        if a in medoids or prof.sim(a, best) >= ASSIGN_MIN_SIM:
            groups[a if a in medoids else best].append(a)
    return groups


def _recentre(prof: Profiles, aff: dict[str, float], members: list[str]) -> str:
    def pull(i: str) -> tuple:
        return (q9(sum(aff[j] * prof.sim(i, j) for j in members)), q9(aff[i]), _neg(i))

    return max(members, key=pull)


def _neg(key: str) -> tuple:
    """Sort key that orders strings in reverse (for max() with ascending ties)."""
    return (*(-ord(c) for c in key), 1)


def _prune(
    prof: Profiles, aff: dict[str, float], taste: list[str], medoids: list[str]
) -> list[Cluster]:
    while True:
        groups = _assign(prof, taste, medoids)
        total = sum(aff[a] for g in groups.values() for a in g)
        masses = {m: sum(aff[a] for a in groups[m]) for m in medoids}
        small = [m for m in medoids if masses[m] < MIN_CLUSTER_SHARE * total]
        if not small or len(medoids) == 1:
            break
        medoids = [m for m in medoids if m != min(small, key=lambda m: (q9(masses[m]), m))]
    clusters = [
        Cluster(m, sorted(groups[m], key=lambda a: (-q9(aff[a]), a)), masses[m]) for m in medoids
    ]
    return sorted(clusters, key=lambda c: (-q9(c.mass), c.medoid))


# ---------------------------------------------------------------------------
# The lists
# ---------------------------------------------------------------------------


@dataclass
class SmartList:
    key: str
    title: str
    blurb: str
    refresh: str  # daily, weekly, on_demand
    tids: list[int]

    def to_json(self) -> dict:
        return asdict(self)


class Caps:
    """At most `artist` tracks per artist and `album` per album in one list."""

    def __init__(self, catalog: Catalog, artist: int, album: int, chosen=()) -> None:
        self.catalog = catalog
        self.artist, self.album = artist, album
        self.per_artist: Counter = Counter()
        self.per_album: Counter = Counter()
        self.chosen: set[int] = set()
        for tid in chosen:
            self.take(tid)

    def take(self, tid: int) -> None:
        t = self.catalog.tracks[tid]
        self.per_artist[t.akey] += 1
        self.per_album[t.album_id] += 1
        self.chosen.add(tid)

    def accept(self, tid: int) -> bool:
        t = self.catalog.tracks[tid]
        if (
            tid in self.chosen
            or self.per_artist[t.akey] >= self.artist
            or self.per_album[t.album_id] >= self.album
        ):
            return False
        self.take(tid)
        return True


class Engine:
    """Every list, for one day, from one state of the history."""

    def __init__(
        self,
        catalog: Catalog,
        plays: list[Play],
        enrichment: dict | None,
        now: int,
        tz: int,
        served: dict[str, int] | None = None,
    ) -> None:
        self.catalog = catalog
        self.plays = [p for p in plays if p.tid in catalog.tracks]
        self.now, self.tz = now, tz
        self.served = {int(k): v for k, v in (served or {}).items()}
        self.prof = Profiles(catalog, enrichment or {}, self.plays)
        self.aff = track_affinity(catalog, self.plays, now)
        self.artist_aff = artist_affinity(catalog, self.aff)
        self.clusters = taste_clusters(self.prof, self.artist_aff)
        self.played = Counter(p.tid for p in self.plays if not p.skip)
        self._centroids = [self.prof.centroid(c.members, self.artist_aff) for c in self.clusters]
        # taste_sim: the closest taste; taste_mix: all tastes, by their weight.
        self.taste_sim: dict[str, float] = {}
        self.taste_mix: dict[str, float] = {}
        total = sum(c.mass for c in self.clusters)
        for c, cen in zip(self.clusters, self._centroids, strict=True):
            for a, s in cen.items():
                self.taste_sim[a] = max(self.taste_sim.get(a, 0.0), s)
                self.taste_mix[a] = self.taste_mix.get(a, 0.0) + c.mass / total * s
        self.day = day_key(now, tz)
        self.week = week_key(now, tz)

    # ----- helpers -----

    def times_played(self, tid: int) -> int:
        return max(self.catalog.tracks[tid].plays, self.played[tid])

    def usable(self, tid: int) -> bool:
        t = self.catalog.tracks[tid]
        return t.playable and t.fav >= 0

    def fresh(self, tid: int, most: int = 1) -> bool:
        """A discovery candidate: played at most `most` times, long enough."""
        t = self.catalog.tracks[tid]
        return (
            self.usable(tid) and t.duration >= MIN_DISCOVERY_SEC and self.times_played(tid) <= most
        )

    def rng(self, key: str, period: str) -> SplitMix64:
        return SplitMix64(fnv1a64(f"{key}|{period}"))

    def familiar(self, artists) -> list[tuple[int, float]]:
        return [
            (tid, self.aff[tid])
            for a in artists
            for tid in self.catalog.by_artist.get(a, ())
            if self.aff.get(tid, 0) > 0 and self.usable(tid)
        ]

    def discovery(
        self, sims: dict[str, float], exclude=(), most: int = 1
    ) -> list[tuple[int, float]]:
        return [
            (tid, s)
            for a, s in sorted(sims.items())
            if s >= DISCOVERY_MIN_SIM and a not in exclude
            for tid in self.catalog.by_artist.get(a, ())
            if self.fresh(tid, most)
        ]

    def mix(self, key, period, fam, disc, n, n_fam, caps: Caps) -> list[int]:
        rng = self.rng(key, period)
        chosen = weighted_sample(fam, n_fam, rng, caps.accept)
        chosen += weighted_sample(disc, n - len(chosen), rng, caps.accept)
        if len(chosen) < n:
            chosen += weighted_sample(fam, n - len(chosen), rng, caps.accept)
        if len(chosen) < n:  # a taste of few artists: let each of them weigh more
            caps.artist *= 3
            chosen += weighted_sample(disc + fam, n - len(chosen), rng, caps.accept)
        return chosen

    def blurb(self, tids: list[int]) -> str:
        count = Counter(self.catalog.tracks[t].akey for t in tids)
        top = sorted(count, key=lambda a: (-count[a], -q9(self.artist_aff.get(a, 0)), a))[:3]
        names = [self.catalog.names[a] for a in top]
        if not names:
            return ""
        return ", ".join(names) + (" and more" if len(count) > len(names) else "")

    def scores(self, tids: list[int]) -> dict[int, float]:
        return {
            t: self.aff.get(t, 0.0) + self.taste_sim.get(self.catalog.tracks[t].akey, 0.0)
            for t in tids
        }

    def finish(self, key, title, refresh, tids, scores=None, first=None, smooth=True, blurb=None):
        if len(tids) < MIN_LIST:
            return None
        ordered = sequence(
            self.catalog, self.prof, tids, scores or self.scores(tids), first=first, smooth=smooth
        )
        return SmartList(
            key, title, self.blurb(ordered) if blurb is None else blurb, refresh, ordered
        )

    # ----- the recipes -----

    def daily_mixes(self) -> list[SmartList]:
        out = []
        members_all = {a: i for i, c in enumerate(self.clusters) for a in c.members}
        for i, c in enumerate(self.clusters):
            others = {a for a, j in members_all.items() if j != i}
            caps = Caps(self.catalog, artist=3, album=2)
            n = SIZES["daily_mix"]
            disc = self.discovery(self._centroids[i], exclude=others)
            seed = f"daily_mix|{c.medoid}"
            tids = self.mix(seed, self.day, self.familiar(c.members), disc, n, n // 2, caps)
            # Numbered in the order offered: a taste too thin for a mix leaves no gap.
            k = len(out) + 1
            lst = self.finish(f"daily_mix_{k}", f"Daily Mix {k}", "daily", tids)
            if lst:
                out.append(lst)
        return out

    def discover_weekly(self) -> SmartList | None:
        artists = [a for a in _ranked(self.taste_sim) if self.taste_sim[a] >= DISCOVERY_MIN_SIM][
            :300
        ]
        cands = []
        for a in sorted(artists):
            novelty = 1.0 if self.artist_aff.get(a, 0) == 0 else 0.6
            for tid in self.catalog.by_artist[a]:
                t = self.catalog.tracks[tid]
                recently = self.now - self.served.get(tid, -(10**12)) < DW_MEMORY_DAYS * DAY
                if self.fresh(tid, 0) and t.fav != 1 and not recently:
                    cands.append((tid, self.taste_mix[a] * novelty))
        caps = Caps(self.catalog, artist=2, album=1)
        tids = weighted_sample(
            cands, SIZES["discover_weekly"], self.rng("discover_weekly", self.week), caps.accept
        )
        lst = self.finish(
            "discover_weekly",
            "Discover Weekly",
            "weekly",
            tids,
            blurb="From your own disk: never played, close to what you love.",
        )
        if lst:
            for tid in lst.tids:
                self.served[tid] = self.now
        return lst

    def on_repeat(self) -> SmartList | None:
        since = self.now - ON_REPEAT_DAYS * DAY
        score: dict[int, float] = {}
        count: Counter = Counter()
        for p in self.plays:
            if p.t is None or p.kind == "seed" or p.skip or p.t < since:
                continue
            age = max(0, self.now - p.t) / DAY
            score[p.tid] = score.get(p.tid, 0.0) + math.exp(-age / ON_REPEAT_TAU_DAYS)
            count[p.tid] += 1
        least = 2 if sum(1 for c in count.values() if c >= 2) >= 15 else 1
        ranked = sorted(
            (t for t in score if count[t] >= least and self.usable(t)),
            key=lambda t: (-q9(score[t]), t),
        )
        caps = Caps(self.catalog, artist=6, album=4)
        tids = [t for t in ranked if caps.accept(t)][: SIZES["on_repeat"]]
        return self.finish("on_repeat", "On Repeat", "daily", tids, scores=score, smooth=False)

    def slot(self, key: str, title: str, refresh: str, period: str, inside) -> SmartList | None:
        """A list for a moment of the week (evening, weekend): the artists you
        play more then than at other times, and their neighbours."""
        since = self.now - SLOT_WINDOW_DAYS * DAY
        timed = [p for p in self.plays if p.quality == "timed" and not p.skip and p.t >= since]
        hits = [p for p in timed if inside(local_time(p.t, p.tz))]
        if len(hits) < SLOT_MIN_PLAYS or self.contrast(hits, timed) < SLOT_MIN_CONTRAST:
            return None
        w_all = Counter(self.catalog.tracks[p.tid].akey for p in timed)
        w_in = Counter(self.catalog.tracks[p.tid].akey for p in hits)
        n_art = len(w_all)
        lift = {
            a: ((w_in[a] + 1) / (len(hits) + n_art)) / ((w_all[a] + 1) / (len(timed) + n_art))
            for a in sorted(w_in)
        }
        weight = {a: w_in[a] * lift[a] for a in lift if w_in[a] >= 2 and lift[a] >= SLOT_MIN_LIFT}
        artists = _ranked(weight)[:15]
        if not artists:
            return None
        fam = [
            (tid, a * weight[self.catalog.tracks[tid].akey]) for tid, a in self.familiar(artists)
        ]
        disc = self.discovery(self.prof.centroid(artists, weight))
        caps = Caps(self.catalog, artist=3, album=2)
        n = SIZES[key]
        tids = self.mix(key, period, fam, disc, n, (n * 3) // 5, caps)
        return self.finish(key, title, refresh, tids)

    def contrast(self, hits: list[Play], timed: list[Play]) -> float:
        """How differently the tastes share a moment and the whole week:
        total variation distance between the two, over the clusters (artists
        outside every cluster count as one more)."""
        where = {a: i for i, c in enumerate(self.clusters) for a in c.members}

        def shares(plays: list[Play]) -> Counter:
            return Counter(where.get(self.catalog.tracks[p.tid].akey, -1) for p in plays)

        s_in, s_all = shares(hits), shares(timed)
        keys = sorted(set(s_in) | set(s_all))
        return sum(abs(s_in[k] / len(hits) - s_all[k] / len(timed)) for k in keys) / 2

    def evening(self) -> SmartList | None:
        return self.slot(
            "evening", "Evening", "daily", self.day, lambda d: d.hour >= 19 or d.hour < 2
        )

    def weekend(self) -> SmartList | None:
        return self.slot("weekend", "Weekend", "weekly", self.week, lambda d: d.weekday() >= 5)

    def time_capsule(self) -> SmartList | None:
        old: Counter = Counter()
        recent: Counter = Counter()
        for p in self.plays:
            if p.t is None or p.quality == "undated" or p.skip:
                continue
            age = self.now - p.t
            if 365 * DAY <= age < 730 * DAY:
                old[p.tid] += 1
            elif age < 180 * DAY:
                recent[p.tid] += 1
        ranked = sorted(
            (t for t in old if old[t] >= 3 and recent[t] <= 1 and self.usable(t)),
            key=lambda t: (-old[t], t),
        )
        caps = Caps(self.catalog, artist=5, album=3)
        tids = [t for t in ranked if caps.accept(t)][: SIZES["time_capsule"]]
        score = {t: float(old[t]) for t in tids}
        return self.finish(
            "time_capsule",
            "Time Capsule",
            "weekly",
            tids,
            scores=score,
            blurb="What you played a lot one or two years ago, and not since.",
        )

    def decades(self) -> list[SmartList]:
        mass: Counter = Counter()
        liked: Counter = Counter()
        for tid, a in self.aff.items():
            y = self.catalog.tracks[tid].year
            if y > 0 and a > 0:
                mass[y // 10 * 10] += a
                liked[y // 10 * 10] += 1
        total = sum(mass.values())
        chosen = [d for d in sorted(mass) if mass[d] >= 0.15 * total and liked[d] >= 8]
        chosen = sorted(chosen, key=lambda d: (-q9(mass[d]), d))[:3]
        out = []
        for d in chosen:
            key = f"decade_{d}"
            fam = [
                (t, a)
                for t, a in sorted(self.aff.items())
                if a > 0 and d <= self.catalog.tracks[t].year < d + 10 and self.usable(t)
            ]
            disc = [
                (tid, self.taste_mix[self.catalog.tracks[tid].akey])
                for tid, _ in self.discovery(self.taste_sim)
                if d <= self.catalog.tracks[tid].year < d + 10
            ]
            caps = Caps(self.catalog, artist=3, album=2)
            n = SIZES["decade"]
            tids = self.mix(key, self.week, fam, disc, n, n // 2, caps)
            lst = self.finish(key, f"{d}s Mix", "weekly", tids)
            if lst:
                out.append(lst)
        return out

    def radio(
        self, seed_tid: int | None = None, seed_artist: str | None = None
    ) -> SmartList | None:
        """Track or artist radio: the seed, its artist, and the artists like it,
        nearer the seed's year first."""
        if seed_tid is None:
            tids = self.catalog.by_artist.get(seed_artist or "", [])
            if not tids:
                return None
            seed_tid = max(tids, key=lambda t: (q9(self.aff.get(t, 0)), -t))
        seed = self.catalog.tracks[seed_tid]
        sims = {seed.akey: 1.0}
        for c in sorted(self.prof.neighbours(seed.akey)):
            s = self.prof.sim(seed.akey, c)
            if s >= DISCOVERY_MIN_SIM:
                sims[c] = s
        cands = []
        for a, s in sorted(sims.items()):
            for tid in self.catalog.by_artist[a]:
                t = self.catalog.tracks[tid]
                if tid == seed_tid or not self.usable(tid) or t.duration < MIN_DISCOVERY_SEC:
                    continue
                era = max(0.3, era_sim(t.year, seed.year, 12.0)) if t.year and seed.year else 0.6
                fam = 1.0 + min(self.aff.get(tid, 0.0), 4.0) / 4.0
                cands.append((tid, s * era * fam))
        caps = Caps(self.catalog, artist=2, album=2, chosen=[seed_tid])
        caps.per_artist[seed.akey] -= 2  # the seed's artist may have four
        key = f"radio_track_{seed_tid}" if seed_artist is None else f"radio_artist_{seed.akey}"
        rng = self.rng(key, self.day)
        tids = [seed_tid, *weighted_sample(cands, SIZES["radio"] - 1, rng, caps.accept)]
        if len(tids) < SIZES["radio"]:  # a small neighbourhood: allow more per artist
            caps.artist += 2
            tids += weighted_sample(cands, SIZES["radio"] - len(tids), rng, caps.accept)
        title = (
            f"{seed.title} Radio"
            if seed_artist is None
            else f"{self.catalog.names[seed.akey]} Radio"
        )
        scores = {t: sims.get(self.catalog.tracks[t].akey, 0.0) for t in tids}
        return self.finish(key, title, "on_demand", tids, scores=scores, first=seed_tid)


def engine_as_of(
    catalog: Catalog, plays: list[Play], enrichment: dict | None, at: int, tz: int, served=None
) -> Engine:
    """The engine as it stood at `at`: the plays known to be before it, and
    the plays of unknown time (seeds, the first reading), which count at once."""
    before = [p for p in plays if p.t is None or p.quality == "undated" or p.t < at]
    return Engine(catalog, before, enrichment, at, tz, served)


def build_lists(
    catalog: Catalog,
    plays: list[Play],
    enrichment: dict | None,
    now: int,
    tz: int,
    served: dict | None = None,
) -> tuple[list[SmartList], Engine, Engine]:
    """Every list for the day and the week of `now`.

    Daily lists are computed as of today's local midnight, weekly ones as of
    Monday's: a list does not change within its period, wherever in the
    period it is computed, and the plays of today count from tomorrow on.
    Returns the lists and the two engines (daily, weekly); the weekly one's
    `served` is what to keep for the next Discover Weekly.
    """
    daily = engine_as_of(catalog, plays, enrichment, day_start(now, tz), tz, served)
    weekly = engine_as_of(catalog, plays, enrichment, week_start(now, tz), tz, served)
    lists: list[SmartList | None] = [
        *daily.daily_mixes(),
        weekly.discover_weekly(),
        daily.on_repeat(),
    ]
    lists += [daily.evening(), weekly.weekend(), weekly.time_capsule(), *weekly.decades()]
    return [lst for lst in lists if lst], daily, weekly


# ---------------------------------------------------------------------------
# Sequencing
# ---------------------------------------------------------------------------


def sequence(
    catalog: Catalog,
    prof: Profiles,
    tids: list[int],
    score: dict[int, float],
    first: int | None = None,
    smooth: bool = True,
) -> list[int]:
    """Order a list: never the same artist twice in a row.

    Greedy: start with `first` (or the best score); then take, among the
    tracks whose artist is not one of the last two (last one, if that is all
    that is left) and whose album is not the last one, the smoothest
    transition (genre, then era), then the best score, then the lowest id.
    Tracks that cannot be placed that way are slotted in afterwards between
    two other artists; a track that fits nowhere is left out.
    """
    remaining = sorted(set(tids))
    if not remaining:
        return []
    tr = catalog.tracks
    start = first if first in remaining else max(remaining, key=lambda t: (q9(score.get(t, 0)), -t))
    out = [start]
    remaining.remove(start)
    while remaining:
        ok: list[int] = []
        for window in (2, 1):
            recent = {tr[t].akey for t in out[-window:]}
            ok = [
                t
                for t in remaining
                if tr[t].akey not in recent and tr[t].album_id != tr[out[-1]].album_id
            ]
            if ok:
                break
        if not ok:
            ok = [t for t in remaining if tr[t].akey != tr[out[-1]].akey]
        if not ok:
            break
        prev = tr[out[-1]]
        nxt = max(
            ok,
            key=lambda t: (
                q9(prof.transition(prev, tr[t])) if smooth else 0,
                q9(score.get(t, 0)),
                -t,
            ),
        )
        out.append(nxt)
        remaining.remove(nxt)
    for t in sorted(remaining, key=lambda t: (-q9(score.get(t, 0)), t)):
        for pos in range(1, len(out) + 1):
            before = tr[out[pos - 1]].akey
            after = tr[out[pos]].akey if pos < len(out) else None
            if tr[t].akey not in (before, after):
                out.insert(pos, t)
                break
    return out


# ---------------------------------------------------------------------------
# Writing to the player: what to do, not doing it
# ---------------------------------------------------------------------------


def write_plan(
    lists: list[SmartList], registry: dict[str, dict], on_player: dict[int, dict]
) -> list[dict]:
    """The playlist operations that bring the player up to date.

    registry: list key -> {"id", "name", "tids", "version"} as we last wrote it.
    on_player: playlist id -> {"name", "version"} as the player lists them now.

    A list whose tracks did not change is kept. Otherwise the new one is
    created and filled first, then the old one deleted, so the front panel is
    never without it. An old one is deleted only if it is still exactly what
    we wrote (same name, same version); one the owner edited is theirs now and
    is left alone. Lists that are no longer offered are deleted the same way.
    """
    ops: list[dict] = []
    wanted = {lst.key: lst for lst in lists}
    for key in sorted(set(wanted) | set(registry)):
        lst, old = wanted.get(key), registry.get(key)
        current = on_player.get(int(old["id"])) if old else None
        untouched = bool(
            current
            and current["name"] == old["name"]
            and int(current["version"]) == int(old["version"])
        )
        if lst and old and untouched and list(old["tids"]) == lst.tids and old["name"] == lst.title:
            ops.append({"op": "keep", "key": key, "id": int(old["id"])})
            continue
        if lst:
            ops.append({"op": "create", "key": key, "name": lst.title, "tids": lst.tids})
        if old and untouched:
            ops.append({"op": "delete", "key": key, "id": int(old["id"])})
        elif old:
            ops.append({"op": "forget", "key": key, "id": int(old["id"])})
    return ops


# ---------------------------------------------------------------------------
# Enrichment: MusicBrainz tags, ListenBrainz similar artists
# ---------------------------------------------------------------------------

MB_SEARCH = "https://musicbrainz.org/ws/2/artist?query={query}&fmt=json&limit=5"
LB_SIMILAR = (
    "https://labs.api.listenbrainz.org/similar-artists/json?artist_mbids={mbid}"
    "&algorithm=session_based_days_7500_session_300_contribution_5_threshold_10_limit_100_filter_True_skip_30"
)
MB_INTERVAL = 1.1  # MusicBrainz asks for at most one request a second
LB_INTERVAL = 1.0
MATCHED_TTL = 180 * DAY
UNMATCHED_TTL = 30 * DAY
MB_MIN_SCORE = 90
SIMILAR_KEEP = 30


def default_fetch(url: str, headers: dict) -> tuple[int, bytes, dict]:
    try:
        request = Request(url, headers=headers)  # noqa: S310 - opened only by hap_common.http_open
        with http_open(request, timeout=30) as r:
            return r.status, r.read(), dict(r.headers)
    except HTTPError as e:
        return e.code, e.read() or b"", dict(e.headers or {})


class RateLimiter:
    def __init__(self, interval: float, clock=time.monotonic, sleep=time.sleep) -> None:
        self.interval, self.clock, self.sleep = interval, clock, sleep
        self.last: float | None = None

    def wait(self) -> None:
        if self.last is not None:
            gap = self.last + self.interval - self.clock()
            if gap > 0:
                self.sleep(gap)
        self.last = self.clock()


class EnrichError(Exception):
    pass


class Enricher:
    """Artist tags and similar artists, cached, one request at a time, paced.

    The cache is a dict kept by the caller: {"artists": {key: entry}}.
    An entry: name, status (matched/unmatched), mbid, tags {tag: votes},
    similar [{mbid, name, score}], fetched (epoch s).
    """

    def __init__(
        self, cache: dict, fetch=default_fetch, clock=time.monotonic, sleep=time.sleep
    ) -> None:
        self.cache = cache.setdefault("artists", {}) if cache is not None else {}
        self.fetch = fetch
        self.sleep = sleep
        self.mb = RateLimiter(MB_INTERVAL, clock, sleep)
        self.lb = RateLimiter(LB_INTERVAL, clock, sleep)
        self.requests = 0

    def fresh(self, key: str, now: int) -> bool:
        e = self.cache.get(key)
        if not e:
            return False
        ttl = MATCHED_TTL if e.get("status") == "matched" else UNMATCHED_TTL
        return now - int(e.get("fetched", 0)) < ttl

    def artist(self, key: str, name: str, now: int) -> dict:
        if self.fresh(key, now):
            return self.cache[key]
        entry = {"name": name, "status": "unmatched", "fetched": now}
        match = self._match(name)
        if match:
            entry.update(
                status="matched",
                mbid=match["id"],
                tags={
                    t["name"]: int(t.get("count", 0))
                    for t in match.get("tags") or []
                    if int(t.get("count", 0)) > 0
                },
                similar=self._similar(match["id"]),
            )
        self.cache[key] = entry
        return entry

    def _get(self, url: str, limiter: RateLimiter) -> object:
        for attempt in range(4):
            limiter.wait()
            self.requests += 1
            status, body, headers = self.fetch(
                url, {"User-Agent": USER_AGENT, "Accept": "application/json"}
            )
            if status == 200:
                return json.loads(body.decode("utf-8"))
            if status in (429, 503) and attempt < 3:
                retry = headers.get("Retry-After") or headers.get("retry-after")
                self.sleep(float(retry) if retry and str(retry).isdigit() else 2.0 * 2**attempt)
                continue
            raise EnrichError(f"{status} for {url}")
        raise EnrichError(f"gave up on {url}")

    def _match(self, name: str) -> dict | None:
        escaped = re.sub(r'([+\-&|!(){}\[\]^"~*?:\\/])', r"\\\1", name)
        url = MB_SEARCH.format(query=urllib.parse.quote(f'artist:"{escaped}"'))
        data = self._get(url, self.mb)
        want = artist_key(name)
        for a in (data or {}).get("artists", []):
            names = [a.get("name", ""), a.get("sort-name", "")]
            names += [al.get("name", "") for al in a.get("aliases") or []]
            if int(a.get("score", 0)) >= MB_MIN_SCORE and want in {artist_key(n) for n in names}:
                return a
        return None

    def _similar(self, mbid: str) -> list[dict]:
        try:
            data = self._get(LB_SIMILAR.format(mbid=mbid), self.lb)
        except EnrichError:
            return []
        rows = data if isinstance(data, list) else []
        rows = sorted(rows, key=lambda r: (-int(r.get("score", 0)), r.get("artist_mbid", "")))
        return [
            {
                "mbid": r.get("artist_mbid", ""),
                "name": r.get("name", ""),
                "score": int(r.get("score", 0)),
            }
            for r in rows[:SIMILAR_KEEP]
        ]


# ---------------------------------------------------------------------------
# The dry run
# ---------------------------------------------------------------------------


def _get_json(host: str, path: str, timeout: float = 240.0) -> dict:
    with http_open(f"http://{host}:60200{path}", timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace") or "{}")


def read_player(host: str, tz: int) -> Reading:
    """Recently Played, Most Played and what is playing. GETs, one at a time."""
    at = int(time.time())
    base = "/sony/contentdb/v100/audio/playlists"
    recent = _get_json(host, f"{base}/-4/tracks?offset=0&limit=100").get("tracks", [])
    most = _get_json(host, f"{base}/-2/tracks?offset=0&limit=100").get("tracks", [])
    info = _get_json(host, "/sony/contentplayer/v100/playinginfo", timeout=30)
    track = info.get("track") or {}
    return Reading(
        at=at,
        tz=tz,
        recent=[(int(t["trackid"]), int(t.get("number_of_plays", 0))) for t in recent],
        counts={int(t["trackid"]): int(t.get("number_of_plays", 0)) for t in most},
        playing_tid=int(track["trackid"]) if "trackid" in track else None,
        playing=info.get("playback_state") == "playing",
        position=0,
    )


def _local_tz() -> int:
    off = datetime.now().astimezone().utcoffset()
    return int(off.total_seconds() // 60) if off else 0


def _print_list(catalog: Catalog, lst: SmartList) -> None:
    print(f"\n{lst.title}  [{lst.refresh}, {len(lst.tids)} tracks]")
    if lst.blurb:
        print(f"  {lst.blurb}")
    for i, tid in enumerate(lst.tids, 1):
        t = catalog.tracks[tid]
        year = f" ({t.year})" if t.year else ""
        print(f"  {i:2d}. {t.artist} — {t.title}{year}")


def _history(args, catalog: Catalog, tz: int) -> tuple[list[Play], dict]:
    """The plays known so far, plus a reading of the player if asked for."""
    path = USER_CACHE_DIR / f"smart-lists-{args.host or 'catalog'}.json"
    saved = read_json_dict(path) or {}
    plays = [Play.from_json(p) for p in saved.get("plays", [])]
    state = CollectorState.from_json(saved.get("state") or {})
    if args.read_recent and args.host:
        new, state = reconcile(catalog, state, read_player(args.host, tz))
        plays += new
        print(f"read the player: {len(new)} new plays")
        saved = {
            "plays": [p.to_json() for p in plays],
            "state": state.to_json(),
            "served": saved.get("served", {}),
        }
        write_json(path, saved, atomic=True)
    elif not plays:
        plays = [Play(tid, "seed") for tid, t in catalog.tracks.items() for _ in range(t.plays)]
    return plays, saved


def _enrich(catalog: Catalog, aff: dict[str, float], n: int, now: int) -> dict:
    path = USER_CACHE_DIR / "smart-lists-enrichment.json"
    cache = read_json_dict(path) or {"artists": {}}
    enricher = Enricher(cache)
    for key in [k for k in _ranked(aff) if k not in NO_ARTIST][:n]:
        try:
            e = enricher.artist(key, catalog.names[key], now)
        except (EnrichError, URLError, OSError, ValueError) as exc:
            print(f"  {key}: {exc}", file=sys.stderr)
            break
        print(f"  {catalog.names[key]}: {e['status']}, {len(e.get('tags', {}))} tags")
        write_json(path, cache, atomic=True)
    return cache


def dry_run(args) -> int:
    if args.catalog:
        catalog = Catalog.from_harvest(json.loads(Path(args.catalog).read_text("utf-8")))
    else:
        harvest = read_json_dict(USER_CACHE_DIR / f"library-{args.host}.json")
        if not harvest:
            print(f"no catalogue for {args.host}: run `hap_library.py {args.host} harvest` first")
            return 1
        catalog = Catalog.from_harvest(harvest)
    tz = _local_tz()
    now = int(datetime.fromisoformat(args.now).timestamp()) if args.now else int(time.time())
    plays, saved = _history(args, catalog, tz)
    enrichment = read_json_dict(USER_CACHE_DIR / "smart-lists-enrichment.json") or {}
    if args.enrich:
        aff = artist_affinity(catalog, track_affinity(catalog, plays, now))
        enrichment = _enrich(catalog, aff, args.enrich, now)
    started = time.monotonic()
    lists, engine, _ = build_lists(catalog, plays, enrichment, now, tz, saved.get("served"))
    if args.radio_track:
        lists.append(engine.radio(seed_tid=args.radio_track))
    if args.radio_artist:
        lists.append(engine.radio(seed_artist=artist_key(args.radio_artist)))
    lists = [lst for lst in lists if lst]
    took = time.monotonic() - started
    print(
        f"{len(catalog)} tracks, {len(plays)} plays, {len(engine.clusters)} tastes, "
        f"{len(lists)} lists in {took:.1f} s. Nothing was written to the player."
    )
    if args.json:
        print(json.dumps([lst.to_json() for lst in lists], ensure_ascii=False, indent=1))
        return 0
    for c in engine.clusters:
        names = ", ".join(catalog.names[a] for a in c.members[:5])
        print(f"taste: {names}{' …' if len(c.members) > 5 else ''}  ({c.mass:.1f})")
    for lst in lists:
        _print_list(catalog, lst)
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[1], formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser(
        "dry-run", help="compute the lists and print them; writes nothing to the player"
    )
    d.add_argument("--host", help="the player; its harvested catalogue is used")
    d.add_argument("--catalog", help="a harvest JSON (hap_library.py harvest) instead")
    d.add_argument(
        "--read-recent", action="store_true", help="read Recently/Most Played (GETs only)"
    )
    d.add_argument(
        "--enrich",
        type=int,
        default=0,
        metavar="N",
        help="ask MusicBrainz/ListenBrainz about N artists",
    )
    d.add_argument("--now", help="pretend it is this local time (ISO), for testing")
    d.add_argument("--radio-track", type=int, help="also a radio from this track id")
    d.add_argument("--radio-artist", help="also a radio from this artist")
    d.add_argument("--json", action="store_true")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.cmd == "dry-run":
        if not (args.host or args.catalog):
            print("--host or --catalog is needed")
            return 2
        return dry_run(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
