// Whisper Dictate (macOS) — the menu-bar extra (#55a, approved 29 Oct): which icon, and what the menu says, for
// a take state + the app connection. Title Case per Apple HIG, the Linux `tray_labels` words.
import DictateCore
import Foundation

/// The app's answer to `GET /api/health` (Settings' header, the menu's offline block, the icon).
public enum ConnectionState: Equatable, Sendable {
    case unknown
    case checking
    case connected(model: String, milliseconds: Int)
    /// 401: the key or password was refused. The monitor stops polling (P8.1 item 6) until Test, a Settings change, a take
    /// or 5 minutes. (Was `wrongPassword`.)
    case signInRefused
    case unreachable
    /// Answered, but not 2xx.
    case http(String)
    /// P8.1 item 6: a pinned server presented another key. Nothing is sent.
    case certificateChanged(CertificateChange)
    /// P8.1 item 6: first connection to an https server no CA vouches for: the owner approves its fingerprint.
    case approveCertificate(CertificateApproval)
    /// P8.1 item 6: the console password would cross plain http to another machine and was not sent.
    case passwordBlocked

    public var isUnreachable: Bool { self == .unreachable }
    public var isSignInRefused: Bool { self == .signInRefused }
    /// Nothing may be sent to the server (a changed certificate).
    public var blocksSending: Bool { if case .certificateChanged = self { return true }; return false }
    public var isConnected: Bool { if case .connected = self { return true }; return false }
}

/// The seven menu-bar template icons (`p55-icons/bars/*.svg` + `p58-icons/cleaning.svg`).
public enum StatusIconKind: String, CaseIterable, Sendable {
    case idle, recording, transcribing, translating, cleaning, error, offline

    /// A translate take shows the arrow for its whole life (recording, transcribing, translating); an app that
    /// does not answer shows ⊘ until it does; a failed take shows `!` until the next press.
    public static func kind(phase: TakePhase, mode: TakeMode, connection: ConnectionState) -> StatusIconKind {
        // #58b: the sparkle badge while cleaning up, also on a translate take.
        if phase.isLive && phase != .cleaningUp && mode == .translate { return .translating }
        switch phase {
        case .listening, .limitReached: return .recording
        case .transcribing, .typing, .reading: return .transcribing
        // P8.1 item 4: the assistant works with the text model — the same sparkle badge.
        case .asking: return .cleaning
        // P8.1 item 3: the text model edits — the same sparkle badge as a clean-up.
        case .editing: return .cleaning
        case .translating: return .translating
        case .cleaningUp: return .cleaning
        case .failed(.unreachable): return .offline
        case .failed: return .error
        case .idle, .pasted, .copied, .pastedRaw, .copiedRaw, .cleanedCopied, .edited, .editCopied, .editUnchanged, .answered:
            switch connection {
            // #77-12 (approved image): a changed certificate gets today's "Can't reach" ⊘ (nothing is sent); refused /
            // approve / password not sent the `!` badge. No new shapes (`badge(connection:)` says red or amber).
            case .unreachable, .certificateChanged: return .offline
            case .signInRefused, .approveCertificate, .passwordBlocked: return .error
            default: return .idle
            }
        }
    }

    public enum BadgeTone: Sendable { case red, amber }

    /// #77-12: the badge colour of the menu-bar icon for a server state: red for offline / changed certificate, amber
    /// for refused sign-in / approve the certificate / password not sent. nil = today's icon colour.
    public static func badge(connection: ConnectionState) -> BadgeTone? {
        switch connection {
        case .unreachable, .certificateChanged: return .red
        case .signInRefused, .approveCertificate, .passwordBlocked: return .amber
        default: return nil
        }
    }

    public var accessibilityLabel: String {
        switch self {
        case .idle: return "Whisper Dictate"
        case .recording: return "Whisper Dictate — recording"
        case .transcribing: return "Whisper Dictate — transcribing"
        case .translating: return "Whisper Dictate — translating"
        case .cleaning: return "Whisper Dictate — cleaning up"
        case .error: return "Whisper Dictate — the last take failed"
        case .offline: return "Whisper Dictate — can't reach the app"
        }
    }
}

public struct MenuItemState: Equatable, Sendable {
    public var title: String
    public var enabled: Bool
    public init(_ title: String, enabled: Bool) {
        self.title = title
        self.enabled = enabled
    }
}

