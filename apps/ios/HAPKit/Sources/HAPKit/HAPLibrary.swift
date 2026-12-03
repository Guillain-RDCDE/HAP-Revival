import Foundation

/// The music library, over the player's REST API (`/sony/contentdb/v100`).
///
/// Mirrors `tools/hap_library.py`. Two facts shape it (docs/03-network-api.md):
///
/// - **Unfiltered root listings are slow and the cost is fixed.** `audio/albums`
///   costs 28–122 s whether you ask for 2 rows or 5000 — the price of
///   `paging.total` counting the table. So ask for big pages, and cache.
/// - **Anything scoped by id is fast.** `albums/{id}/tracks`,
///   `artists/{id}/albums`, `playlists/{id}/tracks`, favourites: sub-second.
///   Never cached.
///
/// The caching of root listings lives in `CatalogCache`, which the app keeps on
/// disk so the slow first listing is paid once, not on every launch.
public struct HAPLibrary: Sendable {
    public static let basePath = "/sony/contentdb/v100"
    /// The player answers 400 above this; it does not clamp.
    public static let maxLimit = 5000
    /// Root listings retry with a deadline that doubles each time: a larger
    /// catalogue is slower, not broken (gotcha 7).
    public static let rootRetries = 3

    public let connection: HAPConnection

    public init(connection: HAPConnection) {
        self.connection = connection
    }

    // MARK: Transport

    func url(_ path: String, offset: Int? = nil, limit: Int? = nil) -> URL {
        var query: [String: String] = [:]
        if let offset { query["offset"] = String(offset) }
        if let limit { query["limit"] = String(min(limit, Self.maxLimit)) }
        return connection.restURL("\(Self.basePath)/\(path)", query: query)
    }

    /// Items under the collection's plural key, plus paging. A single-object
    /// lookup reuses the plural key with one element — except `genres/{id}`,
    /// which answers a singular `genre`.
    static func unpack(_ data: JSON) -> (items: [JSON], total: Int, offset: Int, next: String) {
        var items: [JSON] = []
        for key in ["tracks", "albums", "artists", "genres", "playlists"] {
            if let list = data[key].array { items = list; break }
        }
        if items.isEmpty {
            for key in ["genre", "album", "artist", "track", "playlist"] where data[key].object != nil {
                items = [data[key]]
                break
            }
        }
        let paging = data["paging"]
        return (items, paging.int("total", default: items.count), paging.int("offset"), paging.string("next"))
    }

    func fetch(
        _ path: String, offset: Int? = nil, limit: Int? = nil, priority: RequestPriority = .normal,
        timeout: TimeInterval = HAPTimeouts.scoped
    ) async throws -> (items: [JSON], total: Int, offset: Int, next: String) {
        Self.unpack(try await connection.getJSON(url(path, offset: offset, limit: limit), priority: priority, timeout: timeout))
    }

    /// A root listing page, retried with a doubling deadline.
    func fetchRoot(
        _ path: String, offset: Int, limit: Int, priority: RequestPriority,
        onRetry: (@Sendable (Int, TimeInterval) -> Void)? = nil
    ) async throws -> (items: [JSON], total: Int, offset: Int, next: String) {
        var deadline = HAPTimeouts.rootListing
        var lastError: Error = HAPError.transport("no attempt")
        for attempt in 1...Self.rootRetries {
            do {
                return try await fetch(path, offset: offset, limit: limit, priority: priority, timeout: deadline)
            } catch let error as HAPError where error.isUnreachable {
                lastError = error
                guard attempt < Self.rootRetries else { break }
                deadline *= 2
                onRetry?(attempt, deadline)
                try await Task.sleep(for: .seconds(5))
            }
        }
        throw lastError
    }

    // MARK: Root listings (slow — cache them)

    /// Every item of a root collection, page after page, following the
    /// player's own paging. `onPage` sees the running total after each page so
    /// a screen can fill in while the rest arrives.
    public func all<Item: Sendable>(
        _ path: String, pageSize: Int = HAPLibrary.maxLimit, priority: RequestPriority = .normal,
        parse: @Sendable (JSON) -> Item?,
        onPage: (@Sendable ([Item], Int) async -> Void)? = nil,
        onRetry: (@Sendable (Int, TimeInterval) -> Void)? = nil
    ) async throws -> [Item] {
        var out: [Item] = []
        var offset = 0
        while true {
            let page = try await fetchRoot(path, offset: offset, limit: pageSize, priority: priority, onRetry: onRetry)
            if page.items.isEmpty { break }
            out.append(contentsOf: page.items.compactMap(parse))
            offset += page.items.count
            await onPage?(out, page.total)
            if page.next.isEmpty || offset >= page.total { break }
        }
        return out
    }

    public func allArtists(
        onPage: (@Sendable ([Artist], Int) async -> Void)? = nil, onRetry: (@Sendable (Int, TimeInterval) -> Void)? = nil
    ) async throws -> [Artist] {
        try await all("audio/artists", parse: Artist.init(json:), onPage: onPage, onRetry: onRetry)
    }

    public func allAlbums(
        onPage: (@Sendable ([Album], Int) async -> Void)? = nil, onRetry: (@Sendable (Int, TimeInterval) -> Void)? = nil
    ) async throws -> [Album] {
        try await all("audio/albums", parse: Album.init(json:), onPage: onPage, onRetry: onRetry)
    }

