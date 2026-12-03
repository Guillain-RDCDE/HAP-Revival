package org.haprevival.android.data

import android.content.Context
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.asCoroutineDispatcher
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.haprevival.android.R
import org.haprevival.hapkit.Album
import org.haprevival.hapkit.Artist
import org.haprevival.hapkit.Catalog
import org.haprevival.hapkit.Hap
import org.haprevival.hapkit.HapException
import org.haprevival.hapkit.HapNotConnectedException
import org.haprevival.hapkit.HapPlaylistChangedException
import org.haprevival.hapkit.LibraryReader
import org.haprevival.hapkit.NowPlaying
import org.haprevival.hapkit.PlayerDatabase
import org.haprevival.hapkit.Playlist
import org.haprevival.hapkit.Priority
import org.haprevival.hapkit.Track
import java.io.File
import java.util.concurrent.Executors

/** What the REST catalogue reader is doing (the fallback), for the "Reading your library" card. */
data class CatalogProgress(val phase: Phase, val seen: Int, val total: Int) {
    enum class Phase { ALBUMS, ARTISTS, PLAYLISTS, TRACKS }
}

/** The Home screen's lists: computed from the database copy (instant), else the player's own. */
data class HomeData(
    val recentlyPlayed: List<Track> = emptyList(),
    val recentlyAdded: List<Track> = emptyList(),
    val mostPlayed: List<Track> = emptyList(),
    val leastPlayed: List<Track> = emptyList(),
    val favorites: List<Track> = emptyList(),
    val loaded: Boolean = false,
)

/** The download of the player's database, for the first-run screen. */
sealed interface SyncState {
    data object Idle : SyncState

    /** Asking the player (the first answer is well under a second). */
    data object Checking : SyncState

    /** The player said "all" and is producing the file: no byte yet. */
    data object Preparing : SyncState
    data class Downloading(val received: Long, val total: Long) : SyncState {
        val percent: Int get() = if (total > 0) (received * 100 / total).toInt().coerceIn(0, 100) else 0
    }
    data object Indexing : SyncState
    data object Done : SyncState
    data class Failed(val error: PlainError) : SyncState
}

/** Where the library comes from. */
enum class LibrarySource { NONE, DATABASE, REST }

/** A playlist write in progress: the player takes 20 to 30 s to answer one. */
data class PlaylistJob(val playlistName: String)

/** How a playlist edit ended. */
enum class EditResult {
    SAVED,

    /** The playlist was not what the screen showed (edited elsewhere): read it again. */
    CHANGED,
    FAILED,
}

/**
 * The library as the app sees it.
 *
 * **Primary source: the player's own database**, downloaded once (~60 MB, about 15 s on
 * an 80 000-track library, in 4 MB byte ranges so a tap never waits behind it) and kept
 * current with the player's diffs (`checkSameDatabase` every 10 s while the app is in
 * front). Every screen then reads the local SQLite copy: albums, artists, an album's or an
 * artist's tracks, playlists, favourites, search and the automatic lists. The player is
 * only asked to play, and for full-size covers.
 *
 * **Fallback: the REST harvest** (root listings, minutes each, sent only after 10 s
 * without a tap), for a player whose database service does not answer.
 */