public struct MenuContent: Equatable, Sendable {
    /// `Whisper Dictate · Idle` (nil while offline: the offline block replaces it).
    public var header: String?
    /// `Can't reach the app` + `127.0.0.1:9000 — is Whisper ASR running?` + `Try Again`.
    public var offline: (title: String, detail: String)?
    public var dictate: MenuItemState
    public var translate: MenuItemState
    /// P8.1 item 3 (#74-4): `Edit Selection by Voice ⌃⌥E`; disabled with `Needs Accessibility` in the key column without it.
    public var edit = MenuItemState(MenuContent.editTitle, enabled: true)
    public var editKeyText: String? = nil
    /// `Copy Last Edit Original` (after an edit this session; copies, never pastes).
    public var showCopyEditOriginal = false
    /// P8.1 item 4 (#75-5): `Ask Assistant ⌃⌥A` after Edit Selection by Voice (hidden when the console turned it off).
    public var assistant = MenuItemState(MenuContent.assistantTitle, enabled: true)
    public var assistantKeyText: String? = nil
    public var showAssistant = true
    /// `Last Answer…` after Copy Last Transcript (after an answer this session; reopens the card).
    public var showLastAnswer = false
    /// `Cancel  esc` (only while recording).
    public var showCancel: Bool
    /// `Last transcript` + quote + `Copy Last Transcript` (nil = nothing this session, or offline).
    public var lastQuote: String?
    /// Owner B2 (B): `Retry Last Take` above Copy Last Transcript while a failed take can be retried.
    public var showRetry: Bool
    /// GS-5: `Paste as Spoken` (in Cancel's place) while a take is cleaning up.
    public var showPasteAsSpoken = false
    public var showShortcutMode: Bool
    public var mode: ShortcutMode
    /// `Restart Whisper Dictate to finish` (AccessWatch); enabled only when no take is live.
    public var restart: MenuItemState?
    /// #59f: a single key drawn as text in the key column (`Right ⌘`; an NSMenu key equivalent can't be a lone
    /// modifier), nil = the chord's own key equivalent.
    public var dictateKeyText: String? = nil
    public var translateKeyText: String? = nil
    /// #59f: `Shortcut Mode   Hold to Talk ›` and the submenu's disabled footer `Dictation key: Right ⌘` (single key only).
    public var modeValue: String { UIText.modeTitle(mode) }
    public var dictationKeyFooter: String? = nil
    /// P8.1 item 6 (#77-12): the block for a remote that is offline / refused the key / changed its certificate / is
    /// new, the line under the header while connected to a remote (`🔒 gpu-laptop.local · 42 ms`) and the console
    /// item's title (`Open Whisper ASR on gpu-laptop.local`).
    public var alert: MenuAlert? = nil
    public var serverLine: String? = nil
    public var consoleTitle = "Open Whisper ASR"
    /// P5 S4 (#80-4): `Record a Call` + `✓ Ask to Record Calls` after Ask Assistant (nil while a call records or offline);
    /// while recording the header is `● Recording call · 12:04` (`callRecording`), the event line takes the server line's
    /// place, and `Add Mark` / `Stop Recording Call` lead; `Calls Not Uploaded (n) ›` lists the kept calls.
    public var recordCall: MenuItemState? = nil
    public var askToRecord: Bool? = nil
    public var callRecording = false
    public var pendingCalls: [PendingCallRow] = []

    public static func == (a: MenuContent, b: MenuContent) -> Bool {
        a.header == b.header && a.offline?.title == b.offline?.title && a.offline?.detail == b.offline?.detail
            && a.dictate == b.dictate && a.translate == b.translate && a.showCancel == b.showCancel
            && a.lastQuote == b.lastQuote && a.showRetry == b.showRetry && a.showPasteAsSpoken == b.showPasteAsSpoken && a.showShortcutMode == b.showShortcutMode && a.mode == b.mode
            && a.restart == b.restart && a.dictateKeyText == b.dictateKeyText && a.translateKeyText == b.translateKeyText
            && a.dictationKeyFooter == b.dictationKeyFooter
            && a.edit == b.edit && a.editKeyText == b.editKeyText && a.showCopyEditOriginal == b.showCopyEditOriginal
            && a.assistant == b.assistant && a.assistantKeyText == b.assistantKeyText && a.showAssistant == b.showAssistant
            && a.showLastAnswer == b.showLastAnswer
            && a.alert == b.alert && a.serverLine == b.serverLine && a.consoleTitle == b.consoleTitle
            && a.recordCall == b.recordCall && a.askToRecord == b.askToRecord && a.callRecording == b.callRecording
            && a.pendingCalls == b.pendingCalls
    }

    public static let recordCallTitle = "Record a Call"
    public static let askToRecordTitle = "Ask to Record Calls"
    public static let addMarkTitle = "Add Mark"
    public static let stopCallTitle = "Stop Recording Call"
    public static func pendingTitle(_ n: Int) -> String { "Calls Not Uploaded (\(n))" }

