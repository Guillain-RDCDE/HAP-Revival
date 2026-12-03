# Playing a whole album, and editing a playlist: how Sony's app does it

Date: 2026-12-02
Player: HAP-Z1ES, firmware 19404R, on the owner's LAN.
APK: `com.sony.HAP.HDDAudioRemote` 4.3.1 (versionCode 20221122), 13,509,789 bytes, from APKMirror,
SHA-256 `e0e54c22748e257eab0dfe6a1e1091aba83000004eef45b38da82898dee8a190`. Signature checked with
`apksigner verify --print-certs`: v2 + v3, one signer, `O=Sony Corporation, L=Shinagawa-ku,
ST=Tokyo, C=JP`, certificate SHA-256 `0669a7a15364d591daf17962f8205fdc4229d6c129e55a7de61c9406aa59088b`,
the digest APKMirror publishes for this release. Decompiled with jadx 1.5.7 (release zip SHA-256
checked against GitHub's). The decompiled code is not in this repository; the quotes below are
short and point at `file:line` in the jadx output.

**Summary.** Both were possible all along.

- **A whole album (or playlist, or any list) plays as one queue in two calls**: quick-play the
  track to start with, then fill the queue it created with `createPlaylist` and an empty `params`.
  The earlier attempt (2026-08-30, [docs/03](../../docs/03-network-api.md)) stopped after the first
  call, which is why it only ever got a one-track queue.
- **A track is removed from a playlist** with `updatePlaylist`, type 1, at its position; **moved**
  with types `1,0` in one call; a whole playlist is **rewritten** in one call with types `2,0,0…`.
  The same calls edit the play queue.

Everything below was run on the real player and read back.

## 1. What the app does

### 1.1 Playing a list

`Common.java` (`jp/co/sony/lfx/anap/entity/`) builds the list of tracks from the app's local
copy of the library (album, artist, genre, playlist, folder…), then calls
`CommonControl.createPlayingListAndQuickPlay(context, id, startPos, count, type, sensMeID)`
(`Common.java:1280` and its copies, one per list kind). `type` is the `playbackControlMode`:
`"track"` for every library list (`Common.java:1159`, `1469`, …), `"folder"` for folder browsing
(`Common.java:2718`, `3085`), plus SensMe and radio variants.

The message (`CommonControl.java:1821`):

```java
String uri = "audio:track?id=" + id;
paramsObjs.put(PARAMS_GET_PLAYING_CONTENT_INFO_URI, uri);
paramsObjs.put(PARAMS_GET_PLAYING_CONTENT_INFO_LIST_INDEX, playPos);
paramsObjs.put(PARAMS_CREATE_PLAYING_LIST_AND_QUICK_PLAY_LIST_COUNT, allCount);
paramsObjs.put("playbackControlMode", playbackType);
```

The reply's `uri` gives the queue id (`CommonControl.java:845`, `GetIntFromUri(…, "id")`). Then,
in `onPostExecute`, the app starts a second task, `CreatePlayQueueTask` (`Common.java:4196`,
class at `4213`), which calls `CommonControl.createPlayinglist(context, array, listId)`
(`Common.java:4233`, method at `CommonControl.java:890`), retried up to three times a second
apart. Its message (`CommonControl.java:1872-1889`):

```java
obj.put("data", "playingListId=" + listId + "&" + PLAYLIST_TRACK_IDS + "=" + sb.toString() + "&" + PLAYLIST_POSITIONS + "=" + sb2.toString());
obj.put(API_METHOD, METHOD_CREATE_PLAYLIST);
obj.put(API_PARAMS, params);   // an empty JSONArray
```

`PLAYLIST_TRACK_IDS` is `"trackIds"` (`CommonControl.java:411`); the ids are every track of the
list, the starting one included, and the positions `0..n-1`.

There is no album, folder or playlist uri: the app always sends tracks.

### 1.2 Editing a playlist or the queue

All edits are `updatePlaylist` v1.0 with a top-level `data` string. The uri is
`database:list?id=P&originalVersion=V` for a user playlist, `audio:list?id=L&originalVersion=V`
for the play queue (`CommonControl.java:897`, `954`: same builder, `scheme` `"audio"` or
`"database"`). The builder (`CommonControl.java:1901-1926`) joins one type, one id and one
position per entry:

```java
jSONObject.put("data", "types=" + sbTypes.toString() + "&" + PLAYLIST_TRACK_IDS + "=" + sb.toString() + "&" + PLAYLIST_POSITIONS + "=" + sb2.toString());
```

The types are named in `EditListInfo.java:5-9`: `ADD_TYPE = 0`, `DEL_TYPE = 1`,
`ALLDEL_TYPE = 2`, `ADD_NEXT_TYPE = 3`, `ADD_LAST_TYPE = 4`. Where they are used:

| Action in the app | Entries | Where |
|---|---|---|
| Remove a track from a playlist | `(1, trackId, position)` | `TracksContextDialogFragment.java:1366` |
| Remove a track from the queue | `(1, trackId, position)` on `audio:list` | `TracksContextDialogFragment.java:162` |
| Drag a queue row | `(1, -1, from)`, `(0, trackId, to)` | `PlayQueueListView.java:80-81` |
| Save an edited playlist | `(2, -1, -1)` then `(0, id, 0)`, `(0, id, 1)`… | `EditPlaylistsFragment.java:444-448` |
| Add to the queue, next / last | one type 3 or 4, ids `a,b,c`, positions `0,1,2` | `Common.java:5111`, builder `CommonControl.java:1938-1960` |

The queue's id and version come from `getPlayingContentInfo`: `playlistUri`
(`audio:playinglist?id=L`) and `playlistModifiedVersion` (`CommonSoundInfo.java:598-599`).
Creating a playlist can carry its tracks at once (`CommonControl.java:1972`:
`"trackIds=…&positions=…"` next to `params: [{"name": …}]`). Rename is `updatePlaylist` with a
`name` and no `data` (`CommonControl.java:2027`).

The player's own page (`HAP_app.html`, port 60100) agrees: queue delete
`types=1&ids=-1&positions=P` (line 5147), queue move up/down `types=1,0&ids=-1,T&positions=P,P∓1`
(lines 5179, 5210), playlist rewrite `types=2,0,0…&trackIds=-1,…&positions=-1,…` (line 5643),
and a captured iOS request appending a whole album to the queue in one call,
`types=4&ids=2161,…,2168&positions=-1` (line 6001). It uses `ids` where the app uses `trackIds`;
the player takes both (2.4).

## 2. Live results

Calls strictly one at a time, at least 0.5 s apart. Ids below are the player's own; names left
out. Album A: 6 tracks (the album that was in the queue when we arrived). Album B: 10 tracks.

### 2.1 Album B as a queue, from its first track

```text
>> {"method":"createPlayingListAndQuickPlay","id":1,"params":[{"uri":"audio:track?id=217339","listIndex":0,"listCount":10,"playbackControlMode":"track"}],"version":"1.0"}
<< {"result":[{"playbackControlMode":"track","uri":"audio:playinglist?id=70"}],"id":1}
>> {"method":"createPlaylist","id":1,"params":[],"version":"1.0","data":"playingListId=70&trackIds=217339,217340,217341,217342,217343,217344,217345,217346,217347,217348&positions=0,1,2,3,4,5,6,7,8,9"}
<< {"result":[{}],"id":1}
```

Then `GET /sony/contentplayer/v100/playqueue` read `"playlistid": 70, "number_of_tracks": 10,
"version": 74`, and `getPlayingContentInfo` `"state": "PLAYING", "listCount": 10, "listIndex": 0,
"uri": "audio:track?id=217339", "playbackControlMode": "track"`. `setPlayNextContent` twice and
`setPlayPreviousContent` once gave `listIndex` 1, 2, 1, on tracks 217340, 217341, 217340.

### 2.2 From the middle

`listIndex: 4` on track 217343 with the same fill: playing at `listIndex` 4 in a 10-track queue,
`playqueue/tracks` in album order; previous went to `listIndex` 3, track 217342.

### 2.3 What matters and what does not

- **Without the second call the queue holds one track**: right after a quick-play,
  `getPlayingContentInfo` read `"listCount": 0` and `playqueue` `"number_of_tracks": 0`; after
  the fill, 10. This is the 2026-08-30 result, explained.
- **`listCount` is ignored**: quick-play with `listCount: 1`, then a 10-track fill: 10 tracks.
- **The queue id**: the reply said `playinglist?id=70` every time, while the queue was sometimes
  71. Filling with 70 or 71 both worked, and the queue then took the id sent. Use the reply's id,
  as the app does.
- **The reply can take 25-30 s** now and then (once for the quick-play, once for a queue move);
  most calls answer in under a second.
- **`pausePlayingContent` right after a quick-play** answered `[1, "Any"]`; the same call a few
  seconds later paused. Wait before pausing a list just started.
- **The player lists an album's tracks out of order**: `audio/albums/<id>/tracks` gave album A as
  tracks 1, 6, 5, 3, 4, 2. Sort by `disk_number`, then `track_number`.

### 2.4 The disposable playlist "HAP-Revival test"

Created with its tracks in one call, edited, played, deleted. The owner's own playlist (id 1,
45 tracks, version 45) and the automatic ones were the same before and after.

