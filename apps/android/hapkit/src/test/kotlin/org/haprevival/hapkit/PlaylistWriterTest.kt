package org.haprevival.hapkit

import kotlinx.coroutines.test.runTest
import org.haprevival.hapkit.FakeTransport.Companion.ok
import java.io.IOException
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertIs
import kotlin.test.assertTrue

/**
 * A fake player with playlists, following the rules measured on a real Z1ES on
 * 2026-12-02: the edit types of Sony's app, several ids under one type 4, a repeated
 * type adding nothing, and a stale `originalVersion` refused with `[1, "Any"]`.
 */
internal class FakePlaylistPlayer {
    val lists = mutableMapOf<Long, MutableList<Long>>()
    val versions = mutableMapOf<Long, Int>()
    var nextId = 1L
    var dropAfterWrites = -1
    var writes = 0

    /** Something else edits the playlist just before our next update reaches the player. */
    var bumpBeforeNextWrite: Long? = null

    private fun field(body: String, name: String) = Regex("\"$name\":\"([^\"]*)\"").find(body)?.groupValues?.get(1)

    private fun apply(list: MutableList<Long>, data: String) {
        val f = data.split('&').associate { it.substringBefore('=') to it.substringAfter('=') }
        val types = f["types"].orEmpty().split(',').filter { it.isNotEmpty() }
        val ids = (f["trackIds"] ?: f["ids"]).orEmpty().split(',').filter { it.isNotEmpty() }.map { it.toLong() }
        val pos = f["positions"].orEmpty().split(',').filter { it.isNotEmpty() }.map { it.toInt() }
        if (types.size == 1 && types[0] == "4") {
            list.addAll(ids)
            return
        }
        if (types.count { it == "3" || it == "4" } > 1) return
        types.forEachIndexed { i, t ->
            when (t) {
                "0" -> list.add(pos[i].coerceIn(0, list.size), ids[i])
                "1" -> if (pos[i] in list.indices) list.removeAt(pos[i])
                "2" -> list.clear()
                "4" -> list.add(ids[i])
            }
        }
    }

