import CoreGraphics
import Foundation
import ImageIO
import Synchronization
import Testing
@testable import HAPKit

/// Waits (briefly) until `condition` holds.
func eventually(_ condition: () async -> Bool) async {
    for _ in 0..<400 {
        if await condition() { return }
        try? await Task.sleep(for: .milliseconds(5))
    }
}

@Suite("The request line: priorities, cancellation, coalescing")
struct GateTests {
    let art = URL(string: "http://192.0.2.10:60200/sony/contentdb/v100/audio/albums/images/cover_art/A0000001")!

    @Test func priorityDecidesWhoGoesNext() async throws {
        let (connection, stub) = makeConnection(firstDelay: .seconds(3))
        let gate = connection.gate
        let client = HAPClient(connection: connection)
        // A request holds the line…
        let first = Task { _ = try await connection.getJSON(connection.restURL("/sony/contentdb/v100/services/favorite/tracks")) }
        await eventually { await gate.isBusy }
        // …while four others queue, least urgent first.
        let a = Task { _ = try await connection.getData(art, priority: .prefetch) }
        await eventually { await gate.queueLength == 1 }
        let b = Task { _ = try await connection.getData(art.deletingLastPathComponent().appendingPathComponent("A0000002"), priority: .background) }
        await eventually { await gate.queueLength == 2 }
        let c = Task { _ = try await client.nowPlaying(priority: .normal) }
        await eventually { await gate.queueLength == 3 }
        let d = Task { try await client.togglePlayback() }
        await eventually { await gate.queueLength == 4 }
        for t in [first, a, b, c] { _ = await t.result }
        _ = await d.result
        #expect(await gate.sendOrder == [.normal, .interactive, .normal, .background, .prefetch])
        #expect(stub.peakInFlight == 1)
    }

    @Test func aRequestCancelledWhileWaitingIsNeverSent() async throws {
        let (connection, stub) = makeConnection(firstDelay: .seconds(2))
        let gate = connection.gate
        let first = Task { _ = try await HAPClient(connection: connection).nowPlaying() }
        await eventually { await gate.isBusy }
        let waiting = Task { try await connection.getData(art, priority: .background) }
        await eventually { await gate.queueLength == 1 }
        waiting.cancel()
        let result = await waiting.result
        #expect(throws: CancellationError.self) { try result.get() }
        _ = await first.result
        #expect(await gate.queueLength == 0)
        #expect(!stub.seen.contains { $0.url.path.contains("cover_art") })
    }

    @Test func aRequestAlreadySentIsReadToTheEnd() async throws {
        // The trap: cancelling a sent request frees our line while the player is
        // still busy with it, and the next request then overlaps.
        let (connection, stub) = makeConnection(firstDelay: .milliseconds(500))
        let sent = Task { try await connection.getData(art, priority: .background) }
        await eventually { stub.seen.count == 1 }
        sent.cancel()
        let next = Task { try await HAPClient(connection: connection).nowPlaying() }
        _ = await sent.result
        _ = try await next.value
        #expect(stub.peakInFlight == 1)
        let times = stub.seen.map(\.at)
        #expect(times.count == 2)
        #expect(times[1] - times[0] >= .milliseconds(490))  // the second waited for the first
    }

    @Test func identicalReadsShareOneRequestAndTheUrgentOnePromotesIt() async throws {
        let (connection, stub) = makeConnection(firstDelay: .seconds(2))
        let gate = connection.gate
        let blocker = Task { _ = try await HAPClient(connection: connection).nowPlaying() }
        await eventually { await gate.isBusy }
        let other = art.deletingLastPathComponent().appendingPathComponent("A0000009")
        let bg = Task { try await connection.getData(other, priority: .background) }
        let prefetch = Task { try await connection.getData(art, priority: .prefetch) }
        await eventually { await gate.queueLength == 2 }
        // Someone opens that album: same cover, interactive.
        let tapped = (0..<3).map { _ in Task { try await connection.getData(art, priority: .interactive) } }
        for t in tapped { _ = try await t.value }
        _ = try await prefetch.value
        _ = try await bg.value
        _ = await blocker.result
        let covers = stub.seen.filter { $0.url.path.contains("cover_art") }.map(\.url.lastPathComponent)
        #expect(covers == ["A0000001", "A0000009"])  // shared, and promoted ahead of the background one
    }

    @Test func backgroundWorkCanSeeSomeoneWaiting() async {
        let gate = RequestGate()
        #expect(await gate.hasWaiters(atLeast: .background) == false)
    }
}

