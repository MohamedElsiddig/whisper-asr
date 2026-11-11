// Whisper Dictate (macOS) — global shortcuts (ported from the spike): Carbon RegisterEventHotKey with
// kEventHotKeyPressed AND kEventHotKeyReleased, so hold-to-talk works without Accessibility or Input Monitoring.
// The shortcuts come from shortcuts.json (`ShortcutsState.resolvedShortcuts()`); a #59 single key (Right ⌘, Fn,
// Right ⌥) is heard by a listen-only event tap instead (SingleKeyTap.swift). Each registration's OSStatus is kept so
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
    public var name: String                // "dictate" | "translate" | "edit" | "assistant"
    public var chord: String               // storage spelling "Ctrl+Alt+D", "" when not registered at all
    public var display: String             // "⌃⌥D"
    public var registered: Bool
    public var status: Int32               // OSStatus (0 = ok)
    public var message: String             // "" when registered
    /// #59: a single key (`RightMeta` …) heard by the event tap, not a Carbon hot key. `registered` = the tap runs;
    /// when it doesn't, the reason is Input Monitoring (shown by the permission rows, not as a refused shortcut).
    public var single: Bool

    public init(name: String, chord: String, display: String, registered: Bool, status: Int32, message: String,
                single: Bool = false) {
        self.name = name
        self.chord = chord
        self.display = display
        self.registered = registered
        self.status = status
        self.message = message
        self.single = single
    }

    public var json: [String: Any] {
        var j: [String: Any] = ["name": name, "chord": chord, "display": display, "registered": registered,
                                "status": Int(status), "message": message]
        if single { j["single_key"] = true }
        return j
    }
}

@MainActor public final class HotKeyCenter {
    public static let dictateID: UInt32 = 1
    public static let translateID: UInt32 = 2
    public static let escapeID: UInt32 = 3
    /// P8.1 item 3: Edit selection (⌃⌥E).
    public static let editID: UInt32 = 4
    /// P8.1 item 4: Ask assistant (⌃⌥A).
    public static let assistantID: UInt32 = 5

    public static func id(_ m: TakeMode) -> UInt32 {
        switch m {
        case .dictate: return dictateID
        case .translate: return translateID
        case .edit: return editID
        case .assistant: return assistantID
        }
    }

    /// P8.1 item 4: the console's Assistant switch (`assistant.enabled`). Off = the ⌃⌥A key is not registered (another
    /// app may use it) and the menu / Settings hide it. Unknown counts as on.
    public var assistantEnabled = true {
        didSet { if assistantEnabled != oldValue, installed { apply(shortcuts) } }
    }
    /// Carbon's "already registered by someone else" (eventHotKeyExistsErr).
    public static let existsErr: Int32 = -9878

    public private(set) var statuses: [ChordStatus] = []
    public private(set) var shortcuts = ShortcutsState()
    public private(set) var escapeRegistered = false
    public var onStatusChange: (@MainActor ([ChordStatus]) -> Void)? = nil
    public private(set) weak var take: TakeCoordinator? = nil

    private let backend: any HotKeyBackend
    private let singleBackend: any SingleKeyBackend
    private let log: @Sendable (String) -> Void
    private var registered: [TakeMode: Chord] = [:]
    private var installed = false
    private var observer: TakeObserverToken? = nil
    /// #59: the single keys being listened for, each with its lone-key rules.
    public private(set) var detectors: [TakeMode: LoneKeyDetector] = [:]
    /// The Hold-to-talk take a single key started and still owns (dropped on a combo, too-short or released).
    public private(set) var singleHoldTake: TakeMode? = nil
    /// Log lines for the single-key decisions (also what the tests read); the last `singleKeyLogMax` only.
    public private(set) var singleKeyLog: [String] = []
    public static let singleKeyLogMax = 200

