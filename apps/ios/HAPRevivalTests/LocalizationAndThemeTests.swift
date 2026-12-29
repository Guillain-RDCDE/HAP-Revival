import Foundation
import HAPKit
import Testing
@testable import HAPRevival

/// The sources, found from this file (tests run on the Mac that built them).
private let appRoot = URL(fileURLWithPath: #filePath).deletingLastPathComponent().deletingLastPathComponent()

@Suite("Every string in every language")
struct LocalizationTests {
    static let languages = ["en", "fr", "de", "es", "it", "ja", "zh-Hans", "ru"]
    /// Words that stay the same in every language: names and technical terms.
    static let sameEverywhere: Set<String> = [
        "DSEE", "DSEE HX", "HAP Revival", "%lld min", "Graphite", "Champagne", "Normal", "Bordeaux", "Petrol",
        "%1$lld of %2$lld", "Shuffle", "Repeat", "Album", "Albums", "Playlist", "Playlists", "Artist", "Hi-Res",
    ]

    /// Keys whose English word is also the right word in French or German
    /// (checked one by one: "Version", "Pause", "Position", "Standby", "Auto"…).
    static let cognates: Set<String> = [
        "about.version", "catalog.title", "connect.manual.placeholder", "error.details", "np.hiRes", "np.pause",
        "np.position", "power.standby", "sound.bass", "sound.oversampling", "sound.value.auto", "tab.player", "update.section", "vol.title",
    ]

    func catalog() throws -> [String: [String: Any]] {
        let url = appRoot.appendingPathComponent("HAPRevival/Resources/Localizable.xcstrings")
        let json = try JSONSerialization.jsonObject(with: Data(contentsOf: url)) as! [String: Any]
        return json["strings"] as! [String: [String: Any]]
    }

    private func values(_ loc: [String: Any]) -> [String] {
        if let unit = loc["stringUnit"] as? [String: Any] { return [unit["value"] as? String ?? ""] }
        if let v = (loc["variations"] as? [String: Any])?["plural"] as? [String: Any] {
            return v.values.compactMap { (($0 as? [String: Any])?["stringUnit"] as? [String: Any])?["value"] as? String }
        }
        return [""]
    }

    @Test func everyKeyIsTranslatedIntoEveryLanguage() throws {
        var problems: [String] = []
        for (key, entry) in try catalog() {
            let locs = entry["localizations"] as? [String: [String: Any]] ?? [:]
            for lang in Self.languages {
                guard let loc = locs[lang] else { problems.append("\(key): no \(lang)"); continue }
                if values(loc).contains(where: { $0.trimmingCharacters(in: .whitespaces).isEmpty }) {
                    problems.append("\(key): empty \(lang)")
                }
                if let unit = loc["stringUnit"] as? [String: Any], unit["state"] as? String != "translated" {
                    problems.append("\(key): \(lang) not translated")
                }
            }
            // No English left behind in another language (names and technical terms aside).
            if let en = locs["en"].map(values)?.first, en.count > 3, !Self.sameEverywhere.contains(en), !Self.cognates.contains(key) {
                for lang in ["fr", "de", "ja", "ru"] where locs[lang].map(values)?.first == en {
                    problems.append("\(key): \(lang) is the English text")
                }
            }
        }
        #expect(problems.isEmpty, "\(problems.sorted().joined(separator: "\n"))")
    }

    @Test func everyKeyUsedInTheCodeExists() throws {
        let keys = Set(try catalog().keys)
        let files = FileManager.default.enumerator(at: appRoot.appendingPathComponent("HAPRevival"), includingPropertiesForKeys: nil)!
            .compactMap { $0 as? URL }.filter { $0.pathExtension == "swift" }
        // String(localized: "key"), Text("key"), Label("key", …), Button("key"…), Toggle/Section/Picker("key")
        let pattern = try NSRegularExpression(pattern: #"(?:String\(localized: |Text\(|Label\(|Button\(|Section\(|LabeledContent\(|navigationTitle\(Text\()"([a-z][A-Za-z]+\.[A-Za-z.]+)(?: \\\([^"]*)?""#)
        var missing: Set<String> = []
        for file in files {
            let text = try String(contentsOf: file, encoding: .utf8)
            for m in pattern.matches(in: text, range: NSRange(text.startIndex..., in: text)) {
                let full = String(text[Range(m.range, in: text)!])
                let key = String(text[Range(m.range(at: 1), in: text)!])
                let args = full.components(separatedBy: "\\(").count - 1
                let candidates = keys.filter { $0 == key || $0.hasPrefix(key + " ") }
                if candidates.isEmpty || (args > 0 && !candidates.contains { $0.components(separatedBy: " ").count - 1 == args }) {
                    missing.insert("\(file.lastPathComponent): \(key)")
                }
            }
        }
        #expect(missing.isEmpty, "\(missing.sorted().joined(separator: "\n"))")
    }
}

@MainActor
@Suite("Themes stay readable (WCAG AA)")
struct ThemeTests {
    @Test(arguments: ThemeID.allCases)
    func textIsReadable(theme: ThemeID) {
        check(theme.palette(), theme.rawValue)
    }

    @Test func theAlbumThemeIsReadableWhateverTheCover() {
        let covers: [UInt32] = [0xFFFFFF, 0x000000, 0xFF0000, 0x00FF00, 0x0000FF, 0xFFFF00, 0x7F7F7F, 0x20103A, 0xE8D8C0, 0x0A4F2C]
        for c in covers { check(ThemeID.albumPalette(RGB(c)), String(format: "album %06X", c)) }
    }

    @Test func thereAreADozenThemesOrMore() {
        #expect(ThemeID.allCases.count >= 12)
        #expect(ThemeID.allCases.contains { $0.palette().isLight })
    }

    private func check(_ p: Palette, _ name: String) {
        for (label, text) in [("text", p.text), ("secondary", p.secondaryText), ("tertiary", p.tertiaryText), ("accent", p.accent)] {
            for (bgName, bg) in [("background", p.background), ("surface", p.surface), ("elevated", p.elevated)] {
                let ratio = text.contrast(with: bg)
                #expect(ratio >= 4.5, "\(name): \(label) on \(bgName) is \(String(format: "%.2f", ratio)):1")
            }
        }
        // Quick-access tiles and placeholders: their title in the text colour, their symbol in the accent.
        for (label, tile) in [("tile", p.tile), ("tileAlt", p.tileAlt)] {
            let text = p.text.contrast(with: tile)
            #expect(text >= 4.5, "\(name): text on \(label) is \(String(format: "%.2f", text)):1")
            let symbol = p.accent.contrast(with: tile)
            #expect(symbol >= 3.0, "\(name): accent symbol on \(label) is \(String(format: "%.2f", symbol)):1")
        }
        for (label, accent) in [("accent", p.accent), ("accent2", p.accent2)] {
            let ratio = p.onAccent.contrast(with: accent)
            #expect(ratio >= 4.5, "\(name): text on \(label) is \(String(format: "%.2f", ratio)):1")
        }
    }
}
