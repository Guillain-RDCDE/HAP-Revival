package org.haprevival.hapkit

import kotlinx.coroutines.delay

/**
 * Playlist writes, the way the player can take them (docs/21-playlists-and-hap-list.md,
 * research/notes/2026-12-02-album-queue-and-playlist-edit.md).
 *
 * - **Several tracks in one call**, under ONE `types=4`. (A repeated type, `types=4,4`,
 *   is accepted and adds nothing: that is what made "one track per call" look necessary.)
 * - **A pause between two writes**: [HapClient] keeps half a second between them. Sent
 *   back to back, they make the player restart its services for about a minute.
 * - **Each edit checks first.** It reads the playlist's version and tracks, and refuses
 *   if the track is no longer where the caller saw it. A stale version answers
 *   `[1, "Any"]`, turned into [HapPlaylistChangedException]: read again, never resend.
 * - **Slow answers.** An edit takes 20 to 30 s to answer; the client waits up to 90 s.
 * - **Resumable appends.** If the player drops out anyway, wait for it to answer again,
 *   read the playlist back, and go on from where the player actually is.
 * - **User playlists only** (ids from 1): the automatic ones (-1..-4) are read-only.
 */
class PlaylistWriter(
    private val client: HapClient,
    private val library: HapLibrary,
    private val comebackMs: Long = 300_000,
    private val pollMs: Long = 10_000,
    private val sleep: suspend (Long) -> Unit = { delay(it) },
    private val clock: () -> Long = System::currentTimeMillis,
) {
    companion object {
        /** Tracks per append call. Ten went in at once on a real player; an album rarely has more than this. */
        const val APPEND_CHUNK = 100
    }

    /** A new, empty playlist. */
    suspend fun create(name: String): Long {
        require(name.isNotBlank()) { "a playlist needs a name" }
        return client.createPlaylist(name.trim())
    }

    suspend fun delete(playlistId: Long) = client.deletePlaylist(playlistId)

    /** Create [name] and fill it in order; [created] is told the id before any track goes in. */
    suspend fun write(
        name: String,
        trackIds: List<Long>,
        created: (Long) -> Unit = {},
        progress: (done: Int, total: Int) -> Unit = { _, _ -> },
    ): Long {
        val id = create(name)
        created(id)
        append(id, trackIds, progress)
        return id
    }

    /**
     * Append [trackIds] at the end of a playlist, up to [APPEND_CHUNK] per call.
     *
     * @return the playlist's version after the last write.
     */
    suspend fun append(
        playlistId: Long,
        trackIds: List<Long>,
        progress: (done: Int, total: Int) -> Unit = { _, _ -> },
    ): Int {
        refuseAutomatic(playlistId)
        if (trackIds.isEmpty()) return currentVersion(playlistId)
        val original = trackIdsOf(playlistId)
        var version = currentVersion(playlistId)
        var done = 0
        var retried = false
        while (done < trackIds.size) {
            val chunk = trackIds.subList(done, minOf(done + APPEND_CHUNK, trackIds.size))
            try {
                version = client.appendToPlaylist(playlistId, version, chunk)
            } catch (e: HapException) {
                // Usually the player dropping out mid-write, or a version that moved. Wait
                // for it if needed, read back what it really holds, and resume from there —
                // once; twice in a row is a refusal.
                if (retried) throw HapPlaylistException("the player refused the playlist twice in a row: ${e.message}", e)
                retried = true
                if (e !is HapPlaylistChangedException) waitUntilBack(playlistId)
                val have = trackIdsOf(playlistId)
                done = resumePoint(original, trackIds, have)
                version = currentVersion(playlistId)
                progress(done, trackIds.size)
                continue
            }
            retried = false
            done += chunk.size
            progress(done, trackIds.size)
        }
        return version
    }

    /**
     * Remove the track at [position] (0-based) from a user playlist.
     *
     * @param expectedTrackId the track the caller saw there; the edit is refused if the
     *   playlist moved under it.
     * @return the playlist's new version.
     */
    suspend fun remove(playlistId: Long, position: Int, expectedTrackId: Long?): Int {
        refuseAutomatic(playlistId)
        val version = currentVersion(playlistId)
        checked(playlistId, position, expectedTrackId)
        return client.editPlaylist(playlistId, version, PlaylistEdits.remove(position))
    }

    /**
     * Move the track at [from] to [to] (both 0-based; [to] is where it ends up), in one call.
     *
     * @return the playlist's new version.
     */
    suspend fun move(playlistId: Long, from: Int, to: Int, expectedTrackId: Long?): Int {
        refuseAutomatic(playlistId)
        val version = currentVersion(playlistId)
        val ids = checked(playlistId, from, expectedTrackId)
        if (to !in ids.indices) throw HapPlaylistChangedException("position $to is outside the playlist (${ids.size} tracks)")
        if (to == from) return version
        return client.editPlaylist(playlistId, version, PlaylistEdits.move(from, to, ids[from]))
    }

    /** The playlist as the player holds it now; refuses if [position] is not [expectedTrackId]. */
    private suspend fun checked(playlistId: Long, position: Int, expectedTrackId: Long?): List<Long> {
        val ids = trackIdsOf(playlistId)
        if (position !in ids.indices) throw HapPlaylistChangedException("position $position is outside the playlist (${ids.size} tracks)")
        if (expectedTrackId != null && ids[position] != expectedTrackId) {
            throw HapPlaylistChangedException("the playlist changed: that track is no longer at that position")
        }
        return ids
    }

    private fun refuseAutomatic(playlistId: Long) {
        if (playlistId < 1) throw HapPlaylistException("the player's automatic playlists cannot be edited")
    }

    /** How many of [ours] are already in [have], which must be [original] then a prefix of ours. */
    internal fun resumePoint(original: List<Long>, ours: List<Long>, have: List<Long>): Int {
        if (have.size < original.size || have.subList(0, original.size) != original) {
            throw HapPlaylistException("the playlist changed under us: it no longer starts with its old tracks")
        }
        val added = have.subList(original.size, have.size)
        if (added.size > ours.size || added != ours.subList(0, added.size)) {
            throw HapPlaylistException("the playlist holds tracks this list does not start with")
        }
        return added.size
    }

    private suspend fun waitUntilBack(playlistId: Long) {
        val deadline = clock() + comebackMs
        while (clock() < deadline) {
            sleep(pollMs)
            try {
                library.playlist(playlistId) ?: throw HapPlaylistException("no playlist $playlistId on the player", kind = HapErrorKind.NOT_FOUND)
                return
            } catch (e: HapPlaylistException) {
                throw e
            } catch (e: HapException) {
                // still restarting
            }
        }
        throw HapPlaylistException("the player did not come back within ${comebackMs / 1000} s", kind = HapErrorKind.TIMEOUT)
    }

    private suspend fun currentVersion(playlistId: Long): Int =
        library.playlist(playlistId)?.version ?: throw HapPlaylistException("no playlist $playlistId on the player", kind = HapErrorKind.NOT_FOUND)

    private suspend fun trackIdsOf(playlistId: Long): List<Long> =
        library.playlistTracks(playlistId, priority = Priority.CONTROL).items.map { it.id }
}
