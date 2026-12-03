import HAPKit
import Observation
import SwiftUI

enum AppTab: String, Hashable, CaseIterable {
    case home, search, library, player
}

/// Where the app is: which player, how the connection is going, and the stores.
@MainActor
@Observable
final class AppModel {
    enum ConnectionState: Equatable {
        case disconnected, connecting, connected, unreachable(UserFacingError)
    }

    /// One per app: the background task and the scene share it.
    static let shared = AppModel()

    private(set) var host: String?
    private(set) var connection: HAPConnection?
    private(set) var systemInfo: SystemInfo?
    private(set) var state: ConnectionState = .disconnected
    var tab: AppTab = .home
    var showNowPlaying = false
    var homePath = NavigationPath()
    var searchPath = NavigationPath()
    var libraryPath = NavigationPath()
    var toast: String?

    let player = PlayerStore()
    let catalog = CatalogStore()
    let lockScreen = LockScreenControls()

    var lockScreenEnabled: Bool {
        didSet {
            UserDefaults.standard.set(lockScreenEnabled, forKey: Keys.lockScreen)
            lockScreen.setEnabled(lockScreenEnabled && connection != nil)
        }
    }

    private enum Keys {
        static let host = "player.host"
        static let lockScreen = "lockscreen.enabled"
    }

    init() {
        Perf.startMemorySampler()
        lockScreenEnabled = UserDefaults.standard.bool(forKey: Keys.lockScreen)
        lockScreen.store = player
        player.onChange = { [weak self] np, readAt in
            guard let self else { return }
            self.lockScreen.update(np, readAt: readAt, cover: self.player.coverURL(using: self.connection))
            if let bg = np.background {
                let rgb = RGB(r: Double(bg.r) / 255, g: Double(bg.g) / 255, b: Double(bg.b) / 255)
                if ThemeStore.shared.albumColor != rgb { ThemeStore.shared.albumColor = rgb }
            }
        }
        // Launch arguments (`-HAPHost 127.0.0.1`) win over the saved player:
        // that is how the screenshots and UI checks point the app at the mock.
        let saved = UserDefaults.standard.string(forKey: Keys.host)
        if LaunchOptions.demo {
            // Screenshots and UI checks: the built-in demo player, fresh unless asked to keep its copy.
            startDemo(fresh: LaunchOptions.arguments.contains("-HAPDemoFresh"))
        } else if let host = LaunchOptions.host ?? saved, !host.isEmpty {
            connect(to: host, port: LaunchOptions.value("-HAPPort").flatMap(Int.init) ?? HAPPort.api)
        }
        if let tab = LaunchOptions.tab { self.tab = tab }
        if LaunchOptions.arguments.contains("-HAPTapTest") { runTapTest() }
        if LaunchOptions.arguments.contains("-HAPDownloadAll") {
            // Timed scenarios: as if "Download all now" was tapped once the library is open.
            Task {
                for _ in 0..<240 where catalog.reader == nil { try? await Task.sleep(for: .milliseconds(250)) }
                catalog.downloadAllCovers(askToNotify: false)
            }
        }
    }

    var isConnected: Bool { connection != nil }
    /// True while the built-in demo player is the "player" (no network at all).
    var isDemo: Bool { DemoPlayer.isDemo(host: host) }

    /// "Try without a player": the imaginary HAP inside the app, its library
    /// downloaded afresh so the first-run record shows, as with a real player.
    func startDemo(fresh: Bool = true) {
        disconnect()
        if fresh { DemoMode.forgetCopy() }
        connect(to: DemoPlayer.host)
    }

    /// `-HAPTapTest` (timed scenarios): from 2 s after launch, a play/pause tap
    /// every 1.7 s for 40 s, each one timed from the tap to the player's answer.
    private func runTapTest() {
        Task {
            try? await Task.sleep(for: .seconds(2))
            var worst = 0
            for i in 0..<24 {
                guard let connection else { break }
                let t0 = ContinuousClock.now
                try? await HAPClient(connection: connection).togglePlayback()
                let d = ContinuousClock.now - t0
                let ms = Int(d.components.seconds * 1000 + d.components.attoseconds / 1_000_000_000_000_000)
                worst = max(worst, ms)
                Perf.mark("tap \(i) answered after \(ms) ms (worst \(worst) ms)")
                try? await Task.sleep(for: .milliseconds(1700))
            }
        }
    }

