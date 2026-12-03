# Smart lists, from your own disk

Spotify builds lists for each listener: six Daily Mixes, Discover Weekly, On Repeat, Time Capsule,
radios. The HAP has none of that, and a 50 000-track library is exactly where they help most: most
of it is never played. This page is the design of the same lists, built over the music on the
player's own disk, **computed on the phone**, and written back to the player as real playlists so
they also show on the front panel.

The reference engine is [`tools/smart_lists.py`](../tools/smart_lists.py). The iOS and Android
apps will carry ports of it, checked against the same test vectors. Nothing in the apps yet.

## What the player gives us

Measured on our Z1ES on 2 December 2026
([the note](../research/notes/2026-12-02-listening-data.md)):

- **a play counter on every track**, `number_of_plays`, in every track object of the REST API;
- **Recently Played** (playlist `-4`): the last 100 tracks played, most recent first, each track
  once, about 7 to 8 hours of listening;
- **Most Played** (`-2`): the 100 highest counters, in order;
- **no time of play anywhere**;
- **a push notification** (`playingtrackChanged`) when a track starts, while something listens.

On our library: 79 894 tracks, 2 912 plays counted, 1 627 tracks ever played. Only music on the disk
counts: Spotify Connect and radio leave no trace. 76 % of the tracks have no genre tag.

So the engine cannot read a listening history: it has to **build one**, and must work from day one
with counters alone.

## Collecting plays

Three sources, from exact to rough:

| Source | When | What we get | Time |
|---|---|---|---|
| **Live** | the app is open and subscribed to notifications | each track's start; a track left within 30 s (and before half of it) is a skip | exact |
| **Reading** | each time the app reads Recently Played and Most Played (about 30 s, sequential) | the plays since the previous reading, by counter difference | placed by rank in Recently Played and track durations, within the bracket between the two readings |
| **Seed** | the first reading | every play counted before we were watching | none |

### Reconciling a reading

`reconcile()` turns a reading into plays:

1. For each track read (Recently Played, Most Played), the **new plays** are its counter minus the
   counter we knew, minus the plays already logged live in the bracket. A counter that went down was
   reset (a rebuilt database): its whole value is new.
2. **Recently Played orders them.** Walking it from the newest entry, each track with a new play is
   placed one track duration before the previous one, starting from the reading time, or from the
   playing track's start if it is still playing, or from a live play met on the way (exact anchors).
   The walk stops at the first entry with no new play: everything after it is older.
3. **Extra plays** (a track played twice in the bracket, or one that has already left Recently
   Played) get the middle of the bracket.
4. Every play keeps its bracket `[lo, hi]`. Its quality follows the width: **timed** within 4 hours
   (live plays always), **dated** within 36 hours, **undated** beyond, or without a bracket.

The first reading (`start_collecting`) turns each counter into seed plays, except the latest play of
each Recently Played track, placed back in time by duration with no lower bound.

### How often to read

A reading costs two playlist reads (14 to 22 s each, measured) and one `playinginfo`. Since Recently
Played holds about 7 hours, **reading once per 7 hours of listening loses nothing**; reading
often makes the plays *timed*, which the Evening and Weekend lists need.

- **Every time the app comes to the foreground**, and at the end of a live session.
- **Android**: a periodic background job (WorkManager, 30 minutes, only on the home Wi-Fi, only
  while the player is on) reads in the background. Most plays become timed.
- **iOS**: background refresh is at the system's discretion. Expect dated plays, timed ones when the
  app is used as the remote (live).
