package org.haprevival.android.data

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.RadialGradient
import android.graphics.Shader
import org.haprevival.hapkit.DemoPlayer
import org.haprevival.hapkit.HttpTransport
import org.haprevival.hapkit.SyntheticLibrary
import java.io.ByteArrayOutputStream
import java.io.File

/**
 * What the built-in demo player serves: the made-up library as a real database file, and
 * a drawn cover for each album. Built once, on first use, in the app's private storage.
 */
object DemoAssets {
    private var transport: DemoPlayer? = null
    private val covers = HashMap<Int, ByteArray>()

    @Synchronized
    fun transport(context: Context): HttpTransport = transport ?: DemoPlayer(
        database = { database(context.applicationContext) },
        cover = { n -> cover(n, 600) },
    ).also { transport = it }

    @Synchronized
    private fun database(context: Context): ByteArray {
        val f = File(context.filesDir, "demo/hdd_browse.db")
        if (!f.isFile || f.length() == 0L) {
            f.parentFile?.mkdirs()
            val tmp = File(f.path + ".tmp")
            AndroidSql.create(tmp).use { db -> SyntheticLibrary.build(db) { n -> cover(n, 46) } }
            File(tmp.path + "-journal").delete()
            tmp.renameTo(f)
        }
        return f.readBytes()
    }

    private val HUES = floatArrayOf(18f, 210f, 280f, 32f, 190f, 140f, 350f, 230f, 95f, 200f, 12f, 40f, 260f, 170f, 320f, 0f)

    /** An abstract cover: a deep gradient, a soft light and a few rings, in the album's hue. */
    @Synchronized
    fun cover(n: Int, size: Int): ByteArray? {
        if (n !in SyntheticLibrary.ALBUMS.indices) return null
        val key = n * 10_000 + size
        covers[key]?.let { return it }
        val hue = HUES[n % HUES.size]
        val sat = if (n == 15) 0f else 0.65f
        val dark = Color.HSVToColor(floatArrayOf(hue, sat, 0.22f))
        val mid = Color.HSVToColor(floatArrayOf((hue + 25) % 360, sat, 0.62f))
        val light = Color.HSVToColor(floatArrayOf((hue + 40) % 360, sat * 0.6f, 0.95f))
        val bmp = Bitmap.createBitmap(size, size, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        val s = size.toFloat()
        val p = Paint(Paint.ANTI_ALIAS_FLAG)
        p.shader = LinearGradient(0f, 0f, s, s, mid, dark, Shader.TileMode.CLAMP)
        c.drawRect(0f, 0f, s, s, p)
        val cx = s * (0.25f + (n % 4) * 0.17f)
        val cy = s * (0.3f + (n % 3) * 0.18f)
        p.shader = RadialGradient(cx, cy, s * 0.55f, light, Color.TRANSPARENT, Shader.TileMode.CLAMP)
        c.drawRect(0f, 0f, s, s, p)
        p.shader = null
        p.style = Paint.Style.STROKE
        p.color = Color.argb(70, 255, 255, 255)
        for (i in 1..(3 + n % 4)) {
            p.strokeWidth = s * 0.006f * i
            c.drawCircle(s * 0.72f, s * 0.72f, s * 0.09f * i, p)
        }
        val out = ByteArrayOutputStream()
        bmp.compress(Bitmap.CompressFormat.JPEG, if (size < 100) 80 else 90, out)
        bmp.recycle()
        return out.toByteArray().also { covers[key] = it }
    }
}
