package org.haprevival.android.ui.screens

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import org.haprevival.android.R
import org.haprevival.android.data.SyncState
import org.haprevival.android.ui.theme.Hap
import org.haprevival.hapkit.LibraryReader

/**
 * The first run: the player's library arriving on the phone. Honest phases, always moving,
 * no time estimate: connecting, the player preparing its file, the download in percent,
 * then the preparation of the copy. The app stays usable meanwhile.
 */
@Composable
fun FirstRunCard(sync: SyncState, counts: LibraryReader.Counts, modifier: Modifier = Modifier) {
    val spin = rememberInfiniteTransition(label = "record")
    val angle by spin.animateFloat(0f, 360f, infiniteRepeatable(tween(2400, easing = LinearEasing), RepeatMode.Restart), label = "angle")
    val fraction = (sync as? SyncState.Downloading)?.let { if (it.total > 0) it.received.toFloat() / it.total else 0f }
    val filled by animateFloatAsState(
        when (sync) {
            is SyncState.Downloading -> fraction ?: 0f
            SyncState.Indexing, SyncState.Done -> 1f
            else -> 0f
        },
        tween(500), label = "filled",
    )
    Column(
        modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp))
            .background(Brush.verticalGradient(listOf(Hap.Gold.copy(alpha = 0.14f), Hap.SurfaceHigh))).padding(22.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(stringResource(R.string.first_title), style = MaterialTheme.typography.titleLarge, textAlign = TextAlign.Center)
        Spacer(Modifier.height(18.dp))
        val accent = Hap.Gold
        val disc = Hap.Background
        val groove = Hap.OnSurface.copy(alpha = 0.10f)
        Canvas(Modifier.size(132.dp).rotate(if (sync == SyncState.Done) 0f else angle)) {
            val r = size.minDimension / 2
            drawCircle(disc, r)
            for (i in 1..9) drawCircle(groove, r * (0.42f + i * 0.06f), style = Stroke(1.dp.toPx()))
            // The record fills as the file arrives: an arc of the accent round the disc.
            drawArc(accent.copy(alpha = 0.22f), 0f, 360f, false, style = Stroke(5.dp.toPx()), topLeft = Offset(2.5f.dp.toPx(), 2.5f.dp.toPx()), size = androidx.compose.ui.geometry.Size(size.width - 5.dp.toPx(), size.height - 5.dp.toPx()))
            drawArc(accent, -90f, 360f * filled.coerceAtLeast(0.04f), false, style = Stroke(5.dp.toPx(), cap = StrokeCap.Round), topLeft = Offset(2.5f.dp.toPx(), 2.5f.dp.toPx()), size = androidx.compose.ui.geometry.Size(size.width - 5.dp.toPx(), size.height - 5.dp.toPx()))
            drawCircle(accent, r * 0.30f)
            drawCircle(disc, r * 0.05f)
            drawCircle(Hap.OnSurface.copy(alpha = 0.35f), r * 0.05f, center = Offset(center.x + r * 0.18f, center.y - r * 0.18f))
        }
        Spacer(Modifier.height(18.dp))
        val phase = when (sync) {
            SyncState.Idle, SyncState.Checking -> stringResource(R.string.first_connecting)
            SyncState.Preparing -> stringResource(R.string.first_preparing)
            is SyncState.Downloading -> stringResource(R.string.first_percent, sync.percent)
            SyncState.Indexing -> stringResource(R.string.first_indexing)
            SyncState.Done -> stringResource(R.string.first_ready)
            is SyncState.Failed -> stringResource(R.string.first_failed)
        }
        AnimatedContent(phase, transitionSpec = { fadeIn(tween(220)) togetherWith fadeOut(tween(160)) }, label = "phase") { p ->
            Text(
                p, style = MaterialTheme.typography.titleSmall, color = Hap.Gold, textAlign = TextAlign.Center,
                modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite },
            )
        }
        Spacer(Modifier.height(12.dp))
        when (sync) {
            is SyncState.Downloading -> LinearProgressIndicator(
                progress = { filled }, color = Hap.Gold, trackColor = Hap.SurfaceHighest, modifier = Modifier.fillMaxWidth(),
            )
            SyncState.Done, is SyncState.Failed -> Spacer(Modifier.height(4.dp))
            else -> LinearProgressIndicator(color = Hap.Gold, trackColor = Hap.SurfaceHighest, modifier = Modifier.fillMaxWidth())
        }
        Spacer(Modifier.height(10.dp))
        Text(
            if (sync == SyncState.Done && counts.albums > 0) stringResource(R.string.first_done, counts.albums, counts.artists, counts.tracks)
            else stringResource(R.string.first_usable),
            style = MaterialTheme.typography.bodySmall, textAlign = TextAlign.Center,
        )
    }
}
