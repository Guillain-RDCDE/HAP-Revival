package org.haprevival.hapkit

import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonPrimitive
import java.io.File
import java.io.IOException
import java.io.RandomAccessFile
import kotlin.coroutines.coroutineContext

/**
 * The player's whole library database, downloaded once and kept current.
 *
 * The HAP keeps its catalogue in SQLite (`hdd_browse.db`) and hands a copy to any client
 * that asks its `database` service, the way Sony's own app gets it
 * (research/notes/2026-12-02-database-download.md, `tools/hap_db.py`):
 *
 *     POST /sony/database downloadByDiff {"uri": "database:<udn>?dbType=hdd&dbSerial=S&originalVersion=V"}
 *     -> type "all"  + location of hdd_browse.db   (~60 MB for 80 000 tracks, ~15 s)
 *     -> type "diff" + location of hdd_history.db  (~64 KB: the player's last SQL statements)
 *     -> type "none"                               (already current)
 *
 * Two things are added to the reference recipe, as on iOS:
 *
 * - **The file comes in 4 MB byte ranges** (`Range`, with `If-Range` so a file that
 *   changes half-way is caught), each about a second, through the same [HapGate] as every
 *   other request. A tap on pause never waits behind 60 MB: it goes right after the
 *   current range.
 * - **An indexing step** adds what the player's file lacks for browsing: an index of
 *   tracks by album, and per-album and per-artist counts (`rv_album`, `rv_artist`).
 *
 * The copy lives in the app's private storage: it is the owner's own library, and it can
 * always be downloaded again.
 */
