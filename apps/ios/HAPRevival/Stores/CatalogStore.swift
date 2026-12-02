import HAPKit
import Observation
import SwiftUI

/// The library as the app knows it.
///
/// **Primary source: the player's own database**, downloaded once (~60 MB, about
/// 15 s on the owner's player) and kept current with the player's diffs
/// (`PlayerDatabase`). Every screen then reads a local SQLite copy
/// (`LibraryReader`): albums, artists, an album's tracks, playlists, favourites,
/// search. The player is only asked to play, for its four automatic lists (they
/// are not in the file: read over REST, cached on disk) and for full-size covers.
///
/// **Fallback: the REST harvest** (root listings, minutes each), for a player
/// whose database service does not answer. Kept as before, cached as JSON.
///
/// On launch the last copy shows at once; the check for changes (well under a
/// second) runs behind it, and a diff of ten new albums is replayed in a couple
/// of seconds. While the app is in front the player is asked every 10 s
/// whether its library moved, as Sony's own app does.
@MainActor
@Observable
final class CatalogStore {
    enum Phase: Equatable {
        case idle, loading, loaded, failed(UserFacingError)
        var isLoading: Bool { self == .loading }
    }

    enum Source: Equatable { case none, database, rest }

    /// The first run's download, for the progress screen.
    enum Sync: Equatable {
        case idle
        case checking
        case waitingForFile
        case downloading(received: Int64, total: Int64)
        case indexing
        case done
        case failed(UserFacingError)
    }

    private(set) var artists: [Artist] = [] { didSet { artistIndexDirty = true } }
    private(set) var albums: [Album] = [] { didSet { albumIndexDirty = true; mostPlayedByArtistDirty = true } }
    private(set) var playlists: [Playlist] = []
    private(set) var tracks: [Track] = []  // REST fallback's optional full index only
    private(set) var favorites: [Track] = []
    private(set) var newlyAdded: [Track] = []
    private(set) var recentlyPlayed: [Track] = []
    private(set) var mostPlayed: [Track] = [] { didSet { mostPlayedByArtistDirty = true } }

    private(set) var artistsPhase: Phase = .idle
    private(set) var albumsPhase: Phase = .idle
    private(set) var playlistsPhase: Phase = .idle
    private(set) var favoritesPhase: Phase = .idle
    private(set) var harvestPhase: Phase = .idle
    private(set) var progressNote: String?
    private(set) var snapshot: CatalogSnapshot?

    private(set) var source: Source = .none
    private(set) var sync: Sync = .idle
    /// True until the first copy of the database is on the phone.
    private(set) var isFirstRun = false
    private(set) var counts = LibraryReader.Counts()
    private(set) var syncStartedAt: Date?
    private(set) var lastSyncedAt: Date?
    /// One sentence after an update ("10 new albums"), for a toast.
    var updateNote: String?

    private(set) var reader: LibraryReader?
    private var database: PlayerDatabase?
    private var library: HAPLibrary?
    private var editor: PlayerEditorBox?
    private var host = ""
    private let cache = CatalogCache()
    private var loadTask: Task<Void, Never>?
    private var harvestTask: Task<Void, Never>?
    private var pollTask: Task<Void, Never>?
    private var syncing = false
    /// Track lists read over REST (fallback, automatic lists), per id.
    private var restTracks: [Int: [Track]] = [:]

    var isReadingRoots: Bool {
        source != .database && (artistsPhase.isLoading || albumsPhase.isLoading || playlistsPhase.isLoading)
    }
    var isDiscovering: Bool { isFirstRun && sync != .done }

    // MARK: Lifecycle

    func start(connection: HAPConnection) {
        stop()
        host = connection.host
        library = HAPLibrary(connection: connection)
        editor = PlayerEditorBox(PlaylistEditor(connection: connection))
        let dir = PlayerDatabase.defaultDirectory(host: host)
        let database = PlayerDatabase(connection: connection, directory: dir)
        self.database = database
        loadTask = Task { [weak self] in
            guard let self else { return }
            self.loadAutoLists()
            let hasCopy = await database.hasCopy
            if hasCopy {
                await self.openCopy()
                Perf.mark("catalog.copyOpened albums=\(self.albums.count) artists=\(self.artists.count)")
                await self.refreshAutoLists()  // from the copy: instant
            } else {
                self.isFirstRun = true
                self.sync = .checking
            }
            // The database first: on the real player a cold contentdb request
            // (the automatic lists) can take 20–57 s each, and the download
            // used to wait behind three of them.
            await self.syncDatabase()
            if !hasCopy { await self.refreshAutoLists() }
            self.startCoverPrefetch()
            if self.source != .database {
                await self.startRESTFallback()
            }
        }
        startPolling()
    }

