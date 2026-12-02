package org.haprevival.hapkit

import kotlinx.coroutines.delay

/**
 * Playlist writes, paced the way the player can take them (docs/21-playlists-and-hap-list.md).
 *
 * - **One track per call.** Several in one `updatePlaylist` are accepted, bump the
 *   version, and add nothing.
 * - **A pause between two writes.** Sent back to back, the player took four tracks, then
 *   dropped the connection and restarted its services for about a minute. Sony's page
 *   waits 400 ms; we wait [pauseMs] (500 ms, like hap_playlists.py).
 * - **Resumable.** If the player drops out anyway, wait for it to answer again, read the
 *   playlist back, and go on from where the player actually is.
 */
class PlaylistWriter(
    private val client: HapClient,
    private val library: HapLibrary,
    private val pauseMs: Long = 500,
    private val comebackMs: Long = 300_000,
    private val pollMs: Long = 10_000,
    private val sleep: suspend (Long) -> Unit = { delay(it) },
    private val clock: () -> Long = System::currentTimeMillis,
) {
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
     * Append [trackIds] at the end of a playlist, one call each, paced.
     *
     * @return the playlist's version after the last write.
     */
    suspend fun append(
        playlistId: Long,
        trackIds: List<Long>,
        progress: (done: Int, total: Int) -> Unit = { _, _ -> },
    ): Int {
        if (playlistId < 0) throw HapPlaylistException("the player's automatic playlists cannot be edited")
        if (trackIds.isEmpty()) return currentVersion(playlistId)
        val original = trackIdsOf(playlistId)
        var version = currentVersion(playlistId)
        var done = 0
        var retried = false
        while (done < trackIds.size) {
            try {
                version = client.addToPlaylist(playlistId, version, trackIds[done], original.size + done)
            } catch (e: HapException) {
                // Usually the player dropping out mid-write. Wait for it, read back what it
                // really holds, and resume from there — once; twice in a row is a refusal.
                if (retried) throw HapPlaylistException("the player refused the playlist twice in a row: ${e.message}", e)
                retried = true
                waitUntilBack(playlistId)
                val have = trackIdsOf(playlistId)
                done = resumePoint(original, trackIds, have)
                version = currentVersion(playlistId)
                progress(done, trackIds.size)
                continue
            }
            retried = false
            done++
            progress(done, trackIds.size)
            if (done < trackIds.size) sleep(pauseMs)
        }
        return version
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
                library.playlist(playlistId) ?: throw HapPlaylistException("no playlist $playlistId on the player")
                return
            } catch (e: HapPlaylistException) {
                throw e
            } catch (e: HapException) {
                // still restarting
            }
        }
        throw HapPlaylistException("the player did not come back within ${comebackMs / 1000} s")
    }

    private suspend fun currentVersion(playlistId: Long): Int =
        library.playlist(playlistId)?.version ?: throw HapPlaylistException("no playlist $playlistId on the player")

    private suspend fun trackIdsOf(playlistId: Long): List<Long> =
        library.playlistTracks(playlistId, priority = Priority.CONTROL).items.map { it.id }
}
