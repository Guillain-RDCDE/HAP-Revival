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
    /// Album header (up to ~330 pt).
    case large
    /// Now Playing at full width: 1400 px on the long side is pixel-sharp at
    /// 3× on the largest iPhone and on an iPad or a Mac running the app. Never
    /// upscaled beyond the source. Kept for good; every smaller size can be made
    /// again from it without asking the player. The player's original is not kept.
    case hd

    public var maxPixels: Int {
        switch self {
        case .row: return 180
        case .grid: return 400
        case .large: return 1000
        case .hd: return 1400
        }
    }

    /// The smallest size that is sharp at `points` on a `scale`× screen.
    public static func fitting(points: Double, scale: Double = 3) -> ArtworkSize {
        let px = points * scale
        return allCases.first { Double($0.maxPixels) >= px * 0.9 } ?? .hd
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
    /// nil: no limit, nothing is ever evicted (the default).
    var capBytes: Int? {
        get { lock.withLock { _cap } }
        set {
            lock.withLock {
                _cap = newValue
                loadIndex()
                if let cap = newValue, total > cap { evict(to: cap * 8 / 10) }
            }
        }
    }
    private var _cap: Int?
    private let lock = NSLock()
    private var index: [String: (size: Int, used: Date)]?
    private var total = 0

    init(directory: URL, capBytes: Int?) {
        self.directory = directory
        _cap = capBytes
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
            if let cap = _cap, total > cap { evict(to: cap * 8 / 10) }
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

    /// Forget every size of one cover (the player changed it).
    func remove(_ key: String) {
        lock.withLock {
            loadIndex()
            for s in ArtworkSize.allCases {
                let name = fileName(key, s)
                if let old = index?.removeValue(forKey: name) {
                    total -= old.size
                    try? FileManager.default.removeItem(at: directory.appendingPathComponent(name))
                }
            }
        }
    }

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

    public init(directory: URL, diskCapBytes: Int? = nil, memoryCapBytes: Int = 64 << 20, fetcher: Fetcher? = nil) {
        disk = ArtworkDiskStore(directory: directory, capBytes: diskCapBytes)
        memory = MemoryCache(costLimit: memoryCapBytes)
        self.fetcher = fetcher
    }

    /// Application Support (iOS never purges it), excluded from backups. Covers
    /// kept in Caches by earlier builds are moved over once.
    public static func defaultDirectory() -> URL {
        let fm = FileManager.default
        var url = fm.urls(for: .applicationSupportDirectory, in: .userDomainMask).first!
            .appendingPathComponent("HAPCovers", isDirectory: true)
        let old = fm.urls(for: .cachesDirectory, in: .userDomainMask).first!.appendingPathComponent("HAPCovers", isDirectory: true)
        if !fm.fileExists(atPath: url.path) {
            try? fm.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
            if fm.fileExists(atPath: old.path) { try? fm.moveItem(at: old, to: url) }
            try? fm.createDirectory(at: url, withIntermediateDirectories: true)
        }
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? url.setResourceValues(values)
        return url
    }

    /// nil: unlimited (the default). A limit evicts the least recently used.
    public func setDiskCap(_ bytes: Int?) { disk.capBytes = bytes }

    /// The player changed these covers: forget them, the next display fetches them again.
    public func invalidate(_ urls: [URL]) {
        for url in urls {
            let key = Self.key(for: url)
            disk.remove(key)
            for s in ArtworkSize.allCases { memory.remove(key + s.rawValue) }
        }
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

    /// On disk at this size, or derivable from the HD original without the player.
    public func isOnDisk(_ url: URL, _ size: ArtworkSize = .grid) -> Bool {
        let key = Self.key(for: url)
        return disk.contains(key, size) || disk.contains(key, .hd)
    }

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
        return fromDisk(key: key, size: size)
    }

    /// The size from disk, else made from the HD original on disk (and stored).
    private func fromDisk(key: String, size: ArtworkSize) -> CoverImage? {
        if let data = disk.read(key, size), let cg = ImageCodec.decode(data) {
            return remember(CoverImage(image: cg, size: size), key + size.rawValue)
        }
        guard size != .hd, let original = disk.read(key, .hd) else { return nil }
        var made: CoverImage?
        autoreleasepool {
            if let cg = ImageCodec.downsample(original, maxPixels: size.maxPixels) {
                if let jpeg = ImageCodec.jpeg(cg) { disk.write(jpeg, key, size) }
                made = CoverImage(image: cg, size: size)
            }
        }
        return made.map { remember($0, key + size.rawValue) }
    }

    /// Store what the player sent at the sizes drawn: the large one (1400 px,
    /// high quality) and the list sizes. The original itself is dropped.
    private func store(_ original: Data, key: String, upTo size: ArtworkSize) -> CoverImage? {
        var wanted: CoverImage?
        autoreleasepool {
            for s in ArtworkSize.allCases where s == .hd || s <= .grid || s <= size {
                // ImageIO never enlarges: a 600 px source stays 600 px.
                guard let cg = ImageCodec.downsample(original, maxPixels: s.maxPixels) else { continue }
                if let jpeg = ImageCodec.jpeg(cg, quality: s == .hd ? 0.92 : 0.85) { disk.write(jpeg, key, s) }
                if s == size { wanted = CoverImage(image: cg, size: s) }
            }
        }
        return wanted
    }

    private func load(_ url: URL, key: String, size: ArtworkSize, priority: RequestPriority) async -> CoverImage? {
        // Never ask the player for a cover the disk has, at any size.
        if let local = fromDisk(key: key, size: size) { return local }
        guard let fetcher, let original = try? await fetcher(url, priority) else { return nil }
        downloads += 1
        return store(original, key: key, upTo: size).map { remember($0, key + size.rawValue) }
    }

    private func remember(_ image: CoverImage, _ key: String) -> CoverImage {
        memory.set(image, key, cost: ImageCodec.cost(image.image))
        return image
    }

    /// A cover downloaded elsewhere (the background session): stored at the
    /// list sizes and 1400 px, the original then dropped by the caller.
    @discardableResult
    public func ingest(_ original: Data, for url: URL) -> Bool {
        let key = Self.key(for: url)
        if disk.contains(key, .hd) { return true }
        guard ImageCodec.decode(original) != nil else { return false }
        _ = store(original, key: key, upTo: .grid)
        return disk.contains(key, .hd)
    }

    /// Fetch and store a cover without decoding it for display (the prefetcher).
    /// True when it is on disk afterwards.
    @discardableResult
    public func prefetch(_ url: URL, size: ArtworkSize = .grid, priority: RequestPriority = .prefetch) async -> Bool {
        await prefetchOutcome(url, size: size, priority: priority) == .stored
    }

    public enum PrefetchOutcome: Equatable, Sendable {
        case stored
        /// The player could not be reached (timeout, refused, network gone).
        case unreachable
        /// The player answered, but not with a cover (an error, not an image).
        case failed
    }

    public func prefetchOutcome(_ url: URL, size: ArtworkSize = .grid, priority: RequestPriority = .prefetch) async -> PrefetchOutcome {
        let key = Self.key(for: url)
        if disk.contains(key, .hd) || disk.contains(key, size) { return .stored }
        if let task = inFlight[key + size.rawValue] { return await task.value != nil ? .stored : .failed }
        guard let fetcher else { return .failed }
        let original: Data
        do {
            original = try await fetcher(url, priority)
        } catch let error as HAPError where error.isUnreachable {
            return .unreachable
        } catch is CancellationError {
            return .failed
        } catch {
            return .failed
        }
        downloads += 1
        return store(original, key: key, upTo: size) != nil || disk.contains(key, .hd) ? .stored : .failed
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

    func remove(_ key: String) {
        lock.withLock {
            if let e = items.removeValue(forKey: key) { totalCost -= e.1 }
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
/// Whether the player can take cover downloads now. A player in standby, or
/// one that stopped answering (three failures in a row), pauses every download
/// at once; it resumes by itself when the player is seen awake again.
public actor PlayerAvailability {
    public enum Pause: String, Sendable, Equatable {
        case standby, unreachable
    }

    public static let failuresBeforePause = 3

    public private(set) var pause: Pause?
    private var failures = 0
    private var firstFailure: ContinuousClock.Instant?
    private var onChange: (@Sendable (Pause?) -> Void)?
    /// Failures must also span this long: a burst of lost connections when the
    /// app comes back from the background is not a player gone.
    private let minimumSpan: Duration

    public init(minimumSpan: Duration = .seconds(5)) {
        self.minimumSpan = minimumSpan
    }

    public func observe(_ handler: @escaping @Sendable (Pause?) -> Void) {
        onChange = handler
        handler(pause)
    }

    public var isPaused: Bool { pause != nil }

    /// The player's power status ("active", "standby").
    public func power(_ status: String) {
        if status == "standby" {
            set(.standby)
        } else if status == "active" {
            failures = 0
            firstFailure = nil
            set(nil)
        }
    }

    /// Any answer from the player (now playing, a cover): it is there.
    public func answered() {
        failures = 0
        firstFailure = nil
        if pause == .unreachable { set(nil) }
    }

    /// A request that never reached the player.
    public func unreachable() {
        failures += 1
        let first = firstFailure ?? .now
        firstFailure = first
        if failures >= Self.failuresBeforePause, ContinuousClock.now - first >= minimumSpan, pause == nil {
            set(.unreachable)
        }
    }

    private func set(_ p: Pause?) {
        guard p != pause else { return }
        pause = p
        onChange?(p)
    }
}

public actor ArtworkPrefetcher {
    private let cache: ArtworkCache
    private let gate: RequestGate
    private let availability: PlayerAvailability?
    private var task: Task<Void, Never>?
    public private(set) var done = 0
    public private(set) var fetched = 0
    public private(set) var total = 0
    public let pause: Duration

    public init(cache: ArtworkCache, gate: RequestGate, pause: Duration = .milliseconds(150), availability: PlayerAvailability? = nil) {
        self.cache = cache
        self.gate = gate
        self.pause = pause
        self.availability = availability
    }

    public var isRunning: Bool { task != nil }

    private var generation = 0

    public func start(urls: [URL], shouldRun: @escaping @Sendable () async -> Bool) {
        task?.cancel()
        total = urls.count
        done = 0
        fetched = 0
        generation += 1
        let mine = generation
        task = Task { [cache, gate, pause, availability] in
            var index = 0
            while index < urls.count {
                if Task.isCancelled { break }
                // Paused (standby, unreachable): nothing is sent; resumes by itself.
                if let availability, await availability.isPaused {
                    try? await Task.sleep(for: .seconds(1))
                    continue
                }
                let allowed = await shouldRun()
                let busy = await gate.hasWaiters(atLeast: .background)
                guard allowed && !busy else {
                    try? await Task.sleep(for: .seconds(allowed ? 0.3 : 5))
                    continue
                }
                let url = urls[index]
                if await !cache.isOnDisk(url, .grid) {
                    let outcome = await cache.prefetchOutcome(url)
                    switch outcome {
                    case .stored:
                        self.countFetched()
                        await availability?.answered()
                    case .unreachable:
                        await availability?.unreachable()
                    case .failed:
                        await availability?.answered()
                    }
                    try? await Task.sleep(for: pause)
                    // A cover the player could not be reached for is tried again later.
                    if outcome == .unreachable, availability != nil { continue }
                }
                index += 1
                self.countDone()
            }
            self.finished(mine)
        }
    }

    private func countDone() { done += 1 }
    private func countFetched() { fetched += 1 }
    /// Only the run that is still the current one clears it (a replaced run ends quietly).
    private func finished(_ run: Int) { if run == generation { task = nil } }

    public func stop() {
        task?.cancel()
        task = nil
    }
}
