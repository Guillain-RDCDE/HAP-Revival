import HAPKit
import SwiftUI

// MARK: - Album

struct AlbumDetailView: View {
    let album: Album
    /// A track to scroll to and mark (opened from Now Playing).
    var highlight: Int?
    @Environment(AppModel.self) private var model
    @Environment(CatalogStore.self) private var catalog
    @Environment(PlayerStore.self) private var player
    @State private var tracks: [Track] = []
    @State private var error: UserFacingError?
    @State private var loading = true
    @State private var tint: Color = Theme.elevated
    @State private var addTarget: AddTarget?

    private var resolved: Album {
        var a = catalog.album(id: album.id) ?? album
        if a.name.isEmpty, let t = tracks.first { a.name = t.albumName; a.artistName = t.artistName }
        if a.imageURL == nil { a.imageURL = tracks.first?.albumImageURL }
        return a
    }

    var body: some View {
        let album = resolved
        ScrollViewReader { proxy in
        ScrollView {
            VStack(spacing: 0) {
                VStack(spacing: 14) {
                    CoverArt(url: catalog.coverURL(for: album), albumID: album.id, seed: album.name, cornerRadius: 8, size: .large, priority: .interactive)
                        .frame(width: 240, height: 240)
                        .shadow(color: .black.opacity(0.5), radius: 24, y: 14)
                        .padding(.top, 12)
                    VStack(spacing: 6) {
                        Text(album.name)
                            .font(.system(size: 24, weight: .bold))
                            .multilineTextAlignment(.center)
                        if !album.artistName.isEmpty {
                            Button {
                                if let artist = artistForAlbum(album) { model.open(.artist(artist)) }
                            } label: {
                                Text(album.artistName)
                                    .font(.system(size: 15, weight: .semibold))
                                    .foregroundStyle(Theme.secondaryText)
                            }
                            .buttonStyle(.plain)
                        }
                        Text(metaLine(album))
                            .font(.system(size: 12))
                            .foregroundStyle(Theme.secondaryText)
                    }
                    .padding(.horizontal, 24)
                    actionRow
                        .padding(.horizontal, 20)
                }
                .frame(maxWidth: .infinity)
                .padding(.bottom, 12)
                .background(alignment: .top) {
                    LinearGradient(colors: [tint.opacity(0.75), tint.opacity(0.25), Theme.background], startPoint: .top, endPoint: .bottom)
                        .frame(height: 520)
                        .offset(y: -200)
                }

                trackList
                    .padding(.horizontal, 16)
                if !tracks.isEmpty {
                    Text(footer)
                        .font(.system(size: 12))
                        .foregroundStyle(Theme.tertiaryText)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(16)
                }
            }
        }
        .background(Theme.background)
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(.hidden, for: .navigationBar)
        .task(id: album.id) {
            await load()
            if let highlight {
                try? await Task.sleep(for: .milliseconds(150))
                withAnimation { proxy.scrollTo(highlight, anchor: .center) }
            }
        }
        }
        .task(id: catalog.coverURL(for: album)) {
            if let url = catalog.coverURL(for: album), let c = await ArtworkStore.shared.dominantColour(for: url) {
                withAnimation(.easeInOut(duration: 0.6)) { tint = c }
            }
        }
        .sheet(item: $addTarget) { target in
            AddToPlaylistSheet(trackIDs: target.ids, title: target.title)
                .presentationDetents([.medium, .large])
        }
    }

