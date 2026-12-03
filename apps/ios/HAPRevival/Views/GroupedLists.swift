import HAPKit
import SwiftUI

/// How lists of tracks are shown (Settings › Display › Lists). The owner listens by album.
enum ListDisplay: String, CaseIterable, Identifiable {
    case byAlbum, byAlbumWithTracks, byTrack

    var id: String { rawValue }

    var title: LocalizedStringKey {
        switch self {
        case .byAlbum: return "display.byAlbum"
        case .byAlbumWithTracks: return "display.byAlbumWithTracks"
        case .byTrack: return "display.byTrack"
        }
    }

    static let key = "list.display"

    static var current: ListDisplay {
        UserDefaults.standard.string(forKey: key).flatMap(ListDisplay.init(rawValue:)) ?? .byAlbum
    }

    /// What a list shows: the global choice, or the list's own Albums / Tracks override.
    static func resolved(byAlbum: Bool) -> ListDisplay {
        guard byAlbum else { return .byTrack }
        return current == .byTrack ? .byAlbum : current
    }
}

/// The global choice, in Settings.
struct ListDisplayPicker: View {
    @AppStorage(ListDisplay.key) private var display: ListDisplay = .byAlbum

    var body: some View {
        Picker(selection: $display) {
            ForEach(ListDisplay.allCases) { Text($0.title).tag($0) }
        } label: {
            Label("display.lists", systemImage: "list.bullet.below.rectangle")
        }
    }
}

/// A list of tracks inside a `List`, shown by album, by album with its tracks
/// (collapsible), or as a flat track list.
struct GroupedTrackRows: View {
    let tracks: [Track]
    let display: ListDisplay
    var play: (Track) -> Void
    var addToPlaylist: (Track) -> Void
    @Environment(CatalogStore.self) private var catalog

    var body: some View {
        switch display {
        case .byTrack:
            ForEach(tracks) { track in trackRow(track, artwork: true) }
        case .byAlbum:
            ForEach(catalog.albumGroups(tracks)) { group in
                AlbumGroupRow(group: group).listRowBackground(Color.clear)
                    .listRowInsets(EdgeInsets(top: 0, leading: 16, bottom: 0, trailing: 16))
            }
        case .byAlbumWithTracks:
            ForEach(catalog.albumGroups(tracks)) { group in
                AlbumSection(group: group, play: play, addToPlaylist: addToPlaylist)
                    .listRowBackground(Color.clear)
                    .listRowInsets(EdgeInsets(top: 0, leading: 16, bottom: 0, trailing: 16))
            }
        }
    }

    private func trackRow(_ track: Track, artwork: Bool) -> some View {
        Button { play(track) } label: { TrackRow(track: track, showArtwork: artwork) }
            .buttonStyle(.plain)
            .trackMenu(track, onAddToPlaylist: addToPlaylist)
            .listRowBackground(Color.clear)
            .listRowInsets(EdgeInsets(top: 0, leading: 16, bottom: 0, trailing: 16))
    }
}

/// An album with its matching tracks underneath, folded away with a tap.
struct AlbumSection: View {
    let group: CatalogStore.AlbumGroup
    var play: (Track) -> Void
    var addToPlaylist: (Track) -> Void
    @State private var open = true

    var body: some View {
        DisclosureGroup(isExpanded: $open) {
            ForEach(group.tracks) { track in
                Button { play(track) } label: { TrackRow(track: track, index: track.trackNumber > 0 ? track.trackNumber : nil) }
                    .buttonStyle(.plain)
                    .trackMenu(track, onAddToPlaylist: addToPlaylist)
            }
        } label: {
            AlbumGroupRow(group: group)
        }
        .tint(Theme.secondaryText)
    }
}
