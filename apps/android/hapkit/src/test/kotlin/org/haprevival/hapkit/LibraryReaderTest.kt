package org.haprevival.hapkit

import kotlinx.coroutines.runBlocking
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class LibraryReaderTest {
    private val file = JdbcSql.syntheticLibrary().also { PlayerDatabase.index(it, JdbcSql.opener) }
    private val reader = LibraryReader(JdbcSql.opener.open(file, readOnly = true))

    @AfterTest
    fun close() = reader.close()

    @Test
    fun `albums carry counts, durations and their cover id`() {
        val albums = reader.albums()
        assertEquals(SyntheticLibrary.ALBUMS.size, albums.size)
        val first = reader.album(SyntheticLibrary.FIRST_ALBUM_ID)!!
        assertEquals("Harbour Lights", first.name)
        assertEquals(5, first.trackCount)
        assertEquals(312 + 288 + 401 + 275 + 356, first.durationSec)
        assertEquals("A00003E9", first.coverId)
        assertNull(reader.album(SyntheticLibrary.FIRST_ALBUM_ID + 3)!!.coverId, "album 3 has no thumbnail")
        assertNotNull(reader.thumbnail(SyntheticLibrary.FIRST_ALBUM_ID))
        assertEquals(SyntheticLibrary.ALBUMS.size - 4, reader.albumIdsWithArtwork().size)
    }

    @Test
    fun `an album's tracks come in disc and track order, with their format`() {
        val tracks = reader.tracks(SyntheticLibrary.FIRST_ALBUM_ID + 3)
        assertEquals(listOf("Opening Blues", "Mercy Street Waltz", "Blue Door"), tracks.map { it.name })
        assertTrue(tracks.first().format!!.isDsd, "a 2.8 MHz track is DSD")
        assertEquals("flac", reader.tracks(SyntheticLibrary.FIRST_ALBUM_ID).first().format?.codec)
    }

    @Test
    fun `an artist's page has all their songs, album by album`() {
        val clara = reader.artist("Clara Vance Quartet")!!
        val tracks = reader.artistTracks(clara.id)
        assertEquals(8, tracks.size)
        assertEquals("Harbour Lights", tracks.first().album, "oldest album first")
        assertEquals(2, reader.albums(clara.id).size)
        assertEquals(clara.trackCount, tracks.size)
    }

    @Test
    fun `the automatic lists are computed from the copy`() {
        val most = reader.mostPlayed()
        assertTrue(most.isNotEmpty())
        assertTrue(most.zipWithNext().all { (a, b) -> a.plays >= b.plays }, "most played first")
        val least = reader.leastPlayed()
        assertEquals(0, least.first().plays)
        assertTrue(least.zipWithNext().all { (a, b) -> a.plays <= b.plays })
        assertEquals(SyntheticLibrary.trackIds.last().first, reader.newlyAdded().first().id, "newest import first")
        val recent = reader.recentlyPlayed()
        assertTrue(recent.isNotEmpty() && recent.all { it.plays > 0 })
        val favs = reader.favorites()
        assertTrue(favs.isNotEmpty() && favs.all { it.isFavorite })
    }

    @Test
    fun `playlists and search read the copy`() {
        val p = reader.playlists().single()
        assertEquals(SyntheticLibrary.PLAYLIST_NAME, p.name)
        assertEquals(listOf(200003L, 200014L, 200018L, 200029L, 200044L), reader.playlistTracks(p.id).map { it.id })
        assertEquals(listOf("Blue Door"), reader.searchTracks("blue door").map { it.name })
        assertTrue(reader.searchTracks("mira").all { it.artist == "Mira Lindqvist" })
    }

    @Test
    fun `the demo player serves this library end to end`() = runBlocking {
        val hap = Hap(HapEndpoint(DemoPlayer.HOST), DemoPlayer({ file.readBytes() }, { byteArrayOf(1, 2, 3) }))
        val info = hap.identify()
        assertTrue(Hap.looksLikeHap(info))
        val np = hap.client.nowPlaying()
        assertTrue(np.isPlaying)
        assertEquals(200002L, np.trackId)
        hap.client.togglePlayback()
        assertEquals(PlaybackState.PAUSED, hap.client.nowPlaying().state)
        hap.client.next()
        assertEquals(200003L, hap.client.nowPlaying().trackId)
        hap.queue.playTracks(listOf(200010L, 200011L, 200012L), 1)
        val after = hap.client.nowPlaying()
        assertEquals(200011L, after.trackId)
        assertEquals(3, after.listCount)
        hap.client.muteToggle()
        assertTrue(hap.client.volume().muted)
        hap.client.standby()
        assertEquals("standby", hap.client.powerStatus())
    }
}
