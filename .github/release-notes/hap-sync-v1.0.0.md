**HAP Manager is the program for your Sony HAP-Z1ES or HAP-S1, on Windows and, new, on macOS.**
It finds the player, copies your music onto it, adds the album covers that are missing, rebuilds
your Spotify lists, repairs the library, and starts the phone remote. No install, no Python, no
admin rights.

- **Windows:** download `HAPManager.exe` below and double-click it. First launch: SmartScreen →
  *More info → Run anyway* (not code-signed yet).
- **macOS (Apple silicon):** download `HAP-Manager-macOS.zip`, open it, move `HAP Manager.app` to
  Applications. Signed and notarized by Apple. Answer *Allow* when macOS asks about the local
  network, or the player cannot be found.

**Using HAP Sync or HAP List?** Nothing to do: your copy offers this version in its footer and
becomes HAP Manager by itself, settings included. `HapSync.exe` below is the same file under the
old name, for exactly that; you do not need both.

### New since 0.6.0

- **One program.** HAP Sync and HAP List are now the tabs of one window: Player, Music, Covers,
  Spotify, Repairs. Finding the player is faster and more tolerant.
- **Album covers, before Sony switches Gracenote off** on 28 February 2027. HAP Manager lists the
  albums without a cover, finds them on MusicBrainz, and adds them inside the files, on the player,
  in your own files, or both. The sound is never touched.
- **Whole albums and playlists play as the queue**, from the web remote: next and previous stay
  inside the album. User playlists can be reordered and trimmed.
- **The player's library in 15 seconds instead of an hour and a half**, by downloading the
  player's own database, as Sony's app did (`tools/hap_db.py`, and the phone apps below).
- **A Mac version**, signed and notarized.

### Phone apps: HAP Revival for iPhone and Android

A native remote that talks to the player directly: now playing, your whole library, whole albums,
playlists, covers. Both are in store review, coming soon:
[App Store](https://apps.apple.com/app/id6841986729) ·
[Google Play](https://play.google.com/store/apps/details?id=us.poulpe.haprevival).

SHA-256 of `HAPManager.exe` (and of `HapSync.exe`, the same file): `{{SHA256}}`. Every file's sum
is in `SHA256SUMS.txt`.

Full list in the
[CHANGELOG](https://github.com/Guillain-RDCDE/HAP-Revival/blob/main/CHANGELOG.md). Never touched
this before? [Start Here](https://github.com/Guillain-RDCDE/HAP-Revival/blob/main/docs/START-HERE.md),
five minutes, no jargon.
