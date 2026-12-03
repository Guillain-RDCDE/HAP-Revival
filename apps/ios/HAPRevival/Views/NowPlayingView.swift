import HAPKit
import SwiftUI

/// Full-screen Now Playing: the cover large over a blurred copy of itself,
/// transport, scrubber, format, favourite, and the player's own settings.
struct NowPlayingView: View {
    /// Shown as the right-hand pane of the unfolded iPhone Duo rather than over the screen.
    var isPanel = false
    @Environment(AppModel.self) private var model
    @Environment(PlayerStore.self) private var player
    @Environment(\.dismiss) private var dismiss
    @State private var showSound = false
    @State private var showAddToPlaylist = false
    @State private var coverImage: UIImage?

    var body: some View {
        let np = player.nowPlaying
        let tint = Theme.color(np.background) ?? Theme.elevated
        GeometryReader { geo in
            VStack(spacing: 0) {
                    header(np)
                        .padding(.top, 8)
                    Spacer(minLength: 12)
                    artwork(np, width: min(geo.size.width - 48, geo.size.height * 0.42))
                    Spacer(minLength: 20)
                    titleRow(np)
                    badges(np)
                        .padding(.top, 10)
                    Scrubber()
                        .padding(.top, 18)
                    transport(np)
                        .padding(.top, 10)
                    Spacer(minLength: 16)
                    bottomBar(np)
                        .padding(.bottom, 8)
            }
            .padding(.horizontal, 24)
            .frame(width: geo.size.width, height: geo.size.height)
        }
        .background { background(tint: tint) }
        .foregroundStyle(.white)
        .statusBarHidden(false)
        .sheet(isPresented: $showSound) {
            NavigationStack { SoundSettingsView(compact: true) }
                .presentationDetents([.medium, .large])
                .presentationBackground(.thinMaterial)
        }
        .sheet(isPresented: $showAddToPlaylist) {
            if let id = np.trackID {
                AddToPlaylistSheet(trackIDs: [id], title: np.title)
                    .presentationDetents([.medium, .large])
            }
        }
        .task(id: np.coverArtURL) {
            if let url = player.coverURL(using: model.connection) {
                let img = await ArtworkStore.shared.image(for: url, size: .large, priority: .interactive)
                withAnimation(.easeInOut(duration: 0.5)) { coverImage = img }
            } else {
                coverImage = nil
            }
        }
        .onAppear {
            if LaunchOptions.screen == "sound" { showSound = true }
        }
    }

    // MARK: Pieces

    private func background(tint: Color) -> some View {
        ZStack {
            Theme.background
            if let coverImage {
                Color.clear
                    .overlay {
                        Image(uiImage: coverImage)
                            .resizable()
                            .scaledToFill()
                            .blur(radius: 60, opaque: true)
                            .scaleEffect(1.4)
                    }
                    .clipped()
                    .opacity(0.85)
                    .transition(.opacity)
            } else {
                tint
            }
            LinearGradient(
                colors: [tint.opacity(0.35), .black.opacity(0.55), .black.opacity(0.9)],
                startPoint: .top, endPoint: .bottom)
        }
        .ignoresSafeArea()
        .animation(.easeInOut(duration: 0.6), value: tint)
    }

    private func header(_ np: NowPlaying) -> some View {
        HStack {
            if isPanel {
                // Nothing to close: the pane stays. The same room keeps the title centred.
                Color.clear.frame(width: 40, height: 40)
            } else {
                Button { dismiss() } label: {
                    Image(systemName: "chevron.down")
                        .font(.system(size: 18, weight: .semibold))
                        .frame(width: 40, height: 40)
                }
                .accessibilityLabel(Text("common.close"))
            }
            Spacer()
            VStack(spacing: 2) {
                Text("np.playingFrom")
                    .font(.system(size: 10, weight: .semibold))
                    .textCase(.uppercase)
                    .tracking(1.2)
                    .foregroundStyle(Theme.secondaryText)
                Text(sourceName(np))
                    .font(.system(size: 13, weight: .bold))
                    .lineLimit(1)
            }
            Spacer()
            Menu {
                if let albumID = np.albumID {
                    Button {
                        let album = model.catalog.album(id: albumID) ?? Album(id: albumID, name: np.album, artistName: np.artist)
                        if !isPanel { dismiss() }
                        model.tab = .home
                        model.open(.album(album))
                    } label: { Label("np.goToAlbum", systemImage: "square.stack") }
                }
                if np.isLibraryTrack {
                    Button { showAddToPlaylist = true } label: { Label("lib.addToPlaylist", systemImage: "text.badge.plus") }
                    Button { player.setFavorite(np.favorite == .dislike ? .normal : .dislike) } label: {
                        Label(np.favorite == .dislike ? "np.undislike" : "np.dislike", systemImage: "hand.thumbsdown")
                    }
                }
                Button { showSound = true } label: { Label("sound.title", systemImage: "slider.horizontal.3") }
                sleepMenu
            } label: {
                Image(systemName: "ellipsis")
                    .font(.system(size: 18, weight: .semibold))
                    .frame(width: 40, height: 40)
            }
            .accessibilityLabel(Text("common.more"))
        }
    }

