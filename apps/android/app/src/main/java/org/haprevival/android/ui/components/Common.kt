package org.haprevival.android.ui.components

import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.QueueMusic
import androidx.compose.material.icons.rounded.Explore
import androidx.compose.material.icons.rounded.Favorite
import androidx.compose.material.icons.rounded.History
import androidx.compose.material.icons.rounded.NewReleases
import androidx.compose.material.icons.rounded.Whatshot
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.material.icons.rounded.MoreVert
import androidx.compose.material.icons.rounded.Person
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.haprevival.android.R
import org.haprevival.android.ui.theme.Hap
import org.haprevival.android.ui.theme.SectionTitle
import org.haprevival.hapkit.Album
import org.haprevival.hapkit.AudioFormat
import org.haprevival.hapkit.Playlist
import org.haprevival.hapkit.Track

/** Pressed things shrink a touch, like physical buttons. */
@Composable
fun Modifier.pressable(
    onClick: () -> Unit,
    onLongClick: (() -> Unit)? = null,
    haptic: HapticFeedbackType? = HapticFeedbackType.ContextClick,
    scaleDown: Float = 0.97f,
): Modifier {
    val source = remember { MutableInteractionSource() }
    val pressed by source.collectIsPressedAsState()
    val scale by animateFloatAsState(if (pressed) scaleDown else 1f, spring(stiffness = 900f), label = "press")
    val haptics = LocalHapticFeedback.current
    return this
        .graphicsLayer { scaleX = scale; scaleY = scale }
        .combinedClickable(
            interactionSource = source,
            indication = null,
            onClick = { haptic?.let { haptics.performHapticFeedback(it) }; onClick() },
            onLongClick = onLongClick?.let { lc -> { haptics.performHapticFeedback(HapticFeedbackType.LongPress); lc() } },
        )
}

@OptIn(ExperimentalFoundationApi::class)
@Composable
fun Modifier.rowClick(onClick: () -> Unit, onLongClick: (() -> Unit)? = null): Modifier {
    val haptics = LocalHapticFeedback.current
    return combinedClickable(
        onClick = onClick,
        onLongClick = onLongClick?.let { lc -> { haptics.performHapticFeedback(HapticFeedbackType.LongPress); lc() } },
    )
}

fun formatTime(seconds: Double): String {
    val s = seconds.coerceAtLeast(0.0).toLong()
    val h = s / 3600
    val m = (s % 3600) / 60
    val sec = s % 60
    return if (h > 0) "%d:%02d:%02d".format(h, m, sec) else "%d:%02d".format(m, sec)
}

@Composable
fun formatLength(seconds: Int): String {
    val m = seconds / 60
    return if (m >= 60) stringResource(R.string.duration_hm, m / 60, m % 60) else stringResource(R.string.duration_m, m.coerceAtLeast(1))
}

/** Codec and resolution, e.g. `FLAC 24/96`; gold when it is hi-res. */
@Composable
fun FormatBadge(format: AudioFormat?, modifier: Modifier = Modifier, large: Boolean = false) {
    if (format == null) return
    val hi = format.isHiRes
    val color = if (hi) Hap.Gold else Hap.Muted
    Box(
        modifier
            .clip(RoundedCornerShape(4.dp))
            .border(1.dp, color.copy(alpha = if (hi) 0.9f else 0.45f), RoundedCornerShape(4.dp))
            .background(if (hi) Hap.Gold.copy(alpha = 0.12f) else Color.Transparent)
            .padding(horizontal = if (large) 8.dp else 5.dp, vertical = if (large) 3.dp else 1.dp),
    ) {
        Text(
            if (large) format.longLabel else format.label,
            color = color, fontSize = if (large) 12.sp else 10.sp, fontWeight = FontWeight.Bold, maxLines = 1,
        )
    }
}

/** Three bars dancing while the current track plays, still when paused. */
@Composable
fun EqualizerBars(playing: Boolean, modifier: Modifier = Modifier, color: Color = Hap.Gold) {
    val t = rememberInfiniteTransition(label = "eq")
    val phases = listOf(420, 560, 360)
    val heights = phases.map { d ->
        t.animateFloat(0.25f, 1f, infiniteRepeatable(tween(d), RepeatMode.Reverse), label = "bar")
    }
    Row(modifier.size(16.dp), horizontalArrangement = Arrangement.spacedBy(2.dp), verticalAlignment = Alignment.Bottom) {
        heights.forEachIndexed { i, h ->
            val v = if (playing) h.value else listOf(0.4f, 0.7f, 0.5f)[i]
            Box(Modifier.width(3.dp).fillMaxHeight(v).clip(RoundedCornerShape(1.dp)).background(color))
        }
    }
}

