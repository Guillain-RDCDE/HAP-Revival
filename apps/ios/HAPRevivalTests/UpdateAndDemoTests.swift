import Foundation
import HAPKit
import Testing
@testable import HAPRevival

@Suite("Version numbers")
struct VersionTests {
    @Test(arguments: [
        ("1.0", "1.0", ComparisonResult.orderedSame),
        ("1.0", "1.0.0", .orderedSame),
        ("1.0.1", "1.0", .orderedDescending),
        ("1.10", "1.9", .orderedDescending),
        ("1.9", "1.10", .orderedAscending),
        ("2.0", "10.0", .orderedAscending),
        ("2.0b1", "2.0", .orderedSame),
        (" 1.2 ", "1.2", .orderedSame),
        ("1.2.3.4", "1.2.3", .orderedDescending),
    ])
    func compares(a: String, b: String, expected: ComparisonResult) {
        #expect(AppVersion.compare(a, b) == expected)
    }

    @Test func onlyAStrictlyHigherVersionIsNewer() {
        #expect(AppVersion.isNewer("1.1", than: "1.0"))
        #expect(!AppVersion.isNewer("1.0", than: "1.0"))
        #expect(!AppVersion.isNewer("0.9", than: "1.0"))
        #expect(!AppVersion.isNewer("", than: "1.0"))
    }
}

