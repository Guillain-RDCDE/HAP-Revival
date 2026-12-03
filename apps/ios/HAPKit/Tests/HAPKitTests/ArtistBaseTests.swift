import Foundation
import Testing
@testable import HAPKit

@Suite struct ArtistBaseTests {
    /// The same vectors as tests/test_hap_artists.py (and the Android and web apps).
    @Test func keysAndShardsMatchTheBase() {
        let vectors: [(String, String, String?)] = [
            ("Björk", "bjork", "07"),
            ("Angus & Julia Stone", "angusjuliastone", "51"),
            ("Bob Marley", "bobmarley", "34"),
            ("Alèmayèhu Eshèté", "alemayehueshete", "bb"),
            ("AC/DC", "acdc", nil),
        ]
        for (name, key, shard) in vectors {
            #expect(ArtistBase.key(name) == key)
            if let shard { #expect(ArtistBase.shard(key) == shard) }
        }
    }

    final class Calls: @unchecked Sendable {
        var urls: [String] = []
        let lock = NSLock()
        func add(_ u: URL) { lock.lock(); urls.append(u.lastPathComponent); lock.unlock() }
    }

    @Test func photosComeFromTheirShardAndAreKeptOnDisk() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let calls = Calls()
        let jpeg = Data([0xFF, 0xD8, 0xFF, 0xE0, 1, 2, 3])
        let fetch: ArtistBase.Fetch = { url in
            calls.add(url)
            if url.path.contains("/index/07.json") {
                return Data(#"{"bjork":{"q":"Q42455","a":"Jane Doe","l":"CC BY 2.0","s":"https://commons.wikimedia.org/wiki/File:B.jpg"}}"#.utf8)
            }
            if url.path.contains("/index/") { return Data("{}".utf8) }
            if url.lastPathComponent == "Q42455-512.jpg" { return jpeg }
            throw URLError(.fileDoesNotExist)
        }
        let base = ArtistBase(directory: dir, fetch: fetch)
        let entry = await base.entry(for: "Björk")
        #expect(entry?.q == "Q42455" && entry?.author == "Jane Doe" && entry?.license == "CC BY 2.0")
        #expect(await base.photo(for: "BJÖRK", size: 300) == jpeg)
        #expect(await base.photo(for: "Nobody", size: 128) == nil)
        #expect(calls.urls.filter { $0 == "07.json" }.count == 1, "one request per shard")

        // A new run: the shard (fresh) and the image come from the disk.
        let later = ArtistBase(directory: dir, fetch: { url in calls.add(url); throw URLError(.notConnectedToInternet) })
        #expect(await later.photo(for: "Björk", size: 512) == jpeg)

        // A week later, offline: the old shard still answers.
        let offline = ArtistBase(directory: dir, fetch: { _ in throw URLError(.notConnectedToInternet) },
                                 now: { Date().addingTimeInterval(8 * 24 * 3600) })
        #expect(await offline.entry(for: "Björk")?.q == "Q42455")
        try? FileManager.default.removeItem(at: dir)
    }
}
