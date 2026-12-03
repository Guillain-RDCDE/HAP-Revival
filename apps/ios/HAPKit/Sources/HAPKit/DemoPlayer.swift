import Foundation
import Synchronization

/// An imaginary HAP inside the app: the demo mode ("Try without a player"),
/// for App Review and for anyone curious without a Sony HAP at hand.
///
/// It is an `HTTPTransport`: the app talks to it exactly as it talks to a real
/// player (JSON-RPC, the REST library, the database download, the covers), so
/// every screen and every control works as it does for real. Nothing leaves
/// the device — no socket is opened, the host name is a reserved `.invalid`
/// one that cannot resolve.
///
/// Behaviour follows the project's mock (`tools/mock_hap.py`,
/// `apps/ios/Tools/demo_player.py`): an HAP-S1 (a real volume stage and tone
/// controls), a play queue that moves on by itself, standby, sound settings,
/// the sleep timer, favourites and playlists. The library is a small invented
/// one (`Tools/make_demo_library.py`): its database, in the player's own
/// schema, is copied to `workDirectory` at start and changed there by the
/// favourite and playlist calls, so the app's next check sees the change, as
/// with a real player.
public final class DemoPlayer: HTTPTransport, Sendable {
    /// The host the app connects to for the demo. `.invalid` never resolves (RFC 2606).
    public static let host = "demo.hap-revival.invalid"
    public static let model = "HAP-S1"
    public static func isDemo(host: String?) -> Bool { host == Self.host }

    struct Playback: Sendable {
        var power = "active"
        var playing = true
        var basePosition: Double = 0
        var since = Date()
        var queue: [Int] = []
        var index = 0
        var queueID = 70
        var queueVersion = 7
        var shuffle = "off"
        var repeatMode = "off"
        var volume = 32
        var mute = "off"
        var sound: [(String, String)] = [
            ("dseeHX", "auto"), ("dsee", "off"), ("gaplessPlayback", "auto"), ("toneControlBass", "0"),
            ("toneControlTreble", "0"), ("toneControlBypass", "on"), ("volumeNormalization", "off"),
        ]
        var sleepSeconds = -1
        var sleepSetAt: Date?
        var downloadsServed = 0
    }

    struct TrackRow: Sendable {
        var id: Int, title: String, artistID: Int, artist: String, albumID: Int, album: String, albumArtist: String
        var duration: Int, number: Int, disc: Int, year: Int, codec: Int, rate: Int, bits: Int, bitrate: Int, favorite: Int
    }

    private let state: Mutex<Playback>
    /// The library's tracks by id: names and durations never change in the demo.
    private let tracks: [Int: TrackRow]
    private let accents: [Int: [Int]]
    public let databaseURL: URL
    private let coversURL: URL
    /// How long the first library download takes (the first-run record is part of the tour).
    private let firstDownload: Duration
    private let latency: Duration

    /// The library's serial, as its database records it.
    public let serial: String
    public static let udn = "00000000-0000-1010-8000-00DE00DE00DE"

    /// - Parameters:
    ///   - resources: the folder made by `Tools/make_demo_library.py` (`hdd_browse.db`, `covers/`, `demo.json`).
    ///   - workDirectory: where the demo keeps its own changing copy of the database.
    public init(resources: URL, workDirectory: URL, firstDownload: Duration = .seconds(4), latency: Duration = .milliseconds(40)) throws {
        try FileManager.default.createDirectory(at: workDirectory, withIntermediateDirectories: true)
        let db = workDirectory.appendingPathComponent("hdd_browse.db")
        try? FileManager.default.removeItem(at: db)
        try FileManager.default.copyItem(at: resources.appendingPathComponent("hdd_browse.db"), to: db)
        databaseURL = db
        coversURL = resources.appendingPathComponent("covers")
        self.firstDownload = firstDownload
        self.latency = latency

        let meta = (try? PayloadDecoding.json(from: Data(contentsOf: resources.appendingPathComponent("demo.json")))) ?? .null
        var accents: [Int: [Int]] = [:]
        for (k, v) in meta["accents"].object ?? [:] { if let id = Int(k) { accents[id] = (v.array ?? []).compactMap(\.int) } }
        self.accents = accents

        let rows = try Self.readTracks(db)
        serial = (try? SQLiteDB(path: db.path, readOnly: true).rows("SELECT PROPFFF1 FROM FTF0FF WHERE PROP3601 = 1") { $0.text(0) })?.first ?? ""
        guard !rows.isEmpty else { throw HAPError.decoding("the demo library is empty") }
        tracks = Dictionary(uniqueKeysWithValues: rows.map { ($0.id, $0) })

        // What plays at start: the album and track demo.json names, part-way in.
        var playback = Playback()
        let startAlbum = meta["start"].int("album")
        let albumIDs = rows.filter { $0.albumID == startAlbum }.sorted { ($0.disc, $0.number) < ($1.disc, $1.number) }.map(\.id)
        playback.queue = albumIDs.isEmpty ? [rows[0].id] : albumIDs
        playback.index = min(max(0, meta["start"].int("index")), playback.queue.count - 1)
        playback.basePosition = Double(meta["start"].int("position"))
        state = Mutex(playback)
    }

