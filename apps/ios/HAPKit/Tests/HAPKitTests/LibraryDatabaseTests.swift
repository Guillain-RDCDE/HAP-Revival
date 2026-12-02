import Darwin
import Foundation
import Synchronization
import Testing
@testable import HAPKit

// MARK: - A synthetic player database, in the real schema

/// Builds an `hdd_browse.db` in the player's own schema (Fixtures/hdd_browse.schema.sql,
/// read off a real disk) with synthetic content. No owner's library is involved.
enum SyntheticLibrary {
    static let serial = "20191008090815"

    struct Shape {
        var albums = 3
        var tracksPerAlbum = 4
        var artists = 5
        var padBytes = 0
        var version = 1000
    }

    static func schema(_ name: String) -> String {
        String(decoding: Fixture.data(name), as: UTF8.self)
    }

    static func build(at url: URL, _ shape: Shape = Shape()) throws {
        try? FileManager.default.removeItem(at: url)
        let db = try SQLiteDB(path: url.path, create: true)
        try db.exec(schema("hdd_browse.schema.sql"))
        try db.transaction {
            let artist = try db.prepare("INSERT INTO FT5202(PROP3601, PROP7020, PROP1086, PROP7065, PROP7221) VALUES(?,?,0,?,?)")
            for i in 1...shape.artists {
                let name = String(format: "Artist %05d", i)
                try artist.run([.int(i), .text(name), .text(name.lowercased()), .text("A")])
            }
            let album = try db.prepare(
                "INSERT INTO FT000A(PROP3601, PROP6844, PROP78D9, PROPAA10, PROP7020, PROP7055, PROP7065, PROP7221) VALUES(?,?,?,?,?,?,?,?)")
            let track = try db.prepare("""
                INSERT INTO FT0002(PROP3601, PROP304B, PROP3046, PROP3047, PROP3048, PROP304C, PROP1086, PROP7045,
                PROP7052, PROP706F, PROP7070, PROP10E7, PROP08E8, PROP08E9, PROP08EA, PROP58DF, PROP7020, PROP2053,
                PROP6844, PROP087E, PROP10DE, PROPB2BB, PROP207B, PROP7065, PROP7221, PROP10A3)
                VALUES(?,49,0,?,96000,0,0,1,?,0,0,0,0,0,0,1,?,?,1999,?,24,?,0,?,'T',?)
                """)
            var tid = 1
            for a in 1...shape.albums {
                let aid = 100 + a * 3  // sparse, like the player's
                let name = String(format: "Album %05d", a)
                let thumb: SQLValue = a % 7 == 0 ? .null : .blob(Data([0xFF, 0xD8, 0xFF, 0xE0, UInt8(a & 0xFF)]))
                try album.run([.int(aid), .int(1990 + a % 30), thumb, .int(a % 7 == 0 ? 0 : 1), .text(name),
                               .text(String(format: "Artist %05d", 1 + a % shape.artists)), .text(name.lowercased()), .text("A")])
                // Stored out of order, two discs, as the player keeps them.
                for n in (1...shape.tracksPerAlbum).reversed() {
                    let disc = n > shape.tracksPerAlbum / 2 && shape.tracksPerAlbum > 3 ? 2 : 1
                    let title = "Track \(n) of \(name)"
                    try track.run([.int(tid), .int(200 + n), .int(1 + (tid * 7919) % shape.artists), .text(title), .int(n),
                                   .int(tid % 50 == 0 ? 1 : 0), .int(aid), .text(title.lowercased()), .int(disc)])
                    tid += 1
                }
            }
            try db.exec("INSERT INTO FTF003(PROP3601, PROP7020, PROP106E, PROPAA70) VALUES(1, 'Evening', 2, 5)")
            try db.exec("INSERT INTO FTF004 VALUES(2, 1, 0), (1, 1, 1)")
            if shape.padBytes > 0 {
                try db.exec("CREATE TABLE pad (id INTEGER PRIMARY KEY, data BLOB)")
                for i in 0..<(shape.padBytes / 65536) { try db.exec("INSERT INTO pad VALUES(\(i), randomblob(65536))") }
            }
            try db.exec("INSERT INTO FTF0FF VALUES(0, \(shape.version), ''), (1, 0, '\(serial)'), (256, 0, 'ver 14.00')")
        }
    }

