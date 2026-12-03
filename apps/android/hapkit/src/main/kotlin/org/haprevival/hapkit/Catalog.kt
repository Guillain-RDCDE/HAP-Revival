package org.haprevival.hapkit

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import java.io.BufferedReader
import java.io.Writer

/**
 * A local copy of the player's catalogue: what search runs on, and what lets the app
 * open instantly instead of waiting a minute or more for a root listing.
 *
 * The player has no search endpoint and a root listing costs 28–90 s, so the remote
 * matches a copy, accent-insensitively, like webui.py does. Albums, artists and
 * playlists are a few requests; tracks are optional because on a large library they
 * take about an hour and a half (docs/13-control-app.md).
 *
 * Stored as JSON lines of compact arrays: 78 000 tracks as raw player objects would be
 * 80 MB, as rows about a tenth of that.
 */
data class Catalog(
    val host: String,
    val savedAtMillis: Long,
    val albums: List<Album> = emptyList(),
    val artists: List<Artist> = emptyList(),
    val playlists: List<Playlist> = emptyList(),
    val tracks: List<Track> = emptyList(),
    val tracksIndexedAtMillis: Long = 0,
) {
    val hasTracks: Boolean get() = tracksIndexedAtMillis > 0

    private val albumKeys: List<String> by lazy { albums.map { HapText.fold(it.name + "\u0000" + it.artist) } }
    private val artistKeys: List<String> by lazy { artists.map { HapText.fold(it.name) } }
    private val trackKeys: List<String> by lazy { tracks.map { HapText.fold(it.name + "\u0000" + it.artist) } }
    private val playlistKeys: List<String> by lazy { playlists.map { HapText.fold(it.name) } }

    data class Results(
        val artists: List<Artist> = emptyList(),
        val albums: List<Album> = emptyList(),
        val tracks: List<Track> = emptyList(),
        val playlists: List<Playlist> = emptyList(),
    ) {
        val isEmpty: Boolean get() = artists.isEmpty() && albums.isEmpty() && tracks.isEmpty() && playlists.isEmpty()
    }

    /**
     * Substring search, case- and accent-insensitive. Names that start with the query
     * rank first. [extraTracks] are tracks known from elsewhere (favourites, recent
     * lists) so a few tracks are findable even before the track index exists.
     */
    fun search(query: String, limit: Int = 40, extraTracks: Collection<Track> = emptyList()): Results {
        val needle = HapText.fold(query.trim())
        if (needle.isEmpty()) return Results()

        fun <T> pick(items: List<T>, keys: List<String>): List<T> {
            val starts = ArrayList<T>()
            val contains = ArrayList<T>()
            for (i in items.indices) {
                val k = keys[i]
                when {
                    k.startsWith(needle) -> starts += items[i]
                    k.contains(needle) -> contains += items[i]
                }
                if (starts.size >= limit) break
            }
            return (starts + contains).take(limit)
        }

        val trackHits = if (hasTracks) {
            pick(tracks, trackKeys)
        } else {
            val extra = extraTracks.distinctBy { it.id }
            pick(extra, extra.map { HapText.fold(it.name + "\u0000" + it.artist) })
        }
        return Results(
            artists = pick(artists, artistKeys),
            albums = pick(albums, albumKeys),
            tracks = trackHits,
            playlists = pick(playlists, playlistKeys),
        )
    }

    /** The first album cover of each artist, by name, for artist avatars. */
    val coverByArtist: Map<String, String> by lazy {
        val out = HashMap<String, String>()
        for (a in albums) {
            val id = a.coverId ?: continue
            out.putIfAbsent(HapText.fold(a.artist), id)
        }
        out
    }

    fun albumsBy(artistName: String): List<Album> {
        val key = HapText.fold(artistName)
        return albums.filter { HapText.fold(it.artist) == key }
    }

    // ---------------------------------------------------------------- storage

    fun writeTo(out: Writer) {
        fun row(vararg v: Any?) {
            out.write(toJson(v.toList()).toString())
            out.write("\n")
        }
        row("hapcatalog", 1, host, savedAtMillis, tracksIndexedAtMillis)
        albums.forEach { row("a", it.id, it.name, it.artist, it.trackCount, it.durationSec, it.year, it.coverId) }
        artists.forEach { row("r", it.id, it.name, it.trackCount) }
        playlists.forEach { row("p", it.id, it.name, it.trackCount, it.version) }
        tracks.forEach {
            val f = it.format
            row(
                "t", it.id, it.name, it.durationSec, it.trackNumber, it.diskNumber, it.artistId, it.artist,
                it.albumId, it.album, it.coverId, f?.codec, f?.sampleRateHz, f?.bitDepth, f?.bitrate,
                it.favoriteType, it.plays,
            )
        }
        out.flush()
    }

    companion object {
        /** Read a catalogue written by [writeTo]; null when it is absent, foreign or damaged. */
        fun readFrom(reader: BufferedReader): Catalog? {
            val header = reader.readLine() ?: return null
            val h = runCatching { parseJson(header) as JsonArray }.getOrNull() ?: return null
            if (h.size < 4 || h[0].s() != "hapcatalog") return null
            val albums = ArrayList<Album>()
            val artists = ArrayList<Artist>()
            val playlists = ArrayList<Playlist>()
            val tracks = ArrayList<Track>()
            try {
                reader.forEachLine { line ->
                    if (line.isBlank()) return@forEachLine
                    val r = parseJson(line) as JsonArray
                    when (r[0].s()) {
                        "a" -> albums += Album(r[1].l(), r[2].s(), r[3].s(), r[4].i(), r[5].i(), r[6].s(), r[7].sOrNull())
                        "r" -> artists += Artist(r[1].l(), r[2].s(), r[3].i())
                        "p" -> playlists += Playlist(r[1].l(), r[2].s(), r[3].i(), r[4].i())
                        "t" -> tracks += Track(
                            id = r[1].l(), name = r[2].s(), durationSec = r[3].i(), trackNumber = r[4].i(),
                            diskNumber = r[5].i(), artistId = r[6].l(), artist = r[7].s(), albumId = r[8].l(),
                            album = r[9].s(), coverId = r[10].sOrNull(),
                            format = r[11].sOrNull()?.let { AudioFormat(it, r[12].l(), r[13].i(), r[14].l()) },
                            favoriteType = r[15].s(), plays = r[16].i(),
                        )
                    }
                }
            } catch (e: RuntimeException) {
                return null
            }
            return Catalog(
                host = h[2].s(),
                savedAtMillis = h[3].l(),
                albums = albums,
                artists = artists,
                playlists = playlists,
                tracks = tracks,
                tracksIndexedAtMillis = if (h.size > 4) h[4].l() else 0,
            )
        }

        private fun kotlinx.serialization.json.JsonElement.sOrNull(): String? =
            (this as? JsonPrimitive)?.takeUnless { it is kotlinx.serialization.json.JsonNull }?.content

        private fun kotlinx.serialization.json.JsonElement.s(): String = sOrNull().orEmpty()
        private fun kotlinx.serialization.json.JsonElement.l(): Long = sOrNull()?.toDoubleOrNull()?.toLong() ?: 0
        private fun kotlinx.serialization.json.JsonElement.i(): Int = l().toInt()
    }
}
