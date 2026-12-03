import Foundation

/// The JSON-RPC control plane: power, transport, now playing, sound settings.
///
/// Mirrors `tools/hap_client.py`, method for method, including its versions —
/// each method has its own and the wrong one answers `[14, "Unsupported
/// Version"]` (docs/16-gotchas.md §4).
public struct HAPClient: Sendable {
    public let connection: HAPConnection

    public init(connection: HAPConnection) {
        self.connection = connection
    }

    public init(host: String, port: Int = HAPPort.api) {
        self.init(connection: HAPConnection(host: host, port: port))
    }

    // MARK: system

    public func systemInfo(priority: RequestPriority = .normal, timeout: TimeInterval = HAPTimeouts.control) async throws -> SystemInfo {
        SystemInfo(json: try await connection.rpc("system", "getSystemInformation", version: "1.2", priority: priority, timeout: timeout))
    }

    /// "active" or "standby".
    public func powerStatus() async throws -> String {
        try await connection.rpc("system", "getPowerStatus", version: "1.1").string("status")
    }

    public func wake() async throws {
        try await connection.rpc(
            "system", "setPowerStatus", version: "1.1", params: [["status": "active"]], priority: .interactive,
            isWrite: true)
    }

    public func standby() async throws {
        try await connection.rpc(
            "system", "setPowerStatus", version: "1.1", params: [["status": "off", "standbyDetail": ""]],
            priority: .interactive, isWrite: true)
    }

    public func sleepTimer() async throws -> SleepTimer {
        SleepTimer(json: try await connection.rpc("system", "getSleepTimer", version: "1.0", params: [[:]]))
    }

    /// `seconds` must be one of `SleepTimer.choicesSec`; nil turns the timer off.
    public func setSleepTimer(seconds: Int?) async throws {
        let params: JSON = seconds.map { ["status": "on", "sleepTimerSec": .number(Double($0))] }
            ?? ["status": "off", "sleepTimerSec": 0]
        try await connection.rpc(
            "system", "setSleepTimer", version: "1.0", params: [params], priority: .interactive, isWrite: true)
    }

    // MARK: audio

    public func soundSettings() async throws -> [SoundSetting] {
        let reply = try await connection.rpc("audio", "getSoundSettings", version: "1.1", params: [["target": ""]])
        // The player wraps this list twice (`result: [[...]]`); `rpc` removes one layer.
        var entries = reply.array ?? [reply]
        if entries.count == 1, let inner = entries[0].array { entries = inner }
        return entries.filter { $0["target"].string != nil }.map(SoundSetting.init(json:))
    }

    public func setSoundSetting(target: String, value: String) async throws {
        try await connection.rpc(
            "audio", "setSoundSettings", version: "1.1",
            params: [["settings": [["target": .string(target), "value": .string(value)]]]],
            priority: .interactive, isWrite: true)
    }

    /// A Z1ES answers -1 everywhere (no amplifier); an S1 has a real 0…74 range.
    public func volumeInfo() async throws -> VolumeInfo {
        VolumeInfo(json: try await connection.rpc("audio", "getVolumeInformation", version: "1.1"))
    }

    /// An absolute level (an S1: 0…74), as Sony's app sends it for an S1.
    public func setVolume(_ volume: Int) async throws {
        try await connection.rpc(
            "audio", "setAudioVolume", version: "1.0", params: [["target": "", "volume": .string(String(volume))]],
            priority: .interactive, isWrite: true)
    }

    /// One step up or down, as Sony's app sends it for a Z1ES ("+1" / "-1",
    /// `CommonControl.createMsgForSetAudioVolume`, model type 2). The Z1ES has
    /// no volume stage of its own and reports no level (-1): the step goes to
    /// the amplifier through the player's Amp Control (docs/17-amp-control.md).
    public func stepVolume(up: Bool) async throws {
        try await connection.rpc(
            "audio", "setAudioVolume", version: "1.0", params: [["target": "", "volume": .string(up ? "+1" : "-1")]],
            priority: .interactive, isWrite: true)
    }

    public func toggleMute() async throws {
        try await connection.rpc(
            "audio", "setAudioMute", version: "1.1", params: [["mute": "toggle"]], priority: .interactive,
            isWrite: true)
    }

    // MARK: avContent

    public func nowPlaying(priority: RequestPriority = .normal) async throws -> NowPlaying {
        NowPlaying(json: try await connection.rpc("avContent", "getPlayingContentInfo", version: "1.2", priority: priority))
    }

    /// Play/pause. Sony's `pausePlayingContent` is a toggle, whatever its name.
    public func togglePlayback() async throws {
        try await connection.rpc(
            "avContent", "pausePlayingContent", version: "1.0", params: [[:]], priority: .interactive,
            isWrite: true)
    }

    public func next() async throws {
        try await connection.rpc(
            "avContent", "setPlayNextContent", version: "1.0", params: [[:]], priority: .interactive,
            isWrite: true)
    }

    public func previous() async throws {
        try await connection.rpc(
            "avContent", "setPlayPreviousContent", version: "1.0", params: [[:]], priority: .interactive,
            isWrite: true)
    }

    /// Seek within the current track. Sony's app adds 0.01 s so the player
    /// re-triggers on a repeated position; so do we.
    public func seek(to seconds: Double) async throws {
        try await connection.rpc(
            "avContent", "setPlayContent", version: "1.1", params: [["positionSec": .number(max(0, seconds) + 0.01)]],
            priority: .interactive, isWrite: true)
    }

    /// Play one library track on its own (a one-track queue).
    ///
    /// To play an album or a playlist as a queue, use `playTracks`,
    /// `playAlbum` or `playPlaylist` (PlayQueue.swift): this call alone never
    /// fills a queue, whatever `listCount` says.
    @discardableResult
    public func playTrack(_ trackID: Int) async throws -> JSON {
        try await connection.rpc(
            "avContent", "createPlayingListAndQuickPlay", version: "1.0",
            params: [[
                "uri": .string("audio:track?id=\(trackID)"), "listIndex": 0, "listCount": 1,
                "playbackControlMode": "folder",
            ]], priority: .interactive, isWrite: true)
    }

    /// Mark the track favourite, disliked or neither.
    public func setFavorite(trackID: Int, _ value: FavoriteType) async throws {
        try await connection.rpc(
            "avContent", "editContentInfo", version: "1.0",
            params: [[
                "method": "editTrackInfo",
                "target": [["uri": .string("audio:track?id=\(trackID)"), "tagUri": "meta:favorite", "value": .string(value.rawValue)]],
            ]], priority: .interactive, isWrite: true)
    }

    /// Repeat: "off", "one", "all". Target "track" covers HDD/USB content.
    public func setRepeat(_ mode: String) async throws {
        try await connection.rpc(
            "avContent", "setRepeatType", version: "1.0", params: [["target": "track", "type": .string(mode)]],
            priority: .interactive, isWrite: true)
    }

    /// Shuffle: "off", "track", "album", "folder".
    public func setShuffle(_ mode: String) async throws {
        try await connection.rpc(
            "avContent", "setShuffleType", version: "1.0", params: [["target": "track", "type": .string(mode)]],
            priority: .interactive, isWrite: true)
    }

    // MARK: Push subscription

    /// Ask the player to push events to `port` on this device for the next
    /// `timeout` seconds (it answers ~300). Re-arm before it lapses.
    public func subscribeToNotifications(port: UInt16) async throws -> Int {
        let reply = try await connection.postJSON(
            connection.restURL("/sony/notification/status"), body: ["status": "enable", "port": .number(Double(port))])
        return reply.int("timeout", default: 300)
    }
}
