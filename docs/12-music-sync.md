# Getting music onto the HAP — `hap_sync` (a FreeFileSync replacement)

This is the practical guide to [`tools/hap_sync.py`](../tools/hap_sync.py): a small tool that copies
your music to the HAP-Z1ES / HAP-S1 and keeps it in sync — purpose-built for the HAP, so it does the
things a generic sync tool (FreeFileSync, rsync, drag-and-drop) can't.

> **Prefer a window to a command line?** [`tools/hap_gui.py`](../tools/hap_gui.py) (**HAP Sync**) is a
> one-click Windows GUI over this exact engine: auto-detect the device, pick your two folders (remembered
> between runs), Analyze, then Sync with a live progress bar. Run `python tools/hap_gui.py`, or build a
> standalone `HapSync.exe` with [`tools/build_gui.ps1`](../tools/build_gui.ps1). Everything below applies
> equally — the GUI just drives the same code with buttons.

## What it does that FreeFileSync doesn't

- **Transfers to the HAP's own SMB1 share** via `pysmb`, so you **don't have to turn on the insecure
  SMB1 client in Windows** (the thing modern Windows disables for good reasons).
- **Handles your two folders → two shares in one command.** The HAP exposes `HAP_Internal` (built-in
  disk) and `HAP_External` (USB drive); you feed each from a different PC folder.
- **Auto-skips junk** that otherwise gets indexed as phantom "tracks" — FreeFileSync `.ffs_tmp` temp
  files, `Thumbs.db`, `.DS_Store`, `._*`, `.part`… (we found 68 such ghosts on a real unit).
