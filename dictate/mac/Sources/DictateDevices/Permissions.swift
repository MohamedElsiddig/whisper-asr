// Whisper Dictate (macOS) — TCC state (ported from the spike). The probe calls never prompt
// (AVCaptureDevice.authorizationStatus, AXIsProcessTrusted, CGPreflightPostEventAccess); only the functions in
// `PermissionPrompts` do, and only S3's UI calls them. `PermissionMonitor` polls while something is missing,
// runs AccessWatch (the "Restart Whisper Dictate to finish" flow) and writes
// ~/.local/state/whisper-asr/permissions.json atomically for the console's Dictation card.
import AVFoundation
import IOKit.hid
import AppKit
import ApplicationServices
import DictateCore
import EventKit
import Foundation

public enum MicPermission: String, Sendable {
    case granted, denied, notDetermined = "not_determined"
}

public protocol PermissionProbe: Sendable {
    func microphone() -> MicPermission
    /// AXIsProcessTrusted.
    func accessibility() -> Bool
    /// CGPreflightPostEventAccess (posting ⌘V).
    func postEvent() -> Bool
    /// #59d: CGPreflightListenEventAccess (Input Monitoring, for a single-key shortcut). Never prompts.
    func inputMonitoring() -> Bool
    /// The same permission in four words for permissions.json (the console's Dictation card). Never prompts.
    func inputMonitoringAccess() -> ListenAccess
    /// P5 S4: Apple Calendar (EventKit status, never prompts). `off` = not asked about.
    func calendars() -> CalendarsPermission
}

extension PermissionProbe {
    /// Probes that predate #59 report it allowed (nothing to show).
    public func inputMonitoring() -> Bool { true }
    /// A probe that only answers yes/no can't tell "denied" from "not asked yet".
    public func inputMonitoringAccess() -> ListenAccess { inputMonitoring() ? .granted : .unknown }
    public func calendars() -> CalendarsPermission { .off }
}

/// Input Monitoring as permissions.json words it: `granted | denied | not_determined | unknown`.
public enum ListenAccess: String, Sendable, Equatable {
    case granted
    case denied
    case notDetermined = "not_determined"
    case unknown
}

/// The real probe. None of these prompts. From a shell the answers are the *terminal's* (TCC attributes a
/// child process to its responsible app), so only the launched .app reports its own.
public struct SystemPermissionProbe: PermissionProbe {
    public init() {}

    public func microphone() -> MicPermission {
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: return .granted
        case .notDetermined: return .notDetermined
        case .denied, .restricted: return .denied
        @unknown default: return .denied
        }
    }

    public func accessibility() -> Bool { AXIsProcessTrusted() }
    public func postEvent() -> Bool { CGPreflightPostEventAccess() }
    public func inputMonitoring() -> Bool { CGPreflightListenEventAccess() }

    public func calendars() -> CalendarsPermission {
        switch EKEventStore.authorizationStatus(for: .event) {
        case .fullAccess: return .granted
        case .notDetermined: return .notDetermined
        default: return .denied
        }
    }

    /// CGPreflightListenEventAccess first (the yes the app acts on); when it says no, IOHIDCheckAccess — a check
    /// only, never IOHIDRequestAccess — tells "denied" (switched off in System Settings) from "not asked yet".
    public func inputMonitoringAccess() -> ListenAccess {
        if CGPreflightListenEventAccess() { return .granted }
        return Self.listenAccess(IOHIDCheckAccess(kIOHIDRequestTypeListenEvent))
    }

    static func listenAccess(_ a: IOHIDAccessType) -> ListenAccess {
        switch a {
        case kIOHIDAccessTypeDenied: return .denied
        case kIOHIDAccessTypeUnknown: return .notDetermined
        default: return .unknown          // "granted" here but not to the preflight: say nothing we can't stand by
        }
    }
}

public struct PermissionSnapshot: Equatable, Sendable {
    public var microphone: MicPermission
    public var accessibility: Bool
    public var postEvent: Bool
    /// #59d: Input Monitoring (only matters while a single key is set).
    public var inputMonitoring: Bool
    /// The same, as permissions.json's `input_monitoring` words it (the console's Dictation card).
    public var inputMonitoringAccess: ListenAccess
    /// P5 S4 (#80-5): System Audio Recording has no status API — inferred from the last call (`silent` = Others were
    /// all zero); Calendars from EventKit (`off` = APPLE_CALENDAR is empty). The engine fills them; never prompts.
    public var systemAudio = SystemAudioAccess.unknown
    public var calendars = CalendarsPermission.off

