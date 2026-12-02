import Foundation

/// Why a playlist edit was refused before or by the player.
public enum PlaylistEditError: Error, Sendable, Equatable, LocalizedError {
    /// The player's automatic playlists (ids -1…-4), or any id below 1.
    case notEditable
    /// The track is no longer at the position the screen showed: the playlist
    /// changed on the player (another app, the front panel).
    case changed
    /// The player answered `[1, "Any"]` to `updatePlaylist`: the version sent
    /// is not the current one. Read the playlist again; never resend blindly.
    case staleVersion

    public var errorDescription: String? {
        switch self {
        case .notEditable: return "the player's automatic playlists cannot be edited"
        case .changed: return "the playlist changed: that track is no longer at that position"
        case .staleVersion: return "the playlist changed on the player (stale version)"
        }
    }
}

/// User playlists on the player: create, fill, remove, move, delete
/// (docs/21-playlists-and-hap-list.md).
///
/// The recipe comes from the player's own `HAP_app.html`:
///
/// - all three calls are `avContent` v1.0 with a top-level `data` string next to `params`;
/// - appending goes one track per `updatePlaylist` here (resumable). Never
///   repeat a type in one call: `types=4,4&ids=a,b` is accepted, bumps the
///   version and adds nothing;
/// - removing and moving are Sony's app's edits (2026-12-02): type `1` at a
///   position, and `1,0` for a move, in one call;
/// - **pace the writes**: back to back, the player took four tracks and then
///   restarted its services for a minute. The connection's `RequestGate`
///   enforces a pause between any two writes; on top of that, a drop-out is
///   waited out and the fill resumes from what the player actually holds.
public struct PlaylistEditor: Sendable {
    public let connection: HAPConnection
    public let library: HAPLibrary
    /// How long to wait for a player that dropped out to answer again.
    public var comebackTimeout: Duration = .seconds(300)
    public var comebackPoll: Duration = .seconds(10)

    public init(connection: HAPConnection) {
        self.connection = connection
        self.library = HAPLibrary(connection: connection)
    }

    public static func listURI(id: Int, version: Int = 0) -> String {
        "database:list?id=\(id)&originalVersion=\(version)"
    }

    /// `database:list?id=N&originalVersion=M` → (N, M).
    public static func parseListURI(_ uri: String) -> (id: Int, version: Int)? {
        guard let query = uri.split(separator: "?", maxSplits: 1).last, uri.contains("?") else { return nil }
        var id: Int?
        var version = 0
        for pair in query.split(separator: "&") {
            let kv = pair.split(separator: "=", maxSplits: 1).map(String.init)
            guard kv.count == 2 else { continue }
            if kv[0] == "id" { id = Int(kv[1]) }
            if kv[0] == "originalVersion" { version = Int(kv[1]) ?? 0 }
        }
        return id.map { ($0, version) }
    }

    /// A new, empty playlist. Returns its id (user playlists are numbered from 1).
    public func create(name: String) async throws -> Int {
        let reply = try await connection.rpc(
            "avContent", "createPlaylist", version: "1.0", params: [["name": .string(name)]], data: "",
            priority: .interactive, isWrite: true, timeout: HAPTimeouts.listWrite)
        guard let parsed = Self.parseListURI(reply.string("uri")) else {
            throw HAPError.decoding("createPlaylist: no uri in reply")
        }
        return parsed.id
    }

    /// Insert ONE track at `position`. Returns the playlist's new version.
    public func add(trackID: Int, to playlistID: Int, version: Int, position: Int) async throws -> Int {
        guard playlistID > 0 else { throw HAPError.refused("automatic playlists cannot be edited") }
        let reply = try await connection.rpc(
            "avContent", "updatePlaylist", version: "1.0",
            params: [["uri": .string(Self.listURI(id: playlistID, version: version))]],
            data: "types=4&ids=\(trackID)&positions=\(position)", priority: .interactive, isWrite: true,
            timeout: HAPTimeouts.listWrite)
        guard let parsed = Self.parseListURI(reply.string("uri")) else {
            throw HAPError.decoding("updatePlaylist: no uri in reply")
        }
        return parsed.version
    }

    public func delete(playlistID: Int) async throws {
        guard playlistID > 0 else { throw HAPError.refused("the player's automatic playlists cannot be deleted") }
        try await connection.rpc(
            "avContent", "deletePlaylist", version: "1.0", params: [["uri": .string(Self.listURI(id: playlistID))]],
            data: "", priority: .interactive, isWrite: true, timeout: HAPTimeouts.listWrite)
    }

    // MARK: Remove and move

    /// `data` that removes the track at `position` (0-based).
    public static func removeData(position: Int) -> String {
        "types=1&trackIds=-1&positions=\(position)"
    }

    /// `data` that moves `trackID` from `from` to `to` (0-based, `to` counted in
    /// the list as it is after the move): delete at `from`, insert at `to`.
    public static func moveData(trackID: Int, from: Int, to: Int) -> String {
        "types=1,0&trackIds=-1,\(trackID)&positions=\(from),\(to)"
    }

