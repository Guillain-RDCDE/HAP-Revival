package org.haprevival.android.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.PlaylistAdd
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.Album
import androidx.compose.material.icons.rounded.Favorite
import androidx.compose.material.icons.rounded.FavoriteBorder
import androidx.compose.material.icons.rounded.Person
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.ModalBottomSheet
import androidx.compose.material3.Text
import androidx.compose.material3.rememberModalBottomSheetState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.haprevival.android.HapApp
import org.haprevival.android.R
import org.haprevival.android.ui.components.Cover
import org.haprevival.android.ui.components.FormatBadge
import org.haprevival.android.ui.components.PlaylistTile
import org.haprevival.android.ui.components.coverUrl
import org.haprevival.android.ui.components.rowClick
import org.haprevival.android.ui.theme.Hap
import org.haprevival.hapkit.Playlist
import org.haprevival.hapkit.Track

@Composable
private fun SheetAction(icon: ImageVector, text: String, tint: androidx.compose.ui.graphics.Color = Hap.OnSurface, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().rowClick(onClick).padding(horizontal = 20.dp, vertical = 14.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(icon, null, tint = tint, modifier = Modifier.size(24.dp))
        Spacer(Modifier.width(18.dp))
        Text(text, style = MaterialTheme.typography.bodyLarge)
    }
}

/** Long-press on a track: play, favourite, add to a playlist, go to its album or artist. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun TrackMenu(track: Track, onDismiss: () -> Unit) {
    val actions = org.haprevival.android.ui.LocalActions.current
    val session = HapApp.instance.session
    val state = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = state, containerColor = Hap.SurfaceHigh) {
        Column(Modifier.padding(bottom = 24.dp)) {
            Row(Modifier.padding(horizontal = 20.dp, vertical = 4.dp), verticalAlignment = Alignment.CenterVertically) {
                Cover(coverUrl(track.coverId), track.album.ifEmpty { track.name }, Modifier.size(56.dp), RoundedCornerShape(4.dp), sizePx = 160)
                Spacer(Modifier.width(14.dp))
                Column(Modifier.weight(1f)) {
                    Text(track.name, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Text(listOf(track.artist, track.album).filter { it.isNotEmpty() }.joinToString(" · "), style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    Spacer(Modifier.height(4.dp))
                    FormatBadge(track.format)
                }
            }
            HorizontalDivider(Modifier.padding(vertical = 10.dp), color = Hap.Outline)
            SheetAction(Icons.Rounded.PlayArrow, stringResource(R.string.play)) { onDismiss(); actions.play(track) }
            SheetAction(
                if (track.isFavorite) Icons.Rounded.Favorite else Icons.Rounded.FavoriteBorder,
                stringResource(if (track.isFavorite) R.string.favorite_remove else R.string.favorite_add),
                tint = if (track.isFavorite) Hap.Gold else Hap.OnSurface,
            ) {
                onDismiss()
                session.setFavorite(track.id, !track.isFavorite)
            }
            SheetAction(Icons.AutoMirrored.Rounded.PlaylistAdd, stringResource(R.string.playlist_add_to)) {
                onDismiss()
                actions.addToPlaylist(listOf(track.id), track.name)
            }
            if (track.albumId > 0) {
                SheetAction(Icons.Rounded.Album, stringResource(R.string.go_to_album)) {
                    onDismiss()
                    actions.open(Dest.Album(track.albumId, track.album, track.artist, track.coverId))
                }
            }
            if (track.artist.isNotEmpty()) {
                SheetAction(Icons.Rounded.Person, stringResource(R.string.go_to_artist)) {
                    onDismiss()
                    actions.open(Dest.Artist(track.artistId, track.artist))
                }
            }
        }
    }
}

/** Pick a playlist (or make one) for [trackIds]; the writes are paced by hapkit. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AddToPlaylistSheet(trackIds: List<Long>, title: String, onDismiss: () -> Unit, onNew: () -> Unit) {
    val app = HapApp.instance
    val catalog by app.library.catalog.collectAsState()
    val mine = catalog?.playlists.orEmpty().filter { !it.automatic }.sortedBy { it.name.lowercase() }
    val state = rememberModalBottomSheetState(skipPartiallyExpanded = true)
    ModalBottomSheet(onDismissRequest = onDismiss, sheetState = state, containerColor = Hap.SurfaceHigh) {
        Column(Modifier.padding(bottom = 24.dp).verticalScroll(rememberScrollState())) {
            Text(stringResource(R.string.playlist_add_to), style = MaterialTheme.typography.titleLarge, modifier = Modifier.padding(horizontal = 20.dp))
            Text(
                title + " · " + pluralStringResource(R.plurals.n_tracks, trackIds.size, trackIds.size),
                style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(horizontal = 20.dp, vertical = 2.dp),
            )
            if (trackIds.size > 1) {
                Text(stringResource(R.string.playlist_pacing_note), style = MaterialTheme.typography.bodySmall, color = Hap.Gold, modifier = Modifier.padding(horizontal = 20.dp, vertical = 4.dp))
            }
            Spacer(Modifier.height(8.dp))
            Row(Modifier.fillMaxWidth().rowClick(onNew).padding(horizontal = 20.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.size(48.dp).clip(RoundedCornerShape(4.dp)).background(Hap.SurfaceHighest), verticalArrangement = androidx.compose.foundation.layout.Arrangement.Center, horizontalAlignment = Alignment.CenterHorizontally) {
                    Icon(Icons.Rounded.Add, null, tint = Hap.Gold)
                }
                Spacer(Modifier.width(14.dp))
                Text(stringResource(R.string.playlist_new), style = MaterialTheme.typography.bodyLarge)
            }
            mine.forEach { p: Playlist ->
                Row(
                    Modifier.fillMaxWidth().rowClick({ onDismiss(); app.library.addToPlaylist(p, trackIds) }).padding(horizontal = 20.dp, vertical = 10.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    PlaylistTile(p, Modifier.size(48.dp), RoundedCornerShape(4.dp))
                    Spacer(Modifier.width(14.dp))
                    Column {
                        Text(p.name, style = MaterialTheme.typography.bodyLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(pluralStringResource(R.plurals.n_tracks, p.trackCount, p.trackCount), style = MaterialTheme.typography.bodySmall)
                    }
                }
            }
        }
    }
}