    private var actionRow: some View {
        HStack(spacing: 18) {
            Button {
                addTarget = AddTarget(ids: tracks.map(\.id), title: resolved.name)
            } label: {
                Image(systemName: "text.badge.plus").font(.system(size: 22))
            }
            .accessibilityLabel(Text("lib.addAlbumToPlaylist"))
            .disabled(tracks.isEmpty)
            Spacer()
            if !playable.isEmpty {
                Button {
                    if isPlayingThisAlbum { player.togglePlayPause() } else { playAlbum(from: 0) }
                } label: {
                    Image(systemName: isPlayingThisAlbum ? "pause.fill" : "play.fill")
                        .font(.system(size: 24, weight: .bold))
                        .foregroundStyle(Theme.onAccent)
                        .frame(width: 58, height: 58)
                        .background(Theme.accentGradient, in: Circle())
                        .shadow(color: Theme.ember.opacity(0.4), radius: 12, y: 4)
                }
                .buttonStyle(PressScaleStyle())
                .accessibilityLabel(Text(isPlayingThisAlbum ? "np.pause" : "list.playAll"))
            }
        }
        .foregroundStyle(Theme.text)
    }

    /// The album as the queue holds it: disc and track order, files the
    /// player cannot play left out.
    private var playable: [Track] { tracks.filter(\.isPlayable) }

    /// The whole album as the player's queue, from `index` in `playable`.
    private func playAlbum(from index: Int) {
        Task {
            do { try await player.play(list: playable, from: index) } catch {
                model.showToast(String(localized: "list.playFailed"))
            }
        }
    }

    private func play(_ track: Track) {
        if let i = playable.firstIndex(where: { $0.id == track.id }) { playAlbum(from: i) } else { player.play(track) }
    }

    private var isPlayingThisAlbum: Bool {
        guard let id = player.currentTrackID else { return false }
        return player.isPlaying && tracks.contains { $0.id == id }
    }

    @ViewBuilder
    private var trackList: some View {
        if loading && tracks.isEmpty {
            SkeletonRows(count: max(4, min(12, resolved.trackCount)))
        } else if let error, tracks.isEmpty {
            ErrorBox(error: error) { Task { await load() } }
        } else {
            LazyVStack(spacing: 2) {
                ForEach(Array(tracks.enumerated()), id: \.element.id) { i, track in
                    Button { play(track) } label: {
                        TrackRow(track: track, index: track.trackNumber > 0 ? track.trackNumber : i + 1, showArtist: track.artistName != resolved.artistName && !resolved.artistName.isEmpty)
                    }
                    .buttonStyle(.plain)
                    .trackMenu(track) { addTarget = AddTarget(ids: [$0.id], title: $0.name) }
                    .padding(.horizontal, highlight == track.id ? 6 : 0)
                    .background(highlight == track.id ? Theme.ember.opacity(0.14) : .clear,
                                in: RoundedRectangle(cornerRadius: 8, style: .continuous))
                    .id(track.id)
                }
            }
        }
    }

    private func artistForAlbum(_ album: Album) -> Artist? {
        if let id = tracks.first?.artistID {
            return catalog.artists.first { $0.id == id } ?? Artist(id: id, name: tracks.first?.artistName ?? album.artistName)
        }
        return catalog.artists.first { $0.name == album.artistName }
    }

    private func metaLine(_ album: Album) -> String {
        var parts: [String] = []
        if !album.year.isEmpty && album.year != "0" { parts.append(album.year) }
        let count = tracks.isEmpty ? album.trackCount : tracks.count
        if count > 0 { parts.append(String(localized: "lib.trackCount \(count)")) }
        if let badge = tracks.first?.format.badge, !badge.isEmpty { parts.append(badge) }
        return parts.joined(separator: " · ")
    }

    private var footer: String {
        let total = tracks.reduce(0) { $0 + $1.durationSec }
        return Format.longDuration(total)
    }

    private func load() async {
        loading = true
        let opened = Perf.elapsedMS
        Perf.mark("album.open \(album.id)")
        do {
            tracks = try await catalog.albumTracks(album.id)
            Perf.mark("album.tracks \(album.id) n=\(tracks.count) after \(Perf.elapsedMS - opened) ms")
            error = nil
        } catch {
            self.error = UserFacingError(error)
        }
        loading = false
    }
}

