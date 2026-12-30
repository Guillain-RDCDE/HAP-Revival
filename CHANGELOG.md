# Changelog

All notable changes to HAP-Revival will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added and fixed (2026-12-30, web remote and HAP Manager, six pull requests by @chenZ4)

- **HAP Manager 1.4.0** carries all of the following.
- **Favourites play in the order shown.** Starting a favourite, or Play all, queued that track's
  album, so the next favourite could be skipped. The queue is now the list on screen
  ([#29](https://github.com/Guillain-RDCDE/HAP-Revival/pull/29)).
- **Standby and wake are confirmed by a power reading**, in the web remote
  ([#30](https://github.com/Guillain-RDCDE/HAP-Revival/pull/30)) and in HAP Manager, which now wakes
  the player by its IP address and falls back to Wake-on-LAN
  ([#31](https://github.com/Guillain-RDCDE/HAP-Revival/pull/31)).
- **A favourite click stays with its track** when playback moves on before the player answers
  ([#32](https://github.com/Guillain-RDCDE/HAP-Revival/pull/32)).
- **Playback order in the web remote**: in order, shuffle by track, album or folder, and repeat off,
  one or all ([#33](https://github.com/Guillain-RDCDE/HAP-Revival/pull/33)).
- **HAP Manager remembers its language**, offers the choice on first launch on macOS, and the web
  remote opened on the same computer starts in that language
  ([#34](https://github.com/Guillain-RDCDE/HAP-Revival/pull/34)).
- The browser-side tests that came with these changes now run in CI.

### Fixed (2026-12-29, Russian and Chinese after a screen-by-screen pass)

- **HAP Manager 1.3.1, Android 1.0.4 and iPhone 1.0.4.** Wrong or awkward Russian and Chinese
  wording, English words left inside translated screens (reading status, logs, repair report),
  and labels cut off or overlapping. Several of the layout fixes apply to every language.

### Added (2026-12-29, Russian and Simplified Chinese)

- **HAP Manager 1.3.0, the web remote, the command-line tools, HAP Revival for iPhone 1.0.4 and for
  Android 1.0.3 now speak Russian and Simplified Chinese.** Russian was asked for in
  [#24](https://github.com/Guillain-RDCDE/HAP-Revival/issues/24). Chinese for HAP Manager, the web
  remote and the iPhone app was contributed by @chenZ4 in
  [#25](https://github.com/Guillain-RDCDE/HAP-Revival/pull/25) and
  [#26](https://github.com/Guillain-RDCDE/HAP-Revival/pull/26). The Russian has not been reviewed by a
  native speaker yet: corrections are welcome.

### Fixed (2026-12-29, "iPhone" on Android)

- Two notes of the Android app spoke of "this iPhone". They now say "phone".

### Fixed (2026-12-29, player requests behind an HTTP proxy)

- With a system HTTP proxy, the web remote could answer 502 because requests for the player's local
  address went to the proxy. They now go straight to the player. Found and fixed by @chenZ4 in
  [#27](https://github.com/Guillain-RDCDE/HAP-Revival/pull/27).

### Fixed (2026-12-24, one accent, two spellings)

- **An exact mirror could delete accented files it had just copied.** `é` can be stored as one
  character (NFC) or as a letter and its accent (NFD). macOS takes both for the same file name; HAP
  Sync did not. With `Björk/Jóga.flac` in one spelling in the music folder and in the other in a
  local copy set to "exact mirror", a sync on a Mac copied the file, then deleted it as extra; the
  next sync copied it again. The two spellings now compare as equal on macOS. Windows and Linux
  keep them as two files, and so does HAP Sync there.
- **A mirror takes a last look before each deletion.** It asks the disk whether the "extra" file is
  one it has just copied under another name, and whether the source has it after all (a file put back
  since the plan, a disk unplugged). In doubt the file stays, and the log says `kept`. Files the
  source only reaches through a linked folder are kept that way too: HAP Sync does not follow such
  links, so it does not copy them either.
- **A source folder that cannot be read stops the deletions.** Its files would look extra in the
  copy. The mirror now deletes nothing as long as it is there, copies as usual, says which folder it
  is, and what to do: make it readable, or choose a more precise source folder. The folders a system
  keeps at the root of a disk (`.Spotlight-V100`, `.Trashes`, `System Volume Information`…) do not
  count, nor does a link whose target is missing: what the copy has under that name stays.
- **A source and a destination inside each other** are now recognised when the same folder is written
  two ways.
- **On Windows, a mirror could remove a link to a folder inside the copy.** After it deleted an extra
  file reached through a junction (Python before 3.12), it took the junction for an empty folder.
  The files stayed in the folder it leads to, but no longer under that name. Links and junctions now
  stay.
- **No more doubles on the player.** A track the HAP already has under the other spelling was sent
  again as new. It now counts as there, and a changed track, a new track in a known folder and an
  album cover all keep the name the player already uses. Doubles made by an earlier sync are not
  removed: HAP Sync never deletes anything on the HAP.

### Fixed (2026-12-09, DSD tracks in the library)

- **DSD tracks read from the library were taken for PCM.** On a HAP-S1 (`0019404R`) the library
  gives a DSD file the DSD rate divided by 32, at 32 bits: DSD64 reads 88 200 Hz / 32-bit, under
  the catalogue codes `145` (`.dsf`) and `146` (`.dff`), and as `codec_type` `dsf` or `dsdiff` in
  the REST track objects. Only now-playing gives the real rate (`dsd`, 2 822 400 Hz). The web
  remote's badge read such a track as `PCM 32/88.2` from the library copy and `DSD2` over REST, and
  `library_audit.py` counted it as hi-res PCM from the disk catalogue, or as unknown over REST.
- `hap_media.dsd_rate_hz` turns either form into the real rate. `hap_catalog.CODECS` and
  `hap_db.CODEC_TYPES` know codes 145 and 146. The audit, `library_browser.py` and the web
  remote's badge use the real rate, so a DSD64 file shows as `DSD64`. The mock describes its DSD
  track both ways, as the player does. Codes and rates in
  [`docs/09-disk-layout.md`](docs/09-disk-layout.md#codec-enum-prop304b--ground-truth).
- **The phone apps too: HAP Revival for iPhone 1.0.3 and Android 1.0.2.** Same rule in Swift
  (`AudioFormat.dsdRate`) and Kotlin (`AudioFormat.dsdRateHz`); `LibraryReader` knows codes 145 and
  146 on both. A DSD64 track from the library copy or over REST now shows as `DSD64`, not `32/88.2`,
  `DSD2` or `5644`. The two places to fix were pointed out in the PR.
- Found and fixed by @miofaccialibro in [#21](https://github.com/Guillain-RDCDE/HAP-Revival/pull/21).

### Fixed (2026-12-08, the on-board flash is one eMMC, not SPI-NOR + NAND)

- **Corrected the storage story across the docs.** The MAIN board has a single flash chip — the eMMC
  `IC501` (4 GB Samsung `KLM4G1FE3B`) — and it holds U-Boot, the kernel and the rootfs; the rootfs is
  **ext4**, `root=/dev/mmcblk0p1`. The old pages claimed a separate **SPI-NOR `M25P32` (4 MB)** for
  U-Boot + kernel and a separate **raw-NAND** rootfs (`/dev/mtdblock2`, JFFS2). Both were artefacts of
  reading the GPL *kernel config* (a generic `M25P80` driver was compiled in; the `mtdblock2/jffs2`
  cmdline is a `CONFIG_CMDLINE` default that `CONFIG_CMDLINE_FROM_BOOTLOADER=y` overrides) rather than
  the board. The service-manual BOM lists no `M25P32`, and the i.MX6 `NANDF_*` balls are "Not used" or
  GPIO, so no NAND is wired. Updated `01-hardware`, `02-software-stack`, `04-smb`, `07-firmware`,
  `09-disk-layout`, `10-uart-console`, `14-nand-extract` (rewritten to an eMMC/ext4 pipeline),
  `15-forza-ioctl`, `00-overview`, `START-HERE`, `REFERENCE`, and a correction banner on the
  2026-06-03 recon note.
- **`14-nand-extract.md`** now dumps the eMMC partition and loop-mounts the ext4 rootfs (or `7z` /
  `debugfs` on WSL2); the old `jefferson`/JFFS2 pipeline is kept as an appendix explaining why it does
  not apply here.
- **`19-imx6-serial-download.md`**: the boot-fail-fallback route now names the reachable series
  resistor on the eMMC clock line — `R502` (27 Ω, `SD4_CLK`, MAIN board Side B next to `IC501`) — as
  the part to short to force serial-download mode, answering the page's own open question 3.
- Flagged by @GAGA-mel in [#20](https://github.com/Guillain-RDCDE/HAP-Revival/issues/20); his SPI-NOR
  and JTAG corrections check out against our service-manual copy. (His note had `R501`/`R502` on
  swapped nets — the schematic puts `R502` on CLK, `R501` on CMD — which does not change which part to
  short.)

### In the stores (2026-12-02 to 2026-12-04)

- **HAP Revival for iPhone**: 1.0 approved by Apple on 3 December; **1.0.1** (the unfolded iPhone Duo:
  the library on the left, Now Playing always open on the right) on sale since 4 December; **1.0.2**
  (artist photos, the simpler first screen) on sale.
- **HAP Revival for Android**: 1.0.0 on Google Play since 3 December; 1.0.1 (artist photos and the
  simpler first screen) on Google Play.
- **Store screenshots taken on a real HAP-Z1ES**, with its own covers, in six languages (App Store,
  iPhone Duo, Google Play), instead of the demo library. A few are now at the top of
  [`apps/ios/README.md`](apps/ios/README.md) and [`apps/android/README.md`](apps/android/README.md).

### Changed (2026-12-03, the first screen)

- **The first screen says only what matters**, on iPhone and Android: the record spins while the app
  looks for the player; a player found is one big button with its name; nothing found is one sentence
  and *Search again*. Typing an address and the demo moved behind *Other options*.

### Added (2026-12-03, artist photos in the phone apps)

- **HAP Revival for iPhone (1.0.2) and Android (1.0.1): artist photos.** Every artist with a picture
  in HAP Revival's artist base gets a round portrait in the lists, the search and the home shelves,
  and a full-width photo at the top of their page, with the photographer's credit (tap: the
  picture's page on Wikimedia Commons). The apps ask only for the index shards of the artists they
  show and keep everything on the phone; without a photo, the album cover or the initials stay. The
  demo player asks for nothing. Same keys in Swift (`HAPKit/ArtistBase.swift`), Kotlin
  (`hapkit/ArtistPhotos.kt`), JavaScript and Python, checked by the same test vectors.
- `tools/artistbase/fetch_famous.py`: the well-known musicians of Wikidata (31 680 with 15
  Wikipedia articles or more), fetched and cropped batch by batch for the base.

## [hap-sync-v1.2.2] — 2026-12-04

HAP Manager 1.2.2: before the first cover goes anywhere, it asks where.

### Changed (2026-12-04, where the covers go)

- **Asked once, remembered.** The first **Apply** (in the Covers tab or the web page's Covers
  page) asks where the covers go, with nothing chosen in advance: *In my files* (advised when your
  music lives elsewhere and is copied to the HAP: your files stay the reference and your usual
  sync carries the covers on), *On the HAP only*, or *Both*, each explained in a sentence. The
  answer is kept in `hap_sync.json` (`covers_where_chosen`) and shared by the window and the page;
  the page no longer keeps its own choice in the browser. Before, *On the HAP* was silently the
  default.
- **What changed, and where.** After an Apply, the log and the page say how many files changed in
  your music and on the HAP, in which folders, where the originals were backed up, and where the
  full list of the files is (`.hap_sync_cache/cover-changes-<date>.txt`). The command line prints
  the same.

## [hap-sync-v1.2.1] — 2026-12-04

HAP Manager 1.2.1: the cover check takes seconds instead of an hour, and the tabs stand up in a
side column. (1.2.0 was built the same day but never published: a quiet refresh that failed
still opened a dialog. Everything below is in 1.2.1.)

### Changed (2026-12-04, the cover check)

- **The player says which albums already show a cover.** Its own catalogue (`hdd_browse.db`, the
  file the web remote already copies) keeps one thumbnail per album and the whole folder tree, so
  `hap_db.folder_art` settles every album folder it shows with a cover without reading a file;
  only the others are read, as before. An album the player groups across several folders (two
  "Greatest Hits") cannot vouch for any of them and is read. Measured on the reference library
  (6 286 album folders, 96 000 files): **3.5 s** when the catalogue is current (it answers
  "nothing changed" in half a second), 1 min 36 s the very first time; the old check ran for
  more than 10 minutes on the same data, and about an hour the morning it was reported.
- **Nothing learned is lost.** The cover state is written every 25 files read on the share; it
  used to be written only at the end, so a check stopped or cut off started again from nothing.
- **The Covers tab opens on the last check** (`covers-last-check.json` next to the settings) and
  refreshes it quietly in the background the first time it is shown. A quiet refresh that fails
  (player asleep, share unreachable) says so in a line of the log, never in a dialog.
- **Listing your music folders is faster**: `local_index` takes the size and date from the
  directory listing instead of asking for each file again (7 s saved on 96 000 files, much more
  on a cold disk).
- `hap_db.sync` runs one copy at a time, so the Covers tab and the web remote never download the
  catalogue over each other.

### Changed (2026-12-04, the window)

- **The tabs stand up**: a dark column on the left with the web remote's colours, a symbol and a
  word per page, an orange mark on the page you are on, and the three Music pages set in under
  their heading ([`tools/hap_sidenav.py`](tools/hap_sidenav.py)). The window opens a little wider.

## [hap-sync-v1.1.0] — 2026-12-03

HAP Manager 1.1.0: the web remote it starts is now the phone apps in a browser, the covers can be
chosen as pictures, and artists get their faces.

### Added (2026-12-03, artist photos)

- **Artist photos in the web remote**: a round portrait for each artist (lists, search, the
  artist's page in 512 px, with the photo's credit), read from the new **HAP Revival artist base**:
  faces cropped by us from Wikimedia Commons ([`tools/artistbase/`](tools/artistbase/)), served
  as plain files. The page asks only for the index shards of the artists it shows, by a hash of
  their name: the server never sees a library. [`research/notes/2026-12-03-artist-photos.md`](research/notes/2026-12-03-artist-photos.md)
  also records why the photos are not kept on the player: a file carrying them stalled its
  database update for an hour.

### Added (2026-12-03, the cover editor)

- **Covers, as pictures.** HAP Manager's Covers tab gets **See them as pictures**: the web remote's
  new **Covers** page shows each album without a cover with the one proposed for it, ticks it with a
  click, offers other covers and a search for any album (**Change**), and takes the owner's own image
  dropped, pasted or picked (made a JPEG of at most 1000 px in the browser). Apply goes through the
  same code as the tab ([`tools/hap_coverdesk.py`](tools/hap_coverdesk.py)). Changes only from the
  computer running HAP Manager.
- The check shows its results as they come, and looks three albums up at once (MusicBrainz's one
  request a second is kept; the archive's index is fetched meanwhile).

### Changed (2026-12-03, the web remote rebuilt on the phone apps)

- **[`tools/webui.py`](tools/webui.py) is now the phone apps in a browser** ([`tools/web/index.html`](tools/web/index.html)):
  Home (quick picks, *Recently played*, *Recently added*, *Your favourites*, *Most played*,
  *Hi-Res & DSD*, playlists), Search, Library, an album, an artist, a playlist with editing, and a
  full-screen player. A phone gets tabs, a mini player and a player that slides up; a computer gets
  a sidebar, a player bar and, on a wide screen, the player always open with the rest of the album.
  Covers everywhere, the page behind an album in the colour of its cover, keyboard shortcuts.
- **The library comes from the player's own database**, as on the apps: the server downloads the
  catalogue at start-up ([`tools/hap_weblib.py`](tools/hap_weblib.py), on top of `hap_db`), keeps
  it current, and answers every screen and every search from it in milliseconds (measured on an
  80 000-track library: 2-20 ms a screen, 70 ms a search, against 40-90 s for a REST listing and a
  92-minute harvest before search). Without a copy, the REST API answers as before.
- `hap_db.Catalog` gains the apps' home lists (`newly_added`, `recently_played`, `most_played`,
  `hi_res`), `artist`, `artist_tracks` and `search`.
- **Faster everywhere** (measured on a Z1ES over Wi-Fi, details in
  [`research/notes/2026-12-03-remote-performance.md`](research/notes/2026-12-03-remote-performance.md)):
  a refresh of the player's state 224 → 38 ms (only what changes on its own is re-read, the rest
  side by side); album grids start from the library copy's own thumbnails, as Sony's app does,
  and covers are kept on disk (a page of tiles 2.0 → 0.3–0.6 s); the remote's own plays and
  favourites are written into the copy instead of downloading the 61 MB catalogue again (the
  player offers no diff); one full download per sync at most, syncs after edits merged; the
  catalogue in two ranges side by side (15.0 → 13.1 s); gzip and kept-open connections between
  the browser and the server (the page 348 → 106 kB).
- New routes: `/api/library/status`, `/api/library/home/<section>`, single albums, artists and
  tracks, `/api/library/artists/<id>/tracks`, `POST /api/library/sync`, `/api/cover` (covers from
  the player, cached; only the player's own URLs). The now-playing state carries the album id and
  the place in the queue. `webui.py --demo` uses the apps' bigger demo library when the repository
  has it.

## [hap-sync-v1.0.0] — 2026-12-03

Everything since `hap-sync-v0.6.0` (2026-11-29). **HAP Sync and HAP List are now one program,
HAP Manager**, for Windows (`HAPManager.exe`) and, new, macOS (`HAP Manager.app`, signed and
notarized, in `HAP-Manager-macOS.zip`). It finds the album covers that are missing before Sony
switches Gracenote off, and adds them inside the files. Installed copies of HAP Sync offer this
release in their footer and become HAP Manager by themselves: the release still carries the exe
under its old name, `HapSync.exe`, and the tag keeps its `hap-sync-v` prefix for that reason.

The project now shows three things to install: HAP Manager, and the native HAP Revival app for
iPhone and for Android (both in store review). Everything else in the repository is for tinkerers.

### Added (2026-12-03, the phone apps)

- **HAP Revival for iPhone** ([`apps/ios`](apps/ios/README.md), SwiftUI) and **for Android**
  ([`apps/android`](apps/android/README.md), Kotlin and Compose): a native remote that talks to the
  player directly. Now playing with covers, the player's sound settings and sleep timer, the whole
  library read from the player's own database (about 15 s for 80 000 tracks, kept current with its
  diffs), whole albums and playlists played as the queue, playlist editing, every cover downloaded
  once and kept, a download that pauses when the player sleeps and resumes by itself, a demo player
  inside the app. Submitted to the App Store and to Google Play; links in the
  [README](README.md). Their privacy policy: [`docs/PRIVACY.md`](docs/PRIVACY.md).

### Added (2026-12-02, the whole library in one download)

- **[`tools/hap_db.py`](tools/hap_db.py) gets the player's catalogue the way Sony's own app does**:
  `downloadByDiff` hands over `hdd_browse.db` itself (61 MB, about 15 s, against 92 minutes for
  `hap_library.py harvest` over REST), then small history files that are replayed onto the copy in
  one transaction. The copy is checked, kept in `~/.hap-revival/` (it is the owner's library, never
  the repository's), and answers in the same JSON shapes as `hap_library`. Research note:
  [`research/notes/2026-12-02-database-download.md`](research/notes/2026-12-02-database-download.md).

### Changed (2026-12-03, three products, and the research scripts set apart)

- **`tools/` holds what HAP Manager and the command-line tools run on.** The exploration scripts
  moved to [`research/tools/`](research/tools/): `call.py`, `api-fuzzer.py`, `smoke_live.py`,
  `extract_rootfs.sh` and the `apk-decompile.md` recipe. They work as before
  (`python research/tools/call.py …`), the suite still runs them, and every link points there.
- **The README, Start Here, the reference and Help in five minutes** open on the three things to
  install. HapSync.exe and HapList.exe are no longer described as programs of their own;
  `tools/hap_gui.py` and `tools/hap_list_gui.py` still start HAP Manager on their tab.

### Changed (2026-12-02, one program: HAP Manager)

- **HAP Sync and HAP List are now one program, HAP Manager** (`HAPManager.exe` on Windows,
  `HAP Manager.app` on macOS). One window, five tabs: **Player** (find the player, its status, Wake,
  the Windows access check, and the phone remote started from the window), **Music** (the copy, plus
  "check a folder" and "compare"), **Covers**, **Spotify** (formerly HAP List) and **Repairs**
  (formerly the Fix tab). `python tools/hap_manager.py` starts it; `hap_gui.py` and
  `hap_list_gui.py` still work and open it on their tab; every command-line tool is unchanged.
- **One settings file.** Everything stays in `hap_sync.json`, the file `hap_sync.py` reads. HAP
  List's `hap_list.json` is moved in by itself on the first start (and renamed
  `hap_list.json.migrated`). Saving from the window no longer drops keys it does not know. The Mac
  app keeps its settings in `~/Library/Application Support/HAP Manager`.
- **Finding the player is tolerant.** It tries the last address that worked first (0.2 s on our
  network), then sweeps every real local network with a 1.5 s probe and a second round for the
  addresses that stayed silent, and asks a busy player twice. VPN addresses (a Tailscale `/32`,
  `100.64.0.0/10`) and link-local adapters are no longer swept when a real network exists;
  `ipconfig` is read in any Windows language. A progress bar shows the sweep; when nothing answers,
  one plain sentence says what to check and the address box takes a typed address. The address
  found is saved at once. On macOS, a blocked "Local Network" permission is recognised and
  explained.
- **Spotify lists without the hunt for a file.** Spotify no longer opens its API to new apps, so the
  list still comes from Exportify — but the Exportify button now watches the Downloads folder and
  picks the CSV up by itself. A CSV dropped on the program's icon opens on the Spotify tab.
- **Releases** carry `HAPManager.exe`, and the same file as `HapSync.exe` so that installed copies
  of HAP Sync update themselves into HAP Manager. The build is one spec,
  [`tools/HAPManager.spec`](tools/HAPManager.spec), for `tools/build_gui.ps1` (Windows) and
  `tools/build_mac.sh` (macOS, with the Local Network sentence in its `Info.plist`).

### Added (2026-12-02, HAP Manager)

- **`--selftest`**: `HAPManager.exe --selftest` checks that the program is complete, finds the
  player without writing anything to it, and writes the result to `hap-manager-selftest.txt`. The
  Windows build runs it on every build.
- **The Mac app follows the language set in System Settings**, which a Finder-launched app does not
  get through `LANG`.

### Fixed (2026-12-02)

- **The web remote no longer shares a busy port on Windows.** `http.server` sets `SO_REUSEADDR`,
  which on Windows lets two programs bind one port; the remote now claims its port and moves to the
  next free one.

### Added (2026-12-02, album covers before Gracenote goes dark)

- **HAP Sync finds the album covers that are missing, and adds them inside the files.** Sony
  switches Gracenote off for these players on 28 February 2027, and with it the player's own way of
  fetching covers. The player shows only art embedded in the tags, so HAP Sync checks first: "812
  albums already have a cover. 4 don't: these." For each of those it looks the album up on
  MusicBrainz and shows the Cover Art Archive's front cover it found, or "not sure" (unticked), or
  "not found". You tick, choose once where the covers go — **on the HAP only** (your files stay
  exactly as they are), **in your files** (each one backed up first; the next sync carries them), or
  **both** — and apply. A new **Covers** tab in HAP Sync, `hap_sync covers` on the command line
  (`--apply player|files|both`, `--yes`, `--include-uncertain`), `"covers_apply"` in the config, in
  all six languages.
- **The sound is never touched.** The cover goes in as a FLAC `PICTURE` block (front cover), an
  ID3v2 `APIC` frame (MP3, DSF) or an MP4 `covr` item (M4A, ALAC; chunk offsets moved when the
  header comes first). Each file is rewritten beside the original, its audio compared with the
  original's (FLAC: STREAMINFO with its MD5 and every frame byte; M4A: every `mdat` byte and where
  each chunk points), its tags read back, and only then swapped in. On the HAP, a file is uploaded
  under a temporary name, then swapped in. WAV, AIFF and other formats are listed as not supported
  and never touched. Checked against metaflac, ffprobe and decoded-audio MD5s on FLAC, MP3, AAC and
  ALAC files. New modules [`tools/hap_covers.py`](tools/hap_covers.py) and
  [`tools/hap_embed.py`](tools/hap_embed.py), standard library only.
- **On the HAP only** stays on the HAP only: the plan remembers which copies got a cover, so the
  next sync does not copy your coverless file back over it (until you change that file yourself).
- **Polite to MusicBrainz**: one request per second at most, a User-Agent naming the project, a
  timeout on every request, a 503 waited out (2, 5, 10 seconds or the server's Retry-After), a quiet
  stop when offline, and a cache so a second check asks nothing again. Written up in
  [`docs/12-music-sync.md`](docs/12-music-sync.md#album-covers-musicbrainz).

### Fixed (2026-12-02, cover art)

- [`docs/04-smb.md`](docs/04-smb.md#cover-art) said the player shows a `cover.jpg` left in the album
  folder. It does not: albums with one still show as coverless on a real unit (as
  [`hap_fixit.py`](tools/hap_fixit.py) recorded). Only art embedded in the files counts.

### Fixed (2026-12-02, live track changes on macOS)

- **`hap_notify.py` crashed on macOS** with `OSError: [Errno 48] Address already in use`:
  `main()` opened the listening socket, then `with notifier:` opened it a second time. Windows
  accepts a second bind of the same port; macOS refuses it. `open()` now does nothing when the
  socket is already open, and the start-up line shows the port actually used (it said `0` when
  the system picked one). Checked live on a Mac against a HAP-Z1ES; a test covers the double open.

### Added (2026-12-02, whole albums and playlist editing)

- **A whole album or playlist plays as the queue.** Sony's Android app (HDD Audio Remote 4.3.1,
  decompiled) does it in two calls: `createPlayingListAndQuickPlay` on the first track, then
  `createPlaylist` with empty `params` and `data: "playingListId=<id>&trackIds=…&positions=…"`.
  Confirmed on our Z1ES: a 10-track album, next and previous inside it. `HAP.play_album`,
  `HAP.play_playlist` and `HAP.play_tracks` in `tools/hap_client.py`.
- **A track is removed from, or moved inside, a user playlist**: `HAP.remove_from_playlist` and
  `HAP.move_in_playlist` (`updatePlaylist`, types `1` and `1,0`). They refuse when the track is no
  longer where the caller saw it, and the player refuses a stale version.
- **The web UI**: *Play all* on an album or a playlist, a track in one plays the list from there,
  and a user playlist's tracks have move and remove buttons. Album tracks are listed in disc and
  track order (the player lists them in no particular order). New strings in all six languages.
- **The mock behaves like the player**: a real play queue (one track after a quick-play, the whole
  list after the fill, `listIndex` from 0), `updatePlaylist` with every edit type on playlists and
  on the queue, a stale version refused, the REST `playqueue` and `playqueue/tracks` shapes.
- Research note:
  [`research/notes/2026-12-02-album-queue-and-playlist-edit.md`](research/notes/2026-12-02-album-queue-and-playlist-edit.md).

### Fixed (2026-12-02, the docs)

- "Playing a whole album is not possible through this API" (`docs/03`) was wrong: the first call
  was tried alone. `docs/03`, `docs/16`, `docs/21` and the method catalogue now give the two calls
  and the edit types.
- "One track per call" (`docs/21`) was too strong: what adds nothing is a repeated type
  (`types=4,4`); one `types=4` with several ids adds them all, and a playlist can be created with
  its tracks.

### Fixed (2026-12-02, DNS answers to EDNS queries)

- **`tools/hap_intercept.py` answers an EDNS query with a well-formed reply.** A query that
  carries an EDNS record (OPT), as a forwarding resolver such as a router's dnsmasq sends it, had
  that record copied into the reply, where the answer belongs. The A answer and the empty answer
  now repeat the question and nothing after it. The radio proxy, which shares these helpers, drops
  its own trimming.

### Added (2026-12-02, smart lists)

- **What the player records about our listening**, measured read-only on our Z1ES: a play counter
  on every track (`number_of_plays`, in every REST track object), Recently Played and Most Played
  capped at 100 tracks each, and no time of play anywhere. Recently Played holds each track once,
  most recent first, about 7 to 8 hours of listening.
  [The note](research/notes/2026-12-02-listening-data.md).
- **[`docs/23-smart-lists.md`](docs/23-smart-lists.md)**: the design of Daily Mix 1–6, Discover
  Weekly, On Repeat, Evening, Weekend, Time Capsule, decade mixes and radios, built from the music
  on the disk and computed on the phone: plays rebuilt from successive readings and live
  notifications, artist tags from MusicBrainz and similar artists from ListenBrainz (cached, one
  request a second), taste clusters, sequencing without the same artist twice in a row, and
  playlists written to the player without leaving old copies behind.
- **`tools/smart_lists.py`**, the reference engine, deterministic (its own seeded generator,
  integer sampling, rounded scores), and its `dry-run`, which prints the lists for a harvested
  catalogue and writes nothing to the player. On our library: 4 tastes and 5 lists in 1.2 s,
  before any enrichment.
- **Shared test vectors** in `tests/fixtures/smart_lists/` (four simulated listeners, the play
  reconstruction, the write plan, the primitives) for the coming Swift and Kotlin ports.

### Added (2026-12-01, the radio proxy)

- **`tools/hap_radio_proxy.py` brings https radio stations back.** From any machine on the LAN, it
  answers the player's lookups of `opml.radiotime.com`, passes its TuneIn requests on, and relays
  the https streams as plain http, song titles included. It answers only the player and relays
  only addresses it handed out itself. On start it checks, read-only, whether the player's TuneIn
  requests come through it. Its messages are in all six languages. Set-up and undo:
  [`docs/22-keep-radio-working.md`](docs/22-keep-radio-working.md).

### Added (2026-12-01, the mock learns the S1)

- **`tools/mock_hap.py --model HAP-S1`** answers what an S1 answers differently: a volume stage
  (`getVolumeInformation` 0 to 74, `setAudioVolume` returning `[0]`, REST `volumelevel` without
  min/max), the S1's sound settings with tone control (−10 to +10), and `500` for a REST setting
  the S1 lacks. Shapes from a real HAP-S1 (issues #11 to #13). A Z1ES stays the default.
- **Both models answer `41036`** for Sony's emptied service list (`getContentList` on
  `netService:audio` without a `serviceName`), as the players have since 30 November (issue #10).

### Fixed (2026-12-01, the mock)

- `getSoundSettings` carries each target's `candidate` list, as in the Z1ES capture, and
  `getVolumeInformation` answers `target: ""` like it.
- The REST settings answer `{"setting": {"name": …}}`, the key a real player uses (the mock said
  `target`), and take the name in lower case or in its JSON-RPC spelling, with or without
  `sound/`. A setting the player lacks answers `500` on both models (checked on our Z1ES; the
  mock said `404`).

### Added (2026-12-01, a fifth HAP-S1 report, and Sony empties the radio menu)

- **Issues #10 to #13 from @miofaccialibro, a HAP-S1 on `0019404R`**, folded into
  [`docs/18-community-findings.md`](docs/18-community-findings.md).
- **Since 30 November Sony's list of music services is empty**: the radio menu and Sony's app
  show no service. `getContentList` on `netService:audio` returns `41036`, on the S1 and on our
  Z1ES. TuneIn asked by name still plays (checked on our Z1ES). Noted in
  [`REFERENCE.md`](docs/REFERENCE.md) and the [API catalog](research/api-method-catalog.md).
- **Spotify as a radio station works**, on their S1, with Spotify's own headless client (Soloist):
  the first route of our plan, done by an owner.
- **The FLAC radio question is answered**: no FLAC over the radio player; AAC up to 48 kHz and
  576 kbps. Added to the [TuneIn note](research/notes/2026-08-25-tunein-is-alive.md).
- **API catalog**: S1 answers for `getVolumeInformation`, `setAudioVolume` and `getSoundSettings`
  (tone control −10 to +10); a station plays without `path` (the open question, settled);
  `stopPlayingContent` v1.0 confirmed on our Z1ES; `getSupportedFileType` and
  `getStorageInformation` are absent on the S1 too.
- [`HELP-IN-5-MINUTES.md`](docs/HELP-IN-5-MINUTES.md): the S1 volume range is readable from the
  API after all.
- The issue form's *General discussion* link gave a 404 (the project has no Discussions; everything
  goes through issues): the link is removed.

### Added (2026-11-29, a fourth HAP-S1 report)

- **Issue #9 from @PawelKorzec2008, a fourth HAP-S1 on `0019404R`**, folded into
  [`docs/18-community-findings.md`](docs/18-community-findings.md). It fills the three DIAG
  screens we had asked for: *Audio → Select Input* on an S1 (`LINE1`, `LINE2`, `OPT`, `COAX`),
  *Ether* (*Network Info* with a `1Gbps` link speed, and *Ping*), and *IR Learning*, greyed out on
  the S1 — a Z1ES-only feature, as both service manuals say. A fourth S1 reads volume `0` and
  `74`, so that range is now treated as the rule. The `sound/` segment in
  `…/settings/sound/<setting>` turns out to be optional (checked on our Z1ES). Updated
  [`05-diag-modes.md`](docs/05-diag-modes.md), [`HELP-IN-5-MINUTES.md`](docs/HELP-IN-5-MINUTES.md)
  and [`01-hardware.md`](docs/01-hardware.md). Corrected: we had written that the *Ether* page was
  missing from our copy of the service manual; it was there.

### Changed (2026-11-29, matching reviewed song by song)

- **The Spotify matching finds five more songs** after a song-by-song review of a real run
  (870 liked songs, full catalogue): a `/version` suffix is noise, a `Something - Title`
  compilation tag is also indexed under `Title`, `versione` / `vers.` are noise, a name in
  brackets is tried as the title, and a one-word title that starts the other is accepted from the
  same artist at a similar length. The review found no wrong match among the 402 songs found.
  Each case is a test; written up in
  [`docs/20-spotify-to-favourites.md`](docs/20-spotify-to-favourites.md#a-song-by-song-review-of-the-result).

## [hap-sync-v0.6.0] — 2026-11-29

Everything since `hap-sync-v0.5.0` (2026-10-26). The release now carries a second program,
**`HapList.exe`**: it rebuilds a streaming service's liked songs and playlists on the player from
the music on its disk. HAP Sync opens it from its Help menu.

### Added (2026-11-29, HAP List gets a window)

- **[`tools/hap_list_gui.py`](tools/hap_list_gui.py), built as `HapList.exe`** next to
  `HapSync.exe` by `tools/build_gui.ps1` and the release: pick the list, choose Favourites or a
  playlist name, choose the catalogue (last reading of the player, or a copy of `hdd_browse.db`),
  Analyse (writes nothing; every song in a sortable, coloured table), then Apply with a progress
  bar. Six languages, like HAP Sync. HAP Sync's Help menu opens it; it runs without HAP Sync.
- `hap_list.py` split into an engine (`load_tracks`, `analyse`, `apply_playlist`,
  `apply_favorites`) shared by the command line and the window.
- CI builds both exes on Windows at every push, so a broken build shows before a release; the
  window's tests run under Xvfb and on Windows.

### Added (2026-11-29, playlists on the player, and HAP List)

- **Playlists can be created on the player again.** `createPlaylist`, `updatePlaylist` and
  `deletePlaylist` (from Sony's app, payloads read in the player's own `HAP_app.html`) were tested
  live on a HAP-Z1ES: create, fill, read back, delete. Two traps measured and written up: several
  tracks in one `updatePlaylist` are accepted and add nothing, and writes sent without a pause make
  the player restart its services after a few tracks. New client
  [`tools/hap_playlists.py`](tools/hap_playlists.py) (paced, resumes after a drop-out); the mock
  player now has playlists with the same behaviour.
- **New tool HAP List, [`tools/hap_list.py`](tools/hap_list.py)**: a playlist exported from a
  streaming service becomes a real playlist on the player, same name and order, from the music on
  its disk, with a checklist of the missing songs. Replaces its own playlists on the next run,
  never one of yours without `--replace`. First real run: a 102-song Spotify playlist became 45
  tracks on the player, read back in order. Written up in
  [`docs/21-playlists-and-hap-list.md`](docs/21-playlists-and-hap-list.md).

### Added (2026-11-29, your Spotify likes as favourites on the HAP)

- **New tool [`tools/spotify_to_favorites.py`](tools/spotify_to_favorites.py)**: reads a Spotify
  list (Liked Songs or any playlist, as Exportify CSV, JSON or text), finds each song in the
  player's catalogue despite differences in spelling, versions and tags, and marks what it finds
  as favourites on the player. Dry run by default with a CSV report; `--apply` writes, saving an
  undo journal after every track (the player takes about 30 seconds per favourite); `--undo`
  removes exactly what it added. `--catalog` reads a copy of `hdd_browse.db` instead of a
  90-minute harvest: its track ids are still the ones the player uses. First real run: 870 liked
  songs, 353 tracks found and marked, all read back from the player. Written up in
  [`docs/20-spotify-to-favourites.md`](docs/20-spotify-to-favourites.md), with the false friends
  that shaped the matching rules (now tests in `tests/test_spotify_to_favorites.py`).

### Added (2026-11-24, a third HAP-S1 report)

- **Issue #8 from @thomasmomot, a third HAP-S1 on `0019404R`**, folded into
  [`docs/18-community-findings.md`](docs/18-community-findings.md). Three facts: in standby, every
  `contentplayer` endpoint except `powerstate` answers `500` (new trap, added to
  [`docs/16-gotchas.md`](docs/16-gotchas.md) §5); the S1 volume range is again 0–74, with the first
  non-default tone-control values read back; and **Spotify Connect is switched off on the S1 as
  well** — same mDNS announcement, same `getInfo` status `102`, player on or in standby (noted in
  [`docs/REFERENCE.md`](docs/REFERENCE.md#spotify-switched-off-by-sony-on-17-november-2026)).

### Added (2026-11-23, a root path that does not need the UART)

- **New analysis: i.MX6 serial download as a second way to a root shell**, written up in
  [`docs/19-imx6-serial-download.md`](docs/19-imx6-serial-download.md). Derived from Sony's own
  published GPL U-Boot and the service manual, not from hardware yet. The player's production
  U-Boot is built **unsigned** (`CONFIG_SECURE_BOOT` is not set for the `mx6_anap` board, and the
  boot header's CSF pointer is `0`), which is the build for a part with **open** secure-boot fuses.
  Such a part will run our own unsigned U-Boot in RAM over USB through the boot ROM's Serial
  Download Protocol — no signature, and no UART. From there the **eMMC** rootfs (the ANAP U-Boot
  boots `root=/dev/mmcblk0p1`, which also corrects the raw-NAND/JFFS2 assumption in
  [`docs/14-nand-extract.md`](docs/14-nand-extract.md)) can be dumped to recover the firmware AES
  key. The one obstacle is that `BOOT_MODE[1:0]` is strapped to internal boot (`0b10`), so SDP must
  be triggered by a boot-failure fallback or a one-resistor rework. All of it is pending the next
  bench session; the fuse state is inferred from the shipped build, not yet read from silicon.

### Changed (2026-11-23, first console session: the UART is silent)

- **First bench session on the serial console, on the reference HAP-Z1ES — negative.** The PC side
  was proven by loopback, then the player was listened to at boot, after boot and in DIAG mode:
  zero bytes. Measured with the player running, the console-out line and the 3.3 V pin are at 0 V
  **even on the factory header `CN4008`**, so the rear port is not the cause. The Sony kernel does
  expect a console on these pins; the leading explanation is unfitted 0 Ω links (R701, R702, R705)
  on the MAIN board, under the DSP daughter board — unverified. Full account, measurements and what
  to check next in [`docs/10-uart-console.md`](docs/10-uart-console.md#bench-session-2026-11-23--the-console-is-silent).
- **The rear socket `CN4007` is fragile**: it came off the IO board while the cable was re-seated.
  Contacts are on the top of the slot (FFC contacts up). Two wiring diagrams added under
  `research/captures/2026-11-23-*`.
- **Breakout board correction**: `B0D84641C2` is 0.5 mm only; a board with a fitted 1.0 mm socket
  is needed.
- **DIAG mode** ([`docs/05-diag-modes.md`](docs/05-diag-modes.md)): Z1ES *Version Info* on `19404R`
  recorded (uCON `049`, HW Rev. `1`), and the factory Wi-Fi test network `SONY_HAP_TEST` /
  `SONY_HAP_TEST` found and joined — no TCP port open in that mode.

### Changed (2026-11-21, Sony switched off Spotify on the HAP)

- **Spotify Connect no longer works on the HAP-Z1ES or the HAP-S1.** Sony ended its network
  services on 71 older products on 17 November 2026, both HAP players included. A notice at the top
  of the README; the Spotify section of [`docs/REFERENCE.md`](docs/REFERENCE.md#spotify-switched-off-by-sony-on-17-november-2026)
  rewritten with Sony's notice references, what we measured on our player on 21 November (still
  announced in mDNS, `getInfo` answers `102 ERROR-BAD-REQUEST`, gone from the Spotify app), what
  still works, what owners can do today, and the two routes this project now takes to bring
  Spotify back. The earlier lossless measurement is kept as history.

## [hap-sync-v0.5.0] — 2026-10-26

Everything since `hap-sync-v0.4.0` (2026-10-08). HAP Sync now keeps backup disks in step in the
same run as the player, and says once — not fifty times — when the HAP has not mounted its USB
disk. Installed copies of 0.4.0 offer this release in their footer.

### Added (2026-10-26, HAP Sync keeps backup disks in step)

- **A sync line can point at a local folder instead of a HAP share.** Write `"dest"` in place of
  `"share"` in `hap_sync.json`, or pick **Local folder** in the line's target box in HAP Sync, and
  the same run copies that folder to a second disk, a third, as many as you add. The HAP lines
  run first; the copies follow. A copy carries every format (only junk is left out), compares
  size and modification time, keeps the dates, and writes each file under a temporary name
  before renaming it, so an interrupted run never leaves a truncated file.
- **Each copy says what to do with files that left the source**: `keep` (never delete, the
  default), `list` (show them in the plan) or `mirror` (delete them, and the folders that end up
  empty). A mirror holds its deletions back when the source is empty or when they would remove
  more than half of the copy — a wrong or unplugged source, far more often than a clean-up —
  until `sync --allow-mass-delete`.

### Fixed (2026-10-26, a USB disk the HAP has not mounted)

- **A share the HAP does not serve is reported once, not once per file.** The plan comes from
  the cache, so it listed fifty files for `HAP_External` while the HAP had not mounted its USB
  disk (it waits for a confirmation on its front screen), and every upload then failed on its own
  with a full SMB dump. `sync` now checks each share before uploading and names the cause.
- **Two lines feeding the same share no longer lose each other's uploads from the cache**: within
  one run a share is indexed once and both lines fold into the same index.

### Fixed (2026-10-12, push notifications on Windows)

- **`hap_notify` no longer stops listening on Windows right after subscribing.** To open the
  firewall's UDP mapping it sends one datagram to the player's API port, where nothing listens on
  UDP; the ICMP "port unreachable" that comes back surfaces on Windows as `ConnectionResetError`
  on the next receive, and the listener took it for a closed socket. The command-line listener
  received nothing and the web remote's instant refresh silently fell back to its three-second
  timer. Found by running the suite on Windows, which CI now does on every change, and which
  every release build now waits for.

### Changed (2026-10-12, tooling)

- Every URL the tools open goes through `hap_common.http_open`, which refuses anything but http
  and https. The ruff rules now include security, simplification and complexity checks, and the
  code is `ruff format`ted. The August detail log moved to
  [`docs/history/`](docs/history/CHANGELOG-detail-2026-08.md).

## [hap-sync-v0.4.0] — 2026-10-08

Everything since `hap-sync-v0.3.0` (2026-09-25). The downloadable
[`HapSync.exe`](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest/download/HapSync.exe)
(Windows x64, 14.3 MB, self-contained — SHA-256
`f35f980c0e852c1117b36c5b6e3ebefb0d7a11d5df8ae3112eb0f4a7f10ec1c2`, also in the release's
`SHA256SUMS.txt`) is the first built by CI from the tag, the first that shows its version, and the
first that updates itself. The rest of the repository shares one set of modules, speaks six languages in the
sync window, and is tested end to end against the mock player.

### Added (2026-10-07, every tool knows when it is out of date)

- **One version number, and every tool checks it against the latest release.**
  `tools/hap_update.py` holds `VERSION` (0.4.0, the next release) and asks GitHub's releases API,
  once a day at most and never when `HAP_NO_UPDATE_CHECK=1`, whether a newer `hap-sync-v*` release
  exists. HAP Sync shows its version in the footer and, when there is a newer one, an **Update to
  X.Y.Z** button: one click downloads the new `HapSync.exe` next to the running one, checks its
  SHA-256 against what GitHub published, swaps the two files and starts the new one. A **Help**
  menu checks on demand and shows the version. The web remote shows a banner with the same
  one-click update (from the machine that runs it: `git pull --ff-only` for a clone, the release's
  zip laid over a downloaded folder, then the server restarts itself) and a *Check for updates*
  button under the gear. Every command-line tool answers `--version` and, on a terminal, ends a run
  with one line when a newer release is known; `python tools/hap_update.py check|apply` does the
  same by hand. All of it in the six languages.
- **Releases are built by CI.** Pushing a tag `hap-sync-vX.Y.Z` builds `HapSync.exe` on Windows,
  refuses a tag that does not match `VERSION`, and opens a draft release with the exe and its
  `SHA256SUMS.txt` attached; publishing the draft is the human step. The update check reads the
  SHA-256 from the release's asset digest, the sums file, or the notes, and refuses to install
  an exe it cannot verify.

### Changed (2026-10-05, one definition of everything)

- **The tools share their knowledge of the player instead of copying it.** Four new modules hold
  what used to exist in two to four copies each: `tools/hap_common.py` (ports, share names,
  Wake-on-LAN, the TCP probe, the JSON cache and capture files, the Windows UTF-8 console fix),
  `tools/hap_media.py` (playable formats, sidecars, junk patterns, the FLAC/WAV header readers,
  the 192 kHz ceiling), `tools/hap_catalog.py` (the `hdd_browse.db` schema, codec codes, the
  read-only connection) and `tools/hap_png.py` (the PNG encoder behind the mock's covers and the
  PWA icons). The two lists of what the HAP plays had already drifted apart — the validator did
  not know `.webp` or `.lrc` as sidecars — and now cannot.
- **One JSON-RPC transport.** `hap_client.rpc_post` builds and sends the ScalarWebAPI envelope;
  `HAP.call` interprets its reply, and `call.py`, `discover.py` and `api-fuzzer.py` use it rather
  than three private copies. Captures are written by one `save_capture`.
- **The web UI's page is a file.** `tools/web/index.html`, `manifest.webmanifest` and `sw.js`
  replace the 1 350-line string inside `webui.py` and the trick that re-read the server's own
  source to pick up edits. The rendered page is byte-identical; the server re-reads the files on
  every request. `webui.py` itself is a route table (`GET_ROUTES`, `SIMPLE_ACTIONS`,
  `POST_ROUTES`) around a testable `build_state()`.
- **`hap_sync` no longer exits the process from inside a library call.** A failed SMB session
  raises `SmbError`; the GUI shows it in a dialog and the CLI prints it. The transfer plan is made
  of named tuples (`LocalFile`, `PlanEntry`, `Job`) rather than positional 4-tuples, and
  `local_index` returns `(files, skipped)` instead of ending its stream with a sentinel.
- **Every command line is `main(argv=None)` with argparse**, including `hap_companion.py` and
  `library_browser.py`, which parsed `sys.argv` by hand; `hap_library.py`'s paging flags now work
  on either side of the subcommand, as its docstring always claimed (a flag given before the
  subcommand used to be silently reset to its default).
- **Lint configuration in `pyproject.toml`** (ruff: pycodestyle, pyflakes, isort, pyupgrade,
  bugbear and ruff's own rules, 100-column lines, Python 3.10 target), applied across the tree.
  `smb_doctor.py` gained a `main`, `hap_screen.tool_get` takes the port it talks to, and
  `pwa_icon_path` keeps the path-traversal guard in one testable function.

### Changed (2026-10-06, the second pass)

- **HAP Sync speaks every language it claims to.** Seventy strings the GUI still showed in
  English whatever the menu said — every log line, status line and dialog — now go through the
  catalogues, in all six languages. The LAN scan behind "Auto-detect" moved to `discover.py`
  (`find_hap`, `scan_subnets`, `identify`), the config helpers and the full plan file to
  `hap_sync.py`, so the window is only a window and both are tested without tkinter. Two real
  bugs came out of driving the window headlessly: the fix-access and the sync jobs read tkinter
  variables from the worker thread, which blocks outside the main loop; both now capture what
  they need before starting.
- **The catalogues are files.** `tools/locales/<lang>.json`, one per language, loaded by
  `i18n.py` (and bundled by `build_gui.ps1`). A test checks that every language has every key with
  the same placeholders; one key was missing from five of them.
- **The mock answers what the smoke test asks.** Push subscriptions with real UDP `NOTIFY`
  datagrams (three per event, one `SEQ`, the player's own UUID), the contentplayer REST surface,
  TuneIn registration and a tiny browse tree, `417` on `Expect: 100-continue` and a preflight
  without `Allow-Headers`. `smoke_live.py` therefore passes every check against it, and the web
  UI's `PushWatcher` is tested end to end. `HapNotifier` learned to report an OS-picked port.
- **`hap_intercept` keeps its log in an object** (`EventLog`) instead of two module globals.
- **CI runs the GUI tests** in their own job under Xvfb; the ruff pin is exercised locally too.

### Added (2026-10-05, the suite covers what it ships)

- **The suite grows from 302 to 503 tests** (then to 576 with the second pass: the GUI's every
  tab, the LAN scan, the SMB session with pysmb faked, the mock's push and REST surfaces, the
  smoke test against the mock), with the user cache isolated from every test. Coverage measured
  under Xvfb, GUI included, is 93 percent, and no module is below 86. Everything that
  had none now has some: the web UI's routes against the mock device (page, state, every action,
  the panel proxy, library, search and harvest, the "to fix" list and its localhost-only opener),
  `smb_doctor` end to end with PowerShell and pysmb faked, the probe scripts and the shared
  transport, `check_links`, `hap_screen`, `make_pwa_icons`, the library browser's pages and the
  audit's text report on a catalogue built with the real table names, the `hap_sync` transfer loop
  with a fake session (retry, failure, cancellation), and the command lines of `hap_client`,
  `hap_library`, `hap_fixit`, `hap_companion`, `hap_notify` and `hap_intercept` (DNS hijack,
  HTTP relay, log file).
- **`.github/CONTRIBUTING.md`** says where each fact lives and how to run the checks locally.

### Added (2026-09-26, amplifier control and the MusicConnect purpose)

- **New page [`docs/17-amp-control.md`](docs/17-amp-control.md).** How the HAP-Z1ES controls a
  separate amplifier and why that path is **infrared**, not the network: the player has no analog
  volume stage (its own volume is digital, before the DAC), so the hi-fi configuration is fixed
  output with the amp doing analog volume — and Sony's shipped "Amp Control Settings" commands the
  amp over IR (a wired mono-minijack to a Sony amp's IR-input, or the bundled IR blaster for other
  brands). Audio never rides the IR link. Includes the honest "isn't IR absurd on a hi-fi
  component?" answer (control is not signal), and settles the widely-copied online claim that
  `MusicConnect` is a LAN link to a Sony ES receiver: right about the purpose, wrong about the
  mechanism — Sony documents amp control as IR only, and no Sony source names `MusicConnect`.

### Added (2026-09-26, the network surface, mapped to its limit)

- **Proof the player can never be a network render target.** `ConnectionManager.GetProtocolInfo`
  returns an **empty `Sink`** and a 12-format `Source` (FLAC and DSD included). No audio can be
  pushed to it over the network by any means — which, with Spotify capped by its 2021 SDK and
  TuneIn serving only MP3/AAC, closes every network-only route to streaming a format we choose.
  Recorded in [`docs/03-network-api.md`](docs/03-network-api.md).
- **`MusicConnect` has a working event channel.** Its control endpoint is a dead 404, but a GENA
  `SUBSCRIBE /MusicConnect/event` is accepted and the player pushes its transport state
  (`PLAYING` / `PAUSED_PLAYBACK` / `STOPPED` / `NO_MEDIA_PRESENT`) on subscribe and on every change —
  a push alternative to polling now-playing. `SUBSCRIBE /ScalarWebAPI/event` is a 404.

### Added (2026-09-26, the console is on the rear panel)

- **The serial console is reachable without opening the player.** The small unlabelled slot on the
  rear panel, between the `EXT` USB socket and the rating label, is `CN4007`: a 7-way, 1.0 mm
  flat-flex socket carrying the i.MX6 console UART at 3.3 V. Traced through the service manual
  (MAIN `CN701` → IO `CN4008` → `CN4007`) and checked on the open unit. Pinout, the pitch
  measurement, the parts to buy and the board inventory are in
  [`docs/10-uart-console.md`](docs/10-uart-console.md), with photos under `research/captures/`.
- **Corrected:** earlier versions placed `CN4008` on the MAIN board. It is on the IO board.

### Added (2026-09-26, two more servers on the player)

- **Two more servers on the player, in no documentation until now.** Port 60300 is a DLNA/UPnP
  media server; port 60400 serves **the original track files, bit for bit** (`getContent?id=`
  with the catalogue's `trackid`), plus track and album artwork. Also recorded: the Control4 SDDP
  announcement on UDP 1902, the mDNS services, and a full TCP scan confirming the open ports. See
  [`docs/03-network-api.md`](docs/03-network-api.md).
- **What Spotify gives this player, measured.** It tops out at Very High (about 273 kbps measured);
  the Spotify app greys out Lossless for the HAP, because the player's built-in Spotify software
  predates it. Explained for owners in [`docs/REFERENCE.md`](docs/REFERENCE.md), with the
  "software update required" message in Music Services that can be safely ignored.

## [hap-sync-v0.3.0] — 2026-09-25

Everything since `hap-sync-v0.2.0` (2026-08-15). The downloadable
[`HapSync.exe`](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest/download/HapSync.exe)
(Windows x64, 14.8 MB, self-contained — SHA-256
`5207e0d11cf7cf64eb4b1be7d5f71ac71bfb0eeaadd4c7e6726719d87e87438b`) gains the **Fix** tab; the rest of the repository gains the web remote's front panel, the library,
internet radio and the audit. Long-form write-ups of everything below, with the measurements behind
them, are in [`docs/history/CHANGELOG-detail-2026-08.md`](docs/history/CHANGELOG-detail-2026-08.md).

### Added

- **The front panel, in the web remote.** The player's own 480×272 display, live, with a D-pad and
  its keys — so everything Sony left in the on-device menus but removed from the app is now
  reachable from a phone. Including playing a whole album, which no API we have found can do.
- **Two more front-panel keys.** The handler accepts `next` and `prev`, which appear in none of the
  player's pages. `next` is confirmed to advance a live queue against a control reading; `prev` is
  accepted and did nothing, and is recorded as unproven rather than as working.

- **The music library, over the network.** Browse artists, albums and tracks — with codec and
  sample rate — and play any of them, from the web remote or
  [`hap_library.py`](tools/hap_library.py). Accent-insensitive search over a harvested catalogue.
- **An audiophile audit without a screwdriver.** `library_audit.py --from-player <ip>` gives the
  hi-res / DSD / duplicate / missing-artwork report that previously needed the disk out of the
  machine.
- **[`hap_fixit.py`](tools/hap_fixit.py) — every finding with the folder it is in**, ready to open
  in Explorer or a tag editor, offered as a tab in HAP Sync, a panel in the web UI and an HTML
  report. Where the album is also in a folder you sync, it opens *your* copy, so the edit is local
  and the next sync carries it.
- **The front panel over HTTP** — fetch the 480×272 display as a PNG and inject its keys:
  [`hap_screen.py`](tools/hap_screen.py). A third API on port 60200, in no public documentation.
- **Internet radio.** Browse the player's TuneIn directory and play any station, which Sony's own
  app can no longer do.
- **Push notifications over UDP**, so the web UI stops polling and reacts the instant anything
  changes.
- [`docs/16-gotchas.md`](docs/16-gotchas.md) — nine cases where the generally correct move is the
  locally wrong one on this device.
- [`hap_intercept.py`](tools/hap_intercept.py), a logging resolver for learning what the player
  looks up; `check_links.py` in CI; the mock device now serves the REST catalogue and the front
  panel, so every tool but the live smoke test runs with no hardware.

### Changed

- **The README, rewritten in two halves** — a numbered path for owners, then the technical case for
  anyone weighing whether to trust the project.
- [`.github/CONTRIBUTING.md`](.github/CONTRIBUTING.md) now says which machine can answer which
  question: an HAP-S1, an older firmware and a second region's TuneIn tree each answer things a
  HAP-Z1ES cannot.

### Fixed

- **The library API was never dead.** It answers fine; every tool here gave up after six seconds
  while cold requests take 5–57 s. Months of documentation said otherwise
  ([measurements](research/notes/2026-08-29-contentdb-was-never-dead.md)).
- **Timeouts calibrated on one library are still guesses.** The per-page deadline now doubles on
  retry instead of sitting at a constant measured against one 78 369-track collection.
- **A share crawl silently lost 90% of the second share** — one SMB connection reused across two
  long listings desyncs SMB1, and per-folder error tolerance swallowed it. 5 931 files instead of
  66 733, with no error.
- **Response bodies are not uniformly UTF-8**: one artist name in 17 317 arrived as raw Latin-1,
  and `json.loads` lost the whole 343 KB page over one character.
- A saturated catalogue entry was reported as a 1048 kHz hi-res track rather than as unreadable.
- Clicking a track in the library did nothing (`/api/play_track` vs `/api/play-track`), and two GUI
  handlers named widgets that did not exist — all three found only by driving the real UI.
- The `Expect: 100-continue` 417 trap, and the CORS preflight that fails for want of
  `Access-Control-Allow-Headers`.
- **`radio-status` no longer says an unlinked player cannot play radio.** It can; a TuneIn account
  only ever synced favourites. The live smoke test also drops a check for a guard that no longer
  exists.
- **Documentation brought back in line with what is now known**: the contributor guide no longer
  calls the reference player's library API broken, nor says a capture is needed for the radio; the
  five-minute help page no longer asks owners about TuneIn pairing; the firmware page records that
  redirecting traffic from a PC was tried on 2026-08-31 and failed; the control-app page describes
  the search that exists.
- **Licensing is stated once and consistently.** GitHub now recognises `LICENSE` as MIT (a
  trailing paragraph made it unrecognisable), and the README no longer calls the documentation
  licence CC BY when it is CC BY-SA.

### Explored, and closed

- **Album playback is not reachable through the API.** `audio:album?id=N` returns a plausible
  playlist URI for an empty queue; the first-track-plus-`listCount` shape builds a queue of exactly
  one. Documented as a dead end so nobody spends an evening on it again.
- **`/sony/hap` cannot be probed for hidden targets.** An unknown target and an unknown command
  give the identical `200 "server error"`, so a nonsense command proves nothing about whether a
  target exists — the `[1, "Any"]` problem on the other API.

### Corrected

Six conclusions published here were overturned — five by a contributor who owns the hardware, one
by our own testing. Each is written up next to the claim it replaced:

1. TuneIn registration was never the gate.
2. The "local cache" explanation for radio playback was wrong.
3. Internet radio worked the whole time; we were sending one header too many.
4. The legacy page's console does not wait for a click — it unlocks on a hard-coded date.
5. Our `contentdb` was not broken while another player's was healthy.
6. `contentdb` was not dead anywhere. It is slow, and we were impatient.

## [hap-sync-v0.2.0] — 2026-08-15

First published release with a downloadable binary
([`HapSync.exe`](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest/download/HapSync.exe),
Windows x64, 14.7 MB, self-contained — SHA-256
`8ca8edf7a9cbbed89c96d83a025cadfd9a9066a5cf8c454cefef01efd3d94db3`). The `hap-sync-v0.1.0` tag was
never attached to a GitHub release, so every download link in the README pointed at nothing.

### Fixed (2026-06-29, SMB1 transfer drops)

- **Transfers no longer stall mid-library.** The HAP's Samba 3.0.37 desyncs SMB1 framing over
  Direct TCP (port 445) after a file or two — surfacing as *"Invalid protocol header for Direct TCP
  session message"*. [`tools/hap_sync.py`](tools/hap_sync.py) now connects over **NetBIOS (139)**
  first, falling back to 445, and opens a **fresh session per file** so the connection never lives
  long enough to drift mid-stream. Validated against real hardware: files stuck for years go through.
- **Frozen-app settings persist** — [`tools/hap_gui.py`](tools/hap_gui.py) reads and writes
  `hap_sync.json` next to `sys.executable` instead of PyInstaller's temporary `_MEIPASS` dir.

### Added (2026-06-12, transfer plan: full visibility + add-only mode)

- **`Only add new files` mode** (GUI checkbox, **off by default**; CLI `--new-only` on `plan`/`sync`).
  The local library is the source of truth, so a normal sync faithfully mirrors it — a "changed"
  file (path already on the HAP but byte size differs, e.g. a re-tag or re-encode) **is** pushed by
  default; no exceptions. The opt-in add-only mode is for the rare case of adding files without
  overwriting anything already there. New engine helper `hap_sync.actionable(scan)` centralizes the
  filter; `scan_map` records the intent so the plan and the transfer stay in sync.
- **Plan now shows everything, grouped and explained.** Output is split into **CHANGED** (with
  `local X vs HAP Y, Δ±Z` per file, so it's obvious whether the audio really differs or it's just
  metadata) and **NEW**, sorted, no longer truncated at 12 lines. The GUI also writes the *complete*
  plan to `hap_plan_<share>.txt` next to the config every analysis, so nothing is ever hidden behind
  a cap. Fixes the "it says 100 files changed and I don't know what they are" confusion.

### Added (2026-06-12, built-in SMB doctor — diagnose & fix Windows access)

- **`tools/smb_doctor.py`** — a shared engine that diagnoses SMB access to the HAP and can repair
  the Windows-side breakage that OS updates keep reintroducing. Two independent concerns, kept
  distinct so users aren't misled:
  - **Authoritative transfer probe** — opens the HAP's anonymous SMB1 share via `pysmb` exactly
    like the transfer does. If it connects, syncing works *regardless* of any Windows SMB setting.
  - **Native-path checks (Windows only)** — `RequireSecuritySignature` (the 24H2/25H2 default that
    blocks the HAP), `EnableInsecureGuestLogons`/`AllowInsecureGuestAuth`, the SMB1 client feature
    (read from the `mrxsmb10` driver, no admin), and **genuinely** broken mapped drives. The last
    is verified by *actively* probing each mapping with `Test-Path` rather than trusting
    `Get-SmbMapping`'s Status field — an idle persistent mapping reports "Disconnected" yet
    reconnects fine, so trusting Status would tell users to delete working drives.
  - **One-click fix** — non-admin fixes (clearing stale mappings) run in the user session; admin
    fixes are bundled into a single self-elevating PowerShell (one UAC prompt). The split matters:
    an elevated process sees a different drive-letter namespace and wouldn't find the user's maps.
- **Wired into both surfaces**: the GUI's **Check** button now shows the full diagnosis and reveals
  a **Fix Windows access** button when there's something to repair ([`tools/hap_gui.py`](tools/hap_gui.py));
  the CLI gains `hap_sync check` (rich report) and `hap_sync check --fix` ([`tools/hap_sync.py`](tools/hap_sync.py)).

### Changed (2026-06-12, Windows SMB hardening troubleshooting)

- Expanded [`docs/04-smb.md`](docs/04-smb.md) with a **"Windows updates keep re-breaking access"**
  section. Each Win10/11 update can silently flip an SMB *client* default and lock you out of the
  anonymous HAP share even though nothing changed on the device. Documents the four knobs with check +
  elevated-PowerShell fix commands — **SMB signing now required by default on Win11 24H2/25H2**
  (`RequireSecuritySignature`, the most recent regression), insecure guest logons
  (`EnableInsecureGuestLogons` / `AllowInsecureGuestAuth`), and the SMB1 client feature — plus the
  **stale persistent-mapping gotcha** (a `Disconnected/Unavailable` mapped drive keeps forcing a bogus
  credential prompt; `net use * /delete /y` then reconnect as guest). Reiterates the two clean escapes:
  flip the device to SMB3 via Special Mode, or use `tools/hap_sync.py` (pysmb, bypasses the Windows SMB
  stack entirely).

### Changed (2026-06-03, UART session prep)

- Expanded [`docs/10-uart-console.md`](docs/10-uart-console.md) into a ready-to-run session guide while
  waiting for the USB-serial adapter:
  - **Re-verified the console pins against the authoritative IC101 pin table (p79): M1 = CSI0_DAT10 (TX),
    M3 = CSI0_DAT11 (RX), UART1 / `ttymxc0` @ 115200** — confirmed correct (the LCD RGB bus uses other
    CSI0_DAT balls in the N/P/R/T/U rows; don't confuse them).
  - **Board-level candidate `CN4008`** — the unqualified TXD/RXD console nets route to connector
    `CN4008` (MAIN schematic p47), which also appears on the MAIN PWB (p40): the likely factory debug
    header. Confirm its pinout empirically.
  - **Disassembly order** to reach the MAIN board (it sits under the FPGA-DSP board).
  - **Dump runbook**: interrupt U-Boot → `cat /proc/mtd` → `dd` each partition off via netcat over
    Ethernet *or* the SMB share; `mtd2` = the JFFS2 rootfs. Receiver (`nc`) confirmed available.

### Added (2026-06-03, hap_sync — a HAP-dedicated FreeFileSync replacement)

- **`tools/hap_sync.py`** — actually transfers music to the HAP and keeps it in sync incrementally
  (copies only new/changed files), over the device's **SMB1** share via **`pysmb`** — so you do
  **not** have to enable the insecure SMB1 client in Windows. Handles the **two-share** layout in one
  run: separate PC folders → `HAP_Internal` and `HAP_External`, configured in a small `hap_sync.json`
  (`tools/hap_sync.json.example` provided; the real one is git-ignored). Auto-skips junk
  (`.ffs_tmp`, `Thumbs.db`, `._*`…) and unsupported formats, preserves `<Artist>/<Album>/`, and offers
  `plan` (dry-run), `sync`, `list`, `wake` (WoL), `check`.
  - **On-disk remote-index cache** so we never re-list tens of thousands of files every run: the
    first run scans the share, then `plan`/`sync` read the cache instantly, and a `sync` folds the
    files it just uploaded into the cache (steady-state = no re-scan). `--refresh` / the `refresh`
    command force a full re-listing. Cache lives in `.hap_sync_cache/` (git-ignored).
  - **Live-tested end-to-end** against the device: anonymous SMB1 connect, full recursive listing
    (67k files), and a verified upload round-trip.
  - Robustness fix discovered in testing: a long SMB1 recursive listing can desync pysmb's session
    (breaking the next write) — `hap_sync` reconnects on any listing error and uploads on a fresh
    connection, which also made the remote listing complete/consistent.

### Added (2026-06-03, HAP companion tool)

- **`tools/hap_companion.py`** — makes any file-copy tool (FreeFileSync, rsync, drag-and-drop)
  HAP-aware, without replacing it. Stdlib only, read-only.
  - `validate <folder>` — pre-flight a music folder: flags **unsupported** codecs/containers, **junk**
    that pollutes the library (`.ffs_tmp`, `.part`, `Thumbs.db`, `._*`…), PCM **over 192 kHz** (the
    Forza PCM-path cap — reads FLAC/WAV headers to check real rates), and album folders **missing
    cover art**.
  - `diff <hdd_browse.db> <folder>` — semantic new-vs-already-on-HAP comparison of a local
    `<Artist>/<Album>/` tree against the device's own SQLite catalog (so you transfer only what's
    actually missing, by content). Validated against a real library (24,404 artist/album pairs).
  - `wake <mac>` (Wake-on-LAN) and `check <ip>` (reachability).
- **Fix:** both `hap_companion.py` and `library_browser.py` now tolerate the non-UTF-8 (latin-1) text
  that exists in some on-device DB rows (e.g. "Zé Roberto"), which previously crashed the SQLite read.

### Added (2026-06-03, library browser tool)

- **`tools/library_browser.py`** — a stdlib-only web browser for a HAP library, reading the
  on-device SQLite catalog (`hdd_browse.db`) directly: artists → albums → tracks, with cover art
  (served from the `PROP78D9` thumbnail BLOB), codec, sample-rate/bit-depth, durations, and search.
  Read-only (DB opened immutable), data never leaves the machine. It's the reference decoder for the
  `FTxx02`/`PROPxxxx` schema documented in `09-disk-layout.md`, and the foundation for a control-app
  library view (the live API can't list HDD content; `downloadByDiff` is blocked — but the SQLite is
  all we need). Validated against a real 77k-track library; it immediately surfaced ~68 orphan
  "tracks" that were actually FreeFileSync `.ffs_tmp` temp files the indexer had picked up.

### Added (2026-06-03, audio path decoded from the Forza driver)

- New [`docs/11-audio-path.md`](docs/11-audio-path.md): the full signal chain, read from the GPL
  `forza_snd_driver` source. The FPGA is an **Altera PCIe device** (`0x1172:0xE001`); the SoC DMA's
  audio into its FIFO. Decoded the two DSPs' actual jobs and mapped them to the app's sound settings:
  **ADSP-21488 SHARC = "HEQ"/DSEE-HX restoration + digital filter** (the "DSEE" toggle),
  **Cirrus CS48L10 = oversampling/SRC** (firmware `4up/2up/nonSRC` ↔ the "Oversampling" setting),
  plus the **DSD-remastering** mode machine (Direct.PCM / Direct.DSD / DSD_ReMaster.PCM). Documented
  the **`/dev/forza` ioctl ABI** — the lever a Phase-4 daemon uses to drive the chain while preserving
  Sony's analog path — and that DSP firmware lives on the rootfs at `/sony/lib/modules/dspfw/`.

### Changed (2026-06-03, repo-wide accuracy + clarity pass)

A full audit of every doc against the 2026-06-02/03 ground truth, to make the repo a reliable
reference for newcomers and specialists alike. Purged the claims that had become false and wired up
the new docs everywhere:

- **README**: named the DSPs (ADSP-21488 SHARC + CS48L10), corrected the status/roadmap (firmware is
  OTA-only — no "format-analyze the blob"; the OS path is UART → NAND dump), reflected that the full
  library DB is now in hand, and **added docs 09/10 to the reading order** (they were missing).
- **Killed the "firmware is downloadable" falsehood** in `07-firmware.md`, `00-overview.md`,
  `CONTRIBUTING.md`, `08-prior-art.md`, and `archive/README.md` — it is OTA-only with no public copy.
- **Removed the last "Tokyo Cabinet = library DB" relics** (`06-hdd-swap.md`, `08-prior-art.md`) and
  the "SHARC part not published" / "NAND not pinned down" hedges (`01-hardware.md`, `02-software-stack.md`):
  rootfs is `/dev/mtdblock2` JFFS2 on NAND (GPMI), SPI-NOR is an M25P32.
- **`04-smb.md`** gained a "Security boundary" section (anonymous read/write confirmed; symlink + HTTP
  traversal blocked; no safe Samba RCE) and the real on-disk share paths.
- **`03-network-api.md`** documents the vestigial `/sony/contentdb/v100` + MusicConnect endpoints.
- **`api-method-catalog.md`** reframes `downloadByDiff` as no-longer-a-blocker (DB obtained off-disk).
- Added dated **correction banners** to the superseded 2026-05 research notes (iOS postmortem,
  mitmproxy, database-service, downloadByDiff deep-dive) pointing forward to the 2026-06 findings.
- **`tools/hap_client.py` doc/bug pass, verified live against the device (2026-06-03):** the paused
  state wire value is **`PAUSED_PLAYBACK`** (not `PAUSED`) — fixed the now-playing CLI so a paused
  device renders correctly; corrected the repeat/shuffle `target` docstrings (canonical `'track'`;
  Spotify is `''`, not `'spotify'`); documented that `getSoundSettings` returns the value in
  `currentValue` (catalog + confirmed the client already reads it).

### Added (2026-06-03, OS acquisition recon + UART console identified)

- **UART serial console pinned down at the SoC** — new doc [`docs/10-uart-console.md`](docs/10-uart-console.md).
  From the IC101 pin-function table (service manual p75–79): the i.MX6 UART1 console (`ttymxc0 @ 115200`)
  is **ball M1 = CSI0_DAT10 (TX)** and **ball M3 = CSI0_DAT11 (RX)**; CSI0_DAT12/13 is the U-COM MCU
  link, CSI0_DAT14/15 the remote-learning link. Boot-mode straps hardwired for NAND. Full shopping
  list, 3.3 V safety rules, and the U-Boot→NAND-dump procedure included.
- **Audio DSPs identified** from the GPL `forza_snd_driver` source (downloaded): **ADSP-21488** SHARC
  (`adsp_21488.c`) + **Cirrus CS48L10** (`cdsp_cs48l10.c`). Updated `01-hardware.md` (were "not published").
- Full session record: [`research/notes/2026-06-03-os-acquisition-recon.md`](research/notes/2026-06-03-os-acquisition-recon.md)
  — firmware confirmed unobtainable publicly (99-agent sweep), GPL bundle fetched, and live-device
  software recon: Samba 3.0.37 anon RW to music shares but **symlink traversal blocked**, lighttpd
  **path traversal blocked**.
- **`/sony/contentdb/v100` REST API: confirmed NOT implemented on 19404R** (GET times out, POST 404
  while the same `:60200` ScalarWebAPI answers) — vestigial like MusicConnect; don't re-chase.
- **Flash layout learned from the GPL kernel** (pre-UART): cmdline `console=ttymxc0,115200
  root=/dev/mtdblock2 … rootfstype=jffs2`; rootfs is **writable JFFS2 on NAND mtd2**; SPI-NOR
  M25P32 (4 MB) holds U-Boot+kernel. Documented in `10-uart-console.md`.

### Added (2026-06-02, direct HDD read — on-disk layout + ground-truth DB schema)

- **First direct read of a HAP-Z1ES internal disk** (pulled, attached over USB, imaged + mounted
  read-only via WSL2). New canonical doc [`docs/09-disk-layout.md`](docs/09-disk-layout.md) and full
  forensic note [`research/notes/2026-06-02-hdd-direct-read-ondisk-findings.md`](research/notes/2026-06-02-hdd-direct-read-ondisk-findings.md).
- **Ground-truth DB schema committed** under [`research/db-schema/`](research/db-schema/) — `.schema`
  dumps of every on-device database (schema only, no library data). Confirms the schema reverse-engineered
  from the APK on 2026-05-25, with real row counts (77 668 tracks on the reference unit) and decoded enums
  (codec `PROP304B`: 49=FLAC/81=MP3/97=AAC/65=ALAC/129=WMA/17=WAV/33=AIFF; `PROP6844`=year; `PROP3047`=seconds).
- **Disk architecture established**: two ext4 partitions — `/data` (3 GB, the SQLite catalog, format
  `ver 14.00`) and `/mnt/internal` (928 GB, music under `storage/<Artist>/<Album>/` + a `db_storage/cover_art`
  cache). Files are `root:root 0700`; the indexer runs as root.

### Changed (2026-06-02, corrections from the disk read)

- **Library metadata store is SQLite, not Tokyo Cabinet** — corrected in `02-software-stack.md` and
  `06-hdd-swap.md`. Tokyo Cabinet is in the GPL bundle but is not the library DB.
- **The HDD holds no rootfs** — only `/data` + `/mnt/internal`. Partially answers Open Question #1 in
  `02-software-stack.md`; the OS lives on internal flash. Audio-path diagram paths corrected
  (`storage/` not `Music/`; `/data/*.db` not `library.tch`).

### Added (2026-05-26, web UI third pass — gear-panel controls, archive, Minimal mode)

- **Gear panel is now a full control surface**, not just a theme picker. New sections:
  - **Display** — Minimal mode toggle (hides the header "HAP-Revival · firmware · active" and the bottom footer for a stripped-down look). Choice persisted in `localStorage`.
  - **Sound** — pill toggles for DSEE (auto/off), DSD remastering (on/off), Gapless (auto/off), Volume normalization (auto/off), Oversampling (precision/normal). Each setting has a plain-language caption directly under it explaining what it actually does, plus a longer hover tooltip on the label. All five round-trip validated against the live device via `audio.setSoundSettings` v1.1.
  - **Playback** — Volume slider (auto-disabled on HAP-Z1ES, enabled on HAP-S1 with the device's min/max/step), Sleep timer dropdown auto-populated from `getSleepTimer` candidate seconds (Off + 10/20/30/40/50/60/90/120 min).
  - **Current track** — Favorite buttons (♥ / — / 👎) using `editContentInfo` with `tagUri:"meta:favorite"`. Auto-disabled when the current source is not an HDD track (Spotify Connect, radio, etc.) because Sony's editContentInfo only works on `audio:track?id=N` URIs.
- **Backend new endpoints** to back the above: `/api/set-sound`, `/api/set-volume`, `/api/mute-toggle`, `/api/set-sleep-timer`, `/api/set-favorite`. `/api/state` now also returns sleep_timer, volume, and favorite_type in the now_playing block. Each sub-fetch is try-wrapped so a partial device failure doesn't blank the whole UI.
- **Live-reload of HTML template** (commit a94d5d7) means editing CSS/JS in `webui.py` no longer needs a server restart — the HTML is re-read from disk on each GET. Cache-Control: no-store + Pragma + Expires so the browser never holds a stale copy. Adding new Python endpoints still needs a server restart since the Python class is loaded once at start.
- **Permanent archive of technical PDFs** under `archive/`:
  - HAP-Z1ES Service Manual (8.3 MB, SHA-256 documented in `archive/README.md`)
  - HAP-S1 Service Manual (10.4 MB)
  - HAP-Z1ES end-user Help Guide (1.3 MB)
  - HAP-S1 end-user Help Guide (1.4 MB)
  Total ~21 MB. Three docs that previously cited the now-dead `riverparkinc.com` mirror updated to point at the local archive. Documents legal stance + manual-download procedure for contributors who want to add more (e.g. the Reference Manual, Quick Start, RM-ANU183 remote manual).

### Added (2026-05-25, web UI second pass — themes, ambient bg, adaptive contrast)

Building on the first web UI commit (b7e3eb4), a focused polish round driven by live user feedback during the session:

- **Ambient cover background** (Apple Music / Tidal style). The current cover image fills the viewport, blurred to 60 px and saturated 1.8×, behind the now-playing card. Cards switch to frosted-glass over it. The cover element itself gets a soft glow tinted by the HAP-extracted dominant color.
- **Bug fix: `body` was opaque**, hiding `body::before` (the ambient layer) completely. Split the `html, body` shorthand so `html` keeps the dark fallback and `body` becomes transparent. The ambient mode actually shows up now — earlier "ambient" screenshots were pure black because of this.
- **Theme switcher** (⚙ icon top-right). Four modes:
  - **Ambient cover** (default)
  - **Solid (from cover)** — flat color = the RGB the HAP itself extracts from the cover
  - **Dark** — the original
  - **Custom** — native HTML5 color picker, choice persisted via `localStorage`
  Active selection visually highlighted (accent-tinted row + border). Selected theme + custom color survive reload (per-browser).
- **Adaptive text contrast**: when the background is bright (perceptual luminance > 0.6 via Rec. 601 weights), the UI switches to dark text + light frosted-glass cards. Auto-flipping `--fg`, `--muted`, `--card-bg`, `--hover`, and `--text-shadow` CSS variables. Header + footer also get an adaptive `text-shadow` for the worst-case mid-luminance covers. Recomputed both on cover change and on theme change.
- **`pausePlayingContent` is a TOGGLE, not just pause** — discovered when the user reported play not working after pause. The "naming-true" `pause()` / `resume()` library methods now check state first; the web UI uses `/api/toggle-playback` (direct toggle, single round-trip).
- **`setPowerStatus({status:"play"})` does NOT reliably resume Spotify Connect playback** — only the `pausePlayingContent` toggle does. The library's `resume()` documents this and uses the toggle.
- **Web UI live-reload**: the HTML template is re-read from the source file on every request via sentinel comments. Means iterating on CSS / JS no longer requires bouncing the server — F5 in the browser is enough. Cache-Control no-store + Pragma no-cache + Expires 0 on the HTML response so the browser cannot cache between reloads.
- **Server-side initial-cover URL**: the `--cover-url` CSS variable is now pre-populated server-side from the current `getPlayingContentInfo`, so the ambient background renders on the very first paint instead of waiting for the JS refresh tick.

### Added (2026-05-25, +5 ✅ set\* methods round-trip-validated; favorites unlocked)

- **5 setter methods** live-validated via round-trip ("set to current value = no net change"):
  - `audio.setSoundSettings` v1.1 `[{settings:[{target,value}]}]`
  - `avContent.setBufferTime` v1.0 `[{bufferTimeSec:N}]`
  - `avContent.setRepeatType` v1.0 `[{target,type}]`
  - `avContent.setShuffleType` v1.0 `[{target,type}]`
  - `system.setSleepTimer` v1.0 `[{status,sleepTimerSec}]`
- **Favorites unlocked** via `editContentInfo` v1.0 with `{method:"editTrackInfo", target:[{uri,tagUri:"meta:favorite",value:"favorite"|"dislike"|"normal"}]}` — Sony's `setFavorite` does not exist as a separate call.
- **Per-source repeat/shuffle**: `target:"track"` for HDD/USB, `target:""` for Spotify (Sony's canonical values from the APK).
- **`x-hap-device-id` header now sent by default** on every `hap_client.py` request (matching Sony's Android client; optional in practice but good hygiene).
- New library methods: `set_sound_setting`, `set_repeat`, `set_shuffle`, `set_buffer_time`, `set_sleep_timer`, `set_volume`, `mute_toggle`, `set_favorite`, `toggle_playback`.

### Added (2026-05-25, /sony/database service + on-device DB schema decoded + recfile transport)

- **`/sony/database` service confirmed live**. `checkSameDatabase` v1.0 returns `{isSameVersion, isSameName, type}` with the correct `database:<short_uuid>?dbType=hdd&...` URI.
- **`downloadByDiff` v1.0**: same shape; live still returns empty `location` even with Sony's exact request (header + `originalVersion=-1` + preflight `checkSameDatabase`). Pending mitmproxy capture of Sony's Android client during a real sync.
- **Complete on-device DB schema decoded** from `assets/demo_browse.db` (79 KB SQLite shipped in the Android APK, never publicly extracted before). 11 tables — `FT0000` (root), `FT0002` (tracks, 37+ columns), `FT000A` (albums with thumbnail BLOB), `FT4502` (genres), `FT5202` (artists), `FT6F02` (composers), `FT7002` (lyricists), `FTF003` (playlists), `FTF004` (playlist contents). ~60 PROP-code hex constants decoded (PROP3601 = id, PROP304B = codec, PROP3048 = sample rate, PROP10DE = bit width, PROP6844 = release date, etc.). Full breakdown in [`research/notes/2026-05-25-database-service-and-db-schema.md`](research/notes/2026-05-25-database-service-and-db-schema.md).
- **`recfile` generic transport mechanism** discovered. Some JSON-RPC methods (`getPlaylistInfo`, `downloadByDiff`, probably others) return `{location: "http://<ip>:60200/sony/avContent/recfile/requestN.data"}` instead of the payload itself. A plain HTTP GET on that URL returns the binary/text payload as `application/x-www-form-urlencoded` data (e.g. `newVersion=9&types=2&ids=-1&positions=...`). Confirmed via `getPlaylistInfo` on a freshly-created playlist.
- **APK deep-dive #2** (research/notes/2026-05-25-apk-deep-dive-downloadbydiff.md, ~600 lines): full Java code paths for `downloadByDiff`, `getRichMetaInfo`, `editContentInfo` dispatch, the polling state machine, etc.

### Added (2026-05-25, first working client + web UI)

- **`tools/hap_client.py`** — clean Python client library wrapping every confirmed API method. Stdlib-only (no `requests`). Typed dataclasses (`SystemInfo`, `NowPlaying`, `SoundSettings`, `SleepTimer`). Doubles as a CLI: `python tools/hap_client.py <ip> now-playing | pause | resume | seek N | play-track N | system | sound | sleep-timer | next | prev`.
- **`tools/webui.py`** — minimal stdlib HTTP server (no Flask, no aiohttp) serving an HTML5 single-page control panel at `http://localhost:8080`. Features: now-playing with cover art, dynamic accent color from the device's RGB hint, seek by clicking the progress bar, pause/resume/next/previous/standby buttons, live sound-settings display, 3-second polling matching Sony's own app. The first working third-party HAP control web app ever shipped.
- Live-validated against firmware 19404R: end-to-end functional with Spotify Connect playback (cover art from Spotify CDN renders correctly).

### Research (2026-05-25, post-APK-decompile)

- **Decompiled `com.sony.HAP.HDDAudioRemote` v4.3.1** (12.88 MB APK from APKCombo). First public decompile of this client. Full findings: `research/notes/2026-05-25-apk-decompile-findings.md` plus a deep-dive at `research/notes/2026-05-25-apk-deep-dive-downloadbydiff.md` (~1100 lines combined). Toolchain: OpenJDK 21 (winget) + jadx 1.5.5.
- **Live-validated 3 new methods** with Sony shapes:
  - `system.setPowerStatus v1.1` `[{status:"play"}]` ✅ resumes playback (wake + play, 4th status value)
  - `avContent.setPlayContent v1.1` `[{positionSec:N}]` ✅ seek-within-track (NOT a separate `seekStreamingContent`)
  - `avContent.createPlayingListAndQuickPlay v1.0` `[{uri,listIndex,listCount,playbackControlMode}]` ✅ THE HDD playback start primitive (Sony's UI calls this when you tap a track)
- **Discovered new service `/sony/database`** (live-confirmed exists, responds to `checkSameDatabase`). Sony uses it to sync the entire on-device music DB to a local SQLite mirror via `checkSameDatabase` + `downloadByDiff`. Highest-leverage target for unlocking HDD content browsing.
- **APK reveals 15+ new methods** Sony's client uses that we hadn't catalogued: `getSleepTimer`/`setSleepTimer`, `getSupportedFileType`, `createPlaylist`/`updatePlaylist`/`deletePlaylist`/`getPlaylistInfo`, `getStorageInformation`, `getBufferTime`/`setBufferTime`, `setAudioInput`, `getRichMetaInfo`, `editContentInfo`, `registerDevice`, `setRepeatType`/`getRepeatType`, `setShuffleType`/`getShuffleType`.
- **APK reveals 🟡 method shapes** for all previously-unknown methods. Notable corrections to our prior guesses:
  - `deleteContent.uri` is a JSON **array** of URI strings, not a scalar.
  - Pause/next/previous need `params:[{}]` (empty object inside array), not `[]`.
  - `scanPlayingContent` is FF/REW with `{direction:"fwd"|"bwd"}` — NOT scrub-to-position.
  - `getContentList v1.3` is for **internet radio (netService) only** — HDD content is browsed via the `database` service's local SQLite cache, not via getContentList.
- **Confirmed: HAP has no WebSocket notifications.** Sony's app uses 4 polling threads at 5 s cadence. Our client design should do the same — stop investigating push mechanisms.
- **Corrections vs APK agent's report** (live tested 2026-05-25):
  - `/sony/<service>` IS required on firmware 19404R (agent claimed otherwise — wrong).
  - `x-hap-device-id` header is optional (agent claimed mandatory — wrong, our calls work without).
  - `/turnOn`, `/turnOff` plain HTTP endpoints return 404 on firmware 19404R (agent claimed they exist — wrong on this firmware; possibly HAP-S1 only or removed).
- **Side effect documented**: my own probing during the session accidentally paused user's music (the 🟡 setPlayContent calls returned `[1, "Any"]` errors but had side effects). Recovered via `setPowerStatus({status:"play"})`. Lesson: **`[1, "Any"]` does not mean "no effect"** — some methods partially succeed even when reporting an error. Test only with disposable content going forward.

### Research (2026-05-25, post-fuzz)

- **First `tools/api-fuzzer.py` run on a live HAP-Z1ES (firmware 19404R)** — 53 method+service candidates tested, up to 8 versions each. **24 methods confirmed to exist** on the device (up from 10 previously known). Output: `research/captures/fuzz-192_168_1_28-20260525T184419Z.json`.
- **New methods discovered to exist** (parameters TBD): `system.setPowerStatus` v1.1, `audio.setAudioMute` v1.1, `avContent.setPlayContent` v1.1 (was Unsupported at v1.0), `avContent.stopPlayingContent` v1.0, `avContent.scanPlayingContent` v1.0, `avContent.getContentInfo` v1.1, `avContent.getContentList` v1.3 (was Unsupported at 1.0/1.2), `avContent.deleteContent` v1.1 (flagged dangerous), `guide.getServiceProtocols` v1.0.
- **New methods confirmed working with empty params**: `audio.setSoundSettings` v1.1 and `avContent.setPlaybackModeSettings` v1.0 — both reply with empty result (noop with no params).
- **New error codes documented**: code `1 "Any"` (generic / invalid value) and code `3 "illegal Argument"` (missing/wrong parameter), in addition to the previously known `5/12/14`. Gives finer-grained method-existence detection.
- **Settled negatives**: HAP cannot self-update via API (no `getSWUpdateInfo`/`actSWUpdate`), seek within track not exposed (no `seekStreamingContent`), favorites and Bluetooth not exposed.

### Research (2026-05-25, initial reconnaissance)

- **Network surface mapped** on a live HAP-Z1ES (firmware 19404R, 2026-05-25):
  - Confirmed SSDP banner `Linux/3.0 UPnP/1.0 Sony-HAP/1.0`
  - Confirmed open TCP ports: 139, 445, **60100** (lighttpd / UPnP description), **60200** (ScalarWebAPI JSON-RPC)
  - Confirmed alternate Sony API ports (10000, 54480, 52323) are **closed** on HAP — settled the python-songpal#29 ambiguity
  - Captured full `/hap.xml` device descriptor with `MusicConnect:1` + `ScalarWebAPI:1` service entries
  - Verified working methods: `system.getSystemInformation` v1.2, `system.getPowerStatus` v1.1, `audio.getVolumeInformation` v1.1, `audio.getSoundSettings` v1.1, `avContent.getPlayingContentInfo` v1.2, `avContent.pausePlayingContent` v1.0
- **Hardware confirmed**: SoC is NXP **i.MX6 Dual** (`MCIMX6D5EYM10AC`, Cortex-A9 dual @ 1 GHz) per Sony service manual `IC101` part number. Earlier i.MX53 inference (Cortex-A8 single) corrected.
- **Software stack confirmed** from Sony's [oss.sony.net GPL release](https://oss.sony.net/Products/Linux/Audio/HAP-S1.html):
  - OpenWrt trunk r35385 base
  - Linux 3.0.35, U-Boot 2012.04.01
  - Samba 3.0.37, Dropbear 2012.55, lighttpd 1.4.35
  - GStreamer 0.10.36 + Freescale plugins
  - **Custom `forza_snd_driver` kernel module** (Sony codename "forza") — source available in GPL bundle
  - **Control daemon is Python 2.7 + web.py 0.37 + lighttpd**, not C
  - Front-panel UI is DirectFB 1.4.17 (no X11)
- **Service DIAG menu entry corrected**: requires HOME + BACK held, then PLAY then POWER (4-key combo, not 2).
- **HDD swap recipe documented**: sector-clone via KURO-DACHI/CLONE/U3 preserves DB; Crucial MX500 / KIOXIA recommended; avoid Samsung 860/870 EVO.
- **Exhaustive prior-art inventory completed** — entire public corpus consists of one Swift app (HAPxFer), one 10-line gist (frazei), one Python file organizer (music-organizer), one stuck issue (python-songpal#29), Sony's GPL drop, a Crestron module, and the JP hardware-mod blogs. See [`docs/08-prior-art.md`](docs/08-prior-art.md).

### Added (initial repository)

- Initial repository structure, README, license split (MIT code / CC-BY-SA 4.0 docs), CONTRIBUTING, CHANGELOG.
- Documentation set (`docs/00–08`) covering overview, hardware, software stack, network API, SMB, DIAG modes, HDD swap, firmware, and prior art.
- Tools: `tools/discover.py` (SSDP + API probe), `tools/api-fuzzer.py` (method×version brute force), `tools/apk-decompile.md` (recipe).
- Issue templates for API method discoveries, hardware findings, and bug reports.
- Living API method catalog at [`research/api-method-catalog.md`](research/api-method-catalog.md).
