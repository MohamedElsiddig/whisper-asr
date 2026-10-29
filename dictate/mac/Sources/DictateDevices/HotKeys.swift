// Whisper Dictate (macOS) — global shortcuts (ported from the spike): Carbon RegisterEventHotKey with
// kEventHotKeyPressed AND kEventHotKeyReleased, so hold-to-talk works without Accessibility or Input Monitoring.
// The chords come from shortcuts.json (`ShortcutsState.resolved()`); each registration's OSStatus is kept so
// the menu / --status never claim a dead key works. Escape is registered only while a take is listening
// (esc = cancel, #55b) so it is never taken from other apps at rest. Needs a running NSApplication event loop.
import AppKit
import Carbon.HIToolbox
import DictateCore
import Foundation

/// The system side, injectable (tests never register a real hot key — that would take ⌃⌥D from the spike).
@MainActor public protocol HotKeyBackend: AnyObject {
    /// (id, pressed). Set before `install`.
    var onEvent: (@MainActor (UInt32, Bool) -> Void)? { get set }
    func install() -> Int32
    func register(id: UInt32, keyCode: UInt32, modifiers: UInt32) -> Int32
    func unregister(id: UInt32)
}

/// Carbon on the application event target.
@MainActor public final class CarbonHotKeys: HotKeyBackend {
    public var onEvent: (@MainActor (UInt32, Bool) -> Void)? = nil
    private var refs: [UInt32: EventHotKeyRef] = [:]
    private var handler: EventHandlerRef? = nil
    static let signature: OSType = 0x5744_6963   // 'WDic'

    public init() {}

    /// Release every hot key and the handler (its user pointer is this object). `isolated` (SE-0371): runs on
    /// the main actor, like every other access to `refs` / `handler`.
    isolated deinit {
        for ref in refs.values { UnregisterEventHotKey(ref) }
        if let handler { RemoveEventHandler(handler) }
    }

    public func install() -> Int32 {
        guard handler == nil else { return noErr }
        var specs = [EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyPressed)),
                     EventTypeSpec(eventClass: OSType(kEventClassKeyboard), eventKind: UInt32(kEventHotKeyReleased))]
        let me = Unmanaged.passUnretained(self).toOpaque()
        return InstallEventHandler(GetApplicationEventTarget(), { _, event, user in
            guard let event, let user else { return OSStatus(eventNotHandledErr) }
            var id = EventHotKeyID()
            let err = GetEventParameter(event, EventParamName(kEventParamDirectObject), EventParamType(typeEventHotKeyID),
                                        nil, MemoryLayout<EventHotKeyID>.size, nil, &id)
            guard err == noErr, id.signature == CarbonHotKeys.signature else { return OSStatus(eventNotHandledErr) }
            let pressed = GetEventKind(event) == UInt32(kEventHotKeyPressed)
            let hotKeyID = id.id
            // Carbon dispatches application-target events on the main thread.
            MainActor.assumeIsolated {
                Unmanaged<CarbonHotKeys>.fromOpaque(user).takeUnretainedValue().onEvent?(hotKeyID, pressed)
            }
            return noErr
        }, specs.count, &specs, me, &handler)
    }

    public func register(id: UInt32, keyCode: UInt32, modifiers: UInt32) -> Int32 {
        unregister(id: id)
        var ref: EventHotKeyRef? = nil
        let st = RegisterEventHotKey(keyCode, modifiers, EventHotKeyID(signature: Self.signature, id: id),
                                     GetApplicationEventTarget(), 0, &ref)
        if st == noErr, let ref { refs[id] = ref }
        return st
    }

    public func unregister(id: UInt32) {
        if let ref = refs.removeValue(forKey: id) { UnregisterEventHotKey(ref) }
    }
}

/// One shortcut's registration, for the menu, the log and `--status`.
public struct ChordStatus: Equatable, Sendable {
    public var name: String                // "dictate" | "translate"
    public var chord: String               // storage spelling "Ctrl+Alt+D", "" when not registered at all
    public var display: String             // "⌃⌥D"
    public var registered: Bool
    public var status: Int32               // OSStatus (0 = ok)
    public var message: String             // "" when registered

    public init(name: String, chord: String, display: String, registered: Bool, status: Int32, message: String) {
        self.name = name
        self.chord = chord
        self.display = display
        self.registered = registered
        self.status = status
        self.message = message
    }