    static func readTracks(_ url: URL) throws -> [TrackRow] {
        let db = try SQLiteDB(path: url.path, readOnly: true)
        return try db.rows("""
            SELECT t.PROP3601, t.PROP7020, t.PROP7052, r.PROP7020, t.PROPB2BB, a.PROP7020, a.PROP7055, t.PROP3047,
                   t.PROP2053, t.PROP10A3, t.PROP6844, t.PROP304B, t.PROP3048, t.PROP10DE, t.PROP304C, t.PROP087E
            FROM FT0002 t LEFT JOIN FT000A a ON a.PROP3601 = t.PROPB2BB LEFT JOIN FT5202 r ON r.PROP3601 = t.PROP7052
            ORDER BY t.PROP3601
            """) {
            TrackRow(id: $0.int(0), title: $0.text(1), artistID: $0.int(2), artist: $0.text(3), albumID: $0.int(4),
                     album: $0.text(5), albumArtist: $0.text(6), duration: $0.int(7), number: $0.int(8), disc: max(1, $0.int(9)),
                     year: $0.int(10), codec: $0.int(11), rate: $0.int(12), bits: $0.int(13), bitrate: $0.int(14), favorite: $0.int(15))
        }
    }

    // MARK: HTTPTransport

    public func send(_ request: URLRequest) async throws -> (Data, Int) {
        let reply = try await exchange(request)
        return (reply.data, reply.status)
    }

    public func exchange(_ request: URLRequest) async throws -> HTTPReply {
        guard let url = request.url else { return HTTPReply(data: Data(), status: 400) }
        if latency > .zero { try? await Task.sleep(for: latency) }
        let path = url.path
        if request.httpMethod == "POST" {
            let body = (try? PayloadDecoding.json(from: request.httpBody ?? Data())) ?? .null
            if path == "/sony/notification/status" { return Self.json(["timeout": 300]) }
            guard path.hasPrefix("/sony/") else { return HTTPReply(data: Data(), status: 404) }
            let service = String(path.dropFirst("/sony/".count))
            return rpc(service: service, body: body, host: url.host ?? Self.host)
        }
        if path == "/hap.xml" {
            let xml = "<?xml version=\"1.0\"?><root><device><friendlyName>\(Self.model)</friendlyName><UDN>uuid:\(Self.udn)</UDN></device></root>"
            return HTTPReply(data: Data(xml.utf8), status: 200, headers: ["Content-Type": "text/xml"])
        }
        if path.hasPrefix("/sony/database/storage/") {
            return try await databaseFile(request)
        }
        if path.contains("/cover_art/") {
            let file = coversURL.appendingPathComponent(url.lastPathComponent + ".jpg")
            guard let data = try? Data(contentsOf: file) else { return HTTPReply(data: Data(), status: 404) }
            return HTTPReply(data: data, status: 200, headers: ["Content-Type": "image/jpeg"])
        }
        if path.hasPrefix(HAPLibrary.basePath + "/") {
            let rest = String(path.dropFirst(HAPLibrary.basePath.count + 1))
            var query: [String: String] = [:]
            for item in URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? [] { query[item.name] = item.value }
            guard let payload = library(rest, query: query, host: url.host ?? Self.host) else {
                return HTTPReply(data: Data(), status: 404)
            }
            return Self.json(payload)
        }
        return HTTPReply(data: Data(), status: 404)
    }

    static func json(_ value: JSON, status: Int = 200) -> HTTPReply {
        HTTPReply(data: PayloadDecoding.data(from: value), status: status, headers: ["Content-Type": "application/json"])
    }

    // MARK: JSON-RPC

    private struct RPCError: Error { let code: Int; let message: String }

