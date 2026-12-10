package org.haprevival.hapkit

import java.io.Closeable

/**
 * The library, read from the downloaded copy of the player's database.
 *
 * Every screen reads here, not from the player: the album list, an album's tracks, an
 * artist's tracks, playlists, favourites, search, the computed lists and the 46 px
 * thumbnails. Only what a screen shows is turned into objects (never 80 000 tracks).
 *
 * Column meanings are Sony's (research/notes/2026-12-02-database-download.md §5,
 * `tools/hap_db.py` `Catalog`). The ids are the REST API's, so a track read here plays
 * with `audio:track?id=N`, and an album's cover is `cover_art/A` + its id in 7 hex digits.
 * Not thread-safe: call it from one thread at a time.
 */
class LibraryReader(private val db: SqlDb) : Closeable {
    data class Counts(val albums: Int = 0, val artists: Int = 0, val tracks: Int = 0, val playlists: Int = 0, val thumbnails: Int = 0)

    override fun close() = db.close()

    fun counts(): Counts = Counts(
        albums = count("SELECT count(*) FROM FT000A"),
        artists = count("SELECT count(*) FROM rv_artist"),
        tracks = count("SELECT count(*) FROM FT0002"),
        playlists = count("SELECT count(*) FROM FTF003"),
        thumbnails = count("SELECT count(*) FROM FT000A WHERE PROPAA10 != 0 OR length(PROP78D9) > 0"),
    )

    private fun count(sql: String) = (db.scalarLong(sql) ?: 0L).toInt()

    // ------------------------------------------------------------------ albums

    private fun album(r: SqlRow): Album {
        val id = r.long(0)
        val year = r.long(3)
        return Album(
            id = id, name = r.text(1), artist = r.text(2), trackCount = r.int(4), durationSec = r.int(5),
            year = if (year > 0) year.toString() else "", coverId = if (r.long(6) != 0L) coverId(id) else null,
        )
    }

    /** Every album, in the player's own sort order (`PROP7065`). */
    fun albums(): List<Album> = db.query("$ALBUM_SQL ORDER BY a.PROP7065 COLLATE NOCASE, a.PROP3601", map = ::album)

    fun album(id: Long): Album? = db.query("$ALBUM_SQL WHERE a.PROP3601 = ?", listOf(id), ::album).firstOrNull()

    /** The albums an artist appears on, oldest first. */
    fun albums(artistId: Long): List<Album> = db.query(
        "$ALBUM_SQL WHERE a.PROP3601 IN (SELECT PROPB2BB FROM FT0002 WHERE PROP7052 = ?) ORDER BY a.PROP6844, a.PROP7065",
        listOf(artistId), ::album,
    )

    /** The albums the player has a cover for (`PROPAA10`, its "thumbnail exists" flag). */
    fun albumIdsWithArtwork(): Set<Long> =
        db.query("SELECT PROP3601 FROM FT000A WHERE PROPAA10 != 0 OR length(PROP78D9) > 0") { it.long(0) }.toHashSet()

    /** The 46 × 46 JPEG the player keeps for an album, if any. */
    fun thumbnail(albumId: Long): ByteArray? =
        db.query("SELECT PROP78D9 FROM FT000A WHERE PROP3601 = ?", listOf(albumId)) { it.blob(0) }.firstOrNull()

    // ------------------------------------------------------------------ artists

    /** Every artist with at least one track, in the player's sort order. */
    fun artists(): List<Artist> = db.query(
        """
        SELECT r.PROP3601, r.PROP7020, s.n FROM FT5202 r JOIN rv_artist s ON s.id = r.PROP3601
        WHERE r.PROP7020 != '' ORDER BY r.PROP7065 COLLATE NOCASE, r.PROP3601
        """.trimIndent(),
    ) { Artist(it.long(0), it.text(1), it.int(2)) }

