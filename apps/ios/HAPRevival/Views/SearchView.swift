import HAPKit
import SwiftUI

/// Search across the cached catalogue.
///
/// The player has no search endpoint and a listing costs a minute, so the
/// match happens on the phone, over the artists and albums already cached —
/// instantly. Tracks need the full index, which the person builds once,
/// knowing what it costs.
struct SearchView: View {
    @Environment(AppModel.self) private var model
    @Environment(CatalogStore.self) private var catalog
    @Environment(PlayerStore.self) private var player
    @State private var query = LaunchOptions.screen.flatMap { $0.hasPrefix("search:") ? String($0.dropFirst(7)) : nil } ?? ""
    @State private var results = CatalogSearch.Results()
    @State private var confirmHarvest = false
    @State private var addTarget: AddTarget?

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                if query.trimmingCharacters(in: .whitespaces).isEmpty {
                    browse
                } else {
                    resultsView
                }
            }
            .padding(.horizontal, 16)
            .padding(.top, 8)
            .padding(.bottom, 24)
        }
        .scrollDismissesKeyboard(.immediately)
        .background(Theme.background)
        .navigationTitle(Text("tab.search"))
        .searchable(text: $query, placement: .navigationBarDrawer(displayMode: .always), prompt: Text("search.prompt"))
        .onChange(of: query, initial: true) { search() }
        .onChange(of: catalog.albums.count) { search() }
        .onChange(of: catalog.tracks.count) { search() }
        .confirmationDialog("search.index.title", isPresented: $confirmHarvest, titleVisibility: .visible) {
            Button("search.index.start") { catalog.startHarvest() }
            Button("common.cancel", role: .cancel) {}
        } message: {
            Text("search.index.cost")
        }
        .sheet(item: $addTarget) { target in
            AddToPlaylistSheet(trackIDs: target.ids, title: target.title)
                .presentationDetents([.medium, .large])
        }
    }

    @State private var searchTask: Task<Void, Never>?

    /// Albums and artists from memory at once; every track from the database copy
    /// a moment later (a few ms, off the main thread).
    private func search() {
        let q = query
        results = catalog.search(q)
        searchTask?.cancel()
        searchTask = Task {
            try? await Task.sleep(for: .milliseconds(120))
            guard !Task.isCancelled else { return }
            let all = await catalog.searchAll(q)
            if !Task.isCancelled && q == query { results = all }
        }
    }

    // MARK: Browse (empty query)

    private var browse: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text("search.browse").shelfTitle()
            LazyVGrid(columns: [GridItem(.flexible(), spacing: 12), GridItem(.flexible(), spacing: 12)], spacing: 12) {
                CategoryTile(title: String(localized: "home.favorites"), symbol: "heart.fill", seed: "fav") { model.open(.favorites) }
                ForEach(catalog.playlists.filter(\.isAutomatic)) { p in
                    CategoryTile(title: PlaylistNames.display(p), symbol: PlaylistTile(playlist: p).icon, seed: p.name) { model.open(.playlist(p)) }
                }
                CategoryTile(title: String(localized: "lib.albums"), symbol: "square.stack.fill", seed: "albums") {
                    model.tab = .library
                }
                CategoryTile(title: String(localized: "lib.artists"), symbol: "music.mic", seed: "artists") {
                    model.tab = .library
                }
            }
            if catalog.source == .rest { indexCard.padding(.top, 8) }
        }
    }

    @ViewBuilder
    private var indexCard: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Image(systemName: "text.magnifyingglass").foregroundStyle(Theme.ember)
                Text("search.index.title").font(.system(size: 15, weight: .bold))
            }
            Text(indexStatus)
                .font(.system(size: 13))
                .foregroundStyle(Theme.secondaryText)
                .fixedSize(horizontal: false, vertical: true)
            switch catalog.harvestPhase {
            case .loading:
                HStack {
                    ProgressView().tint(Theme.ember)
                    Text(catalog.progressNote ?? "").font(.caption).foregroundStyle(Theme.secondaryText)
                    Spacer()
                    Button("common.cancel") { catalog.cancelHarvest() }.font(.caption.weight(.semibold))
                }
            case .loaded:
                Button("search.index.rebuild") { confirmHarvest = true }.font(.caption.weight(.semibold))
            default:
                Button("search.index.build") { confirmHarvest = true }
                    .buttonStyle(.borderedProminent)
                    .tint(Theme.ember)
                    .foregroundStyle(Theme.onAccent)
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }

    private var indexStatus: String {
        switch catalog.harvestPhase {
        case .loaded:
            return String(localized: "search.index.ready \(catalog.tracks.count) \(Format.ago(catalog.snapshot?.tracksAt))")
        case .loading:
            return String(localized: "search.index.building")
        case .failed(let m):
            return String(localized: "search.index.failed \(m.message)")
        case .idle:
            return String(localized: "search.index.explain")
        }
    }

    // MARK: Results

    @ViewBuilder
    private var resultsView: some View {
        if results.isEmpty {
            VStack(spacing: 8) {
                Text("search.noResults \(query)").font(.system(size: 17, weight: .bold)).multilineTextAlignment(.center)
                Text(catalog.tracks.isEmpty && catalog.source == .rest ? "search.noResults.hintIndex" : "search.noResults.hint")
                    .font(.system(size: 13))
                    .foregroundStyle(Theme.secondaryText)
                    .multilineTextAlignment(.center)
            }
            .frame(maxWidth: .infinity)
            .padding(.top, 60)
        }
        if let top = topResult {
            VStack(alignment: .leading, spacing: 10) {
                Text("search.top").shelfTitle()
                top
            }
        }
        if !results.artists.isEmpty {
            section("lib.artists") {
                ForEach(results.artists.prefix(8)) { artist in
                    NavigationLink(value: Route.artist(artist)) {
                        LibraryRow(title: artist.name, subtitle: String(localized: "lib.artist"), round: true) { ArtistAvatar(artist: artist) }
                    }.buttonStyle(.plain)
                }
            }
        }
        if !results.albums.isEmpty {
            section("lib.albums") {
                ForEach(results.albums.prefix(12)) { album in
                    NavigationLink(value: Route.album(album)) {
                        LibraryRow(title: album.name, subtitle: [String(localized: "lib.album"), album.artistName].filter { !$0.isEmpty }.joined(separator: " · ")) {
                            CoverArt(url: catalog.coverURL(for: album), albumID: album.id, seed: album.name, cornerRadius: 4, size: .row)
                        }
                    }.buttonStyle(.plain)
                }
            }
        }
        if !results.tracks.isEmpty {
            section("search.tracks") {
                ForEach(results.tracks.prefix(25)) { track in
                    Button { player.play(track) } label: { TrackRow(track: track, showArtwork: true) }
                        .buttonStyle(.plain)
                        .trackMenu(track) { addTarget = AddTarget(ids: [$0.id], title: $0.name) }
                }
            }
        }
        if catalog.tracks.isEmpty && catalog.source == .rest && !results.isEmpty {
            Text("search.partial")
                .font(.system(size: 12))
                .foregroundStyle(Theme.tertiaryText)
        }
    }

    private var topResult: AnyView? {
        if let artist = results.artists.first {
            return AnyView(NavigationLink(value: Route.artist(artist)) {
                TopResultCard(title: artist.name, subtitle: String(localized: "lib.artist")) { ArtistAvatar(artist: artist).clipShape(Circle()) }
            }.buttonStyle(PressScaleStyle()))
        }
        if let album = results.albums.first {
            return AnyView(NavigationLink(value: Route.album(album)) {
                TopResultCard(title: album.name, subtitle: album.artistName) { CoverArt(url: catalog.coverURL(for: album), albumID: album.id, seed: album.name, size: .grid) }
            }.buttonStyle(PressScaleStyle()))
        }
        return nil
    }

    private func section<C: View>(_ title: LocalizedStringKey, @ViewBuilder content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(title).shelfTitle().padding(.bottom, 4)
            content()
        }
    }
}

