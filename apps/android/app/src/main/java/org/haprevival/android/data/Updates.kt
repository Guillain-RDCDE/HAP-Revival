package org.haprevival.android.data

import android.app.Activity
import androidx.activity.ComponentActivity
import androidx.activity.result.ActivityResultLauncher
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import com.google.android.play.core.appupdate.AppUpdateInfo
import com.google.android.play.core.appupdate.AppUpdateManager
import com.google.android.play.core.appupdate.AppUpdateManagerFactory
import com.google.android.play.core.appupdate.AppUpdateOptions
import com.google.android.play.core.install.InstallStateUpdatedListener
import com.google.android.play.core.install.model.AppUpdateType
import com.google.android.play.core.install.model.InstallStatus
import com.google.android.play.core.install.model.UpdateAvailability
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Google Play's in-app updates: one tap, and the app updates and restarts.
 *
 * A normal update is *flexible*: Play's own sheet asks once, the download runs while the
 * app is used, and the app restarts by itself to install it. An update published with a
 * high priority (4 or 5, set in the Play Developer API) is *immediate*: Play's full-screen
 * flow. An app not installed from Google Play gets no answer: Settings says so.
 */
class Updates(activity: ComponentActivity) {
    enum class State { IDLE, CHECKING, NONE, AVAILABLE, DOWNLOADING, READY, UNAVAILABLE }

    private val manager: AppUpdateManager = AppUpdateManagerFactory.create(activity)
    private val _state = MutableStateFlow(State.IDLE)
    val state: StateFlow<State> = _state.asStateFlow()
    private var info: AppUpdateInfo? = null

    private val launcher: ActivityResultLauncher<IntentSenderRequest> =
        activity.registerForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { result ->
            if (result.resultCode != Activity.RESULT_OK && _state.value == State.AVAILABLE) _state.value = State.AVAILABLE
        }

    private val listener = InstallStateUpdatedListener { s ->
        when (s.installStatus()) {
            InstallStatus.DOWNLOADING, InstallStatus.PENDING -> _state.value = State.DOWNLOADING
            // Downloaded: install and restart at once, so one tap was all it took.
            InstallStatus.DOWNLOADED -> {
                _state.value = State.READY
                manager.completeUpdate()
            }
            InstallStatus.FAILED, InstallStatus.CANCELED -> _state.value = State.AVAILABLE
            else -> Unit
        }
    }

    init {
        manager.registerListener(listener)
    }

    fun release() = manager.unregisterListener(listener)

    /** Ask Play; with [start], go straight into the update when there is one. */
    fun check(start: Boolean) {
        _state.value = State.CHECKING
        manager.appUpdateInfo.addOnSuccessListener { i ->
            info = i
            when {
                i.installStatus() == InstallStatus.DOWNLOADED -> {
                    _state.value = State.READY
                    manager.completeUpdate()
                }
                i.updateAvailability() == UpdateAvailability.DEVELOPER_TRIGGERED_UPDATE_IN_PROGRESS -> startUpdate(AppUpdateType.IMMEDIATE)
                i.updateAvailability() == UpdateAvailability.UPDATE_AVAILABLE -> {
                    _state.value = State.AVAILABLE
                    val type = if (i.updatePriority() >= 4 && i.isUpdateTypeAllowed(AppUpdateType.IMMEDIATE)) AppUpdateType.IMMEDIATE else AppUpdateType.FLEXIBLE
                    if (start || type == AppUpdateType.IMMEDIATE) startUpdate(type)
                }
                else -> _state.value = State.NONE
            }
        }.addOnFailureListener { _state.value = State.UNAVAILABLE }
    }

    private fun startUpdate(type: Int) {
        val i = info ?: return
        if (!i.isUpdateTypeAllowed(type)) return
        runCatching { manager.startUpdateFlowForResult(i, launcher, AppUpdateOptions.newBuilder(type).build()) }
    }

    companion object {
        /** The activity's instance, for Settings. */
        @Volatile
        var current: Updates? = null
    }
}
