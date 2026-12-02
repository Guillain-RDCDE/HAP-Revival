"""Writing a cover into music files: every supported format round-trips with its sound
byte for byte unchanged, the unsupported ones are refused, and a write that would
change the sound is caught before it replaces anything."""

import struct

import pytest
from test_hap_covers import JPEG, _flac, _id3

import hap_covers as hc
import hap_embed as he

#: A JPEG with a real SOF0 marker: 500 x 400, 3 components of 8 bits.
SOF_JPEG = b"\xff\xd8" + b"\xff\xc0\x00\x11\x08\x01\x90\x01\xf4\x03" + b"\x00" * 9 + b"\xff\xd9"


def _write(tmp_path, name, data):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def _embed(tmp_path, name, data, jpeg=JPEG):
    src = _write(tmp_path, name, data)
    dst = tmp_path / ("out-" + name)
    he.embed_file(str(src), str(dst), jpeg)
    return src, dst


def test_jpeg_size_reads_the_sof_marker():
    assert he.jpeg_size(SOF_JPEG) == (500, 400, 24)
    assert he.jpeg_size(JPEG) == (0, 0, 0)


# ---------- FLAC ----------


def test_flac_gets_a_front_cover_block_and_keeps_its_audio(tmp_path):
    src, dst = _embed(tmp_path, "a.flac", _flac("Portishead", "Dummy"), SOF_JPEG)
    tags = hc.read_file_tags(str(dst))
    assert (tags.artist, tags.album, tags.picture) == ("Portishead", "Dummy", True)
    with open(src, "rb") as f:
        old_blocks, old_audio = he._flac_layout(f)
    with open(dst, "rb") as f:
        new_blocks, new_audio = he._flac_layout(f)
    assert new_blocks[0] == old_blocks[0], "STREAMINFO (and its MD5) unchanged"
    assert src.read_bytes()[old_audio:] == dst.read_bytes()[new_audio:], "frames unchanged"
    kind, body = new_blocks[-1]
    assert kind == 6 and struct.unpack(">I", body[:4])[0] == 3, "type 3: front cover"
    assert body[8:18] == b"image/jpeg" and body.endswith(SOF_JPEG)
    assert struct.unpack(">II", body[22:30]) == (500, 400)


def test_flac_padding_stays_last(tmp_path):
    data = _flac("A", "B")
    # Turn the comment block into "not last" and add a padding block after it.
    i = data.index(b"\x84")  # last-flag + VORBIS_COMMENT
    length = int.from_bytes(data[i + 1 : i + 4], "big")
    end = i + 4 + length
    data = data[:i] + b"\x04" + data[i + 1 : end] + b"\x81\x00\x00\x10" + b"\x00" * 16 + data[end:]
    _src, dst = _embed(tmp_path, "a.flac", data)
    with open(dst, "rb") as f:
        blocks, _ = he._flac_layout(f)
    assert [k for k, _ in blocks] == [0, 4, 6, 1]


# ---------- MP3 ----------


@pytest.mark.parametrize("version", [3, 4])
def test_mp3_gets_an_apic_frame_in_its_own_tag(tmp_path, version):
    audio = b"\xff\xfb\x90\x00" + bytes(range(256)) * 8
    tag = _id3({"TPE1": "Air", "TALB": "Moon Safari"}, version)
    src, dst = _embed(tmp_path, "a.mp3", tag + audio)
    out = dst.read_bytes()
    assert out[:4] == b"ID3" + bytes([version]) and out.endswith(audio)
    tags = hc.read_file_tags(str(dst))
    assert (tags.artist, tags.album, tags.picture) == ("Air", "Moon Safari", True)
    assert he.audio_digest(str(src)) == he.audio_digest(str(dst))


def test_mp3_without_a_tag_gets_a_new_one(tmp_path):
    audio = b"\xff\xfb\x90\x00" + b"\x55" * 500
    _src, dst = _embed(tmp_path, "a.mp3", audio)
    assert dst.read_bytes()[:4] == b"ID3\x03" and dst.read_bytes().endswith(audio)
    assert hc.read_file_tags(str(dst)).picture


def test_mp3_tags_we_cannot_rewrite_safely_are_refused(tmp_path):
    tag = bytearray(_id3({"TPE1": "Air"}, 3))
    tag[5] = 0x80  # unsynchronisation
    src = _write(tmp_path, "a.mp3", bytes(tag) + b"\xff\xfb" + b"\x00" * 100)
    with pytest.raises(he.Unsupported):
        he.embed_file(str(src), str(tmp_path / "out.mp3"), JPEG)
    assert not (tmp_path / "out.mp3").exists()


def test_a_file_with_a_picture_is_left_alone(tmp_path):
    src = _write(tmp_path, "a.mp3", _id3({"TPE1": "Air"}, 3, picture=True) + b"\xff\xfb" * 50)
    with pytest.raises(he.EmbedError, match="already has a picture"):
        he.embed_file(str(src), str(tmp_path / "out.mp3"), JPEG)


# ---------- MP4 ----------


def _atom(kind: bytes, payload: bytes) -> bytes:
    return struct.pack(">I", 8 + len(payload)) + kind + payload


AUDIO = bytes(range(256)) * 4


