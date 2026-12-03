package org.haprevival.hapkit

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.delay

/**
 * "Download every cover", one at a time, that knows when to stop.
 *
 * Seen 2026-12-02: the owner put the player in standby half-way through and the download
 * went on asking forever. So the run stops at once, without retrying, when:
 *
 * - the player is in standby (asked at the start, every [checkEvery] covers, after any
 *   failure, and whenever [standbyHint] says so — the app's own power reading), or
 * - the player stops answering: [maxFailures] failures in a row.
 *
 * It then answers [Outcome.STANDBY] or [Outcome.UNREACHABLE], and the caller resumes
 * later; covers already stored are never asked for again.
 */
class CoverBatch(
    private val client: HapClient,
    private val checkEvery: Int = 10,
    private val maxFailures: Int = 3,
    private val pauseAfterFailureMs: Long = 1000,
) {
    enum class Outcome { DONE, STANDBY, UNREACHABLE }

    /** How fetching one cover went. */
    enum class Fetch { STORED, MISSING, FAILED }

    /** Ask the player whether it is awake: true / false, or null when it did not answer. */
    suspend fun isAwake(): Boolean? = try {
        client.powerStatus() != "standby"
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        null
    }

    suspend fun run(
        coverIds: List<String>,
        settled: (String) -> Boolean,
        fetch: suspend (String) -> Fetch,
        standbyHint: () -> Boolean = { false },
        progress: suspend (done: Int, total: Int) -> Unit = { _, _ -> },
    ): Outcome {
        var failures = 0
        var sinceCheck = 0
        var done = coverIds.count(settled)
        progress(done, coverIds.size)
        when (isAwake()) {
            false -> return Outcome.STANDBY
            null -> failures++
            true -> Unit
        }
        for (id in coverIds) {
            if (settled(id)) continue
            if (standbyHint()) return Outcome.STANDBY
            if (sinceCheck >= checkEvery) {
                sinceCheck = 0
                when (isAwake()) {
                    false -> return Outcome.STANDBY
                    null -> if (++failures >= maxFailures) return Outcome.UNREACHABLE
                    true -> Unit
                }
            }
            sinceCheck++
            when (fetch(id)) {
                Fetch.STORED, Fetch.MISSING -> {
                    failures = 0
                    done++
                    progress(done, coverIds.size)
                }
                Fetch.FAILED -> {
                    if (++failures >= maxFailures) return Outcome.UNREACHABLE
                    // A failure may mean the player just went to standby: ask before going on.
                    when (isAwake()) {
                        false -> return Outcome.STANDBY
                        null -> if (++failures >= maxFailures) return Outcome.UNREACHABLE
                        true -> Unit
                    }
                    delay(pauseAfterFailureMs)
                }
            }
        }
        return Outcome.DONE
    }
}
