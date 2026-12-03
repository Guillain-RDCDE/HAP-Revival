package org.haprevival.android.data

import android.content.Context
import android.content.pm.PackageManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Build
import android.util.Log
import androidx.annotation.StringRes
import androidx.core.content.ContextCompat
import org.haprevival.android.MainActivity
import org.haprevival.android.R
import org.haprevival.hapkit.HapErrorKind
import org.haprevival.hapkit.HapErrors

/**
 * An error as the user sees it: one short plain sentence ([res] with [args]), and the
 * technical [details] kept apart for a "Details" expander and the log.
 */
data class PlainError(
    @param:StringRes val res: Int,
    val details: String? = null,
    val args: List<Any> = emptyList(),
)

object PlainErrors {
    private const val TAG = "HapRevival"

    /** The sentence for each kind. */
    @StringRes
    fun sentence(kind: HapErrorKind): Int = when (kind) {
        HapErrorKind.TIMEOUT -> R.string.error_timeout
        HapErrorKind.REFUSED -> R.string.error_refused
        HapErrorKind.NO_WIFI -> R.string.error_no_wifi
        HapErrorKind.LOCAL_NETWORK_DENIED -> R.string.error_local_network
        HapErrorKind.BUSY -> R.string.error_busy
        HapErrorKind.STALE_PLAYLIST -> R.string.error_stale_playlist
        HapErrorKind.NOT_FOUND -> R.string.error_not_found
        HapErrorKind.UNKNOWN -> R.string.error_unknown
    }

    /** What went wrong, corrected with what the phone knows about its own network. */
    fun kindOf(context: Context, error: Throwable): HapErrorKind =
        HapErrors.refine(HapErrors.kindOf(error), onLocalNetwork(context), localNetworkAllowed(context))

    /** [error] as a plain sentence; the technical story goes to the log as well. */
    fun of(context: Context, error: Throwable): PlainError {
        val details = HapErrors.details(error)
        Log.w(TAG, details)
        return PlainError(sentence(kindOf(context, error)), details)
    }

    private fun localNetworkAllowed(context: Context): Boolean =
        Build.VERSION.SDK_INT < 37 ||
            ContextCompat.checkSelfPermission(context, MainActivity.ACCESS_LOCAL_NETWORK) == PackageManager.PERMISSION_GRANTED

    /** Wi-Fi or Ethernet (or a VPN over them); false only when the phone clearly has neither. */
    private fun onLocalNetwork(context: Context): Boolean {
        val cm = context.getSystemService(ConnectivityManager::class.java) ?: return true
        val caps = runCatching { cm.getNetworkCapabilities(cm.activeNetwork) }.getOrNull() ?: return false
        return caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) ||
            caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) ||
            caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN) ||
            !caps.hasTransport(NetworkCapabilities.TRANSPORT_CELLULAR)
    }
}
