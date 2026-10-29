// Whisper Dictate (macOS) — Settings → Shortcuts recorder logic (55c): a key press (virtual key code + modifier
// flags) → the Linux storage spelling (`Ctrl+Alt+D`), and the clash / refusal messages shown under the field.
import DictateCore
import Foundation

public enum ShortcutCapture {
    /// kVK code → key name. Print/ScrollLock/Pause share F13–F15's codes; the F-key names win.
    public static let keyNames: [UInt32: String] = {
        var out: [UInt32: String] = [:]
        for (name, code) in KeyCodes.table where !["Print", "ScrollLock", "Pause"].contains(name) { out[code] = name }
        return out
    }()

    public static let escapeKeyCode: UInt32 = 0x35

    /// Modifiers in the Linux spelling's order (Meta Ctrl Alt Shift is the grammar; the order written is kept, so
    /// write them as the Mac shows them: ⌃⌥⇧⌘ → Ctrl Alt Shift Meta).
    public static func storage(keyCode: UInt32, control: Bool, option: Bool, shift: Bool, command: Bool) -> String? {
        guard let key = keyNames[keyCode] else { return nil }
        var parts: [String] = []
        if control { parts.append("Ctrl") }
        if option { parts.append("Alt") }
        if shift { parts.append("Shift") }
        if command { parts.append("Meta") }
        return (parts + [key]).joined(separator: "+")
    }

    public enum Verdict: Equatable, Sendable {
        case accepted(Chord)
        case refused(String)
    }

    public static let takenMessage = "That combination is used by another app — try another."

    /// Is `storage` usable for `name`, next to the other shortcut? (The system check — is another app holding it —
    /// comes after, from the registration's status: `registrationMessage`.)
    public static func check(_ storage: String, for name: TakeMode, other: Chord?) -> Verdict {
        let chord: Chord
        do { chord = try Chord.parse(storage) } catch {
            let parts = storage.split(separator: "+").map(String.init)
            let mods = Set(parts.dropLast())
            if mods.isEmpty {
                return .refused("Add ⌃, ⌥, ⇧ or ⌘ — only F1–F20 work alone.")
            }
            if mods == ["Alt"] || mods == ["Alt", "Shift"] {
                return .refused("macOS ignores ⌥ or ⌥⇧ alone — add ⌃ or ⌘.")
            }
            return .refused("That key can't be a shortcut on a Mac — try another.")
        }
        // W5/B3: the same rule HotKeyCenter applies to shortcuts.json (`Chord.hotKeyRefusal`).
        if let why = chord.hotKeyRefusal { return .refused(why) }
        if let other, chord.sameHotKey(as: other) {
            return .refused("That's already the \(name == .dictate ? "Translate" : "Dictate") shortcut — try another.")
        }
        return .accepted(chord)
    }

    /// The message for a chord macOS did not register (`ChordStatus.status`); nil when it registered.
    public static func registrationMessage(registered: Bool, status: Int32, display: String) -> String? {
        if registered { return nil }
        if status == -9878 { return takenMessage }
        return "macOS refused \(display) (status \(status)) — try another."
    }
}
