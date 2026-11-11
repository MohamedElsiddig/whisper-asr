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

    /// #59b: the same hint for any shortcut — a single key is tapped, not pressed.
    public static func modeHint(_ m: ShortcutMode, shortcut: Shortcut) -> String {
        guard case let .single(k) = shortcut else { return modeHint(m, chord: shortcut.display) }
        return m == .hold ? "Hold \(k.display) and speak — let go to stop." : "Tap \(k.display) to start, tap again to stop."
    }

    /// #59b: the Dictate row's hint.
    public static func dictateHint(_ s: Shortcut) -> String {
        guard case let .single(k) = s else { return "Start and stop a take." }
        return "Counts only on its own — \(k.comboExample)."
    }

    /// #59e: the Translate row's hint (`target` = the translate target's name).
    public static func translateHint(_ s: Shortcut?, target: String) -> String {
        guard case let .single(k)? = s else { return "A take translated into the target (\(target))." }
        return "Into \(target) · on its own only — \(k.comboExample)."
    }

    /// #74-4: the Edit selection row's hint; without Accessibility it says what is missing (it reads the selection
    /// and pastes).
    public static func editHint(_ s: Shortcut?, accessibility: Bool) -> String {
        if !accessibility { return "Needs Accessibility — it reads the selection and pastes." }
        guard case let .single(k)? = s else { return "Select text, press, say how to change it." }
        return "Select text, press, say the change · on its own only — \(k.comboExample)."
    }

    /// P8.1 item 4 (#75-5): the Ask assistant row's hint.
    public static func assistantHint(_ s: Shortcut?) -> String {
        guard case let .single(k)? = s else { return "Press, ask about your recordings." }
        return "Ask about your recordings · on its own only — \(k.comboExample)."
    }

    /// #59b: the footer under the Shortcuts card, markdown (*italic* as in the mockup).
    public static func shortcutsFooter(_ dictate: Shortcut) -> String {
        let hold = "Hold to talk: *\(modeHint(.hold, shortcut: dictate))*"
        if case .single = dictate { return hold + " · Single key: *pressed with another key it never starts a take.*" }
        return hold + " · A taken combination: *That combination is used by another app — try another.*"
    }
}