    public init(microphone: MicPermission, accessibility: Bool, postEvent: Bool, inputMonitoring: Bool = true,
                inputMonitoringAccess: ListenAccess? = nil) {
        self.microphone = microphone
        self.accessibility = accessibility
        self.postEvent = postEvent
        self.inputMonitoring = inputMonitoring
        self.inputMonitoringAccess = inputMonitoringAccess ?? (inputMonitoring ? .granted : .unknown)
    }

    public init(_ probe: any PermissionProbe) {
        let access = probe.inputMonitoringAccess()
        self.init(microphone: probe.microphone(), accessibility: probe.accessibility(), postEvent: probe.postEvent(),
                  inputMonitoring: probe.inputMonitoring(), inputMonitoringAccess: access)
    }

    /// ⌘V can be posted (the paster's decision; else "Copied — press ⌘V").
    public var canPaste: Bool { accessibility && postEvent }
}

public enum SystemAudioAccess: String, Equatable, Sendable { case unknown, ok, silent }
public enum CalendarsPermission: String, Equatable, Sendable { case off, granted, denied, notDetermined }

/// Accessibility watcher (spike, owner test 29 Oct): with the switch turned on while the app ran, paste kept
/// failing until a relaunch — macOS hands post-event access to a process only at launch. So: poll AX trust
/// every 1 s while it is false; when it flips to true in this process but post-event access is still false,
/// offer "Restart to finish". Pure state machine.
public struct AccessWatch: Equatable, Sendable {
    public static let restartTitle = "Restart Whisper Dictate to finish"
    public static let restartBody = "macOS applies the Accessibility permission after a restart."

    public struct Step: Equatable, Sendable {
        public var poll: Bool
        public var offerRestart: Bool
        public init(poll: Bool, offerRestart: Bool) {
            self.poll = poll
            self.offerRestart = offerRestart
        }
    }

    /// AX trust was seen false in this process (so a later true is a grant made while running).
    public private(set) var sawUntrusted = false
    /// AX trusted but post-event still denied after an in-process grant: only a relaunch fixes it.
    public private(set) var needsRestart = false
    public private(set) var restartOffered = false

    public init() {}

    /// Feed one reading. `poll`: keep the 1 s timer running. `offerRestart`: show the alert (once per process).
    public mutating func observe(ax: Bool, postEvent: Bool) -> Step {
        guard ax else {
            sawUntrusted = true
            needsRestart = false
            return Step(poll: true, offerRestart: false)
        }
        needsRestart = !postEvent && sawUntrusted
        // Trusted at launch but no post-event access: a relaunch would not change anything, so don't offer one.
        guard needsRestart else { return Step(poll: false, offerRestart: false) }
        let offer = !restartOffered
        restartOffered = true
        return Step(poll: true, offerRestart: offer)        // keep polling: hide the item if access arrives live
    }
}

/// P8.1 item 6 (console 77-3): when APP_URL is another machine, the console's Dictation card shows whether this Mac
/// reaches it and how it signs in. permissions.json carries it as `remote: {reachable, auth}` (the helper publishes it
/// as dictate.json's `remote`). `reachable`: true / false / nil (not known yet); `auth`: "key" | "password" | "open" | nil.
public struct RemoteReport: Equatable, Sendable {
    public var reachable: Bool?
    public var auth: String?

    public init(reachable: Bool?, auth: String?) {
        self.reachable = reachable
        self.auth = auth
    }

    public var json: [String: Any] {
        ["reachable": reachable.map { $0 as Any } ?? NSNull(), "auth": auth.map { $0 as Any } ?? NSNull()]
    }
}

/// ~/.local/state/whisper-asr/permissions.json — `{accessibility, at, input_monitoring, microphone, pid, post_event,
/// restart_needed}` (+ `remote` while APP_URL is another machine). `input_monitoring`: granted | denied | not_determined | unknown (a non-prompting check).
/// `microphone`: granted | denied | not_determined. `accessibility`: granted only when paste works (AX trusted
/// AND post-event access), else denied; `post_event` and `restart_needed` say why. `at`: Unix seconds (like
/// shortcuts.json `written_at`). The helper trusts it only while `pid` is the running app.
public enum PermissionsFile {
    public static func payload(_ s: PermissionSnapshot, restartNeeded: Bool, pid: Int32, at: Double,
                               remote: RemoteReport? = nil) -> [String: Any] {
        var p = base(s, restartNeeded: restartNeeded, pid: pid, at: at)
        if let remote { p["remote"] = remote.json }
        return p
    }

