package org.haprevival.hapkit

import kotlinx.serialization.json.JsonObject

/** `system.getSystemInformation` v1.2. */
data class SystemInfo(
    val model: String,
    val name: String,
    val product: String,
    val version: String,
    val mac: String,
    val language: String,
) {
    companion object {
        fun from(o: JsonObject) = SystemInfo(
            model = o.str("model"),
            name = o.str("name"),
            product = o.str("product"),
            version = o.str("version"),
            mac = o.str("macAddr"),
            language = o.str("language"),
        )
    }
}

enum class PlaybackState {
    PLAYING, PAUSED, STOPPED, NO_MEDIA, UNKNOWN;

    companion object {
        /**
         * The device's wire values. Paused is `PAUSED_PLAYBACK` in Sony's documents and in
         * the mock, but a real Z1ES has also been seen answering a bare `PAUSED`.
         */
        fun parse(raw: String): PlaybackState = when (raw.trim().uppercase()) {
            "PLAYING" -> PLAYING
            "PAUSED", "PAUSED_PLAYBACK" -> PAUSED
            "STOPPED" -> STOPPED
            "NO_MEDIA_PRESENT" -> NO_MEDIA
            else -> UNKNOWN
        }
    }
}

/** Codec facts, from either now-playing (`audioInfo`) or the catalogue (`codec`). */
data class AudioFormat(
    val codec: String,
    val sampleRateHz: Long = 0,
    val bitDepth: Int = 0,
    val bitrate: Long = 0,
) {
    /**
     * The real rate of a DSD track in Hz (2 822 400 for DSD64), or 0 if it isn't DSD.
     * The player's library (catalogue copy and REST tracks) gives a DSD file the rate
     * divided by 32, at 32 bits, as "dsf" or "dsdiff": DSD64 reads 88 200 Hz. Only
     * now-playing gives the real rate ("dsd", 2 822 400). Same rule as
     * `tools/hap_media.dsd_rate_hz`.
     */
    val dsdRateHz: Long get() = when {
        sampleRateHz >= DSD_THRESHOLD_HZ -> sampleRateHz
        sampleRateHz > 0 && codec.lowercase() in DSD_CODECS -> sampleRateHz * 32
        else -> 0
    }

    val isDsd: Boolean get() = codec.lowercase().let { it.startsWith("dsd") || it in DSD_CODECS } ||
        dsdRateHz > 0

    val isLossless: Boolean get() = isDsd || codec.lowercase() in LOSSLESS

    val isHiRes: Boolean get() = isDsd || (isLossless && (bitDepth > 16 || sampleRateHz > 48_000))

    /** Short badge text: `FLAC`, `24/96`, `DSD64`, `MP3 320`. */
    val label: String get() = formatLabel(this)

    /** One line for the now-playing screen: `FLAC · 24-bit / 96 kHz`. */
    val longLabel: String get() = formatLong(this)

    companion object {
        const val DSD_THRESHOLD_HZ = 2_000_000L
        private val DSD_CODECS = setOf("dsd", "dsf", "dff", "dsdiff")
        private val LOSSLESS = setOf("flac", "wav", "aiff", "aif", "alac", "pcm", "lpcm")

        fun fromCatalog(o: JsonObject?): AudioFormat? {
            if (o == null) return null
            val codec = o.str("codec_type")
            if (codec.isBlank()) return null
            return AudioFormat(codec, o.long("sample_rate") ?: 0, o.int("bit_width"), o.long("bit_rate") ?: 0)
        }

        fun fromNowPlaying(o: JsonObject?): AudioFormat? {
            if (o == null) return null
            val codec = o.str("codec")
            if (codec.isBlank()) return null
            return AudioFormat(codec, o.long("frequency") ?: 0, o.int("bandwidth"), o.long("bitrate") ?: 0)
        }

        private fun khz(hz: Long): String {
            val k = hz / 1000.0
            return if (k == Math.floor(k)) k.toLong().toString() else "%.1f".format(java.util.Locale.ROOT, k)
        }

        private fun dsdName(hz: Long): String {
            val multiple = Math.round(hz / 44_100.0)
            return if (multiple >= 64) "DSD$multiple" else "DSD"
        }

        private fun codecName(codec: String): String = when (val c = codec.lowercase()) {
            "dsf", "dff", "dsd", "dsdiff" -> "DSD"
            "aif" -> "AIFF"
            "oma", "aa3", "at3", "atrac" -> "ATRAC"
            else -> c.uppercase()
        }

        fun formatLabel(f: AudioFormat): String = when {
            f.isDsd -> if (f.dsdRateHz > 0) dsdName(f.dsdRateHz) else "DSD"
            f.isLossless && f.sampleRateHz > 0 && f.bitDepth > 0 ->
                "${codecName(f.codec)} ${f.bitDepth}/${khz(f.sampleRateHz)}"
            !f.isLossless && f.bitrate >= 1000 -> "${codecName(f.codec)} ${f.bitrate / 1000}"
            else -> codecName(f.codec)
        }

        fun formatLong(f: AudioFormat): String = when {
            f.isDsd -> if (f.dsdRateHz > 0) {
                "${dsdName(f.dsdRateHz)} · %.1f MHz".format(java.util.Locale.ROOT, f.dsdRateHz / 1_000_000.0)
            } else {
                "DSD"
            }
            f.sampleRateHz > 0 && f.bitDepth > 0 ->
                "${codecName(f.codec)} · ${f.bitDepth}-bit / ${khz(f.sampleRateHz)} kHz"
            f.bitrate >= 1000 -> "${codecName(f.codec)} · ${f.bitrate / 1000} kbps"
            else -> codecName(f.codec)
        }
    }
}

