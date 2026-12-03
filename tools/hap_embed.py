#!/usr/bin/env python3
"""
hap_embed — put a front cover inside a music file, without touching its sound.

The HAP shows only artwork embedded in the tags: a `cover.jpg` next to the
tracks is ignored (measured on a real player, see hap_fixit.py). So a cover has
to go into each file:

    FLAC      a PICTURE metadata block, type 3 (front cover)
    MP3       an ID3v2 APIC frame, type 3 (in the existing v2.3 / v2.4 tag, or a new v2.3 one)
    M4A/ALAC  a `covr` item in moov/udta/meta/ilst (chunk offsets moved if moov comes first)
    DSF       an APIC frame in the ID3v2 tag DSF keeps at the end of the file

Everything else (WAV, AIFF, WMA, ATRAC, DFF…) is *not supported*: listed, never touched.
So are the odd cases of the formats above that cannot be rewritten with certainty
(an ID3 tag with unsynchronisation or a CRC, a fragmented MP4, an ID3v2.2 tag…).

Safety, in this order:

1. the new file is written beside the original, under a temporary name;
2. its audio is compared with the original's, by an independent reading of both
   files (`audio_digest`): FLAC's STREAMINFO (with its MD5 of the decoded audio) and
   every byte of the frames; the MP3 frames after the tag; the DSF header and its
   fmt and data chunks; an MP4's mdat contents and where each chunk points inside
   them. The tags read back must be the same, plus the picture;
3. only then does it replace the original (a rename). If anything differs, the
   temporary file is deleted and the original is left exactly as it was.

Stdlib only.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import shutil
import struct
from collections.abc import Callable

from hap_covers import read_file_tags

#: Extensions this module can write a cover into.
EMBED_EXT = (".flac", ".mp3", ".m4a", ".alac", ".dsf")
#: A temporary file's suffix: not an audio extension, so nothing indexes it by mistake.
PART_SUFFIX = ".hapsync_part"
#: The largest picture a FLAC block can hold (24-bit length), minus the block's own fields.
FLAC_PICTURE_MAX = (1 << 24) - 1 - 64
#: Metadata held in memory while a file is rewritten (an MP4 moov box, an ID3 tag).
META_MAX = 64 * 1024 * 1024
COPY_CHUNK = 1024 * 1024


class EmbedError(Exception):
    """The cover could not be embedded safely; the original file is untouched."""


class Unsupported(EmbedError):
    """This file's format (or this variant of it) is not one we rewrite."""


def can_embed(name: str) -> bool:
    return name.lower().endswith(EMBED_EXT)


# ---------------------------------------------------------------- small helpers


def _syncsafe(n: int) -> bytes:
    if n >= 1 << 28:
        raise Unsupported("ID3 tag too large")
    return bytes([(n >> 21) & 0x7F, (n >> 14) & 0x7F, (n >> 7) & 0x7F, n & 0x7F])


def _unsyncsafe(b: bytes) -> int:
    return (b[0] << 21) | (b[1] << 14) | (b[2] << 7) | b[3]


def _copy_range(src, dst, start: int, end: int | None) -> None:
    """Copy src[start:end] (end None = to EOF) into dst, a chunk at a time."""
    src.seek(start)
    left = None if end is None else end - start
    while left is None or left > 0:
        chunk = src.read(COPY_CHUNK if left is None else min(COPY_CHUNK, left))
        if not chunk:
            break
        dst.write(chunk)
        if left is not None:
            left -= len(chunk)
    if left:
        raise EmbedError("the file is shorter than its own header says")


def _hash_range(f, h, start: int, end: int | None) -> None:
    f.seek(start)
    left = None if end is None else end - start
    while left is None or left > 0:
        chunk = f.read(COPY_CHUNK if left is None else min(COPY_CHUNK, left))
        if not chunk:
            break
        h.update(chunk)
        if left is not None:
            left -= len(chunk)


def _size(f) -> int:
    return os.fstat(f.fileno()).st_size


def jpeg_size(data: bytes) -> tuple[int, int, int]:
    """(width, height, bits per pixel) from a JPEG's SOF marker; zeros when not found."""
    pos = 2
    while pos + 9 < len(data):
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        length = int.from_bytes(data[pos + 2 : pos + 4], "big")
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            bits = data[pos + 4]
            h, w = struct.unpack(">HH", data[pos + 5 : pos + 9])
            return w, h, bits * data[pos + 9]
        pos += 2 + length
    return 0, 0, 0


