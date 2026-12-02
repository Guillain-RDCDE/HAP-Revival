package org.haprevival.hapkit

import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.haprevival.hapkit.FakeTransport.Companion.fixture
import org.haprevival.hapkit.FakeTransport.Companion.ok
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

/**
 * Playing a whole list as the queue, and the `data` strings of the writes
 * (research/notes/2026-12-02-album-queue-and-playlist-edit.md).
 */
class ListPlayerTest {
    private val sleeps = mutableListOf<Long>()
    private var now = 1_000_000L

    private lateinit var pacedClient: HapClient
    private lateinit var pacedLibrary: HapLibrary

    /** A client and library on [t] whose half-second pacing is recorded instead of waited. */
    private fun hap(t: FakeTransport) {
        val endpoint = HapEndpoint("192.168.1.28")
        val gate = HapGate()
        pacedClient = HapClient(endpoint, t, gate, sleep = { sleeps += it; now += it }, clock = { now })
        pacedLibrary = HapLibrary(endpoint, t, gate)
    }

    private fun player(t: FakeTransport): ListPlayer {
        hap(t)
        return ListPlayer(pacedClient, pacedLibrary)
    }

    private fun body(r: HttpRequest): JsonObject = parseJson(r.bodyText) as JsonObject

    private fun queueTransport(queueUri: String = "audio:playinglist?id=70") = FakeTransport()
        .onRpc("createPlayingListAndQuickPlay", """{"result":[{"playbackControlMode":"track","uri":"$queueUri"}],"id":1}""")
        .onRpc("createPlaylist", """{"result":[{}],"id":1}""")

    // ---------------------------------------------------------------- the envelope

    @Test
    fun `data goes at the top level next to params, and only when given`() = runTest {
        val t = FakeTransport().onRpc("updatePlaylist", """{"result":[{"uri":"database:list?id=1&originalVersion=1"}],"id":1}""")
            .onRpc("getPlayingContentInfo", fixture("now_playing_mock.json"))
        val hap = Hap(HapEndpoint("192.168.1.28"), t)
        hap.client.call("avContent", "updatePlaylist", "1.0", listOf(mapOf("uri" to "database:list?id=1&originalVersion=0")), data = "types=1&trackIds=-1&positions=0")
        val withData = body(t.requests.last())
        assertEquals(JsonPrimitive("types=1&trackIds=-1&positions=0"), withData["data"])
        assertTrue(withData["params"] is JsonArray)
        assertEquals(setOf("method", "id", "params", "data", "version"), withData.keys)
        hap.client.nowPlaying()
        assertNull(body(t.requests.last())["data"])
    }

    // ---------------------------------------------------------------- playing a list

    @Test
    fun `a list plays in two calls, half a second apart`() = runTest {
        val t = queueTransport()
        val played = player(t).playTracks(listOf(217339, 217340, 217341), startIndex = 1)
        assertEquals(PlayedList(70, 3, 1), played)
        assertEquals(2, t.requests.size)

        val quick = body(t.requests[0])
        assertEquals(JsonPrimitive("createPlayingListAndQuickPlay"), quick["method"])
        val p = (quick["params"] as JsonArray)[0] as JsonObject
        assertEquals("audio:track?id=217340", p.str("uri"))
        assertEquals(1, p.int("listIndex"))
        assertEquals(3, p.int("listCount"))
        assertEquals("track", p.str("playbackControlMode"))
        assertNull(quick["data"])

        val fill = body(t.requests[1])
        assertEquals(JsonPrimitive("createPlaylist"), fill["method"])
        assertEquals(JsonArray(emptyList()), fill["params"])
        assertEquals("playingListId=70&trackIds=217339,217340,217341&positions=0,1,2", fill.str("data"))
        assertEquals("1.0", fill.str("version"))

        assertEquals(listOf(HapClient.WRITE_GAP_MS), sleeps)
        assertTrue(t.requests.all { it.timeoutMs >= 90_000 })
        assertTrue(t.requests.all { it.headers["x-hap-device-id"] == null })
    }

    @Test
    fun `no queue in the answer stops before the fill`() = runTest {
        for (uri in listOf("audio:playinglist?id=0", "")) {
            val t = queueTransport(uri)
            assertFailsWith<HapException> { player(t).playTracks(listOf(1, 2)) }
            assertEquals(1, t.requests.size)
        }
    }

    @Test
    fun `an empty list or a start outside it is refused before anything is sent`() = runTest {
        val t = queueTransport()
        val lp = player(t)
        assertFailsWith<IllegalArgumentException> { lp.playTracks(emptyList()) }
        assertFailsWith<IllegalArgumentException> { lp.playTracks(listOf(1, 2), startIndex = 2) }
        assertTrue(t.requests.isEmpty())
    }

