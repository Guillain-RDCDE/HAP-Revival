"""The looking half of the covers: reading tags with the standard library, matching an
album on MusicBrainz, the polite HTTP, and the audit that lists albums without a cover.

No network here: every HTTP answer comes from a fake, and the clock is fake too,
so the one-request-per-second rule is checked without waiting."""

import io
import itertools
import json
import struct
from urllib.error import HTTPError, URLError

import pytest

import hap_covers as hc

JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 64


# ---------- building audio files ----------


def _flac(artist="", album="", album_artist="", picture=False) -> bytes:
    comments = [f"{k}={v}".encode() for k, v in (("ARTIST", artist), ("ALBUM", album)) if v]
    if album_artist:
        comments.append(f"ALBUMARTIST={album_artist}".encode())
    vendor = b"test"
    body = struct.pack("<I", len(vendor)) + vendor + struct.pack("<I", len(comments))
    body += b"".join(struct.pack("<I", len(c)) + c for c in comments)
    streaminfo = b"\x00" + (34).to_bytes(3, "big") + b"\x00" * 34
    blocks = [(4, body)] + ([(6, b"\x00" * 200)] if picture else [])
    out = b"fLaC" + streaminfo
    for i, (kind, data) in enumerate(blocks):
        last = 0x80 if i == len(blocks) - 1 else 0
        out += bytes([last | kind]) + len(data).to_bytes(3, "big") + data
    return out + b"\xff\xf8" + b"\x00" * 100  # a frame header, then "audio"


def _syncsafe(n: int) -> bytes:
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def _id3(frames: dict, version=3, picture=False) -> bytes:
    body = b""
    for fid, text in frames.items():
        data = b"\x03" + text.encode("utf-8")
        size = _syncsafe(len(data)) if version == 4 else len(data).to_bytes(4, "big")
        body += fid.encode() + size + b"\x00\x00" + data
    if picture:
        data = b"\x00image/jpeg\x00\x03\x00" + JPEG
        size = _syncsafe(len(data)) if version == 4 else len(data).to_bytes(4, "big")
        body += b"APIC" + size + b"\x00\x00" + data
    body += b"\x00" * 32  # padding
    return b"ID3" + bytes([version, 0, 0]) + _syncsafe(len(body)) + body


def _id3v1(artist, album) -> bytes:
    return (
        b"TAG"
        + b"title".ljust(30, b"\0")
        + artist.encode().ljust(30, b"\0")
        + (album.encode().ljust(30, b"\0"))
        + b"\0" * 35
    )


def _atom(kind: bytes, payload: bytes) -> bytes:
    return (8 + len(payload)).to_bytes(4, "big") + kind + payload


def _m4a(artist, album, picture=False) -> bytes:
    def item(kind, text):
        return _atom(kind, _atom(b"data", b"\x00\x00\x00\x01\x00\x00\x00\x00" + text.encode()))

    items = item(b"\xa9ART", artist) + item(b"\xa9alb", album)
    if picture:
        items += _atom(b"covr", _atom(b"data", b"\x00\x00\x00\x0d\x00\x00\x00\x00" + JPEG))
    meta = _atom(
        b"meta", b"\x00\x00\x00\x00" + _atom(b"hdlr", b"\x00" * 25) + _atom(b"ilst", items)
    )
    return (
        _atom(b"ftyp", b"M4A \x00\x00\x00\x00")
        + _atom(b"mdat", b"\x00" * 50)
        + (_atom(b"moov", _atom(b"udta", meta)))
    )


def _tags(data: bytes, name: str) -> hc.Tags:
    return hc.read_tags(io.BytesIO(data), name, len(data))


# ---------- tags ----------


def test_flac_tags_and_embedded_picture():
    t = _tags(_flac("Portishead", "Dummy", picture=True), "a.flac")
    assert (t.artist, t.album, t.picture) == ("Portishead", "Dummy", True)
    assert not _tags(_flac("Portishead", "Dummy"), "a.flac").picture


def test_mp3_id3v23_v24_and_v1():
    t = _tags(_id3({"TPE1": "Björk", "TPE2": "Björk", "TALB": "Post"}, 3, picture=True), "a.mp3")
    assert (t.artist, t.album_artist, t.album, t.picture) == ("Björk", "Björk", "Post", True)
    t = _tags(_id3({"TPE1": "Air", "TALB": "Moon Safari"}, 4), "a.mp3")
    assert (t.artist, t.album, t.picture) == ("Air", "Moon Safari", False)
    t = _tags(b"\xff\xfb" + b"\x00" * 400 + _id3v1("Air", "Talkie Walkie"), "a.mp3")
    assert (t.artist, t.album) == ("Air", "Talkie Walkie")


