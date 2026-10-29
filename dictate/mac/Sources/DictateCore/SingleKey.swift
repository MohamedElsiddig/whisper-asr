// Whisper Dictate (macOS) — #59 single-key shortcuts (approved 29 Oct, variant A): Right ⌘, Fn / 🌐 or Right ⌥ on
// its own starts a take. Stored in shortcuts.json next to the chords (`chords.dictate = "RightMeta"`, `"RightAlt"`,
// `"Fn"`; shared vectors dictate/testdata/single-keys.json — Linux mirrors RightMeta/RightAlt and refuses Fn). A lone
// modifier is not a Carbon hot key: DictateDevices hears it through a listen-only event tap and feeds
// `LoneKeyDetector`, the pure rule set below (held alone · tapped alone · never inside a combo).
import Foundation

public enum SingleKey: String, CaseIterable, Equatable, Sendable {
    case rightMeta = "RightMeta"
    case fn = "Fn"
    case rightAlt = "RightAlt"

    /// The storage spelling (case-insensitive on read, trimmed).
    public init?(storage: String) {
        let t = ShellConf.trimPython(storage).lowercased()
        guard let k = Self.allCases.first(where: { $0.rawValue.lowercased() == t }) else { return nil }
        self = k
    }

    public var storage: String { rawValue }

    /// The field, header chip and menu key column: `Right ⌘`, `Fn 🌐`, `Right ⌥`.
    public var display: String {
        switch self {
        case .rightMeta: return "Right ⌘"
        case .fn: return "Fn 🌐"
        case .rightAlt: return "Right ⌥"
        }
    }

    /// The ▾ menu's item title (`Right Command` + the glyph in the key column).
    public var menuTitle: String {
        switch self {
        case .rightMeta: return "Right Command"
        case .fn: return "Fn / Globe"
        case .rightAlt: return "Right Option"
        }
    }

    public var glyph: String {
        switch self {
        case .rightMeta: return "⌘"
        case .fn: return "🌐"
        case .rightAlt: return "⌥"
        }
    }

    /// VoiceOver names (spec: "Right Command", "Function (Globe)", "Right Option").
    public var voiceOver: String {
        switch self {
        case .rightMeta: return "Right Command"
        case .fn: return "Function (Globe)"
        case .rightAlt: return "Right Option"
        }
    }

    /// 59b: what still works because the key only counts on its own.
    public var comboExample: String {
        switch self {
        case .rightMeta: return "Right ⌘ + C still copies"
        case .fn: return "Fn + ↑ still pages up"
        case .rightAlt: return "Right ⌥ + E still types an accent"
        }
    }

    /// kVK_RightCommand 0x36, kVK_Function 0x3F, kVK_RightOption 0x3D.
    public var keyCode: UInt16 {
        switch self {
        case .rightMeta: return 0x36
        case .fn: return 0x3F
        case .rightAlt: return 0x3D
        }
    }
}

/// One action's shortcut: a Carbon chord (⌃⌥D) or a single key (Right ⌘).
public enum Shortcut: Equatable, Sendable {
    case chord(Chord)
    case single(SingleKey)

    /// shortcuts.json spelling: `Ctrl+Alt+D` / `RightMeta`.
    public var storage: String {
        switch self {
        case let .chord(c): return c.storage
        case let .single(k): return k.storage
        }
    }

    public var display: String {
        switch self {
        case let .chord(c): return c.display
        case let .single(k): return k.display
        }
    }

    public var chord: Chord? { if case let .chord(c) = self { return c }; return nil }
    public var single: SingleKey? { if case let .single(k) = self { return k }; return nil }

    /// Two shortcuts that would fire on the same key press.
    public func clashes(with other: Shortcut) -> Bool {
        switch (self, other) {
        case let (.chord(a), .chord(b)): return a.sameHotKey(as: b)
        case let (.single(a), .single(b)): return a == b
        default: return false
        }
    }
}

// MARK: the lone-key rules

/// What the listen-only tap saw, reduced to what the rules need (CGEvent types; `flags` = CGEventFlags raw value,
/// device-dependent bits included so right and left can be told apart).
public enum LoneKeyEvent: Equatable, Sendable {
    case flagsChanged(keyCode: UInt16, flags: UInt64)
    case keyDown(keyCode: UInt16, isRepeat: Bool)
    case mouseDown
    /// The tap was switched off by macOS (timeout / user input) and back on: whatever was held is unknown.
    case reset
}

/// CGEventFlags bits (IOKit NX_* masks) used by the detector.
public enum ModifierBits {
    public static let shift: UInt64 = 0x0002_0000
    public static let control: UInt64 = 0x0004_0000
    public static let option: UInt64 = 0x0008_0000
    public static let command: UInt64 = 0x0010_0000
    public static let secondaryFn: UInt64 = 0x0080_0000
    /// Device-dependent: NX_DEVICELCMDKEYMASK, NX_DEVICERCMDKEYMASK, NX_DEVICELALTKEYMASK, NX_DEVICERALTKEYMASK.
    public static let leftCommand: UInt64 = 0x08
    public static let rightCommand: UInt64 = 0x10
    public static let leftOption: UInt64 = 0x20
    public static let rightOption: UInt64 = 0x40
    static let generic: UInt64 = shift | control | option | command | secondaryFn
}

