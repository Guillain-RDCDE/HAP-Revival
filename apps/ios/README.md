# HAP Revival for iPhone

A native SwiftUI remote for the Sony HAP-Z1ES and HAP-S1. It talks to the player
directly over your home network; no helper computer, no web view.

On a real HAP-Z1ES, with its own library (the App Store screenshots):

| Now Playing | Album | Library | Player |
|---|---|---|---|
| ![Now Playing](screenshots/real-now-playing.png) | ![Album](screenshots/real-album.png) | ![Library](screenshots/real-library.png) | ![Player](screenshots/real-player.png) |

Unfolded on the iPhone Duo, the library and Now Playing side by side:

![iPhone Duo](screenshots/real-duo.png)

Against the mock player (development):

| Home | Now Playing | Library | Album |
|---|---|---|---|
| ![Home](screenshots/01-home.png) | ![Now Playing](screenshots/02-now-playing.png) | ![Library](screenshots/03-library.png) | ![Album](screenshots/04-album.png) |

| Search | Player | Artist | Playlist |
|---|---|---|---|
| ![Search](screenshots/05-search.png) | ![Player](screenshots/06-player-settings.png) | ![Artist](screenshots/07-artist.png) | ![Playlist](screenshots/08-playlist.png) |

## What it does

- Finds the player (Bonjour `_spotify-connect._tcp`, SSDP, a scan of the local /24, or an address you type).
- Now Playing with cover art, play/pause, next/previous, seek, shuffle/repeat, favourite/dislike,
  volume and mute on an S1, format badges (FLAC 24/96, DSD64…), live updates by the player's UDP push
  with a 3 s / 10 s poll underneath.
- The player's sound settings, read generically (Z1ES switches, S1 tone controls), and the sleep timer.
- Home shelves, a library with filter chips, album / artist / playlist pages, favourites. *Play all* on
  an album or a playlist plays the whole list as the player's queue (disc and track order for an album);
  tapping a track in one plays the list from there. Now Playing shows "2 of 10"; next / previous move in it.
- **The library is the player's own database**, downloaded once (`downloadByDiff`, ~60 MB, about
  15 s on an 80,000-track library, in 4 MB byte ranges so a tap never waits behind it) and kept
  current with the player's diffs (`checkSameDatabase` every 10 s while the app is in front). Albums,
  artists, an album's tracks, playlists, favourites and search all open from the local SQLite copy
  (`PlayerDatabase`, `LibraryReader`). Only the four automatic lists (-1…-4, not in the file) come
  over REST, cached on disk. If the database service does not answer, the old REST harvest is the fallback.
- First run: a record that fills as the file arrives (bytes, percent, time left); the app stays usable.
- Covers: the 46 px thumbnail from the database at once (blurred), then the cover at the size drawn
  (180 / 400 / 1000 px, downscaled with ImageIO, JPEG on disk under a size cap with LRU; the
  original is never stored), fetched only for cells on screen plus a screenful ahead, one at a time.
  The player has no size parameter (Sony's app subsamples on the phone too).
- Settings › Storage › Download all now: in front through the app's own request line; once the app
  leaves the screen, a background `URLSession` (one connection per host, batches of 12 while the app
  is awake, 120 before it is suspended) goes on while the app is suspended or the iPhone locked. The
  originals wait in a staging folder until downsampled (180 / 400 / 1400 px) and are then deleted.
  Checked in the simulator against `Tools/slow_player.py`: covers keep arriving with the app in the
  background, never two requests at once. iOS may defer or slow background transfers (Low Power
  Mode, poor network); they finish when the system allows.
- Thirteen themes (Settings › Display › Appearance), light/dark following the system, an album-colour
  theme; WCAG AA contrast checked in a test. In-app language choice.
- Playlists: create, add (one track per call, paced), delete; swipe to remove a track, *Edit* to drag one
  elsewhere. Each change takes about half a minute on the player; if it fails the list goes back as it was.
- Optional lock-screen and Control Center controls (Player tab › This app).
- English, French, German, Spanish, Italian, Japanese, Simplified Chinese and Russian.
  To update Simplified Chinese or Russian, edit [Tools/zh-Hans.json](Tools/zh-Hans.json) or
  [Tools/ru.json](Tools/ru.json) and run `python3 apps/ios/Tools/make_strings.py` from the repository
  root. The generator checks for missing keys, plural forms (Russian: one, few, many, other) and
  placeholders, and rebuilds both Xcode string catalogs.
- **Demo mode** (connect screen › *Try without a player*): an imaginary HAP-S1 inside the app
  (`HAPKit/DemoPlayer.swift`, an `HTTPTransport`), so every screen and control works with no player and no
  network — playback, queue, volume, standby, sound settings, favourites, playlists, the first-run download. Its
  library is invented: names, tracks and abstract covers made by `Tools/make_demo_library.py`
  (`Resources/DemoLibrary/`). A bar over the tabs says it is a demo and leads out.
- **Updates** (Player › Updates): the installed version, a quiet check at most once a day plus *Check for
  updates*, against Apple's public lookup (`itunes.apple.com/lookup`, the bundle id and a country code only;
  the device's storefront, then us, fr, jp, de). A newer version shows *Update available — Install*, which opens
  the App Store page: iOS does not let an app update itself; the App Store (and automatic updates) do. A
  TestFlight build says so and opens TestFlight. Privacy: `docs/PRIVACY.md`.

The player's quirks it is built around are in `docs/16-gotchas.md`; the client is `HAPKit/`.

## Layout

- `HAPKit/` — Swift package: the API client, its tests (`swift test`), and `hap-smoke`, a read-only live check.
- `HAPRevival/` — the app. `HAPRevivalTests/` — its unit tests.
- `project.yml` — XcodeGen spec; the generated `HAPRevival.xcodeproj` is checked in.
- `Tools/` — demo player for screenshots, fixture recorder, string catalogue and icon generators.

## Build and test

```sh
cd apps/ios
swift test --package-path HAPKit
xcodebuild test -project HAPRevival.xcodeproj -scheme HAPRevival \
  -destination 'platform=iOS Simulator,name=iPhone 17 Pro'
```

Timing against a player of the owner's size and slowness (5,833 albums, ~80,000 tracks, root listings
of minutes, 0.2 s per cover, one request at a time, the database service with ranges and diffs):
`python3 Tools/slow_player.py` (`--scale 0.1` for quick runs), then
`Tools/time_scenario.sh <udid> <app> cold|warm <seconds> [-HAPTab library -HAPScreen album:1018 -HAPAutoScroll]`
prints the app's `PERF` marks (ms since launch, memory) and the player's request statistics.
`curl 127.0.0.1:60200/_add?n=3` adds albums on the "player"; the next launch replays the diff.

