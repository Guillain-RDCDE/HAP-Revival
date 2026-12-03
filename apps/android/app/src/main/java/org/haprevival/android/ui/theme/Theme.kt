package org.haprevival.android.ui.theme

import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import org.haprevival.android.R
import kotlin.math.pow

/** An sRGB colour as numbers, so contrast can be checked (WCAG) in a plain JVM test. */
data class Rgb(val r: Double, val g: Double, val b: Double) {
    constructor(hex: Long) : this(((hex shr 16) and 0xFF) / 255.0, ((hex shr 8) and 0xFF) / 255.0, (hex and 0xFF) / 255.0)

    fun mix(other: Rgb, t: Double) = Rgb(r + (other.r - r) * t, g + (other.g - g) * t, b + (other.b - b) * t)

    /** WCAG relative luminance. */
    val luminance: Double
        get() {
            fun lin(c: Double) = if (c <= 0.03928) c / 12.92 else ((c + 0.055) / 1.055).pow(2.4)
            return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
        }

    /** WCAG contrast ratio, 1…21. */
    fun contrast(other: Rgb): Double {
        val a = luminance
        val b = other.luminance
        return (maxOf(a, b) + 0.05) / (minOf(a, b) + 0.05)
    }

    val color: Color get() = Color(r.toFloat(), g.toFloat(), b.toFloat())

    companion object {
        fun of(argb: Int) = Rgb(((argb shr 16) and 0xFF) / 255.0, ((argb shr 8) and 0xFF) / 255.0, (argb and 0xFF) / 255.0)
    }
}

/** One look: background, surfaces, text, accent. The iOS app's palettes, value for value. */
data class Palette(
    val background: Rgb,
    val surface: Rgb,
    val elevated: Rgb,
    val text: Rgb,
    val secondaryText: Rgb,
    val tertiaryText: Rgb,
    val accent: Rgb,
    val accent2: Rgb,
    /** Text and icons drawn on the accent (play buttons). */
    val onAccent: Rgb,
    val isLight: Boolean = false,
) {
    /** Tiles and placeholders: the raised surface with a breath of the accent, never a rainbow. */
    val tile: Rgb get() = elevated.mix(accent, if (isLight) 0.10 else 0.12)

    /** A quieter tile shade, so neighbouring placeholders differ a little. */
    val tileAlt: Rgb get() = surface.mix(accent, if (isLight) 0.06 else 0.07)
}

/** The ready-made themes (Settings › Appearance). */
enum class ThemeId(val title: Int) {
    EMBER(R.string.theme_ember), DEEP_BLACK(R.string.theme_deep_black), GRAPHITE(R.string.theme_graphite),
    MIDNIGHT(R.string.theme_midnight), WALNUT(R.string.theme_walnut), VINTAGE(R.string.theme_vintage),
    CHAMPAGNE(R.string.theme_champagne), FOREST(R.string.theme_forest), BURGUNDY(R.string.theme_burgundy),
    PAPER(R.string.theme_paper), DAYLIGHT(R.string.theme_daylight), CONTRAST(R.string.theme_contrast), ALBUM(R.string.theme_album);