- Never during a playlist write, never in parallel with another request (the player serialises,
  [gotcha 3](16-gotchas.md#3-never-issue-requests-concurrently)).

If Recently Played has fully rolled over since the last reading, the counters of Most Played and of
the albums of the new Recently Played (`albums/{id}/tracks`, 0.2 s each) recover the counts; the
plays are then counter plays, dated by the bracket. A full re-harvest of the counters (90 minutes)
is never routine.

## The local store

One SQLite database on the phone (GRDB on iOS, Room on Android). The reference engine keeps the
same records in JSON.

| Table | Columns | Notes |
|---|---|---|
| `track` | `tid` PK, `title`, `artist`, `artist_key`, `album_id`, `album`, `album_artist`, `genre`, `year`, `duration`, `track_no`, `disc`, `counter`, `fav` (1, 0, −1), `playable` | the catalogue mirror the apps already harvest; `counter` is the last value read |
| `play` | `id`, `tid`, `kind` (live, recent, counter, seed), `t`, `lo`, `hi`, `tz`, `skip` | `t` epoch seconds, `tz` UTC offset in minutes at the time (summer time changes) |
| `collector` | `last_read`, `last_counters` (tid → n, for the tracks ever read) | one row |
| `artist` | `key` PK, `name`, `status` (matched, unmatched), `mbid`, `tags` (JSON tag → votes), `similar` (JSON list of mbid, name, score), `fetched` | the enrichment cache |
| `served` | `list_key`, `tid`, `at` | Discover Weekly's memory: not the same track twice in 8 weeks |
| `written` | `list_key` PK, `playlist_id`, `name`, `version`, `tids` (JSON), `written_at` | what we put on the player, to replace it cleanly |

A year of daily listening is about 10 000 play rows, under a megabyte. The enrichment cache for
17 000 artists is a few megabytes. Nothing is ever pruned automatically except `served` older than
8 weeks.

## Enrichment: tags and similar artists

The files' own genre tags are too sparse to cluster on (76 % empty here; 3 248 of our 16 776 artists
have one), so the engine asks two free services about **artists**, never about listening.

**MusicBrainz** gives an artist's MBID and its community tags in one search:

```text
GET https://musicbrainz.org/ws/2/artist?query=artist:"<name>"&fmt=json&limit=5
User-Agent: HAP-Revival/<version> ( https://github.com/Guillain-RDCDE/HAP-Revival )
```

The search result itself carries `tags` (name, vote count), so one request per artist is enough
(checked 2026-12-02). A candidate is accepted when its score is at least 90 and its name, sort name
or one of its aliases folds to the same key as ours. Tags with no vote are dropped.

**ListenBrainz** gives similar artists from real listening sessions, for a matched MBID:

```text
GET https://labs.api.listenbrainz.org/similar-artists/json?artist_mbids=<mbid>&algorithm=session_based_days_7500_session_300_contribution_5_threshold_10_limit_100_filter_True_skip_30
```

The best 30 are kept, with their score. Similar artists that are not on the disk are useless and
simply never match.

Rules, all in `Enricher`:

- **One request a second** to MusicBrainz (their rule), one a second to ListenBrainz (its API
  announces 30 per 10 s in `X-RateLimit-*` headers; we stay well below). One request at a time.
- **The User-Agent above, never an e-mail address** or anything else about the owner.
- **`503` and `429` are retried** after `Retry-After`, or 2, 4, 8 s. MusicBrainz answered "server
  busy" once in our first five requests.
- **Everything is cached**: a match for 180 days, a miss for 30.
- **Order**: artists the owner plays first, then the others by number of tracks, in the
  background, a few hundred a day, only on Wi-Fi. At two requests a matched artist, the whole
  library is about ten hours of requests, spread over weeks. The engine works with whatever is
  cached; an artist not yet enriched still has its file genre, its era and its listening sessions.
- **Junk credits** (`Various Artists`, `Unknown Artist`…) are never looked up.

## Taste

### Affinity

Each play weighs `exp(−age / 120 days)`; a skip −0.5 times that; a seed play 0.5, whatever its age.
A favourite adds 1.5. A disliked track is out of every list. An artist's affinity is the sum over
its tracks.

### Similarity between two artists

Five signals, weighted, each between 0 and 1:

| Signal | Weight | Source |
|---|---|---|
| tags | 0.40 | cosine of the tag vectors: MusicBrainz tags (votes scaled to the best) and the files' genres (share of the artist's tracks); a multi-word tag also counts each of its words at half weight, so *cool jazz* meets *jazz* |
| era | 0.15 | `exp(−((y1 − y2) / 10)²)` on the median release year of the artist's tracks |
| co-listening | 0.20 | cosine over listening sessions (30 min of silence ends one), damped below two shared sessions |
| ListenBrainz | 0.15 | similar-artist score scaled to the best of the list |
| compilations | 0.10 | on the same multi-artist album (3 to 30 artists), half per album shared |

Era alone never reaches a threshold, so only artists sharing a tag, a session, a compilation or a
ListenBrainz link are ever compared: an inverted index on tags finds them. That is what keeps it
cheap: the engine never compares all 17 000 artists with each other.

### Clusters: the Daily Mixes

Weighted k-medoids over the 200 artists with the most affinity, deterministic:

1. The first medoid is the most played artist. Each next one is the artist with the most
   `affinity × (1 − similarity to the closest medoid)`, among those at most 0.25 similar to every
   medoid so far. At most six.
2. Each artist joins its most similar medoid, if at least 0.20 similar; else it stays out.
3. Each cluster's new medoid is the member most similar to the others, weighted by affinity.
   Repeat until stable (eight rounds at most).
4. A cluster with less than 8 % of the affinity is dropped and its members reassigned.

On our library, with counters only and no enrichment yet: **4 tastes, in 1.2 s** in CPython for
79 894 tracks and 3 028 plays. Three of the four are a single artist, because without tags most
artists have nothing in common but their era. Enrichment is what turns them into tastes.

