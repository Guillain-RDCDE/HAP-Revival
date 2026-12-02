package org.haprevival.hapkit

import java.net.Inet4Address
import java.net.Inet6Address
import java.net.InetAddress

/** Where one player answers. Port 60200 serves JSON-RPC, REST and cover art alike. */
data class HapEndpoint(val host: String, val port: Int = API_PORT) {
    init {
        require(host.isNotBlank()) { "host is required" }
    }

    private val hostPart: String get() = if (host.contains(':') && !host.startsWith("[")) "[$host]" else host

    val base: String get() = "http://$hostPart:$port"

    fun rpcUrl(service: String): String = "$base/sony/$service"

    fun contentDbUrl(path: String): String = "$base$CONTENTDB_BASE/${path.trimStart('/')}"

    fun coverArtUrl(coverId: String): String = "$base/sony/avContent/storage/cover_art/$coverId"

    /**
     * The art URL for anything the player gave us, rebuilt on this endpoint.
     *
     * The same opaque id serves `avContent/storage/cover_art/<id>` (now playing) and
     * `contentdb/v100/audio/albums/images/cover_art/<id>` (catalogue); both answer the
     * same JPEG on a real player. Rebuilding on our own host also fixes a URL that names
     * another interface of the player (wired versus Wi-Fi).
     */
    fun normalizeArtUrl(url: String?): String? {
        val id = coverIdOf(url) ?: return url?.takeIf { it.isNotBlank() }
        return coverArtUrl(id)
    }

    companion object {
        const val API_PORT = 60200
        const val UPNP_PORT = 60100
        const val CONTENTDB_BASE = "/sony/contentdb/v100"

        private val coverIdRegex = Regex("/cover_art/([0-9A-Za-z]+)")

        /** The opaque cover id at the end of a cover_art URL, or null. */
        fun coverIdOf(url: String?): String? =
            url?.let { coverIdRegex.find(it)?.groupValues?.get(1) }

        /**
         * True for an address on the local network: private IPv4 ranges, link-local,
         * loopback, unique-local IPv6, and `.local` names. The app only speaks plain HTTP
         * to these (the player has no TLS), never to the internet.
         */
        fun isLocalHost(host: String): Boolean {
            val h = host.trim().removePrefix("[").removeSuffix("]").lowercase()
            if (h.isEmpty()) return false
            if (h == "localhost" || h.endsWith(".local") || h.endsWith(".lan") || h.endsWith(".home.arpa")) {
                return true
            }
            val literal = parseLiteral(h) ?: return !h.contains('.') // single-label LAN name
            return when (literal) {
                is Inet4Address -> literal.isSiteLocalAddress || literal.isLinkLocalAddress ||
                    literal.isLoopbackAddress || isCgnat(literal)
                is Inet6Address -> literal.isLinkLocalAddress || literal.isLoopbackAddress ||
                    literal.isSiteLocalAddress || (literal.address[0].toInt() and 0xFE) == 0xFC
                else -> false
            }
        }

        private fun isCgnat(a: Inet4Address): Boolean {
            val b = a.address
            return (b[0].toInt() and 0xFF) == 100 && (b[1].toInt() and 0xC0) == 64
        }

        /** Parse an IP literal without ever doing a DNS lookup. */
        private fun parseLiteral(h: String): InetAddress? {
            val v4 = h.split('.')
            if (v4.size == 4 && v4.all { p -> p.toIntOrNull()?.let { it in 0..255 } == true }) {
                return InetAddress.getByAddress(v4.map { it.toInt().toByte() }.toByteArray())
            }
            if (h.contains(':') && h.all { it.isLetterOrDigit() || it == ':' || it == '.' || it == '%' }) {
                return runCatching { InetAddress.getByName(h.substringBefore('%')) }.getOrNull()
            }
            return null
        }
    }
}