    static func base(_ s: PermissionSnapshot, restartNeeded: Bool, pid: Int32, at: Double) -> [String: Any] {
        ["microphone": s.microphone.rawValue,
         "accessibility": s.canPaste ? "granted" : "denied",
         "post_event": s.postEvent ? "granted" : "denied",
         "input_monitoring": s.inputMonitoringAccess.rawValue,
         "system_audio": s.systemAudio.rawValue,
         "calendars": s.calendars.rawValue,
         "restart_needed": restartNeeded,
         "at": at,
         "pid": Int(pid)]
    }

    public static func encode(_ s: PermissionSnapshot, restartNeeded: Bool, pid: Int32, at: Double,
                              remote: RemoteReport? = nil) -> Data {
        let obj = payload(s, restartNeeded: restartNeeded, pid: pid, at: at, remote: remote)
        var d = (try? JSONSerialization.data(withJSONObject: obj, options: [.sortedKeys])) ?? Data("{}".utf8)
        d.append(0x0A)
        return d
    }

    /// Atomic: temp file 0600 in the same directory, fsync, rename (readers never see half a file).
    public static func write(_ s: PermissionSnapshot, restartNeeded: Bool, path: String = DictatePaths.permissions,
                             pid: Int32 = ProcessInfo.processInfo.processIdentifier,
                             at: Double = Date().timeIntervalSince1970, remote: RemoteReport? = nil) throws(FileError) {
        try AtomicFile.write(encode(s, restartNeeded: restartNeeded, pid: pid, at: at, remote: remote), to: path)
    }
}

/// Polls every `interval` while anything is missing (microphone not granted, AX untrusted, restart pending),
/// writes permissions.json when the state changes (and once at start), and reports the restart offer.
@MainActor public final class PermissionMonitor {
    public private(set) var snapshot: PermissionSnapshot
    public private(set) var watch = AccessWatch()
    /// P5 S4 (#80-5): what the call engine knows. `systemAudio` is inferred from the last call; `calendarsWanted` =
    /// APPLE_CALENDAR is set (else `calendars` reads `off`). Either one changing re-reads at once.
    public var systemAudio = SystemAudioAccess.unknown { didSet { if systemAudio != oldValue { refresh() } } }
    public var calendarsWanted = false { didSet { if calendarsWanted != oldValue { refresh() } } }
    public var onChange: (@MainActor (PermissionSnapshot) -> Void)? = nil
    /// Show "Restart Whisper Dictate to finish" (once per process; S3 waits until the take is idle).
    public var onRestartOffer: (@MainActor () -> Void)? = nil
    /// #59d: the session's own hook (the event tap retries when Input Monitoring is allowed), called before `onChange`.
    public var onChangeInternal: (@MainActor (PermissionSnapshot) -> Void)? = nil
    /// #59d: a single key is set. While it waits for Input Monitoring the monitor polls at `interval`; once allowed
    /// it keeps polling at `slowInterval` so a permission revoked at runtime is noticed (fix round W1).
    public var wantsInputMonitoring: @MainActor () -> Bool = { false }
    /// #59 fix round: called on EVERY refresh (poll tick or not), before `onChange` — the session re-checks the event
    /// tap here (removes it when Input Monitoring was revoked, retries a tap macOS refused to create).
    public var onRefresh: (@MainActor (PermissionSnapshot) -> Void)? = nil
    public var needsRestart: Bool { watch.needsRestart }
    public var isPolling: Bool { timer != nil }
    /// The current poll period (nil = not polling).
    public private(set) var pollInterval: Double? = nil
    /// The low rate used only to watch Input Monitoring while a single key is set and allowed.
    public static let slowInterval = 5.0
    /// permissions.json writes so far (tests).
    public private(set) var writes = 0

    private let probe: any PermissionProbe
    private let path: String?
    private let interval: Double
    private let log: @Sendable (String) -> Void
    private var timer: (any DispatchSourceTimer)? = nil
    private var written: (PermissionSnapshot, Bool, RemoteReport?)? = nil
    /// P8.1 item 6: the remote server's state for the console (nil = APP_URL is this Mac). A change rewrites the file.
    public var remote: RemoteReport? = nil {
        didSet { if remote != oldValue { persist() } }
    }

    /// `path` nil = don't write the file (CLI).
    public init(probe: any PermissionProbe = SystemPermissionProbe(), path: String? = DictatePaths.permissions,
                interval: Double = 1.0, log: @escaping @Sendable (String) -> Void = { _ in }) {
        self.probe = probe
        self.path = path
        self.interval = interval
        self.log = log
        snapshot = PermissionSnapshot(probe)
    }

    public func start() {
        log(Self.line(snapshot))
        refresh()
    }

    public func stop() {
        timer?.cancel()
        timer = nil
        pollInterval = nil
    }

