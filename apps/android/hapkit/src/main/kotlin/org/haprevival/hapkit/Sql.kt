package org.haprevival.hapkit

import java.io.Closeable
import java.io.File

/**
 * The little of SQLite the library copy needs, so hapkit stays pure Kotlin: the app
 * opens files with Android's own SQLite, the tests with the JDBC driver.
 *
 * Arguments are `Long`/`Int`, `String`, `ByteArray` or null.
 */
interface SqlDb : Closeable {
    fun <T> query(sql: String, args: List<Any?> = emptyList(), map: (SqlRow) -> T): List<T>

    /** One statement that returns no rows. */
    fun execute(sql: String, args: List<Any?> = emptyList())

    /** All of [block] or nothing. */
    fun <T> transaction(block: () -> T): T
}

/** One row of a query. Text is decoded leniently (UTF-8, Latin-1 for the bytes that fail). */
interface SqlRow {
    fun isNull(i: Int): Boolean
    fun long(i: Int): Long
    fun int(i: Int): Int = long(i).toInt()

    /** The raw bytes of a text or blob column, null for NULL. */
    fun bytes(i: Int): ByteArray?
    fun text(i: Int): String = bytes(i)?.let(HapText::decode).orEmpty()
    fun blob(i: Int): ByteArray? = bytes(i)?.takeIf { it.isNotEmpty() }
}

fun interface SqlOpener {
    fun open(file: File, readOnly: Boolean): SqlDb
}

fun SqlDb.scalarLong(sql: String, args: List<Any?> = emptyList()): Long? =
    query(sql, args) { if (it.isNull(0)) null else it.long(0) }.firstOrNull()

/** Run several `;`-separated statements (no `;` inside literals or comments); `--` lines are dropped. */
fun SqlDb.script(sql: String) {
    sql.lines().filterNot { it.trimStart().startsWith("--") }.joinToString("\n")
        .split(';').map { it.trim() }.filter { it.isNotEmpty() }.forEach { execute(it) }
}