def test_m4a_tags_and_covr():
    t = _tags(_m4a("Daft Punk", "Discovery", picture=True), "a.m4a")
    assert (t.artist, t.album, t.picture) == ("Daft Punk", "Discovery", True)
    assert not _tags(_m4a("Daft Punk", "Discovery"), "a.m4a").picture


def test_unreadable_files_give_empty_tags(tmp_path):
    assert _tags(b"garbage", "a.flac") == hc.Tags()
    assert _tags(b"ID3\x03\x00\x00\x7f\x7f\x7f\x7f", "a.mp3") == hc.Tags()
    assert _tags(b"\x00" * 10, "a.wma") == hc.Tags()
    assert hc.read_file_tags(str(tmp_path / "missing.flac")) == hc.Tags()


def test_smb_reader_reads_a_remote_file_in_blocks():
    data = _flac("Portishead", "Dummy")

    class Conn:
        calls = 0

        def retrieveFileFromOffset(self, share, path, fp, offset, max_length):
            Conn.calls += 1
            assert (share, path) == ("HAP_Internal", "/A/B/01.flac")
            fp.write(data[offset : offset + max_length])

    r = hc.SmbReader(Conn(), "HAP_Internal", "/A/B/01.flac", len(data))
    assert hc.read_tags(r, "01.flac", len(data)).album == "Dummy"
    assert Conn.calls == 1, "a tag header fits in one 64 KB block"


# ---------- names ----------


def test_norm_ignores_case_accents_punctuation_and_the():
    assert hc.norm("The Beatles") == hc.norm("beatles")
    assert hc.norm("Sigur Rós") == hc.norm("sigur ros")
    assert hc.norm("Simon & Garfunkel") == hc.norm("Simon and Garfunkel")
    assert hc.norm("Sgt. Pepper's Lonely Hearts Club Band") == hc.norm(
        "Sgt Pepper’s Lonely Hearts Club Band"
    )


def test_clean_album_drops_edition_notes_only():
    assert hc.clean_album("Dummy (2011 Remaster)") == "Dummy"
    assert hc.clean_album("OK Computer [Deluxe Edition]") == "OK Computer"
    assert hc.clean_album("Rumours - 2004 Remaster") == "Rumours"
    assert hc.clean_album("Dummy [1994]") == "Dummy"
    assert hc.clean_album("Fearless (Taylor's Version)") == "Fearless (Taylor's Version)"
    assert hc.clean_album("Alive (Live)") == "Alive (Live)"


def test_folder_names_skip_years_and_disc_folders():
    assert hc.folder_names("Portishead/Dummy (1994)") == ("Portishead", "Dummy")
    assert hc.folder_names("Portishead/1994 - Dummy") == ("Portishead", "Dummy")
    assert hc.folder_names("Pink Floyd/The Wall/CD2") == ("Pink Floyd", "The Wall")
    assert hc.folder_names("Loose") == ("", "Loose")


def test_album_identity_prefers_tags_and_refuses_to_guess_a_compilation():
    tags = [hc.Tags("A", "", "X"), hc.Tags("A", "", "X")]
    assert hc.album_identity(tags, "f/g")[:2] == ("A", "X")
    mixed = [hc.Tags("A", "", "Hits"), hc.Tags("B", "", "Hits")]
    assert hc.album_identity(mixed, "Hits") == hc.AlbumInfo("", "Hits", False, "tags+folders")
    assert hc.album_identity([], "Air/Moon Safari").artist == "Air"


# ---------- matching ----------


def _group(gid, title, artist, kind="Album"):
    return {
        "id": gid,
        "title": title,
        "primary-type": kind,
        "artist-credit": [{"name": artist, "artist": {"name": artist}}],
    }


def test_choose_group_accepts_a_close_match_only():
    groups = [_group("rg-1", "Dummy", "Portishead"), _group("rg-2", "Dummy", "Other Band")]
    assert hc.choose_group("PORTISHEAD", "Dummy (Remastered)", groups)[:2] == (
        "match",
        groups[0],
    )
    status, group, detail = hc.choose_group("Portishead", "Dumy", groups)
    assert (status, group) == ("uncertain", groups[0]) and detail == "Portishead — Dummy"
    assert hc.choose_group("Massive Attack", "Mezzanine", groups) == ("no_match", None, "")


