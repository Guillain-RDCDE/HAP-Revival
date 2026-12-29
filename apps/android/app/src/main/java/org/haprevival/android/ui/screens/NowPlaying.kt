package org.haprevival.android.ui.screens

import android.os.Build
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.spring
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.scaleIn
import androidx.compose.animation.scaleOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.basicMarquee
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Repeat
import androidx.compose.material.icons.rounded.RepeatOne
import androidx.compose.material.icons.rounded.Shuffle
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material.icons.rounded.Bedtime
import androidx.compose.material.icons.rounded.Favorite
import androidx.compose.material.icons.rounded.FavoriteBorder
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.KeyboardArrowDown
import androidx.compose.material.icons.rounded.MoreVert
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.SkipNext
import androidx.compose.material.icons.rounded.SkipPrevious
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.blur
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.haprevival.android.HapApp
import org.haprevival.android.R
import org.haprevival.android.ui.Dest
import org.haprevival.android.ui.LocalActions
import org.haprevival.android.ui.components.Cover
import org.haprevival.android.ui.components.FormatBadge
import org.haprevival.android.ui.components.ProgressLine
import org.haprevival.android.ui.components.SeekBar
import org.haprevival.android.ui.components.SleepTimerPicker
import org.haprevival.android.ui.components.SoundSettingsList
import org.haprevival.android.ui.components.VolumeSteps
import org.haprevival.hapkit.PlaybackState
import org.haprevival.android.ui.components.formatTime
import org.haprevival.android.ui.components.pressable
import org.haprevival.android.ui.components.rememberCover
import org.haprevival.android.ui.components.rememberCoverColor
import org.haprevival.android.ui.components.rememberPosition
import org.haprevival.android.ui.theme.Hap
import org.haprevival.hapkit.NowPlaying

@Composable
fun nowPlayingArtUrl(np: NowPlaying): String? =
    HapApp.instance.session.hap?.endpoint?.normalizeArtUrl(np.coverArtUrl)

/** The colour that tints the player: the cover's, or the one the player itself reports. */
@Composable
fun nowPlayingColor(np: NowPlaying): Color {
    val reported = np.backgroundArgb?.let { Color(it) } ?: Hap.SurfaceHighest
    val c = rememberCoverColor(nowPlayingArtUrl(np), reported)
    val animated by animateColorAsState(c, tween(600), label = "npColor")
    return animated
}

@Composable
fun sourceLabel(np: NowPlaying): String = when {
    np.source.startsWith("usb") -> stringResource(R.string.source_usb)
    np.source == "internal" -> stringResource(R.string.source_internal)
    np.source.isNotEmpty() -> stringResource(R.string.source_streaming, np.source.replaceFirstChar { it.uppercase() })
    else -> ""
}

