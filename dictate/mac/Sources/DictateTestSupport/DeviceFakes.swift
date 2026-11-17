// Whisper Dictate (macOS) — fakes for the device layer: no microphone, no pasteboard, no hot key, no TCC.
// Used by the DictateDevices tests and the app's `--self-test`. A real hot key must never be registered by a
// test (it would take ⌃⌥D from the app the owner runs), and the real pasteboard must never be touched.
import CoreAudio
import DictateCore
import DictateDevices
import Foundation

/// Feeds samples instead of a microphone.
@MainActor public final class FakeCapture: AudioCapture {
    public var startError: DictateError? = nil
    /// Fail only for this device id (picked-device fallback).
    public var failDeviceID: AudioDeviceID? = nil
    public private(set) var startedWith: [AudioDeviceID] = []
    public private(set) var stops = 0
    public private(set) var running = false
    private var sink: (@Sendable ([Int16]) -> Void)? = nil
    private var interrupt: (@Sendable (String) -> Void)? = nil

    public init() {}

    public func start(deviceID: AudioDeviceID, onSamples: @escaping @Sendable ([Int16]) -> Void,
                      onInterrupted: @escaping @Sendable (String) -> Void) throws(DictateError) {
        if let e = startError { throw e }
        if let bad = failDeviceID, bad == deviceID { throw .recorderFailed(detail: "device \(deviceID) refused") }
        startedWith.append(deviceID)
        sink = onSamples
        interrupt = onInterrupted
        running = true
    }

    public func stop() {
        stops += 1
        running = false
    }

    /// Deliver samples as the audio thread would (from a background queue), then wait until delivered.
    public func feed(_ samples: [Int16]) async {
        guard let sink else { return }
        await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
            DispatchQueue.global().async {
                sink(samples)
                c.resume()
            }
        }
    }

    /// The sink of the last start, even after stop (late chunks).
    public func feedLate(_ samples: [Int16]) { sink?(samples) }

    public func interrupted(_ why: String) { interrupt?(why) }

    /// The interruption sink of the CURRENT capture start, kept by the caller: calling it after a restart is a
    /// notification still queued from the capture that was replaced (one device change can post several).
    public func interruptSink() -> (@Sendable (String) -> Void)? { interrupt }
}

public struct FakeDevices: AudioDeviceSource {
    public var list: [InputDevice]
    public init(_ list: [InputDevice]) { self.list = list }
    public func inputs() -> [InputDevice] { list }

    /// Built-in (default), a USB mic, a virtual Teams driver and an aggregate.
    public static let standard = FakeDevices([
        InputDevice(id: 10, uid: "BuiltInMicrophoneDevice", name: "MacBook Pro Microphone", isDefault: true,
                    transport: kAudioDeviceTransportTypeBuiltIn),
        InputDevice(id: 11, uid: "AppleUSBAudioEngine:Yeti:1", name: "Yeti Stereo Microphone", isDefault: false,
                    transport: kAudioDeviceTransportTypeUSB),
        InputDevice(id: 12, uid: "MSTeamsAudioDevice_UID", name: "Microsoft Teams Audio", isDefault: false,
                    transport: kAudioDeviceTransportTypeVirtual),
        InputDevice(id: 13, uid: "~:AMS2_Aggregate:0", name: "Aggregate Device", isDefault: false,
                    transport: kAudioDeviceTransportTypeAggregate),
    ])
}

public final class FakeProbe: PermissionProbe, @unchecked Sendable {
    private let lock = NSLock()
    private var _mic: MicPermission
    private var _ax: Bool
    private var _post: Bool
    private var _im: Bool
    private var _listen: ListenAccess?

    public init(mic: MicPermission = .granted, ax: Bool = true, postEvent: Bool = true, inputMonitoring: Bool = true,
                listen: ListenAccess? = nil) {
        _mic = mic
        _ax = ax
        _post = postEvent
        _im = inputMonitoring
        _listen = listen
    }

    /// The four-word Input Monitoring answer (default: granted / unknown from the yes/no answer).
    public func inputMonitoringAccess() -> ListenAccess {
        lock.withLock { _listen ?? (_im ? .granted : .unknown) }
    }

    public func set(listen: ListenAccess?) { lock.withLock { _listen = listen } }

