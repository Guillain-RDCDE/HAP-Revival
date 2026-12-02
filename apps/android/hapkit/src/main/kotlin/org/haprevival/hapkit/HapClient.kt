package org.haprevival.hapkit

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.io.IOException

/**
 * The player's JSON-RPC control plane (`POST /sony/<service>`), the Kotlin twin of
 * `tools/hap_client.py`.
 *
 * Every call goes through [gate], so requests never overlap. Versions are per method
 * and not uniform (docs/16-gotchas.md §4): each one below is the version verified on
 * a real HAP-Z1ES on firmware 0019404R.
 */
class HapClient(
    val endpoint: HapEndpoint,
    private val transport: HttpTransport,
    val gate: HapGate,
    private val clientId: String = DEFAULT_CLIENT_ID,
) {
    companion object {
        const val DEFAULT_CLIENT_ID = "HAP-Revival:0.1:android"
        const val CONTROL_TIMEOUT_MS = 20_000
        const val STATUS_TIMEOUT_MS = 15_000
    }

    /**
     * One raw call. Returns `result` unwrapped from its single-element list, exactly
     * like `HAP.call` in Python (docs/16-gotchas.md, "the green-tests problem").
     *
     * @param data the envelope's top-level `data` string, used by the playlist methods.
     * @param sendClientId `x-hap-device-id`; harmless on most calls, fatal on a
     *   netService browse, absent from the player's own playlist page.
     */
    suspend fun call(
        service: String,
        method: String,
        version: String,
        params: List<Any?> = emptyList(),
        data: String? = null,
        priority: Priority = Priority.CONTROL,
        timeoutMs: Int = CONTROL_TIMEOUT_MS,
        sendClientId: Boolean = true,
    ): JsonElement {
        val envelope = buildMap<String, Any?> {
            put("method", method)
            put("id", 1)
            put("params", params)
            if (data != null) put("data", data)
            put("version", version)
        }
        val headers = buildMap {
            put("Content-Type", "application/json")
            put("Accept", "application/json")
            if (sendClientId) put("x-hap-device-id", clientId)
        }
        val url = endpoint.rpcUrl(service)
        val request = HttpRequest("POST", url, headers, toJson(envelope).toString().toByteArray(), timeoutMs)
        val reply = gate.withPermit(priority, method) {
            withContext(Dispatchers.IO) {
                try {
                    transport.execute(request)
                } catch (e: IOException) {
                    throw HapTransportException("${e.message ?: e.javaClass.simpleName} on $url", e)
                }
            }
        }
        val body = try {
            parseJson(reply.text) as? JsonObject
        } catch (e: IllegalArgumentException) {
            null
        } ?: throw HapTransportException("HTTP ${reply.status}, non-JSON answer from $url: ${reply.text.take(200)}")

        body["error"]?.let { err ->
            if (err is JsonArray && err.size >= 2) {
                val code = (err[0] as? JsonPrimitive)?.content?.toIntOrNull() ?: -1
                throw HapMethodException(code, (err[1] as? JsonPrimitive)?.content.orEmpty(), method, version)
            }
            if (err !is kotlinx.serialization.json.JsonNull) throw HapMethodException(-1, err.toString(), method, version)
        }
        if (reply.status != 200) throw HapTransportException("HTTP ${reply.status} on $url")
        val result = body["result"] ?: return JsonArray(emptyList())
        return if (result is JsonArray && result.size == 1) result[0] else result
    }

    private suspend fun read(service: String, method: String, version: String, params: List<Any?> = emptyList()) =
        call(service, method, version, params, priority = Priority.STATUS, timeoutMs = STATUS_TIMEOUT_MS)

    private fun JsonElement.objectOrEmpty(): JsonObject = when (this) {
        is JsonObject -> this
        is JsonArray -> firstOrNull() as? JsonObject ?: JsonObject(emptyMap())
        else -> JsonObject(emptyMap())
    }

    // ---------------------------------------------------------------- reads (safe)

    suspend fun systemInfo(): SystemInfo = SystemInfo.from(read("system", "getSystemInformation", "1.2").objectOrEmpty())

    /** `active`, `standby`, … */
    suspend fun powerStatus(): String = read("system", "getPowerStatus", "1.1").objectOrEmpty().str("status")

    suspend fun nowPlaying(): NowPlaying = NowPlaying.from(read("avContent", "getPlayingContentInfo", "1.2").objectOrEmpty())

    suspend fun soundSettings(): List<SoundSetting> {
        val r = read("audio", "getSoundSettings", "1.1", listOf(mapOf("target" to "")))
        val list = when (r) {
            is JsonArray -> r
            is JsonObject -> JsonArray(listOf(r))
            else -> JsonArray(emptyList())
        }
        return list.mapNotNull { (it as? JsonObject)?.let(SoundSetting::from) }.filter { it.target.isNotEmpty() }
    }

    suspend fun volume(): VolumeInfo = VolumeInfo.from(read("audio", "getVolumeInformation", "1.1").objectOrEmpty())

    suspend fun sleepTimer(): SleepTimer = SleepTimer.from(read("system", "getSleepTimer", "1.0", listOf(emptyMap<String, Any>())).objectOrEmpty())

    // ---------------------------------------------------------------- playback (writes)

    /**
     * Play/pause. Sony's `pausePlayingContent` is a toggle, and the only reliable one
     * (`setPowerStatus play` does not resume everything).
     */
    suspend fun togglePlayback() {
        call("avContent", "pausePlayingContent", "1.0", listOf(emptyMap<String, Any>()))
    }

    suspend fun next() {
        call("avContent", "setPlayNextContent", "1.0", listOf(emptyMap<String, Any>()))
    }

    suspend fun previous() {
        call("avContent", "setPlayPreviousContent", "1.0", listOf(emptyMap<String, Any>()))
    }

    /** Seek within the current track. Sony's app adds 0.01 s to force a re-trigger; so do we. */
    suspend fun seek(positionSec: Double) {
        call("avContent", "setPlayContent", "1.1", listOf(mapOf("positionSec" to positionSec + 0.01)))
    }

    /**
     * Play one library track. The player queues that track alone: no call is known
     * that queues a whole album (docs/03-network-api.md).
     */
    suspend fun playTrack(trackId: Long) {
        call(
            "avContent", "createPlayingListAndQuickPlay", "1.0",
            listOf(mapOf("uri" to "audio:track?id=$trackId", "listIndex" to 0, "listCount" to 1, "playbackControlMode" to "folder")),
        )
    }

    /** Valid pairs come from [soundSettings]: each setting lists its own choices. */
    suspend fun setSound(target: String, value: String) {
        call("audio", "setSoundSettings", "1.1", listOf(mapOf("settings" to listOf(mapOf("target" to target, "value" to value)))))
    }

    /** HAP-S1 only (the Z1ES has no amplifier). The level goes as a string of digits. */
    suspend fun setVolume(volume: Int) {
        call("audio", "setAudioVolume", "1.0", listOf(mapOf("volume" to volume.coerceAtLeast(0).toString())))
    }

    suspend fun muteToggle() {
        call("audio", "setAudioMute", "1.1", listOf(mapOf("mute" to "toggle")))
    }

    /** `seconds` must be one of [SleepTimer.candidatesSec]; null turns the timer off. */
    suspend fun setSleepTimer(seconds: Int?) {
        val params = if (seconds == null) mapOf("status" to "off", "sleepTimerSec" to 0) else mapOf("status" to "on", "sleepTimerSec" to seconds)
        call("system", "setSleepTimer", "1.0", listOf(params))
    }

    suspend fun wake() {
        call("system", "setPowerStatus", "1.1", listOf(mapOf("status" to "active")))
    }

    suspend fun standby() {
        call("system", "setPowerStatus", "1.1", listOf(mapOf("status" to "off", "standbyDetail" to "")))
    }

    /** `favorite`, `dislike` or `normal`, on a library track. */
    suspend fun setFavorite(trackId: Long, status: String) {
        require(status in setOf("favorite", "dislike", "normal")) { "status must be favorite|dislike|normal" }
        call(
            "avContent", "editContentInfo", "1.0",
            listOf(
                mapOf(
                    "method" to "editTrackInfo",
                    "target" to listOf(mapOf("uri" to "audio:track?id=$trackId", "tagUri" to "meta:favorite", "value" to status)),
                ),
            ),
        )
    }

    // ---------------------------------------------------------------- playlists (writes)
    //
    // The recipe from the player's own HAP_app.html (docs/21-playlists-and-hap-list.md):
    // a top-level `data` string next to `params`, and no x-hap-device-id. Use
    // PlaylistWriter rather than these directly: it paces the writes.

    /** A new, empty playlist; returns its id. */
    suspend fun createPlaylist(name: String): Long {
        val r = call("avContent", "createPlaylist", "1.0", listOf(mapOf("name" to name)), data = "", sendClientId = false)
        val uri = r.objectOrEmpty().str("uri")
        if (uri.isEmpty()) throw HapPlaylistException("createPlaylist: no uri in $r")
        return parseListUri(uri).first
    }

    /** Insert ONE track at [position]; returns the playlist's new version. */
    suspend fun addToPlaylist(playlistId: Long, version: Int, trackId: Long, position: Int): Int {
        val r = call(
            "avContent", "updatePlaylist", "1.0",
            listOf(mapOf("uri" to listUri(playlistId, version))),
            data = "types=4&ids=$trackId&positions=$position",
            sendClientId = false,
        )
        val uri = r.objectOrEmpty().str("uri")
        if (uri.isEmpty()) throw HapPlaylistException("updatePlaylist: no uri in $r")
        return parseListUri(uri).second
    }

    suspend fun deletePlaylist(playlistId: Long) {
        if (playlistId < 0) throw HapPlaylistException("the player's automatic playlists cannot be deleted")
        call("avContent", "deletePlaylist", "1.0", listOf(mapOf("uri" to listUri(playlistId, 0))), sendClientId = false)
    }
}

fun listUri(playlistId: Long, version: Int): String = "database:list?id=$playlistId&originalVersion=$version"

/** `database:list?id=N&originalVersion=M` -> (N, M). */
fun parseListUri(uri: String): Pair<Long, Int> {
    val query = uri.substringAfter('?', "")
    val fields = query.split('&').mapNotNull { part ->
        val i = part.indexOf('=')
        if (i <= 0) null else part.substring(0, i) to part.substring(i + 1)
    }.toMap()
    val id = fields["id"]?.toLongOrNull() ?: throw HapPlaylistException("unexpected playlist uri '$uri'")
    return id to (fields["originalVersion"]?.toIntOrNull() ?: 0)
}
