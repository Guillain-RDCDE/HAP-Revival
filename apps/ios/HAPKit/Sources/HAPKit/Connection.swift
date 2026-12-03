import Foundation

/// The ports the player listens on (docs/03-network-api.md).
public enum HAPPort {
    /// JSON-RPC ScalarWebAPI, the contentdb / contentplayer REST surfaces and cover art.
    public static let api = 60200
    /// UPnP device description (`/hap.xml`).
    public static let upnp = 60100
    /// The original track files, track art and album icons.
    public static let files = 60400
}

/// Timeouts, chosen from measurements rather than habit (docs/16-gotchas.md §7).
public enum HAPTimeouts {
    /// A JSON-RPC control call. These answer in well under a second; a long
    /// ceiling only matters when the call waits behind a slow listing on the
    /// player's side.
    public static let control: TimeInterval = 30
    /// Anything scoped by id under contentdb: sub-second, but cold starts happen.
    public static let scoped: TimeInterval = 90
    /// An unfiltered root listing: 28–122 s measured on one 78 000-track
    /// library, and it grows with the catalogue. This is the first attempt's
    /// deadline only; it doubles on each retry.
    public static let rootListing: TimeInterval = 150
    /// Queue starts and playlist edits. Most answer in under a second, but
    /// `updatePlaylist` took 20–26 s on a Z1ES (2026-12-02) and a quick-play
    /// sometimes 25–30 s: a short deadline would report a failure for an edit
    /// the player then makes.
    public static let listWrite: TimeInterval = 90
    /// Artwork: ~0.2 s on the player.
    public static let artwork: TimeInterval = 20
}

/// A connection to one player: its address plus the single request line.
///
/// Every request to the player — JSON-RPC, REST and artwork — goes through
/// `gate`, so two can never overlap, whichever part of the app sends them.
public final class HAPConnection: Sendable {
    public let host: String
    public let port: Int
    public let transport: HTTPTransport
    public let gate: RequestGate
    /// Sent as `x-hap-device-id` on JSON-RPC calls that need it.
    public let clientID: String
    /// Identical reads in flight at once share one request.
    let coalescer = ReadCoalescer()

    public init(
        host: String,
        port: Int = HAPPort.api,
        transport: HTTPTransport = URLSessionTransport(),
        gate: RequestGate? = nil,
        clientID: String = "HAP-Revival:1.0:ios"
    ) {
        self.host = host
        self.port = port
        self.transport = transport
        self.gate = gate ?? RequestGate.shared(for: host, port: port)
        self.clientID = clientID
    }

    public var baseURL: URL { URL(string: "http://\(Self.hostForURL(host)):\(port)")! }

    /// IPv6 literals need brackets in a URL.
    static func hostForURL(_ host: String) -> String {
        host.contains(":") && !host.hasPrefix("[") ? "[\(host)]" : host
    }

    // MARK: JSON-RPC

    /// Build the POST for one ScalarWebAPI call.
    ///
    /// The envelope is `{"method", "id": 1, "params", "version"}`, plus the
    /// top-level `data` string the playlist methods carry next to `params`.
    /// No `Expect: 100-continue` (the player answers 417, gotcha 2) — URLSession
    /// never sends it, and the tests check it stays that way.
    /// `x-hap-device-id` is optional: it makes a `netService:` browse fail (gotcha 6).
    public func rpcRequest(
        service: String, method: String, version: String, params: [JSON], data: String? = nil,
        sendClientID: Bool = true, timeout: TimeInterval = HAPTimeouts.control
    ) -> URLRequest {
        var envelope: [String: JSON] = [
            "method": .string(method), "id": 1, "params": .array(params), "version": .string(version),
        ]
        if let data { envelope["data"] = .string(data) }
        var request = URLRequest(url: baseURL.appendingPathComponent("sony/\(service)"))
        request.httpMethod = "POST"
        request.timeoutInterval = timeout
        request.httpBody = PayloadDecoding.data(from: .object(envelope))
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        if sendClientID { request.setValue(clientID, forHTTPHeaderField: "x-hap-device-id") }
        return request
    }

    /// Make one JSON-RPC call and return its `result`, unwrapped from the
    /// one-element list the player always wraps it in.
    ///
    /// Note the unwrap: tests and callers must agree on it, which is exactly
    /// the contract a fake once got wrong (docs/16-gotchas.md, "green tests").
    @discardableResult
    public func rpc(
        _ service: String, _ method: String, version: String, params: [JSON] = [], data: String? = nil,
        priority: RequestPriority = .normal, isWrite: Bool = false, sendClientID: Bool = true,
        timeout: TimeInterval = HAPTimeouts.control
    ) async throws -> JSON {
        let request = rpcRequest(
            service: service, method: method, version: version, params: params, data: data,
            sendClientID: sendClientID, timeout: timeout)
        let transport = self.transport
        let (body, status) = try await gate.run(priority: priority, isWrite: isWrite) {
            try await transport.send(request)
        }
        guard status == 200 else {
            throw HAPError.http(status, "\(method) on /sony/\(service)")
        }
        let reply = try PayloadDecoding.json(from: body)
        if case .array(let err) = reply["error"], !err.isEmpty {
            throw HAPError.method(
                code: err[0].int ?? -1, message: err.count > 1 ? (err[1].string ?? "") : "", method: method)
        } else if !reply["error"].isNull {
            throw HAPError.method(code: -1, message: reply["error"].string ?? "error", method: method)
        }
        let result = reply["result"]
        if case .array(let items) = result, items.count == 1 { return items[0] }
        return result
    }

    // MARK: REST (contentdb, contentplayer)