struct AddTarget: Identifiable {
    let ids: [Int]
    let title: String
    var id: String { ids.map(String.init).joined(separator: ",") }
}

// MARK: - Artist

struct ArtistDetailView: View {
    let artist: Artist
    @Environment(CatalogStore.self) private var catalog
    @Environment(PlayerStore.self) private var player
    @State private var tracks: [Track] = []
    @State private var byAlbum = ListModePicker.load("artist")
    @State private var addTarget: AddTarget?
    @State private var albums: [Album] = []
    @State private var error: UserFacingError?
    @State private var loading = true
    @State private var photo: UIImage?
    @State private var credit: ArtistBase.Entry?
    @Environment(\.openURL) private var openURL

    var body: some View {
        ScrollView {
            VStack(spacing: 0) {
                ZStack(alignment: .bottomLeading) {
                    GeometryReader { geo in
                        if let photo {
                            // The artist's portrait, from the artist base: sharp, full width.
                            Image(uiImage: photo)
                                .resizable()
                                .scaledToFill()
                                .frame(width: geo.size.width, height: geo.size.height, alignment: .top)
                                .clipped()
                        } else if let album = catalog.artistCoverAlbum(artist) ?? albums.first {
                            // Square art, wider than tall: fill the width and crop.
                            CoverArt(url: catalog.coverURL(for: album), albumID: album.id, seed: artist.name, cornerRadius: 0, size: .large, priority: .interactive)
                                .frame(width: geo.size.width, height: geo.size.width)
                                .blur(radius: 2)
                                .frame(width: geo.size.width, height: geo.size.height)
                        } else {
                            Theme.gradient(for: artist.name)
                        }
                    }
                    .frame(height: 300)
                    .clipped()
                    LinearGradient(colors: [.clear, Theme.background.opacity(0.6), Theme.background], startPoint: .top, endPoint: .bottom)
                    VStack(alignment: .leading, spacing: 6) {
                        Text(artist.name)
                            .font(.system(size: 34, weight: .heavy))
                            .lineLimit(2)
                            .minimumScaleFactor(0.6)
                        if artist.trackCount > 0 {
                            Text("lib.trackCount \(artist.trackCount)")
                                .font(.system(size: 13))
                                .foregroundStyle(Theme.secondaryText)
                        }
                    }
                    .padding(16)
                }
                .frame(height: 300)

                VStack(alignment: .leading, spacing: 12) {
                    if !tracks.isEmpty {
                        ListModePicker(listKey: "artist", byAlbum: $byAlbum)
                    }
                    if loading && albums.isEmpty {
                        SkeletonGrid()
                    } else if let error, albums.isEmpty {
                        ErrorBox(error: error) { Task { await load() } }
                    } else if tracks.isEmpty || ListDisplay.resolved(byAlbum: byAlbum) == .byAlbum {
                        Text("artist.albums").shelfTitle()
                        AlbumGrid(albums: albums)
                    } else {
                        LazyVStack(alignment: .leading, spacing: 4) {
                            GroupedTrackRows(tracks: tracks, display: ListDisplay.resolved(byAlbum: byAlbum), play: playTrack) {
                                addTarget = AddTarget(ids: [$0.id], title: $0.name)
                            }
                        }
                    }
                    if let credit {
                        Button {
                            if let page = credit.page { openURL(page) }
                        } label: {
                            Text("artist.photoCredit \(credit.author) \(credit.license)")
                                .font(.system(size: 11))
                                .foregroundStyle(Theme.secondaryText)
                                .multilineTextAlignment(.leading)
                        }
                        .buttonStyle(.plain)
                        .padding(.top, 20)
                    }
                }
                .padding(16)
            }
        }
        .task(id: artist.name) {
            photo = await ArtistPhotoLoader.image(for: artist.name, size: 512)
            credit = photo == nil ? nil : await ArtistBase.shared.entry(for: artist.name)
        }
        .ignoresSafeArea(edges: .top)
        .background(Theme.background)
        .navigationBarTitleDisplayMode(.inline)
        .toolbarBackground(.hidden, for: .navigationBar)
        .task(id: artist.id) { await load() }
        .sheet(item: $addTarget) { target in
            AddToPlaylistSheet(trackIDs: target.ids, title: target.title)
                .presentationDetents([.medium, .large])
        }
    }

