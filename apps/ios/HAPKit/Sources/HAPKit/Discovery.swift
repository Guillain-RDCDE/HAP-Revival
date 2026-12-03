import Foundation
import Network
#if canImport(Darwin)
import Darwin
#endif

/// A player found on the network.
public struct DiscoveredPlayer: Sendable, Hashable, Identifiable {
    public var host: String
    public var model: String
    public var name: String
    public var via: Method

    public enum Method: String, Sendable {
        case bonjour, ssdp, scan, manual
    }

    public var id: String { host }

    public init(host: String, model: String, name: String = "", via: Method) {
        self.host = host
        self.model = model
        self.name = name
        self.via = via
    }
}

/// Finding the player on the LAN, three ways, each confirmed by asking the
/// candidate who it is (`getSystemInformation`, model must say HAP):
///
/// 1. **Bonjour** — the player advertises `_spotify-connect._tcp` on its API
///    port. Works on any iPhone with Local Network permission.
/// 2. **SSDP** — `M-SEARCH` to 239.255.255.250:1900; the player answers with
///    `SERVER: … Sony-HAP/1.0`. On a device this needs Apple's multicast
///    entitlement, so it quietly finds nothing without it.
/// 3. **Subnet scan** — every host of the phone's /24 probed on port 60200,
///    the method HAP Sync's "Auto-detect" uses.
public enum PlayerDiscovery {
    // MARK: Identify

    /// Ask `host` whether it is a HAP. Nil if not, or if it does not answer.
    public static func identify(host: String, via: DiscoveredPlayer.Method, timeout: TimeInterval = 6) async -> DiscoveredPlayer? {
        let client = HAPClient(connection: HAPConnection(host: host))
        guard let info = try? await client.systemInfo(priority: .interactive, timeout: timeout), info.isHAP else {
            return nil
        }
        return DiscoveredPlayer(host: host, model: info.model, name: info.name, via: via)
    }

    // MARK: SSDP

    public static let ssdpMessage =
        "M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\nST: ssdp:all\r\n\r\n"

    /// Lower-cased header map of one SSDP reply.
    public static func parseSSDPHeaders(_ text: String) -> [String: String] {
        var out: [String: String] = [:]
        for line in text.split(whereSeparator: \.isNewline) {
            guard let colon = line.firstIndex(of: ":") else { continue }
            let key = line[..<colon].trimmingCharacters(in: .whitespaces).lowercased()
            let value = line[line.index(after: colon)...].trimmingCharacters(in: .whitespaces)
            out[key] = value
        }
        return out
    }

    /// The host of a HAP's SSDP reply, or nil when the reply is someone else's.
    public static func hapHost(fromSSDP text: String, sender: String) -> String? {
        guard text.contains("Sony-HAP") else { return nil }
        let headers = parseSSDPHeaders(text)
        if let location = headers["location"], let host = URL(string: location)?.host, !host.isEmpty {
            return host
        }
        return sender
    }

    /// Send one M-SEARCH and collect the HAP hosts that answer within `wait`.
    public static func ssdpSearch(wait: TimeInterval = 2.5) async -> [String] {
        await Task.detached(priority: .userInitiated) { blockingSSDPSearch(wait: wait) }.value
    }

    private static func blockingSSDPSearch(wait: TimeInterval) -> [String] {
        let fd = socket(AF_INET, SOCK_DGRAM, IPPROTO_UDP)
        guard fd >= 0 else { return [] }
        defer { close(fd) }
        var ttl: UInt8 = 2
        setsockopt(fd, IPPROTO_IP, IP_MULTICAST_TTL, &ttl, socklen_t(MemoryLayout<UInt8>.size))
        var tv = timeval(tv_sec: 0, tv_usec: 300_000)
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &tv, socklen_t(MemoryLayout<timeval>.size))

