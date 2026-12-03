#!/usr/bin/env python3
"""Assemble the HAP Revival artist base from fetched sources and their crops.

    python3 tools/artistbase/build_base.py <work-dir> <out-dir>

<work-dir> holds found.json (fetch_sources.py) and crop*.jsonl + out/ (facecrop).
<out-dir> receives, ready to be served as static files:

    v1/manifest.json            {"version": 1, "built", "artists", "shards": 256, ...}
    v1/index/<xx>.json          {key: {"q", "a" (author), "l" (licence), "s" (Commons page)}}
    v1/img/<Q>-128.jpg, -512.jpg

<xx> is the first byte, in hex, of SHA-1(key), where key = artist_key(name): the
apps ask for the shards of their own artists' keys only, so the server never
learns a library (and a whole shard is a few kB). Pictures without a face
(how = saliency/centre: stages, buildings) are left out: an album cover does
better than a blurred stage.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
import time
import unicodedata
from pathlib import Path

KEPT = ("face", "faces")
VERSION = 1


def artist_key(name: str) -> str:
    """Lower case, no accents, letters and digits only: "Björk" -> "bjork".

    The apps compute the same (Swift, Kotlin, JavaScript): keep the three in step.
    """
    text = unicodedata.normalize("NFKD", name)
    # lower(), not casefold(): "ß" stays "ß", as in the apps
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return "".join(c for c in text if c.isalnum())


def shard(key: str) -> str:
    return hashlib.sha1(key.encode("utf-8"), usedforsecurity=False).hexdigest()[:2]


def main(work: Path, out: Path) -> int:
    found = json.loads((work / "found.json").read_text())
    crops: dict[str, dict] = {}
    for f in sorted(work.glob("crop*.jsonl")):  # crop.jsonl, then crop2048.jsonl overrides
        for line in f.read_text().splitlines():
            r = json.loads(line)
            crops[r["id"]] = r
    root = out / f"v{VERSION}"
    (root / "index").mkdir(parents=True, exist_ok=True)
    (root / "img").mkdir(parents=True, exist_ok=True)
    shards: dict[str, dict] = {}
    kept = 0
    for q, e in found.items():
        c = crops.get(q)
        if not c or c.get("how") not in KEPT or c.get("error"):
            continue
        for px in (128, 512):
            shutil.copyfile(work / "out" / f"{q}-{px}.jpg", root / "img" / f"{q}-{px}.jpg")
        kept += 1
        entry = {
            "q": q,
            "a": e.get("author", ""),
            "l": e.get("license", ""),
            "s": e.get("page", ""),
        }
        for name in e["names"]:
            key = artist_key(name)
            if key:
                shards.setdefault(shard(key), {})[key] = entry
    for xx in (f"{i:02x}" for i in range(256)):
        (root / "index" / f"{xx}.json").write_text(
            json.dumps(shards.get(xx, {}), ensure_ascii=False, separators=(",", ":"))
        )
    manifest = {
        "version": VERSION,
        "built": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "artists": sum(len(s) for s in shards.values()),
        "pictures": kept,
        "shards": 256,
        "sizes": [128, 512],
        "credit": "Photos: Wikimedia Commons contributors, under their own free licences "
        "(see each entry). Crops by HAP Revival, same licences.",
    }
    (root / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print(f"{kept} pictures, {manifest['artists']} names")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
