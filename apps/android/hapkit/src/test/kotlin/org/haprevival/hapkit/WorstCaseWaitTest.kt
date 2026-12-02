package org.haprevival.hapkit

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import java.util.Collections
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * A tap never waits behind slow work: at most one short request ahead of it.
 *
 * A player with the real one's delays, ten times faster: a 4 MB range of the library file
 * 0.1 s (1 s real), a cover 0.02 s (0.2 s), a cold REST list 3 s (30 s), a control call
 * 5 ms. One request at a time, as the real daemon.
 */
class WorstCaseWaitTest {
    private class TimedPlayer : HttpTransport {
        val log: MutableList<Triple<String, Long, Long>> = Collections.synchronizedList(mutableListOf())
        private val inFlight = AtomicInteger(0)
        val overlaps = AtomicInteger(0)

        override fun execute(request: HttpRequest): HttpResult {
            val path = request.url.substringAfter(":60200")
            val delayMs = when {
                path.contains("hdd_browse") -> 100L
                path.contains("cover_art") -> 20L
                path.contains("/playlists/") -> 3000L
                else -> 5L
            }
            val start = System.nanoTime()
            if (inFlight.incrementAndGet() > 1) overlaps.incrementAndGet()
            Thread.sleep(delayMs)
            inFlight.decrementAndGet()
            log += Triple(path, start, System.nanoTime())
            val body = if (request.method == "POST") """{"id":1,"result":[]}""" else """{"tracks":[],"paging":{"offset":0,"limit":500,"total":0,"next":"","previous":""}}"""
            return HttpResult(200, body.toByteArray())
        }
    }

    @Test
    fun `the worst wait of a tap is one short request`() = runBlocking {
        val player = TimedPlayer()
        val hap = Hap(HapEndpoint("192.0.2.10"), player)
        val gate = hap.gate
        val base = hap.endpoint.base
        suspend fun get(url: String, p: Priority) = gate.withPermit(p) {
            withContext(Dispatchers.IO) { player.execute(HttpRequest("GET", url)) }
        }

        // Background work all at once: the library download in ranges, covers ahead of
        // time, and a slow REST list that waits for a quiet moment.
        val download = launch(Dispatchers.Default) { repeat(40) { get("$base/sony/database/storage/hdd_browse.db?r=$it", Priority.IMAGE) } }
        val covers = launch(Dispatchers.Default) { repeat(400) { get("$base/sony/x/cover_art/A$it", Priority.PREFETCH) } }
        val slowSentAt = AtomicLong(0)
        val slow = launch(Dispatchers.Default) {
            gate.waitUntilIdle(quietMs = 1000, pollMs = 20)
            slowSentAt.set(System.nanoTime())
            hap.library.playlistTracks(Playlist.RECENTLY_PLAYED, priority = Priority.BACKGROUND)
        }

        // A person taps play/pause and next every 150 ms for 3 s.
        delay(30)
        val waits = mutableListOf<Long>()
        repeat(20) { i ->
            val t0 = System.nanoTime()
            withContext(Dispatchers.Default) { if (i % 2 == 0) hap.client.togglePlayback() else hap.client.next() }
            waits += (System.nanoTime() - t0) / 1_000_000
            delay(150)
        }
        val lastTap = System.nanoTime()
        val worst = waits.max()
        val longestShort = player.log.filter { !it.first.contains("/playlists/") }.maxOf { (it.third - it.second) / 1_000_000 }
        println("worst wait of a tap: $worst ms (x10 for the real player); median ${waits.sorted()[waits.size / 2]} ms; longest short request $longestShort ms")
        assertTrue(worst < longestShort * 2 + 50, "worst $worst ms, longest short request $longestShort ms")
        assertTrue(worst < 1000)
        slow.join()
        assertTrue(slowSentAt.get() > lastTap, "the slow list was not sent while the person was tapping")
        assertEquals(0, player.overlaps.get())
        download.cancelAndJoin()
        covers.cancelAndJoin()
    }
}
