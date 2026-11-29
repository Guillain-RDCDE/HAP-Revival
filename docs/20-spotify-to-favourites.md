# Your Spotify likes, as favourites on the HAP

Sony switched Spotify off on the HAP on 17 November 2026
([what happened](REFERENCE.md#spotify-switched-off-by-sony-on-17-november-2026)). If you also keep
your own music on the player, a good part of what you liked on Spotify is very likely already on
its disk, under a slightly different name. Finding it by hand takes hours.

[`tools/spotify_to_favorites.py`](../tools/spotify_to_favorites.py) does it in one pass. It reads
your Spotify list (Liked Songs, or any playlist), finds each song in the player's catalogue, and
marks what it found as a **favourite on the player**. You then play them from **Favourites**, on the
front panel or in Sony's app, like any other list.

## What it gave on a real library

Run on 28 November 2026, on our reference HAP-Z1ES (78 000 tracks), with 870 liked songs:

| | Songs |
|---|---|
| Found, same title and artist ("sure") | 341 |
| Found, spelled or versioned a little differently ("likely") | 21 |
| Not on the disk | 508 |

The 362 songs found are 353 distinct tracks: a few songs were liked twice on Spotify and land on the
same file. All 353 were read back from the player afterwards, as favourites, with the right title
and artist.

## How to run it

1. **Get your Spotify list as a file.** Any of these:
   - a CSV in the [Exportify](https://exportify.app) format (`Track Name`, `Artist Name(s)`,
     `Album Name`, `Duration (ms)`);
   - a JSON list of `{"title", "artists": [...], "album", "duration_ms"}`;
   - a text file, one song per line: `n ¦ title ¦ artist|artist ¦ album ¦ m:ss`. This is what we
     used: the list read off the Spotify web player.
2. **Give it the player's catalogue.** Two ways:
   - a copy of the player's `hdd_browse.db`, with `--catalog`. **Instant.** Its track ids are the
     ones the player still uses (checked on a copy five months old), so an older copy works for
     every track it knows; songs added since are just not seen;
   - otherwise, a harvest: `python tools/hap_library.py <ip> harvest`, about 90 minutes on 78 000
     tracks, cached on disk.
3. **Look first, write after.** Without `--apply` nothing is written to the player: you get the
   counts and a CSV report, one line per song with its verdict and the track it picked.

```text
python tools/spotify_to_favorites.py <ip> liked.csv --catalog hdd_browse.db          # dry run
python tools/spotify_to_favorites.py <ip> liked.csv --catalog hdd_browse.db --apply  # write
python tools/spotify_to_favorites.py <ip> --undo ~/.hap-revival/spotify-favorites-journal-<date>.json
```

`--strict` marks only the sure matches. Reports and journals go to `~/.hap-revival/`.

## Be patient: about 30 seconds per favourite

The player takes **about 30 seconds to record each favourite**: 259 writes took a little over two
hours. Start it and let it run. Two things make a long run safe:

- the journal is saved **after every track**, so a run that is cut short can still be undone;
- a song that is already a favourite is skipped, so running it again simply resumes.

Never cut a run that has no journal yet. The first version of this tool saved its journal only at
the end; ours was stopped after 93 writes and the journal had to be rebuilt from the player's own
favourites list.

## How it decides

Titles are cleaned first: accents, punctuation and the noise Spotify adds (`Remastered 2009`,
`Remasterisé`, `Live`, `feat. X`, `Radio Edit`, `Mono`…) are dropped.

- **Sure**: same cleaned title, and one of the Spotify artists is found in the track's artist, its
  album artist, or its file name. A compilation tagged *Various Artists* still matches when the
  file is called `01 - Map Of Africa - Bone.flac`.
- **Likely**: tolerant on purpose, because your tags and Spotify's never agree exactly.
  - Title at least 80% alike, or one title inside the other, with the artist roughly found: a word
    in common (`Lee "Scratch" Perry` / `Lee Perry`) or a near spelling (`Johhny` / `Johnny`).
  - Or the same title of two words or more, and the same duration to within two seconds, whatever
    the artist tag says (`No Woman (Dub)` tagged *Bob Marley* instead of *The Wailers*).
- **When several files match** (compilations, duplicates), only one is marked: the right artist
  first, then the closest duration, then the best resolution.

The tolerance was tightened on false friends found in the real run. They are now tests in
[`tests/test_spotify_to_favorites.py`](../tests/test_spotify_to_favorites.py):

- `Sunny` (Booker T.) was matched inside *Mama's little sunny boy* by a jug band: a one-word title is
  never matched inside a longer one;
- `Intro`, `home`, `Mirage` by other artists, at a coincidentally equal duration: the duration rule
  needs a title of two words or more;
- `Hermit Part III` was matched to `Hermit part ii`: titles that differ only by a part number are
  different tracks;
- `the`, `and`, `orchestra`, `band`… no longer count as a shared artist word.

The price is a few real songs left aside: `Kaira 1970` (the player has `Kaira`), the Philip Glass
`Mishima / Closing` (the player has `Closing`). They are in the report as missing.

## A song-by-song review of the result

On 29 November 2026 the whole run (870 liked songs against the full catalogue, 79 894 tracks) was
reviewed by hand, song by song, to see what an attentive human would do differently:

- **Of the 468 songs left as missing, 229 are by artists who have no track at all on the disk.**
  Nothing to find there.
- For the 239 others, every track by the same artist was looked at, and every track of the same
  length to the second. **Five were really on the disk**, each missed for a reason now handled:
  - `Valley Of Jehosaphat - Version` was tagged `Valley of the jehosaphat / version`: a slash now
    separates noise the way a dash does;
  - `Cinque bambole - Versione coro` sat on a compilation as
    `Piero Umiliani - Cinque Bambole (Vers.Coro)`: a title of the form `Something - Title` is now
    also indexed under `Title`, and `versione` / `vers.` are noise;
  - `Hellé (Ballade)` is the track called `Ballade` of the film *Hellé*: a name in brackets is now
    tried as the title, with the artist;
  - `Kaira 1970` was tagged `Kaira`, and `Niamos - S2 Club Mix` was
    `Niamos ! Sezason 2 club mix - Andor OST cover…`: a one-word title that starts the other is
    accepted from the very same artist **at a similar length** (25 s). Without that length check
    the same rule took `Hermit Part III` for `Hermit` and a 3:28 `Nostalgia` for the 1:35
    `Nostalgia dell'isola`; both are now tests.
- **No wrong match was found among the 402 found songs.** Twenty-one differ in length from
  Spotify by more than 15 s; each is the same song in another version (a single edit, an album
  take, an instrumental). One is a real problem, on the disk and not in the matching: the file of
  `Vita segreta di una diciottenne 2` lasts 11 seconds.
- Still missed, knowingly: `Solos de guitare` by Sekou and Papa Diabaté is on the disk as
  `Solos de guitares avec Papa et Sekou Diabaté` by *Les Frères Diabaté*, same length to the
  second; the artists are only in the title. And another recording of the same piece (a Diego
  Ortiz *recercada* played by Jordi Savall instead of Piffaro) is not the same track, so it is
  left for you to decide.

In short: the matching was already close to what a careful reading gives (5 songs out of 468,
about 1 %), and it now finds those too.

## Traps

- **On a Mac, Homebrew's Python cannot reach the player** (`No route to host`) while `ping` and
  `curl` can: macOS asks each program for *Local Network* permission, and a Python started from a
  terminal may never have been granted it. The system Python, `/usr/bin/python3`, worked.
- **Favourites are per track, not per album.** The player has no playlist you can write over the
  API (`createPlayingListAndQuickPlay` only builds a temporary queue,
  [gotchas](16-gotchas.md)), so *Favourites* is the list.
- Reading the favourites back right after an interrupted harvest can time out: the player finishes
  the abandoned request first. Wait a minute.
