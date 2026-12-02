package org.haprevival.hapkit

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.PriorityQueue

/** Who is waiting for the player, most urgent first. */
enum class Priority {
    /** A button the user just pressed. */
    CONTROL,

    /** Now-playing and settings polls. */
    STATUS,

    /** A screen the user opened (drill-down listings). */
    BROWSE,

    /** Cover art. */
    IMAGE,

    /** Slow catalogue listings and the track index. */
    BACKGROUND,
}

/**
 * One request at a time to one player — never two (docs/16-gotchas.md §3).
 *
 * The player's daemon serves a single request at a time; while a slow catalogue
 * listing is pending, every other endpoint times out, including ones that answered
 * a second earlier. So everything that reaches the player — JSON-RPC, REST and cover
 * art — passes through one gate.
 *
 * Waiters are served by [Priority], then in arrival order, so a pause pressed while
 * twenty covers are queued goes next instead of last. A request already sent is never
 * abandoned early: a waiter cancelled before its turn leaves without touching the
 * player, but the permit is only released once the request in flight has answered.
 */
class HapGate {
    private class Waiter(val priority: Int, val seq: Long, val label: String) {
        val granted = CompletableDeferred<Unit>()
    }

    private val lock = Any()
    private var busy = false
    private var seq = 0L
    private val waiters = PriorityQueue<Waiter>(compareBy<Waiter>({ it.priority }, { it.seq }))

    private val _active = MutableStateFlow<Activity?>(null)

    /** What is with the player right now, for a "the player is busy" hint. */
    val active: StateFlow<Activity?> = _active.asStateFlow()

    data class Activity(val priority: Priority, val label: String, val sinceNanos: Long)

    /** Number of requests waiting their turn (not counting the one in flight). */
    val queued: Int get() = synchronized(lock) { waiters.size }

    suspend fun <T> withPermit(priority: Priority, label: String = "", block: suspend () -> T): T {
        acquire(priority, label)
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
}
