// Whisper Dictate (macOS) — the menu-bar icons, drawn in code from the approved #55a "Voice bars" SVGs
// (design/whisper-ui/mockups/p55-icons/bars/*.svg) and #58b's cleaning badge (p58-icons/cleaning.svg), so no SVG
// converter is needed at build time. 18×18 pt template images in SVG coordinates (y down): macOS tints them for
// a light or dark menu bar, so every state is a shape, never a colour. The knock-outs (bars cut out of the tile,
// the badge's ring cut out of the glyph) are drawn with `.destinationOut` inside a transparency layer, like the
// SVG masks. The app icon is in AppIcon.swift.
import AppKit
import DictateUI

enum StatusIcon: String, CaseIterable, Sendable {
    case idle, recording, transcribing, translating, cleaning, error, offline

    init(_ kind: StatusIconKind) { self = StatusIcon(rawValue: kind.rawValue)! }

    var kind: StatusIconKind { StatusIconKind(rawValue: rawValue)! }

    @MainActor var image: NSImage {
        let icon = self
        let img = NSImage(size: NSSize(width: 18, height: 18), flipped: true) { _ in
            icon.draw()
            return true
        }
        img.isTemplate = true
        img.accessibilityDescription = kind.accessibilityLabel
        return img
    }

    nonisolated func draw() {
        switch self {
        case .idle: Self.bars(alpha: 1)
        case .recording: Self.tile(.bars)
        case .transcribing: Self.tile(.dots)
        case .translating:
            Self.badged { Self.tile(.bars) }
            Self.arrow()
        case .cleaning:
            Self.badged { Self.tile(.dots) }
            Self.sparkle()
        case .error:
            Self.badged { Self.bars(alpha: 1) }
            Self.exclamation()
        case .offline:
            Self.badged { Self.bars(alpha: 0.45) }
            Self.noEntry()
        }
    }

    // MARK: shapes (coordinates from the SVGs)

    /// idle.svg: M2 7.5v3 M5.5 5v8 M9 2.5v13 M12.5 5v8 M16 7.5v3, stroke 1.75, round caps.
    nonisolated static func bars(alpha: CGFloat) {
        let p = NSBezierPath()
        for (x, y0, y1) in [(2.0, 7.5, 10.5), (5.5, 5, 13), (9, 2.5, 15.5), (12.5, 5, 13), (16, 7.5, 10.5)] {
            p.move(to: NSPoint(x: x, y: y0)); p.line(to: NSPoint(x: x, y: y1))
        }
        p.lineWidth = 1.75
        p.lineCapStyle = .round
        NSColor.black.withAlphaComponent(alpha).setStroke()
        p.stroke()
    }

    enum Knockout { case bars, dots }

    /// recording.svg / transcribing.svg: the filled rounded square (x .5, 17×17, r 4.5) with the small bars
    /// (stroke 1.5) or three dots (r 1.4 at x 5, 9, 13) knocked out.
    nonisolated static func tile(_ k: Knockout) {
        layer {
            NSColor.black.setFill()
            NSBezierPath(roundedRect: NSRect(x: 0.5, y: 0.5, width: 17, height: 17), xRadius: 4.5, yRadius: 4.5).fill()
            erase {
                switch k {
                case .bars:
                    let bars = NSBezierPath()
                    for (x, y0, y1) in [(4.0, 8.0, 10.0), (6.5, 6, 12), (9, 4, 14), (11.5, 6, 12), (14, 8, 10)] {
                        bars.move(to: NSPoint(x: x, y: y0)); bars.line(to: NSPoint(x: x, y: y1))
                    }
                    bars.lineWidth = 1.5
                    bars.lineCapStyle = .round
                    bars.stroke()
                case .dots:
                    for x in [5.0, 9, 13] {
                        NSBezierPath(ovalIn: NSRect(x: x - 1.4, y: 9 - 1.4, width: 2.8, height: 2.8)).fill()
                    }
                }
            }
        }
    }

    /// The badge's room: the glyph minus a r 4.6 circle at (14.5, 3.5) (the SVGs' outer mask).
    nonisolated static func badged(_ glyph: () -> Void) {
        layer {
            glyph()
            erase { NSBezierPath(ovalIn: NSRect(x: 14.5 - 4.6, y: 3.5 - 4.6, width: 9.2, height: 9.2)).fill() }
        }
    }

    /// translating.svg: M11 3.5h6 M14.5 1l2.5 2.5-2.5 2.5, stroke 1.5.
    nonisolated static func arrow() {
        let p = NSBezierPath()
        p.move(to: NSPoint(x: 11, y: 3.5)); p.line(to: NSPoint(x: 17, y: 3.5))
        p.move(to: NSPoint(x: 14.5, y: 1)); p.line(to: NSPoint(x: 17, y: 3.5)); p.line(to: NSPoint(x: 14.5, y: 6))
        p.lineWidth = 1.5
        p.lineCapStyle = .round
        p.lineJoinStyle = .round
        NSColor.black.setStroke()
        p.stroke()
    }