# ---------------------------------------------------------------- FLAC


def _flac_layout(f) -> tuple[list[tuple[int, bytes]], int]:
    """([(block type, block body)], offset of the first audio frame)."""
    f.seek(0)
    if f.read(4) != b"fLaC":
        raise Unsupported("not a FLAC file")
    blocks = []
    while True:
        head = f.read(4)
        if len(head) < 4:
            raise EmbedError("truncated FLAC metadata")
        kind, length = head[0] & 0x7F, int.from_bytes(head[1:], "big")
        if kind == 127:
            raise EmbedError("invalid FLAC metadata block")
        body = f.read(length)
        if len(body) < length:
            raise EmbedError("truncated FLAC metadata")
        blocks.append((kind, body))
        if head[0] & 0x80:
            break
    if not blocks or blocks[0][0] != 0:
        raise EmbedError("FLAC without STREAMINFO first")
    return blocks, f.tell()


def flac_picture_block(jpeg: bytes) -> bytes:
    """The body of a FLAC PICTURE block: front cover, image/jpeg, no description."""
    if len(jpeg) > FLAC_PICTURE_MAX:
        raise Unsupported("cover too large for a FLAC picture block")
    mime = b"image/jpeg"
    w, h, depth = jpeg_size(jpeg)
    return (
        struct.pack(">II", 3, len(mime))
        + mime
        + struct.pack(">IIIIII", 0, w, h, depth, 0, len(jpeg))
        + jpeg
    )


def _write_flac(src, dst, jpeg: bytes) -> None:
    blocks, audio = _flac_layout(src)
    if any(kind == 6 for kind, _ in blocks):
        raise EmbedError("this FLAC already has a picture")
    # The picture goes after the last real block; padding, if any, stays at the end.
    keep = [b for b in blocks if b[0] != 1]
    padding = [b for b in blocks if b[0] == 1]
    out = [*keep, (6, flac_picture_block(jpeg)), *padding]
    dst.write(b"fLaC")
    for i, (kind, body) in enumerate(out):
        last = 0x80 if i == len(out) - 1 else 0
        dst.write(bytes([last | kind]) + len(body).to_bytes(3, "big") + body)
    _copy_range(src, dst, audio, None)


def _flac_digest(f, h) -> None:
    blocks, audio = _flac_layout(f)
    h.update(blocks[0][1])  # STREAMINFO, with the MD5 of the decoded audio
    _hash_range(f, h, audio, None)


# ---------------------------------------------------------------- ID3v2 (MP3, DSF)


def _apic(jpeg: bytes, major: int) -> bytes:
    body = b"\x00image/jpeg\x00\x03\x00" + jpeg
    size = _syncsafe(len(body)) if major == 4 else struct.pack(">I", len(body))
    return b"APIC" + size + b"\x00\x00" + body


def _id3_frames_end(tag: bytes, major: int) -> int:
    """Where the frames of an ID3v2 tag body end (padding starts)."""
    pos = 0
    while pos + 10 <= len(tag):
        fid = tag[pos : pos + 4]
        if fid == b"\x00\x00\x00\x00" or not all(48 <= c <= 57 or 65 <= c <= 90 for c in fid):
            break
        raw = tag[pos + 4 : pos + 8]
        size = _unsyncsafe(raw) if major == 4 else int.from_bytes(raw, "big")
        if pos + 10 + size > len(tag):
            raise EmbedError("an ID3 frame runs past its tag")
        if fid == b"APIC":
            raise EmbedError("this file already has a picture")
        pos += 10 + size
    return pos


def id3_with_picture(tag: bytes | None, jpeg: bytes) -> bytes:
    """A complete ID3v2 tag: `tag` (a whole existing v2.3/v2.4 tag, or None for a new v2.3
    one) with a front-cover APIC frame added after its frames. Every other byte of the
    frames is kept as it was."""
    if tag is None:
        frames = _apic(jpeg, 3)
        return b"ID3\x03\x00\x00" + _syncsafe(len(frames)) + frames
    major, rev, flags = tag[3], tag[4], tag[5]
    if major not in (3, 4):
        raise Unsupported(f"ID3v2.{major} tag")
    if flags & 0x80:
        raise Unsupported("ID3 tag with unsynchronisation")
    if flags & 0x40:
        raise Unsupported("ID3 tag with an extended header")
    if flags & 0x10:
        raise Unsupported("ID3 tag with a footer")
    body = tag[10:]
    frames = body[: _id3_frames_end(body, major)]
    new = frames + _apic(jpeg, major)
    return b"ID3" + bytes([major, rev, flags]) + _syncsafe(len(new)) + new


