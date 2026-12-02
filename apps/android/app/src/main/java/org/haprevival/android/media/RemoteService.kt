package org.haprevival.android.media

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.os.Build
import android.os.IBinder
import android.support.v4.media.MediaMetadataCompat
import android.support.v4.media.session.MediaSessionCompat
import android.support.v4.media.session.PlaybackStateCompat
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import androidx.media.VolumeProviderCompat
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.launch
import org.haprevival.android.HapApp
import org.haprevival.android.MainActivity
import org.haprevival.android.R
import org.haprevival.android.data.Connection
import org.haprevival.android.data.PlayingSnapshot
import org.haprevival.hapkit.VolumeInfo

/**
 * Keeps the remote alive in the background and puts the player on the lock screen, in
 * the notification shade, on Bluetooth buttons and on the volume keys (for an S1).
 *
 * It plays nothing itself: the music comes out of the HAP. The media session mirrors
 * what the player reports and turns its buttons into calls to the player.
 */
class RemoteService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private lateinit var media: MediaSessionCompat
    private var art: Bitmap? = null
    private var artUrl: String? = null
    private var volumeProvider: VolumeProviderCompat? = null
    private var last: PlayingSnapshot? = null

    private val app get() = HapApp.instance
    private val session get() = app.session

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        createChannel()
        media = MediaSessionCompat(this, "HapRevival").apply {
            setCallback(object : MediaSessionCompat.Callback() {
                override fun onPlay() {
                    session.play()
                }

                override fun onPause() {
                    session.pause()
                }

                override fun onSkipToNext() {
                    session.next()
                }

                override fun onSkipToPrevious() {
                    session.previous()
                }

                override fun onSeekTo(pos: Long) {
                    session.seekTo(pos / 1000.0)
                }
                override fun onStop() {
                    stopSelf()
                }
            })
            setSessionActivity(openApp())
            isActive = true
        }
        session.setServiceActive(true)
        scope.launch {
            combine(session.playing, session.connection, session.volume) { p, c, v -> Triple(p, c, v) }.collect { (p, c, v) ->
                last = p
                updateSession(p, c, v)
                loadArt(p)
                notifyNow()
            }
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // Always go foreground first: Android stops a service that was started for the
        // foreground and does not get there within a few seconds.
        val type = if (Build.VERSION.SDK_INT >= 29) ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK else 0
        runCatching { ServiceCompat.startForeground(this, NOTIFICATION_ID, build(), type) }
        when (intent?.action) {
            ACTION_TOGGLE -> session.togglePlayPause()
            ACTION_NEXT -> session.next()
            ACTION_PREVIOUS -> session.previous()
            ACTION_CLOSE -> {
                ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
                stopSelf()
            }
        }
        return START_NOT_STICKY
    }

    override fun onTaskRemoved(rootIntent: Intent?) {
        if (last?.np?.isPlaying != true) stopSelf()
        super.onTaskRemoved(rootIntent)
    }

    override fun onDestroy() {
        session.setServiceActive(false)
        media.isActive = false
        media.release()
        scope.cancel()
        super.onDestroy()
    }

    private fun updateSession(p: PlayingSnapshot, c: Connection, v: VolumeInfo) {
        val np = p.np
        media.setMetadata(
            MediaMetadataCompat.Builder()
                .putString(MediaMetadataCompat.METADATA_KEY_TITLE, np.title)
                .putString(MediaMetadataCompat.METADATA_KEY_ARTIST, np.artist)
                .putString(MediaMetadataCompat.METADATA_KEY_ALBUM, np.album)
                .putLong(MediaMetadataCompat.METADATA_KEY_DURATION, (np.durationSec * 1000).toLong())
                .apply {
                    if (np.listCount > 1) {
                        putLong(MediaMetadataCompat.METADATA_KEY_TRACK_NUMBER, (np.listIndex + 1L).coerceAtMost(np.listCount.toLong()))
                        putLong(MediaMetadataCompat.METADATA_KEY_NUM_TRACKS, np.listCount.toLong())
                    }
                }
                .apply { if (artUrl == np.coverArtUrl) art?.let { putBitmap(MediaMetadataCompat.METADATA_KEY_ALBUM_ART, it) } }
                .build(),
        )
        val state = when {
            c !is Connection.Connected -> PlaybackStateCompat.STATE_NONE
            np.isPlaying -> PlaybackStateCompat.STATE_PLAYING
            np.hasMedia -> PlaybackStateCompat.STATE_PAUSED
            else -> PlaybackStateCompat.STATE_STOPPED
        }
        media.setPlaybackState(
            PlaybackStateCompat.Builder()
                .setActions(
                    PlaybackStateCompat.ACTION_PLAY or PlaybackStateCompat.ACTION_PAUSE or PlaybackStateCompat.ACTION_PLAY_PAUSE or
                        PlaybackStateCompat.ACTION_SKIP_TO_NEXT or PlaybackStateCompat.ACTION_SKIP_TO_PREVIOUS or
                        PlaybackStateCompat.ACTION_SEEK_TO or PlaybackStateCompat.ACTION_STOP,
                )
                .setState(state, (np.positionSec * 1000).toLong(), if (np.isPlaying) 1f else 0f, p.sampledAt)
                .build(),
        )
        // An S1 has an amplifier: the phone's volume keys then drive the player.
        if (v.hasAmp) {
            val provider = volumeProvider?.takeIf { it.maxVolume == v.max } ?: object : VolumeProviderCompat(VOLUME_CONTROL_ABSOLUTE, v.max, v.volume) {
                override fun onSetVolumeTo(volume: Int) {
                    currentVolume = volume
                    session.setVolume(volume)
                }

                override fun onAdjustVolume(direction: Int) {
                    val next = (currentVolume + direction * session.volume.value.step.coerceAtLeast(1)).coerceIn(0, maxVolume)
                    currentVolume = next
                    session.setVolume(next)
                }
            }.also {
                volumeProvider = it
                media.setPlaybackToRemote(it)
            }
            provider.currentVolume = v.volume
        } else if (volumeProvider != null) {
            volumeProvider = null
            media.setPlaybackToLocal(android.media.AudioManager.STREAM_MUSIC)
        }
    }

    private fun loadArt(p: PlayingSnapshot) {
        val url = p.np.coverArtUrl.takeIf { it.isNotEmpty() } ?: return
        if (url == artUrl) return
        artUrl = url
        art = null
        scope.launch {
            val bmp = app.artwork.load(url, 360)
            if (artUrl == url) {
                art = bmp
                last?.let { updateSession(it, session.connection.value, session.volume.value) }
                notifyNow()
            }
        }
    }

    private fun notifyNow() {
        if (ContextCompat.checkSelfPermission(this, android.Manifest.permission.POST_NOTIFICATIONS) == android.content.pm.PackageManager.PERMISSION_GRANTED || Build.VERSION.SDK_INT < 33) {
            runCatching { NotificationManagerCompat.from(this).notify(NOTIFICATION_ID, build()) }
        }
    }

    private fun openApp(): PendingIntent = PendingIntent.getActivity(
        this, 0, Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    private fun action(action: String, code: Int): PendingIntent = PendingIntent.getService(
        this, code, Intent(this, RemoteService::class.java).setAction(action),
        PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    /** The album, and where the track is in the queue when it holds a list: "Track 3 of 10". */
    private fun subText(np: org.haprevival.hapkit.NowPlaying?): String {
        if (np == null) return ""
        val place = if (np.listCount > 1) getString(R.string.np_track_of, (np.listIndex + 1).coerceAtMost(np.listCount), np.listCount) else null
        return listOfNotNull(place, np.album.takeIf { it.isNotEmpty() }).joinToString(" · ")
    }

    private fun build(): android.app.Notification {
        val np = last?.np
        val playing = np?.isPlaying == true
        return NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_hap)
            .setContentTitle(np?.title?.takeIf { it.isNotEmpty() } ?: getString(R.string.app_name))
            .setContentText(np?.artist.orEmpty())
            .setSubText(subText(np))
            .setLargeIcon(art)
            .setContentIntent(openApp())
            .setDeleteIntent(action(ACTION_CLOSE, 4))
            .setOngoing(playing)
            .setSilent(true)
            .setShowWhen(false)
            .setVisibility(NotificationCompat.VISIBILITY_PUBLIC)
            .setCategory(NotificationCompat.CATEGORY_TRANSPORT)
            .addAction(android.R.drawable.ic_media_previous, getString(R.string.cd_previous), action(ACTION_PREVIOUS, 1))
            .addAction(
                if (playing) android.R.drawable.ic_media_pause else android.R.drawable.ic_media_play,
                getString(if (playing) R.string.cd_pause else R.string.cd_play), action(ACTION_TOGGLE, 2),
            )
            .addAction(android.R.drawable.ic_media_next, getString(R.string.cd_next), action(ACTION_NEXT, 3))
            .setStyle(
                androidx.media.app.NotificationCompat.MediaStyle()
                    .setMediaSession(media.sessionToken)
                    .setShowActionsInCompactView(0, 1, 2),
            )
            .build()
    }

    private fun createChannel() {
        val channel = NotificationChannel(CHANNEL, getString(R.string.notif_channel), NotificationManager.IMPORTANCE_LOW).apply {
            description = getString(R.string.notif_channel_desc)
            setShowBadge(false)
        }
        getSystemService(NotificationManager::class.java).createNotificationChannel(channel)
    }

    companion object {
        private const val CHANNEL = "now_playing"
        private const val NOTIFICATION_ID = 7
        private const val ACTION_TOGGLE = "org.haprevival.android.TOGGLE"
        private const val ACTION_NEXT = "org.haprevival.android.NEXT"
        private const val ACTION_PREVIOUS = "org.haprevival.android.PREVIOUS"
        private const val ACTION_CLOSE = "org.haprevival.android.CLOSE"

        /** Start (or refresh) the notification. Only from the foreground, which Android requires. */
        fun start(context: Context) {
            if (!HapApp.instance.prefs.notificationEnabled) return
            runCatching { ContextCompat.startForegroundService(context, Intent(context, RemoteService::class.java)) }
        }

        fun stop(context: Context) {
            context.stopService(Intent(context, RemoteService::class.java))
        }
    }
}
