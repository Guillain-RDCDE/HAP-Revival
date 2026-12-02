package org.haprevival.android.ui.screens

import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.PlaylistAdd
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.Person
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.haprevival.android.HapApp
import org.haprevival.android.R
import org.haprevival.android.ui.Dest
import org.haprevival.android.ui.LocalActions
import org.haprevival.android.ui.components.AlbumCard
import org.haprevival.android.ui.components.Cover
import org.haprevival.android.ui.components.FavoritesTile
import org.haprevival.android.ui.components.FormatBadge
import org.haprevival.android.ui.components.Leading
import org.haprevival.android.ui.components.PlaylistTile
import org.haprevival.android.ui.components.TrackRow
import org.haprevival.android.ui.components.coverUrl
import org.haprevival.android.ui.components.formatLength
import org.haprevival.android.ui.components.playlistDisplayName
import org.haprevival.android.ui.components.pressable
import org.haprevival.android.ui.components.rememberCoverColor
import org.haprevival.android.ui.theme.Hap
import org.haprevival.hapkit.Album
import org.haprevival.hapkit.HapText
import org.haprevival.hapkit.Playlist
import org.haprevival.hapkit.Track

/** Loading, failed, or loaded. */
sealed interface Load<out T> {
    data object Loading : Load<Nothing>
    data class Failed(val message: String) : Load<Nothing>
    data class Ready<T>(val value: T) : Load<T>
}

@Composable
fun <T> load(vararg keys: Any?, block: suspend () -> T): Load<T> {
    var attempt by remember { mutableIntStateOf(0) }
    val state by produceState<Load<T>>(Load.Loading, *keys, attempt) {
        value = try {
            Load.Ready(block())
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            Load.Failed(e.message ?: e.javaClass.simpleName)
        }
    }
    return state
}

/**
 * The layout every collection shares: a header washed in the cover's colour, and a top
 * bar that fills in with the title once the header has scrolled away.
 */
@Composable
fun DetailScaffold(
    title: String,
    color: Color,
    bottomPadding: Dp,
    header: @Composable () -> Unit,
    content: LazyListScope.() -> Unit,
) {
    val actions = LocalActions.current
    val listState = rememberLazyListState()
    val density = LocalDensity.current
    val solid by remember {
        derivedStateOf {
            if (listState.firstVisibleItemIndex > 0) 1f
            else (listState.firstVisibleItemScrollOffset / with(density) { 260.dp.toPx() }).coerceIn(0f, 1f)
        }
    }
    val barAlpha by animateFloatAsState(if (solid > 0.85f) 1f else 0f, label = "bar")
    Box(Modifier.fillMaxSize()) {
        LazyColumn(state = listState, contentPadding = PaddingValues(bottom = bottomPadding)) {
            item(key = "header") {
                Box(Modifier.fillMaxWidth().background(Brush.verticalGradient(listOf(color.copy(alpha = 0.85f), lerp(color, Hap.Background, 0.7f), Hap.Background)))) {
                    Column(Modifier.statusBarsPadding().padding(top = 48.dp)) { header() }
                }
            }
            content()
        }
        Row(
            Modifier.fillMaxWidth().background(lerp(color, Color.Black, 0.55f).copy(alpha = barAlpha)).statusBarsPadding().height(56.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = { actions.back() }, modifier = Modifier.padding(start = 4.dp).size(40.dp).clip(CircleShape).background(Color.Black.copy(alpha = 0.3f * (1 - barAlpha)))) {
                Icon(Icons.AutoMirrored.Rounded.ArrowBack, stringResource(R.string.cd_back), tint = Color.White)
            }
            Text(
                title, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(horizontal = 12.dp).weight(1f).graphicsLayer { alpha = barAlpha },
            )
        }
    }
}