def _id3_at(f, start: int) -> tuple[bytes | None, int]:
    """(the whole ID3v2 tag at `start` or None, the offset right after it)."""
    f.seek(start)
    head = f.read(10)
    if len(head) < 10 or head[:3] != b"ID3":
        return None, start
    if head[3] == 2:
        raise Unsupported("ID3v2.2 tag")
    size = _unsyncsafe(head[6:10])
    if size > META_MAX:
        raise Unsupported("ID3 tag too large")
    body = f.read(size)
    if len(body) < size:
        raise EmbedError("truncated ID3 tag")
    end = start + 10 + size + (10 if head[5] & 0x10 else 0)
    return head + body, end


def _write_mp3(src, dst, jpeg: bytes) -> None:
    tag, audio = _id3_at(src, 0)
    dst.write(id3_with_picture(tag, jpeg))
    _copy_range(src, dst, audio, None)


def _mp3_digest(f, h) -> None:
    _tag, audio = _id3_at(f, 0)
    _hash_range(f, h, audio, None)


def _dsf_header(f) -> tuple[int, int]:
    """(total size the header claims, metadata pointer)."""
    f.seek(0)
    h = f.read(28)
    if len(h) < 28 or h[:4] != b"DSD " or int.from_bytes(h[4:12], "little") != 28:
        raise Unsupported("not a DSF file")
    return int.from_bytes(h[12:20], "little"), int.from_bytes(h[20:28], "little")


def _write_dsf(src, dst, jpeg: bytes) -> None:
    total, pointer = _dsf_header(src)
    size = _size(src)
    if total != size or pointer > size:
        raise Unsupported("DSF header and file size disagree")
    tag, end = _id3_at(src, pointer) if pointer else (None, size)
    if pointer and (tag is None or end != size):
        raise Unsupported("DSF metadata is not a single ID3 tag at the end")
    audio_end = pointer or size
    new_tag = id3_with_picture(tag, jpeg)
    head = b"DSD " + struct.pack("<QQQ", 28, audio_end + len(new_tag), audio_end)
    dst.write(head)
    _copy_range(src, dst, 28, audio_end)
    dst.write(new_tag)


def _dsf_digest(f, h) -> None:
    _total, pointer = _dsf_header(f)
    _hash_range(f, h, 28, pointer or None)


# ---------------------------------------------------------------- MP4 (M4A / ALAC)


class _Box:
    """An MP4 box held in memory: a container (children) or raw bytes (payload)."""

    __slots__ = ("children", "kind", "payload", "prefix", "tail")

    def __init__(self, kind: bytes, payload: bytes = b"", children=None, prefix: bytes = b""):
        self.kind, self.payload, self.children, self.prefix = kind, payload, children, prefix
        self.tail = b""  # a container's trailing bytes (QuickTime ends udta with 4 zeros)

    def find(self, kind: bytes) -> _Box | None:
        return next((c for c in self.children or [] if c.kind == kind), None)

    def to_bytes(self) -> bytes:
        body = (
            self.prefix + b"".join(c.to_bytes() for c in self.children) + self.tail
            if self.children is not None
            else self.payload
        )
        if len(body) + 8 >= 1 << 32:
            raise Unsupported("MP4 box too large")
        return struct.pack(">I", len(body) + 8) + self.kind + body


#: Boxes walked into: the path to the tags, and the path to the chunk offset tables.
_MP4_CONTAINERS = {b"moov", b"udta", b"ilst", b"trak", b"mdia", b"minf", b"stbl", b"edts"}


def _container(kind: bytes, body: bytes, prefix: bytes = b"") -> _Box:
    children, tail = _parse_boxes(body)
    box = _Box(kind, children=children, prefix=prefix)
    box.tail = tail
    return box