struct TopResultCard<Thumb: View>: View {
    let title: String
    let subtitle: String
    @ViewBuilder var thumb: Thumb

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            thumb.frame(width: 92, height: 92).shadow(radius: 8)
            Text(title).font(.system(size: 24, weight: .bold)).foregroundStyle(Theme.text).lineLimit(2)
            Text(subtitle).font(.system(size: 13, weight: .semibold))
                .padding(.horizontal, 10).padding(.vertical, 4)
                .background(Color.black.opacity(0.35), in: Capsule())
                .foregroundStyle(Theme.text)
        }
        .padding(18)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.elevated, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }
}

struct CategoryTile: View {
    let title: String
    let symbol: String
    let seed: String
    let action: () -> Void

    var body: some View {
        Button(action: action) {
            ZStack(alignment: .topLeading) {
                Theme.gradient(for: seed)
                Text(title)
                    .font(.system(size: 16, weight: .bold))
                    .foregroundStyle(Theme.text)
                    .padding(12)
                    .lineLimit(2)
                Image(systemName: symbol)
                    .font(.system(size: 44, weight: .bold))
                    .foregroundStyle(Theme.secondaryText)
                    .rotationEffect(.degrees(22))
                    .shadow(color: .black.opacity(0.25), radius: 6)
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
                    .offset(x: 10, y: 6)
            }
            .frame(height: 96)
            .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
        }
        .buttonStyle(PressScaleStyle())
    }
}
