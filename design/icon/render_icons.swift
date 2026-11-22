// Renders every DeskPilot app icon from one vector drawing (concept "B · Taking off": a paper plane
// leaving a laptop screen on a dashed flight path). Run from the repo root:
//
//   swift design/icon/render_icons.swift
//
// Writes the iPhone, Android (legacy + adaptive) and Mac (.icns) icons in place. The same geometry is
// in deskpilot-icon.svg for design tools. Coordinates are on a 128 × 128 grid.
import AppKit
import ImageIO

let navy = NSColor(red: 0x1E / 255, green: 0x22 / 255, blue: 0x30 / 255, alpha: 1)
let amber = NSColor(red: 0xF2 / 255, green: 0xB5 / 255, blue: 0x44 / 255, alpha: 1)
let amberDark = NSColor(red: 0xC9 / 255, green: 0x8A / 255, blue: 0x1E / 255, alpha: 1)
let screenLine = NSColor(white: 1, alpha: 0.6)

enum Style {
    case fullBleed  // iPhone (the system rounds the corners) and the Play Store
    case rounded  // Android legacy launcher icon: rounded square, small margin
    case foreground  // Android adaptive foreground: transparent, artwork inside the 66 % safe zone
    case mac  // macOS: rounded square inset per Apple's grid (824 of 1024)
}

/// The artwork (laptop, flight path, plane) on the 128 grid, scaled by `k` around the centre.
func drawArtwork(_ ctx: CGContext, k: CGFloat) {
    ctx.saveGState()
    ctx.translateBy(x: 64, y: 64)
    ctx.scaleBy(x: k, y: k)
    ctx.translateBy(x: -63, y: -61)  // artwork's own centre
    ctx.setLineCap(.round)
    ctx.setLineJoin(.round)

    // laptop: screen + base
    ctx.setStrokeColor(screenLine.cgColor)
    ctx.setLineWidth(4)
    ctx.addPath(CGPath(roundedRect: CGRect(x: 16, y: 44, width: 70, height: 48), cornerWidth: 6, cornerHeight: 6,
                       transform: nil))
    ctx.strokePath()
    ctx.move(to: CGPoint(x: 10, y: 100))
    ctx.addLine(to: CGPoint(x: 92, y: 100))
    ctx.strokePath()

    // dashed flight path out of the screen
    ctx.setStrokeColor(amber.cgColor)
    ctx.setLineWidth(3)
    ctx.setLineDash(phase: 0, lengths: [4, 5])
    ctx.move(to: CGPoint(x: 44, y: 74))
    ctx.addQuadCurve(to: CGPoint(x: 72, y: 48), control: CGPoint(x: 62, y: 60))
    ctx.strokePath()
    ctx.setLineDash(phase: 0, lengths: [])

    // paper plane: wing, then the folded side
    ctx.setFillColor(amber.cgColor)
    ctx.addLines(between: [CGPoint(x: 66, y: 44), CGPoint(x: 116, y: 22), CGPoint(x: 102, y: 60), CGPoint(x: 92, y: 50)])
    ctx.closePath()
    ctx.fillPath()
    ctx.setFillColor(amberDark.cgColor)
    ctx.addLines(between: [CGPoint(x: 92, y: 50), CGPoint(x: 116, y: 22), CGPoint(x: 88, y: 44)])
    ctx.closePath()
    ctx.fillPath()
    ctx.restoreGState()
}