def test_choose_group_prefers_the_album_and_refuses_two():
    single = _group("rg-s", "Dummy", "Portishead", "Single")
    album = _group("rg-a", "Dummy", "Portishead")
    assert hc.choose_group("Portishead", "Dummy", [single, album])[1] is album
    two = [_group("w1", "Weezer", "Weezer"), _group("w2", "Weezer", "Weezer")]
    assert hc.choose_group("Weezer", "Weezer", two) == ("uncertain", two[0], "")


def test_front_image_url_keeps_to_the_archive():
    index = {
        "images": [{"front": True, "thumbnails": {"500": "http://coverartarchive.org/x-500.jpg"}}]
    }
    assert hc.front_image_url(index) == "https://coverartarchive.org/x-500.jpg"
    evil = {"images": [{"front": True, "thumbnails": {"500": "http://evil.example/x.jpg"}}]}
    assert hc.front_image_url(evil) is None
    assert hc.front_image_url({"images": [{"front": False, "thumbnails": {"500": "x"}}]}) is None


# ---------- the network, faked ----------


class FakeNet:
    """MusicBrainz and the archive, with a clock that only moves when slept."""

    def __init__(self, groups=None, index=None, image=JPEG):
        self.groups = [_group("rg-1", "Dummy", "Portishead")] if groups is None else groups
        self.index = index or {
            "images": [
                {"front": True, "thumbnails": {"500": "http://coverartarchive.org/r/1-500.jpg"}}
            ]
        }
        self.image = image
        self.calls: list[tuple[float, str]] = []
        self.t = 0.0
        self.error: Exception | None = None

    def clock(self):
        return self.t

    def sleep(self, s):
        self.t += s

    def fetch(self, url, accept):
        self.calls.append((self.t, url))
        self.t += 0.25  # a fast network
        if self.error is not None:
            raise self.error
        if url.startswith(hc.MB_SEARCH_URL):
            return json.dumps({"release-groups": self.groups}).encode()
        if url.startswith("https://coverartarchive.org/release-group/"):
            if self.index == "404":
                raise hc.NotFound(url)
            return json.dumps(self.index).encode()
        return self.image

    def finder(self, tmp_path):
        return hc.CoverFinder(tmp_path / "cache", self.fetch, self.clock, self.sleep, lambda: 1e9)


def _album(tmp_path, data=None, name="01.flac", rel="Portishead/Dummy (1994)"):
    folder = tmp_path / "music" / rel
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(_flac("Portishead", "Dummy") if data is None else data)
    return folder


def _folders(tmp_path, remote=None):
    root = tmp_path / "music"
    local = [
        (p.relative_to(root).as_posix(), str(p)) for p in sorted(root.rglob("*")) if p.is_file()
    ]
    return hc.album_folders("HAP_Internal", local, remote or {})


# ---------- the audit ----------


def test_audit_counts_the_albums_with_a_cover_and_lists_the_others(tmp_path):
    for i in range(5):
        _album(tmp_path, _flac(f"Band {i}", f"Record {i}", picture=True), rel=f"Band {i}/Record")
    _album(tmp_path)  # Portishead / Dummy, no picture
    _album(tmp_path, _flac("Air", "Moon Safari"), rel="Air/Moon Safari")
    _album(tmp_path, b"RIFF", name="01.wav", rel="Old/Tapes")
    net = FakeNet()
    net.groups = [_group("rg-1", "Dummy", "Portishead"), _group("rg-2", "Moon Safar", "Air")]
    albums = _folders(tmp_path)
    missing = hc.audit(albums, net.finder(tmp_path))
    n = hc.counts(albums, missing)
    assert (n["albums"], n["have"], n["missing"]) == (8, 5, 3)
    by = {a.rel: a for a in missing}
    dummy = by["Portishead/Dummy (1994)"]
    assert (
        dummy.status == "found" and dummy.ticked_by_default and dummy.found == "Portishead — Dummy"
    )
    air = by["Air/Moon Safari"]
    assert air.status == "uncertain" and air.applicable and not air.ticked_by_default
    assert by["Old/Tapes"].status == "unsupported" and by["Old/Tapes"].detail == ".wav"
    assert hc.describe(by["Old/Tapes"]) == "format not supported (.wav)"
    assert sum("musicbrainz.org" in url for _, url in net.calls) == 2, "only the missing ones"


def test_mismatch_is_not_found_and_not_applicable(tmp_path):
    _album(tmp_path)
    net = FakeNet(groups=[_group("rg-9", "Dummy", "A Tribute Band")])
    [a] = hc.audit(_folders(tmp_path), net.finder(tmp_path))
    assert a.status == "not_found" and not a.applicable
    assert len(net.calls) == 1, "no cover is asked for an album that did not match"


