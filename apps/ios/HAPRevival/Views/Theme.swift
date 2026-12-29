import HAPKit
import SwiftUI

/// An sRGB colour as numbers, so contrast can be checked (WCAG) in tests.
struct RGB: Hashable, Sendable {
    var r: Double, g: Double, b: Double

    init(_ hex: UInt32) {
        r = Double((hex >> 16) & 0xFF) / 255
        g = Double((hex >> 8) & 0xFF) / 255
        b = Double(hex & 0xFF) / 255
    }

    init(r: Double, g: Double, b: Double) {
        self.r = r; self.g = g; self.b = b
    }

    var color: Color { Color(red: r, green: g, blue: b) }

    func mixed(with other: RGB, by t: Double) -> RGB {
        RGB(r: r + (other.r - r) * t, g: g + (other.g - g) * t, b: b + (other.b - b) * t)
    }

    /// WCAG relative luminance.
    var luminance: Double {
        func lin(_ c: Double) -> Double { c <= 0.03928 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4) }
        return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)
    }

    /// WCAG contrast ratio, 1…21.
    func contrast(with other: RGB) -> Double {
        let a = luminance, b = other.luminance
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }
}

/// One look: background, surfaces, text, accent and its gradient.
struct Palette: Hashable, Sendable {
    var background: RGB
    var surface: RGB
    var elevated: RGB
    var text: RGB
    var secondaryText: RGB
    var tertiaryText: RGB
    var accent: RGB
    var accent2: RGB
    /// Text and icons drawn on the accent (play buttons).
    var onAccent: RGB
    var isLight = false

    /// Quick-access tiles and placeholders: the raised surface with a breath of
    /// the accent — never a rainbow.
    var tile: RGB { elevated.mixed(with: accent, by: isLight ? 0.10 : 0.12) }
    /// A second, quieter tile shade, so neighbouring placeholders differ a little.
    var tileAlt: RGB { surface.mixed(with: accent, by: isLight ? 0.06 : 0.07) }
}

/// The ready-made themes (Settings › Appearance).
enum ThemeID: String, CaseIterable, Identifiable, Sendable {
    case ember, deepBlack, graphite, midnight, walnut, vintage, champagne, forest, burgundy, paper, daylight, contrast, album

    var id: String { rawValue }

    var title: String {
        switch self {
        case .ember: return String(localized: "theme.ember")
        case .deepBlack: return String(localized: "theme.deepBlack")
        case .graphite: return String(localized: "theme.graphite")
        case .midnight: return String(localized: "theme.midnight")
        case .walnut: return String(localized: "theme.walnut")
        case .vintage: return String(localized: "theme.vintage")
        case .champagne: return String(localized: "theme.champagne")
        case .forest: return String(localized: "theme.forest")
        case .burgundy: return String(localized: "theme.burgundy")
        case .paper: return String(localized: "theme.paper")
        case .daylight: return String(localized: "theme.daylight")
        case .contrast: return String(localized: "theme.contrast")
        case .album: return String(localized: "theme.album")
        }
    }

    /// The album theme's look before any album plays, and its base.
    static let albumFallback = RGB(0x3A4A6B)

