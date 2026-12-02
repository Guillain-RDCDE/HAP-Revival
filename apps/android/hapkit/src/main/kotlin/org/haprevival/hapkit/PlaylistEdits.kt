package org.haprevival.hapkit

/**
 * The `data` strings of the queue and playlist writes, as Sony's app builds them
 * (research/notes/2026-12-02-album-queue-and-playlist-edit.md, docs/21-playlists-and-hap-list.md).
 *
 * Edit types (the app's `EditListInfo`): 0 insert at a position, 1 delete at a position,
 * 2 clear, 3 add after the playing track (queue only), 4 append. Positions count from 0.
 * One entry per type, id and position — except that ONE type 4 takes several ids:
 * a repeated type (`types=4,4`) is accepted and adds nothing.
 */
object PlaylistEdits {
    private fun positions(n: Int) = (0 until n).joinToString(",")

    /** Fill the queue `createPlayingListAndQuickPlay` answered, every track included. */
    fun fillQueue(listId: Long, trackIds: List<Long>): String {
        require(trackIds.isNotEmpty()) { "nothing to queue" }
        return "playingListId=$listId&trackIds=${trackIds.joinToString(",")}&positions=${positions(trackIds.size)}"
    }

    /** Remove the track at [position]; the position alone is enough. */
    fun remove(position: Int): String {
        require(position >= 0) { "position $position" }
        return "types=1&trackIds=-1&positions=$position"
    }

    /** Move [trackId] from [from] to [to] in one call: delete at [from], insert at [to]. */
    fun move(from: Int, to: Int, trackId: Long): String {
        require(from >= 0 && to >= 0) { "positions $from, $to" }
        return "types=1,0&trackIds=-1,$trackId&positions=$from,$to"
    }

    /** Append [trackIds] at the end, all under one type 4. */
    fun append(trackIds: List<Long>): String {
        require(trackIds.isNotEmpty()) { "nothing to append" }
        return "types=4&trackIds=${trackIds.joinToString(",")}&positions=${positions(trackIds.size)}"
    }
}
