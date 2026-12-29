import Foundation
import HAPKit
import Testing
@testable import HAPRevival

@MainActor
@Suite("App logic")
struct AppTests {
    @Test func positionAdvancesOnlyWhilePlaying() {
        let store = PlayerStore()
        store.inject(NowPlaying(state: .playing, title: "T", positionSec: 10, durationSec: 100))
        let later = store.readAt.addingTimeInterval(5)
        #expect(abs(store.position(at: later) - 15) < 0.01)
        store.inject(NowPlaying(state: .paused, title: "T", positionSec: 10, durationSec: 100))
        #expect(store.position(at: store.readAt.addingTimeInterval(30)) == 10)
    }

    @Test func positionNeverPassesTheEnd() {
        let store = PlayerStore()
        store.inject(NowPlaying(state: .playing, title: "T", positionSec: 98, durationSec: 100))
        #expect(store.position(at: store.readAt.addingTimeInterval(60)) == 100)
    }

    @Test func scrubbingWins() {
        let store = PlayerStore()
        store.inject(NowPlaying(state: .playing, title: "T", positionSec: 10, durationSec: 100))
        store.scrubbing = 42
        #expect(store.position(at: Date()) == 42)
    }

    @Test func recentlyAddedAlbumsAreUniqueAndOrdered() {
        let catalog = CatalogStore()
        let tracks = [
            Track(id: 1, name: "a", albumID: 10, albumName: "Ten"),
            Track(id: 2, name: "b", albumID: 10, albumName: "Ten"),
            Track(id: 3, name: "c", albumID: 20, albumName: "Twenty"),
            Track(id: 4, name: "d"),
        ]
        catalog.inject(albums: [Album(id: 20, name: "Twenty", artistName: "Full record")], newlyAdded: tracks)
        #expect(catalog.recentlyAddedAlbums.map(\.id) == [10, 20])
        // The catalogue's richer record is preferred over the track's stub.
        #expect(catalog.recentlyAddedAlbums[1].artistName == "Full record")
    }

    @Test func artistCoverComesFromTheirAlbum() {
        let catalog = CatalogStore()
        catalog.inject(artists: [Artist(id: 1, name: "Björk")], albums: [Album(id: 5, name: "Vespertine", artistName: "björk")])
        #expect(catalog.coverAlbum(forArtist: "Björk")?.id == 5)
        #expect(catalog.coverAlbum(forArtist: "Nobody") == nil)
    }

    @Test func dailyPicksAreStable() {
        let catalog = CatalogStore()
        catalog.inject(albums: (1...40).map { Album(id: $0, name: "A\($0)") })
        #expect(catalog.albumPicks.map(\.id) == catalog.albumPicks.map(\.id))
        #expect(catalog.albumPicks.count == 16)
    }

    @Test func searchFallsBackToKnownTracksBeforeTheIndex() {
        let catalog = CatalogStore()
        catalog.inject(favorites: [Track(id: 9, name: "So What", artistName: "Miles Davis")])
        #expect(catalog.search("so what").tracks.map(\.id) == [9])
    }

    @Test func aTrackThatStoppedMovingIsNotPlaying() {
        let t0 = Date()
        let playing = NowPlaying(state: .playing, title: "Voyage, voyage", uri: "audio:track?id=7", positionSec: 120, durationSec: 260)
        let earlier = PlayerStore.Reading(np: playing, raw: .playing, at: t0)
        // Same position 10 s later: the player says PLAYING, but nothing moves.
        #expect(PlayerStore.realState(playing, previous: earlier, power: "active", now: t0.addingTimeInterval(10)).state == .stopped)
        // Moving: playing.
        var later = playing
        later.positionSec = 130
        #expect(PlayerStore.realState(later, previous: earlier, power: "active", now: t0.addingTimeInterval(10)).state == .playing)
        // At the end of the track, or in standby: stopped.
        var ended = playing
        ended.positionSec = 260
        #expect(PlayerStore.realState(ended, previous: nil, power: "active").state == .stopped)
        #expect(PlayerStore.realState(playing, previous: nil, power: "standby").state == .stopped)
        // Too soon to tell: trusted.
        #expect(PlayerStore.realState(playing, previous: earlier, power: "active", now: t0.addingTimeInterval(2)).state == .playing)
        // A stream without a library id or duration is never second-guessed.
        let radio = NowPlaying(state: .playing, title: "FIP", uri: "netradio:x", positionSec: 0, durationSec: 0)
        #expect(PlayerStore.realState(radio, previous: .init(np: radio, raw: .playing, at: t0), power: "active", now: t0.addingTimeInterval(30)).state == .playing)
    }

