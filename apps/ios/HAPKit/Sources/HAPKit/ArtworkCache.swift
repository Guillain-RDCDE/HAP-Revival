import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

/// The sizes covers are kept at: what the screens actually draw, at 3×.
/// The player's full-size art (up to ~2000 px) is never stored.
public enum ArtworkSize: String, Sendable, CaseIterable, Comparable {
    /// List rows (46–60 pt).
    case row
    /// Grid cells and shelves (up to ~150 pt).
    case grid
    /// Album header and Now Playing (up to ~330 pt).
    case large

    public var maxPixels: Int {
        switch self {
        case .row: return 180
        case .grid: return 400
        case .large: return 1000
        }
    }

    /// The smallest size that is sharp at `points` on a `scale`× screen.
    public static func fitting(points: Double, scale: Double = 3) -> ArtworkSize {
        let px = points * scale
        return allCases.first { Double($0.maxPixels) >= px * 0.9 } ?? .large
    }

    public static func < (a: ArtworkSize, b: ArtworkSize) -> Bool { a.maxPixels < b.maxPixels }
}

/// Decoding and encoding without ever holding a full-size bitmap.
public enum ImageCodec {
    /// Decode `data` straight to at most `maxPixels` on its long side (ImageIO
    /// thumbnailing: the full-size image is never decoded), ready to draw.
    public static func downsample(_ data: Data, maxPixels: Int) -> CGImage? {
        let sourceOptions = [kCGImageSourceShouldCache: false] as CFDictionary
        guard let source = CGImageSourceCreateWithData(data as CFData, sourceOptions) else { return nil }
        let options = [
            kCGImageSourceCreateThumbnailFromImageAlways: true,
            kCGImageSourceShouldCacheImmediately: true,
            kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: maxPixels,
        ] as CFDictionary
        return CGImageSourceCreateThumbnailAtIndex(source, 0, options)
    }

    /// Decode a small file as it is (already downscaled), ready to draw.
    public static func decode(_ data: Data) -> CGImage? {
        guard let source = CGImageSourceCreateWithData(data as CFData, [kCGImageSourceShouldCache: false] as CFDictionary)
        else { return nil }
        return CGImageSourceCreateImageAtIndex(source, 0, [kCGImageSourceShouldCacheImmediately: true] as CFDictionary)
    }