    /// All of the artist's songs as the queue, from the one tapped.
    private func playTrack(_ track: Track) {
        let list = tracks.filter(\.isPlayable)
        guard let i = list.firstIndex(where: { $0.id == track.id }) else { player.play(track); return }
        Task { try? await player.play(list: list, from: i) }
    }

    private func load() async {
        loading = true
        tracks = await catalog.artistTracks(artist)
        do {
            albums = try await catalog.artistAlbums(artist.id)
            error = nil
        } catch {
            self.error = UserFacingError(error)
        }
        loading = false
    }
}

struct AlbumGrid: View {
    let albums: [Album]
    @Namespace private var zoom

    var body: some View {
        LazyVGrid(columns: [GridItem(.flexible(), spacing: 14), GridItem(.flexible(), spacing: 14)], alignment: .leading, spacing: 18) {
            ForEach(Array(albums.enumerated()), id: \.element.id) { i, album in
                NavigationLink(value: Route.album(album)) {
                    GridAlbumCell(album: album)
                }
                .buttonStyle(.plain)
                .onAppear { prefetchAhead(from: i) }
            }
        }
    }
}

extension AlbumGrid {
    /// The covers of the next screenful (about a dozen cells), at the lowest priority.
    func prefetchAhead(from index: Int) {
        guard index % 6 == 0 else { return }
        let next = albums.dropFirst(index + 8).prefix(12)
        let urls = next.compactMap { $0.imageURL }
        ArtworkStore.shared.prefetch(urls.map { ArtworkStore.shared.connection?.localize($0) ?? $0 })
    }
}

struct GridAlbumCell: View {
    let album: Album
    @Environment(CatalogStore.self) private var catalog

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            CoverArt(url: catalog.coverURL(for: album), albumID: album.id, seed: album.name, cornerRadius: 6, size: .grid)
                .shadow(color: .black.opacity(0.3), radius: 6, y: 3)
            Text(album.name)
                .font(.system(size: 14, weight: .semibold))
                .foregroundStyle(Theme.text)
                .lineLimit(1)
            Text([album.artistName, album.year].filter { !$0.isEmpty && $0 != "0" }.joined(separator: " · "))
                .font(.system(size: 12))
                .foregroundStyle(Theme.secondaryText)
                .lineLimit(1)
        }
    }
}

// MARK: - Playlist

struct PlaylistDetailView: View {
    let playlist: Playlist
    @Environment(AppModel.self) private var model
    @Environment(CatalogStore.self) private var catalog
    @Environment(PlayerStore.self) private var player
    @Environment(\.dismiss) private var dismiss
    @State private var tracks: [Track] = []
    @State private var error: UserFacingError?
    @State private var loading = true
    @State private var confirmDelete = false
    @State private var addTarget: AddTarget?
    /// An edit the player is still answering (20–30 s on a real one).
    @State private var saving = false
    @State private var editMessage: String?
    @State private var editMode: EditMode = LaunchOptions.editing ? .active : .inactive
    @State private var byAlbum = true

    /// User playlists only: the player's automatic ones cannot be edited.
    private var editable: Bool { !playlist.isAutomatic && playlist.id >= 1 }
    private var deleteAction: ((IndexSet) -> Void)? {
        guard editable else { return nil }
        return { remove($0) }
    }
    private var moveAction: ((IndexSet, Int) -> Void)? {
        guard editable else { return nil }
        return { move($0, $1) }
    }

