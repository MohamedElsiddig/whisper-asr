// Whisper Dictate (macOS) — shortcut grammar. `grammar(_:)` is dictate_core.py `parse_chord` exactly
// (`Meta Ctrl Alt Shift` + one key; F1–F24/Print/Pause/ScrollLock may stand alone; spelling = modifiers in
// the order written, de-duplicated). `parse(_:)` adds the Mac rules: Meta = ⌘ and Alt = ⌥, chords whose
// modifiers are only ⌥ or ⌥⇧ are refused (macOS 15+ RegisterEventHotKey silently ignores them), and the
// key must exist on a Mac keyboard. Shared vectors: dictate/testdata/chords.json.
import Foundation

public struct ChordError: Error, CustomStringConvertible, Equatable, Sendable {
    public let description: String
    public init(_ description: String) { self.description = description }
}

public struct Chord: Equatable, Sendable {
    public enum Mod: String, CaseIterable, Sendable { case ctrl = "Ctrl", alt = "Alt", shift = "Shift", meta = "Meta" }

    /// Linux `parse_chord` result, e.g. ["Ctrl", "Alt", "D"] — what is stored and compared.
    public let spelling: [String]
    /// Modifiers in Apple display order ⌃⌥⇧⌘.
    public let mods: [Mod]
    /// Canonical key: "D", "F8", "Space", "Escape", …
    public let key: String

    /// Owner decision 4 (29 Oct): ⌃⌥D dictate / ⌃⌥T translate on the Mac.
    public static let defaultDictate = "Ctrl+Alt+D"
    public static let defaultTranslate = "Ctrl+Alt+T"
    /// P8.1 item 3 (owner, 10 Nov): ⌃⌥E edit the selection by voice.
    public static let defaultEdit = "Ctrl+Alt+E"
    /// P8.1 item 4 (owner answer A1, 10 Nov): ⌃⌥A ask the assistant.
    public static let defaultAssistant = "Ctrl+Alt+A"

    static let modifierWords: [String: Mod] = ["meta": .meta, "super": .meta, "win": .meta, "ctrl": .ctrl,
                                              "control": .ctrl, "alt": .alt, "shift": .shift]
    static let namedKeys: Set<String> = [
        "space", "tab", "escape", "esc", "enter", "return", "backspace", "delete", "insert", "home", "end",
        "pageup", "pagedown", "up", "down", "left", "right", "print", "pause", "scrolllock", "menu", "capslock",
        "mediaplay", "medianext", "mediaprev", "mediastop", "volumeup", "volumedown", "mute",
    ]
    static let keyAliases: [String: String] = [
        "esc": "Escape", "return": "Enter", "pageup": "PageUp", "pagedown": "PageDown", "space": "Space",
        "up": "Up", "down": "Down", "left": "Left", "right": "Right", "tab": "Tab", "backspace": "Backspace",
        "delete": "Delete", "insert": "Insert", "home": "Home", "end": "End", "print": "Print", "pause": "Pause",
        "menu": "Menu", "scrolllock": "ScrollLock", "capslock": "CapsLock", "enter": "Enter", "escape": "Escape",
    ]
    static let soloKeys: Set<String> = ["Print", "Pause", "ScrollLock"]

    /// `^F([1-9]|1\d|2[0-4])$`, case-insensitive.
    static func isFunctionKey(_ k: String) -> Bool {
        guard let f = k.first, f == "F" || f == "f" else { return false }
        let rest = k.dropFirst()
        guard !rest.isEmpty, rest.count <= 2, rest.allSatisfy({ $0.isASCII && $0.isNumber }),
              rest.first != "0", let n = Int(rest) else { return false }
        return (1...24).contains(n)
    }

    public static func isSoloKey(_ key: String) -> Bool { isFunctionKey(key) || soloKeys.contains(key) }

    /// Python `str.isprintable()` for one code point (not Cc/Cf/Cs/Co/Cn/Zl/Zp/Zs other than U+0020).
    static func isPrintable(_ u: Unicode.Scalar) -> Bool {
        if u == " " { return true }
        switch u.properties.generalCategory {
        case .control, .format, .surrogate, .privateUse, .unassigned, .lineSeparator, .paragraphSeparator,
             .spaceSeparator:
            return false
        default:
            return true
        }
    }

