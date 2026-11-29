# Playlists on the HAP, and HAP List

Sony's phone app could create and edit playlists on the player. The app is gone from the stores,
but the methods behind it are still on the player, and on 29 November 2026 we created, filled,
read back and deleted playlists on our reference HAP-Z1ES (firmware 19404R) with them.

This page is the recipe, then **HAP List**, the tool built on it.

## Where the recipe comes from

From the player itself. Its built-in web page, `HAP_app.html` (served on port 60100, kept with the
research material), creates, fills and deletes playlists. Sony's Android app had the same method
names (`createPlaylist`, `updatePlaylist`, `deletePlaylist`, see
[`research/notes/2026-05-25-apk-decompile-findings.md`](../research/notes/2026-05-25-apk-decompile-findings.md)),
but the exact payloads were only readable in that page.

## The calls

All three are JSON-RPC on `/sony/avContent`, version `1.0`. The unusual part is a top-level `data`
string **next to** `params`, holding form-encoded fields.

| Call | Payload | Answer |
|---|---|---|
| Create | `{"method":"createPlaylist","params":[{"name":"2024"}],"data":"","version":"1.0","id":1}` | `{"uri":"database:list?id=1&originalVersion=0"}` |
| Add one track | `{"method":"updatePlaylist","params":[{"uri":"database:list?id=1&originalVersion=V"}],"data":"types=4&ids=<track id>&positions=<n>",…}` | `{"uri":"database:list?id=1&originalVersion=V+1"}` |
| Delete | `{"method":"deletePlaylist","params":[{"uri":"database:list?id=1&originalVersion=0"}],…}` | `[]` |

Reading goes through the REST library API:

- `GET /sony/contentdb/v100/audio/playlists` lists them all with their `version`;
- `GET /sony/contentdb/v100/audio/playlists/<id>/tracks` lists a playlist's tracks.

What we measured:

- **User playlists are numbered from 1.** The player's four automatic lists are listed alongside
  with negative ids: `-1` Newly Added, `-2` Most Played, `-3` Least Played, `-4` Recently Played.
  An id freed by a deletion is given again to the next playlist.
- **The track id is the library's `trackid`**, the same one the REST API and favourites use.
- **One track per call.** Several in one call (`types=4,4&ids=a,b&positions=0,1`) are accepted and
  bump the version, **and add nothing**. Sony's page adds them one by one too.
- **Pace the writes.** Sent back to back, the player took four tracks, then dropped the connection
  and restarted its services: about a minute with no API at all, ports refused. Sony's page waits
  400 ms between two tracks. With a pause, 41 tracks went in a row at about one per second, then
  a whole 45-track playlist in two and a half minutes. Nothing else was lost: the 394 favourites
  were intact after the restart.

[`tools/hap_playlists.py`](../tools/hap_playlists.py) wraps all this: paced writes, and if the
player drops out anyway, it waits for it, reads the playlist back, and resumes where the player
actually is. The [mock player](../tools/mock_hap.py) reproduces the one-track-per-call behaviour,
so nobody "optimises" it back into a batch.

## HAP List

[`tools/hap_list.py`](../tools/hap_list.py) rebuilds your streaming lists on the HAP from the music
on its disk. It is independent from HAP Sync: you do not need one to use the other.

- `playlist`: a list becomes a real playlist on the player, same name, same order, minus the songs
  that are not on the disk.
- `favorites`: liked songs become the player's Favourites (the engine of
  [Your Spotify likes, as favourites](20-spotify-to-favourites.md)).

The matching is the same as for favourites: titles cleaned of `Remastered`, `Live`, `feat.`…,
artists found approximately, a duration check for tags that disagree. Nothing in it is specific to
Spotify: any service that exports title, artist and duration will do.

```text
python tools/hap_list.py <ip> playlist "2024.csv" --catalog hdd_browse.db           # dry run
python tools/hap_list.py <ip> playlist "2024.csv" --catalog hdd_browse.db --apply   # write
python tools/hap_list.py <ip> favorites liked.csv --catalog hdd_browse.db --apply
```

- **Nothing is written without `--apply`.**
- **Every run writes a checklist of the songs that are not on the disk**, by artist, in
  `~/.hap-revival/hap-list-<name>-missing.md`, plus a CSV of every decision.
- **A playlist HAP List made is replaced on the next run** under the same name. HAP List records
  each playlist as soon as it is created, so even one left half-filled by a failure is replaced.
- **A playlist of yours with the same name is left alone**, unless you pass `--replace` (or choose
  another name with `--name`).

First real run, 29 November 2026: a 102-song Spotify playlist, *2024*, became a 45-track playlist
on the player, read back in the same order. The 57 others are not on the disk.

## The window

`HapList.exe` (built next to `HapSync.exe`), or `python tools/hap_list_gui.py` from the sources.
HAP Sync opens it from its **Help** menu; it does not need HAP Sync to run.

One window, top to bottom:

1. **Player**: its address, taken from HAP Sync's settings when there are some, or *Find the player*.
2. **Your list**: the file exported from your streaming service (the hint links to Exportify).
3. **Rebuild it as**: *Favourites*, or *Playlist named …* (the file name by default), with the
   choice to replace a playlist of yours that has the same name.
4. **The player's catalogue**: the last reading of the player (its age is shown; *Read it now*
   takes about an hour and a half), or a copy of `hdd_browse.db`, instant.
5. **Analyse** writes nothing to the player: every song of the list appears in the table, green
   when found, amber when likely, red when missing, sortable by any column. **Missing songs…**
   opens the checklist.
6. **Apply to the player** asks for confirmation, then writes, with a progress bar.

The window speaks the same six languages as HAP Sync. Its settings are kept in `hap_list.json`
next to the program.

## Not done yet

- Albums: a liked album found on the disk as a whole.
