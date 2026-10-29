// Whisper Dictate (macOS) — what every window reads: one observable snapshot of the take, the connection, the
// permissions, the shortcuts and the devices, filled by the app from its DeviceSession (and by `--render-ui`
// from sample data). Views never touch the session; they call `actions`.
import DictateCore
import DictateDevices
import Foundation
import Observation

/// What a window can ask the app to do. Every closure defaults to a no-op (screenshots, tests).
@MainActor public struct DictateActions {
    public var startDictation: () -> Void = {}
    public var startTranslation: () -> Void = {}
    public var cancel: () -> Void = {}
    public var testConnection: () -> Void = {}
    public var openSettings: (SettingsPage) -> Void = { _ in }
    public var openConsole: () -> Void = {}
    public var showSettingsFile: () -> Void = {}
    public var requestMicrophone: () -> Void = {}
    public var openPrivacy: (_ anchor: String) -> Void = { _ in }
    public var openAccessibility: () -> Void = {}
    public var restart: () -> Void = {}
    public var setShortcut: (_ name: TakeMode, _ storage: String) -> String? = { _, _ in nil }
    public var resetShortcuts: () -> Void = {}
    public var setMode: (ShortcutMode) -> Void = { _ in }
    /// Shortcut recording: the app releases its hot keys while a field listens (so ⌃⌥D can be typed into it).
    public var pauseHotKeys: (Bool) -> Void = { _ in }
    public var closePermissions: () -> Void = {}
    /// GS-5: the console's System → Wording (the text model is chosen there).
    public var openWording: () -> Void = {}
    /// GS-5: re-read the text model and the GPU sharing policy from the app (Settings → Clean up opens).
    public var refreshCleanup: () -> Void = {}
    /// GS-5: the app's one GPU sharing policy (`PUT /api/gpu-share`), shared with System → Wording.
    public var setGpuPolicy: (GpuPolicy) -> Void = { _ in }
    public init() {}
}

