# Playlists on the HAP, and HAP List

Sony's phone app could create and edit playlists on the player. The app is gone from the stores,
but the methods behind it are still on the player, and on 29 November 2026 we created, filled,
read back and deleted playlists on our reference HAP-Z1ES (firmware 19404R) with them.

This page is the recipe, then **HAP List**, the tool built on it.

## Where the recipe comes from

From the player itself, then from Sony's app. Its built-in web page, `HAP_app.html` (served on
port 60100, kept with the research material), creates, fills and deletes playlists. Sony's
Android app has the same methods, and on 2 December 2026 its payloads were read in the
decompiled app and replayed on the player: removing, moving and rewriting, see
[`research/notes/2026-12-02-album-queue-and-playlist-edit.md`](../research/notes/2026-12-02-album-queue-and-playlist-edit.md).

## The calls

All three are JSON-RPC on `/sony/avContent`, version `1.0`. The unusual part is a top-level `data`
string **next to** `params`, holding form-encoded fields.

| Call | Payload | Answer |
|---|---|---|
| Create | `{"method":"createPlaylist","params":[{"name":"2024"}],"data":"","version":"1.0","id":1}` | `{"uri":"database:list?id=1&originalVersion=0"}` |
| Create, filled | same, `"data":"trackIds=a,b,c&positions=0,1,2"` | the same, the tracks in |
| Edit | `{"method":"updatePlaylist","params":[{"uri":"database:list?id=1&originalVersion=V"}],"data":"types=…&trackIds=…&positions=…",…}` | `{"uri":"database:list?id=1&originalVersion=V+1"}` |
| Rename | `updatePlaylist`, `params:[{"uri":…,"name":"new name"}]`, no `data` | (not tried) |
| Delete | `{"method":"deletePlaylist","params":[{"uri":"database:list?id=1"}],…}` | `[]` |

The edit types are Sony's (`EditListInfo` in the app); one entry per type, id and position, the
entries applied in order. Positions count from 0.

| Edit | `data` |
|---|---|
| Append tracks | `types=4&trackIds=a,b,c&positions=0,1,2` (one `4` for all of them) |
| Insert at a position | `types=0&trackIds=a&positions=P` |
| Remove the track at P | `types=1&trackIds=-1&positions=P` (the id may be the track's or `-1`) |
| Move from P to Q | `types=1,0&trackIds=-1,<that track>&positions=P,Q` |
| Rewrite in a new order | `types=2,0,0,0&trackIds=-1,a,b,c&positions=-1,0,1,2` (2 clears) |

`ids` is accepted in place of `trackIds` (the player's page uses it). **`originalVersion` must be
the current version**: a stale one answers `[1, "Any"]` and changes nothing, which protects an
edit made from an out-of-date screen.

The **play queue** takes the same edits on `audio:list?id=L&originalVersion=V`, with `L` from
`playlistUri` (`audio:playinglist?id=L`) and `V` from `playlistModifiedVersion` in
`getPlayingContentInfo`; type 3 adds after the playing track. And any playlist plays as the
queue with the two calls in [`03-network-api.md`](03-network-api.md#uri-schemes-observed).

Reading goes through the REST library API:

- `GET /sony/contentdb/v100/audio/playlists` lists them all with their `version`;
- `GET /sony/contentdb/v100/audio/playlists/<id>/tracks` lists a playlist's tracks.

What we measured:

- **User playlists are numbered from 1.** The player's four automatic lists are listed alongside
  with negative ids: `-1` Newly Added, `-2` Most Played, `-3` Least Played, `-4` Recently Played.
  An id freed by a deletion is given again to the next playlist.
- **The track id is the library's `trackid`**, the same one the REST API and favourites use.
- **Never repeat the type.** `types=4,4&ids=a,b&positions=0,1` is accepted and bumps the
  version, **and adds nothing** (29 November). One `types=4` with several ids adds them all
  (2 December), as does a create with `trackIds`. Sony's page adds them one by one.
- **Pace the writes.** Sent back to back, the player took four tracks, then dropped the connection
  and restarted its services: about a minute with no API at all, ports refused. Sony's page waits
  400 ms between two tracks. With a pause, 41 tracks went in a row at about one per second, then
  a whole 45-track playlist in two and a half minutes. Nothing else was lost: the 394 favourites
  were intact after the restart.

- **Edits are slow to answer**: 20 to 26 seconds each on 2 December, against under a second for
  the queue. Keep the HTTP timeout long.

[`tools/hap_playlists.py`](../tools/hap_playlists.py) wraps the writing: paced, one track per
call, and if the player drops out anyway, it waits for it, reads the playlist back, and resumes
where the player actually is. [`tools/hap_client.py`](../tools/hap_client.py) has
`remove_from_playlist` and `move_in_playlist`, which check that the track is still where the
caller saw it; the web UI's playlist view uses them. The [mock player](../tools/mock_hap.py)
reproduces the repeated-type trap, so nobody "optimises" into it.

## HAP List

[`tools/hap_list.py`](../tools/hap_list.py) rebuilds your streaming lists on the HAP from the music
on its disk. It is the engine of HAP Manager's **Spotify** tab, and works on its own.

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

The **Spotify** tab of HAP Manager (`HAPManager.exe`, `HAP Manager.app`, or
`python tools/hap_manager.py` from the sources). It was a separate program, HAP List, until
December 2026; its settings move into HAP Manager's by themselves.

Top to bottom:

1. **Player**: the address set on the Player tab (*Change…* takes you there).
2. **Your list**: *Get a list from Spotify (Exportify)* opens Exportify in your browser and watches
   your Downloads folder: export a playlist there and the tab picks the CSV up by itself. Spotify no
   longer opens its API to new apps, so this is the way in. *Choose…* opens any exported file, and a
   CSV dropped on the program's icon opens here too.
3. **Rebuild it as**: *Favourites*, or *Playlist named …* (the file name by default), with the
   choice to replace a playlist of yours that has the same name.
4. **The player's catalogue**: the last reading of the player (its age is shown; *Read it now*
   takes about an hour and a half), or a copy of `hdd_browse.db`, instant.
5. **Analyse** writes nothing to the player: every song of the list appears in the table, green
   when found, amber when likely, red when missing, sortable by any column. **Missing songs…**
   opens the checklist.
6. **Apply to the player** asks for confirmation, then writes, with a progress bar.

The window speaks the same seven languages as HAP Sync. Its settings are kept in `hap_list.json`
next to the program.

## Not done yet

- Albums: a liked album found on the disk as a whole.