    @Test
    fun `an album is queued in disc and track order, without unplayable tracks`() = runTest {
        // The player's own order: tracks 1, 6, 3 of disc 1, then disc 2 track 1 listed first.
        val rows = listOf(
            """{"trackid":21,"name":"d2t1","disk_number":2,"track_number":1,"playable":"true"}""",
            """{"trackid":11,"name":"d1t1","disk_number":1,"track_number":1,"playable":"true"}""",
            """{"trackid":16,"name":"d1t6","disk_number":1,"track_number":6,"playable":"true"}""",
            """{"trackid":15,"name":"d1t5","disk_number":1,"track_number":5,"playable":"false"}""",
            """{"trackid":13,"name":"d1t3","track_number":3,"playable":"true"}""",
        )
        val t = queueTransport().onGet("/audio/albums/9/tracks", """{"tracks":[${rows.joinToString(",")}],"paging":{"total":5,"next":""}}""")
        val lp = player(t)
        assertEquals(listOf(11L, 13L, 16L, 21L), lp.albumTrackIds(9))
        lp.playAlbum(9, startTrackId = 16)
        val get = t.requests.first { it.method == "GET" }
        assertTrue(get.url.endsWith("/audio/albums/9/tracks?offset=0&limit=1000"), get.url)
        val fill = body(t.requests.last())
        assertEquals("playingListId=70&trackIds=11,13,16,21&positions=0,1,2,3", fill.str("data"))
        val quick = (body(t.requests.first { it.bodyText.contains("QuickPlay") })["params"] as JsonArray)[0] as JsonObject
        assertEquals("audio:track?id=16", quick.str("uri"))
        assertEquals(2, quick.int("listIndex"))
        assertFailsWith<IllegalArgumentException> { lp.playAlbum(9, startTrackId = 15) }
    }

    @Test
    fun `the real player's unordered album comes out in track order`() = runTest {
        val t = queueTransport().onGet("/audio/albums/15326/tracks", fixture("album_tracks_unordered.json"))
        assertEquals(listOf(213745L, 213748L, 213750L), player(t).albumTrackIds(15326))
    }

    @Test
    fun `a playlist is queued in its own order`() = runTest {
        val t = queueTransport().onGet(
            "/audio/playlists/4/tracks",
            """{"tracks":[{"trackid":30,"track_number":9},{"trackid":10,"track_number":1},{"trackid":20,"track_number":5}],"paging":{"total":3,"next":""}}""",
        )
        player(t).playPlaylist(4)
        assertEquals("playingListId=70&trackIds=30,10,20&positions=0,1,2", body(t.requests.last()).str("data"))
    }

    // ---------------------------------------------------------------- the edit strings

    @Test
    fun `edit data strings are Sony's`() {
        assertEquals("types=1&trackIds=-1&positions=4", PlaylistEdits.remove(4))
        assertEquals("types=1,0&trackIds=-1,217339&positions=0,2", PlaylistEdits.move(0, 2, 217339))
        assertEquals("types=4&trackIds=217344,217345,217346&positions=0,1,2", PlaylistEdits.append(listOf(217344, 217345, 217346)))
        assertFalse(PlaylistEdits.append(listOf(1, 2)).contains("4,4"), "never repeat a type")
        assertEquals("playingListId=70&trackIds=5,6&positions=0,1", PlaylistEdits.fillQueue(70, listOf(5, 6)))
        assertFailsWith<IllegalArgumentException> { PlaylistEdits.append(emptyList()) }
        assertFailsWith<IllegalArgumentException> { PlaylistEdits.remove(-1) }
    }

    @Test
    fun `the client refuses to edit playlist ids below 1`() = runTest {
        val t = FakeTransport()
        val hap = Hap(HapEndpoint("192.168.1.28"), t)
        for (id in listOf(0L, -1L, -4L)) {
            assertFailsWith<HapPlaylistException> { hap.client.editPlaylist(id, 0, PlaylistEdits.remove(0)) }
        }
        assertTrue(t.requests.isEmpty())
    }

    @Test
    fun `a stale version answers a changed-playlist error`() = runTest {
        val t = FakeTransport().onRpc("updatePlaylist", """{"error":[1,"Any"],"id":1}""")
        hap(t)
        assertFailsWith<HapPlaylistChangedException> { pacedClient.editPlaylist(2, 0, PlaylistEdits.remove(0)) }
        assertEquals(1, t.requests.size)
    }

    @Test
    fun `two writes in a row are spaced by half a second`() = runTest {
        val t = FakeTransport().onRpc("updatePlaylist", """{"result":[{"uri":"database:list?id=2&originalVersion=1"}],"id":1}""")
        hap(t)
        pacedClient.editPlaylist(2, 0, PlaylistEdits.remove(0))
        assertTrue(sleeps.isEmpty())
        now += 200
        pacedClient.editPlaylist(2, 1, PlaylistEdits.remove(0))
        assertEquals(listOf(300L), sleeps)
    }
}
