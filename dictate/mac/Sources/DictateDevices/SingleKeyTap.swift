// Whisper Dictate (macOS) — #59 single-key shortcuts, the system side. A lone modifier (Right ⌘, Fn, Right ⌥) is not a
// Carbon hot key, so it is heard through a LISTEN-ONLY CGEventTap on flagsChanged + keyDown + mouse down: events are
// only observed, never swallowed or changed (Right ⌘ + C still copies). The tap exists only while a single key is
// set (HotKeyCenter starts/stops it), and it is created only after CGPreflightListenEventAccess() says Input
// Monitoring is allowed — creating one without the permission would make macOS prompt. The prompt itself
// (`CGRequestListenEventAccess`) is only ever asked from the UI (`InputMonitoringAccess.request`), never from tests.
import AppKit
import ApplicationServices
import DictateCore
import Foundation

/// The tap, injectable (tests feed `LoneKeyEvent`s through a fake; no real tap, no TCC).
@MainActor public protocol SingleKeyBackend: AnyObject {
    /// (event, monotonic seconds). Set before `start`.
    var onEvent: (@MainActor (LoneKeyEvent, Double) -> Void)? { get set }
    /// Install the tap. False = not allowed (Input Monitoring) or macOS refused it; nothing is installed then.
    func start() -> Bool
    func stop()
    var isRunning: Bool { get }
    /// Input Monitoring right now (the non-prompting preflight). Fix round W1: a running tap whose permission was
    /// revoked is stopped, so a FRESH tap is created after it is granted again (macOS doesn't revive the old one).
    var isAllowed: Bool { get }
}

/// The real listen-only tap on the session event stream, its run-loop source on the main run loop.
@MainActor public final class EventTapSingleKeys: SingleKeyBackend {
    public var onEvent: (@MainActor (LoneKeyEvent, Double) -> Void)? = nil
    private var tap: CFMachPort? = nil
    private var source: CFRunLoopSource? = nil
    private let preflight: () -> Bool

    /// `allowed` defaults to the non-prompting preflight.
    public init(allowed: @escaping () -> Bool = { CGPreflightListenEventAccess() }) {
        self.preflight = allowed
    }

    public var isAllowed: Bool { preflight() }

    isolated deinit { stop() }

    public var isRunning: Bool { tap != nil }

    public func start() -> Bool {
        if tap != nil { return true }
        guard preflight() else { return false }     // never create a tap that would make macOS prompt
        let types: [CGEventType] = [.flagsChanged, .keyDown, .leftMouseDown, .rightMouseDown, .otherMouseDown]
        let mask = types.reduce(CGEventMask(0)) { $0 | (CGEventMask(1) << CGEventMask($1.rawValue)) }
        let me = Unmanaged.passUnretained(self).toOpaque()
        guard let port = CGEvent.tapCreate(tap: .cgSessionEventTap, place: .tailAppendEventTap, options: .listenOnly,
                                           eventsOfInterest: mask, callback: { _, type, event, user in
            // Listen-only: the event goes on unchanged whatever we return; return it anyway.
            guard let user else { return Unmanaged.passUnretained(event) }
            let e: LoneKeyEvent?
            switch type {
            case .flagsChanged:
                e = .flagsChanged(keyCode: UInt16(truncatingIfNeeded: event.getIntegerValueField(.keyboardEventKeycode)),
                                  flags: event.flags.rawValue)
            case .keyDown:
                e = .keyDown(keyCode: UInt16(truncatingIfNeeded: event.getIntegerValueField(.keyboardEventKeycode)),
                             isRepeat: event.getIntegerValueField(.keyboardEventAutorepeat) != 0)
            case .leftMouseDown, .rightMouseDown, .otherMouseDown:
                e = .mouseDown
            case .tapDisabledByTimeout, .tapDisabledByUserInput:
                e = .reset
            default:
                e = nil
            }
            let now = ProcessInfo.processInfo.systemUptime
            // The source is on the main run loop: this runs on the main thread.
            MainActor.assumeIsolated {
                let me = Unmanaged<EventTapSingleKeys>.fromOpaque(user).takeUnretainedValue()
                if e == .reset { me.reenable() }
                if let e { me.onEvent?(e, now) }
            }
            return Unmanaged.passUnretained(event)
        }, userInfo: me) else { return false }
        let src = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, port, 0)
        CFRunLoopAddSource(CFRunLoopGetMain(), src, .commonModes)
        CGEvent.tapEnable(tap: port, enable: true)
        tap = port
        source = src
        return true
    }

    /// macOS switches a slow tap off (`tapDisabledByTimeout`); switch it back on.
    private func reenable() {
        if let tap { CGEvent.tapEnable(tap: tap, enable: true) }
    }

    public func stop() {
        if let tap {
            CGEvent.tapEnable(tap: tap, enable: false)
            CFMachPortInvalidate(tap)
        }
        if let source { CFRunLoopRemoveSource(CFRunLoopGetMain(), source, .commonModes) }
        tap = nil
        source = nil
    }
}

/// Input Monitoring (59d): the non-prompting check, and the one request. First press of `Allow Input Monitoring…`
/// shows the system prompt (CGRequestListenEventAccess); after that (macOS shows it only once) it opens Privacy &
/// Security → Input Monitoring. Every system call is injectable: tests never prompt.
@MainActor public final class InputMonitoringAccess {
    public struct System {
        public var preflight: () -> Bool
        public var request: () -> Bool
        public var openPane: () -> Void
        public init(preflight: @escaping () -> Bool, request: @escaping () -> Bool, openPane: @escaping () -> Void) {
            self.preflight = preflight
            self.request = request
            self.openPane = openPane
        }

