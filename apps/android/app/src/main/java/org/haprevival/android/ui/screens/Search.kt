package org.haprevival.android.ui.screens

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
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Person
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.rotate
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.lerp
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import org.haprevival.android.HapApp
import org.haprevival.android.R
import org.haprevival.android.ui.Dest
import org.haprevival.android.ui.LocalActions
import org.haprevival.android.ui.components.Cover
import org.haprevival.android.ui.components.FavoritesTile
import org.haprevival.android.ui.components.PlaylistTile
import org.haprevival.android.ui.components.SectionHeader
import org.haprevival.android.ui.components.TrackRow
import org.haprevival.android.ui.components.coverUrl
import org.haprevival.android.ui.components.playlistDisplayName
import org.haprevival.android.ui.components.pressable
import org.haprevival.android.ui.theme.Hap
import org.haprevival.hapkit.Catalog
import org.haprevival.hapkit.HapText

private data class Tile(val title: Int, val color: Color, val open: Dest)

@Composable
fun SearchScreen(bottomPadding: Dp) {
    val app = HapApp.instance
    val actions = LocalActions.current
    val catalog by app.library.catalog.collectAsState()
    val home by app.library.home.collectAsState()
    val snap by app.session.playing.collectAsState()
    var query by rememberSaveable { mutableStateOf("") }
    var results by androidx.compose.runtime.remember { mutableStateOf(Catalog.Results()) }
    val focus = LocalFocusManager.current

    LaunchedEffect(query, catalog, home) {
        delay(120)
        results = withContext(Dispatchers.Default) { app.library.search(query) }
    }

    Column(Modifier.fillMaxSize()) {
        Text(
            stringResource(R.string.nav_search), style = MaterialTheme.typography.headlineMedium,
            modifier = Modifier.statusBarsPadding().padding(start = 16.dp, top = 18.dp, bottom = 12.dp),
        )
        Row(
            Modifier.padding(horizontal = 16.dp).fillMaxWidth().height(48.dp).clip(RoundedCornerShape(8.dp)).background(Hap.OnSurface),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(Icons.Rounded.Search, null, tint = Hap.Background, modifier = Modifier.padding(horizontal = 12.dp))
            Box(Modifier.weight(1f)) {
                if (query.isEmpty()) Text(stringResource(R.string.search_hint), color = Hap.Faint, style = MaterialTheme.typography.bodyLarge, maxLines = 1)
                BasicTextField(
                    query, { query = it }, singleLine = true,
                    textStyle = MaterialTheme.typography.bodyLarge.copy(color = Hap.Background),
                    cursorBrush = SolidColor(Hap.Ember),
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search),
                    keyboardActions = androidx.compose.foundation.text.KeyboardActions(onSearch = { focus.clearFocus() }),
                    modifier = Modifier.fillMaxWidth(),
                )
            }
            if (query.isNotEmpty()) {
                IconButton(onClick = { query = "" }) { Icon(Icons.Rounded.Close, stringResource(R.string.cd_clear), tint = Hap.Background) }
            }
        }

        if (query.isBlank()) {
            BrowseAll(bottomPadding)
            return@Column
        }

        LazyColumn(contentPadding = PaddingValues(top = 8.dp, bottom = bottomPadding)) {
            if (results.isEmpty) {
                item { Text(stringResource(R.string.search_no_results, query), color = Hap.Muted, modifier = Modifier.padding(24.dp)) }
            }
            val top = results.artists.firstOrNull { HapText.fold(it.name).startsWith(HapText.fold(query)) }
            val topAlbum = results.albums.firstOrNull()
            if (top != null || topAlbum != null) {
                item(key = "top") {
                    SectionHeader(stringResource(R.string.search_top))
                    Row(
                        Modifier.padding(horizontal = 16.dp).fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(Hap.SurfaceHigh)
                            .pressable({
                                if (top != null) actions.open(Dest.Artist(top.id, top.name))
                                else topAlbum?.let { actions.open(Dest.Album(it.id, it.name, it.artist, it.coverId)) }
                            }).padding(16.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        if (top != null) {
                            Cover(coverUrl(catalog?.coverByArtist?.get(HapText.fold(top.name))), top.name, Modifier.size(92.dp), CircleShape, icon = Icons.Rounded.Person)
                        } else if (topAlbum != null) {
                            Cover(coverUrl(topAlbum.coverId), topAlbum.name, Modifier.size(92.dp), RoundedCornerShape(6.dp))
                        }
                        Spacer(Modifier.width(16.dp))
                        Column {
                            Text(top?.name ?: topAlbum?.name.orEmpty(), style = MaterialTheme.typography.headlineSmall, maxLines = 2, overflow = TextOverflow.Ellipsis)
                            Spacer(Modifier.height(6.dp))
                            Text(
                                if (top != null) stringResource(R.string.artist_label) else stringResource(R.string.album_label) + " · " + topAlbum?.artist.orEmpty(),
                                style = MaterialTheme.typography.labelMedium,
                                modifier = Modifier.clip(RoundedCornerShape(50)).background(Hap.Background).padding(horizontal = 10.dp, vertical = 4.dp),
                            )
                        }
                    }
                }
            }
            if (results.tracks.isNotEmpty() || catalog?.hasTracks == false) {
                item(key = "tracksH") { SectionHeader(stringResource(R.string.chip_tracks)) }
                items(results.tracks.take(8), key = { "t" + it.id }) { t ->
                    TrackRow(t, t.id == snap.np.trackId, snap.np.isPlaying, { actions.play(t) }, { actions.trackMenu(t) })
                }
                if (catalog?.hasTracks == false) {
                    item(key = "tracksNote") { Text(stringResource(R.string.search_tracks_note), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(horizontal = 16.dp, vertical = 6.dp)) }
                }
            }
            if (results.artists.isNotEmpty()) {
                item(key = "artistsH") { SectionHeader(stringResource(R.string.chip_artists)) }
                items(results.artists.take(10), key = { "r" + it.id }) { a ->
                    ListRow(a.name, stringResource(R.string.artist_label), { actions.open(Dest.Artist(a.id, a.name)) }) {
                        Cover(coverUrl(catalog?.coverByArtist?.get(HapText.fold(a.name))), a.name, Modifier.size(56.dp), CircleShape, sizePx = 160, icon = Icons.Rounded.Person)
                    }
                }
            }
            if (results.albums.isNotEmpty()) {
                item(key = "albumsH") { SectionHeader(stringResource(R.string.chip_albums)) }
                items(results.albums.take(20), key = { "a" + it.id }) { a ->
                    ListRow(a.name, listOf(stringResource(R.string.album_label), a.artist).filter { it.isNotEmpty() }.joinToString(" · "), { actions.open(Dest.Album(a.id, a.name, a.artist, a.coverId)) }) {
                        Cover(coverUrl(a.coverId), a.name, Modifier.size(56.dp), RoundedCornerShape(4.dp), sizePx = 160)
                    }
                }
            }
            if (results.playlists.isNotEmpty()) {
                item(key = "playlistsH") { SectionHeader(stringResource(R.string.chip_playlists)) }
                items(results.playlists, key = { "p" + it.id }) { p ->
                    ListRow(playlistDisplayName(p), pluralStringResource(R.plurals.n_tracks, p.trackCount, p.trackCount), { actions.open(Dest.Playlist(p.id, p.name)) }) {
                        PlaylistTile(p, Modifier.size(56.dp), RoundedCornerShape(4.dp))
                    }
                }
            }
        }
    }
}

