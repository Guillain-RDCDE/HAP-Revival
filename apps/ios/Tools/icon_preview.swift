// swift apps/ios/Tools/icon_preview.swift apps/ios/screenshots/icon-variants  (after make_app_icon.swift for each variant)
// Home-screen-like grid: the icon variants among neutral placeholder icons, on a light and a dark wallpaper.
import AppKit
import CoreGraphics

let dir = CommandLine.arguments[1]
let variants = ["night", "ember", "cream", "petrol"]
let names = ["Avant", "Ember", "Cream", "Petrol"]
let W = 1179, H = 1300
let space = CGColorSpace(name: CGColorSpace.sRGB)!
func rgb(_ r: CGFloat, _ g: CGFloat, _ b: CGFloat, _ a: CGFloat = 1) -> CGColor { CGColor(srgbRed: r, green: g, blue: b, alpha: a) }
func icon(_ v: String) -> CGImage {
    let img = NSImage(contentsOfFile: "\(dir)/icon-\(v).png")!
    return img.cgImage(forProposedRect: nil, context: nil, hints: nil)!
}
for (mode, wallTop, wallBottom, text) in [
    ("light", rgb(0.86, 0.90, 0.95), rgb(0.95, 0.88, 0.80), rgb(0.1, 0.1, 0.12)),
    ("dark", rgb(0.10, 0.12, 0.20), rgb(0.03, 0.03, 0.05), rgb(1, 1, 1)),
] {
    let ctx = CGContext(data: nil, width: W, height: H, bitsPerComponent: 8, bytesPerRow: 0, space: space,
                        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)!
    let g = CGGradient(colorsSpace: space, colors: [wallTop, wallBottom] as CFArray, locations: [0, 1])!
    ctx.drawLinearGradient(g, start: CGPoint(x: 0, y: CGFloat(H)), end: CGPoint(x: CGFloat(W), y: 0), options: [])
    let iconSize: CGFloat = 192, gapX: CGFloat = (CGFloat(W) - 4 * 192) / 5, rowH: CGFloat = 300
    let neutral: [CGColor] = [rgb(0.20, 0.55, 0.95), rgb(0.30, 0.78, 0.40), rgb(1, 0.80, 0.20), rgb(0.95, 0.95, 0.97),
                              rgb(0.55, 0.55, 0.60), rgb(0.15, 0.15, 0.17), rgb(0.95, 0.30, 0.25), rgb(0.35, 0.70, 0.95)]
    for row in 0..<4 {
        for col in 0..<4 {
            let x = gapX + CGFloat(col) * (iconSize + gapX)
            let y = CGFloat(H) - 120 - CGFloat(row + 1) * rowH + 60
            let rect = CGRect(x: x, y: y, width: iconSize, height: iconSize)
            let path = CGPath(roundedRect: rect, cornerWidth: iconSize * 0.225, cornerHeight: iconSize * 0.225, transform: nil)
            ctx.saveGState()
            ctx.addPath(path); ctx.clip()
            var label = ""
            if row == 1 {
                ctx.draw(icon(variants[col]), in: rect)
                label = names[col]
            } else {
                ctx.setFillColor(neutral[(row * 4 + col) % neutral.count]); ctx.fill(rect)
                label = "App"
            }
            ctx.restoreGState()
            let attr: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 30, weight: .medium), .foregroundColor: NSColor(cgColor: text)!]
            let str = NSAttributedString(string: label, attributes: attr)
            let line = CTLineCreateWithAttributedString(str)
            let w = CTLineGetTypographicBounds(line, nil, nil, nil)
            ctx.textPosition = CGPoint(x: x + (iconSize - w) / 2, y: y - 42)
            CTLineDraw(line, ctx)
        }
    }
    let rep = NSBitmapImageRep(cgImage: ctx.makeImage()!)
    try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: "\(dir)/home-\(mode).png"))
}
print("ok")
