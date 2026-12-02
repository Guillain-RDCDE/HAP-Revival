import HAPKit
import Observation
import SwiftUI

/// The library as the app knows it: the slow root listings (cached on disk,
/// paid once), plus the fast scoped lists that are always read live.
@MainActor
@Observable
final class CatalogStore {
    enum Phase: Equatable {
        case idle, loading, loaded, failed(UserFacingError)
        var isLoading: Bool { self == .loading }
    }

    private(set) var artists: [Artist] = []
    private(set) var albums: [Album] = []
    private(set) var playlists: [Playlist] = []
    private(set) var tracks: [Track] = []
    private(set) var favorites: [Track] = []
    private(set) var newlyAdded: [Track] = []
    private(set) var recentlyPlayed: [Track] = []

    private(set) var artistsPhase: Phase = .idle
    private(set) var albumsPhase: Phase = .idle
    private(set) var playlistsPhase: Phase = .idle
    private(set) var favoritesPhase: Phase = .idle
    private(set) var harvestPhase: Phase = .idle
    /// What a slow listing is doing right now, for the "reading your library" note.
    private(set) var progressNote: String?
    private(set) var snapshot: CatalogSnapshot?

    private var library: HAPLibrary?
    private var editor: PlaylistEditor?
    private let cache = CatalogCache()
    private var loadTask: Task<Void, Never>?
    private var harvestTask: Task<Void, Never>?

    var isReadingRoots: Bool { artistsPhase.isLoading || albumsPhase.isLoading || playlistsPhase.isLoading }

    // MARK: Lifecycle

    func start(connection: HAPConnection) {
        stop()
        library = HAPLibrary(connection: connection)
        editor = PlaylistEditor(connection: connection)
        let host = connection.host
        loadTask = Task { [weak self] in
            guard let self else { return }
            let snap = await cache.load(host: host)
            self.applySnapshot(snap)
            await self.loadFast()
            await self.loadRoots(force: false)
        }
    }

    func stop() {
        loadTask?.cancel()
        harvestTask?.cancel()
        loadTask = nil
        harvestTask = nil
        library = nil
        editor = nil
        artists = []; albums = []; playlists = []; tracks = []
        favorites = []; newlyAdded = []; recentlyPlayed = []
        artistsPhase = .idle; albumsPhase = .idle; playlistsPhase = .idle; favoritesPhase = .idle
        harvestPhase = .idle
        snapshot = nil
    }

    private func applySnapshot(_ snap: CatalogSnapshot) {
        Perf.mark("catalog.diskLoaded albums=\(snap.albums?.count ?? 0) artists=\(snap.artists?.count ?? 0)")
        snapshot = snap
        if let a = snap.artists { artists = a; artistsPhase = .loaded }
        if let a = snap.albums { albums = a; albumsPhase = .loaded }
        if let p = snap.playlists { playlists = p; playlistsPhase = .loaded }
        if let t = snap.tracks { tracks = t; harvestPhase = .loaded }
    }

    /// For previews, tests and screenshots.
    func inject(artists: [Artist] = [], albums: [Album] = [], playlists: [Playlist] = [], favorites: [Track] = [], newlyAdded: [Track] = []) {
        self.artists = artists; self.albums = albums; self.playlists = playlists
        self.favorites = favorites; self.newlyAdded = newlyAdded
        artistsPhase = .loaded; albumsPhase = .loaded; playlistsPhase = .loaded; favoritesPhase = .loaded
    }

    // MARK: Fast lists (scoped, sub-second)

    func loadFast() async {
        guard let library else { return }
        favoritesPhase = .loading
        do {
            favorites = try await library.favorites()
            Perf.once("favorites.first", "n=\(favorites.count)")
            favoritesPhase = .loaded
        } catch {
            favoritesPhase = .failed(UserFacingError(error))
        }
        newlyAdded = (try? await library.playlistTracks(Playlist.Automatic.newlyAdded.rawValue)) ?? newlyAdded
        recentlyPlayed = (try? await library.playlistTracks(Playlist.Automatic.recentlyPlayed.rawValue)) ?? recentlyPlayed
    }

