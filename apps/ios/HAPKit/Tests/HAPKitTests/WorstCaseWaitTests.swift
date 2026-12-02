import Foundation
import Synchronization
import Testing
@testable import HAPKit

/// A player with the real one's delays, ten times faster: a 4 MB range of the
/// library file 0.1 s (1 s real), a cover 0.02 s (0.2 s), a REST list 3 s
/// (30 s, a cold contentdb list), a control call 0.005 s. One request at a time.
final class TimedPlayer: HTTPTransport, @unchecked Sendable {
    let log = Mutex<[(path: String, start: ContinuousClock.Instant, end: ContinuousClock.Instant)]>([])
    let inFlight = Mutex(0)
    let overlaps = Mutex(0)

    func send(_ request: URLRequest) async throws -> (Data, Int) {
        let path = request.url!.path
        let delay: Duration = path.contains("hdd_browse") ? .milliseconds(100)
            : path.contains("cover_art") ? .milliseconds(20)
            : path.contains("/tracks") ? .seconds(3)
            : .milliseconds(5)
        let start = ContinuousClock.now
        if inFlight.withLock({ $0 += 1; return $0 }) > 1 { overlaps.withLock { $0 += 1 } }
        try? await Task.sleep(for: delay)
        inFlight.withLock { $0 -= 1 }
        log.withLock { $0.append((path, start, .now)) }
        if path.hasPrefix("/sony/") && request.httpMethod == "POST" {
            return (Data(#"{"id":1,"result":[]}"#.utf8), 200)
        }
        return (Data(#"{"tracks":[],"paging":{"offset":0,"limit":500,"total":0,"next":"","previous":""}}"#.utf8), 200)
    }
}

@Suite("A tap never waits behind slow work")
struct WorstCaseWaitTests {
    @Test func theWorstWaitOfATapIsOneShortRequest() async throws {
        let player = TimedPlayer()
        let gate = RequestGate(writePause: .zero)
        let connection = HAPConnection(host: "192.0.2.10", transport: player, gate: gate)
        let client = HAPClient(connection: connection)
        let base = "http://192.0.2.10:60200"

        // Background work all at once: the library download in ranges, covers
        // prefetched, and a slow REST list that waits for a quiet moment.
        let download = Task {
            for i in 0..<40 {
                _ = try? await connection.fetch(URL(string: "\(base)/sony/database/storage/hdd_browse.db?r=\(i)")!,
                                                priority: .background, timeout: 60)
            }
        }
        let covers = Task {
            for i in 0..<400 {
                _ = try? await connection.getData(URL(string: "\(base)/sony/x/cover_art/A\(i)")!, priority: .prefetch)
            }
        }
        let slowListSent = Mutex<ContinuousClock.Instant?>(nil)
        let slow = Task {
            try? await gate.waitUntilIdle(for: .seconds(1), poll: .milliseconds(20))
            slowListSent.withLock { $0 = .now }
            _ = try? await HAPLibrary(connection: connection).playlistTracks(-4, priority: .background)
        }

        // A person taps play/pause, next, power… every 150 ms for 3 s.
        try await Task.sleep(for: .milliseconds(30))
        var waits: [Duration] = []
        for i in 0..<20 {
            let t0 = ContinuousClock.now
            if i.isMultiple(of: 2) { try await client.togglePlayback() } else { try await client.next() }
            waits.append(ContinuousClock.now - t0)
            try await Task.sleep(for: .milliseconds(150))
        }
        let lastTap = ContinuousClock.now
        let worst = waits.max()!
        print("worst wait of a tap: \(worst) (×10 for the real player); median \(waits.sorted()[waits.count / 2])")

        // At most one short request ahead: the longest short request the player
        // actually served (a range, nominally 0.1 s; slower when this Mac is
        // busy), plus the tap itself. Never the 3 s list.
        let longestShort = player.log.withLock { log in
            log.filter { !$0.path.contains("/tracks") }.map { $0.end - $0.start }.max() ?? .zero
        }
        print("longest short request served: \(longestShort)")
        #expect(worst < longestShort * 2 + .milliseconds(50))
        #expect(worst < .seconds(1))
        // The slow list was not sent while the person was tapping.
        let sentAt = try #require(await { () async -> ContinuousClock.Instant? in
            _ = await slow.value
            return slowListSent.withLock { $0 }
        }())
        #expect(sentAt > lastTap)
        #expect(player.overlaps.withLock { $0 } == 0)
        download.cancel(); covers.cancel()
        _ = await download.value; _ = await covers.value
    }
}