    /// The player's history file holding `entries` (id, sql, params).
    static func history(at url: URL, _ entries: [(Int, String, [SQLValue])], serial: String = serial) throws -> Data {
        try? FileManager.default.removeItem(at: url)
        let db = try SQLiteDB(path: url.path, create: true)
        try db.exec(schema("hdd_history.schema.sql"))
        try db.exec("INSERT INTO FTF0FF VALUES(0, 1, ''), (1, 0, '\(serial)'), (256, 0, 'ver 4.00')")
        var n = 0
        for (hid, sql, params) in entries {
            try db.prepare("INSERT INTO FTF080 VALUES(?,?,0)").run([.int(hid), .text(sql)])
            for p in params {
                n += 1
                switch p {
                case .blob(let b): try db.prepare("INSERT INTO FTF081 VALUES(?,?,NULL,?)").run([.int(n), .int(hid), .blob(b)])
                case .int(let v): try db.prepare("INSERT INTO FTF081 VALUES(?,?,?,NULL)").run([.int(n), .int(hid), .text(String(v))])
                case .text(let v): try db.prepare("INSERT INTO FTF081 VALUES(?,?,?,NULL)").run([.int(n), .int(hid), .text(v)])
                case .null: try db.prepare("INSERT INTO FTF081 VALUES(?,?,NULL,NULL)").run([.int(n), .int(hid)])
                }
            }
        }
        return try Data(contentsOf: url)
    }
}

/// A loopback stand-in for the player's database service, answering the way
/// the real one did on 2026-12-02. Serves byte ranges from disk without
/// loading the file.
final class FakeDatabasePlayer: HTTPTransport, @unchecked Sendable {
    struct State {
        var version: Int
        var historyOldest: Int
        var historyData: Data?
        var requests: [String] = []
        var rangeRequests = 0
        var inFlight = 0
        var peak = 0
        var honourRanges = true
        var etag = "\"v1\""
        var changeFileAfterChunks: Int?
    }

    let file: URL
    let state: Mutex<State>
    let delay: Duration

    init(file: URL, version: Int, delay: Duration = .zero) {
        self.file = file
        self.delay = delay
        state = Mutex(State(version: version, historyOldest: version))
    }

    var requests: [String] { state.withLock { $0.requests } }
    var rangeRequests: Int { state.withLock { $0.rangeRequests } }
    var peak: Int { state.withLock { $0.peak } }

    func send(_ request: URLRequest) async throws -> (Data, Int) {
        let r = try await exchange(request)
        return (r.data, r.status)
    }

