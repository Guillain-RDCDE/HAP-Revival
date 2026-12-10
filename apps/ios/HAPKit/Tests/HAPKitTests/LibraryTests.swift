import Foundation
import Testing
@testable import HAPKit

@Suite("REST library")
struct LibraryTests {
    @Test func albumsParseWithCovers() async throws {
        let (connection, stub) = makeConnection()
        let albums = try await HAPLibrary(connection: connection).allAlbums()
        #expect(albums.count == 3)
        let first = try #require(albums.first)
        #expect(first.name.contains("Mahler"))
        #expect(first.artistName == "Gustav Mahler")
        #expect(first.imageURL != nil)
        // One request, at the device's maximum page size.
        let query = stub.seen.first?.url.query ?? ""
        #expect(query.contains("limit=5000"))
    }

    @Test func artistsAndPlaylists() async throws {
        let (connection, _) = makeConnection()
        let library = HAPLibrary(connection: connection)
        let artists = try await library.allArtists()
        #expect(artists.map(\.name).contains("Miles Davis"))
        let playlists = try await library.playlists()
        #expect(playlists.filter(\.isAutomatic).map(\.id) == [-1, -2, -3, -4])
        #expect(playlists.first?.name == "Newly Added")
    }

    @Test func albumTracksCarryFormatBadges() async throws {
        let (connection, _) = makeConnection()
        let tracks = try await HAPLibrary(connection: connection).albumTracks(1)
        let t = try #require(tracks.first)
        #expect(t.id == 163756)
        #expect(t.format.badge == "FLAC 24/96")
        #expect(t.albumID == 1)
        #expect(t.artistName == "Gustav Mahler")
    }

    @Test func pagingFollowsTheDevicesNextLink() async throws {
        let (connection, stub) = makeConnection()
        let tracks = try await HAPLibrary(connection: connection).all("audio/tracks", pageSize: 2, parse: Track.init(json:))
        #expect(tracks.count == 3)
        #expect(stub.seen.count == 2)
    }

    @Test func unknownIDIsEmptyNotAnError() async throws {
        let (connection, _) = makeConnection()
        let track = try await HAPLibrary(connection: connection).track(999999)
        #expect(track == nil)
    }

    @Test func singularGenreEnvelope() {
        let unpacked = HAPLibrary.unpack(try! PayloadDecoding.json(from: Fixture.data("rest-genre-1.json")))
        #expect(unpacked.items.count == 1)
        #expect(unpacked.items[0].string("name") == "Demo")
    }

    @Test func latin1ByteDoesNotLoseThePage() throws {
        let json = try PayloadDecoding.json(from: Fixture.data("rest-artists-latin1.json"))
        let artists = HAPLibrary.unpack(json).items.compactMap(Artist.init(json:))
        #expect(artists.map(\.name) == ["Zé Roberto", "Dvořák"])
    }

    @Test func mixedDecodingKeepsValidUTF8Intact() {
        var bytes = Array("Dvořák ".utf8)
        bytes.append(0xE9)
        bytes += Array(" 日本".utf8)
        #expect(PayloadDecoding.text(from: Data(bytes)) == "Dvořák é 日本")
    }

    @Test func limitIsCappedAtTheDeviceMaximum() {
        let (connection, _) = makeConnection()
        let url = HAPLibrary(connection: connection).url("audio/albums", offset: 0, limit: 10000)
        #expect(url.query?.contains("limit=5000") == true)
    }

    @Test func rootListingRetriesWithADoublingDeadline() async throws {
        let attempts = AttemptCounter()
        let stub = StubTransport { request, body in
            let n = attempts.next(timeout: request.timeoutInterval)
            if n < 2 { throw HAPError.transport("timed out") }
            return Fixture.route(request, body)
        }
        let connection = HAPConnection(host: "192.0.2.10", transport: stub, gate: RequestGate())
        let retries = AttemptCounter()
        let albums = try await HAPLibrary(connection: connection).allAlbums(onRetry: { _, deadline in
            _ = retries.next(timeout: deadline)
        })
        #expect(albums.count == 3)
        #expect(attempts.timeouts == [HAPTimeouts.rootListing, HAPTimeouts.rootListing * 2])
    }

