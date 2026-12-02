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
        val writer = PlaylistWriter(hap.client, hap.library, pauseMs = 20)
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