    func rpc(service: String, body: JSON, host: String) -> HTTPReply {
        let method = body.string("method")
        let p0 = body["params"][0]
        let data = body.string("data")
        do {
            let result = try dispatch(service: service, method: method, p0: p0, data: data, host: host)
            let wrapped: JSON = result.map { JSON.array([$0]) } ?? JSON.array([])
            return Self.json(["id": body["id"].isNull ? 1 : body["id"], "result": wrapped])
        } catch let e as RPCError {
            return Self.json(["id": 1, "error": [.number(Double(e.code)), .string(e.message)]])
        } catch {
            return Self.json(["id": 1, "error": [1, "Any"]])
        }
    }

    /// The method's result (before the player's one-element wrapping), nil for `result: []`.
    private func dispatch(service: String, method: String, p0: JSON, data: String, host: String) throws -> JSON? {
        switch (service, method) {
        case ("system", "getSystemInformation"):
            return ["product": "HAP", "model": .string(Self.model), "name": "HAP Revival demo", "version": "0019404R",
                    "macAddr": "", "serial": "DEMO", "language": "eng", "region": "EUR"]
        case ("system", "getPowerStatus"):
            return state.withLock { (s: inout Playback) -> JSON in tick(&s); return ["status": .string(s.power), "standbyDetail": ""] }
        case ("system", "setPowerStatus"):
            state.withLock { s in
                tick(&s)
                freeze(&s)
                s.power = ["off", "standby"].contains(p0.string("status")) ? "standby" : "active"
            }
            return nil
        case ("system", "getSleepTimer"):
            return state.withLock { (s: inout Playback) -> JSON in
                tick(&s)
                let on = s.sleepSetAt != nil
                let remain = on ? max(0, s.sleepSeconds - Int(Date().timeIntervalSince(s.sleepSetAt!))) : -1
                return ["status": on ? "on" : "off", "remainTimerSec": .number(Double(remain)),
                        "sleepTimerSec": .number(Double(s.sleepSeconds)), "candidateStatus": ["on", "off"],
                        "candidateSec": [600, 1200, 1800, 2400, 3000, 3600, 5400, 7200]]
            }
        case ("system", "setSleepTimer"):
            state.withLock { s in
                if p0.string("status") == "on", let sec = p0["sleepTimerSec"].int, sec > 0 {
                    s.sleepSeconds = sec; s.sleepSetAt = Date()
                } else {
                    s.sleepSeconds = -1; s.sleepSetAt = nil
                }
            }
            return nil
        case ("audio", "getSoundSettings"):
            let sound = state.withLock { $0.sound }
            return .array(sound.map { target, value in
                ["target": .string(target), "currentValue": .string(value), "candidate": .array(Self.candidates(target))]
            })
        case ("audio", "setSoundSettings"):
            state.withLock { s in
                for item in p0["settings"].array ?? [] {
                    if let i = s.sound.firstIndex(where: { $0.0 == item.string("target") }) { s.sound[i].1 = item.string("value") }
                }
            }
            return nil
        case ("audio", "getVolumeInformation"):
            return state.withLock { (s: inout Playback) -> JSON in
                ["target": "", "volume": .number(Double(s.volume)), "minVolume": 0, "maxVolume": 74, "step": 0,
                 "mute": .string(s.mute)]
            }
        case ("audio", "setAudioVolume"):
            let text = p0.string("volume")
            try state.withLock { s in
                if text == "+1" || text == "-1" {
                    s.volume = min(74, max(0, s.volume + (text == "+1" ? 1 : -1)))
                } else if let v = Int(text), v >= 0 {
                    s.volume = min(74, v)
                } else {
                    throw RPCError(code: 3, message: "illegal Argument")
                }
            }
            return 0
        case ("audio", "setAudioMute"):
            state.withLock { s in
                let wanted = p0.string("mute")
                s.mute = wanted == "toggle" ? (s.mute == "on" ? "off" : "on") : (wanted == "on" ? "on" : "off")
            }
            return nil
        case ("avContent", "getPlayingContentInfo"):
            return nowPlaying(host: host)
        case ("avContent", "pausePlayingContent"):
            state.withLock { s in tick(&s); freeze(&s); s.playing.toggle() }
            return nil
        case ("avContent", "setPlayNextContent"):
            state.withLock { s in tick(&s); step(&s, by: 1) }
            return nil
        case ("avContent", "setPlayPreviousContent"):
            state.withLock { s in
                tick(&s)
                if position(s) > 3 { s.basePosition = 0; s.since = Date() } else { step(&s, by: -1) }
            }
            return nil
        case ("avContent", "setPlayContent"):
            state.withLock { s in
                tick(&s)
                if let pos = p0["positionSec"].double {
                    let duration = Double(tracks[current(s)]?.duration ?? 0)
                    s.basePosition = max(0, min(pos, duration)); s.since = Date()
                }
            }
            return nil
        case ("avContent", "createPlayingListAndQuickPlay"):
            let uri = p0.string("uri")
            guard uri.hasPrefix("audio:track?id="), let id = NowPlaying.id(in: uri, scheme: "audio:track?id="),
                  tracks[id] != nil else {
                return ["playbackControlMode": p0["playbackControlMode"], "uri": "audio:playinglist?id=0"]
            }
            return state.withLock { (s: inout Playback) -> JSON in
                s.queue = [id]; s.index = 0; s.queueID += 1; s.queueVersion += 1
                s.basePosition = 0; s.since = Date(); s.playing = true; s.power = "active"
                return ["playbackControlMode": p0["playbackControlMode"], "uri": .string("audio:playinglist?id=\(s.queueID)")]
            }
        case ("avContent", "createPlaylist"):
            let form = Self.form(data)
            if let list = form["playingListId"].flatMap(Int.init) {
                let ids = Self.ints(form["trackIds"]).filter { tracks[$0] != nil }
                state.withLock { s in
                    let playing = current(s)
                    s.queue = ids.isEmpty ? s.queue : ids
                    s.queueID = list; s.queueVersion += 1
                    s.index = s.queue.firstIndex(of: playing) ?? 0
                }
                return [:]
            }
            let name = p0.string("name")
            let ids = Self.ints(form["trackIds"]).filter { tracks[$0] != nil }
            let id = try writeDatabase { db -> Int in
                let next = (try db.scalarInt("SELECT max(PROP3601) FROM FTF003") ?? 0) + 1
                try db.prepare("INSERT INTO FTF003(PROP3601, PROP7020, PROP106E, PROPAA70, PROP7065, PROP7221) VALUES(?,?,?,0,?,?)")
                    .run([.int(next), .text(name), .int(ids.count), .text(name.lowercased()), .text(String(name.prefix(1)).uppercased())])
                for (i, t) in ids.enumerated() { try db.prepare("INSERT INTO FTF004 VALUES(?,?,?)").run([.int(t), .int(next), .int(i)]) }
                return next
            }
            return ["uri": .string(PlaylistEditor.listURI(id: id, version: 0))]
        case ("avContent", "updatePlaylist"):
            guard let parsed = PlaylistEditor.parseListURI(p0.string("uri")) else { throw RPCError(code: 3, message: "illegal Argument") }
            let (id, version) = (parsed.id, parsed.version)
            let newVersion = try writeDatabase { db -> Int in
                guard let current = try db.scalarInt("SELECT PROPAA70 FROM FTF003 WHERE PROP3601 = ?", [.int(id)]),
                      current == version else { throw RPCError(code: 1, message: "Any") }
                var list = try db.rows("SELECT PROP3601 FROM FTF004 WHERE PROP3006 = ? ORDER BY PROP2053", [.int(id)]) { $0.int(0) }
                Self.edit(&list, data: data)
                try db.prepare("DELETE FROM FTF004 WHERE PROP3006 = ?").run([.int(id)])
                for (i, t) in list.enumerated() { try db.prepare("INSERT INTO FTF004 VALUES(?,?,?)").run([.int(t), .int(id), .int(i)]) }
                try db.prepare("UPDATE FTF003 SET PROPAA70 = ?, PROP106E = ? WHERE PROP3601 = ?").run([.int(version + 1), .int(list.count), .int(id)])
                return version + 1
            }
            return ["uri": .string(PlaylistEditor.listURI(id: id, version: newVersion))]
        case ("avContent", "deletePlaylist"):
            if let id = PlaylistEditor.parseListURI(p0.string("uri"))?.id {
                try writeDatabase { db in
                    try db.prepare("DELETE FROM FTF004 WHERE PROP3006 = ?").run([.int(id)])
                    try db.prepare("DELETE FROM FTF003 WHERE PROP3601 = ?").run([.int(id)])
                }
            }
            return nil
        case ("avContent", "editContentInfo"):
            for target in p0["target"].array ?? [] where target.string("tagUri") == "meta:favorite" {
                guard let id = NowPlaying.id(in: target.string("uri"), scheme: "audio:track?id=") else { continue }
                let value = target.string("value") == "favorite" ? 1 : (target.string("value") == "dislike" ? 2 : 0)
                try writeDatabase { db in try db.prepare("UPDATE FT0002 SET PROP087E = ? WHERE PROP3601 = ?").run([.int(value), .int(id)]) }
            }
            return nil
        case ("avContent", "setRepeatType"):
            state.withLock { $0.repeatMode = p0.string("type", default: "off") }
            return nil
        case ("avContent", "setShuffleType"):
            state.withLock { $0.shuffle = p0.string("type", default: "off") }
            return nil
        case ("database", "checkSameDatabase"), ("database", "downloadByDiff"):
            let q = Self.form(String(p0.string("uri").split(separator: "?", maxSplits: 1).last ?? ""))
            let current = (try? currentVersion()) ?? 0
            let same = q["dbSerial"] == serial && Int(q["originalVersion"] ?? "") == current
            if method == "checkSameDatabase" {
                return ["isSameVersion": .bool(same), "type": same ? "none" : "all", "isSameName": .bool(q["dbSerial"] == serial)]
            }
            return ["dbType": .string(q["dbType"] ?? ""), "type": same ? "none" : "all",
                    "location": same ? "" : .string("http://\(host):\(HAPPort.api)/sony/database/storage/hdd_browse.db")]
        default:
            throw RPCError(code: 12, message: "No Such Method")
        }
    }