    /// When a single key's Hold-to-talk take starts.
    public enum HoldStart: Sendable, Equatable {
        /// At key-down; the pill waits 0.25 s (a combo drops the take, the mic was already open).
        case atKeyDown
        /// After the key has been held ALONE for `LoneKeyDetector.holdMinimum`: a combo or click inside that time
        /// never opens the microphone (no orange dot, no AirPods call profile).
        case afterHoldMinimum
    }
    /// Owner decision, 30 Oct (#59 fix round): the mic opens only after 0.25 s held alone. THE one line to switch.
    public static let defaultHoldStart: HoldStart = .afterHoldMinimum
    /// Per instance (tests exercise both); the app uses the default.
    public var holdStart: HoldStart = HotKeyCenter.defaultHoldStart

    /// A one-shot timer: fire after `seconds` on the main actor; returns its cancel. Injectable (tests fire by hand).
    public typealias After = @MainActor (_ seconds: Double, _ fire: @escaping @MainActor () -> Void) -> (@MainActor () -> Void)
    public static let runLoopAfter: After = { seconds, fire in
        let box = MainBox(fire)
        let t = Timer(timeInterval: seconds, repeats: false) { _ in MainActor.assumeIsolated { box.run() } }
        RunLoop.main.add(t, forMode: .common)
        return { t.invalidate() }
    }
    private let after: After
    /// A delayed Hold start waiting for its 0.25 s (action + the timer's cancel).
    public private(set) var pendingHold: TakeMode? = nil
    private var pendingCancel: (@MainActor () -> Void)? = nil
    /// The modifier flags now, to seed the rules after a `.reset` (CGEventSource.flagsState; injectable).
    public var currentFlags: @MainActor () -> UInt64 = { CGEventSource.flagsState(.combinedSessionState).rawValue }
    /// The last tap-state line logged (logged on change only: the permission poll calls in every few seconds).
    private var tapState = ""

    public init(backend: (any HotKeyBackend)? = nil, singleKeyBackend: (any SingleKeyBackend)? = nil,
                after: After? = nil, log: @escaping @Sendable (String) -> Void = { _ in }) {
        self.backend = backend ?? CarbonHotKeys()
        self.singleBackend = singleKeyBackend ?? EventTapSingleKeys()
        self.after = after ?? Self.runLoopAfter
        self.log = log
        self.backend.onEvent = { [weak self] id, pressed in self?.handle(id: id, pressed: pressed) }
        self.singleBackend.onEvent = { [weak self] e, now in self?.handleSingle(e, at: now) }
    }

    /// The event tap is installed (a single key is set and Input Monitoring allows it).
    public var singleKeyListening: Bool { singleBackend.isRunning }
    /// #59: a single key is set but can't be heard (Input Monitoring is off).
    public var singleKeyBlocked: Bool { !detectors.isEmpty && !singleBackend.isRunning }

