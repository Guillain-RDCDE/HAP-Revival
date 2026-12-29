import Foundation
import HAPKit
import Testing
@testable import HAPRevival

@Suite("Plain error messages")
struct ErrorMessageTests {
    static let languages = ["en", "fr", "de", "es", "it", "ja", "zh-Hans", "ru"]

    private func sentence(_ kind: FailureKind, in language: String) throws -> String {
        let path = try #require(Bundle.main.path(forResource: language, ofType: "lproj"), "no \(language).lproj")
        let bundle = try #require(Bundle(path: path))
        return bundle.localizedString(forKey: UserFacingError.messageKey(kind), value: "\u{0}missing", table: nil)
    }

    @Test(arguments: FailureKind.allCases)
    func everyKindHasASentenceInEveryLanguage(kind: FailureKind) throws {
        var seen: Set<String> = []
        for language in Self.languages {
            let text = try sentence(kind, in: language)
            #expect(!text.hasPrefix("\u{0}"), "\(kind) has no \(language) text")
            #expect(text != UserFacingError.messageKey(kind))
            #expect(!text.isEmpty && text.count < 160, "\(kind)/\(language) is not short: \(text)")
            seen.insert(text)
        }
        #expect(seen.count == Self.languages.count, "\(kind): some languages share a text (untranslated?)")
    }

    @Test func kindsReadDifferently() throws {
        let english = try FailureKind.allCases.map { try sentence($0, in: "en") }
        #expect(Set(english).count == english.count)
    }

    @Test(arguments: [
        (HAPError.network(.timedOut, "URLError -1001: The request timed out.") as Error, FailureKind.timeout),
        (HAPError.network(.refused, "URLError -1004: Could not connect to the server."), .refused),
        (HAPError.network(.offline, "URLError -1009"), .noNetwork),
        (HAPError.network(.localNetworkDenied, "URLError -1009"), .localNetworkDenied),
        (HAPError.method(code: 1, message: "Any", method: "updatePlaylist"), .busy),
        (PlaylistEditError.staleVersion, .stalePlaylist),
        (HAPError.http(404, "/audio/albums/9"), .notFound),
        (HAPError.decoding("not JSON: <html>"), .unknown),
    ])
    func theSentenceNeverCarriesTheTechnicalText(error: Error, kind: FailureKind) {
        let shown = UserFacingError(error)
        #expect(shown.kind == kind)
        #expect(!shown.detail.isEmpty)
        for jargon in ["URLError", "-100", "[1", "Any", "HTTP", "JSON", "updatePlaylist", "/audio/"] {
            #expect(!shown.message.contains(jargon), "\(shown.message) shows \(jargon)")
        }
        #expect(CatalogStore.message(error) == shown.message)
    }

    @MainActor
    @Test func failedPhasesCarryThePlainError() {
        let phase = CatalogStore.Phase.failed(UserFacingError(HAPError.network(.timedOut, "x")))
        guard case .failed(let error) = phase else { Issue.record("not failed"); return }
        #expect(error.message == String(localized: "error.timeout"))
    }
}
