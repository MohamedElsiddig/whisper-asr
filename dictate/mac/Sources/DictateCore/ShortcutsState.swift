// Whisper Dictate (macOS) — ~/.local/state/whisper-asr/shortcuts.json, written by the installer only
// (`{mode, requested, chords: {dictate, translate}, hold_available, written_at}`); dictate_core.py
// `read_shortcuts_state`. Absent, unreadable or half-written means toggle with the default chords.
import Foundation

public struct ShortcutsState: Equatable, Sendable {
    public var mode: ShortcutMode = .toggle
    public var requested: ShortcutMode = .toggle
    public var chords: [String: String] = [:]
    public var holdAvailable = false
    public var writtenAt = 0.0

    public init() {}

    /// The chord for `name`, falling back to the Mac default when missing or not valid on macOS.
    public func chord(_ name: TakeMode) -> Chord {
        let fallback = name == .translate ? Chord.defaultTranslate : Chord.defaultDictate
        if let text = chords[name.rawValue], let c = try? Chord.parse(text) { return c }
        return try! Chord.parse(fallback)
    }

    /// The two chords to register. Translate falls back to its default when it would be the same hot key as
    /// dictate, and is nil when even the default clashes (dictate itself was set to ⌃⌥T): never two
    /// registrations of one key.
    public func resolved() -> (dictate: Chord, translate: Chord?) {
        let d = chord(.dictate)
        let t = chord(.translate)
        if !t.sameHotKey(as: d) { return (d, t) }
        let fallback = try! Chord.parse(Chord.defaultTranslate)
        return (d, fallback.sameHotKey(as: d) ? nil : fallback)
    }

    public static func load(path: String = DictatePaths.shortcuts) -> ShortcutsState {
        guard let data = FileManager.default.contents(atPath: path) else { return ShortcutsState() }
        return parse(data)
    }

    /// What a re-read found. The app keeps its current shortcuts on `.invalid` (a file being rewritten by hand
    /// or a bad edit must not drop a working chord); `.missing` means the defaults, as at start.
    public enum Read: Equatable, Sendable {
        case missing
        case invalid(String)
        case state(ShortcutsState)
    }

    public static func read(path: String = DictatePaths.shortcuts) -> Read {
        guard FileManager.default.fileExists(atPath: path) else { return .missing }
        guard let data = FileManager.default.contents(atPath: path) else { return .invalid("cannot read \(path)") }
        guard (try? JSONSerialization.jsonObject(with: data)) is [String: Any] else {
            return .invalid("\(path) is not a JSON object")
        }
        return .state(parse(data))
    }

    public static func parse(_ data: Data) -> ShortcutsState {
        var s = ShortcutsState()
        guard let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return s }
        if let m = ShortcutMode(rawValue: ((json["mode"] as? String) ?? "").lowercased()) { s.mode = m }
        s.requested = ShortcutMode(rawValue: ((json["requested"] as? String) ?? "").lowercased()) ?? s.mode
        if let chords = json["chords"] as? [String: Any] {
            for (k, v) in chords {
                if let t = v as? String, !ShellConf.trimPython(t).isEmpty { s.chords[k] = t }
            }
        }
        s.holdAvailable = truthy(json["hold_available"])
        if let n = json["written_at"] as? NSNumber { s.writtenAt = n.doubleValue }
        else if let t = json["written_at"] as? String, let d = Double(t) { s.writtenAt = d }
        return s
    }

    /// Python `bool(x)` on a JSON value.
    static func truthy(_ v: Any?) -> Bool {
        switch v {
        case let b as Bool: return b
        case let n as NSNumber: return n.doubleValue != 0
        case let s as String: return !s.isEmpty
        case let a as [Any]: return !a.isEmpty
        case let d as [String: Any]: return !d.isEmpty
        default: return false
        }
    }
}
