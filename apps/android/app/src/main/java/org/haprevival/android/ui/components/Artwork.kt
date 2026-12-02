package org.haprevival.android.ui.components

import android.graphics.Bitmap
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Album
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.Shape
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.unit.dp
import org.haprevival.android.HapApp
import org.haprevival.android.ui.theme.Hap
import kotlin.math.abs

/** The URL of a cover id on the connected player. */
fun coverUrl(coverId: String?): String? = coverId?.let { HapApp.instance.session.hap?.endpoint?.coverArtUrl(it) }

fun placeholderBrush(seed: String): Brush {
    val h = abs(seed.hashCode())
    val a = Hap.Placeholders[h % Hap.Placeholders.size]
    val b = Hap.Placeholders[(h / 7 + 3) % Hap.Placeholders.size]
    return Brush.linearGradient(listOf(a, b.copy(alpha = 0.85f).compositeOver(Color.Black)))
}

private fun Color.compositeOver(bg: Color): Color = Color(
    red = red * alpha + bg.red * (1 - alpha),
    green = green * alpha + bg.green * (1 - alpha),
    blue = blue * alpha + bg.blue * (1 - alpha),
)

/** The bitmap for [url], loaded once through the player's gate. */
@Composable
fun rememberCover(url: String?, sizePx: Int): Bitmap? {
    val loader = HapApp.instance.artwork
    var bmp by remember(url, sizePx) { mutableStateOf(url?.let { loader.cached(it, sizePx) }) }
    LaunchedEffect(url, sizePx) {
        if (url != null && bmp == null) bmp = loader.load(url, sizePx)
    }
    return bmp
}

/** Album art with a coloured placeholder that fades into the real cover. */
@Composable
fun Cover(
    url: String?,
    seed: String,
    modifier: Modifier = Modifier,
    shape: Shape = RoundedCornerShape(6.dp),
    sizePx: Int = 360,
    icon: ImageVector = Icons.Rounded.Album,
) {
    val bmp = rememberCover(url, sizePx)
    val shown by animateFloatAsState(if (bmp != null) 1f else 0f, tween(260), label = "cover")
    Box(modifier.clip(shape).background(placeholderBrush(seed))) {
        if (shown < 1f) {
            Icon(
                icon, contentDescription = null, tint = Color.White.copy(alpha = 0.45f),
                modifier = Modifier.align(Alignment.Center).fillMaxSize(0.36f),
            )
        }
        bmp?.let {
            Image(
                it.asImageBitmap(), contentDescription = null, contentScale = ContentScale.Crop,
                filterQuality = FilterQuality.Medium, modifier = Modifier.fillMaxSize().alpha(shown),
            )
        }
    }
}

/** A cover's dominant colour, for gradients behind headers and the player. */
@Composable
fun rememberCoverColor(url: String?, fallback: Color = Hap.SurfaceHighest): Color {
    val c by produceState<Color?>(null, url) {
        value = url?.let { HapApp.instance.artwork.colorOf(it) }?.let { Color(it) }
    }
    return c ?: fallback
}