    /// 59a: the pill of a single-key Hold take appears 0.25 s after the key went down. With `.afterHoldMinimum` the
    /// take itself starts then, so its pill shows at once.
    public var pillDelay: Double {
        singleHoldTake != nil && holdStart == .atKeyDown ? LoneKeyDetector.holdMinimum : 0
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
        for name in TakeMode.allCases {
            if let r = state.refusal(name) {
                log("hotkeys: \(name.rawValue) \(r.chord) from shortcuts.json refused (\(r.why)) — using the default")
            }
        }
        var want = state.resolvedShortcuts()
        if !assistantEnabled { want.assistant = nil }
        var wants: [(TakeMode, Shortcut?)] = [(.dictate, want.dictate), (.translate, want.translate), (.edit, want.edit)]
        if assistantEnabled { wants.append((.assistant, want.assistant)) }
        if !installed {
            statuses = wants.map { failedStatus($0.0.rawValue, $0.1, "the hot key handler could not be installed") }
            syncSingleKeys(want)
            onStatusChange?(statuses)
            return
        }
        // Per shortcut: only one that changed (or failed last time) is touched, so a held key keeps its release
        // while another shortcut or the mode changes. Unregister first, then register (a swap of two chords
        // would otherwise collide with our own old registration).
        let old = Dictionary(uniqueKeysWithValues: statuses.map { ($0.name, $0) })
        let changes = wants.map { changed(old[$0.0.rawValue], registered[$0.0], $0.1) }
        // P8.1 item 4: the assistant was turned off in the console — its hot key goes.
        let dropAssistant = !assistantEnabled && (registered[.assistant] != nil || old[TakeMode.assistant.rawValue] != nil)
        if dropAssistant {
            backend.unregister(id: Self.assistantID)
            registered[.assistant] = nil
            log("hotkeys: assistant off in the console — ⌃⌥A not registered")
        }
        guard changes.contains(true) else {
            if dropAssistant {
                statuses = statuses.filter { $0.name != TakeMode.assistant.rawValue }
                syncSingleKeys(want)
                onStatusChange?(statuses)
                return
            }
            log("hotkeys: shortcuts unchanged (mode \(state.mode.rawValue))")
            // GS-5 owner bug: a mode-only change (the menu's Shortcut Mode, Settings, shortcuts.json) must still reach
            // every listener, or an open Settings window keeps showing the old mode.
            let tap = syncSingleKeys(want)
            if state != before || tap { onStatusChange?(statuses) }
            return
        }
        for (i, (m, _)) in wants.enumerated() where changes[i] {
            backend.unregister(id: Self.id(m))
            registered[m] = nil
        }
        var next: [ChordStatus] = []
        for (i, (m, w)) in wants.enumerated() {
            if !changes[i], let o = old[m.rawValue] { next.append(o); continue }
            switch w {
            case let .chord(c)?: next.append(register(m, c))
            case let .single(k)?: next.append(singleStatus(m.rawValue, k))
            case nil:
                let clash = m == .translate ? "dictate (\(want.dictate.display))" : "another action"
                next.append(ChordStatus(name: m.rawValue, chord: "", display: "", registered: false, status: 0,
                                        message: "not registered: the \(m.rawValue) shortcut is the same key as \(clash)"))
                log("hotkeys: \(m.rawValue) not registered (same key as \(clash))")
            }
        }
        statuses = next
        syncSingleKeys(want)
        onStatusChange?(statuses)
    }

    /// Does this shortcut need (re)registering? A chord: not registered as the same hot key yet. A single key: a
    /// chord is still registered in its place, or it is another key. None (translate clashes): something is left.
    private func changed(_ old: ChordStatus?, _ reg: Chord?, _ want: Shortcut?) -> Bool {
        guard let old else { return true }
        switch want {
        case let .chord(c)?: return !(reg.map { $0.sameHotKey(as: c) } ?? false)
        case let .single(k)?: return reg != nil || !old.single || old.chord != k.storage
        case nil: return reg != nil || !old.chord.isEmpty
        }
    }

    private func singleStatus(_ name: String, _ k: SingleKey) -> ChordStatus {
        log("hotkeys: \(name) is the single key \(k.display) (listen-only event tap)")
        return ChordStatus(name: name, chord: k.storage, display: k.display, registered: false, status: -1,
                           message: Self.blockedMessage, single: true)
    }

    public static let blockedMessage = "needs Input Monitoring"