    /// error.svg: a r 3.5 disc at (14.5, 3.5) with the `!` (1.5 × 2.75 bar from y 1.25, 1.5 × 1.25 dot from y 4.75) cut out.
    nonisolated static func exclamation() {
        layer {
            NSColor.black.setFill()
            NSBezierPath(ovalIn: NSRect(x: 11, y: 0, width: 7, height: 7)).fill()
            erase {
                NSBezierPath(rect: NSRect(x: 13.75, y: 1.25, width: 1.5, height: 2.75)).fill()
                NSBezierPath(rect: NSRect(x: 13.75, y: 4.75, width: 1.5, height: 1.25)).fill()
            }
        }
    }

    /// offline.svg: ⊘ — a r 2.75 ring at (14.5, 3.5) and M12.5 5.5l4-4, stroke 1.25.
    nonisolated static func noEntry() {
        let ring = NSBezierPath(ovalIn: NSRect(x: 14.5 - 2.75, y: 3.5 - 2.75, width: 5.5, height: 5.5))
        ring.lineWidth = 1.25
        let slash = NSBezierPath()
        slash.move(to: NSPoint(x: 12.5, y: 5.5)); slash.line(to: NSPoint(x: 16.5, y: 1.5))
        slash.lineWidth = 1.25
        slash.lineCapStyle = .round
        NSColor.black.setStroke()
        ring.stroke()
        slash.stroke()
    }

    /// cleaning.svg: the four-point sparkle M14.5 0.2 15.45 2.55 17.8 3.5 15.45 4.45 14.5 6.8 13.55 4.45 11.2 3.5 13.55 2.55Z.
    nonisolated static func sparkle() {
        let pts: [(CGFloat, CGFloat)] = [(14.5, 0.2), (15.45, 2.55), (17.8, 3.5), (15.45, 4.45), (14.5, 6.8),
                                         (13.55, 4.45), (11.2, 3.5), (13.55, 2.55)]
        let p = NSBezierPath()
        p.move(to: NSPoint(x: pts[0].0, y: pts[0].1))
        for q in pts.dropFirst() { p.line(to: NSPoint(x: q.0, y: q.1)) }
        p.close()
        NSColor.black.setFill()
        p.fill()
    }

    // MARK: compositing

    nonisolated static func layer(_ body: () -> Void) {
        guard let ctx = NSGraphicsContext.current?.cgContext else { body(); return }
        ctx.beginTransparencyLayer(auxiliaryInfo: nil)
        body()
        ctx.endTransparencyLayer()
    }

    /// Everything drawn in `body` removes what is under it (inside the current transparency layer).
    nonisolated static func erase(_ body: () -> Void) {
        let g = NSGraphicsContext.current
        let before = g?.compositingOperation ?? .sourceOver
        g?.compositingOperation = .destinationOut
        NSColor.black.setFill()
        NSColor.black.setStroke()
        body()
        g?.compositingOperation = before
    }

    // MARK: offscreen

    /// PNG at `scale`× (`--render-icons <dir>`, the self-test, the design captures). Offscreen only.
    @MainActor func png(scale: CGFloat = 2, color: NSColor? = nil) -> Data? {
        let px = Int(18 * scale)
        guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                                         samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                         colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { return nil }
        rep.size = NSSize(width: 18, height: 18)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        image.draw(in: NSRect(x: 0, y: 0, width: 18, height: 18))
        if let color {
            color.setFill()
            NSRect(x: 0, y: 0, width: 18, height: 18).fill(using: .sourceIn)
        }
        NSGraphicsContext.restoreGraphicsState()
        return rep.representation(using: .png, properties: [:])
    }

    /// Fraction of pixels with any alpha — idle is mostly empty, recording mostly filled.
    @MainActor func coverage() -> Double {
        guard let data = png(scale: 2), let rep = NSBitmapImageRep(data: data) else { return 0 }
        var hit = 0
        for y in 0..<rep.pixelsHigh { for x in 0..<rep.pixelsWide where (rep.colorAt(x: x, y: y)?.alphaComponent ?? 0) > 0.1 { hit += 1 } }
        return Double(hit) / Double(rep.pixelsWide * rep.pixelsHigh)
    }

    /// The PNG bytes' fingerprint (the self-test checks that the seven shapes differ).
    @MainActor func fingerprint() -> Data? {
        guard let data = png(scale: 2), let rep = NSBitmapImageRep(data: data) else { return nil }
        var out = Data()
        for y in 0..<rep.pixelsHigh { for x in 0..<rep.pixelsWide { out.append(UInt8(((rep.colorAt(x: x, y: y)?.alphaComponent ?? 0) * 255).rounded())) } }
        return out
    }
}
