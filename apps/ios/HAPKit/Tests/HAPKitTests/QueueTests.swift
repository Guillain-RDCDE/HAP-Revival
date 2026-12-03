import Foundation
import Testing
@testable import HAPKit

/// A track row as `contentdb` lists it.
private func row(_ id: Int, track: Int?, disc: Int?, playable: String = "true") -> String {
    var fields = [#""trackid": \#(id)"#, #""name": "T\#(id)""#, #""playable": "\#(playable)""#]
    if let track { fields.append(#""track_number": \#(track)"#) }
    if let disc { fields.append(#""disk_number": \#(disc)"#) }
    return "{" + fields.joined(separator: ", ") + "}"
}

private func page(_ key: String, _ rows: [String]) -> Data {
    Data(#"{"\#(key)": [\#(rows.joined(separator: ","))], "paging": {"offset": 0, "limit": 1000, "total": \#(rows.count), "next": "", "previous": ""}}"#.utf8)
}

private func ok(_ result: String) -> (Data, Int) { (Data(#"{"id":1,"result":\#(result)}"#.utf8), 200) }

/// A player for these tests: an unordered two-disc album 7, playlist 4 holding
/// [10, 20, 30] at version 5, and a quick-play answering queue 70.
private func makePlayer(
    quickPlayURI: String = "audio:playinglist?id=70",
    update: @escaping @Sendable (JSON?) -> (Data, Int) = { body in
        let parsed = PlaylistEditor.parseListURI(body?["params"][0].string("uri") ?? "")!
        return ok(#"[{"uri":"database:list?id=\#(parsed.id)&originalVersion=\#(parsed.version + 1)"}]"#)
    }
) -> (HAPConnection, StubTransport) {
    let stub = StubTransport { request, body in
        switch body?["method"].string {
        case "createPlayingListAndQuickPlay": return ok(#"[{"playbackControlMode":"track","uri":"\#(quickPlayURI)"}]"#)
        case "createPlaylist": return ok("[{}]")
        case "updatePlaylist": return update(body)
        default: break
        }
        switch request.url!.path {
        case "/sony/contentdb/v100/audio/albums/7/tracks":
            // As a Z1ES answers: in no particular order, one file unplayable.
            return (page("tracks", [
                row(706, track: 2, disc: 2), row(701, track: 1, disc: 1), row(705, track: 1, disc: 2),
                row(703, track: 3, disc: 1), row(709, track: 4, disc: 1, playable: "false"), row(702, track: 2, disc: 1),
            ]), 200)
        case "/sony/contentdb/v100/audio/playlists/4/tracks":
            return (page("tracks", [row(10, track: 1, disc: 1), row(20, track: 1, disc: 1), row(30, track: 1, disc: 1)]), 200)
        case "/sony/contentdb/v100/audio/playlists":
            return (Data(#"{"playlists": [{"playlistid": -1, "name": "Newly Added", "version": 0}, {"playlistid": 4, "name": "Mine", "number_of_tracks": 3, "version": 5}], "paging": {"offset": 0, "total": 2, "next": ""}}"#.utf8), 200)
        default: return Fixture.route(request, body)
        }
    }
    return (HAPConnection(host: "192.0.2.10", transport: stub, gate: RequestGate()), stub)
}

@Suite("Whole lists as the play queue")
struct PlayQueueTests {
    @Test func envelopeCarriesDataNextToParams() throws {
        let connection = HAPConnection(host: "192.0.2.10", transport: StubTransport { _, _ in ok("[]") }, gate: RequestGate())
        let with = connection.rpcRequest(service: "avContent", method: "createPlaylist", version: "1.0", params: [], data: "playingListId=70&trackIds=1,2&positions=0,1")
        let body = try PayloadDecoding.json(from: try #require(with.httpBody))
        #expect(body.string("data") == "playingListId=70&trackIds=1,2&positions=0,1")
        #expect(body["params"].array?.isEmpty == true)
        #expect(body.string("method") == "createPlaylist")
        #expect(body.string("version") == "1.0")
        #expect(body.int("id") == 1)
        let without = connection.rpcRequest(service: "avContent", method: "getPlayingContentInfo", version: "1.2", params: [])
        #expect(try PayloadDecoding.json(from: try #require(without.httpBody))["data"].isNull)
    }

    @Test func playTracksQuickPlaysThenFillsTheQueue() async throws {
        let (connection, stub) = makePlayer()
        let start = try await HAPClient(connection: connection).playTracks([217339, 217340, 217341], startIndex: 0)
        #expect(start == QueueStart(queueID: 70, count: 3, startIndex: 0))
        let seen = stub.seen
        #expect(seen.map(\.rpcMethod) == ["createPlayingListAndQuickPlay", "createPlaylist"])
        let p = seen[0].body!["params"][0]
        #expect(p.string("uri") == "audio:track?id=217339")
        #expect(p.int("listIndex") == 0)
        #expect(p.int("listCount") == 3)
        #expect(p.string("playbackControlMode") == "track")
        #expect(seen[1].body!["params"].array?.isEmpty == true)
        #expect(seen[1].body!.string("data") == "playingListId=70&trackIds=217339,217340,217341&positions=0,1,2")
        // Long deadlines, the pause between the two calls, Sony's versions.
        #expect(seen.allSatisfy { $0.timeout >= 90 })
        #expect(seen[1].at - seen[0].at >= .milliseconds(500))
        #expect(seen.allSatisfy { $0.body?.string("version") == "1.0" && $0.url.path == "/sony/avContent" })
    }

    @Test func fromTheMiddleStartsThereAndStillSendsEveryTrack() async throws {
        let (connection, stub) = makePlayer()
        try await HAPClient(connection: connection).playTracks([1, 2, 3, 4, 5], startIndex: 3, settle: .zero)
        let p = stub.seen[0].body!["params"][0]
        #expect(p.string("uri") == "audio:track?id=4")
        #expect(p.int("listIndex") == 3)
        #expect(p.int("listCount") == 5)
        #expect(stub.seen[1].body!.string("data") == "playingListId=70&trackIds=1,2,3,4,5&positions=0,1,2,3,4")
    }

    @Test func aReplyWithoutAQueueIsAnErrorAndNothingIsFilled() async throws {
        for uri in ["audio:playinglist?id=0", ""] {
            let (connection, stub) = makePlayer(quickPlayURI: uri)
            await #expect(throws: HAPError.self) {
                try await HAPClient(connection: connection).playTracks([1, 2], settle: .zero)
            }
            #expect(stub.seen.map(\.rpcMethod) == ["createPlayingListAndQuickPlay"])
        }
    }

    @Test func badInputSendsNothing() async throws {
        let (connection, stub) = makePlayer()
        let client = HAPClient(connection: connection)
        await #expect(throws: HAPError.self) { try await client.playTracks([]) }
        await #expect(throws: HAPError.self) { try await client.playTracks([1, 2], startIndex: 2) }
        await #expect(throws: HAPError.self) { try await client.playTracks([1, 2], startIndex: -1) }
        #expect(stub.seen.isEmpty)
    }

    @Test func queueIDParsing() {
        #expect(HAPClient.queueID(in: "audio:playinglist?id=70") == 70)
        #expect(HAPClient.queueID(in: "audio:playinglist?id=0") == 0)
        #expect(HAPClient.queueID(in: "audio:playinglist") == nil)
    }

    @Test func albumTracksAreSortedByDiscThenTrack() async throws {
        let (connection, stub) = makePlayer()
        let tracks = try await HAPLibrary(connection: connection).albumTracks(7)
        #expect(tracks.map(\.id) == [701, 702, 703, 709, 705, 706])
        #expect(tracks.first { $0.id == 709 }?.isPlayable == false)
        #expect(stub.seen.first?.url.query?.contains("limit=1000") == true)
    }

    @Test func missingNumbersCountAsDiscOneTrackZero() {
        let tracks = [
            Track(id: 3, name: "c", trackNumber: 1, discNumber: 2),
            Track(id: 2, name: "b", trackNumber: 2),
            Track(id: 1, name: "a"),  // no track number: 0, first
            Track(id: 4, name: "d"),  // equal keys keep their order
        ]
        #expect(Track.albumOrder(tracks).map(\.id) == [1, 4, 2, 3])
        let parsed = Track(json: ["trackid": 5, "name": "e"])!
        #expect(parsed.discNumber == 1 && parsed.trackNumber == 0 && parsed.isPlayable)
    }

    @Test func playAlbumQueuesThePlayableTracksInOrder() async throws {
        let (connection, stub) = makePlayer()
        let start = try await HAPClient(connection: connection).playAlbum(7, startTrackID: 703)
        #expect(start.startIndex == 2)
        let writes = stub.seen.filter { $0.method == "POST" }
        #expect(writes[0].body!["params"][0].string("uri") == "audio:track?id=703")
        #expect(writes[1].body!.string("data") == "playingListId=70&trackIds=701,702,703,705,706&positions=0,1,2,3,4")
    }

    @Test func playPlaylistKeepsTheListOrder() async throws {
        let (connection, stub) = makePlayer()
        try await HAPClient(connection: connection).playPlaylist(4)
        #expect(stub.seen.last?.body?.string("data") == "playingListId=70&trackIds=10,20,30&positions=0,1,2")
        await #expect(throws: HAPError.self) { try await HAPClient(connection: connection).playPlaylist(4, startTrackID: 99) }
    }

    @Test func cachedTracksWithoutThePlayableFlagDecodeAsPlayable() throws {
        let old = #"{"id":1,"name":"a","durationSec":0,"trackNumber":1,"discNumber":1,"artistName":"","albumName":"","format":{"codec":"","sampleRate":0,"bitDepth":0,"bitRate":0},"favorite":"normal","year":""}"#
        let track = try JSONDecoder().decode(Track.self, from: Data(old.utf8))
        #expect(track.isPlayable)
        let round = try JSONDecoder().decode(Track.self, from: JSONEncoder().encode(Track(id: 2, name: "b", isPlayable: false)))
        #expect(!round.isPlayable)
    }
}

@Suite("Removing and moving in a user playlist")
struct PlaylistEditTests {
    @Test func editStrings() {
        #expect(PlaylistEditor.removeData(position: 3) == "types=1&trackIds=-1&positions=3")
        #expect(PlaylistEditor.moveData(trackID: 217339, from: 0, to: 2) == "types=1,0&trackIds=-1,217339&positions=0,2")
    }

    @Test func removeChecksThenSendsTypeOneAtThePosition() async throws {
        let (connection, stub) = makePlayer()
        let version = try await PlaylistEditor(connection: connection).remove(trackID: 20, at: 1, from: 4, version: 5)
        #expect(version == 6)
        let seen = stub.seen
        #expect(seen.first?.url.path == "/sony/contentdb/v100/audio/playlists/4/tracks")  // re-read first
        let edit = try #require(seen.last)
        #expect(edit.rpcMethod == "updatePlaylist")
        #expect(edit.body!["params"][0].string("uri") == "database:list?id=4&originalVersion=5")
        #expect(edit.body!.string("data") == "types=1&trackIds=-1&positions=1")
        #expect(edit.timeout >= 90)
    }

    @Test func moveSendsOneAndZeroInOneCall() async throws {
        let (connection, stub) = makePlayer()
        let version = try await PlaylistEditor(connection: connection).move(trackID: 10, from: 0, to: 2, in: 4, version: 5)
        #expect(version == 6)
        #expect(stub.seen.filter { $0.rpcMethod == "updatePlaylist" }.count == 1)
        #expect(stub.seen.last?.body?.string("data") == "types=1,0&trackIds=-1,10&positions=0,2")
    }

    @Test func withoutAVersionItIsReadFromThePlaylistsRow() async throws {
        let (connection, stub) = makePlayer()
        _ = try await PlaylistEditor(connection: connection).remove(trackID: 30, at: 2, from: 4, version: nil)
        #expect(stub.seen.contains { $0.url.path == "/sony/contentdb/v100/audio/playlists" })
        #expect(stub.seen.last?.body?["params"][0].string("uri") == "database:list?id=4&originalVersion=5")
    }

    @Test func aTrackNoLongerThereIsNotEdited() async throws {
        let (connection, stub) = makePlayer()
        let editor = PlaylistEditor(connection: connection)
        await #expect(throws: PlaylistEditError.changed) { try await editor.remove(trackID: 30, at: 1, from: 4, version: 5) }
        await #expect(throws: PlaylistEditError.changed) { try await editor.remove(trackID: 30, at: 3, from: 4, version: 5) }
        await #expect(throws: PlaylistEditError.changed) { try await editor.move(trackID: 10, from: 0, to: 3, in: 4, version: 5) }
        #expect(!stub.seen.contains { $0.rpcMethod == "updatePlaylist" })
    }

    @Test func aStaleVersionIsReportedAndNeverRetried() async throws {
        let (connection, stub) = makePlayer(update: { _ in (Data(#"{"id":1,"error":[1,"Any"]}"#.utf8), 200) })
        await #expect(throws: PlaylistEditError.staleVersion) {
            try await PlaylistEditor(connection: connection).remove(trackID: 20, at: 1, from: 4, version: 0)
        }
        #expect(stub.seen.filter { $0.rpcMethod == "updatePlaylist" }.count == 1)
    }

    @Test func automaticAndInvalidPlaylistsAreRefusedWithoutARequest() async throws {
        let (connection, stub) = makePlayer()
        let editor = PlaylistEditor(connection: connection)
        for id in [-1, -4, 0] {
            await #expect(throws: PlaylistEditError.notEditable) { try await editor.remove(trackID: 1, at: 0, from: id, version: 0) }
            await #expect(throws: PlaylistEditError.notEditable) { try await editor.move(trackID: 1, from: 0, to: 1, in: id, version: 0) }
        }
        #expect(stub.seen.isEmpty)
    }
}