    public func restURL(_ path: String, query: [String: String] = [:]) -> URL {
        var components = URLComponents(url: baseURL, resolvingAgainstBaseURL: false)!
        components.path = path.hasPrefix("/") ? path : "/" + path
        if !query.isEmpty {
            components.queryItems = query.sorted { $0.key < $1.key }.map { URLQueryItem(name: $0.key, value: $0.value) }
        }
        return components.url!
    }

    /// GET a REST path and parse its JSON. An unknown id answers `200 {}` on
    /// this player, not 404 — callers read "missing" from the body.
    public func getJSON(
        _ url: URL, priority: RequestPriority = .normal, timeout: TimeInterval = HAPTimeouts.scoped
    ) async throws -> JSON {
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = timeout
        let reply = try await read(request, priority: priority)
        guard reply.status == 200 else { throw HAPError.http(reply.status, url.path) }
        return try PayloadDecoding.json(from: reply.data)
    }

    /// POST a plain JSON body to a REST path (the push subscription, favourites).
    @discardableResult
    public func postJSON(
        _ url: URL, body: JSON, priority: RequestPriority = .normal, timeout: TimeInterval = HAPTimeouts.control
    ) async throws -> JSON {
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.timeoutInterval = timeout
        request.httpBody = PayloadDecoding.data(from: body)
        let transport = self.transport
        let finalRequest = request
        let (data, status) = try await gate.run(priority: priority, isWrite: true) {
            try await transport.send(finalRequest)
        }
        guard status == 200 else { throw HAPError.http(status, url.path) }
        return data.isEmpty ? .null : ((try? PayloadDecoding.json(from: data)) ?? .null)
    }

    /// Raw bytes (artwork). Waits in the same line as everything else, at the
    /// priority given — artwork defaults to the back of the queue.
    public func getData(
        _ url: URL, priority: RequestPriority = .background, timeout: TimeInterval = HAPTimeouts.artwork
    ) async throws -> Data {
        var request = URLRequest(url: url)
        request.timeoutInterval = timeout
        // A cover that scrolled away while it waited leaves the line (cancellation);
        // one already sent is read to the end.
        let reply = try await read(request, priority: priority)
        guard reply.status == 200 else { throw HAPError.http(reply.status, url.path) }
        return reply.data
    }

    /// A GET through the line, shared with any identical GET already waiting or
    /// running (same URL: one request to the player, every caller gets the
    /// answer). A caller asking more urgently promotes the waiting request.
    public func read(_ request: URLRequest, priority: RequestPriority) async throws -> HTTPReply {
        let key = request.url?.absoluteString ?? ""
        let gate = self.gate, transport = self.transport
        let (id, task, isNew) = await coalescer.join(key: key) {
            Task { try await gate.run(priority: priority, isWrite: false, key: key) { try await transport.exchange(request) } }
        }
        if !isNew { await gate.promote(key: key, to: priority) }
        let coalescer = self.coalescer
        let result = await withTaskCancellationHandler {
            await task.result
        } onCancel: {
            Task { await coalescer.leave(key: key, id: id) }
        }
        await coalescer.finish(key: key, id: id)
        return try result.get()
    }

    /// A GET that is never shared (a byte range of the library download), with
    /// extra headers.
    public func fetch(
        _ url: URL, headers: [String: String] = [:], priority: RequestPriority, timeout: TimeInterval
    ) async throws -> HTTPReply {
        var request = URLRequest(url: url)
        request.timeoutInterval = timeout
        for (k, v) in headers { request.setValue(v, forHTTPHeaderField: k) }
        let transport = self.transport
        let final = request
        return try await gate.run(priority: priority, isWrite: false) { try await transport.exchange(final) }
    }

    /// Rewrite a URL the player gave us so it points at the address we actually
    /// use. The player builds absolute URLs from its own idea of its address
    /// (and the mock from the Host header), which is not always reachable from
    /// the phone (a NAT'd test rig, a renamed host).
    public func localize(_ url: URL) -> URL {
        guard var c = URLComponents(url: url, resolvingAgainstBaseURL: false) else { return url }
        c.host = host
        // URLs on the API port follow the port we really use (a relay, the mock
        // on another port); the file server's port is left as the player gave it.
        if c.port == nil || c.port == HAPPort.api { c.port = port }
        return c.url ?? url
    }
}

/// Identical GETs share one trip to the player.
///
/// Each key holds the one task doing the request and how many callers wait for
/// it. When every caller has given up before the request was sent, the task is
/// cancelled, which takes it out of the line; once sent it runs to the end.
actor ReadCoalescer {
    private struct Entry {
        let id: Int
        let task: Task<HTTPReply, Error>
        var interest: Int
    }

    private var entries: [String: Entry] = [:]
    private var counter = 0
    /// Instrumentation: callers served by a request someone else had asked for.
    private(set) var joined = 0

    func join(key: String, make: () -> Task<HTTPReply, Error>) -> (id: Int, task: Task<HTTPReply, Error>, isNew: Bool) {
        if var e = entries[key] {
            e.interest += 1
            entries[key] = e
            joined += 1
            return (e.id, e.task, false)
        }
        counter += 1
        let task = make()
        entries[key] = Entry(id: counter, task: task, interest: 1)
        return (counter, task, true)
    }

    /// A caller was cancelled. The last one out cancels the request (harmless once sent).
    func leave(key: String, id: Int) {
        guard var e = entries[key], e.id == id else { return }
        e.interest -= 1
        if e.interest <= 0 {
            entries[key] = nil
            e.task.cancel()
        } else {
            entries[key] = e
        }
    }

    /// The request is over: the next caller starts a fresh one.
    func finish(key: String, id: Int) {
        if entries[key]?.id == id { entries[key] = nil }
    }
}