    /// Read now (also after every paste decision and when the first-run sheet asks).
    public func refresh() {
        var now = PermissionSnapshot(probe)
        now.systemAudio = systemAudio
        now.calendars = calendarsWanted ? probe.calendars() : .off
        let changed = now != snapshot
        if changed {
            log(Self.line(now))
            snapshot = now
        }
        onRefresh?(now)
        if changed {
            onChangeInternal?(now)
            onChange?(now)
        }
        let step = watch.observe(ax: now.accessibility, postEvent: now.postEvent)
        if step.offerRestart {
            log("permissions: Accessibility granted but post-event access needs a restart — offering it")
            onRestartOffer?()
        }
        persist()
        let wantsIM = wantsInputMonitoring()
        let fast = step.poll || now.microphone != .granted || (wantsIM && !now.inputMonitoring)
        let want: Double? = fast ? interval : (wantsIM ? max(interval, Self.slowInterval) : nil)
        guard want != pollInterval else { return }
        timer?.cancel()
        timer = nil
        pollInterval = want
        if let want {
            let t = DispatchSource.makeTimerSource(queue: .main)
            t.schedule(deadline: .now() + want, repeating: want)
            t.setEventHandler { [weak self] in MainActor.assumeIsolated { self?.refresh() } }
            t.resume()
            timer = t
        }
    }

    static func line(_ p: PermissionSnapshot) -> String {
        "permissions: microphone=\(p.microphone.rawValue) ax_trusted=\(p.accessibility) post_event=\(p.postEvent) input_monitoring=\(p.inputMonitoring)"
    }

    private func persist() {
        guard let path else { return }
        if let w = written, w.0 == snapshot, w.1 == watch.needsRestart, w.2 == remote { return }
        do {
            try PermissionsFile.write(snapshot, restartNeeded: watch.needsRestart, path: path, remote: remote)
            written = (snapshot, watch.needsRestart, remote)
            writes += 1
        } catch {
            log("permissions: cannot write \(path): \(error.description)")
        }
    }
}

/// The calls that DO prompt or open System Settings. Only S3's UI (first-run sheet, menu) may call them, and
/// only from the launched .app (never from a shell, or TCC attributes the prompt to the terminal).
@MainActor public enum PermissionPrompts {
    public static func requestMicrophone(_ done: @escaping @MainActor @Sendable (Bool) -> Void) {
        AVCaptureDevice.requestAccess(for: .audio) { ok in
            DispatchQueue.main.async { MainActor.assumeIsolated { done(ok) } }
        }
    }

    public static func promptAccessibility() {
        let key = "AXTrustedCheckOptionPrompt"          // kAXTrustedCheckOptionPrompt
        _ = AXIsProcessTrustedWithOptions([key: true] as CFDictionary)
        _ = CGRequestPostEventAccess()
    }

    /// `Privacy_Microphone`, `Privacy_Accessibility`, …
    public static func openPrivacyPane(_ anchor: String) {
        if let url = URL(string: "x-apple.systempreferences:com.apple.preference.security?\(anchor)") {
            NSWorkspace.shared.open(url)
        }
    }
}

/// "Restart Whisper Dictate to finish": open a new instance of this bundle (`--relaunched-from <pid>`, so its
/// single-instance guard waits for this one), then quit. `beforeLaunch` must
/// release the hot keys (the new instance registers them); `failed` re-registers them and keeps running.
@MainActor public enum Relauncher {
    public static func relaunch(beforeLaunch: @MainActor () -> Void, failed: @escaping @MainActor @Sendable (String) -> Void,
                                log: @escaping @Sendable (String) -> Void) {
        let url = Bundle.main.bundleURL
        guard url.pathExtension == "app" else { failed("not running from an .app bundle"); return }
        log("relaunch: opening a new instance of \(url.path)")
        beforeLaunch()
        let cfg = NSWorkspace.OpenConfiguration()
        cfg.createsNewApplicationInstance = true
        cfg.activates = false
        // The new instance starts while this one still holds the single-instance lock: it waits for this pid.
        cfg.arguments = [SingleInstance.relaunchFlag, String(ProcessInfo.processInfo.processIdentifier)]
        NSWorkspace.shared.openApplication(at: url, configuration: cfg) { app, error in
            let pid = app.map { String($0.processIdentifier) } ?? "?"
            let message = error.map { "\($0.localizedDescription)" }
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    if let message {
                        log("relaunch: failed: \(message) — staying up")
                        failed(message)
                        return
                    }
                    log("relaunch: new pid \(pid) — quitting")
                    NSApp.terminate(nil)
                }
            }
        }
    }
}
