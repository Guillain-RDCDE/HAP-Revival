# HAP Revival for Android

A native Android remote for the Sony HAP-Z1ES and HAP-S1, for when Sony's *HDD Audio Remote* is
gone from the stores. Kotlin, Jetpack Compose, Material 3; minSdk 26, compiled against and
targeting API 37. It talks to the player directly over your network: no WebView, no helper
computer, no account.

On a real HAP-Z1ES, with its own library (the Google Play screenshots):

| Home | Now Playing | Album | Favourites | Settings |
|---|---|---|---|---|
| ![Home](screenshots/real-home.png) | ![Now Playing](screenshots/real-now-playing.png) | ![Album](screenshots/real-album.png) | ![Favourites](screenshots/real-favourites.png) | ![Settings](screenshots/real-settings.png) |

## What it does

- **Finds the player** three ways at once: SSDP (under a Wi-Fi multicast lock), mDNS/NSD (the
  player advertises `_spotify-connect._tcp` on port 60200) and a scan of the local /24. Or type its
  address. Only local addresses are accepted.
- **Now playing**: cover, title, artist, codec and resolution (`FLAC · 24-bit / 96 kHz`, `DSD64`),
  source disk, play/pause, previous/next, seek, shuffle, repeat, favourite. The title and cover open the album, the
  artist opens the artist. The real play state: a Z1ES that keeps answering "PLAYING" for a track
  that ended is shown stopped ("Last played"). A player in standby says so, with a *Switch on*
  button, and its controls are off. Volume −, mute and + with Sony's own calls
  (`setAudioVolume {"target":"","volume":"+1"/"-1"}`, `setAudioMute {"mute":"toggle"}`; an absolute
  level on an S1).
- **The player's sound settings**, drawn from what it lists (DSEE, DSEE HX, DSD remastering,
  gapless, volume normalisation, oversampling, tone control on an S1), the sleep timer, standby and
  wake.
