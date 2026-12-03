"""Tests for the smart lists engine (tools/smart_lists.py).

Simulated listeners (tests/smart_lists_scenarios.py) drive the engine; the
results are checked for what each list promises, and against the shared test
vectors in tests/fixtures/smart_lists/, which the Swift and Kotlin ports will
have to reproduce exactly.
"""

import json
from collections import Counter
from itertools import pairwise

import pytest
import smart_lists as sl
import smart_lists_scenarios as S

FAMILY_TAGS = {"Jazz Quintet": "jazz", "Orchestre": "classical"}


@pytest.fixture(scope="module")
def library():
    return S.load_library()


@pytest.fixture(scope="module")
def results(library):
    """Each scenario's plays (read back from its JSON) and the engine on them."""
    catalog, enrichment, _ = library
    out = {}
    for name in S.SCENARIOS:
        data = S.load_scenario(name)
        plays = [sl.Play.from_json(p) for p in data["plays"]]
        _, engine, _ = sl.build_lists(catalog, plays, enrichment, data["now"], data["tz"])
        out[name] = (data, plays, engine)
    return out


def family_of(library):
    _, _, families = library
    return {k: f for f, keys in families.items() for k in keys}


def lists_of(data) -> dict[str, dict]:
    return {lst["key"]: lst for lst in data["expected"]["lists"]}


def share(catalog, fam, tids, family) -> float:
    return sum(1 for t in tids if fam[catalog.tracks[t].akey] == family) / len(tids)


# ---------------------------------------------------------------------------
# The shared vectors
# ---------------------------------------------------------------------------


def test_fixtures_are_what_the_scenarios_generate():
    """The committed vectors are exactly what this code generates. If this fails
    after a deliberate change, regenerate (see smart_lists_scenarios.py) and
    tell the ports."""
    for name, text in S.generate().items():
        assert (S.FIXTURES / name).read_text("utf-8") == text, name


def test_engine_reproduces_every_scenario_from_its_json(library):
    catalog, enrichment, _ = library
    for name in S.SCENARIOS:
        data = S.load_scenario(name)
        plays = [sl.Play.from_json(p) for p in data["plays"]]
        got = S.run_engine(catalog, enrichment, plays, data["radio"])
        assert json.loads(json.dumps(got)) == data["expected"], name


def test_primitives_match_published_reference_values():
    # FNV-1a 64 of "" and "a", and SplitMix64 seeded with 0: values from the
    # reference implementations, so a port can check itself without Python.
    assert sl.fnv1a64("") == 0xCBF29CE484222325
    assert sl.fnv1a64("a") == 0xAF63DC4C8601EC8C
    assert sl.SplitMix64(0).next_u64() == 0xE220A8397B1DCDAF
    data = json.loads((S.FIXTURES / "primitives.json").read_text("utf-8"))
    assert data == json.loads(json.dumps(S.primitives()))


def test_rounding_is_half_up_not_bankers():
    assert sl.micro(0.0000005) == 1
    assert sl.micro(0.0000025) == 3  # Python's round() would give 2
    assert sl.micro(-1.0) == 0
    assert sl.q9(0.5e-9) == 1


def test_weighted_sample_is_proportional_and_respects_refusals():
    rng = sl.SplitMix64(1)
    hits = Counter()
    for _ in range(4000):
        hits.update(sl.weighted_sample([(1, 1.0), (2, 3.0)], 1, rng))
    assert 2.6 < hits[2] / hits[1] < 3.4
    refused = sl.weighted_sample(
        [(i, 1.0) for i in range(10)], 5, sl.SplitMix64(2), lambda i: i % 2 == 0
    )
    assert all(i % 2 == 0 for i in refused) and len(refused) == 5
    assert sl.weighted_sample([(1, 0.0)], 3, sl.SplitMix64(3)) == []


def test_fold_and_artist_key():
    assert sl.fold("Variété Française") == "variete francaise"
    assert sl.artist_key("The Beatles") == "beatles"
    assert sl.artist_key("Rap 03 feat. Rap 05") == "rap 03"
    assert sl.artist_key("Simon & Garfunkel") == "simon garfunkel"