```text
>> {"method":"createPlaylist","params":[{"name":"HAP-Revival test"}],"version":"1.0","data":"trackIds=217339,217340,217341,217342,217343&positions=0,1,2,3,4"}
<< {"result":[{"uri":"database:list?id=2&originalVersion=0"}],"id":1}
   tracks: [217339, 217340, 217341, 217342, 217343]

>> updatePlaylist database:list?id=2&originalVersion=0   data "types=1&trackIds=217340&positions=1"
<< {"result":[{"uri":"database:list?id=2&originalVersion=1"}],"id":1}
   tracks: [217339, 217341, 217342, 217343]                       (removed by id and position)

>> updatePlaylist database:list?id=2&originalVersion=1   data "types=1&trackIds=-1&positions=3"
<< {"result":[{"uri":"database:list?id=2&originalVersion=2"}],"id":1}
   tracks: [217339, 217341, 217342]                               (the position alone is enough)

>> updatePlaylist database:list?id=2&originalVersion=2   data "types=1,0&trackIds=-1,217339&positions=0,2"
<< {"result":[{"uri":"database:list?id=2&originalVersion=3"}],"id":1}
   tracks: [217341, 217342, 217339]                               (moved from 0 to 2)

>> updatePlaylist database:list?id=2&originalVersion=3   data "types=2,0,0,0&trackIds=-1,217342,217339,217341&positions=-1,0,1,2"
<< {"result":[{"uri":"database:list?id=2&originalVersion=4"}],"id":1}
   tracks: [217342, 217339, 217341]                               (cleared and rewritten)

>> updatePlaylist database:list?id=2&originalVersion=4   data "types=4&trackIds=217344,217345,217346&positions=0,1,2"
<< {"result":[{"uri":"database:list?id=2&originalVersion=5"}],"id":1}
   tracks: [217342, 217339, 217341, 217344, 217345, 217346]       (three appended in one call)

>> updatePlaylist database:list?id=2&originalVersion=5   data "types=4&ids=217347,217348&positions=0,1"
<< {"result":[{"uri":"database:list?id=2&originalVersion=6"}],"id":1}
   tracks: [… 217346, 217347, 217348]                             (`ids` works as well as `trackIds`)

>> updatePlaylist database:list?id=2&originalVersion=0   data "types=1&trackIds=-1&positions=0"
<< {"id":1,"error":[1,"Any"]}                                     (stale version: refused, unchanged)
```

