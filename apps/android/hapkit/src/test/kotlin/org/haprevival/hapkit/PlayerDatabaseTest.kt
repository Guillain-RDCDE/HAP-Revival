package org.haprevival.hapkit

import kotlinx.coroutines.runBlocking
import java.io.File
import java.nio.file.Files
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

class PlayerDatabaseTest {
    private val dbBytes: ByteArray by lazy { JdbcSql.syntheticLibrary().readBytes() }

    private fun recording(inner: HttpTransport): Pair<HttpTransport, MutableList<HttpRequest>> {
        val seen = mutableListOf<HttpRequest>()
        return HttpTransport { r -> synchronized(seen) { seen += r }; inner.execute(r) } to seen
    }

    private fun database(transport: HttpTransport, dir: File, chunk: Int = 64 * 1024): PlayerDatabase {
        val hap = Hap(HapEndpoint("192.168.1.28"), transport)
        return PlayerDatabase(hap.client, transport, dir, JdbcSql.opener, chunk)
    }

    @Test
    fun `the uri keeps its question mark`() {
        assertEquals(
            "database:abc?dbType=hdd&dbSerial=0&originalVersion=-1",
            PlayerDatabase.databaseUri("abc", PlayerDatabase.NO_SERIAL, PlayerDatabase.NO_VERSION),
        )
        assertEquals("1234-5678", PlayerDatabase.parseUdn("<root><UDN>uuid:1234-5678</UDN></root>"))
        assertNull(PlayerDatabase.parseUdn("<root></root>"))
        assertEquals(Triple(0L, 4194303L, 61181952L), PlayerDatabase.parseContentRange("bytes 0-4194303/61181952"))
        assertNull(PlayerDatabase.parseContentRange("items 0-1/2"))
    }

    @Test
    fun `a first sync downloads the file in byte ranges, indexes it, then is current`() = runBlocking {
        val dir = Files.createTempDirectory("sync").toFile()
        val (t, seen) = recording(DemoPlayer({ dbBytes }, { null }))
        val db = database(t, dir)
        val stages = mutableListOf<PlayerDatabase.Stage>()
        val r = db.sync { stages += it }
        assertEquals(1, r.fullDownloads)
        assertTrue(r.changed)
        assertEquals("none", r.kind, "the confirming call finds the copy current")
        assertEquals(dbBytes.size.toLong(), r.downloadedBytes)
        val ranges = seen.filter { it.url.endsWith("hdd_browse.db") }
        assertEquals((dbBytes.size + 65535) / 65536, ranges.size, "one request per 64 KB range")
        assertTrue(ranges.all { it.headers["Range"]?.startsWith("bytes=") == true })
        assertTrue(ranges.drop(1).all { it.headers["If-Range"] != null }, "later ranges carry the validator")
        assertTrue(stages.any { it is PlayerDatabase.Stage.Downloading })
        assertTrue(stages.contains(PlayerDatabase.Stage.Indexing))
        // The database call carries the full URI and no client id.
        val ask = seen.first { it.bodyText.contains("downloadByDiff") }
        assertTrue(ask.bodyText.contains("database:${DemoPlayer.UDN}?dbType=hdd&dbSerial=0&originalVersion=-1"), ask.bodyText)
        assertNull(ask.headers["x-hap-device-id"])
        assertEquals(SyntheticLibrary.SERIAL to SyntheticLibrary.VERSION, db.localState())
        assertTrue(db.isCurrent())
        // A second sync downloads nothing.
        val again = db.sync()
        assertEquals("none", again.kind)
        assertEquals(0, again.fullDownloads)
        LibraryReader(JdbcSql.opener.open(db.file, true)).use { reader ->
            val c = reader.counts()
            assertEquals(SyntheticLibrary.ALBUMS.size, c.albums)
            assertEquals(SyntheticLibrary.trackIds.size, c.tracks)
        }
    }

    @Test
    fun `a dbType echoed empty means the uri was mangled`() = runBlocking {
        val t = FakeTransport().onRpc("downloadByDiff", """{"result":[{"dbType":"","type":"all","location":""}],"id":1}""")
            .on({ it.url.endsWith("/hap.xml") }) { HttpResult(404, ByteArray(0)) }
        val db = database(t, Files.createTempDirectory("mangled").toFile())
        val e = runCatching { db.sync() }.exceptionOrNull()
        assertTrue(e is PlayerDatabase.SyncException, "$e")
        assertFalse(db.hasCopy)
    }

