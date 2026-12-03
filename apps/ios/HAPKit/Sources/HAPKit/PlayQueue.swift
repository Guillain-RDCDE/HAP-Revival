import Foundation

/// What a queue start did: the player's queue id, how many tracks it holds,
/// and where playback started (0-based).
public struct QueueStart: Sendable, Equatable {
    public let queueID: Int
    public let count: Int
    public let startIndex: Int
}

/// Playing a whole list (an album, a playlist, any tracks) as the play queue.
///
/// Sony's Android app does it in two calls, confirmed on a Z1ES on 2026-12-02
/// (research/notes/2026-12-02-album-queue-and-playlist-edit.md):
///
/// 1. `createPlayingListAndQuickPlay` on the track to start with. It plays at
///    once and answers the queue, `audio:playinglist?id=L`.
/// 2. `createPlaylist` with EMPTY `params` and a top-level
///    `data: "playingListId=L&trackIds=a,b,c&positions=0,1,2"` listing every
///    track, the playing one included. It answers `[{}]`.
///
/// The first call alone leaves a one-track queue whatever `listCount` says.
/// Mirrors `HAP.play_tracks` / `play_album` / `play_playlist` in `tools/hap_client.py`.
extension HAPClient {
    /// The quick-play parameters for starting `trackIDs` at `startIndex`.
    public static func quickPlayParams(trackIDs: [Int], startIndex: Int) -> JSON {
        [
            "uri": .string("audio:track?id=\(trackIDs[startIndex])"),
            "listIndex": .number(Double(startIndex)),
            "listCount": .number(Double(trackIDs.count)),
            "playbackControlMode": "track",
        ]
    }

    /// The `data` string that fills queue `queueID` with `trackIDs`.
    public static func queueFillData(queueID: Int, trackIDs: [Int]) -> String {
        let ids = trackIDs.map(String.init).joined(separator: ",")
        let positions = trackIDs.indices.map(String.init).joined(separator: ",")
        return "playingListId=\(queueID)&trackIds=\(ids)&positions=\(positions)"
    }

    /// `audio:playinglist?id=70` → 70. Nil when absent; 0 is returned as 0.
    public static func queueID(in uri: String) -> Int? {
        guard let range = uri.range(of: #"[?&]id=(-?\d+)"#, options: .regularExpression) else { return nil }
        return Int(uri[range].drop { $0 != "=" }.dropFirst())
    }

    /// Play `trackIDs` as one queue, starting at `startIndex`. Next and
    /// previous then move inside that list.
    ///
    /// `settle` is the pause between the two calls, as Sony's app leaves; the
    /// request line's own pause between writes is counted inside it.
    @discardableResult
    public func playTracks(
        _ trackIDs: [Int], startIndex: Int = 0, settle: Duration = .milliseconds(500)
    ) async throws -> QueueStart {
        guard !trackIDs.isEmpty else { throw HAPError.refused("nothing to play") }
        guard trackIDs.indices.contains(startIndex) else {
            throw HAPError.refused("start \(startIndex) is outside 0…\(trackIDs.count - 1)")
        }
        let started = try await connection.rpc(
            "avContent", "createPlayingListAndQuickPlay", version: "1.0",
            params: [Self.quickPlayParams(trackIDs: trackIDs, startIndex: startIndex)],
            priority: .interactive, isWrite: true, sendClientID: false, timeout: HAPTimeouts.listWrite)
        // An album uri, or a call that did nothing, answers id 0: never fill that.
        guard let queueID = Self.queueID(in: started.string("uri")), queueID != 0 else {
            throw HAPError.decoding("createPlayingListAndQuickPlay: no queue in the reply")
        }
        if settle > .zero { try await Task.sleep(for: settle) }
        try await connection.rpc(
            "avContent", "createPlaylist", version: "1.0", params: [],
            data: Self.queueFillData(queueID: queueID, trackIDs: trackIDs),
            priority: .interactive, isWrite: true, sendClientID: false, timeout: HAPTimeouts.listWrite)
        return QueueStart(queueID: queueID, count: trackIDs.count, startIndex: startIndex)
    }

    /// A whole album as the queue: its playable tracks in disc and track
    /// order, from the first or from `startTrackID`.
    @discardableResult
    public func playAlbum(_ albumID: Int, startTrackID: Int? = nil) async throws -> QueueStart {
        let tracks = try await HAPLibrary(connection: connection).albumTracks(albumID, priority: .interactive)
        return try await playList(tracks.filter(\.isPlayable).map(\.id), startTrackID: startTrackID)
    }

    /// A playlist (a user one, or an automatic one < 0) as the queue, in its own order.
    @discardableResult
    public func playPlaylist(_ playlistID: Int, startTrackID: Int? = nil) async throws -> QueueStart {
        let tracks = try await HAPLibrary(connection: connection).playlistTracks(playlistID, priority: .interactive)
        return try await playList(tracks.map(\.id), startTrackID: startTrackID)
    }

    private func playList(_ ids: [Int], startTrackID: Int?) async throws -> QueueStart {
        var start = 0
        if let startTrackID {
            guard let i = ids.firstIndex(of: startTrackID) else {
                throw HAPError.refused("track \(startTrackID) is not in this list")
            }
            start = i
        }
        return try await playTracks(ids, startIndex: start)
    }
}
