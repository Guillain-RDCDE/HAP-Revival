import Foundation

/// Why a request never reached the player, read from the system's URLError.
public enum NetworkFailure: String, Sendable, Equatable {
    /// No answer in time.
    case timedOut
    /// The player's address answered but turned the connection down (starting up, wrong port).
    case refused
    /// This phone has no usable network (no Wi-Fi, airplane mode).
    case offline
    /// iOS blocks the app from the local network (Settings › Privacy & Security › Local Network).
    case localNetworkDenied
    /// The connection dropped half-way.
    case lost
    /// Anything else at the network level.
    case other

    public init(_ error: URLError) {
        if Self.isLocalNetworkDenied(error) {
            self = .localNetworkDenied
            return
        }
        switch error.code {
        case .timedOut: self = .timedOut
        case .cannotConnectToHost: self = .refused
        case .notConnectedToInternet, .dataNotAllowed, .internationalRoamingOff, .callIsActive: self = .offline
        case .networkConnectionLost: self = .lost
        default: self = .other
        }
    }

    /// When the person said no to the Local Network prompt, URLSession fails with
    /// `notConnectedToInternet` and the path it carries reads "unsatisfied (Local
    /// network prohibited)" (Apple TN3179). The path object is private, so its
    /// description is what we can test.
    static func isLocalNetworkDenied(_ error: URLError) -> Bool {
        var texts: [String] = []
        for key in ["_NSURLErrorNWPathKey", "_NSURLErrorNWResolutionReportKey"] {
            if let value = error.errorUserInfo[key] { texts.append(String(describing: value)) }
        }
        if let underlying = error.errorUserInfo[NSUnderlyingErrorKey] as? NSError {
            texts.append(underlying.description)
        }
        return texts.contains {
            $0.localizedCaseInsensitiveContains("local network prohibited")
                || $0.localizedCaseInsensitiveContains("localNetworkDenied")
        }
    }
}

/// What went wrong, in the few kinds a person can do something about. The app
/// words each one in a single plain sentence; the technical detail stays in `detail`.
public enum FailureKind: String, Sendable, Equatable, CaseIterable {
    /// The player is not answering (off, asleep, another network, or the request timed out).
    case timeout
    /// The player refused the connection.
    case refused
    /// This phone is not on a network.
    case noNetwork
    /// The app is not allowed on the local network.
    case localNetworkDenied
    /// The player said no without a reason (`[1, "Any"]`) or is overloaded (HTTP 5xx).
    case busy
    /// The playlist changed on the player since the screen read it.
    case stalePlaylist
    /// The thing asked for is no longer on the player.
    case notFound
    /// Anything else.
    case unknown
}

/// An error sorted for people: its kind, and the technical detail kept aside
/// for the "Details" disclosure and the log.
public struct Failure: Sendable, Equatable {
    public let kind: FailureKind
    public let detail: String

    public init(kind: FailureKind, detail: String) {
        self.kind = kind
        self.detail = detail
    }

    public init(_ error: Error) {
        self.init(kind: Self.kind(of: error), detail: Self.detail(of: error))
    }

    public static func kind(of error: Error) -> FailureKind {
        switch error {
        case let error as HAPError:
            switch error {
            case .network(let failure, _): return kind(of: failure)
            case .transport: return .timeout
            case .http(let status, _):
                if status == 404 { return .notFound }
                if status >= 500 { return .busy }
                return .unknown
            case .method(let code, _, _): return code == 1 ? .busy : .unknown
            case .refused(let message):
                if message == HAPError.playlistGoneMessage { return .notFound }
                if message == HAPError.playlistChangedMessage { return .stalePlaylist }
                return .unknown
            case .decoding: return .unknown
            }
        case let error as PlaylistEditError:
            switch error {
            case .changed, .staleVersion: return .stalePlaylist
            case .notEditable: return .unknown
            }
        case let error as URLError:
            return kind(of: NetworkFailure(error))
        default:
            return .unknown
        }
    }

    static func kind(of failure: NetworkFailure) -> FailureKind {
        switch failure {
        case .timedOut, .lost, .other: return .timeout
        case .refused: return .refused
        case .offline: return .noNetwork
        case .localNetworkDenied: return .localNetworkDenied
        }
    }

    public static func detail(of error: Error) -> String {
        switch error {
        case let error as HAPError: return error.errorDescription ?? String(describing: error)
        case let error as PlaylistEditError: return error.errorDescription ?? String(describing: error)
        case let error as URLError: return "URLError \(error.code.rawValue): \(error.localizedDescription)"
        default:
            let ns = error as NSError
            return "\(ns.domain) \(ns.code): \(ns.localizedDescription)"
        }
    }
}