    var body: some View {
        List {
            VStack(spacing: 14) {
                PlaylistTile(playlist: playlist, cornerRadius: 8)
                    .frame(width: 200, height: 200)
                    .shadow(color: .black.opacity(0.5), radius: 20, y: 12)
                Text(PlaylistNames.display(playlist))
                    .font(.system(size: 24, weight: .bold))
                    .multilineTextAlignment(.center)
                Text(subtitle)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.secondaryText)
                if !tracks.isEmpty {
                    Button { playList(from: 0) } label: {
                        Label("list.playAll", systemImage: "play.fill")
                            .font(.system(size: 16, weight: .bold))
                            .foregroundStyle(Theme.onAccent)
                            .padding(.horizontal, 28).padding(.vertical, 12)
                            .background(Theme.accentGradient, in: Capsule())
                    }
                    .buttonStyle(PressScaleStyle())
                }
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 8)
            .listRowBackground(Color.clear)
            .listRowSeparator(.hidden)

            if saving || editMessage != nil {
                editStatus
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
            }

            if loading && tracks.isEmpty {
                SkeletonRows(count: max(4, min(10, playlist.trackCount)), artwork: true).listRowBackground(Color.clear)
            } else if let error, tracks.isEmpty {
                ErrorBox(error: error) { Task { await load() } }.listRowBackground(Color.clear)
            } else if tracks.isEmpty {
                Text("playlist.empty")
                    .font(.system(size: 14))
                    .foregroundStyle(Theme.secondaryText)
                    .frame(maxWidth: .infinity)
                    .listRowBackground(Color.clear)
            }
            // The player's automatic lists read best by album; the owner's own
            // playlists are ordered lists and stay tracks.
            if playlist.isAutomatic && !tracks.isEmpty {
                ListModePicker(listKey: "playlist\(playlist.id)", byAlbum: $byAlbum)
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
            }
            if playlist.isAutomatic && byAlbum {
                GroupedTrackRows(tracks: tracks, display: ListDisplay.resolved(byAlbum: true), play: play) {
                    addTarget = AddTarget(ids: [$0.id], title: $0.name)
                }
            } else {
                ForEach(tracks) { track in
                    Button { play(track) } label: { TrackRow(track: track, showArtwork: true) }
                        .buttonStyle(.plain)
                        .trackMenu(track) { addTarget = AddTarget(ids: [$0.id], title: $0.name) }
                        .listRowBackground(Color.clear)
                        .listRowInsets(EdgeInsets(top: 0, leading: 16, bottom: 0, trailing: 16))
                        .deleteDisabled(!editable || saving)
                        .moveDisabled(!editable || saving)
                }
                .onDelete(perform: deleteAction)
                .onMove(perform: moveAction)
            }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(alignment: .top) {
            Theme.gradient(for: playlist.name + String(playlist.id)).opacity(0.45)
                .frame(height: 380)
                .mask(LinearGradient(colors: [.black, .clear], startPoint: .top, endPoint: .bottom))
                .ignoresSafeArea()
        }
        .background(Theme.background)
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { if !saving { await load() } }
        .toolbar {
            if editable {
                if !tracks.isEmpty {
                    ToolbarItem(placement: .topBarTrailing) { EditButton().disabled(saving) }
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Button(role: .destructive) { confirmDelete = true } label: {
                            Label("playlist.delete", systemImage: "trash")
                        }
                    } label: { Image(systemName: "ellipsis.circle") }
                    .disabled(saving)
                }
            }
        }
        .environment(\.editMode, $editMode)
        .confirmationDialog("playlist.delete.confirm \(playlist.name)", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("playlist.delete", role: .destructive) {
                Task {
                    do {
                        try await catalog.delete(playlist)
                        Haptics.success()
                        model.showToast(String(localized: "playlist.deleted"))
                        dismiss()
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
        .task(id: playlist.id) {
            byAlbum = ListModePicker.load("playlist\(playlist.id)")
            await load()
        }
    }

    @ViewBuilder
    private var editStatus: some View {
        HStack(alignment: .top, spacing: 10) {
            if saving {
                ProgressView().tint(Theme.ember)
                Text("playlist.saving")
            } else if let editMessage {
                Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(Theme.amber)
                Text(editMessage)
                Spacer(minLength: 0)
                Button { self.editMessage = nil } label: { Image(systemName: "xmark") }
                    .buttonStyle(.plain)
                    .accessibilityLabel(Text("common.close"))
            }
        }
        .font(.system(size: 13))
        .foregroundStyle(Theme.text)
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Theme.elevated, in: RoundedRectangle(cornerRadius: 10, style: .continuous))
        .accessibilityElement(children: .combine)
    }

    private var subtitle: String {
        let count = tracks.isEmpty ? playlist.trackCount : tracks.count
        var parts = [String(localized: "lib.trackCount \(count)")]
        if playlist.isAutomatic { parts.append(String(localized: "playlist.automatic")) }
        let total = tracks.reduce(0) { $0 + $1.durationSec }
        if total > 0 { parts.append(Format.longDuration(total)) }
        return parts.joined(separator: " · ")
    }

    // MARK: Playing

    /// The whole playlist as the player's queue, from `index`.
    private func playList(from index: Int) {
        let list = tracks
        Task {
            do { try await player.play(list: list, from: index) } catch {
                model.showToast(String(localized: "list.playFailed"))
            }
        }
    }

    private func play(_ track: Track) {
        if let i = tracks.firstIndex(where: { $0.id == track.id }) { playList(from: i) }
    }

    // MARK: Editing (optimistic, rolled back if the player says no)

    private func remove(_ offsets: IndexSet) {
        guard !saving, offsets.count == 1, let position = offsets.first, tracks.indices.contains(position) else { return }
        let before = tracks
        let trackID = tracks[position].id
        withAnimation { _ = tracks.remove(at: position) }
        save(rollback: before) {
            try await catalog.removeTrack(trackID, at: position, from: playlist)
        }
    }

    private func move(_ offsets: IndexSet, _ destination: Int) {
        guard !saving, offsets.count == 1, let from = offsets.first, tracks.indices.contains(from) else { return }
        let to = CatalogStore.playerPosition(movingFrom: from, toOffset: destination)
        guard to != from else { return }
        let before = tracks
        let trackID = tracks[from].id
        tracks.move(fromOffsets: offsets, toOffset: destination)
        save(rollback: before) {
            try await catalog.moveTrack(trackID, from: from, to: to, in: playlist)
        }
    }

    private func save(rollback before: [Track], _ edit: @escaping @MainActor () async throws -> Void) {
        saving = true
        editMessage = nil
        Task {
            do {
                try await edit()
                Haptics.success()
            } catch {
                Haptics.error()
                withAnimation { tracks = before }
                switch error {
                case PlaylistEditError.staleVersion, PlaylistEditError.changed:
                    // The player's list is the truth: show it, ask to try again.
                    editMessage = String(localized: "playlist.changed")
                    saving = false
                    await load()
                    return
                default:
                    _ = UserFacingError(error)  // the detail goes to the log
                    editMessage = String(localized: "playlist.editFailed")
                }
            }
            saving = false
        }
    }

    private func load() async {
        loading = true
        if tracks.isEmpty, let cached = catalog.cachedPlaylistTracks(playlist.id) { tracks = cached }
        do {
            tracks = try await catalog.playlistTracks(playlist.id)
            error = nil
        } catch {
            self.error = UserFacingError(error)
        }
        loading = false
    }
}

// MARK: - Favourites

struct FavoritesView: View {
    @Environment(CatalogStore.self) private var catalog
    @Environment(PlayerStore.self) private var player
    @State private var addTarget: AddTarget?
    @State private var byAlbum = ListModePicker.load("favorites")

    var body: some View {
        List {
            HStack(spacing: 16) {
                ZStack {
                    Theme.accentGradient
                    Image(systemName: "heart.fill").font(.system(size: 34, weight: .bold)).foregroundStyle(Theme.text)
                }
                .frame(width: 96, height: 96)
                .clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))
                VStack(alignment: .leading, spacing: 6) {
                    Text("home.favorites").font(.system(size: 24, weight: .bold))
                    Text("lib.trackCount \(catalog.favorites.count)")
                        .font(.system(size: 13)).foregroundStyle(Theme.secondaryText)
                }
            }
            .listRowBackground(Color.clear)
            .listRowSeparator(.hidden)
            .padding(.vertical, 8)

            if catalog.favoritesPhase.isLoading && catalog.favorites.isEmpty {
                SkeletonRows(count: 6, artwork: true).listRowBackground(Color.clear)
            }
            if !catalog.favorites.isEmpty {
                ListModePicker(listKey: "favorites", byAlbum: $byAlbum)
                    .listRowBackground(Color.clear)
                    .listRowSeparator(.hidden)
            }
            GroupedTrackRows(tracks: catalog.favorites, display: ListDisplay.resolved(byAlbum: byAlbum),
                             play: { player.play($0) }) { addTarget = AddTarget(ids: [$0.id], title: $0.name) }
        }
        .listStyle(.plain)
        .scrollContentBackground(.hidden)
        .background(Theme.background)
        .navigationBarTitleDisplayMode(.inline)
        .refreshable { await catalog.reloadFavorites() }
        .sheet(item: $addTarget) { target in
            AddToPlaylistSheet(trackIDs: target.ids, title: target.title)
                .presentationDetents([.medium, .large])
        }
    }
}

