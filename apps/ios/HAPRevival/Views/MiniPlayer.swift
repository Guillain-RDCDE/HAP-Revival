import HAPKit
import SwiftUI

/// The bar above the tab bar: what is playing, play/pause, a thin progress line.
/// Tap to open Now Playing; swipe sideways to skip.
struct MiniPlayerBar: View {
    enum Style { case floating, accessory }
    var style: Style = .floating
    var namespace: Namespace.ID

    @Environment(AppModel.self) private var model
    @Environment(PlayerStore.self) private var player
    @State private var dragX: CGFloat = 0

    var body: some View {
        let np = player.nowPlaying
        let tint = Theme.color(np.background) ?? Theme.elevated
        HStack(spacing: 10) {
            CoverArt(url: player.coverURL(using: model.connection), albumID: np.albumID, seed: np.album, cornerRadius: style == .accessory ? 6 : 5, size: .row, priority: .normal, tint: Theme.color(np.background))
                .frame(width: style == .accessory ? 32 : 40, height: style == .accessory ? 32 : 40)
                .shadow(color: .black.opacity(0.3), radius: 4, y: 2)
            VStack(alignment: .leading, spacing: 1) {
                Text(player.isStandby ? String(localized: "standby.title")
                     : player.isFresh && !np.title.isEmpty ? np.title : String(localized: "np.nothing"))
                    .font(.system(size: 14, weight: .semibold))
                    .lineLimit(1)
                    .highPriorityGesture(TapGesture().onEnded {
                        if np.isLibraryTrack && !player.isStandby { model.openAlbumOfPlaying() } else { model.showNowPlaying = true }
                    })
                Group {
                    if model.catalog.isReadingRoots && !np.hasContent {
                        Text("np.readingLibrary")
                    } else if case .unreachable = model.state {
                        Text("conn.unreachable.short")
                    } else {
                        Text(player.isFresh && !np.title.isEmpty
                             ? (np.state.isActive ? np.artist : String(localized: "np.lastPlayed") + " · " + np.artist)
                             : model.systemInfo?.model ?? "HAP")
                    }
                }
                .font(.system(size: 12))
                .foregroundStyle(Theme.secondaryText)
                .lineLimit(1)
                .highPriorityGesture(TapGesture().onEnded {
                    if np.isLibraryTrack && !player.isStandby { model.openArtistOfPlaying() } else { model.showNowPlaying = true }
                })
            }
            .offset(x: dragX)
            .opacity(1 - min(0.6, abs(dragX) / 160))
            Spacer(minLength: 4)
            if np.isLibraryTrack && style == .floating {
                Button {
                    player.setFavorite(np.favorite == .favorite ? .normal : .favorite)
                } label: {
                    Image(systemName: np.favorite == .favorite ? "heart.fill" : "heart")
                        .font(.system(size: 18, weight: .semibold))
                        .foregroundStyle(np.favorite == .favorite ? Theme.ember : (style == .floating ? Color.white.opacity(0.85) : Theme.secondaryText))
                        .contentTransition(.symbolEffect(.replace))
                        .frame(width: 36, height: 36)
                }
                .accessibilityLabel(Text("np.favorite"))
            }
            if player.isStandby {
                Button { player.wake() } label: {
                    Image(systemName: "power")
                        .font(.system(size: 20, weight: .bold))
                        .frame(width: 36, height: 36)
                }
                .accessibilityLabel(Text("power.wake"))
            } else {
                Button {
                    player.togglePlayPause()
                } label: {
                    Image(systemName: player.isPlaying ? "pause.fill" : "play.fill")
                        .font(.system(size: 20, weight: .bold))
                        .contentTransition(.symbolEffect(.replace))
                        .frame(width: 36, height: 36)
                }
                .accessibilityLabel(Text(player.isPlaying ? "np.pause" : "np.play"))
                .disabled(!np.state.isActive)
            }
        }
        .foregroundStyle(style == .floating ? Color.white : Theme.text)
        .padding(.leading, style == .accessory ? 10 : 8)
        .padding(.trailing, style == .accessory ? 8 : 6)
        .padding(.vertical, style == .accessory ? 0 : 8)
        .background {
            if style == .floating {
                RoundedRectangle(cornerRadius: 10, style: .continuous)
                    .fill(LinearGradient(colors: [tint.mix(with: .black, by: 0.45), tint.mix(with: .black, by: 0.6)], startPoint: .leading, endPoint: .trailing))
                    .overlay(alignment: .bottom) {
                        progressLine.padding(.horizontal, 8)
                    }
                    .shadow(color: .black.opacity(0.35), radius: 10, y: 4)
            }
        }
        .contentShape(Rectangle())
        .matchedTransitionSource(id: "miniplayer", in: namespace)
        .onTapGesture {
            Haptics.soft()
            model.showNowPlaying = true
        }
        .gesture(
            DragGesture(minimumDistance: 20)
                .onChanged { dragX = $0.translation.width * 0.6 }
                .onEnded { value in
                    if value.translation.width < -70 { player.next() } else if value.translation.width > 70 { player.previous() }
                    withAnimation(.spring(duration: 0.3)) { dragX = 0 }
                }
        )
        .animation(.easeInOut(duration: 0.4), value: np.background)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("miniplayer")
    }

    private var progressLine: some View {
        TimelineView(.periodic(from: .now, by: 0.5)) { context in
            let np = player.nowPlaying
            let fraction = np.durationSec > 0 ? player.position(at: context.date) / np.durationSec : 0
            GeometryReader { geo in
                Capsule().fill(.white.opacity(0.18))
                    .overlay(alignment: .leading) {
                        Capsule().fill(.white).frame(width: geo.size.width * fraction)
                    }
            }
            .frame(height: 2)
        }
    }
}

/// Pre-iOS 26: the bar rides in the content's bottom safe area, which puts it
/// just above the tab bar and lets lists scroll clear of it.
struct MiniPlayerInset: ViewModifier {
    var namespace: Namespace.ID
    /// False when Now Playing is the right-hand pane (unfolded iPhone Duo).
    var isEnabled = true
    @Environment(AppModel.self) private var model

    func body(content: Content) -> some View {
        if #available(iOS 26, *) {
            content
        } else {
            content.safeAreaInset(edge: .bottom, spacing: 0) {
                if model.isConnected && isEnabled {
                    MiniPlayerBar(namespace: namespace)
                        .padding(.horizontal, 8)
                        .padding(.bottom, 4)
                }
            }
        }
    }
}

/// iOS 26 and later: the system's own slot above the tab bar.
struct MiniPlayerAccessory: ViewModifier {
    var namespace: Namespace.ID
    /// False when Now Playing is the right-hand pane (unfolded iPhone Duo).
    var isEnabled = true
    @Environment(AppModel.self) private var model

    func body(content: Content) -> some View {
        if #available(iOS 26.1, *) {
            // Same view whether folded or not: the tabs keep their state when the Duo opens.
            content
                .tabViewBottomAccessory(isEnabled: isEnabled) {
                    MiniPlayerBar(style: .accessory, namespace: namespace)
                }
                .tabBarMinimizeBehavior(.onScrollDown)
        } else if #available(iOS 26, *) {
            content
                .tabViewBottomAccessory {
                    MiniPlayerBar(style: .accessory, namespace: namespace)
                }
                .tabBarMinimizeBehavior(.onScrollDown)
        } else {
            content
        }
    }
}
