// facecrop — a square portrait centred on the face(s), for the artist base.
//
//   facecrop <in-dir> <out-dir>          every image of in-dir -> out-dir/<name>-512.jpg, -128.jpg
//
// macOS only (Vision + Core Image). For each picture: Vision finds the faces;
// one face: a square of HEAD_SCALE x the face height, the eyes a little above
// the middle; several (a band): the square around all of them; none: Vision's
// attention saliency, else the upper middle of the picture. The square is kept
// inside the picture (shrunk if it must be), then scaled to 512 and 128 pixels.
// The apps draw the circle: a square image gives a perfect one.
// One JSON line per picture on stdout: what was found, for the review sheet.
import AppKit
import CoreImage
import Foundation
import Vision

let headScale: CGFloat = 2.6   // the square's side, in face heights: a portrait with shoulders
let eyeLift: CGFloat = 0.12    // the face's centre sits this far above the square's centre
let sizes = [512, 128]

func cgImage(_ url: URL) -> CGImage? {
    guard let src = CGImageSourceCreateWithURL(url as CFURL, nil) else { return nil }
    let opts = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                kCGImageSourceCreateThumbnailWithTransform: true,
                kCGImageSourceThumbnailMaxPixelSize: 2048] as CFDictionary
    return CGImageSourceCreateThumbnailAtIndex(src, 0, opts)
}

func faces(_ img: CGImage) -> [CGRect] {
    let req = VNDetectFaceRectanglesRequest()
    try? VNImageRequestHandler(cgImage: img).perform([req])
    let w = CGFloat(img.width), h = CGFloat(img.height)
    return (req.results ?? []).filter { $0.confidence > 0.6 }.map {
        let b = $0.boundingBox  // normalised, origin bottom-left
        return CGRect(x: b.minX * w, y: (1 - b.maxY) * h, width: b.width * w, height: b.height * h)
    }
}

func salient(_ img: CGImage) -> CGRect? {
    let req = VNGenerateAttentionBasedSaliencyImageRequest()
    try? VNImageRequestHandler(cgImage: img).perform([req])
    guard let obs = req.results?.first, let b = obs.salientObjects?.first?.boundingBox else { return nil }
    let w = CGFloat(img.width), h = CGFloat(img.height)
    return CGRect(x: b.minX * w, y: (1 - b.maxY) * h, width: b.width * w, height: b.height * h)
}

func square(_ img: CGImage, around faces: [CGRect]) -> (CGRect, String) {
    let W = CGFloat(img.width), H = CGFloat(img.height)
    var side: CGFloat, cx: CGFloat, cy: CGFloat, how: String
    if faces.count == 1 {
        let f = faces[0]
        side = f.height * headScale; cx = f.midX; cy = f.midY + side * eyeLift; how = "face"
    } else if faces.count > 1 {
        let u = faces.dropFirst().reduce(faces[0]) { $0.union($1) }
        let fh = faces.map { $0.height }.max() ?? u.height
        side = max(u.width * 1.35, u.height + fh * 1.6); cx = u.midX; cy = u.midY + fh * 0.25; how = "faces"
    } else if let s = salient(img) {
        side = max(s.width, s.height) * 1.1; cx = s.midX; cy = s.midY; how = "saliency"
    } else {
        side = min(W, H); cx = W / 2; cy = min(H, W) / 2; how = "centre"
    }
    side = min(side, W, H)
    side = max(side, min(W, H) * 0.35)   // never a tiny, blurry crop of a big picture
    side = min(side, W, H)
    let x = min(max(cx - side / 2, 0), W - side)
    let y = min(max(cy - side / 2, 0), H - side)
    return (CGRect(x: x, y: y, width: side, height: side).integral, how)
}

func write(_ img: CGImage, _ rect: CGRect, _ px: Int, _ url: URL) -> Bool {
    guard let crop = img.cropping(to: rect) else { return false }
    let cs = CGColorSpace(name: CGColorSpace.sRGB)!
    guard let ctx = CGContext(data: nil, width: px, height: px, bitsPerComponent: 8, bytesPerRow: 0,
                              space: cs, bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else { return false }
    ctx.interpolationQuality = .high
    ctx.draw(crop, in: CGRect(x: 0, y: 0, width: px, height: px))
    guard let out = ctx.makeImage(),
          let dest = CGImageDestinationCreateWithURL(url as CFURL, "public.jpeg" as CFString, 1, nil) else { return false }
    CGImageDestinationAddImage(dest, out, [kCGImageDestinationLossyCompressionQuality: px >= 512 ? 0.82 : 0.8] as CFDictionary)
    return CGImageDestinationFinalize(dest)
}

let args = CommandLine.arguments
guard args.count == 3 else { FileHandle.standardError.write("usage: facecrop <in> <out>\n".data(using: .utf8)!); exit(2) }
let inDir = URL(fileURLWithPath: args[1]), outDir = URL(fileURLWithPath: args[2])
try? FileManager.default.createDirectory(at: outDir, withIntermediateDirectories: true)
let files = (try? FileManager.default.contentsOfDirectory(at: inDir, includingPropertiesForKeys: nil)) ?? []
for url in files.sorted(by: { $0.path < $1.path }) where !url.lastPathComponent.hasPrefix(".") {
    let stem = url.deletingPathExtension().lastPathComponent
    var line: [String: Any] = ["id": stem]
    autoreleasepool {
        guard let img = cgImage(url) else { line["error"] = "unreadable"; return }
        let fs = faces(img)
        let (rect, how) = square(img, around: fs)
        line["w"] = img.width; line["h"] = img.height; line["faces"] = fs.count; line["how"] = how
        line["side"] = Int(rect.width)
        var ok = true
        for px in sizes { ok = write(img, rect, px, outDir.appendingPathComponent("\(stem)-\(px).jpg")) && ok }
        if !ok { line["error"] = "write" }
    }
    let data = try! JSONSerialization.data(withJSONObject: line, options: [.sortedKeys])
    print(String(data: data, encoding: .utf8)!)
    fflush(stdout)
}
