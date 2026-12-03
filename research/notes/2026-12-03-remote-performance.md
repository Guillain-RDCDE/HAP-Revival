# Where the web remote's time goes, and what was done about it

Date: 2026-12-03
Player: HAP-Z1ES, firmware 19404R, on the owner's LAN, reached over Wi-Fi (ping to the player
31–110 ms, median about 60 ms; a wired client would see lower RPC times).
Everything measured was read-only: getters, `checkSameDatabase`/`downloadByDiff`, GET and HEAD.
App read: the same jadx output of `com.sony.HAP.HDDAudioRemote` 4.3.1 as
[2026-12-02](2026-12-02-album-queue-and-playlist-edit.md).

**Summary.** The player answers each getter in about 30 ms and overlaps requests well; the
remote was paying for six calls in a row on every refresh. Covers are full-size only (91 kB
typical, up to 3.7 MB) while the library copy already holds a 46-pixel thumbnail of each album,
which is all Sony's app uses in its lists. And **the player offers no diff**: every change, even
one play count, costs the whole 61 MB catalogue again. The remote now refreshes in 38 ms instead
of 224 ms, shows a page of covers in 0.3–0.6 s instead of 1.3–2.0 s, writes its own plays and
favourites into the copy instead of downloading it again, and downloads it in 13 s instead of 15.

## 1. Measurements

| What | Result |
|---|---|
| `hdd_browse.db`, one GET (61 186 048 B) | 15.2–17.1 s, 3.6–4.0 MB/s; time to first byte 18–125 ms: a static file, nothing prepared |
| `checkSameDatabase` / `downloadByDiff` | 37 ms / 34 ms (median of 5); `hap.xml` for the UDN 54 ms |
| `Accept-Encoding: gzip` | ignored (the file would gzip to 23 MB) |
| `Range` | honoured: `Accept-Ranges: bytes`, 206 with a correct `Content-Range` |
| Conditional GET on the file | `If-Modified-Since` gives 304; no ETag |
| Keep-alive | none: every reply carries `Connection: close` |
| 2 or 4 ranges side by side | 13.45 s / 13.55 s: the player's own disk is the limit beyond two |
| **Diffs** | copy at version 738116, player at 738156: `downloadByDiff` answered `all`; the player's `hdd_history.db` is 64 kB with **empty** `FTF080`/`FTF081`. No diff is offered |
| Getters (median of 10) | `getPlayingContentInfo` 33 ms, `getSystemInformation` 28, `getPowerStatus` 32, `getSoundSettings` 35, `getSleepTimer` 31, `getVolumeInformation` 30; outliers 280–500 ms |
| Six getters in a row / side by side | 189 ms / 105 ms |
| Concurrency | not serialised: one call 40 ms, two at once 50 ms, four at once 58 ms |
| `getVolumeInformation` on the Z1ES | always `volume: -1`, min/max -1: no volume stage |
| JSON-RPC batch (an array) | `internal server error`; no batching |
| Cover `contentdb/.../cover_art/A%07X` | 144 albums by HEAD: p10 24 kB, **p50 91 kB**, p90 240 kB, p99 3.1 MB, max 3.7 MB; 6 of 150 albums have none |
| Cover fetch | median 108 ms, max 511 ms (a 3.7 MB cover about 1 s); 6 covers 486 ms in a row, 308 ms side by side |
| Cover headers | no Last-Modified, ETag or Cache-Control; `If-Modified-Since` ignored; sometimes `image/png` |
| Smaller covers | none: `?size=`, `?width=`, `?w=&h=`, `?thumb=` return the same bytes; `images/thumbnail/` and `cover_art_thumbnail/` are 404; `avContent/storage/cover_art/A%08X` is the same full image |
| Thumbnails in the copy (`FT000A.PROP78D9`) | 5 833 albums, 1.6 kB on average, 8.8 MB in all |

What Sony's app does: its lists and grids only ever show the copy's thumbnail
(`ListConditionDao.selectThumbnailToBitmap`, used by the browse, search and track adapters); the
full cover is fetched for now-playing and the info screens, then shrunk on the phone
(`BitmapUtil.getImageUrl`). Its catalogue download is one plain stream
(`CommonControl.updateLocalDatabaseAll`).

## 2. What the remote does now

| Change | Where | Before → after (same player, same Wi-Fi) |
|---|---|---|
| `/api/state` reads only what can change on its own (now playing, power); model and firmware once; sound settings 30 s, sleep timer 10 s, both dropped at once by the remote's own changes and by any push from the player; no volume call on a player without a volume stage; the rest side by side | `tools/webui.py` `StateCache` | 224 ms → **38 ms** median per refresh, 6 → 2 player calls |
| Grids and lists start from the copy's thumbnail (local); only tiles big enough ask for the full cover, which fades in over it | `tools/web/index.html` `cv()` | a page of album tiles: 2.0 s → 1.2 s the first time |
| Covers kept on disk across restarts (30 days: the player gives no validator), memory bounded by bytes, 4 fetches at once | `tools/hap_weblib.py` `CoverCache` | the same page afterwards: **0.3–0.6 s**, also after a restart |
| The remote's own plays and favourites written into the copy as the player writes them (`PROP3046 + 1`, `PROPAA0E` = newest; `PROP087E`) | `LibraryCopy.record_play`, `mark_favorite` | a favourite or a play: a 15 s, 61 MB download → **none** |
| One full copy per sync at most (a play during the download no longer means a second 61 MB) | `hap_db.sync(max_full=1)` | worst case 30 s → 15 s |
| Syncs after playlist edits merged (8 s after the last edit); a sync every 2 hours for the rest | `LibraryCopy.request_sync`, `start_periodic` | one download per burst of edits instead of one per edit |
| The catalogue in two ranges side by side | `DatabaseClient.fetch` | 15.0 s → **13.1 s** (four runs) |
| The remote's own HTTP: gzip for the page and JSON, connections kept open (HTTP/1.1) | `tools/webui.py` | the page 348 kB → 106 kB; 120 albums 52 kB → 6 kB |

Not worth doing: keep-alive to the player (it always closes), JSON-RPC batching (refused), the
REST `contentplayer/v100/playinginfo` instead of the RPC (same 31 ms), cover size parameters
(none exist), more than two download ranges.