Each edit took 20-26 s to answer, the create 1.7 s. The playlist then played as a queue with the
two calls of 2.1 (8 tracks, `listIndex` 0, next went to 1), and was deleted:

```text
>> {"method":"deletePlaylist","params":[{"uri":"database:list?id=2"}],"version":"1.0"}
<< {"result":[],"id":1}
```

**This corrects [docs/21](../../docs/21-playlists-and-hap-list.md)**: what added nothing on
2026-11-29 was `types=4,4&ids=a,b` — the type repeated. One `types=4` with several ids appends
them all, and a playlist can be created with its tracks. The pacing advice stands.

### 2.5 The play queue

Same calls on `audio:list?id=70&originalVersion=<playlistModifiedVersion>`:

| `data` | Queue after |
|---|---|
| `types=1&trackIds=217348&positions=9` | the 10th track gone (version 76 → 77) |
| `types=1,0&trackIds=-1,217341&positions=2,5` | track 3 moved to the 6th place |
| `types=4&trackIds=217348,217339&positions=0,1` | both appended at the end |

The reply names the queue under `database:` (`database:list?id=70&originalVersion=77`).

### 2.6 Not the way: `contentplayer/v100/operation`

`HAP_app.html` also plays lists with `POST /sony/contentplayer/v100/operation`,
`{"method":"playcontent","content_url":<a contentdb tracks url>,"content_type":"track","play_type":"now","firstplay_index":1,…,"version":"1.1"}`
(`list_play`, line 2391). With album B's `tracks_url` the player answered
`400 {"error_code": 400, "description": "Bad Request"}` and changed nothing. Not explored further:
the JSON-RPC route works.

### 2.7 How the player was left

When we arrived it was paused on track 1 of album A, in a 6-track queue built from the front
panel. At the end the same queue was rebuilt with the two calls (album A, from track 1) and
paused. A few minutes later it was playing again from that queue, started by someone else; it
was left playing.

### 2.8 Appending 100 tracks in one call: not settled yet

Same evening, same rules (one call at a time, at least 0.5 s apart, 180 s timeouts). The owner's
playlist 1 (45 tracks, version 45) and the four automatic ones (100 tracks each, version 0) were
read before and after.

- A disposable empty playlist was created with a name and no `data`:
  `createPlaylist` answered `database:list?id=2&originalVersion=0` in 0.6 s, 0 tracks.
- ONE `updatePlaylist` on `originalVersion=0` with `data` `types=4&trackIds=<100 ids>` and
  **no `positions`** answered `{"error":[1,"Any"]}` in 0.1 s; read back: 0 tracks, version 0.
  So `positions` is **needed** (or at least its absence alone makes the call fail): every working
  call so far carried one position per id.
- The same 100 ids **with** `positions=0..99` (the form Sony's app sends, proven with 3 and 10)
  was **not sent**: the session stopped at the first refusal, as the test rules ask. The 150 test
  was not run either.
- The test playlist (still empty) was deleted (`deletePlaylist`, `{"result":[]}`). Afterwards the
  playlist list was identical (ids, versions, counts) and playlist 1 held the same 45 tracks in
  the same order.

Still to do: one `types=4&trackIds=<100>&positions=0..99` on a fresh test playlist, then 150.
Until then the clients' append chunk stays at 100 (the Android hapkit `APPEND_CHUNK`), proven
only up to 10 ids per call; every client must keep sending `positions`.

## 3. What is still not possible

- Starting playback from an album, folder or playlist **uri**: there is none; send the tracks.
- Reading the order of an album from the player directly: sort the tracks yourself.
- Editing the automatic playlists (ids −1…−4).
