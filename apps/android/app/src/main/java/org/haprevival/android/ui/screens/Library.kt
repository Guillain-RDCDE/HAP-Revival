package org.haprevival.android.ui.screens

import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Sort
import androidx.compose.material.icons.automirrored.rounded.ViewList
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.GridView
import androidx.compose.material.icons.rounded.Person
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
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
import org.haprevival.android.ui.components.Leading
import org.haprevival.android.ui.components.Pill
import org.haprevival.android.ui.components.PlaylistTile
import org.haprevival.android.ui.components.TrackRow
import org.haprevival.android.ui.components.coverUrl
import org.haprevival.android.ui.components.playlistDisplayName
import org.haprevival.android.ui.components.rowClick
import org.haprevival.android.ui.theme.Hap
import org.haprevival.hapkit.HapText

enum class LibFilter { PLAYLISTS, ALBUMS, ARTISTS, FAVORITES, TRACKS }

@Composable
fun LibraryScreen(bottomPadding: Dp) {
    val app = HapApp.instance
    val actions = LocalActions.current
    val catalog by app.library.catalog.collectAsState()
    val progress by app.library.progress.collectAsState()
    val home by app.library.home.collectAsState()
    val snap by app.session.playing.collectAsState()
    var filter by rememberSaveable { mutableStateOf(LibFilter.ALBUMS) }
    var sort by remember { mutableStateOf(app.prefs.albumSort) }
    var grid by remember { mutableStateOf(app.prefs.albumGrid) }
    var sortMenu by remember { mutableStateOf(false) }
    var newPlaylist by remember { mutableStateOf(false) }

    Column(Modifier.fillMaxSize()) {
        Row(Modifier.statusBarsPadding().padding(start = 16.dp, end = 4.dp, top = 12.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(stringResource(R.string.nav_library), style = MaterialTheme.typography.headlineMedium, modifier = Modifier.weight(1f))
            if (filter == LibFilter.ALBUMS) {
                Box {
                    IconButton(onClick = { sortMenu = true }) { Icon(Icons.AutoMirrored.Rounded.Sort, stringResource(R.string.cd_sort)) }
                    DropdownMenu(sortMenu, { sortMenu = false }, containerColor = Hap.SurfaceHighest) {
                        listOf("name" to R.string.sort_name, "artist" to R.string.sort_artist, "year" to R.string.sort_year).forEach { (k, res) ->
                            DropdownMenuItem(
                                text = { Text(stringResource(res), color = if (sort == k) Hap.Gold else Hap.OnSurface) },
                                onClick = { sort = k; app.prefs.albumSort = k; sortMenu = false },
                            )
                        }
                    }
                }
                IconButton(onClick = { grid = !grid; app.prefs.albumGrid = grid }) {
                    Icon(if (grid) Icons.AutoMirrored.Rounded.ViewList else Icons.Rounded.GridView, stringResource(if (grid) R.string.cd_list else R.string.cd_grid))
                }
            }
            IconButton(onClick = { newPlaylist = true }) { Icon(Icons.Rounded.Add, stringResource(R.string.playlist_new)) }
        }
        val filters = buildList {
            add(LibFilter.PLAYLISTS to R.string.chip_playlists)
            add(LibFilter.ALBUMS to R.string.chip_albums)
            add(LibFilter.ARTISTS to R.string.chip_artists)
            add(LibFilter.FAVORITES to R.string.chip_favorites)
            if (catalog?.hasTracks == true) add(LibFilter.TRACKS to R.string.chip_tracks)
        }
        LazyRow(contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            items(filters) { (f, res) -> Pill(stringResource(res), selected = filter == f, onClick = { filter = f }) }
        }
        progress?.let { ReadingCard(it) }

        AnimatedContent(filter, transitionSpec = { fadeIn() togetherWith fadeOut() }, label = "lib") { f ->
            val c = catalog
            when (f) {
                LibFilter.ALBUMS -> {
                    val albums = remember(c, sort) {
                        val list = c?.albums.orEmpty()
                        when (sort) {
                            "artist" -> list.sortedWith(compareBy({ HapText.fold(it.artist) }, { it.year }))
                            "year" -> list.sortedByDescending { it.year }
                            else -> list.sortedBy { HapText.fold(it.name) }
                        }
                    }
                    if (albums.isEmpty()) EmptyLibrary()
                    else if (grid) {
                        LazyVerticalGrid(
                            GridCells.Adaptive(150.dp), contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 8.dp, bottom = bottomPadding),
                            horizontalArrangement = Arrangement.spacedBy(14.dp), verticalArrangement = Arrangement.spacedBy(18.dp),
                        ) {
                            items(albums, key = { it.id }) { a ->
                                AlbumCard(a, { actions.open(Dest.Album(a.id, a.name, a.artist, a.coverId)) }, width = null)
                            }
                        }
                    } else {
                        LazyColumn(contentPadding = PaddingValues(bottom = bottomPadding)) {
                            items(albums, key = { it.id }) { a ->
                                ListRow(
                                    title = a.name, subtitle = listOf(stringResource(R.string.album_label), a.artist).filter { it.isNotEmpty() }.joinToString(" · "),
                                    onClick = { actions.open(Dest.Album(a.id, a.name, a.artist, a.coverId)) },
                                ) { Cover(coverUrl(a.coverId), a.name, Modifier.size(56.dp), RoundedCornerShape(4.dp), sizePx = 160) }
                            }
                        }
                    }
                }
                LibFilter.ARTISTS -> {
                    val artists = remember(c) { c?.artists.orEmpty().filter { it.name.isNotBlank() }.sortedBy { HapText.fold(it.name) } }
                    if (artists.isEmpty()) EmptyLibrary()
                    else LazyColumn(contentPadding = PaddingValues(bottom = bottomPadding)) {
                        items(artists, key = { it.id }) { a ->
                            ListRow(
                                title = a.name, subtitle = stringResource(R.string.artist_label),
                                onClick = { actions.open(Dest.Artist(a.id, a.name)) },
                            ) { Cover(coverUrl(c?.coverByArtist?.get(HapText.fold(a.name))), a.name, Modifier.size(56.dp), CircleShape, sizePx = 160, icon = Icons.Rounded.Person) }
                        }
                    }
                }
                LibFilter.PLAYLISTS -> {
                    val playlists = c?.playlists.orEmpty().sortedWith(compareBy({ it.automatic }, { HapText.fold(it.name) }))
                    LazyColumn(contentPadding = PaddingValues(bottom = bottomPadding)) {
                        item {
                            ListRow(title = stringResource(R.string.playlist_new), subtitle = "", onClick = { newPlaylist = true }) {
                                Box(Modifier.size(56.dp).clip(RoundedCornerShape(4.dp)).background(Hap.SurfaceHighest), contentAlignment = Alignment.Center) {
                                    Icon(Icons.Rounded.Add, null, tint = Hap.Gold, modifier = Modifier.size(30.dp))
                                }
                            }
                        }
                        item {
                            ListRow(
                                title = stringResource(R.string.shelf_favorites),
                                subtitle = if (home.loaded) pluralStringResource(R.plurals.n_tracks, home.favorites.size, home.favorites.size) else "",
                                onClick = { actions.open(Dest.Favorites) },
                            ) { FavoritesTile(Modifier.size(56.dp), RoundedCornerShape(4.dp)) }
                        }
                        items(playlists, key = { it.id }) { p ->
                            ListRow(
                                title = playlistDisplayName(p),
                                subtitle = stringResource(if (p.automatic) R.string.playlist_automatic else R.string.playlist_label) + " · " +
                                    pluralStringResource(R.plurals.n_tracks, p.trackCount, p.trackCount),
                                onClick = { actions.open(Dest.Playlist(p.id, p.name)) },
                            ) { PlaylistTile(p, Modifier.size(56.dp), RoundedCornerShape(4.dp)) }
                        }
                    }
                }
                LibFilter.FAVORITES -> {
                    LazyColumn(contentPadding = PaddingValues(bottom = bottomPadding)) {
                        if (home.loaded && home.favorites.isEmpty()) item { EmptyLibrary() }
                        items(home.favorites, key = { it.id }) { t ->
                            TrackRow(t, t.id == snap.np.trackId, snap.np.isPlaying, { actions.play(t) }, { actions.trackMenu(t) })
                        }
                    }
                }
                LibFilter.TRACKS -> {
                    val tracks = remember(c) { c?.tracks.orEmpty().sortedBy { HapText.fold(it.name) } }
                    LazyColumn(contentPadding = PaddingValues(bottom = bottomPadding)) {
                        items(tracks, key = { it.id }) { t ->
                            TrackRow(t, t.id == snap.np.trackId, snap.np.isPlaying, { actions.play(t) }, { actions.trackMenu(t) }, leading = Leading.COVER)
                        }
                    }
                }
            }
        }
    }

    if (newPlaylist) NewPlaylistDialog(onDismiss = { newPlaylist = false }) { p -> actions.open(Dest.Playlist(p.id, p.name)) }
}

