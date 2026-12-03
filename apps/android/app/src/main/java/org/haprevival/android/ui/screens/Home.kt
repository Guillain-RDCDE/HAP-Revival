package org.haprevival.android.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.expandVertically
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.shrinkVertically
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
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import org.haprevival.android.HapApp
import org.haprevival.android.R
import org.haprevival.android.data.CatalogProgress
import org.haprevival.android.data.Connection
import org.haprevival.android.ui.Dest
import org.haprevival.android.ui.LocalActions
import org.haprevival.android.ui.Tab
import org.haprevival.android.ui.components.AlbumCard
import org.haprevival.android.ui.components.ArtistCircle
import org.haprevival.android.ui.components.Cover
import org.haprevival.android.ui.components.FavoritesTile
import org.haprevival.android.ui.components.PlaylistCard
import org.haprevival.android.ui.components.SectionHeader
import org.haprevival.android.ui.components.Shelf
import org.haprevival.android.ui.components.TrackCard
import org.haprevival.android.ui.components.coverUrl
import org.haprevival.android.ui.components.ErrorText
import org.haprevival.android.ui.components.pressable
import org.haprevival.android.ui.theme.Hap
import org.haprevival.hapkit.Album
import org.haprevival.hapkit.HapText
import org.haprevival.hapkit.Track
import java.util.Calendar

/** The albums a list of tracks comes from, in order of first appearance. */
fun albumsOf(tracks: List<Track>, known: Map<Long, Album>): List<Album> =
    tracks.filter { it.albumId > 0 }.distinctBy { it.albumId }.map { t ->
        known[t.albumId] ?: Album(t.albumId, t.album, t.artist, 0, 0, "", t.coverId)
    }

@Composable
fun greeting(): String {
    val h = remember { Calendar.getInstance().get(Calendar.HOUR_OF_DAY) }
    return stringResource(
        when (h) {
            in 5..11 -> R.string.greeting_morning
            in 12..17 -> R.string.greeting_afternoon
            else -> R.string.greeting_evening
        },
    )
}