        var dest = sockaddr_in()
        dest.sin_family = sa_family_t(AF_INET)
        dest.sin_port = in_port_t(1900).bigEndian
        inet_pton(AF_INET, "239.255.255.250", &dest.sin_addr)
        let message = Array(ssdpMessage.utf8)
        let sent = withUnsafePointer(to: &dest) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                sendto(fd, message, message.count, 0, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard sent > 0 else { return [] }  // no multicast entitlement, or no network

        var hosts: [String] = []
        let deadline = Date().addingTimeInterval(wait)
        var buffer = [UInt8](repeating: 0, count: 4096)
        while Date() < deadline {
            var from = sockaddr_in()
            var fromLen = socklen_t(MemoryLayout<sockaddr_in>.size)
            let n = withUnsafeMutablePointer(to: &from) { ptr in
                ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                    recvfrom(fd, &buffer, buffer.count, 0, $0, &fromLen)
                }
            }
            guard n > 0 else { continue }
            var addr = from.sin_addr
            var text = [CChar](repeating: 0, count: Int(INET_ADDRSTRLEN))
            inet_ntop(AF_INET, &addr, &text, socklen_t(INET_ADDRSTRLEN))
            let sender = String(decoding: text.prefix { $0 != 0 }.map { UInt8(bitPattern: $0) }, as: UTF8.self)
            let reply = String(decoding: buffer[0..<n], as: UTF8.self)
            if let host = hapHost(fromSSDP: reply, sender: sender), !hosts.contains(host) {
                hosts.append(host)
            }
        }
        return hosts
    }

    // MARK: Bonjour

    /// Hosts advertising `_spotify-connect._tcp` (the player does, on port 60200).
    /// Other Spotify Connect speakers turn up too; `identify` weeds them out.
    public static func bonjourHosts(wait: TimeInterval = 3) async -> [String] {
        let browser = NWBrowser(for: .bonjour(type: "_spotify-connect._tcp", domain: nil), using: .tcp)
        let queue = DispatchQueue(label: "hap.bonjour")
        let endpoints = await withCheckedContinuation { (c: CheckedContinuation<[NWEndpoint], Never>) in
            let box = OnceBox<[NWEndpoint]>(c)
            browser.browseResultsChangedHandler = { results, _ in
                box.latest = results.map(\.endpoint)
            }
            browser.stateUpdateHandler = { state in
                if case .failed = state { box.finish(box.latest ?? []) }
            }
            browser.start(queue: queue)
            queue.asyncAfter(deadline: .now() + wait) {
                browser.cancel()
                box.finish(box.latest ?? [])
            }
        }
        var hosts: [String] = []
        for endpoint in endpoints {
            if let host = await resolve(endpoint), !hosts.contains(host) { hosts.append(host) }
        }
        return hosts
    }

    /// The IPv4 address behind a Bonjour service, by opening (and closing) a connection.
    static func resolve(_ endpoint: NWEndpoint) async -> String? {
        let params = NWParameters.tcp
        if let ip = params.defaultProtocolStack.internetProtocol as? NWProtocolIP.Options {
            ip.version = .v4
        }
        let connection = NWConnection(to: endpoint, using: params)
        let queue = DispatchQueue(label: "hap.resolve")
        return await withCheckedContinuation { (c: CheckedContinuation<String?, Never>) in
            let box = OnceBox<String?>(c)
            connection.stateUpdateHandler = { state in
                switch state {
                case .ready:
                    var host: String?
                    if case .hostPort(let h, _) = connection.currentPath?.remoteEndpoint {
                        host = Self.describe(h)
                    }
                    connection.cancel()
                    box.finish(host)
                case .failed, .cancelled:
                    box.finish(nil)
                default: break
                }
            }
            connection.start(queue: queue)
            queue.asyncAfter(deadline: .now() + 4) {
                connection.cancel()
                box.finish(nil)
            }
        }
    }

    static func describe(_ host: NWEndpoint.Host) -> String {
        switch host {
        case .ipv4(let a): return "\(a)".components(separatedBy: "%").first ?? "\(a)"
        case .ipv6(let a): return "\(a)".components(separatedBy: "%").first ?? "\(a)"
        case .name(let n, _): return n
        @unknown default: return "\(host)"
        }
    }

    // MARK: Subnet scan

    /// This device's IPv4 addresses on Wi-Fi / Ethernet, as "a.b.c." prefixes.
    public static func localSubnetPrefixes() -> [String] {
        var prefixes: [String] = []
        var ifaddr: UnsafeMutablePointer<ifaddrs>?
        guard getifaddrs(&ifaddr) == 0, let first = ifaddr else { return [] }
        defer { freeifaddrs(ifaddr) }
        for ptr in sequence(first: first, next: { $0.pointee.ifa_next }) {
            let ifa = ptr.pointee
            guard let addr = ifa.ifa_addr, addr.pointee.sa_family == UInt8(AF_INET) else { continue }
            let name = String(cString: ifa.ifa_name)
            guard name.hasPrefix("en") else { continue }  // Wi-Fi and Ethernet, not cellular or VPN
            var host = [CChar](repeating: 0, count: Int(NI_MAXHOST))
            getnameinfo(addr, socklen_t(addr.pointee.sa_len), &host, socklen_t(host.count), nil, 0, NI_NUMERICHOST)
            let ip = String(decoding: host.prefix { $0 != 0 }.map { UInt8(bitPattern: $0) }, as: UTF8.self)
            if let prefix = subnetPrefix(of: ip), !prefixes.contains(prefix) { prefixes.append(prefix) }
        }
        return prefixes
    }

    /// "192.168.1.42" → "192.168.1." (private ranges only: scanning a public /24 is never what anyone wants).
    public static func subnetPrefix(of ip: String) -> String? {
        let parts = ip.split(separator: ".").compactMap { Int($0) }
        guard parts.count == 4 else { return nil }
        let isPrivate = parts[0] == 10 || (parts[0] == 172 && (16...31).contains(parts[1]))
            || (parts[0] == 192 && parts[1] == 168)
        guard isPrivate else { return nil }
        return "\(parts[0]).\(parts[1]).\(parts[2])."
    }

    /// Hosts in the given /24s with the API port open. Many hosts at once —
    /// each is a different machine, so this is not the serialisation trap,
    /// which is about many requests to one player.
    public static func scan(prefixes: [String], port: Int = HAPPort.api, width: Int = 48, timeout: TimeInterval = 0.6) async -> [String] {
        let hosts = prefixes.flatMap { p in (1...254).map { p + String($0) } }
        var open: [String] = []
        var index = 0
        await withTaskGroup(of: (String, Bool).self) { group in
            func addNext() {
                guard index < hosts.count else { return }
                let host = hosts[index]
                index += 1
                group.addTask { (host, await tcpOpen(host: host, port: port, timeout: timeout)) }
            }
            for _ in 0..<min(width, hosts.count) { addNext() }
            for await (host, isOpen) in group {
                if isOpen { open.append(host) }
                addNext()
            }
        }
        return open.sorted { $0.localizedStandardCompare($1) == .orderedAscending }
    }

    static func tcpOpen(host: String, port: Int, timeout: TimeInterval) async -> Bool {
        guard let nwPort = NWEndpoint.Port(rawValue: UInt16(port)) else { return false }
        let connection = NWConnection(host: NWEndpoint.Host(host), port: nwPort, using: .tcp)
        let queue = DispatchQueue(label: "hap.scan")
        return await withCheckedContinuation { (c: CheckedContinuation<Bool, Never>) in
            let box = OnceBox<Bool>(c)
            connection.stateUpdateHandler = { state in
                switch state {
                case .ready: connection.cancel(); box.finish(true)
                case .failed, .waiting: connection.cancel(); box.finish(false)
                default: break
                }
            }
            connection.start(queue: queue)
            queue.asyncAfter(deadline: .now() + timeout) {
                connection.cancel()
                box.finish(false)
            }
        }
    }

    // MARK: All of it

    /// Bonjour, then SSDP, then (only if both found nothing) a subnet scan.
    /// Candidates are identified one at a time.
    public static func discover(includeScan: Bool = true, onFound: (@Sendable (DiscoveredPlayer) async -> Void)? = nil) async -> [DiscoveredPlayer] {
        var found: [DiscoveredPlayer] = []
        func consider(_ hosts: [String], via: DiscoveredPlayer.Method) async {
            for host in hosts where !found.contains(where: { $0.host == host }) {
                if let player = await identify(host: host, via: via) {
                    found.append(player)
                    await onFound?(player)
                }
            }
        }
        await consider(await bonjourHosts(), via: .bonjour)
        await consider(await ssdpSearch(), via: .ssdp)
        if includeScan && found.isEmpty {
            await consider(await scan(prefixes: localSubnetPrefixes()), via: .scan)
        }
        return found
    }
}

/// Resumes a continuation exactly once, whichever callback gets there first.
final class OnceBox<T: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var continuation: CheckedContinuation<T, Never>?
    private var _latest: T?

    init(_ continuation: CheckedContinuation<T, Never>) {
        self.continuation = continuation
    }

    var latest: T? {
        get { lock.withLock { _latest } }
        set { lock.withLock { _latest = newValue } }
    }

    func finish(_ value: T) {
        lock.lock()
        let c = continuation
        continuation = nil
        lock.unlock()
        c?.resume(returning: value)
    }
}
