import Foundation
import SQLite3

/// A small, strict wrapper over the system SQLite (no dependency).
///
/// Not thread-safe on purpose: each `SQLiteDB` belongs to one actor.
final class SQLiteDB {
    let handle: OpaquePointer
    let path: String

    struct Failure: Error, CustomStringConvertible {
        let message: String
        var description: String { message }
    }

    init(path: String, readOnly: Bool = false, create: Bool = false) throws {
        var db: OpaquePointer?
        var flags = readOnly ? SQLITE_OPEN_READONLY : SQLITE_OPEN_READWRITE
        if create { flags |= SQLITE_OPEN_CREATE }
        flags |= SQLITE_OPEN_NOMUTEX
        let rc = sqlite3_open_v2(path, &db, flags, nil)
        guard rc == SQLITE_OK, let db else {
            let msg = db.map { String(cString: sqlite3_errmsg($0)) } ?? "open failed"
            if let db { sqlite3_close(db) }
            throw Failure(message: "\(path): \(msg)")
        }
        handle = db
        self.path = path
        sqlite3_busy_timeout(db, 2000)
    }

    deinit { sqlite3_close_v2(handle) }

    var errorMessage: String { String(cString: sqlite3_errmsg(handle)) }

    func exec(_ sql: String) throws {
        var err: UnsafeMutablePointer<CChar>?
        if sqlite3_exec(handle, sql, nil, nil, &err) != SQLITE_OK {
            let msg = err.map { String(cString: $0) } ?? errorMessage
            sqlite3_free(err)
            throw Failure(message: msg)
        }
    }

    func prepare(_ sql: String) throws -> Statement {
        var stmt: OpaquePointer?
        guard sqlite3_prepare_v2(handle, sql, -1, &stmt, nil) == SQLITE_OK, let stmt else {
            throw Failure(message: "\(errorMessage) in: \(sql.prefix(80))")
        }
        return Statement(stmt, db: self)
    }

    /// Every row of `sql`, mapped. The rows are read one at a time.
    func rows<T>(_ sql: String, _ args: [SQLValue] = [], _ map: (Statement) -> T?) throws -> [T] {
        let s = try prepare(sql)
        try s.bind(args)
        var out: [T] = []
        while try s.step() { if let v = map(s) { out.append(v) } }
        return out
    }

    func scalarInt(_ sql: String, _ args: [SQLValue] = []) throws -> Int? {
        try rows(sql, args) { $0.isNull(0) ? nil : $0.int(0) }.first
    }

    func transaction<T>(_ body: () throws -> T) throws -> T {
        try exec("BEGIN IMMEDIATE")
        do {
            let v = try body()
            try exec("COMMIT")
            return v
        } catch {
            try? exec("ROLLBACK")
            throw error
        }
    }

    var changes: Int { Int(sqlite3_changes(handle)) }
}

enum SQLValue {
    case int(Int)
    case text(String)
    case blob(Data)
    case null
}

/// A prepared statement. Columns are read by index.
final class Statement {
    let stmt: OpaquePointer
    unowned let db: SQLiteDB

    init(_ stmt: OpaquePointer, db: SQLiteDB) {
        self.stmt = stmt
        self.db = db
    }

    deinit { sqlite3_finalize(stmt) }

    private static let transient = unsafeBitCast(-1, to: sqlite3_destructor_type.self)

    func bind(_ args: [SQLValue]) throws {
        sqlite3_reset(stmt)
        sqlite3_clear_bindings(stmt)
        for (i, a) in args.enumerated() {
            let idx = Int32(i + 1)
            let rc: Int32
            switch a {
            case .int(let v): rc = sqlite3_bind_int64(stmt, idx, sqlite3_int64(v))
            case .text(let v): rc = sqlite3_bind_text(stmt, idx, v, -1, Self.transient)
            case .blob(let v):
                rc = v.withUnsafeBytes { sqlite3_bind_blob(stmt, idx, $0.baseAddress, Int32(v.count), Self.transient) }
            case .null: rc = sqlite3_bind_null(stmt, idx)
            }
            guard rc == SQLITE_OK else { throw SQLiteDB.Failure(message: db.errorMessage) }
        }
    }

    /// Next row: true when there is one.
    func step() throws -> Bool {
        let rc = sqlite3_step(stmt)
        if rc == SQLITE_ROW { return true }
        if rc == SQLITE_DONE { return false }
        throw SQLiteDB.Failure(message: db.errorMessage)
    }

    func run(_ args: [SQLValue] = []) throws {
        try bind(args)
        while try step() {}
    }

    var columnCount: Int { Int(sqlite3_column_count(stmt)) }
    func isNull(_ i: Int) -> Bool { sqlite3_column_type(stmt, Int32(i)) == SQLITE_NULL }
    func int(_ i: Int) -> Int { Int(sqlite3_column_int64(stmt, Int32(i))) }

    /// Text, decoded leniently: the player's strings are UTF-8 with the odd
    /// Latin-1 byte (docs/16-gotchas.md §8).
    func text(_ i: Int) -> String {
        guard let p = sqlite3_column_text(stmt, Int32(i)) else { return "" }
        let n = Int(sqlite3_column_bytes(stmt, Int32(i)))
        let buf = UnsafeBufferPointer(start: p, count: n)
        if let s = String(validating: buf, as: UTF8.self) { return s }
        // Not all UTF-8: Latin-1 for the bytes that fail only (docs/16-gotchas.md §8).
        return PayloadDecoding.text(from: Data(buf))
    }

    func blob(_ i: Int) -> Data? {
        guard let p = sqlite3_column_blob(stmt, Int32(i)) else { return nil }
        let n = Int(sqlite3_column_bytes(stmt, Int32(i)))
        return n > 0 ? Data(bytes: p, count: n) : nil
    }

    /// The column as a bindable value (diff replay copies parameters through).
    func value(_ i: Int) -> SQLValue {
        switch sqlite3_column_type(stmt, Int32(i)) {
        case SQLITE_INTEGER: return .int(int(i))
        case SQLITE_BLOB: return blob(i).map { .blob($0) } ?? .null
        case SQLITE_NULL: return .null
        default: return .text(text(i))
        }
    }
}