@Suite("App Store lookup replies")
struct LookupTests {
    static func reply(_ results: String, count: Int = 1) -> Data {
        Data(#"{"resultCount": \#(count), "results": [\#(results)]}"#.utf8)
    }

    @Test func aReleaseIsRead() throws {
        let data = Self.reply(#"{"bundleId": "us.poulpe.haprevival", "version": "1.2", "minimumOsVersion": "18.0", "trackId": 6841986729}"#)
        #expect(try StoreLookup.parse(data) == .found(.init(version: "1.2", minimumOS: "18.0")))
    }

    @Test func noResultsIsNotFound() throws {
        #expect(try StoreLookup.parse(Self.reply("", count: 0)) == .notFound)
    }

    @Test func anotherAppOrNoVersionIsNotFound() throws {
        #expect(try StoreLookup.parse(Self.reply(#"{"bundleId": "com.other.app", "version": "9.0"}"#)) == .notFound)
        #expect(try StoreLookup.parse(Self.reply(#"{"bundleId": "us.poulpe.haprevival"}"#)) == .notFound)
        #expect(try StoreLookup.parse(Self.reply(#"{"bundleId": "us.poulpe.haprevival", "version": ""}"#)) == .notFound)
    }

    @Test(arguments: ["", "<html>Service Unavailable</html>", "{", "[]", #"{"resultCount": 1}"#, #"{"results": "x"}"#])
    func malformedRepliesThrow(text: String) {
        #expect(throws: StoreLookup.Malformed.self) { try StoreLookup.parse(Data(text.utf8)) }
    }

    @Test func theLookupURLCarriesOnlyTheBundleAndTheCountry() throws {
        let url = StoreLookup.url(country: "fr")
        let items = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []
        #expect(url.host == "itunes.apple.com")
        #expect(Set(items.map(\.name)) == ["bundleId", "country"])
        #expect(items.first { $0.name == "bundleId" }?.value == "us.poulpe.haprevival")
    }

    @Test func storefrontsFirstTheDevicesThenTheFallbacks() {
        #expect(StoreLookup.countries(first: "ch") == ["ch", "us", "fr", "jp", "de"])
        #expect(StoreLookup.countries(first: "FR") == ["fr", "us", "jp", "de"])
        #expect(StoreLookup.countries(first: nil) == ["us", "fr", "jp", "de"])
        #expect(StoreLookup.countries(first: "XYZ") == ["us", "fr", "jp", "de"])
        #expect(StoreLookup.alpha2("FRA") == "fr")
        #expect(StoreLookup.alpha2("JPN") == "jp")
        #expect(StoreLookup.alpha2("us") == "us")
        #expect(StoreLookup.alpha2("QQQ") == nil)
    }
}

/// A value shared with a `@Sendable` closure, under a lock.
final class Locked<Value>: @unchecked Sendable {
    private let lock = NSLock()
    private var value: Value
    init(_ value: Value) { self.value = value }
    func withLock<T>(_ body: (inout Value) -> T) -> T { lock.lock(); defer { lock.unlock() }; return body(&value) }
}

@MainActor
@Suite("Update check")
struct UpdateCheckTests {
    struct Offline: Error {}

    func checker(installed: String = "1.0", testFlight: Bool = false,
                 fetch: @escaping @Sendable (URL) async throws -> Data) -> (UpdateChecker, UserDefaults) {
        let defaults = UserDefaults(suiteName: "update-tests-\(UUID().uuidString)")!
        let c = UpdateChecker(installed: installed, isTestFlight: testFlight, defaults: defaults)
        c.fetch = fetch
        c.storefront = { "fr" }
        c.osVersion = "18.2"
        return (c, defaults)
    }

    nonisolated static func found(_ version: String, minimumOS: String = "18.0") -> Data {
        LookupTests.reply(#"{"bundleId": "us.poulpe.haprevival", "version": "\#(version)", "minimumOsVersion": "\#(minimumOS)"}"#)
    }

    @Test func aNewerVersionIsAnnounced() async {
        let (c, _) = checker { _ in Self.found("1.1") }
        await c.check()
        #expect(c.status == .available("1.1"))
    }

    @Test func theSameOrAnOlderVersionIsUpToDate() async {
        let (c, _) = checker(installed: "1.2") { _ in Self.found("1.1") }
        await c.check()
        #expect(c.status == .upToDate)
    }

    @Test func aVersionThisIOSCannotInstallIsNotAnnounced() async {
        let (c, _) = checker { _ in Self.found("2.0", minimumOS: "19.0") }
        await c.check()
        #expect(c.status == .upToDate)
    }

    @Test func offlineIsNeverAnUpdate() async {
        let calls = Locked(0)
        let (c, defaults) = checker { _ in calls.withLock { $0 += 1 }; throw Offline() }
        await c.check()
        #expect(c.status == .failed)
        #expect(calls.withLock { $0 } == 1)  // no point asking four storefronts offline
        #expect(defaults.object(forKey: UpdateChecker.lastCheckKey) == nil)
        await c.check(silent: true)
        #expect(c.status == .failed)  // a silent check leaves what was shown
    }

    @Test func aSilentCheckThatFailsShowsNothing() async {
        let (c, _) = checker { _ in throw Offline() }
        await c.checkIfDue()
        #expect(c.status == .idle)
    }

    @Test func aMalformedReplyMovesOnToTheNextStorefront() async {
        let asked = Locked<[String]>([])
        let (c, _) = checker { url in
            let country = URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "country" }?.value ?? ""
            asked.withLock { $0.append(country) }
            return country == "fr" ? Data("garbage".utf8) : (country == "us" ? LookupTests.reply("", count: 0) : Self.found("1.3"))
        }
        await c.check()
        #expect(c.status == .available("1.3"))
        #expect(asked.withLock { $0 } == ["fr", "us", "jp"])
    }

    @Test func notOnAnyStorefrontIsNotPublished() async {
        let (c, defaults) = checker { _ in LookupTests.reply("", count: 0) }
        await c.check()
        #expect(c.status == .notPublished)
        #expect(defaults.object(forKey: UpdateChecker.lastCheckKey) != nil)
    }

    @Test func atLaunchOnceADayAtMost() async {
        let calls = Locked(0)
        let (c, defaults) = checker { _ in calls.withLock { $0 += 1 }; return Self.found("1.0") }
        await c.checkIfDue()
        await c.checkIfDue()
        #expect(calls.withLock { $0 } == 1)
        defaults.set(Date().addingTimeInterval(-25 * 3600), forKey: UpdateChecker.lastCheckKey)
        await c.checkIfDue()
        #expect(calls.withLock { $0 } == 2)
    }

    @Test func aTestFlightBuildPointsToTestFlightAndAsksNothing() async {
        let calls = Locked(0)
        let (c, _) = checker(testFlight: true) { _ in calls.withLock { $0 += 1 }; return Self.found("9.0") }
        #expect(c.status == .testFlight)
        await c.check()
        await c.checkIfDue()
        #expect(c.status == .testFlight)
        #expect(calls.withLock { $0 } == 0)
    }

    @Test func aBuildRunFromXcodeIsNotTakenForTestFlight() {
        #expect(UpdateChecker.installedFromTestFlight == false)
    }
}

@Suite("Demo mode")
struct DemoModeTests {
    @Test func theBundledLibraryIsThere() throws {
        let res = try #require(DemoMode.resources)
        let covers = try FileManager.default.contentsOfDirectory(atPath: res.appendingPathComponent("covers").path)
        #expect(covers.count >= 12)
        #expect(FileManager.default.fileExists(atPath: res.appendingPathComponent("hdd_browse.db").path))
    }

    @Test func bootsAndServesEverythingWithoutNetwork() async throws {
        let demo = try DemoMode.makePlayer()
        let connection = HAPConnection(host: DemoPlayer.host, transport: demo, gate: RequestGate(writePause: .zero))
        let client = HAPClient(connection: connection)
        #expect(try await client.systemInfo().model == DemoPlayer.model)
        #expect(try await client.powerStatus() == "active")
        let np = try await client.nowPlaying()
        #expect(np.state == .playing && np.hasContent && np.listCount > 1)
        #expect(np.background != nil)

        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("demo-copy-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: dir) }
        let database = PlayerDatabase(connection: connection, directory: dir)
        let result = try await database.sync()
        #expect(result.fullDownloads == 1)
        let reader = try LibraryReader(url: await database.fileURL, base: connection.baseURL)
        let albums = try await reader.albums()
        #expect(albums.count >= 12)
        #expect(try await reader.playlists().count >= 2)
        #expect(try await !reader.favorites().isEmpty)
        #expect(try await !reader.recentlyPlayed().isEmpty)
        // Every album's cover and thumbnail is in the app.
        for album in albums {
            let cover = try await connection.getData(try #require(album.imageURL))
            #expect(cover.count > 10_000, "\(album.name)")
            #expect(try await reader.thumbnail(albumID: album.id) != nil)
        }
        // The names are the invented ones.
        #expect(albums.contains { $0.name == "Copper Skies" && $0.artistName == "Ines Morow" })
    }

    @Test func theDemoHostCannotBeAReachableAddress() {
        #expect(DemoPlayer.host.hasSuffix(".invalid"))
    }
}
