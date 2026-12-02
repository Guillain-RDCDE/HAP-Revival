package org.haprevival.android.data

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.LruCache
import androidx.palette.graphics.Palette
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.haprevival.hapkit.HapEndpoint
import org.haprevival.hapkit.HttpRequest
import org.haprevival.hapkit.Priority
import org.haprevival.hapkit.UrlConnectionTransport
import java.io.File
import java.io.IOException
import java.security.MessageDigest

/**
 * Cover art, from the player only, through its request gate.
 *
 * Covers are served by the same daemon as everything else, so they queue behind
 * controls and status polls ([Priority.IMAGE]). A cover that scrolls away before its
 * turn is never asked for. Covers are kept on disk by their opaque id, which the
 * player reuses everywhere (now playing and catalogue alike).
 */
class ArtworkLoader(private val context: Context, private val session: PlayerSession) {
    private val transport = UrlConnectionTransport()
    private val memory = object : LruCache<String, Bitmap>((Runtime.getRuntime().maxMemory() / 8).toInt()) {
        override fun sizeOf(key: String, value: Bitmap) = value.allocationByteCount
    }
    private val colors = LruCache<String, Int>(512)
    private val inFlight = HashMap<String, Mutex>()
    private val failed = HashMap<String, Long>()

    private val dir: File get() = File(context.cacheDir, "art").apply { mkdirs() }

    private fun keyOf(url: String): String = HapEndpoint.coverIdOf(url) ?: MessageDigest.getInstance("SHA-1")
        .digest(url.toByteArray()).joinToString("") { "%02x".format(it) }

    fun cached(url: String, sizePx: Int): Bitmap? = memory.get("$url@${bucket(sizePx)}")

    private fun bucket(px: Int) = when {
        px <= 160 -> 160
        px <= 360 -> 360
        else -> 720
    }

    /** The cover at about [sizePx], or null when the player has none. */
    suspend fun load(url: String, sizePx: Int): Bitmap? {
        val b = bucket(sizePx)
        val memKey = "$url@$b"
        memory.get(memKey)?.let { return it }
        val key = keyOf(url)
        synchronized(failed) { failed[key]?.let { if (System.currentTimeMillis() - it < 60_000) return null } }
        val lock = synchronized(inFlight) { inFlight.getOrPut(key) { Mutex() } }
        return lock.withLock {
            memory.get(memKey)?.let { return@withLock it }
            val file = File(dir, key)
            if (!file.isFile) {
                val bytes = fetch(url) ?: run {
                    synchronized(failed) { failed[key] = System.currentTimeMillis() }
                    return@withLock null
                }
                withContext(Dispatchers.IO) {
                    val tmp = File(dir, "$key.tmp")
                    tmp.writeBytes(bytes)
                    tmp.renameTo(file)
                }
            }
            val bmp = withContext(Dispatchers.IO) { decode(file, b) } ?: return@withLock null
            memory.put(memKey, bmp)
            bmp
        }
    }

    private suspend fun fetch(url: String): ByteArray? {
        val hap = session.hap ?: return null
        val target = hap.endpoint.normalizeArtUrl(url) ?: return null
        val host = runCatching { java.net.URI(target).host }.getOrNull() ?: return null
        if (!HapEndpoint.isLocalHost(host)) return null
        return try {
            val reply = hap.gate.withPermit(Priority.IMAGE, "cover") {
                withContext(Dispatchers.IO) { transport.execute(HttpRequest("GET", target, timeoutMs = 30_000)) }
            }
            if (reply.status == 200 && reply.body.size > 64) reply.body else null
        } catch (e: IOException) {
            null
        }
    }

    private fun decode(file: File, target: Int): Bitmap? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(file.path, bounds)
        if (bounds.outWidth <= 0) {
            file.delete()
            return null
        }
        var sample = 1
        while (bounds.outWidth / (sample * 2) >= target && bounds.outHeight / (sample * 2) >= target) sample *= 2
        return BitmapFactory.decodeFile(file.path, BitmapFactory.Options().apply { inSampleSize = sample })
    }

    /** A dark-friendly dominant colour of a cover, for gradients. */
    suspend fun colorOf(url: String): Int? {
        val key = keyOf(url)
        colors.get(key)?.let { return it }
        val bmp = load(url, 160) ?: return null
        val c = withContext(Dispatchers.Default) {
            val p = Palette.from(bmp).maximumColorCount(16).generate()
            p.getVibrantColor(p.getDominantColor(0xFF333340.toInt())).let { v -> p.getDarkVibrantColor(v).takeIf { p.darkVibrantSwatch != null && p.vibrantSwatch == null } ?: v }
        }
        colors.put(key, c)
        return c
    }

    fun clear() {
        memory.evictAll()
        colors.evictAll()
        synchronized(failed) { failed.clear() }
        dir.listFiles()?.forEach { it.delete() }
    }
}