    /// Python `str.isalpha()` for one code point (letter categories Lu Ll Lt Lm Lo).
    static func isAlpha(_ u: Unicode.Scalar) -> Bool {
        switch u.properties.generalCategory {
        case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter: return true
        default: return false
        }
    }

    /// dictate_core.py `parse_chord`, the platform-neutral grammar.
    public static func grammar(_ text: String) throws(ChordError) -> [String] {
        let trimmed = ShellConf.trimPython(text)
        guard !trimmed.isEmpty else { throw ChordError("a shortcut needs a key") }
        let parts = text.components(separatedBy: "+").map { ShellConf.trimPython($0) }
        guard !parts.contains(where: \.isEmpty) else { throw ChordError("not a shortcut: '\(text)'") }
        var mods: [String] = []
        var key: String? = nil
        for part in parts {
            let low = part.lowercased()
            if let m = modifierWords[low] {
                if !mods.contains(m.rawValue) { mods.append(m.rawValue) }
                continue
            }
            guard key == nil else { throw ChordError("not a shortcut: '\(text)' (one key only)") }
            if part.unicodeScalars.count == 1, let u = part.unicodeScalars.first, isPrintable(u) {
                key = isAlpha(u) ? part.uppercased() : part
            } else if namedKeys.contains(low) {
                key = keyAliases[low] ?? (part.prefix(1).uppercased() + part.dropFirst().lowercased())
            } else if isFunctionKey(part) {
                key = part.uppercased()
            } else {
                throw ChordError("not a shortcut: '\(text)' (unknown modifier or key '\(part)')")
            }
        }
        guard let k = key else { throw ChordError("not a shortcut: '\(text)' (needs a key)") }
        if mods.isEmpty {
            guard isSoloKey(k) else {
                throw ChordError("not a shortcut: '\(text)' (a letter, digit, Space, Enter or Tab needs ⌘, ⌃, ⌥ or ⇧; only F1–F24, Print, Pause and ScrollLock work alone)")
            }
            return [k]
        }
        return mods + [k]
    }

    /// The Mac parser: the Linux grammar plus the darwin refusals.
    public static func parse(_ text: String) throws(ChordError) -> Chord {
        let spelling = try grammar(text)
        let key = spelling.last!
        let set = Set(spelling.dropLast().compactMap { Mod(rawValue: $0) })
        if set == [.alt] || set == [.alt, .shift] {
            throw ChordError("not a shortcut on macOS: \(text) (⌥ or ⌥⇧ alone is refused by macOS 15+; add ⌃ or ⌘)")
        }
        guard KeyCodes.code(for: key) != nil else {
            throw ChordError("not a shortcut on macOS: \(text) (no Mac key for \(key))")
        }
        return Chord(spelling: spelling, mods: Mod.allCases.filter { set.contains($0) }, key: key)
    }

    public static func isValid(_ text: String) -> Bool { (try? parse(text)) != nil }

    /// Why this valid chord must not become a global hot key on the Mac (G1-S3 W5/B3), nil = fine. The grammar (and
    /// the shared vectors) still accept these; only registration refuses them — from Settings and from shortcuts.json
    /// alike. ⇧ alone with a key is typing (a global ⇧D takes every capital D); ⌘ or ⌘⇧ with a key is a standard
    /// Mac shortcut, and ⌘V is how the paster pastes. F-keys (and Print/Pause/ScrollLock) stay allowed.
    public var hotKeyRefusal: String? {
        let m = Set(mods)
        if Chord.isSoloKey(key) { return nil }
        if m == [.shift] { return "\(display) is how you type — add ⌃, ⌥ or ⌘." }
        if m.contains(.meta), m.isSubset(of: [.meta, .shift]) {
            if key == "V" && m == [.meta] { return "⌘V is how Whisper Dictate pastes — pick another." }
            return "\(display) is a standard Mac shortcut — add ⌃ or ⌥."
        }
        return nil
    }

    /// True when both register the same Carbon hot key (key code + modifiers): e.g. `F13` and `Print`, or
    /// `Ctrl+Alt+D` and `Alt+Ctrl+D`. macOS would deliver only one of them.
    public func sameHotKey(as other: Chord) -> Bool {
        keyCode == other.keyCode && carbonModifiers == other.carbonModifiers
    }

