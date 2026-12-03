package org.haprevival.android.ui.components

import android.graphics.Bitmap
import android.os.Build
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
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.blur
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
import org.haprevival.hapkit.HapEndpoint

/** The URL of a cover id on the connected player. */
fun coverUrl(coverId: String?): String? = coverId?.let { HapApp.instance.session.hap?.endpoint?.coverArtUrl(it) }

/** A sober placeholder in the theme's own shades, varied a little by [seed]. */
fun placeholderBrush(seed: String): Brush = Brush.linearGradient(Hap.placeholder(seed.hashCode()))

/** The album id behind a cover id (`A` + hex), for its database thumbnail. */
fun albumIdOfCover(url: String?): Long? = HapEndpoint.coverIdOf(url)?.takeIf { it.startsWith("A") }?.drop(1)?.toLongOrNull(16)

/**
 * The bitmap for [url]: the full cover, fetched only while this is on screen, through
 * the player's request line. Null until it is there.
 */
@Composable
fun rememberCover(url: String?, sizePx: Int): Bitmap? {
    val loader = HapApp.instance.artwork
    val revision by loader.revision.collectAsState()
    var bmp by remember(url, sizePx, revision) { mutableStateOf(url?.let { loader.cached(it, sizePx) }) }
    LaunchedEffect(url, sizePx, revision) {
        if (url != null && bmp == null) bmp = loader.load(url, sizePx)
    }
    return bmp
}

/** The player's 46 px thumbnail from the database copy: no request, there at once. */
@Composable
fun rememberThumbnail(url: String?): Bitmap? {
    val albumId = albumIdOfCover(url)
    val app = HapApp.instance
    val bmp by produceState(albumId?.let { app.artwork.cachedThumbnail(it) }, albumId) {
        if (value == null && albumId != null) value = app.artwork.thumbnail(albumId, app.library)
    }
    return bmp
}

/**
 * Album art: a sober placeholder, the player's 46 px thumbnail at once (blurred), then the
 * full cover, which fades in when it arrives.
 */
@Composable
fun Cover(
    url: String?,
    seed: String,
    modifier: Modifier = Modifier,
    shape: Shape = RoundedCornerShape(6.dp),
    sizePx: Int = 400,
    icon: ImageVector = Icons.Rounded.Album,
) {
    val bmp = rememberCover(url, sizePx)
    val thumb = rememberThumbnail(url)
    val shown by animateFloatAsState(if (bmp != null) 1f else 0f, tween(260), label = "cover")
    Box(modifier.clip(shape).background(placeholderBrush(seed))) {
        if (thumb != null && shown < 1f) {
            Image(
                thumb.asImageBitmap(), contentDescription = null, contentScale = ContentScale.Crop, filterQuality = FilterQuality.Low,
                modifier = Modifier.fillMaxSize().then(if (Build.VERSION.SDK_INT >= 31) Modifier.blur(6.dp) else Modifier),
            )
        } else if (shown < 1f) {
            Icon(
                icon, contentDescription = null, tint = Hap.OnSurface.copy(alpha = 0.32f),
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
