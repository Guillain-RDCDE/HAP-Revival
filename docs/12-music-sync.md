# Getting music onto the HAP — `hap_sync` (a FreeFileSync replacement)

This is the practical guide to [`tools/hap_sync.py`](../tools/hap_sync.py): a small tool that copies
your music to the HAP-Z1ES / HAP-S1 and keeps it in sync — purpose-built for the HAP, so it does the
things a generic sync tool (FreeFileSync, rsync, drag-and-drop) can't.

> **Prefer a window to a command line?** [**HAP Manager**](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest)
> (`HAPManager.exe` on Windows, `HAP Manager.app` on macOS) drives this exact engine from its
> **Music** tab: it finds the device, remembers your two folders, Analyze, then Sync with a live
> progress bar. From the sources: `python tools/hap_manager.py`. Everything below applies equally —
> the window just drives the same code with buttons.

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
- **Finds the album covers that are missing** and adds them inside the files, where you choose:
  on the HAP only, in your files, or both. See [Album covers](#album-covers-musicbrainz) below.
- **Never deletes** anything on the HAP. Add/update only.

> A few small tools, easy to mix up — here's the split:
>
> | Tool | What it's for |
> |---|---|
> | **HAP Manager** | the program for Windows and macOS — `hap_sync` with buttons, a progress bar and auto-detect |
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
| `covers` | which albums lack a cover, and add them (asks where; [below](#album-covers-musicbrainz)) |
| `covers --apply player --yes` | the same without questions: `player`, `files` or `both` |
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
way of fetching album covers. The player shows only **artwork stored inside the music files**: a
`cover.jpg` next to the tracks is ignored (albums with one still show as coverless, measured on a
real unit; see [`04-smb.md`](04-smb.md#cover-art)).

If you prepare your files with care, most of your albums already carry their cover. So HAP Sync
starts by checking:

> 812 albums already have a cover. 4 don't: these, these and these. Where should their covers go?

In HAP Manager, that is the **Covers** tab: it opens on your last check and refreshes it quietly
in the background. Click **Check covers** to check again, read the sentence, look at the list
(sortable by any column), untick what you don't want, choose where, click **Apply**. From the
command line:

```bash
python tools/hap_sync.py covers                          # check, list, then ask where
python tools/hap_sync.py covers --apply files --yes      # no questions
```

**See them as pictures** *(2026-12-03)*. The list says what was found in words; the button
**See them as pictures** next to **Check covers** opens the same albums in your browser, as a grid:
each album with the cover proposed for it, ticked or not with a click, and a **Change** button for
the ones MusicBrainz got wrong or did not find. **Change** shows other covers for that album (and a
search box for other words), and takes any image of your own: drop it, paste it (Ctrl+V / ⌘V) or
pick the file; the page turns it into a JPEG of at most 1000 pixels. Then choose where and click
**Apply**, exactly as in the tab. The page is the web remote's **Covers** page
([`13-control-app.md`](13-control-app.md)); covers can be changed only from the computer running
HAP Manager, since they go into its files. Results appear while the check runs, and three albums
are looked up at once (MusicBrainz still gets one request a second; the archive's index, another
site, is fetched meanwhile).

**What the check does.** It reads the first tracks of every album folder (yours, or the HAP's over
the share when the album is only there) and counts the ones whose files already hold a picture. For
each album without one, it reads the artist and the album from the tags (album artist first), or from
the folder names (`Artist/Album (1994)/`, a `CD1` folder skipped), and looks it up on
[MusicBrainz](https://musicbrainz.org). It writes nothing.

- **Found**: the artist and the title both match once case, accents and punctuation are set aside
  (`(2011 Remaster)` and `[Deluxe Edition]` are ignored too; `(Live)` and `(Taylor's Version)` are
  not). Ticked.
- **Not sure**: a near miss, or two albums of the same name (a self-titled band with two self-titled
  records). The closest candidate is shown, **unticked**: tick it if it is right
  (`--include-uncertain` on the command line).
- **Not found**, **no artist or album name**, **format not supported**: listed, nothing to apply.

The cover is the [Cover Art Archive](https://coverartarchive.org)'s front image at 500 pixels,
already a JPEG. There is no image library in this project, so it is not resized; 500 px suits the
player.

**Where the covers go**: HAP Manager asks the first time you click **Apply**, in the window or
in the web page, with nothing chosen in advance, and remembers your answer for both. You can
change it at any time under *Where should the covers go?*.

If your music lives somewhere else and is copied to the HAP (a disk that is your reference, a
backup copy made from it), choose **In my files**: your files get the cover first, and your usual
sync carries it to the HAP and to your other copies. Writing on the HAP alone would make it differ
from your reference.

| Choice | What happens |
|---|---|
| **On the HAP only** (`player`) | Your files stay exactly as they are. The HAP's copies get the cover now, one file at a time (uploaded under a temporary name, then swapped in). HAP Sync remembers it, so the next sync does not copy your coverless file back over it, until you change that file yourself. |
| **In my files** (`files`) | Your files get the cover. Each one is first copied to `.hap_sync_cache/cover-backups/<date>/`. Then run a normal sync to send them to the HAP. |
| **Both** (`both`) | Your files (backed up first), and the HAP's copies right now. |

An album that is only on the HAP has no file of yours: **In my files** skips it and says so.
Your answer is kept in `hap_sync.json` (`"covers_apply"`, with `"covers_where_chosen": true` once
you have given it; until then nothing is assumed).

**What changed, and where.** After an Apply, the log (and the web page) says how many files
changed in your music and on the HAP, in which folders and shares, where your originals were
backed up, and where the full list is: `.hap_sync_cache/cover-changes-<date>.txt`, one path per
line, your files first, then the HAP's.

**What happens to a file.** The cover goes into the tags: a front-cover `PICTURE` block in FLAC, an
ID3v2 `APIC` frame in MP3 and DSF, a `covr` item in M4A/ALAC. The sound is never touched. The new file
is written beside the original, its audio is compared with the original's (FLAC: the STREAMINFO with
its MD5 and every byte of the frames; MP3 and DSF: every byte after or around the tag; M4A: the
`mdat` contents and where each chunk points inside them), its tags are read back, and only then does
it replace the original. If anything differs, nothing is replaced. WAV, AIFF, WMA, ATRAC and DFF are
listed as not supported and never touched; so are the rare variants that cannot be rewritten with
certainty (an ID3 tag with unsynchronisation or a CRC, a fragmented MP4).

Good manners, as MusicBrainz asks: at most **one request per second**, a User-Agent naming the
project (no personal address), a timeout on every request. When MusicBrainz says "slow down" (503),
HAP Sync waits 2, 5, then 10 seconds (or as long as the server asks) before skipping that album for
this run. With no internet, the check says so once and lists what it already knows. Answers are kept
in `.hap_sync_cache/covers.json` (the images in `.hap_sync_cache/covers/`), so a second check asks
nothing again; an album that found nothing is asked again after 30 days.

How long it takes: **seconds** (since HAP Manager 1.2.1). The check first asks the player for its
own catalogue, the file its database lives in (`hdd_browse.db`, see
[`hap_db.py`](../tools/hap_db.py)): it holds the whole folder tree and one small cover per album,
so every album the player already shows with a cover is settled without reading a single file.
The catalogue is downloaded once (about 15 s for 80 000 tracks); after that the player answers
"nothing changed" in half a second, or sends only what changed. Only the albums it is not sure
about are read: those without a cover, those it groups across several folders, those it has not
indexed yet. Measured on a 6 300-album library: 3.5 s for a check, against an hour before.
Albums only on the HAP are read over the network, a few seconds each the first time, then
remembered, and what a check learns is saved as it goes: a check you stop picks up where it was.
Looking up takes about two seconds per album without a cover. Applying to the HAP sends each file
of the album again, at the speed of a sync. **Stop** interrupts cleanly between albums.

## What counts as "junk" or "unsupported"

- **Junk (always skipped):** `*.ffs_tmp`, `*.ffs_lock`, `*.part`, `*.partial`, `*.tmp`,
  `*.crdownload`, `Thumbs.db`, `.DS_Store`, `desktop.ini`, AppleDouble `._*`.
- **Playable (copied):** FLAC, WAV, AIFF, ALAC, DSF/DFF (DSD), MP3, AAC/M4A, WMA, ATRAC.
- **Sidecars (copied, harmless — the indexer ignores them):** `cover.jpg`/`folder.jpg`, `.cue`,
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
