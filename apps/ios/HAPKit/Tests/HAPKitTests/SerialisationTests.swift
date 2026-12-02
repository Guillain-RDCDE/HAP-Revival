import Foundation
import Testing
@testable import HAPKit

@Suite("The serialisation trap and write pacing")
struct SerialisationTests {
    @Test func concurrentCallersNeverOverlap() async throws {
        // Twenty callers at once, each request taking 20 ms: the player must
        // still only ever see one at a time (docs/16-gotchas.md §3).
        let (connection, stub) = makeConnection(delay: .milliseconds(20))
        let client = HAPClient(connection: connection)
        let library = HAPLibrary(connection: connection)
        try await withThrowingTaskGroup(of: Void.self) { group in
            for i in 0..<20 {
                group.addTask {
                    if i.isMultiple(of: 3) { _ = try await library.allAlbums() }
                    else if i.isMultiple(of: 2) { _ = try await client.nowPlaying() }
                    else { _ = try await connection.getData(URL(string: "http://192.0.2.10:60200/sony/avContent/storage/cover_art/AB\(i)")!) }
                }
            }
            try await group.waitForAll()
        }
        // Identical album listings in flight together share one request.
        #expect(stub.seen.count <= 20 && stub.seen.count >= 14)
        #expect(stub.peakInFlight == 1)
        #expect(await connection.gate.peakInFlight == 1)
    }

    @Test func interactiveRequestsOvertakeQueuedArtwork() async throws {
        let (connection, stub) = makeConnection(firstDelay: .seconds(3))
        let art = URL(string: "http://192.0.2.10:60200/sony/avContent/storage/cover_art/AB")!
        await withTaskGroup(of: Void.self) { group in
            // One slow listing occupies the player…
            group.addTask { _ = try? await HAPLibrary(connection: connection).allAlbums() }
            await eventually { await connection.gate.isBusy }
            // …ten thumbnails queue behind it…
            for i in 0..<10 {
                let url = art.deletingLastPathComponent().appendingPathComponent("A\(i)")
                group.addTask { _ = try? await connection.getData(url) }
            }
            await eventually { await connection.gate.queueLength == 10 }
            // …and then someone taps pause.
            group.addTask { try? await HAPClient(connection: connection).togglePlayback() }
            await group.waitForAll()
        }
        let order = stub.seen.map { $0.rpcMethod.isEmpty ? $0.url.lastPathComponent : $0.rpcMethod }
        // The tap goes right after the listing that was already running.
        #expect(order.firstIndex(of: "pausePlayingContent") == 1)
    }

    @Test func writesArePaced() async throws {
        let (connection, stub) = makeConnection(writePause: .milliseconds(150))
        let client = HAPClient(connection: connection)
        let start = ContinuousClock.now
        for _ in 0..<4 { try await client.next() }
        let elapsed = ContinuousClock.now - start
        #expect(stub.seen.count == 4)
        // Three pauses between four writes.
        #expect(elapsed >= .milliseconds(450))
    }

    @Test func readsAreNotPaced() async throws {
        let (connection, _) = makeConnection(writePause: .seconds(2))
        let start = ContinuousClock.now
        for _ in 0..<5 { _ = try await HAPClient(connection: connection).nowPlaying() }
        #expect(ContinuousClock.now - start < .seconds(1))
    }

    @Test func connectionsToOneHostShareOneLine() {
        let a = HAPConnection(host: "192.0.2.77")
        let b = HAPConnection(host: "192.0.2.77")
        let c = HAPConnection(host: "192.0.2.78")
        #expect(a.gate === b.gate)
        #expect(a.gate !== c.gate)
    }
}

@Suite("Playlists")
struct PlaylistTests {
    @Test func listURIRoundTrip() {
        let uri = PlaylistEditor.listURI(id: 4, version: 12)
        #expect(uri == "database:list?id=4&originalVersion=12")
        #expect(PlaylistEditor.parseListURI(uri)! == (4, 12))
        #expect(PlaylistEditor.parseListURI("garbage") == nil)
    }

    @Test func createCarriesTheDataFieldAndReturnsTheID() async throws {
        let (connection, stub) = makeConnection()
        let id = try await PlaylistEditor(connection: connection).create(name: "2024")
        #expect(id == 3)
        let body = try #require(stub.seen.last?.body)
        #expect(body.string("method") == "createPlaylist")
        #expect(body.string("version") == "1.0")
        #expect(body["data"] == .string(""))
        #expect(body["params"][0].string("name") == "2024")
    }