/** The bar above the navigation: cover, title, play/pause, and a thin progress line. */
@Composable
fun MiniPlayer(modifier: Modifier = Modifier) {
    val session = HapApp.instance.session
    val snap by session.playing.collectAsState()
    val fresh by session.fresh.collectAsState()
    val power by session.power.collectAsState()
    val standby = power == "standby"
    // Nothing claims "playing" before the player has answered since the app came back.
    val np = if (!fresh && snap.np.isPlaying) snap.np.copy(state = PlaybackState.PAUSED) else snap.np
    if (np.title.isEmpty() && !np.hasMedia && !standby) return
    val actions = LocalActions.current
    val position by rememberPosition(snap, 500)
    val tint = lerp(nowPlayingColor(np), Hap.Background, if (Hap.isLight) 0.75f else 0.5f)
    val haptics = LocalHapticFeedback.current
    Box(
        modifier.fillMaxWidth().padding(horizontal = 8.dp).height(60.dp)
            .shadow(12.dp, RoundedCornerShape(10.dp))
            .clip(RoundedCornerShape(10.dp)).background(tint)
            .pressable({ actions.expandPlayer() }, haptic = null, scaleDown = 0.985f)
            .pointerInput(Unit) {
                detectVerticalDragGestures { _, dy -> if (dy < -12) actions.expandPlayer() }
            },
    ) {
        Row(Modifier.fillMaxSize().padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Cover(nowPlayingArtUrl(np), np.album.ifEmpty { np.title }, Modifier.size(44.dp), RoundedCornerShape(6.dp), sizePx = 160)
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                AnimatedContent(np.title, transitionSpec = { fadeIn(tween(220)) togetherWith fadeOut(tween(160)) }, label = "miniTitle") { t ->
                    Text(t, style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                }
                val sub = when {
                    standby -> stringResource(R.string.standby_title)
                    !np.hasMedia -> stringResource(R.string.np_last_played) + if (np.artist.isNotEmpty()) " · " + np.artist else ""
                    else -> np.artist
                }
                Text(sub, style = MaterialTheme.typography.bodySmall.copy(color = Hap.OnSurface.copy(alpha = 0.7f)), maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            if (standby) {
                androidx.compose.material3.TextButton(onClick = { session.wake() }) {
                    Icon(Icons.Rounded.PowerSettingsNew, null, tint = Hap.Gold, modifier = Modifier.size(18.dp))
                    Spacer(Modifier.width(6.dp))
                    Text(stringResource(R.string.power_wake_button), color = Hap.Gold, style = MaterialTheme.typography.labelLarge)
                }
                return@Row
            }
            if (np.isLibraryTrack) {
                IconButton(onClick = {
                    haptics.performHapticFeedback(if (np.isFavorite) HapticFeedbackType.ToggleOff else HapticFeedbackType.ToggleOn)
                    session.toggleCurrentFavorite()
                }) {
                    Icon(
                        if (np.isFavorite) Icons.Rounded.Favorite else Icons.Rounded.FavoriteBorder,
                        stringResource(if (np.isFavorite) R.string.favorite_remove else R.string.favorite_add),
                        tint = if (np.isFavorite) Hap.Gold else Hap.OnSurface,
                    )
                }
            }
            IconButton(onClick = {
                haptics.performHapticFeedback(HapticFeedbackType.ContextClick)
                session.togglePlayPause()
            }) {
                AnimatedContent(np.isPlaying, transitionSpec = { scaleIn() + fadeIn() togetherWith scaleOut() + fadeOut() }, label = "miniPlay") { playing ->
                    Icon(
                        if (playing) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                        stringResource(if (playing) R.string.cd_pause else R.string.cd_play),
                        tint = Hap.OnSurface, modifier = Modifier.size(30.dp),
                    )
                }
            }
        }
        val frac = if (np.durationSec > 0 && np.hasMedia) (position / np.durationSec).toFloat() else 0f
        if (!standby) ProgressLine(frac, Modifier.align(Alignment.BottomCenter).padding(horizontal = 10.dp))
    }
}

private enum class Sheet { NONE, SOUND, SLEEP }

/** Full-screen now playing: blurred cover behind, big cover in front, every control. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NowPlayingScreen(onCollapse: () -> Unit) {
    val session = HapApp.instance.session
    val snap by session.playing.collectAsState()
    val sound by session.sound.collectAsState()
    val sleep by session.sleep.collectAsState()
    val volume by session.volume.collectAsState()
    val power by session.power.collectAsState()
    val fresh by session.fresh.collectAsState()
    val scope = rememberCoroutineScope()
    val standby = power == "standby"
    val np = if (!fresh && snap.np.isPlaying) snap.np.copy(state = PlaybackState.PAUSED) else snap.np
    val controlsOn = !standby && np.title.isNotEmpty()
    val actions = LocalActions.current
    val library = HapApp.instance.library
    // The names lead somewhere: the title and cover to the album, the artist to the artist.
    fun goToAlbum() = scope.launch {
        val (album, _) = library.navigationTargets(np)
        if (album != null) {
            onCollapse()
            actions.open(Dest.Album(album.id, album.name.ifEmpty { np.album }, album.artist, album.coverId))
        }
    }
    fun goToArtist() = scope.launch {
        val (_, artist) = library.navigationTargets(np)
        if (artist != null) {
            onCollapse()
            actions.open(Dest.Artist(artist.id, artist.name))
        } else if (np.artist.isNotEmpty()) {
            onCollapse()
            actions.open(Dest.Artist(0, np.artist))
        }
    }
    val haptics = LocalHapticFeedback.current
    val artUrl = nowPlayingArtUrl(np)
    val color = nowPlayingColor(np)
    val position by rememberPosition(snap, 100)
    var dragging by remember { mutableStateOf<Float?>(null) }
    var sheet by remember { mutableStateOf(Sheet.NONE) }
    val offset = remember { Animatable(0f) }
    val density = LocalDensity.current
    val dismissPx = with(density) { 140.dp.toPx() }

    Box(
        Modifier.fillMaxSize()
            .graphicsLayer { translationY = offset.value; alpha = 1f - (offset.value / (dismissPx * 4)).coerceIn(0f, 0.5f) }
            .background(Hap.Background)
            .pointerInput(Unit) {
                detectVerticalDragGestures(
                    onDragEnd = {
                        scope.launch {
                            if (offset.value > dismissPx) onCollapse() else offset.animateTo(0f, spring())
                        }
                    },
                ) { change, dy ->
                    change.consume()
                    scope.launch { offset.snapTo((offset.value + dy).coerceAtLeast(0f)) }
                }
            },
    ) {
        // The cover, tiny and stretched: a soft blur on every Android version, sharpened
        // into a real blur where RenderEffect exists (12+).
        val small = rememberCover(artUrl, 160)
        if (small != null) {
            Image(
                small.asImageBitmap(), null, contentScale = ContentScale.Crop, filterQuality = FilterQuality.Low,
                modifier = Modifier.fillMaxSize().graphicsLayer { alpha = 0.55f; scaleX = 1.3f; scaleY = 1.3f }
                    .then(if (Build.VERSION.SDK_INT >= 31) Modifier.blur(70.dp) else Modifier),
            )
        }
        Box(
            Modifier.fillMaxSize().background(
                Brush.verticalGradient(
                    0f to color.copy(alpha = 0.55f),
                    0.45f to lerp(color, Hap.Background, 0.55f).copy(alpha = 0.85f),
                    1f to Hap.Background,
                ),
            ),
        )

        Column(
            Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding().padding(horizontal = 24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Row(Modifier.fillMaxWidth().padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                IconButton(onClick = onCollapse) {
                    Icon(Icons.Rounded.KeyboardArrowDown, stringResource(R.string.cd_collapse), tint = Hap.OnSurface, modifier = Modifier.size(32.dp))
                }
                Column(Modifier.weight(1f).pressable({ goToAlbum() }, haptic = null), horizontalAlignment = Alignment.CenterHorizontally) {
                    val label = when {
                        standby -> R.string.standby_title
                        np.hasMedia -> R.string.np_playing_from
                        else -> R.string.np_last_played
                    }
                    Text(stringResource(label).uppercase(), style = MaterialTheme.typography.labelSmall, color = Hap.OnSurface.copy(alpha = 0.7f))
                    Text(np.album.ifEmpty { sourceLabel(np) }, style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis, textAlign = TextAlign.Center)
                }
                IconButton(onClick = {
                    val id = np.trackId ?: return@IconButton
                    scope.launch {
                        val t = runCatching { HapApp.instance.library.track(id) }.getOrNull()
                        if (t != null) actions.trackMenu(t)
                    }
                }, enabled = np.isLibraryTrack) {
                    Icon(Icons.Rounded.MoreVert, stringResource(R.string.cd_more), tint = if (np.isLibraryTrack) Hap.OnSurface else Color.Transparent)
                }
            }

            Spacer(Modifier.weight(0.6f))

            if (standby || np.title.isEmpty()) {
                Box(Modifier.fillMaxWidth().aspectRatio(1f), contentAlignment = Alignment.Center) {
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Icon(if (standby) Icons.Rounded.PowerSettingsNew else Icons.Rounded.GraphicEq, null, tint = Hap.Gold, modifier = Modifier.size(64.dp))
                        Spacer(Modifier.height(12.dp))
                        Text(stringResource(if (standby) R.string.standby_title else R.string.np_nothing), style = MaterialTheme.typography.titleLarge, textAlign = TextAlign.Center)
                        Text(
                            stringResource(if (standby) R.string.standby_note else R.string.np_nothing_hint),
                            style = MaterialTheme.typography.bodyMedium, color = Hap.Muted, textAlign = TextAlign.Center,
                        )
                        if (standby) {
                            Spacer(Modifier.height(18.dp))
                            androidx.compose.material3.Button(
                                onClick = { session.wake() },
                                colors = androidx.compose.material3.ButtonDefaults.buttonColors(containerColor = Hap.Gold, contentColor = Hap.OnGold),
                            ) {
                                Icon(Icons.Rounded.PowerSettingsNew, null, modifier = Modifier.size(18.dp))
                                Spacer(Modifier.width(8.dp))
                                Text(stringResource(R.string.power_wake_button))
                            }
                        }
                    }
                }
            } else {
                val artScale by animateFloatAsState(if (np.isPlaying) 1f else 0.9f, spring(dampingRatio = 0.7f, stiffness = 300f), label = "artScale")
                AnimatedContent(
                    artUrl, transitionSpec = { fadeIn(tween(350)) togetherWith fadeOut(tween(250)) }, label = "art",
                    modifier = Modifier.fillMaxWidth().aspectRatio(1f).graphicsLayer { scaleX = artScale; scaleY = artScale },
                ) { url ->
                    Cover(
                        url, np.album.ifEmpty { np.title },
                        Modifier.fillMaxSize().shadow(28.dp, RoundedCornerShape(10.dp)).pressable({ goToAlbum() }, haptic = null, scaleDown = 0.98f),
                        RoundedCornerShape(10.dp), sizePx = 1400,
                    )
                }
            }

            Spacer(Modifier.weight(0.5f))

            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    AnimatedContent(np.title, transitionSpec = { fadeIn(tween(300)) togetherWith fadeOut(tween(200)) }, label = "title") { t ->
                        Text(
                            t.ifEmpty { " " }, style = MaterialTheme.typography.headlineSmall, maxLines = 1,
                            modifier = Modifier.pressable({ goToAlbum() }, haptic = null, scaleDown = 1f)
                                .basicMarquee(iterations = Int.MAX_VALUE, initialDelayMillis = 4000, repeatDelayMillis = 4000),
                        )
                    }
                    Text(
                        np.artist, style = MaterialTheme.typography.bodyLarge, color = Hap.OnSurface.copy(alpha = 0.72f), maxLines = 1,
                        overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.pressable({ goToArtist() }, haptic = null),
                    )
                }
                if (np.isLibraryTrack) {
                    val heart by animateFloatAsState(if (np.isFavorite) 1.15f else 1f, spring(dampingRatio = 0.35f, stiffness = 500f), label = "heart")
                    IconButton(onClick = {
                        haptics.performHapticFeedback(if (np.isFavorite) HapticFeedbackType.ToggleOff else HapticFeedbackType.ToggleOn)
                        session.toggleCurrentFavorite()
                    }) {
                        Icon(
                            if (np.isFavorite) Icons.Rounded.Favorite else Icons.Rounded.FavoriteBorder,
                            stringResource(if (np.isFavorite) R.string.favorite_remove else R.string.favorite_add),
                            tint = if (np.isFavorite) Hap.Gold else Hap.OnSurface,
                            modifier = Modifier.size(28.dp).graphicsLayer { scaleX = heart; scaleY = heart },
                        )
                    }
                }
            }

            Spacer(Modifier.height(14.dp))
            val shownPos = dragging?.let { it * np.durationSec } ?: position
            SeekBar(
                fraction = if (np.durationSec > 0) (shownPos / np.durationSec).toFloat() else 0f,
                onDrag = { dragging = it },
                onCommit = { f -> if (np.durationSec > 0) session.seekTo(f * np.durationSec) },
                enabled = controlsOn && np.hasMedia && np.durationSec > 0,
            )
            Row(Modifier.fillMaxWidth()) {
                Text(formatTime(shownPos), style = MaterialTheme.typography.labelMedium, color = Hap.OnSurface.copy(alpha = 0.7f))
                Spacer(Modifier.weight(1f))
                Text(if (np.durationSec > 0) "-" + formatTime(np.durationSec - shownPos) else "", style = MaterialTheme.typography.labelMedium, color = Hap.OnSurface.copy(alpha = 0.7f))
            }

            Spacer(Modifier.height(10.dp))
            Row(
                Modifier.fillMaxWidth().graphicsLayer { alpha = if (controlsOn) 1f else 0.35f },
                verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                IconButton(onClick = { sheet = Sheet.SLEEP }, enabled = !standby) {
                    Icon(Icons.Rounded.Bedtime, stringResource(R.string.sleep_title), tint = if (sleep.on) Hap.Gold else Hap.OnSurface.copy(alpha = 0.8f))
                }
                IconButton(onClick = { haptics.performHapticFeedback(HapticFeedbackType.ContextClick); session.previous() }, enabled = controlsOn, modifier = Modifier.size(56.dp)) {
                    Icon(Icons.Rounded.SkipPrevious, stringResource(R.string.cd_previous), tint = Hap.OnSurface, modifier = Modifier.size(40.dp))
                }
                Box(
                    Modifier.size(72.dp).shadow(16.dp, CircleShape).clip(CircleShape).background(Hap.OnSurface)
                        .pressable({ if (controlsOn) session.togglePlayPause() }, scaleDown = 0.92f),
                    contentAlignment = Alignment.Center,
                ) {
                    AnimatedContent(np.isPlaying, transitionSpec = { scaleIn(tween(180)) + fadeIn() togetherWith scaleOut(tween(120)) + fadeOut() }, label = "play") { playing ->
                        Icon(
                            if (playing) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                            stringResource(if (playing) R.string.cd_pause else R.string.cd_play),
                            tint = Hap.Background, modifier = Modifier.size(40.dp),
                        )
                    }
                }
                IconButton(onClick = { haptics.performHapticFeedback(HapticFeedbackType.ContextClick); session.next() }, enabled = controlsOn, modifier = Modifier.size(56.dp)) {
                    Icon(Icons.Rounded.SkipNext, stringResource(R.string.cd_next), tint = Hap.OnSurface, modifier = Modifier.size(40.dp))
                }
                IconButton(onClick = { session.refreshSound(); sheet = Sheet.SOUND }, enabled = !standby) {
                    Icon(Icons.Rounded.Tune, stringResource(R.string.sound_title), tint = Hap.OnSurface.copy(alpha = 0.8f))
                }
            }

            Spacer(Modifier.height(12.dp))
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                FormatBadge(np.format, large = true)
                if (np.format != null) Spacer(Modifier.width(10.dp))
                Text(sourceLabel(np), style = MaterialTheme.typography.labelMedium, color = Hap.OnSurface.copy(alpha = 0.7f), modifier = Modifier.weight(1f).padding(end = 8.dp), maxLines = 2)
                if (np.listCount > 1) {
                    Text(
                        stringResource(R.string.np_track_of, (np.listIndex + 1).coerceAtMost(np.listCount), np.listCount),
                        style = MaterialTheme.typography.labelMedium, color = Hap.OnSurface.copy(alpha = 0.7f),
                    )
                }
            }
            Spacer(Modifier.height(4.dp))
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                val shuffleOn = np.shuffle.isNotEmpty() && np.shuffle != "off"
                IconButton(onClick = { session.toggleShuffle() }, enabled = controlsOn) {
                    Icon(Icons.Rounded.Shuffle, stringResource(R.string.np_shuffle), tint = if (shuffleOn) Hap.Gold else Hap.OnSurface.copy(alpha = 0.7f))
                }
                VolumeSteps(volume, session::stepVolume, session::toggleMute, Modifier.weight(1f), enabled = !standby)
                val repeatOn = np.repeat.isNotEmpty() && np.repeat != "off"
                IconButton(onClick = { session.cycleRepeat() }, enabled = controlsOn) {
                    Icon(
                        if (np.repeat == "one") Icons.Rounded.RepeatOne else Icons.Rounded.Repeat, stringResource(R.string.np_repeat),
                        tint = if (repeatOn) Hap.Gold else Hap.OnSurface.copy(alpha = 0.7f),
                    )
                }
            }
            Spacer(Modifier.weight(0.35f))
        }
    }

    if (sheet != Sheet.NONE) {
        val state = rememberModalBottomSheetState(skipPartiallyExpanded = true)
        ModalBottomSheet(onDismissRequest = { sheet = Sheet.NONE }, sheetState = state, containerColor = Hap.SurfaceHigh) {
            Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 20.dp).padding(bottom = 28.dp)) {
                when (sheet) {
                    Sheet.SOUND -> {
                        Text(stringResource(R.string.sound_title), style = MaterialTheme.typography.headlineSmall)
                        Text(stringResource(R.string.sound_note), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 4.dp, bottom = 18.dp))
                        SoundSettingsList(sound, session::setSound)
                    }
                    Sheet.SLEEP -> {
                        Text(stringResource(R.string.sleep_title), style = MaterialTheme.typography.headlineSmall)
                        Text(stringResource(R.string.sleep_note), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 4.dp, bottom = 18.dp))
                        SleepTimerPicker(sleep) { session.setSleep(it) }
                    }
                    Sheet.NONE -> Unit
                }
            }
        }
    }
}