@Composable
fun ListRow(title: String, subtitle: String, onClick: () -> Unit, art: @Composable () -> Unit) {
    Row(Modifier.fillMaxWidth().rowClick(onClick).padding(horizontal = 16.dp, vertical = 7.dp), verticalAlignment = Alignment.CenterVertically) {
        art()
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(title, style = MaterialTheme.typography.bodyLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
            if (subtitle.isNotEmpty()) Text(subtitle, style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
private fun EmptyLibrary() {
    val app = HapApp.instance
    val progress by app.library.progress.collectAsState()
    val catalog by app.library.catalog.collectAsState()
    Column(Modifier.fillMaxWidth().padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Text(stringResource(if (progress != null) R.string.library_reading_title else R.string.library_empty), style = MaterialTheme.typography.bodyLarge, color = Hap.Muted)
        if (progress == null && catalog == null) {
            TextButton(onClick = { app.library.refreshCatalog() }) { Text(stringResource(R.string.library_read_now), color = Hap.Gold) }
        }
    }
}

/** Name a new playlist; it is created on the player at once (an empty list). */
@Composable
fun NewPlaylistDialog(onDismiss: () -> Unit, onCreated: (org.haprevival.hapkit.Playlist) -> Unit) {
    val app = HapApp.instance
    val scope = rememberCoroutineScope()
    var name by remember { mutableStateOf("") }
    var busy by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onDismiss,
        containerColor = Hap.SurfaceHigh,
        title = { Text(stringResource(R.string.playlist_new)) },
        text = {
            OutlinedTextField(
                name, { name = it }, singleLine = true, label = { Text(stringResource(R.string.playlist_name_hint)) },
                colors = OutlinedTextFieldDefaults.colors(focusedBorderColor = Hap.Gold, focusedLabelColor = Hap.Gold, cursorColor = Hap.Gold),
            )
        },
        confirmButton = {
            TextButton(enabled = name.isNotBlank() && !busy, onClick = {
                busy = true
                scope.launch {
                    val p = app.library.createPlaylist(name)
                    busy = false
                    onDismiss()
                    if (p != null) onCreated(p)
                }
            }) { Text(stringResource(R.string.playlist_create), color = Hap.Gold) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.cancel)) } },
    )
}
