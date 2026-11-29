"""Tests for the Spotify list -> HAP favourites tool.

Matching is pure and tested on hand-written catalogue entries, including the
false friends a real 870-song run turned up ("Sunny", "Hermit Part III").
Writing is tested with the two player calls replaced, so no device is needed.
"""

import json
import sqlite3

import pytest
import spotify_to_favorites as s2f

import hap_library


def track(tid, title, artist, album="", filename="", duration=200, fav="normal"):
    return {
        "trackid": tid,
        "name": title,
        "artist": {"name": artist},
        "album": {"name": album, "album_artist": {"name": ""}},
        "filename": filename,
        "duration": duration,
        "codec": {"codec_type": "flac", "sample_rate": 44100, "bit_width": 16},
        "favorite_type": fav,
    }


def song(title, artists, duration=200):
    return {"title": title, "artists": list(artists), "album": "", "duration": duration}


def verdict(song_, tracks):
    idx = s2f.build_index(tracks)
    v, t, _ = s2f.match(song_, idx, s2f.word_index(idx))
    return v, (t or {}).get("trackid")


# ---------- cleaning ----------


@pytest.mark.parametrize(
    ("raw", "clean"),
    [
        ("Here Comes The Sun - Remastered 2009", "here comes the sun"),
        ("Bone (feat. X)", "bone"),
        ("Wish You Were Here [Live]", "wish you were here"),
        ("Dvořák: Symphony No. 9 - II. Largo", "dvorak symphony no 9 ii largo"),
        ("Song (Part 2)", "song part 2"),
        ("Je reviens de loin - Remasterisé en 2002", "je reviens de loin"),
    ],
)
def test_clean_title_drops_only_the_noise(raw, clean):
    assert s2f.clean_title(raw) == clean


# ---------- matching ----------


def test_same_title_and_artist_is_sure():
    tracks = [track(1, "Here Comes the Sun", "The Beatles")]
    assert verdict(song("Here Comes The Sun - Remastered 2009", ["Beatles"]), tracks) == ("sure", 1)


def test_artist_found_in_the_file_name_only():
    tracks = [track(3, "Bone", "Various Artists", filename="01 - Map Of Africa -  Bone.flac")]
    assert verdict(song("Bone", ["Map Of Africa"]), tracks) == ("sure", 3)


def test_near_spelling_of_the_artist_is_tolerated():
    tracks = [track(2, "Ninaman", "Johnny Osbourne")]
    assert verdict(song("Ninaman", ["Johhny Osbourne"]), tracks) == ("sure", 2)


def test_partial_artist_name_is_tolerated():
    tracks = [track(4, "Disco Devil", "Lee Perry")]
    assert verdict(song("Disco Devil", ['Lee "Scratch" Perry']), tracks) == ("sure", 4)


def test_near_title_with_the_artist_is_likely():
    tracks = [track(5, "Last picture show", "Heavyshift")]
    assert (
        verdict(song("The Last Picture Show - 2022 Remaster", ["Heavy Shift"]), tracks)[0]
        == "likely"
    )


def test_best_copy_wins_among_duplicates():
    tracks = [
        track(10, "Teardrop", "Various", duration=330),
        track(11, "Teardrop", "Massive Attack", duration=331),
    ]
    assert verdict(song("Teardrop", ["Massive Attack"], 330), tracks) == ("sure", 11)


def test_one_word_title_by_someone_else_is_not_a_match():
    # Real false friend: "Sunny" (Booker T.) found inside "Mama's little sunny boy".
    tracks = [track(20, "Mama's little sunny boy", "Earl McDonald's Original Louisville Jug Band")]
    assert verdict(song("Sunny", ["Booker T. & the M.G.'s"]), tracks)[0] == "missing"


def test_generic_one_word_title_needs_the_artist_even_at_equal_duration():
    tracks = [track(21, "Intro", "Tristan de Liege", duration=152)]
    assert verdict(song("Intro", ["GODTET"], 152), tracks)[0] == "missing"


def test_another_part_number_is_another_track():
    tracks = [track(22, "Hermit part ii", "Robohands")]
    assert verdict(song("Hermit Part III", ["Robohands"]), tracks)[0] == "missing"


def test_long_title_same_duration_other_artist_tag_is_likely():
    tracks = [track(23, "No woman (dub)", "Bob Marley", duration=184)]
    assert verdict(song("No Woman (Dub)", ["The Wailers"], 184), tracks) == ("likely", 23)


def test_absent_song_is_missing():
    assert verdict(song("Nope", ["Nobody"]), [track(1, "Something", "Else")]) == ("missing", None)


# ---------- reading the Spotify list ----------


def test_reads_an_exportify_csv(tmp_path):
    f = tmp_path / "liked.csv"
    f.write_bytes(
        b'"Track Name","Artist Name(s)","Album Name","Duration (ms)"\n'
        b'"Malcolm X","Inna De Yard, Winston McAnuff","Inna de Yard","263000"\n'
    )
    assert s2f.read_spotify(f) == [
        {
            "title": "Malcolm X",
            "artists": ["Inna De Yard", "Winston McAnuff"],
            "album": "Inna de Yard",
            "duration": 263.0,
        }
    ]


def test_reads_the_web_player_text_format(tmp_path):
    f = tmp_path / "liked.txt"
    f.write_bytes("1 ¦ Malcolm X ¦ Inna De Yard|Winston McAnuff ¦ Inna de Yard ¦ 4:23\n".encode())
    assert s2f.read_spotify(f)[0] == {
        "title": "Malcolm X",
        "artists": ["Inna De Yard", "Winston McAnuff"],
        "album": "Inna de Yard",
        "duration": 263,
    }


