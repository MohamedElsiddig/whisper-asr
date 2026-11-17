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
    /// P8.1 item 3: Edit Selection by Voice (the menu).
    public var startEdit: () -> Void = {}
    /// P8.1 item 4: Ask Assistant (the menu).
    public var startAssistant: () -> Void = {}
    public var cancel: () -> Void = {}
    public var testConnection: () -> Void = {}
    /// #77-6: the header's `Test…` — opens Settings → Server and runs its Test.
    public var testServer: () -> Void = {}
    /// #77-9: the certificate window for the current server (Review… on the row, a Test line, the menu, the pill).
    public var reviewCertificate: () -> Void = {}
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
    /// GS-5: the console's System → Text model (the text model is chosen there).
    public var openWording: () -> Void = {}
    /// #73-5: the console's Tone per app rules (Settings → Clean up, Style = Per app).
    public var openTonePerApp: () -> Void = {}
    /// GS-5: re-read the text model and the GPU sharing policy from the app (Settings → Clean up opens).
    public var refreshCleanup: () -> Void = {}
    /// GS-5: the app's one GPU sharing policy (`PUT /api/gpu-share`), shared with System → Text model.
    public var setGpuPolicy: (GpuPolicy) -> Void = { _ in }
    /// #59d: `Allow Input Monitoring…` (the first time the system prompt, then System Settings).
    public var requestInputMonitoring: () -> Void = {}
    /// #59c: `Open Keyboard Settings` (the 🌐 key setting).
    public var openKeyboardSettings: () -> Void = {}
    /// #59c: re-read macOS's "Press 🌐 key to" (Settings opens, the app becomes active).
    public var refreshFnUsage: () -> Void = {}
    /// Clean up refresh (owner bug, #59 round): the Clean up page is on screen in a visible Settings window.
    public var cleanupPageVisible: (Bool) -> Void = { _ in }
    /// #61a: the Text model pop-up opened (its LM Studio / Ollama lists are asked now, never on page load).
    public var textModelMenuOpened: () -> Void = {}
    /// #61a: the pop-up closed (poll-driven list reads resume).
    public var textModelMenuClosed: () -> Void = {}
    /// #61a: `Refresh List` (skips the app's 60 s detection cache).
    public var refreshTextModels: () -> Void = {}
    /// #61a: a pick from the pop-up — saved at once (`PUT /api/textmodel`, app-wide).
    public var setTextModel: (TextModelChoice) -> Void = { _ in }
    // P5 S4 calls. The prompt's four answers, the consent notice's `I understand` (acknowledges, then records), the
    // menu's `Record a call`, the call pill's buttons, and the pending-call rows (by `PendingCall.id`).
    public var recordCall: () -> Void = {}
    public var promptAnswer: (CallAnswer) -> Void = { _ in }
    public var acknowledgeAndRecord: () -> Void = {}
    public var stopCall: () -> Void = {}
    public var keepCall: () -> Void = {}
    public var addMark: () -> Void = {}
    public var retryCall: (_ id: String) -> Void = { _ in }
    public var revealCall: (_ id: String) -> Void = { _ in }
    public var deleteCall: (_ id: String) -> Void = { _ in }
    /// The `Upload failed` pill's × (the call stays in Calls Not Uploaded).
    public var dismissCall: () -> Void = {}
    /// The Calls page's `Allow Calendars…` (the only place the Calendars prompt may appear).
    public var requestCalendars: () -> Void = {}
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
    /// #59 fix round (owner): a one-line note under a shortcut row (`Single keys work best as Hold to talk — mode
    /// changed.`); cleared by the next shortcut or mode change.
    public var shortcutNotes: [TakeMode: String] = [:]
    /// #59c: macOS's "Press 🌐 key to" setting (read when Settings opens and on app activation).
    public var fnUsage: FnUsage = .doNothing
    /// #61a: the whole `GET /api/textmodel` answer (nil = not read, or it could not be read: see `textModel`).
    public var textModelInfo: TextModelInfo? = nil
    /// #61a: the LM Studio / Ollama lists, as last asked (`GET /api/textmodel/models`).
    public var textModelLists: [String: TextModelListState] = [:]
    /// #61a: saving / saved (4 s) / refused.
    public var textModelPhase: TextModelPhase = .idle
    /// #61a: when this Mac's current clean-up started (the "Loading into LM Studio… 4 s" line counts from it).
    public var cleaningUpSince: Date? = nil
    /// P8.1 item 5: the console's master Live preview switch (`GET /v1/dictations/preview/status`, or what the last
    /// take's open said); nil = unknown. Off greys Settings → Recording → Show words while speaking.
    public var previewMaster: Bool? = nil
    /// P8.1 item 4: the console's Assistant switch (`GET /api/dictation/assistant` → `settings.enabled`, or a `409
    /// assistant_off`); nil = unknown (shown). Off hides the Ask assistant row, chip and menu item.
    public var assistantEnabled: Bool? = nil

    /// P8.1 item 6: what signs in to the server (a `wak_` key, the console password, none). The app sets it from
    /// the stored secret (`CredentialKind.of(secret:)`); it decides the wording of a refused sign-in.
    public var credential: CredentialKind = .password
    /// P5 S4: the call state machine's state, the live You / Others levels (0...1 for the bars) while recording, the
    /// calls kept on disk, the Apple calendars to choose from, and whether the default worker is a cloud one (its
    /// name: the consent line says the audio leaves the Mac), nil = local or unknown.
    public var call: CallMachine.State = .idle
    public var youLevel: Float = 0
    public var othersLevel: Float = 0
    public var pendingCalls: [PendingCall] = []
    public var calendars: [CalendarChoice] = []
    public var jobsCloudName: String? = nil
    /// P9's one-time notice is not acknowledged yet (`GET /api/consent`): the prompt's button reads `Record…`.
    public var callConsentNeeded = false
    /// When each ⚑ Mark was added (epoch s), for `Mark 3 added` in the pill.
    public var callMarks: [Double] = []
    /// The calendar event the machine matched (its time range joins the prompt line).
    public var callEvent: MeetingEvent? = nil
    /// The sign-in is a `wak_` key, which `/api/*` refuses: Record is disabled (`Calls need the console password`).
    public var callsBlockedByKey: Bool { credential == .key }
    /// P8.1 item 6: the last `GET /v1/dictate/state` (the connection monitor's poll); nil = an older app or not read.
    public var serverState: ServerState? = nil
    /// P8.1 item 6 (#77-13): false when this Mac signs in with a key — Settings → Clean up shows the text model and
    /// GPU sharing read-only, and the text model list is never fetched. Set by the Clean up read (`TextModelLoader`).
    public var canChangeSettings = true
    /// Plan §2.6: Launch at login is a Login Item waiting for the owner's approval in System Settings.
    public var loginItemNeedsApproval = false
    /// #77-11: `Step 2 of 2` in the permissions window's lead line after the first-run Connect step (nil = today).
    public var firstRunStep: String? = nil
    /// The server this window talks about (address + what signs in).
    public var server: ServerContext { ServerContext(appURL: config.appURL, credential: credential) }

    /// P8.1 item 6: Settings → Server's model and its Test (the app and `--render-p77` set them; nil = no Server page
    /// content, e.g. older render modes).
    @ObservationIgnored public var serverSettings: ServerSettings? = nil
    @ObservationIgnored public var serverTest: ServerTestRunner? = nil

    @ObservationIgnored public var actions = DictateActions()
    @ObservationIgnored public let settings: SettingsModel

    public init(settings: SettingsModel) { self.settings = settings }

    public var takeLive: Bool { phase.isLive }

    /// #61a: the Text model pop-up, its menu and its status line.
    public var textModelPopup: TextModelPopupContent {
        TextModelPicker.popup(status: textModel, info: textModelInfo, lists: textModelLists, phase: textModelPhase)
    }
    public var textModelMenu: [TextModelMenuEntry] {
        TextModelPicker.menu(info: textModelInfo, lists: textModelLists, phase: textModelPhase)
    }
    public var textModelLine: TextModelLine {
        TextModelPicker.line(status: textModel, info: textModelInfo, lists: textModelLists, phase: textModelPhase,
                             cleaningUpSince: cleaningUpSince)
    }

    /// The take moved on: remember when a clean-up started (and forget it once it ended).
    public func noteTakePhase(_ p: TakePhase, now: Date = Date()) {
        if p == .cleaningUp { if cleaningUpSince == nil { cleaningUpSince = now } } else if cleaningUpSince != nil {
            cleaningUpSince = nil
        }
    }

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

    /// #59: the shortcuts as listened for (a chord or a single key).
    public var dictateShortcut: Shortcut { shortcuts.resolvedShortcuts().dictate }
    public var translateShortcut: Shortcut? { shortcuts.resolvedShortcuts().translate }
    /// P8.1 item 3: the Edit selection shortcut (nil = not registered: it clashes).
    public var editShortcut: Shortcut? { shortcuts.resolvedShortcuts().edit }
    /// P8.1 item 4: the Ask assistant shortcut (nil = not registered: it clashes).
    public var assistantShortcut: Shortcut? { shortcuts.resolvedShortcuts().assistant }
    /// The assistant row / chip / menu item show (the console did not turn it off).
    public var showsAssistant: Bool { assistantEnabled != false }
    /// The single key that needs Input Monitoring (Dictate's, else Translate's, else Edit's).
    public var singleKey: SingleKey? {
        dictateShortcut.single ?? translateShortcut?.single ?? editShortcut?.single
            ?? (showsAssistant ? assistantShortcut?.single : nil)
    }
    /// 59d: a single key is set and Input Monitoring is off.
    public var inputMonitoringMissing: Bool { singleKey != nil && !permissions.inputMonitoring }

    func problem(_ name: String) -> String? {
        guard let s = chordStatuses.first(where: { $0.name == name }) else { return nil }
        if s.single { return nil }                          // #59d: shown as Input Monitoring, not as a refusal
        if name != "dictate", s.chord.isEmpty { return s.message.isEmpty ? nil : "not registered" }
        return ShortcutCapture.registrationMessage(registered: s.registered, status: s.status, display: s.display)
            .map { _ in s.status == HotKeyCenter.existsErr ? "used by another app" : "not registered" }
    }

    /// The registration problem of a shortcut, worded for Settings → Shortcuts (nil = it works).
    public func shortcutProblem(_ name: TakeMode) -> String? {
        if name == .translate, let c = shortcuts.translateSingleConflict { return c }      // 59e
        if name == .edit, let c = shortcuts.editSingleConflict { return c }
        if name == .assistant, let c = shortcuts.assistantSingleConflict { return c }
        guard let s = chordStatuses.first(where: { $0.name == name.rawValue }) else { return nil }
        if s.single { return nil }
        if name == .translate, s.chord.isEmpty, !s.message.isEmpty {
            return "Not registered: it is the same key as Dictate."
        }
        if name == .edit || name == .assistant, s.chord.isEmpty, !s.message.isEmpty {
            return "Not registered: it is the same key as another shortcut."
        }
        return ShortcutCapture.registrationMessage(registered: s.registered, status: s.status, display: s.display)
    }

    public var header: StatusHeader {
        var i = StatusHeader.Input()
        i.phase = phase
        i.connection = connection
        i.appURL = config.appURL
        i.credential = credential
        i.permissions = permissions
        i.needsRestart = needsRestart
        i.dictate = dictateShortcut.display
        i.translate = translateShortcut?.display ?? "—"
        i.dictateSingle = dictateShortcut.single
        i.translateSingle = translateShortcut?.single
        i.inputMonitoring = permissions.inputMonitoring
        i.fnUsage = fnUsage
        i.dictateProblem = problem("dictate")
        i.translateProblem = problem("translate")
        i.edit = editShortcut?.display ?? "—"
        i.editSingle = editShortcut?.single
        i.editProblem = problem("edit")
        i.assistant = assistantShortcut?.display ?? "—"
        i.assistantSingle = assistantShortcut?.single
        i.assistantProblem = problem("assistant")
        i.assistantEnabled = showsAssistant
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
        i.dictateChord = dictateShortcut.display
        i.dictateSingle = dictateShortcut.single
        i.mode = shortcuts.mode
        i.singleKey = singleKey
        i.bubble = config.showMicBubble
        i.step = firstRunStep
        return PermissionsContent.make(i)
    }

    public var permissionsNeedAttention: Bool {
        StatusHeader.permissionsNeedAttention(permissions, needsRestart: needsRestart, singleKey: singleKey != nil)
    }

    /// `App: 127.0.0.1:9000 · connected` (55d footer).
    public var connectionFooter: (text: String, ok: Bool) {
        let hp = UIText.hostPort(config.appURL)
        switch connection {
        case .connected: return ("App: \(hp) · connected", true)
        case .signInRefused: return ("App: \(hp) · \(server.refusedNeedsPairing ? "sign-in refused" : "wrong password")", false)
        case .certificateChanged: return ("App: \(hp) · certificate changed", false)
        case .approveCertificate: return ("App: \(hp) · certificate not approved", false)
        case .passwordBlocked: return ("App: \(hp) · password not sent", false)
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

/// Orders GPU sharing reads and writes. A GET answer that started before (or while) a PUT is pending is dropped, so
/// the value shown at once on a change is never flipped back by an older read. PUT replies are ordered too (#59 round,
/// review of GS-5): only the reply to the LATEST write is applied; an older reply is dropped. When the latest write
/// fails — or an older reply arrives after the latest one already finished (the app may have applied them out of
/// order) — the value is re-read from the app instead of being put back to a `before` that may be stale.
@MainActor public final class GpuPolicySync {
    private var writes = 0
    private var pending = 0
    private var finished = 0
    public init() {}

    /// A read starts: the token to hand back with its answer (-1 = a write was pending: never kept, the server may
    /// have answered before applying it).
    public func beginRead() -> Int { pending > 0 ? -1 : writes }
    /// Keep a read's answer? Only when it started with no write pending, none started since, and none is pending.
    public func accept(read token: Int) -> Bool { token >= 0 && token == writes && pending == 0 }

    /// A write starts: its id (hand it back with the reply).
    @discardableResult
    public func beginWrite() -> Int { writes += 1; pending += 1; return writes }

    /// What to do with a PUT reply.
    public enum Reply: Equatable, Sendable {
        /// The latest write was accepted: show this value.
        case show(GpuPolicy)
        /// The latest write failed: show why and re-read the app's value (never a stale `before`).
        case failed(String, reread: Bool)
        /// An older write's reply while a newer one is still pending: drop it (the newer one decides).
        case drop
        /// An older write's reply after the newest already finished: drop it, but re-read (the order the app applied
        /// them in is unknown).
        case reread
    }

    /// Settle write `id` with its answer.
    public func finishWrite(_ id: Int, _ answer: AppClient.GpuPolicyAnswer) -> Reply {
        pending = max(0, pending - 1)
        let latest = id == writes
        if !latest {
            return finished == writes ? .reread : .drop
        }
        finished = id
        switch answer {
        case let .set(p): return .show(p)
        case .wrongPassword: return .failed("Couldn't change it — wrong password (Settings → Server).", reread: true)
        case .failed: return .failed("Couldn't change it — Whisper ASR didn't accept the change.", reread: true)
        }
    }

    /// Kept for the GS-5 tests: a write ended without looking at its answer.
    public func endWrite() { pending = max(0, pending - 1) }
}

/// Owner bug (#59 round): Settings → Clean up's text model row follows a change made in the console. Besides the
/// GS-5 triggers, the app's text model / GPU policy is re-read when the Settings window becomes key, and every
/// `interval` seconds while the Clean up page is on screen in a visible window — never while it is hidden or closed.
@MainActor public final class CleanupPoller {
    public static let defaultInterval = 10.0
    /// Starts a repeating timer and returns its cancel (injectable: tests tick by hand).
    public typealias Schedule = @MainActor (_ interval: Double, _ tick: @escaping @MainActor () -> Void) -> (@MainActor () -> Void)

    public let interval: Double
    private let refresh: @MainActor () -> Void
    private let schedule: Schedule
    private var cancel: (@MainActor () -> Void)? = nil
    public private(set) var pageVisible = false
    public private(set) var windowVisible = false
    public var isPolling: Bool { cancel != nil }

    public init(interval: Double = CleanupPoller.defaultInterval, schedule: @escaping Schedule,
                refresh: @escaping @MainActor () -> Void) {
        self.interval = interval
        self.schedule = schedule
        self.refresh = refresh
    }

    /// The Clean up page appeared / disappeared (page switch).
    public func page(visible: Bool) {
        pageVisible = visible
        sync()
    }

    /// The Settings window was shown / closed or miniaturised.
    public func window(visible: Bool) {
        windowVisible = visible
        sync()
    }

    /// The Settings window became key (came to the front): read now when the Clean up page is showing.
    public func windowBecameKey() {
        windowVisible = true
        if pageVisible { refresh() }
        sync()
    }

    private func sync() {
        let want = pageVisible && windowVisible
        if want, cancel == nil {
            cancel = schedule(interval) { [weak self] in
                guard let self, self.pageVisible, self.windowVisible else { return }
                self.refresh()
            }
        } else if !want, let c = cancel {
            c()
            cancel = nil
        }
    }
}

/// The Clean up page's reads and writes against the app, ordered by one `GpuPolicySync` (owner bug + review of GS-5,
/// #59 round). `refresh` = GET text model + GET GPU policy (the policy only when no write is pending or started since);
/// `setGpuPolicy` = PUT shown at once, only the LATEST write's reply is applied, and a failure or an out-of-order
/// reply re-reads the app (never puts back a stale `before`). Both return their task (tests await it).
///
/// #61a: the text model gets the same rules through its own `TextModelSync`: a GET that started before or during a
/// pick never overwrites it, only the latest pick's reply is applied, a refusal re-reads the app. The saved local
/// source's list is asked while the page is on screen (the status line: loaded · context); both local lists when the
/// menu opens; `Refresh List` skips the app's 60 s cache.
@MainActor public final class CleanupInfoLoader {
    public let sync = GpuPolicySync()
    public let textSync = TextModelSync()
    /// The Clean up page is on screen (only then is the saved source's list asked on a refresh).
    public var pageVisible = false
    /// Review W2: the pop-up's menu is open — a poll never re-asks a list then (the open menu is not rebuilt under
    /// the pointer); the lists asked by the opening itself still fill it in.
    public private(set) var menuOpen = false
    /// A one-shot timer (`Saved — …` for 4 s). Injectable: tests fire by hand.
    public typealias After = @MainActor (_ seconds: Double, _ fire: @escaping @MainActor () -> Void) -> Void
    private weak var model: DictateModel?
    private let client: @MainActor () -> AppClient?
    private let log: @MainActor (String) -> Void
    private let after: After
    private var listGen: [String: Int] = [:]
    /// Delta W-c: the generation of the list read still running per source (a plain poll never starts a second).
    private var listRunning: [String: Int] = [:]
    private var savedTicket = 0

    public init(model: DictateModel, client: @escaping @MainActor () -> AppClient?,
                log: @escaping @MainActor (String) -> Void = { _ in },
                after: After? = nil) {
        self.model = model
        self.client = client
        self.log = log
        self.after = after ?? { seconds, fire in
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: UInt64(seconds * 1_000_000_000))
                fire()
            }
        }
    }

    /// `listSaved`: also ask the saved local source's list when the page is on screen (Refresh List asks both itself).
    /// `keepOnFailure`: an unreadable answer leaves the shown choice as it is (QA-2: a pick that got no answer keeps
    /// the saved model in the pop-up, spec ER).
    @discardableResult
    public func refresh(listSaved: Bool = true, keepOnFailure: Bool = false) -> Task<Void, Never>? {
        guard model != nil, let client = client() else { return nil }
        let token = sync.beginRead()
        let textToken = textSync.beginRead()
        return Task { [weak self] in
            async let status = client.textModelInfo()
            async let policy = client.gpuPolicy()
            async let stateRead = client.dictateState()
            let (t, p, st) = await (status, policy, stateRead)
            guard let self, let model = self.model else { return }
            // #77-13: a key can read the text model and GPU policy but never change them; an older app (no state route)
            // is judged by its own answers to the writes, as before.
            if let s = st.state {
                if model.canChangeSettings != s.canChangeSettings { model.canChangeSettings = s.canChangeSettings }
                if model.serverState != s { model.serverState = s }
            } else if case .notSupported = st, !model.canChangeSettings {
                model.canChangeSettings = true
            }
            // #61a: a pick started meanwhile (or is pending): its answer wins over this older read.
            let keep: Bool = { if keepOnFailure, case .unknown = t { return true } else { return false } }()
            if !keep, self.textSync.accept(read: textToken) { self.apply(t) }
            // A PUT started meanwhile (or is pending): its value wins over this older read.
            if self.sync.accept(read: token), model.gpuPolicy != p { model.gpuPolicy = p }
            if listSaved, self.pageVisible, !self.menuOpen, case let .info(i) = t, i.source == "lmstudio" || i.source == "ollama" {
                await self.list(i.source)?.value
            }
        }
    }

    private func apply(_ read: TextModelRead) {
        guard let model else { return }
        let status = read.status
        if model.textModel != status { model.textModel = status }
        let info: TextModelInfo? = { if case let .info(i) = read { return i } else { return nil } }()
        if model.textModelInfo != info { model.textModelInfo = info }
    }

    /// The page appeared / disappeared. A refusal shown last time is not news any more.
    public func page(visible: Bool) {
        pageVisible = visible
        if visible, let model, case .refused = model.textModelPhase { model.textModelPhase = .idle }
    }

    /// Ask one local source's list (the app's detection). Only the latest answer per source is kept.
    @discardableResult
    /// `refresh` = Refresh List (skips the app's cache), `showLoading` = the menu just opened. A plain poll (both
    /// false) keeps what is on screen — the list, or a `.failed` line — and never starts while a read for that source
    /// is still running (review W2 / delta W-c).
    public func list(_ source: String, refresh: Bool = false, showLoading: Bool = false) -> Task<Void, Never>? {
        guard let model, let client = client() else { return nil }
        // #77-13: with a key the model list (`/api/textmodel/models`) is not fetched at all.
        guard model.canChangeSettings else { return nil }
        let plain = !refresh && !showLoading
        if plain, listRunning[source] != nil { return nil }
        let gen = (listGen[source] ?? 0) + 1
        listGen[source] = gen
        listRunning[source] = gen
        let current = model.textModelLists[source]
        if !plain || current == nil { model.textModelLists[source] = .loading(previous: current?.probe) }
        return Task { [weak self] in
            let answer = await client.textModelList(source: source, refresh: refresh)
            guard let self else { return }
            if self.listRunning[source] == gen { self.listRunning[source] = nil }
            guard let model = self.model, self.listGen[source] == gen else { return }
            let now: TextModelListState
            switch answer {
            case let .probe(p): now = .ready(p)
            case let .failed(why):
                now = .failed(why)
                self.log("settings: the \(source) model list could not be read (\(why))")
            }
            if model.textModelLists[source] != now { model.textModelLists[source] = now }
        }
    }

    /// The pop-up opened: both local lists (cached by the app for 60 s).
    @discardableResult
    public func menuOpened() -> Task<Void, Never>? {
        menuOpen = true
        let a = list("lmstudio", showLoading: true), b = list("ollama", showLoading: true)
        return Task { await a?.value; await b?.value }
    }

    public func menuClosed() { menuOpen = false }

    /// `Refresh List`: the lists without the app's cache, and the saved choice again.
    @discardableResult
    public func refreshList() -> Task<Void, Never>? {
        let a = list("lmstudio", refresh: true), b = list("ollama", refresh: true), c = refresh(listSaved: false)
        return Task { await a?.value; await b?.value; await c?.value }
    }

    /// A pick: shown at once (`Saving…`), written with `PUT /api/textmodel`; `Saved — …` for 4 s, or `Not saved — …`
    /// with the app's model back in the pop-up.
    @discardableResult
    public func setTextModel(_ choice: TextModelChoice) -> Task<Void, Never>? {
        guard let model, let client = client() else { return nil }
        let info = model.textModelInfo
        if let info, info.isCurrent(choice), model.textModelPhase == .idle { return nil }
        let name = TextModelPicker.name(choice, info: info)
        let still = info?.displayName ?? ""
        model.textModelPhase = .saving(choice, name: name)
        let id = textSync.beginWrite()
        return Task { [weak self] in
            let answer = await client.setTextModel(choice)
            guard let self, let model = self.model else { return }
            switch self.textSync.finishWrite(id, answer, still: still) {
            case let .show(now):
                self.apply(.info(now))
                model.textModelPhase = .saved(name: name)
                self.log("settings: text model is now \(now.source)")
                self.savedTicket += 1
                let ticket = self.savedTicket
                self.after(TextModelPicker.savedSeconds) { [weak self] in
                    guard let self, let model = self.model, self.savedTicket == ticket,
                          case .saved = model.textModelPhase else { return }
                    model.textModelPhase = .idle
                }
                if now.source == "lmstudio" || now.source == "ollama" { await self.list(now.source)?.value }
            case let .failed(why):
                model.textModelPhase = .refused(why)
                self.log("settings: text model change refused or unanswered — re-reading")
                // no answer: if the re-read fails too, the pop-up stays on the saved model (spec ER)
                let noAnswer: Bool = { if case .noAnswer = why { return true } else { return false } }()
                await self.refresh(keepOnFailure: noAnswer)?.value
            case .drop:
                self.log("settings: text model reply for an older pick dropped")
            case .reread:
                self.log("settings: text model reply for an older pick came last — re-reading")
                await self.refresh()?.value
            }
        }
    }

    @discardableResult
    public func setGpuPolicy(_ p: GpuPolicy) -> Task<Void, Never>? {
        guard let model, model.gpuPolicy != p, let client = client() else { return nil }
        model.gpuPolicy = p
        model.gpuPolicyError = nil
        let id = sync.beginWrite()
        return Task { [weak self] in
            let answer = await client.setGpuPolicy(p)
            guard let self, let model = self.model else { return }
            switch self.sync.finishWrite(id, answer) {
            case let .show(now):
                if model.gpuPolicy != now { model.gpuPolicy = now }
                self.log("settings: GPU sharing is now \(now.rawValue)")
            case let .failed(why, reread):
                model.gpuPolicyError = why
                self.log("settings: GPU sharing change to \(p.rawValue) refused or unanswered — re-reading")
                if reread { await self.refresh()?.value }
            case .drop:
                self.log("settings: GPU sharing reply for an older change dropped")
            case .reread:
                self.log("settings: GPU sharing reply for an older change came last — re-reading")
                await self.refresh()?.value
            }
        }
    }
}
