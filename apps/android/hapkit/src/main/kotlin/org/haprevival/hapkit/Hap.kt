package org.haprevival.hapkit

/**
 * One player: its JSON-RPC client, its library and its playlist writer, all sharing
 * one [HapGate] so that nothing ever reaches the player concurrently.
 */
class Hap(
    val endpoint: HapEndpoint,
    transport: HttpTransport = UrlConnectionTransport(),
    val gate: HapGate = HapGate(),
    clientId: String = HapClient.DEFAULT_CLIENT_ID,
) {
    val client = HapClient(endpoint, transport, gate, clientId)
    val library = HapLibrary(endpoint, transport, gate)
    val playlists = PlaylistWriter(client, library)

    /** Read the player's identity, or throw. The cheapest call that proves it is a HAP. */
    suspend fun identify(): SystemInfo = client.systemInfo()

    companion object {
        fun looksLikeHap(info: SystemInfo): Boolean =
            info.model.startsWith("HAP", ignoreCase = true) || info.product.startsWith("HA", ignoreCase = true)
    }
}
