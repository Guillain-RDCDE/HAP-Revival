package org.haprevival.hapkit

import kotlinx.coroutines.test.runTest
import org.haprevival.hapkit.FakeTransport.Companion.ok
import java.io.IOException
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** A fake player with playlists, implementing the measured rules (one track per call). */
private class FakePlaylistPlayer {
    val lists = mutableMapOf<Long, MutableList<Long>>()
    val versions = mutableMapOf<Long, Int>()
    var nextId = 1L
    var dropAfterWrites = -1
    var writes = 0
    val addSleeps = mutableListOf<Long>()

    val transport = FakeTransport().on({ true }) { r ->
        val body = r.bodyText
        when {
            r.method == "POST" && body.contains("\"createPlaylist\"") -> {
                assertTrue(body.contains("\"data\":\"\""), "createPlaylist carries an empty data string")
                val id = nextId++
                lists[id] = mutableListOf(); versions[id] = 0
                ok("""{"result":[{"uri":"database:list?id=$id&originalVersion=0"}],"id":1}""")
            }
            r.method == "POST" && body.contains("\"updatePlaylist\"") -> {
                writes++
                if (writes == dropAfterWrites) throw IOException("connection reset")
                val (id, _) = parseListUri(Regex("\"uri\":\"([^\"]+)\"").find(body)!!.groupValues[1])
                val data = Regex("\"data\":\"([^\"]+)\"").find(body)!!.groupValues[1]
                val f = data.split('&').associate { it.substringBefore('=') to it.substringAfter('=') }
                val ids = f.getValue("ids").split(',')
                if (ids.size == 1) lists.getValue(id).add(f.getValue("positions").toInt(), ids[0].toLong())
                versions[id] = versions.getValue(id) + 1
                ok("""{"result":[{"uri":"database:list?id=$id&originalVersion=${versions[id]}"}],"id":1}""")
            }
            r.method == "POST" && body.contains("\"deletePlaylist\"") -> {
                val (id, _) = parseListUri(Regex("\"uri\":\"([^\"]+)\"").find(body)!!.groupValues[1])
                lists.remove(id)
                ok("""{"result":[],"id":1}""")
            }
            r.url.contains("/tracks") -> {
                val id = Regex("playlists/(-?\\d+)/tracks").find(r.url)!!.groupValues[1].toLong()
                val rows = lists[id].orEmpty().joinToString(",") { """{"trackid":$it,"name":"t$it"}""" }
                ok("""{"tracks":[$rows],"paging":{"total":${lists[id].orEmpty().size},"next":""}}""")
            }
            r.url.contains("/audio/playlists/") -> {
                val id = Regex("playlists/(-?\\d+)").find(r.url)!!.groupValues[1].toLong()
                if (id !in lists) ok("{}") else ok("""{"playlists":[{"playlistid":$id,"name":"p","number_of_tracks":${lists[id]!!.size},"version":${versions[id]}}]}""")
            }
            else -> throw IOException("unexpected ${r.url}")
        }
    }
}

class PlaylistWriterTest {
    private fun writer(p: FakePlaylistPlayer): PlaylistWriter {
        val hap = Hap(HapEndpoint("192.168.1.28"), p.transport)
        return PlaylistWriter(hap.client, hap.library, pauseMs = 500, pollMs = 1, sleep = { p.addSleeps += it })
    }

    @Test
    fun `tracks go in one per call, paced, in order`() = runTest {
        val p = FakePlaylistPlayer()
        val id = writer(p).write("2024", listOf(11, 12, 13))
        assertEquals(listOf(11L, 12L, 13L), p.lists[id]?.toList())
        assertEquals(3, p.writes)
        assertEquals(listOf(500L, 500L), p.addSleeps)
        val updates = p.transport.requests.filter { it.bodyText.contains("updatePlaylist") }
        assertEquals(listOf("types=4&ids=11&positions=0", "types=4&ids=12&positions=1", "types=4&ids=13&positions=2"),
            updates.map { Regex("\"data\":\"([^\"]+)\"").find(it.bodyText)!!.groupValues[1] })
        assertTrue(updates.all { it.headers["x-hap-device-id"] == null })
    }

    @Test
    fun `appending to an existing playlist starts after its tracks with its version`() = runTest {
        val p = FakePlaylistPlayer()
        val w = writer(p)
        val id = w.write("mix", listOf(1, 2))
        w.append(id, listOf(3))
        assertEquals(listOf(1L, 2L, 3L), p.lists[id]?.toList())
        assertTrue(p.transport.requests.last { it.bodyText.contains("updatePlaylist") }.bodyText.contains("originalVersion=2"))
    }

    @Test
    fun `a dropped connection is resumed from what the player holds`() = runTest {
        val p = FakePlaylistPlayer().apply { dropAfterWrites = 3 }
        val id = writer(p).write("mix", listOf(1, 2, 3, 4, 5))
        assertEquals(listOf(1L, 2L, 3L, 4L, 5L), p.lists[id]?.toList())
    }

    @Test
    fun `automatic playlists cannot be edited or deleted`() = runTest {
        val w = writer(FakePlaylistPlayer())
        assertTrue(runCatching { w.append(-1, listOf(1)) }.exceptionOrNull() is HapPlaylistException)
        assertTrue(runCatching { w.delete(-2) }.exceptionOrNull() is HapPlaylistException)
    }

    @Test
    fun `resume point refuses a playlist that changed under us`() {
        val w = writer(FakePlaylistPlayer())
        assertEquals(2, w.resumePoint(listOf(9), listOf(1, 2, 3), listOf(9, 1, 2)))
        assertTrue(runCatching { w.resumePoint(listOf(9), listOf(1, 2, 3), listOf(9, 2)) }.isFailure)
        assertTrue(runCatching { w.resumePoint(listOf(9), listOf(1, 2, 3), listOf(8, 1)) }.isFailure)
    }
}
