import CoreGraphics
import Foundation
import Synchronization
import Testing
@testable import HAPKit

/// A player that can be switched off: covers answer while `up`, else the
/// connection is refused (as a player in standby or unplugged).
final class SwitchablePlayer: HTTPTransport, @unchecked Sendable {
    let up = Mutex(true)
    let covers = Mutex(0)
    let image: Data

    init(image: Data) { self.image = image }

    func send(_ request: URLRequest) async throws -> (Data, Int) {
        try? await Task.sleep(for: .milliseconds(5))
        guard up.withLock({ $0 }) else {
            throw HAPError.network(.refused, "connection refused")
        }
        if request.url!.path.contains("cover_art") {
            covers.withLock { $0 += 1 }
            return (image, 200)
        }
        return (Data(#"{"id":1,"result":[]}"#.utf8), 200)
    }
}

@Suite("Downloads pause when the player goes away", .serialized)
struct PauseTests {
    func setUp() -> (ArtworkPrefetcher, PlayerAvailability, SwitchablePlayer, [URL], URL) {
        let player = SwitchablePlayer(image: ArtworkTests.jpeg(side: 300, red: 100))
        let connection = HAPConnection(host: "192.0.2.10", transport: player, gate: RequestGate())
        let dir = tempDir()
        let cache = ArtworkCache(directory: dir) { url, priority in try await connection.getData(url, priority: priority) }
        let availability = PlayerAvailability(minimumSpan: .zero)
        let prefetcher = ArtworkPrefetcher(cache: cache, gate: connection.gate, pause: .milliseconds(1), availability: availability)
        let urls = (1...60).map { URL(string: "http://192.0.2.10:60200/x/cover_art/A\($0)")! }
        return (prefetcher, availability, player, urls, dir)
    }

    @Test func standbyPausesAndWakeResumes() async throws {
        let (prefetcher, availability, player, urls, dir) = setUp()
        defer { try? FileManager.default.removeItem(at: dir) }
        await prefetcher.start(urls: urls) { true }
        await eventually { player.covers.withLock { $0 } >= 10 }
        await availability.power("standby")
        try await Task.sleep(for: .milliseconds(100))
        let atPause = player.covers.withLock { $0 }
        try await Task.sleep(for: .milliseconds(600))
        #expect(player.covers.withLock { $0 } <= atPause + 1)  // at most the one already sent
        #expect(await availability.pause == .standby)
        await availability.power("active")
        await eventually { await prefetcher.done == 60 }
        #expect(await prefetcher.done == 60)
        #expect(player.covers.withLock { $0 } == 60)  // every cover once: none skipped, none twice
    }

    @Test func threeFailuresInARowPauseWithoutEndlessRetries() async throws {
        let (prefetcher, availability, player, urls, dir) = setUp()
        defer { try? FileManager.default.removeItem(at: dir) }
        player.up.withLock { $0 = false }  // switched off at the wall
        await prefetcher.start(urls: urls) { true }
        await eventually { await availability.pause == .unreachable }
        #expect(await availability.pause == .unreachable)
        let done = await prefetcher.done
        try await Task.sleep(for: .milliseconds(1500))
        #expect(await prefetcher.done == done)  // nothing more is tried while paused
        // The player answers again (seen by the now-playing poll): it resumes.
        player.up.withLock { $0 = true }
        await availability.answered()
        await eventually { await prefetcher.done == 60 }
        #expect(player.covers.withLock { $0 } == 60)
    }

    @Test func aBurstOfLostConnectionsIsNotAPlayerGone() async throws {
        let a = PlayerAvailability(minimumSpan: .milliseconds(300))
        for _ in 0..<5 { await a.unreachable() }
        #expect(await a.pause == nil)  // all at once: the app waking, not the player gone
        try await Task.sleep(for: .milliseconds(350))
        await a.unreachable()
        #expect(await a.pause == .unreachable)
    }

    @Test func standbyFromThePowerStatusAndBack() async {
        let a = PlayerAvailability(minimumSpan: .zero)
        await a.power("standby")
        #expect(await a.pause == .standby)
        await a.answered()  // an answer does not mean awake
        #expect(await a.pause == .standby)
        await a.power("active")
        #expect(await a.pause == nil)
        for _ in 0..<2 { await a.unreachable() }
        #expect(await a.pause == nil)  // two are not enough
        await a.unreachable()
        #expect(await a.pause == .unreachable)
    }
}
