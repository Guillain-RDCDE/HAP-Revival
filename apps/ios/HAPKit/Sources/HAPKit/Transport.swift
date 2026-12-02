import Foundation
import Synchronization

/// Everything that can go wrong talking to the player.
public enum HAPError: Error, Sendable, Equatable, LocalizedError {
    /// The request never completed; the text says why (no URLError behind it).
    case transport(String)
    /// The request never reached the player, sorted from the system's URLError.
    case network(NetworkFailure, String)
    /// The player answered with a non-200 HTTP status.
    case http(Int, String)
    /// A JSON-RPC `error: [code, message]`. `[1, "Any"]` is this device's generic
    /// refusal and is not a diagnosis (docs/16-gotchas.md §6).
    case method(code: Int, message: String, method: String)
    /// The reply was not what we can read.
    case decoding(String)
    /// The player refused for a reason we know in advance (e.g. editing an automatic playlist).
    case refused(String)

    public var errorDescription: String? {
        switch self {
        case .transport(let msg): return msg
        case .network(let failure, let msg): return "\(failure.rawValue): \(msg)"
        case .http(let code, let url): return "HTTP \(code) on \(url)"
        case .method(let code, let message, let method): return "\(method): [\(code), \(message)]"
        case .decoding(let msg): return msg
        case .refused(let msg): return msg
        }
    }

    /// True for the failures that mean "could not reach the player" rather than
    /// "the player said no".
    public var isUnreachable: Bool {
        switch self {
        case .transport, .network: return true
        default: return false
        }
    }

    /// `refused` texts that the app sorts into "not found" and "playlist changed".
    public static let playlistGoneMessage = "the playlist is no longer on the player"
    public static let playlistChangedMessage = "the playlist changed on the player while it was being filled"
}

/// How urgent a request is when it waits for its turn at the player.
///
/// The player handles one request at a time (docs/16-gotchas.md §3), so every
/// request waits in a single line. Priority only decides who goes next: a tap
/// on pause overtakes twenty queued cover thumbnails. A request already sent is
/// never interrupted, so background work is cut into requests that each take a
/// second or two at most (the library download goes in byte ranges).
public enum RequestPriority: Int, Sendable, Comparable, CaseIterable {
    case prefetch = 0    // covers of the whole library, album lists ahead of time
    case background = 1  // the library download, covers scrolling into view
    case normal = 2      // browsing, the now-playing poll
    case interactive = 3 // a person just tapped something

    public static func < (a: RequestPriority, b: RequestPriority) -> Bool { a.rawValue < b.rawValue }
}

/// One HTTP answer: body, status and the headers a download needs.
public struct HTTPReply: Sendable {
    public var data: Data
    public var status: Int
    public var headers: [String: String]

    public init(data: Data, status: Int, headers: [String: String] = [:]) {
        self.data = data
        self.status = status
        self.headers = headers
    }

    /// Case-insensitive header lookup.
    public func header(_ name: String) -> String? {
        let lower = name.lowercased()
        return headers.first { $0.key.lowercased() == lower }?.value
    }
}

/// One HTTP exchange. Abstracted so tests can replay recorded replies and
/// check the requests' shape and ordering.
public protocol HTTPTransport: Sendable {
    func send(_ request: URLRequest) async throws -> (Data, Int)
    /// The same with the reply's headers. Transports that do not know them answer none.
    func exchange(_ request: URLRequest) async throws -> HTTPReply
}

extension HTTPTransport {
    public func exchange(_ request: URLRequest) async throws -> HTTPReply {
        let (data, status) = try await send(request)
        return HTTPReply(data: data, status: status)
    }
}

/// The real transport: URLSession, one connection per host.
public final class URLSessionTransport: HTTPTransport {
    private let session: URLSession

    public init() {
        let config = URLSessionConfiguration.ephemeral
        // One connection per host: the player serialises anyway, and a second
        // socket only invites URLSession to pipeline behind our back.
        config.httpMaximumConnectionsPerHost = 1
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        config.urlCache = nil
        config.waitsForConnectivity = false
        // Per-request timeouts are set on each URLRequest; this is only the ceiling.
        config.timeoutIntervalForResource = 3600
        session = URLSession(configuration: config)
    }