    func palette(albumColor: RGB? = nil) -> Palette {
        switch self {
        case .ember: return Palette(background: RGB(0x0B0B0F), surface: RGB(0x17171C), elevated: RGB(0x26262C), text: RGB(0xFFFFFF), secondaryText: RGB(0xABABB3), tertiaryText: RGB(0x93939B), accent: RGB(0xFF7A3D), accent2: RGB(0xFFB547), onAccent: RGB(0x000000))
        case .deepBlack: return Palette(background: RGB(0x000000), surface: RGB(0x0E0E10), elevated: RGB(0x1C1C1F), text: RGB(0xFFFFFF), secondaryText: RGB(0xABABB0), tertiaryText: RGB(0x929297), accent: RGB(0xD7D7DC), accent2: RGB(0x8E8E93), onAccent: RGB(0x000000))
        case .graphite: return Palette(background: RGB(0x1C1D20), surface: RGB(0x26282C), elevated: RGB(0x33363B), text: RGB(0xF4F5F7), secondaryText: RGB(0xB9BCC2), tertiaryText: RGB(0xA2A6AD), accent: RGB(0x8BB8FF), accent2: RGB(0xB7CFFF), onAccent: RGB(0x000000))
        case .midnight: return Palette(background: RGB(0x0A1024), surface: RGB(0x121A35), elevated: RGB(0x1C2648), text: RGB(0xF2F5FF), secondaryText: RGB(0xAEB8D6), tertiaryText: RGB(0x97A2C4), accent: RGB(0x7DB0FF), accent2: RGB(0xA99BFF), onAccent: RGB(0x000000))
        case .walnut: return Palette(background: RGB(0x1E140E), surface: RGB(0x2A1C13), elevated: RGB(0x3A281B), text: RGB(0xFBF3EA), secondaryText: RGB(0xCDB9A6), tertiaryText: RGB(0xB8A18C), accent: RGB(0xE8AA5E), accent2: RGB(0xF2C98A), onAccent: RGB(0x000000))
        case .vintage: return Palette(background: RGB(0x16181B), surface: RGB(0x24272C), elevated: RGB(0x33373D), text: RGB(0xF1F3F6), secondaryText: RGB(0xBCC1C8), tertiaryText: RGB(0xA5ABB3), accent: RGB(0xFFB000), accent2: RGB(0xD9DDE3), onAccent: RGB(0x000000))
        case .champagne: return Palette(background: RGB(0x17140F), surface: RGB(0x241F17), elevated: RGB(0x332C21), text: RGB(0xFAF4E8), secondaryText: RGB(0xCFC3AC), tertiaryText: RGB(0xB9AB91), accent: RGB(0xE6CC9E), accent2: RGB(0xC9A86A), onAccent: RGB(0x000000))
        case .forest: return Palette(background: RGB(0x0C1711), surface: RGB(0x13231A), elevated: RGB(0x1D3226), text: RGB(0xEEF7F0), secondaryText: RGB(0xAFC7B6), tertiaryText: RGB(0x97B19E), accent: RGB(0x86CC93), accent2: RGB(0xC8D98A), onAccent: RGB(0x000000))
        case .burgundy: return Palette(background: RGB(0x1A0A0E), surface: RGB(0x2A1117), elevated: RGB(0x3B1A22), text: RGB(0xFCEFF1), secondaryText: RGB(0xD3B1B7), tertiaryText: RGB(0xC0979F), accent: RGB(0xF08292), accent2: RGB(0xF0A3A0), onAccent: RGB(0x000000))
        case .paper: return Palette(background: RGB(0xF6F1E7), surface: RGB(0xFFFDF8), elevated: RGB(0xEAE2D2), text: RGB(0x1D1A16), secondaryText: RGB(0x514B44), tertiaryText: RGB(0x5F5850), accent: RGB(0xA8481A), accent2: RGB(0x9C5A1E), onAccent: RGB(0xFFFFFF), isLight: true)
        case .daylight: return Palette(background: RGB(0xF2F3F5), surface: RGB(0xFFFFFF), elevated: RGB(0xE4E6EA), text: RGB(0x111317), secondaryText: RGB(0x4A4F57), tertiaryText: RGB(0x575C65), accent: RGB(0x0B5FCC), accent2: RGB(0x2C68C0), onAccent: RGB(0xFFFFFF), isLight: true)
        case .contrast: return Palette(background: RGB(0x000000), surface: RGB(0x0A0A0A), elevated: RGB(0x1A1A1A), text: RGB(0xFFFFFF), secondaryText: RGB(0xE6E6E6), tertiaryText: RGB(0xCFCFCF), accent: RGB(0xFFD60A), accent2: RGB(0xFFE45C), onAccent: RGB(0x000000))
        case .album: return Self.albumPalette(albumColor ?? Self.albumFallback)
        }
    }

