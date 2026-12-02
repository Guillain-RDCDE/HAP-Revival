package org.haprevival.android.data

import android.content.Context
import android.net.ConnectivityManager
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.net.wifi.WifiManager
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.flow.collect
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.Semaphore
import kotlinx.coroutines.sync.withPermit
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.haprevival.hapkit.Hap
import org.haprevival.hapkit.HapEndpoint
import org.haprevival.hapkit.HapException
import org.haprevival.hapkit.Ssdp
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.Socket
import java.net.SocketTimeoutException
import kotlin.coroutines.resume

data class FoundPlayer(val host: String, val port: Int, val model: String, val name: String, val firmware: String)

/**
 * Finding the player, three ways at once, because none is reliable alone:
 *
 * - **SSDP** (multicast M-SEARCH, under a Wi-Fi multicast lock). The player answers
 *   with a `Sony-HAP` banner — but has also been seen ignoring M-SEARCH.
 * - **mDNS/NSD**: the player advertises `_spotify-connect._tcp` on its API port 60200.
 * - **A scan of the local /24** for port 60200, like tools/discover.py.
 *
 * Every candidate is then asked who it is (`getSystemInformation`) before it is shown.
 */
class Discovery(private val context: Context, private val session: PlayerSession) {

    fun discover(windowMs: Long = 9000): Flow<FoundPlayer> = channelFlow {
        val seen = HashSet<String>()
        val verify = Mutex()
        suspend fun candidate(host: String, port: Int = HapEndpoint.API_PORT) {
            val h = host.substringBefore('%')
            synchronized(seen) { if (!seen.add("$h:$port")) return }
            if (!HapEndpoint.isLocalHost(h)) return
            launch {
                // One verification at a time: two could reach the same player at once.
                val info = verify.withPermitOrLock {
                    withTimeoutOrNull(8000) {
                        try {
                            session.hapFor(h, port).identify()
                        } catch (e: HapException) {
                            null
                        }
                    }
                }
                if (info != null && Hap.looksLikeHap(info)) send(FoundPlayer(h, port, info.model, info.name, info.version))
            }
        }
        // In the Android emulator the computer it runs on — where tools/mock_hap.py
        // listens — is always 10.0.2.2, outside the emulated Wi-Fi's subnet.
        if (android.os.Build.HARDWARE == "ranchu" || android.os.Build.HARDWARE == "goldfish") candidate("10.0.2.2")
        val jobs = listOf(
            launch { ssdp { candidate(it) } },
            launch { nsd(windowMs) { host, port -> if (port == HapEndpoint.API_PORT) candidate(host, port) } },
            launch { scan { candidate(it) } },
        )
        delay(windowMs)
        jobs.forEach { it.cancel() }
    }

    private suspend fun <T> Mutex.withPermitOrLock(block: suspend () -> T): T {
        lock()
        try {
            return block()
        } finally {
            unlock()
        }
    }

    // ------------------------------------------------------------------ SSDP

