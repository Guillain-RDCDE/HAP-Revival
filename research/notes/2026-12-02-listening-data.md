# What the player knows about our listening

**Date**: 2026-12-02
**Status**: ✅ Measured live on the reference HAP-Z1ES (`19404R`), read-only: GETs only, one at a
time, plus one notification subscription that lapses on its own. Nothing played, paused, written
or reconfigured.

The question, for the [smart lists](../../docs/23-smart-lists.md): what does the player record
about what we listen to, and how much of it can a phone read back? Short answer: **a play counter
on every track, and the last 100 tracks played, in order. No timestamp anywhere.**

## Where it lives

The on-disk catalogue has had the column all along: `FT0002.PROP3046`, commented *playing count* in
[`hdd_browse.schema.sql`](../db-schema/hdd_browse.schema.sql), indexed. There is no date column
next to it, and `hdd_history.db` (FTF080/FTF081) holds the definitions of the automatic lists, not a
play log: its tables were empty on the disk we read in June.

Over the network, every track object of the REST library API carries it as `number_of_plays`:
`audio/tracks`, `audio/albums/{id}/tracks`, `audio/tracks/{id}`, `audio/playlists/{id}/tracks`.
The JSON-RPC now-playing (`getPlayingContentInfo`) and the REST `…/playinginfo` do not.

## The four automatic lists

`GET /sony/contentdb/v100/audio/playlists` (61.8 s cold) lists them with negative ids, each
`number_of_tracks: 100`, `version: 0`:

| Id | Name | Content measured | Order | Read time |
|---|---|---|---|---|
| `-1` | Newly Added | 100 tracks | not studied | — |
| `-2` | Most Played | 100 tracks, `number_of_plays` 22 down to 5 | **by play count, descending**; ties in no stable order (43 ascending, 44 descending track ids) | 13.5 s |
| `-3` | Least Played | 100 tracks, all at 0 plays, from 29 albums | arbitrary: with 78 000 unplayed tracks it is a sample, not a ranking | 22.4 s |
| `-4` | Recently Played | 100 distinct tracks, 465 minutes of music | **most recent first**: every album appears as a run of descending track numbers (6, 5, 4, 3, 2, 1), discs in reverse too | 17.7 s |

**100 is a hard cap.** `limit=1000` returns the same 100; `offset=100` returns `{}`. Nothing older
than the 100th track is reachable through these lists.

**Recently Played holds each track once**, at its latest play: a track played twice since the
last reading appears once.

## Measuring what changed: a diff against an earlier full reading

The library harvest of 29 November, 00:45 (`hap_library.py harvest`, 92 minutes) gave the counters
of all 79 894 tracks. Compared with today, 2 December, 12:33:

- The library then: **79 894 tracks, 17 549 artists, 5 832 albums**. Only **1 627 tracks had ever
  been played (2 %), 2 912 plays in all**, the most played at 22, 1 168 tracks at exactly 1.
  Played tracks spread over 634 artists and 146 albums. Those are small numbers for a library of
  this size: until Sony switched Spotify off on 17 November, much of the listening on this player
  was streamed, and streaming leaves no trace (below). Either way, the counters say little about
  older taste yet.
- **Every one of the 100 Recently Played tracks gained exactly one play** since the harvest.
- **Most Played**: 36 of its 100 tracks gained plays (+1 or +2), 14 entered it since the harvest.
  **8 of those 36 are not in Recently Played any more**, and 8 gained two plays. So more than 100
  plays happened in those three and a half days, and Recently Played had already lost the oldest.
- A scoped read is cheap and exact: `audio/albums/{id}/tracks` answered in **0.2 s** with the
  counter of each track, `audio/tracks/{id}` in 0.1 s.

So the history the player keeps is about **7 to 8 hours of listening deep**, and it is a set, not
a log: one entry per track, no time, no repeat.

## No timestamps

No field of any track object, list or playlist carries a date of play. The only times we can
attach to a play are:

- **the moment we read** a list (a play happened between two readings);
- **its place in Recently Played**, which orders plays inside one reading;
- **the duration of the tracks**: walking Recently Played back from a reading, the end of each
  track is roughly the start of the next one, as long as the listening was continuous;
- **live events** while something of ours is listening (below), which are exact.

## Live: the notification channel still works

`POST /sony/notification/status {"status":"enable","port":…}` answered `timeout: 300` today, as on
22 August. The player was paused throughout, so the three minutes of listening received no event;
the events themselves (`playingtrackChanged` about 7 s after a queue change, read back from
`…/playinginfo`, which carries the `trackid`) are documented in
[03-network-api](../../docs/03-network-api.md#real-time-updates--push-notifications-over-udp).
That gives an exact start time for every track **while the app is open and subscribed**; a phone
app in the background will not keep a UDP socket, so this is a complement, not the source.

Side finding: `python tools/hap_notify.py <ip>` fails on macOS with *Address already in use*,
whatever `--port`: `main()` calls `notifier.open()`, then `with notifier:` opens it a second time
and binds the port again. Linux allows that second bind with `SO_REUSEADDR` on UDP; macOS does not.
The library class works when opened once. Not fixed here.

## What we could not settle

- **Front-panel plays.** The counter lives in the player's own catalogue and the playback engine
  is the same whatever drives it, so plays from the front panel and the IR remote very likely
  count. Not proven: proving it means starting playback, and this session was read-only. One
  hint: the track paused on the player right now is track 1 of the first album in Recently
  Played, listed sixth, after tracks 6 to 2 of the same album. That fits an album played through
  and a queue that went back to its start when it ended.
- **When a play counts**: at the start of a track, after some seconds, or at the end. Same reason.
  The smart lists treat a counter increment as one play and do not depend on the answer.
- **Streaming and radio**: Spotify Connect, TuneIn and the radio proxy do not go through the
  catalogue, so they leave no trace. Only music on the disk counts.
- **Whether the counters can be reset** (a database rebuild after a disk swap clearly starts them
  over; whether anything else does is unknown).

## What this means for the smart lists

1. **Snapshot diffing of Recently Played** is the backbone: read `-4` (15–20 s) every time the app
   opens or comes to the foreground; the new head since the previous reading is the plays in
   between, in order, with times spread back from the reading by track duration. Read at least
   once per 7 hours of listening, nothing is lost.
2. **Counters fill the gaps.** When `-4` has rolled over completely since the last reading, the
   counters of `-2`, and of the albums in the new `-4`, show the plays that fell out (cheap scoped
   reads); a full harvest (90 minutes) is the occasional ground truth, never a routine.
3. **Live events** while the app is open give exact times and, from the elapsed time at the next
   change, whether a track was played through or skipped.
4. **The first run starts from the counters alone**: 1 627 played tracks, no dates, plus the 100 of
   Recently Played as "recent".
