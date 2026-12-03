import HAPKit
import SwiftUI

struct LibraryView: View {
    enum Filter: String, CaseIterable, Identifiable {
        case playlists, albums, artists, favorites
        var id: String { rawValue }
        var title: LocalizedStringKey {
            switch self {
            case .playlists: return "lib.playlists"
            case .albums: return "lib.albums"
            case .artists: return "lib.artists"
            case .favorites: return "lib.favorites"
            }
        }
    }

    enum Sort: String { case name, artist }

    @Environment(AppModel.self) private var model
    @Environment(CatalogStore.self) private var catalog
    @Environment(PlayerStore.self) private var player
    @State private var filter: Filter? = LaunchOptions.value("-HAPLibraryFilter").flatMap(Filter.init(rawValue:))
    @State private var grid = true
    @State private var sort: Sort = .name
    @State private var showNewPlaylist = false
    @State private var newName = ""
    @State private var addTarget: AddTarget?

    var body: some View {
        ScrollViewReader { proxy in
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 0, pinnedViews: [.sectionHeaders]) {
                Section {
                    content
                        .padding(.horizontal, 16)
                        .padding(.top, 8)
                } header: {
                    chips
                        .padding(.vertical, 10)
                        .background(Theme.background.opacity(0.96))
                }
            }
        }
        .task { await autoScroll(proxy) }
        }
        .background(Theme.background)
        .navigationTitle(Text("lib.title"))
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                if showsAlbums {
                    Menu {
                        Picker(selection: $sort) {
                            Text("lib.sort.name").tag(Sort.name)
                            Text("lib.sort.artist").tag(Sort.artist)
                        } label: { Text("lib.sort") }
                    } label: { Image(systemName: "arrow.up.arrow.down") }
                    .accessibilityLabel(Text("lib.sort"))
                    Button { withAnimation(.snappy) { grid.toggle() } } label: {
                        Image(systemName: grid ? "list.bullet" : "square.grid.2x2")
                    }
                    .accessibilityLabel(Text("lib.layout"))
                }
                Button { showNewPlaylist = true } label: { Image(systemName: "plus") }
                    .accessibilityLabel(Text("playlist.new"))
            }
        }
        .refreshable { catalog.refreshAll() }
        .alert("playlist.new", isPresented: $showNewPlaylist) {
            TextField("playlist.newName", text: $newName)
            Button("common.cancel", role: .cancel) { newName = "" }
            Button("playlist.create") {
                let name = newName.trimmingCharacters(in: .whitespaces)
                newName = ""
                guard !name.isEmpty else { return }
                Task {
                    do {
                        _ = try await catalog.createPlaylist(named: name)
                        Haptics.success()
                        model.showToast(String(localized: "playlist.created \(name)"))
                        filter = .playlists
                    } catch {
                        Haptics.error()
                        model.showToast(CatalogStore.message(error))
                    }
                }
            }
        }
        .sheet(item: $addTarget) { target in
            AddToPlaylistSheet(trackIDs: target.ids, title: target.title)
                .presentationDetents([.medium, .large])
        }
    }

    /// `-HAPAutoScroll`: jump through the album grid and time how long each
    /// screenful takes to show all its real covers (timed scenarios).
    private func autoScroll(_ proxy: ScrollViewProxy) async {
        guard LaunchOptions.arguments.contains("-HAPAutoScroll") else { return }
        for _ in 0..<40 where catalog.albums.isEmpty { try? await Task.sleep(for: .milliseconds(250)) }
        try? await Task.sleep(for: .seconds(2))
        Perf.mark("autoscroll.start")
        for stop in 1...6 {
            let albums = sortedAlbums
            let i = stop * 300
            guard albums.indices.contains(i + 6) else { break }
            proxy.scrollTo(albums[i].id, anchor: .top)
            let visible = Set(albums[i..<(i + 6)].map(\.id))
            let t0 = ContinuousClock.now
            while !visible.isSubset(of: Perf.shownAlbums), ContinuousClock.now - t0 < .seconds(15) {
                try? await Task.sleep(for: .milliseconds(20))
            }
            let ms = Int((ContinuousClock.now - t0).components.attoseconds / 1_000_000_000_000_000 + (ContinuousClock.now - t0).components.seconds * 1000)
            Perf.mark("screen.covered stop=\(stop) covers=6 after \(ms) ms")
            try? await Task.sleep(for: .seconds(1))
        }
        Perf.mark("autoscroll.end")
    }

    private var showsAlbums: Bool { filter == nil || filter == .albums }

    private var chips: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                if filter != nil {
                    Button { withAnimation(.snappy) { filter = nil } } label: {
                        Image(systemName: "xmark")
                            .font(.system(size: 12, weight: .bold))
                            .frame(width: 32, height: 32)
                            .background(Theme.elevated, in: Circle())
                    }
                    .transition(.scale.combined(with: .opacity))
                    .accessibilityLabel(Text("lib.clearFilter"))
                }
                ForEach(Filter.allCases) { f in
                    if filter == nil || filter == f {
                        Button {
                            Haptics.select()
                            withAnimation(.snappy) { filter = filter == f ? nil : f }
                        } label: {
                            Text(f.title)
                                .font(.system(size: 13, weight: .semibold))
                                .padding(.horizontal, 14)
                                .frame(height: 32)
                                .background(filter == f ? AnyShapeStyle(Theme.accentGradient) : AnyShapeStyle(Theme.elevated), in: Capsule())
                                .foregroundStyle(filter == f ? Theme.onAccent : Theme.text)
                        }
                        .transition(.opacity)
                    }
                }
            }
            .padding(.horizontal, 16)
            .foregroundStyle(Theme.text)
        }
    }

    @ViewBuilder
    private var content: some View {
        if catalog.isDiscovering {
            LibraryDiscoveryCard().padding(.bottom, 16)
        } else if catalog.isReadingRoots && catalog.albums.isEmpty {
            SlowListingNote().padding(.bottom, 16)
        }
        switch filter {
        case .none:
            overview
        case .playlists:
            playlistsList
        case .albums:
            albumsSection
        case .artists:
            artistsList
        case .favorites:
            favoritesList
        }
    }

    private var sortedAlbums: [Album] { catalog.albumsSorted(byArtist: sort == .artist) }

    /// Everything, Spotify-style: favourites and playlists first, then albums.
    private var overview: some View {
        VStack(alignment: .leading, spacing: 4) {
            NavigationLink(value: Route.favorites) {
                LibraryRow(title: String(localized: "home.favorites"), subtitle: String(localized: "lib.trackCount \(catalog.favorites.count)")) {
                    ZStack {
                        Theme.accentGradient
                        Image(systemName: "heart.fill").font(.system(size: 20, weight: .bold)).foregroundStyle(Theme.text)
                    }
                }
            }
            .buttonStyle(.plain)
            ForEach(catalog.playlists) { playlist in
                NavigationLink(value: Route.playlist(playlist)) {
                    LibraryRow(title: PlaylistNames.display(playlist), subtitle: playlistSubtitle(playlist)) {
                        PlaylistTile(playlist: playlist, cornerRadius: 4)
                    }
                }
                .buttonStyle(.plain)
            }
            if !catalog.albums.isEmpty {
                Text("lib.albums").shelfTitle().padding(.top, 18).padding(.bottom, 8)
                albumsSection
            }
        }
    }

    @ViewBuilder
    private var albumsSection: some View {
        if catalog.albums.isEmpty, case .failed(let message) = catalog.albumsPhase {
            ErrorBox(error: message) { catalog.refreshAll() }
        } else if grid {
            AlbumGrid(albums: sortedAlbums)
        } else {
            LazyVStack(alignment: .leading, spacing: 4) {
                ForEach(sortedAlbums) { album in
                    NavigationLink(value: Route.album(album)) {
                        LibraryRow(title: album.name, subtitle: [String(localized: "lib.album"), album.artistName].filter { !$0.isEmpty }.joined(separator: " · ")) {
                            CoverArt(url: catalog.coverURL(for: album), albumID: album.id, seed: album.name, cornerRadius: 4, size: .row)
                        }
                    }
                    .buttonStyle(.plain)
                }
            }
        }
    }

    private var playlistsList: some View {
        LazyVStack(alignment: .leading, spacing: 4) {
            Button { showNewPlaylist = true } label: {
                LibraryRow(title: String(localized: "playlist.new"), subtitle: String(localized: "playlist.new.hint")) {
                    ZStack {
                        Theme.elevated
                        Image(systemName: "plus").font(.system(size: 22, weight: .semibold)).foregroundStyle(Theme.text)
                    }
                }
            }
            .buttonStyle(.plain)
            ForEach(catalog.playlists) { playlist in
                NavigationLink(value: Route.playlist(playlist)) {
                    LibraryRow(title: PlaylistNames.display(playlist), subtitle: playlistSubtitle(playlist)) {
                        PlaylistTile(playlist: playlist, cornerRadius: 4)
                    }
                }
                .buttonStyle(.plain)
            }
        }
    }

    private var artistsList: some View {
        LazyVStack(alignment: .leading, spacing: 4) {
            if catalog.artists.isEmpty, case .failed(let message) = catalog.artistsPhase {
                ErrorBox(error: message) { catalog.refreshAll() }
            }
            ForEach(catalog.artists) { artist in
                NavigationLink(value: Route.artist(artist)) {
                    LibraryRow(title: artist.name, subtitle: String(localized: "lib.artist"), round: true) {
                        ArtistAvatar(artist: artist)
                    }
                }
                .buttonStyle(.plain)
            }
        }
    }

    private var favoritesList: some View {
        LazyVStack(alignment: .leading, spacing: 2) {
            ForEach(catalog.favorites) { track in
                Button { player.play(track) } label: { TrackRow(track: track, showArtwork: true) }
                    .buttonStyle(.plain)
                    .trackMenu(track) { addTarget = AddTarget(ids: [$0.id], title: $0.name) }
            }
        }
    }

    private func playlistSubtitle(_ p: Playlist) -> String {
        let kind = p.isAutomatic ? String(localized: "playlist.automatic") : String(localized: "lib.playlist")
        return "\(kind) · " + String(localized: "lib.trackCount \(p.trackCount)")
    }
}

struct LibraryRow<Thumb: View>: View {
    let title: String
    let subtitle: String
    var round = false
    @ViewBuilder var thumb: Thumb

    var body: some View {
        HStack(spacing: 12) {
            thumb
                .frame(width: 60, height: 60)
                .clipShape(round ? AnyShape(Circle()) : AnyShape(RoundedRectangle(cornerRadius: 4, style: .continuous)))
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(Theme.text)
                    .lineLimit(1)
                Text(subtitle)
                    .font(.system(size: 13))
                    .foregroundStyle(Theme.secondaryText)
                    .lineLimit(1)
            }
            Spacer()
        }
        .padding(.vertical, 4)
        .contentShape(Rectangle())
    }
}