    private suspend fun ssdp(found: suspend (String) -> Unit) {
        val wifi = context.applicationContext.getSystemService(Context.WIFI_SERVICE) as? WifiManager
        val lock = wifi?.createMulticastLock("hap-ssdp")?.apply { setReferenceCounted(false) }
        try {
            lock?.acquire()
            withContext(Dispatchers.IO) {
                DatagramSocket(null).use { socket ->
                    socket.reuseAddress = true
                    socket.bind(InetSocketAddress(0))
                    socket.soTimeout = 400
                    val target = InetSocketAddress(InetAddress.getByName(Ssdp.MULTICAST_ADDRESS), Ssdp.PORT)
                    val msg = Ssdp.searchMessage()
                    repeat(2) { runCatching { socket.send(DatagramPacket(msg, msg.size, target)) } }
                    val buf = ByteArray(2048)
                    val end = System.currentTimeMillis() + 5000
                    while (System.currentTimeMillis() < end) {
                        val packet = DatagramPacket(buf, buf.size)
                        try {
                            socket.receive(packet)
                        } catch (e: SocketTimeoutException) {
                            continue
                        }
                        val text = String(packet.data, 0, packet.length, Charsets.US_ASCII)
                        val hit = Ssdp.parse(text, packet.address.hostAddress.orEmpty()) ?: continue
                        found(hit.host)
                    }
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            // No multicast on this network: the other two ways still run.
        } finally {
            runCatching { lock?.release() }
        }
    }

    // ------------------------------------------------------------------ NSD

    private suspend fun nsd(windowMs: Long, found: suspend (String, Int) -> Unit) {
        val nsd = context.getSystemService(Context.NSD_SERVICE) as? NsdManager ?: return
        val resolveLock = Mutex()
        callbackFlow {
            val listener = object : NsdManager.DiscoveryListener {
                override fun onStartDiscoveryFailed(serviceType: String?, errorCode: Int) {
                    close()
                }

                override fun onStopDiscoveryFailed(serviceType: String?, errorCode: Int) = Unit
                override fun onDiscoveryStarted(serviceType: String?) = Unit
                override fun onDiscoveryStopped(serviceType: String?) = Unit
                override fun onServiceLost(serviceInfo: NsdServiceInfo?) = Unit
                override fun onServiceFound(serviceInfo: NsdServiceInfo) {
                    trySend(serviceInfo)
                }
            }
            runCatching { nsd.discoverServices("_spotify-connect._tcp", NsdManager.PROTOCOL_DNS_SD, listener) }
            awaitClose { runCatching { nsd.stopServiceDiscovery(listener) } }
        }.let { flow ->
            withTimeoutOrNull(windowMs) {
                flow.collect { info ->
                    // Older Androids resolve one service at a time.
                    resolveLock.lock()
                    try {
                        val resolved = resolve(nsd, info)
                        val addr = resolved?.let { hostOf(it) }
                        if (addr != null) found(addr, resolved.port)
                    } finally {
                        resolveLock.unlock()
                    }
                }
            }
        }
    }

    @Suppress("DEPRECATION")
    private suspend fun resolve(nsd: NsdManager, info: NsdServiceInfo): NsdServiceInfo? = withTimeoutOrNull(4000) {
        kotlinx.coroutines.suspendCancellableCoroutine { cont ->
            runCatching {
                nsd.resolveService(info, object : NsdManager.ResolveListener {
                    override fun onResolveFailed(serviceInfo: NsdServiceInfo?, errorCode: Int) {
                        if (cont.isActive) cont.resume(null)
                    }

                    override fun onServiceResolved(serviceInfo: NsdServiceInfo) {
                        if (cont.isActive) cont.resume(serviceInfo)
                    }
                })
            }.onFailure { if (cont.isActive) cont.resume(null) }
        }
    }

    @Suppress("DEPRECATION")
    private fun hostOf(info: NsdServiceInfo): String? {
        val addresses = if (android.os.Build.VERSION.SDK_INT >= 34) info.hostAddresses else listOfNotNull(info.host)
        return (addresses.firstOrNull { it is Inet4Address } ?: addresses.firstOrNull())?.hostAddress
    }

    // ------------------------------------------------------------------ subnet scan

    private suspend fun scan(found: suspend (String) -> Unit) = coroutineScope {
        val own = localIpv4() ?: return@coroutineScope
        val prefix = own.address.let { "${it[0].toInt() and 0xFF}.${it[1].toInt() and 0xFF}.${it[2].toInt() and 0xFF}." }
        val ownLast = own.address[3].toInt() and 0xFF
        val limit = Semaphore(48)
        val order = (1..254).filter { it != ownLast }
        for (last in order) {
            launch(Dispatchers.IO) {
                limit.withPermit {
                    val host = "$prefix$last"
                    val open = runCatching {
                        Socket().use { s -> s.connect(InetSocketAddress(host, HapEndpoint.API_PORT), 350) }
                    }.isSuccess
                    if (open) found(host)
                }
            }
        }
    }

    private fun localIpv4(): Inet4Address? {
        val cm = context.getSystemService(Context.CONNECTIVITY_SERVICE) as? ConnectivityManager ?: return null
        val props = cm.getLinkProperties(cm.activeNetwork) ?: return null
        return props.linkAddresses.map { it.address }.firstOrNull { it is Inet4Address && !it.isLoopbackAddress } as? Inet4Address
    }
}