@Suite("Cover art: downscale, disk, LRU", .serialized)
struct ArtworkTests {
    static func jpeg(side: Int, red: UInt8) -> Data {
        let ctx = CGContext(data: nil, width: side, height: side, bitsPerComponent: 8, bytesPerRow: 0,
                            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        ctx.setFillColor(CGColor(red: CGFloat(red) / 255, green: 0.3, blue: 0.2, alpha: 1))
        ctx.fill(CGRect(x: 0, y: 0, width: side, height: side))
        return ImageCodec.jpeg(ctx.makeImage()!, quality: 0.9)!
    }

    @Test func coversAreDownscaledToWhatTheScreensDraw() async throws {
        let original = Self.jpeg(side: 2000, red: 200)
        let calls = Mutex(0)
        let dir = tempDir()
        let cache = ArtworkCache(directory: dir) { _, _ in
            calls.withLock { $0 += 1 }
            return original
        }
        let url = URL(string: "http://h:60200/sony/contentdb/v100/audio/albums/images/cover_art/A0000010")!
        let thumb = try #require(await cache.image(url, size: .grid, priority: .background))
        #expect(max(thumb.image.width, thumb.image.height) == 400)
        #expect(await cache.diskCount == 3)  // large (1400 px), grid and row: never the original
        let row = try #require(await cache.image(url, size: .row, priority: .background))
        #expect(max(row.image.width, row.image.height) == 180)
        let large = try #require(await cache.image(url, size: .large, priority: .interactive))
        #expect(max(large.image.width, large.image.height) == 1000)
        let hd = try #require(await cache.image(url, size: .hd, priority: .interactive))
        #expect(max(hd.image.width, hd.image.height) == 1400)  // pixel-sharp at full width, not the 2000 px original
        #expect(calls.withLock { $0 } == 1)  // one download, ever: every size from disk
        #expect(await cache.diskCount == 4)
        // A fresh cache (a relaunch: empty memory) still never asks the player.
        let again = ArtworkCache(directory: dir) { _, _ in calls.withLock { $0 += 1 }; return original }
        #expect(await again.image(url, size: .grid, priority: .background) != nil)
        #expect(await again.image(url, size: .hd, priority: .background) != nil)
        #expect(calls.withLock { $0 } == 1)
        // The player changed the cover: forgotten, fetched again once.
        await again.invalidate([url])
        _ = await again.image(url, size: .grid, priority: .background)
        #expect(calls.withLock { $0 } == 2)
        #expect(cache.cached(url, .grid) != nil)
        #expect(ArtworkSize.fitting(points: 60) == .row)
        #expect(ArtworkSize.fitting(points: 148) == .grid)
        #expect(ArtworkSize.fitting(points: 300) == .large)
        #expect(ArtworkSize.fitting(points: 400) == .hd)
        // The same cover from another address of the player is the same cover.
        let moved = URL(string: "http://10.0.0.9:60200/sony/contentdb/v100/audio/albums/images/cover_art/A0000010")!
        #expect(ArtworkCache.key(for: moved) == ArtworkCache.key(for: url))
        let c = try #require(ImageCodec.averageColor(thumb.image))
        #expect(c.r > 150)
    }

    @Test func aCoverWhoseCellLeftBeforeItsTurnIsNeverRequested() async throws {
        let (connection, stub) = makeConnection(firstDelay: .seconds(1))
        let cache = ArtworkCache(directory: tempDir()) { url, priority in try await connection.getData(url, priority: priority) }
        let blocker = Task { _ = try await HAPClient(connection: connection).nowPlaying() }
        await eventually { await connection.gate.isBusy }
        let url = URL(string: "http://192.0.2.10:60200/sony/contentdb/v100/audio/albums/images/cover_art/A0000077")!
        let cell = Task { await cache.image(url, size: .grid, priority: .prefetch) }
        await eventually { await connection.gate.queueLength == 1 }
        cell.cancel()  // scrolled away
        #expect(await cell.value == nil)
        _ = await blocker.result
        await eventually { await connection.gate.queueLength == 0 }
        #expect(!stub.seen.contains { $0.url.path.contains("cover_art") })
    }

    @Test func diskCacheEvictsTheLeastRecentlyUsed() throws {
        let dir = tempDir()
        let store = ArtworkDiskStore(directory: dir, capBytes: 10_000)
        let blob = Data(repeating: 1, count: 3_000)
        store.write(blob, "a", .grid)
        Thread.sleep(forTimeInterval: 0.01)
        store.write(blob, "b", .grid)
        Thread.sleep(forTimeInterval: 0.01)
        store.write(blob, "c", .grid)
        #expect(store.count == 3)
        store.write(blob, "d", .grid)  // 12 KB > 10 KB: evict down to 8 KB, oldest first
        #expect(store.contains("a", .grid) == false)
        #expect(store.contains("b", .grid) == false)
        #expect(store.contains("d", .grid))
        #expect(store.totalBytes <= 8_000)
        // A fresh store reads the same order back from the files.
        let again = ArtworkDiskStore(directory: dir, capBytes: 10_000)
        #expect(again.contains("c", .grid) && again.contains("d", .grid))
    }

    @Test func aCoverDownloadedInTheBackgroundIsStoredAtTheDrawnSizes() async throws {
        let dir = tempDir()
        defer { try? FileManager.default.removeItem(at: dir) }
        let cache = ArtworkCache(directory: dir) { _, _ in Issue.record("must not fetch"); return Data() }
        let url = URL(string: "http://h:60200/x/cover_art/A0000123")!
        #expect(await cache.ingest(Self.jpeg(side: 1800, red: 120), for: url))
        #expect(await cache.isOnDisk(url, .grid))
        #expect(await cache.diskCount == 3)
        let hd = try #require(await cache.image(url, size: .hd, priority: .interactive))
        #expect(hd.image.width == 1400)
        #expect(await cache.ingest(Data("not an image".utf8), for: URL(string: "http://h/x/A1")!) == false)
    }

    @Test func aSmallSourceIsNeverEnlarged() async throws {
        let small = Self.jpeg(side: 600, red: 40)
        let cache = ArtworkCache(directory: tempDir()) { _, _ in small }
        let url = URL(string: "http://h:60200/x/cover_art/A0000099")!
        let hd = try #require(await cache.image(url, size: .hd, priority: .interactive))
        #expect(hd.image.width == 600)
    }

    @Test func withoutALimitNothingIsEvicted() {
        let store = ArtworkDiskStore(directory: tempDir(), capBytes: nil)
        for i in 0..<50 { store.write(Data(repeating: 1, count: 10_000), "k\(i)", .grid) }
        #expect(store.count == 50)
        store.capBytes = 100_000  // a limit set later trims the oldest
        #expect(store.totalBytes <= 100_000)
        #expect(store.contains("k49", .grid))
    }

    @Test func memoryCacheIsLimitedByBytes() {
        let memory = MemoryCache(costLimit: 1_000)
        let ctx = CGContext(data: nil, width: 4, height: 4, bitsPerComponent: 8, bytesPerRow: 16,
                            space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
        let img = CoverImage(image: ctx.makeImage()!, size: .grid)
        for i in 0..<20 { memory.set(img, "k\(i)", cost: 100) }
        #expect(memory.totalCost <= 1_000)
        #expect(memory.get("k19") != nil)
        #expect(memory.get("k0") == nil)
    }

    @Test func prefetchStepsAsideAndSkipsWhatIsOnDisk() async throws {
        let (connection, stub) = makeConnection(delay: .milliseconds(5))
        let original = Self.jpeg(side: 500, red: 90)
        let cache = ArtworkCache(directory: tempDir()) { url, priority in
            _ = try await connection.getData(url, priority: priority)
            return original
        }
        let urls = (1...6).map { URL(string: "http://192.0.2.10:60200/sony/avContent/storage/cover_art/A\($0)")! }
        _ = await cache.image(urls[0], size: .grid, priority: .interactive)  // already seen
        let prefetcher = ArtworkPrefetcher(cache: cache, gate: connection.gate, pause: .milliseconds(1))
        let allowed = Mutex(false)
        await prefetcher.start(urls: urls) { allowed.withLock { $0 } }
        try await Task.sleep(for: .milliseconds(100))
        #expect(await prefetcher.done == 0)  // Low Power Mode: nothing happens
        allowed.withLock { $0 = true }
        await eventually { await prefetcher.done == 6 }
        #expect(await prefetcher.fetched == 5)
        #expect(stub.seen.filter { $0.url.path.contains("cover_art") }.count == 6)
        #expect(await connection.gate.sent[.prefetch] == 5)
    }
}

@Suite("Volume, as Sony's app sends it")
struct VolumeTests {
    @Test func aZ1ESGetsRelativeStepsAndAToggle() async throws {
        let (connection, stub) = makeConnection(writePause: .zero)
        let client = HAPClient(connection: connection)
        let info = try await client.volumeInfo()
        #expect(info.isStepOnly)  // volume -1: no level of its own
        try await client.stepVolume(up: true)
        try await client.stepVolume(up: false)
        try await client.toggleMute()
        let sent = stub.seen.filter { $0.rpcMethod.hasPrefix("setAudio") }
        #expect(sent.map(\.rpcMethod) == ["setAudioVolume", "setAudioVolume", "setAudioMute"])
        #expect(sent[0].body?["params"][0]["volume"].string == "+1")
        #expect(sent[0].body?["params"][0]["target"].string == "")
        #expect(sent[0].body?["version"].string == "1.0")
        #expect(sent[1].body?["params"][0]["volume"].string == "-1")
        #expect(sent[2].body?["params"][0]["mute"].string == "toggle")
        #expect(sent[2].body?["version"].string == "1.1")
        #expect(sent.allSatisfy { $0.url.path == "/sony/audio" })
    }

    @Test func anS1GetsAnAbsoluteLevel() async throws {
        let (connection, stub) = makeConnection(model: "s1", writePause: .zero)
        let client = HAPClient(connection: connection)
        let info = try await client.volumeInfo()
        #expect(info.isAdjustable)
        try await client.setVolume(info.volume + info.step)
        let sent = try #require(stub.seen.last)
        #expect(sent.body?["params"][0]["volume"].string == String(info.volume + info.step))
    }
}
