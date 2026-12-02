import Foundation

/// User playlists on the player: create, fill, delete (docs/21-playlists-and-hap-list.md).
///
/// The recipe comes from the player's own `HAP_app.html`:
///
/// - all three calls are `avContent` v1.0 with a top-level `data` string next to `params`;
/// - **one track per `updatePlaylist`**: several in one call are accepted, bump
///   the version, and add nothing;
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
            priority: .interactive, isWrite: true)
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
            data: "types=4&ids=\(trackID)&positions=\(position)", priority: .interactive, isWrite: true)
        guard let parsed = Self.parseListURI(reply.string("uri")) else {
            throw HAPError.decoding("updatePlaylist: no uri in reply")
        }
        return parsed.version
    }

    public func delete(playlistID: Int) async throws {
        guard playlistID > 0 else { throw HAPError.refused("the player's automatic playlists cannot be deleted") }
        try await connection.rpc(
            "avContent", "deletePlaylist", version: "1.0", params: [["uri": .string(Self.listURI(id: playlistID))]],
            data: "", priority: .interactive, isWrite: true)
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
