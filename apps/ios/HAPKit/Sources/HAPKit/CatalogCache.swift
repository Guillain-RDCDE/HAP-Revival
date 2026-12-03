import Foundation

/// The slow root listings, kept on disk per player.
///
/// A root listing costs a minute or two on the player and the catalogue
/// changes only when someone syncs music, so the app pays once and keeps the
/// result until the person asks for a refresh (or it is a week old). The file
/// stays on the phone: it is the owner's own library metadata.
public struct CatalogSnapshot: Codable, Sendable {
    public var host: String
    public var artists: [Artist]?
    public var albums: [Album]?
    public var playlists: [Playlist]?
    /// Only after an explicit full harvest — it takes an hour and a half on a
    /// 78 000-track library and ties up the player meanwhile.
    public var tracks: [Track]?
    public var artistsAt: Date?
    public var albumsAt: Date?
    public var playlistsAt: Date?
    public var tracksAt: Date?

    public init(host: String) {
        self.host = host
    }
}

public actor CatalogCache {
    public static let maxAge: TimeInterval = 7 * 24 * 3600
    private let directory: URL

    public init(directory: URL? = nil) {
        if let directory {
            self.directory = directory
        } else {
            let base = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first!
            self.directory = base.appendingPathComponent("HAPCatalog", isDirectory: true)
        }
    }

    func fileURL(for host: String) -> URL {
        let safe = host.map { $0.isLetter || $0.isNumber || $0 == "." || $0 == "-" ? $0 : "_" }
        return directory.appendingPathComponent("catalog-\(String(safe)).json")
    }

    public func load(host: String) -> CatalogSnapshot {
        let url = fileURL(for: host)
        guard let data = try? Data(contentsOf: url),
              let snapshot = try? JSONDecoder().decode(CatalogSnapshot.self, from: data)
        else { return CatalogSnapshot(host: host) }
        return snapshot
    }

    public func save(_ snapshot: CatalogSnapshot) {
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        guard let data = try? JSONEncoder().encode(snapshot) else { return }
        try? data.write(to: fileURL(for: snapshot.host), options: .atomic)
    }

    public func clear(host: String) {
        try? FileManager.default.removeItem(at: fileURL(for: host))
    }

    public static func isFresh(_ date: Date?, now: Date = Date()) -> Bool {
        guard let date else { return false }
        return now.timeIntervalSince(date) < maxAge
    }
}