/** `avContent.getPlayingContentInfo` v1.2 — what is playing, and how. */
data class NowPlaying(
    val state: PlaybackState,
    val rawState: String,
    val title: String = "",
    val artist: String = "",
    val album: String = "",
    val composer: String = "",
    val fileName: String = "",
    val uri: String = "",
    val albumUri: String = "",
    val storageUri: String = "",
    val positionSec: Double = 0.0,
    val durationSec: Double = 0.0,
    val format: AudioFormat? = null,
    val coverArtUrl: String = "",
    /** The cover's dominant colour as ARGB, as the front panel uses it. */
    val backgroundArgb: Int? = null,
    val shuffle: String = "",
    val repeat: String = "",
    val listIndex: Int = 0,
    val listCount: Int = 0,
    val favoriteType: String = "",
) {
    val isPlaying: Boolean get() = state == PlaybackState.PLAYING
    val hasMedia: Boolean get() = state == PlaybackState.PLAYING || state == PlaybackState.PAUSED

    /** The library `trackid` when this is a track from the player's disks, else null. */
    val trackId: Long? get() = idAfter(uri, "audio:track?id=")

    /** True for a track of the HDD/USB library (favourites only work on those). */
    val isLibraryTrack: Boolean get() = trackId != null

    val isFavorite: Boolean get() = favoriteType == "favorite"

    val progress: Float
        get() = if (durationSec <= 0) 0f else (positionSec / durationSec).toFloat().coerceIn(0f, 1f)

    /** `internal`, `usb1`, `spotify`… from `storage:<x>`. */
    val source: String get() = storageUri.substringAfter("storage:", storageUri)

    companion object {
        val EMPTY = NowPlaying(PlaybackState.STOPPED, "STOPPED")

        /** `audio:album?id=N` -> N. */
        fun albumIdOf(uri: String): Long? = idAfter(uri, "audio:album?id=")

        internal fun idAfter(uri: String, prefix: String): Long? =
            if (uri.startsWith(prefix)) uri.removePrefix(prefix).substringBefore('&').toLongOrNull() else null

        fun from(o: JsonObject): NowPlaying {
            val raw = o.str("state", "STOPPED")
            val audio = (o.arr("audioInfo")?.firstOrNull() as? JsonObject)
            val position = o.double("positionSec") ?: o.double("positionMsec")?.div(1000.0) ?: 0.0
            val duration = o.double("durationSec") ?: o.double("durationMsec")?.div(1000.0) ?: 0.0
            val bg = if (o.containsKey("backgroundColorR")) {
                val a = o.int("backgroundColorA", 255) and 0xFF
                val r = o.int("backgroundColorR") and 0xFF
                val g = o.int("backgroundColorG") and 0xFF
                val b = o.int("backgroundColorB") and 0xFF
                (a shl 24) or (r shl 16) or (g shl 8) or b
            } else {
                null
            }
            return NowPlaying(
                state = PlaybackState.parse(raw),
                rawState = raw,
                title = o.str("title"),
                artist = o.str("artist"),
                album = o.str("albumName"),
                composer = o.str("composer"),
                fileName = o.str("fileName"),
                uri = o.str("uri"),
                albumUri = o.str("albumID"),
                storageUri = o.str("storageUri"),
                positionSec = position,
                durationSec = duration,
                format = AudioFormat.fromNowPlaying(audio),
                coverArtUrl = o.str("coverArtUrl"),
                backgroundArgb = bg,
                shuffle = o.str("shuffleType"),
                repeat = o.str("repeatType"),
                listIndex = o.int("listIndex"),
                listCount = o.int("listCount"),
                favoriteType = o.str("favoriteType"),
            )
        }
    }
}