    @Test func listsGroupByAlbumInTheirOwnOrder() {
        let tracks = [
            Track(id: 1, name: "a", artistName: "X", albumID: 20, albumName: "Twenty"),
            Track(id: 2, name: "b", artistName: "Y", albumID: 10, albumName: "Ten"),
            Track(id: 3, name: "c", artistName: "X", albumID: 20, albumName: "Twenty"),
            Track(id: 4, name: "d"),  // no album: left out
            Track(id: 5, name: "e", artistName: "Y", albumID: 10, albumName: "Ten"),
            Track(id: 6, name: "f", artistName: "Z", albumID: 30, albumName: "Thirty"),
        ]
        let full = Album(id: 10, name: "Ten (Deluxe)", artistName: "Y", trackCount: 12)
        let groups = CatalogStore.albumGroups(tracks) { $0 == 10 ? full : nil }
        #expect(groups.map(\.album.id) == [20, 10, 30])  // first occurrence decides
        #expect(groups.map(\.count) == [2, 2, 1])
        #expect(groups[1].tracks.map(\.id) == [2, 5])  // with their tracks, in the list's order
        #expect(groups[1].album.name == "Ten (Deluxe)")  // the database's record when known
        #expect(groups[0].album.name == "Twenty")         // else the track's
    }

    @Test func theDisplayPreferenceDecidesUnlessTheListSaysTracks() {
        let saved = UserDefaults.standard.string(forKey: ListDisplay.key)
        defer { UserDefaults.standard.set(saved, forKey: ListDisplay.key) }
        UserDefaults.standard.removeObject(forKey: ListDisplay.key)
        #expect(ListDisplay.current == .byAlbum)  // the default
        #expect(ListDisplay.resolved(byAlbum: true) == .byAlbum)
        #expect(ListDisplay.resolved(byAlbum: false) == .byTrack)
        UserDefaults.standard.set(ListDisplay.byAlbumWithTracks.rawValue, forKey: ListDisplay.key)
        #expect(ListDisplay.resolved(byAlbum: true) == .byAlbumWithTracks)
        #expect(ListModePicker.load("never-set-\(UUID())") == true)
        UserDefaults.standard.set(ListDisplay.byTrack.rawValue, forKey: ListDisplay.key)
        #expect(ListModePicker.load("never-set-\(UUID())") == false)  // a list starts from the global choice
        #expect(ListDisplay.resolved(byAlbum: true) == .byAlbum)     // its Albums toggle still shows albums
    }

    @Test func nowPlayingLeadsToTheAlbumArtistFirst() {
        let various = Artist(id: 7, name: "Various Artists")
        #expect(CatalogStore.chooseArtist(albumArtist: various, trackArtistID: 3, trackArtistName: "Björk") == various)
        #expect(CatalogStore.chooseArtist(albumArtist: nil, trackArtistID: 3, trackArtistName: "Björk") == Artist(id: 3, name: "Björk"))
        #expect(CatalogStore.chooseArtist(albumArtist: nil, trackArtistID: nil, trackArtistName: "Radio") == nil)
    }

    @Test func routesFromNowPlayingCarryTheTrack() {
        let album = Album(id: 10, name: "Ten")
        let route = Route.albumTrack(album, 1003)
        guard case .albumTrack(let a, let t) = route else { Issue.record("wrong route"); return }
        #expect(a.id == 10 && t == 1003)
    }

    @Test func durations() {
        #expect(Format.duration(0) == "0:00")
        #expect(Format.duration(61.9) == "1:01")
        #expect(Format.duration(3725) == "1:02:05")
        #expect(Format.duration(.nan) == "0:00")
    }

    @Test func silentWAVIsAValidHeader() {
        let wav = LockScreenControls.silentWAV(sampleRate: 8000)
        #expect(wav.count == 44 + 16000)
        #expect(String(decoding: wav.prefix(4), as: UTF8.self) == "RIFF")
        #expect(String(decoding: wav[8..<12], as: UTF8.self) == "WAVE")
    }

