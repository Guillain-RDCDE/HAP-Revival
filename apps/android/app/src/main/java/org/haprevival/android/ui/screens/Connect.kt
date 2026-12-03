package org.haprevival.android.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.slideInVertically
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.ArrowForward
import androidx.compose.material.icons.rounded.Speaker
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.haprevival.android.HapApp
import org.haprevival.android.R
import org.haprevival.android.data.FoundPlayer
import org.haprevival.android.data.PlainError
import org.haprevival.android.ui.components.ErrorText
import org.haprevival.android.ui.components.pressable
import org.haprevival.android.ui.theme.Hap

/** First run, or "Change player": find the HAP on the network, or type its address. */
@Composable
fun ConnectScreen(onDone: () -> Unit, onBack: (() -> Unit)?) {
    val app = HapApp.instance
    val scope = rememberCoroutineScope()
    val found = remember { mutableStateListOf<FoundPlayer>() }
    var searching by remember { mutableStateOf(true) }
    var round by remember { mutableIntStateOf(0) }
    var address by remember { mutableStateOf(app.prefs.host.orEmpty()) }
    var error by remember { mutableStateOf<PlainError?>(null) }
    var connecting by remember { mutableStateOf<String?>(null) }
    val focus = LocalFocusManager.current

    LaunchedEffect(round) {
        searching = true
        app.discovery.discover().collect { p -> if (found.none { it.host == p.host && it.port == p.port }) found.add(p) }
        searching = false
    }

    fun connect(host: String, port: Int = org.haprevival.hapkit.HapEndpoint.API_PORT) {
        focus.clearFocus()
        error = null
        connecting = host
        scope.launch {
            val why = app.session.connectNow(host.trim(), port)
            connecting = null
            if (why == null) onDone() else error = why
        }
    }

    Box(Modifier.fillMaxSize().background(Brush.verticalGradient(listOf(Hap.Gold.copy(alpha = 0.16f), Hap.Background, Hap.Background)))) {
        Column(
            Modifier.fillMaxSize().statusBarsPadding().navigationBarsPadding().imePadding().verticalScroll(rememberScrollState()).padding(horizontal = 24.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            Row(Modifier.fillMaxWidth().height(56.dp), verticalAlignment = Alignment.CenterVertically) {
                if (onBack != null) {
                    IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Rounded.ArrowBack, stringResource(R.string.cd_back)) }
                }
            }
            Radar(searching)
            Spacer(Modifier.height(20.dp))
            Text(stringResource(R.string.connect_title), style = MaterialTheme.typography.headlineMedium, textAlign = TextAlign.Center)
            Spacer(Modifier.height(6.dp))
            Text(stringResource(R.string.connect_subtitle), style = MaterialTheme.typography.bodyMedium, color = Hap.Muted, textAlign = TextAlign.Center)
            Spacer(Modifier.height(28.dp))

            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text(
                    stringResource(if (searching) R.string.connect_searching else if (found.isEmpty()) R.string.connect_none else R.string.connect_found),
                    style = MaterialTheme.typography.titleSmall, color = Hap.Muted, modifier = Modifier.weight(1f),
                )
                if (searching) CircularProgressIndicator(color = Hap.Gold, strokeWidth = 2.dp, modifier = Modifier.size(18.dp))
                else Text(
                    stringResource(R.string.connect_retry), color = Hap.Gold, style = MaterialTheme.typography.labelLarge,
                    modifier = Modifier.pressable({ found.clear(); round++ }),
                )
            }
            Spacer(Modifier.height(10.dp))
            found.forEach { p ->
                AnimatedVisibility(true, enter = fadeIn() + slideInVertically { it / 2 }) {
                    Row(
                        Modifier.padding(vertical = 5.dp).fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(Hap.SurfaceHigh)
                            .pressable({ connect(p.host, p.port) }).padding(14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Box(Modifier.size(44.dp).clip(RoundedCornerShape(10.dp)).background(Hap.Gold.copy(alpha = 0.15f)), contentAlignment = Alignment.Center) {
                            Icon(Icons.Rounded.Speaker, null, tint = Hap.Gold)
                        }
                        Spacer(Modifier.width(14.dp))
                        Column(Modifier.weight(1f)) {
                            Text(p.model, style = MaterialTheme.typography.titleMedium)
                            Text(listOf(p.name, p.host).filter { it.isNotEmpty() }.joinToString(" · "), style = MaterialTheme.typography.bodySmall)
                        }
                        if (connecting == p.host) CircularProgressIndicator(color = Hap.Gold, strokeWidth = 2.dp, modifier = Modifier.size(22.dp))
                        else Icon(Icons.AutoMirrored.Rounded.ArrowForward, null, tint = Hap.Muted)
                    }
                }
            }

            Spacer(Modifier.height(26.dp))
            Text(stringResource(R.string.connect_manual), style = MaterialTheme.typography.titleSmall, color = Hap.Muted, modifier = Modifier.fillMaxWidth())
            Spacer(Modifier.height(8.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    address, { address = it; error = null }, singleLine = true,
                    placeholder = { Text(stringResource(R.string.connect_ip_hint), color = Hap.Faint) },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Go),
                    keyboardActions = KeyboardActions(onGo = { if (address.isNotBlank()) connect(address) }),
                    colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = Hap.Gold, cursorColor = Hap.Gold, unfocusedBorderColor = Hap.Outline),
                    shape = RoundedCornerShape(12.dp),
                    modifier = Modifier.weight(1f),
                )
                Spacer(Modifier.width(10.dp))
                Box(
                    Modifier.size(56.dp).clip(RoundedCornerShape(12.dp)).background(if (address.isNotBlank()) Hap.Gold else Hap.SurfaceHighest)
                        .pressable({ if (address.isNotBlank()) connect(address) }),
                    contentAlignment = Alignment.Center,
                ) {
                    if (connecting != null && found.none { it.host == connecting }) CircularProgressIndicator(color = Hap.OnGold, strokeWidth = 2.dp, modifier = Modifier.size(22.dp))
                    else Icon(Icons.AutoMirrored.Rounded.ArrowForward, stringResource(R.string.connect_connect), tint = if (address.isNotBlank()) Hap.OnGold else Hap.Muted)
                }
            }
            error?.let {
                ErrorText(it, color = Hap.Danger, style = MaterialTheme.typography.bodySmall, modifier = Modifier.fillMaxWidth().padding(top = 8.dp))
            }
            // For people without a player (and store reviewers): the built-in demo player.
            Spacer(Modifier.height(30.dp))
            Column(
                Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(Hap.SurfaceHigh)
                    .pressable({ connect(org.haprevival.hapkit.DemoPlayer.HOST) }).padding(16.dp),
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(stringResource(R.string.demo_try), style = MaterialTheme.typography.titleMedium, color = Hap.Gold, modifier = Modifier.weight(1f))
                    if (connecting == org.haprevival.hapkit.DemoPlayer.HOST) CircularProgressIndicator(color = Hap.Gold, strokeWidth = 2.dp, modifier = Modifier.size(20.dp))
                    else Icon(Icons.AutoMirrored.Rounded.ArrowForward, null, tint = Hap.Gold)
                }
                Spacer(Modifier.height(4.dp))
                Text(stringResource(R.string.demo_note), style = MaterialTheme.typography.bodySmall)
            }
            Spacer(Modifier.height(40.dp))
        }
    }
}

/** The app's record, with rings pulsing out of it while the search runs. */
@Composable
private fun Radar(active: Boolean) {
    val t = rememberInfiniteTransition(label = "radar")
    val phase by t.animateFloat(0f, 1f, infiniteRepeatable(tween(2200, easing = LinearEasing), RepeatMode.Restart), label = "phase")
    Box(Modifier.size(200.dp), contentAlignment = Alignment.Center) {
        if (active) {
            Canvas(Modifier.fillMaxSize()) {
                for (i in 0 until 3) {
                    val p = (phase + i / 3f) % 1f
                    drawCircle(Hap.Gold.copy(alpha = (1f - p) * 0.45f), radius = size.minDimension / 2 * (0.35f + 0.65f * p), center = Offset(size.width / 2, size.height / 2), style = Stroke(width = 2.dp.toPx()))
                }
            }
        }
        Box(Modifier.size(104.dp).clip(CircleShape).background(Color(0xFF15161D)), contentAlignment = Alignment.Center) {
            Icon(painterResource(R.drawable.ic_launcher_foreground), null, tint = Color.Unspecified, modifier = Modifier.size(150.dp))
        }
    }
}
