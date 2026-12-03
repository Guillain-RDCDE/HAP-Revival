import Foundation
import HAPKit
import os

/// An error as the app shows it: one plain sentence for the person, and the
/// technical detail kept out of the way (the "Details" disclosure, the log).
struct UserFacingError: Equatable, Sendable {
    let kind: FailureKind
    let detail: String

    init(kind: FailureKind, detail: String) {
        self.kind = kind
        self.detail = detail
    }

    /// Sorts `error` and writes its technical detail to the log.
    init(_ error: Error) {
        let failure = Failure(error)
        self.init(kind: failure.kind, detail: failure.detail)
        Log.errors.error("\(failure.kind.rawValue, privacy: .public): \(failure.detail, privacy: .public)")
    }

    /// The catalogue key of the sentence for each kind.
    static func messageKey(_ kind: FailureKind) -> String {
        switch kind {
        case .timeout: "error.timeout"
        case .refused: "error.refused"
        case .noNetwork: "error.noNetwork"
        case .localNetworkDenied: "error.localNetworkDenied"
        case .busy: "error.busy"
        case .stalePlaylist: "error.stalePlaylist"
        case .notFound: "error.notFound"
        case .unknown: "error.unknown"
        }
    }

    /// The one sentence to show.
    var message: String { String(localized: String.LocalizationValue(Self.messageKey(kind))) }
}

enum Log {
    static let errors = Logger(subsystem: Bundle.main.bundleIdentifier ?? "HAPRevival", category: "errors")
}
