**Download `HapSync.exe` and, new, `HapList.exe` below.** No install, no Python, no admin
rights: double-click. Already on 0.4.0 or later? HAP Sync offers this release in its footer.
`HapList.exe` is new: download it once, and keep it next to `HapSync.exe`.

On 17 November 2026 Sony switched Spotify off on the HAP-Z1ES and the HAP-S1. A lot of what you
listened to there is probably already on the player's disk, under a slightly different name. This
release brings it back where you can play it.

### New: HAP List

A separate program (it does not need HAP Sync; HAP Sync opens it from its **Help** menu):

- **Your liked songs become the player's Favourites.**
- **Your playlists become real playlists on the player**, same name, same order. Sony's phone
  app could do this; nothing could since it disappeared. We found the player's own recipe in its
  built-in web page and tested it on a real HAP-Z1ES.
- **Analyse first, write after.** Every song of your list in one table: found, likely, missing.
  The missing ones are written as a checklist you can open, to go and find them.
- It tolerates the differences between your tags and the streaming service's: `Remastered 2009`,
  `Live`, `feat.`, accents, an artist spelled differently or only in the file name.

Your list comes from [Exportify](https://exportify.app) (a CSV of any Spotify playlist or of your
liked songs). On our own player: 870 liked songs gave 393 favourites, and a 102-song playlist
gave a 45-track playlist, read back in order.

Two things to know: the player takes about **30 seconds per favourite** (a playlist is much faster,
about a second per track), and it needs its catalogue: either *Read it now* in HAP List (about an
hour and a half, once), or a copy of its `hdd_browse.db`, instant.

How it works and how it decides:
[Playlists and HAP List](https://github.com/Guillain-RDCDE/HAP-Revival/blob/main/docs/21-playlists-and-hap-list.md)
and [Your Spotify likes, as favourites](https://github.com/Guillain-RDCDE/HAP-Revival/blob/main/docs/20-spotify-to-favourites.md).

### And in the rest of the repository

- `tools/hap_list.py` and `tools/spotify_to_favorites.py`: the same, from a command line.
- `tools/hap_playlists.py`: create, fill, read and delete the player's playlists. Two traps
  measured and written up in the [gotchas](https://github.com/Guillain-RDCDE/HAP-Revival/blob/main/docs/16-gotchas.md):
  several tracks in one call are accepted and add nothing, and writes sent without a pause make
  the player restart its services.
- What Sony's cutoff looks like on the network, and what we are doing about it:
  [Spotify, switched off by Sony](https://github.com/Guillain-RDCDE/HAP-Revival/blob/main/docs/REFERENCE.md#spotify-switched-off-by-sony-on-17-november-2026).
- New research on getting root without the serial console:
  [i.MX6 serial download](https://github.com/Guillain-RDCDE/HAP-Revival/blob/main/docs/19-imx6-serial-download.md).

Full list in the
[CHANGELOG](https://github.com/Guillain-RDCDE/HAP-Revival/blob/main/CHANGELOG.md).

SHA-256 of `HapSync.exe`: `{{SHA256}}`

SHA-256 of `HapList.exe`: `{{SHA256_LIST}}`

### Getting started with HAP List

1. Download `HapList.exe`, put it next to `HapSync.exe`, double-click it.
   First launch: SmartScreen → *More info → Run anyway* (not code-signed yet).
2. **Find the player**, then choose your exported list.
3. Choose **Favourites** or **Playlist named …**, then **Analyse**, then **Apply to the player**.

Never touched this before? Read [Start Here](https://github.com/Guillain-RDCDE/HAP-Revival/blob/main/docs/START-HERE.md) — five minutes, no jargon.
