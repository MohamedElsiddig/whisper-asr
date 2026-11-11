// Whisper Dictate (macOS) — ~/.local/state/whisper-asr/shortcuts.json
// (`{mode, requested, chords: {dictate, translate, edit?, assistant?}, hold_available, written_at}`; P8.1 item 3 adds the
// optional `edit`, absent = ⌃⌥E; item 4 the optional `assistant`, absent = ⌃⌥A); dictate_core.py
// `read_shortcuts_state`. Absent, unreadable or half-written means toggle with the default chords.
// Writers (owner, 29 Oct, option A): the installer AND, on the Mac, the app itself — Settings → Shortcuts and the
// menu's Shortcut Mode `save` the same shape (0600, atomic; `hold_available` is always true on the Mac: Carbon
// reports the release) and the watcher applies it. The Mac app owns its hot keys, so the installer's status reports
// `chords_owned: "app"` there; that field is the installer's, never written into this file. G2-S1's installer must
// merge into an existing file (keep the app's chords and mode), not replace it.
import Foundation

public struct ShortcutsState: Equatable, Sendable {
    public var mode: ShortcutMode = .toggle
    public var requested: ShortcutMode = .toggle
    public var chords: [String: String] = [:]
    public var holdAvailable = false
    public var writtenAt = 0.0
    /// Top-level keys this app does not know (another writer's), kept on save (review S6: merge, not replace).
    public var extra: [String: JSONValue] = [:]

    public init() {}

    /// The chord for `name`, falling back to the Mac default when missing, not valid on macOS, or refused as a
    /// hot key (`Chord.hotKeyRefusal`: ⌘V, ⇧D … from a hand edit or another writer).
    public func chord(_ name: TakeMode) -> Chord {
        if let text = chords[name.rawValue], let c = try? Chord.parse(text), c.hotKeyRefusal == nil { return c }
        return try! Chord.parse(name.defaultChord)
    }

    /// A chord in the file that is valid but refused as a hot key (and replaced by the default), with why.
    public func refusal(_ name: TakeMode) -> (chord: String, why: String)? {
        guard let text = chords[name.rawValue], let c = try? Chord.parse(text), let why = c.hotKeyRefusal else { return nil }
        return (text, why)
    }

    /// The chords to register. Translate falls back to its default when it would be the same hot key as
    /// dictate, and is nil when even the default clashes (dictate itself was set to ⌃⌥T): never two
    /// registrations of one key. P8.1 item 3: edit follows the same rule against both (its default ⌃⌥E, else nil).
    public func resolved() -> (dictate: Chord, translate: Chord?, edit: Chord?, assistant: Chord?) {
        let d = chord(.dictate)
        var t: Chord? = chord(.translate)
        if t!.sameHotKey(as: d) {
            let fallback = try! Chord.parse(Chord.defaultTranslate)
            t = fallback.sameHotKey(as: d) ? nil : fallback
        }
        let taken = [d] + (t.map { [$0] } ?? [])
        var e: Chord? = chord(.edit)
        if taken.contains(where: { e!.sameHotKey(as: $0) }) {
            let fallback = try! Chord.parse(Chord.defaultEdit)
            e = taken.contains(where: { fallback.sameHotKey(as: $0) }) ? nil : fallback
        }
        // P8.1 item 4: the assistant follows the same rule against the other three (its default ⌃⌥A, else nil).
        let taken3 = taken + (e.map { [$0] } ?? [])
        var a: Chord? = chord(.assistant)
        if taken3.contains(where: { a!.sameHotKey(as: $0) }) {
            let fallback = try! Chord.parse(Chord.defaultAssistant)
            a = taken3.contains(where: { fallback.sameHotKey(as: $0) }) ? nil : fallback
        }
        return (d, t, e, a)
    }

