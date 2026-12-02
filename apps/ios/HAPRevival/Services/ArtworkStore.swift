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
    var reader: LibraryReader?
    private var prefetcher: ArtworkPrefetcher?
    private var thumbs: [Int: UIImage] = [:]
    private var thumbOrder: [Int] = []
    private var colours: [String: Color] = [:]
    var connection: HAPConnection? {
        didSet {
            let fetcher: ArtworkCache.Fetcher?
            if let c = connection {
                fetcher = { url, priority in try await c.getData(url, priority: priority) }
                prefetcher = ArtworkPrefetcher(cache: cache, gate: c.gate)
            } else {
                fetcher = nil
                prefetcher = nil
            }
            let cache = self.cache
            Task { await cache.setFetcher(fetcher) }
        }
    }

    init() {
        cache = ArtworkCache(directory: ArtworkCache.defaultDirectory())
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
    var priority: RequestPriority = .background
    /// The player's colour for the playing track, while nothing else is there.
    var tint: Color?

    @State private var image: UIImage?
    @State private var thumb: UIImage?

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
                                    .foregroundStyle(.white.opacity(0.55))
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
            .task(id: url) { await load() }
            .accessibilityHidden(true)
    }

    private func load() async {
        guard let url else { image = nil; return }
        let store = ArtworkStore.shared
        if let hit = store.cached(url, size) { image = hit; Perf.coverShown(fromNetwork: false); return }
        if let albumID {
            if let t = store.thumbnail(albumID: albumID) { thumb = t } else { thumb = await store.loadThumbnail(albumID: albumID) }
        }
        // Cancelled when the cell scrolls away: a request not yet sent leaves the line.
        let loaded = await store.image(for: url, size: size, priority: priority)
        guard !Task.isCancelled else { return }
        withAnimation(.easeOut(duration: 0.25)) { image = loaded }
        if loaded != nil { Perf.coverShown(fromNetwork: true) }
    }
}
