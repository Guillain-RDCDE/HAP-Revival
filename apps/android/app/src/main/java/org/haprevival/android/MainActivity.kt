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

class MainActivity : ComponentActivity() {
    private val permissions = registerForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
        )
        super.onCreate(savedInstanceState)
        askLocalNetwork()
        setContent {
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

    private companion object {
        const val ACCESS_LOCAL_NETWORK = "android.permission.ACCESS_LOCAL_NETWORK"
    }
}