    func connect(to host: String, port: Int = HAPPort.api) {
        let host = host.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !host.isEmpty else { return }
        disconnect()
        self.host = host
        UserDefaults.standard.set(host, forKey: Keys.host)
        let transport: HTTPTransport
        if DemoPlayer.isDemo(host: host) {
            do {
                transport = try DemoMode.makePlayer()
            } catch {
                state = .unreachable(UserFacingError(error))
                return
            }
        } else {
            transport = URLSessionTransport()
        }
        let connection = HAPConnection(host: host, port: port, transport: transport)
        self.connection = connection
        ArtworkStore.shared.connection = connection
        state = .connecting
        player.start(client: HAPClient(connection: connection), usePush: !LaunchOptions.noPush && !DemoPlayer.isDemo(host: host))
        catalog.start(connection: connection)
        catalog.watchAvailability()
        lockScreen.setEnabled(lockScreenEnabled)
        Task {
            do {
                systemInfo = try await HAPClient(connection: connection).systemInfo(priority: .interactive)
                state = .connected
            } catch {
                state = .unreachable(UserFacingError(error))
            }
        }
    }

    func disconnect() {
        player.stop()
        catalog.stop()
        lockScreen.setEnabled(false)
        connection = nil
        systemInfo = nil
        state = .disconnected
    }

    /// Forget the player and go back to the connect screen.
    func forgetPlayer() {
        let wasDemo = isDemo
        disconnect()
        if wasDemo { DemoMode.forgetCopy() }
        host = nil
        UserDefaults.standard.removeObject(forKey: Keys.host)
    }

    func showToast(_ text: String) {
        toast = text
        Task {
            try? await Task.sleep(for: .seconds(2.2))
            if toast == text { withAnimation { toast = nil } }
        }
    }

    // MARK: Navigation helpers

    /// From the full-screen player or the mini player: close the player, then
    /// push the page on the current tab (back returns).
    func openFromPlayer(_ route: Route) {
        let wasOpen = showNowPlaying
        showNowPlaying = false
        Task {
            if wasOpen { try? await Task.sleep(for: .milliseconds(350)) }
            open(route)
        }
    }

    /// The album of what is playing, at its track.
    func openAlbumOfPlaying() {
        let np = player.nowPlaying
        guard np.albumID != nil || np.trackID != nil else { return }
        Task {
            let targets = await catalog.navigationTargets(for: np)
            guard let album = targets.album else { return }
            openFromPlayer(np.trackID.map { .albumTrack(album, $0) } ?? .album(album))
        }
    }

    /// The artist of what is playing (the album artist when the player knows one).
    func openArtistOfPlaying() {
        let np = player.nowPlaying
        Task {
            if let artist = await catalog.navigationTargets(for: np).artist { openFromPlayer(.artist(artist)) }
        }
    }

    func open(_ route: Route) {
        switch tab {
        case .home: homePath.append(route)
        case .search: searchPath.append(route)
        case .library, .player: tab = .library; libraryPath.append(route)
        }
    }
}

/// Everything a navigation stack can push.
enum Route: Hashable {
    case album(Album)
    /// An album, scrolled to one of its tracks (from Now Playing).
    case albumTrack(Album, Int)
    case artist(Artist)
    case playlist(Playlist)
    case favorites
}

/// Command-line switches, for screenshots and UI checks against the mock.
enum LaunchOptions {
    static var arguments: [String] { ProcessInfo.processInfo.arguments }

    static func value(_ name: String) -> String? {
        guard let i = arguments.firstIndex(of: name), i + 1 < arguments.count else { return nil }
        return arguments[i + 1]
    }

    static var host: String? { value("-HAPHost") }
    /// `-HAPDemo`: open on the built-in demo player (`-HAPDemoFresh` downloads its library again).
    static var demo: Bool { arguments.contains("-HAPDemo") || arguments.contains("-HAPDemoFresh") }
    /// `-HAPHideDemoBar`: no demo bar (App Store screenshots, where the whole picture is the demo).
    static var hideDemoBar: Bool { arguments.contains("-HAPHideDemoBar") }
    /// No App Store version check: unit tests, and `-HAPNoUpdateCheck` (screenshots).
    static var noUpdateCheck: Bool {
        arguments.contains("-HAPNoUpdateCheck") || ProcessInfo.processInfo.environment["XCTestConfigurationFilePath"] != nil
    }
    static var tab: AppTab? { value("-HAPTab").flatMap(AppTab.init(rawValue:)) }
    /// `nowplaying`, `album:<id>`, `artist:<id>`, `playlist:<id>`, `sound`, `search:<text>`.
    static var screen: String? { value("-HAPScreen") }
    static var noPush: Bool { arguments.contains("-HAPNoPush") }
    /// Open a playlist screen already in edit mode (screenshots).
    static var editing: Bool { arguments.contains("-HAPEdit") }
}