    public var json: [String: Any] {
        ["name": name, "chord": chord, "display": display, "registered": registered, "status": Int(status), "message": message]
    }
}

@MainActor public final class HotKeyCenter {
    public static let dictateID: UInt32 = 1
    public static let translateID: UInt32 = 2
    public static let escapeID: UInt32 = 3
    /// Carbon's "already registered by someone else" (eventHotKeyExistsErr).
    public static let existsErr: Int32 = -9878

    public private(set) var statuses: [ChordStatus] = []
    public private(set) var shortcuts = ShortcutsState()
    public private(set) var escapeRegistered = false
    public var onStatusChange: (@MainActor ([ChordStatus]) -> Void)? = nil
    public private(set) weak var take: TakeCoordinator? = nil

    private let backend: any HotKeyBackend
    private let log: @Sendable (String) -> Void
    private var registered: (dictate: Chord?, translate: Chord?) = (nil, nil)
    private var installed = false
    private var observer: TakeObserverToken? = nil

    public init(backend: (any HotKeyBackend)? = nil, log: @escaping @Sendable (String) -> Void = { _ in }) {
        self.backend = backend ?? CarbonHotKeys()
        self.log = log
        self.backend.onEvent = { [weak self] id, pressed in self?.handle(id: id, pressed: pressed) }
    }

    /// The coordinator's repeat window: `max(1.0, NSEvent.keyRepeatDelay + 0.3)`, so the first auto-repeat of a
    /// slow key-repeat setting still counts as a repeat (core: TakeCoordinator.repeatWindow).
    public static func repeatWindow(keyRepeatDelay: Double) -> Double {
        max(TakeCoordinator.defaultRepeatWindow, (keyRepeatDelay.isFinite ? keyRepeatDelay : 0) + 0.3)
    }

    /// Route events to `take` and follow its phase for Escape (an observer of the take: `onChange` and every other
    /// observer stay as they are, whatever order they were set in).
    public func attach(_ take: TakeCoordinator) {
        if let old = self.take, let token = observer { old.removeObserver(token) }
        self.take = take
        take.shortcutMode = shortcuts.mode
        observer = take.observe { [weak self] t in self?.phaseChanged(t.phase) }
    }

    /// Register the chords of `state` (install the handler on first use). Unchanged chords are not touched, so
    /// a key held across a shortcuts.json rewrite keeps its release.
    public func apply(_ state: ShortcutsState) {
        if !installed {
            let st = backend.install()
            log("hotkeys: install handler status=\(st)")
            installed = st == noErr
        }
        let before = shortcuts
        shortcuts = state
        take?.shortcutMode = state.mode
        // A chord the Mac refuses as a hot key (⌘V, ⇧D … from a hand edit or another writer) is skipped: the action
        // keeps its default (ShortcutsState.chord), the same rule as Settings' recorder.
        for name in [TakeMode.dictate, .translate] {
            if let r = state.refusal(name) {
                log("hotkeys: \(name.rawValue) \(r.chord) from shortcuts.json refused (\(r.why)) — using the default")
            }
        }
        let want = state.resolved()
        if !installed {
            statuses = [failedStatus("dictate", want.dictate, "the hot key handler could not be installed"),
                        failedStatus("translate", want.translate, "the hot key handler could not be installed")]
            onStatusChange?(statuses)
            return
        }
        // Per chord: only a chord that changed (or failed last time) is touched, so a held key keeps its release
        // while the other chord or the mode changes. Unregister first, then register (a swap of the two chords
        // would otherwise collide with our own old registration).
        let old = Dictionary(uniqueKeysWithValues: statuses.map { ($0.name, $0) })
        let dChange = old["dictate"] == nil || !(registered.dictate.map { $0.sameHotKey(as: want.dictate) } ?? false)
        let tChange: Bool
        if let t = want.translate {
            tChange = old["translate"] == nil || !(registered.translate.map { $0.sameHotKey(as: t) } ?? false)
        } else {
            tChange = old["translate"] == nil || registered.translate != nil || old["translate"]?.chord.isEmpty == false
        }
        guard dChange || tChange else {
            log("hotkeys: chords unchanged (mode \(state.mode.rawValue))")
            // GS-5 owner bug: a mode-only change (the menu's Shortcut Mode, Settings, shortcuts.json) must still reach
            // every listener, or an open Settings window keeps showing the old mode.
            if state != before { onStatusChange?(statuses) }
            return
        }
        if dChange { backend.unregister(id: Self.dictateID); registered.dictate = nil }
        if tChange { backend.unregister(id: Self.translateID); registered.translate = nil }
        let d = dChange ? register("dictate", Self.dictateID, want.dictate) : old["dictate"]!
        let t: ChordStatus
        if !tChange {
            t = old["translate"]!
        } else if let chord = want.translate {
            t = register("translate", Self.translateID, chord)
        } else {
            t = ChordStatus(name: "translate", chord: "", display: "", registered: false, status: 0,
                            message: "not registered: the translate shortcut is the same key as dictate (\(want.dictate.display))")
            log("hotkeys: translate not registered (same key as dictate \(want.dictate.display))")
        }
        statuses = [d, t]
        onStatusChange?(statuses)
    }

