package org.haprevival.android.ui

import androidx.activity.compose.BackHandler
import androidx.compose.animation.AnimatedContent
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.tween
import androidx.compose.animation.fadeIn
import androidx.compose.animation.fadeOut
import androidx.compose.animation.slideInHorizontally
import androidx.compose.animation.slideInVertically
import androidx.compose.animation.slideOutHorizontally
import androidx.compose.animation.slideOutVertically
import androidx.compose.animation.togetherWith
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.asPaddingValues
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.windowInsetsTopHeight
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Home
import androidx.compose.material.icons.outlined.LibraryMusic
import androidx.compose.material.icons.outlined.Settings
import androidx.compose.material.icons.rounded.Home
import androidx.compose.material.icons.rounded.LibraryMusic
import androidx.compose.material.icons.rounded.Search
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Snackbar
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalResources
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.haprevival.android.HapApp
import org.haprevival.android.R
import org.haprevival.android.data.Connection
import org.haprevival.android.ui.components.pressable
import org.haprevival.android.ui.screens.AlbumScreen
import org.haprevival.android.ui.screens.ArtistScreen
import org.haprevival.android.ui.screens.CategoryScreen
import org.haprevival.android.ui.screens.ConnectScreen
import org.haprevival.android.ui.screens.FavoritesScreen
import org.haprevival.android.ui.screens.HomeScreen
import org.haprevival.android.ui.screens.LibraryScreen
import org.haprevival.android.ui.screens.MiniPlayer
import org.haprevival.android.ui.screens.NewPlaylistDialog
import org.haprevival.android.ui.screens.NowPlayingScreen
import org.haprevival.android.ui.screens.PlaylistScreen
import org.haprevival.android.ui.screens.SearchScreen
import org.haprevival.android.ui.screens.SettingsScreen
import org.haprevival.android.ui.theme.Hap
import org.haprevival.hapkit.Priority
import org.haprevival.hapkit.Track
import kotlinx.coroutines.delay