    static func candidates(_ target: String) -> [JSON] {
        if target.hasPrefix("toneControl"), target != "toneControlBypass" {
            return [["min": -10, "max": 10, "step": 1, "isAvailable": true]]
        }
        let values = ["oversampling": ["precision", "normal"], "dsdRemastering": ["on", "off"], "toneControlBypass": ["on", "off"]][target]
            ?? ["auto", "off"]
        return values.map { ["value": .string($0), "isAvailable": true, "min": -1, "max": -1, "step": -1] }
    }

    // MARK: Playback clock

    private func current(_ s: Playback) -> Int { s.queue.indices.contains(s.index) ? s.queue[s.index] : (s.queue.first ?? 0) }

    private func position(_ s: Playback) -> Double {
        guard s.playing, s.power == "active" else { return s.basePosition }
        return s.basePosition + Date().timeIntervalSince(s.since)
    }

    private func freeze(_ s: inout Playback) {
        s.basePosition = position(s)
        s.since = Date()
    }

    private func step(_ s: inout Playback, by delta: Int) {
        guard !s.queue.isEmpty else { return }
        if s.shuffle != "off", delta > 0, s.queue.count > 1 {
            var next = s.index
            while next == s.index { next = Int.random(in: 0..<s.queue.count) }
            s.index = next
        } else {
            s.index = (s.index + delta + s.queue.count) % s.queue.count
        }
        s.basePosition = 0
        s.since = Date()
        s.playing = true
    }

