package org.haprevival.android.data

import android.content.Context
import android.os.SystemClock
import androidx.annotation.StringRes
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.async
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import org.haprevival.android.BuildConfig
import org.haprevival.android.R
import org.haprevival.hapkit.DemoPlayer
import org.haprevival.hapkit.Hap
import org.haprevival.hapkit.PlayState
import org.haprevival.hapkit.HapEndpoint
import org.haprevival.hapkit.HapException
import org.haprevival.hapkit.HapGate
import org.haprevival.hapkit.NowPlaying
import org.haprevival.hapkit.PlaybackState
import org.haprevival.hapkit.SleepTimer
import org.haprevival.hapkit.SoundSetting
import org.haprevival.hapkit.SystemInfo
import org.haprevival.hapkit.Track
import org.haprevival.hapkit.VolumeInfo

sealed interface Connection {
    data object None : Connection
    data class Connecting(val host: String) : Connection
    data class Connected(val host: String, val info: SystemInfo) : Connection
    data class Unreachable(val host: String, val info: SystemInfo?, val error: PlainError?) : Connection
}

/** A now-playing reading and when it was taken, so the position can run on between polls. */
data class PlayingSnapshot(val np: NowPlaying, val sampledAt: Long) {
    fun positionAt(now: Long): Double {
        val base = np.positionSec
        if (!np.isPlaying) return base
        val p = base + (now - sampledAt) / 1000.0
        return if (np.durationSec > 0) p.coerceAtMost(np.durationSec) else p
    }
}

data class UiMessage(@param:StringRes val res: Int, val args: List<Any> = emptyList())

/**
 * The connection to one player and everything read from it.
 *
 * It polls like Sony's own app did (every few seconds) rather than subscribing to the
 * player's UDP push: the player pushes to one subscriber only, and taking that slot
 * would silently break a web remote running on the same network. Polls are paused
 * while nothing shows them. All calls share the player's [HapGate], so a button press
 * waits for at most the request in flight.
 */
