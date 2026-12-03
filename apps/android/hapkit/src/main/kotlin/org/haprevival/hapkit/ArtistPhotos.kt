package org.haprevival.hapkit

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import java.io.File
import java.security.MessageDigest
import java.text.Normalizer

/** One artist's portrait in the artist base: its Wikidata id, and the credit Commons asks for. */
data class ArtistPhoto(val q: String, val author: String, val licence: String, val source: String) {
    /** The Commons page of the original, when it is one (the only address the app opens). */
    val sourcePage: String? get() = source.takeIf { it.startsWith("https://commons.wikimedia.org/") }
}

/**
 * Artist photos from HAP Revival's artist base (research/notes/2026-12-03-artist-photos.md),
 * never from the player, which has none.
 *
 * - **Privacy**: an artist's entry lives in the shard named by the first byte of SHA-1 of its
 *   [key]; only the shards of the artists the app shows are asked for, never the library.
 * - **Shards** are kept on disk and asked again after [SHARD_TTL_MS]; when the base cannot be
 *   reached, the copy on disk is used however old, and nothing is asked again for [RETRY_MS].
 * - **Pictures** (square JPEGs, [SIZES]) never change for a given `q`: fetched once, kept.
 * - Everything is silent: a failure is simply "no photo", and the screen keeps its fallback.
 *
 * Requests go out on [io] through [transport], straight to the base (not through the
 * player's request line: they never touch the player).
 */
