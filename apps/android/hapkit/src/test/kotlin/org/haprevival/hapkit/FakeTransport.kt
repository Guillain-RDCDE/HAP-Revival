package org.haprevival.hapkit

import java.io.IOException
import java.util.concurrent.atomic.AtomicInteger

/**
 * A transport that answers from fixtures and records what it was sent.
 *
 * It also measures concurrency: [maxInFlight] must stay at 1 whatever the callers do,
 * because the real player serves one request at a time.
 */
class FakeTransport(private val delayMs: Long = 0) : HttpTransport {
    val requests = mutableListOf<HttpRequest>()
    private val routes = mutableListOf<Pair<(HttpRequest) -> Boolean, (HttpRequest) -> HttpResult>>()
    private val inFlight = AtomicInteger(0)
    val maxInFlight = AtomicInteger(0)

    fun on(match: (HttpRequest) -> Boolean, answer: (HttpRequest) -> HttpResult) = apply { routes += match to answer }

    fun onRpc(method: String, json: String) = on({ it.method == "POST" && it.bodyText.contains("\"method\":\"$method\"") }) { ok(json) }

    fun onGet(pathPart: String, json: String) = on({ it.method == "GET" && it.url.contains(pathPart) }) { ok(json) }

    override fun execute(request: HttpRequest): HttpResult {
        val now = inFlight.incrementAndGet()
        maxInFlight.updateAndGet { maxOf(it, now) }
        try {
            if (delayMs > 0) Thread.sleep(delayMs)
            synchronized(requests) { requests += request }
            val route = routes.lastOrNull { it.first(request) } ?: throw IOException("no route for ${request.method} ${request.url} ${request.bodyText}")
            return route.second(request)
        } finally {
            inFlight.decrementAndGet()
        }
    }

    companion object {
        fun ok(json: String, status: Int = 200) = HttpResult(status, json.toByteArray(Charsets.UTF_8), "application/json")

        fun fixture(name: String): String =
            FakeTransport::class.java.getResource("/fixtures/$name")?.readText(Charsets.UTF_8)
                ?: error("missing fixture $name")
    }
}