def _parse_boxes(data: bytes) -> tuple[list[_Box], bytes]:
    """(boxes, trailing bytes): fewer than 8 zero bytes may follow the last box."""
    out, pos = [], 0
    while pos + 8 <= len(data):
        size, kind = struct.unpack(">I", data[pos : pos + 4])[0], data[pos + 4 : pos + 8]
        hdr = 8
        if size == 1:
            size, hdr = struct.unpack(">Q", data[pos + 8 : pos + 16])[0], 16
        elif size == 0:
            size = len(data) - pos
        if size < hdr or pos + size > len(data):
            raise EmbedError("damaged MP4 box")
        body = data[pos + hdr : pos + size]
        if kind in _MP4_CONTAINERS:
            out.append(_container(kind, body))
        elif kind == b"meta":
            full = body[:4] == b"\x00\x00\x00\x00"
            out.append(_container(kind, body[4:], body[:4]) if full else _container(kind, body))
        else:
            out.append(_Box(kind, payload=body))
        pos += size
    tail = data[pos:]
    if tail.strip(b"\x00"):
        raise EmbedError("damaged MP4 box")
    return out, tail


def _top_boxes(f) -> list[tuple[bytes, int, int, int]]:
    """[(kind, offset, header length, size)] of the file's top-level boxes."""
    size, pos, out = _size(f), 0, []
    while pos + 8 <= size:
        f.seek(pos)
        h = f.read(8)
        n, kind, hdr = struct.unpack(">I", h[:4])[0], h[4:8], 8
        if n == 1:
            n, hdr = struct.unpack(">Q", f.read(8))[0], 16
        elif n == 0:
            n = size - pos
        if n < hdr or pos + n > size:
            raise EmbedError("damaged MP4 file")
        out.append((kind, pos, hdr, n))
        pos += n
    if pos != size:
        raise EmbedError("damaged MP4 file")
    return out


def _chunk_tables(boxes: list[_Box]) -> list[_Box]:
    """Every stco / co64 box under moov's tracks."""
    out = []
    for b in boxes:
        if b.kind in (b"stco", b"co64"):
            out.append(b)
        elif b.children is not None and b.kind != b"meta":
            out += _chunk_tables(b.children)
    return out


def _offsets(table: _Box) -> list[int]:
    n = struct.unpack(">I", table.payload[4:8])[0]
    fmt, width = (">I", 4) if table.kind == b"stco" else (">Q", 8)
    if len(table.payload) < 8 + n * width:
        raise EmbedError("damaged chunk offset table")
    return [
        struct.unpack(fmt, table.payload[8 + i * width : 8 + (i + 1) * width])[0] for i in range(n)
    ]


def _set_offsets(table: _Box, values: list[int]) -> None:
    fmt = ">I" if table.kind == b"stco" else ">Q"
    if table.kind == b"stco" and any(v >= 1 << 32 for v in values):
        raise Unsupported("moving the audio would overflow a 32-bit chunk offset")
    table.payload = table.payload[:8] + b"".join(struct.pack(fmt, v) for v in values)


def _read_moov(f) -> tuple[list, int, int, _Box]:
    top = _top_boxes(f)
    if any(k in (b"moof", b"mfra") for k, *_ in top):
        raise Unsupported("fragmented MP4")
    moovs = [t for t in top if t[0] == b"moov"]
    if len(moovs) != 1 or not any(t[0] == b"mdat" for t in top):
        raise Unsupported("not a plain MP4 audio file")
    _kind, start, hdr, size = moovs[0]
    if size > META_MAX:
        raise Unsupported("MP4 header too large")
    f.seek(start + hdr)
    moov = _container(b"moov", f.read(size - hdr))
    return top, start, size, moov


def _mp4_ilst(moov: _Box) -> _Box:
    """moov/udta/meta/ilst, created (with the iTunes handler) where missing."""
    udta = moov.find(b"udta")
    if udta is None:
        udta = _Box(b"udta", children=[])
        moov.children.append(udta)
    meta = udta.find(b"meta")
    if meta is None:
        hdlr = _Box(b"hdlr", payload=b"\x00" * 8 + b"mdirappl" + b"\x00" * 9)
        meta = _Box(b"meta", children=[hdlr], prefix=b"\x00\x00\x00\x00")
        udta.children.append(meta)
    ilst = meta.find(b"ilst")
    if ilst is None:
        ilst = _Box(b"ilst", children=[])
        meta.children.append(ilst)
    return ilst