    /// Release everything (quit, relaunch).
    public func unregisterAll() {
        for id in [Self.dictateID, Self.translateID, Self.escapeID] { backend.unregister(id: id) }
        registered = (nil, nil)
        escapeRegistered = false
        statuses = []
        onStatusChange?(statuses)
    }

    /// While the menu-bar menu is open, esc belongs to the menu (it closes it) and must not cancel the take
    /// (review S7): the app sets this from menuWillOpen / menuDidClose.
    public var escapeSuspended = false {
        didSet { if escapeSuspended != oldValue { phaseChanged(take?.phase ?? .idle) } }
    }

    /// Escape is a hot key only while listening (and the menu is closed).
    public func phaseChanged(_ phase: TakePhase) {
        let want = phase == .listening && !escapeSuspended
        guard want != escapeRegistered else { return }
        if want {
            let st = backend.register(id: Self.escapeID, keyCode: KeyCodes.code(for: "Escape")!, modifiers: 0)
            escapeRegistered = st == noErr
            if st != noErr { log("hotkeys: esc could not be registered (status \(st)); use the pill's ×") }
        } else {
            backend.unregister(id: Self.escapeID)
            escapeRegistered = false
        }
    }

    /// One Carbon event.
    public func handle(id: UInt32, pressed: Bool) {
        guard let take else { return }
        switch id {
        case Self.dictateID: pressed ? take.pressed(.key(.dictate)) : take.released(.key(.dictate))
        case Self.translateID: pressed ? take.pressed(.key(.translate)) : take.released(.key(.translate))
        case Self.escapeID:
            if pressed, take.phase == .listening { take.cancel() }
        default: break
        }
    }

    /// The `--status` / menu view: `{dictate: {...}, translate: {...}, mode}`.
    public var statusJSON: [String: Any] {
        var out: [String: Any] = ["mode": shortcuts.mode.rawValue]
        for s in statuses { out[s.name] = s.json }
        return out
    }

    // MARK: internals

    private func register(_ name: String, _ id: UInt32, _ chord: Chord) -> ChordStatus {
        let st = backend.register(id: id, keyCode: chord.keyCode, modifiers: chord.carbonModifiers)
        let ok = st == noErr
        if ok {
            if id == Self.dictateID { registered.dictate = chord } else { registered.translate = chord }
        }
        let message = ok ? "" : Self.failureMessage(st, chord)
        log("hotkeys: register \(name) \(chord.display) status=\(st)\(ok ? "" : " (DEAD — \(message))")")
        return ChordStatus(name: name, chord: chord.storage, display: chord.display, registered: ok, status: st, message: message)
    }

    private func failedStatus(_ name: String, _ chord: Chord?, _ why: String) -> ChordStatus {
        ChordStatus(name: name, chord: chord?.storage ?? "", display: chord?.display ?? "", registered: false, status: -1, message: why)
    }

    private func sameOptional(_ a: Chord?, _ b: Chord?) -> Bool {
        switch (a, b) {
        case (nil, nil): return true
        case let (x?, y?): return x.sameHotKey(as: y)
        default: return false
        }
    }

    public static func failureMessage(_ st: Int32, _ chord: Chord) -> String {
        st == existsErr ? "another app already uses \(chord.display)" : "macOS refused \(chord.display) (status \(st))"
    }
}
