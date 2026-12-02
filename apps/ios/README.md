# HAP Revival for iPhone

A native SwiftUI remote for the Sony HAP-Z1ES and HAP-S1. It talks to the player
directly over your home network; no helper computer, no web view.

| Home | Now Playing | Library | Album |
|---|---|---|---|
| ![](screenshots/01-home.png) | ![](screenshots/02-now-playing.png) | ![](screenshots/03-library.png) | ![](screenshots/04-album.png) |

| Search | Player | Artist | Playlist |
|---|---|---|---|
| ![](screenshots/05-search.png) | ![](screenshots/06-player-settings.png) | ![](screenshots/07-artist.png) | ![](screenshots/08-playlist.png) |

## What it does

- Finds the player (Bonjour `_spotify-connect._tcp`, SSDP, a scan of the local /24, or an address you type).
- Now Playing with cover art, play/pause, next/previous, seek, shuffle/repeat, favourite/dislike,
  volume and mute on an S1, format badges (FLAC 24/96, DSD64…), live updates by the player's UDP push
  with a 3 s / 10 s poll underneath.
- The player's sound settings, read generically (Z1ES switches, S1 tone controls), and the sleep timer.
- Home shelves, a library with filter chips, album / artist / playlist pages, favourites. *Play all* on
  an album or a playlist plays the whole list as the player's queue (disc and track order for an album);
  tapping a track in one plays the list from there. Now Playing shows "2 of 10"; next / previous move in it.
- Search over the cached catalogue, plus an optional full track index (long; asked for explicitly).
- Playlists: create, add (one track per call, paced), delete; swipe to remove a track, *Edit* to drag one
  elsewhere. Each change takes about half a minute on the player; if it fails the list goes back as it was.
- Optional lock-screen and Control Center controls (Player tab › This app).
- English, French, German, Spanish, Italian, Japanese.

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

Run against the mock without a player: `python3 Tools/demo_player.py`, then launch the app in the
simulator with the argument `-HAPHost 127.0.0.1` (or type `127.0.0.1` on the connect screen).
`Tools/screenshots.sh <simulator-udid>` recaptures the screenshots.

Check the client against a real player, read-only: `swift run --package-path HAPKit hap-smoke <ip>`.
On macOS 15+ a freshly built command-line tool may be refused the local network; relay through
Apple's Python then: `/usr/bin/python3 Tools/tcp_relay.py <ip> 60200 --listen 60210` and
`hap-smoke 127.0.0.1 --port 60210`.

## TestFlight

1. Open `HAPRevival.xcodeproj` in Xcode, select the **HAPRevival** target › *Signing & Capabilities*,
   tick *Automatically manage signing* and choose your team. Or set it once for good in `project.yml`
   (`DEVELOPMENT_TEAM: ABCDE12345`) and run `xcodegen`.
2. Change the bundle id (`PRODUCT_BUNDLE_IDENTIFIER`, `org.haprevival.remote`) to one your team owns.
3. Create the app record in App Store Connect with that bundle id.
4. In Xcode: *Product › Archive* (destination "Any iOS Device"), then *Distribute App › TestFlight*.
   From the command line:
   `xcodebuild archive -project HAPRevival.xcodeproj -scheme HAPRevival -destination 'generic/platform=iOS' -archivePath build/HAPRevival.xcarchive DEVELOPMENT_TEAM=ABCDE12345`
   then `xcodebuild -exportArchive -archivePath build/HAPRevival.xcarchive -exportOptionsPlist <your ExportOptions.plist> -exportPath build/export`.

Notes for review: the app needs Local Network permission (explained in its Info.plist strings). SSDP
discovery on a device needs Apple's multicast entitlement (`com.apple.developer.networking.multicast`),
which must be requested from Apple; without it the app still finds the player by Bonjour and by scanning.
The background audio mode only serves the optional lock-screen controls (a silent session, off by default).