def _write_mp4(src, dst, jpeg: bytes) -> None:
    _top, start, old_size, moov = _read_moov(src)
    ilst = _mp4_ilst(moov)
    if ilst.find(b"covr") is not None:
        raise EmbedError("this file already has a picture")
    data = _Box(b"data", payload=struct.pack(">II", 13, 0) + jpeg)  # 13 = JPEG
    ilst.children.append(_Box(b"covr", children=[data]))
    new_size = len(moov.to_bytes())
    delta, moov_end = new_size - old_size, start + old_size
    if delta:
        for table in _chunk_tables(moov.children):
            _set_offsets(table, [v + delta if v >= moov_end else v for v in _offsets(table)])
    _copy_range(src, dst, 0, start)
    body = moov.to_bytes()
    if len(body) != new_size:
        raise EmbedError("MP4 header changed size while being written")
    dst.write(body)
    _copy_range(src, dst, moov_end, None)


def _mp4_digest(f, h) -> None:
    """The mdat contents, and each chunk offset as (which mdat, where inside it)."""
    top, _start, _moov_size, moov = _read_moov(f)
    mdats = [(off + hdr, off + n) for kind, off, hdr, n in top if kind == b"mdat"]
    for a, b in mdats:
        _hash_range(f, h, a, b)
    for table in _chunk_tables(moov.children):
        h.update(table.kind)
        for v in _offsets(table):
            where = (-1, v)  # outside every mdat: then it must not move at all
            for i, (a, b) in enumerate(mdats):
                if a <= v < b:
                    where = (i, v - a)
            h.update(struct.pack(">iQ", *where))


# ---------------------------------------------------------------- the public part


_WRITERS: dict[str, tuple[Callable, Callable]] = {
    ".flac": (_write_flac, _flac_digest),
    ".mp3": (_write_mp3, _mp3_digest),
    ".m4a": (_write_mp4, _mp4_digest),
    ".alac": (_write_mp4, _mp4_digest),
    ".dsf": (_write_dsf, _dsf_digest),
}


def _kind(name: str) -> tuple[Callable, Callable]:
    ext = os.path.splitext(name.lower())[1]
    if ext not in _WRITERS:
        raise Unsupported(f"{ext or 'this'} files are not supported")
    return _WRITERS[ext]


def audio_digest(path: str, name: str | None = None) -> str:
    """A fingerprint of everything in the file that is sound, not tags."""
    _write, digest = _kind(name or path)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        digest(f, h)
    return h.hexdigest()


def embed_file(src: str, dst: str, jpeg: bytes, name: str | None = None) -> None:
    """Write `src` with `jpeg` as its front cover into `dst` (a new file), then check it.

    `name` gives the format when `src` has no telling extension (a download). On any
    doubt `dst` is deleted and EmbedError raised; `src` is only ever read.
    """
    name = name or src
    write, _digest = _kind(name)
    try:
        with open(src, "rb") as fi, open(dst, "wb") as fo:
            write(fi, fo, jpeg)
        before, after = audio_digest(src, name), audio_digest(dst, name)
        if before != after:
            raise EmbedError("the sound would have changed: nothing written")
        old, new = _read_tags(src, name), _read_tags(dst, name)
        if not new.picture or (old.artist, old.album_artist, old.album) != (
            new.artist,
            new.album_artist,
            new.album,
        ):
            raise EmbedError("the tags did not read back as expected: nothing written")
    except EmbedError:
        with contextlib.suppress(OSError):
            os.remove(dst)
        raise
    except (OSError, struct.error, ValueError, IndexError) as e:
        with contextlib.suppress(OSError):
            os.remove(dst)
        raise EmbedError(str(e)) from e


def _read_tags(path: str, name: str):
    if os.path.splitext(path.lower())[1] == os.path.splitext(name.lower())[1]:
        return read_file_tags(path)
    from hap_covers import read_tags

    with open(path, "rb") as f:
        return read_tags(f, name, _size(f))


def embed_in_place(path: str, jpeg: bytes, backup: str | None = None) -> int:
    """Embed `jpeg` into the file at `path`: a checked temporary copy, then a rename.

    With `backup`, the original is first copied there (dates kept); an existing backup
    is never overwritten. Returns the file's new size.
    """
    tmp = path + PART_SUFFIX
    embed_file(path, tmp, jpeg)
    try:
        if backup:
            os.makedirs(os.path.dirname(backup), exist_ok=True)
            if not os.path.exists(backup):
                shutil.copy2(path, backup)
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp)
    return os.path.getsize(path)