@MainActor @Observable public final class DictateModel {
    public var phase: TakePhase = .idle
    public var mode: TakeMode = .dictate
    public var connection: ConnectionState = .unknown
    public var permissions = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true)
    public var needsRestart = false
    public var waitingForAccessibility = false
    public var shortcuts = ShortcutsState()
    public var chordStatuses: [ChordStatus] = []
    public var config = DictateConfig()
    public var configError: String? = nil
    public var devices: [InputDevice] = []
    public var lastText = ""
    public var version = "dev"
    /// Settings' selected page.
    public var page: SettingsPage = .general
    /// GS-5 Settings → Clean up: the app's text model (nil = not read yet) and its GPU sharing policy (nil = unknown).
    public var textModel: TextModelStatus? = nil
    public var gpuPolicy: GpuPolicy? = nil
    /// The last GPU sharing change was refused or the app did not answer.
    public var gpuPolicyError: String? = nil

    @ObservationIgnored public var actions = DictateActions()
    @ObservationIgnored public let settings: SettingsModel

    public init(settings: SettingsModel) { self.settings = settings }

    public var takeLive: Bool { phase.isLive }

    /// The hot keys changed (registration, chords, or only the mode — from the menu, Settings or shortcuts.json):
    /// every window reads `shortcuts` from here, so an open Settings window follows at once (GS-5 owner bug).
    public func follow(_ hotkeys: HotKeyCenter) {
        if chordStatuses != hotkeys.statuses { chordStatuses = hotkeys.statuses }
        if shortcuts != hotkeys.shortcuts { shortcuts = hotkeys.shortcuts }
    }

    /// The text model's name for the pill (`Cleaning up… · gemma-4-26b`), when the app told us.
    public var textModelName: String? {
        if case let .ready(model, _) = textModel { return model }
        return nil
    }

    public var dictateChord: Chord { shortcuts.resolved().dictate }
    public var translateChord: Chord? { shortcuts.resolved().translate }

    func problem(_ name: String) -> String? {
        guard let s = chordStatuses.first(where: { $0.name == name }) else { return nil }
        if name == "translate", s.chord.isEmpty { return s.message.isEmpty ? nil : "not registered" }
        return ShortcutCapture.registrationMessage(registered: s.registered, status: s.status, display: s.display)
            .map { _ in s.status == HotKeyCenter.existsErr ? "used by another app" : "not registered" }
    }

    /// The registration problem of a shortcut, worded for Settings → Shortcuts (nil = it works).
    public func shortcutProblem(_ name: TakeMode) -> String? {
        guard let s = chordStatuses.first(where: { $0.name == name.rawValue }) else { return nil }
        if name == .translate, s.chord.isEmpty, !s.message.isEmpty {
            return "Not registered: it is the same key as Dictate."
        }
        return ShortcutCapture.registrationMessage(registered: s.registered, status: s.status, display: s.display)
    }

    public var header: StatusHeader {
        var i = StatusHeader.Input()
        i.phase = phase
        i.connection = connection
        i.appURL = config.appURL
        i.permissions = permissions
        i.needsRestart = needsRestart
        i.dictate = dictateChord.display
        i.translate = translateChord?.display ?? "—"
        i.dictateProblem = problem("dictate")
        i.translateProblem = problem("translate")
        i.mode = shortcuts.mode
        i.target = config.translateTarget
        i.configError = configError
        i.cleanup = config.cleanup
        i.cleanupStyle = config.cleanupStyle
        switch textModel {
        case .noModel, .cloud: i.cleanupNoModel = true
        default: i.cleanupNoModel = false
        }
        return StatusHeader.make(i)
    }

    public var permissionsContent: PermissionsContent {
        var i = PermissionsContent.Input()
        i.permissions = permissions
        i.waitingForAccessibility = waitingForAccessibility
        i.needsRestart = needsRestart
        i.takeLive = takeLive
        i.dictateChord = dictateChord.display
        i.bubble = config.showMicBubble
        return PermissionsContent.make(i)
    }

    public var permissionsNeedAttention: Bool {
        StatusHeader.permissionsNeedAttention(permissions, needsRestart: needsRestart)
    }

    /// `App: 127.0.0.1:9000 · connected` (55d footer).
    public var connectionFooter: (text: String, ok: Bool) {
        let hp = UIText.hostPort(config.appURL)
        switch connection {
        case .connected: return ("App: \(hp) · connected", true)
        case .wrongPassword: return ("App: \(hp) · wrong password", false)
        case .unreachable: return ("App: \(hp) · not answering", false)
        case .http: return ("App: \(hp) · error", false)
        case .checking, .unknown: return ("App: \(hp) · checking…", false)
        }
    }
}

/// GS-5 fix round (review W1): when the app's text model / GPU policy is read, and which answers are kept.
public enum CleanupInfoRefresh {
    /// On a connection change: only when the app comes back (not → connected) and clean-up is in use. A connected
    /// app's latency changes on every 30 s poll; that alone never reads anything.
    public static func onConnection(from old: ConnectionState, to new: ConnectionState, cleanup: CleanupMode) -> Bool {
        !old.isConnected && new.isConnected && cleanup != .off
    }

    /// On a dictate.conf change: clean-up was just turned on.
    public static func onConfig(from old: DictateConfig, to new: DictateConfig) -> Bool {
        old.cleanup == .off && new.cleanup != .off
    }
}

/// Orders GPU sharing reads and writes: a GET answer that started before (or while) a PUT is pending is dropped, so
/// the value shown at once on a change is never flipped back by an older read.
@MainActor public final class GpuPolicySync {
    private var writes = 0
    private var pending = 0
    public init() {}

    /// A read starts: the token to hand back with its answer (-1 = a write was pending: never kept, the server may
    /// have answered before applying it).
    public func beginRead() -> Int { pending > 0 ? -1 : writes }
    /// Keep a read's answer? Only when it started with no write pending, none started since, and none is pending.
    public func accept(read token: Int) -> Bool { token >= 0 && token == writes && pending == 0 }
    public func beginWrite() { writes += 1; pending += 1 }
    public func endWrite() { pending = max(0, pending - 1) }
}