    public func send(_ request: URLRequest) async throws -> (Data, Int) {
        let reply = try await exchange(request)
        return (reply.data, reply.status)
    }

    public func exchange(_ request: URLRequest) async throws -> HTTPReply {
        do {
            let (data, response) = try await session.data(for: request)
            let http = response as? HTTPURLResponse
            var headers: [String: String] = [:]
            for (k, v) in http?.allHeaderFields ?? [:] {
                if let k = k as? String, let v = v as? String { headers[k] = v }
            }
            return HTTPReply(data: data, status: http?.statusCode ?? 0, headers: headers)
        } catch let error as URLError {
            throw HAPError.network(NetworkFailure(error), "URLError \(error.code.rawValue): \(error.localizedDescription)")
        }
    }
}

/// The single line every request to one player waits in.
///
/// - One request at a time, never two (the serialisation trap, gotcha 3).
/// - Highest priority first, then first come, first served.
/// - A request that is still waiting can be cancelled: it leaves the line and
///   the player never sees it. A request already sent is never cancelled — the
///   player would go on working on it while we sent the next one, which is
///   exactly the overlap the line exists to prevent. Its answer is read and
///   dropped.
/// - A waiting request can be promoted (`promote(key:to:)`): a cover the person
///   now looks at overtakes the prefetch that queued it first.
/// - Writes are paced: at least `writePause` between the end of one write and
///   the start of the next. Back-to-back `updatePlaylist` calls knocked the
///   player over after four tracks; Sony's own page waits 400 ms.
public actor RequestGate {
    private struct Waiter {
        let id: Int
        var priority: RequestPriority
        let key: String?
        let continuation: CheckedContinuation<Void, Error>
    }

    private var busy = false
    private var waiters: [Waiter] = []
    private var counter = 0
    private var lastWriteEnd: ContinuousClock.Instant?
    public let writePause: Duration

    /// Instrumentation for tests: the most requests ever in flight at once.
    public private(set) var peakInFlight = 0
    private var inFlight = 0
    /// Instrumentation: requests sent, per priority, and the longest one held the line.
    public private(set) var sent: [RequestPriority: Int] = [:]
    public private(set) var longestHold: Duration = .zero
    /// Instrumentation: the priorities in the order the requests were sent.
    public private(set) var sendOrder: [RequestPriority] = []

    public init(writePause: Duration = .milliseconds(500)) {
        self.writePause = writePause
    }

    /// The last time a person acted (an interactive request, or the app said so).
    /// Starts at creation: right after launch is when a person starts tapping.
    private var lastUserActivity: ContinuousClock.Instant? = .now

    /// The person is doing something: slow work holds off for a while.
    public func noteUserActivity() { lastUserActivity = .now }

    /// True when nobody has acted for `quiet` and no tap is waiting.
    public func isQuiet(for quiet: Duration) -> Bool {
        let tapWaiting = waiters.contains { $0.priority == .interactive }
        let recent = lastUserActivity.map { ContinuousClock.now - $0 < quiet } ?? false
        return !tapWaiting && !recent
    }

    /// Wait until nobody has acted for `quiet`. Slow requests (a REST list that
    /// can take tens of seconds on a cold player) call this first: once sent
    /// they cannot be interrupted, so they are only sent when the person is not
    /// using the app, and a tap meanwhile waits at most for one short request.
    public func waitUntilIdle(for quiet: Duration, poll: Duration = .milliseconds(250)) async throws {
        while true {
            try Task.checkCancellation()
            let tapWaiting = waiters.contains { $0.priority == .interactive }
            let recent = lastUserActivity.map { ContinuousClock.now - $0 < quiet } ?? false
            if !tapWaiting && !recent { return }
            try await Task.sleep(for: poll)
        }
    }

    /// How many requests are waiting for their turn (not counting the one running).
    public var queueLength: Int { waiters.count }
    public var isBusy: Bool { busy }
    /// Whether anything at `priority` or above is waiting: background work checks
    /// this to step aside.
    public func hasWaiters(atLeast priority: RequestPriority) -> Bool {
        waiters.contains { $0.priority >= priority }
    }

    func acquire(priority: RequestPriority, key: String?) async throws {
        try Task.checkCancellation()
        if priority == .interactive { lastUserActivity = .now }
        if !busy {
            busy = true
        } else {
            counter += 1
            let id = counter
            try await withTaskCancellationHandler {
                try await withCheckedThrowingContinuation { (c: CheckedContinuation<Void, Error>) in
                    waiters.append(Waiter(id: id, priority: priority, key: key, continuation: c))
                }
            } onCancel: {
                Task { await self.leave(id) }
            }
        }
        inFlight += 1
        peakInFlight = max(peakInFlight, inFlight)
        if priority == .interactive { lastUserActivity = .now }
        sent[priority, default: 0] += 1
        sendOrder.append(priority)
    }

    /// A waiting request whose caller gave up: out of the line, never sent.
    private func leave(_ id: Int) {
        guard let i = waiters.firstIndex(where: { $0.id == id }) else { return }
        let w = waiters.remove(at: i)
        w.continuation.resume(throwing: CancellationError())
    }

    /// Raise a waiting request's priority (a duplicate asked for more urgently).
    public func promote(key: String, to priority: RequestPriority) {
        for i in waiters.indices where waiters[i].key == key && waiters[i].priority < priority {
            waiters[i].priority = priority
        }
    }

    func release(wasWrite: Bool, held: Duration) {
        inFlight -= 1
        longestHold = max(longestHold, held)
        if wasWrite { lastWriteEnd = .now }
        guard !waiters.isEmpty else {
            busy = false
            return
        }
        // Highest priority, then oldest.
        var best = 0
        for i in waiters.indices.dropFirst() {
            let w = waiters[i], b = waiters[best]
            if w.priority > b.priority || (w.priority == b.priority && w.id < b.id) { best = i }
        }
        let next = waiters.remove(at: best)
        next.continuation.resume()  // `busy` stays true: the turn passes straight on.
    }

    /// How long a write must still wait to respect the pause after the previous one.
    func writeDelay() -> Duration {
        guard let last = lastWriteEnd else { return .zero }
        let elapsed = ContinuousClock.now - last
        return elapsed >= writePause ? .zero : writePause - elapsed
    }

    /// Run `body` when it is this request's turn.
    ///
    /// Cancelling the caller while it waits takes it out of the line
    /// (`CancellationError`). Once its turn has come, `body` runs to the end
    /// even if the caller is cancelled: a request the player has received is
    /// never abandoned half-way.
    public func run<T: Sendable>(
        priority: RequestPriority, isWrite: Bool, key: String? = nil,
        _ body: @escaping @Sendable () async throws -> T
    ) async throws -> T {
        try await acquire(priority: priority, key: key)
        if isWrite {
            let wait = writeDelay()
            if wait > .zero { try? await Task.sleep(for: wait) }
        }
        let started = ContinuousClock.now
        // Not a child task: the caller's cancellation must not reach URLSession.
        let shielded = Task { try await body() }
        let result = await shielded.result
        release(wasWrite: isWrite, held: ContinuousClock.now - started)
        return try result.get()
    }
}

extension RequestGate {
    private static let registry = Mutex<[String: RequestGate]>([:])

    /// The one line for `host:port`, shared by every connection to that player
    /// — the app's, discovery's, the playlist editor's — so no two parts of the
    /// app can ever talk to the same player at once.
    public static func shared(for host: String, port: Int) -> RequestGate {
        registry.withLock { gates in
            let key = "\(host):\(port)"
            if let gate = gates[key] { return gate }
            let gate = RequestGate()
            gates[key] = gate
            return gate
        }
    }
}