# ---------------------------------------------------------------------------
# Taste clusters
# ---------------------------------------------------------------------------


def test_variete_binger_gets_a_variete_taste_first(library, results):
    fam = family_of(library)
    clusters = results["variete80s"][2].clusters
    assert {fam[a] for a in clusters[0].members} == {"Variété"}
    assert clusters[0].mass > 2 * clusters[1].mass
    assert {fam[a] for a in clusters[1].members} == {"Rock Band"}


def test_jazz_classical_listener_has_separate_tastes(library, results):
    fam = family_of(library)
    clusters = results["jazz_evening_classical_weekend"][2].clusters
    groups = [{fam[a] for a in c.members} for c in clusters]
    assert {"Jazz Quintet"} in groups and {"Orchestre"} in groups and {"Electro"} in groups
    assert len(clusters) == 3


def test_a_single_taste_makes_a_single_cluster(library, results):
    fam = family_of(library)
    clusters = results["time_capsule"][2].clusters
    assert len(clusters) == 1 and {fam[a] for a in clusters[0].members} == {"Rap"}


# ---------------------------------------------------------------------------
# The lists
# ---------------------------------------------------------------------------


def test_daily_mix_mixes_favourites_with_rarely_played_similar_tracks(library, results):
    catalog, _, _ = library
    fam = family_of(library)
    data, _, engine = results["variete80s"]
    mix = lists_of(data)["daily_mix_1"]["tids"]
    assert len(mix) == sl.SIZES["daily_mix"]
    assert share(catalog, fam, mix, "Variété") >= 0.9
    played = [t for t in mix if engine.times_played(t) >= 2]
    rare = [t for t in mix if engine.times_played(t) <= 1]
    assert len(played) >= 8 and len(rare) >= 8
    favourites = set(S.load_library()[2]["Variété"][:4])
    assert {catalog.tracks[t].akey for t in rare} - favourites, "no artist new to the listener"


def test_one_daily_mix_per_taste(results):
    for name, (data, _, engine) in results.items():
        mixes = [k for k in lists_of(data) if k.startswith("daily_mix_")]
        assert len(mixes) == len(engine.clusters) <= 6, name


def test_discover_weekly_is_unplayed_and_close_to_taste(library, results):
    catalog, _, _ = library
    fam = family_of(library)
    for name, (data, _, engine) in results.items():
        dw = lists_of(data).get("discover_weekly")
        if not dw:
            continue
        assert all(engine.times_played(t) == 0 for t in dw["tids"]), name
        families = Counter(fam[catalog.tracks[t].akey] for t in dw["tids"])
        tastes = {fam[a] for c in engine.clusters for a in c.members}
        assert set(families) <= tastes, name
        per_album = Counter(catalog.tracks[t].album_id for t in dw["tids"])
        assert max(per_album.values()) == 1


def test_discover_weekly_does_not_offer_the_same_tracks_for_eight_weeks(library, results):
    catalog, enrichment, _ = library
    data, plays, _ = results["jazz_evening_classical_weekend"]
    lists, _, weekly = sl.build_lists(catalog, plays, enrichment, data["now"], 60)
    first = next(lst for lst in lists if lst.key == "discover_weekly")
    assert set(weekly.served) == set(first.tids)
    lists, _, _ = sl.build_lists(
        catalog, plays, enrichment, data["now"] + 7 * sl.DAY, 60, weekly.served
    )
    second = next(lst for lst in lists if lst.key == "discover_weekly")
    assert not set(first.tids) & set(second.tids)


