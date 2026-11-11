// Whisper Dictate (macOS) — Settings → Shortcuts and the menu's Shortcut Mode write shortcuts.json themselves
// (owner, 29 Oct, option A: the Mac app is a writer, same shape, 0600, atomic) and apply it at once through the
// session; a chord macOS would not register (another app holds it) is rolled back with a message. Headless: the
// session's hot-key backend is injectable, so the tests run it with fakes.
import DictateCore
import DictateDevices
import Foundation

@MainActor public final class ShortcutWriter {
    public let session: DeviceSession
    private let log: (String) -> Void

    public init(session: DeviceSession, log: @escaping (String) -> Void = { _ in }) {
        self.session = session
        self.log = log
    }

    /// Owner, 30 Oct (#59 fix round): a single key is used as Hold to talk. The row's one-line note when choosing
    /// one switched the mode.
    public static let holdNote = "Single keys work best as Hold to talk — mode changed."
    /// The note of the last `set` (nil = none): which row shows it.
    public private(set) var note: (name: TakeMode, text: String)? = nil

    /// The mode a shortcut choice brings (nil = unchanged): the FIRST single key (neither action had one) while the
    /// mode is Press to start and stop switches to Hold to talk. Afterwards the owner's own mode choice stands.
    public static func modeAfterChoosing(_ s: Shortcut, current: ShortcutsState) -> ShortcutMode? {
        guard s.single != nil, current.mode == .toggle else { return nil }
        let r = current.resolvedShortcuts()
        guard r.dictate.single == nil, r.translate?.single == nil, r.edit?.single == nil, r.assistant?.single == nil else { return nil }
        return .hold
    }

    /// Save one shortcut (a chord, or a #59 single key) and register it now. Returns the message to show under the
    /// field, nil when it works. A single key that can't be heard yet (Input Monitoring) is kept: the permission rows
    /// say what is missing, it is not a refused shortcut.
    public func set(_ name: TakeMode, _ storage: String) -> String? {
        note = nil
        let current = session.hotkeys.shortcuts
        switch ShortcutCapture.checkShortcut(storage, for: name, others: current.others(name)) {
        case let .refused(why):
            return why
        case let .accepted(shortcut):
            let before = current.shortcut(name)
            if shortcut.storage == before.storage && (registered(name) || shortcut.single != nil) { return nil }
            var next = current.with(name, chord: shortcut.storage)
            let mode = Self.modeAfterChoosing(shortcut, current: current)
            if let mode { next = next.with(mode: mode) }
            guard write(next) else { return "Couldn't save the shortcut — see dictate.log." }
            if mode != nil {
                note = (name, Self.holdNote)
                log("settings: \(shortcut.display) is a single key — shortcut mode switched to hold")
            }
            if shortcut.single == nil,
               let s = session.hotkeys.statuses.first(where: { $0.name == name.rawValue }),
               let why = ShortcutCapture.registrationMessage(registered: s.registered, status: s.status, display: s.display) {
                log("settings: \(name.rawValue) shortcut \(shortcut.display) not registered — keeping \(before.display)")
                _ = write(current)
                return why
            }
            log("settings: \(name.rawValue) shortcut is now \(shortcut.display)")
            return nil
        }
    }

    /// ⌃⌥D / ⌃⌥T / ⌃⌥E / ⌃⌥A, keeping the mode.
    public func reset() {
        var s = ShortcutsState().with(mode: session.hotkeys.shortcuts.mode)
        s.chords = ["dictate": Chord.defaultDictate, "translate": Chord.defaultTranslate, "edit": Chord.defaultEdit,
                    "assistant": Chord.defaultAssistant]
        _ = write(s)
    }

    public func setMode(_ m: ShortcutMode) {
        guard session.hotkeys.shortcuts.mode != m else { return }
        log("settings: shortcut mode \(m.rawValue)")
        _ = write(session.hotkeys.shortcuts.with(mode: m))
    }

    /// A shortcut field is listening: release the hot keys so the chord reaches the field (never mid-take; a take
    /// that starts while paused is impossible — the keys are not registered). `false` registers them again.
    public private(set) var paused = false
    public func pause(_ on: Bool) {
        if on {
            guard !paused, !session.take.phase.isLive else { return }
            paused = true
            session.hotkeys.unregisterAll()
        } else if paused {
            paused = false
            session.hotkeys.apply(ShortcutsState.load(path: session.paths.shortcuts))
        }
    }

    private func registered(_ name: TakeMode) -> Bool {
        session.hotkeys.statuses.first(where: { $0.name == name.rawValue })?.registered ?? false
    }

    /// shortcuts.json (0600, atomic), then applied at once (the watcher sees the same file a second later and finds
    /// nothing to change). A write while paused ends the pause: the session's reload registers both chords now.
    private func write(_ s: ShortcutsState) -> Bool {
        do {
            try s.save(path: session.paths.shortcuts)
        } catch {
            log("settings: cannot write shortcuts.json: \(error.description)")
            return false
        }
        if paused { paused = false }
        session.reload(session.paths.shortcuts)
        return true
    }
}
