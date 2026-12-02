package org.haprevival.android.data

import android.Manifest
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.app.NotificationManagerCompat
import androidx.core.content.ContextCompat
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import org.haprevival.hapkit.CoverBatch
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.flow.map
import org.haprevival.android.HapApp
import org.haprevival.android.MainActivity
import org.haprevival.android.R
import org.haprevival.hapkit.LibraryReader

/**
 * Settings › Storage › "Download all now": every cover of the library, strictly one at a
 * time, through the same request line as the rest of the app (a tap still goes first).
 *
 * WorkManager runs it, so it carries on when the app is left; if the system stops it, it
 * picks up where it was (covers already on the phone are never asked for again). A
 * notification says when every cover is ready.
 */
class CoverDownloadWorker(context: Context, params: WorkerParameters) : CoroutineWorker(context, params) {
    override suspend fun doWork(): Result {
        val app = HapApp.instance
        val prefs = app.prefs
        if (!prefs.coverDownloadWanted) return Result.success()
        val host = prefs.host ?: return Result.failure()
        val hap = app.session.hapFor(host, prefs.port)
        val ids = coverIds(app, host)
        if (ids.isEmpty()) return Result.retry()
        val batch = CoverBatch(hap.client)
        // The app's own power reading, while it is on screen and reading this player.
        val standbyHint = { app.session.isForeground && app.session.isStandby && app.session.hap?.endpoint?.host == host }
        val outcome = batch.run(
            ids,
            settled = { app.artwork.isSettled(it, host) },
            fetch = { id ->
                if (isStopped) throw kotlinx.coroutines.CancellationException("stopped")
                // The person is using the app: let their requests through first.
                while (hap.gate.hasWaiters(org.haprevival.hapkit.Priority.IMAGE)) delay(200)
                app.artwork.prefetch(id, hap)
            },
            standbyHint = standbyHint,
            progress = { done, total ->
                if (pause.value.isNotEmpty()) setPause(prefs, "")
                setProgress(workDataOf(KEY_DONE to done, KEY_TOTAL to total))
            },
        )
        return when (outcome) {
            CoverBatch.Outcome.DONE -> {
                prefs.coverDownloadWanted = false
                setPause(prefs, "")
                notifyDone(applicationContext)
                Result.success(workDataOf(KEY_DONE to ids.size, KEY_TOTAL to ids.size))
            }
            // Stop asking at once; WorkManager tries again later with a growing pause, and
            // the app restarts it as soon as it sees the player awake.
            CoverBatch.Outcome.STANDBY -> {
                setPause(prefs, PAUSE_STANDBY)
                Result.retry()
            }
            CoverBatch.Outcome.UNREACHABLE -> {
                setPause(prefs, PAUSE_UNREACHABLE)
                Result.retry()
            }
        }
    }

    /** From the open library, or straight from the copy when the app was not running. */
    private suspend fun coverIds(app: HapApp, host: String): List<String> {
        app.library.coverIdsForDownload().takeIf { it.isNotEmpty() }?.let { return it }
        val file = app.library.databaseFile(host)
        if (!file.isFile) return emptyList()
        return runCatching {
            LibraryReader(AndroidSql.opener.open(file, readOnly = true)).use { r ->
                val withArt = r.albumIdsWithArtwork()
                (r.mostPlayed().map { it.albumId } + r.newlyAdded().map { it.albumId } + r.albums().map { it.id })
                    .filter { it in withArt }.distinct().map { LibraryReader.coverId(it) }
            }
        }.getOrDefault(emptyList())
    }

    companion object {
        private const val WORK = "covers.downloadAll"
        const val KEY_DONE = "done"
        const val KEY_TOTAL = "total"
        private const val CHANNEL = "covers"
        private const val NOTIFICATION_ID = 7

        const val PAUSE_STANDBY = "standby"
        const val PAUSE_UNREACHABLE = "unreachable"

        private val _pause = MutableStateFlow("")

        /** Why the download waits ("" when it does not), for Settings. */
        val pause: StateFlow<String> get() = _pause

        /** At start-up: the reason saved by the last run. */
        fun restore(prefs: Prefs) {
            _pause.value = if (prefs.coverDownloadWanted) prefs.coverDownloadPause else ""
        }

        private fun setPause(prefs: Prefs, why: String) {
            prefs.coverDownloadPause = why
            _pause.value = why
        }

        private fun request() = OneTimeWorkRequestBuilder<CoverDownloadWorker>()
            .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
            .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 2, TimeUnit.MINUTES)
            .build()

        fun start(context: Context) {
            val prefs = HapApp.instance.prefs
            prefs.coverDownloadWanted = true
            setPause(prefs, "")
            WorkManager.getInstance(context).enqueueUniqueWork(WORK, ExistingWorkPolicy.KEEP, request())
        }

        /**
         * The player was seen awake (the app came to the front, or it was switched on): a
         * paused download starts again now instead of waiting for its backoff.
         */
        fun resumeIfPaused(context: Context) {
            val prefs = HapApp.instance.prefs
            if (!prefs.coverDownloadWanted || prefs.coverDownloadPause.isEmpty()) return
            setPause(prefs, "")
            WorkManager.getInstance(context).enqueueUniqueWork(WORK, ExistingWorkPolicy.REPLACE, request())
        }

        /** The person stopped it, or chose another player. */
        fun stop(context: Context) {
            val prefs = HapApp.instance.prefs
            prefs.coverDownloadWanted = false
            setPause(prefs, "")
            WorkManager.getInstance(context).cancelUniqueWork(WORK)
        }

        /** (running, done, total) of the download, for Settings. */
        fun progress(context: Context): Flow<Triple<Boolean, Int, Int>> =
            WorkManager.getInstance(context).getWorkInfosForUniqueWorkFlow(WORK).map { infos ->
                val info = infos.firstOrNull { !it.state.isFinished } ?: infos.firstOrNull()
                val running = info != null && !info.state.isFinished
                val data = if (info?.state == WorkInfo.State.SUCCEEDED) info.outputData else info?.progress
                Triple(running, data?.getInt(KEY_DONE, 0) ?: 0, data?.getInt(KEY_TOTAL, 0) ?: 0)
            }

        private fun notifyDone(context: Context) {
            if (Build.VERSION.SDK_INT >= 33 &&
                ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
            ) {
                return
            }
            val nm = context.getSystemService(NotificationManager::class.java)
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, context.getString(R.string.covers_channel), NotificationManager.IMPORTANCE_DEFAULT),
            )
            val open = PendingIntent.getActivity(
                context, 0, Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                PendingIntent.FLAG_IMMUTABLE,
            )
            val n = NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.ic_stat_hap)
                .setContentTitle(context.getString(R.string.app_name))
                .setContentText(context.getString(R.string.covers_ready))
                .setContentIntent(open)
                .setAutoCancel(true)
                .build()
            runCatching { NotificationManagerCompat.from(context).notify(NOTIFICATION_ID, n) }
        }
    }
}