def test_refresh_cadence(library, results):
    catalog, enrichment, _ = library
    data, plays, _ = results["jazz_evening_classical_weekend"]
    now = data["now"]

    def at(t, history=plays):
        return {lst.key: lst.tids for lst in sl.build_lists(catalog, history, enrichment, t, 60)[0]}

    today = at(now)
    assert at(now + 5 * 3600) == today  # nothing moves within the day
    assert (
        at(now, [*plays, sl.Play(plays[0].tid, "live", t=now - 60, lo=now - 60, hi=now - 60)])
        == today
    )
    tomorrow = at(now + sl.DAY)
    assert today["daily_mix_1"] != tomorrow["daily_mix_1"]  # daily
    assert today["discover_weekly"] == tomorrow["discover_weekly"]  # weekly: same week
    assert today["discover_weekly"] != at(now + 7 * sl.DAY)["discover_weekly"]


def test_on_repeat_is_recent_heavy_rotation(library, results):
    catalog, _, _ = library
    fam = family_of(library)
    data, plays, _ = results["time_capsule"]
    on_repeat = lists_of(data).get("on_repeat")
    assert on_repeat and share(catalog, fam, on_repeat["tids"], "Rap") == 1.0
    since = data["now"] - 30 * sl.DAY
    recent = Counter(p.tid for p in plays if p.t >= since)
    assert all(recent[t] >= 2 for t in on_repeat["tids"])


def test_evening_and_weekend_follow_when_they_listen(library, results):
    catalog, _, _ = library
    fam = family_of(library)
    data, _, _ = results["jazz_evening_classical_weekend"]
    lists = lists_of(data)
    assert share(catalog, fam, lists["evening"]["tids"], "Jazz Quintet") >= 0.9
    assert share(catalog, fam, lists["weekend"]["tids"], "Orchestre") >= 0.9


def test_no_moment_lists_without_timed_plays_or_without_contrast(results):
    # The variété listener's plays are only known to within ten hours or more;
    # the rap listener plays the same thing at every hour.
    for name in ("variete80s", "cold_start", "time_capsule"):
        lists = lists_of(results[name][0])
        assert "evening" not in lists and "weekend" not in lists, name


def test_time_capsule_brings_back_what_was_dropped(library, results):
    catalog, _, _ = library
    fam = family_of(library)
    data, plays, _ = results["time_capsule"]
    capsule = lists_of(data)["time_capsule"]["tids"]
    assert len(capsule) >= 10 and share(catalog, fam, capsule, "Rock Band") == 1.0
    now = data["now"]
    for t in capsule:
        old = sum(1 for p in plays if p.tid == t and 365 * sl.DAY <= now - p.t < 730 * sl.DAY)
        recent = sum(1 for p in plays if p.tid == t and now - p.t < 180 * sl.DAY)
        assert old >= 3 and recent <= 1
    for name in ("variete80s", "jazz_evening_classical_weekend", "cold_start"):
        assert "time_capsule" not in lists_of(results[name][0]), name


def test_decade_mixes_stay_in_their_decade(library, results):
    catalog, _, _ = library
    data, _, _ = results["variete80s"]
    lists = lists_of(data)
    assert "decade_1980" in lists
    for key, lst in lists.items():
        if key.startswith("decade_"):
            d = int(key.split("_")[1])
            assert all(d <= catalog.tracks[t].year < d + 10 for t in lst["tids"]), key


def test_radio_starts_with_its_seed_and_stays_close(library, results):
    catalog, _, _ = library
    fam = family_of(library)
    data, _, _ = results["jazz_evening_classical_weekend"]
    seed = data["radio"]["track"]
    radio = lists_of(data)[f"radio_track_{seed}"]["tids"]
    assert radio[0] == seed and len(radio) == sl.SIZES["radio"]
    assert share(catalog, fam, radio, "Jazz Quintet") == 1.0
    artist_radio = lists_of(results["variete80s"][0])["radio_artist_variete 01"]["tids"]
    assert catalog.tracks[artist_radio[0]].akey == "variete 01"


def test_cold_start_still_makes_lists(results):
    data, plays, _ = results["cold_start"]
    lists = lists_of(data)
    assert len([k for k in lists if k.startswith("daily_mix_")]) == 3
    assert "discover_weekly" in lists
    # The first reading was this morning; its plays have no known time, so
    # they count at once: On Repeat is there on the first day.
    recent = {p.tid for p in plays if p.kind == "recent"}
    assert set(lists["on_repeat"]["tids"]) <= recent