    // MARK: Root listings (slow, cached)

    /// Playlists, albums, artists — in that order, one at a time, each saved as
    /// soon as it arrives. Skipped when the cached copy is fresh, unless forced.
    func loadRoots(force: Bool) async {
        guard let library, var snap = snapshot else { return }
        let retryNote: @Sendable (Int, TimeInterval) -> Void = { [weak self] attempt, deadline in
            Task { @MainActor in
                self?.progressNote = String(localized: "catalog.retrying \(attempt + 1) \(Int(deadline))")
            }
        }

        if force || !CatalogCache.isFresh(snap.playlistsAt) {
            playlistsPhase = .loading
            progressNote = String(localized: "catalog.reading.playlists")
            do {
                playlists = try await library.playlists(onRetry: retryNote)
                snap.playlists = playlists; snap.playlistsAt = Date()
                await cache.save(snap); snapshot = snap
                playlistsPhase = .loaded
            } catch {
                playlistsPhase = playlists.isEmpty ? .failed(UserFacingError(error)) : .loaded
            }
        }
        if Task.isCancelled { return }

        if force || !CatalogCache.isFresh(snap.albumsAt) {
            albumsPhase = .loading
            progressNote = String(localized: "catalog.reading.albums")
            do {
                albums = try await library.allAlbums(onPage: { [weak self] items, total in
                    await MainActor.run {
                        Perf.once("albums.first", "n=\(items.count)")
                        self?.albums = items
                        self?.progressNote = String(localized: "catalog.progress \(items.count) \(total)")
                    }
                }, onRetry: retryNote)
                Perf.mark("albums.complete n=\(albums.count)")
                snap.albums = albums; snap.albumsAt = Date()
                await cache.save(snap); snapshot = snap
                albumsPhase = .loaded
            } catch {
                albumsPhase = albums.isEmpty ? .failed(UserFacingError(error)) : .loaded
            }
        }
        if Task.isCancelled { return }

        if force || !CatalogCache.isFresh(snap.artistsAt) {
            artistsPhase = .loading
            progressNote = String(localized: "catalog.reading.artists")
            do {
                artists = try await library.allArtists(onPage: { [weak self] items, total in
                    await MainActor.run {
                        self?.artists = items
                        self?.progressNote = String(localized: "catalog.progress \(items.count) \(total)")
                    }
                }, onRetry: retryNote)
                snap.artists = artists; snap.artistsAt = Date()
                await cache.save(snap); snapshot = snap
                artistsPhase = .loaded
            } catch {
                artistsPhase = artists.isEmpty ? .failed(UserFacingError(error)) : .loaded
            }
        }
        progressNote = nil
    }

    func refreshAll() {
        loadTask?.cancel()
        loadTask = Task { [weak self] in
            await self?.loadFast()
            await self?.loadRoots(force: true)
        }
    }

    func refreshPlaylists() async {
        guard let library, var snap = snapshot else { return }
        if let fresh = try? await library.playlists() {
            playlists = fresh
            snap.playlists = fresh; snap.playlistsAt = Date()
            await cache.save(snap); snapshot = snap
        }
    }

    // MARK: Full index (search over tracks)

    /// Every track, for search. About an hour and a half on a 78 000-track
    /// library, and the player is busy meanwhile — so it is only ever started
    /// by the person, after being told the cost.
    func startHarvest() {
        guard let library, harvestTask == nil else { return }
        harvestPhase = .loading
        harvestTask = Task { [weak self] in
            do {
                let all = try await library.allTracks(onPage: { [weak self] items, total in
                    await MainActor.run { self?.progressNote = String(localized: "catalog.progress \(items.count) \(total)") }
                })
                guard let self else { return }
                self.tracks = all
                if var snap = self.snapshot {
                    snap.tracks = all; snap.tracksAt = Date()
                    await self.cache.save(snap); self.snapshot = snap
                }
                self.harvestPhase = .loaded
            } catch {
                self?.harvestPhase = .failed(UserFacingError(error))
            }
            self?.progressNote = nil
            self?.harvestTask = nil
        }
    }