    @Test func soundTargetsHaveNames() {
        for target in ["dsee", "dseeHX", "dsdRemastering", "gaplessPlayback", "volumeNormalization", "oversampling",
                       "toneControlBass", "toneControlTreble", "toneControlBypass"] {
            #expect(SoundNames.title(target) != target)
        }
        #expect(SoundNames.title("somethingNew") == "somethingNew")
    }

    @Test func aDraggedRowLandsWhereThePlayerCountsIt() {
        // [a, b, c]: dragging a below c is SwiftUI destination 3, the player's position 2.
        #expect(CatalogStore.playerPosition(movingFrom: 0, toOffset: 3) == 2)
        #expect(CatalogStore.playerPosition(movingFrom: 2, toOffset: 0) == 0)
        #expect(CatalogStore.playerPosition(movingFrom: 1, toOffset: 1) == 1)
        #expect(CatalogStore.playerPosition(movingFrom: 1, toOffset: 2) == 1)  // dropped where it was
        var list = ["a", "b", "c"]
        list.move(fromOffsets: [0], toOffset: 3)
        #expect(list.firstIndex(of: "a") == CatalogStore.playerPosition(movingFrom: 0, toOffset: 3))
    }

    @Test func playingAListWithoutAPlayerSendsNothing() async throws {
        let store = PlayerStore()
        // Not connected: nothing is sent and nothing changes.
        try await store.play(list: [Track(id: 1, name: "a")], from: 0)
        #expect(store.nowPlaying == .idle)
    }

    @Test func automaticPlaylistsGetLocalNames() {
        #expect(PlaylistNames.display(Playlist(id: -1, name: "Newly Added")) != "auto.newlyAdded")
        #expect(PlaylistNames.display(Playlist(id: 3, name: "Mine")) == "Mine")
    }
}

@Suite("Localisation")
struct LocalisationTests {
    static let languages = ["en", "fr", "de", "es", "it", "ja", "zh-Hans", "ru"]

    private func bundle(_ lang: String) -> Bundle? {
        let main = Bundle(for: BundleToken.self).bundleURL.deletingLastPathComponent().deletingLastPathComponent()
        let app = Bundle.main.bundleIdentifier == "us.poulpe.haprevival" ? Bundle.main : Bundle(url: main)
        guard let path = (app ?? Bundle.main).path(forResource: lang, ofType: "lproj") else { return nil }
        return Bundle(path: path)
    }

    @Test(arguments: languages)
    func everyLanguageShipsAndTranslatesTheTabs(lang: String) throws {
        let b = try #require(bundle(lang), "missing \(lang).lproj")
        for key in ["tab.home", "tab.search", "tab.library", "tab.player", "sound.dsee.note", "catalog.slowNote",
                    "list.playAll", "list.playFailed", "playlist.saving", "playlist.editFailed", "playlist.changed"] {
            let value = b.localizedString(forKey: key, value: "§", table: nil)
            #expect(value != "§" && value != key, "\(lang): \(key)")
        }
    }

    @MainActor
    @Test func languagePickerRestoresScriptAndRegionTags() {
        #expect(LanguagePicker.selection(for: "zh-Hans") == "zh-Hans")
        #expect(LanguagePicker.selection(for: "zh-Hans-CN") == "zh-Hans")
        #expect(LanguagePicker.selection(for: "fr_CA") == "fr")
        #expect(LanguagePicker.selection(for: "zh-Hant") == "system")
        #expect(LanguagePicker.selection(for: "ru-RU") == "ru")
    }

    @Test(arguments: [(1, "1 трек"), (2, "2 трека"), (5, "5 треков"), (11, "11 треков"), (21, "21 трек"), (104, "104 трека")])
    func russianPicksItsPluralForm(count: Int, expected: String) throws {
        let b = try #require(bundle("ru"))
        let format = b.localizedString(forKey: "lib.trackCount %lld", value: nil, table: nil)
        #expect(String(format: format, locale: Locale(identifier: "ru"), count) == expected)
    }

    @Test func frenchIsFrench() throws {
        let b = try #require(bundle("fr"))
        #expect(b.localizedString(forKey: "tab.library", value: nil, table: nil) == "Bibliothèque")
    }
}

private final class BundleToken {}

