import HAPKit
import SwiftUI

struct HomeView: View {
    @Environment(AppModel.self) private var model
    @Environment(CatalogStore.self) private var catalog
    @Environment(PlayerStore.self) private var player
    @Namespace private var zoom
    @State private var addTarget: Track?
    @Environment(\.isWideLayout) private var isWideLayout

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 28) {
                header
                if player.isStandby {
                    StandbyCard().padding(.horizontal, 16)
                } else if player.isFresh && !player.nowPlaying.title.isEmpty && !isWideLayout {
                    // Only once the player has answered since launch or since the app came back.
                    // Unfolded (iPhone Duo), Now Playing is already the right-hand pane.
                    NowPlayingHero()
                        .padding(.horizontal, 16)
                }
                if case .unreachable(let error) = model.state {
                    UnreachableCard(error: error)
                        .padding(.horizontal, 16)
                }
                if catalog.isDiscovering {
                    LibraryDiscoveryCard()
                        .padding(.horizontal, 16)
                }
                quickGrid
                    .padding(.horizontal, 16)

                if !catalog.recentlyAddedAlbums.isEmpty {
                    Shelf(title: "home.recentlyAdded") {
                        ForEach(catalog.recentlyAddedAlbums) { album in albumLink(album, size: 156) }
                    }
                }
                if !catalog.favorites.isEmpty {
                    Shelf(title: "home.favorites", seeAll: { model.open(.favorites) }) {
                        ForEach(catalog.favorites.prefix(20)) { track in
                            Button { player.play(track) } label: { FavoriteCard(track: track) }
                                .buttonStyle(.plain)
                                .trackMenu(track) { addTarget = $0 }
                        }
                    }
                }
                if (catalog.isReadingRoots || catalog.isDiscovering) && catalog.albums.isEmpty {
                    if !catalog.isDiscovering { SlowListingNote().padding(.horizontal, 16) }
                    VStack(alignment: .leading, spacing: 12) {
                        Text("home.albums").shelfTitle().padding(.horizontal, 16)
                        SkeletonShelf()
                    }
                }
                if !catalog.albumPicks.isEmpty {
                    Shelf(title: "home.albums", seeAll: { model.tab = .library }) {
                        ForEach(catalog.albumPicks) { album in albumLink(album) }
                    }
                }
                if !catalog.artistPicks.isEmpty {
                    Shelf(title: "home.artists", seeAll: { model.tab = .library }) {
                        ForEach(catalog.artistPicks) { artist in
                            NavigationLink(value: Route.artist(artist)) { ArtistCircle(artist: artist) }
                                .buttonStyle(.plain)
                        }
                    }
                } else if catalog.artistsPhase.isLoading {
                    VStack(alignment: .leading, spacing: 12) {
                        Text("home.artists").shelfTitle().padding(.horizontal, 16)
                        SkeletonShelf(circles: true)
                    }
                }
                if !catalog.playlists.isEmpty {
                    Shelf(title: "home.playlists") {
                        ForEach(catalog.playlists) { playlist in
                            NavigationLink(value: Route.playlist(playlist)) { PlaylistCard(playlist: playlist) }
                                .buttonStyle(.plain)
                        }
                    }
                }
                if !catalog.mostPlayedAlbums.isEmpty {
                    Shelf(title: "home.mostPlayed") {
                        ForEach(catalog.mostPlayedAlbums) { album in albumLink(album, size: 128) }
                    }
                }
                if !catalog.recentlyPlayedAlbums.isEmpty {
                    Shelf(title: "home.recentlyPlayed") {
                        ForEach(catalog.recentlyPlayedAlbums) { album in albumLink(album, size: 128) }
                    }
                }
                Color.clear.frame(height: 20)
            }
            .padding(.top, 4)
        }
        .scrollIndicators(.hidden)
        .background(alignment: .top) { HomeBackdrop() }
        .background(Theme.background)
        .refreshable { await catalog.loadFast() }
        .toolbar(.hidden, for: .navigationBar)
        .sheet(item: $addTarget) { track in
            AddToPlaylistSheet(trackIDs: [track.id], title: track.name)
                .presentationDetents([.medium, .large])
        }
    }

    private func albumLink(_ album: Album, size: CGFloat = 148) -> some View {
        NavigationLink(value: Route.album(album)) {
            AlbumCard(album: album, size: size, namespace: zoom)
        }
        .buttonStyle(.plain)
    }

    private var header: some View {
        HStack(alignment: .center) {
            VStack(alignment: .leading, spacing: 2) {
                Text(greeting)
                    .font(.system(size: 28, weight: .bold))
                    .foregroundStyle(Theme.text)
                PlayerChip()
            }
            Spacer()
            Button {
                model.tab = .player
            } label: {
                Image(systemName: "gearshape.fill")
                    .font(.system(size: 18, weight: .semibold))
                    .foregroundStyle(Theme.text.opacity(0.9))
                    .frame(width: 40, height: 40)
                    .background(Theme.elevated, in: Circle())
            }
            .accessibilityLabel(Text("tab.player"))
        }
        .padding(.horizontal, 16)
        .padding(.top, 12)
    }

    private var greeting: LocalizedStringKey {
        let hour = Calendar.current.component(.hour, from: Date())
        switch hour {
        case 5..<12: return "home.greeting.morning"
        case 12..<18: return "home.greeting.afternoon"
        default: return "home.greeting.evening"
        }
    }

    /// Six quick tiles, two columns — the player's automatic lists and favourites.
    private var quickGrid: some View {
        let autos = catalog.playlists.filter(\.isAutomatic)
        let items: [(String, String, Route)] =
            [(String(localized: "home.quick.favorites"), "heart.fill", .favorites)]
            + autos.prefix(4).map { (PlaylistNames.display($0), PlaylistTile(playlist: $0).icon, Route.playlist($0)) }
            + catalog.userPlaylists.prefix(1).map { ($0.name, "music.note.list", Route.playlist($0)) }
        return LazyVGrid(columns: [GridItem(.flexible(), spacing: 8), GridItem(.flexible(), spacing: 8)], spacing: 8) {
            ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                NavigationLink(value: item.2) {
                    HStack(spacing: 10) {
                        ZStack {
                            Theme.tile
                            Image(systemName: item.1).font(.system(size: 16, weight: .bold)).foregroundStyle(Theme.ember)
                        }
                        .frame(width: 48, height: 48)
                        Text(item.0)
                            .font(.system(size: 13, weight: .bold))
                            .foregroundStyle(Theme.text)
                            .lineLimit(2)
                            .multilineTextAlignment(.leading)
                        Spacer(minLength: 0)
                    }
                    .background(Theme.text.opacity(0.09))
                    .clipShape(RoundedRectangle(cornerRadius: 6, style: .continuous))
                }
                .buttonStyle(PressScaleStyle())
            }
        }
    }
}