    /// Start or stop the event tap for the single keys in `want`, and write the tap's state into their statuses.
    /// True = a status changed.
    @discardableResult
    private func syncSingleKeys(_ want: (dictate: Shortcut, translate: Shortcut?, edit: Shortcut?, assistant: Shortcut?)) -> Bool {
        var keys: [TakeMode: SingleKey] = [:]
        if let k = want.dictate.single { keys[.dictate] = k }
        if let k = want.translate?.single { keys[.translate] = k }
        if let k = want.edit?.single { keys[.edit] = k }
        if assistantEnabled, let k = want.assistant?.single { keys[.assistant] = k }
        var next: [TakeMode: LoneKeyDetector] = [:]
        for (m, k) in keys { next[m] = detectors[m]?.key == k ? detectors[m]! : LoneKeyDetector(key: k) }
        // Fix round S4: the action's key changed (or went) mid-hold — that hold belongs to no key any more.
        for m in TakeMode.allCases where next[m]?.key != detectors[m]?.key {
            if singleHoldTake == m { singleHoldTake = nil }
            if pendingHold == m { cancelPending() }
        }
        detectors = next
        if keys.isEmpty {
            if singleBackend.isRunning {
                singleBackend.stop()
                log("hotkeys: no single key — event tap removed")
            }
            tapState = ""
        } else {
            let allowed = singleBackend.isAllowed
            if singleBackend.isRunning && !allowed {
                // W1: revoked at runtime. A tap macOS stopped feeding is not revived by a re-grant: drop it now and
                // create a fresh one when the permission poll sees it allowed again.
                singleBackend.stop()
                resetSingle("Input Monitoring was turned off")
                logTap("hotkeys: Input Monitoring was turned off — event tap removed (a new one is made when it is allowed)")
            }
            if !singleBackend.isRunning {
                if !allowed {
                    logTap("hotkeys: event tap not installed — Input Monitoring is not allowed")
                } else if singleBackend.start() {
                    logTap("hotkeys: event tap installed (listen-only) for \(keys.values.map(\.display).sorted().joined(separator: ", "))")
                } else {
                    logTap("hotkeys: event tap could not be created although Input Monitoring is allowed — retrying on the next permission poll")
                }
            }
        }
        let running = singleBackend.isRunning
        var changedAny = false
        statuses = statuses.map { s in
            guard s.single else { return s }
            var n = s
            n.registered = running
            n.status = running ? 0 : -1
            n.message = running ? "" : Self.blockedMessage
            if n != s { changedAny = true }
            return n
        }
        return changedAny
    }

    /// Input Monitoring may have changed (the permission monitor): try the tap again, tell the listeners.
    public func refreshSingleKeys() {
        guard !detectors.isEmpty || singleBackend.isRunning else { return }
        if syncSingleKeys(shortcuts.resolvedShortcuts()) { onStatusChange?(statuses) }
    }

    private func logTap(_ line: String) {
        guard line != tapState else { return }
        tapState = line
        log(line)
    }

    /// Fix round W2: a key-up may have been lost (sleep, session switch, screen lock, the tap switched off): forget
    /// what is held and drop a hold take that is still listening (silently, like a combo).
    public func resetSingleKeys(_ why: String) {
        guard !detectors.isEmpty else { return }
        handleSingle(.reset, at: 0)
        note("reset (\(why))")
    }

    private func resetSingle(_ why: String) {
        cancelPending()
        if let m = singleHoldTake {
            singleHoldTake = nil
            if let take, take.phase == .listening {
                _ = take.cancel()
                note("\(m.rawValue) take dropped — \(why)")
            }
            take?.released(.key(m))
        }
    }

    private func cancelPending() {
        pendingCancel?()
        pendingCancel = nil
        pendingHold = nil
    }

    /// One event from the tap: every single key's rules see it.
    public func handleSingle(_ e: LoneKeyEvent, at now: Double) {
        if e == .reset {
            resetSingle("the key state was lost")
            let flags = currentFlags()
            for m in TakeMode.allCases { detectors[m]?.seed(flags) }
            return
        }
        for m in TakeMode.allCases {
            guard var d = detectors[m] else { continue }
            let out = d.handle(e, at: now)
            detectors[m] = d
            if out != .none { act(m, out) }
        }
    }