/**
 * One entry of `audio.getSoundSettings`. The list is the player's own: a Z1ES offers
 * dsee, dsdRemastering, gaplessPlayback, volumeNormalization and oversampling; an S1
 * offers dseeHX, dsee, gapless, tone control (a -10..+10 range) and normalisation.
 */
data class SoundSetting(
    val target: String,
    val value: String,
    val choices: List<String>,
    val range: IntRange? = null,
    val step: Int = 1,
) {
    val isRange: Boolean get() = range != null && choices.isEmpty()

    companion object {
        fun from(o: JsonObject): SoundSetting {
            val candidates = o.arr("candidate").orEmpty().mapNotNull { it as? JsonObject }
            val values = candidates.filter { it.bool("isAvailable") != false }
                .map { it.str("value") }.filter { it.isNotEmpty() }
            val ranged = candidates.firstOrNull { it.str("value").isEmpty() && (it.long("max") ?: -1) > (it.long("min") ?: -1) }
            return SoundSetting(
                target = o.str("target"),
                value = o.str("currentValue"),
                choices = values,
                range = ranged?.let { it.int("min")..it.int("max") },
                step = ranged?.int("step", 1)?.coerceAtLeast(1) ?: 1,
            )
        }
    }
}

/** `system.getSleepTimer` v1.0. */
data class SleepTimer(
    val on: Boolean,
    val remainSec: Int,
    val sleepSec: Int,
    val candidatesSec: List<Int>,
) {
    companion object {
        val NONE = SleepTimer(false, -1, -1, emptyList())

        fun from(o: JsonObject) = SleepTimer(
            on = o.str("status") == "on",
            remainSec = o.int("remainTimerSec", -1),
            sleepSec = o.int("sleepTimerSec", -1),
            candidatesSec = o.arr("candidateSec").orEmpty().mapNotNull { (it as? kotlinx.serialization.json.JsonPrimitive)?.content?.toIntOrNull() },
        )
    }
}

/**
 * `audio.getVolumeInformation` v1.1. A Z1ES has no amplifier and answers -1 with a
 * `toggle` mute; an S1 answers a real 0..74 range.
 */
data class VolumeInfo(val volume: Int, val min: Int, val max: Int, val step: Int, val mute: String) {
    /** An S1: a level of its own, set absolutely. */
    val hasAmp: Boolean get() = max > 0 && volume >= 0

    /** Same as [hasAmp], in the iOS client's words. */
    val isAdjustable: Boolean get() = volume >= 0 && max > min
    val muted: Boolean get() = mute == "on"

    /** The level one step up or down, inside the player's range (an S1 answers step 0: one unit). */
    fun stepped(up: Boolean): Int = (volume + (if (up) 1 else -1) * step.coerceAtLeast(1)).coerceIn(min.coerceAtLeast(0), max)

    companion object {
        val NONE = VolumeInfo(-1, -1, -1, 1, "toggle")

        fun from(o: JsonObject) = VolumeInfo(
            volume = o.int("volume", -1),
            min = o.int("minVolume", -1),
            max = o.int("maxVolume", -1),
            step = o.int("step", 1),
            mute = o.str("mute", "off"),
        )
    }
}

// ---------------------------------------------------------------- the catalogue

data class Artist(val id: Long, val name: String, val trackCount: Int = 0) {
    companion object {
        fun from(o: JsonObject) = Artist(o.long("artistid") ?: 0, o.str("name"), o.int("number_of_tracks"))
    }
}

data class Album(
    val id: Long,
    val name: String,
    val artist: String = "",
    val trackCount: Int = 0,
    val durationSec: Int = 0,
    val year: String = "",
    val coverId: String? = null,
) {
    companion object {
        fun from(o: JsonObject) = Album(
            id = o.long("albumid") ?: 0,
            name = o.str("name"),
            artist = o.obj("album_artist")?.str("name").orEmpty(),
            trackCount = o.int("number_of_tracks"),
            durationSec = o.int("duration"),
            year = o.str("release_date").take(4),
            coverId = HapEndpoint.coverIdOf(o.obj("image")?.str("url")),
        )
    }
}

