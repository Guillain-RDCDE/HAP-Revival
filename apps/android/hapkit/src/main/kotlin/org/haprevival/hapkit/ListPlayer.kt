package org.haprevival.hapkit

/** What [ListPlayer] started: the queue's id, its length, and where it started. */
data class PlayedList(val listId: Long, val count: Int, val startIndex: Int)

/**
 * Plays a whole list — an album, a playlist, any tracks — as the player's queue, so that
 * next and previous move inside it. Sony's app does it in two calls, confirmed on a
 * real HAP-Z1ES (research/notes/2026-12-02-album-queue-and-playlist-edit.md):
 *
 * 1. `createPlayingListAndQuickPlay` on the track to start with: it plays at once, in a
 *    new queue holding that one track, and answers the queue's id;
 * 2. `createPlaylist` with empty params and `data: playingListId=L&trackIds=…&positions=…`,
 *    every track of the list, the playing one included: the queue becomes the list.
 *
 * [HapClient] keeps at least half a second between the two.
 */
class ListPlayer(private val client: HapClient, private val library: HapLibrary) {
    /** Play [trackIds] as the queue, from [startIndex]. */
    suspend fun playTracks(trackIds: List<Long>, startIndex: Int = 0): PlayedList {
        require(trackIds.isNotEmpty()) { "nothing to play" }
        require(startIndex in trackIds.indices) { "start $startIndex outside 0..${trackIds.size - 1}" }
        val listId = client.quickPlay(trackIds[startIndex], startIndex, trackIds.size)
        client.fillPlayingList(listId, trackIds)
        return PlayedList(listId, trackIds.size, startIndex)
    }

    /**
     * An album's playable tracks in disc and track order: the player lists them in no
     * particular order, and may list some it cannot play.
     */
    suspend fun albumTrackIds(albumId: Long): List<Long> =
        library.albumTracks(albumId).items.filter { it.playable }.map { it.id }

    /** A playlist's tracks, in its own order. */
    suspend fun playlistTrackIds(playlistId: Long): List<Long> =
        library.playlistTracks(playlistId, priority = Priority.CONTROL).items.map { it.id }

    /** A whole album, from its first track or from [startTrackId]. */
    suspend fun playAlbum(albumId: Long, startTrackId: Long? = null): PlayedList {
        val ids = albumTrackIds(albumId)
        return playTracks(ids, startOf(ids, startTrackId))
    }

    /** A whole playlist (a user one, or an automatic one), from its first track or [startTrackId]. */
    suspend fun playPlaylist(playlistId: Long, startTrackId: Long? = null): PlayedList {
        val ids = playlistTrackIds(playlistId)
        return playTracks(ids, startOf(ids, startTrackId))
    }

    private fun startOf(ids: List<Long>, startTrackId: Long?): Int {
        if (startTrackId == null) return 0
        val i = ids.indexOf(startTrackId)
        require(i >= 0) { "track $startTrackId is not in this list" }
        return i
    }
}
