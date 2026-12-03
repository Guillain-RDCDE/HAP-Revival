import HAPKit
import SwiftUI
import UIKit

/// Cover art for the screens.
///
/// Three layers, fastest first:
/// 1. the album's 46 px thumbnail from the downloaded database (`PROP78D9`), at
///    once, upscaled with a soft blur so it reads as a cover, not as pixels;
/// 2. the cover at the size drawn (`ArtworkCache`: memory, then disk);
/// 3. the player's full-size art, fetched only for what is on screen or about
///    to be, one request at a time at low priority, downscaled on arrival with
///    ImageIO and stored at the drawn sizes only — never the original.
///
/// The player offers no size parameter: Sony's own app also downloads the full
/// image and subsamples it (`BitmapUtil.getImageUrl`, `inSampleSize`), and keeps
/// the 46 px database thumbnails for its lists.
@MainActor
final class ArtworkStore {
    static let shared = ArtworkStore()

    let cache: ArtworkCache
    /// Standby or unreachable: every cover download pauses, and resumes by itself.
    let availability = PlayerAvailability()
    var reader: LibraryReader?
    private var prefetcher: ArtworkPrefetcher?
    private var thumbs: [Int: UIImage] = [:]
    private var thumbOrder: [Int] = []
    private var colours: [String: Color] = [:]
    var connection: HAPConnection? {
        didSet {
            let fetcher: ArtworkCache.Fetcher?
            var promoter: ArtworkCache.Promoter?
            if let c = connection {
                fetcher = { url, priority in try await c.getData(url, priority: priority) }
                promoter = { url, priority in await c.gate.promote(key: url.absoluteString, to: priority) }
                prefetcher = ArtworkPrefetcher(cache: cache, gate: c.gate)
            } else {
                fetcher = nil
                prefetcher = nil
            }
            let cache = self.cache
            let p = promoter
            Task { await cache.setFetcher(fetcher, promoter: p) }
        }
    }

    /// Settings › Storage: 0 = unlimited (the default), else megabytes.
    static let capKey = "covers.capMB"

    init() {
        let capMB = UserDefaults.standard.integer(forKey: Self.capKey)
        cache = ArtworkCache(directory: ArtworkCache.defaultDirectory(), diskCapBytes: capMB > 0 ? capMB << 20 : nil)
        NotificationCenter.default.addObserver(forName: UIApplication.didReceiveMemoryWarningNotification, object: nil, queue: .main) { _ in
            MainActor.assumeIsolated {
                ArtworkStore.shared.cache.trimMemory()
                ArtworkStore.shared.thumbs.removeAll()
            }
        }
    }

    func cached(_ url: URL, _ size: ArtworkSize) -> UIImage? {
        cache.cached(url, size).map { UIImage(cgImage: $0.image) }
    }

    func image(for url: URL, size: ArtworkSize, priority: RequestPriority) async -> UIImage? {
        await cache.image(url, size: size, priority: priority).map { UIImage(cgImage: $0.image) }
    }

    /// The database's 46 px thumbnail, decoded once (a few hundred kept).
    func thumbnail(albumID: Int) -> UIImage? { thumbs[albumID] }

    func loadThumbnail(albumID: Int) async -> UIImage? {
        if let t = thumbs[albumID] { return t }
        guard let reader, let data = try? await reader.thumbnail(albumID: albumID),
              let image = UIImage(data: data) else { return nil }
        thumbs[albumID] = image
        thumbOrder.append(albumID)
        if thumbOrder.count > 600 { thumbs[thumbOrder.removeFirst()] = nil }
        return image
    }

    /// The whole library's covers, fetched while nobody uses the app.
    private(set) var libraryPrefetcher: ArtworkPrefetcher?

    /// Fetch every cover ahead of time, one at a time at the lowest priority,
    /// only after 10 s without a tap, in the foreground, not in Low Power Mode
    /// (`background: true`: a background processing task, which the system only
    /// grants on Wi-Fi and power). Covers already on disk are skipped, so it
    /// resumes where it stopped.
    func prefetchLibrary(_ urls: [URL], background: Bool = false, force: Bool = false) {
        guard let connection else { return }
        let prefetcher = libraryPrefetcher
            ?? ArtworkPrefetcher(cache: cache, gate: connection.gate, pause: .milliseconds(100), availability: availability)
        libraryPrefetcher = prefetcher
        let gate = connection.gate
        Task {
            await prefetcher.start(urls: urls) {
                if background { return true }
                let foreground = await MainActor.run {
                    !ProcessInfo.processInfo.isLowPowerModeEnabled && UIApplication.shared.applicationState != .background
                }
                guard foreground else { return false }
                if force { return true }  // "Download all now": no waiting for a quiet moment
                return await gate.isQuiet(for: .seconds(10))
            }
        }
    }

