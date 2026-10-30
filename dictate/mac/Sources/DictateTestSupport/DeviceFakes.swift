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
    public init() {}
    public func postCommandV() -> Bool {
        guard !fails else { return false }
        posts += 1
        return true
    }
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
