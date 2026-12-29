import BackgroundTasks
import HAPKit
import SwiftUI

@main
struct HAPRevivalApp: App {
    @State private var model = AppModel.shared
    @State private var themes = ThemeStore.shared
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate
    @Environment(\.scenePhase) private var scenePhase

    static let coverTaskID = "us.poulpe.haprevival.covers"

    init() {
        // Covers ahead of time when the system allows it: on Wi-Fi and power.
        let model = AppModel.shared
        BackgroundCovers.shared.reconnect()
        BGTaskScheduler.shared.register(forTaskWithIdentifier: Self.coverTaskID, using: .main) { task in
            MainActor.assumeIsolated {
                Task { await model.catalog.probePlayer() }
                model.catalog.startCoverPrefetch(background: true)
                task.expirationHandler = {
                    Task { await ArtworkStore.shared.libraryPrefetcher?.stop() }
                }
                Task {
                    while let p = ArtworkStore.shared.libraryPrefetcher, await p.isRunning {
                        try? await Task.sleep(for: .seconds(5))
                    }
                    task.setTaskCompleted(success: true)
                }
            }
        }
    }

    static func scheduleCoverTask() {
        let request = BGProcessingTaskRequest(identifier: coverTaskID)
        request.requiresNetworkConnectivity = true
        request.requiresExternalPower = true
        try? BGTaskScheduler.shared.submit(request)
    }

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(model)
                .environment(model.player)
                .environment(model.catalog)
                .environment(themes)
                .preferredColorScheme(themes.colorScheme)
                .tint(Theme.ember)
                .onChange(of: scenePhase, initial: true) { old, new in
                    themes.systemIsDark = UIScreen.main.traitCollection.userInterfaceStyle != .light
                    if new == .active && old != .active && model.isConnected {
                        Task { await model.player.becameActive() }
                    }
                    if new == .background {
                        model.catalog.handCoversToBackground()
                    }
                    if new == .background, model.catalog.coversReady < model.catalog.coversTotal {
                        Self.scheduleCoverTask()
                    }
                }
        }
    }
}

struct RootView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        Group {
            if model.host == nil {
                ConnectView()
                    .transition(.opacity)
            } else {
                MainTabs()
                    .transition(.opacity)
            }
        }
        .animation(.easeInOut(duration: 0.35), value: model.host == nil)
        .background(Theme.background.ignoresSafeArea())
        // Is a newer version on the App Store? Quietly, once a day at most.
        .task { if !LaunchOptions.noUpdateCheck { await UpdateChecker.shared.checkIfDue() } }
    }
}

struct MainTabs: View {
    @Environment(AppModel.self) private var model
    @Namespace private var playerNamespace
    @State private var handledLaunchScreen = false
    /// The screen's width: wide enough (the unfolded iPhone Duo), Now Playing becomes the right-hand pane.
    @State private var width: CGFloat = 0

    var body: some View {
        let wide = WideLayout.isWide(CGSize(width: width, height: 0))
        VStack(spacing: 0) {
            // Above the tab view, not inset into it: a navigation bar ignores such an
            // inset, and the bar would cover the back and toolbar buttons.
            if model.isDemo && !LaunchOptions.hideDemoBar { DemoBar() }
            HStack(spacing: 0) {
                tabs(wide: wide)
                if wide {
                    NowPlayingView(isPanel: true)
                        .frame(width: WideLayout.panelWidth(for: width))
                        .transition(.move(edge: .trailing).combined(with: .opacity))
                }
            }
        }
        .environment(\.isWideLayout, wide)
        .onGeometryChange(for: CGFloat.self) { $0.size.width } action: { width = $0 }
        .animation(.spring(duration: 0.4), value: wide)
        // Unfolding with Now Playing open: it is already on screen as the pane.
        .onChange(of: wide) { if wide { model.showNowPlaying = false } }
    }