/// The pure rule set (spec #59 "Behaviour"): the key goes down with nothing else held → `pressedAlone`; anything
/// else (a key, a click, another modifier) while it is down → `spoiled` once; the key comes up unspoiled →
/// `releasedAlone(heldFor:)`. The listener maps these to the Shortcut mode (Hold: start · drop · stop; Press: a tap
/// is a release under `tapWindow`). A second "down" for a key already down (a repeat) is ignored.
public struct LoneKeyDetector: Equatable, Sendable {
    public enum Output: Equatable, Sendable {
        case none
        case pressedAlone
        case spoiled
        case releasedAlone(heldFor: Double)
    }

    /// Hold to talk: released alone sooner than this is too short (nothing is sent).
    public static let holdMinimum = 0.25
    /// Press to start and stop: down → up within this, alone, is a tap.
    public static let tapWindow = 0.5

    public let key: SingleKey
    /// The key is physically down (as last reported).
    public private(set) var down = false
    /// It went down alone and nothing else has happened since.
    public private(set) var clean = false
    private var downAt = 0.0

    public init(key: SingleKey) { self.key = key }

    /// Is the key down in these flags?
    public func isDown(_ flags: UInt64) -> Bool {
        switch key {
        case .rightMeta:
            return Self.side(flags, right: ModifierBits.rightCommand, left: ModifierBits.leftCommand, generic: ModifierBits.command)
        case .rightAlt:
            return Self.side(flags, right: ModifierBits.rightOption, left: ModifierBits.leftOption, generic: ModifierBits.option)
        case .fn:
            return flags & ModifierBits.secondaryFn != 0
        }
    }

    /// The device bits tell right from left whenever the keyboard reports them (Apple keyboards do). Fix round S6:
    /// a keyboard that sends no device bits at all is read by the generic bit — only for this key's OWN event (the
    /// key code already says it is the right-hand key), so the left/right rules are unchanged wherever bits exist.
    static func side(_ flags: UInt64, right: UInt64, left: UInt64, generic: UInt64) -> Bool {
        if flags & (right | left) != 0 { return flags & right != 0 }
        return flags & generic != 0
    }

    /// After a `.reset` (the tap was switched off, the Mac slept, the screen locked): take the key's state from the
    /// current modifier flags (`CGEventSource.flagsState`), never as a clean press — a key still held then is not
    /// a start, and its release is not a stop or a tap.
    public mutating func seed(_ flags: UInt64) {
        down = isDown(flags)
        clean = false
    }

    /// Any modifier other than this key held in `flags`.
    public func othersHeld(_ flags: UInt64) -> Bool {
        switch key {
        case .rightMeta:
            return flags & (ModifierBits.generic & ~ModifierBits.command) != 0 || flags & ModifierBits.leftCommand != 0
        case .rightAlt:
            return flags & (ModifierBits.generic & ~ModifierBits.option) != 0 || flags & ModifierBits.leftOption != 0
        case .fn:
            return flags & (ModifierBits.generic & ~ModifierBits.secondaryFn) != 0
        }
    }

    public mutating func handle(_ e: LoneKeyEvent, at now: Double) -> Output {
        switch e {
        case .reset:
            down = false
            clean = false
            return .none
        case let .flagsChanged(code, flags):
            if code == key.keyCode {
                let isDown = isDown(flags)
                if isDown == down { return .none }                       // a repeat / duplicate report
                down = isDown
                if isDown {
                    downAt = now
                    clean = !othersHeld(flags)
                    return clean ? .pressedAlone : .none
                }
                defer { clean = false }
                return clean ? .releasedAlone(heldFor: max(0, now - downAt)) : .none
            }
            // Another modifier went down or up while the key is held: a combo.
            return spoil()
        case .keyDown:
            return spoil()
        case .mouseDown:
            return spoil()
        }
    }

    private mutating func spoil() -> Output {
        guard down, clean else { return .none }
        clean = false
        return .spoiled
    }
}

// MARK: Fn / 🌐 (59c)

/// macOS System Settings → Keyboard → "Press 🌐 key to" (`com.apple.HIToolbox AppleFnUsageType`).
public enum FnUsage: Equatable, Sendable {
    case doNothing          // 0
    case changeInputSource  // 1
    case emoji              // 2
    case dictation          // 3
    /// The key is absent or holds a value this app doesn't know: macOS's own default applies.
    case unknown

    public init(_ value: Int?) {
        switch value {
        case 0: self = .doNothing
        case 1: self = .changeInputSource
        case 2: self = .emoji
        case 3: self = .dictation
        default: self = .unknown
        }
    }

    public var isDoNothing: Bool { self == .doNothing }

    /// The amber row's title (59c), nil when Fn is safe.
    public var warning: String? {
        switch self {
        case .doNothing: return nil
        case .changeInputSource: return "macOS changes the input source on 🌐"
        case .emoji: return "macOS opens Emoji & Symbols on 🌐"
        case .dictation: return "macOS starts its own Dictation on 🌐"
        case .unknown: return "macOS may act on 🌐 itself"
        }
    }

    public static let warningDetail = "Set “Press 🌐 key to” to Do Nothing, or both will happen."
    public static let okLine = "macOS 🌐 key is set to Do Nothing · works on Apple keyboards"
}

extension SingleKey {
    /// 59e: `Right ⌘ is already the Dictate key — pick another.`
    public static func conflictMessage(_ k: SingleKey, takenBy: TakeMode) -> String {
        "\(k.display) is already the \(takenBy == .dictate ? "Dictate" : "Translate") key — pick another."
    }
}
