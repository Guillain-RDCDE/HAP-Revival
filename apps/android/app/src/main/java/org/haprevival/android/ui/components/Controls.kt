package org.haprevival.android.ui.components

import android.os.SystemClock
import androidx.compose.animation.core.animateDpAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Remove
import androidx.compose.material.icons.automirrored.rounded.VolumeOff
import androidx.compose.material.icons.automirrored.rounded.VolumeUp
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.State
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import org.haprevival.android.R
import org.haprevival.android.data.PlayingSnapshot
import org.haprevival.android.ui.theme.Hap
import org.haprevival.hapkit.SleepTimer
import org.haprevival.hapkit.SoundSetting
import org.haprevival.hapkit.VolumeInfo
import kotlin.math.roundToInt

/** The playback position, running on locally between two polls. */
@Composable
fun rememberPosition(snapshot: PlayingSnapshot, tickMs: Long = 200): State<Double> =
    produceState(snapshot.positionAt(SystemClock.elapsedRealtime()), snapshot) {
        while (true) {
            value = snapshot.positionAt(SystemClock.elapsedRealtime())
            if (!snapshot.np.isPlaying) break
            delay(tickMs)
        }
    }

/**
 * A thin seek bar whose thumb appears and grows under the finger. Tapping seeks too.
 * [onCommit] is called once, on release, with the chosen fraction.
 */
@Composable
fun SeekBar(
    fraction: Float,
    onCommit: (Float) -> Unit,
    modifier: Modifier = Modifier,
    onDrag: (Float?) -> Unit = {},
    activeColor: Color = Hap.OnSurface,
    enabled: Boolean = true,
    steps: Int = 0,
) {
    var dragging by remember { mutableStateOf(false) }
    var dragFraction by remember { mutableFloatStateOf(0f) }
    val shown = if (dragging) dragFraction else fraction.coerceIn(0f, 1f)
    val thumb by animateDpAsState(if (dragging) 16.dp else 12.dp, label = "thumb")
    val haptics = LocalHapticFeedback.current
    val density = LocalDensity.current
    fun snap(f: Float): Float = if (steps > 0) (f * steps).roundToInt() / steps.toFloat() else f
    BoxWithConstraints(
        modifier.fillMaxWidth().height(28.dp)
            .pointerInput(enabled) {
                if (!enabled) return@pointerInput
                detectTapGestures { o ->
                    val f = snap((o.x / size.width).coerceIn(0f, 1f))
                    haptics.performHapticFeedback(HapticFeedbackType.SegmentTick)
                    onCommit(f)
                }
            }
            .pointerInput(enabled) {
                if (!enabled) return@pointerInput
                detectHorizontalDragGestures(
                    onDragStart = { o ->
                        dragging = true
                        dragFraction = snap((o.x / size.width).coerceIn(0f, 1f))
                        haptics.performHapticFeedback(HapticFeedbackType.GestureThresholdActivate)
                        onDrag(dragFraction)
                    },
                    onDragEnd = {
                        dragging = false
                        haptics.performHapticFeedback(HapticFeedbackType.GestureEnd)
                        onDrag(null)
                        onCommit(dragFraction)
                    },
                    onDragCancel = { dragging = false; onDrag(null) },
                ) { change, _ ->
                    val f = snap((change.position.x / size.width).coerceIn(0f, 1f))
                    if (steps > 0 && f != dragFraction) haptics.performHapticFeedback(HapticFeedbackType.SegmentFrequentTick)
                    dragFraction = f
                    onDrag(f)
                }
            },
        contentAlignment = Alignment.CenterStart,
    ) {
        val w = maxWidth
        Box(Modifier.fillMaxWidth().height(4.dp).clip(RoundedCornerShape(2.dp)).background(Hap.OnSurface.copy(alpha = 0.22f))) {
            Box(Modifier.fillMaxHeight().fillMaxWidth(shown).background(if (dragging) Hap.Gold else activeColor))
        }
        if (enabled) {
            val x = with(density) { (w * shown).toPx() - thumb.toPx() / 2 }
            Box(
                Modifier.offset { androidx.compose.ui.unit.IntOffset(x.roundToInt(), 0) }
                    .size(thumb).clip(CircleShape).background(if (dragging) Hap.Gold else activeColor),
            )
        }
    }
}