class ArtistPhotos(
    private val dir: File,
    private val transport: HttpTransport = UrlConnectionTransport(),
    private val baseUrl: String = BASE_URL,
    private val now: () -> Long = System::currentTimeMillis,
    private val io: CoroutineDispatcher = Dispatchers.IO,
) {
    private class Shard(val entries: Map<String, ArtistPhoto>, val checkedAt: Long, val complete: Boolean)

    private val shards = HashMap<String, Shard>()
    private val missingImages = HashSet<String>()
    private val locks = HashMap<String, Mutex>()

    private fun lock(name: String): Mutex = synchronized(locks) { locks.getOrPut(name) { Mutex() } }

    private fun shardFile(xx: String) = File(dir, "index/$xx.json")
    private fun imageFile(q: String, size: Int) = File(dir, "img/$q-$size.jpg")

    /** The entry already in memory, without any I/O (for the first frame). */
    fun peek(name: String): ArtistPhoto? {
        val k = key(name).ifEmpty { return null }
        return synchronized(shards) { shards[shard(k)] }?.entries?.get(k)
    }

    /** The artist's entry, or null when the base has none (or cannot be reached). */
    suspend fun find(name: String): ArtistPhoto? {
        val k = key(name).ifEmpty { return null }
        return shardEntries(shard(k))[k]
    }

    /** The picture at [size] (one of [SIZES]) as a file on disk, or null. */
    suspend fun image(photo: ArtistPhoto, size: Int): File? {
        if (size !in SIZES || !Q.matches(photo.q)) return null
        val f = imageFile(photo.q, size)
        if (withContext(io) { f.isFile }) return f
        val id = "${photo.q}-$size"
        if (synchronized(missingImages) { id in missingImages }) return null
        return lock("img/$id").withLock {
            if (withContext(io) { f.isFile }) return@withLock f
            val reply = get("$baseUrl/img/$id.jpg", timeoutMs = 30_000) ?: return@withLock null
            if (reply.status == 404) synchronized(missingImages) { missingImages += id }
            val body = reply.body
            if (reply.status != 200 || body.size < 4 || body[0] != 0xFF.toByte() || body[1] != 0xD8.toByte()) return@withLock null
            withContext(io) { write(f, body) }
            f.takeIf { it.isFile }
        }
    }

    /** Forget everything, on disk too. */
    fun clear() {
        synchronized(shards) { shards.clear() }
        synchronized(missingImages) { missingImages.clear() }
        dir.deleteRecursively()
    }

    private suspend fun shardEntries(xx: String): Map<String, ArtistPhoto> {
        fresh(xx)?.let { return it.entries }
        return lock("index/$xx").withLock {
            fresh(xx)?.let { return@withLock it.entries }
            val t = now()
            val file = shardFile(xx)
            // A copy on disk younger than a week needs no request.
            val onDisk: Map<String, ArtistPhoto>? = withContext(io) {
                if (file.isFile) runCatching { parseShard(file.readText()) }.getOrNull() else null
            }
            val diskAge = withContext(io) { if (file.isFile) t - file.lastModified() else Long.MAX_VALUE }
            if (onDisk != null && diskAge in 0 until SHARD_TTL_MS) {
                return@withLock remember(xx, Shard(onDisk, file.lastModified(), complete = true))
            }
            val reply = get("$baseUrl/index/$xx.json", timeoutMs = 15_000)
            val fetched: Map<String, ArtistPhoto>? = when (reply?.status) {
                200 -> runCatching { parseShard(reply.text) }.getOrNull()
                404 -> emptyMap() // no artist of the base falls in this shard
                else -> null
            }
            if (fetched != null) {
                withContext(io) {
                    write(file, if (reply!!.status == 200) reply.body else "{}".toByteArray())
                    file.setLastModified(t)
                }
                remember(xx, Shard(fetched, t, complete = true))
            } else {
                // Unreachable: the old copy, however old, and no new request for a while.
                remember(xx, Shard(onDisk.orEmpty(), t, complete = false))
            }
        }
    }

    private fun fresh(xx: String): Shard? {
        val s = synchronized(shards) { shards[xx] } ?: return null
        val age = now() - s.checkedAt
        return s.takeIf { age in 0 until if (s.complete) SHARD_TTL_MS else RETRY_MS }
    }

    private fun remember(xx: String, s: Shard): Map<String, ArtistPhoto> {
        synchronized(shards) { shards[xx] = s }
        return s.entries
    }

    private suspend fun get(url: String, timeoutMs: Int): HttpResult? = try {
        withContext(io) { transport.execute(HttpRequest("GET", url, timeoutMs = timeoutMs)) }
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        null // no network, a timeout, a bad answer: no photo this time
    }

    private fun write(target: File, bytes: ByteArray) {
        target.parentFile?.mkdirs()
        val tmp = File(target.path + ".tmp")
        tmp.writeBytes(bytes)
        if (!tmp.renameTo(target)) {
            target.delete()
            tmp.renameTo(target)
        }
    }

    companion object {
        const val BASE_URL = "https://hap.65-21-84-201.sslip.io/v1"

        /** A row, a tile, a small avatar. */
        const val SMALL = 128

        /** The artist screen's portrait. */
        const val LARGE = 512
        val SIZES = listOf(SMALL, LARGE)

        const val SHARD_TTL_MS = 7L * 24 * 3600 * 1000
        const val RETRY_MS = 10L * 60 * 1000

        private val Q = Regex("Q[0-9]+")
        private val MARKS = Regex("\\p{M}+")

        /**
         * The base's key of a name: decomposed, accents dropped, lower case, letters and
         * digits only ("Björk" -> "bjork"). The same as tools/artistbase/build_base.py.
         */
        fun key(name: String): String =
            Normalizer.normalize(name, Normalizer.Form.NFKD).replace(MARKS, "").lowercase().filter { it.isLetterOrDigit() }

        /** The shard of a key: the first byte of SHA-1 of its UTF-8, in lower-case hex. */
        fun shard(key: String): String =
            "%02x".format(MessageDigest.getInstance("SHA-1").digest(key.toByteArray(Charsets.UTF_8))[0])

        /** A shard's entries; one entry that does not read is skipped, not the shard. */
        fun parseShard(text: String): Map<String, ArtistPhoto> {
            val root = parseJson(text) as? JsonObject ?: throw IllegalArgumentException("not a shard")
            return root.entries.mapNotNull { (k, v) ->
                val o = v as? JsonObject ?: return@mapNotNull null
                val q = o.str("q")
                if (!Q.matches(q)) return@mapNotNull null
                k to ArtistPhoto(q, o.str("a"), o.str("l"), o.str("s"))
            }.toMap()
        }
    }
}
