package org.haprevival.android.data

import android.content.Context
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.haprevival.android.R
import org.haprevival.hapkit.Album
import org.haprevival.hapkit.Artist
import org.haprevival.hapkit.Catalog
import org.haprevival.hapkit.HapException
import org.haprevival.hapkit.HapPlaylistChangedException
import org.haprevival.hapkit.Playlist
import org.haprevival.hapkit.Priority
import org.haprevival.hapkit.Track
import java.io.File

/** What the catalogue reader is doing, for the "Reading your library" card. */
data class CatalogProgress(val phase: Phase, val seen: Int, val total: Int) {
    enum class Phase { ALBUMS, ARTISTS, PLAYLISTS, TRACKS }
}

/** The Home screen's shelves: the player's automatic lists and the favourites, all fast scoped reads. */
data class HomeData(
    val recentlyPlayed: List<Track> = emptyList(),
    val recentlyAdded: List<Track> = emptyList(),
    val mostPlayed: List<Track> = emptyList(),
    val favorites: List<Track> = emptyList(),
    val loaded: Boolean = false,
)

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
 * The library as the app sees it: a catalogue kept on disk (because a root listing costs
 * a minute or more on the player), the Home shelves, and drill-down reads that go
 * straight to the player (they are fast).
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

    private val _error = MutableStateFlow<String?>(null)
    val error: StateFlow<String?> = _error.asStateFlow()

    private val _home = MutableStateFlow(HomeData())
    val home: StateFlow<HomeData> = _home.asStateFlow()

    private val _playlistJob = MutableStateFlow<PlaylistJob?>(null)
    val playlistJob: StateFlow<PlaylistJob?> = _playlistJob.asStateFlow()

    private val _playlistRevision = MutableStateFlow(0)

    /** Bumped after every playlist write, so open playlist screens read the player again. */
    val playlistRevision: StateFlow<Int> = _playlistRevision.asStateFlow()

    private var host: String? = null
    private var catalogJob: Job? = null
    private var homeJob: Job? = null
    private val seenTracks = LinkedHashMap<Long, Track>()

    private val dir: File get() = File(context.filesDir, "catalog").apply { mkdirs() }

    private fun fileFor(h: String) = File(dir, h.replace(Regex("[^A-Za-z0-9._-]"), "_") + ".jsonl")

    fun onConnected(newHost: String, changed: Boolean) {
        if (newHost == host && !changed && _catalog.value != null) {
            if (!_home.value.loaded) refreshHome()
            return
        }
        host = newHost
        _home.value = HomeData()
        synchronized(seenTracks) { seenTracks.clear() }
        scope.launch {
            val cached = withContext(Dispatchers.IO) {
                runCatching { fileFor(newHost).takeIf { it.isFile }?.bufferedReader()?.use { Catalog.readFrom(it) } }.getOrNull()
            }
            _catalog.value = cached
            refreshHome()
            if (cached == null) refreshCatalog()
        }
    }

    fun onDisconnected() {
        catalogJob?.cancel()
        homeJob?.cancel()
        host = null
        _catalog.value = null
        _home.value = HomeData()
        _progress.value = null
    }

    private suspend fun save(c: Catalog) = withContext(Dispatchers.IO) {
        val f = fileFor(c.host)
        val tmp = File(f.path + ".tmp")
        tmp.bufferedWriter().use { c.writeTo(it) }
        tmp.renameTo(f)
    }

    /** Read albums, artists and playlists again (slow root listings, in big pages). */
    fun refreshCatalog() {
        if (catalogJob?.isActive == true) return
        val h = session.hap ?: return
        val forHost = h.endpoint.host
        catalogJob = scope.launch {
            _error.value = null
            try {
                _progress.value = CatalogProgress(CatalogProgress.Phase.ALBUMS, 0, 0)
                val albums = h.library.harvest("audio/albums", { seen, total, _ ->
                    _progress.value = CatalogProgress(CatalogProgress.Phase.ALBUMS, seen, total)
                }).map(Album::from)
                // Show the albums as soon as they are in: they are most of what Home needs.
                val prev = _catalog.value
                val partial = Catalog(forHost, System.currentTimeMillis(), albums, prev?.artists.orEmpty(), prev?.playlists.orEmpty(), prev?.tracks.orEmpty(), prev?.tracksIndexedAtMillis ?: 0)
                _catalog.value = partial
                _progress.value = CatalogProgress(CatalogProgress.Phase.ARTISTS, 0, 0)
                val artists = h.library.harvest("audio/artists", { seen, total, _ ->
                    _progress.value = CatalogProgress(CatalogProgress.Phase.ARTISTS, seen, total)
                }).map(Artist::from)
                _catalog.value = partial.copy(artists = artists)
                _progress.value = CatalogProgress(CatalogProgress.Phase.PLAYLISTS, 0, 0)
                val playlists = h.library.playlists(refresh = true, priority = Priority.BACKGROUND).items
                val done = partial.copy(artists = artists, playlists = playlists, savedAtMillis = System.currentTimeMillis())
                if (host == forHost) {
                    _catalog.value = done
                    save(done)
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: HapException) {
                _error.value = e.message
            } finally {
                _progress.value = null
            }
        }
    }

    /** Every track, for search. About an hour and a half on a 78 000-track library. */
    fun indexTracks() {
        if (catalogJob?.isActive == true) return
        val h = session.hap ?: return
        val base = _catalog.value ?: return
        catalogJob = scope.launch {
            _error.value = null
            try {
                _progress.value = CatalogProgress(CatalogProgress.Phase.TRACKS, 0, 0)
                val tracks = h.library.harvest("audio/tracks", { seen, total, _ ->
                    _progress.value = CatalogProgress(CatalogProgress.Phase.TRACKS, seen, total)
                }).map(Track::from)
                val done = (_catalog.value ?: base).copy(tracks = tracks, tracksIndexedAtMillis = System.currentTimeMillis())
                _catalog.value = done
                save(done)
            } catch (e: CancellationException) {
                throw e
            } catch (e: HapException) {
                _error.value = e.message
            } finally {
                _progress.value = null
            }
        }
    }

    fun cancelCatalogWork() {
        catalogJob?.cancel()
    }

    /** The Home shelves: four fast scoped reads, one after the other. */
    fun refreshHome() {
        if (homeJob?.isActive == true) return
        val h = session.hap ?: return
        homeJob = scope.launch {
            suspend fun list(id: Long) = runCatching { h.library.playlistTracks(id, 0, 60).items }.getOrDefault(emptyList())
            val played = list(Playlist.RECENTLY_PLAYED)
            _home.value = _home.value.copy(recentlyPlayed = played)
            val added = list(Playlist.NEWLY_ADDED)
            _home.value = _home.value.copy(recentlyAdded = added)
            val favs = runCatching { h.library.favorites(0, 2000).items }.getOrDefault(emptyList())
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

    // ------------------------------------------------------------------ drill-down (fast)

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

    private fun need() = session.hap ?: throw HapException(context.getString(R.string.connection_lost))

    suspend fun albumTracks(albumId: Long): List<Track> = cached("album:$albumId") {
        need().library.albumTracks(albumId).items.also { remember(it) }
    }

    suspend fun album(albumId: Long): Album? =
        _catalog.value?.albums?.firstOrNull { it.id == albumId } ?: cached("albuminfo:$albumId") { need().library.album(albumId) ?: Album(albumId, "") }

    suspend fun artistAlbums(artistId: Long): List<Album> = cached("artist:$artistId") {
        need().library.artistAlbums(artistId).items
    }

    suspend fun playlistTracks(playlistId: Long): List<Track> = cached("playlist:$playlistId") {
        need().library.playlistTracks(playlistId).items.also { remember(it) }
    }

    suspend fun track(trackId: Long): Track? = synchronized(seenTracks) { seenTracks[trackId] }
        ?: need().library.track(trackId)?.also { remember(listOf(it)) }

    suspend fun favorites(): List<Track> {
        val h = _home.value
        if (h.loaded) return h.favorites
        return need().library.favorites(0, 2000).items.also { f -> _home.value = _home.value.copy(favorites = f); remember(f) }
    }

    // ------------------------------------------------------------------ playlists (paced writes)

    fun playlists(): List<Playlist> = _catalog.value?.playlists.orEmpty()

    private fun updatePlaylists(change: (List<Playlist>) -> List<Playlist>) {
        val c = _catalog.value ?: return
        val next = c.copy(playlists = change(c.playlists))
        _catalog.value = next
        scope.launch { runCatching { save(next) } }
    }

    suspend fun createPlaylist(name: String): Playlist? {
        val h = session.hap ?: return null
        return try {
            val id = h.playlists.create(name)
            val p = Playlist(id, name.trim(), 0, 0)
            updatePlaylists { it.filterNot { x -> x.id == id } + p }
            session.message(R.string.playlist_created, name.trim())
            p
        } catch (e: HapException) {
            session.message(R.string.error_action, e.message.orEmpty())
            null
        }
    }

    /**
     * Append tracks to a playlist in one call (several ids under one type 4); the
     * banner shows [playlistJob] meanwhile.
     */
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
                session.message(R.string.error_action, e.message.orEmpty())
            } finally {
                _playlistJob.value = null
            }
        }
    }

    /** Remove the track at [position] of a user playlist. Runs on in the app if the screen goes. */
    suspend fun removeFromPlaylist(playlist: Playlist, position: Int, track: Track): EditResult =
        edit(playlist, { it.copy(trackCount = (it.trackCount - 1).coerceAtLeast(0)) }) { h ->
            h.playlists.remove(playlist.id, position, track.id)
        }

    /** Move the track at [from] to [to] in a user playlist. */
    suspend fun moveInPlaylist(playlist: Playlist, from: Int, to: Int, track: Track): EditResult =
        edit(playlist, { it }) { h -> h.playlists.move(playlist.id, from, to, track.id) }

    private suspend fun edit(
        playlist: Playlist,
        change: (Playlist) -> Playlist,
        write: suspend (org.haprevival.hapkit.Hap) -> Unit,
    ): EditResult {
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

    /** Forget the cached tracks, take the fresh count and version, and tell open screens. */
    private suspend fun afterWrite(playlistId: Long, guess: (Playlist) -> Playlist) {
        val fresh = runCatching { session.hap?.library?.playlist(playlistId, Priority.BROWSE) }.getOrNull()
        updatePlaylists { list -> list.map { if (it.id == playlistId) fresh ?: guess(it) else it } }
        invalidate("playlist:$playlistId")
        _playlistRevision.value++
    }

    suspend fun deletePlaylist(playlist: Playlist): Boolean {
        val h = session.hap ?: return false
        return try {
            h.playlists.delete(playlist.id)
            updatePlaylists { list -> list.filterNot { it.id == playlist.id } }
            invalidate("playlist:${playlist.id}")
            session.message(R.string.playlist_deleted)
            true
        } catch (e: HapException) {
            session.message(R.string.error_action, e.message.orEmpty())
            false
        }
    }

    fun search(query: String): Catalog.Results {
        val c = _catalog.value ?: Catalog(host.orEmpty(), 0)
        return c.search(query, limit = 40, extraTracks = knownTracks())
    }
}