/// End to end against `tools/mock_hap.py` (or `Tools/demo_player.py`), never a
/// real player. Runs only when asked:
///   TEST_RUNNER_HAP_MOCK=127.0.0.1:60200 xcodebuild test …
@MainActor
@Suite("Against the mock player", .serialized, .enabled(if: ProcessInfo.processInfo.environment["HAP_MOCK"] != nil))
struct MockPlayerTests {
    let connection: HAPConnection = {
        let spec = ProcessInfo.processInfo.environment["HAP_MOCK"] ?? "127.0.0.1:60200"
        let parts = spec.split(separator: ":")
        return HAPConnection(host: String(parts[0]), port: parts.count > 1 ? Int(parts[1]) ?? HAPPort.api : HAPPort.api)
    }()

    @Test func anAlbumPlaysAsAQueueAndNextPreviousMoveInsideIt() async throws {
        let client = HAPClient(connection: connection)
        let library = HAPLibrary(connection: connection)
        var tracks: [Track] = []
        for album in try await library.allAlbums() where album.trackCount >= 3 {
            tracks = try await library.albumTracks(album.id).filter(\.isPlayable)
            if tracks.count >= 3 { break }
        }
        try #require(tracks.count >= 3)
        // Disc and track order, though the mock (like the player) lists them newest first.
        #expect(tracks.map(\.trackNumber) == tracks.map(\.trackNumber).sorted())

        let store = PlayerStore()
        store.start(client: client, usePush: false)
        defer { store.stop() }
        try await store.play(list: tracks, from: 1)
        var np = try await client.nowPlaying()
        #expect(np.listCount == tracks.count)
        #expect(np.listIndex == 1)
        #expect(np.trackID == tracks[1].id)
        try await client.next()
        np = try await client.nowPlaying()
        #expect(np.listIndex == 2 && np.trackID == tracks[2].id)
        try await client.previous()
        try await client.previous()
        np = try await client.nowPlaying()
        #expect(np.listIndex == 0 && np.trackID == tracks[0].id)
        #expect(np.listCount == tracks.count)
    }

    @Test func volumeStepsAndMuteComeBackToWhereTheyWere() async throws {
        let client = HAPClient(connection: connection)
        let before = try await client.volumeInfo()
        if before.isAdjustable {
            try await client.setVolume(before.volume + before.step)
            try await client.setVolume(before.volume)
        } else {
            try await client.stepVolume(up: true)
            try await client.stepVolume(up: false)
        }
        try await client.toggleMute()
        try await client.toggleMute()
        let after = try await client.volumeInfo()
        #expect(after.volume == before.volume)
        #expect(after.mute == before.mute)
    }

    @Test func aPlaylistTrackIsRemovedAndMoved() async throws {
        let library = HAPLibrary(connection: connection)
        let editor = PlaylistEditor(connection: connection)
        let catalog = CatalogStore()
        catalog.start(connection: connection)
        defer { catalog.stop() }
        // Let the catalogue's first listings land, so they cannot overwrite the new playlist's row.
        for _ in 0..<100 where catalog.snapshot == nil || catalog.isReadingRoots || catalog.playlistsPhase != .loaded {
            try await Task.sleep(for: .milliseconds(100))
        }
        let ids = Array(try await library.playlistTracks(Playlist.Automatic.newlyAdded.rawValue).map(\.id).prefix(4))
        try #require(ids.count == 4)
        let id = try await catalog.createPlaylist(named: "HAP-Revival test \(UUID().uuidString.prefix(4))", with: ids)
        let playlist = try #require(catalog.playlists.first { $0.id == id })

        try await catalog.removeTrack(ids[1], at: 1, from: playlist)
        #expect(try await library.playlistTracks(id).map(\.id) == [ids[0], ids[2], ids[3]])

        try await catalog.moveTrack(ids[0], from: 0, to: 2, in: playlist)
        #expect(try await library.playlistTracks(id).map(\.id) == [ids[2], ids[3], ids[0]])

        // A version that is not the current one: refused, nothing changed, nothing resent.
        await #expect(throws: PlaylistEditError.staleVersion) {
            try await editor.remove(trackID: ids[2], at: 0, from: id, version: 0)
        }
        // The track moved under us: refused before anything is sent.
        await #expect(throws: PlaylistEditError.changed) {
            try await catalog.removeTrack(ids[1], at: 0, from: playlist)
        }
        #expect(try await library.playlistTracks(id).map(\.id) == [ids[2], ids[3], ids[0]])

        // The playlist plays as the queue.
        let start = try await HAPClient(connection: connection).playPlaylist(id, startTrackID: ids[3])
        #expect(start.count == 3 && start.startIndex == 1)

        try await editor.delete(playlistID: id)
    }
}