struct ErrorBox: View {
    let error: UserFacingError
    var retry: () -> Void

    var body: some View {
        VStack(spacing: 10) {
            Image(systemName: "exclamationmark.triangle").font(.title2).foregroundStyle(Theme.amber)
            Text("error.couldNotRead").font(.system(size: 15, weight: .semibold))
            Text(error.message).font(.system(size: 13)).foregroundStyle(Theme.secondaryText).multilineTextAlignment(.center)
            Button("conn.retry", action: retry).buttonStyle(.bordered)
            ErrorDetails(detail: error.detail)
        }
        .frame(maxWidth: .infinity)
        .padding(24)
    }
}

/// The technical side of an error, folded away under "Details".
struct ErrorDetails: View {
    let detail: String
    @State private var open = false

    var body: some View {
        DisclosureGroup(isExpanded: $open) {
            Text(detail)
                .font(.system(size: 11).monospaced())
                .foregroundStyle(Theme.tertiaryText)
                .textSelection(.enabled)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.top, 4)
        } label: {
            Text("error.details").font(.system(size: 12, weight: .semibold)).foregroundStyle(Theme.tertiaryText)
        }
        .tint(Theme.tertiaryText)
    }
}

// MARK: - Add to playlist

struct AddToPlaylistSheet: View {
    let trackIDs: [Int]
    let title: String
    @Environment(AppModel.self) private var model
    @Environment(CatalogStore.self) private var catalog
    @Environment(\.dismiss) private var dismiss
    @State private var newName = ""
    @State private var working = false
    @State private var done = 0
    @State private var errorText: String?