/** The big gold play button collections carry. */
@Composable
fun PlayFab(onClick: () -> Unit) {
    Box(
        Modifier.size(56.dp).shadow(10.dp, CircleShape).clip(CircleShape).background(Hap.Gold)
            .pressable(onClick, haptic = HapticFeedbackType.Confirm, scaleDown = 0.9f),
        contentAlignment = Alignment.Center,
    ) {
        Icon(Icons.Rounded.PlayArrow, stringResource(R.string.play), tint = Hap.OnGold, modifier = Modifier.size(34.dp))
    }
}

@Composable
private fun LoadingRow() {
    Box(Modifier.fillMaxWidth().padding(40.dp), contentAlignment = Alignment.Center) {
        CircularProgressIndicator(color = Hap.Gold, strokeWidth = 3.dp)
    }
}

@Composable
private fun FailedRow(message: String) {
    Text(stringResource(R.string.library_error, message), style = MaterialTheme.typography.bodyMedium, color = Hap.Muted, modifier = Modifier.padding(24.dp))
}

fun LazyListScope.trackItems(
    state: Load<List<Track>>,
    leading: Leading,
    showArtist: Boolean,
    onPlay: (Track) -> Unit,
    onMore: (Track) -> Unit,
    currentId: Long?,
    playing: Boolean,
    numbered: Boolean = false,
) {
    when (state) {
        Load.Loading -> item { LoadingRow() }
        is Load.Failed -> item { FailedRow(state.message) }
        is Load.Ready -> {
            if (state.value.isEmpty()) {
                item { Text(stringResource(R.string.library_empty), color = Hap.Muted, modifier = Modifier.padding(24.dp)) }
            }
            itemsIndexed(state.value, key = { i, t -> "${t.id}-$i" }) { i, t ->
                TrackRow(
                    t, current = t.id == currentId, playing = playing, onClick = { onPlay(t) }, onMore = { onMore(t) },
                    leading = leading, number = if (numbered) i + 1 else t.trackNumber, showArtist = showArtist,
                )
            }
        }
    }
}

@Composable
private fun Meta(text: String, centered: Boolean = false) {
    Text(
        text, style = MaterialTheme.typography.bodySmall, color = Color.White.copy(alpha = 0.7f), maxLines = 2,
        textAlign = if (centered) TextAlign.Center else TextAlign.Start, modifier = Modifier.fillMaxWidth(),
    )
}

// ---------------------------------------------------------------------- album