    /// Time passes: the track ends and the next one starts; the sleep timer runs out.
    private func tick(_ s: inout Playback) {
        if let set = s.sleepSetAt, Date().timeIntervalSince(set) >= Double(s.sleepSeconds) {
            freeze(&s)
            s.power = "standby"; s.sleepSetAt = nil; s.sleepSeconds = -1
        }
        var guardCount = 0
        while s.playing, s.power == "active", let t = tracks[current(s)], t.duration > 0, position(s) >= Double(t.duration), guardCount < 500 {
            let overflow = position(s) - Double(t.duration)
            if s.repeatMode != "one" { step(&s, by: 1) }
            s.basePosition = overflow
            s.since = Date()
            guardCount += 1
        }
    }

    private func nowPlaying(host: String) -> JSON {
        state.withLock { (s: inout Playback) -> JSON in
            tick(&s)
            guard s.power == "active", let t = tracks[current(s)] else { return ["state": "STOPPED"] }
            let pos = min(position(s), Double(t.duration))
            let accent = accents[t.albumID] ?? [120, 120, 130]
            let base = "http://\(host):\(HAPPort.api)\(HAPLibrary.basePath)"
            return [
                "title": .string(t.title), "artist": .string(t.artist), "albumName": .string(t.album), "composer": "",
                "uri": .string("audio:track?id=\(t.id)"), "albumID": .string("audio:album?id=\(t.albumID)"),
                "playlistUri": .string("audio:playinglist?id=\(s.queueID)"), "storageUri": "storage:internal",
                "durationSec": .number(Double(t.duration)), "positionSec": .number((pos * 10).rounded() / 10),
                "durationMsec": .number(Double(t.duration * 1000)), "positionMsec": .number((pos * 1000).rounded()),
                "state": s.playing ? "PLAYING" : "PAUSED_PLAYBACK",
                "shuffleType": .string(s.shuffle), "repeatType": .string(s.repeatMode), "playbackControlMode": "track",
                "playlistModifiedVersion": .number(Double(s.queueVersion)), "favoriteType": .string(Self.favorite(currentFavorite(t.id))),
                "listCount": .number(Double(s.queue.count)), "listIndex": .number(Double(s.index)),
                "coverArtUrl": .string(base + "/audio/albums/images/cover_art/" + Self.coverID(t.albumID)),
                "backgroundColorR": .number(Double(accent.first ?? 120)), "backgroundColorG": .number(Double(accent.dropFirst().first ?? 120)),
                "backgroundColorB": .number(Double(accent.dropFirst(2).first ?? 130)), "backgroundColorA": 255,
                "audioInfo": [["codec": .string(Self.codecName(t)), "frequency": .string(String(t.rate)),
                               "bandwidth": .string(String(t.bits)), "bitrate": .string(String(t.bitrate))]],
            ]
        }
    }

