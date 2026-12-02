package org.haprevival.hapkit

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import java.io.IOException
import java.net.URLEncoder

/**
 * The player's music library over REST (`/sony/contentdb/v100`), the Kotlin twin of
 * `tools/hap_library.py`.
 *
 * Two facts shape everything here (docs/03-network-api.md):
 *
 * - **Unfiltered collections are slow** — 28 to 90 s or more — and the cost is fixed:
 *   `limit=2` costs as much as `limit=5000`, because the player counts the whole table
 *   to answer `paging.total`. So root listings are asked for in big pages and cached
 *   (here in memory, by the app on disk).
 * - **Anything scoped by id is fast** — well under a second. Drill-down is never cached.
 *
 * And the daemon serves one request at a time, so everything goes through the [gate].
 */
class HapLibrary(
    val endpoint: HapEndpoint,
    private val transport: HttpTransport,
    val gate: HapGate,
    private val now: () -> Long = System::currentTimeMillis,
) {
    companion object {
        /** The device answers 400 above this; it does not clamp. */
        const val MAX_LIMIT = 5000

        /** Interactive ceiling. A cold root listing can take 90 s on a large library. */
        const val TIMEOUT_MS = 120_000

        /** Starting deadline for one harvest page; it doubles on each retry (docs/16-gotchas.md §7). */
        const val HARVEST_TIMEOUT_MS = 420_000
        const val HARVEST_RETRIES = 3
        const val HARVEST_RETRY_PAUSE_MS = 10_000L

        /** Root listings almost never change; same lifetime as webui.py's cache. */
        const val ROOT_CACHE_TTL_MS = 15 * 60 * 1000L

        private val COLLECTION_KEYS = listOf("tracks", "albums", "artists", "genres", "playlists")
        private val SINGLE_KEYS = listOf("genre", "album", "artist", "track", "playlist")

        /**
         * Pull the collection and the paging out of an envelope. Collections come under
         * their plural key; a single lookup reuses it with one element, except
         * `genres/{id}`, which answers a singular `genre`. An unknown id answers `{}`.
         */
        fun unpack(data: JsonObject): Page<JsonObject> {
            var items: List<JsonObject> = emptyList()
            val plural = COLLECTION_KEYS.firstOrNull { data[it] is JsonArray }
            if (plural != null) {
                items = (data[plural] as JsonArray).mapNotNull { it as? JsonObject }
            } else {
                SINGLE_KEYS.firstOrNull { data[it] is JsonObject }?.let { items = listOf(data[it] as JsonObject) }
            }
            val paging = data.obj("paging")
            return Page(
                items = items,
                total = paging?.int("total", items.size) ?: items.size,
                offset = paging?.int("offset") ?: 0,
                limit = paging?.int("limit", items.size) ?: items.size,
                hasMore = paging?.str("next").orEmpty().isNotEmpty(),
            )
        }
    }

    private val rootCache = HashMap<String, Pair<Long, Page<JsonObject>>>()

    private fun url(path: String, params: Map<String, Any?>): String {
        val query = params.filterValues { it != null }.entries.joinToString("&") { (k, v) ->
            "${URLEncoder.encode(k, "UTF-8")}=${URLEncoder.encode(v.toString(), "UTF-8")}"
        }
        val base = endpoint.contentDbUrl(path)
        return if (query.isEmpty()) base else "$base?$query"
    }

    /** One GET, no caching. [path] is relative to `/sony/contentdb/v100`. */
    suspend fun fetch(
        path: String,
        offset: Int? = null,
        limit: Int? = null,
        priority: Priority = Priority.BROWSE,
        timeoutMs: Int = TIMEOUT_MS,
    ): Page<JsonObject> {
        if (limit != null && limit > MAX_LIMIT) {
            throw HapLibraryException("limit=$limit exceeds what the device accepts (max $MAX_LIMIT); it answers 400 rather than clamping")
        }
        val target = url(path, mapOf("offset" to offset, "limit" to limit))
        // No Content-Type and no client id: a plain GET, as the player's own pages send it.
        val request = HttpRequest("GET", target, mapOf("Accept" to "application/json"), null, timeoutMs)
        val reply = gate.withPermit(priority, path) {
            withContext(Dispatchers.IO) {
                try {
                    transport.execute(request)
                } catch (e: IOException) {
                    throw HapLibraryException("${e.message ?: e.javaClass.simpleName} on $target", e)
                }
            }
        }
        if (reply.status != 200) throw HapLibraryException("HTTP ${reply.status} on $target", status = reply.status)
        val data = try {
            parseJson(reply.text) as? JsonObject
        } catch (e: IllegalArgumentException) {
            throw HapLibraryException("not JSON from $target: ${reply.text.take(120)}", e)
        } ?: throw HapLibraryException("unexpected payload from $target")
        return unpack(data)
    }

    // ---------------------------------------------------------------- root listings (slow: cached)

    private suspend fun root(path: String, offset: Int, limit: Int, refresh: Boolean, priority: Priority): Page<JsonObject> {
        val key = "$path:$offset:$limit"
        val hit = synchronized(rootCache) { rootCache[key] }
        if (hit != null && !refresh && now() - hit.first < ROOT_CACHE_TTL_MS) return hit.second
        val page = fetch(path, offset, limit, priority)
        synchronized(rootCache) { rootCache[key] = now() to page }
        return page
    }

    suspend fun artists(offset: Int = 0, limit: Int = 200, refresh: Boolean = false, priority: Priority = Priority.BROWSE) =
        root("audio/artists", offset, limit, refresh, priority).map(Artist::from)

    suspend fun albums(offset: Int = 0, limit: Int = 200, refresh: Boolean = false, priority: Priority = Priority.BROWSE) =
        root("audio/albums", offset, limit, refresh, priority).map(Album::from)

    suspend fun tracks(offset: Int = 0, limit: Int = 200, refresh: Boolean = false, priority: Priority = Priority.BROWSE) =
        root("audio/tracks", offset, limit, refresh, priority).map(Track::from)

    /** All playlists, the four automatic ones (ids -1..-4) included. Also a slow root listing. */
    suspend fun playlists(refresh: Boolean = false, priority: Priority = Priority.BROWSE) =
        root("audio/playlists", 0, 1000, refresh, priority).map(Playlist::from)

    fun forgetRootCache() = synchronized(rootCache) { rootCache.clear() }

    // ---------------------------------------------------------------- scoped lookups (fast: never cached)

    suspend fun track(trackId: Long): Track? = fetch("audio/tracks/$trackId").items.firstOrNull()?.let(Track::from)

    suspend fun album(albumId: Long): Album? = fetch("audio/albums/$albumId").items.firstOrNull()?.let(Album::from)

    suspend fun artist(artistId: Long): Artist? = fetch("audio/artists/$artistId").items.firstOrNull()?.let(Artist::from)

    suspend fun artistAlbums(artistId: Long, offset: Int = 0, limit: Int = 500) =
        fetch("audio/artists/$artistId/albums", offset, limit).map(Album::from)

    /** An album's tracks, in disc and track order (the player answers them unordered). */
    suspend fun albumTracks(albumId: Long, offset: Int = 0, limit: Int = 1000): Page<Track> {
        val page = fetch("audio/albums/$albumId/tracks", offset, limit).map(Track::from)
        return page.copy(items = page.items.sortedWith(Track.ALBUM_ORDER))
    }

    suspend fun playlistTracks(playlistId: Long, offset: Int = 0, limit: Int = MAX_LIMIT, priority: Priority = Priority.BROWSE) =
        fetch("audio/playlists/$playlistId/tracks", offset, limit, priority).map(Track::from)

    suspend fun favorites(offset: Int = 0, limit: Int = 500, priority: Priority = Priority.BROWSE) =
        fetch("services/favorite/tracks", offset, limit, priority).map(Track::from)

    /**
     * One playlist with its current `version`, which a write needs. Scoped, so fast on a
     * real player (0.2 s, measured); falls back to the slow full listing when the scoped
     * route is missing (the mock has none).
     */
    suspend fun playlist(playlistId: Long, priority: Priority = Priority.CONTROL): Playlist? {
        val scoped = try {
            fetch("audio/playlists/$playlistId", priority = priority).items.firstOrNull()?.let(Playlist::from)
        } catch (e: HapLibraryException) {
            null
        }
        if (scoped != null && scoped.id == playlistId) return scoped
        return fetch("audio/playlists", 0, 1000, priority).items.map(Playlist::from).firstOrNull { it.id == playlistId }
    }

    // ---------------------------------------------------------------- whole collections

    /**
     * Every item of a collection, in pages of [MAX_LIMIT], following the device's own
     * paging. Each page is retried with a doubling deadline: a slow page is not a dead
     * one, and the cost grows with the size of somebody's library, so no fixed ceiling
     * is right (docs/16-gotchas.md §7).
     *
     * @param progress called after each page with (items so far, total).
     * @param waitForIdle send each page only after [HapGate.IDLE_MS] without a tap: once
     *   sent, a page cannot be interrupted, and on a large library it takes minutes.
     */
    suspend fun harvest(
        path: String,
        progress: (seen: Int, total: Int, attempt: Int) -> Unit = { _, _, _ -> },
        baseTimeoutMs: Int = HARVEST_TIMEOUT_MS,
        retryPauseMs: Long = HARVEST_RETRY_PAUSE_MS,
        waitForIdle: Boolean = false,
    ): List<JsonObject> {
        val out = ArrayList<JsonObject>()
        var offset = 0
        while (true) {
            var page: Page<JsonObject>? = null
            var last: HapLibraryException? = null
            for (attempt in 1..HARVEST_RETRIES) {
                try {
                    if (waitForIdle) gate.waitUntilIdle()
                    page = fetch(path, offset, MAX_LIMIT, Priority.BACKGROUND, baseTimeoutMs shl (attempt - 1))
                    break
                } catch (e: HapLibraryException) {
                    last = e
                    if (attempt < HARVEST_RETRIES) {
                        progress(out.size, 0, attempt + 1)
                        delay(retryPauseMs)
                    }
                }
            }
            val got = page ?: throw last ?: HapLibraryException("harvest of $path failed")
            if (got.items.isEmpty()) break
            out.addAll(got.items)
            progress(out.size, got.total, 1)
            offset += got.items.size
            if (!got.hasMore || (got.total > 0 && offset >= got.total)) break
        }
        return out
    }
}
