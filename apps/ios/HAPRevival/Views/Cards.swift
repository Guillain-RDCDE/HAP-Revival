import HAPKit
import SwiftUI
import UIKit

/// A horizontal shelf with a title and an optional "See all".
struct Shelf<Content: View>: View {
    let title: LocalizedStringKey
    var seeAll: (() -> Void)?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(alignment: .firstTextBaseline) {
                Text(title).shelfTitle()
                Spacer()
                if let seeAll {
                    Button("common.seeAll", action: seeAll)
                        .font(.system(size: 13, weight: .semibold))
                        .foregroundStyle(Theme.secondaryText)
                }
            }
            .padding(.horizontal, 16)
            ScrollView(.horizontal, showsIndicators: false) {
                LazyHStack(alignment: .top, spacing: 14) {
                    content
                }
                .padding(.horizontal, 16)
                .scrollTargetLayout()
            }
            .scrollTargetBehavior(.viewAligned)
        }
    }
}

struct AlbumCard: View {
    let album: Album
    var size: CGFloat = 148
    var namespace: Namespace.ID?
    @Environment(CatalogStore.self) private var catalog

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            CoverArt(url: catalog.coverURL(for: album), albumID: album.id, seed: album.name, cornerRadius: 6, size: .fitting(points: size))
                .frame(width: size, height: size)
                .shadow(color: .black.opacity(0.35), radius: 8, y: 4)
                .modifier(OptionalTransitionSource(id: "album-\(album.id)", namespace: namespace))
            Text(album.name)
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(Theme.text)
                .lineLimit(1)
            Text(album.artistName.isEmpty ? " " : album.artistName)
                .font(.system(size: 12))
                .foregroundStyle(Theme.secondaryText)
                .lineLimit(1)
        }
        .frame(width: size, alignment: .leading)
        .contentShape(Rectangle())
    }
}

struct ArtistCircle: View {
    let artist: Artist
    var size: CGFloat = 120
    @Environment(CatalogStore.self) private var catalog

    var body: some View {
        VStack(spacing: 8) {
            ArtistAvatar(artist: artist)
                .frame(width: size, height: size)
                .shadow(color: .black.opacity(0.35), radius: 8, y: 4)
            Text(artist.name)
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(Theme.text)
                .lineLimit(1)
                .frame(width: size)
        }
    }
}

/// An artist's round portrait: their photo from HAP Revival's artist base (a
/// face from Wikimedia Commons, cropped square by us), else the cover of their
/// most played album (else their first), else a quiet monogram in the theme's
/// colours. The player itself keeps no artist pictures.
struct ArtistAvatar: View {
    let artist: Artist
    var size: Int = 128
    @Environment(CatalogStore.self) private var catalog
    @State private var photo: UIImage?

    var body: some View {
        let album = catalog.artistCoverAlbum(artist)
        ZStack {
            if let photo {
                Image(uiImage: photo)
                    .resizable()
                    .scaledToFill()
                    .transition(.opacity)
            } else if let album {
                CoverArt(url: catalog.coverURL(for: album), albumID: album.id, seed: artist.name, cornerRadius: 0, size: .grid)
            } else {
                Theme.tile
                Text(initials)
                    .font(.system(size: 30, weight: .semibold, design: .serif))
                    .foregroundStyle(Theme.ember)
                    .minimumScaleFactor(0.4)
                    .padding(10)
            }
        }
        .clipShape(Circle())
        .overlay(Circle().strokeBorder(Theme.hairline))
        .task(id: artist.name) {
            photo = await ArtistPhotoLoader.image(for: artist.name, size: size)
        }
    }

    private var initials: String {
        let words = artist.name.split(separator: " ").prefix(2)
        return words.compactMap(\.first).map(String.init).joined().uppercased()
    }
}

/// A playlist shows its music: the covers of its first four albums in a 2×2
/// mosaic, as streaming apps do; one cover if it spans fewer albums; a sober
/// tile with its symbol when it has none.
struct PlaylistTile: View {
    let playlist: Playlist
    var cornerRadius: CGFloat = 6
    @Environment(CatalogStore.self) private var catalog