    /// #59 review: the Mac woke / the screen was unlocked / the session is active again. Only a STALE key state is
    /// corrected (in practice "down" whose key-up was lost while asleep or locked): a detector whose state already
    /// matches the live flags is left exactly as it is — a key held across the resume keeps its clean press (its
    /// release still stops a Hold take or counts as a tap), a pending 0.25 s Hold start keeps running, a take is
    /// never touched.
    public func reseedSingleKeys(_ why: String) {
        guard !detectors.isEmpty else { return }
        let flags = currentFlags()
        var fixed: [String] = []
        for m in TakeMode.allCases {
            guard var d = detectors[m], d.down != d.isDown(flags) else { continue }
            let released = d.down && !d.isDown(flags)
            d.seed(flags)
            detectors[m] = d
            fixed.append(m.rawValue)
            // delta W-a: the key-up was lost while this key owned a Hold take (or its 0.25 s start): end it like
            // the interruption reset does, so a Hold take can't keep recording
            if released, singleHoldTake == m || pendingHold == m { resetSingle(why) }
        }
        if !fixed.isEmpty { note("re-seeded \(fixed.joined(separator: " + ")) (\(why))") }
    }

    private func note(_ line: String) {
        singleKeyLog.append(line)
        if singleKeyLog.count > Self.singleKeyLogMax { singleKeyLog.removeFirst(singleKeyLog.count - Self.singleKeyLogMax) }
        log("single key: \(line)")
    }

    /// The rules → the take (spec #59 Behaviour). Hold: alone down starts (pill after 0.25 s), a combo or a release
    /// under 0.25 s drops the take silently, a release stops. Press: a tap (alone, under 0.5 s) starts or stops.
    private func act(_ m: TakeMode, _ out: LoneKeyDetector.Output) {
        guard let take else { return }
        let trigger = Trigger.key(m)
        switch shortcuts.mode {
        case .hold:
            switch out {
            case .none:
                break
            case .pressedAlone:
                switch holdStart {
                case .atKeyDown:
                    startHold(m)
                case .afterHoldMinimum:
                    cancelPending()
                    pendingHold = m
                    pendingCancel = after(LoneKeyDetector.holdMinimum) { [weak self] in self?.pendingFired(m) }
                    note("\(m.rawValue) held alone — starts after \(LoneKeyDetector.holdMinimum) s")
                }
            case .spoiled:
                if pendingHold == m {
                    cancelPending()
                    note("\(m.rawValue) used in a combo — nothing started")
                } else if singleHoldTake == m {
                    singleHoldTake = nil
                    _ = take.cancel()
                    note("\(m.rawValue) used in a combo — take dropped")
                } else {
                    note("\(m.rawValue) used in a combo — ignored")
                }
                take.released(trigger)
            case let .releasedAlone(held):
                if pendingHold == m {
                    cancelPending()
                    note("\(m.rawValue) released after \(String(format: "%.2f", held)) s — too short, nothing started")
                } else if singleHoldTake == m {
                    singleHoldTake = nil
                    if held < LoneKeyDetector.holdMinimum {
                        _ = take.cancel()
                        note("\(m.rawValue) released after \(String(format: "%.2f", held)) s — too short, dropped")
                    } else {
                        note("\(m.rawValue) released — stop")
                    }
                }
                take.released(trigger)
            }
        case .toggle:
            guard case let .releasedAlone(held) = out else {
                if out == .spoiled { note("\(m.rawValue) used in a combo — not a tap") }
                return
            }
            guard held < LoneKeyDetector.tapWindow else {
                note("\(m.rawValue) held \(String(format: "%.2f", held)) s — not a tap")
                return
            }
            note("\(m.rawValue) tapped")
            take.pressed(trigger)
            take.released(trigger)
        }
    }

    /// Hold to talk: the take starts (at key-down, or when the 0.25 s ran out).
    private func startHold(_ m: TakeMode) {
        guard let take else { return }
        let was = take.phase == .listening
        singleHoldTake = m                         // before the press: the pill reads pillDelay at once
        take.pressed(.key(m))
        if was || take.phase != .listening { singleHoldTake = nil }
        note("\(m.rawValue) held alone — \(singleHoldTake != nil ? "take started" : "no take (\(take.phase.name))")")
    }