    private var sleepMenu: some View {
        Menu {
            Button { player.setSleepTimer(nil) } label: { Text("sleep.off") }
            ForEach(player.sleepTimer?.choicesSec ?? [600, 1800, 3600], id: \.self) { sec in
                Button { player.setSleepTimer(sec) } label: { Text("sleep.minutes \(sec / 60)") }
            }
        } label: {
            Label("sleep.title", systemImage: "moon.zzz")
        }
    }

    private func sourceName(_ np: NowPlaying) -> String {
        switch np.sourceLabel {
        case "internal": return String(localized: "source.internal")
        case let s where s.hasPrefix("usb"): return String(localized: "source.usb")
        case "": return model.systemInfo?.model ?? "HAP"
        default: return np.sourceLabel.capitalized
        }
    }

    private func artwork(_ np: NowPlaying, width: CGFloat) -> some View {
        CoverArt(url: player.coverURL(using: model.connection), albumID: np.albumID, seed: np.album, cornerRadius: 10, size: .hd, priority: .interactive, tint: Theme.color(np.background))
            .frame(width: width, height: width)
            .shadow(color: .black.opacity(0.5), radius: 30, y: 18)
            .scaleEffect(player.isPlaying || !np.state.isActive ? 1 : 0.86)
            .animation(.spring(response: 0.5, dampingFraction: 0.7), value: player.isPlaying)
            .gesture(
                DragGesture(minimumDistance: 30).onEnded { value in
                    if value.translation.width < -60 { player.next() } else if value.translation.width > 60 { player.previous() }
                }
            )
            .onTapGesture { if np.isLibraryTrack { model.openAlbumOfPlaying() } }
            .accessibilityIdentifier("np.artwork")
    }

    private func titleRow(_ np: NowPlaying) -> some View {
        HStack(alignment: .center, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                // The title opens its album, at this track; the artist, their page.
                Text(np.hasContent ? np.title : String(localized: "np.nothing"))
                    .font(.system(size: 22, weight: .bold))
                    .lineLimit(2)
                    .minimumScaleFactor(0.8)
                    .contentTransition(.opacity)
                    .onTapGesture { if np.isLibraryTrack { model.openAlbumOfPlaying() } }
                    .accessibilityAddTraits(np.isLibraryTrack ? .isLink : [])
                Text(np.artist)
                    .font(.system(size: 16, weight: .medium))
                    .foregroundStyle(Theme.secondaryText)
                    .lineLimit(1)
                    .onTapGesture { if np.isLibraryTrack { model.openArtistOfPlaying() } }
                    .accessibilityAddTraits(np.isLibraryTrack ? .isLink : [])
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .animation(.easeInOut, value: np.title)
            if np.isLibraryTrack {
                Button {
                    player.setFavorite(np.favorite == .favorite ? .normal : .favorite)
                } label: {
                    Image(systemName: np.favorite == .favorite ? "heart.fill" : "heart")
                        .font(.system(size: 26, weight: .semibold))
                        .foregroundStyle(np.favorite == .favorite ? Theme.ember : .white)
                        .contentTransition(.symbolEffect(.replace))
                        .symbolEffect(.bounce, value: np.favorite)
                }
                .accessibilityLabel(Text("np.favorite"))
            }
        }
    }