    /** The artist of this exact name, if the player knows one (the one with most tracks). */
    fun artist(named: String): Artist? = db.query(
        """
        SELECT r.PROP3601, r.PROP7020, s.n FROM FT5202 r LEFT JOIN rv_artist s ON s.id = r.PROP3601
        WHERE r.PROP7020 = ? ORDER BY s.n DESC LIMIT 1
        """.trimIndent(),
        listOf(named),
    ) { Artist(it.long(0), it.text(1), it.int(2)) }.firstOrNull()

    fun artist(id: Long): Artist? = db.query(
        "SELECT r.PROP3601, r.PROP7020, s.n FROM FT5202 r LEFT JOIN rv_artist s ON s.id = r.PROP3601 WHERE r.PROP3601 = ?",
        listOf(id),
    ) { Artist(it.long(0), it.text(1), it.int(2)) }.firstOrNull()

    // ------------------------------------------------------------------ tracks

    private fun track(r: SqlRow): Track {
        val albumId = r.long(7)
        val fav = when (r.long(13)) {
            1L -> "favorite"
            2L -> "dislike"
            else -> "normal"
        }
        val rate = r.long(10)
        val codec = CODECS[r.int(9)] ?: if (rate >= AudioFormat.DSD_THRESHOLD_HZ) "dsd" else ""
        return Track(
            id = r.long(0), name = r.text(1), durationSec = r.int(2), trackNumber = r.int(3),
            diskNumber = maxOf(1, r.int(4)), artistId = r.long(5), artist = r.text(6), albumId = albumId,
            album = r.text(8), coverId = if (r.long(16) != 0L) coverId(albumId) else null,
            format = if (codec.isEmpty() && rate == 0L) null else AudioFormat(codec, rate, r.int(11), r.long(12)),
            favoriteType = fav, plays = r.int(14), playable = r.isNull(15) || r.long(15) != 0L,
        )
    }

    /** An album's tracks in disc, then track order (the player's REST answer is not). */
    fun tracks(albumId: Long): List<Track> =
        db.query("$TRACK_SQL WHERE t.PROPB2BB = ? ORDER BY t.PROP10A3, t.PROP2053, t.PROP3601", listOf(albumId), ::track)

    /** Every track of an artist, album by album (oldest album first), in album order. */
    fun artistTracks(artistId: Long): List<Track> = db.query(
        "$TRACK_SQL WHERE t.PROP7052 = ? ORDER BY a.PROP6844, a.PROP7065, t.PROPB2BB, t.PROP10A3, t.PROP2053",
        listOf(artistId), ::track,
    )

    fun favorites(): List<Track> = db.query("$TRACK_SQL WHERE t.PROP087E = 1 ORDER BY t.PROP3601 DESC", map = ::track)

    fun tracks(ids: List<Long>): List<Track> {
        if (ids.isEmpty()) return emptyList()
        val byId = db.query("$TRACK_SQL WHERE t.PROP3601 IN (${ids.joinToString(",")})", map = ::track).associateBy { it.id }
        return ids.mapNotNull { byId[it] }
    }

    fun track(id: Long): Track? = tracks(listOf(id)).firstOrNull()

    /** Tracks whose title or artist contains [text] (SQLite `LIKE`: case-blind for ASCII). */
    fun searchTracks(text: String, limit: Int = 40): List<Track> {
        val needle = "%" + text.replace("%", "").replace("_", "") + "%"
        return db.query("$TRACK_SQL WHERE t.PROP7020 LIKE ? OR r.PROP7020 LIKE ? LIMIT ${limit.coerceIn(1, 1000)}", listOf(needle, needle), ::track)
    }

    // ------------------------------------------------------------------ the automatic lists, computed here
    //
    // The player computes Newly Added, Most Played, Least Played and Recently Played on
    // request, over REST, and a cold request takes minutes on a large library. The copy
    // has what they are made of: the play count (PROP3046), the play order (PROPAA0E, set
    // with each play: the player's own statement is
    // `UPDATE FT0002 SET PROP3046=PROP3046+1,PROPAA0E=? …`) and the track id, which grows
    // with each import (the schema has no date added).

