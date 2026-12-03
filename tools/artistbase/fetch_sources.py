#!/usr/bin/env python3
"""Fetch the source photos (1024 px) of a list of artists, for facecrop.

    python3 tools/artistbase/fetch_sources.py <catalog.db> <work-dir>

Writes <work-dir>/src/<Qid>.jpg|png and <work-dir>/found.json
({Qid: {names, file, author, license, page}}). Uses hap_artists' finder.
"""

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hap_artists

catalog, work = Path(sys.argv[1]), Path(sys.argv[2])
(work / "src").mkdir(parents=True, exist_ok=True)
names = [n for n, _ in hap_artists.album_artists(catalog)]
finder = hap_artists.PhotoFinder(work / "cache", width=1024)
found = finder.find(names, lambda i, t: print(f"wikidata {i}/{t}", flush=True))
by_item: dict = {}
for name, f in found.items():
    e = by_item.setdefault(
        f.item,
        {
            "names": [],
            "file": f.file,
            "author": f.author,
            "license": f.license,
            "page": f.page,
            "url": f.thumb_url,
        },
    )
    e["names"].append(name)


def get(item):
    e = by_item[item]
    f = hap_artists.Found(e["names"][0], e["file"], item, e["url"])
    for pause in (0, 5, 15, 45, 90):
        time.sleep(pause)
        try:
            data = finder.thumbnail(f)
            break
        except hap_artists.PhotoError as err:
            if "429" not in str(err):
                return item, str(err)
    else:
        return item, "rate limited"
    if not finder.image_path(f).exists():
        time.sleep(PAUSE)  # only after a real download: Wikimedia's robot policy
    ext = "png" if data[:4] == b"\x89PNG" else "jpg"
    (work / "src" / f"{item}.{ext}").write_bytes(data)
    return item, ""


PAUSE = 0.3
with ThreadPoolExecutor(int(os.environ.get("FETCHES", "1"))) as pool:
    for n, (item, err) in enumerate(pool.map(get, list(by_item)), 1):
        if err:
            by_item[item]["error"] = err
        if n % 100 == 0:
            print(f"photos {n}/{len(by_item)}", flush=True)
(work / "found.json").write_text(json.dumps(by_item, ensure_ascii=False, indent=1))
print(f"{len(names)} artists, {len(found)} with a photo, {len(by_item)} distinct items")