    /// #59: the action's shortcut — a single key (`RightMeta`, `Fn`, `RightAlt`) or the chord `chord(_:)` reads.
    public func shortcut(_ name: TakeMode) -> Shortcut {
        if let text = chords[name.rawValue], let k = SingleKey(storage: text) { return .single(k) }
        return .chord(chord(name))
    }

    /// The shortcuts to listen for (#59). A translate shortcut that is the Dictate key (a hand edit — Settings
    /// refuses it) falls back to ⌃⌥T (59e), and is nil when even that clashes. P8.1 item 3: the edit shortcut that
    /// clashes with either falls back to ⌃⌥E, and is nil when even that clashes.
    public func resolvedShortcuts() -> (dictate: Shortcut, translate: Shortcut?, edit: Shortcut?, assistant: Shortcut?) {
        let d = shortcut(.dictate)
        var t: Shortcut? = shortcut(.translate)
        if t!.clashes(with: d) {
            let fallback = Shortcut.chord(try! Chord.parse(Chord.defaultTranslate))
            t = fallback.clashes(with: d) ? nil : fallback
        }
        let taken = [d] + (t.map { [$0] } ?? [])
        var e: Shortcut? = shortcut(.edit)
        if taken.contains(where: { e!.clashes(with: $0) }) {
            let fallback = Shortcut.chord(try! Chord.parse(Chord.defaultEdit))
            e = taken.contains(where: { fallback.clashes(with: $0) }) ? nil : fallback
        }
        // P8.1 item 4: the assistant shortcut that clashes with any of the three falls back to ⌃⌥A, nil when even
        // that is taken.
        let taken3 = taken + (e.map { [$0] } ?? [])
        var a: Shortcut? = shortcut(.assistant)
        if taken3.contains(where: { a!.clashes(with: $0) }) {
            let fallback = Shortcut.chord(try! Chord.parse(Chord.defaultAssistant))
            a = taken3.contains(where: { fallback.clashes(with: $0) }) ? nil : fallback
        }
        return (d, t, e, a)
    }

    /// One action's resolved shortcut (nil = not registered: it clashes with another action).
    public func resolvedShortcut(_ name: TakeMode) -> Shortcut? {
        let r = resolvedShortcuts()
        switch name {
        case .dictate: return r.dictate
        case .translate: return r.translate
        case .edit: return r.edit
        case .assistant: return r.assistant
        }
    }

    /// The other actions' resolved shortcuts (the clash checks of Settings' recorder and the ▾ menu).
    public func others(_ name: TakeMode) -> [TakeMode: Shortcut] {
        var out: [TakeMode: Shortcut] = [:]
        for m in TakeMode.allCases where m != name { if let s = resolvedShortcut(m) { out[m] = s } }
        return out
    }

    /// 59e: the translate entry is the Dictate single key (refused; ⌃⌥T is used): the row's red line.
    public var translateSingleConflict: String? {
        guard case let .single(d) = shortcut(.dictate), case let .single(t) = shortcut(.translate), d == t else { return nil }
        return SingleKey.conflictMessage(t, takenBy: .dictate)
    }

    /// P8.1 item 3: the edit entry is the Dictate or Translate single key (refused; ⌃⌥E is used): the row's red line.
    public var editSingleConflict: String? {
        guard case let .single(e) = shortcut(.edit) else { return nil }
        if case let .single(d) = shortcut(.dictate), d == e { return SingleKey.conflictMessage(e, takenBy: .dictate) }
        if case let .single(t) = shortcut(.translate), t == e { return SingleKey.conflictMessage(e, takenBy: .translate) }
        return nil
    }

    /// P8.1 item 4: the assistant entry is another action's single key (refused; ⌃⌥A is used): the row's red line.
    public var assistantSingleConflict: String? {
        guard case let .single(a) = shortcut(.assistant) else { return nil }
        for m in [TakeMode.dictate, .translate, .edit] {
            if case let .single(k) = shortcut(m), k == a { return SingleKey.conflictMessage(a, takenBy: m) }
        }
        return nil
    }

