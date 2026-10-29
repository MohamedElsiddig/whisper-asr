// Whisper Dictate (macOS) — G1-S3 view logic, headless: the strings the pill, menu and windows show, ported from
// the Linux app (dictate/linux/whisper-dictate `pill_model`, `tray_labels`, dictate_core.py `mmss`,
// `human_duration`) with the Mac idiom of design #55 (⌘V, Title Case, ⌃⌥ glyphs). No AppKit, no SwiftUI: the
// app's views only lay these out, so every word is unit-tested (Tests/DictateUITests).
import DictateCore
import Foundation

public enum UIText {
    /// `00:12` (minutes may pass 99).
    public static func mmss(_ seconds: Double) -> String {
        let s = max(0, Int(seconds.isFinite ? seconds : 0))
        return String(format: "%02d:%02d", s / 60, s % 60)
    }

    /// dictate_core.py `human_duration`: `7.8 s`, `12 s`, `5:00`.
    public static func humanDuration(_ seconds: Double) -> String {
        let v = max(0, seconds.isFinite ? seconds : 0)
        if v < 10 { return String(format: "%.1f s", v) }
        if v < 60 { return "\(Int(v.rounded())) s" }
        let total = Int(v.rounded())
        return String(format: "%d:%02d", total / 60, total % 60)
    }

    /// The menu's and the pill's quote: whitespace collapsed, `limit` characters, curly quotes, `…` when cut.
    public static let quoteChars = 45
    public static func quote(_ text: String, limit: Int = quoteChars) -> String {
        let collapsed = text.split(whereSeparator: \.isWhitespace).joined(separator: " ")
        guard !collapsed.isEmpty else { return "" }
        let cut = collapsed.count > limit
        return "“" + String(collapsed.prefix(limit)) + (cut ? "…" : "") + "”"
    }

    /// `127.0.0.1:9000` from `http://127.0.0.1:9000/` (the pill's and the menu's address line).
    public static func hostPort(_ appURL: String) -> String {
        guard let u = URLComponents(string: appURL), let host = u.host, !host.isEmpty else {
            var s = appURL
            for p in ["http://", "https://"] where s.hasPrefix(p) { s.removeFirst(p.count) }
            while s.hasSuffix("/") { s.removeLast() }
            return s
        }
        let h = host.contains(":") && !host.hasPrefix("[") ? "[\(host)]" : host
        if let port = u.port { return "\(h):\(port)" }
        return h
    }

    /// The Linux `LANGUAGE_NAMES` used on the pill's second line (`Dictate · Arabic`). Auto shows nothing.
    public static let languageNames = ["ar": "Arabic", "en": "English"]

    /// One line (the pill and the menu never wrap a server message).
    public static func oneLine(_ s: String) -> String { s.split(whereSeparator: \.isWhitespace).joined(separator: " ") }

    /// The shortcut-mode words (#48 C2), menu Title Case and Settings sentence case.
    public static func modeTitle(_ m: ShortcutMode) -> String { m == .hold ? "Hold to Talk" : "Press to Start and Stop" }
    public static func modeSentence(_ m: ShortcutMode) -> String { m == .hold ? "Hold to talk" : "Press to start and stop" }

    /// Settings → Shortcuts hint under Shortcut mode.
    public static func modeHint(_ m: ShortcutMode, chord: String) -> String {
        m == .hold ? "Hold \(chord) and speak — let go to stop." : "Press \(chord) to start, press again to stop."
    }
}
