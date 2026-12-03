package org.haprevival.hapkit

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.PriorityQueue

/** Who is waiting for the player, most urgent first. */
enum class Priority {
    /** A button the user just pressed. */
    CONTROL,

    /** Now-playing and settings polls, the database checks. */
    STATUS,

    /** A screen the user opened (drill-down listings). */
    BROWSE,

    /** Covers on screen and the library download's byte ranges: short requests, first come first served. */
    IMAGE,

    /** Slow catalogue listings (sent only after a quiet spell, see [HapGate.waitUntilIdle]). */
    BACKGROUND,

    /** Every cover of the library, ahead of time. */
    PREFETCH,
}

/**
 * One request at a time to one player — never two (docs/16-gotchas.md §3).
 *
 * The player's daemon serves a single request at a time; while a slow catalogue
 * listing is pending, every other endpoint times out, including ones that answered
 * a second earlier. So everything that reaches the player — JSON-RPC, REST, cover
 * art and the library database — passes through one gate.
 *
 * The rules that keep a tap from ever waiting long:
 *
 * - Waiters are served by [Priority], then in arrival order: a pause pressed while
 *   twenty covers are queued goes next instead of last.
 * - A request already sent is never interrupted, so background work is cut into
 *   short requests (the library file comes in 4 MB byte ranges, a second each).
 * - A request that can take tens of seconds (a cold REST list) first calls
 *   [waitUntilIdle]: it is only sent after [IDLE_MS] without a tap.
 *
 * So a tap waits for at most one short request. A waiter cancelled before its turn
 * leaves without touching the player; the permit is only released once the request
 * in flight has answered.
 */
class HapGate(private val nanoTime: () -> Long = System::nanoTime) {
    private class Waiter(val priority: Int, val seq: Long, val label: String) {
        val granted = CompletableDeferred<Unit>()
    }

    private val lock = Any()
    private var busy = false
    private var seq = 0L
    private val waiters = PriorityQueue<Waiter>(compareBy<Waiter>({ it.priority }, { it.seq }))

    /** The last time a person acted. Starts at creation: right after launch is when people tap. */
    @Volatile
    private var lastUserActivity = nanoTime()

    private val _active = MutableStateFlow<Activity?>(null)

    /** What is with the player right now, for a "the player is busy" hint. */
    val active: StateFlow<Activity?> = _active.asStateFlow()

    data class Activity(val priority: Priority, val label: String, val sinceNanos: Long)

    /** Number of requests waiting their turn (not counting the one in flight). */
    val queued: Int get() = synchronized(lock) { waiters.size }

    /** True while a request is with the player. */
    val isBusy: Boolean get() = synchronized(lock) { busy }

    /** Whether anything at [atLeast] or more urgent is waiting: background work steps aside. */
    fun hasWaiters(atLeast: Priority): Boolean = synchronized(lock) { waiters.any { it.priority <= atLeast.ordinal } }

    /** The person did something (a tap, a scroll): slow work holds off for a while. */
    fun noteUserActivity() {
        lastUserActivity = nanoTime()
    }

    /** True when nobody acted for [quietMs] and no tap is waiting. */
    fun isQuiet(quietMs: Long = IDLE_MS): Boolean {
        if (hasWaiters(Priority.CONTROL)) return false
        return (nanoTime() - lastUserActivity) / 1_000_000 >= quietMs
    }

    /**
     * Wait until nobody has acted for [quietMs]. Slow requests (a REST list that can take
     * tens of seconds on a cold player) call this first: once sent they cannot be
     * interrupted, so they only go when the person is not using the app.
     */
    suspend fun waitUntilIdle(quietMs: Long = IDLE_MS, pollMs: Long = 250) {
        while (!isQuiet(quietMs)) delay(pollMs)
    }

    suspend fun <T> withPermit(priority: Priority, label: String = "", block: suspend () -> T): T {
        if (priority == Priority.CONTROL) noteUserActivity()
        acquire(priority, label)
        if (priority == Priority.CONTROL) noteUserActivity()
        _active.value = Activity(priority, label, System.nanoTime())
        try {
            return block()
        } finally {
            release()
        }
    }

    private suspend fun acquire(priority: Priority, label: String) {
        val waiter: Waiter
        synchronized(lock) {
            if (!busy) {
                busy = true
                return
            }
            waiter = Waiter(priority.ordinal, seq++, label)
            waiters.add(waiter)
        }
        try {
            waiter.granted.await()
        } catch (e: CancellationException) {
            val stillQueued = synchronized(lock) { waiters.remove(waiter) }
            // Not in the queue any more: the permit was handed to us just as we were
            // cancelled. Pass it on rather than leaking it.
            if (!stillQueued) release()
            throw e
        }
    }

    private fun release() {
        val next = synchronized(lock) {
            val n = waiters.poll()
            if (n == null) busy = false
            n
        }
        if (next == null) _active.value = null
        next?.granted?.complete(Unit)
    }

    companion object {
        /** How long without a tap before a slow request may go. */
        const val IDLE_MS = 10_000L

        private val registry = HashMap<String, HapGate>()

        /**
         * The one line for `host:port`, shared by everything in this process that talks to
         * that player — the app's session, discovery, the cover downloads that go on when
         * the app is left — so no two parts of the app can ever reach it at once.
         */
        fun shared(host: String, port: Int): HapGate = synchronized(registry) { registry.getOrPut("$host:$port") { HapGate() } }
    }
}