/// A soft glow behind the top of Home, tinted by what is playing.
struct HomeBackdrop: View {
    @Environment(PlayerStore.self) private var player

    var body: some View {
        let tint = Theme.color(player.nowPlaying.background) ?? Theme.ember.opacity(0.6)
        LinearGradient(colors: [tint.opacity(0.45), Theme.background.opacity(0)], startPoint: .top, endPoint: .bottom)
            .frame(height: 360)
            .ignoresSafeArea()
            .animation(.easeInOut(duration: 0.8), value: player.nowPlaying.background)
    }
}

/// The player's name with a status dot.
struct PlayerChip: View {
    var showsName = true
    @Environment(AppModel.self) private var model
    @Environment(PlayerStore.self) private var player

    var body: some View {
        HStack(spacing: 6) {
            Circle().fill(dot).frame(width: 7, height: 7)
            Text(label)
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Theme.secondaryText)
            if player.pushActive {
                Image(systemName: "dot.radiowaves.left.and.right")
                    .font(.system(size: 10, weight: .bold))
                    .foregroundStyle(Theme.tertiaryText)
                    .accessibilityLabel(Text("conn.live"))
            }
        }
    }

    private var dot: Color {
        switch model.state {
        case .connected: return player.power == "standby" ? .yellow : .green
        case .connecting: return .orange
        case .unreachable: return .red
        case .disconnected: return .gray
        }
    }

    private var label: String {
        if !showsName {
            switch model.state {
            case .connecting: return String(localized: "conn.state.connecting")
            case .unreachable: return String(localized: "conn.unreachable.short")
            case .disconnected: return ""
            case .connected: return player.power == "standby" ? String(localized: "conn.state.standby") : String(localized: "conn.state.connected")
            }
        }
        var name = model.systemInfo?.model ?? model.host ?? "HAP"
        if model.isDemo { name = String(localized: "demo.chip \(model.systemInfo?.model ?? DemoPlayer.model)") }
        switch model.state {
        case .connecting: return String(localized: "conn.connecting \(name)")
        case .unreachable: return String(localized: "conn.unreachable \(name)")
        default: return player.power == "standby" ? String(localized: "conn.standby \(name)") : name
        }
    }
}

/// The big "now playing" card at the top of Home.
struct NowPlayingHero: View {
    @Environment(AppModel.self) private var model
    @Environment(PlayerStore.self) private var player

