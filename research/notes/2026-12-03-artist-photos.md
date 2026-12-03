# Artist photos: why they are not on the player, and the artist base

Date: 2026-12-03
Player: HAP-Z1ES, firmware 19404R, on the owner's LAN.

**Summary.** The player serves no images over HTTP except album art, and nothing at all for
artists. The idea of carrying artist photos inside a music file it would index (one second of
silence in FLAC, the photos in its metadata) was tried once on the real player, and **it stalled
the player's database update for over an hour**, during which its whole control API stopped
answering. The photos are therefore kept off the player: HAP Revival publishes its own **artist
base** (faces cropped from Wikimedia Commons), which the apps and the web remote read.

## 1. What the player serves

Read-only checks (GET, HEAD, DLNA `Browse`, an SMB listing):

- Open TCP ports are those of [`docs/03-network-api.md`](../../docs/03-network-api.md): 60100,
  60200, 60300, 60400, 139, 445. No port 80.
- The DLNA MediaServer (`:60300/dms.xml`) lists only music: an album folder holding 14 FLAC files,
  a `cover.jpg` and a PNG answers 14 `musicTrack` items. Artist containers carry no `albumArtURI`.
- Neither contentdb (`audio/artists/<id>` = `{url, number_of_tracks, artistid, name}`) nor the
  catalogue (`FT5202`, no image column) nor Sony's app knows an artist image.
- **`:60400/getContent?id=<track id>` serves any indexed track whole, and honours Range**; the id
  is the catalogue's `FT0002.PROP3601` (checked on three FLAC tracks: `206`, `fLaC`).

## 2. The test that stalled the player

At 17:33 three files were written to `HAP_Internal/HAP Revival/` over SMB: a 825 kB FLAC (one
second of silence, a PNG front cover, the 104 photos in an `APPLICATION` block; `flac -t` passes),
then a 5 s silent FLAC made by the reference `flac` encoder and a 255-byte one, both plain.

- The front panel showed a `3` beside its sync arrows at once; the catalogue gained the folder
  (`FT0000` 20588) and nothing else for 35 minutes (`downloadByDiff` answered `none` throughout).
- From about 18:10 every API call timed out (15 s), the front-panel image included; ping and SMB
  still answered. Removing the three files at 18:24 changed nothing.
- At 19:20 a power-off from the remote showed *"Database update/communication with other devices in
  progress. At the end of the process, the power will be cut automatically. Press ENTER to suspend
  the update…"*. The owner pressed ENTER (Sony's own way to suspend the update); after the restart
  the API answered at once, and the library was intact (79 986 tracks, 5 834 albums).
- The catalogue then held **one half-registered row**: `PROP7020 = "hap-revival-artists.flac"`,
  no album, no codec, no duration (`getContent` on its id: 404). The two plain files were never
  reached. The analysis stopped on the photo-carrying file: its unusual metadata (or its length)
  is the likely cause, not the act of adding files: the owner adds 40 tracks routinely and the
  update takes minutes.

**Rule: never write anything but music meant to be played to the player's shares.**

## 3. The artist base

Built by [`tools/artistbase/`](../../tools/artistbase/) and served as static files:

1. `fetch_sources.py`: the library's album artists, looked up on Wikidata in batches of 80 names
   (label in en/mul/fr **and** a MusicBrainz artist id, P434, so a musician and not a namesake;
   among several, the one with most Wikipedia articles), then their image (P18) from Commons at
   1024 px with its author and licence (`hap_artists.PhotoFinder`). Commons' thumbnail server
   answers 429 to four parallel downloads: one at a time with a pause, retried on 429.
2. `facecrop` (Swift, macOS Vision): a square around the face (2.6 face heights, the eyes a little
   above the middle), around all faces for a band; 512 and 128 px JPEG. Pictures without a face
   (stages, orchestra buildings) are left out: an album cover reads better. Crops under 512 px in
   the 1024 px source are fetched again at 2048 px.
3. `build_base.py`: `v1/index/<xx>.json` + `v1/img/<Q>-512.jpg|-128.jpg`, where `xx` is the first
   byte of SHA-1(key) and key = the name in lower case, without accents, letters and digits only.
   A client asks only for the shards of its own artists: the server never sees a library.

On the owner's library (2 384 album artists): 649 with a photo on Wikidata (27 %; 53 % of the 200
most present), 647 downloaded, 572 with a face, 570 kept (44 MB). Facecrop runs in 20 s for 647
pictures on the Mac mini. Served at `https://hap.65-21-84-201.sslip.io/v1/` (Caddy, static files).
