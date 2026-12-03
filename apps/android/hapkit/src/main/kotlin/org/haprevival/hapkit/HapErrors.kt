package org.haprevival.hapkit

import java.io.InterruptedIOException
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketException
import java.net.SocketTimeoutException
import java.net.UnknownHostException

/**
 * What went wrong, in the terms of what the user can do about it. Each kind has one
 * short plain sentence in the app; the technical message stays in the details.
 */
enum class HapErrorKind {
    /** No answer in time, or the player is not on the network: off, asleep, elsewhere. */
    TIMEOUT,

    /** The player's address answered but turned the connection down (still starting up). */
    REFUSED,

    /** The phone itself has no Wi-Fi (or wired) network to reach the player on. */
    NO_WIFI,

    /** Android 17's local-network permission is not granted, so the system blocks the request. */
    LOCAL_NETWORK_DENIED,

    /** The player said no without saying why (`[1, "Any"]`), or is restarting its services. */
    BUSY,

    /** A playlist changed on the player since it was read. */
    STALE_PLAYLIST,

    /** The player has no such thing (an album, a playlist, a host name). */
    NOT_FOUND,

    /** Anything else. */
    UNKNOWN,
}

object HapErrors {
    /**
     * The kind of [error]: the first kind set explicitly on a [HapException] in the cause
     * chain wins; otherwise the deepest recognisable cause (socket error, JSON-RPC error,
     * HTTP status) decides.
     */
    fun kindOf(error: Throwable): HapErrorKind {
        val chain = chainOf(error)
        chain.firstNotNullOfOrNull { (it as? HapException)?.kind }?.let { return it }
        for (e in chain.asReversed()) {
            fromCause(e)?.let { return it }
        }
        return HapErrorKind.UNKNOWN
    }

    /**
     * [kind] corrected with what the phone knows about its own network. A request that
     * timed out or was refused is first of all a phone off Wi-Fi, or a permission the
     * user has not given; only then is it the player.
     *
     * @param onLocalNetwork the phone is on Wi-Fi or Ethernet.
     * @param localNetworkAllowed the local-network permission is granted (always true
     *   before Android 17, which has none).
     */
    fun refine(kind: HapErrorKind, onLocalNetwork: Boolean, localNetworkAllowed: Boolean): HapErrorKind {
        val network = kind == HapErrorKind.TIMEOUT || kind == HapErrorKind.REFUSED ||
            kind == HapErrorKind.NO_WIFI || kind == HapErrorKind.LOCAL_NETWORK_DENIED
        return when {
            !network -> kind
            !localNetworkAllowed -> HapErrorKind.LOCAL_NETWORK_DENIED
            !onLocalNetwork -> HapErrorKind.NO_WIFI
            else -> kind
        }
    }

    /** The technical story, one line per cause, for a "Details" expander or the log. */
    fun details(error: Throwable): String =
        chainOf(error).joinToString("\n") { e ->
            val m = e.message
            if (m.isNullOrBlank()) e.javaClass.simpleName else "${e.javaClass.simpleName}: $m"
        }

    private fun chainOf(error: Throwable): List<Throwable> {
        val out = ArrayList<Throwable>()
        var e: Throwable? = error
        while (e != null && out.none { it === e } && out.size < 10) {
            out.add(e)
            e = e.cause
        }
        return out
    }

    private fun fromCause(e: Throwable): HapErrorKind? {
        val m = e.message.orEmpty()
        return when (e) {
            is SecurityException -> HapErrorKind.LOCAL_NETWORK_DENIED
            is SocketTimeoutException -> HapErrorKind.TIMEOUT
            is UnknownHostException -> HapErrorKind.NOT_FOUND
            is NoRouteToHostException -> HapErrorKind.TIMEOUT
            is ConnectException, is SocketException -> fromSocketMessage(m) ?: if (e is ConnectException) HapErrorKind.REFUSED else null
            is InterruptedIOException -> if (m.contains("timed out", ignoreCase = true) || m.contains("timeout", ignoreCase = true)) HapErrorKind.TIMEOUT else null
            is HapMethodException -> if (e.code == 1) HapErrorKind.BUSY else null
            is HapTransportException -> fromStatus(e.status)
            is HapLibraryException -> fromStatus(e.status)
            else -> null
        }
    }

    /** Android reports the errno in the message: `connect failed: EPERM (Operation not permitted)`. */
    private fun fromSocketMessage(m: String): HapErrorKind? = when {
        "EPERM" in m || m.contains("Operation not permitted", ignoreCase = true) || "EACCES" in m || m.contains("Permission denied", ignoreCase = true) -> HapErrorKind.LOCAL_NETWORK_DENIED
        "ENETUNREACH" in m || m.contains("Network is unreachable", ignoreCase = true) -> HapErrorKind.NO_WIFI
        "EHOSTUNREACH" in m || m.contains("No route to host", ignoreCase = true) || "ETIMEDOUT" in m || m.contains("timed out", ignoreCase = true) -> HapErrorKind.TIMEOUT
        "ECONNREFUSED" in m || m.contains("Connection refused", ignoreCase = true) -> HapErrorKind.REFUSED
        "ECONNRESET" in m || m.contains("Connection reset", ignoreCase = true) || m.contains("Unexpected end of stream", ignoreCase = true) -> HapErrorKind.BUSY
        else -> null
    }

    private fun fromStatus(status: Int?): HapErrorKind? = when (status) {
        null -> null
        404, 410 -> HapErrorKind.NOT_FOUND
        503 -> HapErrorKind.BUSY
        else -> null
    }
}
