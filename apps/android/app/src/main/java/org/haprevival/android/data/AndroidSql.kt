package org.haprevival.android.data

import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import org.haprevival.hapkit.SqlDb
import org.haprevival.hapkit.SqlOpener
import org.haprevival.hapkit.SqlRow
import java.io.File

/** hapkit's [SqlDb] on Android's own SQLite. */
class AndroidSql(private val db: SQLiteDatabase) : SqlDb {
    override fun <T> query(sql: String, args: List<Any?>, map: (SqlRow) -> T): List<T> {
        // rawQuery binds strings only: numbers compare fine against the player's INTEGER
        // columns (their affinity converts them); blobs are never query arguments here.
        db.rawQuery(sql, args.map { it?.toString() }.toTypedArray()).use { c ->
            val row = CursorRow(c)
            val out = ArrayList<T>(c.count.coerceAtLeast(0))
            while (c.moveToNext()) out += map(row)
            return out
        }
    }

    override fun execute(sql: String, args: List<Any?>) {
        db.compileStatement(sql).use { st ->
            args.forEachIndexed { i, a ->
                when (a) {
                    null -> st.bindNull(i + 1)
                    is Long -> st.bindLong(i + 1, a)
                    is Int -> st.bindLong(i + 1, a.toLong())
                    is ByteArray -> st.bindBlob(i + 1, a)
                    else -> st.bindString(i + 1, a.toString())
                }
            }
            st.execute()
        }
    }

    override fun <T> transaction(block: () -> T): T {
        db.beginTransaction()
        try {
            val r = block()
            db.setTransactionSuccessful()
            return r
        } finally {
            db.endTransaction()
        }
    }

    override fun close() = db.close()

    private class CursorRow(private val c: Cursor) : SqlRow {
        override fun isNull(i: Int) = c.isNull(i)
        override fun long(i: Int) = if (c.isNull(i)) 0L else c.getLong(i)

        // getBlob on a text column returns its stored bytes: decoded leniently by SqlRow.text.
        override fun bytes(i: Int): ByteArray? = when (c.getType(i)) {
            Cursor.FIELD_TYPE_NULL -> null
            Cursor.FIELD_TYPE_INTEGER, Cursor.FIELD_TYPE_FLOAT -> c.getString(i).toByteArray()
            Cursor.FIELD_TYPE_STRING -> c.getBlob(i)?.let { b -> if (b.isNotEmpty() && b.last() == 0.toByte()) b.copyOf(b.size - 1) else b }
            else -> c.getBlob(i)
        }
    }

    companion object {
        val opener = SqlOpener { file: File, readOnly: Boolean ->
            val flags = if (readOnly) SQLiteDatabase.OPEN_READONLY else SQLiteDatabase.OPEN_READWRITE
            val db = SQLiteDatabase.openDatabase(file.path, null, flags or SQLiteDatabase.NO_LOCALIZED_COLLATORS)
            // A rollback journal, never WAL: the file is swapped and replaced whole.
            if (!readOnly) db.disableWriteAheadLogging()
            AndroidSql(db)
        }

        /** A new, empty database file (the demo builds its library in one). */
        fun create(file: File): SqlDb {
            file.delete()
            return AndroidSql(SQLiteDatabase.openOrCreateDatabase(file, null).apply { disableWriteAheadLogging() })
        }
    }
}