    /// The 0.25 s ran out with the key still down alone: start now (a combo, a click or the release cancelled it).
    private func pendingFired(_ m: TakeMode) {
        guard pendingHold == m else { return }
        pendingHold = nil
        pendingCancel = nil
        guard shortcuts.mode == .hold, let d = detectors[m], d.down, d.clean else { return }
        startHold(m)
    }

    /// Release everything (quit, relaunch).
    public func unregisterAll() {
        for id in [Self.dictateID, Self.translateID, Self.escapeID, Self.editID, Self.assistantID] { backend.unregister(id: id) }
        registered = [:]
        if singleBackend.isRunning { singleBackend.stop() }
        cancelPending()
        detectors = [:]
        singleHoldTake = nil
        tapState = ""
        escapeRegistered = false
        statuses = []
        onStatusChange?(statuses)
    }

    /// While the menu-bar menu is open, esc belongs to the menu (it closes it) and must not cancel the take
    /// (review S7): the app sets this from menuWillOpen / menuDidClose.
    public var escapeSuspended = false {
        didSet { if escapeSuspended != oldValue { phaseChanged(take?.phase ?? .idle) } }
    }

    /// Escape is a hot key only while listening or (P8.1 item 3) reading the selection or editing, or (item 4) while the
    /// assistant works, and the menu is closed. (The answer card takes esc itself: its panel is key while it shows.)
    public func phaseChanged(_ phase: TakePhase) {
        // Fix round W2: a hold take that left listening (stopped, cancelled, auto-stopped) is no longer the key's.
        if phase != .listening, singleHoldTake != nil { singleHoldTake = nil }
        let want = (phase == .listening || phase == .editing || phase == .reading || phase == .asking) && !escapeSuspended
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
        case Self.editID: pressed ? take.pressed(.key(.edit)) : take.released(.key(.edit))
        case Self.assistantID: pressed ? take.pressed(.key(.assistant)) : take.released(.key(.assistant))
        case Self.escapeID:
            if pressed, take.phase == .listening { take.cancel() }
            else if pressed, take.phase == .editing || take.phase == .reading { take.cancelEdit() }
            else if pressed, take.phase == .asking { take.cancelAssistant() }
        default: break
        }
    }

    /// The `--status` / menu view: `{dictate: {...}, translate: {...}, edit: {...}, assistant: {...}, mode}`.
    public var statusJSON: [String: Any] {
        var out: [String: Any] = ["mode": shortcuts.mode.rawValue]
        for s in statuses { out[s.name] = s.json }
        return out
    }

    // MARK: internals

    private func register(_ m: TakeMode, _ chord: Chord) -> ChordStatus {
        let name = m.rawValue
        let st = backend.register(id: Self.id(m), keyCode: chord.keyCode, modifiers: chord.carbonModifiers)
        let ok = st == noErr
        if ok { registered[m] = chord }
        let message = ok ? "" : Self.failureMessage(st, chord)
        log("hotkeys: register \(name) \(chord.display) status=\(st)\(ok ? "" : " (DEAD — \(message))")")
        return ChordStatus(name: name, chord: chord.storage, display: chord.display, registered: ok, status: st, message: message)
    }

    private func failedStatus(_ name: String, _ s: Shortcut?, _ why: String) -> ChordStatus {
        if case let .single(k)? = s { return singleStatus(name, k) }
        return ChordStatus(name: name, chord: s?.storage ?? "", display: s?.display ?? "", registered: false, status: -1, message: why)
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

/// Carries a main-actor closure into a Timer's @Sendable block (it only ever runs on the main run loop).
final class MainBox: @unchecked Sendable {
    private let fire: @MainActor () -> Void
    init(_ fire: @escaping @MainActor () -> Void) { self.fire = fire }
    @MainActor func run() { fire() }
}