class PlayerDatabase(
    private val client: HapClient,
    private val transport: HttpTransport,
    val directory: File,
    private val opener: SqlOpener,
    private val chunkSize: Int = DEFAULT_CHUNK,
    /** Where file work runs: the app passes the thread its reader uses, so the two never collide. */
    private val disk: CoroutineDispatcher = Dispatchers.IO,
) {
    private val gate get() = client.gate
    private val endpoint get() = client.endpoint

    val file: File get() = File(directory, "hdd_browse.db")
    val hasCopy: Boolean get() = file.isFile && file.length() > 0

    @Volatile
    private var udn: String? = null

    sealed interface Stage {
        data object Checking : Stage

        /** The player said "all" and is producing the file: no byte yet. */
        data object WaitingForFile : Stage
        data class Downloading(val received: Long, val total: Long) : Stage
        data object Indexing : Stage
    }

    data class Result(
        /** The last answer: "none" means current. */
        val kind: String = "",
        /** True when the copy changed (a full download or a replayed diff). */
        val changed: Boolean = false,
        val downloadedBytes: Long = 0,
        val applied: Int = 0,
        val rounds: Int = 0,
        val fullDownloads: Int = 0,
        /** Albums whose record a replayed diff changed (their covers may have changed). */
        val changedAlbums: Set<Long> = emptySet(),
    )

    class SyncException(message: String, cause: Throwable? = null) : HapException(message, cause)

    fun removeCopy() {
        file.delete()
    }

    /** (serial, version) of the copy; ("0", -1) when there is none. */
    fun localState(): Pair<String, Int> = state(file, opener)

    // ------------------------------------------------------------------ the protocol

    /** The root device's UDN from `hap.xml` (port 60100), without `uuid:`; the last one seen otherwise. */
    private suspend fun deviceUdn(): String {
        udn?.let { return it }
        directory.mkdirs()
        val saved = File(directory, "udn.txt")
        val port = if (endpoint.port == HapEndpoint.API_PORT) HapEndpoint.UPNP_PORT else endpoint.port
        val url = HapEndpoint(endpoint.host, port).base + "/hap.xml"
        val found = runCatching { get(url, emptyMap(), Priority.STATUS, 10_000) }.getOrNull()
            ?.takeIf { it.status == 200 }?.let { parseUdn(it.text) }
        if (found != null) {
            udn = found
            runCatching { saved.writeText(found) }
            return found
        }
        return (runCatching { saved.readText().trim() }.getOrNull()?.takeIf { it.isNotEmpty() } ?: PLACEHOLDER_UDN)
            .also { udn = it }
    }

    private suspend fun call(method: String, serial: String, version: Int): JsonObject {
        val uri = databaseUri(deviceUdn(), serial, version)
        val r = client.call(
            "database", method, "1.0", listOf(mapOf("uri" to uri)),
            priority = Priority.STATUS, timeoutMs = 30_000, sendClientId = false,
        )
        return r as? JsonObject ?: throw SyncException("$method: unexpected answer $r")
    }

    /** Whether the player's library moved since the copy was made. Well under a second. */
    suspend fun isCurrent(): Boolean {
        val (serial, version) = localState()
        val r = call("checkSameDatabase", serial, version)
        return r["isSameVersion"]?.jsonPrimitive?.booleanOrNull ?: (r.str("type") == "none")
    }

    /**
     * Bring the copy up to date: Sony's loop (`updateLocalDatabase`) plus a confirming call
     * after a download, at most three rounds. A diff that cannot be replayed falls back to
     * a full copy.
     */
    suspend fun sync(progress: (Stage) -> Unit = {}): Result {
        directory.mkdirs()
        var out = Result()
        var forceFull = !hasCopy
        repeat(MAX_ROUNDS) {
            coroutineContext.ensureActive()
            out = out.copy(rounds = out.rounds + 1)
            progress(Stage.Checking)
            val (serial, version) = if (forceFull) NO_SERIAL to NO_VERSION else localState()
            val answer = call("downloadByDiff", serial, version)
            val kind = answer.str("type")
            out = out.copy(kind = kind)
            if (kind == "none") return out
            if (answer.str("dbType") != "hdd") {
                throw SyncException("downloadByDiff answered dbType '${answer.str("dbType")}': the URI was not understood")
            }
            val location = answer.str("location")
            if (location.isEmpty()) throw SyncException("downloadByDiff gave no location for '$kind'")
            val url = endpoint.normalizeUrl(location)
            when (kind) {
                "all" -> {
                    val bytes = downloadFull(url, progress)
                    out = out.copy(downloadedBytes = out.downloadedBytes + bytes, fullDownloads = out.fullDownloads + 1, changed = true)
                    forceFull = false
                }
                "diff", "diffAuto" -> {
                    val reply = get(url, emptyMap(), Priority.IMAGE, 60_000)
                    if (reply.status != 200) throw HapTransportException("HTTP ${reply.status} on $url", status = reply.status)
                    val history = File(directory, "hdd_history.db")
                    withContext(disk) { history.writeBytes(reply.body) }
                    out = out.copy(downloadedBytes = out.downloadedBytes + reply.body.size)
                    progress(Stage.Indexing)
                    try {
                        val (n, albums) = withContext(disk) { applyDiff(file, history, opener) }
                        out = out.copy(applied = out.applied + n, changedAlbums = out.changedAlbums + albums, changed = true)
                    } catch (e: Exception) {
                        if (e is kotlinx.coroutines.CancellationException) throw e
                        forceFull = true
                    } finally {
                        history.delete()
                    }
                }
                else -> throw SyncException("unexpected answer from downloadByDiff: '$kind'")
            }
        }
        return out
    }

    private suspend fun get(url: String, headers: Map<String, String>, priority: Priority, timeoutMs: Int): HttpResult =
        gate.withPermit(priority, "database") {
            withContext(Dispatchers.IO) {
                try {
                    transport.execute(HttpRequest("GET", url, headers, null, timeoutMs))
                } catch (e: IOException) {
                    throw HapTransportException("${e.message ?: e.javaClass.simpleName} on $url", e)
                }
            }
        }

    /** The whole file, range after range, written to disk; checked, indexed, then swapped in. */
    private suspend fun downloadFull(url: String, progress: (Stage) -> Unit): Long {
        val part = File(directory, "hdd_browse.db.part")
        part.delete()
        var offset = 0L
        var total: Long? = null
        var validator: String? = null
        var restarts = 0
        progress(Stage.WaitingForFile)
        RandomAccessFile(part, "rw").use { out ->
            while (total == null || offset < total!!) {
                coroutineContext.ensureActive()
                val headers = buildMap {
                    put("Range", "bytes=$offset-${offset + chunkSize - 1}")
                    validator?.let { put("If-Range", it) }
                }
                val reply = get(url, headers, Priority.IMAGE, 120_000)
                var grabbed = true
                when (reply.status) {
                    206 -> {
                        val range = parseContentRange(reply.header("Content-Range"))
                        if (range == null || range.first != offset) {
                            throw SyncException("unexpected Content-Range '${reply.header("Content-Range")}'")
                        }
                        if (total != null && total != range.third) {
                            grabbed = false // the file changed size half-way: start again
                        } else {
                            total = range.third
                            withContext(disk) {
                                out.seek(offset)
                                out.write(reply.body)
                            }
                            offset += reply.body.size
                            validator = validator ?: reply.header("ETag") ?: reply.header("Last-Modified")
                        }
                    }
                    200 -> {
                        // No ranges, or the file changed (If-Range): this is the whole file.
                        val expected = reply.header("Content-Length")?.toLongOrNull()
                        if (expected != null && expected != reply.body.size.toLong()) {
                            throw SyncException("got ${reply.body.size} of $expected bytes")
                        }
                        withContext(disk) {
                            out.setLength(0)
                            out.write(reply.body)
                        }
                        offset = reply.body.size.toLong()
                        total = offset
                    }
                    else -> throw HapTransportException("HTTP ${reply.status} on $url", status = reply.status)
                }
                if (!grabbed) {
                    restarts++
                    if (restarts >= 3) throw SyncException("the file kept changing during the download")
                    withContext(disk) { out.setLength(0) }
                    offset = 0; total = null; validator = null
                    continue
                }
                progress(Stage.Downloading(offset, total ?: offset))
                if (reply.body.isEmpty()) break
            }
            withContext(disk) { out.setLength(offset) }
        }
        if (total == null || offset != total) throw SyncException("download stopped at $offset bytes")
        progress(Stage.Indexing)
        withContext(disk) {
            try {
                check(part, opener)
                index(part, opener)
            } catch (e: Exception) {
                part.delete()
                throw e
            }
            listOf("-journal", "-wal", "-shm").forEach { File(part.path + it).delete() }
            if (!part.renameTo(file)) throw SyncException("could not move the new copy in place")
        }
        return offset
    }

    companion object {
        const val NO_SERIAL = "0"
        const val NO_VERSION = -1

        /** One byte range of the download: about a second at the player's ~4 MB/s. */
        const val DEFAULT_CHUNK = 4 shl 20
        const val MAX_ROUNDS = 3
        const val PLACEHOLDER_UDN = "00000000-0000-1010-8000-000000000000"

        /**
         * The `uri` of checkSameDatabase and downloadByDiff, built as Sony's app builds it.
         * Plain concatenation: nothing may eat the `?` (the 2026-05 bug).
         */
        fun databaseUri(udn: String, serial: String, version: Int, dbType: String = "hdd"): String =
            "database:" + udn + "?dbType=" + dbType + "&dbSerial=" + serial + "&originalVersion=" + version

        fun parseUdn(xml: String): String? {
            val a = xml.indexOf("<UDN>").takeIf { it >= 0 } ?: return null
            val b = xml.indexOf("</UDN>", a).takeIf { it >= 0 } ?: return null
            return xml.substring(a + 5, b).trim().removePrefix("uuid:").takeIf { it.isNotEmpty() }
        }

        /** "bytes 0-4194303/61181952" -> (start, end, total). */
        fun parseContentRange(value: String?): Triple<Long, Long, Long>? {
            if (value == null || !value.startsWith("bytes ")) return null
            val parts = value.removePrefix("bytes ").split('/')
            if (parts.size != 2) return null
            val total = parts[1].trim().toLongOrNull() ?: return null
            val se = parts[0].split('-')
            if (se.size != 2) return null
            val s = se[0].trim().toLongOrNull() ?: return null
            val e = se[1].trim().toLongOrNull() ?: return null
            return Triple(s, e, total)
        }

        fun state(file: File, opener: SqlOpener): Pair<String, Int> {
            if (!file.isFile) return NO_SERIAL to NO_VERSION
            return try {
                opener.open(file, readOnly = true).use { db ->
                    val rows = db.query("SELECT PROP3601, PROPFFF0, PROPFFF1 FROM FTF0FF WHERE PROP3601 IN (0, 1)") {
                        Triple(it.long(0), if (it.isNull(1)) null else it.long(1), it.text(2))
                    }
                    val version = rows.firstOrNull { it.first == 0L }?.second?.toInt() ?: NO_VERSION
                    val serial = rows.firstOrNull { it.first == 1L }?.third.orEmpty()
                    (serial.ifEmpty { NO_SERIAL }) to version
                }
            } catch (e: Exception) {
                NO_SERIAL to NO_VERSION
            }
        }

        /** A sound SQLite file with the catalogue's define table. */
        fun check(file: File, opener: SqlOpener) {
            val db = try {
                opener.open(file, readOnly = true)
            } catch (e: Exception) {
                throw SyncException("not a database: ${e.message}", e)
            }
            db.use {
                val ok = runCatching { it.query("PRAGMA quick_check") { r -> r.text(0) }.firstOrNull() }.getOrNull()
                if (ok != "ok") throw SyncException("failed its integrity check: ${ok ?: "?"}")
                runCatching { it.scalarLong("SELECT count(*) FROM FTF0FF") }.getOrNull()
                    ?: throw SyncException("no FTF0FF table: not the player's catalogue")
            }
        }

        /** What browsing needs and the player's file lacks. Idempotent. */
        fun index(file: File, opener: SqlOpener) {
            opener.open(file, readOnly = false).use { db -> db.transaction { rebuildDerived(db) } }
        }

        fun rebuildDerived(db: SqlDb) {
            db.script(
                """
                CREATE INDEX IF NOT EXISTS idx_FT0002_PROPB2BB ON FT0002(PROPB2BB);
                CREATE INDEX IF NOT EXISTS rv_track_playorder ON FT0002(PROPAA0E);
                CREATE INDEX IF NOT EXISTS rv_track_artist ON FT0002(PROP7052);
                DROP TABLE IF EXISTS rv_album;
                CREATE TABLE rv_album (id INTEGER PRIMARY KEY, n INTEGER, dur INTEGER);
                INSERT INTO rv_album SELECT PROPB2BB, count(*), sum(PROP3047) FROM FT0002 GROUP BY PROPB2BB;
                DROP TABLE IF EXISTS rv_artist;
                CREATE TABLE rv_artist (id INTEGER PRIMARY KEY, n INTEGER);
                INSERT INTO rv_artist SELECT PROP7052, count(*) FROM FT0002 GROUP BY PROP7052
                """.trimIndent(),
            )
        }

        private val ALLOWED = listOf("INSERT", "UPDATE", "DELETE", "REPLACE")
        private val FORBIDDEN = Regex("\\b(ATTACH|DETACH|PRAGMA|VACUUM)\\b", RegexOption.IGNORE_CASE)

        /**
         * Replay the player's history file onto the copy, as `CommonControl.diffDbSync` does:
         * each statement above the copy's version, in order, with its parameters in order (a
         * blob when there is one, else the text); then the version becomes the last id. One
         * transaction: a failure leaves the copy as it was. Only INSERT / UPDATE / DELETE /
         * REPLACE are run, never one that names ATTACH, DETACH, PRAGMA or VACUUM.
         *
         * Returns the number of statements and the albums an UPDATE / REPLACE / DELETE of
         * `FT000A` touched (its last parameter is the album id in the player's statements).
         */
        fun applyDiff(copy: File, history: File, opener: SqlOpener): Pair<Int, Set<Long>> {
            val (serial, version) = state(copy, opener)
            val work = opener.open(history, readOnly = true).use { hist ->
                val histSerial = hist.query("SELECT PROPFFF1 FROM FTF0FF WHERE PROP3601 = 1") { it.text(0) }.firstOrNull()
                if (histSerial != serial) throw SyncException("the diff is for another database serial")
                val statements = hist.query("SELECT PROP3601, PROPC031 FROM FTF080 WHERE ? < PROP3601 ORDER BY PROP3601", listOf(version.toLong())) {
                    it.long(0) to it.text(1)
                }
                statements.map { (hid, sql) ->
                    val params = hist.query("SELECT PROPC032, PROPC033 FROM FTF081 WHERE PROPC030 = ? ORDER BY PROP3601", listOf(hid)) { r ->
                        val blob = r.blob(1)
                        when {
                            blob != null -> blob
                            !r.isNull(0) -> r.text(0)
                            else -> null
                        }
                    }
                    Triple(hid, sql, params)
                }
            }
            opener.open(copy, readOnly = false).use { db ->
                db.transaction {
                    for ((hid, sql, params) in work) {
                        val verb = sql.trim().take(7).uppercase()
                        if (ALLOWED.none { verb.startsWith(it) } || FORBIDDEN.containsMatchIn(sql)) {
                            throw SyncException("diff $hid: refusing a statement: ${sql.take(60)}")
                        }
                        db.execute(sql, params)
                    }
                    work.lastOrNull()?.let { db.execute("UPDATE FTF0FF SET PROPFFF0 = ? WHERE PROP3601 = 0", listOf(it.first)) }
                    rebuildDerived(db)
                }
            }
            val albums = HashSet<Long>()
            for ((_, sql, params) in work) {
                val upper = sql.uppercase()
                if (!upper.contains("FT000A") || upper.trim().startsWith("INSERT")) continue
                when (val last = params.lastOrNull()) {
                    is String -> last.toLongOrNull()?.let(albums::add)
                    is Long -> albums.add(last)
                }
            }
            return work.size to albums
        }
    }
}

/** A URL the player gave (on any of its interfaces), rebuilt on this endpoint's host and port. */
fun HapEndpoint.normalizeUrl(url: String): String {
    val path = runCatching { java.net.URI(url) }.getOrNull()?.let { u ->
        (u.rawPath ?: "") + (u.rawQuery?.let { "?$it" } ?: "")
    } ?: return url
    return if (path.startsWith("/")) base + path else url
}
