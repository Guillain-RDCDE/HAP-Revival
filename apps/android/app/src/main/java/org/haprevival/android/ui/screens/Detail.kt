package org.haprevival.android.ui.screens

import android.content.Intent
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
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.PlaylistAdd
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.DragHandle
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.SwipeToDismissBox
import androidx.compose.material3.SwipeToDismissBoxValue
import androidx.compose.material3.rememberSwipeToDismissBoxState
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateListOf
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.zIndex
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import kotlinx.coroutines.launch
import org.haprevival.android.HapApp
import org.haprevival.android.R
import org.haprevival.android.data.EditResult
import org.haprevival.android.ui.Dest
import org.haprevival.android.ui.LocalActions
import org.haprevival.android.ui.components.AlbumCard
import org.haprevival.android.ui.components.ArtistAvatar
import org.haprevival.android.ui.components.ArtistPicture
import org.haprevival.android.ui.components.Cover
import org.haprevival.android.ui.components.FavoritesTile
import org.haprevival.android.ui.components.FormatBadge
import org.haprevival.android.ui.components.Leading
import org.haprevival.android.ui.components.PlaylistTile
import org.haprevival.android.ui.components.TrackRow
import org.haprevival.android.ui.components.coverUrl
import org.haprevival.android.ui.components.formatLength
import org.haprevival.android.ui.components.playlistDisplayName
import org.haprevival.android.data.PlainError
import org.haprevival.android.data.PlainErrors
import org.haprevival.android.ui.components.ErrorText
import org.haprevival.android.ui.components.pressable
import org.haprevival.android.ui.components.rememberArtistBitmap
import org.haprevival.android.ui.components.rememberArtistPhoto
import org.haprevival.android.ui.components.rememberCoverColor
import org.haprevival.android.ui.theme.Hap
import org.haprevival.hapkit.Album
import org.haprevival.hapkit.ArtistPhoto
import org.haprevival.hapkit.ArtistPhotos
import org.haprevival.hapkit.HapText
import org.haprevival.hapkit.Playlist
import org.haprevival.hapkit.Track

/** Loading, failed, or loaded. */
sealed interface Load<out T> {
    data object Loading : Load<Nothing>
    data class Failed(val error: PlainError) : Load<Nothing>
    data class Ready<T>(val value: T) : Load<T>
}