@Composable
fun HomeScreen(bottomPadding: androidx.compose.ui.unit.Dp, onTab: (Tab) -> Unit) {
    val app = HapApp.instance
    val actions = LocalActions.current
    val catalog by app.library.catalog.collectAsState()
    val progress by app.library.progress.collectAsState()
    val error by app.library.error.collectAsState()
    val home by app.library.home.collectAsState()
    val connection by app.session.connection.collectAsState()
    val snap by app.session.playing.collectAsState()
    val firstRun by app.library.firstRun.collectAsState()
    val sync by app.library.sync.collectAsState()
    val counts by app.library.counts.collectAsState()
    val tint = if (snap.np.hasMedia) nowPlayingColor(snap.np) else Hap.Gold.copy(alpha = 0.6f)

    val byId = remember(catalog) { catalog?.albums?.associateBy { it.id }.orEmpty() }
    val recentAlbums = remember(home.recentlyPlayed, byId) { albumsOf(home.recentlyPlayed, byId) }
    val addedAlbums = remember(home.recentlyAdded, byId) { albumsOf(home.recentlyAdded, byId) }
    val mostAlbums = remember(home.mostPlayed, byId) { albumsOf(home.mostPlayed, byId) }
    val rediscover = remember(catalog) {
        val day = Calendar.getInstance().get(Calendar.DAY_OF_YEAR).toLong()
        catalog?.albums?.shuffled(java.util.Random(day))?.take(20).orEmpty()
    }
    val quick = remember(recentAlbums, rediscover) { (recentAlbums + rediscover).distinctBy { it.id }.take(6) }
    val artists = remember(catalog) {
        val c = catalog
        c?.artists?.sortedByDescending { it.trackCount }?.take(20)?.map { it to c.coverByArtist[HapText.fold(it.name)] }.orEmpty()
    }

    LazyColumn(contentPadding = PaddingValues(bottom = bottomPadding)) {
        item(key = "header") {
            Box(
                Modifier.fillMaxWidth().background(Brush.verticalGradient(listOf(tint.copy(alpha = 0.35f), Color.Transparent))),
            ) {
                Column(Modifier.statusBarsPadding().padding(start = 16.dp, end = 4.dp, top = 12.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(greeting(), style = MaterialTheme.typography.headlineMedium, modifier = Modifier.weight(1f))
                        IconButton(onClick = { onTab(Tab.SETTINGS) }) { Icon(Icons.Rounded.Settings, stringResource(R.string.nav_settings)) }
                    }
                    PlayerChip(connection)
                }
            }
        }
        item(key = "firstrun") {
            AnimatedVisibility(firstRun, enter = expandVertically() + fadeIn(), exit = shrinkVertically() + fadeOut()) {
                FirstRunCard(sync, counts, Modifier.padding(horizontal = 16.dp, vertical = 8.dp))
            }
            val failed = sync as? org.haprevival.android.data.SyncState.Failed
            if (failed != null && catalog == null && progress == null) {
                Column(Modifier.padding(16.dp).clip(RoundedCornerShape(12.dp)).background(Hap.SurfaceHigh).padding(16.dp)) {
                    ErrorText(failed.error, color = MaterialTheme.colorScheme.onSurface)
                    Text(
                        stringResource(R.string.retry), color = Hap.Gold, style = MaterialTheme.typography.labelLarge,
                        modifier = Modifier.padding(top = 8.dp).pressable({ app.library.refreshCatalog() }),
                    )
                }
            }
        }
        item(key = "reading") {
            AnimatedVisibility(progress != null && progress?.phase != CatalogProgress.Phase.TRACKS, enter = expandVertically() + fadeIn(), exit = shrinkVertically() + fadeOut()) {
                progress?.let { ReadingCard(it) }
            }
            if (progress == null && catalog == null && error != null) {
                Column(Modifier.padding(16.dp).clip(RoundedCornerShape(12.dp)).background(Hap.SurfaceHigh).padding(16.dp)) {
                    error?.let { ErrorText(it, color = MaterialTheme.colorScheme.onSurface) }
                    Text(
                        stringResource(R.string.retry), color = Hap.Gold, style = MaterialTheme.typography.labelLarge,
                        modifier = Modifier.padding(top = 8.dp).pressable({ app.library.refreshCatalog() }),
                    )
                }
            }
        }
        if (quick.isNotEmpty()) {
            item(key = "quick") {
                Column(Modifier.padding(horizontal = 16.dp, vertical = 10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    quick.chunked(2).forEach { pair ->
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            pair.forEach { a -> QuickTile(a, Modifier.weight(1f)) { actions.open(Dest.Album(a.id, a.name, a.artist, a.coverId)) } }
                            if (pair.size == 1) Spacer(Modifier.weight(1f))
                        }
                    }
                }
            }
        }
        if (addedAlbums.isNotEmpty()) {
            item(key = "added") {
                SectionHeader(stringResource(R.string.shelf_recently_added), action = stringResource(R.string.see_all)) { actions.open(Dest.Category(Dest.Category.Kind.RECENTLY_ADDED)) }
                Shelf(addedAlbums, { it.id }) { a -> AlbumCard(a, { actions.open(Dest.Album(a.id, a.name, a.artist, a.coverId)) }) }
            }
        }
        if (home.favorites.isNotEmpty()) {
            item(key = "favs") {
                SectionHeader(stringResource(R.string.shelf_favorites), action = stringResource(R.string.see_all)) { actions.open(Dest.Favorites) }
                Shelf(home.favorites.take(20), { it.id }) { t -> TrackCard(t, { actions.play(t) }, { actions.trackMenu(t) }) }
            }
        }
        if (mostAlbums.isNotEmpty()) {
            item(key = "most") {
                SectionHeader(stringResource(R.string.shelf_most_played), action = stringResource(R.string.see_all)) { actions.open(Dest.Category(Dest.Category.Kind.MOST_PLAYED)) }
                Shelf(mostAlbums, { it.id }) { a -> AlbumCard(a, { actions.open(Dest.Album(a.id, a.name, a.artist, a.coverId)) }) }
            }
        }
        val playlists = catalog?.playlists.orEmpty()
        if (playlists.any { !it.automatic || it.trackCount > 0 }) {
            item(key = "playlists") {
                SectionHeader(stringResource(R.string.shelf_playlists), action = stringResource(R.string.see_all)) { onTab(Tab.LIBRARY) }
                Shelf(playlists.filter { !it.automatic || it.trackCount > 0 }.sortedBy { it.automatic }, { it.id }) { p -> PlaylistCard(p, { actions.open(Dest.Playlist(p.id, p.name)) }) }
            }
        }
        if (artists.isNotEmpty()) {
            item(key = "artists") {
                SectionHeader(stringResource(R.string.shelf_artists))
                Shelf(artists, { it.first.id }) { (artist, cover) -> ArtistCircle(artist.name, cover, { actions.open(Dest.Artist(artist.id, artist.name)) }) }
            }
        }
        if (rediscover.isNotEmpty()) {
            item(key = "rediscover") {
                SectionHeader(stringResource(R.string.shelf_rediscover))
                Shelf(rediscover, { it.id }) { a -> AlbumCard(a, { actions.open(Dest.Album(a.id, a.name, a.artist, a.coverId)) }, subtitle = listOf(a.year, a.artist).filter { it.isNotEmpty() }.joinToString(" · ")) }
            }
        }
        if (catalog == null && progress == null && quick.isEmpty() && home.loaded) {
            item(key = "empty") {
                Column(Modifier.fillMaxWidth().padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(stringResource(R.string.library_not_read), style = MaterialTheme.typography.bodyLarge)
                    Text(
                        stringResource(R.string.library_read_now), color = Hap.Gold, style = MaterialTheme.typography.labelLarge,
                        modifier = Modifier.padding(top = 10.dp).pressable({ app.library.refreshCatalog() }),
                    )
                }
            }
        }
        item(key = "favtile") {
            if (home.favorites.isEmpty() && home.loaded) {
                Row(
                    Modifier.padding(16.dp).fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(Hap.SurfaceHigh)
                        .pressable({ actions.open(Dest.Favorites) }),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    FavoritesTile(Modifier.size(56.dp))
                    Text(stringResource(R.string.chip_favorites), style = MaterialTheme.typography.titleSmall, modifier = Modifier.padding(horizontal = 12.dp))
                }
            }
        }
    }
}