@Composable
fun AlbumScreen(dest: Dest.Album, bottomPadding: Dp) {
    val app = HapApp.instance
    val actions = LocalActions.current
    val snap by app.session.playing.collectAsState()
    val catalog by app.library.catalog.collectAsState()
    val tracks = load(dest.id) { app.library.albumTracks(dest.id) }
    val album: Album = catalog?.albums?.firstOrNull { it.id == dest.id } ?: Album(dest.id, dest.name, dest.artist, coverId = dest.coverId)
    val list = (tracks as? Load.Ready)?.value.orEmpty()
    val coverId = album.coverId ?: dest.coverId ?: list.firstOrNull()?.coverId
    val color = rememberCoverColor(coverUrl(coverId), Hap.SurfaceHighest)
    val artist = album.artist.ifEmpty { list.firstOrNull()?.artist.orEmpty() }
    val totalSec = if (list.isNotEmpty()) list.sumOf { it.durationSec } else album.durationSec
    val formats = list.mapNotNull { it.format }.distinctBy { it.label }

    DetailScaffold(album.name, color, bottomPadding, header = {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Cover(coverUrl(coverId), album.name, Modifier.size(232.dp).shadow(24.dp, RoundedCornerShape(8.dp)), RoundedCornerShape(8.dp), sizePx = 720)
            Spacer(Modifier.height(20.dp))
            Text(album.name, style = MaterialTheme.typography.headlineSmall, modifier = Modifier.fillMaxWidth())
            Spacer(Modifier.height(8.dp))
            Row(Modifier.fillMaxWidth().pressable({ actions.open(Dest.Artist(list.firstOrNull()?.artistId ?: 0, artist)) }, haptic = null), verticalAlignment = Alignment.CenterVertically) {
                val artistCover = catalog?.coverByArtist?.get(HapText.fold(artist)) ?: coverId
                Cover(coverUrl(artistCover), artist, Modifier.size(24.dp), CircleShape, sizePx = 160)
                Spacer(Modifier.width(8.dp))
                Text(artist, style = MaterialTheme.typography.titleSmall)
            }
            Spacer(Modifier.height(6.dp))
            Meta(
                listOfNotNull(
                    stringResource(R.string.album_label),
                    album.year.takeIf { it.isNotEmpty() && it != "0" },
                    if (list.isNotEmpty() || album.trackCount > 0) pluralStringResource(R.plurals.n_tracks, list.size.takeIf { it > 0 } ?: album.trackCount, list.size.takeIf { it > 0 } ?: album.trackCount) else null,
                    if (totalSec > 0) formatLength(totalSec) else null,
                ).joinToString(" · "),
            )
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Row(Modifier.weight(1f), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    formats.take(3).forEach { FormatBadge(it) }
                }
                IconButton(onClick = { if (list.isNotEmpty()) actions.addToPlaylist(list.map { it.id }, album.name) }) {
                    Icon(Icons.AutoMirrored.Rounded.PlaylistAdd, stringResource(R.string.add_album_to_playlist), tint = Hap.Muted, modifier = Modifier.size(28.dp))
                }
                Spacer(Modifier.width(8.dp))
                PlayFab {
                    list.firstOrNull()?.let {
                        actions.play(it)
                        app.session.message(R.string.play_first_note)
                    }
                }
            }
        }
    }) {
        trackItems(tracks, Leading.NUMBER, showArtist = list.map { it.artist }.distinct().size > 1, onPlay = actions::play, onMore = actions::trackMenu, currentId = snap.np.trackId, playing = snap.np.isPlaying)
    }
}

// ---------------------------------------------------------------------- artist

@Composable
fun ArtistScreen(dest: Dest.Artist, bottomPadding: Dp) {
    val app = HapApp.instance
    val actions = LocalActions.current
    val catalog by app.library.catalog.collectAsState()
    val fromCatalog = remember(catalog, dest.name) { catalog?.albumsBy(dest.name).orEmpty() }
    val artistId = dest.id.takeIf { it > 0 } ?: catalog?.artists?.firstOrNull { HapText.fold(it.name) == HapText.fold(dest.name) }?.id ?: 0
    val albums = load(artistId, fromCatalog.size) {
        val fetched = if (artistId > 0) app.library.artistAlbums(artistId) else emptyList()
        (fetched + fromCatalog).distinctBy { it.id }
    }
    val list = (albums as? Load.Ready)?.value.orEmpty()
    val coverId = catalog?.coverByArtist?.get(HapText.fold(dest.name)) ?: list.firstOrNull()?.coverId
    val color = rememberCoverColor(coverUrl(coverId), Hap.SurfaceHighest)
    DetailScaffold(dest.name, color, bottomPadding, header = {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Cover(coverUrl(coverId), dest.name, Modifier.size(200.dp).shadow(24.dp, CircleShape), CircleShape, sizePx = 720, icon = Icons.Rounded.Person)
            Spacer(Modifier.height(18.dp))
            Text(dest.name, style = MaterialTheme.typography.headlineMedium, textAlign = TextAlign.Center)
            if (list.isNotEmpty()) Meta(pluralStringResource(R.plurals.n_albums, list.size, list.size), centered = true)
            Spacer(Modifier.height(16.dp))
        }
    }) {
        when (albums) {
            Load.Loading -> item { LoadingRow() }
            is Load.Failed -> item { FailedRow(albums.message) }
            is Load.Ready -> {
                list.sortedByDescending { it.year }.chunked(2).forEach { pair ->
                    item(key = pair.joinToString { it.id.toString() }) {
                        Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                            pair.forEach { a ->
                                Box(Modifier.weight(1f)) {
                                    AlbumCard(a, { actions.open(Dest.Album(a.id, a.name, a.artist, a.coverId)) }, width = null, subtitle = a.year)
                                }
                            }
                            if (pair.size == 1) Spacer(Modifier.weight(1f))
                        }
                    }
                }
            }
        }
    }
}

