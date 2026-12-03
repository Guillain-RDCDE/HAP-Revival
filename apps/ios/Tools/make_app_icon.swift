// Draws the HAP Revival app icon: a vinyl record, its label an ember-to-amber
// gradient with a soft glow, a single "revival" arc around it, on a field
// that has to stand out on a home screen. Pure CoreGraphics, no assets.
//
//   swift apps/ios/Tools/make_app_icon.swift <out.png> [ember|cream|petrol|night]
//
// ember (the app's icon since 2026-12-02): a bright ember-to-red field.
// cream: a light warm field, the black record at full contrast.
// petrol: a deep teal-blue field, the amber label glowing against it.
// night: the first icon, plum to near-black (too dark on a home screen).
import AppKit
import CoreGraphics

let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "AppIcon.png"
let variant = CommandLine.arguments.count > 2 ? CommandLine.arguments[2] : "ember"
let size = 1024
let space = CGColorSpace(name: CGColorSpace.sRGB)!
let ctx = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                    bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
let s = CGFloat(size)
func rgb(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1) -> CGColor { CGColor(srgbRed: r, green: g, blue: b, alpha: a) }

struct Look {
    var top: CGColor, bottom: CGColor, glow: CGColor
    var groove: CGFloat      // groove line opacity
    var arc: CGColor, arcHead: CGColor
    var rim: CGFloat         // a light ring on the record's edge
}
let looks: [String: Look] = [
    "night": Look(top: rgb(0.20, 0.07, 0.10), bottom: rgb(0.05, 0.04, 0.06), glow: rgb(1, 0.48, 0.24, 0.45),
                  groove: 0.10, arc: rgb(1, 0.71, 0.28), arcHead: rgb(1, 0.85, 0.55), rim: 0),
    "ember": Look(top: rgb(1.00, 0.58, 0.26), bottom: rgb(0.78, 0.17, 0.10), glow: rgb(1, 0.86, 0.55, 0.55),
                  groove: 0.16, arc: rgb(1, 0.97, 0.90), arcHead: rgb(1, 1, 1), rim: 0.22),
    "cream": Look(top: rgb(1.00, 0.96, 0.88), bottom: rgb(1.00, 0.80, 0.60), glow: rgb(1, 0.62, 0.30, 0.45),
                  groove: 0.14, arc: rgb(0.86, 0.33, 0.12), arcHead: rgb(0.95, 0.45, 0.18), rim: 0.0),
    "petrol": Look(top: rgb(0.16, 0.52, 0.62), bottom: rgb(0.05, 0.22, 0.33), glow: rgb(1, 0.62, 0.30, 0.40),
                   groove: 0.15, arc: rgb(1, 0.76, 0.34), arcHead: rgb(1, 0.90, 0.62), rim: 0.18),
]
var allLooks = looks
allLooks["walnut"] = Look(top: rgb(0.62, 0.40, 0.24), bottom: rgb(0.30, 0.17, 0.09), glow: rgb(1, 0.78, 0.45, 0.45),
                          groove: 0.15, arc: rgb(0.98, 0.84, 0.58), arcHead: rgb(1, 0.93, 0.75), rim: 0.18)
allLooks["forest"] = Look(top: rgb(0.30, 0.58, 0.38), bottom: rgb(0.08, 0.26, 0.16), glow: rgb(0.85, 1, 0.70, 0.35),
                          groove: 0.15, arc: rgb(0.86, 0.94, 0.62), arcHead: rgb(0.95, 1, 0.80), rim: 0.18)
allLooks["midnight"] = Look(top: rgb(0.24, 0.38, 0.78), bottom: rgb(0.06, 0.10, 0.30), glow: rgb(0.70, 0.80, 1, 0.40),
                            groove: 0.15, arc: rgb(0.72, 0.82, 1), arcHead: rgb(0.88, 0.92, 1), rim: 0.18)
allLooks["burgundy"] = Look(top: rgb(0.66, 0.16, 0.20), bottom: rgb(0.28, 0.05, 0.09), glow: rgb(1, 0.70, 0.55, 0.40),
                            groove: 0.15, arc: rgb(1, 0.78, 0.62), arcHead: rgb(1, 0.90, 0.80), rim: 0.18)
allLooks["graphite"] = Look(top: rgb(0.46, 0.48, 0.52), bottom: rgb(0.16, 0.17, 0.19), glow: rgb(1, 0.70, 0.40, 0.35),
                            groove: 0.15, arc: rgb(1, 0.72, 0.36), arcHead: rgb(1, 0.86, 0.60), rim: 0.20)
allLooks["champagne"] = Look(top: rgb(0.93, 0.85, 0.68), bottom: rgb(0.72, 0.58, 0.36), glow: rgb(1, 0.95, 0.80, 0.45),
                             groove: 0.14, arc: rgb(0.40, 0.27, 0.12), arcHead: rgb(0.52, 0.36, 0.18), rim: 0.0)