def test_disliked_tracks_never_appear(library, results):
    catalog, enrichment, _ = library
    data, plays, _ = results["variete80s"]
    used = {t for lst in data["expected"]["lists"] for t in lst["tids"]}
    victims = sorted(used)[::3]
    rows = [
        sl.Track(**{**vars(t), "fav": -1 if t.tid in victims else t.fav})
        for t in catalog.tracks.values()
    ]
    lists = sl.build_lists(sl.Catalog(rows), plays, enrichment, data["now"], 60)[0]
    assert lists and not {t for lst in lists for t in lst.tids} & set(victims)


# ---------------------------------------------------------------------------
# Sequencing
# ---------------------------------------------------------------------------


def test_never_the_same_artist_twice_in_a_row(library, results):
    catalog, _, _ = library
    for name, (data, _, _) in results.items():
        for lst in data["expected"]["lists"]:
            tids = lst["tids"]
            assert len(set(tids)) == len(tids), (name, lst["key"])
            for a, b in pairwise(tids):
                assert catalog.tracks[a].akey != catalog.tracks[b].akey, (name, lst["key"])


def test_sequencing_keeps_genres_together(library, results):
    catalog, _, _ = library
    fam = family_of(library)
    engine = results["jazz_evening_classical_weekend"][2]
    _, _, families = library
    pool = []
    for family in ("Jazz Quintet", "Orchestre", "Electro"):
        for key in families[family][:6]:
            pool.append(catalog.by_artist[key][0])
    scores = {t: float(t % 7) for t in pool}  # scores that interleave the genres
    by_score = sorted(pool, key=lambda t: (-scores[t], t))
    ordered = sl.sequence(catalog, engine.prof, pool, scores)

    def switches(order):
        return sum(
            1
            for a, b in pairwise(order)
            if fam[catalog.tracks[a].akey] != fam[catalog.tracks[b].akey]
        )

    assert sorted(ordered) == sorted(pool)
    assert switches(ordered) <= 4 < switches(by_score)


def test_sequencing_drops_what_cannot_be_separated(library):
    catalog, _, families = library
    key = families["Jazz Quintet"][0]
    other = families["Jazz Quintet"][1]
    tids = catalog.by_artist[key][:5] + catalog.by_artist[other][:1]
    prof = sl.Profiles(catalog, {}, [])
    ordered = sl.sequence(catalog, prof, tids, {})
    assert len(ordered) == 3  # A B A: the other three A's have nowhere to go
    assert [catalog.tracks[t].akey for t in ordered] == [key, other, key]


# ---------------------------------------------------------------------------
# Reconstructing plays from the player's readings
# ---------------------------------------------------------------------------


def _reading(r: dict) -> sl.Reading:
    return sl.Reading(
        at=r["at"],
        tz=r["tz"],
        recent=[tuple(x) for x in r["recent"]],
        counts={int(k): v for k, v in r["counts"].items()},
        playing_tid=r["playing_tid"],
        playing=r["playing"],
        position=r["position"],
    )


def test_reconcile_vectors(library):
    catalog, _, _ = library
    steps = json.loads((S.FIXTURES / "reconcile.json").read_text("utf-8"))["steps"]
    state = sl.CollectorState()
    for step in steps:
        live = [sl.Play.from_json(p) for p in step["live"]]
        plays, state = sl.reconcile(catalog, state, _reading(step["reading"]), live)
        assert [p.to_json() for p in plays] == step["plays"], step["note"]