class LibraryRepository(
    private val context: Context,
    private val scope: CoroutineScope,
    private val session: PlayerSession,
) {
    private val _catalog = MutableStateFlow<Catalog?>(null)
    val catalog: StateFlow<Catalog?> = _catalog.asStateFlow()

    private val _progress = MutableStateFlow<CatalogProgress?>(null)
    val progress: StateFlow<CatalogProgress?> = _progress.asStateFlow()

    private val _error = MutableStateFlow<PlainError?>(null)
    val error: StateFlow<PlainError?> = _error.asStateFlow()

    private val _home = MutableStateFlow(HomeData())
    val home: StateFlow<HomeData> = _home.asStateFlow()

    private val _sync = MutableStateFlow<SyncState>(SyncState.Idle)
    val sync: StateFlow<SyncState> = _sync.asStateFlow()

    /** True until the first copy of the database is on the phone (and a moment after). */
    private val _firstRun = MutableStateFlow(false)
    val firstRun: StateFlow<Boolean> = _firstRun.asStateFlow()

    private val _source = MutableStateFlow(LibrarySource.NONE)
    val source: StateFlow<LibrarySource> = _source.asStateFlow()

    private val _counts = MutableStateFlow(LibraryReader.Counts())
    val counts: StateFlow<LibraryReader.Counts> = _counts.asStateFlow()

    private val _lastSynced = MutableStateFlow(0L)
    val lastSynced: StateFlow<Long> = _lastSynced.asStateFlow()

    private val _playlistJob = MutableStateFlow<PlaylistJob?>(null)
    val playlistJob: StateFlow<PlaylistJob?> = _playlistJob.asStateFlow()

    private val _playlistRevision = MutableStateFlow(0)

    /** Bumped after every playlist write or database update, so open screens read again. */
    val playlistRevision: StateFlow<Int> = _playlistRevision.asStateFlow()

    /** The one thread that touches the copy: reads and diff replays never collide. */
    private val db = Executors.newSingleThreadExecutor { Thread(it, "hap-library").apply { isDaemon = true } }.asCoroutineDispatcher()

    @Volatile
    private var reader: LibraryReader? = null
    private var database: PlayerDatabase? = null
    private var host: String? = null
    private var startJob: Job? = null
    private var catalogJob: Job? = null
    private var homeJob: Job? = null
    private var pollJob: Job? = null

    @Volatile
    private var syncing = false
    private val seenTracks = LinkedHashMap<Long, Track>()

    private fun safe(h: String) = h.replace(Regex("[^A-Za-z0-9._-]"), "_")

    private fun dirFor(h: String) = File(context.filesDir, "library/" + safe(h)).apply { mkdirs() }

    private fun fileFor(h: String) = File(File(context.filesDir, "catalog").apply { mkdirs() }, safe(h) + ".jsonl")

    /** The copy of [h]'s database, if one was ever downloaded. */
    fun databaseFile(h: String): File = File(dirFor(h), "hdd_browse.db")

    // ------------------------------------------------------------------ lifecycle

    fun onConnected(newHost: String, changed: Boolean) {
        if (newHost == host && !changed && (_catalog.value != null || startJob?.isActive == true)) return
        stop()
        host = newHost
        val h = session.hap ?: return
        val database = PlayerDatabase(h.client, h.transport, dirFor(newHost), AndroidSql.opener, disk = db)
        this.database = database
        startJob = scope.launch {
            val hasCopy = database.hasCopy
            if (hasCopy) {
                openCopy()
            } else {
                _firstRun.value = true
                _sync.value = SyncState.Checking
            }
            // The database first: a cold REST list (the automatic lists) can take 20–57 s
            // on the real player, and the download used to wait behind three of them.
            syncDatabase()
            if (_source.value != LibrarySource.DATABASE) startRestFallback()
            if (_source.value == LibrarySource.DATABASE && _home.value.recentlyPlayed.isEmpty()) recentlyPlayedFromPlayer()
        }
        startPolling()
    }

    private fun stop() {
        startJob?.cancel(); catalogJob?.cancel(); homeJob?.cancel(); pollJob?.cancel()
        val r = reader
        reader = null
        if (r != null) scope.launch(db) { runCatching { r.close() } }
        database = null
        _catalog.value = null
        _home.value = HomeData()
        _progress.value = null
        _sync.value = SyncState.Idle
        _firstRun.value = false
        _source.value = LibrarySource.NONE
        _counts.value = LibraryReader.Counts()
        synchronized(seenTracks) { seenTracks.clear() }
    }

    fun onDisconnected() {
        stop()
        host = null
    }

    /** Ask the player every 10 s whether its library moved, while the app is in front. */
    private fun startPolling() {
        pollJob = scope.launch {
            while (isActive) {
                delay(10_000)
                val d = database ?: continue
                if (!session.isForeground || syncing || _source.value != LibrarySource.DATABASE) continue
                val current = runCatching { d.isCurrent() }.getOrNull() ?: continue
                if (!current) syncDatabase()
            }
        }
    }

    // ------------------------------------------------------------------ the database copy

    private suspend fun <T> onCopy(block: (LibraryReader) -> T): T? =
        withContext(db) { reader?.let { r -> runCatching { block(r) }.getOrNull() } }

    /** Open the copy and read what the lists show. Off the main thread; tens of ms. */
    private suspend fun openCopy(): Boolean {
        val d = database ?: return false
        val forHost = host ?: return false
        val loaded = withContext(db) {
            val fresh = runCatching { LibraryReader(AndroidSql.opener.open(d.file, readOnly = true)) }.getOrNull() ?: return@withContext null
            try {
                val albums = fresh.albums()
                val artists = fresh.artists()
                val playlists = fresh.playlists()
                val home = HomeData(
                    recentlyPlayed = fresh.recentlyPlayed(),
                    recentlyAdded = fresh.newlyAdded(),
                    mostPlayed = fresh.mostPlayed(),
                    leastPlayed = fresh.leastPlayed(),
                    favorites = fresh.favorites(),
                    loaded = true,
                )
                val counts = fresh.counts()
                reader?.let { old -> runCatching { old.close() } }
                reader = fresh
                Triple(Catalog(forHost, System.currentTimeMillis(), albums, artists, playlists), home, counts)
            } catch (e: Exception) {
                runCatching { fresh.close() }
                null
            }
        } ?: return false
        if (host != forHost) return false
        val (cat, homeData, counts) = loaded
        val previous = _home.value
        // Recently played may only come from the player (a copy without play order): keep it.
        val home = if (homeData.recentlyPlayed.isEmpty() && previous.recentlyPlayed.isNotEmpty()) {
            homeData.copy(recentlyPlayed = previous.recentlyPlayed)
        } else {
            homeData
        }
        _catalog.value = cat.copy(playlists = automaticPlaylists(home) + cat.playlists)
        _home.value = home
        _counts.value = counts
        _source.value = LibrarySource.DATABASE
        remember(home.favorites + home.recentlyPlayed + home.mostPlayed)
        return true
    }

    private fun automaticPlaylists(h: HomeData): List<Playlist> = listOf(
        Playlist(Playlist.NEWLY_ADDED, "", h.recentlyAdded.size, 0),
        Playlist(Playlist.MOST_PLAYED, "", h.mostPlayed.size, 0),
        Playlist(Playlist.LEAST_PLAYED, "", h.leastPlayed.size, 0),
        Playlist(Playlist.RECENTLY_PLAYED, "", h.recentlyPlayed.size, 0),
    )

    /** Bring the copy up to date, then read it again if it changed. */
    suspend fun syncDatabase() {
        val d = database ?: return
        if (syncing) return
        syncing = true
        val before = _catalog.value?.albums?.size ?: 0
        try {
            if (_firstRun.value) _sync.value = SyncState.Checking
            val result = d.sync { stage ->
                _sync.value = when (stage) {
                    PlayerDatabase.Stage.Checking -> (_sync.value as? SyncState.Downloading) ?: SyncState.Checking
                    PlayerDatabase.Stage.WaitingForFile -> SyncState.Preparing
                    is PlayerDatabase.Stage.Downloading -> SyncState.Downloading(stage.received, stage.total)
                    PlayerDatabase.Stage.Indexing -> SyncState.Indexing
                }
            }
            if (result.changed || reader == null) {
                if (_firstRun.value) _sync.value = SyncState.Indexing
                openCopy()
                if (result.changedAlbums.isNotEmpty()) {
                    HapAppHooks.coversChanged(result.changedAlbums.map { LibraryReader.coverId(it) })
                }
                val after = _catalog.value?.albums?.size ?: 0
                if (!_firstRun.value && after > before && before > 0) session.message(R.string.library_new_albums, after - before)
                _playlistRevision.value++
            }
            _sync.value = SyncState.Done
            _lastSynced.value = System.currentTimeMillis()
            if (_firstRun.value) {
                delay(2500) // let the finished record show
                _firstRun.value = false
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            _sync.value = if (reader == null) SyncState.Failed(PlainErrors.of(context, e)) else SyncState.Done
            if (reader == null) _firstRun.value = false
        } finally {
            syncing = false
        }
    }

    /** Recently Played when the copy holds no play order: the player's own list, sent only when nobody taps. */
    private suspend fun recentlyPlayedFromPlayer() {
        val h = session.hap ?: return
        h.gate.waitUntilIdle()
        val t = runCatching { h.library.playlistTracks(Playlist.RECENTLY_PLAYED, 0, 100, Priority.BACKGROUND).items }.getOrNull() ?: return
        if (t.isEmpty()) return
        _home.value = _home.value.copy(recentlyPlayed = t)
        remember(t)
    }

    // ------------------------------------------------------------------ REST fallback

    private suspend fun startRestFallback() {
        val forHost = host ?: return
        _source.value = LibrarySource.REST
        val cached = withContext(Dispatchers.IO) {
            runCatching { fileFor(forHost).takeIf { it.isFile }?.bufferedReader()?.use { Catalog.readFrom(it) } }.getOrNull()
        }
        _catalog.value = cached
        refreshHome()
        if (cached == null) refreshCatalog()
    }

    private suspend fun save(c: Catalog) = withContext(Dispatchers.IO) {
        val f = fileFor(c.host)
        val tmp = File(f.path + ".tmp")
        tmp.bufferedWriter().use { c.writeTo(it) }
        tmp.renameTo(f)
    }

    /** Read the library again: the database's latest changes, or the REST root listings. */
    fun refreshCatalog() {
        if (_source.value == LibrarySource.DATABASE || database?.hasCopy == true) {
            scope.launch { syncDatabase() }
            return
        }
        if (catalogJob?.isActive == true) return
        val h = session.hap ?: return
        val forHost = h.endpoint.host
        catalogJob = scope.launch {
            _error.value = null
            try {
                _progress.value = CatalogProgress(CatalogProgress.Phase.ALBUMS, 0, 0)
                val albums = h.library.harvest("audio/albums", { seen, total, _ ->
                    _progress.value = CatalogProgress(CatalogProgress.Phase.ALBUMS, seen, total)
                }, waitForIdle = true).map(Album::from)
                val prev = _catalog.value
                val partial = Catalog(
                    forHost, System.currentTimeMillis(), albums, prev?.artists.orEmpty(), prev?.playlists.orEmpty(),
                    prev?.tracks.orEmpty(), prev?.tracksIndexedAtMillis ?: 0,
                )
                _catalog.value = partial
                _progress.value = CatalogProgress(CatalogProgress.Phase.ARTISTS, 0, 0)
                val artists = h.library.harvest("audio/artists", { seen, total, _ ->
                    _progress.value = CatalogProgress(CatalogProgress.Phase.ARTISTS, seen, total)
                }, waitForIdle = true).map(Artist::from)
                _catalog.value = partial.copy(artists = artists)
                _progress.value = CatalogProgress(CatalogProgress.Phase.PLAYLISTS, 0, 0)
                h.gate.waitUntilIdle()
                val playlists = h.library.playlists(refresh = true, priority = Priority.BACKGROUND).items
                val done = partial.copy(artists = artists, playlists = playlists, savedAtMillis = System.currentTimeMillis())
                if (host == forHost) {
                    _catalog.value = done
                    save(done)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: HapException) {
                _error.value = PlainErrors.of(context, e)
            } finally {
                _progress.value = null
            }
        }
    }

    /** REST fallback only: every track, for search. About an hour and a half on a 78 000-track library. */
    fun indexTracks() {
        if (catalogJob?.isActive == true || _source.value == LibrarySource.DATABASE) return
        val h = session.hap ?: return
        val base = _catalog.value ?: return
        catalogJob = scope.launch {
            _error.value = null
            try {
                _progress.value = CatalogProgress(CatalogProgress.Phase.TRACKS, 0, 0)
                val tracks = h.library.harvest("audio/tracks", { seen, total, _ ->
                    _progress.value = CatalogProgress(CatalogProgress.Phase.TRACKS, seen, total)
                }, waitForIdle = true).map(Track::from)
                val done = (_catalog.value ?: base).copy(tracks = tracks, tracksIndexedAtMillis = System.currentTimeMillis())
                _catalog.value = done
                save(done)
            } catch (e: CancellationException) {
                throw e
            } catch (e: HapException) {
                _error.value = PlainErrors.of(context, e)
            } finally {
                _progress.value = null
            }
        }
    }

    fun cancelCatalogWork() {
        catalogJob?.cancel()
    }

    /** The Home lists: from the copy (instant); without one, the player's, each only when nobody taps. */
    fun refreshHome() {
        if (_source.value == LibrarySource.DATABASE) {
            scope.launch { syncDatabase() }
            return
        }
        if (homeJob?.isActive == true) return
        val h = session.hap ?: return
        homeJob = scope.launch {
            suspend fun list(id: Long): List<Track> {
                h.gate.waitUntilIdle()
                return runCatching { h.library.playlistTracks(id, 0, 60, Priority.BACKGROUND).items }.getOrDefault(emptyList())
            }
            val played = list(Playlist.RECENTLY_PLAYED)
            _home.value = _home.value.copy(recentlyPlayed = played)
            val added = list(Playlist.NEWLY_ADDED)
            _home.value = _home.value.copy(recentlyAdded = added)
            h.gate.waitUntilIdle()
            val favs = runCatching { h.library.favorites(0, 2000, Priority.BACKGROUND).items }.getOrDefault(emptyList())
            _home.value = _home.value.copy(favorites = favs)
            val most = list(Playlist.MOST_PLAYED)
            _home.value = _home.value.copy(mostPlayed = most, loaded = true)
            remember(played + added + favs + most)
        }
    }

    private fun remember(tracks: List<Track>) = synchronized(seenTracks) {
        tracks.forEach { seenTracks[it.id] = it }
        while (seenTracks.size > 5000) seenTracks.remove(seenTracks.keys.first())
    }

    fun knownTracks(): List<Track> = synchronized(seenTracks) { seenTracks.values.toList() }

    fun markFavorite(trackId: Long, favorite: Boolean) {
        val status = if (favorite) "favorite" else "normal"
        val known = synchronized(seenTracks) { seenTracks[trackId] }
        val h = _home.value
        val favs = if (favorite) {
            if (h.favorites.any { it.id == trackId } || known == null) h.favorites else listOf(known.copy(favoriteType = status)) + h.favorites
        } else {
            h.favorites.filterNot { it.id == trackId }
        }
        _home.value = h.copy(favorites = favs)
        known?.let { remember(listOf(it.copy(favoriteType = status))) }
    }

    // ------------------------------------------------------------------ reads (the copy first)

    private val shortCache = object : LinkedHashMap<String, Pair<Long, Any>>(32, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Pair<Long, Any>>?) = size > 40
    }

    @Suppress("UNCHECKED_CAST")
    private suspend fun <T : Any> cached(key: String, load: suspend () -> T): T {
        synchronized(shortCache) {
            shortCache[key]?.let { (at, v) -> if (System.currentTimeMillis() - at < 120_000) return v as T }
        }
        val v = load()
        synchronized(shortCache) { shortCache[key] = System.currentTimeMillis() to v }
        return v
    }

    private fun invalidate(prefix: String) = synchronized(shortCache) {
        shortCache.keys.removeAll { it.startsWith(prefix) }
    }

    private fun need() = session.hap ?: throw HapNotConnectedException()

    /** An album's tracks: from the copy (instant), else over REST. */
    suspend fun albumTracks(albumId: Long): List<Track> {
        onCopy { it.tracks(albumId) }?.takeIf { it.isNotEmpty() }?.let { return it.also(::remember) }
        return cached("album:$albumId") { need().library.albumTracks(albumId).items.also { remember(it) } }
    }

    suspend fun album(albumId: Long): Album? =
        _catalog.value?.albums?.firstOrNull { it.id == albumId } ?: onCopy { it.album(albumId) }
            ?: cached("albuminfo:$albumId") { need().library.album(albumId) ?: Album(albumId, "") }

    suspend fun artistAlbums(artistId: Long): List<Album> {
        onCopy { it.albums(artistId) }?.takeIf { it.isNotEmpty() }?.let { return it }
        return cached("artist:$artistId") { need().library.artistAlbums(artistId).items }
    }

    /** Every track of an artist, album by album: from the copy only (empty without one). */
    suspend fun artistTracks(artistId: Long): List<Track> = onCopy { it.artistTracks(artistId) }.orEmpty()

    suspend fun playlistTracks(playlistId: Long): List<Track> {
        if (playlistId > 0) onCopy { it.playlistTracks(playlistId) }?.let { return it }
        if (playlistId < 0 && _source.value == LibrarySource.DATABASE) {
            val h = _home.value
            when (playlistId) {
                Playlist.NEWLY_ADDED -> return h.recentlyAdded
                Playlist.MOST_PLAYED -> return h.mostPlayed
                Playlist.LEAST_PLAYED -> return h.leastPlayed
                Playlist.RECENTLY_PLAYED -> if (h.recentlyPlayed.isNotEmpty()) return h.recentlyPlayed
            }
        }
        return cached("playlist:$playlistId") { need().library.playlistTracks(playlistId).items.also { remember(it) } }
    }

    suspend fun track(trackId: Long): Track? = onCopy { it.track(trackId) } ?: synchronized(seenTracks) { seenTracks[trackId] }
        ?: need().library.track(trackId)?.also { remember(listOf(it)) }

    suspend fun favorites(): List<Track> {
        val h = _home.value
        if (h.loaded) return h.favorites
        return need().library.favorites(0, 2000).items.also { f -> _home.value = _home.value.copy(favorites = f); remember(f) }
    }

    /** Hi-res and DSD tracks, from the copy (empty without one). */
    suspend fun hiResTracks(): List<Track> = onCopy { it.hiRes() }.orEmpty()

    /** The 46 px thumbnail the player keeps in its database for an album. */
    suspend fun thumbnail(albumId: Long): ByteArray? = onCopy { it.thumbnail(albumId) }

    /** Every album cover the player has, most played and newest first, then the rest. */
    suspend fun coverIdsForDownload(): List<String> {
        val withArt = onCopy { it.albumIdsWithArtwork() } ?: return emptyList()
        val h = _home.value
        val first = (h.mostPlayed + h.recentlyAdded + h.recentlyPlayed).map { it.albumId }
        val all = _catalog.value?.albums.orEmpty().map { it.id }
        return (first + all).filter { it in withArt }.distinct().map { LibraryReader.coverId(it) }
    }

    /**
     * Where the names on Now Playing lead: the playing track's album, and its artist — the
     * album artist when the player knows one by that name, else the track's own artist.
     */
    suspend fun navigationTargets(np: NowPlaying): Pair<Album?, Artist?> {
        val track = np.trackId?.let { id -> onCopy { it.track(id) } }
        val albumId = NowPlaying.albumIdOf(np.albumUri) ?: track?.albumId
        var album = albumId?.let { id -> _catalog.value?.albums?.firstOrNull { it.id == id } ?: onCopy { it.album(id) } }
        if (album == null && albumId != null) album = Album(albumId, np.album, np.artist)
        val byName = album?.artist?.takeIf { it.isNotEmpty() }?.let { name -> onCopy { it.artist(name) } }
        val artist = byName ?: track?.takeIf { it.artistId > 0 }?.let { Artist(it.artistId, it.artist) }
            ?: _catalog.value?.artists?.firstOrNull { it.name == np.artist }
        return album to artist
    }

    // ------------------------------------------------------------------ playlists (paced writes)

    fun playlists(): List<Playlist> = _catalog.value?.playlists.orEmpty()

    private fun updatePlaylists(change: (List<Playlist>) -> List<Playlist>) {
        val c = _catalog.value ?: return
        val next = c.copy(playlists = change(c.playlists))
        _catalog.value = next
        if (_source.value == LibrarySource.REST) scope.launch { runCatching { save(next) } }
    }

    suspend fun createPlaylist(name: String): Playlist? {
        val h = session.hap ?: return null
        return try {
            val id = h.playlists.create(name)
            val p = Playlist(id, name.trim(), 0, 0)
            updatePlaylists { it.filterNot { x -> x.id == id } + p }
            session.message(R.string.playlist_created, name.trim())
            afterDatabaseEdit()
            p
        } catch (e: HapException) {
            session.failed(e)
            null
        }
    }

    /** Append tracks to a playlist in one call (several ids under one type 4). */
    fun addToPlaylist(playlist: Playlist, trackIds: List<Long>) {
        val h = session.hap ?: return
        if (_playlistJob.value != null) {
            session.message(R.string.playlist_busy)
            return
        }
        _playlistJob.value = PlaylistJob(playlist.name)
        scope.launch {
            try {
                h.playlists.append(playlist.id, trackIds)
                afterWrite(playlist.id) { it.copy(trackCount = it.trackCount + trackIds.size) }
                session.message(R.string.playlist_added, playlist.name)
            } catch (e: CancellationException) {
                throw e
            } catch (e: HapException) {
                afterWrite(playlist.id) { it }
                session.failed(e)
            } finally {
                _playlistJob.value = null
            }
        }
    }

    suspend fun removeFromPlaylist(playlist: Playlist, position: Int, track: Track): EditResult =
        edit(playlist, { it.copy(trackCount = (it.trackCount - 1).coerceAtLeast(0)) }) { h ->
            h.playlists.remove(playlist.id, position, track.id)
        }

    suspend fun moveInPlaylist(playlist: Playlist, from: Int, to: Int, track: Track): EditResult =
        edit(playlist, { it }) { h -> h.playlists.move(playlist.id, from, to, track.id) }

    private suspend fun edit(playlist: Playlist, change: (Playlist) -> Playlist, write: suspend (Hap) -> Unit): EditResult {
        val h = session.hap ?: return EditResult.FAILED
        if (_playlistJob.value != null) {
            session.message(R.string.playlist_busy)
            return EditResult.FAILED
        }
        _playlistJob.value = PlaylistJob(playlist.name)
        return scope.async {
            try {
                write(h)
                afterWrite(playlist.id, change)
                EditResult.SAVED
            } catch (e: CancellationException) {
                throw e
            } catch (e: HapPlaylistChangedException) {
                afterWrite(playlist.id) { it }
                session.message(R.string.playlist_changed)
                EditResult.CHANGED
            } catch (e: HapException) {
                afterWrite(playlist.id) { it }
                session.message(R.string.playlist_edit_failed)
                EditResult.FAILED
            } finally {
                _playlistJob.value = null
            }
        }.await()
    }

    /** Take the fresh count and version, forget cached tracks, and tell open screens. */
    private suspend fun afterWrite(playlistId: Long, guess: (Playlist) -> Playlist) {
        val fresh = runCatching { session.hap?.library?.playlist(playlistId, Priority.BROWSE) }.getOrNull()
        updatePlaylists { list -> list.map { if (it.id == playlistId) fresh ?: guess(it) else it } }
        invalidate("playlist:$playlistId")
        afterDatabaseEdit()
        _playlistRevision.value++
    }

    /** The player's next diff carries the edit: replay it on the copy. */
    private suspend fun afterDatabaseEdit() {
        if (_source.value == LibrarySource.DATABASE) syncDatabase()
    }

    suspend fun deletePlaylist(playlist: Playlist): Boolean {
        val h = session.hap ?: return false
        return try {
            h.playlists.delete(playlist.id)
            updatePlaylists { list -> list.filterNot { it.id == playlist.id } }
            invalidate("playlist:${playlist.id}")
            session.message(R.string.playlist_deleted)
            afterDatabaseEdit()
            true
        } catch (e: HapException) {
            session.failed(e)
            false
        }
    }

    /** Albums, artists and playlists in memory, plus every track of the copy that matches. */
    suspend fun search(query: String): Catalog.Results {
        val c = _catalog.value ?: Catalog(host.orEmpty(), 0)
        val base = c.search(query, limit = 40, extraTracks = knownTracks())
        val q = query.trim()
        if (q.length < 2) return base
        val more = onCopy { it.searchTracks(q) }.orEmpty()
        val seen = base.tracks.map { it.id }.toHashSet()
        return base.copy(tracks = base.tracks + more.filter { seen.add(it.id) })
    }
}

/** Calls out of the repository that the app wires at start-up (the cover store lives elsewhere). */
object HapAppHooks {
    @Volatile
    var coversChanged: (List<String>) -> Unit = {}
}
