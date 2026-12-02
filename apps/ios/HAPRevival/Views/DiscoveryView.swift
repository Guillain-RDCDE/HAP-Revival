import HAPKit
import SwiftUI

/// The first run: the player's library arrives, and it shows.
///
/// A record that spins while the file comes in, its grooves filling from the
/// rim inwards with the bytes received; the stage, the bytes and the time left
/// written underneath. The app stays usable around it.
struct LibraryDiscoveryCard: View {
    @Environment(CatalogStore.self) private var catalog

    var body: some View {
        HStack(alignment: .center, spacing: 16) {
            VinylProgress(fraction: fraction, spinning: spinning)
                .frame(width: 92, height: 92)
            VStack(alignment: .leading, spacing: 5) {
                Text("discovery.title")
                    .font(.system(size: 16, weight: .bold))
                    .foregroundStyle(Theme.text)
                Text(stageLine)
                    .font(.system(size: 13, weight: .semibold).monospacedDigit())
                    .foregroundStyle(Theme.ember)
                    .contentTransition(.numericText())
                .animation(.easeInOut, value: stageLine)
                Text(detailLine)
                    .font(.system(size: 12))
                    .foregroundStyle(Theme.secondaryText)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 0)
        }
        .padding(14)
        .background(Theme.surface, in: RoundedRectangle(cornerRadius: 14, style: .continuous))
        .overlay(RoundedRectangle(cornerRadius: 14, style: .continuous).strokeBorder(Theme.hairline))
        .animation(.easeOut(duration: 0.4), value: fraction)
        .accessibilityElement(children: .combine)
    }

    private var fraction: Double {
        switch catalog.sync {
        case .downloading(let r, let t): return t > 0 ? min(1, Double(r) / Double(t)) * 0.92 : 0
        case .indexing: return 0.96
        case .done: return 1
        default: return 0
        }
    }

    /// The record turns in every phase but the last two: never a still screen.
    private var spinning: Bool {
        switch catalog.sync {
        case .done, .failed: return false
        default: return true
        }
    }

    private var stageLine: String {
        switch catalog.sync {
        case .idle, .checking: return String(localized: "discovery.connecting")
        case .waitingForFile: return String(localized: "discovery.preparing")
        case .downloading(let r, let t):
            guard t > 0 else { return String(localized: "discovery.preparing") }
            let pct = Int((Double(r) / Double(t) * 100).rounded(.down))
            return String(localized: "discovery.percent \(pct)")
        case .indexing: return String(localized: "discovery.indexing")
        case .done:
            let c = catalog.counts
            return String(localized: "discovery.done \(c.albums) \(c.artists) \(c.tracks)")
        case .failed: return String(localized: "discovery.failed")
        }
    }

    /// Bytes when there are some; never a duration (the player's own wait
    /// before the first byte cannot be predicted).
    private var detailLine: String {
        switch catalog.sync {
        case .downloading(let r, let t) where t > 0:
            return ByteCountFormatter.string(fromByteCount: r, countStyle: .file) + " / "
                + ByteCountFormatter.string(fromByteCount: t, countStyle: .file)
        case .failed(let e): return e.message
        case .done: return String(localized: "discovery.ready")
        default: return String(localized: "discovery.usable")
        }
    }
}

/// A record whose grooves fill as the download progresses.
struct VinylProgress: View {
    var fraction: Double
    var spinning: Bool

    var body: some View {
        TimelineView(.animation(minimumInterval: 1 / 30, paused: !spinning)) { context in
            let angle = spinning ? context.date.timeIntervalSinceReferenceDate * 200 : 0
            Canvas { ctx, size in
                let r = min(size.width, size.height) / 2
                let c = CGPoint(x: size.width / 2, y: size.height / 2)
                func circle(_ radius: CGFloat) -> Path {
                    Path(ellipseIn: CGRect(x: c.x - radius, y: c.y - radius, width: radius * 2, height: radius * 2))
                }
                ctx.fill(circle(r), with: .color(Color(white: 0.06)))
                // Grooves: the outer ones (already "played") glow with the accent.
                let grooves = 14
                let inner = r * 0.36
                for i in 0..<grooves {
                    let t = Double(i) / Double(grooves - 1)
                    let radius = r * 0.95 - (r * 0.95 - inner) * t
                    let filled = t <= fraction
                    ctx.stroke(circle(radius), with: .color(filled ? Theme.ember.opacity(0.55 + 0.4 * (1 - t)) : Color.white.opacity(0.10)),
                               lineWidth: filled ? 1.6 : 0.8)
                }
                // A sheen that turns with the record.
                var sheen = ctx
                sheen.translateBy(x: c.x, y: c.y)
                sheen.rotate(by: .degrees(angle))
                let wedge = Path { p in
                    p.move(to: .zero)
                    p.addArc(center: .zero, radius: r, startAngle: .degrees(-20), endAngle: .degrees(20), clockwise: false)
                    p.closeSubpath()
                }
                sheen.fill(wedge, with: .color(.white.opacity(0.07)))
                var mirrored = sheen
                mirrored.rotate(by: .degrees(180))
                mirrored.fill(wedge, with: .color(.white.opacity(0.05)))
                // The label, and its note turning with the record.
                ctx.fill(circle(inner * 0.92), with: .linearGradient(
                    Gradient(colors: [Theme.ember, Theme.amber]), startPoint: CGPoint(x: c.x - inner, y: c.y - inner),
                    endPoint: CGPoint(x: c.x + inner, y: c.y + inner)))
                var label = ctx
                label.translateBy(x: c.x, y: c.y)
                label.rotate(by: .degrees(angle))
                label.draw(Text(Image(systemName: "music.note")).font(.system(size: r * 0.32, weight: .bold)).foregroundStyle(Theme.onAccent.opacity(0.85)), at: .zero)
                ctx.fill(circle(r * 0.04), with: .color(Color(white: 0.06)))
                // Progress ring around the rim; a sweeping arc while no byte has come yet.
                let ring = Path { p in
                    if fraction > 0 {
                        p.addArc(center: c, radius: r - 1, startAngle: .degrees(-90), endAngle: .degrees(-90 + 360 * fraction), clockwise: false)
                    } else {
                        let start = angle * 0.6
                        p.addArc(center: c, radius: r - 1, startAngle: .degrees(start), endAngle: .degrees(start + 70), clockwise: false)
                    }
                }
                ctx.stroke(ring, with: .color(Theme.amber), style: StrokeStyle(lineWidth: 2.5, lineCap: .round))
            }
        }
        .accessibilityHidden(true)
    }
}
