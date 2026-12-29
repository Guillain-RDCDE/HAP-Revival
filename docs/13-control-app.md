# Control app — install the web UI on your iPhone / iPad

The HAP-Revival web UI ([`tools/webui.py`](../tools/webui.py)) is a **Progressive Web
App (PWA)**. That means you can add it to your iPhone or iPad home screen and it
behaves like a native remote: its own icon, full-screen (no Safari address bar),
its own entry in the app switcher. No App Store, no Mac, no Xcode, no Apple
developer account — just Safari.

This is the **control app you can use today**, while the native iOS/iPad app and
the custom on-device daemon are still being built.

## What you get

Rebuilt on 2026-12-03 on the model of the phone apps: same screens, same library, same player.

- A real home-screen **icon** (a vinyl record) and app name (**HAP**).
- **Standalone** full-screen launch — the browser chrome disappears.
- **The phone apps' screens, in the browser.** Home (greeting, quick picks, *Recently played*,
  *Recently added*, *Your favourites*, *Most played*, *Hi-Res & DSD*, your playlists), Search,
  Library (albums, artists, playlists, favourites), an album, an artist (popular tracks and
  discography), a playlist (with editing), and a full-screen player.
- **One layout per screen size.** On a phone: tabs at the bottom, a mini player above them, and
  the full-screen player that slides up (Back closes it). On a computer: a sidebar with your lists,
  the page, a player bar at the bottom, and, on a wide screen, the player always open on the right
  with what comes next in the album (as the iPhone app does unfolded).
- **The whole library, instantly.** At start-up the server downloads the player's own catalogue,
  as the apps do (about 15 s for 80 000 tracks, then only the changes), and every screen answers
  from it in milliseconds: no first listing to wait for, and search as you type with no harvest.
  Until that copy exists (first start, player asleep) the remote reads the player directly, as
  before.
- **Play like on the apps.** An album or a playlist plays as the queue, from its start or from the
  track you tap; the track playing is marked wherever it appears.
- **Covers everywhere.** Lists and grids start from the 46-pixel thumbnail the library copy
  holds for each album (instant, as in Sony's app), and big tiles then get the full cover, fetched
  from the player once and kept on disk by the server. The page behind an album takes the colour
  of its cover, the whole app the colour of what is playing.
- **Light on the player.** A refresh asks only for what changes on its own (what is playing, the
  power state), side by side; the rest is re-read when it changes. The plays and favourites made
  from the remote go straight into the library copy, so *Recently played*, *Most played* and the
  favourites stay current without downloading the catalogue again: the player offers no diff,
  every download is the whole 61 MB. Measurements:
  [`2026-12-03-remote-performance.md`](../research/notes/2026-12-03-remote-performance.md).
- **The player's settings**: the sound settings (DSEE, DSD remastering, gapless, normalisation,
  oversampling), the sleep timer, the volume on a player that has one, favourites, standby and
  wake-up, and the player's own front panel with its keys.
- **Artist photos**: a round portrait for each artist, from HAP Revival's artist base (faces
  from Wikimedia Commons, cropped by us; the credit is on the artist's page). See
  [`2026-12-03-artist-photos.md`](../research/notes/2026-12-03-artist-photos.md).
