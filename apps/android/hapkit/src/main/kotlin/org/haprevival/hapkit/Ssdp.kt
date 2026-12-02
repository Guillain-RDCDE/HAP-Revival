package org.haprevival.hapkit

/**
 * SSDP pieces of discovery that do not need a socket (docs/03-network-api.md).
 *
 * The player answers an M-SEARCH with a `SERVER: Linux/3.0 UPnP/1.0 Sony-HAP/1.0`
 * banner and `LOCATION: http://<ip>:60100/hap.xml`. It has also been seen ignoring
 * M-SEARCH, so SSDP is one way in among several, never the only one.
 */
object Ssdp {
    const val MULTICAST_ADDRESS = "239.255.255.250"
    const val PORT = 1900

    /** The search the player answers. `ssdp:all`, like tools/discover.py. */
    fun searchMessage(st: String = "ssdp:all", mx: Int = 3): ByteArray = (
        "M-SEARCH * HTTP/1.1\r\n" +
            "HOST: $MULTICAST_ADDRESS:$PORT\r\n" +
            "MAN: \"ssdp:discover\"\r\n" +
            "MX: $mx\r\n" +
            "ST: $st\r\n\r\n"
        ).toByteArray(Charsets.US_ASCII)

    data class Hit(val host: String, val location: String, val server: String, val usn: String)

    /** Lower-cased header map of one SSDP datagram. */
    fun headers(text: String): Map<String, String> = text.lineSequence().mapNotNull { line ->
        val i = line.indexOf(':')
        if (i <= 0) null else line.substring(0, i).trim().lowercase() to line.substring(i + 1).trim()
    }.toMap()

    /** A HAP answer, or null for every other device on the network. */
    fun parse(text: String, fromAddress: String): Hit? {
        if (!text.contains("Sony-HAP", ignoreCase = true)) return null
        val h = headers(text)
        val location = h["location"].orEmpty()
        val host = Regex("^https?://\\[?([^\\]/:]+)\\]?").find(location)?.groupValues?.get(1) ?: fromAddress
        return Hit(host = host.ifEmpty { fromAddress }, location = location, server = h["server"].orEmpty(), usn = h["usn"].orEmpty())
    }
}
