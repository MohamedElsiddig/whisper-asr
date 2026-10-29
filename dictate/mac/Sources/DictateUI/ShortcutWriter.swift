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

    /// Save one chord and register it now. Returns the message to show under the field, nil when it works.
    public func set(_ name: TakeMode, _ storage: String) -> String? {
        let current = session.hotkeys.shortcuts
        let resolved = current.resolved()
        let other = name == .dictate ? resolved.translate : resolved.dictate
        switch ShortcutCapture.check(storage, for: name, other: other) {
        case let .refused(why):
            return why
        case let .accepted(chord):
            let before = current.chord(name)
            if chord.storage == before.storage && registered(name) { return nil }
            guard write(current.with(name, chord: chord.storage)) else { return "Couldn't save the shortcut — see dictate.log." }
            if let s = session.hotkeys.statuses.first(where: { $0.name == name.rawValue }),
               let why = ShortcutCapture.registrationMessage(registered: s.registered, status: s.status, display: s.display) {
                log("settings: \(name.rawValue) shortcut \(chord.display) not registered — keeping \(before.display)")
                _ = write(current)
                return why
            }
            log("settings: \(name.rawValue) shortcut is now \(chord.display)")
            return nil
        }
    }

    /// ⌃⌥D / ⌃⌥T, keeping the mode.
    public func reset() {
        var s = ShortcutsState().with(mode: session.hotkeys.shortcuts.mode)
        s.chords = ["dictate": Chord.defaultDictate, "translate": Chord.defaultTranslate]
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