    private func currentFavorite(_ id: Int) -> Int {
        (try? SQLiteDB(path: databaseURL.path, readOnly: true).scalarInt("SELECT PROP087E FROM FT0002 WHERE PROP3601 = ?", [.int(id)])) ?? 0
    }

    static func favorite(_ v: Int) -> String { v == 1 ? "favorite" : (v == 2 ? "dislike" : "normal") }
    static func coverID(_ albumID: Int) -> String { "A" + String(format: "%07X", albumID) }
    static func codecName(_ t: TrackRow) -> String {
        if t.rate >= 2_000_000 { return "dsd" }
        return LibraryReader.codecs[t.codec].flatMap { $0.isEmpty ? nil : $0 } ?? "flac"
    }

    // MARK: The database

    private func currentVersion() throws -> Int {
        try SQLiteDB(path: databaseURL.path, readOnly: true).scalarInt("SELECT PROPFFF0 FROM FTF0FF WHERE PROP3601 = 0") ?? 0
    }

    /// A change to the library: made in the demo's copy, whose version moves on,
    /// so the app's next check downloads it again (a few hundred kilobytes, in-process).
    @discardableResult
    private func writeDatabase<T>(_ body: (SQLiteDB) throws -> T) throws -> T {
        let db = try SQLiteDB(path: databaseURL.path)
        return try db.transaction {
            let out = try body(db)
            try db.exec("UPDATE FTF0FF SET PROPFFF0 = PROPFFF0 + 1 WHERE PROP3601 = 0")
            return out
        }
    }

    /// The file, in byte ranges. The first download of a session is paced so the
    /// first-run record can be seen filling; later ones are instant.
    private func databaseFile(_ request: URLRequest) async throws -> HTTPReply {
        guard request.url?.lastPathComponent == "hdd_browse.db", let data = try? Data(contentsOf: databaseURL) else {
            return HTTPReply(data: Data(), status: 404)
        }
        let first = state.withLock { $0.downloadsServed == 0 }
        let etag = "\"\(data.count)-\((try? currentVersion()) ?? 0)\""
        guard let range = request.value(forHTTPHeaderField: "Range"), range.hasPrefix("bytes="),
              request.value(forHTTPHeaderField: "If-Range").map({ $0 == etag }) ?? true else {
            state.withLock { $0.downloadsServed += 1 }
            return HTTPReply(data: data, status: 200, headers: ["ETag": etag, "Content-Length": String(data.count)])
        }
        let bounds = range.dropFirst(6).split(separator: "-", omittingEmptySubsequences: false)
        let start = Int(bounds.first ?? "") ?? 0
        var end = min(Int(bounds.dropFirst().first ?? "") ?? data.count - 1, data.count - 1)
        if first {
            // About twenty ranges over `firstDownload`, after a short "preparing" pause.
            let chunk = max(16_384, data.count / 20)
            end = min(end, start + chunk - 1)
            let steps = Double(max(1, data.count / chunk))
            if start == 0 { try? await Task.sleep(for: firstDownload / 4) }
            try? await Task.sleep(for: firstDownload * (0.75 / steps))
        }
        guard start < data.count, start <= end else { return HTTPReply(data: Data(), status: 416) }
        if end == data.count - 1 { state.withLock { $0.downloadsServed += 1 } }
        return HTTPReply(data: data.subdata(in: start..<(end + 1)), status: 206, headers: [
            "Content-Range": "bytes \(start)-\(end)/\(data.count)", "ETag": etag, "Accept-Ranges": "bytes",
        ])
    }

    // MARK: The REST library

