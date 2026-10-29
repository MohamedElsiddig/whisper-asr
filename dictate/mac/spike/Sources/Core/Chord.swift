// Whisper Dictate (macOS spike) — shortcut grammar. Same spelling as Linux (`Meta+Ctrl+Alt+Shift+Key`,
// solo F1–F24/Print/Pause/ScrollLock), Meta = ⌘ and Alt = ⌥ on the Mac. Darwin-only rule: chords whose
// modifiers are only ⌥ or ⌥⇧ are refused (macOS 15+ RegisterEventHotKey silently ignores them).
import Foundation

struct Chord: Equatable {
    enum Mod: String, CaseIterable { case ctrl = "Ctrl", alt = "Alt", shift = "Shift", meta = "Meta" }
    let mods: [Mod]          // in Apple display order ⌃⌥⇧⌘
    let key: String          // canonical Linux spelling: "D", "F8", "Space", "Escape", …

    static let modifierWords: [String: Mod] = ["meta": .meta, "super": .meta, "win": .meta, "ctrl": .ctrl,
                                              "control": .ctrl, "alt": .alt, "shift": .shift]
    static let namedKeys: [String: String] = [
        "space": "Space", "tab": "Tab", "escape": "Escape", "esc": "Escape", "enter": "Enter", "return": "Enter",
        "backspace": "Backspace", "delete": "Delete", "insert": "Insert", "home": "Home", "end": "End",
        "pageup": "PageUp", "pagedown": "PageDown", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
        "print": "Print", "pause": "Pause", "scrolllock": "ScrollLock", "menu": "Menu", "capslock": "CapsLock"]
    static let soloKeys: Set<String> = ["Print", "Pause", "ScrollLock"]

    static func isFunctionKey(_ k: String) -> Bool {
        guard k.count >= 2, k.first == "F" || k.first == "f", let n = Int(k.dropFirst()) else { return false }
        return (1...24).contains(n) && !k.dropFirst().hasPrefix("0")
    }

    static func parse(_ text: String) throws -> Chord {
        let trimmed = text.trimmingCharacters(in: .whitespaces)
        guard !trimmed.isEmpty else { throw ConfigError(description: "a shortcut needs a key") }
        let parts = trimmed.components(separatedBy: "+").map { $0.trimmingCharacters(in: .whitespaces) }
        guard !parts.contains(where: \.isEmpty) else { throw ConfigError(description: "not a shortcut: \(text)") }
        var mods = Set<Mod>()
        var key: String? = nil
        for part in parts {
            let low = part.lowercased()
            if let m = modifierWords[low] { mods.insert(m); continue }
            guard key == nil else { throw ConfigError(description: "not a shortcut: \(text) (one key only)") }
            if part.count == 1, let c = part.first, c.isASCII, !c.isWhitespace {
                key = c.isLetter ? part.uppercased() : part
            } else if let named = namedKeys[low] {
                key = named
            } else if isFunctionKey(part) {
                key = part.uppercased()
            } else {
                throw ConfigError(description: "not a shortcut: \(text) (unknown modifier or key \(part))")
            }
        }
        guard let k = key else { throw ConfigError(description: "not a shortcut: \(text) (needs a key)") }
        if mods.isEmpty {
            guard isFunctionKey(k) || soloKeys.contains(k) else {
                throw ConfigError(description: "not a shortcut: \(text) (a letter, digit, Space, Enter or Tab needs ⌘, ⌃, ⌥ or ⇧; only F1–F24, Print, Pause and ScrollLock work alone)")
            }
        }
        if mods == [.alt] || mods == [.alt, .shift] {
            throw ConfigError(description: "not a shortcut on macOS: \(text) (⌥ or ⌥⇧ alone is refused by macOS 15+; add ⌃ or ⌘)")
        }
        guard KeyCodes.code(for: k) != nil else {
            throw ConfigError(description: "not a shortcut on macOS: \(text) (no Mac key for \(k))")
        }
        return Chord(mods: Mod.allCases.filter { mods.contains($0) }, key: k)
    }

    /// `⌃⌥D` — Apple glyph order.
    var display: String {
        let glyph: [Mod: String] = [.ctrl: "⌃", .alt: "⌥", .shift: "⇧", .meta: "⌘"]
        return mods.map { glyph[$0]! }.joined() + key
    }

    /// Linux storage spelling: `Ctrl+Alt+D`.
    var storage: String { (mods.map(\.rawValue) + [key]).joined(separator: "+") }

    /// Carbon modifier mask (cmdKey 0x100, shiftKey 0x200, optionKey 0x800, controlKey 0x1000).
    var carbonModifiers: UInt32 {
        var m: UInt32 = 0
        for mod in mods {
            switch mod {
            case .meta: m |= 0x0100
            case .shift: m |= 0x0200
            case .alt: m |= 0x0800
            case .ctrl: m |= 0x1000
            }
        }
        return m
    }

    var keyCode: UInt32 { KeyCodes.code(for: key)! }
}

/// ANSI virtual key codes (HIToolbox/Events.h kVK_*), US layout positions.
enum KeyCodes {
    static let table: [String: UInt32] = [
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
    static func code(for key: String) -> UInt32? { table[key] }
}