    /** Most played first (played at least once). */
    fun mostPlayed(limit: Int = 100): List<Track> =
        db.query("$TRACK_SQL WHERE t.PROP3046 > 0 ORDER BY t.PROP3046 DESC, t.PROPAA0E DESC LIMIT $limit", map = ::track)

    /** The least played: never played first, newest imports first among equals. */
    fun leastPlayed(limit: Int = 200): List<Track> =
        db.query("$TRACK_SQL ORDER BY t.PROP3046 ASC, t.PROPB2BB DESC, t.PROP10A3, t.PROP2053 LIMIT $limit", map = ::track)

    /** The newest imports first (track ids grow with each import). */
    fun newlyAdded(limit: Int = 200): List<Track> = db.query("$TRACK_SQL ORDER BY t.PROP3601 DESC LIMIT $limit", map = ::track)

    /** The most recently played first. Empty when the copy holds no play order. */
    fun recentlyPlayed(limit: Int = 100): List<Track> =
        db.query("$TRACK_SQL WHERE t.PROPAA0E > 0 ORDER BY t.PROPAA0E DESC LIMIT $limit", map = ::track)

    /** Hi-res and DSD tracks (above 48 kHz or 16 bits), newest imports first. */
    fun hiRes(limit: Int = 500): List<Track> =
        db.query("$TRACK_SQL WHERE t.PROP3048 > 48000 OR t.PROP10DE > 16 ORDER BY t.PROP3601 DESC LIMIT $limit", map = ::track)

    // ------------------------------------------------------------------ playlists

    /** The owner's playlists. The four automatic ones (-1…-4) are not in the file. */
    fun playlists(): List<Playlist> = db.query("SELECT PROP3601, PROP7020, PROP106E, PROPAA70 FROM FTF003 ORDER BY PROP3601") {
        Playlist(it.long(0), it.text(1), it.int(2), it.int(3))
    }

    fun playlistTracks(playlistId: Long): List<Track> = db.query(
        "$TRACK_SQL JOIN FTF004 p ON p.PROP3601 = t.PROP3601 WHERE p.PROP3006 = ? ORDER BY p.PROP2053",
        listOf(playlistId), ::track,
    )

    companion object {
        /** `PROP304B` -> REST `codec_type`, checked live on one track of each. */
        val CODECS = mapOf(49 to "flac", 81 to "mp3", 97 to "aac", 65 to "alac", 129 to "wma", 17 to "wav", 33 to "aiff",
            145 to "dsf", 146 to "dsdiff", 0 to "")

        /** The player's full-size cover id of an album: `A` + the id in 7 hex digits. */
        fun coverId(albumId: Long): String = "A%07X".format(albumId)

        private const val HAS_ART = "(a.PROPAA10 != 0 OR length(a.PROP78D9) > 0)"

        private val ALBUM_SQL = """
            SELECT a.PROP3601, a.PROP7020, a.PROP7055, a.PROP6844, s.n, s.dur, $HAS_ART
            FROM FT000A a LEFT JOIN rv_album s ON s.id = a.PROP3601
        """.trimIndent()

        private val TRACK_SQL = """
            SELECT t.PROP3601, t.PROP7020, t.PROP3047, t.PROP2053, t.PROP10A3, t.PROP7052, r.PROP7020,
                   t.PROPB2BB, a.PROP7020, t.PROP304B, t.PROP3048, t.PROP10DE, t.PROP304C, t.PROP087E,
                   t.PROP3046, t.PROP58DF, ifnull($HAS_ART, 0)
            FROM FT0002 t LEFT JOIN FT000A a ON a.PROP3601 = t.PROPB2BB
            LEFT JOIN FT5202 r ON r.PROP3601 = t.PROP7052
        """.trimIndent()
    }
}