    public func set(mic: MicPermission? = nil, ax: Bool? = nil, postEvent: Bool? = nil, inputMonitoring: Bool? = nil) {
        lock.withLock {
            if let mic { _mic = mic }
            if let ax { _ax = ax }
            if let postEvent { _post = postEvent }
            if let inputMonitoring { _im = inputMonitoring }
        }
    }

    public func inputMonitoring() -> Bool { lock.withLock { _im } }

    public func microphone() -> MicPermission { lock.withLock { _mic } }
    public func accessibility() -> Bool { lock.withLock { _ax } }
    public func postEvent() -> Bool { lock.withLock { _post } }
}

@MainActor public final class FakePasteboard: Pasteboard {
    public private(set) var changeCount = 0
    public private(set) var items: [PasteboardItem] = []
    /// Refuse after clearing (NSPasteboard.writeObjects failed): the contents are gone.
    public var refuseWrites = false
    /// Refuse before clearing (the item could not be built): nothing changes.
    public var refuseBeforeClearing = false
    public private(set) var lastTransient = false
    public private(set) var restores = 0

    public init(text: String? = nil) {
        if let text { items = [[(type: "public.utf8-plain-text", data: Data(text.utf8))]] }
    }

    public var string: String? {
        items.first?.first { $0.type == "public.utf8-plain-text" }.map { String(decoding: $0.data, as: UTF8.self) }
    }

    public func snapshot() -> [PasteboardItem] { items }

    /// Review W4: a type that gives no data (a promise) makes the snapshot incomplete.
    public var incompleteSnapshot = false
    public func completeSnapshot() -> [PasteboardItem]? { incompleteSnapshot ? nil : items }

    public func write(_ text: String, transient: Bool) -> PasteboardWrite {
        guard !refuseBeforeClearing else { return .refused(cleared: false) }
        changeCount += 1
        items = []
        guard !refuseWrites else { return .refused(cleared: true) }
        var item: PasteboardItem = [(type: "public.utf8-plain-text", data: Data(text.utf8))]
        if transient { item.append((type: "org.nspasteboard.TransientType", data: Data())) }
        items = [item]
        lastTransient = transient
        return .written
    }

    public func restore(_ saved: [PasteboardItem]) -> Bool {
        changeCount += 1
        restores += 1
        items = saved
        return true
    }

    /// Another app copies something.
    public func otherAppCopies(_ text: String) {
        changeCount += 1
        items = [[(type: "public.utf8-plain-text", data: Data(text.utf8))]]
    }
}

@MainActor public final class FakeKeyPoster: KeyPoster {
    public var fails = false
    public private(set) var posts = 0
    /// P8.1 item 3: ⌘C posts, and what the app in front does with one (e.g. copy its selection to the pasteboard).
    public private(set) var copies = 0
    public var onCommandC: (@MainActor () -> Void)? = nil
    public init() {}
    public func postCommandV() -> Bool {
        guard !fails else { return false }
        posts += 1
        return true
    }
    public func postCommandC() -> Bool {
        guard !fails else { return false }
        copies += 1
        onCommandC?()
        return true
    }
}

/// P8.1 item 3: the Accessibility side of SelectionReader, faked (no AX call, no real app).
public final class FakeAccessibility: AccessibilitySelection, @unchecked Sendable {
    private let lock = NSLock()
    private var _trusted: Bool
    private var _secureInput = false
    private var _focus: AXFocusRead
    private var _now: String?

    public init(trusted: Bool = true, text: String? = nil, editable: Bool? = true, secure: Bool = false) {
        _trusted = trusted
        _focus = AXFocusRead(secure: secure, text: text, editable: editable, element: text == nil ? nil : ElementBox(NSObject()))
        _now = text
    }

    /// Change what is selected / focused (`now` = what a re-read of the element says).
    public func set(trusted: Bool? = nil, secureInput: Bool? = nil, focus: AXFocusRead? = nil, now: String?? = nil) {
        lock.withLock {
            if let trusted { _trusted = trusted }
            if let secureInput { _secureInput = secureInput }
            if let focus { _focus = focus }
            if let now { _now = now }
        }
    }

    public func isTrusted() -> Bool { lock.withLock { _trusted } }
    public func secureEventInput() -> Bool { lock.withLock { _secureInput } }
    public func readFocused() -> AXFocusRead { lock.withLock { _focus } }
    public func selectedText(of element: ElementBox) -> String? { lock.withLock { _now } }
}

