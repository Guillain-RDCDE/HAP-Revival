import Foundation
import Synchronization
@testable import HAPKit

/// Replays recorded replies and keeps every request it saw.
///
/// It mirrors the player's real contract — it answers with the raw bytes the
/// mock (whose shapes come from real captures) sent, wrapping and all — so the
/// client's unwrapping is tested against the truth rather than against our own
/// assumption of it (docs/16-gotchas.md, "the green-tests problem").
final class StubTransport: HTTPTransport, @unchecked Sendable {
    struct Seen: Sendable {
        let url: URL
        let method: String
        let headers: [String: String]
        let body: JSON?
        var timeout: TimeInterval = 0
        let at = ContinuousClock.now
        var rpcMethod: String { body?["method"].string ?? "" }
    }

    typealias Responder = @Sendable (URLRequest, JSON?) throws -> (Data, Int)

    private let state = Mutex<(seen: [Seen], inFlight: Int, peak: Int)>(([], 0, 0))
    private let responder: Responder
    private let delay: Duration
    /// Held by the first request only: the line stays busy while a test queues others.
    private let firstDelay: Duration

    init(delay: Duration = .zero, firstDelay: Duration = .zero, responder: @escaping Responder) {
        self.delay = delay
        self.firstDelay = firstDelay
        self.responder = responder
    }

    var seen: [Seen] { state.withLock { $0.seen } }
    var peakInFlight: Int { state.withLock { $0.peak } }

    func send(_ request: URLRequest) async throws -> (Data, Int) {
        let body = request.httpBody.flatMap { try? PayloadDecoding.json(from: $0) }
        state.withLock {
            $0.seen.append(Seen(url: request.url!, method: request.httpMethod ?? "GET",
                                headers: request.allHTTPHeaderFields ?? [:], body: body,
                                timeout: request.timeoutInterval))
            $0.inFlight += 1
            $0.peak = max($0.peak, $0.inFlight)
        }
        let isFirst = state.withLock { $0.seen.count == 1 }
        let wait = isFirst && firstDelay > .zero ? firstDelay : delay
        if wait > .zero { try? await Task.sleep(for: wait) }
        defer { state.withLock { $0.inFlight -= 1 } }
        return try responder(request, body)
    }
}

enum Fixture {
    static func data(_ name: String) -> Data {
        let url = Bundle.module.url(forResource: "Fixtures/\(name)", withExtension: nil)
            ?? Bundle.module.url(forResource: name, withExtension: nil, subdirectory: "Fixtures")!
        return try! Data(contentsOf: url)
    }

    /// Routes a request to the fixture recorded for it.
    static func route(_ request: URLRequest, _ body: JSON?, model: String = "z1es") -> (Data, Int) {
        let url = request.url!
        if let method = body?["method"].string {
            switch method {
            case "getSystemInformation": return (data("rpc-\(model)-getSystemInformation.json"), 200)
            case "getSoundSettings": return (data("rpc-\(model)-getSoundSettings.json"), 200)
            case "getVolumeInformation": return (data("rpc-\(model)-getVolumeInformation.json"), 200)
            case "getPlayingContentInfo": return (data("rpc-getPlayingContentInfo.json"), 200)
            case "getSleepTimer": return (data("rpc-getSleepTimer.json"), 200)
            case "getPowerStatus": return (data("rpc-getPowerStatus.json"), 200)
            case "createPlaylist": return (Data(#"{"id":1,"result":[{"uri":"database:list?id=3&originalVersion=0"}]}"#.utf8), 200)
            case "updatePlaylist":
                let uri = body?["params"][0].string("uri") ?? ""
                let parsed = PlaylistEditor.parseListURI(uri)!
                return (Data(#"{"id":1,"result":[{"uri":"database:list?id=\#(parsed.id)&originalVersion=\#(parsed.version + 1)"}]}"#.utf8), 200)
            default:
                // Setters answer `result: []`.
                if method.hasPrefix("set") || ["pausePlayingContent", "editContentInfo", "deletePlaylist",
                                                "createPlayingListAndQuickPlay"].contains(method) {
                    return (Data(#"{"id":1,"result":[]}"#.utf8), 200)
                }
                return (data("rpc-unknown-method.json"), 200)
            }
        }
        let path = url.path
        let query = url.query ?? ""
        switch path {
        case "/sony/contentdb/v100/audio/albums": return (data("rest-albums.json"), 200)
        case "/sony/contentdb/v100/audio/artists": return (data("rest-artists.json"), 200)
        case "/sony/contentdb/v100/audio/playlists": return (data("rest-playlists.json"), 200)
        case "/sony/contentdb/v100/audio/albums/1/tracks": return (data("rest-album-1-tracks.json"), 200)
        case "/sony/contentdb/v100/audio/tracks":
            return (data(query.contains("offset=2") ? "rest-tracks-page2.json" : "rest-tracks-page1.json"), 200)
        case "/sony/contentdb/v100/audio/genres/1": return (data("rest-genre-1.json"), 200)
        case "/sony/contentdb/v100/audio/tracks/999999": return (data("rest-unknown-track.json"), 200)
        case "/sony/contentdb/v100/services/favorite/tracks", "/sony/contentdb/v100/audio/playlists/3/tracks":
            return (Data(#"{"tracks":[],"paging":{"offset":0,"limit":500,"total":0,"next":"","previous":""}}"#.utf8), 200)
        default:
            if path.contains("/cover_art/") { return (Data([0x89, 0x50, 0x4E, 0x47]), 200) }
            return (Data(#"{"error_code":404,"description":"Not Found"}"#.utf8), 404)
        }
    }
}

func makeConnection(
    model: String = "z1es", delay: Duration = .zero, firstDelay: Duration = .zero,
    writePause: Duration = .milliseconds(500)
) -> (HAPConnection, StubTransport) {
    let stub = StubTransport(delay: delay, firstDelay: firstDelay) { request, body in Fixture.route(request, body, model: model) }
    // A private gate per test: the shared per-host registry would couple tests together.
    let connection = HAPConnection(host: "192.0.2.10", transport: stub, gate: RequestGate(writePause: writePause))
    return (connection, stub)
}
