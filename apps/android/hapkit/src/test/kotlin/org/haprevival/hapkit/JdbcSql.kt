package org.haprevival.hapkit

import java.io.File
import java.nio.file.Files
import java.sql.Connection
import java.sql.DriverManager
import java.sql.PreparedStatement

/** [SqlDb] on the JDBC driver, for the JVM tests (the app uses Android's SQLite). */
class JdbcSql(private val c: Connection) : SqlDb {
    private fun prepare(sql: String, args: List<Any?>): PreparedStatement {
        val st = c.prepareStatement(sql)
        args.forEachIndexed { i, a ->
            when (a) {
                null -> st.setNull(i + 1, java.sql.Types.NULL)
                is Long -> st.setLong(i + 1, a)
                is Int -> st.setLong(i + 1, a.toLong())
                is String -> st.setString(i + 1, a)
                is ByteArray -> st.setBytes(i + 1, a)
                else -> st.setString(i + 1, a.toString())
            }
        }
        return st
    }

    override fun <T> query(sql: String, args: List<Any?>, map: (SqlRow) -> T): List<T> = prepare(sql, args).use { st ->
        st.executeQuery().use { rs ->
            val row = object : SqlRow {
                override fun isNull(i: Int): Boolean = rs.getObject(i + 1) == null
                override fun long(i: Int): Long = rs.getLong(i + 1)
                override fun bytes(i: Int): ByteArray? = rs.getBytes(i + 1)
            }
            val out = ArrayList<T>()
            while (rs.next()) out += map(row)
            out
        }
    }

    override fun execute(sql: String, args: List<Any?>) {
        prepare(sql, args).use { it.execute() }
    }

    override fun <T> transaction(block: () -> T): T {
        val auto = c.autoCommit
        c.autoCommit = false
        try {
            val r = block()
            c.commit()
            return r
        } catch (e: Throwable) {
            c.rollback()
            throw e
        } finally {
            c.autoCommit = auto
        }
    }

    override fun close() = c.close()

    companion object {
        val opener = SqlOpener { file, readOnly ->
            val props = java.util.Properties()
            if (readOnly) props["open_mode"] = "1"
            JdbcSql(DriverManager.getConnection("jdbc:sqlite:${file.path}", props))
        }

        /** The synthetic library as a file, and its bytes. */
        fun syntheticLibrary(dir: File = Files.createTempDirectory("hapdb").toFile()): File {
            val f = File(dir, "synthetic.db")
            opener.open(f, readOnly = false).use { db -> SyntheticLibrary.build(db) { n -> if (n % 4 == 3) null else byteArrayOf(-1, -40, -1, -32, n.toByte()) } }
            return f
        }
    }
}