- **Auto-skips formats the HAP can't play**, and warns about PCM over 192 kHz.
- **Incremental:** copies only new/changed files. The HAP re-indexes them on its own within seconds.
- **Fast on huge libraries** thanks to a remote-index cache (below).
- **Adds a missing album cover** (option): before copying an album that has no cover, it fetches one
  from MusicBrainz and saves it as `cover.jpg`. See [Album covers](#album-covers-musicbrainz) below.
- **Never deletes** anything on the HAP. Add/update only.

> A few small tools, easy to mix up — here's the split:
>
> | Tool | What it's for |
> |---|---|
> | **`hap_gui.py`** | the **HAP Sync** Windows app — `hap_sync` with buttons, a progress bar and auto-detect |
> | **`hap_sync.py`** | **transfer** your music to the HAP (CLI) — the FreeFileSync replacement |
> | `library_browser.py` | **browse/view** your library in a web page (see [`09-disk-layout.md`](09-disk-layout.md)) |
> | `hap_companion.py` | standalone pre-flight checks (the same filtering is already built into `hap_sync`) |

## 1. Install pysmb (once)

```bash
pip install pysmb
```

On Windows, if `pip` is missing ("No module named pip"), enable it first:

```bash
python -m ensurepip --upgrade
python -m pip install pysmb
```

## 2. Configure your two folders

Copy [`tools/hap_sync.json.example`](../tools/hap_sync.json.example) to `tools/hap_sync.json` and set
your paths. This file stays on your machine — it's git-ignored, so your personal paths never leave it.

```json
{
  "host": "192.168.1.28",
  "mac":  "80:56:F2:85:0E:27",
  "maps": [
    {"local": "D:/Music/Internal", "share": "HAP_Internal"},
    {"local": "D:/Music/External", "share": "HAP_External"}
  ]
}
```

- `host` — your HAP's IP. `mac` — its Ethernet MAC (only needed for `wake`).
- `maps` — one line per folder→share pair. Each local folder's contents go to the **root** of its
  share, so lay them out as `D:/Music/Internal/<Artist>/<Album>/<tracks>`.

### Optional: keep backup disks in step too

The same run can copy a folder to a local destination (a second disk, a third, as many as you
like) instead of a share. Write `dest` in place of `share`; in HAP Sync, pick **Local folder** in
the line's target box. The HAP lines always run first, then the copies:

```json
{"local": "D:/Music/External", "dest": "F:/Backup/External", "delete": "mirror"}
```

- A copy carries **every format** (only junk is left out) and compares size **and** modification
  time, so a re-tag that keeps the byte size is still copied. Copies keep their dates.
- `delete` says what happens to files that are in the copy but no longer in the source:
  `keep` never deletes (the default), `list` shows them in the plan, `mirror` deletes them so the
  copy matches the source exactly. Folders a mirror empties are removed.
- A mirror **holds its deletions back** when the source is empty, or when they would remove more
  than half of the copy (once it holds at least 20 files): that is a wrong or unplugged source far
  more often than a real clean-up. The plan says so; `sync --allow-mass-delete` lets them through.
- A destination whose drive is not there (disk unplugged) skips that line with one message; a
  destination folder that does not exist yet is created.

Nothing is ever deleted on the HAP itself.

## 3. Daily workflow

```bash
# ONE time (or after you've changed the HAP by other means): build the index cache.
python tools/hap_sync.py refresh        # full scan of the device — a few minutes on a big library

# Every time you add music:
python tools/hap_sync.py plan           # dry-run: shows exactly what's new (instant, from cache)
python tools/hap_sync.py sync           # transfers only the new/changed files
```

Useful flags/commands:

| Command | What it does |
|---|---|
| `plan` | preview only — never writes |
| `sync` | transfer new/changed files to all shares |
| `sync --only HAP_External` | just one share (or one local `dest`) |
| `sync --allow-mass-delete` | let a mirror delete more than half of a copy |
| `sync --dry-run` | same as `plan` |
| `sync --all` | also copy files normally flagged unsupported |
| `sync --covers source` | add a missing album cover first, in your folder ([below](#album-covers-musicbrainz)) |
| `sync --covers player` | the same, but only on the HAP's copy |
| `sync --covers source --covers-existing` | also for the albums already on the HAP |
| `sync --refresh` / `plan --refresh` | ignore the cache and re-scan the HAP first |
| `refresh` | rebuild the cache (full re-scan) |
| `list HAP_Internal` | list what's on a share |
| `wake` | Wake-on-LAN (if the HAP is in network standby) |
| `check` | is the HAP reachable? |

## The cache — why the first run is slow and the rest are instant

The HAP only speaks **SMB1**, and listing a real library (60–70k files) over SMB1 takes **several
minutes**. We don't want to pay that on every run, so `hap_sync` keeps a **cache of the remote file
index** (each file's path + size) on disk, in a git-ignored `.hap_sync_cache/` folder next to your
config:

- The **first** `refresh`/`sync` scans the device and writes the cache.
- After that, `plan` and `sync` read the cache **instantly** instead of re-listing.
- When `sync` uploads files, it **folds them into the cache** — so the next run already knows about
  them and still doesn't need to re-scan.
- If the HAP changed by some other route (you added files via FreeFileSync, or the device itself),
  run `refresh` (or `sync --refresh`) to rebuild the cache.
- Because the plan comes from the cache, it can list files for `HAP_External` while the HAP is
  not serving that share — typically a USB disk plugged in after start-up, which the HAP mounts
  only once you confirm a prompt on its **front screen**. Before uploading, `sync` checks that
  each share answers; one that does not is reported once and its files skipped, instead of every
  upload failing on its own.

Measured on a real unit: a full `refresh` took ~8 minutes (67,106 files); after that, `plan` ran in
**0.6 s** and a `sync` in ~8 s (almost all of it the actual upload).

## Album covers (MusicBrainz)

Sony switches Gracenote off for these players on **28 February 2027**, and with it the player's own
way of fetching album covers. What still works is what sits in the album folder: the indexer picks up
a `cover.jpg` / `folder.jpg` / `front.jpg` next to the tracks, or art embedded in the files
([`04-smb.md`](04-smb.md#cover-art)).

So `hap_sync` can add the missing ones. For each album folder it is about to copy that has neither a
cover image nor embedded art, it:

1. reads the artist and the album from the tags (album artist first), or from the folder names
   (`Artist/Album (1994)/`, a `CD1` folder skipped) when the tags say nothing;
2. looks the album up on [MusicBrainz](https://musicbrainz.org), and keeps the answer only when the
   artist and the title both match once case, accents and punctuation are set aside
   (`(2011 Remaster)` and `[Deluxe Edition]` are ignored too; `(Live)` and `(Taylor's Version)` are
   not);
3. takes the front cover from the [Cover Art Archive](https://coverartarchive.org) at its 500-pixel
   size, already a JPEG;
4. saves it as `cover.jpg` in **your** album folder, then copies it with the album, first, so the
   player finds it when it indexes the tracks.

```bash
python tools/hap_sync.py plan --covers source      # look up only: says what would be added, writes nothing
python tools/hap_sync.py sync --covers source      # add them to your folders, then sync
python tools/hap_sync.py sync --covers player      # leave your folders alone: the HAP's copy only
python tools/hap_sync.py sync --covers source --covers-existing   # albums already on the HAP too
```

Or once and for all in `hap_sync.json`: `"covers": "source"` (or `"player"`, or `"off"`, the
default) and `"covers_existing": true`. In HAP Sync, the same three choices are the boxes under the
options: **Add missing album covers**, **…only on the HAP's copy**, **…also for albums already on
the HAP**. The window remembers them.

What it never does:

- **touch an audio file.** It only ever adds a `cover.jpg`;
- **replace an image.** A folder with any `cover`/`folder`/`front` image, on your disk or on the HAP,
  is left alone, and so is an album whose tracks carry embedded art;
- **guess.** No match, two albums with the same name (a self-titled band with two self-titled
  records), or a near miss: the album is skipped and the log says why, naming the closest candidate
  so you can check it. Compilations without an album artist are skipped rather than credited to
  their first singer.

Good manners, as MusicBrainz asks: at most **one request per second**, a User-Agent naming the
project (no personal address), a timeout on every request. With no internet, the step says so once
and the sync goes on without it. Every answer is kept in `.hap_sync_cache/covers.json` (the images in
`.hap_sync_cache/covers/`), so a second run asks nothing again; an album that found no cover is asked
again after 30 days. An analysis does fill that cache, so the sync after it goes faster.

How long it takes: about two seconds per album the first time (one MusicBrainz request, one to the
archive, then the image). `--covers-existing` on a big library is a long first run (thousands of
albums, an hour or more), then nearly instant; **Stop** in HAP Sync interrupts it cleanly. For
albums that are only on the HAP, it reads the first tracks' tags over the share, a block at a time,
and sends the cover to the HAP's copy (there is no folder of yours to put it in).

Tags are read with the standard library: FLAC, MP3, M4A/ALAC, DSF, WAV and AIFF. Other formats fall
back on the folder names. There is no image library in this project, so covers are not resized: the
archive's 500-pixel JPEG is used as it is.

> **To check on a real player.** [`hap_fixit.py`](../tools/hap_fixit.py) records albums the player
> reported as coverless although a `cover.jpg` sat in their folder, which suggests the indexer may
> read embedded art only. If your covers do not show after a sync, that is the likely reason; please
> say so in an issue. An album already indexed may also need the player to re-index it.

## What counts as "junk" or "unsupported"

- **Junk (always skipped):** `*.ffs_tmp`, `*.ffs_lock`, `*.part`, `*.partial`, `*.tmp`,
  `*.crdownload`, `Thumbs.db`, `.DS_Store`, `desktop.ini`, AppleDouble `._*`.
- **Playable (copied):** FLAC, WAV, AIFF, ALAC, DSF/DFF (DSD), MP3, AAC/M4A, WMA, ATRAC.
- **Sidecars (copied, harmless — never indexed as tracks):** `cover.jpg`/`folder.jpg`, `.cue`,
  `.m3u`, `.log`, `.nfo`, `.pdf`, etc.
- **Unsupported (skipped unless `--all`):** anything else.

## Troubleshooting

- **"pysmb is required"** → `pip install pysmb` (see step 1; on Windows you may need `ensurepip` first).
- **First run is slow** → that's the one-time full scan; subsequent runs use the cache. See above.
- **A file didn't transfer / you changed the HAP elsewhere** → `sync --refresh` to rebuild the cache.
- **HAP asleep** → `python tools/hap_sync.py wake`, then sync.
- **Connection fails** → `python tools/hap_sync.py check`; confirm the IP in your config and that the
  HAP is on the LAN.

Background on the share layout, permissions, and the SMB security boundary: [`04-smb.md`](04-smb.md).