@Composable
fun SectionHeader(title: String, modifier: Modifier = Modifier, action: String? = null, onAction: (() -> Unit)? = null) {
    Row(modifier.fillMaxWidth().padding(start = 16.dp, end = 8.dp, top = 22.dp, bottom = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(title, style = SectionTitle, color = Hap.OnSurface, modifier = Modifier.weight(1f), maxLines = 1, overflow = TextOverflow.Ellipsis)
        if (action != null && onAction != null) {
            Text(
                action, style = MaterialTheme.typography.labelLarge, color = Hap.Muted,
                modifier = Modifier.clip(RoundedCornerShape(50)).pressable(onAction).padding(horizontal = 8.dp, vertical = 4.dp),
            )
        }
    }
}

/** A horizontal shelf of cards. */
@Composable
fun <T> Shelf(items: List<T>, key: (T) -> Any, content: @Composable (T) -> Unit) {
    LazyRow(contentPadding = PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
        items(items, key = key) { content(it) }
    }
}

@Composable
fun AlbumCard(album: Album, onClick: () -> Unit, width: Dp? = 150.dp, subtitle: String = album.artist) {
    // A null width fills the cell it is given (grids), square.
    Column((if (width != null) Modifier.width(width) else Modifier.fillMaxWidth()).pressable(onClick)) {
        Cover(coverUrl(album.coverId), album.name, Modifier.fillMaxWidth().aspectRatio(1f), RoundedCornerShape(8.dp))
        Spacer(Modifier.height(8.dp))
        Text(album.name, style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(subtitle, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
fun TrackCard(track: Track, onClick: () -> Unit, onLongClick: () -> Unit, width: Dp = 150.dp) {
    Column(Modifier.width(width).pressable(onClick, onLongClick)) {
        Box {
            Cover(coverUrl(track.coverId), track.album.ifEmpty { track.name }, Modifier.size(width), RoundedCornerShape(8.dp))
            if (track.format?.isHiRes == true) {
                FormatBadge(track.format, Modifier.align(Alignment.BottomStart).padding(6.dp).background(Color.Black.copy(alpha = 0.55f), RoundedCornerShape(4.dp)))
            }
        }
        Spacer(Modifier.height(8.dp))
        Text(track.name, style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(track.artist, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
fun ArtistCircle(name: String, coverId: String?, onClick: () -> Unit, size: Dp = 120.dp) {
    Column(Modifier.width(size).pressable(onClick), horizontalAlignment = Alignment.CenterHorizontally) {
        Cover(coverUrl(coverId), name, Modifier.size(size), CircleShape, icon = Icons.Rounded.Person)
        Spacer(Modifier.height(8.dp))
        Text(name, style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
fun playlistDisplayName(p: Playlist): String = when (p.id) {
    Playlist.NEWLY_ADDED -> stringResource(R.string.playlist_auto_newly_added)
    Playlist.MOST_PLAYED -> stringResource(R.string.playlist_auto_most_played)
    Playlist.LEAST_PLAYED -> stringResource(R.string.playlist_auto_least_played)
    Playlist.RECENTLY_PLAYED -> stringResource(R.string.playlist_auto_recently_played)
    else -> p.name
}

/** A sober tile with a mark, for what the player has no picture of. */
@Composable
fun PlaylistTile(p: Playlist, modifier: Modifier = Modifier, shape: RoundedCornerShape = RoundedCornerShape(6.dp)) {
    val icon = when (p.id) {
        Playlist.NEWLY_ADDED -> Icons.Rounded.NewReleases
        Playlist.MOST_PLAYED -> Icons.Rounded.Whatshot
        Playlist.LEAST_PLAYED -> Icons.Rounded.Explore
        Playlist.RECENTLY_PLAYED -> Icons.Rounded.History
        else -> Icons.AutoMirrored.Rounded.QueueMusic
    }
    Box(modifier.clip(shape).background(placeholderBrush(p.id.toString() + p.name)), contentAlignment = Alignment.Center) {
        Icon(icon, null, tint = Hap.Gold.copy(alpha = 0.85f), modifier = Modifier.fillMaxSize(0.38f))
    }
}

/**
 * A playlist's picture: four of its albums' covers in a 2×2 mosaic; one cover when it has
 * fewer than four albums; its sober tile while nothing is known.
 */
@Composable
fun PlaylistArt(p: Playlist, modifier: Modifier = Modifier, shape: RoundedCornerShape = RoundedCornerShape(8.dp)) {
    val app = org.haprevival.android.HapApp.instance
    val revision by app.library.playlistRevision.collectAsState()
    val covers by androidx.compose.runtime.produceState(emptyList<String>(), p.id, p.trackCount, revision) {
        value = runCatching { app.library.playlistTracks(p.id) }.getOrDefault(emptyList())
            .filter { it.coverId != null }.distinctBy { it.albumId }.mapNotNull { it.coverId }.take(4)
    }
    when {
        covers.size >= 4 -> Column(modifier.clip(shape)) {
            covers.chunked(2).forEach { row ->
                Row(Modifier.weight(1f)) {
                    row.forEach { id -> Cover(coverUrl(id), id, Modifier.weight(1f).fillMaxSize(), RoundedCornerShape(0.dp), sizePx = 180) }
                }
            }
        }
        covers.isNotEmpty() -> Cover(coverUrl(covers.first()), p.name, modifier, shape, sizePx = 400)
        else -> PlaylistTile(p, modifier, shape)
    }
}

@Composable
fun FavoritesTile(modifier: Modifier = Modifier, shape: RoundedCornerShape = RoundedCornerShape(6.dp)) {
    Box(modifier.clip(shape).background(placeholderBrush("favourites")), contentAlignment = Alignment.Center) {
        Icon(Icons.Rounded.Favorite, null, tint = Hap.Gold, modifier = Modifier.fillMaxSize(0.4f))
    }
}

@Composable
fun PlaylistCard(p: Playlist, onClick: () -> Unit, width: Dp = 150.dp) {
    Column(Modifier.width(width).pressable(onClick)) {
        PlaylistArt(p, Modifier.size(width), RoundedCornerShape(8.dp))
        Spacer(Modifier.height(8.dp))
        Text(playlistDisplayName(p), style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(pluralStringResource(R.plurals.n_tracks, p.trackCount, p.trackCount), style = MaterialTheme.typography.bodySmall, maxLines = 1)
    }
}

enum class Leading { NUMBER, COVER }

/** One track in a list. The current one turns gold, with dancing bars. */
@Composable
fun TrackRow(
    track: Track,
    current: Boolean,
    playing: Boolean,
    onClick: () -> Unit,
    onMore: () -> Unit,
    leading: Leading = Leading.COVER,
    number: Int = track.trackNumber,
    showArtist: Boolean = true,
    modifier: Modifier = Modifier,
    trailing: (@Composable () -> Unit)? = null,
) {
    Row(
        modifier.fillMaxWidth().rowClick(onClick, onMore).padding(start = 16.dp, end = 4.dp, top = 7.dp, bottom = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        when (leading) {
            Leading.COVER -> Box(contentAlignment = Alignment.Center) {
                Cover(coverUrl(track.coverId), track.album.ifEmpty { track.name }, Modifier.size(50.dp), RoundedCornerShape(4.dp), sizePx = 160)
                if (current) {
                    Box(Modifier.size(50.dp).clip(RoundedCornerShape(4.dp)).background(Color.Black.copy(alpha = 0.45f)))
                    EqualizerBars(playing)
                }
            }
            Leading.NUMBER -> Box(Modifier.width(30.dp), contentAlignment = Alignment.Center) {
                if (current) EqualizerBars(playing) else Text(if (number > 0) "$number" else "·", color = Hap.Muted, style = MaterialTheme.typography.bodyMedium)
            }
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(
                track.name, maxLines = 1, overflow = TextOverflow.Ellipsis,
                style = MaterialTheme.typography.bodyLarge.copy(fontWeight = FontWeight.Medium),
                color = if (current) Hap.Gold else Hap.OnSurface,
            )
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (track.isFavorite) {
                    Icon(Icons.Rounded.Favorite, null, tint = Hap.Gold, modifier = Modifier.size(12.dp))
                    Spacer(Modifier.width(4.dp))
                }
                if (track.format?.isHiRes == true || track.format?.isDsd == true) {
                    FormatBadge(track.format)
                    Spacer(Modifier.width(6.dp))
                }
                val sub = if (showArtist) track.artist else (track.format?.takeUnless { it.isHiRes }?.label ?: "")
                Text(sub, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
        }
        if (track.durationSec > 0) {
            Text(formatTime(track.durationSec.toDouble()), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(start = 8.dp))
        }
        IconButton(onClick = onMore) { Icon(Icons.Rounded.MoreVert, stringResource(R.string.cd_more), tint = Hap.Muted) }
        trailing?.invoke()
    }
}

/** A pill-shaped filter chip, gold when selected. */
@Composable
fun Pill(text: String, selected: Boolean, onClick: () -> Unit, modifier: Modifier = Modifier, compact: Boolean = false) {
    val bg by androidx.compose.animation.animateColorAsState(if (selected) Hap.Gold else Hap.SurfaceHighest, label = "pill")
    val fg by androidx.compose.animation.animateColorAsState(if (selected) Hap.OnGold else Hap.OnSurface, label = "pillText")
    Box(
        modifier.clip(RoundedCornerShape(50)).background(bg)
            .pressable(onClick, haptic = HapticFeedbackType.SegmentTick)
            .padding(horizontal = if (compact) 10.dp else 14.dp, vertical = if (compact) 6.dp else 8.dp),
    ) {
        Text(text, color = fg, style = if (compact) MaterialTheme.typography.labelMedium else MaterialTheme.typography.labelLarge, maxLines = 1)
    }
}

/** A thin rounded progress line. */
@Composable
fun ProgressLine(fraction: Float, modifier: Modifier = Modifier, color: Color = Hap.OnSurface, track: Color = Hap.OnSurface.copy(alpha = 0.2f)) {
    Box(modifier.height(2.dp).fillMaxWidth().clip(RoundedCornerShape(1.dp)).background(track)) {
        Box(Modifier.fillMaxHeight().fillMaxWidth(fraction.coerceIn(0f, 1f)).background(color))
    }
}

/** Square helper. */
fun Modifier.square(): Modifier = aspectRatio(1f)
