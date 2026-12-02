package org.haprevival.hapkit

import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.yield
import org.haprevival.hapkit.FakeTransport.Companion.fixture
import kotlin.test.Test
import kotlin.test.assertEquals

class GateTest {
    @Test
    fun `requests never overlap however many callers there are`() = runBlocking {
        val t = FakeTransport(delayMs = 5)
            .onRpc("getPlayingContentInfo", fixture("now_playing_z1es_paused.json"))
            .onGet("/audio/albums", fixture("albums_mock.json"))
        val hap = Hap(HapEndpoint("192.168.1.28"), t)
        (1..20).map { i ->
            async { if (i % 2 == 0) hap.client.nowPlaying() else hap.library.fetch("audio/albums/1") }
        }.awaitAll()
        assertEquals(20, t.requests.size)
        assertEquals(1, t.maxInFlight.get())
    }

    @Test
    fun `a control jumps the queue ahead of images`() = runBlocking {
        val gate = HapGate()
        val order = mutableListOf<String>()
        val hold = CompletableDeferred<Unit>()
        val first = launch { gate.withPermit(Priority.BACKGROUND, "slow") { hold.await(); order += "slow" } }
        yield(); delay(10)
        val jobs = listOf(
            launch { gate.withPermit(Priority.IMAGE, "img1") { order += "img1" } },
            launch { gate.withPermit(Priority.IMAGE, "img2") { order += "img2" } },
        )
        delay(10)
        val control = launch { gate.withPermit(Priority.CONTROL, "pause") { order += "pause" } }
        delay(10)
        hold.complete(Unit)
        (jobs + control + first).forEach { it.join() }
        assertEquals(listOf("slow", "pause", "img1", "img2"), order)
    }

    @Test
    fun `a waiter cancelled before its turn never reaches the player`() = runBlocking {
        val gate = HapGate()
        val hold = CompletableDeferred<Unit>()
        val ran = mutableListOf<String>()
        val first = launch { gate.withPermit(Priority.STATUS) { hold.await(); ran += "first" } }
        delay(10)
        val cancelled = launch { gate.withPermit(Priority.IMAGE) { ran += "cancelled" } }
        val later = launch { gate.withPermit(Priority.IMAGE) { ran += "later" } }
        delay(10)
        cancelled.cancel()
        hold.complete(Unit)
        first.join(); later.join()
        assertEquals(listOf("first", "later"), ran)
        assertEquals(0, gate.queued)
    }
}