    private func library(_ path: String, query: [String: String], host: String) -> JSON? {
        let parts = path.split(separator: "/").map(String.init)
        let base = "http://\(host):\(HAPPort.api)\(HAPLibrary.basePath)"
        guard let db = try? SQLiteDB(path: databaseURL.path, readOnly: true) else { return nil }
        let favs = Dictionary(uniqueKeysWithValues: ((try? db.rows("SELECT PROP3601, PROP087E, PROP3046, PROPAA0E FROM FT0002") {
            ($0.int(0), ($0.int(1), $0.int(2), $0.int(3)))
        }) ?? []).map { ($0.0, $0.1) })
        let all = tracks.values.sorted { ($0.albumID, $0.disc, $0.number) < ($1.albumID, $1.disc, $1.number) }
        func trackJSON(_ t: TrackRow) -> JSON {
            let siblings = all.filter { $0.albumID == t.albumID }
            return [
                "trackid": .number(Double(t.id)), "name": .string(t.title), "duration": .number(Double(t.duration)),
                "track_number": .number(Double(t.number)), "disk_number": .number(Double(t.disc)),
                "release_date": .string(String(t.year)), "number_of_plays": .number(Double(favs[t.id]?.1 ?? 0)),
                "favorite_type": .string(Self.favorite(favs[t.id]?.0 ?? 0)), "playable": "true",
                "url": .string("\(base)/audio/tracks/\(t.id)"),
                "codec": ["codec_type": .string(Self.codecName(t)), "sample_rate": .number(Double(t.rate)),
                          "bit_width": .number(Double(t.bits)), "bit_rate": .number(Double(t.bitrate))],
                "artist": ["artistid": .number(Double(t.artistID)), "name": .string(t.artist)],
                "album": albumJSON(t.albumID, siblings),
            ]
        }
        func albumJSON(_ id: Int, _ siblings: [TrackRow]) -> JSON {
            let first = siblings.first
            return [
                "albumid": .number(Double(id)), "name": .string(first?.album ?? ""), "url": .string("\(base)/audio/albums/\(id)"),
                "release_date": .string(String(first?.year ?? 0)), "number_of_tracks": .number(Double(siblings.count)),
                "duration": .number(Double(siblings.reduce(0) { $0 + $1.duration })),
                "album_artist": ["name": .string(first?.albumArtist ?? "")],
                "image": ["url": .string("\(base)/audio/albums/images/cover_art/\(Self.coverID(id))")],
            ]
        }
        func page(_ items: [JSON], _ key: String) -> JSON {
            let offset = max(0, Int(query["offset"] ?? "") ?? 0)
            let limit = max(1, Int(query["limit"] ?? "") ?? 200)
            let window = Array(items.dropFirst(offset).prefix(limit))
            return [key: .array(window), "paging": ["offset": .number(Double(offset)), "limit": .number(Double(limit)),
                                                     "total": .number(Double(items.count)),
                                                     "next": offset + limit < items.count ? "more" : "", "previous": ""]]
        }
        let albumIDs = Array(Set(all.map(\.albumID))).sorted()
        let byAlbum = Dictionary(grouping: all, by: \.albumID)
        let artists = Dictionary(all.map { ($0.artistID, $0.artist) }, uniquingKeysWith: { a, _ in a })
        func artistJSON(_ id: Int) -> JSON {
            ["artistid": .number(Double(id)), "name": .string(artists[id] ?? ""),
             "number_of_tracks": .number(Double(all.filter { $0.artistID == id }.count))]
        }
        let playlists: [(Int, String, Int)] = (try? db.rows("SELECT PROP3601, PROP7020, PROPAA70 FROM FTF003 ORDER BY PROP3601") {
            ($0.int(0), $0.text(1), $0.int(2))
        }) ?? []
        func listTracks(_ id: Int) -> [Int]? {
            switch id {
            case -1: return all.map(\.id).sorted(by: >)
            case -2: return all.filter { (favs[$0.id]?.1 ?? 0) > 0 }.sorted { (favs[$0.id]?.1 ?? 0) > (favs[$1.id]?.1 ?? 0) }.map(\.id)
            case -3: return all.sorted { (favs[$0.id]?.1 ?? 0) < (favs[$1.id]?.1 ?? 0) }.prefix(30).map(\.id)
            case -4: return all.filter { (favs[$0.id]?.2 ?? 0) > 0 }.sorted { (favs[$0.id]?.2 ?? 0) > (favs[$1.id]?.2 ?? 0) }.map(\.id)
            default:
                guard playlists.contains(where: { $0.0 == id }) else { return nil }
                return (try? db.rows("SELECT PROP3601 FROM FTF004 WHERE PROP3006 = ? ORDER BY PROP2053", [.int(id)]) { $0.int(0) }) ?? []
            }
        }

        switch parts.count {
        case 2 where parts == ["audio", "albums"]:
            return page(albumIDs.map { albumJSON($0, byAlbum[$0] ?? []) }, "albums")
        case 2 where parts == ["audio", "artists"]:
            return page(artists.keys.sorted().map(artistJSON), "artists")
        case 2 where parts == ["audio", "tracks"]:
            return page(all.map(trackJSON), "tracks")
        case 2 where parts == ["audio", "playlists"]:
            let autos: [JSON] = [(-1, "Newly Added"), (-2, "Most Played"), (-3, "Least Played"), (-4, "Recently Played")].map {
                ["playlistid": .number(Double($0.0)), "name": .string($0.1), "number_of_tracks": .number(Double(listTracks($0.0)?.count ?? 0)), "version": 0]
            }
            let own: [JSON] = playlists.map {
                ["playlistid": .number(Double($0.0)), "name": .string($0.1), "number_of_tracks": .number(Double(listTracks($0.0)?.count ?? 0)),
                 "version": .number(Double($0.2))]
            }
            return page(autos + own, "playlists")
        case 2 where parts == ["services", "favorite"], 3 where parts == ["services", "favorite", "tracks"]:
            return page(all.filter { favs[$0.id]?.0 == 1 }.map(trackJSON), "tracks")
        case 3 where parts[0] == "audio":
            guard let id = Int(parts[2]) else { return nil }
            switch parts[1] {
            case "albums": return byAlbum[id].map { JSON.object(["albums": .array([albumJSON(id, $0)])]) } ?? JSON.object([:])
            case "tracks": return tracks[id].map { JSON.object(["tracks": .array([trackJSON($0)])]) } ?? JSON.object([:])
            case "artists": return artists[id] != nil ? JSON.object(["artists": .array([artistJSON(id)])]) : JSON.object([:])
            default: return nil
            }
        case 4 where parts[0] == "audio" && parts[3] == "tracks":
            guard let id = Int(parts[2]) else { return nil }
            if parts[1] == "albums" { return byAlbum[id].map { page($0.reversed().map(trackJSON), "tracks") } ?? JSON.object([:]) }
            if parts[1] == "playlists" { return listTracks(id).map { page($0.compactMap { tracks[$0] }.map(trackJSON), "tracks") } ?? JSON.object([:]) }
            return nil
        case 4 where parts[0] == "audio" && parts[1] == "artists" && parts[3] == "albums":
            guard let id = Int(parts[2]) else { return nil }
            let ids = Array(Set(all.filter { $0.artistID == id }.map(\.albumID))).sorted()
            return page(ids.map { albumJSON($0, byAlbum[$0] ?? []) }, "albums")
        default:
            return nil
        }
    }