    /// How many of `urls` are on disk already (at grid size).
    func countOnDisk(_ urls: [URL]) async -> Int {
        var n = 0
        for url in urls where await cache.isOnDisk(url, .grid) { n += 1 }
        return n
    }

    /// Covers for the next screenful, at the lowest priority (replaces the previous window).
    func prefetch(_ urls: [URL]) {
        guard let prefetcher else { return }
        Task {
            await prefetcher.start(urls: urls) {
                await MainActor.run { !ProcessInfo.processInfo.isLowPowerModeEnabled && UIApplication.shared.applicationState == .active }
            }
        }
    }

    /// The average colour of a cover, for tinting headers and the album theme.
    func dominantColour(for url: URL) async -> Color? {
        let key = ArtworkCache.key(for: url)
        if let c = colours[key] { return c }
        guard let cover = await cache.image(url, size: .row, priority: .background),
              let rgba = ImageCodec.averageColor(cover.image) else { return nil }
        let boost = 1.25
        let colour = Color(red: min(1, Double(rgba.r) / 255 * boost), green: min(1, Double(rgba.g) / 255 * boost),
                           blue: min(1, Double(rgba.b) / 255 * boost))
        colours[key] = colour
        return colour
    }

    func setCap(megabytes: Int) {
        UserDefaults.standard.set(megabytes, forKey: Self.capKey)
        let cache = self.cache
        Task { await cache.setDiskCap(megabytes > 0 ? megabytes << 20 : nil) }
    }

    func clearDisk() {
        Task { await cache.clear() }
    }
}

/// Square cover art: a tint, then the database thumbnail (blurred), then the cover.
struct CoverArt: View {
    let url: URL?
    var albumID: Int?
    var seed: String = ""
    var cornerRadius: CGFloat = 6
    var symbol: String = "music.note"
    var size: ArtworkSize = .grid
    var priority: RequestPriority = .prefetch
    /// The player's colour for the playing track, while nothing else is there.
    var tint: Color?

    @State private var image: UIImage?
    @State private var thumb: UIImage?
    @State private var onScreen = false

    var body: some View {
        Color.clear
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                if let tint {
                    tint
                } else {
                    Theme.gradient(for: seed)
                        .overlay {
                            if thumb == nil {
                                Image(systemName: symbol)
                                    .font(.system(size: 28, weight: .semibold))
                                    .foregroundStyle(Theme.ember.opacity(0.7))
                            }
                        }
                }
            }
            .overlay {
                if image == nil, let thumb {
                    GeometryReader { geo in
                        Image(uiImage: thumb)
                            .resizable()
                            .interpolation(.medium)
                            .scaledToFill()
                            .frame(width: geo.size.width, height: geo.size.height)
                            .blur(radius: max(0.5, geo.size.width / 90), opaque: true)
                    }
                }
            }
            .overlay {
                if let image {
                    Image(uiImage: image)
                        .resizable()
                        .scaledToFill()
                        .transition(.opacity)
                }
            }
            .clipShape(RoundedRectangle(cornerRadius: cornerRadius, style: .continuous))
            .task(id: url) { await loadLocal() }
            // List and grid cells ask the player only once actually on screen
            // (cells built ahead of the screen wait), and stop asking when they
            // leave it; a header or Now Playing asks at once.
            .onScrollVisibilityChange(threshold: 0.2) { onScreen = $0 }
            .task(id: FetchKey(url: url, wanted: onScreen || priority >= .normal)) { await fetch() }
            .accessibilityHidden(true)
    }

    private struct FetchKey: Hashable {
        let url: URL?
        let wanted: Bool
    }

    private func loadLocal() async {
        image = nil
        guard let url else { return }
        let store = ArtworkStore.shared
        if let hit = store.cached(url, size) {
            shown(hit, network: false)
            return
        }
        if let albumID {
            thumb = store.thumbnail(albumID: albumID)
            if thumb == nil { thumb = await store.loadThumbnail(albumID: albumID) }
        }
        if let disk = await store.cache.local(url, size: size), !Task.isCancelled {
            shown(UIImage(cgImage: disk.image), network: false)
        }
    }

    private func fetch() async {
        guard let url, image == nil, onScreen || priority >= .normal else { return }
        try? await Task.sleep(for: .milliseconds(30))  // let the local read win first
        guard image == nil, !Task.isCancelled else { return }
        // Cancelled when the cell leaves the screen: a request not yet sent leaves the line.
        let p = max(priority, onScreen ? .normal : priority)
        let loaded = await ArtworkStore.shared.image(for: url, size: size, priority: p)
        guard !Task.isCancelled, let loaded else { return }
        withAnimation(.easeOut(duration: 0.25)) { shown(loaded, network: true) }
    }

    private func shown(_ img: UIImage, network: Bool) {
        image = img
        Perf.coverShown(fromNetwork: network)
        if Perf.enabled, let albumID { Perf.shownAlbums.insert(albumID) }
    }
}
