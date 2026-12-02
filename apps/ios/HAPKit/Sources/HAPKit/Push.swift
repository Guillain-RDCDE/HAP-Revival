import Foundation
import Network

/// One push notification from the player (docs/03-network-api.md, "Real-time updates").
///
/// The player sends pseudo-HTTP `NOTIFY` datagrams over UDP. Each says what
/// changed and where to read it — it does not carry the new state — and each
/// is sent three times under the same `SEQ`.
public struct PushEvent: Sendable, Hashable {
    public var event: String
    public var url: String
    public var seq: Int
    public var hostUUID: String

    public init(event: String, url: String, seq: Int, hostUUID: String = "") {
        self.event = event
        self.url = url
        self.seq = seq
        self.hostUUID = hostUUID
    }

    /// Parse one datagram; nil if it is not a NOTIFY we understand.
    public static func parse(_ data: Data) -> PushEvent? {
        let text = String(decoding: data, as: UTF8.self)
        guard text.hasPrefix("NOTIFY") else { return nil }
        let split = text.range(of: "\r\n\r\n") ?? text.range(of: "\n\n")
        let head = split.map { String(text[..<$0.lowerBound]) } ?? text
        let bodyText = split.map { String(text[$0.upperBound...]) } ?? ""
        let headers = PlayerDiscovery.parseSSDPHeaders(head)
        guard let json = try? PayloadDecoding.json(from: Data(bodyText.utf8)) else { return nil }
        let event = json.string("event")
        guard !event.isEmpty else { return nil }
        return PushEvent(
            event: event, url: json.string("url"), seq: Int(headers["seq"] ?? "") ?? 0,
            hostUUID: headers["x-contentservicehostuuid"] ?? "")
    }

    /// Sound settings never push (verified); everything else concerns playback or power.
    public var affectsNowPlaying: Bool {
        ["playingtrackChanged", "playinginfoChanged", "playqueueChanged", "powerstateChanged"].contains(event)
    }
}

/// Drops the second and third copy of each event (same `SEQ`).
public struct PushDeduplicator: Sendable {
    private var recent: [Int] = []
    public init() {}

    public mutating func isNew(_ event: PushEvent) -> Bool {
        guard event.seq != 0 else { return true }
        if recent.contains(event.seq) { return false }
        recent.append(event.seq)
        if recent.count > 32 { recent.removeFirst(recent.count - 32) }
        return true
    }
}

/// Listens for the player's UDP pushes and keeps the subscription armed.
///
/// Degrades quietly: if the player refuses the subscription (standby, a mock
/// without push, a network that drops unsolicited UDP), `events` simply never
/// yields and the caller keeps polling.
public final class PushListener: @unchecked Sendable {
    private let lock = NSLock()
    private var listener: NWListener?
    private var continuation: AsyncStream<PushEvent>.Continuation?
    private var dedup = PushDeduplicator()
    private var rearmTask: Task<Void, Never>?
    public private(set) var port: UInt16 = 0

    public init() {}

    /// Start listening and subscribe. Returns the stream of (deduplicated) events.
    public func start(client: HAPClient) -> AsyncStream<PushEvent> {
        stop()
        let (stream, continuation) = AsyncStream<PushEvent>.makeStream(bufferingPolicy: .bufferingNewest(16))
        lock.withLock { self.continuation = continuation }

        let queue = DispatchQueue(label: "hap.push")
        guard let listener = try? NWListener(using: .udp, on: .any) else {
            continuation.finish()
            return stream
        }
        listener.newConnectionHandler = { [weak self] connection in
            connection.start(queue: queue)
            self?.receive(on: connection)
        }
        let ready = AsyncStream<UInt16>.makeStream()
        listener.stateUpdateHandler = { state in
            switch state {
            case .ready: ready.continuation.yield(listener.port?.rawValue ?? 0); ready.continuation.finish()
            case .failed, .cancelled: ready.continuation.finish()
            default: break
            }
        }
        listener.start(queue: queue)
        lock.withLock { self.listener = listener }

        rearmTask = Task { [weak self] in
            var port: UInt16 = 0
            for await p in ready.stream { port = p }
            guard port != 0, let self else { return }
            self.lock.withLock { self.port = port }
            // Re-arm before the player's ~300 s lapses; back off when refused.
            while !Task.isCancelled {
                let timeout = (try? await client.subscribeToNotifications(port: port))
                let wait = timeout.map { max(30, $0 - 50) } ?? 60
                try? await Task.sleep(for: .seconds(wait))
            }
        }
        return stream
    }

    private func receive(on connection: NWConnection) {
        connection.receiveMessage { [weak self] data, _, _, error in
            guard let self else { return }
            if let data, let event = PushEvent.parse(data) {
                self.lock.lock()
                let fresh = self.dedup.isNew(event)
                let c = self.continuation
                self.lock.unlock()
                if fresh { c?.yield(event) }
            }
            if error == nil { self.receive(on: connection) }
        }
    }

    public func stop() {
        rearmTask?.cancel()
        rearmTask = nil
        lock.lock()
        listener?.cancel()
        listener = nil
        continuation?.finish()
        continuation = nil
        lock.unlock()
    }

    deinit { stop() }
}