    func exchange(_ request: URLRequest) async throws -> HTTPReply {
        let url = request.url!
        state.withLock {
            $0.requests.append(url.path + (request.httpBody.flatMap { try? PayloadDecoding.json(from: $0)["method"].string }.map { " " + $0 } ?? ""))
            $0.inFlight += 1
            $0.peak = max($0.peak, $0.inFlight)
        }
        defer { state.withLock { $0.inFlight -= 1 } }
        if delay > .zero { try? await Task.sleep(for: delay) }
        if url.path == "/hap.xml" {
            return HTTPReply(data: Data("<root><UDN>uuid:00000000-AAAA</UDN></root>".utf8), status: 200)
        }
        if url.path == "/sony/database" {
            let body = try PayloadDecoding.json(from: request.httpBody ?? Data())
            let uri = body["params"][0].string("uri")
            #expect(uri.hasPrefix("database:00000000-AAAA?dbType=hdd&dbSerial="))
            let q = URLComponents(string: "x://y?" + (uri.split(separator: "?", maxSplits: 1).last.map(String.init) ?? ""))!
            let serial = q.queryItems?.first { $0.name == "dbSerial" }?.value ?? ""
            let version = Int(q.queryItems?.first { $0.name == "originalVersion" }?.value ?? "") ?? -1
            let (current, oldest) = state.withLock { ($0.version, $0.historyOldest) }
            let kind: String
            if serial != SyntheticLibrary.serial || version < oldest || version > current { kind = "all" }
            else if version == current { kind = "none" }
            else { kind = "diff" }
            let loc = kind == "all" ? "http://192.0.2.10:60200/sony/database/storage/hdd_browse.db"
                : kind == "diff" ? "http://192.0.2.10:60200/sony/database/storage/hdd_history.db" : ""
            let result: JSON = body["method"].string == "checkSameDatabase"
                ? ["isSameVersion": .bool(kind == "none"), "type": .string(kind), "isSameName": true]
                : ["dbType": "hdd", "type": .string(kind), "location": .string(loc)]
            return HTTPReply(data: PayloadDecoding.data(from: ["id": 1, "result": [result]]), status: 200)
        }
        if url.path.hasSuffix("hdd_history.db") {
            return HTTPReply(data: state.withLock { $0.historyData } ?? Data(), status: 200)
        }
        if url.path.hasSuffix("hdd_browse.db") {
            let size = Int64((try? FileManager.default.attributesOfItem(atPath: file.path)[.size] as? Int) ?? 0)
            let (honour, etag) = state.withLock { s -> (Bool, String) in
                if let n = s.changeFileAfterChunks, s.rangeRequests >= n { s.etag = "\"v2\""; s.changeFileAfterChunks = nil }
                return (s.honourRanges, s.etag)
            }
            let ifRange = request.value(forHTTPHeaderField: "If-Range")
            if honour, let range = request.value(forHTTPHeaderField: "Range"), ifRange == nil || ifRange == etag {
                state.withLock { $0.rangeRequests += 1 }
                let parts = range.dropFirst(6).split(separator: "-")
                let start = Int64(parts[0])!
                let end = min(Int64(parts[1])!, size - 1)
                let h = try FileHandle(forReadingFrom: file)
                defer { try? h.close() }
                try h.seek(toOffset: UInt64(start))
                let data = try h.read(upToCount: Int(end - start + 1)) ?? Data()
                return HTTPReply(data: data, status: 206, headers: [
                    "Content-Range": "bytes \(start)-\(end)/\(size)", "ETag": etag, "Content-Length": String(data.count)])
            }
            let data = try Data(contentsOf: file)
            return HTTPReply(data: data, status: 200, headers: ["ETag": etag, "Content-Length": String(data.count)])
        }
        return HTTPReply(data: Data(), status: 404)
    }
}

func tempDir(_ name: String = #function) -> URL {
    let url = FileManager.default.temporaryDirectory
        .appendingPathComponent("hapkit-tests-\(name.filter { $0.isLetter })-\(UUID().uuidString.prefix(6))", isDirectory: true)
    try? FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
    return url
}

func footprintMB() -> Double {
    var info = task_vm_info_data_t()
    var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
    let kr = withUnsafeMutablePointer(to: &info) {
        $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
            task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
        }
    }
    return kr == KERN_SUCCESS ? Double(info.phys_footprint) / 1_048_576 : 0
}

// MARK: - Tests

@Suite("The library database: download, diffs, queries", .serialized)
struct LibraryDatabaseTests {
    func setUp(_ shape: SyntheticLibrary.Shape = .init(), chunk: Int = 64 << 10, name: String = #function)
        -> (PlayerDatabase, FakeDatabasePlayer, URL, URL)
    {
        let dir = tempDir(name)
        let playerFile = dir.appendingPathComponent("player-hdd_browse.db")
        try! SyntheticLibrary.build(at: playerFile, shape)
        let fake = FakeDatabasePlayer(file: playerFile, version: shape.version)
        let connection = HAPConnection(host: "192.0.2.10", transport: fake, gate: RequestGate())
        let copyDir = dir.appendingPathComponent("copy", isDirectory: true)
        let db = PlayerDatabase(connection: connection, directory: copyDir, chunkSize: chunk)
        return (db, fake, playerFile, dir)
    }

    @Test func uriIsBuiltAsTheAppBuildsIt() {
        #expect(PlayerDatabase.databaseURI(udn: "ABC", serial: "0", version: -1)
            == "database:ABC?dbType=hdd&dbSerial=0&originalVersion=-1")
        #expect(PlayerDatabase.parseUDN("<x><UDN>uuid:1234-5</UDN></x>") == "1234-5")
        #expect(PlayerDatabase.parseContentRange("bytes 0-99/1000")! == (0, 99, 1000))
    }

