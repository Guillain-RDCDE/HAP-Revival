package org.haprevival.android

import android.Manifest
import android.content.pm.PackageManager
import android.graphics.Color
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.launch
import org.haprevival.android.data.Connection
import org.haprevival.android.media.RemoteService
import org.haprevival.android.ui.AppRoot
import org.haprevival.android.ui.theme.HapTheme
import org.haprevival.android.ui.theme.Hap
import org.haprevival.android.ui.theme.ThemeState
import org.haprevival.android.data.Updates
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.runtime.LaunchedEffect

class MainActivity : ComponentActivity() {
    private val permissions = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
        )
        super.onCreate(savedInstanceState)
        askLocalNetwork()
        updates = Updates(this).also { Updates.current = it }
        setContent {
            ThemeState.systemIsDark = isSystemInDarkTheme()
            val light = Hap.isLight
            LaunchedEffect(light) {
                val style = if (light) SystemBarStyle.light(Color.TRANSPARENT, Color.TRANSPARENT) else SystemBarStyle.dark(Color.TRANSPARENT)
                enableEdgeToEdge(statusBarStyle = style, navigationBarStyle = style)
            }
            HapTheme { AppRoot(onFinish = { finish() }) }
        }
        val app = HapApp.instance
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.STARTED) {
                app.session.connection.collect { c ->
                    if (c is Connection.Connected) {
                        askNotifications()
                        RemoteService.start(this@MainActivity)
                    }
                }
            }
        }
    }

    private var updates: Updates? = null

    override fun onResume() {
        super.onResume()
        // Once per launch: a waiting update is offered (one tap), a high-priority one starts.
        if (!checkedUpdates) {
            checkedUpdates = true
            updates?.check(start = true)
        }
    }

    override fun onDestroy() {
        updates?.release()
        if (Updates.current === updates) Updates.current = null
        super.onDestroy()
    }

    /** Ask for notifications for the "every cover is ready" message (Settings › Storage). */
    fun askNotificationsNow() {
        if (Build.VERSION.SDK_INT >= 33 && missing(Manifest.permission.POST_NOTIFICATIONS)) {
            permissions.launch(arrayOf(Manifest.permission.POST_NOTIFICATIONS))
        }
    }

    private fun missing(p: String) = ContextCompat.checkSelfPermission(this, p) != PackageManager.PERMISSION_GRANTED

    /** Android 17 makes reaching devices on the local network a runtime permission. */
    private fun askLocalNetwork() {
        if (Build.VERSION.SDK_INT >= 37 && missing(ACCESS_LOCAL_NETWORK)) {
            permissions.launch(arrayOf(ACCESS_LOCAL_NETWORK))
        }
    }

    private fun askNotifications() {
        val prefs = HapApp.instance.prefs
        if (Build.VERSION.SDK_INT >= 33 && prefs.notificationEnabled && !prefs.askedNotificationPermission &&
            missing(Manifest.permission.POST_NOTIFICATIONS)
        ) {
            prefs.askedNotificationPermission = true
            permissions.launch(arrayOf(Manifest.permission.POST_NOTIFICATIONS))
        }
    }

    companion object {
        private var checkedUpdates = false
        const val ACCESS_LOCAL_NETWORK = "android.permission.ACCESS_LOCAL_NETWORK"
    }
}
