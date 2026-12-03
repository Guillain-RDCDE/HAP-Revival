import Foundation
import Testing
@testable import HAPKit

@Suite("Errors sorted for people")
struct FailureTests {
    private func urlError(_ code: URLError.Code, path: String? = nil) -> URLError {
        var info: [String: Any] = [NSLocalizedDescriptionKey: "raw system text"]
        if let path { info["_NSURLErrorNWPathKey"] = path }
        return URLError(code, userInfo: info)
    }

    @Test(arguments: [
        (URLError.Code.timedOut, NetworkFailure.timedOut),
        (.cannotConnectToHost, .refused),
        (.notConnectedToInternet, .offline),
        (.dataNotAllowed, .offline),
        (.networkConnectionLost, .lost),
        (.badServerResponse, .other),
    ])
    func urlErrorsAreSorted(code: URLError.Code, expected: NetworkFailure) {
        #expect(NetworkFailure(urlError(code)) == expected)
    }

    @Test func localNetworkDenialIsRecognised() {
        let denied = urlError(.notConnectedToInternet, path: "unsatisfied (Local network prohibited), interface: en0[802.11], ipv4")
        #expect(NetworkFailure(denied) == .localNetworkDenied)
        #expect(Failure(denied).kind == .localNetworkDenied)
        let offline = urlError(.notConnectedToInternet, path: "unsatisfied (No network route)")
        #expect(NetworkFailure(offline) == .offline)
        #expect(Failure(offline).kind == .noNetwork)
    }

    @Test(arguments: [
        (HAPError.network(.timedOut, "x") as Error, FailureKind.timeout),
        (HAPError.network(.lost, "x"), .timeout),
        (HAPError.network(.other, "x"), .timeout),
        (HAPError.network(.refused, "x"), .refused),
        (HAPError.network(.offline, "x"), .noNetwork),
        (HAPError.network(.localNetworkDenied, "x"), .localNetworkDenied),
        (HAPError.transport("not connected"), .timeout),
        (HAPError.method(code: 1, message: "Any", method: "updatePlaylist"), .busy),
        (HAPError.method(code: 12, message: "No Such Method", method: "x"), .unknown),
        (HAPError.http(503, "/sony/avContent"), .busy),
        (HAPError.http(404, "/audio/albums/9"), .notFound),
        (HAPError.http(403, "/x"), .unknown),
        (HAPError.refused(HAPError.playlistGoneMessage), .notFound),
        (HAPError.refused(HAPError.playlistChangedMessage), .stalePlaylist),
        (HAPError.refused("nothing to play"), .unknown),
        (HAPError.decoding("not JSON"), .unknown),
        (PlaylistEditError.staleVersion, .stalePlaylist),
        (PlaylistEditError.changed, .stalePlaylist),
        (PlaylistEditError.notEditable, .unknown),
        (URLError(.timedOut), .timeout),
        (CocoaError(.fileReadCorruptFile), .unknown),
    ])
    func everyErrorHasAKind(error: Error, expected: FailureKind) {
        #expect(Failure(error).kind == expected)
    }

    @Test func detailKeepsTheTechnicalText() {
        #expect(Failure(HAPError.method(code: 1, message: "Any", method: "updatePlaylist")).detail == "updatePlaylist: [1, Any]")
        #expect(Failure(urlError(.timedOut)).detail.contains("-1001"))
    }

    @Test func networkErrorsAreUnreachable() {
        #expect(HAPError.network(.refused, "x").isUnreachable)
        #expect(!HAPError.http(500, "x").isUnreachable)
    }
}