/// P8.1 item 3: a scripted selection for the take engine's tests (no Accessibility, no pasteboard).
@MainActor public final class FakeSelection: SelectionSource {
    public var ax: SelectionRead
    public var copy: SelectionRead
    public var still = true
    public private(set) var reads = 0
    public private(set) var copyReads = 0
    public private(set) var stillChecks = 0
    public private(set) var forgets = 0

    public init(_ ax: SelectionRead = .empty, copy: SelectionRead = .empty) {
        self.ax = ax
        self.copy = copy
    }

    public static func text(_ t: String, editable: Bool? = true) -> FakeSelection {
        FakeSelection(.found(EditSelection(text: t, via: .ax, editable: editable)))
    }

    public func read() async -> SelectionRead { reads += 1; return ax }
    public func readByCopy() async -> SelectionRead { copyReads += 1; return copy }
    /// Runs inside `stillSelected` before it answers (review C1: a cancel while the selection is re-read).
    public var duringStill: (@MainActor () async -> Void)? = nil
    public private(set) var lastQuietFor: Double? = nil
    public func stillSelected(_ s: EditSelection, quietFor: Double) async -> Bool {
        stillChecks += 1
        lastQuietFor = quietFor
        if let duringStill { await duringStill() }
        return still
    }
    public func forget() { forgets += 1 }
}

/// Records registrations; `press`/`release` deliver events like Carbon would.
@MainActor public final class FakeHotKeyBackend: HotKeyBackend {
    public var onEvent: (@MainActor (UInt32, Bool) -> Void)? = nil
    public var installStatus: Int32 = 0
    /// Status to answer per key code (e.g. -9878 "already registered" for ⌃⌥D).
    public var refuse: [UInt32: Int32] = [:]
    public private(set) var registered: [UInt32: (keyCode: UInt32, modifiers: UInt32)] = [:]
    public private(set) var registerCalls = 0
    public private(set) var installs = 0

    public init() {}

    public func install() -> Int32 { installs += 1; return installStatus }

    public func register(id: UInt32, keyCode: UInt32, modifiers: UInt32) -> Int32 {
        registerCalls += 1
        registered[id] = nil
        if let st = refuse[keyCode] { return st }
        registered[id] = (keyCode, modifiers)
        return 0
    }

    public func unregister(id: UInt32) { registered[id] = nil }

    public func press(_ id: UInt32) { if registered[id] != nil { onEvent?(id, true) } }
    public func release(_ id: UInt32) { if registered[id] != nil { onEvent?(id, false) } }
}

/// `n` samples of a steady tone loud enough to count as speech (RMS ≈ 0.3).
public func speech(_ n: Int = 1600) -> [Int16] { (0..<n).map { $0 % 2 == 0 ? 10_000 : -10_000 } }
public func quiet(_ n: Int = 1600) -> [Int16] { Array(repeating: 0, count: n) }

/// #59: the listen-only event tap, faked. `allowed` stands in for Input Monitoring; `send` plays tap events.
@MainActor public final class FakeSingleKeyBackend: SingleKeyBackend {
    public var onEvent: (@MainActor (LoneKeyEvent, Double) -> Void)? = nil
    public var allowed: () -> Bool
    public private(set) var isRunning = false
    public private(set) var starts = 0
    public private(set) var stops = 0

    public init(allowed: Bool = true) {
        let a = allowed
        self.allowed = { a }
    }

    /// macOS refuses to create the tap even though Input Monitoring says yes (fix round W1's retry path).
    public var refuseCreate = false

    public var isAllowed: Bool { allowed() }

    public func start() -> Bool {
        starts += 1
        guard allowed(), !refuseCreate else { return false }
        isRunning = true
        return true
    }

    public func stop() {
        stops += 1
        isRunning = false
    }

    /// One tap event (dropped while the tap is not installed, as macOS would).
    public func send(_ e: LoneKeyEvent, at t: Double) {
        guard isRunning else { return }
        onEvent?(e, t)
    }

