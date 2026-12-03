import Foundation
import Testing
@testable import HAPKit

@Suite("JSON-RPC client")
struct ClientTests {
    @Test func systemInfoIsUnwrappedAndPopulated() async throws {
        let (connection, _) = makeConnection()
        let info = try await HAPClient(connection: connection).systemInfo()
        #expect(info.model == "HAP-Z1ES")
        #expect(info.firmware == "0019404R")
        #expect(info.isHAP)
    }

    @Test func nowPlayingReadsEveryField() async throws {
        let (connection, _) = makeConnection()
        let np = try await HAPClient(connection: connection).nowPlaying()
        #expect(np.state == .playing)
        #expect(!np.title.isEmpty)
        #expect(np.artist == "Gustav Mahler")
        #expect(np.trackID == 163756)
        #expect(np.durationSec == 1487)
        #expect(np.format.codec == "flac")
        #expect(np.format.sampleRate == 96000)
        #expect(np.format.bitDepth == 24)
        #expect(np.format.badge == "FLAC 24/96")
        #expect(np.format.isHiRes)
        #expect(np.coverArtURL?.path.contains("/cover_art/") == true)
        #expect(np.background == RGBA(r: 93, g: 160, b: 80))
        #expect(np.listCount == 4)
    }

    @Test func pausedHasTwoSpellings() {
        #expect(PlaybackState(wire: "PAUSED") == .paused)
        #expect(PlaybackState(wire: "PAUSED_PLAYBACK") == .paused)
        #expect(PlaybackState(wire: "NO_MEDIA_PRESENT") == .noMedia)
    }

    @Test func nowPlayingFallsBackToMilliseconds() {
        let np = NowPlaying(json: ["state": "PLAYING", "positionMsec": 110000, "durationMsec": 274000])
        #expect(np.positionSec == 110)
        #expect(np.durationSec == 274)
        #expect(abs(np.progress - 110.0 / 274.0) < 0.0001)
    }

    @Test func streamingTrackIsNotALibraryTrack() {
        let np = NowPlaying(json: ["state": "PLAYING", "title": "Black Sands", "uri": "spotify:track", "storageUri": "storage:spotify"])
        #expect(np.trackID == nil)
        #expect(!np.isLibraryTrack)
        #expect(np.sourceLabel == "spotify")
    }

    @Test func soundSettingsZ1ESAreFiveSwitches() async throws {
        let (connection, _) = makeConnection()
        let settings = try await HAPClient(connection: connection).soundSettings()
        #expect(settings.map(\.target) == ["dsee", "dsdRemastering", "gaplessPlayback", "volumeNormalization", "oversampling"])
        let dsee = try #require(settings.first { $0.target == "dsee" })
        #expect(dsee.isToggle)
        #expect(dsee.onValue == "auto")
        let over = try #require(settings.first { $0.target == "oversampling" })
        #expect(!over.isToggle)
        #expect(over.choices == ["precision", "normal"])
    }

    @Test func soundSettingsS1HaveToneRanges() async throws {
        let (connection, _) = makeConnection(model: "s1")
        let settings = try await HAPClient(connection: connection).soundSettings()
        let bass = try #require(settings.first { $0.target == "toneControlBass" })
        #expect(bass.range == -10...10)
        #expect(bass.choices.isEmpty)
        #expect(settings.contains { $0.target == "dseeHX" })
    }

    @Test func volumeZ1ESIsFixedAndS1IsAdjustable() async throws {
        let z1 = try await HAPClient(connection: makeConnection().0).volumeInfo()
        #expect(!z1.isAdjustable)
        let s1 = try await HAPClient(connection: makeConnection(model: "s1").0).volumeInfo()
        #expect(s1.isAdjustable)
        #expect(s1.maxVolume == 74)
    }

    @Test func sleepTimerChoices() async throws {
        let timer = try await HAPClient(connection: makeConnection().0).sleepTimer()
        #expect(!timer.isOn)
        #expect(timer.choicesSec.first == 600)
        #expect(timer.choicesSec.contains(7200))
    }

