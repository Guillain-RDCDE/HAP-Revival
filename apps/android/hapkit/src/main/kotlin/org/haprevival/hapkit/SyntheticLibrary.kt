package org.haprevival.hapkit

/**
 * A small made-up library in the player's own database schema, for the demo player
 * (reviewers, screenshots, a first look without a HAP) and the tests.
 *
 * Every name is invented. The file has what the real one has where the app reads it:
 * albums with thumbnails, artists, tracks in several formats, play counts and play
 * order, favourites, one playlist and the define table (serial, version).
 */
object SyntheticLibrary {
    const val SERIAL = "20261202120000"
    const val VERSION = 1000

    /** (album, artist, year, codec, sample rate, bits, tracks). */
    data class AlbumSpec(val name: String, val artist: String, val year: Int, val codec: Int, val rate: Long, val bits: Int, val tracks: List<Pair<String, Int>>)

    val ALBUMS: List<AlbumSpec> = listOf(
        AlbumSpec("Harbour Lights", "Clara Vance Quartet", 2019, 49, 96_000, 24, listOf("Low Tide" to 312, "Lantern Walk" to 288, "Breakwater" to 401, "Salt and Brass" to 275, "Night Ferry" to 356)),
        AlbumSpec("Northern Rooms", "Elias Brand", 2016, 49, 44_100, 16, listOf("First Snow" to 214, "Kitchen Radio" to 198, "The Long Hall" to 263, "Winter Letters" to 241)),
        AlbumSpec("Velvet Static", "The Orchard Line", 2021, 49, 192_000, 24, listOf("Copper Sky" to 236, "Static Bloom" to 251, "Paper Satellites" to 219, "Glasshouse" to 284)),
        AlbumSpec("Live at the Blue Door", "Nadia Okafor Trio", 1998, 0, 2_822_400, 1, listOf("Opening Blues" to 402, "Mercy Street Waltz" to 377, "Blue Door" to 515)),
        AlbumSpec("Slow Rivers", "Mira Lindqvist", 2014, 49, 88_200, 24, listOf("Source" to 188, "Meander" to 247, "Delta" to 302, "Estuary" to 266)),
        AlbumSpec("Concrete Garden", "Sol Ferreira", 2023, 81, 44_100, 16, listOf("Rooftop" to 201, "Green Through Grey" to 233, "Late Bus" to 194)),
        AlbumSpec("Cello Suites Revisited", "Anouk Martel", 2012, 49, 192_000, 24, listOf("Prelude in G" to 158, "Allemande" to 271, "Courante" to 149, "Sarabande" to 236, "Gigue" to 112)),
        AlbumSpec("Midnight Drive", "Kenji Arata", 2018, 49, 48_000, 24, listOf("Neon Exit" to 245, "Tollbooth" to 211, "Coastal Road" to 297, "Dawn Service" to 260)),
        AlbumSpec("Field Notes", "Hollow Pines", 2010, 97, 44_100, 16, listOf("Morning Chorus" to 187, "Fence Line" to 222, "Barn Owl" to 205)),
        AlbumSpec("Silver Hour", "Clara Vance Quartet", 2022, 49, 96_000, 24, listOf("Silver Hour" to 333, "Undertow" to 298, "Lighthouse Keeper" to 359)),
        AlbumSpec("Bright Machines", "Volta & Fern", 2020, 49, 44_100, 24, listOf("Dynamo" to 226, "Circuit Love" to 241, "Small Engines" to 205, "Afterglow" to 289)),
        AlbumSpec("Songs from the Attic", "Elias Brand", 2009, 81, 44_100, 16, listOf("Dust Motes" to 176, "Old Piano" to 203, "Trunk of Letters" to 229)),
        AlbumSpec("Atlas of Quiet", "Mira Lindqvist", 2020, 0, 5_644_800, 1, listOf("Map I" to 344, "Map II" to 318, "Map III" to 402)),
        AlbumSpec("Summer Kites", "The Orchard Line", 2017, 49, 44_100, 16, listOf("Kite Season" to 213, "Lemonade" to 188, "Beach Static" to 236)),
        AlbumSpec("Saudade Sessions", "Sol Ferreira", 2015, 49, 96_000, 24, listOf("Saudade" to 281, "Alfama" to 255, "Last Tram" to 302)),
        AlbumSpec("Monochrome", "Anouk Martel", 2024, 49, 352_800, 24, listOf("Black" to 241, "White" to 266, "Grey" to 312)),
    )

    const val FIRST_ALBUM_ID = 1001L
    const val FIRST_TRACK_ID = 200001L
    const val FIRST_ARTIST_ID = 301L
    const val PLAYLIST_ID = 1L
    const val PLAYLIST_NAME = "Late Night Listening"

    val artists: List<String> get() = ALBUMS.map { it.artist }.distinct()