    func stop() {
        loadTask?.cancel(); harvestTask?.cancel(); pollTask?.cancel()
        loadTask = nil; harvestTask = nil; pollTask = nil
        library = nil; editor = nil; reader = nil; database = nil
        artists = []; albums = []; playlists = []; tracks = []
        favorites = []; newlyAdded = []; recentlyPlayed = []; mostPlayed = []
        artistsPhase = .idle; albumsPhase = .idle; playlistsPhase = .idle; favoritesPhase = .idle
        harvestPhase = .idle
        snapshot = nil; source = .none; sync = .idle; isFirstRun = false; syncing = false
        restTracks = [:]
    }

    /// Ask the player every 10 s whether its library moved, while the app is in front.
    private func startPolling() {
        pollTask = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .seconds(10))
                guard let self, let database = self.database, self.source == .database, !self.syncing,
                      UIApplication.shared.applicationState == .active
                else { continue }
                if let current = try? await database.isCurrent(), !current {
                    await self.syncDatabase()
                }
            }
        }
    }

    // MARK: The database copy

    /// Open the copy and read what the lists show. Off the main thread; a few tens of ms.
    private func openCopy() async {
        guard let database else { return }
        let url = await database.fileURL
        let base = library?.connection.baseURL ?? URL(string: "http://\(host):\(HAPPort.api)")!
        guard let reader = try? LibraryReader(url: url, base: base) else { return }
        do {
            let a = try await reader.albums()
            let r = try await reader.artists()
            let p = try await reader.playlists()
            let f = try await reader.favorites()
            let c = try await reader.counts()
            self.reader = reader
            source = .database
            merge(albums: a, artists: r, userPlaylists: p, favorites: f)
            counts = c
            albumsPhase = .loaded; artistsPhase = .loaded; playlistsPhase = .loaded; favoritesPhase = .loaded
            ArtworkStore.shared.reader = reader
        } catch {
            self.reader = nil
        }
    }

    /// Replace a list only when it changed, so nothing redraws (or jumps) for nothing.
    private func merge(albums a: [Album], artists r: [Artist], userPlaylists p: [Playlist], favorites f: [Track]) {
        if a != albums { albums = a }
        if r != artists { artists = r }
        let merged = automaticPlaylists() + p
        if merged != playlists { playlists = merged }
        if f != favorites { favorites = f }
    }

    /// Bring the copy up to date, then reread it if it changed.
    func syncDatabase() async {
        guard let database, !syncing else { return }
        syncing = true
        defer { syncing = false }
        let before = albums.count
        syncStartedAt = Date()
        sync = .checking
        do {
            let result = try await database.sync { [weak self] stage in
                Task { @MainActor in self?.apply(stage) }
            }
            if result.changed || reader == nil {
                if isFirstRun { sync = .indexing }
                await openCopy()
                if result.changed { await refreshAutoLists() }
                if !result.changedAlbums.isEmpty, let library {
                    // The player changed these albums: their covers are fetched again, once.
                    let urls = result.changedAlbums.compactMap { album(id: $0) }.map { library.coverURL(for: $0) }
                    await ArtworkStore.shared.cache.invalidate(urls)
                }
                if !isFirstRun, albums.count > before {
                    updateNote = String(localized: "catalog.newAlbums \(albums.count - before)")
                }
            }
            sync = .done
            lastSyncedAt = Date()
            Perf.mark("catalog.synced kind=\(result.kind) full=\(result.fullDownloads) applied=\(result.applied) bytes=\(result.downloadedBytes) albums=\(albums.count)")
            if isFirstRun {
                try? await Task.sleep(for: .seconds(2.5))  // let the finished record show
                isFirstRun = false
            }
        } catch {
            Perf.mark("catalog.syncFailed \(error)")
            sync = reader == nil ? .failed(UserFacingError(error)) : .done
            if reader == nil { isFirstRun = false }
        }
    }

    private func apply(_ stage: PlayerDatabase.Stage) {
        switch stage {
        case .checking:
            if case .downloading = sync {} else { sync = .checking }
        case .waitingForFile:
            sync = .waitingForFile
        case .downloading(let r, let t):
            if r == 0 { Perf.mark("catalog.download.start") }
            sync = .downloading(received: r, total: t)
        case .applyingChanges, .indexing:
            sync = .indexing
        }
    }

    // MARK: The four automatic lists (not in the file: REST, cached)

    private struct AutoLists: Codable {
        var newlyAdded: [Track] = []
        var recentlyPlayed: [Track] = []
        var mostPlayed: [Track] = []
        var counts: [Int: Int] = [:]
    }

    private var autoListsURL: URL { PlayerDatabase.defaultDirectory(host: host).appendingPathComponent("automatic-lists.json") }
    private var autoCounts: [Int: Int] = [:]

    private func loadAutoLists() {
        guard let data = try? Data(contentsOf: autoListsURL),
              let lists = try? JSONDecoder().decode(AutoLists.self, from: data) else { return }
        newlyAdded = lists.newlyAdded
        recentlyPlayed = lists.recentlyPlayed
        mostPlayed = lists.mostPlayed
        autoCounts = lists.counts
        restTracks[-1] = newlyAdded; restTracks[-2] = mostPlayed; restTracks[-4] = recentlyPlayed
        playlists = automaticPlaylists() + playlists.filter { !$0.isAutomatic }
    }

    private(set) var leastPlayed: [Track] = []

    /// The player's automatic lists. From the database copy when there is one
    /// (instant: play counts, play order and import order are in it); only
    /// Recently Played may still need the player, when the copy holds no play
    /// order. A REST list can take minutes on a cold player and cannot be
    /// interrupted once sent, so it is only sent after 10 s without a tap.
    func refreshAutoLists() async {
        var lists = AutoLists()
        if let reader, source == .database {
            if let t = try? await reader.newlyAdded(), t != newlyAdded { newlyAdded = t }
            if let t = try? await reader.mostPlayed(), t != mostPlayed { mostPlayed = t }
            if let t = try? await reader.leastPlayed(), t != leastPlayed { leastPlayed = t }
            if let t = try? await reader.recentlyPlayed(), !t.isEmpty {
                if t != recentlyPlayed { recentlyPlayed = t }
            } else if let library {
                try? await library.connection.gate.waitUntilIdle(for: .seconds(10))
                if let t = try? await library.playlistTracks(Playlist.Automatic.recentlyPlayed.rawValue, priority: .background),
                   t != recentlyPlayed { recentlyPlayed = t }
            }
        } else if let library {
            // No copy (yet), or the REST fallback: the player's lists, one by one, when quiet.
            for list in [Playlist.Automatic.newlyAdded, .recentlyPlayed, .mostPlayed] {
                try? await library.connection.gate.waitUntilIdle(for: .seconds(10))
                if Task.isCancelled || source == .database { break }
                guard let t = try? await library.playlistTracks(list.rawValue, priority: .background) else { continue }
                switch list {
                case .newlyAdded: newlyAdded = t
                case .recentlyPlayed: recentlyPlayed = t
                default: mostPlayed = t
                }
            }
            if source != .database, favorites.isEmpty {
                try? await library.connection.gate.waitUntilIdle(for: .seconds(10))
                if let f = try? await library.favorites(priority: .background) { favorites = f; favoritesPhase = .loaded }
            }
        }
        lists.newlyAdded = newlyAdded; lists.recentlyPlayed = recentlyPlayed; lists.mostPlayed = mostPlayed
        autoCounts = [-1: newlyAdded.count, -2: mostPlayed.count, -3: leastPlayed.count, -4: recentlyPlayed.count]
        lists.counts = autoCounts
        restTracks[-1] = newlyAdded; restTracks[-2] = mostPlayed; restTracks[-3] = leastPlayed; restTracks[-4] = recentlyPlayed
        let merged = automaticPlaylists() + playlists.filter { !$0.isAutomatic }
        if merged != playlists { playlists = merged }
        if let data = try? JSONEncoder().encode(lists) { try? data.write(to: autoListsURL, options: .atomic) }
        Perf.once("autolists.loaded", "newlyAdded=\(newlyAdded.count) local=\(source == .database)")
    }

    private func automaticPlaylists() -> [Playlist] {
        [Playlist.Automatic.newlyAdded, .mostPlayed, .leastPlayed, .recentlyPlayed].map {
            Playlist(id: $0.rawValue, name: "", trackCount: autoCounts[$0.rawValue] ?? 0)
        }
    }

    // MARK: REST fallback (a player whose database service does not answer)

    private func startRESTFallback() async {
        source = .rest
        let snap = await cache.load(host: host)
        snapshot = snap
        if let a = snap.artists { artists = a; artistsPhase = .loaded }
        if let a = snap.albums { albums = a; albumsPhase = .loaded }
        if let p = snap.playlists { playlists = automaticPlaylists() + p.filter { !$0.isAutomatic }; playlistsPhase = .loaded }
        if let t = snap.tracks { tracks = t; harvestPhase = .loaded }
        await loadRootsREST(force: false)
    }

    /// Albums, artists, playlists — one at a time, each saved as soon as it arrives.
    func loadRootsREST(force: Bool) async {
        guard let library, var snap = snapshot else { return }
        let retryNote: @Sendable (Int, TimeInterval) -> Void = { [weak self] attempt, deadline in
            Task { @MainActor in self?.progressNote = String(localized: "catalog.retrying \(attempt + 1) \(Int(deadline))") }
        }
        if force || !CatalogCache.isFresh(snap.albumsAt) {
            albumsPhase = .loading
            progressNote = String(localized: "catalog.reading.albums")
            let firstTime = albums.isEmpty
            do {
                let all = try await library.allAlbums(onPage: { [weak self] items, total in
                    await MainActor.run {
                        if firstTime { self?.albums = items }
                        self?.progressNote = String(localized: "catalog.progress \(items.count) \(total)")
                    }
                }, onRetry: retryNote)
                albums = all
                snap.albums = all; snap.albumsAt = Date()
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
                let all = try await library.allArtists(onRetry: retryNote)
                artists = all
                snap.artists = all; snap.artistsAt = Date()
                await cache.save(snap); snapshot = snap
                artistsPhase = .loaded
            } catch {
                artistsPhase = artists.isEmpty ? .failed(UserFacingError(error)) : .loaded
            }
        }
        if Task.isCancelled { return }
        if force || !CatalogCache.isFresh(snap.playlistsAt) {
            playlistsPhase = .loading
            progressNote = String(localized: "catalog.reading.playlists")
            do {
                let all = try await library.playlists(onRetry: retryNote)
                playlists = automaticPlaylists() + all.filter { !$0.isAutomatic }
                snap.playlists = all; snap.playlistsAt = Date()
                await cache.save(snap); snapshot = snap
                playlistsPhase = .loaded
            } catch {
                playlistsPhase = playlists.isEmpty ? .failed(UserFacingError(error)) : .loaded
            }
        }
        progressNote = nil
    }

    func refreshAll() {
        loadTask?.cancel()
        loadTask = Task { [weak self] in
            guard let self else { return }
            await self.refreshAutoLists()
            if self.source == .rest {
                await self.loadRootsREST(force: true)
            } else {
                await self.syncDatabase()
            }
        }
    }

    /// Pull to refresh on Home: the automatic lists and the database's latest changes.
    func loadFast() async {
        await refreshAutoLists()
        if source == .database { await syncDatabase() }
    }

    /// The REST fallback's full track index (an hour and a half; the person asks for it).
    func startHarvest() {
        guard let library, harvestTask == nil, source == .rest else { return }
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

    /// For previews, tests and screenshots.
    func inject(artists: [Artist] = [], albums: [Album] = [], playlists: [Playlist] = [], favorites: [Track] = [], newlyAdded: [Track] = []) {
        self.artists = artists; self.albums = albums; self.playlists = playlists
        self.favorites = favorites; self.newlyAdded = newlyAdded
        artistsPhase = .loaded; albumsPhase = .loaded; playlistsPhase = .loaded; favoritesPhase = .loaded
    }

    /// For tests and screenshots of the progress screen.
    func injectSync(_ s: Sync, firstRun: Bool) {
        sync = s
        isFirstRun = firstRun
        syncStartedAt = Date().addingTimeInterval(-6)
    }

    // MARK: Reads for detail screens (local first)

    /// An album's tracks: from the copy (instant), else over REST.
    func albumTracks(_ id: Int) async throws -> [Track] {
        if let reader, let t = try? await reader.tracks(albumID: id), !t.isEmpty { return t }
        if let cached = restTracks[id] { return cached }
        guard let library else { throw HAPError.transport("not connected") }
        let t = try await library.albumTracks(id, priority: .interactive)
        restTracks[id] = t
        return t
    }

    func artistAlbums(_ id: Int) async throws -> [Album] {
        if let reader, let a = try? await reader.albums(artistID: id), !a.isEmpty { return a }
        guard let library else { throw HAPError.transport("not connected") }
        return try await library.artistAlbums(id, priority: .interactive)
    }

    func playlistTracks(_ id: Int) async throws -> [Track] {
        if id > 0, let reader, let t = try? await reader.tracks(playlistID: id) { return t }
        // The automatic lists: computed from the copy (or cached), never a slow REST list on a tap.
        if id < 0, let cached = restTracks[id], source == .database || !cached.isEmpty { return cached }
        guard let library else { throw HAPError.transport("not connected") }
        let t = try await library.playlistTracks(id, priority: .interactive)
        restTracks[id] = t
        return t
    }

    /// Tracks of a list already known, without waiting (nil when unknown).
    func cachedPlaylistTracks(_ id: Int) -> [Track]? { restTracks[id] }

    func reloadFavorites() async {
        if source == .database {
            await syncDatabase()
            if let f = try? await reader?.favorites(), f != favorites { favorites = f }
        } else if let f = try? await library?.favorites() {
            favorites = f
        }
    }

    // MARK: Playlists (written on the player; the next diff confirms)

    func createPlaylist(named name: String, with trackIDs: [Int] = []) async throws -> Int {
        guard let editor = editor?.editor else { throw HAPError.transport("not connected") }
        let id = try await editor.create(name: name)
        var version = 0
        if !trackIDs.isEmpty { version = try await editor.append(trackIDs: trackIDs, to: id, version: 0) }
        playlists.append(Playlist(id: id, name: name, trackCount: trackIDs.count, version: version))
        await persistPlaylists()
        return id
    }

    func add(trackIDs: [Int], to playlist: Playlist, progress: (@Sendable (Int, Int) async -> Void)? = nil) async throws {
        guard let editor = editor?.editor else { throw HAPError.transport("not connected") }
        let current = playlists.first { $0.id == playlist.id } ?? playlist
        let version = try await editor.append(trackIDs: trackIDs, to: current.id, version: current.version, progress: progress)
        if let i = playlists.firstIndex(where: { $0.id == playlist.id }) {
            playlists[i].version = version
            playlists[i].trackCount += trackIDs.count
        }
        await persistPlaylists()
    }

    func delete(_ playlist: Playlist) async throws {
        guard let editor = editor?.editor else { throw HAPError.transport("not connected") }
        try await editor.delete(playlistID: playlist.id)
        playlists.removeAll { $0.id == playlist.id }
        await persistPlaylists()
    }

    private var staleVersions: Set<Int> = []

    private func knownVersion(of playlistID: Int) -> Int? {
        guard !staleVersions.contains(playlistID) else { return nil }
        return playlists.first { $0.id == playlistID }?.version
    }

    func removeTrack(_ trackID: Int, at position: Int, from playlist: Playlist) async throws {
        guard let editor = editor?.editor else { throw HAPError.transport("not connected") }
        let version = try await recordingStale(playlist.id) {
            try await editor.remove(trackID: trackID, at: position, from: playlist.id, version: knownVersion(of: playlist.id))
        }
        await edited(playlist.id, version: version, countChange: -1)
    }

    func moveTrack(_ trackID: Int, from: Int, to: Int, in playlist: Playlist) async throws {
        guard let editor = editor?.editor else { throw HAPError.transport("not connected") }
        let version = try await recordingStale(playlist.id) {
            try await editor.move(trackID: trackID, from: from, to: to, in: playlist.id, version: knownVersion(of: playlist.id))
        }
        await edited(playlist.id, version: version, countChange: 0)
    }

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
        if source == .database {
            Task { await self.syncDatabase() }  // the player's diff carries the edit
            return
        }
        guard var snap = snapshot else { return }
        snap.playlists = playlists.filter { !$0.isAutomatic }
        await cache.save(snap)
        snapshot = snap
    }

    // MARK: Derived, cached (5,833 albums and 22,096 artists: never recomputed per frame)

    @ObservationIgnored private var albumIndexDirty = true
    @ObservationIgnored private var artistIndexDirty = true
    @ObservationIgnored private var _albumByID: [Int: Album] = [:]
    @ObservationIgnored private var _coverByArtist: [String: Album] = [:]
    @ObservationIgnored private var _albumsByName: [Album] = []
    @ObservationIgnored private var _albumsByArtist: [Album] = []
    @ObservationIgnored private var _albumPicks: [Album] = []
    @ObservationIgnored private var _artistPicks: [Artist] = []

    private func rebuildAlbumIndex() {
        _ = albums  // observed: a view reading a derived list redraws when albums change
        guard albumIndexDirty else { return }
        albumIndexDirty = false
        artistIndexDirty = true
        _albumByID = Dictionary(albums.map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        var covers: [String: Album] = [:]
        for a in albums where !a.artistName.isEmpty {
            let k = CatalogSearch.fold(a.artistName)
            if covers[k] == nil { covers[k] = a }
        }
        _coverByArtist = covers
        _albumsByName = albums.sorted { $0.name.localizedStandardCompare($1.name) == .orderedAscending }
        _albumsByArtist = albums.sorted {
            let c = $0.artistName.localizedStandardCompare($1.artistName)
            return c == .orderedSame ? $0.name.localizedStandardCompare($1.name) == .orderedAscending : c == .orderedAscending
        }
        if albums.count > 12 {
            var rng = SeededGenerator(seed: UInt64(Self.dayNumber))
            _albumPicks = Array(albums.shuffled(using: &rng).prefix(16))
        } else {
            _albumPicks = albums
        }
    }

    private func rebuildArtistIndex() {
        rebuildAlbumIndex()
        _ = artists
        guard artistIndexDirty else { return }
        artistIndexDirty = false
        let withCovers = artists.filter { _coverByArtist[CatalogSearch.fold($0.name)] != nil }
        let pool = withCovers.count >= 6 ? withCovers : artists
        if pool.count > 12 {
            var rng = SeededGenerator(seed: UInt64(Self.dayNumber) &+ 7)
            _artistPicks = Array(pool.shuffled(using: &rng).prefix(16))
        } else {
            _artistPicks = pool
        }
    }

    private static var dayNumber: Int { Calendar.current.ordinality(of: .day, in: .era, for: Date()) ?? 0 }

    func albumsSorted(byArtist: Bool) -> [Album] {
        rebuildAlbumIndex()
        return byArtist ? _albumsByArtist : _albumsByName
    }

    private func albums(from list: [Track]) -> [Album] {
        rebuildAlbumIndex()
        var seen = Set<Int>()
        var out: [Album] = []
        for track in list {
            guard let stub = track.albumStub, seen.insert(stub.id).inserted else { continue }
            out.append(_albumByID[stub.id] ?? stub)
        }
        return out
    }

    var recentlyAddedAlbums: [Album] { albums(from: newlyAdded) }
    var recentlyPlayedAlbums: [Album] { albums(from: recentlyPlayed) }
    var mostPlayedAlbums: [Album] { albums(from: mostPlayed) }

    var userPlaylists: [Playlist] { playlists.filter { !$0.isAutomatic } }

    // MARK: Every cover, ahead of time

    private(set) var coversReady = 0
    private(set) var coversTotal = 0
    @ObservationIgnored private var coverURLs: [URL] = []
    @ObservationIgnored private var coverProgressTask: Task<Void, Never>?

    /// The covers of every album, most played and newest first, then the rest
    /// in library order: fetched only while the app sits idle in front (or in a
    /// background task on Wi-Fi and power), never ahead of a tap.
    /// "Download all now": every cover. In front through the app's own line;
    /// once the app leaves the screen, by the system's background transfers.
    var isDownloadingAll: Bool { downloadAllFlag }
    private var downloadAllFlag = BackgroundCovers.shared.isWanted
    /// Why the cover download is paused (the player in standby or unreachable), if it is.
    private(set) var coverPause: PlayerAvailability.Pause?

    /// Follow the player's availability: pause at once, resume by itself.
    func watchAvailability() {
        Task {
            await ArtworkStore.shared.availability.observe { pause in
                Task { @MainActor in self.availabilityChanged(pause) }
            }
        }
    }

    private func availabilityChanged(_ pause: PlayerAvailability.Pause?) {
        let was = coverPause
        coverPause = pause
        coversTrace("availability \(pause?.rawValue ?? "ok")")
        if pause != nil {
            // Nothing more for the player: the daemon's pending downloads are cancelled
            // (one already sent may finish), the app's prefetcher waits.
            Task { await BackgroundCovers.shared.cancelAll() }
        } else if was != nil, BackgroundCovers.shared.isWanted {
            if UIApplication.shared.applicationState == .background {
                handCoversToBackground()
            } else {
                startCoverPrefetch(force: true)
            }
        }
    }

    /// The one-line note under the button, after a tap.
    private(set) var showLeaveHint = false

    func downloadAllCovers(askToNotify: Bool = true) {
        BackgroundCovers.shared.isWanted = true
        if askToNotify { BackgroundCovers.shared.askForNotificationPermission() }
        downloadAllFlag = true
        showLeaveHint = true
        startCoverPrefetch(force: true)
    }

    func stopDownloadingAll() {
        BackgroundCovers.shared.isWanted = false
        downloadAllFlag = false
        showLeaveHint = false
        Task { await ArtworkStore.shared.libraryPrefetcher?.stop() }
    }

    /// Every album cover the player has, most played and newest first.
    private func prepareCoverURLs() async {
        guard let reader, let library else { return }
        let withArt = (try? await reader.albumIDsWithArtwork()) ?? []
        var seen = Set<Int>()
        var ordered: [Album] = []
        for a in mostPlayedAlbums + recentlyAddedAlbums + recentlyPlayedAlbums + albumsSorted(byArtist: false)
        where withArt.contains(a.id) && seen.insert(a.id).inserted {
            ordered.append(a)
        }
        coverURLs = ordered.map { library.coverURL(for: $0) }
        coversTotal = coverURLs.count
        coversReady = await ArtworkStore.shared.countOnDisk(coverURLs)
    }

    func startCoverPrefetch(background: Bool = false, force: Bool = false) {
        coversTrace("startCoverPrefetch reader=\(reader != nil) wanted=\(BackgroundCovers.shared.isWanted)")
        guard reader != nil else { return }
        let force = force || BackgroundCovers.shared.isWanted
        Task {
            // Originals the daemon fetched while the app was away: processed first.
            await BackgroundCovers.shared.processStaged()
            await prepareCoverURLs()
            if coversReady >= coversTotal, coversTotal > 0 { finishedAll(); return }
            // A batch still with the daemon finishes before the app's line resumes:
            // the player is never asked for the same cover twice.
            while await BackgroundCovers.shared.daemonIsBusy() { try? await Task.sleep(for: .seconds(1)) }
            await BackgroundCovers.shared.processStaged()
            let start = await ArtworkStore.shared.countOnDisk(coverURLs)
            coversReady = start
            ArtworkStore.shared.prefetchLibrary(coverURLs, background: background, force: force)
            coverProgressTask?.cancel()
            coverProgressTask = Task { [weak self] in
                while !Task.isCancelled {
                    try? await Task.sleep(for: .seconds(2))
                    guard let self, let p = ArtworkStore.shared.libraryPrefetcher else { continue }
                    let fetched = await p.fetched
                    coversTrace("in-app prefetch: done \(await p.done) fetched \(fetched) running \(await p.isRunning)")
                    self.coversReady = min(self.coversTotal, start + fetched)
                    if await !p.isRunning {
                        if self.coversReady >= self.coversTotal { self.finishedAll() }
                        break
                    }
                }
            }
        }
    }

    /// The app leaves the screen: if every cover was asked for, the daemon takes over.
    func handCoversToBackground() {
        // The demo player lives inside the app: the system's transfer daemon cannot reach it.
        guard BackgroundCovers.shared.isWanted, !DemoPlayer.isDemo(host: host), coverPause == nil else { return }
        let token = UIApplication.shared.beginBackgroundTask(withName: "covers.handover") {}
        Task {
            defer { UIApplication.shared.endBackgroundTask(token) }
            await ArtworkStore.shared.libraryPrefetcher?.stop()
            // The app's own last request finishes before the daemon starts: never two at once.
            if let gate = library?.connection.gate {
                for _ in 0..<60 {
                    let busy = await gate.isBusy
                    if !busy { break }
                    try? await Task.sleep(for: .milliseconds(100))
                }
                try? await Task.sleep(for: .milliseconds(300))
            }
            if coverURLs.isEmpty { await prepareCoverURLs() }
            await BackgroundCovers.shared.handOver(coverURLs)
            await BackgroundCovers.shared.stayAwakeForTheBatch()
        }
    }

    /// The daemon finished a batch (the app was woken, or is in front).
    /// Woken in the background while paused: one short question to the player
    /// (its power status). If it answers awake, the download resumes.
    func probePlayer() async {
        guard let connection = library?.connection else { return }
        if let p = try? await HAPClient(connection: connection).powerStatus() {
            await ArtworkStore.shared.availability.power(p)
        }
    }

    func coverBatchFinished() async {
        if coverPause != nil { await probePlayer() }
        if coverURLs.isEmpty {
            for _ in 0..<20 where reader == nil { try? await Task.sleep(for: .milliseconds(250)) }
            await prepareCoverURLs()
        } else {
            coversReady = await ArtworkStore.shared.countOnDisk(coverURLs)
        }
        if coversTotal > 0, coversReady >= coversTotal {
            finishedAll()
        } else if UIApplication.shared.applicationState == .background, !DemoPlayer.isDemo(host: host), coverPause == nil {
            await BackgroundCovers.shared.handOver(coverURLs)
        }
    }

    private func finishedAll() {
        if BackgroundCovers.shared.isWanted { BackgroundCovers.shared.notifyAllReady() }
        downloadAllFlag = false
        showLeaveHint = false
    }

    // MARK: Lists by album

    struct AlbumGroup: Identifiable, Equatable {
        var album: Album
        /// The list's tracks on this album, in the list's order.
        var tracks: [Track] = []
        /// How many of the list's tracks are on this album.
        var count: Int { tracks.count }
        var id: Int { album.id }
    }

    /// One entry per album, in the list's own order (each album where it first
    /// appears), with the number of the list's tracks on it. Tracks without an
    /// album are left out.
    nonisolated static func albumGroups(_ tracks: [Track], lookup: (Int) -> Album?) -> [AlbumGroup] {
        var order: [Int] = []
        var groups: [Int: AlbumGroup] = [:]
        for t in tracks {
            guard let stub = t.albumStub else { continue }
            if groups[stub.id] == nil {
                order.append(stub.id)
                groups[stub.id] = AlbumGroup(album: lookup(stub.id) ?? stub)
            }
            groups[stub.id]!.tracks.append(t)
        }
        return order.compactMap { groups[$0] }
    }

    /// Every track of an artist, from the copy (instant), else nothing.
    func artistTracks(_ artist: Artist) async -> [Track] {
        guard let reader else { return [] }
        return (try? await reader.tracks(artistID: artist.id)) ?? []
    }

    /// Where the names on Now Playing lead: the album of the playing track, and
    /// its artist — the album artist when the player knows one by that name,
    /// else the track's own artist. From the copy: instant.
    func navigationTargets(for np: NowPlaying) async -> (album: Album?, artist: Artist?) {
        var album = np.albumID.flatMap { album(id: $0) }
        var track: Track?
        if let reader, let id = np.trackID {
            track = try? await reader.tracks(ids: [id]).first
        }
        if album == nil, let reader, let id = np.albumID ?? track?.albumID {
            album = try? await reader.album(id: id)
        }
        if album == nil, let id = np.albumID { album = Album(id: id, name: np.album, artistName: np.artist) }
        var byName: Artist?
        if let name = album?.artistName, !name.isEmpty, let reader {
            byName = try? await reader.artist(named: name)
        }
        let artist = Self.chooseArtist(
            albumArtist: byName, trackArtistID: track?.artistID, trackArtistName: track?.artistName ?? np.artist)
        return (album, artist)
    }

    /// The album artist when known (a compilation's "Various Artists" included),
    /// else the track's artist; nil when neither has an id.
    nonisolated static func chooseArtist(albumArtist: Artist?, trackArtistID: Int?, trackArtistName: String) -> Artist? {
        if let albumArtist { return albumArtist }
        if let id = trackArtistID, id > 0 { return Artist(id: id, name: trackArtistName) }
        return nil
    }

    func albumGroups(_ tracks: [Track]) -> [AlbumGroup] {
        rebuildAlbumIndex()
        let index = _albumByID
        return Self.albumGroups(tracks) { index[$0] }
    }

    // MARK: Pictures for things the player has no picture for

    @ObservationIgnored private var mosaicCache: [Int: [Album]] = [:]
    private var mosaicVersion = 0

    /// The first four albums of a playlist (fewer if it has fewer), for its mosaic.
    func mosaic(for playlist: Playlist) -> [Album] {
        _ = mosaicVersion
        return mosaicCache[playlist.id] ?? []
    }

    func loadMosaic(for playlist: Playlist) async {
        guard mosaicCache[playlist.id] == nil else { return }
        var tracks: [Track] = restTracks[playlist.id] ?? []
        if tracks.isEmpty, playlist.id > 0, let reader {
            tracks = (try? await reader.tracks(playlistID: playlist.id)) ?? []
        }
        let picked = Array(albums(from: tracks).filter { $0.imageURL != nil || album(id: $0.id) != nil }.prefix(4))
        guard !picked.isEmpty else { return }  // ask again later (the automatic lists may not be read yet)
        mosaicCache[playlist.id] = picked
        mosaicVersion += 1
    }

    /// The album that stands for an artist: their most played one, else their first.
    func artistCoverAlbum(_ artist: Artist) -> Album? {
        rebuildAlbumIndex()
        if mostPlayedByArtistDirty {
            mostPlayedByArtistDirty = false
            var map: [Int: Album] = [:]
            for t in mostPlayed {
                guard let aid = t.artistID, map[aid] == nil, let albumID = t.albumID else { continue }
                map[aid] = _albumByID[albumID] ?? t.albumStub
            }
            _mostPlayedByArtist = map
        }
        _ = mostPlayed
        return _mostPlayedByArtist[artist.id] ?? coverAlbum(forArtist: artist.name)
    }

    @ObservationIgnored private var mostPlayedByArtistDirty = true
    @ObservationIgnored private var _mostPlayedByArtist: [Int: Album] = [:]

    func coverAlbum(forArtist name: String) -> Album? {
        rebuildAlbumIndex()
        return _coverByArtist[CatalogSearch.fold(name)]
    }

    func album(id: Int) -> Album? {
        rebuildAlbumIndex()
        return _albumByID[id]
    }

    var albumPicks: [Album] {
        rebuildAlbumIndex()
        return _albumPicks
    }

    var artistPicks: [Artist] {
        rebuildArtistIndex()
        return _artistPicks
    }

    /// Albums and artists in memory, plus tracks known without the index (sync, for tests).
    func search(_ query: String) -> CatalogSearch.Results {
        CatalogSearch.search(query, artists: artists, albums: albums, tracks: tracks.isEmpty ? favorites + newlyAdded : tracks)
    }

    /// The same, with every track of the library when the copy is there.
    func searchAll(_ query: String) async -> CatalogSearch.Results {
        var results = search(query)
        let q = query.trimmingCharacters(in: .whitespacesAndNewlines)
        if let reader, q.count >= 2, let t = try? await reader.searchTracks(q) {
            var seen = Set(results.tracks.map(\.id))
            results.tracks += t.filter { seen.insert($0.id).inserted }
        }
        return results
    }

    func coverURL(for album: Album) -> URL? { library?.coverURL(for: album) }
    func coverURL(for track: Track) -> URL? { library?.coverURL(for: track) }

    nonisolated static func message(_ error: Error) -> String {
        UserFacingError(error).message
    }
}

/// The playlist editor, boxed so the store can drop it on disconnect.
struct PlayerEditorBox {
    let editor: PlaylistEditor
    init(_ editor: PlaylistEditor) { self.editor = editor }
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