    var body: some View {
        let albums = catalog.mosaic(for: playlist)
        Color.clear
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                if albums.count >= 4 {
                    Grid(horizontalSpacing: 1, verticalSpacing: 1) {
                        GridRow { cover(albums[0]); cover(albums[1]) }
                        GridRow { cover(albums[2]); cover(albums[3]) }
                    }
                } else if let first = albums.first {
                    cover(first)
                } else {
                    ZStack {
                        Theme.tile
                        Image(systemName: icon)
                            .font(.system(size: 28, weight: .semibold))
                            .foregroundStyle(Theme.ember)
                    }
                }
            }
            .background(Theme.surface)
            .clipShape(RoundedRectangle(cornerRadius: cornerRadius, style: .continuous))
            .task(id: playlist.id) { await catalog.loadMosaic(for: playlist) }
    }

    private func cover(_ album: Album) -> some View {
        CoverArt(url: catalog.coverURL(for: album), albumID: album.id, seed: album.name, cornerRadius: 0, size: .row)
    }

    var icon: String {
        switch Playlist.Automatic(rawValue: playlist.id) {
        case .newlyAdded: return "sparkles"
        case .mostPlayed: return "flame.fill"
        case .leastPlayed: return "leaf.fill"
        case .recentlyPlayed: return "clock.arrow.circlepath"
        case nil: return "music.note.list"
        }
    }
}

struct PlaylistCard: View {
    let playlist: Playlist
    var size: CGFloat = 148

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            PlaylistTile(playlist: playlist)
                .frame(width: size, height: size)
                .shadow(color: .black.opacity(0.35), radius: 8, y: 4)
            Text(PlaylistNames.display(playlist))
                .font(.system(size: 13, weight: .semibold))
                .foregroundStyle(Theme.text)
                .lineLimit(1)
            Text("lib.trackCount \(playlist.trackCount)")
                .font(.system(size: 12))
                .foregroundStyle(Theme.secondaryText)
        }
        .frame(width: size, alignment: .leading)
    }
}

enum PlaylistNames {
    /// The automatic lists in the phone's language rather than the player's.
    static func display(_ p: Playlist) -> String {
        switch Playlist.Automatic(rawValue: p.id) {
        case .newlyAdded: return String(localized: "auto.newlyAdded")
        case .mostPlayed: return String(localized: "auto.mostPlayed")
        case .leastPlayed: return String(localized: "auto.leastPlayed")
        case .recentlyPlayed: return String(localized: "auto.recentlyPlayed")
        case nil: return p.name
        }
    }
}

struct OptionalTransitionSource: ViewModifier {
    let id: String
    let namespace: Namespace.ID?

    func body(content: Content) -> some View {
        if let namespace {
            content.matchedTransitionSource(id: id, in: namespace)
        } else {
            content
        }
    }
}

/// One track in a list: number or equaliser, title, artist, badge, duration.
struct TrackRow: View {
    let track: Track
    var index: Int?
    var showArtwork = false
    var showArtist = true
    @Environment(PlayerStore.self) private var player
    @Environment(CatalogStore.self) private var catalog

    var body: some View {
        let isCurrent = player.currentTrackID == track.id
        HStack(spacing: 12) {
            if showArtwork {
                CoverArt(url: catalog.coverURL(for: track), albumID: track.albumID, seed: track.albumName, cornerRadius: 4, size: .row)
                    .frame(width: 46, height: 46)
                    .overlay {
                        if isCurrent {
                            RoundedRectangle(cornerRadius: 4).fill(.black.opacity(0.45))
                            EqualizerBars(playing: player.isPlaying)
                        }
                    }
            } else if let index {
                ZStack {
                    if isCurrent {
                        EqualizerBars(playing: player.isPlaying)
                    } else {
                        Text("\(index)")
                            .font(.system(size: 14, weight: .medium).monospacedDigit())
                            .foregroundStyle(Theme.secondaryText)
                    }
                }
                .frame(width: 26)
            }
            VStack(alignment: .leading, spacing: 3) {
                Text(track.name)
                    .font(.system(size: 15, weight: .medium))
                    .foregroundStyle(isCurrent ? Theme.ember : Theme.text)
                    .lineLimit(1)
                HStack(spacing: 6) {
                    if track.favorite == .favorite {
                        Image(systemName: "heart.fill").font(.system(size: 9)).foregroundStyle(Theme.ember)
                    }
                    FormatBadge(format: track.format, compact: true)
                    if showArtist {
                        Text(track.artistName)
                            .font(.system(size: 13))
                            .foregroundStyle(Theme.secondaryText)
                            .lineLimit(1)
                    }
                }
            }
            Spacer(minLength: 8)
            Text(Format.duration(Double(track.durationSec)))
                .font(.system(size: 12).monospacedDigit())
                .foregroundStyle(Theme.tertiaryText)
        }
        .padding(.vertical, 6)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(isCurrent ? [.isSelected, .isButton] : .isButton)
    }
}

/// Track actions, shared by every list.
struct TrackMenu: ViewModifier {
    let track: Track
    var onAddToPlaylist: (Track) -> Void
    @Environment(PlayerStore.self) private var player
    @Environment(AppModel.self) private var model