    private func tabs(wide: Bool) -> some View {
        @Bindable var model = model
        return TabView(selection: $model.tab) {
            Tab(String(localized: "tab.home"), systemImage: "house.fill", value: AppTab.home) {
                NavigationStack(path: $model.homePath) {
                    HomeView().withRoutes()
                }
                .modifier(MiniPlayerInset(namespace: playerNamespace, isEnabled: !wide))
            }
            Tab(String(localized: "tab.search"), systemImage: "magnifyingglass", value: AppTab.search) {
                NavigationStack(path: $model.searchPath) {
                    SearchView().withRoutes()
                }
                .modifier(MiniPlayerInset(namespace: playerNamespace, isEnabled: !wide))
            }
            Tab(String(localized: "tab.library"), systemImage: "square.stack.fill", value: AppTab.library) {
                NavigationStack(path: $model.libraryPath) {
                    LibraryView().withRoutes()
                }
                .modifier(MiniPlayerInset(namespace: playerNamespace, isEnabled: !wide))
            }
            Tab(String(localized: "tab.player"), systemImage: "hifispeaker.fill", value: AppTab.player) {
                NavigationStack {
                    PlayerSettingsView()
                }
                .modifier(MiniPlayerInset(namespace: playerNamespace, isEnabled: !wide))
            }
        }
        .modifier(MiniPlayerAccessory(namespace: playerNamespace, isEnabled: !wide))
        // Wide, Now Playing is the right-hand pane and never covers the screen.
        .fullScreenCover(isPresented: Binding(get: { model.showNowPlaying && !wide }, set: { model.showNowPlaying = $0 })) {
            NowPlayingView()
                .navigationTransition(.zoom(sourceID: "miniplayer", in: playerNamespace))
        }
        .overlay(alignment: .top) {
            if let toast = model.toast {
                Text(toast)
                    .font(.subheadline.weight(.semibold))
                    .padding(.horizontal, 16).padding(.vertical, 10)
                    .background(.ultraThinMaterial, in: Capsule())
                    .padding(.top, 8)
                    .transition(.move(edge: .top).combined(with: .opacity))
            }
        }
        .animation(.spring(duration: 0.35), value: model.toast)
        .onChange(of: model.tab) { Haptics.select() }
        .onChange(of: model.catalog.updateNote) {
            if let note = model.catalog.updateNote {
                model.showToast(note)
                model.catalog.updateNote = nil
            }
        }
        .task { await handleLaunchScreen() }
    }

    /// `-HAPScreen …`: open a given screen at launch (screenshots, UI checks).
    private func handleLaunchScreen() async {
        guard !handledLaunchScreen, let screen = LaunchOptions.screen else { return }
        handledLaunchScreen = true
        try? await Task.sleep(for: .seconds(1.5))
        let parts = screen.split(separator: ":", maxSplits: 1).map(String.init)
        switch parts.first {
        case "nowplaying", "sound":
            model.showNowPlaying = true
        case "album":
            if let id = parts.last.flatMap(Int.init) {
                for _ in 0..<20 where model.catalog.album(id: id) == nil { try? await Task.sleep(for: .milliseconds(250)) }
                model.open(.album(model.catalog.album(id: id) ?? Album(id: id, name: "")))
            }
        case "artist":
            if let id = parts.last.flatMap(Int.init) {
                // A player without the database download lists its artists slowly: up to 20 s.
                for _ in 0..<80 where !model.catalog.artists.contains(where: { $0.id == id }) { try? await Task.sleep(for: .milliseconds(250)) }
                if let artist = model.catalog.artists.first(where: { $0.id == id }) { model.open(.artist(artist)) }
            }
        case "playlist":
            if let id = parts.last.flatMap(Int.init) {
                for _ in 0..<20 where !model.catalog.playlists.contains(where: { $0.id == id }) { try? await Task.sleep(for: .milliseconds(250)) }
                if let pl = model.catalog.playlists.first(where: { $0.id == id }) { model.open(.playlist(pl)) }
            }
        default: break
        }
    }
}

extension View {
    func withRoutes() -> some View {
        navigationDestination(for: Route.self) { route in
            switch route {
            case .album(let album): AlbumDetailView(album: album)
            case .albumTrack(let album, let track): AlbumDetailView(album: album, highlight: track)
            case .artist(let artist): ArtistDetailView(artist: artist)
            case .playlist(let playlist): PlaylistDetailView(playlist: playlist)
            case .favorites: FavoritesView()
            }
        }
    }
}