    /// The key going down / up as macOS reports it (flagsChanged with the device bits).
    public func down(_ k: SingleKey, at t: Double, extra: UInt64 = 0) { send(.flagsChanged(keyCode: k.keyCode, flags: Self.flags(k) | extra), at: t) }
    public func up(_ k: SingleKey, at t: Double, extra: UInt64 = 0) { send(.flagsChanged(keyCode: k.keyCode, flags: extra), at: t) }

    public static func flags(_ k: SingleKey) -> UInt64 {
        switch k {
        case .rightMeta: return ModifierBits.command | ModifierBits.rightCommand
        case .rightAlt: return ModifierBits.option | ModifierBits.rightOption
        case .fn: return ModifierBits.secondaryFn
        }
    }
}

/// #59 fix round: `HotKeyCenter.After` by hand — nothing fires until the test says so.
@MainActor public final class FakeTimers {
    private var next = 0
    private var pending: [(id: Int, seconds: Double, fire: @MainActor () -> Void)] = []
    public init() {}

    public var count: Int { pending.count }
    public var lastSeconds: Double? { pending.last?.seconds }

    public var after: HotKeyCenter.After {
        { [weak self] seconds, fire in
            guard let self else { return {} }
            self.next += 1
            let id = self.next
            self.pending.append((id, seconds, fire))
            return { [weak self] in self?.pending.removeAll { $0.id == id } }
        }
    }

    /// Fire every pending timer (the time ran out).
    public func fireAll() {
        let now = pending
        pending = []
        for p in now { p.fire() }
    }
}

/// P8.1 item 4: Read aloud without a speaker — records what it was asked to play; `finish()` ends it "by itself".
@MainActor public final class FakeAnswerPlayer: AnswerPlayer {
    public private(set) var played: [Data] = []
    public private(set) var stops = 0
    public var length = 41.0
    public var position = 0.0
    public var failPlay = false
    private var end: (@MainActor () -> Void)? = nil
    public init() {}

    public func play(_ wav: Data, onEnd: @escaping @MainActor () -> Void) throws(DictateError) -> Double {
        if failPlay { throw .http(code: 200, detail: "fake player refused") }
        played.append(wav)
        end = onEnd
        return length
    }

    public func stop() {
        stops += 1
        end = nil
    }

    public var playing: Bool { end != nil }

    /// The audio ran to its end.
    public func finish() {
        let e = end
        end = nil
        e?()
    }
}

/// P5 S4: a scripted list of mic users.
@MainActor public final class FakeMicUsers: MicUseSource {
    public var current: [MicUser] = []
    public init() {}
    public func users() -> [MicUser] { current }
}

/// P5 S4: records what the app asked of the capture; no tap, no mic.
@MainActor public final class FakeCallCapture: CallCapture {
    public var onLevels: (@Sendable (Float, Float) -> Void)? = nil
    public var onFailure: (@MainActor () -> Void)? = nil
    public var startError: DictateError? = nil
    /// The app's process object is not there yet: only a `.app` tap fails (the controller then falls back to `.all`).
    public var failsApp = false
    public private(set) var started: [(dir: String, micUID: String, tap: CallTap)] = []
    public private(set) var stops = 0
    public private(set) var marks = 0
    public init() {}
    public func start(dir: String, micUID: String, tap: CallTap) throws(DictateError) {
        if let e = startError { throw e }
        if failsApp, case .app = tap { throw .recorderFailed(detail: "the call app is not using audio yet") }
        started.append((dir, micUID, tap))
    }
    public func stop() { stops += 1 }
    public func addMark() { marks += 1 }
}

/// P5 S4: a calendar with fixed answers; `request` answers at once and never shows a prompt.
@MainActor public final class FakeCalendar: CalendarSource {
    public var accessNow = CalendarAccess.granted
    public var granted = CalendarAccess.granted            // what `request` turns `accessNow` into
    public var list: [CalendarChoice] = []
    public var event: MeetingEvent? = nil
    public private(set) var requests = 0
    public init() {}
    public func access() -> CalendarAccess { accessNow }
    public func request(done: @escaping @MainActor (CalendarAccess) -> Void) {
        requests += 1; accessNow = granted; done(granted)
    }
    public func calendars() -> [CalendarChoice] { accessNow == .granted ? list : [] }
    public func current(id: String, now: Date, margin: TimeInterval) -> MeetingEvent? { accessNow == .granted ? event : nil }
}