    @Test func coverURLsPointAtTheAddressInUse() {
        let (connection, _) = makeConnection()
        let library = HAPLibrary(connection: connection)
        let album = Album(id: 7, name: "X", imageURL: URL(string: "http://10.9.9.9:60200/sony/contentdb/v100/audio/albums/images/cover_art/ABC"))
        #expect(library.coverURL(for: album).host == "192.0.2.10")
        let bare = Album(id: 7, name: "X")
        #expect(library.coverURL(for: bare).absoluteString == "http://192.0.2.10:60400/getAlbumIcon?id=7")
    }

    @Test func searchIsAccentAndCaseInsensitive() {
        let artists = [Artist(id: 1, name: "Antonín Dvořák"), Artist(id: 2, name: "Miles Davis")]
        let albums = [Album(id: 1, name: "Kind of Blue", artistName: "Miles Davis")]
        let tracks = [Track(id: 1, name: "So What", artistName: "Miles Davis")]
        let r = CatalogSearch.search("DVORAK", artists: artists, albums: albums, tracks: tracks)
        #expect(r.artists.map(\.id) == [1])
        let m = CatalogSearch.search("miles", artists: artists, albums: albums, tracks: tracks)
        #expect(m.artists.count == 1 && m.albums.count == 1 && m.tracks.count == 1)
        #expect(CatalogSearch.search("   ", artists: artists, albums: albums, tracks: tracks).isEmpty)
    }

    @Test func catalogCacheRoundTrip() async throws {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let cache = CatalogCache(directory: dir)
        var snap = CatalogSnapshot(host: "192.168.1.28")
        snap.albums = [Album(id: 1, name: "Mezzanine", artistName: "Massive Attack")]
        snap.albumsAt = Date()
        await cache.save(snap)
        let back = await cache.load(host: "192.168.1.28")
        #expect(back.albums?.first?.name == "Mezzanine")
        #expect(CatalogCache.isFresh(back.albumsAt))
        #expect(!CatalogCache.isFresh(Date(timeIntervalSinceNow: -8 * 24 * 3600)))
        try? FileManager.default.removeItem(at: dir)
    }
}

final class AttemptCounter: @unchecked Sendable {
    private let lock = NSLock()
    private(set) var timeouts: [TimeInterval] = []
    func next(timeout: TimeInterval) -> Int {
        lock.withLock {
            timeouts.append(timeout)
            return timeouts.count
        }
    }
}

@Suite("Audio format badges")
struct FormatTests {
    @Test(arguments: [
        (AudioFormat(codec: "flac", sampleRate: 96000, bitDepth: 24), "FLAC 24/96", true),
        (AudioFormat(codec: "flac", sampleRate: 44100, bitDepth: 16), "FLAC 16/44.1", false),
        (AudioFormat(codec: "dsd", sampleRate: 2_822_400, bitDepth: 1), "DSD64", true),
        (AudioFormat(codec: "dsf", sampleRate: 5_644_800, bitDepth: 1), "DSD128", true),
        // The library gives DSD the rate / 32 at 32 bits (seen on a HAP-S1, 0019404R).
        (AudioFormat(codec: "dsf", sampleRate: 88_200, bitDepth: 32), "DSD64", true),
        (AudioFormat(codec: "dsdiff", sampleRate: 176_400, bitDepth: 32), "DSD128", true),
        (AudioFormat(codec: "mp3", sampleRate: 44100, bitDepth: 16, bitRate: 320_000), "MP3 320k", false),
        (AudioFormat(codec: "wav", sampleRate: 192_000, bitDepth: 24), "WAV 24/192", true),
        (AudioFormat(), "", false),
    ])
    func badge(format: AudioFormat, expected: String, hiRes: Bool) {
        #expect(format.badge == expected)
        #expect(format.isHiRes == hiRes)
    }
}