    fun palette(albumColor: Rgb? = null): Palette = when (this) {
        EMBER -> p(0x0B0B0F, 0x17171C, 0x26262C, 0xFFFFFF, 0xABABB3, 0x93939B, 0xFF7A3D, 0xFFB547, 0x000000)
        DEEP_BLACK -> p(0x000000, 0x0E0E10, 0x1C1C1F, 0xFFFFFF, 0xABABB0, 0x929297, 0xD7D7DC, 0x8E8E93, 0x000000)
        GRAPHITE -> p(0x1C1D20, 0x26282C, 0x33363B, 0xF4F5F7, 0xB9BCC2, 0xA2A6AD, 0x8BB8FF, 0xB7CFFF, 0x000000)
        MIDNIGHT -> p(0x0A1024, 0x121A35, 0x1C2648, 0xF2F5FF, 0xAEB8D6, 0x97A2C4, 0x7DB0FF, 0xA99BFF, 0x000000)
        WALNUT -> p(0x1E140E, 0x2A1C13, 0x3A281B, 0xFBF3EA, 0xCDB9A6, 0xB8A18C, 0xE8AA5E, 0xF2C98A, 0x000000)
        VINTAGE -> p(0x16181B, 0x24272C, 0x33373D, 0xF1F3F6, 0xBCC1C8, 0xA5ABB3, 0xFFB000, 0xD9DDE3, 0x000000)
        CHAMPAGNE -> p(0x17140F, 0x241F17, 0x332C21, 0xFAF4E8, 0xCFC3AC, 0xB9AB91, 0xE6CC9E, 0xC9A86A, 0x000000)
        FOREST -> p(0x0C1711, 0x13231A, 0x1D3226, 0xEEF7F0, 0xAFC7B6, 0x97B19E, 0x86CC93, 0xC8D98A, 0x000000)
        BURGUNDY -> p(0x1A0A0E, 0x2A1117, 0x3B1A22, 0xFCEFF1, 0xD3B1B7, 0xC0979F, 0xF08292, 0xF0A3A0, 0x000000)
        PAPER -> p(0xF6F1E7, 0xFFFDF8, 0xEAE2D2, 0x1D1A16, 0x514B44, 0x5F5850, 0xA8481A, 0x9C5A1E, 0xFFFFFF, light = true)
        DAYLIGHT -> p(0xF2F3F5, 0xFFFFFF, 0xE4E6EA, 0x111317, 0x4A4F57, 0x575C65, 0x0B5FCC, 0x2C68C0, 0xFFFFFF, light = true)
        CONTRAST -> p(0x000000, 0x0A0A0A, 0x1A1A1A, 0xFFFFFF, 0xE6E6E6, 0xCFCFCF, 0xFFD60A, 0xFFE45C, 0x000000)
        ALBUM -> albumPalette(albumColor ?: ALBUM_FALLBACK)
    }

    val isLight: Boolean get() = this == PAPER || this == DAYLIGHT

    companion object {
        val ALBUM_FALLBACK = Rgb(0x3A4A6B)

        private fun p(bg: Long, s: Long, e: Long, t: Long, t2: Long, t3: Long, a: Long, a2: Long, on: Long, light: Boolean = false) =
            Palette(Rgb(bg), Rgb(s), Rgb(e), Rgb(t), Rgb(t2), Rgb(t3), Rgb(a), Rgb(a2), Rgb(on), light)

        /** Dark surfaces steeped in the album's colour; the accent is the colour, lightened until it reads (WCAG AA). */
        fun albumPalette(c: Rgb): Palette {
            val black = Rgb(0x000000)
            val white = Rgb(0xFFFFFF)
            var accent = c
            var t = 0.0
            while (accent.contrast(c.mix(black, 0.68)) < 4.6 && t < 1) {
                t += 0.05
                accent = c.mix(white, t)
            }
            return Palette(
                background = c.mix(black, 0.86), surface = c.mix(black, 0.78), elevated = c.mix(black, 0.68),
                text = white, secondaryText = Rgb(0xDADADA), tertiaryText = Rgb(0xC6C6C6),
                accent = accent, accent2 = accent.mix(white, 0.3), onAccent = black,
            )
        }

        fun fromName(name: String?): ThemeId = entries.firstOrNull { it.name == name } ?: EMBER
    }
}

/** The theme in force, read by [Hap]: a change redraws whatever uses it. */
object ThemeState {
    var theme by mutableStateOf(ThemeId.EMBER)

    /** Light/dark follows the system: a light theme by day, the chosen dark one at night. */
    var followSystem by mutableStateOf(false)
    var systemIsDark by mutableStateOf(true)

    /** The playing album's colour, for the album theme. */
    var albumColor by mutableStateOf<Rgb?>(null)

    val effective: ThemeId
        get() {
            if (!followSystem) return theme
            if (systemIsDark && theme.isLight) return ThemeId.EMBER
            if (!systemIsDark && !theme.isLight) return ThemeId.PAPER
            return theme
        }

    val palette: Palette get() = effective.palette(albumColor)
}

/**
 * HAP Revival's colours, from the chosen theme. The default, Ember, is the original:
 * near-black surfaces and a warm accent taken from a valve glowing behind a record.
 */
object Hap {
    private val p get() = ThemeState.palette
    val isLight: Boolean get() = p.isLight
    val Background get() = p.background.color
    val Surface get() = p.surface.color
    val SurfaceHigh get() = p.elevated.color
    val SurfaceHighest get() = p.elevated.mix(p.text, 0.06).color
    val Outline get() = p.elevated.mix(p.text, 0.12).color
    val OnSurface get() = p.text.color
    val Muted get() = p.secondaryText.color
    val Faint get() = p.tertiaryText.color
    val Gold get() = p.accent.color
    val GoldSoft get() = p.accent2.color
    val Ember get() = p.accent2.color
    val OnGold get() = p.onAccent.color
    val Danger get() = if (p.isLight) Color(0xFFB3261E) else Color(0xFFFF6B6B)
    val Tile get() = p.tile.color