    /// Dark surfaces steeped in the album's colour; the accent is the colour
    /// itself, lightened until it reads on them (WCAG AA).
    static func albumPalette(_ c: RGB) -> Palette {
        let black = RGB(0x000000), white = RGB(0xFFFFFF)
        let bg = c.mixed(with: black, by: 0.86)
        var accent = c
        var t = 0.0
        while accent.contrast(with: c.mixed(with: black, by: 0.68)) < 4.6 && t < 1 {
            t += 0.05
            accent = c.mixed(with: white, by: t)
        }
        return Palette(
            background: bg, surface: c.mixed(with: black, by: 0.78), elevated: c.mixed(with: black, by: 0.68),
            text: RGB(0xFFFFFF), secondaryText: RGB(0xDADADA), tertiaryText: RGB(0xC6C6C6),
            accent: accent, accent2: accent.mixed(with: white, by: 0.3), onAccent: RGB(0x000000))
    }
}

/// The chosen theme, saved, applied at once everywhere (views read `Theme.*`,
/// which reads this observable store, so a change redraws what uses it).
@MainActor
@Observable
final class ThemeStore {
    static let shared = ThemeStore()

    var theme: ThemeID {
        didSet { UserDefaults.standard.set(theme.rawValue, forKey: "theme.id") }
    }
    /// Light/dark: follow the system (a light theme by day, the chosen dark one at night).
    var followSystem: Bool {
        didSet { UserDefaults.standard.set(followSystem, forKey: "theme.followSystem") }
    }
    var systemIsDark = true
    /// The playing album's colour (the player's backgroundColorR/G/B), for the album theme.
    var albumColor: RGB?

    init() {
        theme = LaunchOptions.value("-HAPTheme").flatMap(ThemeID.init(rawValue:))
            ?? UserDefaults.standard.string(forKey: "theme.id").flatMap(ThemeID.init(rawValue:)) ?? .ember
        followSystem = UserDefaults.standard.bool(forKey: "theme.followSystem")
    }

    var effective: ThemeID {
        guard followSystem else { return theme }
        let isLight = theme.palette().isLight
        if systemIsDark && isLight { return .ember }
        if !systemIsDark && !isLight { return .paper }
        return theme
    }

    var palette: Palette { effective.palette(albumColor: albumColor) }
    var colorScheme: ColorScheme { palette.isLight ? .light : .dark }
}

/// HAP Revival's look, from the chosen theme. The default ("Ember") is the
/// original: near-black surfaces and a warm accent taken from a valve glowing
/// behind a vinyl record.
@MainActor
enum Theme {
    static var palette: Palette { ThemeStore.shared.palette }
    static var background: Color { palette.background.color }
    static var surface: Color { palette.surface.color }
    static var elevated: Color { palette.elevated.color }
    static var text: Color { palette.text.color }
    static var hairline: Color { palette.text.color.opacity(0.08) }
    static var ember: Color { palette.accent.color }
    static var amber: Color { palette.accent2.color }
    static var onAccent: Color { palette.onAccent.color }
    static var hiRes: Color { palette.isLight ? Color(red: 0.62, green: 0.42, blue: 0.0) : Color(red: 0.98, green: 0.80, blue: 0.36) }
    static var dsd: Color { palette.isLight ? Color(red: 0.05, green: 0.36, blue: 0.70) : Color(red: 0.55, green: 0.78, blue: 1.0) }
    static var secondaryText: Color { palette.secondaryText.color }
    static var tertiaryText: Color { palette.tertiaryText.color }

    static var accentGradient: LinearGradient {
        LinearGradient(colors: [ember, amber], startPoint: .topLeading, endPoint: .bottomTrailing)
    }

    static var tile: Color { palette.tile.color }

    /// A sober placeholder for things without artwork, in the theme's own
    /// colours: the raised surface lit by a breath of the accent, varied a
    /// little by `seed` so a row of them is not identical.
    static func gradient(for seed: String) -> LinearGradient {
        var hash: UInt64 = 1469598103934665603
        for b in seed.utf8 { hash = (hash ^ UInt64(b)) &* 1099511628211 }
        let p = palette
        let lift = Double(hash % 5) * 0.025
        let top = p.tile.mixed(with: p.accent, by: lift).color
        let bottom = p.tileAlt.color
        let corner: [(UnitPoint, UnitPoint)] = [(.topLeading, .bottomTrailing), (.top, .bottom), (.topTrailing, .bottomLeading)]
        let c = corner[Int((hash >> 8) % 3)]
        return LinearGradient(colors: [top, bottom], startPoint: c.0, endPoint: c.1)
    }