@Composable
fun AppRoot(onFinish: () -> Unit) {
    val app = HapApp.instance
    val resources = LocalResources.current
    val connection by app.session.connection.collectAsState()
    val snap by app.session.playing.collectAsState()
    val job by app.library.playlistJob.collectAsState()
    val nav = remember { Navigator() }
    var expanded by rememberSaveable { mutableStateOf(false) }
    var choosing by rememberSaveable { mutableStateOf(false) }
    var menuTrack by remember { mutableStateOf<Track?>(null) }
    var addTo by remember { mutableStateOf<Pair<List<Long>, String>?>(null) }
    var newFor by remember { mutableStateOf<Pair<List<Long>, String>?>(null) }
    val snackbar = remember { SnackbarHostState() }
    val holder = rememberSaveableStateHolder()
    val gateActivity by app.session.gateActivity.collectAsState()
    var slowRequest by remember { mutableStateOf(false) }
    LaunchedEffect(gateActivity) {
        slowRequest = false
        val a = gateActivity ?: return@LaunchedEffect
        if (a.priority == Priority.BACKGROUND || a.priority == Priority.BROWSE) {
            // A catalogue listing can hold the player for a minute or more; say so, so
            // that a slow button is not mistaken for a broken one.
            delay(4000)
            slowRequest = app.session.gateActivity.value == a
        }
    }

    LaunchedEffect(Unit) {
        app.session.messages.collect { m ->
            snackbar.currentSnackbarData?.dismiss()
            snackbar.showSnackbar(resources.getString(m.res, *m.args.toTypedArray()))
        }
    }

    val actions = remember {
        object : AppActions {
            override fun open(dest: Dest) {
                expanded = false
                nav.push(dest)
            }

            override fun back() {
                if (!nav.pop()) onFinish()
            }

            override fun play(track: Track) = app.session.playTrack(track)
            override fun playList(tracks: List<Track>, start: Track) {
                // The player may list tracks it cannot play: leave them out of the queue.
                val playable = tracks.filter { it.playable }
                val i = playable.indexOf(start)
                if (i < 0) app.session.playTrack(start) else app.session.playList(playable, i)
            }

            override fun trackMenu(track: Track) {
                menuTrack = track
            }

            override fun addToPlaylist(trackIds: List<Long>, title: String) {
                addTo = trackIds to title
            }

            override fun expandPlayer() {
                expanded = true
            }
        }
    }

    val needsPlayer = choosing || (connection is Connection.None && app.prefs.host == null)
    if (needsPlayer) {
        BackHandler(enabled = choosing) { choosing = false }
        ConnectScreen(onDone = { choosing = false }, onBack = if (choosing) ({ choosing = false }) else null)
        return
    }

    BackHandler(enabled = expanded || nav.stack.size > 1 || nav.tab != Tab.HOME) {
        if (expanded) expanded = false else nav.pop()
    }

    val power by app.session.power.collectAsState()
    val miniShown = snap.np.hasMedia || snap.np.title.isNotEmpty() || power == "standby"
    LaunchedEffect(snap.np.backgroundArgb) {
        snap.np.backgroundArgb?.let { org.haprevival.android.ui.theme.ThemeState.albumColor = org.haprevival.android.ui.theme.Rgb.of(it) }
    }
    val navInset = WindowInsets.navigationBars.asPaddingValues().calculateBottomPadding()
    val bottomPadding = navInset + 64.dp + (if (miniShown) 68.dp else 0.dp) + 16.dp

    CompositionLocalProvider(LocalActions provides actions) {
        Box(Modifier.fillMaxSize().background(Hap.Background)) {
            AnimatedContent(
                nav.current,
                transitionSpec = {
                    if (initialState is Dest.Root && targetState is Dest.Root) {
                        fadeIn(tween(220)) togetherWith fadeOut(tween(150))
                    } else if (nav.forward) {
                        (slideInHorizontally(tween(320)) { it / 3 } + fadeIn(tween(260))) togetherWith (slideOutHorizontally(tween(320)) { -it / 8 } + fadeOut(tween(200)))
                    } else {
                        (slideInHorizontally(tween(300)) { -it / 8 } + fadeIn(tween(260))) togetherWith (slideOutHorizontally(tween(300)) { it / 3 } + fadeOut(tween(200)))
                    }
                },
                label = "screens",
            ) { dest ->
                holder.SaveableStateProvider(dest.toString()) {
                    when (dest) {
                        is Dest.Root -> when (dest.tab) {
                            Tab.HOME -> HomeScreen(bottomPadding) { nav.select(it) }
                            Tab.SEARCH -> SearchScreen(bottomPadding)
                            Tab.LIBRARY -> LibraryScreen(bottomPadding)
                            Tab.SETTINGS -> SettingsScreen(bottomPadding) { choosing = true }
                        }
                        is Dest.Album -> AlbumScreen(dest, bottomPadding)
                        is Dest.Artist -> ArtistScreen(dest, bottomPadding)
                        is Dest.Playlist -> PlaylistScreen(dest, bottomPadding)
                        Dest.Favorites -> FavoritesScreen(bottomPadding)
                        is Dest.Category -> CategoryScreen(dest, bottomPadding)
                    }
                }
            }

            if (nav.current is Dest.Root) {
                // Lists scroll under the transparent status bar: keep the clock readable.
                Box(Modifier.fillMaxWidth().windowInsetsTopHeight(WindowInsets.statusBars).background(Hap.Background.copy(alpha = 0.88f)))
            }
            Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth()) {
                AnimatedVisibility(slowRequest && job == null, modifier = Modifier.align(Alignment.CenterHorizontally), enter = fadeIn(), exit = fadeOut()) {
                    Row(
                        Modifier.padding(bottom = 8.dp).clip(RoundedCornerShape(50)).background(Hap.SurfaceHighest).padding(horizontal = 14.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        CircularProgressIndicator(color = Hap.Gold, strokeWidth = 2.dp, modifier = Modifier.size(14.dp))
                        Spacer(Modifier.width(10.dp))
                        Text(stringResource(R.string.library_busy), style = MaterialTheme.typography.labelMedium)
                    }
                }
                job?.let { j ->
                    Row(
                        Modifier.align(Alignment.CenterHorizontally).padding(bottom = 8.dp).clip(RoundedCornerShape(50))
                            .background(Hap.SurfaceHighest).padding(horizontal = 14.dp, vertical = 8.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        CircularProgressIndicator(color = Hap.Gold, strokeWidth = 2.dp, modifier = Modifier.size(16.dp))
                        Spacer(Modifier.width(10.dp))
                        Text(stringResource(R.string.playlist_saving, j.playlistName), style = MaterialTheme.typography.labelMedium)
                    }
                }
                SnackbarHost(snackbar) { data ->
                    Snackbar(data, containerColor = Hap.OnSurface, contentColor = Hap.Background, shape = RoundedCornerShape(10.dp), modifier = Modifier.padding(horizontal = 8.dp))
                }
                Box(Modifier.fillMaxWidth().background(Brush.verticalGradient(0f to Color.Transparent, 0.35f to Hap.Background.copy(alpha = 0.9f), 1f to Hap.Background))) {
                    Column {
                        MiniPlayer(Modifier.padding(top = 10.dp))
                        BottomBar(nav)
                    }
                }
            }

            AnimatedVisibility(
                expanded,
                enter = slideInVertically(tween(380)) { it } + fadeIn(tween(200)),
                exit = slideOutVertically(tween(320)) { it } + fadeOut(tween(250)),
            ) {
                NowPlayingScreen(onCollapse = { expanded = false })
            }
        }

        menuTrack?.let { TrackMenu(it) { menuTrack = null } }
        addTo?.let { (ids, title) -> AddToPlaylistSheet(ids, title, onDismiss = { addTo = null }, onNew = { addTo = null; newFor = ids to title }) }
        newFor?.let { (ids, _) ->
            NewPlaylistDialog(onDismiss = { newFor = null }) { p -> app.library.addToPlaylist(p, ids) }
        }
    }
}

@Composable
private fun BottomBar(nav: Navigator) {
    Row(Modifier.fillMaxWidth().background(Hap.Background.copy(alpha = 0.97f)).navigationBarsPadding().height(64.dp), verticalAlignment = Alignment.CenterVertically) {
        NavItem(nav, Tab.HOME, Icons.Rounded.Home, Icons.Outlined.Home, R.string.nav_home)
        NavItem(nav, Tab.SEARCH, Icons.Rounded.Search, Icons.Rounded.Search, R.string.nav_search)
        NavItem(nav, Tab.LIBRARY, Icons.Rounded.LibraryMusic, Icons.Outlined.LibraryMusic, R.string.nav_library)
        NavItem(nav, Tab.SETTINGS, Icons.Rounded.Settings, Icons.Outlined.Settings, R.string.nav_settings)
    }
}

@Composable
private fun androidx.compose.foundation.layout.RowScope.NavItem(nav: Navigator, tab: Tab, on: ImageVector, off: ImageVector, label: Int) {
    val selected = nav.tab == tab
    Column(
        Modifier.weight(1f).pressable({ nav.select(tab) }, haptic = HapticFeedbackType.SegmentTick, scaleDown = 0.9f).padding(vertical = 6.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Icon(if (selected) on else off, null, tint = if (selected) Hap.OnSurface else Hap.Muted, modifier = Modifier.size(26.dp))
        Spacer(Modifier.height(3.dp))
        Text(stringResource(label), fontSize = 11.sp, color = if (selected) Hap.OnSurface else Hap.Muted, style = MaterialTheme.typography.labelSmall.copy(letterSpacing = 0.sp))
    }
}
