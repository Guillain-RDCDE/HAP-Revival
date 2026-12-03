# The library database in one download: `downloadByDiff` works

Date: 2026-12-02
Player: HAP-Z1ES, firmware 19404R, on the owner's LAN.
App read: `com.sony.HAP.HDDAudioRemote` 4.3.1, the jadx output described in
`2026-12-02-album-queue-and-playlist-edit.md` (APK version, signature and jadx build are given there). The
decompiled code is not in this repository; the quotes below are short and point at `file:line`.

**Summary.** The player hands over its whole library database at the first try, as Sony's app
gets it: one JSON-RPC call returns a URL, one GET returns a 61 MB SQLite file, in about 15 s. The
"empty `location`" that blocked this path since 2026-05-25 was never the player's doing: **every
request sent in May had lost the `<udn>?dbType` part of its URI** before it left the PC. With
`dbType` in the URI, every variant answers, headers or not, `originalVersion` 0 or -1.

The REST harvest of the same library took 92 minutes
([2026-08-29](2026-08-29-contentdb-was-never-dead.md)). Updates afterwards are a small diff file
replayed onto the copy.

> **Correction (2026-12-03).** In practice the player offers no diff: a copy 40 versions behind
> got `all`, and the player's `hdd_history.db` had empty `FTF080`/`FTF081` tables. Every change
> costs the whole file again. What the web remote does about it:
> [2026-12-03-remote-performance.md](2026-12-03-remote-performance.md).

## 1. The May bug, found in our own captures

The URIs actually sent on 2026-05-25, from `research/captures/call-database-*.json`:

```text
2 × "database:=hdd"
2 × "database:=hdd&dbSerial=0&originalVersion=0"
1 × "database:=hdd&dbSerial=1&originalVersion=1"
```

The device UDN and `?dbType` are missing: the string was most likely built in a PowerShell
double-quoted string, where `$uuid?dbType` reads as one variable name (`?` is legal in PowerShell
names), which is undefined and expands to nothing. The player then sees no `dbType`, and answers
exactly what May recorded. Replayed today, one call each:

```text
>> {"uri":"database:=hdd&dbSerial=0&originalVersion=0"}
<< {"dbType": "", "type": "all", "location": ""}
>> {"uri":"database:<udn>?dbType=hdd&dbSerial=0&originalVersion=0"}
<< {"dbType": "hdd", "type": "all", "location": "http://<ip>:60200/sony/database/storage/hdd_browse.db"}
```

The empty `dbType` in the reply was the clue all along: the player echoes the `dbType` it parsed.

What does **not** matter (each tried, one call at a time, after the first success):

