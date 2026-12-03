// Draws the demo library's album covers: original abstract art, generated here,
// no photograph, no lettering, nothing borrowed. Called by make_demo_library.py.
//
//   swift Tools/make_demo_covers.swift <spec.json> <out-dir>
//
// spec.json: [{"id": 1001, "accent": [r, g, b], "style": "sun", "seed": 7}, ...]
// Writes <out-dir>/covers/A0001001.jpg (800 px) and <out-dir>/thumbs/1001.png (46 px).
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

struct Spec: Decodable {
    let id: Int
    let accent: [Double]
    let style: String
    let seed: Int
}

struct RNG {
    var state: UInt64
    init(_ seed: Int) { state = UInt64(truncatingIfNeeded: seed &* 2_654_435_761 &+ 97) | 1 }
    mutating func next() -> Double {
        state ^= state << 13; state ^= state >> 7; state ^= state << 17
        return Double(state % 1_000_000) / 1_000_000
    }
}

func color(_ c: [Double], _ k: Double = 1, alpha: Double = 1) -> CGColor {
    CGColor(srgbRed: min(1, c[0] / 255 * k), green: min(1, c[1] / 255 * k), blue: min(1, c[2] / 255 * k), alpha: alpha)
}

func mix(_ a: [Double], _ b: [Double], _ t: Double) -> [Double] { zip(a, b).map { $0 * (1 - t) + $1 * t } }