def test_reconcile_semantics(library):
    catalog, _, _ = library
    steps = json.loads((S.FIXTURES / "reconcile.json").read_text("utf-8"))["steps"]
    first, album, playing, with_live, repeated, reset = (s["plays"] for s in steps)
    assert Counter(p["kind"] for p in first) == {"recent": 3}
    assert [p["kind"] for p in album] == ["recent"] * 5
    starts = [p["t"] for p in album]
    assert starts == sorted(starts, reverse=True)  # newest first, walked back
    assert album[0]["t"] == steps[1]["reading"]["at"] - catalog.tracks[album[0]["tid"]].duration
    assert playing[0]["t"] == steps[2]["reading"]["at"] - 100  # started 100 s before
    assert len(with_live) == 1  # the two live plays are not counted again
    live_start = steps[3]["live"][0]["t"]
    assert with_live[0]["t"] > live_start  # placed after the live anchor it follows
    assert Counter(p["kind"] for p in repeated) == {"recent": 1, "counter": 2}
    assert [p["tid"] for p in reset] == [steps[4]["plays"][0]["tid"]]


def test_start_collecting_turns_counters_into_seeds(library):
    catalog, _, _ = library
    tids = sorted(catalog.tracks)[:3]
    rows = [
        sl.Track(**{**vars(t), "plays": 4 if t.tid in tids else 0}) for t in catalog.tracks.values()
    ]
    seeded = sl.Catalog(rows)
    reading = sl.Reading(at=1_000_000, tz=60, recent=[(tids[0], 5)])
    plays, state = sl.start_collecting(seeded, reading)
    kinds = Counter((p.tid, p.kind) for p in plays)
    assert kinds[(tids[0], "recent")] == 1 and kinds[(tids[0], "seed")] == 4
    assert kinds[(tids[1], "seed")] == 4
    assert state.counters[tids[0]] == 5 and state.last_read == 1_000_000
    assert all(p.quality == "undated" for p in plays)


def test_live_plays_mark_skips(library):
    catalog, _, _ = library
    a, b, c = sorted(catalog.tracks)[:3]
    plays = sl.live_plays(catalog, [(1000, a), (1010, b), (1500, c)], 60, until=1520)
    assert [p.skip for p in plays] == [True, False, True]
    assert all(p.quality == "timed" for p in plays)


def test_play_quality_follows_the_bracket():
    assert sl.Play(1, "recent", t=10, lo=0, hi=3 * 3600).quality == "timed"
    assert sl.Play(1, "recent", t=10, lo=0, hi=20 * 3600).quality == "dated"
    assert sl.Play(1, "counter", t=10, lo=0, hi=5 * sl.DAY).quality == "undated"
    assert sl.Play(1, "seed").quality == "undated"


# ---------------------------------------------------------------------------
# Writing to the player
# ---------------------------------------------------------------------------


def test_write_plan_vectors():
    data = json.loads((S.FIXTURES / "write_plan.json").read_text("utf-8"))
    lists = [sl.SmartList(**lst) for lst in data["lists"]]
    on_player = {int(k): v for k, v in data["on_player"].items()}
    assert sl.write_plan(lists, data["registry"], on_player) == data["plan"]


def test_write_plan_semantics():
    plan = json.loads((S.FIXTURES / "write_plan.json").read_text("utf-8"))["plan"]
    by_key = {}
    for op in plan:
        by_key.setdefault(op["key"], []).append(op["op"])
    assert by_key["daily_mix_1"] == ["keep"]  # unchanged
    assert by_key["daily_mix_2"] == ["create", "delete"]  # new first, then the old one
    assert by_key["on_repeat"] == ["create", "forget"]  # the owner edited it: theirs now
    assert by_key["evening"] == ["delete"]  # no longer offered


# ---------------------------------------------------------------------------
# Enrichment: polite to MusicBrainz and ListenBrainz
# ---------------------------------------------------------------------------