    var body: some View {
        NavigationStack {
            List {
                Section {
                    HStack {
                        TextField("playlist.newName", text: $newName)
                            .submitLabel(.done)
                            .onSubmit(create)
                        Button("playlist.create", action: create)
                            .disabled(newName.trimmingCharacters(in: .whitespaces).isEmpty || working)
                    }
                } header: {
                    Text("playlist.new")
                }
                if !catalog.userPlaylists.isEmpty {
                    Section("playlist.existing") {
                        ForEach(catalog.userPlaylists) { playlist in
                            Button { add(to: playlist) } label: {
                                HStack(spacing: 12) {
                                    PlaylistTile(playlist: playlist, cornerRadius: 4).frame(width: 40, height: 40)
                                    VStack(alignment: .leading) {
                                        Text(playlist.name).foregroundStyle(Theme.text)
                                        Text("lib.trackCount \(playlist.trackCount)").font(.caption).foregroundStyle(Theme.secondaryText)
                                    }
                                }
                            }
                            .disabled(working)
                        }
                    }
                }
                if working {
                    Section {
                        VStack(alignment: .leading, spacing: 8) {
                            ProgressView(value: Double(done), total: Double(max(1, trackIDs.count)))
                                .tint(Theme.ember)
                            Text("playlist.adding \(done) \(trackIDs.count)")
                                .font(.caption)
                            Text("playlist.pacingNote")
                                .font(.caption2)
                                .foregroundStyle(Theme.secondaryText)
                        }
                    }
                }
                if let errorText {
                    Section { Text(errorText).foregroundStyle(.red).font(.footnote) }
                }
            }
            .navigationTitle(Text("lib.addToPlaylist"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("common.cancel") { dismiss() }.disabled(working)
                }
            }
            .interactiveDismissDisabled(working)
        }
    }

