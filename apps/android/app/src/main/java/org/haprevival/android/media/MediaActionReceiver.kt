package org.haprevival.android.media

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationManagerCompat
import org.haprevival.android.HapApp

/** The notification's buttons. A broadcast, so they work even when the app is not in front. */
class MediaActionReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val session = HapApp.instance.session
        when (intent.action) {
            RemoteService.ACTION_TOGGLE -> session.togglePlayPause()
            RemoteService.ACTION_NEXT -> session.next()
            RemoteService.ACTION_PREVIOUS -> session.previous()
            RemoteService.ACTION_CLOSE -> {
                NotificationManagerCompat.from(context).cancel(RemoteService.NOTIFICATION_ID)
                RemoteService.stop(context)
            }
        }
    }
}
