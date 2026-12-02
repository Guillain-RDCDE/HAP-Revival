import CoreImage
import CryptoKit
import HAPKit
import SwiftUI
import UIKit

/// Cover art, fetched through the player's single request line.
///
/// `AsyncImage` would open its own connections and fire them in parallel —
/// exactly the serialisation trap: a burst of thumbnails during a slow
/// catalogue listing would time everything out. So artwork goes through
/// `HAPConnection.getData` at background priority (a tap overtakes it), is
/// de-duplicated while in flight, and is kept in memory and on disk.
@MainActor
final class ArtworkStore {
    static let shared = ArtworkStore()

    private let memory = NSCache<NSURL, UIImage>()
    private var inFlight: [URL: Task<UIImage?, Never>] = [:]
    private var colours: [URL: Color] = [:]
    private let directory: URL
    var connection: HAPConnection?

    init() {
        memory.countLimit = 400
        let base = FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask).first!
        directory = base.appendingPathComponent("HAPArtwork", isDirectory: true)
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
    }

    func cached(_ url: URL) -> UIImage? { memory.object(forKey: url as NSURL) }

    func image(for url: URL, priority: RequestPriority = .background) async -> UIImage? {
        if let hit = memory.object(forKey: url as NSURL) { return hit }
        if let task = inFlight[url] { return await task.value }
        let file = diskURL(for: url)
        let connection = self.connection
        let task = Task<UIImage?, Never>.detached(priority: .utility) {
            if let data = try? Data(contentsOf: file), let image = UIImage(data: data) {
                return image.preparingForDisplay() ?? image
            }
            guard let connection,
                  let data = try? await connection.getData(url, priority: priority),
                  let image = UIImage(data: data)
            else { return nil }
            try? data.write(to: file, options: .atomic)
            return image.preparingForDisplay() ?? image
        }
        inFlight[url] = task
        let image = await task.value
        inFlight[url] = nil
        if let image { memory.setObject(image, forKey: url as NSURL) }
        return image
    }

    /// The average colour of a cover, for tinting headers and backgrounds.
    func dominantColour(for url: URL) async -> Color? {
        if let c = colours[url] { return c }
        guard let image = await image(for: url), let cg = image.cgImage else { return nil }
        let colour = await Task.detached(priority: .utility) { () -> Color? in
            let input = CIImage(cgImage: cg)
            guard let filter = CIFilter(name: "CIAreaAverage", parameters: [
                kCIInputImageKey: input, kCIInputExtentKey: CIVector(cgRect: input.extent),
            ]), let output = filter.outputImage else { return nil }
            var pixel = [UInt8](repeating: 0, count: 4)
            CIContext(options: [.workingColorSpace: NSNull()]).render(
                output, toBitmap: &pixel, rowBytes: 4, bounds: CGRect(x: 0, y: 0, width: 1, height: 1),
                format: .RGBA8, colorSpace: nil)
            // Lift very dark covers a little so the header still reads as a colour.
            let boost = 1.25
            return Color(
                red: min(1, Double(pixel[0]) / 255 * boost), green: min(1, Double(pixel[1]) / 255 * boost),
                blue: min(1, Double(pixel[2]) / 255 * boost))
        }.value
        colours[url] = colour
        return colour
    }

    func clearDisk() {
        try? FileManager.default.removeItem(at: directory)
        try? FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        memory.removeAllObjects()
    }

    private func diskURL(for url: URL) -> URL {
        let digest = SHA256.hash(data: Data(url.absoluteString.utf8)).map { String(format: "%02x", $0) }.joined()
        return directory.appendingPathComponent(String(digest.prefix(32)) + ".img")
    }
}

/// Square cover art with a graceful placeholder and a fade-in.
struct CoverArt: View {
    let url: URL?
    var seed: String = ""
    var cornerRadius: CGFloat = 6
    var symbol: String = "music.note"
    var priority: RequestPriority = .background

    @State private var image: UIImage?

    var body: some View {
        Color.clear
            .aspectRatio(1, contentMode: .fit)
            .overlay {
                Theme.gradient(for: seed)
                    .overlay {
                        Image(systemName: symbol)
                            .font(.system(size: 28, weight: .semibold))
                            .foregroundStyle(.white.opacity(0.55))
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
        .task(id: url) {
            guard let url else { image = nil; return }
            if let hit = ArtworkStore.shared.cached(url) { image = hit; Perf.coverShown(fromNetwork: false); return }
            let loaded = await ArtworkStore.shared.image(for: url, priority: priority)
            withAnimation(.easeOut(duration: 0.25)) { image = loaded }
            if loaded != nil { Perf.coverShown(fromNetwork: true) }
        }
        .accessibilityHidden(true)
    }
}
