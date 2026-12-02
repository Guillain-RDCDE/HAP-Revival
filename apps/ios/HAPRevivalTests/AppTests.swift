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

    @Test func automaticPlaylistsGetLocalNames() {
        #expect(PlaylistNames.display(Playlist(id: -1, name: "Newly Added")) != "auto.newlyAdded")
        #expect(PlaylistNames.display(Playlist(id: 3, name: "Mine")) == "Mine")
    }
}

@Suite("Localisation")
struct LocalisationTests {
    static let languages = ["en", "fr", "de", "es", "it", "ja"]

    private func bundle(_ lang: String) -> Bundle? {
        let main = Bundle(for: BundleToken.self).bundleURL.deletingLastPathComponent().deletingLastPathComponent()
        let app = Bundle.main.bundleIdentifier == "org.haprevival.remote" ? Bundle.main : Bundle(url: main)
        guard let path = (app ?? Bundle.main).path(forResource: lang, ofType: "lproj") else { return nil }
        return Bundle(path: path)
    }

    @Test(arguments: languages)
    func everyLanguageShipsAndTranslatesTheTabs(lang: String) throws {
        let b = try #require(bundle(lang), "missing \(lang).lproj")
        for key in ["tab.home", "tab.search", "tab.library", "tab.player", "sound.dsee.note", "catalog.slowNote"] {
            let value = b.localizedString(forKey: key, value: "§", table: nil)
            #expect(value != "§" && value != key, "\(lang): \(key)")
        }
    }

    @Test func frenchIsFrench() throws {
        let b = try #require(bundle("fr"))
        #expect(b.localizedString(forKey: "tab.library", value: nil, table: nil) == "Bibliothèque")
    }
}

private final class BundleToken {}