    @Test func requestsUseEachMethodsOwnVersion() async throws {
        let (connection, stub) = makeConnection(writePause: .zero)
        let client = HAPClient(connection: connection)
        _ = try await client.systemInfo()
        _ = try await client.nowPlaying()
        try await client.seek(to: 45)
        try await client.togglePlayback()
        try await client.playTrack(163756)
        _ = try await client.soundSettings()
        let versions = Dictionary(stub.seen.map { ($0.rpcMethod, $0.body?["version"].string ?? "") }, uniquingKeysWith: { a, _ in a })
        #expect(versions["getSystemInformation"] == "1.2")
        #expect(versions["getPlayingContentInfo"] == "1.2")
        #expect(versions["setPlayContent"] == "1.1")
        #expect(versions["pausePlayingContent"] == "1.0")
        #expect(versions["createPlayingListAndQuickPlay"] == "1.0")
        #expect(versions["getSoundSettings"] == "1.1")
    }

    @Test func seekAddsTheJitterSonyAdds() async throws {
        let (connection, stub) = makeConnection()
        try await HAPClient(connection: connection).seek(to: 45)
        let params = try #require(stub.seen.last?.body?["params"][0])
        #expect(params.double("positionSec") == 45.01)
    }

    @Test func playTrackBuildsAOneTrackQueue() async throws {
        let (connection, stub) = makeConnection()
        try await HAPClient(connection: connection).playTrack(164120)
        let params = try #require(stub.seen.last?.body?["params"][0])
        #expect(params.string("uri") == "audio:track?id=164120")
        #expect(params.int("listCount") == 1)
    }

    @Test func favoriteUsesEditTrackInfo() async throws {
        let (connection, stub) = makeConnection()
        try await HAPClient(connection: connection).setFavorite(trackID: 163756, .favorite)
        let p = try #require(stub.seen.last?.body?["params"][0])
        #expect(p.string("method") == "editTrackInfo")
        #expect(p["target"][0].string("tagUri") == "meta:favorite")
        #expect(p["target"][0].string("value") == "favorite")
    }

    @Test func noExpectHeaderAndTheEnvelopeIsSonys() async throws {
        let (connection, stub) = makeConnection()
        _ = try await HAPClient(connection: connection).nowPlaying()
        let seen = try #require(stub.seen.first)
        #expect(seen.method == "POST")
        #expect(seen.url.path == "/sony/avContent")
        #expect(seen.url.port == 60200)
        #expect(seen.headers.keys.contains { $0.lowercased() == "expect" } == false)
        #expect(seen.body?.int("id") == 1)
        #expect(seen.body?["params"].array?.isEmpty == true)
    }

    @Test func rpcErrorsBecomeMethodErrors() async throws {
        let (connection, _) = makeConnection()
        await #expect(throws: HAPError.method(code: 12, message: "No Such Method", method: "noSuchThing")) {
            try await connection.rpc("avContent", "noSuchThing", version: "1.0")
        }
    }

    @Test func transportFailureIsUnreachable() async throws {
        let stub = StubTransport { _, _ in throw HAPError.transport("timed out") }
        let connection = HAPConnection(host: "192.0.2.1", transport: stub, gate: RequestGate())
        do {
            _ = try await HAPClient(connection: connection).nowPlaying()
            Issue.record("expected a failure")
        } catch let error as HAPError {
            #expect(error.isUnreachable)
        }
    }

    @Test func pushSubscriptionShape() async throws {
        let stub = StubTransport { _, _ in (Data(#"{"timeout": 300, "port": 9999}"#.utf8), 200) }
        let connection = HAPConnection(host: "192.0.2.1", transport: stub, gate: RequestGate())
        let timeout = try await HAPClient(connection: connection).subscribeToNotifications(port: 9999)
        #expect(timeout == 300)
        let seen = try #require(stub.seen.first)
        #expect(seen.url.path == "/sony/notification/status")
        #expect(seen.body?.string("status") == "enable")
        #expect(seen.body?.int("port") == 9999)
    }
}
