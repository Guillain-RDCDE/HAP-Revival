package org.haprevival.hapkit

import kotlinx.serialization.json.JsonObject

/**
 * A HAP-Z1ES that lives inside the app: no network at all.
 *
 * It answers the calls the app makes the way the real player does (shapes from
 * `tools/mock_hap.py` and the fixtures recorded on a real Z1ES), over the made-up
 * [SyntheticLibrary]: the database service with byte ranges, now playing that moves on
 * with the clock, play/pause/next/previous/seek, a whole list as the queue, sound
 * settings, volume steps and mute, the sleep timer, standby and favourites. It is the
 * "Try the demo" of the connect screen, for people without a player and for store
 * reviewers.
 *
 * [database] is the library file's bytes; [cover] the full-size cover of album n.
 */
class DemoPlayer(
    private val database: () -> ByteArray,
    private val cover: (Int) -> ByteArray?,
    private val clock: () -> Long = System::currentTimeMillis,
) : HttpTransport {
    private val lock = Any()
    private var power = "active"
    private var queue: List<Long> = SyntheticLibrary.trackIds.filter { it.second == 0 }.map { it.first }
    private var index = 1
    private var playing = true
    private var startedAt = clock() - 47_000 // position, while playing, is (now - startedAt)
    private var pausedPosition = 0.0
    private var shuffle = "off"
    private var repeat = "off"
    private var mute = "off"
    private var sleepSec = -1
    private val favourites = HashMap<Long, String>()
    private var nextPlaylistId = 100L
    private val sound = linkedMapOf(
        "dsee" to ("auto" to listOf("auto", "off")),
        "dseeHX" to ("off" to listOf("on", "off")),
        "dsdRemastering" to ("off" to listOf("on", "off")),
        "gaplessPlayback" to ("auto" to listOf("auto", "off")),
        "volumeNormalization" to ("off" to listOf("auto", "off")),
        "oversampling" to ("precision" to listOf("precision", "normal")),
    )

    override fun execute(request: HttpRequest): HttpResult = synchronized(lock) {
        val path = request.url.substringAfter("://").let { it.substring(it.indexOf('/').coerceAtLeast(0)) }.substringBefore('?')
        when {
            request.method == "POST" && path.startsWith("/sony/") -> rpc(path.removePrefix("/sony/"), request.bodyText)
            path == "/hap.xml" -> HttpResult(200, "<root><device><UDN>uuid:$UDN</UDN></device></root>".toByteArray(), "text/xml")
            path.endsWith("/hdd_browse.db") -> file(database(), request.headers)
            path.contains("/cover_art/") -> coverFor(path.substringAfterLast("/cover_art/"))
            path.startsWith(HapEndpoint.CONTENTDB_BASE) -> json(
                jsonOf("tracks" to emptyList<Any>(), "paging" to mapOf("offset" to 0, "limit" to 0, "total" to 0, "next" to "", "previous" to "")),
            )
            else -> HttpResult(404, ByteArray(0))
        }
    }

    // ------------------------------------------------------------------ files

    private fun file(bytes: ByteArray, headers: Map<String, String>): HttpResult {
        val range = headers.entries.firstOrNull { it.key.equals("Range", true) }?.value
        val common = mapOf("accept-ranges" to "bytes", "etag" to "\"demo-${SyntheticLibrary.VERSION}\"")
        val m = range?.let { Regex("bytes=(\\d+)-(\\d*)").find(it) }
        if (m == null) return HttpResult(200, bytes, "application/octet-stream", common + ("content-length" to bytes.size.toString()))
        val start = m.groupValues[1].toInt().coerceAtMost(bytes.size)
        val end = (m.groupValues[2].toIntOrNull() ?: (bytes.size - 1)).coerceAtMost(bytes.size - 1)
        val slice = bytes.copyOfRange(start, end + 1)
        return HttpResult(206, slice, "application/octet-stream", common + ("content-range" to "bytes $start-$end/${bytes.size}"))
    }

    private fun coverFor(id: String): HttpResult {
        val albumId = id.removePrefix("A").toLongOrNull(16) ?: return HttpResult(404, ByteArray(0))
        val n = (albumId - SyntheticLibrary.FIRST_ALBUM_ID).toInt()
        if (n !in SyntheticLibrary.ALBUMS.indices) return HttpResult(404, ByteArray(0))
        val bytes = cover(n) ?: return HttpResult(404, ByteArray(0))
        return HttpResult(200, bytes, "image/jpeg")
    }

    // ------------------------------------------------------------------ JSON-RPC

    private fun json(o: JsonObject) = HttpResult(200, o.toString().toByteArray(), "application/json")

    private fun ok(vararg results: Any?) = json(jsonOf("result" to results.toList(), "id" to 1))

    private fun error(code: Int, message: String) = json(jsonOf("error" to listOf(code, message), "id" to 1))

    private fun rpc(service: String, body: String): HttpResult {
        val req = runCatching { parseJson(body) as? JsonObject }.getOrNull() ?: return error(3, "Illegal Argument")
        val method = req.str("method")
        val params = (req.arr("params")?.firstOrNull() as? JsonObject) ?: JsonObject(emptyMap())
        if (power != "active" && method !in setOf("getPowerStatus", "setPowerStatus", "getSystemInformation", "checkSameDatabase", "downloadByDiff")) {
            return error(40000, "standby")
        }
        return when ("$service/$method") {
            "system/getSystemInformation" -> ok(
                mapOf(
                    "product" to "HA", "macAddr" to "00:00:5e:00:53:01", "name" to "HAP (demo)", "language" to "eng",
                    "generation" to "10.0.0", "version" to "0019404R", "model" to "HAP-Z1ES", "serial" to "",
                ),
            )
            "system/getPowerStatus" -> ok(mapOf("status" to power))
            "system/setPowerStatus" -> {
                power = if (params.str("status") == "active") "active" else "standby"
                if (power != "active") pause()
                ok()
            }
            "system/getSleepTimer" -> ok(
                mapOf(
                    "status" to if (sleepSec > 0) "on" else "off", "remainTimerSec" to sleepSec, "sleepTimerSec" to sleepSec,
                    "candidateStatus" to listOf("on", "off"), "candidateSec" to listOf(600, 1200, 1800, 2400, 3000, 3600, 5400, 7200),
                ),
            )
            "system/setSleepTimer" -> {
                sleepSec = if (params.str("status") == "on") params.int("sleepTimerSec", -1) else -1
                ok()
            }
            "avContent/getPlayingContentInfo" -> ok(nowPlaying())
            "avContent/pausePlayingContent" -> {
                if (playing) pause() else resume()
                ok()
            }
            "avContent/setPlayNextContent" -> {
                move(+1)
                ok()
            }
            "avContent/setPlayPreviousContent" -> {
                if (position() > 3) restart() else move(-1)
                ok()
            }
            "avContent/setPlayContent" -> {
                val p = params.double("positionSec") ?: 0.0
                if (playing) startedAt = clock() - (p * 1000).toLong() else pausedPosition = p
                ok()
            }
            "avContent/createPlayingListAndQuickPlay" -> {
                val id = Regex("id=(\\d+)").find(params.str("uri"))?.groupValues?.get(1)?.toLongOrNull()
                    ?: return error(3, "Illegal Argument")
                queue = listOf(id)
                index = 0
                restart()
                ok(mapOf("uri" to "audio:playinglist?id=76"))
            }
            "avContent/createPlaylist" -> createPlaylist(req, params)
            "avContent/updatePlaylist" -> ok(mapOf("uri" to "database:list?id=${Regex("id=(\\d+)").find(params.str("uri"))?.groupValues?.get(1) ?: "1"}&originalVersion=4"))
            "avContent/deletePlaylist" -> ok()
            "avContent/editContentInfo" -> {
                (params.arr("target")?.firstOrNull() as? JsonObject)?.let { t ->
                    Regex("id=(\\d+)").find(t.str("uri"))?.groupValues?.get(1)?.toLongOrNull()?.let { favourites[it] = t.str("value") }
                }
                ok()
            }
            "audio/getSoundSettings" -> ok(
                sound.map { (target, v) ->
                    mapOf("target" to target, "currentValue" to v.first, "candidate" to v.second.map { mapOf("value" to it, "isAvailable" to true, "min" to -1, "max" to -1, "step" to -1) })
                },
            )
            "audio/setSoundSettings" -> {
                (params.arr("settings")?.firstOrNull() as? JsonObject)?.let { s ->
                    sound[s.str("target")]?.let { cur -> sound[s.str("target")] = s.str("value") to cur.second }
                }
                ok()
            }
            "audio/getVolumeInformation" -> ok(mapOf("minVolume" to -1, "target" to "", "mute" to mute, "volume" to -1, "step" to 1, "maxVolume" to -1))
            "audio/setAudioVolume" -> ok()
            "audio/setAudioMute" -> {
                mute = if (mute == "on") "off" else "on"
                ok()
            }
            "database/checkSameDatabase", "database/downloadByDiff" -> databaseAnswer(method, params.str("uri"))
            else -> error(12, "No Such Method")
        }
    }

    private fun createPlaylist(req: JsonObject, params: JsonObject): HttpResult {
        val data = req.str("data")
        val name = params.str("name")
        if (name.isNotEmpty()) return ok(mapOf("uri" to "database:list?id=${nextPlaylistId++}&originalVersion=0"))
        // Filling the play queue: "playingListId=N&trackIds=1,2,3&positions=…".
        val ids = Regex("trackIds=([0-9,]+)").find(data)?.groupValues?.get(1)?.split(',')?.mapNotNull { it.toLongOrNull() }.orEmpty()
        if (ids.isNotEmpty()) {
            val current = queue.getOrNull(index)
            queue = ids
            index = current?.let { ids.indexOf(it) }?.takeIf { it >= 0 } ?: 0
        }
        return ok(mapOf("uri" to "audio:playinglist?id=76"))
    }

    private fun databaseAnswer(method: String, uri: String): HttpResult {
        val query = uri.substringAfter('?', "")
        val fields = query.split('&').associate { it.substringBefore('=') to it.substringAfter('=', "") }
        val current = fields["dbSerial"] == SyntheticLibrary.SERIAL && fields["originalVersion"] == SyntheticLibrary.VERSION.toString()
        val kind = if (fields["dbType"] != "hdd") "none" else if (current) "none" else "all"
        return if (method == "checkSameDatabase") {
            ok(mapOf("isSameVersion" to (kind == "none"), "type" to kind, "isSameName" to (fields["dbSerial"] == SyntheticLibrary.SERIAL)))
        } else {
            ok(
                mapOf(
                    "dbType" to fields["dbType"].orEmpty(), "type" to kind,
                    "location" to if (kind == "all") "http://$HOST:60200/sony/database/storage/hdd_browse.db" else "",
                ),
            )
        }
    }

    // ------------------------------------------------------------------ playback

    private fun position(): Double = if (playing) (clock() - startedAt) / 1000.0 else pausedPosition

    private fun currentTrack(): Triple<Long, Int, Int>? {
        val id = queue.getOrNull(index) ?: return null
        return SyntheticLibrary.trackIds.firstOrNull { it.first == id }
    }

    private fun duration(): Double = currentTrack()?.let { (_, ai, ti) -> SyntheticLibrary.ALBUMS[ai].tracks[ti].second.toDouble() } ?: 0.0

    private fun pause() {
        if (!playing) return
        pausedPosition = position()
        playing = false
    }

    private fun resume() {
        if (playing) return
        startedAt = clock() - (pausedPosition * 1000).toLong()
        playing = true
    }

    private fun restart() {
        startedAt = clock()
        pausedPosition = 0.0
        playing = true
    }

    private fun move(by: Int) {
        if (queue.isEmpty()) return
        index = ((index + by) % queue.size + queue.size) % queue.size
        restart()
    }

    /** The track moves on by itself at its end, like the player's queue. */
    private fun advance() {
        var guard = 0
        while (playing && duration() > 0 && position() >= duration() && guard++ < 200) {
            val over = position() - duration()
            index = (index + 1) % queue.size.coerceAtLeast(1)
            startedAt = clock() - (over * 1000).toLong()
        }
    }

    private fun nowPlaying(): Map<String, Any?> {
        advance()
        val (id, ai, ti) = currentTrack() ?: return mapOf("state" to "STOPPED")
        val a = SyntheticLibrary.ALBUMS[ai]
        val (title, seconds) = a.tracks[ti]
        val albumId = SyntheticLibrary.FIRST_ALBUM_ID + ai
        val codec = LibraryReader.CODECS[a.codec].orEmpty().ifEmpty { "dsd" }
        val fav = favourites[id] ?: if (id % 5 == 0L || id % 7 == 3L) "favorite" else "normal"
        val coverId = LibraryReader.coverId(albumId)
        return mapOf(
            "state" to if (playing) "PLAYING" else "PAUSED",
            "title" to title, "artist" to a.artist, "albumName" to a.name, "composer" to "",
            "uri" to "audio:track?id=$id", "albumID" to "audio:album?id=$albumId", "storageUri" to "storage:internal",
            "positionSec" to position(), "durationSec" to seconds.toDouble(),
            "positionMsec" to (position() * 1000).toLong(), "durationMsec" to seconds * 1000L,
            "audioInfo" to listOf(mapOf("codec" to codec, "frequency" to a.rate.toString(), "bandwidth" to a.bits.toString(), "bitrate" to "0")),
            "coverArtUrl" to "http://$HOST:60200/sony/avContent/storage/cover_art/$coverId",
            "shuffleType" to shuffle, "repeatType" to repeat, "favoriteType" to fav,
            "listIndex" to index, "listCount" to queue.size, "playbackControlMode" to "track",
            "fileName" to "%02d %s.flac".format(ti + 1, title),
        )
    }

    companion object {
        /** The demo's address. Never resolved: no request ever leaves the app. */
        const val HOST = "demo.hap.invalid"
        const val UDN = "00000000-0000-1010-8000-00000000DE70"
    }
}