    @Test func appendSendsOneTrackPerCallInOrderAndPaced() async throws {
        let (connection, stub) = makeConnection(writePause: .milliseconds(100))
        let editor = PlaylistEditor(connection: connection)
        let progress = AttemptCounter()
        let start = ContinuousClock.now
        let version = try await editor.append(trackIDs: [11, 22, 33], to: 3, version: 0) { done, _ in
            _ = progress.next(timeout: TimeInterval(done))
        }
        let elapsed = ContinuousClock.now - start
        let updates = stub.seen.filter { $0.rpcMethod == "updatePlaylist" }
        #expect(updates.count == 3)
        #expect(updates.map { $0.body?.string("data") ?? "" } == [
            "types=4&ids=11&positions=0", "types=4&ids=22&positions=1", "types=4&ids=33&positions=2",
        ])
        // Each call names the version the previous one answered.
        #expect(updates.map { $0.body?["params"][0].string("uri") ?? "" } == [
            "database:list?id=3&originalVersion=0", "database:list?id=3&originalVersion=1",
            "database:list?id=3&originalVersion=2",
        ])
        #expect(version == 3)
        #expect(progress.timeouts == [1, 2, 3])
        #expect(elapsed >= .milliseconds(200))
    }

    @Test func automaticPlaylistsAreNeverWritten() async throws {
        let (connection, stub) = makeConnection()
        let editor = PlaylistEditor(connection: connection)
        await #expect(throws: HAPError.self) { try await editor.delete(playlistID: -1) }
        await #expect(throws: HAPError.self) { try await editor.append(trackIDs: [1], to: -2, version: 0) }
        #expect(stub.seen.isEmpty)
    }

    @Test func deleteUsesVersionZero() async throws {
        let (connection, stub) = makeConnection()
        try await PlaylistEditor(connection: connection).delete(playlistID: 5)
        #expect(stub.seen.last?.body?["params"][0].string("uri") == "database:list?id=5&originalVersion=0")
    }
}

@Suite("Push and discovery parsing")
struct PushTests {
    @Test func notifyDatagramParses() throws {
        let event = try #require(PushEvent.parse(Fixture.data("notify-datagram.http")))
        #expect(event.event == "playingtrackChanged")
        #expect(event.seq == 7)
        #expect(event.url.hasSuffix("/sony/contentplayer/v100/playinginfo"))
        #expect(event.hostUUID.hasPrefix("uuid:00000000-0000-1010-8000-"))
        #expect(event.affectsNowPlaying)
    }

    @Test func eachEventArrivesThreeTimesAndCountsOnce() throws {
        let event = try #require(PushEvent.parse(Fixture.data("notify-datagram.http")))
        var dedup = PushDeduplicator()
        let first = dedup.isNew(event), second = dedup.isNew(event), third = dedup.isNew(event)
        #expect(first && !second && !third)
        var next = event
        next.seq = 8
        let fourth = dedup.isNew(next)
        #expect(fourth)
    }

    @Test func ssdpReplyFromAHAP() {
        let reply = """
        HTTP/1.1 200 OK\r
        CACHE-CONTROL: max-age=1800\r
        LOCATION: http://192.168.1.28:60100/hap.xml\r
        SERVER: Linux/3.0 UPnP/1.0 Sony-HAP/1.0\r
        ST: upnp:rootdevice\r
        \r

        """
        #expect(PlayerDiscovery.hapHost(fromSSDP: reply, sender: "192.168.1.28") == "192.168.1.28")
        #expect(PlayerDiscovery.hapHost(fromSSDP: "HTTP/1.1 200 OK\r\nSERVER: Some TV\r\n", sender: "192.168.1.5") == nil)
    }

    @Test func subnetPrefixOnlyForPrivateRanges() {
        #expect(PlayerDiscovery.subnetPrefix(of: "192.168.1.42") == "192.168.1.")
        #expect(PlayerDiscovery.subnetPrefix(of: "10.0.3.9") == "10.0.3.")
        #expect(PlayerDiscovery.subnetPrefix(of: "172.20.1.1") == "172.20.1.")
        #expect(PlayerDiscovery.subnetPrefix(of: "8.8.8.8") == nil)
        #expect(PlayerDiscovery.subnetPrefix(of: "nonsense") == nil)
    }
}