allLooks["vintage"] = Look(top: rgb(0.80, 0.82, 0.85), bottom: rgb(0.50, 0.53, 0.57), glow: rgb(1, 0.72, 0.20, 0.45),
                           groove: 0.14, arc: rgb(1, 0.66, 0.0), arcHead: rgb(1, 0.80, 0.30), rim: 0.0)
let look = allLooks[variant] ?? allLooks["ember"]!

// Background: a diagonal gradient.
let bg = CGGradient(colorsSpace: space, colors: [look.top, look.bottom] as CFArray, locations: [0, 1])!
ctx.drawLinearGradient(bg, start: CGPoint(x: 0, y: s), end: CGPoint(x: s, y: 0), options: [])
// Warm glow behind the record.
let glow = CGGradient(colorsSpace: space, colors: [look.glow, look.glow.copy(alpha: 0)!] as CFArray, locations: [0, 1])!
ctx.drawRadialGradient(glow, startCenter: CGPoint(x: s * 0.5, y: s * 0.5), startRadius: 0,
                       endCenter: CGPoint(x: s * 0.5, y: s * 0.5), endRadius: s * 0.55, options: [])

let center = CGPoint(x: s / 2, y: s / 2)
let recordR = s * 0.36
// Shadow + record body.
ctx.saveGState()
ctx.setShadow(offset: CGSize(width: 0, height: -s * 0.02), blur: s * 0.05, color: rgb(0, 0, 0, 0.6))
ctx.setFillColor(rgb(0.06, 0.06, 0.07))
ctx.fillEllipse(in: CGRect(x: center.x - recordR, y: center.y - recordR, width: recordR * 2, height: recordR * 2))
ctx.restoreGState()
// Grooves.
ctx.setLineWidth(s * 0.0025)
for i in 0..<14 {
    let r = recordR * (0.42 + 0.56 * CGFloat(i) / 13)
    ctx.setStrokeColor(rgb(1, 1, 1, i % 3 == 0 ? look.groove : look.groove / 2))
    ctx.strokeEllipse(in: CGRect(x: center.x - r, y: center.y - r, width: r * 2, height: r * 2))
}
// A light rim so the record reads against any field.
if look.rim > 0 {
    ctx.setLineWidth(s * 0.006)
    ctx.setStrokeColor(rgb(1, 1, 1, look.rim))
    ctx.strokeEllipse(in: CGRect(x: center.x - recordR, y: center.y - recordR, width: recordR * 2, height: recordR * 2))
}
// Sheen: two light wedges.
ctx.saveGState()
ctx.addEllipse(in: CGRect(x: center.x - recordR, y: center.y - recordR, width: recordR * 2, height: recordR * 2))
ctx.clip()
for (start, alpha) in [(CGFloat.pi * 0.20, 0.10), (CGFloat.pi * 1.20, 0.07)] {
    ctx.move(to: center)
    ctx.addArc(center: center, radius: recordR, startAngle: start, endAngle: start + .pi * 0.22, clockwise: false)
    ctx.closePath()
    ctx.setFillColor(rgb(1, 1, 1, alpha))
    ctx.fillPath()
}
ctx.restoreGState()
// Label: ember to amber, glowing.
let labelR = recordR * 0.38
ctx.saveGState()
ctx.setShadow(offset: .zero, blur: s * 0.05, color: rgb(1, 0.48, 0.24, 0.9))
ctx.addEllipse(in: CGRect(x: center.x - labelR, y: center.y - labelR, width: labelR * 2, height: labelR * 2))
ctx.clip()
let label = CGGradient(colorsSpace: space, colors: [rgb(1, 0.71, 0.28), rgb(1, 0.42, 0.20)] as CFArray, locations: [0, 1])!
ctx.drawLinearGradient(label, start: CGPoint(x: center.x - labelR, y: center.y + labelR), end: CGPoint(x: center.x + labelR, y: center.y - labelR), options: [])
ctx.restoreGState()
// Spindle hole.
let hole = s * 0.018
ctx.setFillColor(rgb(0.06, 0.06, 0.07))
ctx.fillEllipse(in: CGRect(x: center.x - hole, y: center.y - hole, width: hole * 2, height: hole * 2))
// The revival arc: an amber stroke sweeping around the record, with a dot at its head.
let arcR = recordR * 1.17
ctx.setLineCap(.round)
ctx.setLineWidth(s * 0.03)
ctx.setStrokeColor(look.arc)
ctx.addArc(center: center, radius: arcR, startAngle: .pi * 0.62, endAngle: .pi * 0.10, clockwise: true)
ctx.strokePath()
let head = CGPoint(x: center.x + arcR * cos(.pi * 0.10), y: center.y + arcR * sin(.pi * 0.10))
ctx.setFillColor(look.arcHead)
ctx.fillEllipse(in: CGRect(x: head.x - s * 0.03, y: head.y - s * 0.03, width: s * 0.06, height: s * 0.06))

let image = ctx.makeImage()!
let rep = NSBitmapImageRep(cgImage: image)
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
print("wrote \(out)")
