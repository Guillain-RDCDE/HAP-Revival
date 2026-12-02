package org.haprevival.hapkit

import kotlinx.coroutines.runBlocking
import org.haprevival.hapkit.HapErrorKind.BUSY
import org.haprevival.hapkit.HapErrorKind.LOCAL_NETWORK_DENIED
import org.haprevival.hapkit.HapErrorKind.NOT_FOUND
import org.haprevival.hapkit.HapErrorKind.NO_WIFI
import org.haprevival.hapkit.HapErrorKind.REFUSED
import org.haprevival.hapkit.HapErrorKind.STALE_PLAYLIST
import org.haprevival.hapkit.HapErrorKind.TIMEOUT
import org.haprevival.hapkit.HapErrorKind.UNKNOWN
import java.io.IOException
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFailsWith
import kotlin.test.assertTrue

class HapErrorsTest {
    private val url = "http://192.168.1.28:60200/sony/avContent"

    /** As HapClient wraps a socket failure. */
    private fun transport(cause: Throwable) = HapTransportException("${cause.message} on $url", cause)

    @Test
    fun `socket failures as Android words them`() {
        val cases = mapOf(
            SocketTimeoutException("failed to connect to /192.168.1.28 (port 60200) from /192.168.1.20 (port 41234) after 10000ms") to TIMEOUT,
            SocketTimeoutException("Read timed out") to TIMEOUT,
            ConnectException("failed to connect to /192.168.1.28 (port 60200) after 10000ms: isConnected failed: ECONNREFUSED (Connection refused)") to REFUSED,
            ConnectException("Connection refused") to REFUSED,
            ConnectException("failed to connect to /192.168.1.28 (port 60200) after 10000ms: connect failed: ENETUNREACH (Network is unreachable)") to NO_WIFI,
            ConnectException("failed to connect to /192.168.1.28 (port 60200) after 10000ms: isConnected failed: EHOSTUNREACH (No route to host)") to TIMEOUT,
            NoRouteToHostException("No route to host") to TIMEOUT,
            SocketException("socket failed: EPERM (Operation not permitted)") to LOCAL_NETWORK_DENIED,
            ConnectException("failed to connect to /192.168.1.28 (port 60200): connect failed: EPERM (Operation not permitted)") to LOCAL_NETWORK_DENIED,
            SocketException("Connection reset") to BUSY,
            UnknownHostException("Unable to resolve host \"hap.local\": No address associated with hostname") to NOT_FOUND,
            IOException("unexpected") to UNKNOWN,
        )
        for ((cause, kind) in cases) {
            assertEquals(kind, HapErrors.kindOf(transport(cause)), cause.message)
            assertEquals(kind, HapErrors.kindOf(HapLibraryException("x", cause)), "library: ${cause.message}")
        }
    }

    @Test
    fun `a security exception is the local network permission`() {
        assertEquals(LOCAL_NETWORK_DENIED, HapErrors.kindOf(transport(SecurityException("Permission denied (missing ACCESS_LOCAL_NETWORK permission?)"))))
    }

    @Test
    fun `the player's own refusals`() {
        assertEquals(BUSY, HapErrors.kindOf(HapMethodException(1, "Any", "pausePlayingContent", "1.0")))
        assertEquals(UNKNOWN, HapErrors.kindOf(HapMethodException(12, "No Such Method", "getFoo", "1.0")))
        assertEquals(STALE_PLAYLIST, HapErrors.kindOf(HapPlaylistChangedException("version 3 is out of date", HapMethodException(1, "Any", "updatePlaylist", "1.0"))))
        assertEquals(NOT_FOUND, HapErrors.kindOf(HapLibraryException("HTTP 404 on x", status = 404)))
        assertEquals(BUSY, HapErrors.kindOf(HapTransportException("HTTP 503 on x", status = 503)))
        assertEquals(UNKNOWN, HapErrors.kindOf(HapTransportException("HTTP 500 on x", status = 500)))
        assertEquals(TIMEOUT, HapErrors.kindOf(HapNotConnectedException()))
        assertEquals(UNKNOWN, HapErrors.kindOf(IllegalStateException("boom")))
    }

    @Test
    fun `a wrapper takes the kind of what it wraps unless it says otherwise`() {
        val twice = HapPlaylistException("refused twice", HapMethodException(1, "Any", "updatePlaylist", "1.0"))
        assertEquals(BUSY, HapErrors.kindOf(twice))
        val gone = HapPlaylistException("no playlist 7 on the player", transport(SocketTimeoutException("Read timed out")), kind = NOT_FOUND)
        assertEquals(NOT_FOUND, HapErrors.kindOf(gone))
    }

    @Test
    fun `the phone's own network comes first`() {
        assertEquals(NO_WIFI, HapErrors.refine(TIMEOUT, onLocalNetwork = false, localNetworkAllowed = true))
        assertEquals(LOCAL_NETWORK_DENIED, HapErrors.refine(TIMEOUT, onLocalNetwork = true, localNetworkAllowed = false))
        assertEquals(LOCAL_NETWORK_DENIED, HapErrors.refine(REFUSED, onLocalNetwork = false, localNetworkAllowed = false))
        assertEquals(TIMEOUT, HapErrors.refine(TIMEOUT, onLocalNetwork = true, localNetworkAllowed = true))
        assertEquals(NO_WIFI, HapErrors.refine(NO_WIFI, onLocalNetwork = true, localNetworkAllowed = true))
        // What is about the player itself is not second-guessed.
        assertEquals(BUSY, HapErrors.refine(BUSY, onLocalNetwork = false, localNetworkAllowed = false))
        assertEquals(STALE_PLAYLIST, HapErrors.refine(STALE_PLAYLIST, onLocalNetwork = false, localNetworkAllowed = true))
    }

    @Test
    fun `details keep the technical story, one cause per line`() {
        val d = HapErrors.details(transport(ConnectException("Connection refused")))
        val lines = d.lines()
        assertEquals(2, lines.size)
        assertTrue(lines[0].startsWith("HapTransportException: Connection refused on http://"))
        assertEquals("ConnectException: Connection refused", lines[1])
    }

    @Test
    fun `an unreachable player through the client is a timeout or a refusal`() = runBlocking {
        val refused = Hap(HapEndpoint("192.168.1.28"), HttpTransport { throw ConnectException("Connection refused") })
        val e = assertFailsWith<HapTransportException> { refused.client.powerStatus() }
        assertEquals(REFUSED, HapErrors.kindOf(e))
        val silent = Hap(HapEndpoint("192.168.1.28"), HttpTransport { throw SocketTimeoutException("Read timed out") })
        val l = assertFailsWith<HapLibraryException> { silent.library.fetch("audio/albums/1") }
        assertEquals(TIMEOUT, HapErrors.kindOf(l))
        val missing = Hap(HapEndpoint("192.168.1.28"), HttpTransport { HttpResult(404, "{}".toByteArray()) })
        assertEquals(NOT_FOUND, HapErrors.kindOf(assertFailsWith<HapLibraryException> { missing.library.fetch("audio/albums/999") }))
    }
}
