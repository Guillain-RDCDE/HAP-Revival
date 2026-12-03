import Foundation
import Observation
import StoreKit
import UIKit

/// "Is a newer HAP Revival on the App Store?"
///
/// iOS does not let an app update itself: this only finds out, and the button
/// opens the App Store page, where the update is one tap (or happens by itself
/// with iOS's automatic updates). The question goes to Apple's public lookup
/// service with the app's bundle id and a country code, nothing else: no
/// identifier, no account, no library data (docs/PRIVACY.md).
///
/// It checks quietly at launch at most once a day, and on demand from
/// Settings. Offline, a timeout or a reply it cannot read never announces an
/// update; only a store version strictly above the installed one, for this
/// bundle id and installable on this iOS, does.
enum StoreLookup {
    static let appID = "6841986729"
    static let bundleID = "us.poulpe.haprevival"
    static let storePage = URL(string: "itms-apps://apps.apple.com/app/id\(appID)")!
    static let testFlight = URL(string: "itms-beta://")!
    /// TestFlight's own App Store page, when the TestFlight app is not installed.
    static let testFlightStorePage = URL(string: "itms-apps://apps.apple.com/app/id899247664")!
    /// Storefronts tried after the device's own, in this order.
    static let fallbackCountries = ["us", "fr", "jp", "de"]

    struct Release: Equatable, Sendable {
        var version: String
        var minimumOS: String?
    }

    enum Answer: Equatable, Sendable {
        case found(Release)
        case notFound
    }

    struct Malformed: Error {}

    static func url(country: String) -> URL {
        var c = URLComponents(string: "https://itunes.apple.com/lookup")!
        c.queryItems = [URLQueryItem(name: "bundleId", value: bundleID), URLQueryItem(name: "country", value: country)]
        return c.url!
    }

    /// Read a lookup reply. Throws when it is not the lookup's JSON at all;
    /// `notFound` when it is, but holds no release of this app.
    static func parse(_ data: Data, bundleID: String = bundleID) throws -> Answer {
        guard let root = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let results = root["results"] as? [Any] else { throw Malformed() }
        for case let item as [String: Any] in results {
            guard (item["bundleId"] as? String) == bundleID,
                  let version = item["version"] as? String, !AppVersion.components(version).isEmpty else { continue }
            return .found(Release(version: version, minimumOS: item["minimumOsVersion"] as? String))
        }
        return .notFound
    }

    /// The countries to ask, the device's storefront first, each once.
    static func countries(first: String?) -> [String] {
        var out: [String] = []
        for c in [first].compactMap({ $0?.lowercased() }) + fallbackCountries where c.count == 2 && !out.contains(c) {
            out.append(c)
        }
        return out
    }

    /// An App Store storefront code ("FRA", alpha-3) as the lookup wants it ("fr").
    static func alpha2(_ code: String) -> String? {
        if code.count == 2 { return code.lowercased() }
        guard let region = Locale(identifier: "und_" + code.uppercased()).region?.identifier, region.count == 2 else { return nil }
        return region.lowercased()
    }
}

/// Version strings compared number by number: "1.10" > "1.9", "1.0" == "1.0.0",
/// "2.0b1" reads as 2.0. A part without digits counts as 0.
enum AppVersion {
    static func components(_ version: String) -> [Int] {
        let parts = version.trimmingCharacters(in: .whitespaces).split(separator: ".", omittingEmptySubsequences: false)
        guard !version.trimmingCharacters(in: .whitespaces).isEmpty else { return [] }
        return parts.map { Int($0.prefix { $0.isNumber }) ?? 0 }
    }

    static func compare(_ a: String, _ b: String) -> ComparisonResult {
        var x = components(a), y = components(b)
        let n = max(x.count, y.count)
        x += Array(repeating: 0, count: n - x.count)
        y += Array(repeating: 0, count: n - y.count)
        for (p, q) in zip(x, y) where p != q { return p < q ? .orderedAscending : .orderedDescending }
        return .orderedSame
    }

    static func isNewer(_ candidate: String, than installed: String) -> Bool {
        !components(candidate).isEmpty && compare(candidate, installed) == .orderedDescending
    }
}

@MainActor
@Observable
final class UpdateChecker {
    enum Status: Equatable {
        case idle
        case checking
        case upToDate
        case available(String)
        /// No storefront knows the app yet (before its first release).
        case notPublished
        case failed
        /// Installed from TestFlight: updates come through TestFlight.
        case testFlight
    }

    static let shared = UpdateChecker()
    static let lastCheckKey = "update.lastCheck"
    static let interval: TimeInterval = 24 * 3600