## The lists

Every list is drawn by **weighted sampling without replacement**, with caps per artist and per
album, then **sequenced**. Lists under 10 tracks are not offered.

| List | Size | Refresh | Recipe | Caps (artist/album) |
|---|---|---|---|---|
| **Daily Mix 1–6** | 25 | daily | one per cluster: half its members' tracks you play (weight: affinity), half tracks played at most once by its members and their neighbours (weight: similarity to the cluster) | 3 / 2, relaxed ×3 for a cluster of few artists |
| **Discover Weekly** | 30 | weekly | never-played tracks of artists close to your tastes (weight: similarity to each taste, by the taste's share; artists you never played count 1, the others 0.6); never a favourite; not offered in the last 8 weeks | 2 / 1 |
| **On Repeat** | 30 | daily | the most played of the last 30 days (`exp(−age / 14 days)`), at least twice each when there are enough | 6 / 4 |
| **Evening** | 25 | daily | timed plays of the last 90 days between 19:00 and 02:00: the artists you play more then than otherwise (lift ≥ 1.2), 60 % their tracks, 40 % neighbours | 3 / 2 |
| **Weekend** | 25 | weekly | the same, Saturday and Sunday | 3 / 2 |
| **Time Capsule** | 30 | weekly | tracks played at least 3 times 1 to 2 years ago, at most once in the last 6 months | 5 / 3 |
| **Decade mixes** | 25 | weekly | for up to three decades holding at least 15 % of the affinity: half liked tracks of the decade, half unplayed ones of that decade by artists close to your tastes | 3 / 2 |
| **Track / Artist radio** | 25 | on demand | the seed first, then its artist and similar artists (≥ 0.20), nearer the seed's year first (Gaussian over 12 years), familiar tracks up to twice as likely | seed's artist 4, others 2 |

Evening and Weekend exist only with at least 15 timed plays in the slot, and only if that moment
really differs: the clusters' shares in the slot and over the whole week must be at least 0.25
apart (total variation distance). A listener who plays the same things at every hour gets no
Evening list; one who plays jazz on weekday evenings and classical on weekends gets both.

Time Capsule needs a year of dated history: it appears in the second year.

## Sequencing

`sequence()`, the same for every list:

- **Never the same artist twice in a row.** If possible not one of the last two either, and never
  the same album twice in a row.
- **Smooth**: among the tracks allowed next, the one closest to the current track (0.6 × tag
  cosine + 0.4 × era closeness), then the best score, then the lowest id. On Repeat skips the
  smoothing and keeps its ranking.
- A track that cannot be placed without breaking the first rule is slotted between two other
  artists afterwards, or left out. A shorter list is better than two of the same artist in a row.

## Refresh and determinism

- **Daily lists are computed as of today's local midnight, weekly ones as of Monday's.** Only the
  plays known to be before that moment count (plays of unknown time count at once). So a list does
  not change within its period, wherever in the period it is computed, on whichever phone.
- **Seeds**: FNV-1a 64 of `"<list>|<YYYY-MM-DD>"` (daily), `"<list>|<YYYY>-W<ww>"` (weekly),
  `"radio_track_<id>|<day>"` for radios. Generator: SplitMix64.
- **Every score is compared as `floor(x × 10⁹ + 0.5)`**, so a last-bit difference in `exp()`
  between platforms changes nothing. Ties go to the lowest track id, or the alphabetically first
  artist key.
- **Sampling is integer only**: weights become `floor(w × 10⁶ + 0.5)`, candidates go in ascending id
  order, each draw is `next_u64() mod total` walked along the cumulative sums.

## Writing to the player

The lists become real playlists with the calls of
[Playlists and HAP List](21-playlists-and-hap-list.md): one track per `updatePlaylist`, a pause
between two, and the resumable fill of `hap_playlists.py`.

- **Budget.** At about one track a second, all lists at once would be 300 to 400 writes, six
  minutes. So the owner chooses which lists go to the player (by default: Daily Mix 1 to 3,
  Discover Weekly, On Repeat, about 150 tracks), and **a list whose tracks did not change is not
  rewritten**.
- **Only when the player is idle**: on, not playing, nothing else in flight. A burst of writes once
  restarted its services (a minute without API); during playback that would cut the music.
- **No clutter.** `write_plan()` decides: an unchanged list is kept; a changed one is **created
  under the same name and filled first, then the old one deleted**, so the front panel never lacks
  it. The old one is deleted only if it is still exactly ours (same id, name and version as
  recorded in `written`); one the owner edited on the front panel is theirs now and is forgotten,
  not deleted. A list no longer offered (no more Evening) is deleted the same way.
- **Ids are recycled by the player**, so `written` is the only truth: never delete a playlist by
  name or by id alone.
- **Names** are plain and stable on the player: *Daily Mix 1*, *Discover Weekly*, *On Repeat*…
  in the app's language. The front panel sorts by name; the owner learns where they are.

## Names and blurbs from the on-device model

Optional, and only for the app's display. Where Apple Foundation Models (iOS 26) or Gemini Nano
(Android AICore) are available, the app gives the model the list's top artists, tags and decades
and asks for a title (24 characters at most) and one line (80 at most). It never chooses or orders
tracks. Without a model, the engine's own text: *Daily Mix 2*, "Artist A, Artist B, Artist C and
more". The player keeps the plain names, so a model's whims never rename what the front panel
shows.

## Privacy

- **The listening history never leaves the phone.** No server, no account, no upload, nothing sent
  to ListenBrainz (we read from it, we never submit listens).
- **What does leave**: artist names, as MusicBrainz searches, and MBIDs, to ListenBrainz. No
  identifier, no history, the User-Agent names the project only. Asking first about the artists the
  owner plays most does reveal, in the order of the requests, what they like; the app can mix each
  played artist into a batch of unplayed ones to blur that (see the open questions). A switch turns
  enrichment off entirely; the lists then rely on the files' tags, eras and sessions.
- Nothing is shown or suggested unasked: the engine observes silently and the lists are simply
  there.

## The test vectors, for the ports

`tests/fixtures/smart_lists/` holds what the Swift and Kotlin ports must reproduce **exactly**:

| File | Content |
|---|---|
| `library.json` | a synthetic library: 7 families of artists (80s French variété, 60s chanson, jazz, classical, 90s rock, electronic, hip hop), 1 250 tracks by 72 artists, compilations, enrichment for 63 of the artists |
| `primitives.json` | FNV-1a 64, SplitMix64 outputs, `below`, the two roundings, `fold`, `artist_key`, one weighted sample, day and week keys |
| `reconcile.json` | six readings of a simulated player with the plays each must yield: first reading, an album between readings, a track still playing, live plays not double-counted, a track played three times, a counter reset |
| `write_plan.json` | a registry, the player's playlists and the expected operations |
| `scenario_*.json` | a listener's plays, the time, and the expected affinities, clusters and every list, track by track |

The four listeners: six weeks of 80s variété with some 90s rock, read twice a day (so nothing is
timed and there is no Evening); ten weeks of jazz on weekday evenings and classical on weekend
afternoons, logged live; two and a half years of 90s rock dropped for hip hop (Time Capsule); a
first day with counters only.

What a port must match: IEEE double arithmetic in the same order as the reference; `fold` as NFKD,
combining marks removed, lower case, anything outside `[0-9a-z]` collapsed to one space; dictionary
iteration in ascending key order wherever the reference sorts; the two roundings; integer sampling.
`tests/test_smart_lists.py` checks that the Python engine still produces the files byte for byte.
Change a tunable or a recipe on purpose, regenerate with
`python tests/smart_lists_scenarios.py --write`, and the ports must follow.

## The dry run

```text
python tools/smart_lists.py dry-run --host 192.168.1.28                # counters only
python tools/smart_lists.py dry-run --host 192.168.1.28 --read-recent  # + a reading of the player
python tools/smart_lists.py dry-run --host 192.168.1.28 --radio-artist "<an artist>"
python tools/smart_lists.py dry-run --host 192.168.1.28 --enrich 50    # ask about 50 artists first
```

It needs the harvested catalogue (`hap_library.py <ip> harvest`), prints the tastes and every list,
and **writes nothing to the player**: its only requests are GETs, one at a time. `--read-recent`
keeps its readings in `~/.hap-revival/smart-lists-<host>.json`, so the next run reconstructs the
plays in between. `--enrich` keeps its cache in `~/.hap-revival/smart-lists-enrichment.json`.

## Limits and open questions

- **Do front-panel plays count?** Very likely (same counter, same engine), not proven: it needs a
  test that plays something, which a read-only session cannot do.
- **When does the counter count**: at the start, after a while, at the end? A skip seen live is
  assumed to have counted. If it does not, the reconciliation over-counts skips by one.
- **Spotify Connect and radio are invisible.** Only the disk counts.
- **A taste of one artist with no known neighbour gives no Daily Mix**: on our library, three of four
  tastes until enrichment.
- **Enrichment order and privacy**: plays first (useful sooner) or mixed into batches (reveals
  less)? To decide with the owner.
- **Which lists go to the player by default**, and whether their names carry a marker (to tell them
  from the owner's playlists at a glance).
- **Albums.** The owner listens by whole albums; the lists are track lists. An album-level Discover
  (an unplayed album close to your tastes) may fit this library better than 30 scattered tracks.