- **The library is the player's own database**, downloaded once (`downloadByDiff`, `dbType=hdd`,
  ~60 MB for 80,000 tracks) in 4 MB byte ranges so a tap never waits behind it, then kept current
  with the player's diffs (`checkSameDatabase` every 10 s while the app is in front). Albums,
  artists, an album's or an artist's tracks, playlists, favourites, search and the automatic lists
  (most and least played, newly added, recently played) all read the local SQLite copy
  (`PlayerDatabase`, `LibraryReader` in `:hapkit`). If the database service does not answer, the
  REST harvest is the fallback. First run: honest phases ("Connecting to the player…", "The player
  is preparing your library…", "Downloading · N %", "Preparing…") round a turning record, with no
  time estimate; the app stays usable.
- **Lists by album**: the automatic lists, favourites and playlists show one row per album, each
  album with its tracks, or the tracks alone (Settings › Display, and per list). Artist pages show
  every song, album by album.
- **Covers**: the player's 46 px thumbnail from the database at once, blurred; the full cover only
  when it is on screen, stored at 180 / 400 / 1400 px (the original is never kept) and never asked
  for twice. Storage is unlimited unless a limit is set. *Download all now* (Settings › Storage)
  runs in WorkManager, one cover at a time through the same request line, goes on when the app is
  left, and sends a notification when done. It pauses at once when the player goes to standby or
  stops answering (3 errors in a row), says so in Settings, and resumes when the player is seen
  awake again (the app back in front, *Switch on*, or WorkManager's own retry with a growing pause).
- **Library**: Home shelves (recently played, recently added, favourites, most played, playlists,
  artists), albums, artists, playlists and favourites with codec badges; play any track; the
  current one is highlighted. **An album or a playlist plays as a whole**, as the player's queue:
  the Play button starts it from the top, a tapped track starts it from there, and next/previous
  move inside it (Now Playing shows "Track 3 of 10").
- **Search** across a copy of the catalogue, accent-insensitive. Albums, artists and playlists are
  read once and kept on the phone; indexing every track too is optional (about an hour and a half
  on a large library).
- **Playlists**: create, add tracks (from a track or a whole album, in one call), delete; in one of
  your playlists, swipe a track left to remove it and drag its handle to move it. The player takes
  20 to 30 s to save an edit: the screen changes at once, and goes back if the player refuses.
- **Media notification and session**: lock screen, notification shade, Bluetooth buttons; on an S1
  the phone's volume keys drive the player. There is no foreground service (none is declared, not
  even WorkManager's): the controls live while the app is in use and for as long as Android keeps
  it afterwards, and the notification goes with them.
- **Settings** in compact rows, each explanation behind an ⓘ; the sound settings in the words of
  Sony's manuals. Thirteen themes (WCAG AA contrast checked in a test),
  light/dark following the system, an album-colour theme; the iOS app's eleven icons as launcher
  aliases (Ember by default); the app's own language on Android 13+.
- **Updates in one tap** through Google Play's in-app updates (flexible; immediate when a release is
  published with priority 4 or 5). Settings shows the version and *Check for updates*.
- **A demo player** inside the app (no network, a made-up library), from the connect screen: for
  people without a HAP, and for store reviewers.
- **Eight languages**: English, French, German, Spanish, Italian, Japanese, Russian, Simplified Chinese.

## Rules it follows (and why)

They come from [`docs/16-gotchas.md`](../../docs/16-gotchas.md), and each one is in code in the
`:hapkit` module:

- **One request at a time.** The player's daemon serves one request at a time; a slow catalogue
  listing makes everything else time out. Every request (JSON-RPC, REST, cover art, the library
  database) goes through one gate per player, `HapGate`, served by priority: a button you press
  goes before queued covers. Background work is cut into short requests, and a slow REST list is
  only sent after 10 s without a tap, so a tap waits for one short request at most
  (`WorstCaseWaitTest`).
- **Long timeouts.** An unfiltered catalogue listing takes 28 to 90 s or more, so the first read
  is shown as such, cached on disk, and never repeated behind your back. Harvest pages are
  retried with a doubling deadline.
- **Queue and playlist writes, 500 ms apart**: back-to-back calls knock the player over. Several
  tracks go in under ONE `types=4` (a repeated type adds nothing). Each edit first reads the
  playlist's version and checks the track is still where you saw it; a stale version is refused by
  the player and the list is read again, never resent. If the player drops out during an append,
  the writer waits, reads the playlist back and resumes
  ([`docs/21`](../../docs/21-playlists-and-hap-list.md),
  [research note](../../research/notes/2026-12-02-album-queue-and-playlist-edit.md)).
- **Mixed encodings**: UTF-8 first, Latin-1 only for the bytes that fail.
- **No UDP push subscription**: the player pushes to one subscriber only, and taking that slot
  would silently break a web remote on the same network. The app polls, like Sony's app did,
  and only while something shows it.

## Layout

| Module | What |
|---|---|
| `hapkit/` | The player's API in pure Kotlin (no Android): `HapClient` (JSON-RPC), `HapLibrary` (REST catalogue), `ListPlayer` (a list as the queue), `PlaylistWriter`, `Catalog` (search, disk format), `HapGate`, SSDP parsing. |
| `app/` | The Compose app: `data/` (session, library cache, discovery, cover art), `media/` (the media session service), `ui/` (screens and components). |
| `screenshots/` | `real-*`: on a real HAP-Z1ES (the Google Play screenshots). The others: on an emulator against `tools/mock_hap.py`. |

## Build and test

Needs a JDK 17+ (Android Studio's bundled one is fine) and the Android SDK with platform 37.

```bash
cd apps/android
export JAVA_HOME="/Applications/Android Studio.app/Contents/jbr/Contents/Home"   # macOS
./gradlew test            # hapkit unit tests, plus the client end to end against tools/mock_hap.py
./gradlew assembleDebug   # app/build/outputs/apk/debug/app-debug.apk
./gradlew lint
```

The `:hapkit` tests start `tools/mock_hap.py` themselves (skipped when Python is missing). An
opt-in test reads a real player, **read-only** (status and browsing, never playback, settings or
playlists):

```bash
HAP_LIVE_IP=192.168.1.28 ./gradlew :hapkit:test --tests '*LiveReadOnlyTest*' --rerun-tasks
```

On macOS 15 and later, Local Network privacy can block the JDK from reaching the LAN
(`No route to host` while `curl` works). Relay through a program that is allowed, for example
Apple's own Python, and pass `HAP_LIVE_IP=127.0.0.1:<port>`.

### Try it without a player

```bash
python tools/mock_hap.py                      # listens on 127.0.0.1:60200
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

In the emulator the computer is `10.0.2.2`; the app proposes it on its own.

## Release: keystore and AAB

The app is on Google Play as **`us.poulpe.haprevival`** (the same id as the iOS bundle; a Play
package name is permanent). Play App Signing holds the app signing key; the keystore described
here is only the **upload key**, and it is never in this repository.

1. **Upload keystore**, created once, kept out of git (with its passwords):

   ```bash
   keytool -genkeypair -keystore haprevival-upload.jks -storetype PKCS12 -alias haprevival-upload \
     -keyalg RSA -keysize 4096 -validity 10000
   ```

2. **Describe it** in a properties file outside git, either `apps/android/keystore.properties`
   (ignored) or any path given with `-PkeystoreProperties=/path/keystore.properties`:

   ```properties
   storeFile=/absolute/path/to/haprevival-upload.jks
   storePassword=...
   keyAlias=haprevival-upload
   keyPassword=...
   ```

   A relative `storeFile` is relative to `apps/android/`. Without such a file, release builds are
   unsigned.

3. **Build the bundle** with a fresh `versionCode` (every upload needs a higher one; without
   `-PversionCode` it is 1). The maintainer's script uses the minutes elapsed since
   2026-01-01 UTC, which grows on its own and stays far below Play's 2,100,000,000 limit:

   ```bash
   V=$(( ($(date -u +%s) - 1767225600) / 60 ))
   ./gradlew bundleRelease -PkeystoreProperties=/path/keystore.properties -PversionCode=$V
   # app/build/outputs/bundle/release/app-release.aab
   jarsigner -verify -certs app/build/outputs/bundle/release/app-release.aab
   ```

4. **Upload** to a track with the Google Play Developer API (`edits` -> `bundles.upload` ->
   `tracks.update` -> `edits.commit`), authenticated by a service account that has access to the
   developer account; or by hand in the Play Console (*Test and release -> Internal testing ->
   Create release*). The app record must exist in the Console first: the API cannot create apps.
   While the app has never been reviewed, the API only accepts a release with status `draft`;
   it is then rolled out from the Console (*Preview and confirm -> Save and publish*). Internal
   testers are an email list chosen in the track's *Testers* tab; each tester opens the track's
   opt-in link with that Google account, accepts, then installs from Google Play.

   The app declares no foreground service and no `FOREGROUND_SERVICE*` permission (so Play asks
   for no declaration or video). The store listing may ask about
   cleartext traffic: the player only speaks HTTP, and the app refuses non-local addresses.

## Known limits

- **The first download needs the player's database service** (`/sony/database`). Without it the
  app falls back to the REST listings: minutes on a large library, and track search only covers
  favourites and recent lists until every track is indexed.
- **Covers come one at a time**: the player has no size parameter and serves one request at a
  time. *Download all now* fetches them ahead; Android may pause background work (battery saver)
  and resumes it later.
- **The language picker** needs Android 13 or later; before that the app follows the phone.
- Radio (TuneIn), the front-panel mirror and the "to fix" list of the web remote are not in the
  app yet.