    private fun history(dir: File, serial: String, statements: List<Pair<String, List<Any?>>>, firstId: Long): File {
        val f = File(dir, "history.db")
        JdbcSql.opener.open(f, false).use { db ->
            db.script(SyntheticLibrary::class.java.getResourceAsStream("/org/haprevival/hapkit/hdd_history.schema.sql")!!.readBytes().decodeToString())
            db.execute("INSERT INTO FTF0FF VALUES(0, 1, '')")
            db.execute("INSERT INTO FTF0FF VALUES(1, 0, ?)", listOf(serial))
            var p = 0L
            statements.forEachIndexed { i, (sql, params) ->
                val hid = firstId + i
                db.execute("INSERT INTO FTF080 VALUES(?, ?, 0)", listOf(hid, sql))
                params.forEach { v ->
                    p++
                    if (v is ByteArray) {
                        db.execute("INSERT INTO FTF081 VALUES(?, ?, NULL, ?)", listOf(p, hid, v))
                    } else {
                        db.execute("INSERT INTO FTF081 VALUES(?, ?, ?, NULL)", listOf(p, hid, v?.toString()))
                    }
                }
            }
        }
        return f
    }

    @Test
    fun `a diff replays above the copy's version, in one transaction`() {
        val dir = Files.createTempDirectory("diff").toFile()
        val copy = JdbcSql.syntheticLibrary(dir)
        PlayerDatabase.index(copy, JdbcSql.opener)
        val v = SyntheticLibrary.VERSION.toLong()
        val h = history(
            dir, SyntheticLibrary.SERIAL,
            listOf(
                "UPDATE FT0002 SET PROP3046=PROP3046+1,PROPAA0E=? WHERE PROP3601=?" to listOf(999, 200001), // already in the copy
                "UPDATE FT0002 SET PROP3046=PROP3046+1,PROPAA0E=? WHERE PROP3601=?" to listOf(5000, 200002),
                "UPDATE FT000A SET PROP7020=? WHERE PROP3601=?" to listOf("Renamed", 1003),
                "INSERT INTO FTF004 VALUES(?,?,?)" to listOf(200010, 1, 5),
            ),
            firstId = v,
        )
        val (n, albums) = PlayerDatabase.applyDiff(copy, h, JdbcSql.opener)
        assertEquals(3, n, "statements above the version only")
        assertEquals(setOf(1003L), albums)
        assertEquals(SyntheticLibrary.SERIAL to (v + 3).toInt(), PlayerDatabase.state(copy, JdbcSql.opener))
        LibraryReader(JdbcSql.opener.open(copy, true)).use { r ->
            assertEquals(200002L, r.recentlyPlayed().first().id, "the replayed play is the most recent")
            assertEquals("Renamed", r.album(1003)?.name)
            assertEquals(6, r.playlistTracks(1).size)
        }
    }

    @Test
    fun `a diff that fails leaves the copy as it was`() {
        val dir = Files.createTempDirectory("difffail").toFile()
        val copy = JdbcSql.syntheticLibrary(dir)
        PlayerDatabase.index(copy, JdbcSql.opener)
        val before = copy.readBytes().contentHashCode()
        val v = SyntheticLibrary.VERSION.toLong()
        val h = history(
            dir, SyntheticLibrary.SERIAL,
            listOf(
                "UPDATE FT0002 SET PROP3046=7 WHERE PROP3601=?" to listOf(200002),
                "ATTACH DATABASE '/tmp/x' AS x" to emptyList(),
            ),
            firstId = v + 1,
        )
        assertTrue(runCatching { PlayerDatabase.applyDiff(copy, h, JdbcSql.opener) }.isFailure)
        assertEquals(SyntheticLibrary.SERIAL to v.toInt(), PlayerDatabase.state(copy, JdbcSql.opener))
        LibraryReader(JdbcSql.opener.open(copy, true)).use { r -> assertEquals(0, r.track(200002)?.plays) }
        assertNotNull(before)
        val other = history(dir.resolve("o").apply { mkdirs() }, "other-serial", listOf("DELETE FROM FTF004" to emptyList()), v + 1)
        assertTrue(runCatching { PlayerDatabase.applyDiff(copy, other, JdbcSql.opener) }.isFailure, "another serial is refused")
    }
}
