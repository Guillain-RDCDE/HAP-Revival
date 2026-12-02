package org.haprevival.hapkit

import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import org.junit.AfterClass
import org.junit.Assume.assumeTrue
import org.junit.BeforeClass
import java.io.File
import java.net.ServerSocket
import java.net.Socket
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

/**
 * The client against `tools/mock_hap.py`, the repository's stand-in player, over real
 * HTTP. Unlike the fixture tests this exercises the actual contract end to end
 * (docs/16-gotchas.md, "the green-tests problem"). Skipped when Python is missing.
 */
class MockHapIntegrationTest {
    companion object {
        private var z1: Process? = null
        private var s1: Process? = null
        private var z1Port = 0
        private var s1Port = 0

        private fun freePort() = ServerSocket(0).use { it.localPort }

        private fun start(model: String): Pair<Process, Int>? {
            val root = System.getProperty("hap.repoRoot")?.let(::File) ?: return null
            val script = File(root, "tools/mock_hap.py")
            if (!script.isFile) return null
            val python = listOf("python3", "python").firstOrNull { exe ->
                runCatching { ProcessBuilder(exe, "--version").redirectErrorStream(true).start().waitFor() == 0 }.getOrDefault(false)
            } ?: return null
            val port = freePort()
            val p = ProcessBuilder(python, script.path, "--port", port.toString(), "--model", model)
                .directory(File(root, "tools")).redirectErrorStream(true).redirectOutput(ProcessBuilder.Redirect.DISCARD).start()
            val deadline = System.currentTimeMillis() + 15_000
            while (System.currentTimeMillis() < deadline) {
                if (runCatching { Socket("127.0.0.1", port).close() }.isSuccess) return p to port
                Thread.sleep(100)
            }
            p.destroy()
            return null
        }

        @BeforeClass
        @JvmStatic
        fun startMocks() {
            start("HAP-Z1ES")?.let { (p, port) -> z1 = p; z1Port = port }
            start("HAP-S1")?.let { (p, port) -> s1 = p; s1Port = port }
        }

        @AfterClass
        @JvmStatic
        fun stopMocks() {
            z1?.destroy(); s1?.destroy()
        }
    }

    private fun z1(): Hap {
        assumeTrue("python3 and tools/mock_hap.py are needed", z1 != null)
        return Hap(HapEndpoint("127.0.0.1", z1Port))
    }

    @Test
    fun `identity, now playing and transport controls`() = runBlocking {
        val hap = z1()
        assertEquals("HAP-Z1ES", hap.identify().model)
        assertEquals("active", hap.client.powerStatus())
        // Other tests leave the mock's queue as they please: start from a known one.
        hap.queue.playTracks(hap.library.tracks().items.map { it.id })
        val before = hap.client.nowPlaying()
        assertTrue(before.title.isNotEmpty())
        assertNotNull(before.format)
        val wasPlaying = before.isPlaying
        hap.client.togglePlayback()
        assertNotEquals(wasPlaying, hap.client.nowPlaying().isPlaying)
        hap.client.togglePlayback()
        hap.client.next()
        assertNotEquals(before.title, hap.client.nowPlaying().title)
        hap.client.previous()
        hap.client.seek(30.0)
        assertTrue(hap.client.nowPlaying().positionSec >= 29.0)
    }

    @Test
    fun `sound settings, sleep timer and the absent amplifier`() = runBlocking {
        val hap = z1()
        val dsee = hap.client.soundSettings().first { it.target == "dsee" }
        val other = dsee.choices.first { it != dsee.value }
        hap.client.setSound("dsee", other)
        assertEquals(other, hap.client.soundSettings().first { it.target == "dsee" }.value)
        hap.client.setSound("dsee", dsee.value)
        hap.client.setSleepTimer(1800)
        assertTrue(hap.client.sleepTimer().on)
        hap.client.setSleepTimer(null)
        assertTrue(!hap.client.sleepTimer().on)
        assertTrue(!hap.client.volume().hasAmp)
    }