    /// Parse the dictate/translate pair; refuses a pair that would be one hot key.
    public static func parsePair(dictate: String, translate: String) throws(ChordError) -> (dictate: Chord, translate: Chord) {
        let d = try parse(dictate), t = try parse(translate)
        if d.sameHotKey(as: t) {
            throw ChordError("the dictate and translate shortcuts are the same key on a Mac (\(d.display) and \(t.display)) — pick two different shortcuts")
        }
        return (d, t)
    }

    /// Linux storage spelling (`format_chord`): "Ctrl+Alt+D".
    public var storage: String { spelling.joined(separator: "+") }

    /// Apple glyphs in ⌃⌥⇧⌘ order: "⌃⌥D".
    public var display: String {
        let glyph: [Mod: String] = [.ctrl: "⌃", .alt: "⌥", .shift: "⇧", .meta: "⌘"]
        return mods.map { glyph[$0]! }.joined() + Self.keyGlyph(key)
    }

    static func keyGlyph(_ key: String) -> String {
        let glyphs = ["Space": "Space", "Enter": "↩", "Tab": "⇥", "Escape": "⎋", "Backspace": "⌫", "Delete": "⌦",
                      "Left": "←", "Right": "→", "Up": "↑", "Down": "↓", "PageUp": "⇞", "PageDown": "⇟",
                      "Home": "↖", "End": "↘"]
        return glyphs[key] ?? key
    }

    /// Carbon modifier mask (cmdKey 0x100, shiftKey 0x200, optionKey 0x800, controlKey 0x1000).
    public var carbonModifiers: UInt32 {
        mods.reduce(0) { m, mod in
            switch mod {
            case .meta: return m | 0x0100
            case .shift: return m | 0x0200
            case .alt: return m | 0x0800
            case .ctrl: return m | 0x1000
            }
        }
    }

    public var keyCode: UInt32 { KeyCodes.code(for: key)! }
}

/// ANSI virtual key codes (HIToolbox/Events.h kVK_*), US layout positions.
public enum KeyCodes {
    public static let table: [String: UInt32] = [
        "A": 0x00, "S": 0x01, "D": 0x02, "F": 0x03, "H": 0x04, "G": 0x05, "Z": 0x06, "X": 0x07, "C": 0x08,
        "V": 0x09, "B": 0x0B, "Q": 0x0C, "W": 0x0D, "E": 0x0E, "R": 0x0F, "Y": 0x10, "T": 0x11, "1": 0x12,
        "2": 0x13, "3": 0x14, "4": 0x15, "6": 0x16, "5": 0x17, "=": 0x18, "9": 0x19, "7": 0x1A, "-": 0x1B,
        "8": 0x1C, "0": 0x1D, "]": 0x1E, "O": 0x1F, "U": 0x20, "[": 0x21, "I": 0x22, "P": 0x23, "L": 0x25,
        "J": 0x26, "'": 0x27, "K": 0x28, ";": 0x29, "\\": 0x2A, ",": 0x2B, "/": 0x2C, "N": 0x2D, "M": 0x2E,
        ".": 0x2F, "`": 0x32,
        "Enter": 0x24, "Tab": 0x30, "Space": 0x31, "Backspace": 0x33, "Escape": 0x35, "CapsLock": 0x39,
        "Delete": 0x75, "Home": 0x73, "End": 0x77, "PageUp": 0x74, "PageDown": 0x79, "Insert": 0x72,
        "Left": 0x7B, "Right": 0x7C, "Down": 0x7D, "Up": 0x7E,
        "F1": 0x7A, "F2": 0x78, "F3": 0x63, "F4": 0x76, "F5": 0x60, "F6": 0x61, "F7": 0x62, "F8": 0x64,
        "F9": 0x65, "F10": 0x6D, "F11": 0x67, "F12": 0x6F, "F13": 0x69, "F14": 0x6B, "F15": 0x71,
        "F16": 0x6A, "F17": 0x40, "F18": 0x4F, "F19": 0x50, "F20": 0x5A,
        // Print/Pause/ScrollLock map to F13/F14/F15 on Apple keyboards.
        "Print": 0x69, "ScrollLock": 0x6B, "Pause": 0x71,
    ]
    public static func code(for key: String) -> UInt32? { table[key] }
}