def _mp4(faststart: bool, tags: bool = True, co64: bool = False) -> bytes:
    def item(kind, text):
        return _atom(kind, _atom(b"data", b"\x00\x00\x00\x01\x00\x00\x00\x00" + text.encode()))

    def moov(offsets):
        if co64:
            table = _atom(
                b"co64", b"\x00" * 4 + struct.pack(">I", 2) + struct.pack(">QQ", *offsets)
            )
        else:
            table = _atom(
                b"stco", b"\x00" * 4 + struct.pack(">I", 2) + struct.pack(">II", *offsets)
            )
        trak = _atom(b"trak", _atom(b"mdia", _atom(b"minf", _atom(b"stbl", table))))
        body = _atom(b"mvhd", b"\x00" * 100) + trak
        if tags:
            ilst = _atom(b"ilst", item(b"\xa9ART", "Daft Punk") + item(b"\xa9alb", "Discovery"))
            hdlr = _atom(b"hdlr", b"\x00" * 8 + b"mdirappl" + b"\x00" * 9)
            body += _atom(b"udta", _atom(b"meta", b"\x00" * 4 + hdlr + ilst) + b"\x00" * 4)
        return _atom(b"moov", body)

    ftyp = _atom(b"ftyp", b"M4A \x00\x00\x00\x00")
    mdat = _atom(b"mdat", AUDIO)
    size = len(moov((0, 0)))
    if faststart:
        base = len(ftyp) + size + 8
        return ftyp + moov((base, base + 512)) + mdat
    base = len(ftyp) + 8
    return ftyp + mdat + moov((base, base + 512))


def _chunks(path):
    with open(path, "rb") as f:
        _top, _start, _size, moov = he._read_moov(f)
    data = path.read_bytes()
    return [data[o : o + 16] for t in he._chunk_tables(moov.children) for o in he._offsets(t)]


@pytest.mark.parametrize(
    ("faststart", "tags", "co64"),
    [(False, True, False), (True, True, False), (True, False, False), (True, True, True)],
)
def test_m4a_gets_covr_and_every_chunk_still_points_at_its_audio(tmp_path, faststart, tags, co64):
    src, dst = _embed(tmp_path, "a.m4a", _mp4(faststart, tags, co64))
    assert _chunks(dst) == _chunks(src) == [AUDIO[:16], AUDIO[512:528]]
    t = hc.read_file_tags(str(dst))
    assert t.picture and (t.artist, t.album) == (("Daft Punk", "Discovery") if tags else ("", ""))
    assert he.audio_digest(str(src)) == he.audio_digest(str(dst))


def test_fragmented_mp4_is_refused(tmp_path):
    data = _mp4(True) + _atom(b"moof", b"\x00" * 16)
    src = _write(tmp_path, "a.m4a", data)
    with pytest.raises(he.Unsupported):
        he.embed_file(str(src), str(tmp_path / "out.m4a"), JPEG)


# ---------- DSF ----------


def _dsf(tag: bytes = b"") -> bytes:
    fmt = b"fmt " + struct.pack("<Q", 52) + b"\x01" * 40
    data = b"data" + struct.pack("<Q", 12 + 300) + bytes(range(100)) * 3
    body = fmt + data
    pointer = 28 + len(body) if tag else 0
    return b"DSD " + struct.pack("<QQQ", 28, 28 + len(body) + len(tag), pointer) + body + tag


@pytest.mark.parametrize("tagged", [True, False])
def test_dsf_gets_an_apic_frame_at_the_end(tmp_path, tagged):
    tag = _id3({"TPE1": "Miles Davis", "TALB": "Kind of Blue"}, 3) if tagged else b""
    src, dst = _embed(tmp_path, "a.dsf", _dsf(tag))
    old, new = src.read_bytes(), dst.read_bytes()
    pointer = struct.unpack("<Q", new[20:28])[0]
    assert new[28:pointer] == old[28 : (struct.unpack("<Q", old[20:28])[0] or len(old))]
    assert struct.unpack("<Q", new[12:20])[0] == len(new)
    t = hc.read_file_tags(str(dst))
    assert t.picture and t.album == ("Kind of Blue" if tagged else "")


# ---------- the safety net ----------


def test_unsupported_formats_are_never_touched(tmp_path):
    for name in ("a.wav", "a.aiff", "a.wma", "a.dff"):
        assert not he.can_embed(name)
        src = _write(tmp_path, name, b"RIFF0000WAVE")
        with pytest.raises(he.Unsupported):
            he.embed_file(str(src), str(tmp_path / ("out-" + name)), JPEG)
        assert src.read_bytes() == b"RIFF0000WAVE"


def test_a_write_that_changes_the_sound_is_caught(tmp_path, monkeypatch):
    real_write, digest = he._WRITERS[".flac"]

    def careless(src, dst, jpeg):
        real_write(src, dst, jpeg)
        dst.seek(-1, 2)
        dst.write(b"\x01")  # one flipped byte of "audio"

    monkeypatch.setitem(he._WRITERS, ".flac", (careless, digest))
    src = _write(tmp_path, "a.flac", _flac("A", "B"))
    before = src.read_bytes()
    with pytest.raises(he.EmbedError, match="sound would have changed"):
        he.embed_in_place(str(src), JPEG, backup=str(tmp_path / "bak" / "a.flac"))
    assert src.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.flac"], "no temp file, no backup"


def test_embed_in_place_keeps_a_backup_first(tmp_path):
    src = _write(tmp_path, "a.flac", _flac("Portishead", "Dummy"))
    before = src.read_bytes()
    backup = tmp_path / "bak" / "Portishead" / "a.flac"
    size = he.embed_in_place(str(src), JPEG, backup=str(backup))
    assert backup.read_bytes() == before
    assert size == src.stat().st_size > len(before) and hc.read_file_tags(str(src)).picture
    assert not (tmp_path / ("a.flac" + he.PART_SUFFIX)).exists()
    # A second run (say, after a restore) never overwrites the first backup.
    src.write_bytes(_flac("Portishead", "Dummy", album_artist="X"))
    he.embed_in_place(str(src), JPEG, backup=str(backup))
    assert backup.read_bytes() == before
