"""Artist photos: the Wikidata/Commons finder and the artist base's keys, against fakes.
No network."""

import json
import sqlite3
import urllib.parse

import hap_artists as ha
import pytest

JPEG = b"\xff\xd8\xff\xe0" + b"x" * 40
PNG = b"\x89PNG\r\n\x1a\n" + b"y" * 20


def catalogue(path):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE FT000A (PROP3601 INTEGER PRIMARY KEY, PROP7055 TEXT)")
    db.executemany(
        "INSERT INTO FT000A VALUES (?, ?)",
        [(1, "Air"), (2, "Air"), (3, "Björk"), (4, "Various Artists"), (5, ""), (6, "Nobody")],
    )
    db.commit()
    db.close()
    return path


def test_album_artists_most_albums_first_without_compilations(tmp_path):
    assert ha.album_artists(catalogue(tmp_path / "c.db")) == [
        ("Air", 2),
        ("Björk", 1),
        ("Nobody", 1),
    ]


class FakeWeb:
    def __init__(self):
        self.calls = []

    def __call__(self, url, data=None, accept=""):
        self.calls.append(url)
        if url == ha.SPARQL_URL:
            query = urllib.parse.parse_qs(data.decode())["query"][0]
            rows = []
            if '"Air"' in query:
                for item, img, links in (
                    ("Q1", "Air_band.jpg", "40"),
                    ("Q2", "Air_other.jpg", "2"),
                ):
                    rows.append(
                        {
                            "name": {"value": "Air"},
                            "item": {"value": "http://www.wikidata.org/entity/" + item},
                            "img": {
                                "value": "http://commons.wikimedia.org/wiki/Special:FilePath/" + img
                            },
                            "links": {"value": links},
                        }
                    )
            return json.dumps({"results": {"bindings": rows}}).encode()
        if url.startswith(ha.COMMONS_API):
            return json.dumps(
                {
                    "query": {
                        "pages": {
                            "1": {
                                "title": "File:Air band.jpg",
                                "imageinfo": [
                                    {
                                        "thumburl": "https://upload.wikimedia.org/x/120px-Air_band.jpg",
                                        "descriptionurl": "https://commons.wikimedia.org/wiki/File:Air_band.jpg",
                                        "extmetadata": {
                                            "Artist": {"value": "<a href='x'>Jane</a> Doe"},
                                            "LicenseShortName": {"value": "CC BY 2.0"},
                                        },
                                    }
                                ],
                            }
                        }
                    }
                }
            ).encode()
        if url.startswith("https://upload.wikimedia.org/"):
            return JPEG
        raise AssertionError(url)


def test_the_finder_picks_the_best_known_namesake_and_its_credit(tmp_path):
    web = FakeWeb()
    finder = ha.PhotoFinder(tmp_path, web, now=lambda: 1000.0)
    found = finder.find(["Air", "Nobody"])
    assert list(found) == ["Air"]
    air = found["Air"]
    assert (air.item, air.file, air.author, air.license) == (
        "Q1",
        "Air band.jpg",
        "Jane Doe",
        "CC BY 2.0",
    )
    assert finder.thumbnail(air) == JPEG
    calls = len(web.calls)
    again = ha.PhotoFinder(tmp_path, web, now=lambda: 2000.0)
    assert list(again.find(["Air", "Nobody"])) == ["Air"] and again.thumbnail(air) == JPEG
    assert len(web.calls) == calls, "answers and thumbnails come from the cache"
    later = ha.PhotoFinder(tmp_path, web, now=lambda: 1000.0 + ha.NEGATIVE_TTL_SEC + 1)
    later.find(["Nobody"])
    assert web.calls[calls:] == [ha.SPARQL_URL], "a name without a photo is asked again later"


def test_thumbnails_only_from_wikimedia(tmp_path):
    finder = ha.PhotoFinder(tmp_path, FakeWeb())
    with pytest.raises(ha.PhotoError):
        finder.thumbnail(ha.Found("X", "x.jpg", thumb_url="https://evil.example/x.jpg"))


# The artist base's key and shard: the apps compute the same (Swift, Kotlin,
# JavaScript); these vectors are copied into their own tests.
KEY_VECTORS = [
    ("Björk", "bjork", "07"),
    ("Angus & Julia Stone", "angusjuliastone", "51"),
    ("Bob Marley", "bobmarley", "34"),
    ("Alèmayèhu Eshèté", "alemayehueshete", "bb"),
    ("AC/DC", "acdc", None),
]


def test_artist_base_keys_and_shards():
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(ha.__file__).parent / "artistbase"))
    import build_base

    for name, key, xx in KEY_VECTORS:
        assert build_base.artist_key(name) == key
        if xx:
            assert build_base.shard(key) == xx