| Variable | Result |
|---|---|
| `x-hap-device-id`, `User-Agent`, `Accept-Encoding: *` (Android's headers) vs none | same answer |
| `originalVersion=-1` (the app's first call) vs `0` | same answer |
| the UDN: real, lower-case, or empty (`database:?dbType=hdd…`) | same answer |
| a preflight call (`getSystemInformation`, `getPowerStatus`, the radio DB) | not needed |
| polling / waiting for the file | not needed: the URL answers at once |

`getMethodTypes` on `/sony/database` returns `{"results": []}`, as on every service.

## 2. What the app sends, first connection to first download

All requests carry `Accept-Encoding: *`, `Content-Type: application/json` and
`x-hap-device-id: Android:<os>:<app version>:<yyyyMMddHHmmss>_<wifi mac>` (`CommonHTTP.java:224-226`,
value built at `MainActivity.java:432`). The base URL is `X_ScalarWebAPI_BaseURL` from `hap.xml` plus
`/` (`SettingConnectionFragment.java:209`); the UDN is the root device's, with `uuid:` cut by
`substring(5)` (`CommonControl.java:1790`, `1808`).

1. `system/getSystemInformation` (`SettingConnectionFragment.java:354-356`), then again inside
   `Common.checkGenerationAndDatabaseRefresh` (`Common.java:4411`) to compare generations.
2. `system/getPowerStatus` (`SettingConnectionFragment.java:690`). Only `"active"` goes on
   (`CommonControl.java:3004`); a standby player gets the "wake it up" dialog.
3. `database/downloadByDiff` with `dbType=radio&dbSerial=&originalVersion=-1`
   (`CommonControl.java:657`), then a GET of its `location` (the web-radio DB).
4. `database/downloadByDiff` with `dbType=hdd&dbSerial=0&originalVersion=-1`
   (`CommonControl.java:590`; the empty serial becomes `"0"` at 584, the modify number stays -1),
   10 s timeout (`CommonControl.java:3346`), then a GET of `location` with a 20 s connect and 2 min
   read timeout (`CommonControl.java:3257-3260`), streamed straight into the app's database file.
5. Every 10 s afterwards, `checkSameDatabase` with the copy's serial and version
   (`CommonSoundInfo.java:1348-1356`, `wait(10000)` at 1368). Its `type` drives
   `getDatabaseStatus` (`CommonControl.java:3020`): `"diffAuto"` is fetched and replayed at once,
   anything else marks the copy stale until the next `updateLocalDatabase`.

The loop in `updateLocalDatabase` (`CommonControl.java:578-617`): `"all"` → replace the file;
`"diff"`/`"diffAuto"` → replay; if the replay fails (`result == 1`), ask again with `"0", 0` and take
the full file. The 2026-05-25 note read this as "a full download after every diff"; it is only after
a failed one.

Nothing in the app registers the device, opens a session or asks the player to build anything.

## 3. Live results

All calls one at a time, a few seconds apart, read-only (`checkSameDatabase`, `downloadByDiff`,
GETs of the two files, a handful of `contentdb` GETs for comparison). Playback was not touched.

### 3.1 The full file

```text
>> {"method":"downloadByDiff","params":[{"uri":"database:<udn>?dbType=hdd&dbSerial=0&originalVersion=-1"}],"id":1,"version":"1.0"}
<< {"result": [{"dbType": "hdd", "type": "all", "location": "http://<ip>:60200/sony/database/storage/hdd_browse.db"}], "id": 1}   (0.15 s)
GET /sony/database/storage/hdd_browse.db
<< 200, Content-Type application/octet-stream, Accept-Ranges: bytes, Last-Modified <today>,
   Content-Length 61181952
```

- **61 181 952 bytes in 14.6 s** (first byte 0.13 s, 4.2 MB/s); 13.0 s on a second run.
- SQLite, page size 4096, journal mode `delete`, `PRAGMA integrity_check` = `ok`.
- It is `hdd_browse.db`, the file read off the disk on 2026-06-02: **the schema is identical** to
  [`../db-schema/hdd_browse.schema.sql`](../db-schema/hdd_browse.schema.sql) (statement-by-statement
  diff, no differences).
- `FTF0FF` (the app's "define" table, `CommonDao.java:186`): id 0 = modify number (`738049`),
  id 1 = serial (`20191008090815`, the database's creation time), id 256 = `ver 14.00`. These two are
  what the next request sends.

| Table | Entity | Rows today | Rows on 2026-06-02 (disk) |
|---|---|---|---|
| `FT0002` | tracks | 79 964 | 77 668 |
| `FT5202` | artists | 22 096 | 21 849 |
| `FT6F02` | composers | 7 229 | 7 167 |
| `FT0000` | folders | 7 626 | 7 409 |
| `FT000A` | albums | 5 833 | 5 677 |
| `FT4502` | genres | 625 | 622 |
| `FT7002` | lyricists | 1 | 1 |
| `FTF003` / `FTF004` | playlists / their tracks | 1 / 45 | 0 / 0 |

**Thumbnails** (`FT000A.PROP78D9`): 5 511 of 5 833 albums have one (`PROPAA10` agrees), all JPEG
(`FFD8FFE0`), **46 × 46 px, 755 to 2 455 bytes, 1 595 on average, 8.8 MB in all** — so 14 % of the
file. Full-size art stays on the player: the `contentdb` image URL is
`…/audio/albums/images/cover_art/A` + the album id in 7 hex digits (album 9907 → `A00026B3`).

**Favourites**: `FT0002.PROP087E = 1` on 399 tracks; `services/favorite/tracks` reports `total: 399`
and its first three tracks have `PROP087E = 1`.

**One id space**: album 9907 and track 140293 read the same over `contentdb` and in the file (name,
year, track count, summed duration, disc and track numbers, artist id, bit rate, sample rate); artist
2885's `number_of_tracks` (48) is the count of its rows in `FT0002`. Codec codes map to the REST
`codec_type` as 49 `flac`, 81 `mp3`, 97 `aac`, 65 `alac`, 129 `wma`, 17 `wav`, 33 `aiff`, 0 `""`
(one track of each, read live). `PROP58DF` is `playable`.

### 3.2 Up to date, and a diff

```text
checkSameDatabase  dbSerial=20191008090815&originalVersion=738049
<< {"isSameVersion": true, "type": "none", "isSameName": true}
downloadByDiff     (same)
<< {"dbType": "hdd", "type": "none", "location": ""}

checkSameDatabase  originalVersion=738040
<< {"isSameVersion": false, "type": "diff", "isSameName": true}
downloadByDiff     originalVersion=738040
<< {"dbType": "hdd", "type": "diff", "location": "http://<ip>:60200/sony/database/storage/hdd_history.db"}
GET hdd_history.db   65 536 bytes, 0.15 s

downloadByDiff     originalVersion=737000        (older than the history)
<< {"type": "all", "location": ".../hdd_browse.db"}
checkSameDatabase  dbSerial=0&originalVersion=-1
<< {"isSameVersion": false, "type": "all", "isSameName": false}
```

So an empty `location` is normal in exactly one case: `type: "none"`.

The diff file is the player's `hdd_history.db` ([`../db-schema/hdd_history.schema.sql`](../db-schema/hdd_history.schema.sql)),
whatever version is asked: it holds the **last 61 statements** (history ids 737 989 – 738 049, 188
parameters), and the client replays those above its own version — `HistoryDao.java:23`:
`… FROM FTF080 WHERE ? < HISTORYID ORDER BY HISTORYID`, parameters from `FTF081` by history id in
order (`HistoryDao.java:26`), a blob when there is one, else the text (`CommonControl.java:3381-3392`),
then `FTF0FF` id 0 is set to the last id (`HistoryDao.java:27`). A version older than the window
gets `"all"`. `FTF080.PROPC034 = 1` marks the automatic statements (play counts:
`UPDATE FT0002 SET PROP3046=PROP3046+1,PROPAA0E=? WHERE PROP3601=?`) — the `"diffAuto"` case.
The others seen are playlist edits (`INSERT INTO FTF004 VALUES(?,?,?)`, `DELETE FROM FTF003 …`): today's
album-queue session, replayed.

Replaying the last four statements onto a copy whose version was set back to 738 045 applied 4
statements, raised one track's play count by one, created and deleted the test playlist, and left
the version at 738 049, every count unchanged — what the player itself did.

A real "the library moved while I was away" diff was not observed: nothing changed on the player
during the session, and the test stays read-only. The replay is covered by the tests instead.

### 3.3 Next to the REST API

Same session, sequential: `contentdb` `audio/albums/9907` 30.8 s (cold), `audio/artists/2885`
19.8 s, `services/favorite/tracks?limit=3` 2.3 s, `audio/tracks/<id>` 0.13 – 0.21 s each once warm.
The whole file in 15 s holds every album, artist, track, playlist and favourite. Queries on the copy
(`tools/hap_db.py`, stdlib `sqlite3`, this Mac): all 5 833 albums with counts and durations 0.8 s,
all 22 096 artists 0.2 s, all 79 964 tracks with their album, artist and genre 1.8 s, one album's
tracks 0.07 s.

## 4. Nothing here writes

The database service has no write method in the app: `checkSameDatabase` and `downloadByDiff` are
the only two it calls (`CommonControl.java:168-174`). Edits go through `avContent`
(`createPlaylist`, `updatePlaylist`, `editContentInfo`), which then show up in the history file. No
"rebuild" or "create" call exists in the app, so none was looked for on the player.

## 5. Porting recipe (Swift HAPKit, Kotlin hapkit)

1. **UDN.** `GET http://<ip>:60100/hap.xml`, take `<UDN>`, drop `uuid:`. The player does not check
   it today, but send it: it is what the app sends.
2. **Ask.** `POST http://<ip>:60200/sony/database`, body (no `Expect: 100-continue`, which the player
   refuses with 417):

   ```json
   {"method":"downloadByDiff","params":[{"uri":"database:<udn>?dbType=hdd&dbSerial=<S>&originalVersion=<V>"}],"id":1,"version":"1.0"}
   ```

   First time `S = "0"`, `V = -1`. Afterwards, from the copy:
   `SELECT PROPFFF0 FROM FTF0FF WHERE PROP3601=0` → V, `SELECT PROPFFF1 FROM FTF0FF WHERE PROP3601=1` → S.
   Headers: `Content-Type: application/json`; `x-hap-device-id` is optional (the app sends
   `Android:…`; do not send it on `getContentList`, docs/16-gotchas.md). **Build the URI with
   string formatting that cannot eat `?`**, and check the reply's `dbType` is `"hdd"`: `""` means
   the URI was mangled.
3. **Answer** is `result[0] = {dbType, type, location}`:
   - `"none"` — up to date, stop.
   - `"all"` — `GET location` (absolute URL on port 60200, `application/octet-stream`,
     `Content-Length`, `Accept-Ranges: bytes`) into a temporary file; check the length; open it,
     `PRAGMA quick_check`; then atomically replace the copy. ~60 MB for 80 000 tracks; give it a
     2-minute read timeout like the app, more on Wi-Fi.
   - `"diff"` / `"diffAuto"` — `GET location` (~64 KB), open it, check
     `FTF0FF` id 1 text equals your serial, then in one transaction on the copy:
     for each `SELECT PROP3601, PROPC031 FROM FTF080 WHERE PROP3601 > V ORDER BY PROP3601`, bind the
     parameters `SELECT PROPC032, PROPC033 FROM FTF081 WHERE PROPC030 = <id> ORDER BY PROP3601`
     (blob if non-empty, else text, else null) and execute; finally
     `UPDATE FTF0FF SET PROPFFF0 = <last id> WHERE PROP3601 = 0`. Accept only INSERT / UPDATE /
     DELETE / REPLACE. If anything fails, roll back and ask again with `S = "0"`, `V = -1`.
4. **Ask once more** after a download: if the library changed while the file was being read, the
   answer is a diff or `"all"` again; repeat until `"none"` (bound it: 3 rounds).
5. **Stay current** by polling `checkSameDatabase` (same URI) every 10 s while the app is in front,
   as Sony's does; `isSameVersion: false` → run step 2. Its `type` tells in advance which answer
   `downloadByDiff` will give.
6. **Open** with the platform SQLite (`SQLite3` C API / GRDB on iOS, `android.database.sqlite` or
   Room's raw queries on Android), read-only for browsing. The file is plain SQLite 3, no
   extension, no encryption. Tables and columns: [`../db-schema/hdd_browse.schema.sql`](../db-schema/hdd_browse.schema.sql)
   and [`../../tools/hap_db.py`](../../tools/hap_db.py) `Catalog`, which turns rows into the
   `contentdb` JSON shapes:
   - album: `FT000A` (`PROP3601` id, `PROP7020` name, `PROP6844` year, `PROP7055` album artist,
     `PROP7065` sort key, `PROP78D9` thumbnail JPEG); track count and duration are
     `count(*)`/`sum(PROP3047)` of `FT0002` grouped by `PROPB2BB`.
   - track: `FT0002` (`PROP7020` title, `PROP2053` track, `PROP10A3` disc, `PROP3047` seconds,
     `PROPB2BB` album, `PROP7052` artist, `PROP7045` genre, `PROP304B` codec, `PROP3048` Hz,
     `PROP10DE` bits, `PROP304C` bit/s, `PROP087E` 1 = favourite, `PROP3046` plays, `PROP58DF`
     playable, `PROP7007` file name). Sort an album by disc, then track number: the player's own
     `audio/albums/<id>/tracks` does not.
   - artist `FT5202`, genre `FT4502`, playlist `FTF003` (`PROP106E` count, `PROPAA70` version),
     playlist tracks `FTF004` (`PROP3601` track, `PROP3006` playlist, `PROP2053` position). The four
     automatic playlists (ids -1 … -4) are not in the file.
   - The track id is the `N` of `audio:track?id=N`: play straight from the copy.
   - Text is UTF-8 with the odd Latin-1 byte (docs/16-gotchas.md): decode leniently.
7. Keep the copy in the app's cache, not in backups: it is the owner's library and it can always be
   downloaded again.

## 6. What remains

- A diff produced by a real library change (an import, a tag edit) was not observed live; the
  replay is the app's, tested on a synthetic file and on the tail of today's history.
- The radio DB (`dbType=radio`, `netradio_browse.db`) answers the same way; not explored.
- `hdd_browse_for_disp.db` exists on the disk; the service serves `hdd_browse.db`.
- The HAP-S1 was not tried.

Code: [`../../tools/hap_db.py`](../../tools/hap_db.py), tests in
[`../../tests/test_hap_db.py`](../../tests/test_hap_db.py).
