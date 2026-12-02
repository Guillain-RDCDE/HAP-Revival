import Foundation
import Testing
@testable import HAPKit

/// The in-app demo player: the real client, the real database download and the
/// real queue calls, against it, with no network.
@Suite("Demo player")
struct DemoPlayerTests {
    /// A demo built on the synthetic library (3 albums of 4 tracks, album ids 103, 106, 109).
    static func makeDemo() throws -> (DemoPlayer, HAPConnection, URL) {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("demo-\(UUID().uuidString)")
        let resources = root.appendingPathComponent("res")
        try FileManager.default.createDirectory(at: resources.appendingPathComponent("covers"), withIntermediateDirectories: true)
        try SyntheticLibrary.build(at: resources.appendingPathComponent("hdd_browse.db"))
        try Data(#"{"accents": {"103": [200, 96, 60]}, "start": {"album": 103, "index": 1, "position": 30}}"#.utf8)
            .write(to: resources.appendingPathComponent("demo.json"))
        try Data([0xFF, 0xD8, 0xFF, 0xD9]).write(to: resources.appendingPathComponent("covers/A0000067.jpg"))
        let demo = try DemoPlayer(resources: resources, workDirectory: root.appendingPathComponent("work"),
                                  firstDownload: .milliseconds(40), latency: .zero)
        let connection = HAPConnection(host: DemoPlayer.host, transport: demo, gate: RequestGate(writePause: .zero))
        return (demo, connection, root)
    }

    @Test func bootsPlayingTheStartAlbum() async throws {
        let (_, connection, root) = try Self.makeDemo()
        defer { try? FileManager.default.removeItem(at: root) }
        let client = HAPClient(connection: connection)
        #expect(try await client.systemInfo().model == DemoPlayer.model)
        let np = try await client.nowPlaying()
        #expect(np.state == .playing)
        #expect(np.albumID == 103)
        #expect(np.listCount == 4 && np.listIndex == 1)
        #expect(np.positionSec >= 30)
        #expect(np.coverArtURL?.lastPathComponent == "A0000067")
        #expect(try await client.volumeInfo().isAdjustable)
        #expect(try await client.soundSettings().contains { $0.target == "toneControlBass" && $0.range == -10...10 })
    }

    @Test func theLibraryDownloadsAndReads() async throws {
        let (_, connection, root) = try Self.makeDemo()
        defer { try? FileManager.default.removeItem(at: root) }
        let dir = root.appendingPathComponent("copy")
        let database = PlayerDatabase(connection: connection, directory: dir)
        let result = try await database.sync()
        #expect(result.fullDownloads == 1)
        #expect(try await database.isCurrent())
        let reader = try LibraryReader(url: await database.fileURL, base: connection.baseURL)
        #expect(try await reader.albums().count == 3)
        #expect(try await reader.counts().tracks == 12)
        // A cover comes from the bundled files, through the same line.
        let cover = try await connection.getData(LibraryReader.coverURL(albumID: 103, base: connection.baseURL))
        #expect(cover.count == 4)
    }

    @Test func playsAnAlbumAsAQueueAndMovesThroughIt() async throws {
        let (_, connection, root) = try Self.makeDemo()
        defer { try? FileManager.default.removeItem(at: root) }
        let client = HAPClient(connection: connection)
        let start = try await client.playAlbum(106, startTrackID: nil)
        #expect(start.count == 4)
        var np = try await client.nowPlaying()
        #expect(np.albumID == 106 && np.listIndex == 0 && np.listCount == 4)
        try await client.next()
        np = try await client.nowPlaying()
        #expect(np.listIndex == 1)
        try await client.togglePlayback()
        #expect(try await client.nowPlaying().state == .paused)
        try await client.standby()
        #expect(try await client.powerStatus() == "standby")
        #expect(try await client.nowPlaying().state == .stopped)
        try await client.wake()
        #expect(try await client.powerStatus() == "active")
    }

    @Test func volumeMuteAndSleepTimer() async throws {
        let (_, connection, root) = try Self.makeDemo()
        defer { try? FileManager.default.removeItem(at: root) }
        let client = HAPClient(connection: connection)
        try await client.setVolume(50)
        try await client.stepVolume(up: true)
        #expect(try await client.volumeInfo().volume == 51)
        try await client.toggleMute()
        #expect(try await client.volumeInfo().isMuted)
        try await client.setSleepTimer(seconds: 1800)
        #expect(try await client.sleepTimer().isOn)
        try await client.setSoundSetting(target: "dseeHX", value: "off")
        #expect(try await client.soundSettings().first { $0.target == "dseeHX" }?.currentValue == "off")
    }

    @Test func favouritesAndPlaylistsChangeTheLibrary() async throws {
        let (_, connection, root) = try Self.makeDemo()
        defer { try? FileManager.default.removeItem(at: root) }
        let database = PlayerDatabase(connection: connection, directory: root.appendingPathComponent("copy"))
        _ = try await database.sync()
        let client = HAPClient(connection: connection)
        try await client.setFavorite(trackID: 3, .favorite)
        #expect(try await database.isCurrent() == false)  // the app's 10 s check sees the change
        _ = try await database.sync()
        let reader = try LibraryReader(url: await database.fileURL, base: connection.baseURL)
        #expect(try await reader.favorites().contains { $0.id == 3 })

        let editor = PlaylistEditor(connection: connection)
        let id = try await editor.create(name: "Demo list")
        let version = try await editor.append(trackIDs: [1, 2, 5], to: id, version: 0)
        #expect(version == 3)
        #expect(try await HAPLibrary(connection: connection).playlistTracks(id).map(\.id) == [1, 2, 5])
        _ = try await editor.move(trackID: 5, from: 2, to: 0, in: id, version: version)
        #expect(try await HAPLibrary(connection: connection).playlistTracks(id).map(\.id) == [5, 1, 2])
        await #expect(throws: PlaylistEditError.staleVersion) {
            try await editor.remove(trackID: 5, at: 0, from: id, version: 0)
        }
        try await editor.delete(playlistID: id)
        #expect(try await HAPLibrary(connection: connection).playlists().contains { $0.id == id } == false)
    }

    @Test func anUnknownMethodIsTheUsualError() async throws {
        let (_, connection, root) = try Self.makeDemo()
        defer { try? FileManager.default.removeItem(at: root) }
        await #expect(throws: HAPError.self) {
            try await connection.rpc("avContent", "getStorageList", version: "1.0")
        }
        #expect(DemoPlayer.isDemo(host: DemoPlayer.host))
        #expect(!DemoPlayer.isDemo(host: "192.168.1.20"))
    }

    @Test func playlistPayloadsAreAppliedAsThePlayerDoes() {
        var list = [1, 2, 3]
        DemoPlayer.edit(&list, data: "types=4&ids=9&positions=3")
        #expect(list == [1, 2, 3, 9])
        DemoPlayer.edit(&list, data: PlaylistEditor.removeData(position: 0))
        #expect(list == [2, 3, 9])
        DemoPlayer.edit(&list, data: PlaylistEditor.moveData(trackID: 9, from: 2, to: 0))
        #expect(list == [9, 2, 3])
    }
}