data class Track(
    val id: Long,
    val name: String,
    val durationSec: Int = 0,
    val trackNumber: Int = 0,
    val diskNumber: Int = 1,
    val artistId: Long = 0,
    val artist: String = "",
    val albumId: Long = 0,
    val album: String = "",
    val coverId: String? = null,
    val format: AudioFormat? = null,
    val favoriteType: String = "normal",
    val plays: Int = 0,
    /** The player can list tracks it cannot play (`"playable": "false"`). */
    val playable: Boolean = true,
) {
    val isFavorite: Boolean get() = favoriteType == "favorite"

    companion object {
        fun from(o: JsonObject): Track {
            val album = o.obj("album")
            return Track(
                id = o.long("trackid") ?: 0,
                name = o.str("name"),
                durationSec = o.int("duration"),
                trackNumber = o.int("track_number"),
                diskNumber = o.int("disk_number", 1),
                artistId = o.obj("artist")?.long("artistid") ?: 0,
                artist = o.obj("artist")?.str("name").orEmpty(),
                albumId = album?.long("albumid") ?: 0,
                album = album?.str("name").orEmpty(),
                coverId = HapEndpoint.coverIdOf(album?.obj("image")?.str("url")),
                format = AudioFormat.fromCatalog(o.obj("codec")),
                favoriteType = o.str("favorite_type", "normal"),
                plays = o.int("number_of_plays"),
                playable = o.bool("playable") != false,
            )
        }

        /** Album order: disc, then track number, then id (the player lists them unordered). */
        val ALBUM_ORDER: Comparator<Track> = compareBy<Track>({ it.diskNumber }, { it.trackNumber }, { it.id })
    }
}

data class Playlist(val id: Long, val name: String, val trackCount: Int, val version: Int) {
    /** The player's own lists (Newly Added, Most Played…): negative ids, read-only. */
    val automatic: Boolean get() = id < 0

    companion object {
        const val NEWLY_ADDED = -1L
        const val MOST_PLAYED = -2L
        const val LEAST_PLAYED = -3L
        const val RECENTLY_PLAYED = -4L

        fun from(o: JsonObject) = Playlist(
            id = o.long("playlistid") ?: 0,
            name = o.str("name"),
            trackCount = o.int("number_of_tracks"),
            version = o.int("version"),
        )
    }
}

/** One page of a collection, plus what the device says about the rest. */
data class Page<T>(val items: List<T>, val total: Int, val offset: Int, val limit: Int, val hasMore: Boolean) {
    fun <R> map(f: (T) -> R) = Page(items.map(f), total, offset, limit, hasMore)
}

/**
 * The player's play state as it really is.
 *
 * A Z1ES can go on answering "PLAYING" for a track that ended long ago (seen 2026-12-02:
 * the card said "now playing" with nothing playing). So "playing" also needs the position
 * to move: a frozen position between two readings at least 4 s apart, a position at the
 * end of the track, or a player in standby mean stopped.
 */
object PlayState {
    /** A raw reading and when it was taken (ms, any monotonic clock). */
    data class Reading(val np: NowPlaying, val atMillis: Long)

    const val FROZEN_AFTER_MS = 4_000L

    fun real(np: NowPlaying, previous: Reading?, power: String, nowMillis: Long): NowPlaying {
        if (np.state != PlaybackState.PLAYING) return np
        val stopped = when {
            power == "standby" -> true
            np.durationSec > 0 && np.positionSec >= np.durationSec - 0.5 -> true
            np.isLibraryTrack && np.durationSec > 0 && previous != null && previous.np.uri == np.uri &&
                nowMillis - previous.atMillis >= FROZEN_AFTER_MS &&
                kotlin.math.abs(previous.np.positionSec - np.positionSec) < 0.01 -> true
            else -> false
        }
        return if (stopped) np.copy(state = PlaybackState.STOPPED) else np
    }

    /**
     * The reading to keep as "previous": the older one while the position has not moved
     * (so a frozen position shows once readings 4 s apart agree), else the new one.
     */
    fun keep(previous: Reading?, raw: NowPlaying, nowMillis: Long): Reading =
        if (previous != null && previous.np.uri == raw.uri && kotlin.math.abs(previous.np.positionSec - raw.positionSec) < 0.01) {
            previous
        } else {
            Reading(raw, nowMillis)
        }
}