def test_reads_json(tmp_path):
    f = tmp_path / "liked.json"
    f.write_bytes(
        json.dumps(
            [{"title": "Bone", "artists": ["Map Of Africa"], "duration_ms": 229000}]
        ).encode()
    )
    assert s2f.read_spotify(f)[0]["duration"] == 229


# ---------- the catalogue copy ----------


def test_tracks_from_a_catalogue_copy(tmp_path):
    db_path = tmp_path / "hdd_browse.db"
    db = sqlite3.connect(db_path)
    db.executescript(
        """
        CREATE TABLE FT0002 (PROP3601, PROP7020, PROP7007, PROP3047, PROP304B, PROP3048, PROP10DE,
                             PROP7052, PROPB2BB);
        CREATE TABLE FT5202 (PROP3601, PROP7020);
        CREATE TABLE FT000A (PROP3601, PROP7020, PROP7055);
        INSERT INTO FT0002 VALUES (184420, 'Bone', '01 - Map Of Africa -  Bone.flac',
                                   223, 49, 44100, 16, 7, 9);
        INSERT INTO FT5202 VALUES (7, 'Map Of Africa');
        INSERT INTO FT000A VALUES (9, 'La boite en carton 17', 'Various Artists');
        """
    )
    db.commit()
    db.close()
    (t,) = s2f.tracks_from_catalog(str(db_path))
    assert t["trackid"] == 184420
    assert t["artist"]["name"] == "Map Of Africa"
    assert t["album"]["album_artist"]["name"] == "Various Artists"
    assert t["codec"]["codec_type"] == "flac"


# ---------- writing, with the player replaced ----------


@pytest.fixture
def fake_player(monkeypatch, tmp_path):
    state = {"writes": []}
    monkeypatch.setattr(s2f, "USER_CACHE_DIR", tmp_path / "cache")
    monkeypatch.setattr(
        hap_library.Library,
        "set_favorite",
        lambda self, tid, kind="favorite": state["writes"].append((tid, kind)),
    )
    monkeypatch.setattr(
        hap_library.Library,
        "favorites",
        lambda self, offset=0, limit=200: hap_library.Page(items=[{"trackid": 2}]),
    )
    harvest = {
        "tracks": [track(1, "Teardrop", "Massive Attack"), track(2, "So What", "Miles Davis")]
    }
    monkeypatch.setattr(s2f, "load_harvest", lambda host: harvest)
    liked = tmp_path / "liked.txt"
    liked.write_bytes(
        "1 ¦ Teardrop ¦ Massive Attack ¦ Mezzanine ¦ 3:20\n"
        "2 ¦ So What ¦ Miles Davis ¦ Kind of Blue ¦ 9:22\n"
        "3 ¦ Absent ¦ Nobody ¦ X ¦ 1:00\n".encode()
    )
    return state, liked, tmp_path / "cache"


def test_dry_run_writes_nothing(fake_player):
    state, liked, cache = fake_player
    assert s2f.main(["10.0.0.9", str(liked)]) == 0
    assert state["writes"] == []
    assert list(cache.glob("spotify-match-*.csv"))


def test_apply_marks_skips_existing_and_journals(fake_player):
    state, liked, cache = fake_player
    harvest_fav = s2f.load_harvest("x")["tracks"][1]
    harvest_fav["favorite_type"] = "favorite"
    assert s2f.main(["10.0.0.9", str(liked), "--apply"]) == 0
    assert state["writes"] == [(1, "favorite")]
    (journal,) = cache.glob("spotify-favorites-journal-*.json")
    assert json.loads(journal.read_bytes())["marked"] == [1]

    state["writes"].clear()
    assert s2f.main(["10.0.0.9", "--undo", str(journal)]) == 0
    assert state["writes"] == [(1, "normal")]


# ---------- cases found by a song-by-song review of a real run (2026-11-29) ----------


def test_slash_version_suffix_is_noise():
    tracks = [track(30, "Valley of the jehosaphat / version", "Max Romeo", duration=302)]
    assert verdict(song("Valley Of Jehosaphat - Version", ["Max Romeo"], 302), tracks) == (
        "likely",
        30,
    )


def test_compilation_title_with_the_artist_in_front():
    tracks = [
        track(31, "Piero Umiliani - Cinque Bambole (Vers.Coro)", "Nouvelle Vague", duration=208)
    ]
    # The artist is only in the title here: "likely" (same title, same length).
    assert verdict(song("Cinque bambole - Versione coro", ["Piero Umiliani"], 210), tracks) == (
        "likely",
        31,
    )


def test_the_name_in_brackets_is_the_track():
    tracks = [track(32, "Ballade", "Philippe Sarde", duration=72)]
    assert verdict(song("Hellé (Ballade)", ["Philippe Sarde"], 72), tracks) == ("likely", 32)


def test_one_word_title_that_starts_the_other_same_artist_close_length():
    tracks = [track(33, "Kaira", "Balla et ses Balladins", duration=290)]
    assert verdict(song("Kaira 1970", ["Balla Et Ses Balladins"], 271), tracks) == ("likely", 33)


def test_one_word_prefix_at_another_length_is_another_track():
    tracks = [track(34, "Nostalgia dell'isola", "Piero Umiliani", duration=95)]
    assert (
        verdict(song("Nostalgia - Rhythm Version", ["Piero Umiliani"], 208), tracks)[0] == "missing"
    )


def test_prefix_that_only_drops_a_part_number_is_another_track():
    tracks = [track(35, "Hermit", "Robohands", duration=250)]
    assert verdict(song("Hermit Part III", ["Robohands"], 245), tracks)[0] == "missing"