// ---------------------------------------------------------------------- playlist

@Composable
fun PlaylistScreen(dest: Dest.Playlist, bottomPadding: Dp) {
    val app = HapApp.instance
    val actions = LocalActions.current
    val snap by app.session.playing.collectAsState()
    val catalog by app.library.catalog.collectAsState()
    val job by app.library.playlistJob.collectAsState()
    val playlist = catalog?.playlists?.firstOrNull { it.id == dest.id } ?: Playlist(dest.id, dest.name, 0, 0)
    val tracks = load(dest.id, playlist.trackCount, job == null) { app.library.playlistTracks(dest.id) }
    val list = (tracks as? Load.Ready)?.value.orEmpty()
    val name = playlistDisplayName(playlist)
    var confirmDelete by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val color = lerp(Hap.Placeholders[Math.floorMod(name.hashCode(), Hap.Placeholders.size)], Hap.Gold, 0.15f)
    DetailScaffold(name, color, bottomPadding, header = {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Mosaic(list, playlist, Modifier.size(220.dp).shadow(24.dp, RoundedCornerShape(8.dp)))
            Spacer(Modifier.height(20.dp))
            Text(name, style = MaterialTheme.typography.headlineSmall, modifier = Modifier.fillMaxWidth())
            Spacer(Modifier.height(6.dp))
            Meta(
                listOf(
                    stringResource(if (playlist.automatic) R.string.playlist_automatic else R.string.playlist_yours),
                    pluralStringResource(R.plurals.n_tracks, list.size.takeIf { it > 0 } ?: playlist.trackCount, list.size.takeIf { it > 0 } ?: playlist.trackCount),
                ).joinToString(" · ").let { if (list.isNotEmpty()) it + " · " + formatLength(list.sumOf { t -> t.durationSec }) else it },
            )
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                Spacer(Modifier.weight(1f))
                if (!playlist.automatic) {
                    IconButton(onClick = { confirmDelete = true }) {
                        Icon(Icons.Rounded.DeleteOutline, stringResource(R.string.playlist_delete), tint = Hap.Muted, modifier = Modifier.size(26.dp))
                    }
                    Spacer(Modifier.width(8.dp))
                }
                PlayFab {
                    list.firstOrNull()?.let {
                        actions.play(it)
                        app.session.message(R.string.play_first_note)
                    }
                }
            }
        }
    }) {
        trackItems(tracks, Leading.COVER, showArtist = true, onPlay = actions::play, onMore = actions::trackMenu, currentId = snap.np.trackId, playing = snap.np.isPlaying)
    }
    if (confirmDelete) {
        AlertDialog(
            onDismissRequest = { confirmDelete = false },
            containerColor = Hap.SurfaceHigh,
            title = { Text(stringResource(R.string.playlist_delete)) },
            text = { Text(stringResource(R.string.playlist_delete_confirm, name)) },
            confirmButton = {
                TextButton(onClick = {
                    confirmDelete = false
                    scope.launch { if (app.library.deletePlaylist(playlist)) actions.back() }
                }) { Text(stringResource(R.string.delete), color = Hap.Danger) }
            },
            dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text(stringResource(R.string.cancel)) } },
        )
    }
}

