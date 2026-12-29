package org.haprevival.android.ui.screens

import android.app.LocaleManager
import android.content.Intent
import android.os.Build
import android.os.LocaleList
import android.text.format.DateUtils
import android.text.format.Formatter
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.PowerSettingsNew
import androidx.compose.material.icons.rounded.Refresh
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
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import kotlinx.coroutines.launch
import java.util.Locale
import org.haprevival.android.BuildConfig
import org.haprevival.android.HapApp
import org.haprevival.android.MainActivity
import org.haprevival.android.R
import org.haprevival.android.data.AppIcon
import org.haprevival.android.data.CatalogProgress
import org.haprevival.android.data.Connection
import org.haprevival.android.data.CoverDownloadWorker
import org.haprevival.android.data.LibrarySource
import org.haprevival.android.data.ListDisplay
import org.haprevival.android.data.Updates
import org.haprevival.android.media.RemoteService
import org.haprevival.android.ui.components.InfoRow
import org.haprevival.android.ui.components.Pill
import org.haprevival.android.ui.components.SleepTimerPicker
import org.haprevival.android.ui.components.SoundSettingsList
import org.haprevival.android.ui.components.VolumeSteps
import org.haprevival.android.ui.components.pressable
import org.haprevival.android.ui.theme.Hap
import org.haprevival.android.ui.theme.ThemeId
import org.haprevival.android.ui.theme.ThemeState
import org.haprevival.hapkit.DemoPlayer

const val PROJECT_URL = "https://github.com/Guillain-RDCDE/HAP-Revival"

@Composable
private fun Card(title: String, content: @Composable () -> Unit) {
    Column(Modifier.padding(horizontal = 16.dp, vertical = 6.dp).fillMaxWidth().clip(RoundedCornerShape(14.dp)).background(Hap.Surface).padding(horizontal = 16.dp, vertical = 14.dp)) {
        Text(title, style = MaterialTheme.typography.titleMedium)
        Spacer(Modifier.height(4.dp))
        content()
    }
}

@Composable
private fun ActionText(text: String, color: androidx.compose.ui.graphics.Color = Hap.Gold, onClick: () -> Unit) {
    Text(
        text, color = color, style = MaterialTheme.typography.labelLarge,
        modifier = Modifier.clip(RoundedCornerShape(50)).background(color.copy(alpha = 0.12f)).pressable(onClick).padding(horizontal = 14.dp, vertical = 8.dp),
    )
}

/** The eight languages, each written in itself; empty = the phone's. */
private val LANGUAGES = listOf("" to null, "en" to "English", "fr" to "Français", "de" to "Deutsch", "es" to "Español", "it" to "Italiano", "ja" to "日本語", "ru" to "Русский", "zh-Hans" to "简体中文")

/** The picker's tag for a locale: Chinese is offered in Simplified script only, whatever its region. */
private fun appLanguageTag(locale: Locale): String = if (locale.language == "zh") "zh-Hans" else locale.language

private val CAPS_MB = listOf(0, 500, 1024, 2048, 5120)