    /// The playlist's current version, from its row in `audio/playlists`.
    /// That is a root listing: seconds on a busy player, up to two minutes on
    /// a large library. Pass a known version to the edits to skip it.
    public func currentVersion(of playlistID: Int) async throws -> Int {
        guard let row = try await library.playlists().first(where: { $0.id == playlistID }) else {
            throw HAPError.refused("the playlist is no longer on the player")
        }
        return row.version
    }

    /// Remove `trackID`, seen at `position`, from a user playlist.
    ///
    /// The playlist's tracks are read again first: if that track is no longer
    /// there, nothing is sent (`PlaylistEditError.changed`). `version` is the
    /// one last known; nil reads it from the player. Returns the new version.
    @discardableResult
    public func remove(trackID: Int, at position: Int, from playlistID: Int, version: Int?) async throws -> Int {
        guard playlistID >= 1 else { throw PlaylistEditError.notEditable }
        _ = try await check(playlistID, trackID: trackID, at: position)
        return try await edit(playlistID, version: version, data: Self.removeData(position: position))
    }

    /// Move `trackID` from `from` to `to` in a user playlist (0-based, `to` in
    /// the list as it is after the move). Same checks as `remove`.
    @discardableResult
    public func move(trackID: Int, from: Int, to: Int, in playlistID: Int, version: Int?) async throws -> Int {
        guard playlistID >= 1 else { throw PlaylistEditError.notEditable }
        let count = try await check(playlistID, trackID: trackID, at: from)
        guard (0..<count).contains(to) else { throw PlaylistEditError.changed }
        return try await edit(playlistID, version: version, data: Self.moveData(trackID: trackID, from: from, to: to))
    }

    /// Read the playlist again and check `trackID` is still at `position`.
    /// Returns how many tracks it holds.
    private func check(_ playlistID: Int, trackID: Int, at position: Int) async throws -> Int {
        let ids = try await library.playlistTracks(playlistID, priority: .interactive).map(\.id)
        guard ids.indices.contains(position), ids[position] == trackID else { throw PlaylistEditError.changed }
        return ids.count
    }

    private func edit(_ playlistID: Int, version known: Int?, data: String) async throws -> Int {
        let version: Int
        if let known { version = known } else { version = try await currentVersion(of: playlistID) }
        let reply: JSON
        do {
            reply = try await connection.rpc(
                "avContent", "updatePlaylist", version: "1.0",
                params: [["uri": .string(Self.listURI(id: playlistID, version: version))]],
                data: data, priority: .interactive, isWrite: true, sendClientID: false,
                timeout: HAPTimeouts.listWrite)
        } catch HAPError.method(code: 1, _, _) {
            // The player's answer to a stale `originalVersion`. It changed
            // nothing; the caller must read the playlist again.
            throw PlaylistEditError.staleVersion
        }
        guard let parsed = Self.parseListURI(reply.string("uri")) else {
            throw HAPError.decoding("updatePlaylist: no uri in reply")
        }
        return parsed.version
    }

    /// Append tracks to a playlist, one call each, paced, resumable.
    ///
    /// `version` is the playlist's current version (0 for a new one; the
    /// catalogue's `version` field otherwise). The playlist's present tracks
    /// are read first (a fast, scoped request), so the new ones go at the end.
    /// If the player drops out mid-way, this waits for it to come back, reads
    /// the playlist again and carries on from what it really holds.
    ///
    /// Returns the playlist's final version. `progress(done, total)` after each track.
    @discardableResult
    public func append(
        trackIDs: [Int], to playlistID: Int, version: Int,
        progress: (@Sendable (Int, Int) async -> Void)? = nil
    ) async throws -> Int {
        guard playlistID > 0 else { throw HAPError.refused("automatic playlists cannot be edited") }
        let existing = try await library.playlistTracks(playlistID, priority: .interactive).map(\.id)
        let target = existing + trackIDs
        var position = existing.count
        var version = version
        var retried = false
        while position < target.count {
            try Task.checkCancellation()
            do {
                version = try await add(trackID: target[position], to: playlistID, version: version, position: position)
            } catch let error as HAPError where error.isUnreachable || isHTTPServerError(error) {
                if retried { throw error }
                retried = true
                try await waitUntilBack()
                let have = try await library.playlistTracks(playlistID, priority: .interactive).map(\.id)
                guard have == Array(target.prefix(have.count)) else {
                    throw HAPError.refused("the playlist changed on the player while it was being filled")
                }
                position = have.count
                // Which version the player is at now is only in the (slow) root
                // listing. A rare path, so pay for it rather than guess.
                guard let fresh = try await library.playlists().first(where: { $0.id == playlistID }) else {
                    throw HAPError.refused("the playlist is no longer on the player")
                }
                version = fresh.version
                continue
            }
            retried = false
            position += 1
            await progress?(position - existing.count, trackIDs.count)
        }
        return version
    }

    private func isHTTPServerError(_ error: HAPError) -> Bool {
        if case .http(let code, _) = error { return code >= 500 }
        return false
    }

    /// Poll a cheap call until the player answers again.
    func waitUntilBack() async throws {
        let client = HAPClient(connection: connection)
        let deadline = ContinuousClock.now + comebackTimeout
        while ContinuousClock.now < deadline {
            try await Task.sleep(for: comebackPoll)
            if (try? await client.powerStatus()) != nil { return }
        }
        throw HAPError.transport("the player did not come back")
    }
}
