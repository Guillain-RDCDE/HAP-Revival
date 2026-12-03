package org.haprevival.hapkit

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import java.io.File
import java.io.IOException
import java.nio.file.Files
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** The artist base: the key and shard of a name (shared with build_base.py), shards, pictures. */
class ArtistPhotosTest {
    private val dir: File = Files.createTempDirectory("artists").toFile()
    private var clock = 1_000_000_000_000L
    private val asked = mutableListOf<String>()
    private var offline = false
    private val answers = HashMap<String, HttpResult>()

    private val base = "https://base.test/v1"
    private val jpeg = byteArrayOf(0xFF.toByte(), 0xD8.toByte(), 0xFF.toByte(), 0xE0.toByte(), 1, 2, 3)

    private fun photos() = ArtistPhotos(dir, { r ->
        asked += r.url.removePrefix(base)
        if (offline) throw IOException("offline")
        answers[r.url.removePrefix(base)] ?: HttpResult(404, ByteArray(0))
    }, base, { clock }, Dispatchers.Unconfined)

    private fun shard(json: String) = HttpResult(200, json.toByteArray())

    @AfterTest
    fun cleanUp() {
        dir.deleteRecursively()
    }

    @Test
    fun `key and shard match the base`() {
        val vectors = listOf(
            Triple("Björk", "bjork", "07"),
            Triple("Angus & Julia Stone", "angusjuliastone", "51"),
            Triple("Bob Marley", "bobmarley", "34"),
            Triple("Alèmayèhu Eshèté", "alemayehueshete", "bb"),
        )
        for ((name, key, xx) in vectors) {
            assertEquals(key, ArtistPhotos.key(name), name)
            assertEquals(xx, ArtistPhotos.shard(key), name)
        }
        assertEquals("acdc", ArtistPhotos.key("AC/DC"))
        assertEquals("", ArtistPhotos.key(" / & "))
    }

    @Test
    fun `a shard reads its entries and skips odd ones`() {
        val m = ArtistPhotos.parseShard(
            """{"bobmarley":{"q":"Q409","a":"Dennis Morris","l":"Public domain","s":"https://commons.wikimedia.org/wiki/File:Bob_Marley_(1976).jpg"},
               "broken":{"q":"../etc"},"odd":3}""",
        )
        assertEquals(setOf("bobmarley"), m.keys)
        val p = m.getValue("bobmarley")
        assertEquals(ArtistPhoto("Q409", "Dennis Morris", "Public domain", "https://commons.wikimedia.org/wiki/File:Bob_Marley_(1976).jpg"), p)
        assertEquals(p.source, p.sourcePage)
        assertNull(p.copy(source = "https://example.com/x").sourcePage)
        assertFailsWith<Exception> { ArtistPhotos.parseShard("[]") }
    }

    @Test
    fun `only the artist's own shard is asked for, once, then kept a week`() = runBlocking {
        answers["/index/34.json"] = shard("""{"bobmarley":{"q":"Q409","a":"A","l":"L","s":"S"}}""")
        val p = photos()
        assertEquals("Q409", p.find("Bob Marley")?.q)
        assertEquals("Q409", p.peek("bob marley")?.q)
        assertNull(p.find("Bob Marley Jr")) // another shard, not in the base
        assertEquals(listOf("/index/34.json", "/index/${ArtistPhotos.shard("bobmarleyjr")}.json"), asked)

        // A new run reads the disk while the copy is younger than a week.
        asked.clear()
        clock += ArtistPhotos.SHARD_TTL_MS - 1
        assertEquals("Q409", photos().find("Bob Marley")?.q)
        assertTrue(asked.isEmpty())

        // After a week it is asked again; the new answer wins.
        clock += 2
        answers["/index/34.json"] = shard("""{"bobmarley":{"q":"Q410","a":"A","l":"L","s":"S"}}""")
        assertEquals("Q410", photos().find("Bob Marley")?.q)
        assertEquals(listOf("/index/34.json"), asked)
    }

    @Test
    fun `without the network the old copy is used and nothing is asked again for a while`() = runBlocking {
        answers["/index/07.json"] = shard("""{"bjork":{"q":"Q42455","a":"A","l":"L","s":"S"}}""")
        assertNotNull(photos().find("Björk"))
        clock += ArtistPhotos.SHARD_TTL_MS + 1
        offline = true
        asked.clear()
        val p = photos()
        assertEquals("Q42455", p.find("Björk")?.q) // stale, but better than nothing
        assertEquals("Q42455", p.find("Bjork")?.q)
        assertEquals(1, asked.size)
        clock += ArtistPhotos.RETRY_MS
        offline = false
        assertEquals("Q42455", p.find("Björk")?.q)
        assertEquals(2, asked.size)

        // Nothing on disk and no network: no photo, silently.
        offline = true
        assertNull(photos().find("Bob Marley"))
    }

    @Test
    fun `a picture is fetched once and kept`() = runBlocking {
        answers["/img/Q409-128.jpg"] = HttpResult(200, jpeg)
        answers["/img/Q409-512.jpg"] = HttpResult(200, "<html>".toByteArray())
        val p = photos()
        val photo = ArtistPhoto("Q409", "A", "L", "S")
        val f = assertNotNull(p.image(photo, 128))
        assertTrue(f.readBytes().contentEquals(jpeg))
        assertNotNull(photos().image(photo, 128))
        assertEquals(listOf("/img/Q409-128.jpg"), asked)

        assertNull(p.image(photo, 512)) // not a JPEG: refused
        assertNull(p.image(photo, 300)) // not a size of the base: not asked
        assertNull(p.image(photo.copy(q = "../x"), 128))
        assertEquals(listOf("/img/Q409-128.jpg", "/img/Q409-512.jpg"), asked)

        // A picture the base does not have is not asked again by the same run.
        assertNull(p.image(photo.copy(q = "Q1"), 128))
        assertNull(p.image(photo.copy(q = "Q1"), 128))
        assertEquals(3, asked.size)
    }
}
