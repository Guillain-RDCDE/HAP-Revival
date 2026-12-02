package org.haprevival.android.ui.screens

import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.text.format.DateUtils
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Icon
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.SwitchDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import org.haprevival.android.BuildConfig
import org.haprevival.android.HapApp
import org.haprevival.android.R
import org.haprevival.android.data.CatalogProgress
import org.haprevival.android.data.Connection
import org.haprevival.android.media.RemoteService
import org.haprevival.android.ui.components.SleepTimerPicker
import org.haprevival.android.ui.components.SoundSettingsList
import org.haprevival.android.ui.components.VolumeControl
import org.haprevival.android.ui.components.pressable
import org.haprevival.android.ui.theme.Hap

const val PROJECT_URL = "https://github.com/Guillain-RDCDE/HAP-Revival"

@Composable
private fun Card(title: String, content: @Composable () -> Unit) {
    Column(Modifier.padding(horizontal = 16.dp, vertical = 8.dp).fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Hap.Surface).padding(18.dp)) {
        Text(title, style = MaterialTheme.typography.titleLarge)
        Spacer(Modifier.height(12.dp))
        content()
    }
}

@Composable
private fun ActionText(text: String, color: Color = Hap.Gold, onClick: () -> Unit) {
    Text(
        text, color = color, style = MaterialTheme.typography.labelLarge,
        modifier = Modifier.clip(RoundedCornerShape(50)).background(color.copy(alpha = 0.12f)).pressable(onClick).padding(horizontal = 14.dp, vertical = 8.dp),
    )
}