func render(_ style: Style, px: Int) -> Data {
    // full-bleed icons have no alpha channel at all (App Store requirement); the others are transparent
    let opaque = style == .fullBleed
    let ctx = CGContext(data: nil, width: px, height: px, bitsPerComponent: 8, bytesPerRow: 0,
                        space: CGColorSpace(name: CGColorSpace.sRGB)!,
                        bitmapInfo: (opaque ? CGImageAlphaInfo.noneSkipLast : .premultipliedLast).rawValue)!
    // 128 grid, y pointing down like the SVG
    ctx.translateBy(x: 0, y: CGFloat(px))
    ctx.scaleBy(x: CGFloat(px) / 128, y: -CGFloat(px) / 128)
    ctx.interpolationQuality = .high
    ctx.setShouldAntialias(true)

    func background(_ rect: CGRect, radius: CGFloat) {
        ctx.setFillColor(navy.cgColor)
        ctx.addPath(CGPath(roundedRect: rect, cornerWidth: radius, cornerHeight: radius, transform: nil))
        ctx.fillPath()
    }
    switch style {
    case .fullBleed:
        background(CGRect(x: 0, y: 0, width: 128, height: 128), radius: 0)  // opaque: iOS rejects alpha
        drawArtwork(ctx, k: 0.86)  // clear of the rounded-corner mask
    case .rounded:
        background(CGRect(x: 4, y: 4, width: 120, height: 120), radius: 26)
        drawArtwork(ctx, k: 0.8)
    case .foreground:
        drawArtwork(ctx, k: 0.58)  // launchers crop to a circle/squircle of the middle 66 %
    case .mac:
        let inset: CGFloat = 128 * 100 / 1024
        background(CGRect(x: inset, y: inset, width: 128 - 2 * inset, height: 128 - 2 * inset), radius: 128 * 185 / 1024)
        drawArtwork(ctx, k: 0.68)
    }
    let out = NSMutableData()
    let dest = CGImageDestinationCreateWithData(out, "public.png" as CFString, 1, nil)!
    CGImageDestinationAddImage(dest, ctx.makeImage()!, nil)
    CGImageDestinationFinalize(dest)
    return out as Data
}

func write(_ data: Data, _ path: String) {
    let url = URL(fileURLWithPath: path)
    try! FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
    try! data.write(to: url)
}

// ---- iPhone: every image listed in AppIcon.appiconset/Contents.json, at its exact pixel size ----
let ios = "mobile/ios/Runner/Assets.xcassets/AppIcon.appiconset"
struct IconSet: Decodable {
    struct Image: Decodable { let size: String; let scale: String; let filename: String? }
    let images: [Image]
}
let set = try! JSONDecoder().decode(IconSet.self, from: Data(contentsOf: URL(fileURLWithPath: "\(ios)/Contents.json")))
for img in set.images {
    guard let file = img.filename else { continue }
    let pt = Double(img.size.split(separator: "x")[0])!
    let scale = Double(img.scale.dropLast())!
    write(render(.fullBleed, px: Int((pt * scale).rounded())), "\(ios)/\(file)")
}

// ---- Android: legacy icon + adaptive icon (navy background, transparent foreground) ----
let res = "mobile/android/app/src/main/res"
for (dpi, scale) in [("mdpi", 1.0), ("hdpi", 1.5), ("xhdpi", 2.0), ("xxhdpi", 3.0), ("xxxhdpi", 4.0)] {
    write(render(.rounded, px: Int(48 * scale)), "\(res)/mipmap-\(dpi)/ic_launcher.png")
    write(render(.foreground, px: Int(108 * scale)), "\(res)/mipmap-\(dpi)/ic_launcher_foreground.png")
}
write(Data("""
<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@color/ic_launcher_background"/>
    <foreground android:drawable="@mipmap/ic_launcher_foreground"/>
</adaptive-icon>

""".utf8), "\(res)/mipmap-anydpi-v26/ic_launcher.xml")
write(Data("""
<?xml version="1.0" encoding="utf-8"?>
<resources>
    <color name="ic_launcher_background">#1E2230</color>
</resources>

""".utf8), "\(res)/values/ic_launcher_background.xml")
write(render(.fullBleed, px: 512), "design/icon/out/play-store-512.png")
write(render(.fullBleed, px: 1024), "design/icon/out/app-icon-1024.png")

// ---- Mac: AppIcon.icns for the menu bar app ----
let iconset = "design/icon/out/AppIcon.iconset"
try? FileManager.default.removeItem(atPath: iconset)
for pt in [16, 32, 128, 256, 512] {
    write(render(.mac, px: pt), "\(iconset)/icon_\(pt)x\(pt).png")
    write(render(.mac, px: pt * 2), "\(iconset)/icon_\(pt)x\(pt)@2x.png")
}
let iconutil = Process()
iconutil.executableURL = URL(fileURLWithPath: "/usr/bin/iconutil")
iconutil.arguments = ["-c", "icns", iconset, "-o", "desktop/macos/AppIcon.icns"]
try! iconutil.run()
iconutil.waitUntilExit()
print("done: iPhone \(set.images.count) images, Android 5 densities + adaptive, Mac AppIcon.icns")
