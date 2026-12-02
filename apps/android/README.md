# HAP Revival for Android

A native Android remote for the Sony HAP-Z1ES and HAP-S1, for when Sony's *HDD Audio Remote* is
gone from the stores. Kotlin, Jetpack Compose, Material 3; minSdk 26, compiled against and
targeting API 37. It talks to the player directly over your network: no WebView, no helper
computer, no account.

![Home](screenshots/01-home.png)

## What it does

- **Finds the player** three ways at once: SSDP (under a Wi-Fi multicast lock), mDNS/NSD (the
  player advertises `_spotify-connect._tcp` on port 60200) and a scan of the local /24. Or type its
  address. Only local addresses are accepted.
- **Now playing**: cover, title, artist, codec and resolution (`FLAC · 24-bit / 96 kHz`, `DSD64`),
  source disk, play/pause, previous/next, seek, favourite. Volume and mute on an HAP-S1.
- **The player's sound settings**, drawn from what it lists (DSEE, DSEE HX, DSD remastering,
  gapless, volume normalisation, oversampling, tone control on an S1), the sleep timer, standby and
  wake.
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
  the phone's volume keys drive the player.
- **Six languages**: English, French, German, Spanish, Italian, Japanese.

## Rules it follows (and why)

They come from [`docs/16-gotchas.md`](../../docs/16-gotchas.md), and each one is in code in the
`:hapkit` module:

- **One request at a time.** The player's daemon serves one request at a time; a slow catalogue
  listing makes everything else time out. Every request (JSON-RPC, REST and cover art) goes
  through one gate, `HapGate`, served by priority: a button you press goes before queued covers.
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
| `screenshots/` | Taken on an emulator against `tools/mock_hap.py`. |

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

   The store listing will ask about the foreground service: the app declares
   `mediaPlayback` because its media session controls playback on the player, and about
   cleartext traffic: the player only speaks HTTP, and the app refuses non-local addresses.

## Known limits

- **One track at a time.** No API is known that queues a whole album
  ([`docs/03-network-api.md`](../../docs/03-network-api.md)); *Play* on an album or playlist plays
  its first track.
- **The first library read is slow** (minutes on a large library) and the player answers slowly
  meanwhile; the app says so. After that it opens from the phone's copy.
- **Track search** covers favourites and the player's recent lists until every track is indexed.
- **Tracks cannot be removed from a playlist** (no known call); deleting the playlist works.
- Radio (TuneIn), the front-panel mirror and the "to fix" list of the web remote are not in the
  app yet.
