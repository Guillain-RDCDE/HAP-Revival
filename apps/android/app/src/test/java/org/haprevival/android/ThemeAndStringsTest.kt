package org.haprevival.android

import org.haprevival.android.ui.screens.albumGroups
import org.haprevival.android.ui.theme.Palette
import org.haprevival.android.ui.theme.Rgb
import org.haprevival.android.ui.theme.ThemeId
import org.haprevival.hapkit.Album
import org.haprevival.hapkit.Track
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class ThemeAndStringsTest {
    private val failures = mutableListOf<String>()

    private fun check(p: Palette, name: String) {
        for ((label, text) in listOf("text" to p.text, "secondary" to p.secondaryText, "tertiary" to p.tertiaryText, "accent" to p.accent)) {
            for ((bgName, bg) in listOf("background" to p.background, "surface" to p.surface, "elevated" to p.elevated)) {
                val r = text.contrast(bg)
                if (r < 4.5) failures += "$name: $label on $bgName is %.2f:1".format(r)
            }
        }
        // Tiles and placeholders: their title in the text colour, their symbol in the accent.
        for ((label, tile) in listOf("tile" to p.tile, "tileAlt" to p.tileAlt)) {
            val t = p.text.contrast(tile)
            if (t < 4.5) failures += "$name: text on $label is %.2f:1".format(t)
            val s = p.accent.contrast(tile)
            if (s < 3.0) failures += "$name: accent symbol on $label is %.2f:1".format(s)
        }
        for ((label, accent) in listOf("accent" to p.accent, "accent2" to p.accent2)) {
            val r = p.onAccent.contrast(accent)
            if (r < 4.5) failures += "$name: text on $label is %.2f:1".format(r)
        }
    }

    @Test
    fun `every theme reads at WCAG AA`() {
        assertEquals(13, ThemeId.entries.size)
        assertTrue(ThemeId.entries.any { it.isLight })
        ThemeId.entries.forEach { check(it.palette(), it.name) }
        assertTrue(failures.joinToString("\n"), failures.isEmpty())
    }

    @Test
    fun `the album theme is readable whatever the cover`() {
        listOf(0xFFFFFFL, 0x000000L, 0xFF0000L, 0x00FF00L, 0x0000FFL, 0xFFFF00L, 0x7F7F7FL, 0x20103AL, 0xE8D8C0L, 0x0A4F2CL)
            .forEach { check(ThemeId.albumPalette(Rgb(it)), "album %06X".format(it)) }
        assertTrue(failures.joinToString("\n"), failures.isEmpty())
    }

    @Test
    fun `a list groups by album in its own order`() {
        val tracks = listOf(
            Track(1, "a", albumId = 10, album = "Ten"), Track(2, "b", albumId = 20, album = "Twenty"),
            Track(3, "c", albumId = 10, album = "Ten"), Track(4, "d", albumId = 0),
        )
        val groups = albumGroups(tracks) { id -> if (id == 20L) Album(20, "Twenty (known)") else null }
        assertEquals(listOf(10L, 20L), groups.map { it.album.id })
        assertEquals(listOf(1L, 3L), groups[0].tracks.map { it.id })
        assertEquals("Twenty (known)", groups[1].album.name)
    }

    @Test
    fun `the eight languages have the same strings`() {
        fun keys(dir: String): Set<String> =
            Regex("""<(string|plurals) name="([^"]+)"(?! translatable="false")""").findAll(File("src/main/res/$dir/strings.xml").readText()).map { it.groupValues[2] }.toSet()
        val en = keys("values")
        for (lang in listOf("fr", "de", "es", "it", "ja", "ru", "b+zh+Hans")) {
            val other = keys("values-$lang")
            assertTrue("values-$lang: missing ${en - other}, extra ${other - en}", en == other)
        }
    }

    @Test
    fun `translations keep the placeholders and the plural forms`() {
        fun entries(dir: String): Map<String, String> =
            Regex("""<(string|plurals) name="([^"]+)">(.*?)</\1>""", RegexOption.DOT_MATCHES_ALL)
                .findAll(File("src/main/res/$dir/strings.xml").readText()).associate { it.groupValues[2] to it.groupValues[3] }
        fun placeholders(text: String) = Regex("""%(\d+\$)?[sd]|%%""").findAll(text).map { it.value }.toSet()
        fun quantities(text: String) = Regex("""quantity="(\w+)"""").findAll(text).map { it.groupValues[1] }.toSet()
        val en = entries("values")
        for (lang in listOf("ru", "b+zh+Hans")) {
            for ((key, text) in entries("values-$lang")) {
                assertEquals("values-$lang: $key", placeholders(en.getValue(key)), placeholders(text))
            }
        }
        for (key in listOf("n_tracks", "n_albums")) {
            assertEquals(setOf("one", "few", "many", "other"), quantities(entries("values-ru").getValue(key)))
            assertEquals(setOf("other"), quantities(entries("values-b+zh+Hans").getValue(key)))
        }
    }
}