@Composable
fun <T> load(vararg keys: Any?, block: suspend () -> T): Load<T> {
    var attempt by remember { mutableIntStateOf(0) }
    val context = LocalContext.current
    val state by produceState<Load<T>>(Load.Loading, *keys, attempt) {
        value = try {
            Load.Ready(block())
        } catch (e: kotlinx.coroutines.CancellationException) {
            throw e
        } catch (e: Exception) {
            Load.Failed(PlainErrors.of(context, e))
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
            Modifier.fillMaxWidth().background(lerp(color, Hap.Background, 0.7f).copy(alpha = barAlpha)).statusBarsPadding().height(56.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            IconButton(onClick = { actions.back() }, modifier = Modifier.padding(start = 4.dp).size(40.dp).clip(CircleShape).background(Color.Black.copy(alpha = 0.3f * (1 - barAlpha)))) {
                Icon(Icons.AutoMirrored.Rounded.ArrowBack, stringResource(R.string.cd_back), tint = if (barAlpha > 0.5f) Hap.OnSurface else Color.White)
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
private fun FailedRow(error: PlainError) {
    ErrorText(error, modifier = Modifier.padding(24.dp))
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
        is Load.Failed -> item { FailedRow(state.error) }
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
        text, style = MaterialTheme.typography.bodySmall, color = Hap.OnSurface.copy(alpha = 0.72f), maxLines = 2,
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
                ArtistAvatar(artist, coverUrl(artistCover), Modifier.size(24.dp), coverSizePx = 160)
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
                PlayFab { list.firstOrNull { it.playable }?.let { actions.playList(list, it) } }
            }
        }
    }) {
        trackItems(tracks, Leading.NUMBER, showArtist = list.map { it.artist }.distinct().size > 1, onPlay = { actions.playList(list, it) }, onMore = actions::trackMenu, currentId = snap.np.trackId, playing = snap.np.isPlaying)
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
    val songs = load(artistId) { if (artistId > 0) app.library.artistTracks(artistId) else emptyList() }
    val allSongs = (songs as? Load.Ready)?.value.orEmpty()
    val snap by app.session.playing.collectAsState()
    // The artist's picture: their most played album, else their first.
    val coverId = allSongs.filter { it.coverId != null }.maxByOrNull { it.plays }?.takeIf { it.plays > 0 }?.coverId
        ?: catalog?.coverByArtist?.get(HapText.fold(dest.name)) ?: list.firstOrNull { it.coverId != null }?.coverId
    val color = rememberCoverColor(coverUrl(coverId), Hap.SurfaceHighest)
    // Their portrait from the artist base, when it has one; the cover stays the fallback.
    val photo = rememberArtistPhoto(dest.name)
    val portrait = rememberArtistBitmap(photo, ArtistPhotos.LARGE)
    DetailScaffold(dest.name, color, bottomPadding, header = {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            ArtistPicture(portrait, dest.name, coverUrl(coverId), Modifier.size(200.dp).shadow(24.dp, CircleShape), coverSizePx = 1400)
            Spacer(Modifier.height(18.dp))
            Text(dest.name, style = MaterialTheme.typography.headlineMedium, textAlign = TextAlign.Center)
            val meta = listOfNotNull(
                list.size.takeIf { it > 0 }?.let { pluralStringResource(R.plurals.n_albums, it, it) },
                allSongs.size.takeIf { it > 0 }?.let { pluralStringResource(R.plurals.n_tracks, it, it) },
            ).joinToString(" · ")
            if (meta.isNotEmpty()) Meta(meta, centered = true)
            if (allSongs.isNotEmpty()) {
                Row(Modifier.fillMaxWidth().padding(top = 8.dp)) {
                    Spacer(Modifier.weight(1f))
                    PlayFab { allSongs.firstOrNull { it.playable }?.let { actions.playList(allSongs, it) } }
                }
            }
            Spacer(Modifier.height(16.dp))
        }
    }) {
        when (albums) {
            Load.Loading -> item { LoadingRow() }
            is Load.Failed -> item { FailedRow(albums.error) }
            is Load.Ready -> {
                if (list.isNotEmpty()) {
                    item(key = "albums") {
                        org.haprevival.android.ui.components.SectionHeader(stringResource(R.string.chip_albums))
                        org.haprevival.android.ui.components.Shelf(list.sortedByDescending { it.year }, { it.id }) { a ->
                            AlbumCard(a, { actions.open(Dest.Album(a.id, a.name, a.artist, a.coverId)) }, subtitle = a.year)
                        }
                    }
                }
            }
        }
        if (allSongs.isNotEmpty()) {
            item(key = "songs") { org.haprevival.android.ui.components.SectionHeader(stringResource(R.string.artist_all_tracks)) }
            displayedTracks(
                songs, org.haprevival.android.data.ListDisplay.BY_ALBUM_WITH_TRACKS, { id -> catalog?.albums?.firstOrNull { it.id == id } },
                snap.np.trackId, snap.np.isPlaying, onPlay = { actions.playList(allSongs, it) }, onMore = actions::trackMenu,
                onOpenAlbum = { openAlbum(actions::open, it) },
            )
        }
        if (photo != null && portrait != null) item(key = "photoCredit") { PhotoCredit(photo) }
    }
}

/** The portrait's credit, as its licence asks; opens its Commons page. */
@Composable
private fun PhotoCredit(photo: ArtistPhoto) {
    val context = LocalContext.current
    val page = photo.sourcePage
    Text(
        stringResource(R.string.artist_photo_credit, photo.author.ifBlank { "?" }, photo.licence.ifBlank { "?" }),
        style = MaterialTheme.typography.bodySmall, color = Hap.Muted, textAlign = TextAlign.Center,
        modifier = Modifier.fillMaxWidth()
            .then(if (page != null) Modifier.pressable({ runCatching { context.startActivity(Intent(Intent.ACTION_VIEW, page.toUri())) } }, haptic = null) else Modifier)
            .padding(horizontal = 24.dp, vertical = 16.dp),
    )
}

// ---------------------------------------------------------------------- playlist

@Composable
fun PlaylistScreen(dest: Dest.Playlist, bottomPadding: Dp) {
    val app = HapApp.instance
    val actions = LocalActions.current
    val snap by app.session.playing.collectAsState()
    val catalog by app.library.catalog.collectAsState()
    val job by app.library.playlistJob.collectAsState()
    val revision by app.library.playlistRevision.collectAsState()
    val playlist = catalog?.playlists?.firstOrNull { it.id == dest.id } ?: Playlist(dest.id, dest.name, 0, 0)
    val tracks = load(dest.id, revision) { app.library.playlistTracks(dest.id) }
    // The last list read: a failed read-back (player gone) keeps it on screen.
    var lastRead by remember(dest.id) { mutableStateOf<List<Track>?>(null) }
    (tracks as? Load.Ready)?.value?.let { lastRead = it }
    val loaded = lastRead
    // User playlists (ids from 1) can be edited; the player's own lists cannot.
    val editable = playlist.id >= 1
    val edits = remember(dest.id) { PlaylistEditState() }
    LaunchedEffect(loaded) { loaded?.let(edits::reset) }
    val list = if (editable && loaded != null) edits.tracks else loaded.orEmpty()
    val name = playlistDisplayName(playlist)
    var confirmDelete by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    var display by rememberListDisplay("playlist:${dest.id}")
    val firstCover = list.firstOrNull { it.coverId != null }?.coverId
    val color = rememberCoverColor(coverUrl(firstCover), lerp(Hap.Tile, Hap.Gold, 0.15f))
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
                ListDisplayToggle(display, { display = it })
                Spacer(Modifier.weight(1f))
                if (!playlist.automatic) {
                    IconButton(onClick = { confirmDelete = true }) {
                        Icon(Icons.Rounded.DeleteOutline, stringResource(R.string.playlist_delete), tint = Hap.Muted, modifier = Modifier.size(26.dp))
                    }
                    Spacer(Modifier.width(8.dp))
                }
                PlayFab { list.firstOrNull { it.playable }?.let { actions.playList(list, it) } }
            }
            if (editable && list.size > 0) {
                Text(
                    stringResource(R.string.playlist_edit_hint), style = MaterialTheme.typography.bodySmall, color = Hap.Muted,
                    modifier = Modifier.fillMaxWidth().padding(top = 10.dp),
                )
            }
        }
    }) {
        if (display != org.haprevival.android.data.ListDisplay.BY_TRACK) {
            displayedTracks(
                if (loaded != null) Load.Ready(list) else tracks, display, { id -> catalog?.albums?.firstOrNull { it.id == id } },
                snap.np.trackId, snap.np.isPlaying, onPlay = { actions.playList(list, it) }, onMore = actions::trackMenu,
                onOpenAlbum = { openAlbum(actions::open, it) },
            )
        } else if (editable && loaded != null) {
            if (tracks is Load.Failed) item { FailedRow(tracks.error) }
            editableTrackItems(
                edits, busy = job != null, currentId = snap.np.trackId, playing = snap.np.isPlaying,
                onPlay = { actions.playList(edits.tracks, it) }, onMore = actions::trackMenu,
                onRemove = { position, track ->
                    scope.launch { if (app.library.removeFromPlaylist(playlist, position, track) != EditResult.SAVED) edits.rollback() }
                },
                onMove = { from, to, track ->
                    scope.launch { if (app.library.moveInPlaylist(playlist, from, to, track) != EditResult.SAVED) edits.rollback() }
                },
            )
        } else {
            trackItems(tracks, Leading.COVER, showArtist = true, onPlay = { actions.playList(list, it) }, onMore = actions::trackMenu, currentId = snap.np.trackId, playing = snap.np.isPlaying)
        }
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

/**
 * A user playlist as the screen shows it while it is edited: changed at once (the player
 * takes 20 to 30 s to answer an edit), and put back as it was if the player refuses.
 * Each row has a key of its own, since a playlist can hold the same track twice.
 */
class PlaylistEditState {
    class Row(val key: Long, val track: Track)

    private var nextKey = 0L
    val rows = mutableStateListOf<Row>()
    private var before: List<Row> = emptyList()

    val tracks: List<Track> get() = rows.map { it.track }

    /** The row being dragged, how far it is from its slot, and where it started. */
    var dragging by mutableStateOf<Long?>(null)
        private set
    var dragOffset by mutableFloatStateOf(0f)
        private set
    private var dragFrom = -1

    fun reset(tracks: List<Track>) {
        rows.clear()
        rows.addAll(tracks.map { Row(nextKey++, it) })
        before = rows.toList()
        dragging = null
    }

    /**
     * Back to the list as it was before the last edit. New keys: a row keeps its swipe
     * state under its key, and the removed one would come back swiped away.
     */
    fun rollback() {
        rows.clear()
        rows.addAll(before.map { Row(nextKey++, it.track) })
    }

    fun remove(index: Int): Row {
        before = rows.toList()
        return rows.removeAt(index)
    }

    fun startDrag(key: Long) {
        before = rows.toList()
        dragging = key
        dragFrom = rows.indexOfFirst { it.key == key }
        dragOffset = 0f
    }

    /** Follow the finger, swapping with a neighbour once past half its height. */
    fun dragBy(dy: Float, rowHeight: Float) {
        val key = dragging ?: return
        dragOffset += dy
        var i = rows.indexOfFirst { it.key == key }
        while (rowHeight > 0 && dragOffset > rowHeight / 2 && i < rows.lastIndex) {
            rows.add(i + 1, rows.removeAt(i)); i++; dragOffset -= rowHeight
        }
        while (rowHeight > 0 && dragOffset < -rowHeight / 2 && i > 0) {
            rows.add(i - 1, rows.removeAt(i)); i--; dragOffset += rowHeight
        }
    }

    /** Drop the row; returns (from, to, track) when it moved. */
    fun endDrag(): Triple<Int, Int, Track>? {
        val key = dragging ?: return null
        dragging = null
        dragOffset = 0f
        val to = rows.indexOfFirst { it.key == key }
        return if (to >= 0 && dragFrom >= 0 && to != dragFrom) Triple(dragFrom, to, rows[to].track) else null
    }
}

/** A user playlist's rows: swipe one away to remove it, drag its handle to move it. */
@OptIn(ExperimentalMaterial3Api::class)
fun LazyListScope.editableTrackItems(
    edits: PlaylistEditState,
    busy: Boolean,
    currentId: Long?,
    playing: Boolean,
    onPlay: (Track) -> Unit,
    onMore: (Track) -> Unit,
    onRemove: (position: Int, track: Track) -> Unit,
    onMove: (from: Int, to: Int, track: Track) -> Unit,
) {
    if (edits.rows.isEmpty()) {
        item { Text(stringResource(R.string.library_empty), color = Hap.Muted, modifier = Modifier.padding(24.dp)) }
    }
    items(edits.rows, key = { it.key }) { row ->
        val dragged = edits.dragging == row.key
        var height by remember { mutableFloatStateOf(0f) }
        val dismiss = rememberSwipeToDismissBoxState()
        LaunchedEffect(dismiss.currentValue) {
            if (dismiss.currentValue == SwipeToDismissBoxValue.EndToStart) {
                val position = edits.rows.indexOfFirst { it.key == row.key }
                if (position >= 0) {
                    edits.remove(position)
                    onRemove(position, row.track)
                }
            }
        }
        val haptics = LocalHapticFeedback.current
        SwipeToDismissBox(
            state = dismiss,
            enableDismissFromStartToEnd = false,
            gesturesEnabled = !busy && edits.dragging == null,
            modifier = (if (dragged) Modifier.zIndex(1f).graphicsLayer { translationY = edits.dragOffset } else Modifier.animateItem())
                .onSizeChanged { height = it.height.toFloat() },
            backgroundContent = {
                Box(Modifier.fillMaxSize().background(Hap.Danger).padding(horizontal = 24.dp), contentAlignment = Alignment.CenterEnd) {
                    Icon(Icons.Rounded.DeleteOutline, stringResource(R.string.playlist_remove_track), tint = Color.White)
                }
            },
        ) {
            TrackRow(
                row.track, current = row.track.id == currentId, playing = playing, onClick = { onPlay(row.track) }, onMore = { onMore(row.track) },
                leading = Leading.COVER, showArtist = true,
                modifier = Modifier.background(if (dragged) Hap.SurfaceHighest else Hap.Background),
            ) {
                Icon(
                    Icons.Rounded.DragHandle, stringResource(R.string.playlist_move_track),
                    tint = if (busy) Hap.Muted.copy(alpha = 0.4f) else Hap.Muted,
                    modifier = Modifier.padding(end = 8.dp).size(40.dp).padding(8.dp).pointerInput(row.key, busy) {
                        if (busy) return@pointerInput
                        detectDragGestures(
                            onDragStart = {
                                haptics.performHapticFeedback(HapticFeedbackType.GestureThresholdActivate)
                                edits.startDrag(row.key)
                            },
                            onDragEnd = { edits.endDrag()?.let { (from, to, track) -> onMove(from, to, track) } },
                            onDragCancel = { edits.endDrag()?.let { edits.rollback() } },
                            onDrag = { change, amount ->
                                change.consume()
                                edits.dragBy(amount.y, height)
                            },
                        )
                    },
                )
            }
        }
    }
}

/** Four album covers of a playlist in a 2×2 mosaic; one cover when it has fewer albums; its tile when none. */
@Composable
fun Mosaic(tracks: List<Track>, playlist: Playlist, modifier: Modifier) {
    val covers = tracks.mapNotNull { it.coverId }.distinct().take(4)
    if (covers.isEmpty()) {
        PlaylistTile(playlist, modifier, RoundedCornerShape(8.dp))
        return
    }
    if (covers.size < 4) {
        Cover(coverUrl(covers.first()), playlist.name, modifier, RoundedCornerShape(8.dp), sizePx = 400)
        return
    }
    Column(modifier.clip(RoundedCornerShape(8.dp))) {
        covers.chunked(2).forEach { row ->
            Row(Modifier.weight(1f)) {
                row.forEach { id -> Cover(coverUrl(id), id, Modifier.weight(1f).fillMaxSize(), RoundedCornerShape(0.dp), sizePx = 180) }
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
    val catalog by app.library.catalog.collectAsState()
    var display by rememberListDisplay("favourites")
    DetailScaffold(stringResource(R.string.chip_favorites), lerp(Hap.Tile, Hap.Gold, 0.25f), bottomPadding, header = {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            FavoritesTile(Modifier.size(200.dp).shadow(24.dp, RoundedCornerShape(8.dp)), RoundedCornerShape(8.dp))
            Spacer(Modifier.height(20.dp))
            Text(stringResource(R.string.shelf_favorites), style = MaterialTheme.typography.headlineSmall, modifier = Modifier.fillMaxWidth())
            Meta(pluralStringResource(R.plurals.n_tracks, count, count))
            Row(Modifier.fillMaxWidth().padding(top = 8.dp), verticalAlignment = Alignment.CenterVertically) {
                ListDisplayToggle(display, { display = it })
                Spacer(Modifier.weight(1f))
                PlayFab { (tracks as? Load.Ready)?.value?.let { l -> l.firstOrNull { it.playable }?.let { actions.playList(l, it) } } }
            }
        }
    }) {
        val all = (tracks as? Load.Ready)?.value.orEmpty()
        displayedTracks(
            tracks, display, { id -> catalog?.albums?.firstOrNull { it.id == id } }, snap.np.trackId, snap.np.isPlaying,
            onPlay = { actions.playList(all, it) }, onMore = actions::trackMenu, onOpenAlbum = { openAlbum(actions::open, it) },
        )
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
            app.library.hiResTracks().ifEmpty {
                val all = (catalog?.tracks.orEmpty() + app.library.knownTracks() + app.library.favorites()).distinctBy { it.id }
                all.filter { it.format?.isHiRes == true }.take(500)
            }
        } else {
            app.library.playlistTracks(playlistId)
        }
    }
    val title = stringResource(titleRes)
    val color = lerp(Hap.Tiles[dest.kind.ordinal % Hap.Tiles.size], Hap.Gold, 0.18f)
    var display by rememberListDisplay("category:${dest.kind}")
    val all = (tracks as? Load.Ready)?.value.orEmpty()
    DetailScaffold(title, color, bottomPadding, header = {
        Column(Modifier.fillMaxWidth().padding(horizontal = 20.dp, vertical = 12.dp)) {
            Text(title, style = MaterialTheme.typography.headlineLarge)
            if (all.isNotEmpty()) Meta(pluralStringResource(R.plurals.n_tracks, all.size, all.size))
            Row(Modifier.fillMaxWidth().padding(top = 10.dp), verticalAlignment = Alignment.CenterVertically) {
                ListDisplayToggle(display, { display = it })
                Spacer(Modifier.weight(1f))
                if (all.isNotEmpty()) PlayFab { all.firstOrNull { it.playable }?.let { actions.playList(all, it) } }
            }
        }
    }) {
        displayedTracks(
            tracks, display, { id -> catalog?.albums?.firstOrNull { it.id == id } }, snap.np.trackId, snap.np.isPlaying,
            onPlay = { actions.playList(all, it) }, onMore = actions::trackMenu, onOpenAlbum = { openAlbum(actions::open, it) },
        )
    }
}