def test_no_art_in_the_archive(tmp_path):
    _album(tmp_path)
    [a] = hc.audit(_folders(tmp_path), FakeNet(index="404").finder(tmp_path))
    assert (a.status, a.detail) == ("not_found", "no_art") and not a.applicable
    assert "has no cover" in hc.describe(a)


def test_player_only_album_is_read_over_the_share(tmp_path):
    data = _flac("Portishead", "Dummy")
    remote = {"Portishead/Dummy/01.flac": len(data), "Portishead/Dummy/02.flac": len(data)}
    albums = hc.album_folders("HAP_Internal", [], remote)
    read = []

    def read_remote(rel, size):
        read.append(rel)
        return hc.read_tags(io.BytesIO(data), rel, size)

    [a] = hc.audit(albums, FakeNet().finder(tmp_path), read_remote)
    assert a.status == "found" and a.artist == "Portishead" and read


def test_embedded_on_the_player_counts_as_a_cover(tmp_path):
    _album(tmp_path)
    remote = {"Portishead/Dummy (1994)/01.flac": 999}
    albums = _folders(tmp_path, remote)
    missing = hc.audit(albums, FakeNet().finder(tmp_path), None, lambda rel, size: size == 999)
    assert missing == [] and albums[0].status == "has_art"


def test_offline_is_graceful_and_said_once(tmp_path, monkeypatch):
    _album(tmp_path, rel="Portishead/Dummy")
    _album(tmp_path, _flac("Air", "Moon Safari"), rel="Air/Moon Safari")

    def no_network(req, timeout):
        raise URLError("Name or service not known")

    monkeypatch.setattr(hc, "http_open", no_network)
    events = []
    finder = hc.CoverFinder(tmp_path / "cache", clock=lambda: 0.0, sleep=lambda s: None)
    missing = hc.audit(_folders(tmp_path), finder, on_event=lambda k, **d: events.append(k))
    assert [a.status for a in missing] == ["offline", "offline"]
    assert events.count("covers_offline") == 1 and finder.offline
    assert finder.entries == {}, "an offline run caches nothing"


def test_no_info_when_neither_tags_nor_folders_say(tmp_path):
    _album(tmp_path, _flac(), name="01.flac", rel="Loose")
    [a] = hc.audit(_folders(tmp_path), FakeNet().finder(tmp_path))
    assert a.status == "no_info"


def test_tracks_at_the_root_have_no_album(tmp_path):
    assert hc.album_folders("HAP_Internal", [("01.flac", "/x/01.flac")], {"02.mp3": 3}) == []


def test_cache_answers_the_second_audit(tmp_path):
    _album(tmp_path)
    net = FakeNet()
    hc.audit(_folders(tmp_path), net.finder(tmp_path))
    first = len(net.calls)
    assert first == 2  # search, archive index (the image waits for Apply)
    net.error = AssertionError("the second run must not touch the network")
    [a] = hc.audit(_folders(tmp_path), net.finder(tmp_path))
    assert a.status == "found" and len(net.calls) == first


def test_a_busy_service_backs_off_then_skips_the_album(tmp_path):
    _album(tmp_path)
    net = FakeNet()
    net.error = hc.Transient("HTTP 503 from musicbrainz.org", throttled=True)
    [a] = hc.audit(_folders(tmp_path), net.finder(tmp_path))
    assert a.status == "error" and "503" in a.detail
    times = [t for t, _ in net.calls]
    assert len(times) == 4  # the first try, then after 2, 5 and 10 seconds
    gaps = [b - a for a, b in itertools.pairwise(times)]
    assert gaps[0] >= 2 and gaps[1] >= 5 and gaps[2] >= 10


def test_retry_after_is_honoured(tmp_path):
    net = FakeNet()
    calls = []

    def fetch(url, accept):
        calls.append(net.t)
        if len(calls) == 1:
            raise hc.Transient("HTTP 503", throttled=True, retry_after=30)
        return net.fetch(url, accept)

    finder = hc.CoverFinder(tmp_path / "c", fetch, net.clock, net.sleep, lambda: 1e9)
    assert finder.lookup("Portishead", "Dummy").status == "match"
    assert calls[1] - calls[0] >= 30


def test_an_ordinary_error_is_not_retried(tmp_path):
    net = FakeNet()
    net.error = hc.Transient("HTTP 500 from musicbrainz.org")
    with pytest.raises(hc.Transient):
        net.finder(tmp_path).lookup("Portishead", "Dummy")
    assert len(net.calls) == 1