    @Test func firstSyncDownloadsInRangesThenIsCurrent() async throws {
        let (db, fake, playerFile, _) = setUp(.init(albums: 40, tracksPerAlbum: 6, artists: 9))
        let stages = Mutex<[PlayerDatabase.Stage]>([])
        let result = try await db.sync { s in stages.withLock { $0.append(s) } }
        #expect(result.fullDownloads == 1)
        #expect(result.kind == "none")  // the confirming round
        let size = try FileManager.default.attributesOfItem(atPath: playerFile.path)[.size] as! Int
        #expect(result.downloadedBytes == Int64(size))
        #expect(fake.rangeRequests == (size + (64 << 10) - 1) / (64 << 10))
        #expect(fake.peak == 1)
        let downloading = stages.withLock { $0 }.compactMap { s -> Int64? in
            if case .downloading(let r, _) = s { return r } else { return nil }
        }
        #expect(downloading.last == Int64(size))
        #expect(downloading == downloading.sorted())
        #expect(stages.withLock { $0 }.contains(.indexing))
        #expect(await db.localState() == (SyntheticLibrary.serial, 1000))
        #expect(try await db.isCurrent())
    }

    @Test func readerAnswersLikeTheRESTAPI() async throws {
        let (db, _, _, _) = setUp(.init(albums: 10, tracksPerAlbum: 6, artists: 4))
        _ = try await db.sync()
        let reader = try LibraryReader(url: await db.fileURL, base: URL(string: "http://192.0.2.10:60200")!)
        let counts = try await reader.counts()
        #expect(counts.albums == 10 && counts.tracks == 60 && counts.artists == 4 && counts.playlists == 1)
        let albums = try await reader.albums()
        #expect(albums.map(\.name) == albums.map(\.name).sorted())
        let first = albums[0]
        #expect(first.trackCount == 6)
        #expect(first.durationSec == (201...206).reduce(0, +))
        #expect(first.imageURL?.absoluteString == "http://192.0.2.10:60200/sony/contentdb/v100/audio/albums/images/cover_art/A0000067")
        let tracks = try await reader.tracks(albumID: first.id)
        #expect(tracks.map { "\($0.discNumber)-\($0.trackNumber)" } == ["1-1", "1-2", "1-3", "2-4", "2-5", "2-6"])
        #expect(tracks[0].format.badge == "FLAC 24/96")
        #expect(try await reader.thumbnail(albumID: first.id) != nil)
        #expect(try await reader.favorites().allSatisfy { $0.favorite == .favorite })
        #expect(try await reader.tracks(playlistID: 1).map(\.id) == [2, 1])  // by position
        #expect(try await reader.searchTracks("track 3 of album 00002").count == 1)
        let artist = try await reader.artists()[0]
        #expect(try await reader.albums(artistID: artist.id).isEmpty == false)
        // An artist's songs, album by album, each album in disc and track order.
        let songs = try await reader.tracks(artistID: artist.id)
        #expect(!songs.isEmpty && songs.allSatisfy { $0.artistID == artist.id })
        let albumsInOrder = songs.compactMap(\.albumID).reduce(into: [Int]()) { if $0.last != $1 { $0.append($1) } }
        #expect(Set(albumsInOrder).count == albumsInOrder.count)  // each album in one run
        #expect(try await reader.artist(named: artist.name)?.id == artist.id)
        #expect(try await reader.artist(named: "Nobody") == nil)
    }