    public static let editTitle = "Edit Selection by Voice"
    public static let needsAccessibility = "Needs Accessibility"
    public static let assistantTitle = "Ask Assistant"
    public static let lastAnswerTitle = "Last Answer…"

    public struct Input: Sendable {
        public var phase: TakePhase = .idle
        public var mode: TakeMode = .dictate
        /// The take's target while live, else the configured one.
        public var target: String = TranslateTargets.defaultCode
        public var elapsed: Double = 0
        public var connection: ConnectionState = .unknown
        public var appURL: String = DictateConfig.defaultAppURL
        /// P8.1 item 6: what signs in (a refused key says "pair again", a refused password "wrong password").
        public var credential: CredentialKind = .password
        public var lastText: String = ""
        public var shortcutMode: ShortcutMode = .toggle
        public var needsRestart = false
        /// `TakeCoordinator.canRetry`.
        public var canRetry = false
        /// `TakeCoordinator.cleanupRetrying` (no Paste as Spoken then: the text is already typed).
        public var cleanupRetry = false
        /// #59: the single keys in use (nil = chords).
        public var dictateSingle: SingleKey? = nil
        public var translateSingle: SingleKey? = nil
        /// P8.1 item 3: Accessibility (+ post-event access) — edit reads the selection and pastes.
        public var accessibility = true
        public var editSingle: SingleKey? = nil
        /// An edit produced a result this session (`TakeCoordinator.lastEditOriginal`).
        public var hasEditOriginal = false
        /// P8.1 item 4: the console's Assistant switch (nil = unknown: shown), the single key, an answer this session.
        public var assistantEnabled: Bool? = nil
        public var assistantSingle: SingleKey? = nil
        public var hasLastAnswer = false
        /// P5 S4: the call machine's state, `now` (epoch s, for the timer), MEETING_DETECT, the kept calls, a `wak_` key.
        public var call: CallMachine.State = .idle
        public var now: Double = 0
        public var meetingDetect = true
        public var pendingCalls: [PendingCall] = []
        public var callsBlocked = false
        public init() {}
    }

    public static func make(_ i: Input) -> MenuContent {
        var c = makeItems(i)
        let server = ServerContext(appURL: i.appURL, credential: i.credential)
        c.consoleTitle = ServerStatusText.openConsoleTitle(server)
        if !i.phase.isLive {
            c.alert = MenuAlert.make(i.connection, server: server)
            c.serverLine = ServerStatusText.menuLine(i.connection, server: server)
            if c.alert?.disablesStart == true {
                c.dictate.enabled = false
                c.translate.enabled = false
                c.edit.enabled = false
                c.assistant.enabled = false
            }
        }
        c.dictateKeyText = i.dictateSingle?.display
        c.translateKeyText = i.translateSingle?.display
        c.dictationKeyFooter = i.dictateSingle.map { "Dictation key: \($0.display)" }
        c.editKeyText = i.accessibility ? i.editSingle?.display : needsAccessibility
        if !i.accessibility { c.edit.enabled = false }
        c.showCopyEditOriginal = i.hasEditOriginal && c.offline == nil
        c.showAssistant = i.assistantEnabled != false
        c.assistantKeyText = i.assistantSingle?.display
        c.showLastAnswer = i.hasLastAnswer && c.offline == nil && c.showAssistant
        calls(i, &c)
        return c
    }

    /// #80-4: the call items. Recording disables every dictation item (the mic is the call's).
    static func calls(_ i: Input, _ c: inout MenuContent) {
        c.pendingCalls = i.pendingCalls.map(PendingCallRow.init)
        let rec: RecInfo?
        switch i.call {
        case let .recording(r), let .callEnded(r, _): rec = r
        default: rec = nil
        }
        if let r = rec {
            c.callRecording = true
            c.header = "Recording call · \(UIText.mmss(i.now - r.startedAt))"
            let event = [r.app?.name, r.title].compactMap { $0 }.joined(separator: " · ")
            c.serverLine = event.isEmpty ? nil : event
            c.dictate.enabled = false
            c.translate.enabled = false
            c.edit.enabled = false
            c.assistant.enabled = false
            return
        }
        guard c.offline == nil else { return }
        let free: Bool
        switch i.call { case .idle, .prompt, .done, .failed: free = true; default: free = false }
        c.recordCall = MenuItemState(recordCallTitle, enabled: free && !i.phase.isLive && !i.callsBlocked)
        c.askToRecord = i.meetingDetect
    }

