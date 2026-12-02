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
/// on pause overtakes twenty queued cover thumbnails.
public enum RequestPriority: Int, Sendable, Comparable {
    case background = 0  // artwork, prefetch
    case normal = 1      // library browsing, periodic refresh
    case interactive = 2 // a person just tapped something

    public static func < (a: RequestPriority, b: RequestPriority) -> Bool { a.rawValue < b.rawValue }
}

/// One HTTP exchange. Abstracted so tests can replay recorded replies and
/// check the requests' shape and ordering.
public protocol HTTPTransport: Sendable {
    func send(_ request: URLRequest) async throws -> (Data, Int)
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
        do {
            let (data, response) = try await session.data(for: request)
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            return (data, status)
        } catch let error as URLError {
            throw HAPError.network(NetworkFailure(error), "URLError \(error.code.rawValue): \(error.localizedDescription)")
        }
    }
}

/// The single line every request to one player waits in.
///
/// - One request at a time, never two (the serialisation trap, gotcha 3).
/// - Highest priority first, then first come, first served.
/// - Writes are paced: at least `writePause` between the end of one write and
///   the start of the next. Back-to-back `updatePlaylist` calls knocked the
///   player over after four tracks; Sony's own page waits 400 ms.
public actor RequestGate {
    private struct Waiter {
        let priority: RequestPriority
        let order: Int
        let continuation: CheckedContinuation<Void, Never>
    }

    private var busy = false
    private var waiters: [Waiter] = []
    private var counter = 0
    private var lastWriteEnd: ContinuousClock.Instant?
    public let writePause: Duration

    /// Instrumentation for tests: the most requests ever in flight at once.
    public private(set) var peakInFlight = 0
    private var inFlight = 0

    public init(writePause: Duration = .milliseconds(500)) {
        self.writePause = writePause
    }

    /// How many requests are waiting for their turn (not counting the one running).
    public var queueLength: Int { waiters.count }
    public var isBusy: Bool { busy }

    func acquire(priority: RequestPriority) async {
        if !busy {
            busy = true
        } else {
            counter += 1
            let order = counter
            await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
                waiters.append(Waiter(priority: priority, order: order, continuation: c))
            }
        }
        inFlight += 1
        peakInFlight = max(peakInFlight, inFlight)
    }

    func release(wasWrite: Bool) {
        inFlight -= 1
        if wasWrite { lastWriteEnd = .now }
        guard !waiters.isEmpty else {
            busy = false
            return
        }
        // Highest priority, then oldest.
        var best = 0
        for i in waiters.indices.dropFirst() {
            let w = waiters[i], b = waiters[best]
            if w.priority > b.priority || (w.priority == b.priority && w.order < b.order) { best = i }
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
    public func run<T: Sendable>(
        priority: RequestPriority, isWrite: Bool, _ body: @Sendable () async throws -> T
    ) async throws -> T {
        await acquire(priority: priority)
        if isWrite {
            let wait = writeDelay()
            if wait > .zero { try? await Task.sleep(for: wait) }
        }
        do {
            let value = try await body()
            release(wasWrite: isWrite)
            return value
        } catch {
            release(wasWrite: isWrite)
            throw error
        }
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