        @MainActor public static let real = System(
            preflight: { CGPreflightListenEventAccess() },
            request: { CGRequestListenEventAccess() },
            openPane: { PermissionPrompts.openPrivacyPane("Privacy_ListenEvent") })
    }

    public static let askedKey = "inputMonitoringAsked"
    private let system: System
    private let defaults: UserDefaults
    private let log: @Sendable (String) -> Void

    public init(system: System = .real, defaults: UserDefaults = .standard, log: @escaping @Sendable (String) -> Void = { _ in }) {
        self.system = system
        self.defaults = defaults
        self.log = log
    }

    public var allowed: Bool { system.preflight() }
    /// The system prompt was shown once already (macOS never shows it twice).
    public var asked: Bool { defaults.bool(forKey: Self.askedKey) }

    public enum Step: Equatable, Sendable { case alreadyAllowed, prompted, openedSettings }

    /// The button / picking a single key. `automatic` (a single key was just chosen) only ever shows the first-time
    /// prompt; it never opens System Settings by itself.
    @discardableResult
    public func request(automatic: Bool = false) -> Step? {
        if system.preflight() { return .alreadyAllowed }
        if !asked {
            defaults.set(true, forKey: Self.askedKey)
            log("permissions: asking for Input Monitoring (a single-key shortcut is set)")
            _ = system.request()
            return .prompted
        }
        if automatic { return nil }
        log("permissions: opening System Settings → Input Monitoring")
        // Fix round S2: ask again first — macOS shows no second prompt, but after a TCC reset (tccutil) the request
        // puts Whisper Dictate back in the Input Monitoring list, so the pane has a switch to turn on.
        _ = system.request()
        system.openPane()
        return .openedSettings
    }
}

/// 59c: macOS's "Press 🌐 key to" setting, read without prompting (CFPreferences of com.apple.HIToolbox).
public enum FnKeySetting {
    public static func read() -> FnUsage {
        CFPreferencesAppSynchronize("com.apple.HIToolbox" as CFString)
        let v = CFPreferencesCopyAppValue("AppleFnUsageType" as CFString, "com.apple.HIToolbox" as CFString)
        return FnUsage((v as? NSNumber)?.intValue)
    }

    /// `Open Keyboard Settings`.
    @MainActor public static func openKeyboardSettings() {
        if let url = URL(string: "x-apple.systempreferences:com.apple.Keyboard-Settings.extension") {
            NSWorkspace.shared.open(url)
        }
    }
}

/// Fix round W2: moments when a key-up can be lost (the tap sees no events while the Mac sleeps, another user's
/// session is active, or the screen is locked). The session feeds `.reset` to the single-key rules then, so a hold
/// take can't record forever waiting for a release it will never see. Centres are injectable (tests post to plain
/// NotificationCenters); nothing here prompts.
@MainActor public final class SystemInterruptions {
    public static let screenLocked = Notification.Name("com.apple.screenIsLocked")
    public static let screenUnlocked = Notification.Name("com.apple.screenIsUnlocked")
    public var onInterrupt: (@MainActor (String) -> Void)? = nil
    /// #59 review: the Mac woke, the screen was unlocked or this session became active again — the key state is
    /// re-read then, so the first press afterwards is seen as a clean press (not lost to a stale `down`).
    public var onResume: (@MainActor (String) -> Void)? = nil
    private let workspace: NotificationCenter
    private let distributed: NotificationCenter
    private var tokens: [(NotificationCenter, any NSObjectProtocol)] = []

    public init(workspace: NotificationCenter? = nil, distributed: NotificationCenter? = nil) {
        self.workspace = workspace ?? NSWorkspace.shared.notificationCenter
        self.distributed = distributed ?? DistributedNotificationCenter.default()
    }

    public var isRunning: Bool { !tokens.isEmpty }

    public func start() {
        guard tokens.isEmpty else { return }
        add(workspace, NSWorkspace.willSleepNotification, "the Mac is going to sleep")
        add(workspace, NSWorkspace.sessionDidResignActiveNotification, "the user session was switched away")
        add(distributed, Self.screenLocked, "the screen was locked")
        add(workspace, NSWorkspace.didWakeNotification, "the Mac woke", resume: true)
        add(workspace, NSWorkspace.sessionDidBecomeActiveNotification, "the user session is active again", resume: true)
        add(distributed, Self.screenUnlocked, "the screen was unlocked", resume: true)
    }

    public func stop() {
        for (c, t) in tokens { c.removeObserver(t) }
        tokens = []
    }

    private func add(_ c: NotificationCenter, _ name: Notification.Name, _ why: String, resume: Bool = false) {
        // queue nil: delivered at once on the posting thread (AppKit posts these on the main thread); anything else
        // hops to the main queue.
        let t = c.addObserver(forName: name, object: nil, queue: nil) { [weak self] _ in
            if Thread.isMainThread {
                MainActor.assumeIsolated { self?.fire(why, resume: resume) }
            } else {
                DispatchQueue.main.async { [weak self] in self?.fire(why, resume: resume) }
            }
        }
        tokens.append((c, t))
    }

    private func fire(_ why: String, resume: Bool) {
        if resume { onResume?(why) } else { onInterrupt?(why) }
    }
}
