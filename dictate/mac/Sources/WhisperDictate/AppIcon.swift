// Whisper Dictate (macOS) — the app icon renderer. Self-contained (AppKit only, no DictateCore), because the
// helper launcher's build (dictate/mac/helper-launcher/build.sh) compiles this same file into a small tool to give
// "Whisper ASR Helper.app" the same Voice-bars icon.
import AppKit

struct AppIconError: Error, CustomStringConvertible {
    let description: String
}

// App icon (Finder, System Settings → Accessibility, alerts), ported from spike/Sources/App/AppIcon.swift: the
// console brand tile — the five Voice bars (#55a) in white on the blue→indigo rounded tile of the console sidebar
// (web/src/styles.css `.logo`: linear-gradient(135deg, #3d5af1, #5b4be8); bars from Shell.tsx: M2 7v2 M5 5v6
// M8 3v10 M11 5v6 M14 7v2, stroke 1.6, a 16-unit glyph centred in a 30-unit tile). Drawn offscreen; build.sh
// writes the .iconset (`--render-app-icon`) and runs iconutil.
@MainActor enum AppIcon {
    /// The ten files iconutil expects in an .iconset, with their pixel sizes.
    static let iconset: [(name: String, px: Int)] = [16, 32, 128, 256, 512].flatMap { pt in
        [("icon_\(pt)x\(pt).png", pt), ("icon_\(pt)x\(pt)@2x.png", pt * 2)]
    }

    static let gradientStart = NSColor(srgbRed: 0x3d / 255.0, green: 0x5a / 255.0, blue: 0xf1 / 255.0, alpha: 1)
    static let gradientEnd = NSColor(srgbRed: 0x5b / 255.0, green: 0x4b / 255.0, blue: 0xe8 / 255.0, alpha: 1)

    /// Square RGBA bitmap, `px` × `px` pixels (1 pt = 1 px), transparent outside the tile.
    static func bitmap(px: Int) -> NSBitmapImageRep? {
        guard px > 0, let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                                                 samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                                 colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0),
              let ctx = NSGraphicsContext(bitmapImageRep: rep) else { return nil }
        rep.size = NSSize(width: px, height: px)
        NSGraphicsContext.saveGraphicsState()
        defer { NSGraphicsContext.restoreGraphicsState() }
        NSGraphicsContext.current = ctx
        ctx.imageInterpolation = .high
        draw(side: CGFloat(px))
        ctx.flushGraphics()
        return rep
    }

    static func png(px: Int) -> Data? { bitmap(px: px)?.representation(using: .png, properties: [:]) }

    /// macOS 11+ icon grid: 824/1024 rounded-square body, corner radius ≈ 22.5 % of the body, soft drop shadow.
    private static func draw(side: CGFloat) {
        let s = side / 1024
        let body = NSRect(x: 100 * s, y: 100 * s, width: 824 * s, height: 824 * s)
        let radius = 185.4 * s
        let tile = NSBezierPath(roundedRect: body, xRadius: radius, yRadius: radius)

        NSGraphicsContext.saveGraphicsState()
        let shadow = NSShadow()
        shadow.shadowColor = NSColor.black.withAlphaComponent(0.28)
        shadow.shadowBlurRadius = 24 * s
        shadow.shadowOffset = NSSize(width: 0, height: -10 * s)
        shadow.set()
        gradientStart.setFill()
        tile.fill()
        NSGraphicsContext.restoreGraphicsState()

        // CSS 135deg = top-left → bottom-right; NSGradient angle -45° in the unflipped (y-up) bitmap.
        NSGradient(starting: gradientStart, ending: gradientEnd)?.draw(in: tile, angle: -45)

        // The 16-unit brand glyph centred in the 30-unit tile; SVG y runs down, so flip it.
        let unit = body.width / 30
        let origin = NSPoint(x: body.minX + 7 * unit, y: body.maxY - 7 * unit)
        let bars = NSBezierPath()
        for (x, y0, y1) in [(2.0, 7.0, 9.0), (5, 5, 11), (8, 3, 13), (11, 5, 11), (14, 7, 9)] {
            bars.move(to: NSPoint(x: origin.x + x * unit, y: origin.y - y0 * unit))
            bars.line(to: NSPoint(x: origin.x + x * unit, y: origin.y - y1 * unit))
        }
        bars.lineWidth = max(1.6 * unit, 1.0)      // keep the bars a full pixel wide at 16 px
        bars.lineCapStyle = .round
        NSColor.white.setStroke()
        bars.stroke()
    }

    /// Write the .iconset directory (`<dir>/AppIcon.iconset/…`) for `iconutil -c icns`; returns its path.
    @discardableResult
    static func writeIconset(into dir: String) throws -> String {
        let set = (dir as NSString).appendingPathComponent("AppIcon.iconset")
        if FileManager.default.fileExists(atPath: set) { try FileManager.default.removeItem(atPath: set) }
        try FileManager.default.createDirectory(atPath: set, withIntermediateDirectories: true)
        for entry in iconset {
            guard let data = png(px: entry.px) else { throw AppIconError(description: "cannot render \(entry.name)") }
            try data.write(to: URL(fileURLWithPath: (set as NSString).appendingPathComponent(entry.name)))
        }
        return set
    }
}