    var body: some View {
        let np = player.nowPlaying
        let tint = (np.state.isActive ? Theme.color(np.background) : nil) ?? Theme.elevated
        Button {
            model.showNowPlaying = true
        } label: {
            HStack(spacing: 14) {
                CoverArt(url: player.coverURL(using: model.connection), albumID: np.albumID, seed: np.album, cornerRadius: 8, size: .large, priority: .normal, tint: Theme.color(np.background))
                    .frame(width: 96, height: 96)
                    .shadow(color: .black.opacity(0.4), radius: 10, y: 6)
                VStack(alignment: .leading, spacing: 5) {
                    HStack(spacing: 6) {
                        if player.isPlaying {
                            EqualizerBars(playing: true, color: .white)
                        } else {
                            Image(systemName: np.state == .paused ? "pause.fill" : "clock.arrow.circlepath")
                                .font(.system(size: 10, weight: .bold))
                        }
                        Text(player.isPlaying ? "np.nowPlaying" : np.state == .paused ? "np.paused" : "np.lastPlayed")
                            .font(.system(size: 11, weight: .bold))
                            .textCase(.uppercase)
                            .tracking(1)
                    }
                    .foregroundStyle(.white.opacity(0.85))
                    Text(np.title)
                        .font(.system(size: 18, weight: .bold))
                        .lineLimit(2)
                    Text(np.artist)
                        .font(.system(size: 13, weight: .medium))
                        .foregroundStyle(.white.opacity(0.75))
                        .lineLimit(1)
                    FormatBadge(format: np.format)
                }
                .foregroundStyle(.white)
                Spacer(minLength: 0)
                if np.state.isActive {
                    Button { player.togglePlayPause() } label: {
                        Image(systemName: player.isPlaying ? "pause.circle.fill" : "play.circle.fill")
                            .font(.system(size: 44))
                            .symbolRenderingMode(.palette)
                            .foregroundStyle(.black, .white)
                            .contentTransition(.symbolEffect(.replace))
                    }
                    .accessibilityLabel(Text(player.isPlaying ? "np.pause" : "np.play"))
                }
            }
            .padding(14)
            .background {
                RoundedRectangle(cornerRadius: 14, style: .continuous)
                    .fill(LinearGradient(colors: [tint.mix(with: .black, by: 0.25), tint.mix(with: .black, by: 0.6)], startPoint: .topLeading, endPoint: .bottomTrailing))
                    .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(.white.opacity(0.08)))
            }
        }
        .buttonStyle(PressScaleStyle())
        .animation(.easeInOut(duration: 0.5), value: np.background)
    }
}

struct FavoriteCard: View {
    let track: Track
    @Environment(CatalogStore.self) private var catalog
    @Environment(PlayerStore.self) private var player

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            CoverArt(url: catalog.coverURL(for: track), albumID: track.albumID, seed: track.albumName, cornerRadius: 6, size: .grid)
                .frame(width: 136, height: 136)
                .overlay(alignment: .bottomTrailing) {
                    Image(systemName: player.currentTrackID == track.id && player.isPlaying ? "waveform" : "play.fill")
                        .font(.system(size: 13, weight: .bold))
                        .foregroundStyle(Theme.onAccent)
                        .frame(width: 32, height: 32)
                        .background(Theme.accentGradient, in: Circle())
                        .shadow(radius: 4)
                        .padding(8)
                }
                .shadow(color: .black.opacity(0.35), radius: 8, y: 4)
            Text(track.name)
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(player.currentTrackID == track.id ? Theme.ember : Theme.text)
                .lineLimit(1)
            HStack(spacing: 4) {
                FormatBadge(format: track.format, compact: true)
                Text(track.artistName).lineLimit(1)
            }
            .font(.system(size: 12))
            .foregroundStyle(Theme.secondaryText)
        }
        .frame(width: 136, alignment: .leading)
    }
}

struct UnreachableCard: View {
    let error: UserFacingError
    @Environment(AppModel.self) private var model

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Label("conn.unreachable.title", systemImage: "wifi.exclamationmark")
                .font(.system(size: 15, weight: .bold))
            Text(error.message)
                .font(.system(size: 13))
                .foregroundStyle(Theme.secondaryText)
                .fixedSize(horizontal: false, vertical: true)
            HStack {
                Button("conn.retry") { if let host = model.host { model.connect(to: host) } }
                    .buttonStyle(.borderedProminent)
                Button("conn.change") { model.forgetPlayer() }
                    .buttonStyle(.bordered)
            }
            .padding(.top, 4)
            ErrorDetails(detail: error.detail)
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.red.opacity(0.12), in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }
}


/// The player is in standby: say so plainly, and offer to switch it on.
struct StandbyCard: View {
    @Environment(PlayerStore.self) private var player

    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: "moon.zzz.fill")
                .font(.system(size: 26, weight: .semibold))
                .foregroundStyle(Theme.ember)
                .frame(width: 56, height: 56)
                .background(Theme.tile, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            VStack(alignment: .leading, spacing: 3) {
                Text("standby.title").font(.system(size: 17, weight: .bold)).foregroundStyle(Theme.text)
                Text("standby.note").font(.system(size: 12)).foregroundStyle(Theme.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
            Button { player.wake() } label: {
                Label("power.wake", systemImage: "power")
                    .font(.system(size: 15, weight: .bold))
                    .padding(.horizontal, 14).padding(.vertical, 10)
                    .background(Theme.accentGradient, in: Capsule())
                    .foregroundStyle(Theme.onAccent)
                    .fixedSize() // the label never breaks in the middle of a word
            }
            .buttonStyle(PressScaleStyle())
        }
        .padding(14)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Theme.hairline))
    }
}