    @Test func aDiffBringsTenNewAlbumsWithoutAFullDownload() async throws {
        let (db, fake, playerFile, dir) = setUp(.init(albums: 20, tracksPerAlbum: 4, artists: 3))
        _ = try await db.sync()
        // Ten albums land on the player: its database and its history both change.
        var entries: [(Int, String, [SQLValue])] = []
        var hid = 1000
        for a in 0..<10 {
            hid += 1
            entries.append((hid, "INSERT INTO FT000A(PROP3601, PROP6844, PROPAA10, PROP7020, PROP7055, PROP7065) VALUES(?,?,?,?,?,?)",
                            [.text(String(9000 + a)), .text("2026"), .text("0"), .text("New \(a)"), .text("Someone"), .text("new \(a)")]))
            hid += 1
            entries.append((hid, """
                INSERT INTO FT0002(PROP3601, PROP304B, PROP3046, PROP3047, PROP3048, PROP304C, PROP1086, PROP7045, PROP7052,
                PROP706F, PROP7070, PROP10E7, PROP08E8, PROP08E9, PROP08EA, PROP58DF, PROP7020, PROP2053, PROP6844, PROP087E,
                PROP10DE, PROPB2BB, PROP207B, PROP7065, PROP7221) VALUES(?,49,0,100,44100,0,0,1,1,0,0,0,0,0,0,1,?,1,2026,0,16,?,0,'n','N')
                """, [.text(String(90000 + a)), .text("New song \(a)"), .text(String(9000 + a))]))
        }
        let player = try SQLiteDB(path: playerFile.path)
        for (_, sql, params) in entries { try player.prepare(sql).run(params) }
        try player.exec("UPDATE FTF0FF SET PROPFFF0 = \(hid) WHERE PROP3601 = 0")
        let history = try SyntheticLibrary.history(at: dir.appendingPathComponent("h.db"), entries)
        fake.state.withLock { $0.version = hid; $0.historyData = history; $0.historyOldest = 1000 }
        let before = fake.rangeRequests

        #expect(try await db.isCurrent() == false)
        let started = ContinuousClock.now
        let result = try await db.sync()
        let took = ContinuousClock.now - started
        #expect(result.applied == 20)
        #expect(result.changedAlbums.isEmpty)  // new albums only: no cover to forget
        #expect(result.fullDownloads == 0)
        #expect(fake.rangeRequests == before)
        #expect(await db.localState().version == hid)
        #expect(took < .seconds(2))
        let reader = try LibraryReader(url: await db.fileURL, base: URL(string: "http://h")!)
        let new = try await reader.album(id: 9003)
        #expect(new?.name == "New 3")
        #expect(new?.trackCount == 1)  // the derived counts were rebuilt with the diff
        #expect(try await reader.counts().albums == 30)
    }

    @Test func aDiffThatTriesSomethingElseIsRefusedAndAFullCopyTaken() async throws {
        let (db, fake, _, dir) = setUp(.init(albums: 5, tracksPerAlbum: 2, artists: 2))
        _ = try await db.sync()
        let history = try SyntheticLibrary.history(at: dir.appendingPathComponent("h.db"), [
            (1001, "UPDATE FT0002 SET PROP3046=PROP3046+1 WHERE PROP3601=?", [.text("1")]),
            (1002, "DROP TABLE FT0002", []),
        ])
        fake.state.withLock { $0.version = 1002; $0.historyData = history; $0.historyOldest = 1000 }
        let result = try await db.sync()
        #expect(result.fullDownloads == 1)  // fell back to the whole file
        let reader = try LibraryReader(url: await db.fileURL, base: URL(string: "http://h")!)
        #expect(try await reader.counts().tracks == 10)
    }

    @Test func aFileThatChangesHalfWayIsDownloadedAgain() async throws {
        let (db, fake, playerFile, _) = setUp(.init(albums: 60, tracksPerAlbum: 5, artists: 3), chunk: 16 << 10)
        fake.state.withLock { $0.changeFileAfterChunks = 2 }
        _ = try await db.sync()
        let size = try FileManager.default.attributesOfItem(atPath: playerFile.path)[.size] as! Int
        let copy = try FileManager.default.attributesOfItem(atPath: await db.fileURL.path)[.size] as! Int
        #expect(copy >= size)  // the copy got its indexes on top
        let reader = try LibraryReader(url: await db.fileURL, base: URL(string: "http://h")!)
        #expect(try await reader.counts().albums == 60)
    }

    @Test func aPlayerWithoutRangesStillWorks() async throws {
        let (db, fake, _, _) = setUp(.init(albums: 8, tracksPerAlbum: 2, artists: 2))
        fake.state.withLock { $0.honourRanges = false }
        let result = try await db.sync()
        #expect(result.fullDownloads == 1)
        #expect(fake.rangeRequests == 0)
    }