@Composable
fun SettingsScreen(bottomPadding: Dp, onChangePlayer: () -> Unit) {
    val app = HapApp.instance
    val session = app.session
    val context = LocalContext.current
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    val connection by session.connection.collectAsState()
    val power by session.power.collectAsState()
    val sound by session.sound.collectAsState()
    val sleep by session.sleep.collectAsState()
    val volume by session.volume.collectAsState()
    val catalog by app.library.catalog.collectAsState()
    val progress by app.library.progress.collectAsState()
    val source by app.library.source.collectAsState()
    val counts by app.library.counts.collectAsState()
    val lastSynced by app.library.lastSynced.collectAsState()
    val coverRevision by app.artwork.revision.collectAsState()
    var confirmStandby by remember { mutableStateOf(false) }
    var notif by remember { mutableStateOf(app.prefs.notificationEnabled) }
    var listDisplay by remember { mutableStateOf(ListDisplay.fromName(app.prefs.listDisplay)) }
    var appIcon by remember { mutableStateOf(AppIcon.fromName(app.prefs.appIcon)) }
    var cap by remember { mutableStateOf(app.prefs.coverCapMb) }
    val standby = power == "standby"
    val demo = (connection as? Connection.Connected)?.host == DemoPlayer.HOST
    LaunchedEffect(Unit) { session.refreshSound() }

    LazyColumn(contentPadding = PaddingValues(bottom = bottomPadding)) {
        item {
            Text(
                stringResource(R.string.nav_settings), style = MaterialTheme.typography.headlineMedium,
                modifier = Modifier.statusBarsPadding().padding(start = 16.dp, top = 18.dp, bottom = 8.dp),
            )
        }
        // ------------------------------------------------------------ the player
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
                    .background(Brush.linearGradient(listOf(Hap.Gold.copy(alpha = 0.18f), Hap.Surface))).padding(18.dp),
            ) {
                Text(stringResource(R.string.settings_player).uppercase(), style = MaterialTheme.typography.labelSmall, color = Hap.Gold)
                Text(if (demo) stringResource(R.string.demo_player) else info?.model ?: host, style = MaterialTheme.typography.headlineMedium)
                if (info != null && !demo) Text(stringResource(R.string.settings_model_firmware, host, info.version), style = MaterialTheme.typography.bodySmall)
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
                            Modifier.clip(RoundedCornerShape(50)).background(if (on) Hap.OnSurface.copy(alpha = 0.1f) else Hap.Gold)
                                .pressable({ if (on) confirmStandby = true else session.wake() }).padding(horizontal = 12.dp, vertical = 8.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(Icons.Rounded.PowerSettingsNew, null, modifier = Modifier.size(18.dp), tint = if (on) Hap.OnSurface else Hap.OnGold)
                            Spacer(Modifier.width(6.dp))
                            Text(
                                stringResource(if (on) R.string.action_standby else R.string.power_wake_button), style = MaterialTheme.typography.labelLarge,
                                color = if (on) Hap.OnSurface else Hap.OnGold,
                            )
                        }
                    }
                }
                if (standby) Text(stringResource(R.string.standby_note), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp))
                Spacer(Modifier.height(14.dp))
                ActionText(stringResource(if (demo) R.string.demo_leave else R.string.settings_change_player), onClick = onChangePlayer)
            }
        }
        if (sound.isNotEmpty() && !standby) {
            item {
                Card(stringResource(R.string.sound_title)) {
                    SoundSettingsList(sound, session::setSound)
                    Text(stringResource(R.string.sound_note), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 8.dp))
                }
            }
        }
        item {
            Card(stringResource(R.string.volume)) {
                InfoRow(
                    stringResource(if (volume.isAdjustable) R.string.volume else R.string.vol_amp),
                    if (volume.isAdjustable) null else stringResource(R.string.vol_amp_note),
                ) {
                    VolumeSteps(volume, session::stepVolume, session::toggleMute, enabled = !standby && connection is Connection.Connected)
                }
            }
        }
        if (!standby) {
            item {
                Card(stringResource(R.string.sleep_title)) {
                    Text(stringResource(R.string.sleep_note), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(bottom = 10.dp))
                    SleepTimerPicker(sleep) { session.setSleep(it) }
                }
            }
        }
        // ------------------------------------------------------------ the library
        item {
            Card(stringResource(R.string.settings_library)) {
                if (source == LibrarySource.DATABASE) {
                    InfoRow(
                        stringResource(R.string.library_counts, counts.albums, counts.artists, counts.tracks),
                        stringResource(R.string.library_database_note),
                        subtitle = if (lastSynced > 0) stringResource(R.string.library_updated) + " " + DateUtils.getRelativeTimeSpanString(lastSynced).toString() else null,
                    ) {
                        androidx.compose.material3.IconButton(onClick = { app.library.refreshCatalog() }) {
                            Icon(androidx.compose.material.icons.Icons.Rounded.Refresh, stringResource(R.string.settings_refresh_library), tint = Hap.Gold)
                        }
                    }
                } else if (source == LibrarySource.REST) {
                    val c = catalog
                    if (c != null) {
                        InfoRow(
                            stringResource(R.string.settings_library_summary, c.albums.size, c.artists.size, c.playlists.size),
                            stringResource(R.string.library_rest_note),
                            subtitle = if (c.savedAtMillis > 0) stringResource(R.string.settings_library_age, DateUtils.getRelativeTimeSpanString(c.savedAtMillis).toString()) else null,
                        )
                    }
                    progress?.let { p ->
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
                    InfoRow(stringResource(R.string.settings_refresh_library), stringResource(R.string.settings_refresh_note)) {
                        ActionText(stringResource(R.string.retry)) { app.library.refreshCatalog() }
                    }
                    InfoRow(stringResource(R.string.settings_index_tracks), stringResource(R.string.settings_index_note)) {
                        ActionText(stringResource(R.string.search_index_start_short)) { app.library.indexTracks() }
                    }
                }
            }
        }
        // ------------------------------------------------------------ display
        item {
            Card(stringResource(R.string.appearance_section)) {
                InfoRow(stringResource(R.string.appearance_title), stringResource(R.string.appearance_album_note))
                ThemePicker()
                InfoRow(stringResource(R.string.appearance_follow_system), stringResource(R.string.appearance_follow_system_note)) {
                    Switch(
                        ThemeState.followSystem, {
                            ThemeState.followSystem = it
                            app.prefs.followSystem = it
                        },
                        colors = SwitchDefaults.colors(checkedTrackColor = Hap.Gold, checkedThumbColor = Hap.OnGold),
                    )
                }
                InfoRow(stringResource(R.string.display_lists), stringResource(R.string.display_lists_note))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(bottom = 6.dp)) {
                    listOf(
                        ListDisplay.BY_ALBUM to R.string.display_by_album,
                        ListDisplay.BY_ALBUM_WITH_TRACKS to R.string.display_by_album_tracks,
                        ListDisplay.BY_TRACK to R.string.display_by_track,
                    ).forEach { (mode, label) ->
                        Pill(stringResource(label), selected = listDisplay == mode, onClick = {
                            listDisplay = mode
                            app.prefs.listDisplay = mode.name
                        })
                    }
                }
                InfoRow(stringResource(R.string.appicon_title), stringResource(R.string.appicon_note))
                LazyRow(horizontalArrangement = Arrangement.spacedBy(12.dp), modifier = Modifier.padding(bottom = 6.dp)) {
                    items(AppIcon.entries.toList()) { icon ->
                        val name = stringResource(icon.title)
                        Column(
                            Modifier.width(64.dp).pressable({
                                if (icon != appIcon) {
                                    appIcon = icon
                                    AppIcon.apply(context, icon, app.prefs)
                                }
                            }).semantics { contentDescription = name; selected = icon == appIcon },
                            horizontalAlignment = Alignment.CenterHorizontally,
                        ) {
                            Image(
                                painterResource(icon.preview), null,
                                modifier = Modifier.size(56.dp).clip(RoundedCornerShape(14.dp))
                                    .border(if (icon == appIcon) 3.dp else 0.dp, if (icon == appIcon) Hap.Gold else Hap.Surface, RoundedCornerShape(14.dp)),
                            )
                            Text(name, style = MaterialTheme.typography.labelSmall, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 4.dp))
                        }
                    }
                }
                LanguagePicker()
            }
        }
        // ------------------------------------------------------------ storage
        item {
            val download by remember { CoverDownloadWorker.progress(context) }.collectAsState(Triple(false, 0, 0))
            val paused by CoverDownloadWorker.pause.collectAsState()
            val used by produceState(0L, coverRevision, cap, download.second / 20) { value = app.artwork.usedBytes() }
            var settled by remember { mutableLongStateOf(-1L) }
            var total by remember { mutableLongStateOf(0L) }
            LaunchedEffect(coverRevision, download.second, source) {
                val ids = app.library.coverIdsForDownload()
                total = ids.size.toLong()
                settled = app.artwork.countSettled(ids).toLong()
            }
            Card(stringResource(R.string.storage_title)) {
                InfoRow(stringResource(R.string.storage_used), null) {
                    Text(Formatter.formatShortFileSize(context, used), style = MaterialTheme.typography.titleSmall, color = Hap.Muted)
                }
                InfoRow(stringResource(R.string.storage_cap), stringResource(R.string.storage_cap_note))
                LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(bottom = 6.dp)) {
                    items(CAPS_MB) { mb ->
                        val label = when {
                            mb == 0 -> stringResource(R.string.storage_unlimited)
                            mb >= 1024 -> stringResource(R.string.storage_gb, mb / 1024)
                            else -> stringResource(R.string.storage_mb, mb)
                        }
                        Pill(label, selected = cap == mb, onClick = {
                            cap = mb
                            app.prefs.coverCapMb = mb
                            scope.launch { app.artwork.applyCap() }
                        })
                    }
                }
                InfoRow(
                    stringResource(R.string.storage_covers),
                    stringResource(R.string.storage_download_all_note) + "\n" + stringResource(R.string.storage_notify_note),
                    subtitle = if (total > 0) {
                        stringResource(R.string.storage_covers_ready, maxOf(settled, download.second.toLong()).coerceAtMost(total).toInt(), total.toInt())
                    } else {
                        null
                    },
                ) {
                    if (download.first) {
                        ActionText(stringResource(R.string.storage_stop), color = Hap.Muted) { CoverDownloadWorker.stop(context) }
                    } else {
                        ActionText(stringResource(R.string.storage_download_all)) {
                            (context as? MainActivity)?.askNotificationsNow()
                            CoverDownloadWorker.start(context)
                        }
                    }
                }
                if (paused.isNotEmpty()) {
                    Text(
                        stringResource(if (paused == CoverDownloadWorker.PAUSE_STANDBY) R.string.storage_paused_standby else R.string.storage_paused_unreachable),
                        style = MaterialTheme.typography.bodySmall, color = Hap.Gold, modifier = Modifier.padding(vertical = 4.dp),
                    )
                }
                if (download.first && paused.isEmpty()) {
                    if (download.third > 0) {
                        LinearProgressIndicator(
                            progress = { download.second.toFloat() / download.third }, color = Hap.Gold, trackColor = Hap.SurfaceHighest,
                            modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp),
                        )
                    } else {
                        LinearProgressIndicator(color = Hap.Gold, trackColor = Hap.SurfaceHighest, modifier = Modifier.fillMaxWidth().padding(vertical = 6.dp))
                    }
                    Text(stringResource(R.string.storage_leave_hint), style = MaterialTheme.typography.bodySmall)
                }
                Spacer(Modifier.height(8.dp))
                ActionText(stringResource(R.string.storage_clear), color = Hap.Muted) {
                    CoverDownloadWorker.stop(context)
                    app.artwork.clear()
                    session.message(R.string.settings_art_cleared)
                }
            }
        }
        item {
            Card(stringResource(R.string.settings_notification)) {
                InfoRow(stringResource(R.string.settings_notification), stringResource(R.string.settings_notification_note)) {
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
        // ------------------------------------------------------------ updates and about
        item {
            val updates = Updates.current
            val state by (updates?.state ?: remember { kotlinx.coroutines.flow.MutableStateFlow(Updates.State.IDLE) }).collectAsState()
            Card(stringResource(R.string.update_title)) {
                InfoRow(
                    stringResource(R.string.about_version, BuildConfig.VERSION_NAME + " (" + BuildConfig.VERSION_CODE + ")"),
                    stringResource(R.string.update_note),
                ) {
                    ActionText(stringResource(R.string.update_check)) { updates?.check(start = true) }
                }
                // Under the row, at full width: these sentences are too long to sit beside the button.
                when (state) {
                    Updates.State.NONE -> R.string.update_none
                    Updates.State.DOWNLOADING -> R.string.update_downloading
                    Updates.State.READY -> R.string.update_ready
                    Updates.State.UNAVAILABLE -> R.string.update_unavailable
                    else -> null
                }?.let { Text(stringResource(it), style = MaterialTheme.typography.bodySmall) }
            }
        }
        item {
            Card(stringResource(R.string.settings_about)) {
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

/** The thirteen themes as swatches: background, surface and accent of each. */
@Composable
private fun ThemePicker() {
    val app = HapApp.instance
    LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.padding(bottom = 6.dp)) {
        items(ThemeId.entries.toList()) { id ->
            val p = id.palette(ThemeState.albumColor)
            val chosen = ThemeState.theme == id
            val name = stringResource(id.title)
            Column(
                Modifier.width(72.dp).pressable({
                    ThemeState.theme = id
                    app.prefs.theme = id.name
                }).semantics { contentDescription = name; selected = chosen },
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Box(
                    Modifier.size(56.dp).clip(RoundedCornerShape(12.dp)).background(p.background.color)
                        .border(if (chosen) 3.dp else 1.dp, if (chosen) Hap.Gold else Hap.Outline, RoundedCornerShape(12.dp)),
                    contentAlignment = Alignment.Center,
                ) {
                    Box(Modifier.size(34.dp, 22.dp).clip(RoundedCornerShape(5.dp)).background(p.elevated.color), contentAlignment = Alignment.Center) {
                        Box(Modifier.size(12.dp).clip(CircleShape).background(p.accent.color))
                    }
                    if (chosen) Icon(Icons.Rounded.Check, null, tint = p.text.color, modifier = Modifier.align(Alignment.TopEnd).padding(3.dp).size(14.dp))
                }
                Text(name, style = MaterialTheme.typography.labelSmall, textAlign = TextAlign.Center, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 4.dp))
            }
        }
    }
}

/** The app's own language (Android 13+), apart from the phone's. */
@Composable
private fun LanguagePicker() {
    val context = LocalContext.current
    if (Build.VERSION.SDK_INT < 33) {
        InfoRow(stringResource(R.string.language_title), stringResource(R.string.language_old_android))
        return
    }
    val manager = context.getSystemService(LocaleManager::class.java)
    var current by remember { mutableStateOf(manager.applicationLocales.takeIf { !it.isEmpty }?.get(0)?.let { appLanguageTag(it) }.orEmpty()) }
    InfoRow(stringResource(R.string.language_title), stringResource(R.string.language_note))
    LazyRow(horizontalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(bottom = 6.dp)) {
        items(LANGUAGES) { (tag, name) ->
            Pill(name ?: stringResource(R.string.language_system), selected = current == tag, onClick = {
                current = tag
                manager.applicationLocales = if (tag.isEmpty()) LocaleList.getEmptyLocaleList() else LocaleList.forLanguageTags(tag)
            })
        }
    }
}
