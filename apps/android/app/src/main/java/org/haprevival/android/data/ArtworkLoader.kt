package org.haprevival.android.data

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.LruCache
import androidx.palette.graphics.Palette
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.haprevival.hapkit.CoverBatch
import org.haprevival.hapkit.Hap
import org.haprevival.hapkit.HapEndpoint
import org.haprevival.hapkit.HttpRequest
import org.haprevival.hapkit.Priority
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.security.MessageDigest

/**
 * Covers, kept for good and never asked for twice.
 *
 * - **At once**: the 46 px thumbnail the player keeps in its database, shown blurred.
 * - **When on screen**: the full cover, fetched through the player's one request line
 *   ([Priority.IMAGE]; a cover that scrolls away before its turn is never asked for), then
 *   downsampled to 180, 400 and 1400 px, written as JPEG. The original is never kept,
 *   and the player is never asked for the same cover again: a cover it does not have is
 *   remembered as such. The player has no size parameter (Sony's app scales on the phone too).
 * - **Storage** is unlimited by default; with a limit (Settings), the least recently shown
 *   covers go first.
 *
 * Covers are keyed by their opaque id (`A` + the album id in hex), the same in now playing
 * and in the catalogue.
 */
class ArtworkLoader(private val context: Context, private val session: PlayerSession, private val prefs: Prefs) {
    private val memory = object : LruCache<String, Bitmap>((Runtime.getRuntime().maxMemory() / 8).toInt()) {
        override fun sizeOf(key: String, value: Bitmap) = value.allocationByteCount
    }
    private val thumbs = LruCache<String, Bitmap>(600)
    private val colors = LruCache<String, Int>(512)
    private val locks = HashMap<String, Mutex>()

    private val root: File get() = File(context.filesDir, "covers").apply { mkdirs() }

    /** One folder per player: two players (or the demo) number their albums alike. */
    private fun dir(host: String?): File = File(root, (host ?: "_").replace(Regex("[^A-Za-z0-9._-]"), "_")).apply { mkdirs() }

    private fun hostOf(url: String): String? = runCatching { java.net.URI(url).host }.getOrNull()

    private val currentHost: String? get() = session.hap?.endpoint?.host

    private val _revision = MutableStateFlow(0)

    /** Bumped when covers were removed or invalidated, so screens ask again. */
    val revision: StateFlow<Int> = _revision.asStateFlow()

    private fun keyOf(url: String): String = HapEndpoint.coverIdOf(url) ?: MessageDigest.getInstance("SHA-1")
        .digest(url.toByteArray()).joinToString("") { "%02x".format(it) }

    private fun file(host: String?, key: String, size: Int) = File(dir(host), "$key-$size.jpg")
    private fun missing(host: String?, key: String) = File(dir(host), "$key.none")

    fun cached(url: String, sizePx: Int): Bitmap? = memory.get("${hostOf(url)}/${keyOf(url)}@${bucket(sizePx)}")

    /** True when this cover is on the phone (or known to be missing): no request needed. */
    fun isSettled(coverId: String, host: String? = currentHost): Boolean =
        file(host, coverId, SIZES.last()).isFile || missing(host, coverId).isFile

    /** The cover at about [sizePx], or null when the player has none. */
    suspend fun load(url: String, sizePx: Int, priority: Priority = Priority.IMAGE): Bitmap? {
        val b = bucket(sizePx)
        val key = keyOf(url)
        val host = hostOf(url)
        val memKey = "$host/$key@$b"
        memory.get(memKey)?.let { return it }
        val onDisk = file(host, key, b)
        if (!onDisk.isFile) {
            if (missing(host, key).isFile) return null
            if (!fetchAndStore(url, key, priority)) return null
        }
        val bmp = withContext(Dispatchers.IO) {
            onDisk.setLastModified(System.currentTimeMillis())
            BitmapFactory.decodeFile(onDisk.path)
        } ?: return null
        memory.put(memKey, bmp)
        return bmp
    }

    /** Fetch one cover for the library download: stored, nothing decoded for display. */
    suspend fun prefetch(coverId: String, hap: Hap): CoverBatch.Fetch {
        if (isSettled(coverId, hap.endpoint.host)) return CoverBatch.Fetch.STORED
        val ok = fetchAndStore(hap.endpoint.coverArtUrl(coverId), coverId, Priority.PREFETCH, hap)
        return when {
            ok -> CoverBatch.Fetch.STORED
            isSettled(coverId, hap.endpoint.host) -> CoverBatch.Fetch.MISSING
            else -> CoverBatch.Fetch.FAILED
        }
    }

