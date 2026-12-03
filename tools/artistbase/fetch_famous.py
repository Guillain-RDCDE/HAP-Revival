#!/usr/bin/env python3
"""Fetch and crop the well-known musicians of Wikidata, batch by batch, for the artist base.

    python3 tools/artistbase/fetch_famous.py <work-dir> [--min-links 15] [--facecrop PATH]

Every musician with a MusicBrainz artist id (P434), an image (P18) and at least
`--min-links` Wikipedia articles (31 680 at 15, 2026-12-03), by pages of 2 000
ordered by item: their labels (en, fr, mul) become the names the base answers
to; Commons gives each image at 1024 px with its author and licence; facecrop
crops it around the face; the source is deleted at once, so the disk only ever
holds the crops. Resumable: a finished page is recorded in <work-dir>/pages.json
and skipped next time. Polite with Wikimedia: one image at a time, a pause,
retries on 429. Output, merged by build_base.py: <work-dir>/found.json,
crop*.jsonl and out/.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hap_artists

PAUSE = 0.3


def sparql(query: str) -> list[dict]:
    body = urllib.parse.urlencode({"query": query, "format": "json"}).encode()
    for wait in (0, 30, 120, 300):
        time.sleep(wait)
        try:
            data = hap_artists.http_fetch(
                hap_artists.SPARQL_URL, body, "application/sparql-results+json"
            )
            return json.loads(data)["results"]["bindings"]
        except (hap_artists.PhotoError, ValueError, KeyError) as e:
            print(f"wikidata: {e}; retrying", flush=True)
    raise SystemExit("Wikidata does not answer")


#: Slices of fame (Wikipedia articles): each query stays small enough for Wikidata.
BANDS = [(15, 18), (18, 22), (22, 27), (27, 34), (34, 45), (45, 70), (70, 100000)]


def band_query(lo: int, hi: int) -> str:
    return (
        "SELECT ?item ?img WHERE { ?item wdt:P434 ?mb ; wdt:P18 ?img ; wikibase:sitelinks ?sl . "
        f"FILTER(?sl >= {lo} && ?sl < {hi}) }}"
    )


def labels(ids: list[str]) -> dict[str, list[str]]:
    """{Q: [labels in en, fr, mul]} from the Wikidata API, 50 items a call."""
    out: dict[str, list[str]] = {}
    for i in range(0, len(ids), 50):
        query = urllib.parse.urlencode(
            {
                "action": "wbgetentities",
                "ids": "|".join(ids[i : i + 50]),
                "props": "labels",
                "languages": "en|fr|mul",
                "format": "json",
            }
        )
        for wait in (0, 10, 60):
            time.sleep(wait)
            try:
                data = json.loads(
                    hap_artists.http_fetch("https://www.wikidata.org/w/api.php?" + query)
                )
                break
            except (hap_artists.PhotoError, ValueError) as e:
                print(f"labels: {e}", flush=True)
        else:
            continue
        for q, ent in (data.get("entities") or {}).items():
            names = {v.get("value", "") for v in (ent.get("labels") or {}).values()}
            out[q] = sorted(n for n in names if n)
    return out


def fetch_image(finder: hap_artists.PhotoFinder, url: str) -> bytes:
    for wait in (0, 10, 60, 180):
        time.sleep(wait)
        try:
            return finder.fetch(url, None, "image/*")
        except hap_artists.PhotoError as err:
            if "429" not in str(err):
                return b""
    return b""


def crop_chunk(work, finder, found, pairs, names, chunk, tag, facecrop) -> None:
    """Download one chunk's images, crop them, delete the sources."""
    meta = finder._commons([pairs[q] for q in chunk])
    src = work / f"src-{tag}"
    src.mkdir(exist_ok=True)
    for q in chunk:
        m = meta.get(pairs[q])
        if not m or not names.get(q):
            continue
        e = {"names": names[q], "file": pairs[q]}
        e["url"], e["page"], e["author"], e["license"] = m
        data = fetch_image(finder, e["url"])
        if data[:3] == b"\xff\xd8\xff" or data[:4] == b"\x89PNG":
            ext = "png" if data[:4] == b"\x89PNG" else "jpg"
            (src / f"{q}.{ext}").write_bytes(data)
            found[q] = e
        time.sleep(PAUSE)
    with open(work / f"crop-famous-{tag}.jsonl", "w") as out:
        # our own facecrop binary, on our own folders
        subprocess.run([facecrop, str(src), str(work / "out")], stdout=out, check=False)  # noqa: S603
    for f in src.iterdir():
        f.unlink()
    src.rmdir()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("work", type=Path)
    ap.add_argument("--min-links", type=int, default=15)
    ap.add_argument("--facecrop", default=str(Path(__file__).resolve().parent / "facecrop"))
    args = ap.parse_args()
    work: Path = args.work
    (work / "out").mkdir(parents=True, exist_ok=True)
    pages_path, found_path = work / "pages.json", work / "found.json"
    done_pages = set(json.loads(pages_path.read_text())) if pages_path.exists() else set()
    found = json.loads(found_path.read_text()) if found_path.exists() else {}
    finder = hap_artists.PhotoFinder(work / "cache", width=1024)
    for lo, hi in BANDS:
        if lo in done_pages:
            continue
        rows = sparql(band_query(max(lo, args.min_links), hi)) if hi > args.min_links else []
        pairs = {}
        for r in rows:
            q = r["item"]["value"].rsplit("/", 1)[-1]
            if q not in found:
                pairs[q] = urllib.parse.unquote(r["img"]["value"].rsplit("/", 1)[-1]).replace(
                    "_", " "
                )
        names = labels(list(pairs))
        for start in range(0, len(pairs), 500):  # crop as we go: the disk keeps crops only
            chunk = list(pairs)[start : start + 500]
            crop_chunk(work, finder, found, pairs, names, chunk, f"{lo}-{start}", args.facecrop)
            found_path.write_text(json.dumps(found, ensure_ascii=False))
            print(
                f"band {lo}-{hi}: {start + len(chunk)}/{len(pairs)}, {len(found)} in all",
                flush=True,
            )
        done_pages.add(lo)
        pages_path.write_text(json.dumps(sorted(done_pages)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