    /// True while any action is a single key. Diagnostics and tests only (HotKeyCenter decides the tap from
    /// `resolvedShortcuts()` itself).
    public var usesSingleKey: Bool {
        let r = resolvedShortcuts()
        return r.dictate.single != nil || r.translate?.single != nil || r.edit?.single != nil || r.assistant?.single != nil
    }

    /// The same state with one chord changed (storage spelling, e.g. "Ctrl+Alt+D").
    public func with(_ name: TakeMode, chord: String) -> ShortcutsState {
        var s = self
        s.chords[name.rawValue] = chord
        return s
    }

    /// The same state in another mode (`requested` follows: the Mac can always hold).
    public func with(mode: ShortcutMode) -> ShortcutsState {
        var s = self
        s.mode = mode
        s.requested = mode
        return s
    }

    /// The file's JSON: `{chords: {dictate, translate, edit}, hold_available, mode, requested, written_at}`. Both chords
    /// are always written, each as `shortcut(_:)` reads it (a single key as `RightMeta` / `Fn` / `RightAlt`, #59): a missing, invalid or refused chord is written as that
    /// action's default. A translate chord that is the same key as dictate is written as stored (not `resolved()`):
    /// registration resolves the clash, and the owner's own choice is not rewritten behind their back. The app's
    /// writers (ShortcutWriter) never save such a pair — Settings refuses it.
    public func encode(now: Double = Date().timeIntervalSince1970) -> Data {
        var obj: [String: Any] = extra.mapValues(\.any)
        let ours: [String: Any] = [
            "mode": mode.rawValue, "requested": requested.rawValue,
            "chords": ["dictate": shortcut(.dictate).storage, "translate": shortcut(.translate).storage,
                       "edit": shortcut(.edit).storage, "assistant": shortcut(.assistant).storage],
            "hold_available": true, "written_at": now.rounded(),
        ]
        for (k, v) in ours { obj[k] = v }
        var d = (try? JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys])) ?? Data("{}".utf8)
        d.append(0x0A)
        return d
    }

    /// Write atomically (0600). The app's watcher picks it up within a second; callers may also apply it at once.
    /// Unknown top-level keys already in the file on disk are kept (another writer may add some).
    public func save(path: String = DictatePaths.shortcuts, now: Double = Date().timeIntervalSince1970) throws(FileError) {
        var merged = self
        if let data = FileManager.default.contents(atPath: path) {
            // Keys this app does not own: the file's current value wins over the copy read earlier (S-d).
            for (k, v) in Self.parse(data).extra { merged.extra[k] = v }
        }
        try AtomicFile.write(merged.encode(now: now), to: path)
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
        let known: Set<String> = ["mode", "requested", "chords", "hold_available", "written_at"]
        for (k, v) in json where !known.contains(k) { if let j = JSONValue(v) { s.extra[k] = j } }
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

/// A JSON value kept as-is (Sendable, Equatable) — for keys of shortcuts.json this app does not own.
public indirect enum JSONValue: Equatable, Sendable {
    case string(String), number(Double), bool(Bool), null, array([JSONValue]), object([String: JSONValue])

    init?(_ v: Any) {
        switch v {
        case let s as String: self = .string(s)
        case let n as NSNumber:
            self = CFGetTypeID(n) == CFBooleanGetTypeID() ? .bool(n.boolValue) : .number(n.doubleValue)
        case is NSNull: self = .null
        case let a as [Any]: self = .array(a.compactMap(JSONValue.init))
        case let d as [String: Any]: self = .object(d.compactMapValues(JSONValue.init))
        default: return nil
        }
    }

    var any: Any {
        switch self {
        case let .string(s): return s
        case let .number(n): return n
        case let .bool(b): return b
        case .null: return NSNull()
        case let .array(a): return a.map(\.any)
        case let .object(o): return o.mapValues(\.any)
        }
    }
}