    nonisolated static func color(_ rgba: RGBA?) -> Color? {
        guard let rgba else { return nil }
        return Color(red: Double(rgba.r) / 255, green: Double(rgba.g) / 255, blue: Double(rgba.b) / 255)
    }
}

extension View {
    /// The section titles of shelves and lists.
    func shelfTitle() -> some View {
        font(.system(size: 22, weight: .bold)).foregroundStyle(Theme.text)
    }
}

/// "FLAC 24/96", gold when better than CD, blue for DSD.
struct FormatBadge: View {
    let format: AudioFormat
    var compact = false

    var body: some View {
        if !format.badge.isEmpty {
            let tint: Color = format.isDSD ? Theme.dsd : format.isHiRes ? Theme.hiRes : Theme.secondaryText
            HStack(spacing: 3) {
                if format.isHiRes && !compact {
                    Image(systemName: "waveform").font(.system(size: 8, weight: .bold))
                }
                Text(format.badge)
            }
            .font(.system(size: compact ? 9 : 10, weight: .bold, design: .rounded))
            .foregroundStyle(tint)
            .padding(.horizontal, 5)
            .padding(.vertical, 2)
            .background(RoundedRectangle(cornerRadius: 4).strokeBorder(tint.opacity(0.6), lineWidth: 1))
            .accessibilityLabel(Text(format.badge))
        }
    }
}

/// Three bars that dance while the player plays — the "this one" marker in track lists.
struct EqualizerBars: View {
    var playing: Bool
    var color: Color?

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 12, paused: !playing)) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            HStack(alignment: .bottom, spacing: 2) {
                ForEach(0..<3, id: \.self) { i in
                    let h = playing ? 0.35 + 0.65 * abs(sin(t * (3.1 + Double(i) * 1.7) + Double(i))) : 0.35
                    Capsule().fill(color ?? Theme.ember).frame(width: 3, height: 14 * h)
                }
            }
            .frame(width: 14, height: 14, alignment: .bottom)
        }
        .accessibilityHidden(true)
    }
}

/// A subtle loading placeholder.
struct Shimmer: ViewModifier {
    @State private var phase: CGFloat = -1

    func body(content: Content) -> some View {
        content
            .overlay {
                GeometryReader { geo in
                    LinearGradient(colors: [.clear, Theme.text.opacity(0.08), .clear], startPoint: .leading, endPoint: .trailing)
                        .frame(width: geo.size.width * 0.6)
                        .offset(x: phase * geo.size.width * 1.6)
                }
                .clipped()
            }
            .onAppear {
                withAnimation(.linear(duration: 1.4).repeatForever(autoreverses: false)) { phase = 1 }
            }
    }
}

extension View {
    func shimmer() -> some View { modifier(Shimmer()) }
}

enum Format {
    static func duration(_ seconds: Double) -> String {
        guard seconds.isFinite, seconds >= 0 else { return "0:00" }
        let s = Int(seconds.rounded(.down))
        return s >= 3600 ? String(format: "%d:%02d:%02d", s / 3600, (s / 60) % 60, s % 60)
            : String(format: "%d:%02d", s / 60, s % 60)
    }

    static func longDuration(_ seconds: Int) -> String {
        let f = DateComponentsFormatter()
        f.allowedUnits = seconds >= 3600 ? [.hour, .minute] : [.minute]
        f.unitsStyle = .short
        return f.string(from: TimeInterval(seconds)) ?? ""
    }

    static func ago(_ date: Date?) -> String {
        guard let date else { return "—" }
        let f = RelativeDateTimeFormatter()
        f.unitsStyle = .full
        f.dateTimeStyle = .named // "now", not "in 0 seconds"
        return f.localizedString(for: date, relativeTo: Date())
    }
}