func draw(_ spec: Spec, size: Int) -> CGImage {
    let s = CGFloat(size)
    let ctx = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: 0,
                        space: CGColorSpace(name: CGColorSpace.sRGB)!, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    var rng = RNG(spec.seed)
    let accent = spec.accent
    let light = mix(accent, [250, 244, 232], 0.55)
    let dark = mix(accent, [12, 12, 18], 0.78)
    let cream: [Double] = [244, 236, 220]

    // Background: a soft vertical gradient from the accent's light to its dark.
    let gradient = CGGradient(colorsSpace: CGColorSpace(name: CGColorSpace.sRGB),
                              colors: [color(light), color(accent), color(dark)] as CFArray, locations: [0, 0.45, 1])!
    ctx.drawLinearGradient(gradient, start: CGPoint(x: 0, y: s), end: CGPoint(x: s * 0.3, y: 0), options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])

    switch spec.style {
    case "sun":
        // A low sun over horizontal bands.
        let cx = s * (0.3 + 0.4 * rng.next()), cy = s * (0.45 + 0.2 * rng.next()), r = s * (0.18 + 0.1 * rng.next())
        for i in stride(from: 6, through: 1, by: -1) {
            ctx.setFillColor(color(cream, alpha: 0.05 * Double(i)))
            let rr = r * (1 + CGFloat(i) * 0.22)
            ctx.fillEllipse(in: CGRect(x: cx - rr, y: cy - rr, width: rr * 2, height: rr * 2))
        }
        ctx.setFillColor(color(mix(cream, accent, 0.15)))
        ctx.fillEllipse(in: CGRect(x: cx - r, y: cy - r, width: r * 2, height: r * 2))
        for i in 0..<7 {
            let y = s * 0.08 + CGFloat(i) * s * 0.045
            ctx.setFillColor(color(dark, alpha: 0.55 - Double(i) * 0.06))
            ctx.fill(CGRect(x: 0, y: y, width: s, height: s * 0.028))
        }
    case "bands":
        // Diagonal bands, like light through a window.
        ctx.saveGState()
        ctx.translateBy(x: s / 2, y: s / 2)
        ctx.rotate(by: .pi / 5 + CGFloat(rng.next()) * 0.4)
        for i in -9...9 {
            let w = s * (0.02 + 0.05 * rng.next())
            ctx.setFillColor(color(i % 3 == 0 ? cream : light, alpha: 0.10 + 0.25 * rng.next()))
            ctx.fill(CGRect(x: CGFloat(i) * s * 0.09, y: -s, width: w, height: s * 2))
        }
        ctx.restoreGState()
        ctx.setFillColor(color(dark, alpha: 0.85))
        ctx.fill(CGRect(x: s * 0.12, y: s * 0.12, width: s * 0.76, height: s * 0.06))
    case "rings":
        // Concentric rings off-centre: a record, an orbit.
        let cx = s * (0.35 + 0.3 * rng.next()), cy = s * (0.35 + 0.3 * rng.next())
        ctx.setFillColor(color(dark, alpha: 0.9))
        ctx.fillEllipse(in: CGRect(x: cx - s * 0.36, y: cy - s * 0.36, width: s * 0.72, height: s * 0.72))
        for i in 0..<16 {
            let rr = s * (0.06 + CGFloat(i) * 0.02)
            ctx.setStrokeColor(color(light, alpha: 0.08 + 0.04 * Double(i % 4)))
            ctx.setLineWidth(s * 0.004)
            ctx.strokeEllipse(in: CGRect(x: cx - rr, y: cy - rr, width: rr * 2, height: rr * 2))
        }
        ctx.setFillColor(color(mix(accent, cream, 0.35)))
        ctx.fillEllipse(in: CGRect(x: cx - s * 0.07, y: cy - s * 0.07, width: s * 0.14, height: s * 0.14))
        let ox = cx + s * 0.3 * CGFloat(rng.next() - 0.5) * 2, oy = cy + s * 0.25
        ctx.setFillColor(color(cream, alpha: 0.9))
        ctx.fillEllipse(in: CGRect(x: ox - s * 0.03, y: oy - s * 0.03, width: s * 0.06, height: s * 0.06))
    case "mountains":
        // Three ridges, receding.
        for layer in 0..<4 {
            let t = Double(layer) / 3
            ctx.setFillColor(color(mix(light, dark, t), alpha: 0.95))
            ctx.move(to: CGPoint(x: 0, y: 0))
            var x: CGFloat = 0
            let base = s * (0.62 - CGFloat(layer) * 0.13)
            ctx.addLine(to: CGPoint(x: 0, y: base))
            while x < s {
                x += s * (0.08 + 0.1 * rng.next())
                ctx.addLine(to: CGPoint(x: min(x, s), y: base + s * CGFloat(rng.next() * 0.16 - 0.05)))
            }
            ctx.addLine(to: CGPoint(x: s, y: 0))
            ctx.closePath()
            ctx.fillPath()
        }
        ctx.setFillColor(color(cream, alpha: 0.85))
        let mx = s * (0.6 + 0.25 * rng.next())
        ctx.fillEllipse(in: CGRect(x: mx, y: s * 0.78, width: s * 0.09, height: s * 0.09))
    case "waves":
        // Layered sine waves.
        for layer in 0..<9 {
            let t = Double(layer) / 8
            ctx.setStrokeColor(color(mix(cream, light, t), alpha: 0.75 - t * 0.5))
            ctx.setLineWidth(s * (0.012 + 0.01 * CGFloat(rng.next())))
            let y0 = s * (0.2 + CGFloat(layer) * 0.075)
            let amp = s * (0.02 + 0.04 * CGFloat(rng.next()))
            let freq = 2 + 3 * rng.next(), phase = rng.next() * 6
            ctx.move(to: CGPoint(x: 0, y: y0))
            for step in 0...120 {
                let x = s * CGFloat(step) / 120
                ctx.addLine(to: CGPoint(x: x, y: y0 + amp * CGFloat(sin(Double(step) / 120 * freq * 2 * .pi + phase))))
            }
            ctx.strokePath()
        }
    case "grid":
        // A grid of dots, some filled, some missing.
        let n = 6
        let cell = s / CGFloat(n + 1)
        for i in 0..<n {
            for j in 0..<n {
                let v = rng.next()
                let cx = cell * CGFloat(i + 1), cy = cell * CGFloat(j + 1)
                let r = cell * CGFloat(0.18 + 0.22 * v)
                if v < 0.15 { continue }
                ctx.setFillColor(color(v > 0.8 ? cream : (v > 0.45 ? light : dark), alpha: 0.9))
                ctx.fillEllipse(in: CGRect(x: cx - r, y: cy - r, width: r * 2, height: r * 2))
            }
        }
    default:  // "bauhaus": overlapping simple shapes.
        ctx.setFillColor(color(cream, alpha: 0.92))
        ctx.fill(CGRect(x: s * 0.1, y: s * 0.1, width: s * 0.45, height: s * 0.45))
        ctx.setFillColor(color(dark, alpha: 0.9))
        ctx.fillEllipse(in: CGRect(x: s * (0.35 + 0.1 * rng.next()), y: s * 0.3, width: s * 0.48, height: s * 0.48))
        ctx.setFillColor(color(mix(accent, [255, 255, 255], 0.2), alpha: 0.95))
        ctx.move(to: CGPoint(x: s * 0.15, y: s * 0.9))
        ctx.addLine(to: CGPoint(x: s * 0.55, y: s * 0.9))
        ctx.addLine(to: CGPoint(x: s * 0.35, y: s * (0.55 + 0.1 * rng.next())))
        ctx.closePath()
        ctx.fillPath()
        ctx.setFillColor(color(light, alpha: 0.8))
        ctx.fill(CGRect(x: s * 0.62, y: s * 0.12, width: s * 0.26, height: s * 0.04))
    }
    // A faint grain so flat areas do not band.
    for _ in 0..<(size * 6) {
        let x = CGFloat(rng.next()) * s, y = CGFloat(rng.next()) * s
        ctx.setFillColor(CGColor(gray: rng.next() > 0.5 ? 1 : 0, alpha: 0.035))
        ctx.fill(CGRect(x: x, y: y, width: 1.5, height: 1.5))
    }
    return ctx.makeImage()!
}

func write(_ image: CGImage, to url: URL, type: UTType, quality: Double = 0.86) {
    let dest = CGImageDestinationCreateWithURL(url as CFURL, type.identifier as CFString, 1, nil)!
    CGImageDestinationAddImage(dest, image, [kCGImageDestinationLossyCompressionQuality: quality] as CFDictionary)
    precondition(CGImageDestinationFinalize(dest), "could not write \(url.path)")
}

let args = CommandLine.arguments
guard args.count == 3 else { fatalError("usage: make_demo_covers.swift <spec.json> <out-dir>") }
let specs = try JSONDecoder().decode([Spec].self, from: Data(contentsOf: URL(fileURLWithPath: args[1])))
let out = URL(fileURLWithPath: args[2])
let covers = out.appendingPathComponent("covers"), thumbs = out.appendingPathComponent("thumbs")
try FileManager.default.createDirectory(at: covers, withIntermediateDirectories: true)
try FileManager.default.createDirectory(at: thumbs, withIntermediateDirectories: true)
for spec in specs {
    write(draw(spec, size: 800), to: covers.appendingPathComponent(String(format: "A%07X.jpg", spec.id)), type: .jpeg)
    write(draw(spec, size: 46), to: thumbs.appendingPathComponent("\(spec.id).png"), type: .png)
}
print("\(specs.count) covers in \(covers.path)")