    func cancelHarvest() {
        harvestTask?.cancel()
        harvestTask = nil
        harvestPhase = tracks.isEmpty ? .idle : .loaded
        progressNote = nil
    }

    func clearCache() async {
        guard let host = snapshot?.host else { return }
        await cache.clear(host: host)
        snapshot = CatalogSnapshot(host: host)
    }

    // MARK: Scoped reads for detail screens

    func albumTracks(_ id: Int) async throws -> [Track] {
        guard let library else { throw HAPError.transport("not connected") }
        return try await library.albumTracks(id, priority: .interactive)
    }

    func artistAlbums(_ id: Int) async throws -> [Album] {
        guard let library else { throw HAPError.transport("not connected") }
        return try await library.artistAlbums(id, priority: .interactive)
    }

    func playlistTracks(_ id: Int) async throws -> [Track] {
        guard let library else { throw HAPError.transport("not connected") }
        return try await library.playlistTracks(id, priority: .interactive)
    }

    func reloadFavorites() async {
        if let f = try? await library?.favorites() { favorites = f }
    }

    // MARK: Playlists

    func createPlaylist(named name: String, with trackIDs: [Int] = []) async throws -> Int {
        guard let editor else { throw HAPError.transport("not connected") }
        let id = try await editor.create(name: name)
        var version = 0
        if !trackIDs.isEmpty { version = try await editor.append(trackIDs: trackIDs, to: id, version: 0) }
        let playlist = Playlist(id: id, name: name, trackCount: trackIDs.count, version: version)
        playlists.append(playlist)
        await persistPlaylists()
        return id
    }

    func add(trackIDs: [Int], to playlist: Playlist, progress: (@Sendable (Int, Int) async -> Void)? = nil) async throws {
        guard let editor else { throw HAPError.transport("not connected") }
        let current = playlists.first { $0.id == playlist.id } ?? playlist
        let version = try await editor.append(trackIDs: trackIDs, to: current.id, version: current.version, progress: progress)
        if let i = playlists.firstIndex(where: { $0.id == playlist.id }) {
            playlists[i].version = version
            playlists[i].trackCount += trackIDs.count
        }
        await persistPlaylists()
    }

    func delete(_ playlist: Playlist) async throws {
        guard let editor else { throw HAPError.transport("not connected") }
        try await editor.delete(playlistID: playlist.id)
        playlists.removeAll { $0.id == playlist.id }
        await persistPlaylists()
    }

    /// Playlists whose version the player refused as stale: their next edit
    /// reads the version from the player instead of trusting ours.
    private var staleVersions: Set<Int> = []

    /// The version to send with the next edit; nil means "ask the player".
    private func knownVersion(of playlistID: Int) -> Int? {
        guard !staleVersions.contains(playlistID) else { return nil }
        return playlists.first { $0.id == playlistID }?.version
    }

    /// Remove `trackID`, shown at `position`, from a user playlist on the player.
    /// About half a minute on a real player.
    func removeTrack(_ trackID: Int, at position: Int, from playlist: Playlist) async throws {
        guard let editor else { throw HAPError.transport("not connected") }
        let version = try await recordingStale(playlist.id) {
            try await editor.remove(trackID: trackID, at: position, from: playlist.id, version: knownVersion(of: playlist.id))
        }
        await edited(playlist.id, version: version, countChange: -1)
    }

    /// Move `trackID` from `from` to `to` (0-based, `to` in the list after the move).
    func moveTrack(_ trackID: Int, from: Int, to: Int, in playlist: Playlist) async throws {
        guard let editor else { throw HAPError.transport("not connected") }
        let version = try await recordingStale(playlist.id) {
            try await editor.move(trackID: trackID, from: from, to: to, in: playlist.id, version: knownVersion(of: playlist.id))
        }
        await edited(playlist.id, version: version, countChange: 0)
    }