    private(set) var status: Status
    let installed: String
    let build: String
    let isTestFlight: Bool
    /// The request, replaceable in tests. Must time out on its own.
    var fetch: @Sendable (URL) async throws -> Data = UpdateChecker.download
    var storefront: @Sendable () async -> String? = UpdateChecker.deviceStorefront
    var osVersion: String = UIDevice.current.systemVersion
    private let defaults: UserDefaults

    init(installed: String? = nil, isTestFlight: Bool? = nil, defaults: UserDefaults = .standard) {
        let info = Bundle.main.infoDictionary ?? [:]
        self.installed = installed ?? (info["CFBundleShortVersionString"] as? String ?? "1.0")
        build = info["CFBundleVersion"] as? String ?? ""
        self.isTestFlight = isTestFlight ?? Self.installedFromTestFlight
        self.defaults = defaults
        status = self.isTestFlight ? .testFlight : .idle
        #if DEBUG
        // `-HAPStoreVersion 1.1` (debug builds only): as if the App Store had that version, to see the rows.
        if let v = LaunchOptions.value("-HAPStoreVersion") {
            fetch = { _ in Data(#"{"resultCount":1,"results":[{"bundleId":"us.poulpe.haprevival","version":"\#(v)"}]}"#.utf8) }
            defaults.removeObject(forKey: Self.lastCheckKey)
        }
        #endif
    }

    var lastCheck: Date? { defaults.object(forKey: Self.lastCheckKey) as? Date }

    /// At launch: once a day at most, and silently (a failure shows nothing).
    func checkIfDue(now: Date = Date()) async {
        guard !isTestFlight else { return }
        if let last = lastCheck, now.timeIntervalSince(last) < Self.interval, last <= now { return }
        await check(silent: true)
    }

    /// Settings › Check for updates.
    func check(silent: Bool = false) async {
        guard !isTestFlight else { status = .testFlight; return }
        guard status != .checking else { return }
        let before = status
        status = .checking
        var answered = false
        for country in StoreLookup.countries(first: await storefront()) {
            guard let data = try? await fetch(StoreLookup.url(country: country)) else {
                // Offline or timed out: asking the next storefront would only wait again.
                break
            }
            guard let answer = try? StoreLookup.parse(data) else { continue }
            answered = true
            if case .found(let release) = answer {
                defaults.set(Date(), forKey: Self.lastCheckKey)
                let installable = release.minimumOS.map { AppVersion.compare($0, osVersion) != .orderedDescending } ?? true
                status = AppVersion.isNewer(release.version, than: installed) && installable ? .available(release.version) : .upToDate
                return
            }
        }
        if answered {
            defaults.set(Date(), forKey: Self.lastCheckKey)
            status = .notPublished
        } else {
            status = silent ? (before == .checking ? .idle : before) : .failed
        }
    }

    func openStore() {
        UIApplication.shared.open(StoreLookup.storePage)
    }

    func openTestFlight() {
        UIApplication.shared.open(StoreLookup.testFlight) { opened in
            if !opened { UIApplication.shared.open(StoreLookup.testFlightStorePage) }
        }
    }

    // MARK: The real request and the real environment

    nonisolated static func download(_ url: URL) async throws -> Data {
        var request = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 10)
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 10
        config.timeoutIntervalForResource = 15
        config.waitsForConnectivity = false
        config.urlCache = nil
        let session = URLSession(configuration: config)
        defer { session.finishTasksAndInvalidate() }
        let (data, response) = try await session.data(for: request)
        guard (response as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.badServerResponse) }
        return data
    }

    /// The App Store storefront of the device (cached by the system, no prompt),
    /// else the region the device is set to.
    nonisolated static func deviceStorefront() async -> String? {
        let store = await withTaskGroup(of: String?.self) { group in
            group.addTask { await Storefront.current.flatMap { StoreLookup.alpha2($0.countryCode) } }
            group.addTask { try? await Task.sleep(for: .seconds(2)); return nil }
            let first = await group.next() ?? nil
            group.cancelAll()
            return first
        }
        return store ?? Locale.current.region?.identifier.lowercased()
    }

    /// A TestFlight build: its receipt is a sandbox one, and unlike a build
    /// installed from Xcode it carries no provisioning profile.
    nonisolated static var installedFromTestFlight: Bool {
        #if targetEnvironment(simulator) || DEBUG
        return false
        #else
        // `appStoreReceiptURL`, read by key: the property is deprecated since iOS 18 in favour of
        // StoreKit 2's AppTransaction, which may ask the person to sign in to the App Store.
        let receipt = (Bundle.main.value(forKey: "appStoreReceiptURL") as? URL)?.lastPathComponent
        return receipt == "sandboxReceipt" && Bundle.main.path(forResource: "embedded", ofType: "mobileprovision") == nil
        #endif
    }
}