    @Test func theAutomaticListsComeFromTheCopy() async throws {
        let dir = tempDir()
        let file = dir.appendingPathComponent("hdd_browse.db")
        try SyntheticLibrary.build(at: file, .init(albums: 6, tracksPerAlbum: 3, artists: 2))
        let db = try SQLiteDB(path: file.path)
        // Plays: track 4 five times (last played first), track 9 twice, track 2 once (most recent).
        try db.exec("UPDATE FT0002 SET PROP3046 = 5, PROPAA0E = 10 WHERE PROP3601 = 4")
        try db.exec("UPDATE FT0002 SET PROP3046 = 2, PROPAA0E = 20 WHERE PROP3601 = 9")
        try db.exec("UPDATE FT0002 SET PROP3046 = 1, PROPAA0E = 30 WHERE PROP3601 = 2")
        try PlayerDatabase.index(file)
        let reader = try LibraryReader(url: file, base: URL(string: "http://h")!)
        #expect(try await reader.mostPlayed().map(\.id) == [4, 9, 2])
        #expect(try await reader.recentlyPlayed().map(\.id) == [2, 9, 4])
        #expect(try await reader.newlyAdded(limit: 3).map(\.id) == [18, 17, 16])
        let least = try await reader.leastPlayed(limit: 18)
        #expect(least.prefix(15).allSatisfy { ![2, 4, 9].contains($0.id) })  // never played first
        #expect(least.suffix(3).map(\.id) == [2, 9, 4])
    }

    /// The owner's library size: 5,833 albums, 22,096 artists, ~80,000 tracks.
    @Test func realSizeLibraryLoadsFast() async throws {
        let dir = tempDir()
        defer { try? FileManager.default.removeItem(at: dir) }
        let file = dir.appendingPathComponent("hdd_browse.db")
        try SyntheticLibrary.build(at: file, .init(albums: 5833, tracksPerAlbum: 14, artists: 22096))
        try PlayerDatabase.index(file)
        let reader = try LibraryReader(url: file, base: URL(string: "http://h")!)
        _ = try await reader.counts()  // first open
        let started = ContinuousClock.now
        let albums = try await reader.albums()
        let artists = try await reader.artists()
        let took = ContinuousClock.now - started
        print("real-size load: \(albums.count) albums + \(artists.count) artists in \(took)")
        #expect(albums.count == 5833)
        #expect(artists.count == 22096)
        #expect(took < .milliseconds(300))
        let t0 = ContinuousClock.now
        let tracks = try await reader.tracks(albumID: albums[2000].id)
        let albumTook = ContinuousClock.now - t0
        print("one album's tracks: \(albumTook)")
        #expect(tracks.count == 14)
        #expect(albumTook < .milliseconds(20))
    }

    /// Building the cache at the real size (a 60 MB file, in 4 MB ranges) stays
    /// within a memory budget: the file streams to disk, nothing holds it whole.
    @Test func realSizeSyncStaysWithinAMemoryBudget() async throws {
        let shape = SyntheticLibrary.Shape(albums: 5833, tracksPerAlbum: 14, artists: 22096, padBytes: 30 << 20)
        let (db, fake, playerFile, dir) = setUp(shape, chunk: PlayerDatabase.defaultChunk)
        defer { try? FileManager.default.removeItem(at: dir) }
        let size = try FileManager.default.attributesOfItem(atPath: playerFile.path)[.size] as! Int
        #expect(size > 55 << 20)
        let baseline = footprintMB()
        let peak = Mutex(baseline)
        let sampling = Mutex(true)
        let sampler = Thread {
            while sampling.withLock({ $0 }) {
                let now = footprintMB()
                peak.withLock { $0 = max($0, now) }
                usleep(5_000)
            }
        }
        sampler.start()
        let result = try await db.sync()
        let reader = try LibraryReader(url: await db.fileURL, base: URL(string: "http://h")!)
        let albums = try await reader.albums()
        let artists = try await reader.artists()
        sampling.withLock { $0 = false }
        let growth = peak.withLock { $0 } - baseline
        print("real-size sync: \(size >> 20) MB in \(fake.rangeRequests) ranges, \(albums.count) albums, \(artists.count) artists, peak growth \(Int(growth)) MB")
        #expect(result.fullDownloads == 1)
        #expect(albums.count == 5833)
        #expect(growth < 60, "memory grew by \(Int(growth)) MB while building the cache")
    }
}