    val transport = FakeTransport().on({ true }) { r ->
        val body = r.bodyText
        when {
            r.method == "POST" && body.contains("\"createPlaylist\"") -> {
                assertEquals("", field(body, "data"), "createPlaylist carries an empty data string")
                val id = nextId++
                lists[id] = mutableListOf(); versions[id] = 0
                ok("""{"result":[{"uri":"database:list?id=$id&originalVersion=0"}],"id":1}""")
            }
            r.method == "POST" && body.contains("\"updatePlaylist\"") -> {
                writes++
                if (writes == dropAfterWrites) throw IOException("connection reset")
                val (id, version) = parseListUri(field(body, "uri")!!)
                bumpBeforeNextWrite?.let { other ->
                    lists.getValue(id).add(other)
                    versions[id] = versions.getValue(id) + 1
                    bumpBeforeNextWrite = null
                }
                if (version != versions[id]) {
                    ok("""{"error":[1,"Any"],"id":1}""")
                } else {
                    apply(lists.getValue(id), field(body, "data")!!)
                    versions[id] = versions.getValue(id) + 1
                    ok("""{"result":[{"uri":"database:list?id=$id&originalVersion=${versions[id]}"}],"id":1}""")
                }
            }
            r.method == "POST" && body.contains("\"deletePlaylist\"") -> {
                val (id, _) = parseListUri(field(body, "uri")!!)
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

    fun updates() = transport.requests.filter { it.bodyText.contains("\"updatePlaylist\"") }

    fun dataOf(r: HttpRequest) = field(r.bodyText, "data")!!
}

class PlaylistWriterTest {
    private fun writer(p: FakePlaylistPlayer): PlaylistWriter {
        val h = Hap(HapEndpoint("192.168.1.28"), p.transport)
        return PlaylistWriter(h.client, h.library, pollMs = 1, sleep = {})
    }

    @Test
    fun `an album goes in with one call and one type 4`() = runTest {
        val p = FakePlaylistPlayer()
        val id = writer(p).write("2024", listOf(11, 12, 13))
        assertEquals(listOf(11L, 12L, 13L), p.lists[id]?.toList())
        assertEquals(1, p.writes)
        assertEquals(listOf("types=4&trackIds=11,12,13&positions=0,1,2"), p.updates().map(p::dataOf))
        assertTrue(p.updates().all { it.headers["x-hap-device-id"] == null })
        assertTrue(p.updates().all { it.timeoutMs >= 90_000 })
    }

    @Test
    fun `appending to an existing playlist uses its current version`() = runTest {
        val p = FakePlaylistPlayer()
        val w = writer(p)
        val id = w.write("mix", listOf(1, 2))
        w.append(id, listOf(3))
        assertEquals(listOf(1L, 2L, 3L), p.lists[id]?.toList())
        assertTrue(p.updates().last().bodyText.contains("originalVersion=1"))
    }

    @Test
    fun `a long list goes in chunks`() = runTest {
        val p = FakePlaylistPlayer()
        val ids = (1L..250L).toList()
        val id = writer(p).write("big", ids)
        assertEquals(ids, p.lists[id]?.toList())
        assertEquals(3, p.writes)
    }

    @Test
    fun `a dropped connection is resumed from what the player holds`() = runTest {
        val p = FakePlaylistPlayer().apply { dropAfterWrites = 2 }
        val ids = (1L..150L).toList()
        val id = writer(p).write("mix", ids)
        assertEquals(ids, p.lists[id]?.toList())
    }

    @Test
    fun `automatic playlists cannot be edited or deleted`() = runTest {
        val w = writer(FakePlaylistPlayer())
        assertIs<HapPlaylistException>(runCatching { w.append(-1, listOf(1)) }.exceptionOrNull())
        assertIs<HapPlaylistException>(runCatching { w.delete(-2) }.exceptionOrNull())
        assertIs<HapPlaylistException>(runCatching { w.remove(-3, 0, null) }.exceptionOrNull())
        assertIs<HapPlaylistException>(runCatching { w.move(0, 0, 1, null) }.exceptionOrNull())
    }

    @Test
    fun `resume point refuses a playlist that changed under us`() {
        val w = writer(FakePlaylistPlayer())
        assertEquals(2, w.resumePoint(listOf(9), listOf(1, 2, 3), listOf(9, 1, 2)))
        assertTrue(runCatching { w.resumePoint(listOf(9), listOf(1, 2, 3), listOf(9, 2)) }.isFailure)
        assertTrue(runCatching { w.resumePoint(listOf(9), listOf(1, 2, 3), listOf(8, 1)) }.isFailure)
    }

    // ---------------------------------------------------------------- remove and move

    private suspend fun filled(w: PlaylistWriter): Long = w.write("edit", listOf(101, 102, 103, 104))

    @Test
    fun `remove sends the position alone, at the current version`() = runTest {
        val p = FakePlaylistPlayer()
        val w = writer(p)
        val id = filled(w)
        assertEquals(2, w.remove(id, 1, expectedTrackId = 102))
        assertEquals(listOf(101L, 103L, 104L), p.lists[id]?.toList())
        val last = p.updates().last()
        assertEquals("types=1&trackIds=-1&positions=1", p.dataOf(last))
        assertTrue(last.bodyText.contains("database:list?id=$id&originalVersion=1"))
    }

    @Test
    fun `move deletes and inserts in one call`() = runTest {
        val p = FakePlaylistPlayer()
        val w = writer(p)
        val id = filled(w)
        w.move(id, 0, 3, expectedTrackId = 101)
        assertEquals(listOf(102L, 103L, 104L, 101L), p.lists[id]?.toList())
        assertEquals("types=1,0&trackIds=-1,101&positions=0,3", p.dataOf(p.updates().last()))
        w.move(id, 3, 0, expectedTrackId = 101)
        assertEquals(listOf(101L, 102L, 103L, 104L), p.lists[id]?.toList())
    }

    @Test
    fun `a track no longer at its place is refused before anything is sent`() = runTest {
        val p = FakePlaylistPlayer()
        val w = writer(p)
        val id = filled(w)
        val before = p.writes
        assertFailsWith<HapPlaylistChangedException> { w.remove(id, 1, expectedTrackId = 999) }
        assertFailsWith<HapPlaylistChangedException> { w.move(id, 7, 0, expectedTrackId = null) }
        assertFailsWith<HapPlaylistChangedException> { w.move(id, 0, 9, expectedTrackId = 101) }
        assertEquals(before, p.writes)
        assertEquals(listOf(101L, 102L, 103L, 104L), p.lists[id]?.toList())
    }

    @Test
    fun `a stale version is reported, not retried`() = runTest {
        val p = FakePlaylistPlayer()
        val w = writer(p)
        val id = filled(w)
        p.bumpBeforeNextWrite = 555
        val before = p.updates().size
        assertFailsWith<HapPlaylistChangedException> { w.remove(id, 0, expectedTrackId = 101) }
        assertEquals(before + 1, p.updates().size, "exactly one updatePlaylist: no blind retry")
        assertEquals(listOf(101L, 102L, 103L, 104L, 555L), p.lists[id]?.toList())
    }
}
