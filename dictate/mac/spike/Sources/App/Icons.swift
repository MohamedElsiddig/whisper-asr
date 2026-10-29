// Status icons drawn in code from the approved #55a "Voice bars" SVGs (design/whisper-ui/mockups/p55-icons/bars/),
// so no SVG converter is needed at build time. 18×18 pt template images, SVG coordinates (y down).
import AppKit

enum StatusIcon: String, CaseIterable {
    case idle, recording

    var image: NSImage {
        let img = NSImage(size: NSSize(width: 18, height: 18), flipped: true) { _ in
            switch self {
            case .idle: Self.drawIdle()
            case .recording: Self.drawRecording()
            }
            return true
        }
        img.isTemplate = true
        img.accessibilityDescription = self == .idle ? "Whisper Dictate" : "Whisper Dictate — recording"
        return img
    }

    /// idle.svg: M2 7.5v3 M5.5 5v8 M9 2.5v13 M12.5 5v8 M16 7.5v3, stroke 1.75, round caps.
    private static func drawIdle() {
        let p = NSBezierPath()
        for (x, y0, y1) in [(2.0, 7.5, 10.5), (5.5, 5, 13), (9, 2.5, 15.5), (12.5, 5, 13), (16, 7.5, 10.5)] {
            p.move(to: NSPoint(x: x, y: y0)); p.line(to: NSPoint(x: x, y: y1))
        }
        p.lineWidth = 1.75
        p.lineCapStyle = .round
        NSColor.black.setStroke()
        p.stroke()
    }

    /// recording.svg: filled rounded square (x .5, 17×17, r 4.5) with the bars knocked out (stroke 1.5).
    private static func drawRecording() {
        NSColor.black.setFill()
        NSBezierPath(roundedRect: NSRect(x: 0.5, y: 0.5, width: 17, height: 17), xRadius: 4.5, yRadius: 4.5).fill()
        let bars = NSBezierPath()
        for (x, y0, y1) in [(4.0, 8.0, 10.0), (6.5, 6, 12), (9, 4, 14), (11.5, 6, 12), (14, 8, 10)] {
            bars.move(to: NSPoint(x: x, y: y0)); bars.line(to: NSPoint(x: x, y: y1))
        }
        bars.lineWidth = 1.5
        bars.lineCapStyle = .round
        NSGraphicsContext.current?.compositingOperation = .destinationOut
        bars.stroke()
        NSGraphicsContext.current?.compositingOperation = .sourceOver
    }

    /// PNG at `scale`× (debug: `--render-icons <dir>`, and the self-test's "draws something" check).
    func png(scale: CGFloat = 2) -> Data? {
        let px = Int(18 * scale)
        guard let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
                                         samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
                                         colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0) else { return nil }
        rep.size = NSSize(width: 18, height: 18)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        image.draw(in: NSRect(x: 0, y: 0, width: 18, height: 18))
        NSGraphicsContext.restoreGraphicsState()
        return rep.representation(using: .png, properties: [:])
    }

    /// Fraction of pixels with any alpha — idle is mostly empty, recording mostly filled.
    func coverage() -> Double {
        guard let data = png(scale: 2), let rep = NSBitmapImageRep(data: data) else { return 0 }
        var hit = 0
        for y in 0..<rep.pixelsHigh { for x in 0..<rep.pixelsWide where (rep.colorAt(x: x, y: y)?.alphaComponent ?? 0) > 0.1 { hit += 1 } }
        return Double(hit) / Double(rep.pixelsWide * rep.pixelsHigh)
    }
}