@Composable
private fun PlayerChip(connection: Connection) {
    val (dot, label) = when (connection) {
        is Connection.Connected -> Hap.Gold to (
            if (connection.host == org.haprevival.hapkit.DemoPlayer.HOST) stringResource(R.string.demo_player)
            else connection.info.model + " · " + connection.host
            )
        is Connection.Connecting -> Hap.Muted to stringResource(R.string.connect_connecting)
        is Connection.Unreachable -> Hap.Danger to stringResource(R.string.connection_lost)
        Connection.None -> Hap.Muted to ""
    }
    if (label.isEmpty()) return
    Row(
        Modifier.padding(top = 2.dp, bottom = 6.dp).clip(RoundedCornerShape(50)).background(Hap.OnSurface.copy(alpha = 0.08f))
            .padding(horizontal = 10.dp, vertical = 5.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(Modifier.size(7.dp).clip(CircleShape).background(dot))
        Spacer(Modifier.width(7.dp))
        Text(label, style = MaterialTheme.typography.labelMedium, color = Hap.OnSurface.copy(alpha = 0.85f), maxLines = 1)
    }
}

@Composable
private fun QuickTile(a: Album, modifier: Modifier, onClick: () -> Unit) {
    Row(
        modifier.height(56.dp).clip(RoundedCornerShape(6.dp)).background(Hap.OnSurface.copy(alpha = 0.07f)).pressable(onClick),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Cover(coverUrl(a.coverId), a.name, Modifier.size(56.dp), RoundedCornerShape(topStart = 6.dp, bottomStart = 6.dp), sizePx = 160)
        Text(a.name, style = MaterialTheme.typography.titleSmall, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(horizontal = 10.dp))
    }
}

@Composable
fun ReadingCard(p: CatalogProgress) {
    Row(
        Modifier.padding(horizontal = 16.dp, vertical = 8.dp).fillMaxWidth().clip(RoundedCornerShape(12.dp))
            .background(Brush.horizontalGradient(listOf(Hap.Gold.copy(alpha = 0.16f), Hap.SurfaceHigh))).padding(16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        CircularProgressIndicator(color = Hap.Gold, strokeWidth = 3.dp, modifier = Modifier.size(28.dp))
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(stringResource(R.string.library_reading_title), style = MaterialTheme.typography.titleSmall)
            Text(
                when (p.phase) {
                    CatalogProgress.Phase.ALBUMS -> stringResource(R.string.library_reading_albums, p.seen)
                    CatalogProgress.Phase.ARTISTS -> stringResource(R.string.library_reading_artists, p.seen)
                    CatalogProgress.Phase.PLAYLISTS -> stringResource(R.string.library_reading_playlists)
                    CatalogProgress.Phase.TRACKS -> stringResource(R.string.settings_indexing, p.seen, p.total)
                },
                style = MaterialTheme.typography.labelMedium, color = Hap.Gold,
            )
            Text(stringResource(R.string.library_reading_body), style = MaterialTheme.typography.bodySmall, modifier = Modifier.padding(top = 4.dp))
        }
    }
}