/** Four covers from a playlist, or its gradient tile when it has fewer. */
@Composable
fun Mosaic(tracks: List<Track>, playlist: Playlist, modifier: Modifier) {
    val covers = tracks.mapNotNull { it.coverId }.distinct().take(4)
    if (covers.size < 4) {
        PlaylistTile(playlist, modifier, RoundedCornerShape(8.dp))
        return
    }
    Column(modifier.clip(RoundedCornerShape(8.dp))) {
        covers.chunked(2).forEach { row ->
            Row(Modifier.weight(1f)) {
                row.forEach { id -> Cover(coverUrl(id), id, Modifier.weight(1f).fillMaxSize(), RoundedCornerShape(0.dp), sizePx = 360) }
            }
        }
    }
}

// ---------------------------------------------------------------------- favourites and categories

@Composable
fun FavoritesScreen(bottomPadding: Dp) {
    val app = HapApp.instance
    val actions = LocalActions.current
    val snap by app.session.playing.collectAsState()
    val home by app.library.home.collectAsState()
    val tracks = if (home.loaded) Load.Ready(home.favorites) else load("favs") { app.library.favorites() }
    val count = (tracks as? Load.Ready)?.value?.size ?: 0
    DetailScaffold(stringResource(R.string.chip_favorites), Color(0xFF6A3FD0), bottomPadding, header = {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            FavoritesTile(Modifier.size(200.dp).shadow(24.dp, RoundedCornerShape(8.dp)), RoundedCornerShape(8.dp))
            Spacer(Modifier.height(20.dp))
            Text(stringResource(R.string.shelf_favorites), style = MaterialTheme.typography.headlineSmall, modifier = Modifier.fillMaxWidth())
            Meta(pluralStringResource(R.plurals.n_tracks, count, count))
            Row(Modifier.fillMaxWidth().padding(top = 8.dp)) {
                Spacer(Modifier.weight(1f))
                PlayFab { (tracks as? Load.Ready)?.value?.firstOrNull()?.let { actions.play(it) } }
            }
        }
    }) {
        trackItems(tracks, Leading.COVER, showArtist = true, onPlay = actions::play, onMore = actions::trackMenu, currentId = snap.np.trackId, playing = snap.np.isPlaying)
    }
}

@Composable
fun CategoryScreen(dest: Dest.Category, bottomPadding: Dp) {
    val app = HapApp.instance
    val actions = LocalActions.current
    val snap by app.session.playing.collectAsState()
    val catalog by app.library.catalog.collectAsState()
    val (titleRes, playlistId) = when (dest.kind) {
        Dest.Category.Kind.RECENTLY_ADDED -> R.string.shelf_recently_added to Playlist.NEWLY_ADDED
        Dest.Category.Kind.MOST_PLAYED -> R.string.shelf_most_played to Playlist.MOST_PLAYED
        Dest.Category.Kind.RECENTLY_PLAYED -> R.string.shelf_recently_played to Playlist.RECENTLY_PLAYED
        Dest.Category.Kind.LEAST_PLAYED -> R.string.playlist_auto_least_played to Playlist.LEAST_PLAYED
        Dest.Category.Kind.HI_RES -> R.string.cat_hi_res to 0L
    }
    val tracks = load(dest.kind, catalog?.tracks?.size) {
        if (dest.kind == Dest.Category.Kind.HI_RES) {
            val all = (catalog?.tracks.orEmpty() + app.library.knownTracks() + app.library.favorites()).distinctBy { it.id }
            all.filter { it.format?.isHiRes == true }.take(500)
        } else {
            app.library.playlistTracks(playlistId)
        }
    }
    val title = stringResource(titleRes)
    val color = Hap.Tiles[dest.kind.ordinal % Hap.Tiles.size]
    DetailScaffold(title, color, bottomPadding, header = {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 12.dp)) {
            Text(title, style = MaterialTheme.typography.headlineLarge)
            val n = (tracks as? Load.Ready)?.value?.size ?: 0
            if (n > 0) Meta(pluralStringResource(R.plurals.n_tracks, n, n))
        }
    }) {
        trackItems(tracks, Leading.COVER, showArtist = true, onPlay = actions::play, onMore = actions::trackMenu, currentId = snap.np.trackId, playing = snap.np.isPlaying)
    }
}