    private func create() {
        let name = newName.trimmingCharacters(in: .whitespaces)
        guard !name.isEmpty else { return }
        run {
            _ = try await catalog.createPlaylist(named: name)
            guard let playlist = catalog.userPlaylists.last(where: { $0.name == name }) else { return }
            try await catalog.add(trackIDs: trackIDs, to: playlist) { n, _ in await MainActor.run { done = n } }
        }
    }

    private func add(to playlist: Playlist) {
        run {
            try await catalog.add(trackIDs: trackIDs, to: playlist) { n, _ in await MainActor.run { done = n } }
        }
    }

    private func run(_ body: @escaping @MainActor () async throws -> Void) {
        working = true
        errorText = nil
        done = 0
        Task {
            do {
                try await body()
                Haptics.success()
                model.showToast(String(localized: "playlist.added \(trackIDs.count)"))
                dismiss()
            } catch {
                Haptics.error()
                errorText = CatalogStore.message(error)
            }
            working = false
        }
    }
}


// MARK: - Lists by album

/// Albums or tracks, remembered per list. Default: albums (the owner listens by album).
struct ListModePicker: View {
    let listKey: String
    @Binding var byAlbum: Bool

    var body: some View {
        Picker("", selection: $byAlbum) {
            Text("lib.albums").tag(true)
            Text("search.tracks").tag(false)
        }
        .pickerStyle(.segmented)
        .labelsHidden()
        .onChange(of: byAlbum) { ListModePicker.save(byAlbum, listKey) }
    }

    /// The list's own choice if it has one, else the global display preference.
    static func load(_ key: String) -> Bool {
        UserDefaults.standard.object(forKey: "list.byAlbum." + key) as? Bool ?? (ListDisplay.current != .byTrack)
    }

    static func save(_ value: Bool, _ key: String) {
        UserDefaults.standard.set(value, forKey: "list.byAlbum." + key)
    }
}

/// One row per album of a list: cover, title, artist, how many of the list's tracks.
struct AlbumGroupRow: View {
    let group: CatalogStore.AlbumGroup
    @Environment(CatalogStore.self) private var catalog

    var body: some View {
        NavigationLink(value: Route.album(group.album)) {
            LibraryRow(
                title: group.album.name,
                subtitle: [group.album.artistName, String(localized: "lib.trackCount \(group.count)")]
                    .filter { !$0.isEmpty }.joined(separator: " · ")
            ) {
                CoverArt(url: catalog.coverURL(for: group.album), albumID: group.album.id, seed: group.album.name, cornerRadius: 4, size: .row)
            }
        }
        .buttonStyle(.plain)
    }
}
