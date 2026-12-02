package org.haprevival.hapkit

import kotlinx.coroutines.test.runTest
import org.haprevival.hapkit.FakeTransport.Companion.fixture
import org.haprevival.hapkit.FakeTransport.Companion.ok
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

class LibraryTest {
    private val endpoint = HapEndpoint("192.168.1.28")

    @Test
    fun `album tracks come back in disc and track order`() = runTest {
        val lib = HapLibrary(endpoint, FakeTransport().onGet("/audio/albums/15326/tracks", fixture("album_tracks_unordered.json")), HapGate())
        val page = lib.albumTracks(15326)
        assertEquals(listOf(1, 3, 6), page.items.map { it.trackNumber })
        val first = page.items.first()
        assertEquals("Ensemble Égal", first.artist)
        assertEquals("A0003BDE", first.coverId)
        assertEquals("DSD64", page.items[1].format?.label)
        assertTrue(page.items[2].isFavorite)
        assertFalse(page.hasMore)
    }

    @Test
    fun `paging follows next and collections use their plural key`() {
        val page = HapLibrary.unpack(parseJson(fixture("artists_mock_page.json")).asObject()!!)
        assertEquals(2, page.items.size)
        assertEquals(3, page.total)
        assertTrue(page.hasMore)
        val albums = HapLibrary.unpack(parseJson(fixture("albums_mock.json")).asObject()!!).map(Album::from)
        assertTrue(albums.items.all { it.coverId != null && it.name.isNotEmpty() })
    }

    @Test
    fun `a single genre answers a singular key and an unknown id answers empty`() {
        assertEquals(1, HapLibrary.unpack(parseJson(fixture("genre_single_mock.json")).asObject()!!).items.size)
        assertEquals(0, HapLibrary.unpack(parseJson("{}").asObject()!!).items.size)
    }

    @Test
    fun `playlists list the automatic ones with negative ids`() = runTest {
        val lib = HapLibrary(endpoint, FakeTransport().onGet("/audio/playlists", fixture("playlists_real.json")), HapGate())
        val all = lib.playlists().items
        assertEquals(listOf(-1L, -2L, -3L, -4L, 1L), all.map { it.id })
        assertTrue(all.take(4).all { it.automatic })
        assertEquals(45, all.last().version)
    }

    @Test
    fun `root listings are cached and drill-down is not`() = runTest {
        val t = FakeTransport()
            .onGet("/audio/albums?", fixture("albums_mock.json"))
            .onGet("/audio/albums/15326/tracks", fixture("album_tracks_unordered.json"))
        var clock = 0L
        val lib = HapLibrary(endpoint, t, HapGate()) { clock }
        lib.albums(); lib.albums()
        assertEquals(1, t.requests.size)
        clock += HapLibrary.ROOT_CACHE_TTL_MS + 1
        lib.albums()
        assertEquals(2, t.requests.size)
        lib.albumTracks(15326); lib.albumTracks(15326)
        assertEquals(4, t.requests.size)
    }

    @Test
    fun `a limit above the device ceiling is refused before asking`() = runTest {
        val t = FakeTransport()
        val e = runCatching { HapLibrary(endpoint, t, HapGate()).fetch("audio/tracks", 0, 10_000) }.exceptionOrNull()
        assertTrue(e is HapLibraryException)
        assertTrue(t.requests.isEmpty())
    }

    @Test
    fun `library GETs carry no content type and no client id`() = runTest {
        val t = FakeTransport().onGet("/services/favorite/tracks", """{"tracks":[],"paging":{"total":0,"next":""}}""")
        HapLibrary(endpoint, t, HapGate()).favorites()
        val r = t.requests.single()
        assertEquals("http://192.168.1.28:60200/sony/contentdb/v100/services/favorite/tracks?offset=0&limit=500", r.url)
        assertNull(r.headers["Content-Type"])
        assertNull(r.headers["x-hap-device-id"])
    }

    @Test
    fun `scoped playlist lookup falls back to the listing`() = runTest {
        val t = FakeTransport()
            .onGet("/audio/playlists", fixture("playlists_real.json"))
            .on({ it.url.contains("/audio/playlists/1") && !it.url.contains("tracks") }) { ok("""{"error_code":404}""", 404) }
        val p = HapLibrary(endpoint, t, HapGate()).playlist(1)
        assertEquals(45, p?.version)
    }

    @Test
    fun `harvest walks every page and retries a slow one with a doubled deadline`() = runTest {
        var calls = 0
        val t = FakeTransport().on({ it.url.contains("/audio/albums") }) { r ->
            calls++
            if (calls == 2) throw java.io.IOException("timeout")
            val offset = Regex("offset=(\\d+)").find(r.url)!!.groupValues[1].toInt()
            val next = if (offset == 0) "\"http://x/next\"" else "\"\""
            ok("""{"albums":[{"albumid":${offset + 1},"name":"A$offset"}],"paging":{"offset":$offset,"total":2,"next":$next}}""")
        }
        val progress = mutableListOf<Triple<Int, Int, Int>>()
        val items = HapLibrary(endpoint, t, HapGate()).harvest("audio/albums", { a, b, c -> progress += Triple(a, b, c) }, baseTimeoutMs = 1000, retryPauseMs = 1)
        assertEquals(2, items.size)
        assertEquals(listOf(1000, 1000, 2000), t.requests.map { it.timeoutMs })
        assertTrue(progress.any { it.third == 2 })
    }
}