@Composable
private fun BrowseAll(bottomPadding: Dp) {
    val actions = LocalActions.current
    val tiles = listOf(
        Tile(R.string.shelf_recently_added, Hap.Tiles[0], Dest.Category(Dest.Category.Kind.RECENTLY_ADDED)),
        Tile(R.string.chip_favorites, Hap.Tiles[1], Dest.Favorites),
        Tile(R.string.shelf_most_played, Hap.Tiles[2], Dest.Category(Dest.Category.Kind.MOST_PLAYED)),
        Tile(R.string.shelf_recently_played, Hap.Tiles[3], Dest.Category(Dest.Category.Kind.RECENTLY_PLAYED)),
        Tile(R.string.cat_hi_res, Hap.Tiles[5], Dest.Category(Dest.Category.Kind.HI_RES)),
        Tile(R.string.playlist_auto_least_played, Hap.Tiles[4], Dest.Category(Dest.Category.Kind.LEAST_PLAYED)),
    )
    LazyColumn(contentPadding = PaddingValues(start = 16.dp, end = 16.dp, top = 8.dp, bottom = bottomPadding)) {
        item { Text(stringResource(R.string.search_browse), style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 12.dp, bottom = 12.dp)) }
        tiles.chunked(2).forEach { row ->
            item {
                Row(Modifier.padding(bottom = 12.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    row.forEachIndexed { i, t ->
                        Box(
                            Modifier.weight(1f).height(96.dp).clip(RoundedCornerShape(8.dp))
                                .background(Brush.linearGradient(listOf(t.color, lerp(t.color, Hap.Background, 0.35f))))
                                .pressable({ actions.open(t.open) }).padding(12.dp),
                        ) {
                            Text(stringResource(t.title), style = MaterialTheme.typography.titleMedium, color = Hap.OnSurface)
                            val deco = Modifier.align(Alignment.BottomEnd).size(54.dp).rotate(if (i == 0) 22f else -18f)
                            if (t.open == Dest.Favorites) {
                                FavoritesTile(deco, RoundedCornerShape(4.dp))
                            } else {
                                Box(deco.clip(RoundedCornerShape(4.dp)).background(Hap.OnSurface.copy(alpha = 0.12f)))
                            }
                        }
                    }
                }
            }
        }
    }
}
