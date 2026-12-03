<!-- markdownlint-disable MD033 MD041 -->
# HAP-Revival — reference

[← Back to the README](../README.md)

---

## Own a HAP? Start here

> **Three things to install, and most people need nothing else:**
> [**HAP Manager**](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest) for Windows and macOS,
> and the HAP Revival app for [iPhone](https://apps.apple.com/app/id6841986729) or
> [Android](https://play.google.com/store/apps/details?id=us.poulpe.haprevival) (both in review,
> coming soon). The rest of this page is for the curious and the tinkerers.

Six things your player can do again, over your own network, with nothing sent anywhere.
**Nothing here can damage the device**: reads are pure, playback is bounded, and standby asks first.

The first four work the moment you run them. The last two need a one-off scan of your library
first — it is slow, and this page says so where it happens rather than letting you find out.

<br>

### 1. Get music onto it, without fighting Windows

Sony's only supported route is an SMBv1 share. Modern Windows and macOS resist it, and when it
half-works it drops files without saying so.

[**HAP Manager**](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest) (formerly HAP
Sync and HAP List, now one program) speaks the protocol itself, so your operating system keeps its
defences up. Point it at a folder, press Sync. It finds the player, wakes it if asleep, transfers
only what changed, and skips the junk that becomes ghost tracks. Libraries stuck for years transfer
cleanly.

> Double-click `HAPManager.exe` (Windows) or open `HAP Manager.app` (macOS, in
> `HAP-Manager-macOS.zip`). No Python, no account,
> no configuration file to edit. One window, five tabs: **Player** (find it, wake it, the phone
> remote), **Music** (the copy), **Covers**, **Spotify** (your playlists rebuilt) and **Repairs**.

<br>

### 2. Control it from your phone

**The app.** HAP Revival for [iPhone](https://apps.apple.com/app/id6841986729) and for
[Android](https://play.google.com/store/apps/details?id=us.poulpe.haprevival) (both in review,
coming soon) talks to the player directly: now playing, the whole library from the player's own
database, whole albums and playlists as the queue, covers. Sources: [`apps/ios`](../apps/ios/README.md)
and [`apps/android`](../apps/android/README.md).

**The web remote**, from any browser, needs a computer on the network:

```bash
python tools/webui.py <hap-ip>        # then open http://localhost:8080
```

The phone apps' screens in a browser: home shelves, search as you type, the library, albums,
artists, playlists, a full-screen player, the sound settings, six languages. It downloads the
player's own catalogue at start-up, as the apps do, so every screen answers at once; updates arrive
the instant the music changes, because the player pushes them. On a computer, a sidebar and the
player always open; on a phone, tabs and a mini player. Details: [`13-control-app.md`](13-control-app.md).

<div align="center">
<br>
<img src="../.github/webui-desktop.png" width="640" alt="The web remote on a computer: sidebar with your lists, an album, the player open on the right and a player bar">
<img src="../.github/webui-phone.png" width="200" alt="The web remote on a phone: home with quick picks and shelves, mini player and tabs">
<br>
<sub><i>The web remote on a computer and on a phone, here on the bundled demo player (<code>webui.py --demo</code>). The background takes the colour of what is playing.</i></sub>
<br>
</div>

It also shows **the player's own front panel, live, with its buttons** — so everything Sony left in
the on-device menus but took out of the app is reachable from the sofa. Including playing a whole
album, which none of the APIs can do.

<div align="center">
<br>
<img src="../research/captures/screen-20260827-nowplaying-tunein.png" width="31%" alt="Front panel, now playing an internet radio station">
&nbsp;
<img src="../research/captures/screen-20260827-stream-select.png" width="31%" alt="Front panel, choosing a stream">
&nbsp;
<img src="../research/captures/screen-20260827-option-menu.png" width="31%" alt="Front panel, the options menu">
<br>
<sub><i>The player's own 480×272 display, fetched over HTTP: now playing, stream select, options — the real device, not a mock-up.</i></sub>
<br>
</div>

On an iPhone: Safari → Share → **Add to Home Screen** gives a standalone remote with its own icon.
No App Store. [How to install it](../docs/13-control-app.md).

<br>

### 3. Play internet radio, which Sony took away

It was never broken. Sony removed it from the mobile app and from the front-panel menus — not from
the machine.

**Since 30 November 2026 the radio menu and Sony's app show no service at all.** Sony's server no
longer lists any music service: the app's *Services musicaux* page is empty, on the HAP-S1 and on
the HAP-Z1ES alike. TuneIn still answers when the player asks it by name, which is what the commands
below do, and stations still play (checked on our Z1ES on 1 December 2026).
[Details](18-community-findings.md).

```bash
python tools/hap_client.py <hap-ip> radio-browse root
python tools/hap_client.py <hap-ip> play-station --uri <uri>
```

It took this project five days and three published-then-retracted theories to discover we were
sending one HTTP header too many. [The whole story](../docs/16-gotchas.md#6-never-send-x-hap-device-id-on-a-netservice-browse).

**Stations that stopped playing.** Most stations now stream over https, which the player can no
longer open. [`hap_radio_proxy.py`](../tools/hap_radio_proxy.py) brings them back from any machine
on your network that stays on: [how to set it up](22-keep-radio-working.md).

<br>

### 4. Browse your whole library, from the remote

The player's own library API answers over the network — artists, albums, tracks with codec and
sample rate, one tap to play. This is the half Sony's app lost, and browsing works straight away:

```bash
python tools/hap_library.py <hap-ip> artists
python tools/hap_library.py <hap-ip> album-tracks 10633
```

Drilling into an artist or an album is instant. A *top-level* listing is not: the player counts its
entire catalogue before answering, so the first `artists` can take a minute. It is then cached.

<br>

### 5. Search it, and audit it — after one long scan

**These two need a copy of your catalogue first, and taking it is slow.** The player answers one
request at a time and charges for counting the whole table, so a full read of a 78 000-track
library took **92 minutes**. Once. After that everything below is instant, and the copy is kept on
your machine.

```bash
python tools/hap_library.py <hap-ip> harvest      # once. Go and do something else.
```

Then search — accent-insensitive, so `dvorak` finds `Dvořák`:

```bash
python tools/hap_library.py <hap-ip> search dvorak
```

And the audiophile health check: how much of your library is genuinely hi-res versus CD versus
lossy, DSD and at what rates, PCM above the player's 192 kHz ceiling, albums showing a blank tile
for want of artwork, duplicated tracks.

```bash
python tools/library_audit.py --from-player <hap-ip>
```

<div align="center">
<br>
<img src="../.github/library-audit.png" width="760" alt="The library audit: quality mix, formats and sample rates of a real 78,369-track library">
<br>
<sub><i>The audit, run over the network against a real 78,369-track library. It also produces a full HTML report (<code>--html</code>).</i></sub>
<br>
</div>

<br>

### 6. Then repair what it found

[**Fix**](../tools/hap_fixit.py) takes those findings and tells you **where each album actually is** —
then opens it in Explorer or a tag editor. If the album is also on your own disk it opens *your*
copy, so the edit is instant and your next sync carries it to the player.

It needs one more scan, of the player's file shares — about four minutes, and the **Index the
shares** button on HAP Manager's Repairs tab does it for you:

```bash
python tools/hap_fixit.py <hap-ip> index          # ~4 min, once
python tools/hap_fixit.py <hap-ip> report
```

<div align="center">
<br>
<img src="../.github/hap-fix.png" width="760" alt="HAP Manager, the Repairs tab: what to correct and where it is">
<br><br>
<img src="../.github/hap-sync.png" width="760" alt="HAP Manager, mid-transfer">
</div>

<br>

### Spotify: switched off by Sony on 17 November 2026

**Spotify no longer works on the HAP-Z1ES or the HAP-S1.** On 17 November 2026 Sony ended its
network services on 71 older audio and home-cinema products, and both HAP players are on the list.
Spotify Connect went with them. If your HAP has disappeared from the Spotify app, this is why: it is
not your router, not your phone, not your settings, and nothing you can change on your side brings
it back.

What Sony published, as reported by the press (Sony's own support pages refuse automated reading,
so we cite them through those reports): support article **00398725** (international, and the
Canadian `hap-z1es` page) and **00401117** (Ireland, Germany), giving 17 November 2026 as the end of
service and 18 November for the icons to disappear from the menus. Sony gives no reason. Spotify's
own help page says some older devices use a connection technology that no longer meets its security
standards. Sources: [TechTimes, 17 November 2026](https://www.techtimes.com/articles/330934/20261117/sony-ends-spotify-google-cast-71-products-today-hap-z1es-music-server-keeps-local-playback.htm),
[Stereo-Guide](https://stereoguide.com/guides/news/sony-is-discontinuing-spotify-and-google-cast-on-many-of-its-soundbars-wi-fi-speakers-and-av-receivers/).

Our view, plainly: this is a shameful way to treat the owners of a flagship player. The hardware is
fine. Only a switch was flipped, and nobody was asked.

**What we measured on our own HAP-Z1ES, on 21 November 2026** (firmware 19404R, on Wi-Fi):

- Restarting the player, the phone and the router changes nothing: the player is missing from the
  Spotify app's device list.
- The player **still announces itself** as a Spotify device on the local network: mDNS service
  `_spotify-connect._tcp`, instance `HAP-Z1ES`, port 60200, `CPath=/sony/spotifyConnect`.
- The question a Spotify app asks a device before using it, `GET /sony/spotifyConnect?action=getInfo`,
  gets an error, with or without a `version` parameter:
  `{"status": 102, "spotifyError": 0, "statusString": "ERROR-BAD-REQUEST"}`.
- The same address answers a `POST` with `{"status": 302, ... "ERROR-INVALID-ACTION"}`, so the
  player's Spotify module is running and reading requests. It is not crashed; it simply no longer
  serves.
- Honest limit: we never recorded `getInfo` before the cutoff, so we cannot show that the `102` is
  new. What is certain is the result: the Spotify app no longer offers the player.
- **Same result on a HAP-S1**, measured by an owner on 24 November 2026 (firmware 0019404R): the S1
  still announces `_spotify-connect._tcp` (instance `HAP-S1`, same port and `CPath`) and answers
  `getInfo` with the same `102`, in standby and with the player on. The cutoff is not specific to
  the Z1ES. Details: [`18-community-findings.md`](18-community-findings.md).
- Unaffected: your own files on the player, internet radio, and Sony's control app on the phone,
  checked the same evening by browsing and playing FLAC from it. (Since 30 November the radio is no
  longer reachable from Sony's menus; it still plays when asked directly. See
  [Play internet radio](#3-play-internet-radio-which-sony-took-away).)

**What you can do today:**

- **Add a small Spotify Connect streamer** (WiiM, Bluesound and the like) on a free input of your
  amplifier. The HAP-Z1ES has no inputs of its own, so the streamer goes to the amplifier, not to
  the player. The HAP-S1 is an amplifier too, so check its own inputs first. Many of these streamers
  also play Spotify Lossless, which the HAP never could.
- **Keep playing your own FLAC files** on the HAP. They were always the best thing it played.
- **Turn your Spotify likes into favourites on the HAP.** Much of what you liked on Spotify is
  probably already on the player's disk, under a slightly different name.
  [`spotify_to_favorites.py`](../tools/spotify_to_favorites.py) finds it and marks it as favourites
  in one pass: 353 tracks out of 870 likes on our player. How, and how it decides:
  [Your Spotify likes, as favourites](20-spotify-to-favourites.md).
- **Rebuild your Spotify playlists on the HAP** with HAP Manager's
  [Spotify tab](21-playlists-and-hap-list.md):
  same name, same order, from the music on its disk, plus a checklist of what is missing.

**What we are doing about it.** This makes getting inside the player the project's first priority.
There are two routes, and we will document both, failures included:

1. **Spotify as a radio station.** The HAP still plays internet radio in MP3 and AAC. An open-source
   Spotify Connect receiver running on a computer of your network can turn Spotify into such a
   stream, and the player can be pointed at it as if it were a station. Spotify only ever sent this
   player about 320 kbps (measured below), so nothing would be lost against what it had. Our
   August attempt to redirect the player failed (it was done by ARP from a PC, which sent the
   player into a DNS storm); the next one uses a plain DNS setting instead. **An owner has now done
   it** on a HAP-S1, with a DNS setting for the player alone and Spotify's own headless client,
   Soloist: Spotify plays as a station, with titles on the display.
   [Their report](18-community-findings.md).
2. **Spotify back inside the player.** Through the serial console on `CN4007`, root access, then an
   open-source Spotify Connect client on the player's own Linux. The cleaner fix, and the longer one.

#### Before the cutoff: capped at Very High

Until 17 November 2026, Spotify worked on the HAP. In the Spotify app on your phone, you picked
**HAP-Z1ES** from the list of devices (Spotify Connect) and the music played through the player.

The quality stopped at **Very High**: compressed audio, up to 320 kbps. Since September 2025, Spotify
Premium also offers **Lossless** — FLAC, up to 24-bit/44.1 kHz — but the app greyed that option out
for the HAP:

<div align="center">
<br>
<img src="../research/captures/2026-09-26-spotify-lossless-greyed-for-hap.png" width="420" alt="The Spotify app's quality settings for the HAP-Z1ES: Lossless is greyed out">
<br>
<sub><i>Spotify's quality settings for the HAP-Z1ES (French-language app). Every level up to Very High can be chosen; Lossless, at the bottom, cannot.</i></sub>
<br>
</div>

This is not a setting you can change. Spotify only sends Lossless to devices whose built-in Spotify
software is recent enough to ask for it, and the HAP's has not changed since Sony's last firmware in
January 2021. We measured it on 2026-09-26: a three-minute track arrived as about 6.4 MB, an
average of about 273 kbps. That is Very High, exactly as the app says. The same track in Lossless
would be three to four times larger.

Until the cutoff, the advice was to set the HAP to **Very High** rather than Automatic in the
Spotify app, and to play your own FLAC files for full quality. Getting streamed music back onto this
player, lossless if possible, is now this project's main goal; it needs our own software running on
the player, which is what the later phases of the [roadmap](#roadmap) are about.

<br>

### A message you can ignore

In the player's **Music Services** menu, the first entry, with an ⓘ icon (*Avis important !* on a
French-language player), shows this when you choose it:

<div align="center">
<br>
<img src="../research/captures/screen-20260926-music-services-update-required.png" width="420" alt="The player's screen: a software update is required to use this service, Now or Later">
<br>
<sub><i>"A software update is required to use this service." The player's own screen, in French.</i></sub>
<br>
</div>

**Choose Later.** There is no update to install: 19404R, from January 2021, is the last firmware
Sony released, and a network update check on 2026-09-26 answered "Already up to date". The message
comes from the player itself, without asking Sony anything.

<br>

---

<br>

## Install

**Windows, no Python.** Download [`HAPManager.exe`](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest),
put it anywhere, double-click it. On first launch SmartScreen asks — *More info*, then *Run anyway*.
It isn't code-signed yet. Coming from HAP Sync? Put it in the same folder: it uses the same
`hap_sync.json`, and takes HAP List's settings over by itself.

**macOS.** Download [`HAP-Manager-macOS.zip`](https://github.com/Guillain-RDCDE/HAP-Revival/releases/latest/download/HAP-Manager-macOS.zip),
open it and move `HAP Manager.app` (Apple silicon, signed and notarized) to Applications;
`tools/build_mac.sh` builds the same app from the sources. The first time it
looks for the player, macOS asks whether it may use the local network: answer *Allow*, or the player
cannot be found (System Settings → Privacy & Security → Local Network turns it on later).

**iPhone and Android.** HAP Revival on the [App Store](https://apps.apple.com/app/id6841986729) and
on [Google Play](https://play.google.com/store/apps/details?id=us.poulpe.haprevival), both in review,
coming soon. To build them yourself: [`apps/ios`](../apps/ios/README.md),
[`apps/android`](../apps/android/README.md).

**Everything else.** Python 3.10 or newer:

```bash
git clone https://github.com/Guillain-RDCDE/HAP-Revival.git
cd HAP-Revival

python tools/discover.py                          # find the HAP on your network
python tools/webui.py <hap-ip>                    # browser remote, on port 8080
python tools/hap_client.py <hap-ip> now-playing   # or the command line

python tools/webui.py --demo                      # no HAP? drive the mock device instead
```

Only the SMB tools need a dependency — `pip install pysmb`. Everything else is standard library.

**Updates.** Every tool knows its version (`--version`) and asks GitHub once a day whether a newer
release exists. HAP Manager shows an **Update to X.Y.Z** button in its footer: on Windows one click
downloads the new exe, verifies its SHA-256 and restarts into it; on macOS it opens the release page. The web remote shows a banner with the same
button (it updates the copy on the computer that runs it and restarts itself). Command-line tools
print one line at the end of a run; `python tools/hap_update.py apply` updates a clone
(`git pull --ff-only`) or a downloaded folder. Set `HAP_NO_UPDATE_CHECK=1` to never ask.
To build the `.exe` yourself, run `tools/build_gui.ps1` in a clean virtual environment
(`tools/build_mac.sh` for the Mac app). For support, `HAPManager.exe --selftest` checks the program
and looks for the player without changing anything, and writes what it found to
`hap-manager-selftest.txt` next to the settings.

**No player yet?** [`mock_hap.py`](../tools/mock_hap.py) impersonates one faithfully — a living demo
library, generated cover art, working transport, the REST catalogue, and the front panel with its
keys. The remote, the client, the library tools and the screen tool all run against it; only the
live smoke test needs real hardware, since checking a real player is the entire point of it.

<br>

---

<br>

## Under the hood

*The rest of this page is for people who want to know how, and why it is trustworthy.*

<br>

### What the machine is

Dual Burr-Brown PCM1795 DACs, an Analog Devices SHARC DSP, a custom FPGA on the clock domain, an
isolated linear supply, fourteen kilos of chassis — and, underneath, an i.MX6 running **Linux
3.0.35** with Samba 3.0.37. A decade on it still measures and sounds superb. The software is what
rotted: SMBv1 transfers, Spotify stuck below lossless on a hi-res deck, nothing added since 2016.

The analog chain — FPGA → SHARC → PCM1795 — is the entire point of this hardware. **Every phase of
this project leaves it untouched.**

<br>

### Three APIs on one port

Port 60200 serves three distinct interfaces. The third exists in no public documentation.

| Interface | Shape | What it gives |
|---|---|---|
| **ScalarWebAPI** | JSON-RPC | Transport, now-playing, sound settings, internet radio. ~30 methods validated live, with a [machine-readable spec](../api-spec/) |
| **REST** `/sony/contentplayer` + `/sony/contentdb` | REST | Power, transport, and **the whole music catalogue** — artists, albums, tracks, codecs, artwork |
| **`/sony/hap`** | Query-string GET | **The front panel as a PNG, and its buttons injectable.** Found only in two "out of support" pages the player still serves |

Plus a **UDP push channel**: the player announces state changes instead of needing to be polled.

Full map: [`docs/03-network-api.md`](../docs/03-network-api.md). The first two came out of a
[teardown of Crestron's 2016 control module](../research/notes/2026-08-20-crestron-module-teardown.md);
the third came from a contributor noticing two file names.

<br>

### What has been established

Nothing published so far has opened a case or touched firmware. The writes made are the ordinary
ones a remote control makes.

- **The front panel is mirrorable and scriptable over HTTP.** Fetch the 480×272 display as a PNG,
  press its keys: `python tools/hap_screen.py <ip> show`
  ([write-up](../research/notes/2026-08-27-hap-tool-endpoint.md)). Everything Sony left in the
  on-device menus is reachable from the network — no firmware, no UART, no NAND.
- **The library API was never dead** — the finding that reshaped the project. It answers fine; it
  is simply slow, and every tool here had a six-second timeout
  ([measurements](../research/notes/2026-08-29-contentdb-was-never-dead.md)).
- **Internet radio works, and always did.**
- Sony's `HDDAudioRemote` Android app is decompiled — the first public decompile of this client.
- The internal disk is read. It holds no operating system: a SQLite catalogue and your music, with
  the full schema in hand.
- The hardware is identified from the metal up, including both DSPs and the kernel driver's ioctl
  surface.
- Sony's update host is alive and is a plain HTTP file server, so the firmware image may be
  downloadable rather than needing a NAND dump ([`docs/07-firmware.md`](../docs/07-firmware.md)).

<br>

### The traps

This is a 2014 embedded box with a 2014 HTTP stack, and it punishes several habits that are correct
everywhere else. [**`docs/16-gotchas.md`**](../docs/16-gotchas.md) is nine of them, each a case where
the generally right move is the locally wrong one:

- Setting `Content-Type` on a JSON POST from a browser **breaks the request**.
- Issuing requests concurrently poisons unrelated endpoints — the daemon serialises.
- A short HTTP timeout reads as a dead API. Cold library requests took **5 to 57 seconds** here —
  and that figure is a property of the catalogue's size, not of the device, so it is a floor, not a
  number. Double the deadline on retry rather than picking a ceiling.
- Response bodies are **not uniformly UTF-8**: one artist name in 17 317 arrived as raw Latin-1
  inside otherwise valid UTF-8, and `json.loads` lost the whole 343 KB page over one character.
- Reusing one SMB connection across two long listings silently returned **5 931 files instead of
  66 733**, with no error at all.

If you are writing a client for this player, read that page before you write anything else.

<br>

### How this project works

Measure, publish, and correct in public. Six conclusions published here have since been overturned
— five by a contributor who owns the hardware, one by our own testing — and each correction is
written up next to the claim it replaces rather than quietly edited away.

The most expensive of them: a "dead" API that was merely slow, believed for months because every
tool gave up after six seconds. The lesson generalised in
[gotcha 7](../docs/16-gotchas.md#7-never-keep-a-short-http-timeout): *a failure that always arrives at
the value you chose is evidence about your client, not about the device.*

The test suite is stdlib-only and runs against a mock device on every push, plus a live smoke test that
asserts real values from a real player — because green unit tests once passed against a client that
read nothing at all.

<br>

### Roadmap

Five phases: reverse engineering → a modern control app over the existing API → a root shell → a
custom userland keeping Sony's kernel and audio driver → a modern OS. **Risk to the device stays at
none until phase three**, and the custom userland waits behind a tested recovery path.

<br>

---

<br>

## Devices

**HAP-Z1ES.** The primary target. A pure source player with clean analog out and no internal amp.

**HAP-S1.** The smaller sibling, with an integrated amp. Same SoC, same firmware images, same
protocols — work on one transfers to the other.

<br>

## The tools

Stdlib-only Python, no accounts, no telemetry.

<details>
<summary>Full list</summary>

<br>

### Move music onto the player

- [**HAP Manager**](../tools/hap_manager.py) — the one program (formerly HAP Sync and HAP List):
  finds the player, copies your music in one click, adds the album covers that are missing,
  rebuilds your Spotify playlists. Start here.
- [**HAP Sync CLI**](../tools/hap_sync.py) — the same transfer engine, scriptable.
- [**SMB Doctor**](../tools/smb_doctor.py) — repairs the Windows settings that updates keep breaking.
- [**Companion**](../tools/hap_companion.py) — pre-flight validation and a library diff for any copy tool.

### Control the player

- [**Web UI**](../tools/webui.py) — the phone apps' screens in a browser: home, search, library, albums, artists, playlists, full-screen player.
- [**Control app**](../docs/13-control-app.md) — the same UI on your phone's home screen.
- [**Python client**](../tools/hap_client.py) — every mapped API method, including internet radio.
- [**Front panel**](../tools/hap_screen.py) — mirror the display, press its keys, over HTTP.
- [**Push notifications**](../tools/hap_notify.py) — the player says when something changes.
- [**Discovery**](../tools/discover.py) — finds the HAP on your network.

### Understand and repair your library

- [**Library over REST**](../tools/hap_library.py) — the whole catalogue from a running player.
- [**Library audit**](../tools/library_audit.py) — formats, hi-res share, duplicates, missing artwork.
- [**Fix it**](../tools/hap_fixit.py) — every finding with the real folder it is in, ready to open.
- [**Library browser**](../tools/library_browser.py) — reads the on-disk catalogue offline.
- [**Spotify to favourites**](../tools/spotify_to_favorites.py) — your Spotify likes, found on the disk and marked as favourites.
- [**Spotify tab**](../tools/hap_manager.py) — your streaming playlists and likes, rebuilt on the player. In HAP Manager, and [a command line](../tools/hap_list.py).
- [**Playlists**](../tools/hap_playlists.py) — create, fill, read and delete the player's playlists.

### Research and quality

- [**Mock device**](../tools/mock_hap.py) — a fake HAP that answers the real protocol.
- [**Live smoke test**](../research/tools/smoke_live.py) — checks the client against your own player.
- [**Interceptor**](../tools/hap_intercept.py) — logs what names the player looks up.
- [**API fuzzer**](../research/tools/api-fuzzer.py) and [**call**](../research/tools/call.py) — probe the API by hand.
- [**Link checker**](../tools/check_links.py) — every relative link and heading anchor. Runs in CI.

### Shared by the tools above

- [**hap_common**](../tools/hap_common.py) — ports, share names, Wake-on-LAN, cache and capture files.
- [**hap_media**](../tools/hap_media.py) — the formats the player accepts, the junk it must never see.
- [**hap_catalog**](../tools/hap_catalog.py) — the on-disk catalogue's schema and codec codes.
- [**hap_png**](../tools/hap_png.py) — a stdlib PNG encoder for the mock's covers and the icons.
- [**i18n**](../tools/i18n.py) and [`tools/locales/`](../tools/locales/) — the six catalogues every surface reads.

</details>

<br>

## Documentation

New here? [**Start Here**](../docs/START-HERE.md). The project in one page:
[**Overview**](../docs/00-overview.md). **Own a HAP and want to help?**
[**Help in five minutes**](../docs/HELP-IN-5-MINUTES.md) — read-only, copy-paste, no Python needed.

<details>
<summary>Full index — hardware, API, disk, firmware, UART, audio path</summary>

<br>

| | | | |
|---|---|---|---|
| [Hardware](../docs/01-hardware.md) | [Software stack](../docs/02-software-stack.md) | [Network API](../docs/03-network-api.md) | [SMB share](../docs/04-smb.md) |
| [Diag modes](../docs/05-diag-modes.md) | [HDD swap](../docs/06-hdd-swap.md) | [Firmware](../docs/07-firmware.md) | [Prior art](../docs/08-prior-art.md) |
| [Disk layout](../docs/09-disk-layout.md) | [UART console](../docs/10-uart-console.md) | [Audio path](../docs/11-audio-path.md) | [Music sync](../docs/12-music-sync.md) |
| [Control app](../docs/13-control-app.md) | [NAND extraction](../docs/14-nand-extract.md) | [Forza ioctl](../docs/15-forza-ioctl.md) | [**Gotchas**](../docs/16-gotchas.md) |
| [Amp control](../docs/17-amp-control.md) | [Community findings](../docs/18-community-findings.md) | [i.MX6 serial download](../docs/19-imx6-serial-download.md) | [Spotify likes as favourites](../docs/20-spotify-to-favourites.md) |
| [Playlists and HAP List](../docs/21-playlists-and-hap-list.md) | | | |

Reconnaissance notes live in [`research/`](../research/), the tools in [`tools/`](../tools/), the API
specification in [`api-spec/`](../api-spec/).

</details>

<br>

## Contributing

The single most useful thing you can do is **run one command against your own player and paste what
it prints**. Every significant finding here came from that, not from deeper analysis in isolation —
including one from a contributor who simply noticed two file names.

[**Help in five minutes**](../docs/HELP-IN-5-MINUTES.md) has read-only commands that need no Python.
[`CONTRIBUTING.md`](../.github/CONTRIBUTING.md) says which machine can answer which question — an
HAP-S1, an older firmware and a second region's TuneIn tree all answer things a HAP-Z1ES cannot.

Corrections are as welcome as findings. Several claims on these pages were wrong until somebody who
owned the hardware said so.

<br>