private fun soundLabel(target: String): Int? = when (target) {
    "dsee" -> R.string.sound_dsee
    "dseeHX" -> R.string.sound_dseeHX
    "dsdRemastering" -> R.string.sound_dsd
    "gaplessPlayback" -> R.string.sound_gapless
    "volumeNormalization" -> R.string.sound_volnorm
    "oversampling" -> R.string.sound_oversampling
    "toneControlBass" -> R.string.sound_tone_bass
    "toneControlTreble" -> R.string.sound_tone_treble
    "toneControlBypass" -> R.string.sound_tone_bypass
    else -> null
}

private fun soundNote(target: String): Int? = when (target) {
    "dsee" -> R.string.sound_dsee_note
    "dseeHX" -> R.string.sound_dseeHX_note
    "toneControlBass" -> R.string.sound_tone_bass_note
    "toneControlTreble" -> R.string.sound_tone_treble_note
    "dsdRemastering" -> R.string.sound_dsd_note
    "gaplessPlayback" -> R.string.sound_gapless_note
    "volumeNormalization" -> R.string.sound_volnorm_note
    "oversampling" -> R.string.sound_oversampling_note
    "toneControlBypass" -> R.string.sound_tone_bypass_note
    else -> null
}

@Composable
private fun valueLabel(v: String): String = when (v) {
    "on" -> stringResource(R.string.value_on)
    "off" -> stringResource(R.string.value_off)
    "auto" -> stringResource(R.string.value_auto)
    "precision" -> stringResource(R.string.value_precision)
    "normal" -> stringResource(R.string.value_normal)
    else -> v
}

/**
 * The player's own sound settings, drawn from what it lists: a Z1ES shows its five
 * toggles, an S1 its DSEE HX and tone controls. Nothing is hard-coded to one model.
 */
@Composable
fun SoundSettingsList(settings: List<SoundSetting>, onSet: (String, String) -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        settings.forEach { s ->
            val compact = !s.isRange && s.choices.size <= 2
            Column {
                InfoRow(
                    soundLabel(s.target)?.let { stringResource(it) } ?: s.target,
                    soundNote(s.target)?.let { stringResource(it) },
                    trailing = if (compact) {
                        {
                            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                                s.choices.forEach { c -> Pill(valueLabel(c), selected = c == s.value, onClick = { if (c != s.value) onSet(s.target, c) }, compact = true) }
                            }
                        }
                    } else {
                        null
                    },
                )
                if (compact) return@Column
                val range = s.range
                if (s.isRange && range != null) {
                    val cur = s.value.toIntOrNull() ?: 0
                    var shown by remember(s.value) { mutableIntStateOf(cur) }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("${range.first}", style = MaterialTheme.typography.bodySmall)
                        SeekBar(
                            fraction = (shown - range.first).toFloat() / (range.last - range.first),
                            onCommit = { f -> val v = range.first + (f * (range.last - range.first)).roundToInt(); shown = v; onSet(s.target, v.toString()) },
                            onDrag = { f -> if (f != null) shown = range.first + (f * (range.last - range.first)).roundToInt() },
                            steps = (range.last - range.first) / s.step,
                            modifier = Modifier.weight(1f).padding(horizontal = 12.dp),
                        )
                        Text(if (shown > 0) "+$shown" else "$shown", style = MaterialTheme.typography.titleSmall, modifier = Modifier.width(32.dp))
                    }
                } else {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        s.choices.forEach { c -> Pill(valueLabel(c), selected = c == s.value, onClick = { if (c != s.value) onSet(s.target, c) }) }
                    }
                }
            }
        }
    }
}