    public func allTracks(
        onPage: (@Sendable ([Track], Int) async -> Void)? = nil, onRetry: (@Sendable (Int, TimeInterval) -> Void)? = nil
    ) async throws -> [Track] {
        try await all("audio/tracks", priority: .background, parse: Track.init(json:), onPage: onPage, onRetry: onRetry)
    }

    /// All playlists, the four automatic ones (ids -1…-4) included. This is a
    /// root listing too: 122 s measured on a real Z1ES.
    public func playlists(onRetry: (@Sendable (Int, TimeInterval) -> Void)? = nil) async throws -> [Playlist] {
        try await all("audio/playlists", pageSize: 1000, parse: Playlist.init(json:), onRetry: onRetry)
    }

    /// The first `limit` rows of a root collection and its total — one slow request.
    public func count(_ path: String) async throws -> Int {
        try await fetchRoot(path, offset: 0, limit: 1, priority: .normal).total
    }

    // MARK: Scoped lookups (fast — never cached)

    /// An album's tracks in disc and track order. The player answers them in
    /// no particular order, so they are sorted here (`Track.albumOrder`).
    public func albumTracks(_ albumID: Int, priority: RequestPriority = .normal) async throws -> [Track] {
        Track.albumOrder(
            try await pagesScoped("audio/albums/\(albumID)/tracks", limit: 1000, priority: priority, parse: Track.init(json:)))
    }

    public func artistAlbums(_ artistID: Int, priority: RequestPriority = .normal) async throws -> [Album] {
        try await pagesScoped("audio/artists/\(artistID)/albums", priority: priority, parse: Album.init(json:))
    }

    public func playlistTracks(_ playlistID: Int, priority: RequestPriority = .normal) async throws -> [Track] {
        try await pagesScoped("audio/playlists/\(playlistID)/tracks", priority: priority, parse: Track.init(json:))
    }

    public func favorites(priority: RequestPriority = .normal) async throws -> [Track] {
        try await pagesScoped("services/favorite/tracks", priority: priority, parse: Track.init(json:))
    }

    public func album(_ albumID: Int) async throws -> Album? {
        try await fetch("audio/albums/\(albumID)").items.first.flatMap(Album.init(json:))
    }

    public func track(_ trackID: Int) async throws -> Track? {
        try await fetch("audio/tracks/\(trackID)").items.first.flatMap(Track.init(json:))
    }

    public func artist(_ artistID: Int) async throws -> Artist? {
        try await fetch("audio/artists/\(artistID)").items.first.flatMap(Artist.init(json:))
    }

    func pagesScoped<Item: Sendable>(
        _ path: String, limit: Int = 500, priority: RequestPriority, parse: (JSON) -> Item?
    ) async throws -> [Item] {
        var out: [Item] = []
        var offset = 0
        while true {
            let page = try await fetch(path, offset: offset, limit: limit, priority: priority)
            out.append(contentsOf: page.items.compactMap(parse))
            offset += page.items.count
            if page.items.isEmpty || page.next.isEmpty || offset >= page.total { break }
        }
        return out
    }

    // MARK: Artwork

    /// An album's cover: the `image.url` the catalogue gave, else the file
    /// server's album icon.
    public func coverURL(for album: Album) -> URL {
        if let url = album.imageURL { return connection.localize(url) }
        return URL(string: "http://\(HAPConnection.hostForURL(connection.host)):\(HAPPort.files)/getAlbumIcon?id=\(album.id)")!
    }

    public func coverURL(for track: Track) -> URL? {
        if let url = track.albumImageURL { return connection.localize(url) }
        if let id = track.albumID {
            return URL(string: "http://\(HAPConnection.hostForURL(connection.host)):\(HAPPort.files)/getAlbumIcon?id=\(id)")
        }
        return nil
    }
}

// MARK: - Search

/// Accent- and case-insensitive substring search over a cached catalogue.
///
/// The player has no search endpoint and a root listing costs a minute, so the
/// whole catalogue is matched on the phone (as `hap_library.search` does).
public enum CatalogSearch {
    public static func fold(_ text: String) -> String {
        text.folding(options: [.diacriticInsensitive, .caseInsensitive, .widthInsensitive], locale: nil)
    }

    public struct Results: Sendable {
        public var artists: [Artist] = []
        public var albums: [Album] = []
        public var tracks: [Track] = []
        public var isEmpty: Bool { artists.isEmpty && albums.isEmpty && tracks.isEmpty }
        public init() {}
    }

    public static func search(
        _ query: String, artists: [Artist], albums: [Album], tracks: [Track], limit: Int = 40
    ) -> Results {
        let needle = fold(query.trimmingCharacters(in: .whitespacesAndNewlines))
        var results = Results()
        guard !needle.isEmpty else { return results }
        func matches(_ s: String) -> Bool { fold(s).contains(needle) }
        results.artists = Array(artists.lazy.filter { matches($0.name) }.prefix(limit))
        results.albums = Array(albums.lazy.filter { matches($0.name) || matches($0.artistName) }.prefix(limit))
        results.tracks = Array(tracks.lazy.filter { matches($0.name) || matches($0.artistName) }.prefix(limit))
        return results
    }
}