    static func makeItems(_ i: Input) -> MenuContent {
        let translateTitle = "Translate into \(TranslateTargets.name(i.target))"
        let offline = !i.phase.isLive && (i.connection.isUnreachable || i.phase == .failed(.unreachable(appURL: "", detail: ""))
                                          || { if case .failed(.unreachable) = i.phase { return true }; return false }())
        let restart = i.needsRestart ? MenuItemState(AccessWatch_restartTitle, enabled: !i.phase.isLive) : nil
        if offline {
            let remote = ServerURL.isRemote(i.appURL)
            let host = ServerURL.displayHost(of: i.appURL)
            return MenuContent(header: nil,
                               offline: remote ? ("Can't reach \(host)", "Is it awake and on this network? Your takes are kept.")
                                   : ("Can't reach the app", "\(UIText.hostPort(i.appURL)) — is Whisper ASR running?"),
                               dictate: MenuItemState("Start Dictation", enabled: false),
                               translate: MenuItemState(translateTitle, enabled: false),
                               edit: MenuItemState(editTitle, enabled: false),
                               assistant: MenuItemState(assistantTitle, enabled: false),
                               showCancel: false, lastQuote: nil, showRetry: i.canRetry, showShortcutMode: false,
                               mode: i.shortcutMode, restart: restart)
        }
        var header = "Whisper Dictate · Idle"
        var dictate = MenuItemState("Start Dictation", enabled: true)
        var translate = MenuItemState(translateTitle, enabled: true)
        var edit = MenuItemState(editTitle, enabled: true)
        var assistant = MenuItemState(assistantTitle, enabled: true)
        var cancel = false
        switch i.phase {
        case .listening:
            header = "Whisper Dictate · Recording \(UIText.mmss(i.elapsed))"
            cancel = true
            switch i.mode {
            case .dictate:
                dictate = MenuItemState("Stop and Transcribe", enabled: true)
                translate.enabled = false
                edit.enabled = false
            case .translate:
                translate = MenuItemState("Stop and Translate", enabled: true)
                dictate.enabled = false
                edit.enabled = false
            case .edit:
                edit = MenuItemState("Stop and Edit", enabled: true)
                dictate.enabled = false
                translate.enabled = false
            case .assistant:
                assistant = MenuItemState("Stop and Ask", enabled: true)
                dictate.enabled = false
                translate.enabled = false
                edit.enabled = false
            }
            if i.mode != .assistant { assistant.enabled = false }
        case .cleaningUp where i.cleanupRetry:
            // A Retry clean-up only copies: a new take may start (it drops the retry).
            header = "Whisper Dictate · Cleaning up…"
        case .limitReached, .transcribing, .typing, .translating, .cleaningUp, .reading, .editing, .asking:
            let word: String
            switch i.phase {
            case .translating: word = "Translating…"
            case .cleaningUp: word = "Cleaning up…"
            case .reading: word = "Reading the selection…"
            case .editing: word = "Editing…"
            case .asking: word = "Thinking…"
            default: word = "Transcribing…"
            }
            header = "Whisper Dictate · \(word)"
            assistant.enabled = false
            switch i.mode {
            case .dictate: dictate = MenuItemState(word, enabled: false); translate.enabled = false; edit.enabled = false
            case .translate: translate = MenuItemState(word, enabled: false); dictate.enabled = false; edit.enabled = false
            case .edit: edit = MenuItemState(word, enabled: false); dictate.enabled = false; translate.enabled = false
            case .assistant:
                assistant = MenuItemState(word, enabled: false)
                dictate.enabled = false; translate.enabled = false; edit.enabled = false
            }
        case .failed:
            header = "Whisper Dictate · \(PillContent.make(PillInput(phase: i.phase)).title)"
        case .idle, .pasted, .copied, .pastedRaw, .copiedRaw, .cleanedCopied, .edited, .editCopied, .editUnchanged, .answered:
            break
        }
        let quote = UIText.quote(i.lastText)
        return MenuContent(header: header, offline: nil, dictate: dictate, translate: translate, edit: edit,
                           assistant: assistant, showCancel: cancel,
                           lastQuote: quote.isEmpty ? nil : quote, showRetry: i.canRetry && !i.phase.isLive,
                           showPasteAsSpoken: i.phase == .cleaningUp && !i.cleanupRetry,
                           showShortcutMode: true, mode: i.shortcutMode, restart: restart)
    }

    /// = `AccessWatch.restartTitle` (DictateDevices); repeated here so the menu logic stays Foundation-only.
    public static let restartTitle = "Restart Whisper Dictate to finish"
}

private let AccessWatch_restartTitle = MenuContent.restartTitle
