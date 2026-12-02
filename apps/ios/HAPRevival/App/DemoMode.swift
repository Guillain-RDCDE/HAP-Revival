import Foundation
import HAPKit

/// The built-in demo player: where its library comes from and where it is kept.
///
/// The library (`Resources/DemoLibrary`, made by `Tools/make_demo_library.py`)
/// is invented: names, tracks and covers alike. The demo player
/// (`HAPKit/DemoPlayer.swift`) answers inside the app; nothing goes on the network.
enum DemoMode {
    static var resources: URL? { Bundle.main.url(forResource: "DemoLibrary", withExtension: nil) }

    /// The demo player's own working copy of its database (Caches: it is rebuilt at will).
    static var workDirectory: URL {
        FileManager.default.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("DemoPlayer", isDirectory: true)
    }

    struct Missing: Error, LocalizedError {
        var errorDescription: String? { "the demo library is missing from the app" }
    }

    static func makePlayer() throws -> DemoPlayer {
        guard let resources else { throw Missing() }
        return try DemoPlayer(resources: resources, workDirectory: workDirectory)
    }

    /// Forget what the app downloaded from the demo player: the next demo starts
    /// with the first-run download, as with a new player.
    static func forgetCopy() {
        try? FileManager.default.removeItem(at: PlayerDatabase.defaultDirectory(host: DemoPlayer.host))
        try? FileManager.default.removeItem(at: workDirectory)
    }
}