    @Test
    fun `browse the library, play a track, mark it favourite`() = runBlocking {
        val hap = z1()
        val albums = hap.library.albums().items
        assertTrue(albums.isNotEmpty())
        val tracks = hap.library.albumTracks(albums.first().id).items
        assertTrue(tracks.isNotEmpty())
        val track = tracks.first()
        assertTrue(hap.library.artists().items.isNotEmpty())
        hap.client.playTrack(track.id)
        assertEquals(track.id, hap.client.nowPlaying().trackId)
        hap.client.setFavorite(track.id, "favorite")
        assertTrue(hap.library.favorites().items.any { it.id == track.id })
        hap.client.setFavorite(track.id, "normal")
        assertTrue(hap.library.favorites().items.none { it.id == track.id })
        assertEquals(track.id, hap.library.track(track.id)?.id)
    }

    @Test
    fun `create, fill, read back and delete a playlist`() = runBlocking {
        val hap = z1()
        val writer = hap.playlists
        val ids = hap.library.tracks().items.map { it.id }
        assertTrue(ids.size >= 2)
        val pid = writer.write("Android test", ids)
        assertEquals(ids, hap.library.playlistTracks(pid).items.map { it.id })
        assertEquals(ids.size, hap.library.playlist(pid)?.trackCount)
        writer.append(pid, ids.take(1))
        assertEquals(ids + ids.take(1), hap.library.playlistTracks(pid).items.map { it.id })
        writer.delete(pid)
        assertTrue(hap.library.playlists(refresh = true).items.none { it.id == pid })
    }

    @Test
    fun `a playlist plays as a queue, and its tracks can be removed and moved`() = runBlocking {
        val hap = z1()
        val ids = hap.library.tracks().items.map { it.id }
        assertTrue(ids.size >= 3)
        val pid = hap.playlists.write("Queue test", ids)
        try {
            val played = hap.queue.playPlaylist(pid, startTrackId = ids[1])
            assertEquals(PlayedList(played.listId, ids.size, 1), played)
            var np = hap.client.nowPlaying()
            assertEquals(ids[1], np.trackId)
            assertEquals(1 to ids.size, np.listIndex to np.listCount)
            hap.client.next()
            np = hap.client.nowPlaying()
            assertEquals(ids[2], np.trackId)
            assertEquals(2, np.listIndex)
            hap.client.previous()
            assertEquals(ids[1], hap.client.nowPlaying().trackId)

            val v0 = hap.library.playlist(pid)!!.version
            hap.playlists.move(pid, 0, ids.size - 1, expectedTrackId = ids[0])
            assertEquals(ids.drop(1) + ids[0], hap.library.playlistTracks(pid).items.map { it.id })
            hap.playlists.remove(pid, ids.size - 1, expectedTrackId = ids[0])
            assertEquals(ids.drop(1), hap.library.playlistTracks(pid).items.map { it.id })
            assertEquals(v0 + 2, hap.library.playlist(pid)!!.version)
            // A version that is out of date is refused by the player and changes nothing.
            assertTrue(runCatching { hap.client.editPlaylist(pid, v0, PlaylistEdits.remove(0)) }.exceptionOrNull() is HapPlaylistChangedException)
            assertEquals(ids.drop(1), hap.library.playlistTracks(pid).items.map { it.id })
        } finally {
            hap.playlists.delete(pid)
        }
    }

    @Test
    fun `an album plays as a queue in track order`() = runBlocking {
        val hap = z1()
        val album = hap.library.albums().items.first()
        val ids = hap.queue.albumTrackIds(album.id)
        val played = hap.queue.playAlbum(album.id)
        assertEquals(ids.size, played.count)
        val np = hap.client.nowPlaying()
        assertEquals(ids.first(), np.trackId)
        assertEquals(0 to ids.size, np.listIndex to np.listCount)
    }

    @Test
    fun `an S1 has volume and tone control`() = runBlocking {
        assumeTrue("python3 and tools/mock_hap.py are needed", s1 != null)
        val hap = Hap(HapEndpoint("127.0.0.1", s1Port))
        assertTrue(hap.client.volume().hasAmp)
        hap.client.setVolume(31)
        delay(10)
        assertEquals(31, hap.client.volume().volume)
        val tone = hap.client.soundSettings().first { it.target == "toneControlTreble" }
        assertTrue(tone.isRange)
        hap.client.setSound("toneControlTreble", "3")
        assertEquals("3", hap.client.soundSettings().first { it.target == "toneControlTreble" }.value)
    }
}
