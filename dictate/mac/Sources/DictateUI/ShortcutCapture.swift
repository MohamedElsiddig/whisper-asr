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
        check(storage, for: name, others: other.map { [otherName(name): $0] } ?? [:])
    }

    /// The one other action of the two-shortcut API (dictate ↔ translate; edit is checked against dictate there).
    static func otherName(_ name: TakeMode) -> TakeMode { name == .dictate ? .translate : .dictate }

    /// P8.1 item 3: `check` against every other action's chord.
    public static func check(_ storage: String, for name: TakeMode, others: [TakeMode: Chord]) -> Verdict {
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
        for m in TakeMode.allCases where m != name {
            if let o = others[m], chord.sameHotKey(as: o) {
                return .refused("That's already the \(m.title) shortcut — try another.")
            }
        }
        return .accepted(chord)
    }

    public enum ShortcutVerdict: Equatable, Sendable {
        case accepted(Shortcut)
        case refused(String)
    }

    /// #59: `check` for any shortcut — a single key (`RightMeta`, `Fn`, `RightAlt`) is refused only when it is the other
    /// action's key (59e); a chord next to a single key never clashes; chord vs chord is `check` unchanged.
    public static func checkShortcut(_ storage: String, for name: TakeMode, other: Shortcut?) -> ShortcutVerdict {
        checkShortcut(storage, for: name, others: other.map { [otherName(name): $0] } ?? [:])
    }

    /// P8.1 item 3: `checkShortcut` against every other action's shortcut.
    public static func checkShortcut(_ storage: String, for name: TakeMode, others: [TakeMode: Shortcut]) -> ShortcutVerdict {
        if let k = SingleKey(storage: storage) {
            for m in TakeMode.allCases where m != name {
                if case let .single(o)? = others[m], o == k { return .refused(SingleKey.conflictMessage(k, takenBy: m)) }
            }
            return .accepted(.single(k))
        }
        switch check(storage, for: name, others: others.compactMapValues(\.chord)) {
        case let .accepted(c): return .accepted(.chord(c))
        case let .refused(why): return .refused(why)
        }
    }

    /// The message for a chord macOS did not register (`ChordStatus.status`); nil when it registered.
    public static func registrationMessage(registered: Bool, status: Int32, display: String) -> String? {
        if registered { return nil }
        if status == -9878 { return takenMessage }
        return "macOS refused \(display) (status \(status)) — try another."
    }
}

/// 59a variant A: the ▾ menu next to a shortcut field, headless (the app builds the NSMenu from these items).
public enum ShortcutMenu {
    public enum Action: Equatable, Sendable {
        case record
        case single(SingleKey)
        case useDefault
    }

    public enum Item: Equatable, Sendable {
        case action(title: String, key: String, checked: Bool, enabled: Bool, action: Action, voiceOver: String)
        case header(String)
        case separator
    }

    /// `Record a Shortcut…` · `Single key` · Right Command ⌘ · Fn / Globe 🌐 · Right Option ⌥ · `Use Default ⌃⌥D`.
    /// The other action's single key is greyed with `Dictate · ⌘` (59e); the current one has the ✓.
    public static func items(for name: TakeMode, current: Shortcut, other: Shortcut?) -> [Item] {
        items(for: name, current: current, others: other.map { [ShortcutCapture.otherName(name): $0] } ?? [:])
    }

    /// P8.1 item 3: the ▾ menu with every other action's single key greyed.
    public static func items(for name: TakeMode, current: Shortcut, others: [TakeMode: Shortcut]) -> [Item] {
        var out: [Item] = [
            .action(title: "Record a Shortcut…", key: "", checked: false, enabled: true, action: .record,
                    voiceOver: "Record a Shortcut"),
            .separator,
            .header("Single key"),
        ]
        for k in SingleKey.allCases {
            let owner = TakeMode.allCases.first { $0 != name && others[$0]?.single == k }
            let taken = owner != nil
            let otherName = owner?.title ?? ""
            out.append(.action(title: k.menuTitle, key: taken ? "\(otherName) · \(k.glyph)" : k.glyph,
                               checked: current.single == k, enabled: !taken, action: .single(k),
                               voiceOver: taken ? "\(k.voiceOver), already the \(otherName) key" : k.voiceOver))
        }
        let def = name.defaultChord
        let defDisplay = (try? Chord.parse(def))?.display ?? def
        out += [.separator,
                .action(title: "Use Default", key: defDisplay, checked: false, enabled: true, action: .useDefault,
                        voiceOver: "Use Default, \(defDisplay)")]
        return out
    }

    /// The storage an action writes (nil = record: the field starts listening).
    public static func storage(_ a: Action, for name: TakeMode) -> String? {
        switch a {
        case .record: return nil
        case let .single(k): return k.storage
        case .useDefault: return name.defaultChord
        }
    }
}

/// SegmentedChoice's arrow keys: the next index, nil at either end (no wrap) or with nothing chosen yet → the first.
public enum SegmentedKeys {
    public static func next(from at: Int?, count: Int, forward: Bool) -> Int? {
        guard count > 0 else { return nil }
        guard let at, (0..<count).contains(at) else { return forward ? 0 : count - 1 }
        let n = forward ? at + 1 : at - 1
        return (0..<count).contains(n) ? n : nil
    }
}
