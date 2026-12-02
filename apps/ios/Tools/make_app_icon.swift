// Draws the HAP Revival app icon: a vinyl record on a deep plum-to-black field,
// its label an ember-to-amber gradient with a soft glow, a single amber
// "revival" arc around it. Pure CoreGraphics, no assets.
//
//   swift apps/ios/Tools/make_app_icon.swift apps/ios/HAPRevival/Resources/Assets.xcassets/AppIcon.appiconset/AppIcon.png
import AppKit
import CoreGraphics

let out = CommandLine.arguments.count > 1 ? CommandLine.arguments[1] : "AppIcon.png"
let size = 1024
let space = CGColorSpace(name: CGColorSpace.sRGB)!
let ctx = CGContext(data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                    bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)!
let s = CGFloat(size)
func rgb(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1) -> CGColor { CGColor(srgbRed: r, green: g, blue: b, alpha: a) }

// Background: diagonal gradient, dark plum to near-black.
let bg = CGGradient(colorsSpace: space, colors: [rgb(0.20, 0.07, 0.10), rgb(0.05, 0.04, 0.06)] as CFArray, locations: [0, 1])!
ctx.drawLinearGradient(bg, start: CGPoint(x: 0, y: s), end: CGPoint(x: s, y: 0), options: [])
// Warm glow behind the record.
let glow = CGGradient(colorsSpace: space, colors: [rgb(1, 0.48, 0.24, 0.45), rgb(1, 0.48, 0.24, 0)] as CFArray, locations: [0, 1])!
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
    ctx.setStrokeColor(rgb(1, 1, 1, i % 3 == 0 ? 0.10 : 0.05))
    ctx.strokeEllipse(in: CGRect(x: center.x - r, y: center.y - r, width: r * 2, height: r * 2))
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
ctx.setStrokeColor(rgb(1, 0.71, 0.28))
ctx.addArc(center: center, radius: arcR, startAngle: .pi * 0.62, endAngle: .pi * 0.10, clockwise: true)
ctx.strokePath()
let head = CGPoint(x: center.x + arcR * cos(.pi * 0.10), y: center.y + arcR * sin(.pi * 0.10))
ctx.setFillColor(rgb(1, 0.85, 0.55))
ctx.fillEllipse(in: CGRect(x: head.x - s * 0.03, y: head.y - s * 0.03, width: s * 0.06, height: s * 0.06))

let image = ctx.makeImage()!
let rep = NSBitmapImageRep(cgImage: image)
try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out))
print("wrote \(out)")