class PlayerSession(
    private val context: Context,
    private val scope: CoroutineScope,
    private val prefs: Prefs,
) {
    lateinit var library: LibraryRepository

    @Volatile
    var hap: Hap? = null
        private set

    private val _connection = MutableStateFlow<Connection>(Connection.None)
    val connection: StateFlow<Connection> = _connection.asStateFlow()

    private val _playing = MutableStateFlow(PlayingSnapshot(NowPlaying.EMPTY, 0))
    val playing: StateFlow<PlayingSnapshot> = _playing.asStateFlow()

    private val _power = MutableStateFlow("")
    val power: StateFlow<String> = _power.asStateFlow()

    private val _sound = MutableStateFlow<List<SoundSetting>>(emptyList())
    val sound: StateFlow<List<SoundSetting>> = _sound.asStateFlow()

    private val _volume = MutableStateFlow(VolumeInfo.NONE)
    val volume: StateFlow<VolumeInfo> = _volume.asStateFlow()

    private val _sleep = MutableStateFlow(SleepTimer.NONE)
    val sleep: StateFlow<SleepTimer> = _sleep.asStateFlow()

    private val _messages = MutableSharedFlow<UiMessage>(extraBufferCapacity = 8)
    val messages: SharedFlow<UiMessage> = _messages.asSharedFlow()

    private val _gateActivity = MutableStateFlow<HapGate.Activity?>(null)

    /** What the player is busy with, for the "slow library request" hint. */
    val gateActivity: StateFlow<HapGate.Activity?> = _gateActivity.asStateFlow()

    private var foreground = false

    /** True while the app is on screen (polls and the database check run only then). */
    val isForeground: Boolean get() = foreground

    /** The last raw reading, kept while the position stands still (see [PlayState]). */
    private var lastReading: PlayState.Reading? = null

    private val _fresh = MutableStateFlow(false)

    /** False until the player has answered since launch or since the app came back: nothing claims "playing" before. */
    val fresh: StateFlow<Boolean> = _fresh.asStateFlow()

    val isStandby: Boolean get() = _power.value == "standby"

    /** Back in front: the next power reading may resume a paused cover download. */
    @Volatile
    private var resumeCheck = false
    private var serviceActive = false
    private var pollJob: Job? = null
    private var gateJob: Job? = null
    private val poke = Channel<Long>(Channel.CONFLATED)
    private var failures = 0

    val currentHost: String? get() = (connection.value as? Connection.Connected)?.host ?: prefs.host

    fun message(@StringRes res: Int, vararg args: Any) {
        _messages.tryEmit(UiMessage(res, args.toList()))
    }

    /** Say in one plain sentence that [error] happened; the details go to the log. */
    fun failed(error: Throwable) {
        message(PlainErrors.of(context, error).res)
    }

    // ------------------------------------------------------------------ connection

    fun restore() {
        val host = prefs.host ?: return
        connect(host, prefs.port)
    }

    /** A [Hap] for [host]: the live one when it is the connected player (all share one gate per player). */
    fun hapFor(host: String, port: Int = HapEndpoint.API_PORT): Hap {
        val live = hap
        if (live != null && live.endpoint.host == host && live.endpoint.port == port) return live
        if (host == DemoPlayer.HOST) return Hap(HapEndpoint(host, port), DemoAssets.transport(context), clientId = clientId())
        return Hap(HapEndpoint(host, port), clientId = clientId())
    }

    /** The built-in demo player: no network, a made-up library. */
    fun startDemo() {
        prefs.demo = true
        connect(DemoPlayer.HOST)
    }

    private fun clientId() = "HAP-Revival:${BuildConfig.VERSION_NAME}:android"

    /**
     * Try [host]; on success it becomes the player. Returns null, or why it failed.
     *
     * Runs in the app's scope, not the caller's: the screen that asks is replaced as soon
     * as the state turns to "connecting", and must not take the connection down with it.
     */
    suspend fun connectNow(host: String, port: Int = HapEndpoint.API_PORT): PlainError? =
        scope.async { doConnect(host, port) }.await()

    private suspend fun doConnect(host: String, port: Int): PlainError? {
        if (host != DemoPlayer.HOST && !HapEndpoint.isLocalHost(host)) return PlainError(R.string.connect_not_local)
        _connection.value = Connection.Connecting(host)
        val candidate = hapFor(host, port)
        return try {
            val info = candidate.identify()
            if (!Hap.looksLikeHap(info)) {
                _connection.value = Connection.None
                return PlainError(R.string.connect_failed, args = listOf(host))
            }
            attach(candidate, info)
            null
        } catch (e: CancellationException) {
            throw e
        } catch (e: HapException) {
            val why = PlainErrors.of(context, e)
            _connection.value = if (prefs.host == host) Connection.Unreachable(host, null, why) else Connection.None
            if (prefs.host == host) {
                hap = candidate
                watchGate(candidate)
                startPolling()
            }
            why
        }
    }

    fun connect(host: String, port: Int = HapEndpoint.API_PORT) {
        scope.launch { doConnect(host, port) }
    }

    private fun attach(candidate: Hap, info: SystemInfo) {
        val changed = hap?.endpoint != candidate.endpoint
        hap = candidate
        prefs.host = candidate.endpoint.host
        prefs.port = candidate.endpoint.port
        prefs.model = info.model
        failures = 0
        _connection.value = Connection.Connected(candidate.endpoint.host, info)
        watchGate(candidate)
        if (changed) {
            // "Download all now" belongs to the player it was started for.
            CoverDownloadWorker.stop(context)
            _playing.value = PlayingSnapshot(NowPlaying.EMPTY, 0)
            _sound.value = emptyList()
            _volume.value = VolumeInfo.NONE
            _sleep.value = SleepTimer.NONE
        }
        library.onConnected(candidate.endpoint.host, changed)
        startPolling()
    }

    fun forget() {
        pollJob?.cancel()
        gateJob?.cancel()
        hap = null
        prefs.host = null
        prefs.demo = false
        _connection.value = Connection.None
        _playing.value = PlayingSnapshot(NowPlaying.EMPTY, 0)
        library.onDisconnected()
    }

    private fun watchGate(h: Hap) {
        gateJob?.cancel()
        gateJob = scope.launch { h.gate.active.collect { _gateActivity.value = it } }
    }

    // ------------------------------------------------------------------ polling

    fun setForeground(value: Boolean) {
        foreground = value
        if (value) {
            _fresh.value = false
            resumeCheck = true
            pokeSoon()
        }
    }

    fun setServiceActive(value: Boolean) {
        serviceActive = value
    }

    /** Ask for a fresh reading now, and again after [laterMs] (the player can lag). */
    fun pokeSoon(laterMs: Long = 0) {
        poke.trySend(laterMs)
    }

    private fun startPolling() {
        if (pollJob?.isActive == true) return
        pollJob = scope.launch {
            var tick = 0
            var followUp = 0L
            while (isActive) {
                val h = hap ?: break
                if (foreground || serviceActive) {
                    poll(h, full = tick % 4 == 0, sound = tick % 12 == 0, power = tick % 2 == 0 || isStandby)
                    tick++
                }
                val interval = when {
                    _connection.value is Connection.Unreachable -> 6000L
                    isStandby -> 15_000L
                    foreground -> 2500L
                    serviceActive -> 5000L
                    else -> 1000L
                }
                val wait = if (followUp > 0) minOf(followUp, interval) else interval
                followUp = 0
                val asked = withTimeoutOrNull(wait) { poke.receive() }
                if (asked != null && asked > 0) followUp = asked
            }
        }
    }

    private suspend fun poll(h: Hap, full: Boolean, sound: Boolean, power: Boolean) {
        try {
            if (power || _power.value.isEmpty()) {
                val was = _power.value
                _power.value = h.client.powerStatus()
                if (was == "standby" && _power.value != "standby") _sound.value = emptyList()
                // Awake: a cover download paused by standby (or by silence) goes on now.
                if (_power.value == "active" && (was != "active" || resumeCheck)) {
                    resumeCheck = false
                    CoverDownloadWorker.resumeIfPaused(context)
                }
            }
            if (isStandby) {
                // In standby nothing plays: show the last reading as stopped, and leave the player in peace.
                _playing.value = PlayingSnapshot(PlayState.real(_playing.value.np, null, "standby", 0), SystemClock.elapsedRealtime())
                _fresh.value = true
                markConnected(h)
                failures = 0
                return
            }
            val raw = h.client.nowPlaying()
            val now = SystemClock.elapsedRealtime()
            val real = PlayState.real(raw, lastReading, _power.value, now)
            lastReading = PlayState.keep(lastReading, raw, now)
            val s = starting
            val np = if (s != null && real.trackId == s.trackId && real.listCount < s.count) real.copy(listIndex = s.index, listCount = s.count) else real
            _playing.value = PlayingSnapshot(np, now)
            _fresh.value = true
            if (full) {
                _volume.value = runCatching { h.client.volume() }.getOrDefault(VolumeInfo.NONE)
                _sleep.value = runCatching { h.client.sleepTimer() }.getOrDefault(SleepTimer.NONE)
            }
            if (sound || _sound.value.isEmpty()) _sound.value = h.client.soundSettings()
            markConnected(h)
            failures = 0
        } catch (e: CancellationException) {
            throw e
        } catch (e: HapException) {
            failures++
            if (failures >= 2) {
                val info = (_connection.value as? Connection.Connected)?.info
                    ?: (_connection.value as? Connection.Unreachable)?.info
                _connection.value = Connection.Unreachable(h.endpoint.host, info, PlainErrors.of(context, e))
            }
        }
    }

    private suspend fun markConnected(h: Hap) {
        if (_connection.value !is Connection.Connected) {
            val info = (_connection.value as? Connection.Unreachable)?.info ?: h.identify()
            _connection.value = Connection.Connected(h.endpoint.host, info)
            library.onConnected(h.endpoint.host, false)
        }
    }

    fun refreshSound() = launchAction { h -> _sound.value = h.client.soundSettings() }

    // ------------------------------------------------------------------ actions

    private fun launchAction(block: suspend (Hap) -> Unit): Job = scope.launch {
        val h = hap ?: return@launch
        try {
            block(h)
        } catch (e: CancellationException) {
            throw e
        } catch (e: HapException) {
            failed(e)
            pokeSoon()
        }
    }

    private fun optimistic(update: (NowPlaying) -> NowPlaying) {
        val now = SystemClock.elapsedRealtime()
        val cur = _playing.value
        val carried = cur.np.copy(positionSec = cur.positionAt(now))
        _playing.value = PlayingSnapshot(update(carried), now)
    }

    fun togglePlayPause() {
        val wasPlaying = _playing.value.np.isPlaying
        if (_playing.value.np.hasMedia) {
            optimistic { it.copy(state = if (wasPlaying) PlaybackState.PAUSED else PlaybackState.PLAYING) }
        }
        launchAction { h ->
            h.client.togglePlayback()
            pokeSoon(1500)
        }
    }

    fun play() {
        if (!_playing.value.np.isPlaying) togglePlayPause()
    }

    fun pause() {
        if (_playing.value.np.isPlaying) togglePlayPause()
    }

    fun next() = launchAction { h ->
        h.client.next()
        pokeSoon(2500)
    }

    fun previous() = launchAction { h ->
        h.client.previous()
        pokeSoon(2500)
    }

    fun seekTo(seconds: Double) {
        optimistic { it.copy(positionSec = seconds) }
        launchAction { h ->
            h.client.seek(seconds)
            pokeSoon(1500)
        }
    }

    /** Show [track] as playing at once: the player's read-back can lag several seconds. */
    private fun showStarting(track: Track, index: Int, count: Int) {
        optimistic {
            it.copy(
                state = PlaybackState.PLAYING, title = track.name, artist = track.artist, album = track.album,
                uri = "audio:track?id=${track.id}", positionSec = 0.0, durationSec = track.durationSec.toDouble(),
                format = track.format ?: it.format, favoriteType = track.favoriteType,
                coverArtUrl = track.coverId?.let { id -> hap?.endpoint?.coverArtUrl(id) } ?: it.coverArtUrl,
                backgroundArgb = null, listIndex = index, listCount = count,
            )
        }
    }

    /** Play one track, alone in the queue. */
    fun playTrack(track: Track) {
        showStarting(track, 0, 1)
        launchAction { h ->
            h.client.playTrack(track.id)
            pokeSoon(3000)
            delay(3000)
            pokeSoon(5000)
        }
    }

    /** A list being started: until its fill call is in, a poll still reads a one-track queue. */
    private data class Starting(val trackId: Long, val index: Int, val count: Int)

    @Volatile
    private var starting: Starting? = null

    /**
     * Play [tracks] as the player's queue, from [startIndex]: next and previous then move
     * inside the list. Two calls half a second apart (hapkit's ListPlayer).
     */
    fun playList(tracks: List<Track>, startIndex: Int) {
        if (startIndex !in tracks.indices) return
        val track = tracks[startIndex]
        showStarting(track, startIndex, tracks.size)
        starting = Starting(track.id, startIndex, tracks.size)
        launchAction { h ->
            try {
                h.queue.playTracks(tracks.map { it.id }, startIndex)
            } finally {
                starting = null
            }
            pokeSoon(1500)
            delay(3000)
            pokeSoon(5000)
        }
    }

    fun setSound(target: String, value: String) {
        _sound.value = _sound.value.map { if (it.target == target) it.copy(value = value) else it }
        launchAction { h ->
            h.client.setSound(target, value)
            _sound.value = h.client.soundSettings()
        }
    }

    private var volumeJob: Job? = null

    fun setVolume(level: Int) {
        _volume.value = _volume.value.copy(volume = level)
        volumeJob?.cancel()
        volumeJob = launchAction { h ->
            delay(150) // a slider sends many values; only the last one goes out
            h.client.setVolume(level)
        }
    }

    /**
     * + / −: one step of an S1's own level, a relative step otherwise (a Z1ES passes it to
     * the amplifier through Amp Control). Never more than one step per tap.
     */
    fun stepVolume(up: Boolean) {
        val v = _volume.value
        if (v.isAdjustable) {
            setVolume(v.stepped(up))
            return
        }
        launchAction { h -> h.client.stepVolume(up) }
    }

    /** Repeat: off, then all, then one, as on the player's own remote. */
    fun cycleRepeat() {
        val next = when (_playing.value.np.repeat) {
            "all" -> "one"
            "one" -> "off"
            else -> "all"
        }
        optimistic { it.copy(repeat = next) }
        launchAction { h ->
            h.client.setRepeat(next)
            pokeSoon(1000)
        }
    }

    /** Shuffle: off or every track. */
    fun toggleShuffle() {
        val next = if (_playing.value.np.shuffle.isNotEmpty() && _playing.value.np.shuffle != "off") "off" else "track"
        optimistic { it.copy(shuffle = next) }
        launchAction { h ->
            h.client.setShuffle(next)
            pokeSoon(1000)
        }
    }

    fun toggleMute() = launchAction { h ->
        h.client.muteToggle()
        delay(600)
        _volume.value = h.client.volume()
    }

    fun setSleep(seconds: Int?) = launchAction { h ->
        h.client.setSleepTimer(seconds)
        _sleep.value = h.client.sleepTimer()
    }

    fun standby() = launchAction { h ->
        h.client.standby()
        _power.value = "standby"
        pokeSoon(2000)
    }

    fun wake() = launchAction { h ->
        h.client.wake()
        _power.value = "active"
        CoverDownloadWorker.resumeIfPaused(context)
        _sound.value = runCatching { h.client.soundSettings() }.getOrDefault(_sound.value)
        pokeSoon(2000)
    }

    /** Favourite on/off for a library track; updates the now-playing reading when it is the current one. */
    fun setFavorite(trackId: Long, favorite: Boolean) {
        val status = if (favorite) "favorite" else "normal"
        if (_playing.value.np.trackId == trackId) optimistic { it.copy(favoriteType = status) }
        library.markFavorite(trackId, favorite)
        launchAction { h -> h.client.setFavorite(trackId, status) }
    }

    fun toggleCurrentFavorite() {
        val np = _playing.value.np
        val id = np.trackId
        if (id == null) {
            message(R.string.favorite_only_library)
            return
        }
        setFavorite(id, !np.isFavorite)
    }
}
