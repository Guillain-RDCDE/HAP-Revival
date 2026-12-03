package org.haprevival.hapkit

import java.io.IOException
import java.net.HttpURLConnection
import java.net.URI

/** One HTTP exchange, as data, so tests can record and replay it. */
data class HttpRequest(
    val method: String,
    val url: String,
    val headers: Map<String, String> = emptyMap(),
    val body: ByteArray? = null,
    val timeoutMs: Int = 20_000,
) {
    val bodyText: String get() = body?.toString(Charsets.UTF_8).orEmpty()

    override fun equals(other: Any?): Boolean =
        other is HttpRequest && method == other.method && url == other.url &&
            headers == other.headers && bodyText == other.bodyText && timeoutMs == other.timeoutMs

    override fun hashCode(): Int = listOf(method, url, headers, bodyText, timeoutMs).hashCode()
}

data class HttpResult(
    val status: Int,
    val body: ByteArray,
    val contentType: String? = null,
    /** Response headers, names in lower case. Transports that do not know them give none. */
    val headers: Map<String, String> = emptyMap(),
) {
    val text: String get() = HapText.decode(body)

    /** Case-insensitive header lookup. */
    fun header(name: String): String? = headers[name.lowercase()]

    override fun equals(other: Any?): Boolean =
        other is HttpResult && status == other.status && body.contentEquals(other.body) &&
            contentType == other.contentType

    override fun hashCode(): Int = 31 * status + body.contentHashCode()
}

/**
 * Blocking HTTP. Implementations throw [IOException] when the request does not complete;
 * an HTTP error status is a normal [HttpResult].
 *
 * Callers never use this directly against the player: they go through [HapGate], which
 * is what keeps requests sequential.
 */
fun interface HttpTransport {
    @Throws(IOException::class)
    fun execute(request: HttpRequest): HttpResult
}

/**
 * [HttpTransport] on `HttpURLConnection`, with the habits the player needs.
 *
 * - Never `Expect: 100-continue` (the player answers 417; docs/16-gotchas.md §2).
 *   HttpURLConnection does not send it unless asked.
 * - `Connection: close` and `Accept-Encoding: identity`, as Python's urllib sends —
 *   the request shape every tool in this repository was validated with.
 * - No redirects, no caches.
 */
class UrlConnectionTransport(
    private val userAgent: String = "HAP-Revival-Android",
) : HttpTransport {
    override fun execute(request: HttpRequest): HttpResult {
        val url = URI(request.url).toURL()
        if (url.protocol != "http" && url.protocol != "https") {
            throw IOException("refusing a non-http URL: ${request.url}")
        }
        val conn = url.openConnection() as HttpURLConnection
        try {
            conn.requestMethod = request.method
            conn.instanceFollowRedirects = false
            conn.useCaches = false
            conn.connectTimeout = minOf(request.timeoutMs, 10_000)
            conn.readTimeout = request.timeoutMs
            conn.setRequestProperty("Connection", "close")
            conn.setRequestProperty("Accept-Encoding", "identity")
            conn.setRequestProperty("User-Agent", userAgent)
            request.headers.forEach { (k, v) -> conn.setRequestProperty(k, v) }
            val body = request.body
            if (body != null) {
                conn.doOutput = true
                conn.setFixedLengthStreamingMode(body.size)
                conn.outputStream.use { it.write(body) }
            }
            val status = conn.responseCode
            val stream = if (status >= 400) conn.errorStream else conn.inputStream
            val bytes = stream?.use { it.readBytes() } ?: ByteArray(0)
            val headers = conn.headerFields.orEmpty().entries
                .filter { it.key != null && !it.value.isNullOrEmpty() }
                .associate { it.key.lowercase() to it.value.last() }
            return HttpResult(status, bytes, conn.contentType, headers)
        } finally {
            conn.disconnect()
        }
    }
}
