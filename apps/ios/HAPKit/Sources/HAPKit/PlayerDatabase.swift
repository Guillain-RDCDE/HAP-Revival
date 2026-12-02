import Foundation
import SQLite3

/// The player's whole library database, downloaded once and kept current.
///
/// The HAP keeps its catalogue in SQLite (`hdd_browse.db`) and hands a copy to
/// any client that asks its `database` service, the way Sony's own app gets it
/// (research/notes/2026-12-02-database-download.md, `tools/hap_db.py`):
///
///     POST /sony/database downloadByDiff {"uri": "database:<udn>?dbType=hdd&dbSerial=S&originalVersion=V"}
///     -> type "all"  + location of hdd_browse.db   (~60 MB for 80 000 tracks, ~15 s)
///     -> type "diff" + location of hdd_history.db  (~64 KB: the player's last SQL statements)
///     -> type "none"                               (already current)
///
/// Two things are added to what the reference implementation does:
///
/// - **The file comes in byte ranges** (`Range`, with `If-Range` so a file that
///   changes half-way is caught), each a few seconds at most, through the same
///   line as every other request. A tap on pause never waits behind 60 MB: it
///   goes right after the current range.
/// - **An indexing step** adds what the player's own file lacks for browsing:
///   an index of tracks by album, and per-album and per-artist counts
///   (`rv_album`, `rv_artist`). It runs on the downloaded file before it
///   replaces the copy, and again inside the diff's transaction.
///
/// The copy lives in Application Support, excluded from backups: it is the
/// owner's own library and it can always be downloaded again.
public actor PlayerDatabase {
    public static let noSerial = "0"
    public static let noVersion = -1
    /// One byte range of the download. About a second on the player's ~4 MB/s.
    public static let defaultChunk = 4 << 20
    static let maxRounds = 3

    public enum Stage: Sendable, Equatable {
        case checking
        /// The player said "all" and is producing the file: no byte yet.
        case waitingForFile
        case downloading(received: Int64, total: Int64)
        case applyingChanges
        case indexing
    }

    public struct Result: Sendable, Equatable {
        /// The last answer: "none" means current.
        public var kind: String = ""
        /// True when the copy changed (a full download or a replayed diff).
        public var changed = false
        public var downloadedBytes: Int64 = 0
        public var applied = 0
        public var rounds = 0
        public var fullDownloads = 0
        /// Albums whose record (and so possibly cover) a replayed diff changed.
        public var changedAlbums: Set<Int> = []
    }

    public struct SyncError: Error, Sendable, CustomStringConvertible {
        public let message: String
        public var description: String { message }
    }

    public let connection: HAPConnection
    public let directory: URL
    public let chunkSize: Int
    private var udn: String?

    public var fileURL: URL { directory.appendingPathComponent("hdd_browse.db") }

    public init(connection: HAPConnection, directory: URL, chunkSize: Int = PlayerDatabase.defaultChunk) {
        self.connection = connection
        self.directory = directory
        self.chunkSize = chunkSize
    }

    /// `Application Support/HAPLibrary/<host>/`, created, excluded from backups.
    public static func defaultDirectory(host: String) -> URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
        let safe = String(host.map { $0.isLetter || $0.isNumber || $0 == "." || $0 == "-" ? $0 : "_" })
        var url = base.appendingPathComponent("HAPLibrary", isDirectory: true).appendingPathComponent(safe, isDirectory: true)
        try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? url.setResourceValues(values)
        return url
    }

    public var hasCopy: Bool { FileManager.default.fileExists(atPath: fileURL.path) }

    public func removeCopy() {
        try? FileManager.default.removeItem(at: fileURL)
    }

    // MARK: The copy's version

    /// (serial, version) of the copy; ("0", -1) when there is none.
    public func localState() -> (serial: String, version: Int) {
        Self.state(of: fileURL)
    }

    static func state(of url: URL) -> (serial: String, version: Int) {
        guard FileManager.default.fileExists(atPath: url.path),
              let db = try? SQLiteDB(path: url.path, readOnly: true),
              let rows = try? db.rows("SELECT PROP3601, PROPFFF0, PROPFFF1 FROM FTF0FF WHERE PROP3601 IN (0, 1)", [], {
                  ($0.int(0), $0.isNull(1) ? nil : $0.int(1), $0.text(2))
              })
        else { return (noSerial, noVersion) }
        let version = rows.first { $0.0 == 0 }?.1 ?? noVersion
        let serial = rows.first { $0.0 == 1 }?.2 ?? ""
        return (serial.isEmpty ? noSerial : serial, version)
    }

    // MARK: The protocol

    /// The `uri` of checkSameDatabase and downloadByDiff, built as Sony's app builds it.
    /// Plain concatenation: nothing may eat the `?` (the 2026-05 bug).
    public static func databaseURI(udn: String, serial: String, version: Int, dbType: String = "hdd") -> String {
        "database:" + udn + "?dbType=" + dbType + "&dbSerial=" + serial + "&originalVersion=" + String(version)
    }

    /// The root device's UDN from `hap.xml` (port 60100), without `uuid:`.
    /// The player does not check it today; if `hap.xml` cannot be read the
    /// last one seen is used, else a placeholder.
    func deviceUDN() async -> String {
        if let udn { return udn }
        let saved = directory.appendingPathComponent("udn.txt")
        var url = URLComponents(url: connection.baseURL, resolvingAgainstBaseURL: false)!
        url.port = connection.port == HAPPort.api ? HAPPort.upnp : connection.port
        url.path = "/hap.xml"
        if let reply = try? await connection.fetch(url.url!, priority: .background, timeout: 15), reply.status == 200,
           let found = Self.parseUDN(PayloadDecoding.text(from: reply.data)) {
            udn = found
            try? found.write(to: saved, atomically: true, encoding: .utf8)
            return found
        }
        let fallback = (try? String(contentsOf: saved, encoding: .utf8)) ?? "00000000-0000-1010-8000-000000000000"
        udn = fallback
        return fallback
    }

    static func parseUDN(_ xml: String) -> String? {
        guard let a = xml.range(of: "<UDN>"), let b = xml.range(of: "</UDN>", range: a.upperBound..<xml.endIndex) else { return nil }
        var v = String(xml[a.upperBound..<b.lowerBound]).trimmingCharacters(in: .whitespacesAndNewlines)
        if v.hasPrefix("uuid:") { v.removeFirst(5) }
        return v.isEmpty ? nil : v
    }

    private func call(_ method: String, serial: String, version: Int) async throws -> JSON {
        let uri = Self.databaseURI(udn: await deviceUDN(), serial: serial, version: version)
        return try await connection.rpc(
            "database", method, version: "1.0", params: [["uri": .string(uri)]], priority: .normal,
            sendClientID: false, timeout: 30)
    }

    /// Whether the player's library moved since the copy was made. Cheap
    /// (well under a second): the app asks every 10 s while it is in front.
    public func isCurrent() async throws -> Bool {
        let (serial, version) = localState()
        let reply = try await call("checkSameDatabase", serial: serial, version: version)
        return reply["isSameVersion"].bool ?? (reply.string("type") == "none")
    }

    // MARK: Sync

    /// Bring the copy up to date: the app's loop (`updateLocalDatabase`) plus a
    /// confirming call after a download, at most three rounds. A diff that
    /// cannot be replayed falls back to a full copy.
    public func sync(progress: @escaping @Sendable (Stage) -> Void = { _ in }) async throws -> Result {
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        var out = Result()
        var forceFull = !hasCopy
        for _ in 0..<Self.maxRounds {
            try Task.checkCancellation()
            out.rounds += 1
            progress(.checking)
            let (serial, version) = forceFull ? (Self.noSerial, Self.noVersion) : localState()
            let answer = try await call("downloadByDiff", serial: serial, version: version)
            let kind = answer.string("type")
            let location = answer.string("location")
            out.kind = kind
            if kind == "none" { break }
            guard answer.string("dbType") == "hdd" else {
                throw SyncError(message: "downloadByDiff answered dbType '\(answer.string("dbType"))': the URI was not understood")
            }
            guard let url = URL(string: location), !location.isEmpty else {
                throw SyncError(message: "downloadByDiff gave no location for '\(kind)'")
            }
            let local = connection.localize(url)
            switch kind {
            case "all":
                out.downloadedBytes += try await downloadFull(local, progress: progress)
                out.fullDownloads += 1
                out.changed = true
                forceFull = false
            case "diff", "diffAuto":
                let (bytes, history) = try await downloadSmall(local)
                out.downloadedBytes += bytes
                progress(.applyingChanges)
                do {
                    let (n, albums) = try Self.applyDiffReportingAlbums(copy: fileURL, history: history)
                    out.applied += n
                    out.changedAlbums.formUnion(albums)
                    out.changed = true
                } catch {
                    forceFull = true
                }
                try? FileManager.default.removeItem(at: history)
            default:
                throw SyncError(message: "unexpected answer from downloadByDiff: '\(kind)'")
            }
        }
        return out
    }

    /// The history file: ~64 KB, one request.
    private func downloadSmall(_ url: URL) async throws -> (Int64, URL) {
        let reply = try await connection.fetch(url, priority: .background, timeout: 60)
        guard reply.status == 200 else { throw HAPError.http(reply.status, url.path) }
        let dest = directory.appendingPathComponent("hdd_history.db")
        try reply.data.write(to: dest, options: .atomic)
        return (Int64(reply.data.count), dest)
    }

    /// The whole file, range after range, streamed to disk; checked, indexed,
    /// then swapped in atomically.
    private func downloadFull(_ url: URL, progress: @escaping @Sendable (Stage) -> Void) async throws -> Int64 {
        let part = directory.appendingPathComponent("hdd_browse.db.part")
        try? FileManager.default.removeItem(at: part)
        FileManager.default.createFile(atPath: part.path, contents: nil)
        let handle = try FileHandle(forWritingTo: part)
        var closed = false
        defer {
            if !closed { try? handle.close() }
        }
        var offset: Int64 = 0
        var total: Int64?
        var validator: String?
        var restarts = 0
        progress(.waitingForFile)
        while total == nil || offset < total! {
            try Task.checkCancellation()
            var headers = ["Range": "bytes=\(offset)-\(offset + Int64(chunkSize) - 1)"]
            if let validator { headers["If-Range"] = validator }
            let reply = try await connection.fetch(url, headers: headers, priority: .background, timeout: 120)
            let grabbed: Bool = try autoreleasepool {
                switch reply.status {
                case 206:
                    guard let range = Self.parseContentRange(reply.header("Content-Range")), range.start == offset else {
                        throw SyncError(message: "unexpected Content-Range '\(reply.header("Content-Range") ?? "")'")
                    }
                    if let t = total, t != range.total {
                        return false  // the file changed size half-way: start again
                    }
                    total = range.total
                    try handle.write(contentsOf: reply.data)
                    offset += Int64(reply.data.count)
                    validator = validator ?? reply.header("ETag") ?? reply.header("Last-Modified")
                    return true
                case 200:
                    // No ranges, or the file changed (If-Range): this is the whole file.
                    if let expected = reply.header("Content-Length").flatMap(Int64.init), expected != Int64(reply.data.count) {
                        throw SyncError(message: "got \(reply.data.count) of \(expected) bytes")
                    }
                    try handle.truncate(atOffset: 0)
                    try handle.write(contentsOf: reply.data)
                    offset = Int64(reply.data.count)
                    total = offset
                    return true
                default:
                    throw HAPError.http(reply.status, url.path)
                }
            }
            if !grabbed {
                restarts += 1
                guard restarts < 3 else { throw SyncError(message: "the file kept changing during the download") }
                try handle.truncate(atOffset: 0)
                offset = 0; total = nil; validator = nil
                continue
            }
            progress(.downloading(received: offset, total: total ?? offset))
            if reply.data.isEmpty { break }
        }
        try handle.close()
        closed = true
        guard let total, offset == total else { throw SyncError(message: "download stopped at \(offset) bytes") }
        progress(.indexing)
        do {
            try Self.check(part)
            try Self.index(part)
        } catch {
            try? FileManager.default.removeItem(at: part)
            throw error
        }
        if rename(part.path, fileURL.path) != 0 {
            throw SyncError(message: "could not move the new copy in place (\(errno))")
        }
        return total
    }

    static func parseContentRange(_ value: String?) -> (start: Int64, end: Int64, total: Int64)? {
        // "bytes 0-4194303/61181952"
        guard let value, value.hasPrefix("bytes ") else { return nil }
        let parts = value.dropFirst(6).split(separator: "/")
        guard parts.count == 2, let total = Int64(parts[1]) else { return nil }
        let se = parts[0].split(separator: "-")
        guard se.count == 2, let s = Int64(se[0]), let e = Int64(se[1]) else { return nil }
        return (s, e, total)
    }

    /// A sound SQLite file with the catalogue's define table.
    static func check(_ url: URL) throws {
        let db: SQLiteDB
        do { db = try SQLiteDB(path: url.path, readOnly: true) } catch {
            throw SyncError(message: "not a database: \(error)")
        }
        let ok = (try? db.rows("PRAGMA quick_check") { $0.text(0) })?.first
        guard ok == "ok" else { throw SyncError(message: "failed its integrity check: \(ok ?? "?")") }
        guard (try? db.scalarInt("SELECT count(*) FROM FTF0FF")) != nil else {
            throw SyncError(message: "no FTF0FF table: not the player's catalogue")
        }
    }

    // MARK: Indexing

    /// What browsing needs and the player's file lacks. Idempotent.
    static func index(_ url: URL) throws {
        let db = try SQLiteDB(path: url.path)
        try db.exec("PRAGMA journal_mode=DELETE")
        try db.transaction { try rebuildDerived(db) }
    }

    static func rebuildDerived(_ db: SQLiteDB) throws {
        try db.exec("""
            CREATE INDEX IF NOT EXISTS idx_FT0002_PROPB2BB ON FT0002(PROPB2BB);
            CREATE INDEX IF NOT EXISTS rv_track_playorder ON FT0002(PROPAA0E);
            DROP TABLE IF EXISTS rv_album;
            CREATE TABLE rv_album (id INTEGER PRIMARY KEY, n INTEGER, dur INTEGER);
            INSERT INTO rv_album SELECT PROPB2BB, count(*), sum(PROP3047) FROM FT0002 GROUP BY PROPB2BB;
            DROP TABLE IF EXISTS rv_artist;
            CREATE TABLE rv_artist (id INTEGER PRIMARY KEY, n INTEGER);
            INSERT INTO rv_artist SELECT PROP7052, count(*) FROM FT0002 GROUP BY PROP7052;
            """)
    }

    // MARK: Diff replay

    private static let allowed = ["INSERT", "UPDATE", "DELETE", "REPLACE"]

    /// Replay the player's history file onto the copy, as `CommonControl.diffDbSync`
    /// does: each statement above the copy's version, in order, with its
    /// parameters in order (a blob when there is one, else the text); then the
    /// version becomes the last id. One transaction: a failure leaves the copy
    /// as it was. Only INSERT / UPDATE / DELETE / REPLACE are run, and an
    /// authorizer refuses ATTACH, DETACH and PRAGMA inside them.
    static func applyDiff(copy: URL, history: URL) throws -> Int {
        try applyDiffReportingAlbums(copy: copy, history: history).0
    }

    /// The same, also naming the albums an `UPDATE`/`REPLACE`/`DELETE` of
    /// `FT000A` touched (its last parameter is the album id in the player's
    /// statements), so their covers can be fetched again.
    static func applyDiffReportingAlbums(copy: URL, history: URL) throws -> (Int, Set<Int>) {
        let (serial, version) = state(of: copy)
        let hist = try SQLiteDB(path: history.path, readOnly: true)
        let histSerial = try hist.rows("SELECT PROPFFF1 FROM FTF0FF WHERE PROP3601 = 1") { $0.text(0) }.first
        guard histSerial == serial else { throw SyncError(message: "the diff is for another database serial") }
        let statements = try hist.rows(
            "SELECT PROP3601, PROPC031 FROM FTF080 WHERE ? < PROP3601 ORDER BY PROP3601", [.int(version)]
        ) { ($0.int(0), $0.text(1)) }
        let paramStmt = try hist.prepare("SELECT PROPC032, PROPC033 FROM FTF081 WHERE PROPC030 = ? ORDER BY PROP3601")
        var work: [(Int, String, [SQLValue])] = []
        for (hid, sql) in statements {
            try paramStmt.bind([.int(hid)])
            var params: [SQLValue] = []
            while try paramStmt.step() {
                if let blob = paramStmt.blob(1) {
                    params.append(.blob(blob))
                } else if !paramStmt.isNull(0) {
                    params.append(.text(paramStmt.text(0)))
                } else {
                    params.append(.null)
                }
            }
            work.append((hid, sql, params))
        }

        let db = try SQLiteDB(path: copy.path)
        try db.transaction {
            sqlite3_set_authorizer(db.handle, { _, action, _, _, _, _ in
                (action == SQLITE_ATTACH || action == SQLITE_DETACH || action == SQLITE_PRAGMA) ? SQLITE_DENY : SQLITE_OK
            }, nil)
            defer { sqlite3_set_authorizer(db.handle, nil, nil) }
            for (hid, sql, params) in work {
                let verb = sql.trimmingCharacters(in: .whitespacesAndNewlines).prefix(7).uppercased()
                guard allowed.contains(where: { verb.hasPrefix($0) }) else {
                    throw SyncError(message: "diff \(hid): refusing a statement: \(sql.prefix(60))")
                }
                try db.prepare(sql).run(params)
            }
            if let last = work.last {
                try db.prepare("UPDATE FTF0FF SET PROPFFF0 = ? WHERE PROP3601 = 0").run([.int(last.0)])
            }
            sqlite3_set_authorizer(db.handle, nil, nil)
            try rebuildDerived(db)
        }
        var albums = Set<Int>()
        for (_, sql, params) in work {
            let upper = sql.uppercased()
            guard upper.contains("FT000A"), !upper.trimmingCharacters(in: .whitespaces).hasPrefix("INSERT") else { continue }
            if case .text(let t)? = params.last, let id = Int(t) { albums.insert(id) }
            if case .int(let id)? = params.last { albums.insert(id) }
        }
        return (work.count, albums)
    }
}
