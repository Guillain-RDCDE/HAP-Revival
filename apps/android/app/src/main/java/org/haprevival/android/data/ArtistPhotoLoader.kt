package org.haprevival.android.data

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.util.LruCache
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.haprevival.hapkit.ArtistPhoto
import org.haprevival.hapkit.ArtistPhotos
import org.haprevival.hapkit.DemoPlayer
import java.io.File

/**
 * Artist portraits from HAP Revival's artist base ([ArtistPhotos]), decoded for the screen.
 *
 * Shards and pictures are kept in the app's cache folder (the system may reclaim it: they are
 * then simply fetched again); decoded pictures are kept in memory while there is room.
 * Nothing here ever reaches the player. The demo asks for nothing: its artists are made up,
 * and it promises that nothing leaves the phone.
 */
class ArtistPhotoLoader(context: Context, private val session: PlayerSession) {
    private val base = ArtistPhotos(File(context.cacheDir, "artists"))
    private val memory = object : LruCache<String, Bitmap>((Runtime.getRuntime().maxMemory() / 16).toInt()) {
        override fun sizeOf(key: String, value: Bitmap) = value.allocationByteCount
    }

    /** The entry already known, for the first frame (no I/O). */
    fun cachedEntry(name: String): ArtistPhoto? = base.peek(name)

    /** The artist's entry in the base, or null (none, or the base cannot be reached). */
    suspend fun entry(name: String): ArtistPhoto? =
        if (session.hap?.endpoint?.host == DemoPlayer.HOST) null else base.find(name)

    fun cachedBitmap(photo: ArtistPhoto, size: Int): Bitmap? = memory.get("${photo.q}-$size")

    /** The portrait at [size] ([ArtistPhotos.SMALL] or [ArtistPhotos.LARGE]), or null. */
    suspend fun bitmap(photo: ArtistPhoto, size: Int): Bitmap? {
        val id = "${photo.q}-$size"
        memory.get(id)?.let { return it }
        val file = base.image(photo, size) ?: return null
        val bmp = withContext(Dispatchers.IO) { BitmapFactory.decodeFile(file.path) } ?: return null
        memory.put(id, bmp)
        return bmp
    }
}