    /** One request at most per cover, ever: the per-cover lock, then the files decide. */
    private suspend fun fetchAndStore(url: String, key: String, priority: Priority, via: Hap? = null): Boolean {
        val hap0 = via ?: session.hap ?: return false
        val host = hap0.endpoint.host
        val lock = synchronized(locks) { locks.getOrPut("$host/$key") { Mutex() } }
        return lock.withLock {
            if (file(host, key, SIZES.last()).isFile) return@withLock true
            if (missing(host, key).isFile) return@withLock false
            val hap = hap0
            val target = hap.endpoint.normalizeArtUrl(url) ?: return@withLock false
            val host = runCatching { java.net.URI(target).host }.getOrNull() ?: return@withLock false
            if (host != org.haprevival.hapkit.DemoPlayer.HOST && !HapEndpoint.isLocalHost(host)) return@withLock false
            val reply = try {
                hap.gate.withPermit(priority, "cover") {
                    withContext(Dispatchers.IO) { hap.transport.execute(HttpRequest("GET", target, timeoutMs = 30_000)) }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: IOException) {
                return@withLock false // the player did not answer: ask again another time
            }
            if (reply.status == 404 || (reply.status == 200 && reply.body.size <= 64)) {
                withContext(Dispatchers.IO) { missing(host, key).createNewFile() }
                return@withLock false
            }
            if (reply.status != 200) return@withLock false
            val ok = withContext(Dispatchers.Default) { storeSizes(host, key, reply.body) }
            if (!ok) withContext(Dispatchers.IO) { missing(host, key).createNewFile() }
            enforceCap()
            ok
        }
    }

    /** Decode the original once and write the three sizes; the original is then dropped. */
    private fun storeSizes(host: String, key: String, bytes: ByteArray): Boolean {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
        if (bounds.outWidth <= 0) return false
        var sample = 1
        val largest = SIZES.last()
        while (bounds.outWidth / (sample * 2) >= largest && bounds.outHeight / (sample * 2) >= largest) sample *= 2
        val original = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, BitmapFactory.Options().apply { inSampleSize = sample }) ?: return false
        try {
            for (size in SIZES.reversed()) {
                val longest = maxOf(original.width, original.height)
                val scaled = if (longest > size) {
                    val f = size.toFloat() / longest
                    Bitmap.createScaledBitmap(original, (original.width * f).toInt().coerceAtLeast(1), (original.height * f).toInt().coerceAtLeast(1), true)
                } else {
                    original
                }
                val tmp = File(dir(host), "$key-$size.tmp")
                FileOutputStream(tmp).use { scaled.compress(Bitmap.CompressFormat.JPEG, 88, it) }
                tmp.renameTo(file(host, key, size))
                if (scaled !== original) scaled.recycle()
            }
        } finally {
            original.recycle()
        }
        return true
    }

    /** The player's 46 px thumbnail of an album, from the database copy (no request). */
    suspend fun thumbnail(albumId: Long, library: LibraryRepository): Bitmap? {
        val key = "$currentHost/$albumId"
        thumbs.get(key)?.let { return it }
        val bytes = library.thumbnail(albumId) ?: return null
        val bmp = withContext(Dispatchers.Default) { BitmapFactory.decodeByteArray(bytes, 0, bytes.size) } ?: return null
        thumbs.put(key, bmp)
        return bmp
    }

    fun cachedThumbnail(albumId: Long): Bitmap? = thumbs.get("$currentHost/$albumId")

    /** A dark-friendly dominant colour of a cover, for gradients. */
    suspend fun colorOf(url: String): Int? {
        val key = hostOf(url) + "/" + keyOf(url)
        colors.get(key)?.let { return it }
        val bmp = load(url, 160) ?: return null
        val c = withContext(Dispatchers.Default) {
            val p = Palette.from(bmp).maximumColorCount(16).generate()
            p.getVibrantColor(p.getDominantColor(0xFF333340.toInt())).let { v ->
                p.getDarkVibrantColor(v).takeIf { p.darkVibrantSwatch != null && p.vibrantSwatch == null } ?: v
            }
        }
        colors.put(key, c)
        return c
    }

    /** The player changed these albums: their covers will be fetched again, once. */
    fun invalidate(coverIds: Collection<String>) {
        if (coverIds.isEmpty()) return
        val host = currentHost
        coverIds.forEach { id ->
            SIZES.forEach { s -> file(host, id, s).delete(); memory.remove("$host/$id@$s") }
            missing(host, id).delete()
            colors.remove("$host/$id")
        }
        _revision.value++
    }

    /** How many of [coverIds] need no request any more. */
    suspend fun countSettled(coverIds: List<String>, host: String? = currentHost): Int =
        withContext(Dispatchers.IO) { coverIds.count { isSettled(it, host) } }

    suspend fun usedBytes(): Long = withContext(Dispatchers.IO) { root.walkTopDown().filter { it.isFile }.sumOf { it.length() } }

    /** With a size limit, the least recently shown covers go first (all three sizes together). */
    private suspend fun enforceCap() {
        val capMb = prefs.coverCapMb
        if (capMb <= 0) return
        withContext(Dispatchers.IO) {
            val files = root.walkTopDown().filter { it.isFile && it.name.endsWith(".jpg") }.toList()
            var total = files.sumOf { it.length() }
            val cap = capMb.toLong() shl 20
            if (total <= cap) return@withContext
            val byCover = files.groupBy { it.parentFile?.name + "/" + it.name.substringBeforeLast('-') }
                .entries.sortedBy { (_, fs) -> fs.maxOf { it.lastModified() } }
            for ((_, fs) in byCover) {
                if (total <= cap) break
                fs.forEach { total -= it.length(); it.delete() }
            }
            memory.evictAll()
        }
    }

    suspend fun applyCap() {
        enforceCap()
        _revision.value++
    }

    fun clear() {
        memory.evictAll()
        thumbs.evictAll()
        colors.evictAll()
        root.deleteRecursively()
        _revision.value++
    }

    companion object {
        /** The sizes kept: a row, a card or a grid tile, and Now Playing on a large phone. */
        val SIZES = listOf(180, 400, 1400)

        fun bucket(px: Int) = SIZES.firstOrNull { px <= it } ?: SIZES.last()
    }
}
