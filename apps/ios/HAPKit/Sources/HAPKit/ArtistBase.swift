import CryptoKit
import Foundation

/// Artist photos from HAP Revival's artist base.
///
/// The player keeps no artist pictures (and must not be given any: a file
/// carrying them stalled its database update, research note 2026-12-03). HAP
/// Revival publishes its own base instead: faces from Wikimedia Commons, cropped
/// square around the face, as plain files:
///
///     v1/index/<xx>.json   {key: {"q": "Q123", "a": author, "l": licence, "s": Commons page}}
///     v1/img/<q>-128.jpg, <q>-512.jpg
///
/// `xx` is the first byte of SHA-1(key), key = the name without accents, in
/// lower case, letters and digits only. The app asks only for the shards of the
/// artists it shows: the server never sees the library. Everything is kept on
/// disk (images for good, shards for a week) and every failure is silent: the
/// screens keep their album cover or monogram.
public actor ArtistBase {
    public static let shared = ArtistBase()
    public static let baseURL = URL(string: "https://hap.65-21-84-201.sslip.io/v1")!
    /// A shard is asked again after this long (the base grows).
    public static let shardMaxAge: TimeInterval = 7 * 24 * 3600

    public struct Entry: Sendable, Equatable, Codable {
        public let q: String
        public let a: String?
        public let l: String?
        public let s: String?
        public var author: String { a ?? "" }
        public var license: String { l ?? "" }
        public var page: URL? { s.flatMap(URL.init(string:)) }
    }

    public typealias Fetch = @Sendable (URL) async throws -> Data

    private let directory: URL
    private let fetch: Fetch
    private let now: @Sendable () -> Date
    private var shards: [String: [String: Entry]] = [:]
    private var loading: [String: Task<[String: Entry], Never>] = [:]
    private var images: [String: Data] = [:]

    public init(directory: URL? = nil, fetch: Fetch? = nil, now: @escaping @Sendable () -> Date = Date.init) {
        self.directory = directory ?? FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("ArtistBase", isDirectory: true)
        self.fetch = fetch ?? { url in
            var request = URLRequest(url: url, timeoutInterval: 20)
            request.setValue("HAP-Revival", forHTTPHeaderField: "User-Agent")
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
            return data
        }
        self.now = now
    }

    // MARK: - Keys

    /// "Björk" → "bjork"; "Angus & Julia Stone" → "angusjuliastone".
    /// Same as tools/artistbase/build_base.py and the web and Android apps.
    public static func key(_ name: String) -> String {
        let decomposed = name.decomposedStringWithCompatibilityMapping
        let noMarks = String(String.UnicodeScalarView(decomposed.unicodeScalars.filter {
            switch $0.properties.generalCategory {
            case .nonspacingMark, .spacingMark, .enclosingMark: return false
            default: return true
            }
        }))
        return String(noMarks.lowercased().filter { $0.isLetter || $0.isNumber })
    }

    public static func shard(_ key: String) -> String {
        let digest = Insecure.SHA1.hash(data: Data(key.utf8))
        let first = Array(digest)[0]
        return String(format: "%02x", first)
    }

    // MARK: - Lookups

    /// The artist's entry in the base, or nil (not in it, or offline).
    public func entry(for name: String) async -> Entry? {
        let key = Self.key(name)
        guard !key.isEmpty else { return nil }
        return await shard(Self.shard(key))[key]
    }

    /// The photo, 128 or 512 pixels square; nil when there is none.
    public func photo(for name: String, size: Int) async -> Data? {
        guard let entry = await entry(for: name) else { return nil }
        let px = size > 128 ? 512 : 128
        let file = "\(entry.q)-\(px).jpg"
        if let hit = images[file] { return hit }
        let path = directory.appendingPathComponent("img/\(file)")
        if let data = try? Data(contentsOf: path) {
            remember(file, data)
            return data
        }
        guard let data = try? await fetch(Self.baseURL.appendingPathComponent("img/\(file)")),
              data.starts(with: [0xFF, 0xD8, 0xFF]) else { return nil }
        try? FileManager.default.createDirectory(at: path.deletingLastPathComponent(), withIntermediateDirectories: true)
        try? data.write(to: path, options: .atomic)
        remember(file, data)
        return data
    }

    private func remember(_ file: String, _ data: Data) {
        if images.count > 300 { images.removeAll(keepingCapacity: true) }
        images[file] = data
    }

    private func shard(_ xx: String) async -> [String: Entry] {
        if let hit = shards[xx] { return hit }
        if let running = loading[xx] { return await running.value }
        let path = directory.appendingPathComponent("index/\(xx).json")
        let fresh: Bool = {
            guard let date = (try? FileManager.default.attributesOfItem(atPath: path.path))?[.modificationDate] as? Date
            else { return false }
            return now().timeIntervalSince(date) < Self.shardMaxAge
        }()
        let task = Task<[String: Entry], Never> { [fetch] in
            if fresh, let data = try? Data(contentsOf: path), let parsed = Self.parse(data) { return parsed }
            if let data = try? await fetch(Self.baseURL.appendingPathComponent("index/\(xx).json")),
               let parsed = Self.parse(data) {
                try? FileManager.default.createDirectory(at: path.deletingLastPathComponent(), withIntermediateDirectories: true)
                try? data.write(to: path, options: .atomic)
                return parsed
            }
            // Offline: an old copy is better than nothing.
            if let data = try? Data(contentsOf: path), let parsed = Self.parse(data) { return parsed }
            return [:]
        }
        loading[xx] = task
        let result = await task.value
        loading[xx] = nil
        if !result.isEmpty || fresh { shards[xx] = result }
        return result
    }

    static func parse(_ data: Data) -> [String: Entry]? {
        try? JSONDecoder().decode([String: Entry].self, from: data)
    }
}