    // MARK: Form payloads

    static func form(_ text: String) -> [String: String] {
        var out: [String: String] = [:]
        for pair in text.split(separator: "&") {
            let kv = pair.split(separator: "=", maxSplits: 1).map(String.init)
            if kv.count == 2 { out[kv[0]] = kv[1].removingPercentEncoding ?? kv[1] }
        }
        return out
    }

    static func ints(_ text: String?) -> [Int] { (text ?? "").split(separator: ",").compactMap { Int($0) } }

    /// One `updatePlaylist` payload, as the player applies it (tools/mock_hap.py `_edit`):
    /// 0 insert at a position, 1 delete at a position, 2 clear, 4 append.
    static func edit(_ list: inout [Int], data: String) {
        let fields = form(data)
        var types = (fields["types"] ?? "").split(separator: ",").map(String.init)
        let ids = ints(fields["trackIds"] ?? fields["ids"])
        var positions = ints(fields["positions"])
        guard !types.isEmpty else { return }
        if types.count == 1 {
            types = Array(repeating: types[0], count: max(1, ids.count))
            positions += Array(repeating: -1, count: max(0, types.count - positions.count))
        }
        for (i, kind) in types.enumerated() {
            let id = i < ids.count ? ids[i] : -1
            let pos = i < positions.count ? positions[i] : -1
            switch kind {
            case "0": list.insert(id, at: max(0, min(pos, list.count)))
            case "1": if list.indices.contains(pos) { list.remove(at: pos) }
            case "2": list.removeAll()
            case "4", "3": list.append(id)
            default: break
            }
        }
    }
}
