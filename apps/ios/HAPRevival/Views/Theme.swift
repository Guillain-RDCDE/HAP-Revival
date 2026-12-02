import HAPKit
import SwiftUI

/// HAP Revival's own look: near-black surfaces, warm "ember" accent taken from
/// a valve glowing behind a vinyl record. Deliberately nobody else's green.
enum Theme {
    static let background = Color(red: 0.043, green: 0.043, blue: 0.059)
    static let surface = Color(red: 0.090, green: 0.090, blue: 0.110)
    static let elevated = Color(red: 0.140, green: 0.140, blue: 0.165)
    static let hairline = Color.white.opacity(0.08)
    static let ember = Color(red: 1.0, green: 0.478, blue: 0.239)      // #FF7A3D
    static let amber = Color(red: 1.0, green: 0.710, blue: 0.278)      // #FFB547
    static let hiRes = Color(red: 0.98, green: 0.80, blue: 0.36)
    static let dsd = Color(red: 0.55, green: 0.78, blue: 1.0)
    static let secondaryText = Color.white.opacity(0.62)
    static let tertiaryText = Color.white.opacity(0.40)

    static let accentGradient = LinearGradient(colors: [ember, amber], startPoint: .topLeading, endPoint: .bottomTrailing)

    /// A stable, pleasant gradient for things without artwork (playlists, artists without albums).
    static func gradient(for seed: String) -> LinearGradient {
        let palettes: [[Color]] = [
            [Color(red: 0.95, green: 0.42, blue: 0.27), Color(red: 0.55, green: 0.16, blue: 0.36)],
            [Color(red: 0.27, green: 0.52, blue: 0.95), Color(red: 0.16, green: 0.20, blue: 0.48)],
            [Color(red: 0.99, green: 0.72, blue: 0.30), Color(red: 0.80, green: 0.30, blue: 0.20)],
            [Color(red: 0.36, green: 0.80, blue: 0.70), Color(red: 0.10, green: 0.34, blue: 0.40)],
            [Color(red: 0.70, green: 0.45, blue: 0.95), Color(red: 0.25, green: 0.15, blue: 0.50)],
            [Color(red: 0.95, green: 0.45, blue: 0.62), Color(red: 0.40, green: 0.12, blue: 0.30)],
        ]
        var hash: UInt64 = 1469598103934665603
        for b in seed.utf8 { hash = (hash ^ UInt64(b)) &* 1099511628211 }
        let p = palettes[Int(hash % UInt64(palettes.count))]
        return LinearGradient(colors: p, startPoint: .topLeading, endPoint: .bottomTrailing)
    }

    static func color(_ rgba: RGBA?) -> Color? {
        guard let rgba else { return nil }
        return Color(red: Double(rgba.r) / 255, green: Double(rgba.g) / 255, blue: Double(rgba.b) / 255)
    }
}

extension View {
    /// The section titles of shelves and lists.
    func shelfTitle() -> some View {
        font(.system(size: 22, weight: .bold)).foregroundStyle(.white)
    }
}

/// "FLAC 24/96", gold when better than CD, blue for DSD.
struct FormatBadge: View {
    let format: AudioFormat
    var compact = false

    var body: some View {
        if !format.badge.isEmpty {
            let tint: Color = format.isDSD ? Theme.dsd : format.isHiRes ? Theme.hiRes : Color.white.opacity(0.55)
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
    var color: Color = Theme.ember

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 12, paused: !playing)) { context in
            let t = context.date.timeIntervalSinceReferenceDate
            HStack(alignment: .bottom, spacing: 2) {
                ForEach(0..<3, id: \.self) { i in
                    let h = playing ? 0.35 + 0.65 * abs(sin(t * (3.1 + Double(i) * 1.7) + Double(i))) : 0.35
                    Capsule().fill(color).frame(width: 3, height: 14 * h)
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
                    LinearGradient(colors: [.clear, .white.opacity(0.08), .clear], startPoint: .leading, endPoint: .trailing)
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
        return f.localizedString(for: date, relativeTo: Date())
    }
}