class FakeNet:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = []
        self.now = 0.0
        self.slept = []

    def fetch(self, url, headers):
        self.calls.append((self.now, url, headers))
        status, body = self.answers.pop(0)
        return status, json.dumps(body).encode(), {}

    def clock(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.now += s


MB_ANSWER = {
    "artists": [
        {"id": "wrong", "name": "Somebody Else", "score": 100, "tags": []},
        {
            "id": "mbid-1",
            "name": "Björk",
            "score": 95,
            "tags": [{"name": "electronic", "count": 7}, {"name": "pop", "count": 0}],
        },
    ]
}
LB_ANSWER = [
    {"artist_mbid": "mbid-2", "name": "Other", "score": 500},
    {"artist_mbid": "mbid-3", "name": "Third", "score": 900},
]


def test_enricher_matches_paces_and_identifies_itself():
    net = FakeNet([(503, {}), (200, MB_ANSWER), (200, LB_ANSWER)])
    cache = {}
    e = sl.Enricher(cache, fetch=net.fetch, clock=net.clock, sleep=net.sleep)
    entry = e.artist("bjork", "Bjork", now=1000)
    assert entry["mbid"] == "mbid-1" and entry["tags"] == {"electronic": 7}
    assert [s["mbid"] for s in entry["similar"]] == ["mbid-3", "mbid-2"]
    assert len(net.calls) == 3 and 2.0 in net.slept  # backed off after the 503
    mb_times = [t for t, url, _ in net.calls if "musicbrainz" in url]
    assert mb_times[1] - mb_times[0] >= sl.MB_INTERVAL
    for _, url, headers in net.calls:
        assert url.startswith("https://")
        ua = headers["User-Agent"]
        assert (
            ua.startswith("HAP-Revival/")
            and "( https://github.com/Guillain-RDCDE/HAP-Revival )" in ua
        )
        assert "@" not in ua
    e.artist("bjork", "Bjork", now=2000)
    assert len(net.calls) == 3  # cached
    assert cache["artists"]["bjork"]["status"] == "matched"


def test_enricher_remembers_misses_for_a_while():
    net = FakeNet([(200, {"artists": [{"id": "x", "name": "Nope", "score": 100}]})])
    cache = {}
    e = sl.Enricher(cache, fetch=net.fetch, clock=net.clock, sleep=net.sleep)
    assert e.artist("zz", "Zz Unknown", now=0)["status"] == "unmatched"
    e.artist("zz", "Zz Unknown", now=10 * sl.DAY)
    assert len(net.calls) == 1
    assert not e.fresh("zz", 31 * sl.DAY)


def test_enrichment_changes_the_tastes(library):
    """Without MusicBrainz, artists whose files carry no genre are only alike by
    era: enrichment is what lets the engine find the jazz in a library."""
    catalog, enrichment, families = library
    jazz = families["Jazz Quintet"]
    tagged = [k for k in jazz if k in enrichment["artists"]]
    a, b = tagged[:2]
    with_tags = sl.Profiles(catalog, enrichment, [])
    bare = sl.Profiles(catalog, {}, [])
    assert with_tags.sim(a, b) > bare.sim(a, b)
    assert with_tags.sim(a, b) >= sl.ASSIGN_MIN_SIM


# ---------------------------------------------------------------------------
# The dry run
# ---------------------------------------------------------------------------


def test_dry_run_on_a_catalogue_writes_nothing_to_the_player(
    library, tmp_path, monkeypatch, capsys
):
    catalog, _, _ = library
    harvest = {
        "tracks": [
            {
                "trackid": t.tid,
                "name": t.title,
                "artist": {"name": t.artist},
                "album": {"albumid": t.album_id, "name": t.album, "release_date": str(t.year)},
                "genre": {"genreid": 1 if t.genre else 0, "name": t.genre},
                "duration": t.duration,
                "track_number": t.track_no,
                "number_of_plays": (t.tid % 13) // 4,
                "favorite_type": "normal",
                "playable": "true",
            }
            for t in catalog.tracks.values()
        ]
    }
    path = tmp_path / "library.json"
    path.write_text(json.dumps(harvest), "utf-8")
    monkeypatch.setattr(sl, "USER_CACHE_DIR", tmp_path / "cache")

    def no_network(*a, **k):
        raise AssertionError("the dry run on a catalogue must not touch the network")

    monkeypatch.setattr(sl, "http_open", no_network)
    assert sl.main(["dry-run", "--catalog", str(path), "--now", "2026-12-02T12:00"]) == 0
    out = capsys.readouterr().out
    assert "Nothing was written to the player" in out and "Daily Mix 1" in out
    assert not (tmp_path / "cache").exists()