    func body(content: Content) -> some View {
        content.contextMenu {
            Button { player.play(track) } label: { Label("common.play", systemImage: "play.fill") }
            Button { onAddToPlaylist(track) } label: { Label("lib.addToPlaylist", systemImage: "text.badge.plus") }
            if track.favorite == .favorite {
                Button { player.setFavorite(.normal, trackID: track.id); refresh() } label: { Label("np.unfavorite", systemImage: "heart.slash") }
            } else {
                Button { player.setFavorite(.favorite, trackID: track.id); refresh() } label: { Label("np.favorite", systemImage: "heart") }
            }
            if let album = track.albumStub {
                Button { model.open(.album(model.catalog.album(id: album.id) ?? album)) } label: {
                    Label("np.goToAlbum", systemImage: "square.stack")
                }
            }
        }
    }

    private func refresh() {
        Task {
            try? await Task.sleep(for: .seconds(1))
            await model.catalog.reloadFavorites()
        }
    }
}

extension View {
    func trackMenu(_ track: Track, onAddToPlaylist: @escaping (Track) -> Void) -> some View {
        modifier(TrackMenu(track: track, onAddToPlaylist: onAddToPlaylist))
    }
}

/// "Reading your library…" — the honest note for the slow first listing.
struct SlowListingNote: View {
    @Environment(CatalogStore.self) private var catalog

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            ProgressView().tint(Theme.ember)
            VStack(alignment: .leading, spacing: 4) {
                Text(catalog.progressNote ?? String(localized: "catalog.reading"))
                    .font(.system(size: 14, weight: .semibold))
                Text("catalog.slowNote")
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
        .padding(14)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
    }
}

struct SkeletonShelf: View {
    var circles = false

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 14) {
                ForEach(0..<5, id: \.self) { _ in
                    VStack(alignment: .leading, spacing: 8) {
                        Group {
                            if circles { Circle().fill(Theme.elevated) } else { RoundedRectangle(cornerRadius: 6).fill(Theme.elevated) }
                        }
                        .frame(width: circles ? 120 : 148, height: circles ? 120 : 148)
                        RoundedRectangle(cornerRadius: 3).fill(Theme.elevated).frame(width: 110, height: 10)
                        RoundedRectangle(cornerRadius: 3).fill(Theme.elevated).frame(width: 70, height: 8)
                    }
                    .shimmer()
                }
            }
            .padding(.horizontal, 16)
        }
        .disabled(true)
        .accessibilityHidden(true)
    }
}

/// Placeholder rows while a list is read: the shape of what is coming.
struct SkeletonRows: View {
    var count = 6
    var artwork = false

    var body: some View {
        VStack(spacing: 10) {
            ForEach(0..<count, id: \.self) { i in
                HStack(spacing: 12) {
                    if artwork {
                        RoundedRectangle(cornerRadius: 4).fill(Theme.elevated).frame(width: 46, height: 46)
                    } else {
                        RoundedRectangle(cornerRadius: 3).fill(Theme.elevated).frame(width: 18, height: 12)
                    }
                    VStack(alignment: .leading, spacing: 6) {
                        RoundedRectangle(cornerRadius: 3).fill(Theme.elevated).frame(width: CGFloat(140 + (i * 37) % 90), height: 12)
                        RoundedRectangle(cornerRadius: 3).fill(Theme.elevated).frame(width: CGFloat(80 + (i * 23) % 50), height: 9)
                    }
                    Spacer()
                    RoundedRectangle(cornerRadius: 3).fill(Theme.elevated).frame(width: 30, height: 9)
                }
                .padding(.vertical, 4)
                .shimmer()
            }
        }
        .accessibilityHidden(true)
    }
}

struct SkeletonGrid: View {
    var body: some View {
        LazyVGrid(columns: [GridItem(.flexible(), spacing: 14), GridItem(.flexible(), spacing: 14)], spacing: 18) {
            ForEach(0..<4, id: \.self) { _ in
                VStack(alignment: .leading, spacing: 8) {
                    RoundedRectangle(cornerRadius: 6).fill(Theme.elevated).aspectRatio(1, contentMode: .fit)
                    RoundedRectangle(cornerRadius: 3).fill(Theme.elevated).frame(width: 110, height: 11)
                }
                .shimmer()
            }
        }
        .accessibilityHidden(true)
    }
}


/// The artist base's photos as images, decoded once and kept in memory.
@MainActor
enum ArtistPhotoLoader {
    private static var images: [String: UIImage] = [:]

    static func image(for name: String, size: Int) async -> UIImage? {
        let key = "\(size > 128 ? 512 : 128)|\(name)"
        if let hit = images[key] { return hit }
        guard let data = await ArtistBase.shared.photo(for: name, size: size),
              let image = UIImage(data: data) else { return nil }
        if images.count > 400 { images.removeAll(keepingCapacity: true) }
        images[key] = image
        return image
    }
}
