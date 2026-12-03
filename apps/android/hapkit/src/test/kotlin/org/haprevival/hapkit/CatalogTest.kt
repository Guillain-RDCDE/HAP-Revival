package org.haprevival.hapkit

import java.io.StringReader
import java.io.StringWriter
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

class CatalogTest {
    private val catalog = Catalog(
        host = "192.168.1.28",
        savedAtMillis = 1_700_000_000_000,
        albums = listOf(
            Album(1, "Symphony No. 9 \"From the New World\"", "Antonín Dvořák", 4, 2500, "1990", "A0000001"),
            Album(2, "Kind of Blue", "Miles Davis", 5, 2700, "1959", null),
            Album(3, "Dvorak for Children", "Various", 10, 1800, "2001", "A0000003"),
        ),
        artists = listOf(Artist(1, "Antonín Dvořák", 40), Artist(2, "Miles Davis", 12)),
        playlists = listOf(Playlist(-1, "Newly Added", 100, 0), Playlist(1, "Dinner", 12, 12)),
        tracks = listOf(Track(10, "So What", 562, 1, 1, 2, "Miles Davis", 2, "Kind of Blue", null, AudioFormat("dsd", 2_822_400, 1, 5_644_800), "favorite", 3)),
        tracksIndexedAtMillis = 1_700_000_100_000,
    )

    @Test
    fun `search ignores case and accents and ranks prefixes first`() {
        val r = catalog.search("dvorak")
        assertEquals(listOf("Antonín Dvořák"), r.artists.map { it.name })
        assertEquals(listOf(3L, 1L), r.albums.map { it.id })
        assertEquals("So What", catalog.search("so wh").tracks.single().name)
        assertEquals("Dinner", catalog.search("DIN").playlists.single().name)
        assertTrue(catalog.search("   ").isEmpty)
    }

    @Test
    fun `without a track index, known tracks are still searchable`() {
        val c = catalog.copy(tracks = emptyList(), tracksIndexedAtMillis = 0)
        val known = listOf(Track(5, "Teardrop", artist = "Massive Attack"))
        assertEquals(listOf(5L), c.search("tear", extraTracks = known).tracks.map { it.id })
    }

    @Test
    fun `a catalogue survives a round trip to disk`() {
        val out = StringWriter()
        catalog.writeTo(out)
        val back = Catalog.readFrom(StringReader(out.toString()).buffered())!!
        assertEquals(catalog, back)
        assertNull(Catalog.readFrom(StringReader("garbage\n").buffered()))
        assertNull(Catalog.readFrom(StringReader("").buffered()))
    }

    @Test
    fun `artist covers come from their albums`() {
        assertEquals("A0000001", catalog.coverByArtist[HapText.fold("Antonín Dvořák")])
        assertEquals(1, catalog.albumsBy("antonin dvorak").size)
    }
}