@Composable
fun SleepTimerPicker(timer: SleepTimer, onSet: (Int?) -> Unit) {
    val options = timer.candidatesSec.ifEmpty { listOf(600, 1200, 1800, 2400, 3000, 3600, 5400, 7200) }
    Column {
        if (timer.on && timer.remainSec > 0) {
            Text(
                stringResource(R.string.sleep_remaining, formatTime(timer.remainSec.toDouble())),
                style = MaterialTheme.typography.titleMedium, color = Hap.Gold, modifier = Modifier.padding(bottom = 10.dp),
            )
        }
        LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            item { Pill(stringResource(R.string.sleep_off), selected = !timer.on, onClick = { onSet(null) }) }
            items(options) { sec ->
                Pill(stringResource(R.string.duration_m, sec / 60), selected = timer.on && timer.sleepSec == sec, onClick = { onSet(sec) })
            }
        }
    }
}

/** Volume for a player with an amplifier (HAP-S1); a plain note for one without (HAP-Z1ES). */
@Composable
fun VolumeControl(volume: VolumeInfo, onSet: (Int) -> Unit, onMute: () -> Unit, modifier: Modifier = Modifier) {
    if (!volume.hasAmp) {
        Text(stringResource(R.string.volume_none), style = MaterialTheme.typography.bodySmall, modifier = modifier)
        return
    }
    var shown by remember(volume.volume) { mutableIntStateOf(volume.volume) }
    Row(modifier, verticalAlignment = Alignment.CenterVertically) {
        IconButton(onClick = onMute) {
            Icon(
                if (volume.muted) Icons.AutoMirrored.Rounded.VolumeOff else Icons.AutoMirrored.Rounded.VolumeUp,
                stringResource(R.string.mute), tint = if (volume.muted) Hap.Gold else Hap.Muted,
            )
        }
        val span = (volume.max - volume.min).coerceAtLeast(1)
        SeekBar(
            fraction = (shown - volume.min).toFloat() / span,
            onCommit = { f -> val v = volume.min + (f * span).roundToInt(); shown = v; onSet(v) },
            onDrag = { f -> if (f != null) { shown = volume.min + (f * span).roundToInt(); onSet(shown) } },
            modifier = Modifier.weight(1f),
        )
        Text("$shown", style = MaterialTheme.typography.titleSmall, modifier = Modifier.width(36.dp).padding(start = 10.dp))
    }
}

/**
 * Volume −, mute, + as Sony's app shows them. Each tap is one call: on an S1 a step of its
 * own level (shown between the buttons), on a Z1ES a step or mute sent to the amplifier
 * through the player's Amp Control.
 */
@Composable
fun VolumeSteps(
    volume: VolumeInfo,
    onStep: (Boolean) -> Unit,
    onMute: () -> Unit,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
    tint: androidx.compose.ui.graphics.Color = Hap.OnSurface,
) {
    val haptics = androidx.compose.ui.platform.LocalHapticFeedback.current
    Row(modifier, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.Center) {
        IconButton(onClick = { haptics.performHapticFeedback(androidx.compose.ui.hapticfeedback.HapticFeedbackType.SegmentTick); onStep(false) }, enabled = enabled) {
            Icon(Icons.Rounded.Remove, stringResource(R.string.vol_down), tint = tint.copy(alpha = if (enabled) 0.9f else 0.35f))
        }
        IconButton(onClick = { haptics.performHapticFeedback(androidx.compose.ui.hapticfeedback.HapticFeedbackType.ContextClick); onMute() }, enabled = enabled) {
            Icon(
                if (volume.muted) Icons.AutoMirrored.Rounded.VolumeOff else Icons.AutoMirrored.Rounded.VolumeUp,
                stringResource(R.string.vol_mute), tint = if (volume.muted) Hap.Gold else tint.copy(alpha = if (enabled) 0.9f else 0.35f),
            )
        }
        if (volume.isAdjustable) {
            Text("${volume.volume}", style = MaterialTheme.typography.titleSmall, color = tint, modifier = Modifier.width(36.dp), textAlign = androidx.compose.ui.text.style.TextAlign.Center)
        }
        IconButton(onClick = { haptics.performHapticFeedback(androidx.compose.ui.hapticfeedback.HapticFeedbackType.SegmentTick); onStep(true) }, enabled = enabled) {
            Icon(Icons.Rounded.Add, stringResource(R.string.vol_up), tint = tint.copy(alpha = if (enabled) 0.9f else 0.35f))
        }
    }
}