def test_the_image_must_be_a_jpeg(tmp_path):
    net = FakeNet(image=b"<html>")
    finder = net.finder(tmp_path)
    look = finder.lookup("Portishead", "Dummy")
    with pytest.raises(hc.Transient, match="JPEG"):
        finder.image(look)
    good = FakeNet().finder(tmp_path / "2")
    look = good.lookup("Portishead", "Dummy")
    assert good.image(look) == JPEG and good.image_path(look).read_bytes() == JPEG


def test_rate_limit_one_request_per_second_per_host(tmp_path):
    net = FakeNet()
    finder = net.finder(tmp_path)
    for album in ("Dummy", "Portishead", "Third"):
        net.groups = [_group(f"rg-{album}", album, "Portishead")]
        finder.lookup("Portishead", album)
    mb = [t for t, url in net.calls if "musicbrainz.org" in url]
    caa = [t for t, url in net.calls if "coverartarchive.org" in url]
    assert len(mb) == 3 and len(caa) == 3
    for times in (mb, caa):
        assert all(b - a >= hc.MIN_INTERVAL_SEC for a, b in itertools.pairwise(times))


def test_requests_carry_the_user_agent_and_a_timeout(monkeypatch):
    seen = {}

    class Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_open(req, timeout):
        seen["ua"], seen["timeout"], seen["url"] = (
            req.get_header("User-agent"),
            timeout,
            req.full_url,
        )
        return Resp(b"{}")

    monkeypatch.setattr(hc, "http_open", fake_open)
    assert hc.http_get(hc.search_url("Portishead", "Dummy"), "application/json") == b"{}"
    assert (
        seen["ua"].startswith("HAP-Revival/")
        and "github.com/Guillain-RDCDE/HAP-Revival" in seen["ua"]
    )
    assert "@" not in seen["ua"], "no personal address in the User-Agent"
    assert seen["timeout"] == hc.TIMEOUT_SEC
    assert "releasegroup%3A%22Dummy%22" in seen["url"] and "fmt=json" in seen["url"]


def test_http_errors_are_sorted(monkeypatch):
    def answer(code, headers=None):
        def fake_open(req, timeout):
            raise HTTPError(req.full_url, code, "x", headers or {}, None)

        return fake_open

    monkeypatch.setattr(hc, "http_open", answer(404))
    with pytest.raises(hc.NotFound):
        hc.http_get("https://musicbrainz.org/x", "application/json")
    monkeypatch.setattr(hc, "http_open", answer(503, {"Retry-After": "7"}))
    with pytest.raises(hc.Transient) as busy:
        hc.http_get("https://musicbrainz.org/x", "application/json")
    assert busy.value.throttled and busy.value.retry_after == 7
    monkeypatch.setattr(hc, "http_open", answer(500))
    with pytest.raises(hc.Transient) as broken:
        hc.http_get("https://musicbrainz.org/x", "application/json")
    assert not broken.value.throttled


def test_negative_answers_expire(tmp_path):
    net = FakeNet(groups=[])
    finder = net.finder(tmp_path)
    assert finder.lookup("Portishead", "Dummy").status == "no_match"
    finder.save()
    later = hc.CoverFinder(
        tmp_path / "cache", net.fetch, net.clock, net.sleep, lambda: 1e9 + hc.NEGATIVE_TTL_SEC + 1
    )
    later.lookup("Portishead", "Dummy")
    assert len(net.calls) == 2, "a 'no match' is asked again after 30 days"


def test_dsf_wav_and_aiff_carry_id3():
    tag = _id3({"TPE1": "Miles Davis", "TALB": "Kind of Blue"}, 3, picture=True)
    dsf = b"DSD " + (28).to_bytes(8, "little") + (0).to_bytes(8, "little")
    dsf += (28 + 52 + 12).to_bytes(8, "little") + b"fmt " + b"\x00" * 48 + b"data" + b"\x00" * 8
    t = _tags(dsf + tag, "a.dsf")
    assert (t.artist, t.album, t.picture) == ("Miles Davis", "Kind of Blue", True)
    chunk = b"id3 " + len(tag).to_bytes(4, "little") + tag
    wav = b"RIFF" + (4 + 8 + 4 + len(chunk)).to_bytes(4, "little") + b"WAVE"
    wav += b"data" + (4).to_bytes(4, "little") + b"\x00" * 4 + chunk
    assert _tags(wav, "a.wav").album == "Kind of Blue"
    chunk = b"ID3 " + len(tag).to_bytes(4, "big") + tag
    aiff = b"FORM" + (4 + len(chunk)).to_bytes(4, "big") + b"AIFF" + chunk
    assert _tags(aiff, "a.aiff").artist == "Miles Davis"