    /// SwiftUI's `onMove` gives the destination counted before the row is
    /// taken out; the player wants the position in the list after the move.
    nonisolated static func playerPosition(movingFrom from: Int, toOffset destination: Int) -> Int {
        destination > from ? destination - 1 : destination
    }

    private func recordingStale(_ playlistID: Int, _ body: () async throws -> Int) async throws -> Int {
        do {
            return try await body()
        } catch PlaylistEditError.staleVersion {
            staleVersions.insert(playlistID)
            throw PlaylistEditError.staleVersion
        }
    }

    private func edited(_ playlistID: Int, version: Int, countChange: Int) async {
        staleVersions.remove(playlistID)
        if let i = playlists.firstIndex(where: { $0.id == playlistID }) {
            playlists[i].version = version
            playlists[i].trackCount = max(0, playlists[i].trackCount + countChange)
        }
        await persistPlaylists()
    }

    private func persistPlaylists() async {
        guard var snap = snapshot else { return }
        snap.playlists = playlists
        await cache.save(snap)
        snapshot = snap
    }

    // MARK: Derived

    /// Albums of the newest tracks, newest first, each once.
    var recentlyAddedAlbums: [Album] {
        var seen = Set<Int>()
        var out: [Album] = []
        for track in newlyAdded {
            guard let stub = track.albumStub, seen.insert(stub.id).inserted else { continue }
            out.append(albums.first { $0.id == stub.id } ?? stub)
        }
        return out
    }

    var recentlyPlayedAlbums: [Album] {
        var seen = Set<Int>()
        var out: [Album] = []
        for track in recentlyPlayed {
            guard let stub = track.albumStub, seen.insert(stub.id).inserted else { continue }
            out.append(albums.first { $0.id == stub.id } ?? stub)
        }
        return out
    }

    var userPlaylists: [Playlist] { playlists.filter { !$0.isAutomatic } }

    /// An album cover to stand for an artist (the player has no artist images).
    func coverAlbum(forArtist name: String) -> Album? {
        albums.first { $0.artistName.caseInsensitiveCompare(name) == .orderedSame }
    }

    func album(id: Int) -> Album? { albums.first { $0.id == id } }

    /// A daily-stable pick of albums for the Home screen.
    var albumPicks: [Album] {
        guard albums.count > 12 else { return albums }
        let day = Calendar.current.ordinality(of: .day, in: .era, for: Date()) ?? 0
        var rng = SeededGenerator(seed: UInt64(day))
        return Array(albums.shuffled(using: &rng).prefix(16))
    }

    var artistPicks: [Artist] {
        // Artists with an album cover to show first: the shelf reads better with faces.
        let withCovers = artists.filter { coverAlbum(forArtist: $0.name) != nil }
        let pool = withCovers.count >= 6 ? withCovers : artists
        guard pool.count > 12 else { return pool }
        let day = Calendar.current.ordinality(of: .day, in: .era, for: Date()) ?? 0
        var rng = SeededGenerator(seed: UInt64(day) &+ 7)
        return Array(pool.shuffled(using: &rng).prefix(16))
    }

    func search(_ query: String) -> CatalogSearch.Results {
        CatalogSearch.search(query, artists: artists, albums: albums, tracks: tracks.isEmpty ? favorites + newlyAdded : tracks)
    }

    func coverURL(for album: Album) -> URL? { library?.coverURL(for: album) }
    func coverURL(for track: Track) -> URL? { library?.coverURL(for: track) }

    /// One plain sentence for a toast or a footnote; the detail goes to the log.
    nonisolated static func message(_ error: Error) -> String {
        UserFacingError(error).message
    }
}

/// A tiny deterministic generator, so "today's picks" stay put all day.
struct SeededGenerator: RandomNumberGenerator {
    private var state: UInt64
    init(seed: UInt64) { state = seed &+ 0x9E3779B97F4A7C15 }
    mutating func next() -> UInt64 {
        state &+= 0x9E3779B97F4A7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58476D1CE4E5B9
        z = (z ^ (z >> 27)) &* 0x94D049BB133111EB
        return z ^ (z >> 31)
    }
}