    fun artistId(name: String): Long = FIRST_ARTIST_ID + artists.indexOf(name)

    /** (track id, album index, track index), in id order. */
    val trackIds: List<Triple<Long, Int, Int>> by lazy {
        var id = FIRST_TRACK_ID
        ALBUMS.flatMapIndexed { ai, a -> a.tracks.indices.map { ti -> Triple(id++, ai, ti) } }
    }

    /**
     * Fill an empty database with the player's schema and the made-up library.
     * [thumbnail] gives the 46 px JPEG of album n (or null for none).
     */
    fun build(db: SqlDb, thumbnail: (Int) -> ByteArray?) {
        val schema = SyntheticLibrary::class.java.getResourceAsStream("/org/haprevival/hapkit/hdd_browse.schema.sql")!!.use { it.readBytes().decodeToString() }
        db.transaction {
            db.script(schema)
            db.execute("INSERT INTO FT4502(PROP3601, PROP7020, PROP1086, PROP7065, PROP7221) VALUES(1, 'Demo', 0, 'demo', 'D')")
            artists.forEachIndexed { i, name ->
                db.execute(
                    "INSERT INTO FT5202(PROP3601, PROP7020, PROP1086, PROP7065, PROP7221) VALUES(?,?,0,?,?)",
                    listOf(FIRST_ARTIST_ID + i, name, name.lowercase(), name.take(1).uppercase()),
                )
            }
            ALBUMS.forEachIndexed { ai, a ->
                val thumb = thumbnail(ai)
                db.execute(
                    "INSERT INTO FT000A(PROP3601, PROP6844, PROP78D9, PROPAA10, PROP7020, PROP7055, PROP7065, PROP7221) VALUES(?,?,?,?,?,?,?,?)",
                    listOf(FIRST_ALBUM_ID + ai, a.year.toLong(), thumb, if (thumb != null) 1L else 0L, a.name, a.artist, a.name.lowercase(), a.name.take(1).uppercase()),
                )
            }
            for ((id, ai, ti) in trackIds) {
                val a = ALBUMS[ai]
                val (title, seconds) = a.tracks[ti]
                val bitrate = if (a.codec == 81) 320_000L else if (a.codec == 97) 256_000L else 0L
                db.execute(
                    "INSERT INTO FT0002(PROP3601, PROP304B, PROP3046, PROP3047, PROP3048, PROP304C, PROP1086, PROP7045, " +
                        "PROP7052, PROP706F, PROP7070, PROP10E7, PROP08E8, PROP08E9, PROP08EA, PROP58DF, PROP7020, PROP2053, " +
                        "PROP6844, PROP087E, PROP10DE, PROPB2BB, PROP207B, PROP7065, PROP7221, PROP7007, PROP10A3) " +
                        "VALUES(?,?,0,?,?,?,0,1,?,0,0,0,0,0,0,1,?,?,?,?,?,?,0,?,?,?,1)",
                    listOf(
                        id, a.codec.toLong(), seconds.toLong(), a.rate, bitrate, artistId(a.artist), title, (ti + 1).toLong(),
                        a.year.toLong(), if (id % 5 == 0L || id % 7 == 3L) 1L else 0L, a.bits.toLong(), FIRST_ALBUM_ID + ai,
                        title.lowercase(), title.take(1).uppercase(), "%02d %s.flac".format(ti + 1, title),
                    ),
                )
            }
            // Play counts and the play order (PROPAA0E), as the player records them.
            trackIds.forEachIndexed { i, (id, ai, _) ->
                val plays = ((ai * 7 + i * 3) % 23).toLong()
                if (plays > 3) db.execute("UPDATE FT0002 SET PROP3046 = ?, PROPAA0E = ? WHERE PROP3601 = ?", listOf(plays, 100L + (i * 37) % 97, id))
            }
            db.execute(
                "INSERT INTO FTF003(PROP3601, PROP7020, PROP106E, PROPAA70, PROP7065, PROP7221) VALUES(?, ?, 5, 3, ?, 'L')",
                listOf(PLAYLIST_ID, PLAYLIST_NAME, PLAYLIST_NAME.lowercase()),
            )
            listOf(200003L, 200014L, 200018L, 200029L, 200044L).forEachIndexed { pos, id ->
                db.execute("INSERT INTO FTF004 VALUES(?,?,?)", listOf(id, PLAYLIST_ID, pos.toLong()))
            }
            db.execute("INSERT INTO FTF0FF VALUES(0, ?, '')", listOf(VERSION.toLong()))
            db.execute("INSERT INTO FTF0FF VALUES(1, 0, ?)", listOf(SERIAL))
            db.execute("INSERT INTO FTF0FF VALUES(256, 0, 'ver 14.00')")
        }
    }
}