    val BrandGradient get() = Brush.linearGradient(listOf(GoldSoft, Gold))

    /** A sober placeholder: the tile shade, lifted a little toward the accent by a seed. */
    fun placeholder(seed: Int): List<Color> {
        val h = seed and 0x7FFFFFFF
        return listOf(p.tile.mix(p.accent, (h % 5) * 0.025).color, p.tileAlt.color)
    }

    /** Placeholder tints, picked by name so a cover-less album keeps its shade. */
    val Placeholders: List<Color> get() = (0 until 5).map { p.tile.mix(p.accent, it * 0.025).color }

    /** Category tiles: the same sober shades. */
    val Tiles: List<Color> get() = (0 until 9).map { p.tile.mix(p.accent, (it % 5) * 0.04).color }
}

private val base = Typography()

private fun type(muted: Color) = Typography(
    displaySmall = base.displaySmall.copy(fontWeight = FontWeight.Black, letterSpacing = (-1).sp),
    headlineLarge = base.headlineLarge.copy(fontWeight = FontWeight.Black, letterSpacing = (-0.8).sp),
    headlineMedium = base.headlineMedium.copy(fontWeight = FontWeight.ExtraBold, letterSpacing = (-0.6).sp),
    headlineSmall = base.headlineSmall.copy(fontWeight = FontWeight.ExtraBold, letterSpacing = (-0.4).sp),
    titleLarge = base.titleLarge.copy(fontWeight = FontWeight.Bold, letterSpacing = (-0.3).sp),
    titleMedium = base.titleMedium.copy(fontWeight = FontWeight.Bold),
    titleSmall = base.titleSmall.copy(fontWeight = FontWeight.SemiBold),
    bodyLarge = base.bodyLarge,
    bodyMedium = base.bodyMedium,
    bodySmall = base.bodySmall.copy(color = muted),
    labelLarge = base.labelLarge.copy(fontWeight = FontWeight.SemiBold),
    labelMedium = base.labelMedium.copy(fontWeight = FontWeight.SemiBold),
    labelSmall = base.labelSmall.copy(fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp),
)

val SectionTitle = TextStyle(fontSize = 22.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = (-0.4).sp)

@Composable
fun HapTheme(content: @Composable () -> Unit) {
    val scheme = if (Hap.isLight) {
        lightColorScheme(
            primary = Hap.Gold, onPrimary = Hap.OnGold, secondary = Hap.Ember, onSecondary = Hap.OnGold, tertiary = Hap.GoldSoft,
            background = Hap.Background, onBackground = Hap.OnSurface, surface = Hap.Background, onSurface = Hap.OnSurface,
            surfaceVariant = Hap.SurfaceHigh, onSurfaceVariant = Hap.Muted, surfaceContainerLowest = Hap.Background,
            surfaceContainerLow = Hap.Surface, surfaceContainer = Hap.Surface, surfaceContainerHigh = Hap.SurfaceHigh,
            surfaceContainerHighest = Hap.SurfaceHighest, inverseSurface = Hap.OnSurface, inverseOnSurface = Hap.Background,
            outline = Hap.Outline, outlineVariant = Hap.Outline, error = Hap.Danger,
        )
    } else {
        darkColorScheme(
            primary = Hap.Gold, onPrimary = Hap.OnGold, secondary = Hap.Ember, onSecondary = Hap.OnGold, tertiary = Hap.GoldSoft,
            background = Hap.Background, onBackground = Hap.OnSurface, surface = Hap.Background, onSurface = Hap.OnSurface,
            surfaceVariant = Hap.SurfaceHigh, onSurfaceVariant = Hap.Muted, surfaceContainerLowest = Hap.Background,
            surfaceContainerLow = Hap.Surface, surfaceContainer = Hap.Surface, surfaceContainerHigh = Hap.SurfaceHigh,
            surfaceContainerHighest = Hap.SurfaceHighest, inverseSurface = Hap.OnSurface, inverseOnSurface = Hap.Background,
            outline = Hap.Outline, outlineVariant = Hap.Outline, error = Hap.Danger,
        )
    }
    MaterialTheme(colorScheme = scheme, typography = type(Hap.Muted)) {
        // Text drawn outside a Surface would otherwise default to black.
        CompositionLocalProvider(LocalContentColor provides Hap.OnSurface, content = content)
    }
}