    public static func jpeg(_ image: CGImage, quality: Double = 0.82) -> Data? {
        let out = NSMutableData()
        guard let dest = CGImageDestinationCreateWithData(out, UTType.jpeg.identifier as CFString, 1, nil) else { return nil }
        CGImageDestinationAddImage(dest, image, [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
        guard CGImageDestinationFinalize(dest) else { return nil }
        return out as Data
    }

    /// The average colour, from a 1 × 1 redraw. Cheap on a thumbnail.
    public static func averageColor(_ image: CGImage) -> RGBA? {
        var pixel = [UInt8](repeating: 0, count: 4)
        let ok = pixel.withUnsafeMutableBytes { buf -> Bool in
            guard let ctx = CGContext(
                data: buf.baseAddress, width: 1, height: 1, bitsPerComponent: 8, bytesPerRow: 4,
                space: CGColorSpaceCreateDeviceRGB(), bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
            else { return false }
            ctx.interpolationQuality = .medium
            ctx.draw(image, in: CGRect(x: 0, y: 0, width: 1, height: 1))
            return true
        }
        return ok ? RGBA(r: Int(pixel[0]), g: Int(pixel[1]), b: Int(pixel[2])) : nil
    }

    public static func cost(_ image: CGImage) -> Int { image.bytesPerRow * image.height }
}

/// Downscaled covers on disk, with a size cap and least-recently-used eviction.
///
/// One small JPEG per cover and size. The last use of each is its file's
/// modification date (touched at most once a day), so the order survives
/// relaunches; the index is read from the directory once, lazily.
final class ArtworkDiskStore: @unchecked Sendable {
    let directory: URL
    let capBytes: Int
    private let lock = NSLock()
    private var index: [String: (size: Int, used: Date)]?
    private var total = 0

    init(directory: URL, capBytes: Int) {
        self.directory = directory
        self.capBytes = capBytes
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    }

    private func loadIndex() {
        guard index == nil else { return }
        var idx: [String: (Int, Date)] = [:]
        var sum = 0
        let keys: [URLResourceKey] = [.fileSizeKey, .contentModificationDateKey]
        let files = (try? FileManager.default.contentsOfDirectory(at: directory, includingPropertiesForKeys: keys)) ?? []
        for f in files where f.pathExtension == "jpg" {
            let v = try? f.resourceValues(forKeys: Set(keys))
            let size = v?.fileSize ?? 0
            idx[f.lastPathComponent] = (size, v?.contentModificationDate ?? .distantPast)
            sum += size
        }
        index = idx
        total = sum
    }

    func fileName(_ key: String, _ size: ArtworkSize) -> String { "\(key)-\(size.rawValue).jpg" }

    func contains(_ key: String, _ size: ArtworkSize) -> Bool {
        lock.withLock {
            loadIndex()
            return index?[fileName(key, size)] != nil
        }
    }

    func read(_ key: String, _ size: ArtworkSize) -> Data? {
        let name = fileName(key, size)
        let known: (Int, Date)? = lock.withLock {
            loadIndex()
            return index?[name]
        }
        guard let known else { return nil }
        let url = directory.appendingPathComponent(name)
        guard let data = try? Data(contentsOf: url) else {
            lock.withLock {
                if let old = index?.removeValue(forKey: name) { total -= old.size }
            }
            return nil
        }
        if Date().timeIntervalSince(known.1) > 24 * 3600 {
            let now = Date()
            try? FileManager.default.setAttributes([.modificationDate: now], ofItemAtPath: url.path)
            lock.withLock { index?[name] = (known.0, now) }
        }
        return data
    }

    func write(_ data: Data, _ key: String, _ size: ArtworkSize) {
        let name = fileName(key, size)
        try? data.write(to: directory.appendingPathComponent(name), options: .atomic)
        lock.withLock {
            loadIndex()
            if let old = index?[name] { total -= old.size }
            index?[name] = (data.count, Date())
            total += data.count
            if total > capBytes { evict(to: capBytes * 8 / 10) }
        }
    }

    /// Oldest first until under `target`. Called with the lock held.
    private func evict(to target: Int) {
        guard let idx = index else { return }
        for (name, entry) in idx.sorted(by: { $0.value.used < $1.value.used }) {
            if total <= target { break }
            try? FileManager.default.removeItem(at: directory.appendingPathComponent(name))
            index?[name] = nil
            total -= entry.size
        }
    }

    var totalBytes: Int { lock.withLock { loadIndex(); return total } }
    var count: Int { lock.withLock { loadIndex(); return index?.count ?? 0 } }

    func removeAll() {
        lock.withLock {
            try? FileManager.default.removeItem(at: directory)
            try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            index = [:]
            total = 0
        }
    }
}

/// A decoded cover, shareable across threads (CGImage is immutable).
public final class CoverImage: @unchecked Sendable {
    public let image: CGImage
    public let size: ArtworkSize
    public init(image: CGImage, size: ArtworkSize) {
        self.image = image
        self.size = size
    }
}

/// Covers: memory → disk → the player, each fetched once.
///
/// A cover is downloaded once, downscaled on the device to the two sizes the
/// screens draw (ImageIO thumbnailing, so the full-size picture is never
/// decoded), stored as JPEG under a size cap with least-recently-used eviction,
/// and kept decoded in a memory cache limited by bytes. Decoding happens on
/// this actor, never on the main thread. Two screens asking for the same cover
/// share one download.
public actor ArtworkCache {
    public typealias Fetcher = @Sendable (URL, RequestPriority) async throws -> Data

    private let disk: ArtworkDiskStore
    private nonisolated let memory: MemoryCache
    private var inFlight: [String: Task<CoverImage?, Never>] = [:]
    private var fetcher: Fetcher?
    /// Instrumentation: covers fetched from the player.
    public private(set) var downloads = 0

    public init(directory: URL, diskCapBytes: Int = 300 << 20, memoryCapBytes: Int = 48 << 20, fetcher: Fetcher? = nil) {
        disk = ArtworkDiskStore(directory: directory, capBytes: diskCapBytes)
        memory = MemoryCache(costLimit: memoryCapBytes)
        self.fetcher = fetcher
    }

    public static func defaultDirectory() -> URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first!
            .appendingPathComponent("HAPCovers", isDirectory: true)
    }

    public func setFetcher(_ fetcher: Fetcher?, promoter: Promoter? = nil) {
        self.fetcher = fetcher
        self.promoter = promoter
    }

    public typealias Promoter = @Sendable (URL, RequestPriority) async -> Void
    private var promoter: Promoter?
    private var flightPriority: [String: RequestPriority] = [:]

    /// A cover waiting for its turn is wanted sooner (its cell came on screen).
    public func promote(_ url: URL, size: ArtworkSize, to priority: RequestPriority) async {
        let flightKey = Self.key(for: url) + size.rawValue
        guard inFlight[flightKey] != nil, (flightPriority[flightKey] ?? .prefetch) < priority else { return }
        flightPriority[flightKey] = priority
        await promoter?(url, priority)
    }

    /// The cover's name, the same whatever address the player had: its path.
    public nonisolated static func key(for url: URL) -> String {
        var s = url.path
        if let q = url.query { s += "?" + q }
        var h: UInt64 = 0xcbf29ce484222325
        for b in s.utf8 { h = (h ^ UInt64(b)) &* 0x100000001b3 }
        return String(h, radix: 16)
    }

    /// Already decoded in memory: no waiting at all (for a view's first frame).
    /// A larger size will do.
    public nonisolated func cached(_ url: URL, _ size: ArtworkSize) -> CoverImage? {
        let key = Self.key(for: url)
        for s in ArtworkSize.allCases where s >= size {
            if let hit = memory.get(key + s.rawValue) { return hit }
        }
        return nil
    }

    public func isOnDisk(_ url: URL, _ size: ArtworkSize = .grid) -> Bool { disk.contains(Self.key(for: url), size) }

    /// The cover at `size`: from memory, else disk, else the player at `priority`.
    ///
    /// When every caller waiting for a cover is cancelled (its cell scrolled
    /// away) before the request reached the player, the request leaves the line.
    public func image(_ url: URL, size: ArtworkSize, priority: RequestPriority) async -> CoverImage? {
        let key = Self.key(for: url)
        if let hit = memory.get(key + size.rawValue) { return hit }
        let flightKey = key + size.rawValue
        let task: Task<CoverImage?, Never>
        if let existing = inFlight[flightKey] {
            task = existing
            if priority > (flightPriority[flightKey] ?? .prefetch) {
                flightPriority[flightKey] = priority
                await promoter?(url, priority)
            }
        } else {
            flightPriority[flightKey] = priority
            task = Task<CoverImage?, Never> { await self.load(url, key: key, size: size, priority: priority) }
            inFlight[flightKey] = task
        }
        interest[flightKey, default: 0] += 1
        let result = await withTaskCancellationHandler {
            await task.value
        } onCancel: {
            Task { await self.giveUp(flightKey) }
        }
        if inFlight[flightKey] == task { inFlight[flightKey] = nil; interest[flightKey] = nil; flightPriority[flightKey] = nil }
        return result
    }

    private var interest: [String: Int] = [:]

    private func giveUp(_ flightKey: String) {
        guard let n = interest[flightKey] else { return }
        if n <= 1 {
            interest[flightKey] = nil
            inFlight.removeValue(forKey: flightKey)?.cancel()
        } else {
            interest[flightKey] = n - 1
        }
    }

    /// From memory or disk only: never asks the player.
    public func local(_ url: URL, size: ArtworkSize) -> CoverImage? {
        let key = Self.key(for: url)
        if let hit = memory.get(key + size.rawValue) { return hit }
        guard let data = disk.read(key, size), let cg = ImageCodec.decode(data) else { return nil }
        return remember(CoverImage(image: cg, size: size), key + size.rawValue)
    }

    private func load(_ url: URL, key: String, size: ArtworkSize, priority: RequestPriority) async -> CoverImage? {
        if let data = disk.read(key, size), let cg = ImageCodec.decode(data) {
            return remember(CoverImage(image: cg, size: size), key + size.rawValue)
        }
        guard let fetcher, let original = try? await fetcher(url, priority) else { return nil }
        downloads += 1
        // The size asked for and the smaller ones, from the one download; the
        // original is dropped right after, never stored.
        var wanted: CoverImage?
        autoreleasepool {
            for s in ArtworkSize.allCases where s <= size {
                guard let cg = ImageCodec.downsample(original, maxPixels: s.maxPixels) else { continue }
                if let jpeg = ImageCodec.jpeg(cg) { disk.write(jpeg, key, s) }
                if s == size { wanted = CoverImage(image: cg, size: s) }
            }
        }
        return wanted.map { remember($0, key + size.rawValue) }
    }

    private func remember(_ image: CoverImage, _ key: String) -> CoverImage {
        memory.set(image, key, cost: ImageCodec.cost(image.image))
        return image
    }

    /// Fetch and store a cover without decoding it for display (the prefetcher).
    /// True when it is on disk afterwards.
    @discardableResult
    public func prefetch(_ url: URL, size: ArtworkSize = .grid, priority: RequestPriority = .prefetch) async -> Bool {
        let key = Self.key(for: url)
        if disk.contains(key, size) { return true }
        if let task = inFlight[key + size.rawValue] { return await task.value != nil }
        guard let fetcher, let original = try? await fetcher(url, priority) else { return false }
        downloads += 1
        autoreleasepool {
            for s in ArtworkSize.allCases where s <= size {
                if let cg = ImageCodec.downsample(original, maxPixels: s.maxPixels), let jpeg = ImageCodec.jpeg(cg) {
                    disk.write(jpeg, key, s)
                }
            }
        }
        return true
    }

    public var diskBytes: Int { disk.totalBytes }
    public var diskCount: Int { disk.count }
    public nonisolated var memoryBytes: Int { memory.totalCost }

    public func clear() {
        disk.removeAll()
        memory.removeAll()
    }

    public nonisolated func trimMemory() { memory.removeAll() }
}

/// A byte-limited LRU of decoded covers, safe from any thread.
final class MemoryCache: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [String: (CoverImage, Int, UInt64)] = [:]
    private var clock: UInt64 = 0
    private(set) var totalCost = 0
    let costLimit: Int

    init(costLimit: Int) { self.costLimit = costLimit }

    func get(_ key: String) -> CoverImage? {
        lock.withLock {
            guard var e = items[key] else { return nil }
            clock += 1
            e.2 = clock
            items[key] = e
            return e.0
        }
    }

    func set(_ image: CoverImage, _ key: String, cost: Int) {
        lock.withLock {
            clock += 1
            if let old = items[key] { totalCost -= old.1 }
            items[key] = (image, cost, clock)
            totalCost += cost
            guard totalCost > costLimit else { return }
            for (k, e) in items.sorted(by: { $0.value.2 < $1.value.2 }) {
                if totalCost <= costLimit * 8 / 10 { break }
                items[k] = nil
                totalCost -= e.1
            }
        }
    }

    func removeAll() {
        lock.withLock {
            items = [:]
            totalCost = 0
        }
    }
}

/// Covers fetched ahead of time at the lowest priority: the screenful after
/// what is visible (each new list replaces the previous one).
///
/// One request at a time and only when nothing more urgent is waiting, so a
/// person's tap always jumps the queue; a short pause between two. Covers
/// already on disk are skipped, so it resumes where it left off. Stops when
/// `shouldRun` says so (Low Power Mode, low battery, app in the background).
public actor ArtworkPrefetcher {
    private let cache: ArtworkCache
    private let gate: RequestGate
    private var task: Task<Void, Never>?
    public private(set) var done = 0
    public private(set) var fetched = 0
    public private(set) var total = 0
    public let pause: Duration

    public init(cache: ArtworkCache, gate: RequestGate, pause: Duration = .milliseconds(150)) {
        self.cache = cache
        self.gate = gate
        self.pause = pause
    }

    public var isRunning: Bool { task != nil }

    public func start(urls: [URL], shouldRun: @escaping @Sendable () async -> Bool) {
        task?.cancel()
        total = urls.count
        done = 0
        fetched = 0
        task = Task { [cache, gate, pause] in
            for url in urls {
                if Task.isCancelled { break }
                while true {
                    let allowed = await shouldRun()
                    let busy = await gate.hasWaiters(atLeast: .background)
                    if allowed && !busy { break }
                    if Task.isCancelled { return }
                    try? await Task.sleep(for: .seconds(allowed ? 0.3 : 5))
                }
                let wasThere = await cache.isOnDisk(url, .grid)
                if !wasThere {
                    if await cache.prefetch(url) { self.countFetched() }
                    try? await Task.sleep(for: pause)
                }
                self.countDone()
            }
            self.finished()
        }
    }

    private func countDone() { done += 1 }
    private func countFetched() { fetched += 1 }
    private func finished() { task = nil }

    public func stop() {
        task?.cancel()
        task = nil
    }
}