@Composable
fun SettingsScreen(bottomPadding: Dp, onChangePlayer: () -> Unit) {
    val app = HapApp.instance
    val session = app.session
    val context = LocalContext.current
    val connection by session.connection.collectAsState()
    val power by session.power.collectAsState()
    val sound by session.sound.collectAsState()
    val sleep by session.sleep.collectAsState()
    val volume by session.volume.collectAsState()
    val catalog by app.library.catalog.collectAsState()
    val progress by app.library.progress.collectAsState()
    var confirmStandby by remember { mutableStateOf(false) }
    var notif by remember { mutableStateOf(app.prefs.notificationEnabled) }
    LaunchedEffect(Unit) { session.refreshSound() }

    LazyColumn(contentPadding = PaddingValues(bottom = bottomPadding)) {
        item {
            Text(
                stringResource(R.string.nav_settings), style = MaterialTheme.typography.headlineMedium,
                modifier = Modifier.statusBarsPadding().padding(start = 16.dp, top = 18.dp, bottom = 8.dp),
            )
        }
        item {
            val info = (connection as? Connection.Connected)?.info ?: (connection as? Connection.Unreachable)?.info
            val host = when (val c = connection) {
                is Connection.Connected -> c.host
                is Connection.Unreachable -> c.host
                is Connection.Connecting -> c.host
                Connection.None -> ""
            }
            Column(
                Modifier.padding(horizontal = 16.dp, vertical = 8.dp).fillMaxWidth().clip(RoundedCornerShape(14.dp))
                    .background(Brush.linearGradient(listOf(Color(0xFF3A2A0C), Hap.Surface))).padding(18.dp),
            ) {
                Text(stringResource(R.string.settings_player).uppercase(), style = MaterialTheme.typography.labelSmall, color = Hap.Gold)
                Text(info?.model ?: host, style = MaterialTheme.typography.headlineMedium)
                if (info != null) Text(stringResource(R.string.settings_model_firmware, host, info.version), style = MaterialTheme.typography.bodySmall)
                Spacer(Modifier.height(12.dp))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    val on = power == "active"
                    Box(Modifier.size(8.dp).clip(CircleShape).background(if (connection is Connection.Connected) (if (on) Hap.Gold else Hap.Muted) else Hap.Danger))
                    Spacer(Modifier.width(8.dp))
                    Text(
                        if (connection !is Connection.Connected) stringResource(R.string.connection_lost)
                        else stringResource(if (on) R.string.power_on else R.string.power_standby),
                        style = MaterialTheme.typography.labelLarge, modifier = Modifier.weight(1f),
                    )
                    if (connection is Connection.Connected) {
                        Row(
                            Modifier.clip(RoundedCornerShape(50)).background(Color.White.copy(alpha = 0.1f))
                                .pressable({ if (on) confirmStandby = true else session.wake() }).padding(horizontal = 12.dp, vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(Icons.Rounded.PowerSettingsNew, null, modifier = Modifier.size(18.dp), tint = if (on) Hap.OnSurface else Hap.Gold)
                            Spacer(Modifier.width(6.dp))
                            Text(stringResource(if (on) R.string.action_standby else R.string.action_wake), style = MaterialTheme.typography.labelLarge)
                        }
                    }
                }
                Spacer(Modifier.height(14.dp))
                ActionText(stringResource(R.string.settings_change_player), onClick = onChangePlayer)
            }
        }
        if (sound.isNotEmpty()) {
            item {
                Card(stringResource(R.string.sound_title)) {
                    Text(stringResource(R.string.sound_note), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(bottom = 14.dp))
                    SoundSettingsList(sound, session::setSound)
                }
            }
        }
        item {
            Card(stringResource(R.string.volume)) { VolumeControl(volume, session::setVolume, session::toggleMute) }
        }
        item {
            Card(stringResource(R.string.sleep_title)) {
                Text(stringResource(R.string.sleep_note), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(bottom = 12.dp))
                SleepTimerPicker(sleep) { session.setSleep(it) }
            }
        }
        item {
            Card(stringResource(R.string.settings_library)) {
                val c = catalog
                if (c != null) {
                    Text(stringResource(R.string.settings_library_summary, c.albums.size, c.artists.size, c.playlists.size), style = MaterialTheme.typography.bodyLarge)
                    if (c.savedAtMillis > 0) {
                        Text(
                            stringResource(R.string.settings_library_age, DateUtils.getRelativeTimeSpanString(c.savedAtMillis).toString()),
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                    if (c.hasTracks) Text(stringResource(R.string.settings_index_done, c.tracks.size), style = MaterialTheme.typography.bodySmall)
                }
                progress?.let { p ->
                    Spacer(Modifier.height(10.dp))
                    val label = when (p.phase) {
                        CatalogProgress.Phase.TRACKS -> stringResource(R.string.settings_indexing, p.seen, p.total)
                        CatalogProgress.Phase.ALBUMS -> stringResource(R.string.library_reading_albums, p.seen)
                        CatalogProgress.Phase.ARTISTS -> stringResource(R.string.library_reading_artists, p.seen)
                        CatalogProgress.Phase.PLAYLISTS -> stringResource(R.string.library_reading_playlists)
                    }
                    Text(label, style = MaterialTheme.typography.labelMedium, color = Hap.Gold)
                    Spacer(Modifier.height(6.dp))
                    if (p.total > 0) {
                        LinearProgressIndicator(progress = { p.seen.toFloat() / p.total }, color = Hap.Gold, trackColor = Hap.SurfaceHighest, modifier = Modifier.fillMaxWidth())
                    } else {
                        LinearProgressIndicator(color = Hap.Gold, trackColor = Hap.SurfaceHighest, modifier = Modifier.fillMaxWidth())
                    }
                }
                Spacer(Modifier.height(14.dp))
                Text(stringResource(R.string.settings_refresh_note), style = MaterialTheme.typography.bodySmall)
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    ActionText(stringResource(R.string.settings_refresh_library)) { app.library.refreshCatalog() }
                }
                Spacer(Modifier.height(16.dp))
                Text(stringResource(R.string.settings_index_note), style = MaterialTheme.typography.bodySmall)
                Spacer(Modifier.height(8.dp))
                ActionText(stringResource(R.string.settings_index_tracks)) { app.library.indexTracks() }
                Spacer(Modifier.height(16.dp))
                ActionText(stringResource(R.string.settings_clear_art), color = Hap.Muted) {
                    app.artwork.clear()
                    session.message(R.string.settings_art_cleared)
                }
            }
        }
        item {
            Card(stringResource(R.string.settings_notification)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(stringResource(R.string.settings_notification_note), style = MaterialTheme.typography.bodySmall, modifier = Modifier.weight(1f))
                    Spacer(Modifier.width(12.dp))
                    Switch(
                        notif, {
                            notif = it
                            app.prefs.notificationEnabled = it
                            if (it) RemoteService.start(context) else RemoteService.stop(context)
                        },
                        colors = SwitchDefaults.colors(checkedTrackColor = Hap.Gold, checkedThumbColor = Hap.OnGold),
                    )
                }
            }
        }
        item {
            Card(stringResource(R.string.settings_language)) {
                Text(stringResource(R.string.settings_language_note), style = MaterialTheme.typography.bodySmall)
                if (Build.VERSION.SDK_INT >= 33) {
                    Spacer(Modifier.height(10.dp))
                    ActionText(stringResource(R.string.settings_language_open)) {
                        runCatching {
                            context.startActivity(Intent(Settings.ACTION_APP_LOCALE_SETTINGS, Uri.fromParts("package", context.packageName, null)))
                        }
                    }
                }
            }
        }
        item {
            Card(stringResource(R.string.settings_about)) {
                Text(stringResource(R.string.about_version, BuildConfig.VERSION_NAME), style = MaterialTheme.typography.titleSmall)
                Spacer(Modifier.height(4.dp))
                Text(stringResource(R.string.about_text), style = MaterialTheme.typography.bodySmall)
                Spacer(Modifier.height(10.dp))
                Row(
                    Modifier.pressable({ runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, PROJECT_URL.toUri())) } }),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Text(stringResource(R.string.about_source), color = Hap.Gold, style = MaterialTheme.typography.labelLarge)
                    Spacer(Modifier.width(6.dp))
                    Icon(Icons.AutoMirrored.Rounded.OpenInNew, null, tint = Hap.Gold, modifier = Modifier.size(16.dp))
                }
            }
        }
    }

    if (confirmStandby) {
        AlertDialog(
            onDismissRequest = { confirmStandby = false },
            containerColor = Hap.SurfaceHigh,
            title = { Text(stringResource(R.string.confirm_standby)) },
            confirmButton = { TextButton(onClick = { confirmStandby = false; session.standby() }) { Text(stringResource(R.string.action_standby), color = Hap.Gold) } },
            dismissButton = { TextButton(onClick = { confirmStandby = false }) { Text(stringResource(R.string.cancel)) } },
        )
    }
}
