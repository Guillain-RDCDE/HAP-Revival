package org.haprevival.hapkit

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import org.junit.Assume.assumeTrue
import java.io.File
import java.io.IOException
import java.net.ServerSocket
import java.net.Socket
import java.util.concurrent.atomic.AtomicInteger
import kotlin.test.AfterTest
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/**
 * "Download all" against tools/mock_hap.py: standby half-way pauses it and nothing more is
 * asked; waking resumes it; a player that goes away pauses it after a few errors.
 */
class CoverBatchTest {
    private var mock: Process? = null

    @AfterTest
    fun stop() {
        mock?.destroyForcibly()
    }

    private fun startMock(): Int {
        val root = System.getProperty("hap.repoRoot")?.let(::File)
        val script = root?.let { File(it, "tools/mock_hap.py") }
        assumeTrue("tools/mock_hap.py is needed", script?.isFile == true)
        val port = ServerSocket(0).use { it.localPort }
        val p = runCatching {
            ProcessBuilder("python3", script!!.path, "--port", port.toString())
                .directory(script.parentFile).redirectErrorStream(true).redirectOutput(ProcessBuilder.Redirect.DISCARD).start()
        }.getOrNull()
        assumeTrue("python3 is needed", p != null)
        mock = p
        val deadline = System.currentTimeMillis() + 15_000
        while (System.currentTimeMillis() < deadline) {
            if (runCatching { Socket("127.0.0.1", port).close() }.isSuccess) return port
            Thread.sleep(100)
        }
        assumeTrue("the mock did not start", false)
        return 0
    }

    private class Run(port: Int) {
        val covers = AtomicInteger(0)
        val transport = UrlConnectionTransport()
        val hap = Hap(HapEndpoint("127.0.0.1", port), HttpTransport { r ->
            if (r.url.contains("/cover_art/")) covers.incrementAndGet()
            transport.execute(r)
        })
        val stored = HashSet<String>()
        val ids = (1..30).map { "A%07X".format(it) }

        suspend fun fetch(id: String): CoverBatch.Fetch = try {
            val reply = hap.gate.withPermit(Priority.PREFETCH) {
                withContext(Dispatchers.IO) { hap.transport.execute(HttpRequest("GET", hap.endpoint.coverArtUrl(id), timeoutMs = 3000)) }
            }
            if (reply.status == 200) {
                stored += id
                CoverBatch.Fetch.STORED
            } else {
                CoverBatch.Fetch.FAILED
            }
        } catch (e: IOException) {
            CoverBatch.Fetch.FAILED
        }
    }

    @Test
    fun `standby half-way pauses the download, and waking resumes it`() = runBlocking {
        val r = Run(startMock())
        r.hap.client.wake()
        val batch = CoverBatch(r.hap.client, checkEvery = 5, pauseAfterFailureMs = 10)
        var standbyAt = -1
        val outcome = batch.run(r.ids, { it in r.stored }, { id ->
            if (r.stored.size == 8 && standbyAt < 0) {
                r.hap.client.standby() // the owner switches the player off
                standbyAt = r.covers.get()
            }
            r.fetch(id)
        })
        assertEquals(CoverBatch.Outcome.STANDBY, outcome)
        val afterStandby = r.covers.get() - standbyAt
        assertTrue(afterStandby <= 5, "$afterStandby covers asked after standby")
        val paused = r.covers.get()
        Thread.sleep(300)
        assertEquals(paused, r.covers.get(), "nothing is asked once paused")
        // The app's own power reading stops it before any request.
        assertEquals(CoverBatch.Outcome.STANDBY, batch.run(r.ids, { it in r.stored }, r::fetch, standbyHint = { true }))
        assertEquals(paused, r.covers.get())
        // Awake again: it resumes where it stopped and finishes.
        r.hap.client.wake()
        assertEquals(CoverBatch.Outcome.DONE, batch.run(r.ids, { it in r.stored }, r::fetch))
        assertEquals(r.ids.toSet(), r.stored)
        assertEquals(r.ids.size, r.covers.get(), "each cover asked for exactly once")
    }

    @Test
    fun `a player that stops answering pauses the download after a few errors`() = runBlocking {
        val r = Run(startMock())
        val batch = CoverBatch(r.hap.client, checkEvery = 5, maxFailures = 3, pauseAfterFailureMs = 10)
        var attemptsAfterLoss = 0
        val outcome = batch.run(r.ids, { it in r.stored }, { id ->
            if (r.stored.size == 6 && mock?.isAlive == true) {
                mock?.destroyForcibly()?.waitFor() // the player drops off the network
            }
            if (mock?.isAlive != true) attemptsAfterLoss++
            r.fetch(id)
        })
        assertEquals(CoverBatch.Outcome.UNREACHABLE, outcome)
        assertTrue(attemptsAfterLoss <= 3, "$attemptsAfterLoss covers tried after the player went away")
        assertEquals(6, r.stored.size)
    }
}