- **Covers, as pictures** (with HAP Manager): the albums without a cover, each with the one found
  for it, other choices, a search, your own image dropped or pasted, then Apply. See
  [`12-music-sync.md`](12-music-sync.md#album-covers-musicbrainz).
- **Keyboard on a computer**: Space play/pause, Shift+→ / Shift+← next / previous, `/` search,
  `L` favourite, `F` full screen.
- Eight languages including Simplified Chinese and Russian, four backgrounds (cover ambience, cover colour, dark, your colour), remembered.
- **It tells you when a newer version exists**, in a banner at the top, with an *Update* button
  when you open it on the computer that runs it (the server updates itself and restarts). From a
  phone the banner links to the release; *Settings → About* checks on demand.

## One-time setup

You run the web UI on a computer on the same network as the HAP (a PC, a Mac, a
Raspberry Pi — anything that runs Python). The phone/tablet then opens it over
Wi-Fi.

### 1. Start the web UI on a always-on machine

```bash
# Python 3.10+; stdlib only, nothing to install
python tools/webui.py <hap-ip>            # serves on http://localhost:8080
```

To reach it from your phone, bind to the network interface (not just localhost)
so other devices on the LAN can connect:

```bash
python tools/webui.py --bind 0.0.0.0 --port 8080 <hap-ip>
```

Note the **computer's** LAN IP (e.g. `192.168.1.50`). On that machine:

- Windows: `ipconfig` → "IPv4 Address"
- macOS / Linux: `ipconfig getifaddr en0` / `hostname -I`

> Tip: for a remote that's always there, run this on a machine that's always on
> (a NAS, a Pi, the same box you keep the music library on). A future revision
> will bundle this into the on-device daemon so no helper machine is needed.

### 2. Add it to the home screen (iPhone / iPad)

1. Open **Safari** (it must be Safari — Chrome/Firefox on iOS can't install PWAs).
2. Go to `http://<computer-ip>:8080` (e.g. `http://192.168.1.50:8080`).
3. Tap the **Share** button (the square with the up-arrow).
4. Scroll down and tap **Add to Home Screen**.
5. The name is pre-filled as **HAP** and the vinyl icon appears. Tap **Add**.

Done. Launch it from the home screen and it opens full-screen, no address bar —
just the remote.

### Android (Chrome / Edge)

Open the same URL, then **⋮ menu → Install app** (or the install prompt that
appears in the address bar). Same standalone behaviour.

## How it works (for the curious)

The PWA is three small additions to the existing stdlib web server, no new
dependencies. The page itself and the two PWA files live next to the server as
plain files in [`tools/web/`](../tools/web/) — `index.html`, `manifest.webmanifest`
and `sw.js` — and are re-read on every request, so they can be edited while the
server runs:

| Piece | Route | Purpose |
|---|---|---|
| **Web App Manifest** | `/manifest.webmanifest` | name, icons, `display: standalone`, theme color — what makes it "installable" |
| **Icon set** | `/pwa/*.png` | 192 / 512 / maskable / apple-touch — generated by [`tools/make_pwa_icons.py`](../tools/make_pwa_icons.py) (pure stdlib, regenerate any time) |
| **Service worker** | `/sw.js` | caches only the static icons + manifest; **never** caches `/api/*`, so live device state is always fresh |

The library behind the screens ([`tools/hap_weblib.py`](../tools/hap_weblib.py)):

| Route | What it answers |
|---|---|
| `/api/library/status` | where the library comes from (`database` or `rest`), the copy's counts, a sync in progress |
| `/api/library/home/<recent\|added\|most\|favorites\|hires>` | the home shelves, as tracks (the page groups them into albums) |
| `/api/library/<albums\|artists\|tracks>/<id>` | one item (copy only) |
| `/api/library/artists/<id>/tracks` | every track of an artist, album by album (copy only) |
| `/api/library/search?q=` | artists, albums, tracks; instant on the copy |
| `POST /api/library/sync` | bring the copy up to date now (also at start-up, every 2 hours, and 8 s after the last playlist edit) |
| `/api/cover?u=<player cover URL>&a=<album id>` | a cover, fetched from the player once and kept in memory and on disk (`~/.hap-revival/covers/`, four at a time, so the controls never queue behind artwork); only URLs on the player itself are fetched; the copy's 46-pixel thumbnail if the player has none |

The service worker deliberately does **not** cache device state or control
actions — those always go to the network. It only caches the icon set so the app
shell loads instantly. There is nothing to go stale.

The home-screen icon is committed under [`tools/pwa/`](../tools/pwa/); to restyle
it, edit `tools/make_pwa_icons.py` and re-run `python tools/make_pwa_icons.py`.

## Limitations (today)

- **Same-LAN only.** The phone reaches the helper machine over your home network.
  Remote access would need a VPN / reverse proxy — out of scope for now.
- **The helper machine must be running** for the app to work. This goes away once
  the control daemon runs on the HAP itself (Phase 4).
- **Push, via the helper machine.** *(Corrected 2026-08-20 — this previously said
  the HAP has no push channel. It has one: UDP, see
  [`03-network-api.md`](03-network-api.md#real-time-updates--push-notifications-over-udp).)*
  The player pushes to the helper machine, which releases the phone's long-poll,
  so changes reach the phone as they happen. The timer underneath drops to 10 s
  and only moves the progress bar. Note the player pushes to **one** subscribed
  port, so the helper machine is what makes this work for several phones at once.
- iOS only installs PWAs from **Safari**, and only with the device on Wi-Fi.
- **Without the catalogue copy, the library is slow.** The copy is the player's `hdd_browse.db`,
  fetched with `downloadByDiff` ([`hap_db.py`](../tools/hap_db.py)) and kept in `~/.hap-revival/`.
  Until it is there, the remote falls back to the REST API: a root listing takes 28–90 s (the
  player counts its whole catalog first), and search needs a harvest that monopolises the player
  for about an hour and a half, never started behind your back. The demo (`webui.py --demo`) is
  always in that mode: the mock has no `database` service.
- **Search on the copy** matches names with SQLite's `LIKE`: case-insensitive for plain letters,
  but accents count (`bjork` does not find `Björk`).
- **"Hi-Res & DSD" needs the copy**: the player has no automatic list for it.

## Roadmap from here

This PWA is the bridge. The native iOS/iPad app (Phase 5) will talk to the same
control API, so the work mapping the API and shaping this UI carries straight
over. When the on-device daemon (Phase 4) lands, the helper machine disappears
and the app points at the HAP directly.