    private func badges(_ np: NowPlaying) -> some View {
        HStack(spacing: 8) {
            FormatBadge(format: np.format)
            if np.format.isHiRes {
                Text("np.hiRes")
                    .font(.system(size: 10, weight: .heavy, design: .rounded))
                    .foregroundStyle(.black)
                    .padding(.horizontal, 6).padding(.vertical, 2)
                    .background(Theme.hiRes, in: RoundedRectangle(cornerRadius: 4))
            }
            if np.listCount > 1 {
                // The player counts from 0: the first track of a queue reads listIndex 0.
                Text("np.queuePosition \(max(0, min(np.listIndex, np.listCount - 1)) + 1) \(np.listCount)")
                    .font(.system(size: 11, weight: .medium))
                    .foregroundStyle(Theme.secondaryText)
            }
            Spacer()
            if let timer = player.sleepTimer, timer.isOn {
                Label { Text(Format.duration(Double(max(0, timer.remainingSec)))) } icon: { Image(systemName: "moon.zzz.fill") }
                    .font(.system(size: 11, weight: .semibold))
                    .foregroundStyle(Theme.amber)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
    }

    private func transport(_ np: NowPlaying) -> some View {
        HStack {
            Button { player.toggleShuffle() } label: {
                Image(systemName: "shuffle")
                    .font(.system(size: 20, weight: .semibold))
                    .foregroundStyle(np.shuffle.isEmpty || np.shuffle == "off" ? .white.opacity(0.7) : Theme.ember)
            }
            .accessibilityLabel(Text("np.shuffle"))
            Spacer()
            Button { player.previous() } label: {
                Image(systemName: "backward.fill").font(.system(size: 30))
            }
            .accessibilityLabel(Text("np.previous"))
            Spacer()
            Button { player.togglePlayPause() } label: {
                ZStack {
                    Circle().fill(.white).frame(width: 72, height: 72)
                        .shadow(color: Theme.ember.opacity(0.25), radius: 16)
                    Image(systemName: player.isPlaying ? "pause.fill" : "play.fill")
                        .font(.system(size: 30, weight: .bold))
                        .foregroundStyle(.black)
                        .offset(x: player.isPlaying ? 0 : 2)
                        .contentTransition(.symbolEffect(.replace.downUp))
                }
            }
            .buttonStyle(PressScaleStyle())
            .accessibilityLabel(Text(player.isPlaying ? "np.pause" : "np.play"))
            .accessibilityIdentifier("np.playpause")
            Spacer()
            Button { player.next() } label: {
                Image(systemName: "forward.fill").font(.system(size: 30))
            }
            .accessibilityLabel(Text("np.next"))
            Spacer()
            Button { player.cycleRepeat() } label: {
                Image(systemName: np.repeatMode == "one" ? "repeat.1" : "repeat")
                    .font(.system(size: 20, weight: .semibold))
                    .foregroundStyle(np.repeatMode.isEmpty || np.repeatMode == "off" ? .white.opacity(0.7) : Theme.ember)
            }
            .accessibilityLabel(Text("np.repeat"))
        }
        .disabled(!np.state.isActive || player.isStandby)
    }

    @ViewBuilder
    private func bottomBar(_ np: NowPlaying) -> some View {
        VStack(spacing: 14) {
            if let volume = player.volume {
                if volume.isAdjustable {
                    VolumeRow(volume: volume)
                } else {
                    VolumeStepRow()
                }
            }
            HStack {
                HStack(spacing: 6) {
                    Image(systemName: "hifispeaker.fill")
                    Text(model.systemInfo?.model ?? "HAP")
                }
                .font(.system(size: 12, weight: .semibold))
                .foregroundStyle(Theme.ember)
                Spacer()
                Button { showSound = true } label: {
                    Image(systemName: "slider.horizontal.3").font(.system(size: 18, weight: .semibold))
                }
                .accessibilityLabel(Text("sound.title"))
                .accessibilityIdentifier("np.sound")
            }

        }
    }
}

/// The scrubber: drag to seek, the position ticks between readings.
struct Scrubber: View {
    @Environment(PlayerStore.self) private var player
    @State private var dragging: Double?

    var body: some View {
        TimelineView(.periodic(from: .now, by: 0.5)) { context in
            let np = player.nowPlaying
            let duration = max(np.durationSec, 0.001)
            let position = dragging ?? player.position(at: context.date)
            VStack(spacing: 6) {
                GeometryReader { geo in
                    let fraction = min(1, max(0, position / duration))
                    ZStack(alignment: .leading) {
                        Capsule().fill(.white.opacity(0.22)).frame(height: dragging == nil ? 4 : 7)
                        Capsule().fill(.white).frame(width: geo.size.width * fraction, height: dragging == nil ? 4 : 7)
                        Circle().fill(.white)
                            .frame(width: dragging == nil ? 12 : 18)
                            .offset(x: geo.size.width * fraction - (dragging == nil ? 6 : 9))
                            .shadow(radius: 3)
                    }
                    .frame(maxHeight: .infinity)
                    .contentShape(Rectangle())
                    .gesture(
                        DragGesture(minimumDistance: 0)
                            .onChanged { v in
                                if dragging == nil { Haptics.soft() }
                                dragging = min(1, max(0, v.location.x / geo.size.width)) * duration
                            }
                            .onEnded { _ in
                                if let target = dragging { player.seek(to: target) }
                                Haptics.select()
                                dragging = nil
                            }
                    )
                    .animation(.spring(duration: 0.25), value: dragging == nil)
                }
                .frame(height: 20)
                HStack {
                    Text(Format.duration(position))
                    Spacer()
                    Text("-" + Format.duration(max(0, np.durationSec - position)))
                }
                .font(.system(size: 11, weight: .medium).monospacedDigit())
                .foregroundStyle(Theme.secondaryText)
            }
            .disabled(!np.state.isActive || np.durationSec <= 0)
            .accessibilityElement()
            .accessibilityLabel(Text("np.position"))
            .accessibilityValue(Text(Format.duration(position)))
            .accessibilityAdjustableAction { direction in
                player.skip(by: direction == .increment ? 15 : -15)
            }
        }
    }
}

struct VolumeRow: View {
    @Environment(PlayerStore.self) private var player
    let volume: VolumeInfo
    @State private var value: Double = 0
    @State private var editing = false

    var body: some View {
        HStack(spacing: 12) {
            Button { player.toggleMute() } label: {
                Image(systemName: volume.isMuted ? "speaker.slash.fill" : "speaker.fill")
            }
            .accessibilityLabel(Text("vol.mute"))
            Slider(value: $value, in: Double(volume.minVolume)...Double(volume.maxVolume), step: 1) { isEditing in
                editing = isEditing
                if !isEditing { player.setVolume(Int(value)) }
            }
            .tint(.white)
            Text("\(Int(value))")
                .font(.system(size: 12, weight: .semibold).monospacedDigit())
                .frame(width: 26)
        }
        .foregroundStyle(.white.opacity(0.85))
        .onAppear { value = Double(volume.volume) }
        .onChange(of: volume.volume) { if !editing { value = Double(volume.volume) } }
    }
}

/// −, mute, + for a player that reports no level (a Z1ES): each tap is one
/// step, sent to the amplifier through the player's Amp Control.
struct VolumeStepRow: View {
    @Environment(PlayerStore.self) private var player
    var light = true

    var body: some View {
        HStack(spacing: 10) {
            button("speaker.minus.fill", label: "vol.down") { player.stepVolume(up: false) }
            button("speaker.slash.fill", label: "vol.mute") { player.toggleMute() }
            button("speaker.plus.fill", label: "vol.up") { player.stepVolume(up: true) }
        }
        .frame(maxWidth: .infinity)
        .disabled(player.isStandby)
    }

    private func button(_ symbol: String, label: LocalizedStringKey, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            Image(systemName: symbol)
                .font(.system(size: 17, weight: .semibold))
                .frame(maxWidth: .infinity, minHeight: 40)
                .background((light ? Color.white.opacity(0.12) : Theme.elevated), in: Capsule())
        }
        .buttonStyle(PressScaleStyle())
        .foregroundStyle(light ? Color.white.opacity(0.9) : Theme.text)
        .accessibilityLabel(Text(label))
    }
}

struct PressScaleStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .scaleEffect(configuration.isPressed ? 0.9 : 1)
            .animation(.spring(duration: 0.2), value: configuration.isPressed)
    }
}
