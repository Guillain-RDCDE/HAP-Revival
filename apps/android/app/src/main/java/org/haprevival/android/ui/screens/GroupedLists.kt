package org.haprevival.android.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ViewList
import androidx.compose.material.icons.rounded.Album
import androidx.compose.material.icons.rounded.ChevronRight
import androidx.compose.material.icons.rounded.ViewAgenda
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.haprevival.android.HapApp
import org.haprevival.android.R
import org.haprevival.android.data.ListDisplay
import org.haprevival.android.ui.Dest
import org.haprevival.android.ui.components.Cover
import org.haprevival.android.ui.components.ErrorText
import org.haprevival.android.ui.components.Leading
import org.haprevival.android.ui.components.TrackRow
import org.haprevival.android.ui.components.coverUrl
import org.haprevival.android.ui.components.pressable
import org.haprevival.android.ui.theme.Hap
import org.haprevival.hapkit.Album
import org.haprevival.hapkit.Track

/** One album of a list, with the list's tracks that are on it, in the list's order. */
data class AlbumGroup(val album: Album, val tracks: List<Track>)

/**
 * One entry per album, in the list's own order (each album where it first appears), with
 * the list's tracks on it. Tracks without an album are left out.
 */
fun albumGroups(tracks: List<Track>, lookup: (Long) -> Album?): List<AlbumGroup> {
    val order = LinkedHashMap<Long, MutableList<Track>>()
    for (t in tracks) {
        if (t.albumId <= 0) continue
        order.getOrPut(t.albumId) { mutableListOf() } += t
    }
    return order.map { (id, list) ->
        val first = list.first()
        AlbumGroup(lookup(id) ?: Album(id, first.album, first.artist, coverId = first.coverId), list)
    }
}

/** The display of one list: the global choice (Settings › Display), switchable here for this list. */
@Composable
fun rememberListDisplay(key: String): MutableState<ListDisplay> {
    val global = ListDisplay.fromName(HapApp.instance.prefs.listDisplay)
    return rememberSaveable(key, global) { mutableStateOf(global) }
}

/** Three small buttons: by album, by album with tracks, by track. */
@Composable
fun ListDisplayToggle(current: ListDisplay, onChange: (ListDisplay) -> Unit, modifier: Modifier = Modifier) {
    val label = stringResource(R.string.display_this_list)
    Row(modifier.clip(RoundedCornerShape(50)).background(Hap.SurfaceHigh).padding(3.dp).semantics { contentDescription = label }) {
        listOf(
            Triple(ListDisplay.BY_ALBUM, Icons.Rounded.Album, R.string.display_by_album),
            Triple(ListDisplay.BY_ALBUM_WITH_TRACKS, Icons.Rounded.ViewAgenda, R.string.display_by_album_tracks),
            Triple(ListDisplay.BY_TRACK, Icons.AutoMirrored.Rounded.ViewList, R.string.display_by_track),
        ).forEach { (mode, icon, name) -> Segment(icon, stringResource(name), mode == current) { onChange(mode) } }
    }
}

@Composable
private fun Segment(icon: ImageVector, name: String, selected: Boolean, onClick: () -> Unit) {
    Box(
        Modifier.clip(RoundedCornerShape(50)).background(if (selected) Hap.Gold else Hap.SurfaceHigh)
            .pressable(onClick, haptic = HapticFeedbackType.SegmentTick)
            .semantics { this.selected = selected; role = Role.RadioButton; contentDescription = name }
            .padding(horizontal = 12.dp, vertical = 6.dp),
    ) {
        Icon(icon, null, tint = if (selected) Hap.OnGold else Hap.Muted, modifier = Modifier.size(18.dp))
    }
}

/**
 * A list of tracks shown as the person chose: one row per album (tapping opens it), each
 * album followed by its tracks, or the tracks alone.
 */
fun LazyListScope.displayedTracks(
    state: Load<List<Track>>,
    display: ListDisplay,
    lookup: (Long) -> Album?,
    currentId: Long?,
    playing: Boolean,
    onPlay: (Track) -> Unit,
    onMore: (Track) -> Unit,
    onOpenAlbum: (Album) -> Unit,
) {
    when (state) {
        Load.Loading -> item {
            Box(Modifier.fillMaxWidth().padding(40.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator(color = Hap.Gold, strokeWidth = 3.dp) }
        }
        is Load.Failed -> item { ErrorText(state.error, modifier = Modifier.padding(24.dp)) }
        is Load.Ready -> {
            val tracks = state.value
            if (tracks.isEmpty()) {
                item { Text(stringResource(R.string.library_empty), color = Hap.Muted, modifier = Modifier.padding(24.dp)) }
                return
            }
            when (display) {
                ListDisplay.BY_TRACK -> trackItems(state, Leading.COVER, showArtist = true, onPlay = onPlay, onMore = onMore, currentId = currentId, playing = playing)
                ListDisplay.BY_ALBUM -> {
                    val groups = albumGroups(tracks, lookup)
                    items(groups, key = { "a" + it.album.id }) { g ->
                        AlbumGroupRow(g, current = g.tracks.any { it.id == currentId }) { onOpenAlbum(g.album) }
                    }
                }
                ListDisplay.BY_ALBUM_WITH_TRACKS -> {
                    albumGroups(tracks, lookup).forEach { g ->
                        item(key = "h" + g.album.id) { AlbumGroupRow(g, current = false, compact = true) { onOpenAlbum(g.album) } }
                        items(g.tracks, key = { "t" + g.album.id + "-" + it.id }) { t ->
                            TrackRow(t, current = t.id == currentId, playing = playing, onClick = { onPlay(t) }, onMore = { onMore(t) }, leading = Leading.NUMBER, showArtist = t.artist != g.album.artist)
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun AlbumGroupRow(g: AlbumGroup, current: Boolean, compact: Boolean = false, onClick: () -> Unit) {
    val size = if (compact) 44.dp else 56.dp
    Row(
        Modifier.fillMaxWidth().pressable(onClick, haptic = null, scaleDown = 0.99f)
            .padding(start = 16.dp, end = 8.dp, top = if (compact) 14.dp else 7.dp, bottom = 7.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Cover(coverUrl(g.album.coverId), g.album.name, Modifier.size(size), RoundedCornerShape(5.dp), sizePx = 180)
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.Center) {
            Text(
                g.album.name, style = if (compact) MaterialTheme.typography.titleSmall else MaterialTheme.typography.bodyLarge,
                color = if (current) Hap.Gold else Hap.OnSurface, maxLines = 1, overflow = TextOverflow.Ellipsis,
            )
            val sub = listOfNotNull(
                g.album.artist.takeIf { it.isNotEmpty() },
                pluralStringResource(R.plurals.n_tracks, g.tracks.size, g.tracks.size),
            ).joinToString(" · ")
            Text(sub, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Icon(Icons.Rounded.ChevronRight, stringResource(R.string.np_go_to_album), tint = Hap.Muted)
    }
}

/** Open an album from a group. */
fun openAlbum(open: (Dest) -> Unit, a: Album) = open(Dest.Album(a.id, a.name, a.artist, a.coverId))