Run against the mock without a player: `python3 Tools/demo_player.py`, then launch the app in the
simulator with the argument `-HAPHost 127.0.0.1` (or type `127.0.0.1` on the connect screen).
`Tools/screenshots.sh <simulator-udid>` recaptures the screenshots.
The App Store screenshots are taken on a real player (launch argument `-HAPHost <ip>`), so they show real covers.
The built-in demo can produce them without a player too:
`Tools/store_screenshots.sh <simulator-udid> <out-dir> [fr en de es it ja]` (launch arguments `-HAPDemo`,
`-HAPDemoFresh`, `-HAPHideDemoBar`, `-HAPNoUpdateCheck`).

Check the client against a real player, read-only: `swift run --package-path HAPKit hap-smoke <ip>`.
On macOS 15+ a freshly built command-line tool may be refused the local network; relay through
Apple's Python then: `/usr/bin/python3 Tools/tcp_relay.py <ip> 60200 --listen 60210` and
`hap-smoke 127.0.0.1 --port 60210`.

## Signing, iPhone, Mac and TestFlight

`project.yml` signs with the maintainer's paid team (`DEVELOPMENT_TEAM: 983MSKT326`, automatic signing) and
the bundle id `us.poulpe.haprevival`. Building it yourself? Put your own team and a bundle id you own in
`project.yml` and run `xcodegen`. The three scripts below force that one team and stop if anything else
(a free "Personal Team" in particular) shows up in the build or in the signature.

**How the maintainer publishes (TestFlight):** not with these scripts. Builds are signed and uploaded from
the maintainer's Mac with an **App Store Connect API key** — no Apple ID in Xcode: manual signing with the
team's *Apple Distribution* certificate and an App Store provisioning profile created through the API, then
`xcodebuild archive` / `-exportArchive` and `xcrun altool --validate-app` / `--upload-app --apiKey … --apiIssuer …`.
That script, the key and its settings live outside this repository (no key, key id or issuer id here); it
copies `apps/ios`, regenerates the project with XcodeGen, and puts the build number (UTC time) on the command line,
so the checked-in project stays on automatic signing for forks.

The scripts below are for forks, or for a Mac where the team's Apple ID is signed in to Xcode
(Xcode › Settings › Accounts › + › Apple ID); without that account they stop with "No Account for Team".

- **On an iPhone, by cable** — `Tools/install_on_iphone.sh` builds, signs, installs and launches. First plug the
  iPhone in, unlock it, tap *Trust*, and turn on Settings › Privacy & Security › Developer Mode (restart,
  then *Turn On*). The first build registers the iPhone in the team.
- **On this Mac (Apple silicon), as "Designed for iPhone"** — `Tools/run_on_mac.sh` (extra arguments go to the
  app, e.g. `-HAPHost <ip>`); `Tools/run_on_mac.sh --clean` removes its build folder.
- **TestFlight** — create the app record in App Store Connect (bundle id `us.poulpe.haprevival`), then
  `Tools/testflight.sh`: archive (build number = UTC time, `YYYYMMDDHHMM`), check the signature, ask, then
  export and upload with `ExportOptions.plist` (`app-store-connect`, automatic signing).

On first launch iOS (and macOS) asks whether the app may find devices on the local network; the connect
screen says so in one sentence. Refused by mistake: Settings › Privacy & Security › Local Network.

Errors are shown as one plain sentence (`UserFacingError`, sorted by `HAPKit.Failure`); the technical
text is under *Details* and in the log (subsystem `us.poulpe.haprevival`, category `errors`).

Notes for review: the app needs Local Network permission (explained in its Info.plist strings). SSDP
discovery on a device needs Apple's multicast entitlement (`com.apple.developer.networking.multicast`),
which must be requested from Apple; without it the app still finds the player by Bonjour and by scanning.
The background audio mode only serves the optional lock-screen controls (a silent session, off by default).
