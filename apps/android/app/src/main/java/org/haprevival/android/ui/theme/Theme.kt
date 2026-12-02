package org.haprevival.android.ui.theme

import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/** HAP Revival's palette: warm hi-fi gold and ember on a deep charcoal field. */
object Hap {
    val Background = Color(0xFF0B0B0E)
    val Surface = Color(0xFF141418)
    val SurfaceHigh = Color(0xFF1C1C22)
    val SurfaceHighest = Color(0xFF26262E)
    val Outline = Color(0xFF2E2E37)
    val OnSurface = Color(0xFFF4F4F6)
    val Muted = Color(0xFFA6A6B2)
    val Faint = Color(0xFF6E6E7A)
    val Gold = Color(0xFFF2B23D)
    val GoldSoft = Color(0xFFF6C96E)
    val Ember = Color(0xFFE0793A)
    val OnGold = Color(0xFF1A1206)
    val Danger = Color(0xFFFF6B6B)

    val BrandGradient = Brush.linearGradient(listOf(GoldSoft, Gold, Ember))

    /** Placeholder art tints, picked by name so a cover-less album keeps its colour. */
    val Placeholders = listOf(
        Color(0xFF5B3A8C), Color(0xFF1E6F6A), Color(0xFF8C3A4F), Color(0xFF2F4F8C),
        Color(0xFF7A5A2A), Color(0xFF3F6E3A), Color(0xFF6A2F7A), Color(0xFF2A5F7A),
    )

    /** Category tiles on the Search screen. */
    val Tiles = listOf(
        Color(0xFFB8572E), Color(0xFF5A3FA8), Color(0xFF1F7A5C), Color(0xFFA83E64),
        Color(0xFF2D5FA8), Color(0xFF8A6A1E), Color(0xFF6B2FA0), Color(0xFF1E6E8A), Color(0xFF9A3A2A),
    )
}

private val scheme = darkColorScheme(
    primary = Hap.Gold,
    onPrimary = Hap.OnGold,
    primaryContainer = Color(0xFF3A2A0C),
    onPrimaryContainer = Hap.GoldSoft,
    secondary = Hap.Ember,
    onSecondary = Hap.OnGold,
    tertiary = Hap.GoldSoft,
    background = Hap.Background,
    onBackground = Hap.OnSurface,
    surface = Hap.Background,
    onSurface = Hap.OnSurface,
    surfaceVariant = Hap.SurfaceHigh,
    onSurfaceVariant = Hap.Muted,
    surfaceContainerLowest = Hap.Background,
    surfaceContainerLow = Hap.Surface,
    surfaceContainer = Hap.Surface,
    surfaceContainerHigh = Hap.SurfaceHigh,
    surfaceContainerHighest = Hap.SurfaceHighest,
    inverseSurface = Hap.OnSurface,
    inverseOnSurface = Hap.Background,
    outline = Hap.Outline,
    outlineVariant = Hap.Outline,
    error = Hap.Danger,
)

private val base = Typography()

private val type = Typography(
    displaySmall = base.displaySmall.copy(fontWeight = FontWeight.Black, letterSpacing = (-1).sp),
    headlineLarge = base.headlineLarge.copy(fontWeight = FontWeight.Black, letterSpacing = (-0.8).sp),
    headlineMedium = base.headlineMedium.copy(fontWeight = FontWeight.ExtraBold, letterSpacing = (-0.6).sp),
    headlineSmall = base.headlineSmall.copy(fontWeight = FontWeight.ExtraBold, letterSpacing = (-0.4).sp),
    titleLarge = base.titleLarge.copy(fontWeight = FontWeight.Bold, letterSpacing = (-0.3).sp),
    titleMedium = base.titleMedium.copy(fontWeight = FontWeight.Bold),
    titleSmall = base.titleSmall.copy(fontWeight = FontWeight.SemiBold),
    bodyLarge = base.bodyLarge,
    bodyMedium = base.bodyMedium,
    bodySmall = base.bodySmall.copy(color = Hap.Muted),
    labelLarge = base.labelLarge.copy(fontWeight = FontWeight.SemiBold),
    labelMedium = base.labelMedium.copy(fontWeight = FontWeight.SemiBold),
    labelSmall = base.labelSmall.copy(fontWeight = FontWeight.Bold, letterSpacing = 0.6.sp),
)

val SectionTitle = TextStyle(fontSize = 22.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = (-0.4).sp)

@Composable
fun HapTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = scheme, typography = type) {
        // Text drawn outside a Surface would otherwise default to black on this dark UI.
        CompositionLocalProvider(LocalContentColor provides Hap.OnSurface, content = content)
    }
}
