// Whisper Dictate (macOS) — Settings D1's status header (55c, approved 29 Oct) and the 55d permission rows:
// state word, chips (connection, microphone, accessibility, the two shortcuts), the sidebar's `!`, and the
// first-run window's rows. Pure; every chip says its state in words and a shape, never by colour alone.
import DictateCore
import DictateDevices
import Foundation

public enum ChipTone: Equatable, Sendable { case ok, warn, error, neutral
    /// #58a: the purple clean-up chip.
    case accent
}

public enum ChipSymbol: Equatable, Sendable {
    case dot          // ●
    case check        // ✓
    case warning      // ⚠
    case sparkle      // ✦ (#58a clean-up chip)
    case pencil       // ✎ (#74-4 edit selection chip)
    case ask          // the assistant's ? bubble (#75-5 chip)
    case none
}

public struct StatusChip: Equatable, Sendable, Identifiable {
    public var id: String
    /// Bold lead (`⌃⌥D`), may be empty.
    public var lead: String
    public var text: String
    public var tone: ChipTone
    public var symbol: ChipSymbol
    /// The page a click on the chip opens.
    public var page: SettingsPage

    public init(id: String, lead: String = "", text: String, tone: ChipTone, symbol: ChipSymbol, page: SettingsPage) {
        self.id = id
        self.lead = lead
        self.text = text
        self.tone = tone
        self.symbol = symbol
        self.page = page
    }
}

public struct StatusHeader: Equatable, Sendable {
    public var state: String
    public var stateTone: ChipTone
    /// Rows of chips as drawn: connection · permissions · shortcuts.
    public var rows: [[StatusChip]]

    public struct Input: Sendable {
        public var phase: TakePhase = .idle
        public var connection: ConnectionState = .unknown
        public var appURL = DictateConfig.defaultAppURL
        /// P8.1 item 6: what signs in (a refused key is "Sign-in refused", a refused password "Wrong password").
        public var credential: CredentialKind = .password
        public var permissions = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true)
        public var needsRestart = false
        public var dictate = "⌃⌥D"
        public var translate = "⌃⌥T"
        /// A chord that could not be registered (its message), per shortcut.
        public var dictateProblem: String? = nil
        public var translateProblem: String? = nil
        public var mode: ShortcutMode = .toggle
        /// #59: the single keys in use (nil = a chord), Input Monitoring, and macOS's 🌐 key setting.
        public var dictateSingle: SingleKey? = nil
        public var translateSingle: SingleKey? = nil
        public var inputMonitoring = true
        public var fnUsage: FnUsage = .doNothing
        public var target = TranslateTargets.defaultCode
        public var configError: String? = nil
        /// GS-5: `✦ Clean up · Light` while CLEANUP is not off.
        public var cleanup = CleanupMode.off
        public var cleanupStyle = CleanupStyle.light
        /// Clean-up is on but the app has no usable text model (none, or the cloud): takes go in as spoken.
        public var cleanupNoModel = false
        /// P8.1 item 3: the edit shortcut (`—` when not registered), its problem, and its single key.
        public var edit = "⌃⌥E"
        public var editProblem: String? = nil
        public var editSingle: SingleKey? = nil
        /// P8.1 item 4 (#75-5): the assistant shortcut (`—` when not registered), its problem, its single key, and the
        /// console's switch (false = the chip is hidden).
        public var assistant = "⌃⌥A"
        public var assistantProblem: String? = nil
        public var assistantSingle: SingleKey? = nil
        public var assistantEnabled = true
        public init() {}
    }

    public static func make(_ i: Input) -> StatusHeader {
        let conn: StatusChip
        let server = ServerContext(appURL: i.appURL, credential: i.credential)
        switch i.connection {
        case let .connected(model, ms):
            conn = StatusChip(id: "conn", text: ServerStatusText.connectedChip(model: model, milliseconds: ms, server: server),
                              tone: .ok, symbol: .dot, page: .server)
        case .signInRefused, .certificateChanged, .approveCertificate, .passwordBlocked:
            let c = ServerStatusText.chip(i.connection, server: server) ?? ("Wrong password", .error)
            conn = StatusChip(id: "conn", text: c.text, tone: c.tone == .ok ? .ok : c.tone == .warn ? .warn : .error,
                              symbol: .warning, page: .server)
        case .unreachable:
            conn = StatusChip(id: "conn", text: "Can't reach \(server.isRemote ? server.host : UIText.hostPort(i.appURL))",
                              tone: .error, symbol: .warning,
                              page: .server)
        case let .http(why):
            conn = StatusChip(id: "conn", text: UIText.oneLine(why), tone: .warn, symbol: .warning, page: .server)
        case .checking, .unknown:
            conn = StatusChip(id: "conn", text: "Checking \(UIText.hostPort(i.appURL))…", tone: .neutral, symbol: .none,
                              page: .server)
        }
        let mic: StatusChip
        switch i.permissions.microphone {
        case .granted: mic = StatusChip(id: "mic", text: "Microphone", tone: .ok, symbol: .check, page: .permissions)
        case .denied: mic = StatusChip(id: "mic", text: "Microphone · off", tone: .error, symbol: .warning, page: .permissions)
        case .notDetermined:
            mic = StatusChip(id: "mic", text: "Microphone · not asked yet", tone: .warn, symbol: .warning, page: .permissions)
        }
        let ax: StatusChip
        if i.permissions.canPaste {
            ax = StatusChip(id: "ax", text: "Accessibility", tone: .ok, symbol: .check, page: .permissions)
        } else if i.needsRestart {
            ax = StatusChip(id: "ax", text: "Accessibility · restart to finish", tone: .warn, symbol: .warning, page: .permissions)
        } else {
            ax = StatusChip(id: "ax", text: "Accessibility · copies instead", tone: .warn, symbol: .warning, page: .permissions)
        }
        var d = StatusChip(id: "dictate", lead: i.dictate,
                           text: i.dictateProblem.map { "· \($0)" } ?? "· \(UIText.modeSentence(i.mode))",
                           tone: i.dictateProblem == nil ? .neutral : .error,
                           symbol: i.dictateProblem == nil ? .none : .warning, page: .shortcuts)
        var t = StatusChip(id: "translate", lead: i.translate,
                           text: i.translateProblem.map { "· \($0)" } ?? "→ \(TranslateTargets.name(i.target))",
                           tone: i.translateProblem == nil ? .neutral : .error,
                           symbol: i.translateProblem == nil ? .none : .warning, page: .shortcuts)
        // #59d / 59c: a single key that can't be heard (Input Monitoring) or that macOS also acts on (🌐) warns in
        // amber; only one chip says it (Dictate first), so the chip row stays within the header at 840 pt.
        if i.dictateProblem == nil, i.dictateSingle != nil, let w = singleKeyWarning(i.dictateSingle!, i) {
            d.text = w.text; d.tone = .warn; d.symbol = .warning; d.page = w.page
        } else if i.translateProblem == nil, i.translateSingle != nil, i.dictateSingle == nil,
                  let w = singleKeyWarning(i.translateSingle!, i) {
            t.text = w.text; t.tone = .warn; t.symbol = .warning; t.page = w.page
        }

        let (state, tone): (String, ChipTone)
        if i.configError != nil {
            (state, tone) = ("Settings file not read", .error)
        } else {
            switch i.phase {
            case .listening, .limitReached: (state, tone) = ("Recording", .ok)
            case .transcribing, .typing, .reading: (state, tone) = ("Transcribing…", .ok)
            case .editing: (state, tone) = ("Editing…", .ok)
            case .asking: (state, tone) = ("Thinking…", .ok)
            case .translating: (state, tone) = ("Translating…", .ok)
            case .cleaningUp: (state, tone) = ("Cleaning up…", .ok)
            default:
                if i.permissions.microphone != .granted { (state, tone) = ("Needs the microphone", .error) }
                else if i.connection.isUnreachable { (state, tone) = ("Can't reach the app", .error) }
                else if i.connection == .signInRefused { (state, tone) = (server.refusedNeedsPairing ? "Sign-in refused" : "Wrong password", .error) }
                else if i.connection.blocksSending { (state, tone) = ("Certificate changed", .error) }
                else if i.cleanup != .off && i.cleanupNoModel { (state, tone) = ("Ready · no text model", .warn) }
                else { (state, tone) = ("Ready", .ok) }
            }
        }
        var rows = [[conn], [mic, ax], [d, t]]
        if var chip = cleanupChip(i.cleanup, i.cleanupStyle) {
            if i.cleanupNoModel {
                chip.text += " · no text model"
                chip.tone = .warn
                chip.symbol = .warning
            }
            rows.append([chip])
        }
        // #74-4: `⌃⌥E ✎ Edit selection` after the clean-up chip (the header lists every shortcut).
        let e = editChip(i)
        if rows.count > 3 { rows[3].append(e) } else { rows.append([e]) }
        // #75-5: `⌃⌥A ? Ask assistant` on a new chip line after Edit selection; hidden while the console turned it off.
        if i.assistantEnabled { rows.append([assistantChip(i)]) }
        return StatusHeader(state: state, stateTone: tone, rows: rows)
    }

    /// 59d: `· needs Input Monitoring` (opens Permissions); 59c: `· set 🌐 key to Do Nothing` (Fn only).
    static func singleKeyWarning(_ k: SingleKey, _ i: Input) -> (text: String, page: SettingsPage)? {
        if !i.inputMonitoring { return ("· needs Input Monitoring", .permissions) }
        if k == .fn, !i.fnUsage.isDoNothing { return ("· set 🌐 key to Do Nothing", .shortcuts) }
        return nil
    }

    /// #74-4: `⌃⌥E ✎ Edit selection`; a problem in red, no Accessibility in amber (edit reads the selection and pastes).
    static func editChip(_ i: Input) -> StatusChip {
        if let p = i.editProblem {
            return StatusChip(id: "edit", lead: i.edit, text: "· \(p)", tone: .error, symbol: .warning, page: .shortcuts)
        }
        if !i.permissions.canPaste {
            return StatusChip(id: "edit", lead: i.edit, text: "Edit selection · needs Accessibility", tone: .warn,
                              symbol: .warning, page: .permissions)
        }
        if let k = i.editSingle, let w = singleKeyWarning(k, i), i.dictateSingle == nil, i.translateSingle == nil {
            return StatusChip(id: "edit", lead: i.edit, text: w.text, tone: .warn, symbol: .warning, page: w.page)
        }
        return StatusChip(id: "edit", lead: i.edit, text: "Edit selection", tone: .neutral, symbol: .pencil, page: .shortcuts)
    }

    /// #75-5: `⌃⌥A ? Ask assistant`; a problem in red.
    static func assistantChip(_ i: Input) -> StatusChip {
        if let p = i.assistantProblem {
            return StatusChip(id: "assistant", lead: i.assistant, text: "· \(p)", tone: .error, symbol: .warning, page: .shortcuts)
        }
        if let k = i.assistantSingle, let w = singleKeyWarning(k, i), i.dictateSingle == nil, i.translateSingle == nil,
           i.editSingle == nil {
            return StatusChip(id: "assistant", lead: i.assistant, text: w.text, tone: .warn, symbol: .warning, page: w.page)
        }
        return StatusChip(id: "assistant", lead: i.assistant, text: "Ask assistant", tone: .neutral, symbol: .ask, page: .shortcuts)
    }

    /// #58a: `✦ Clean up · Light` (`· translate key` for translate-only); none while clean-up is off.
    public static func cleanupChip(_ m: CleanupMode, _ s: CleanupStyle) -> StatusChip? {
        switch m {
        case .off: return nil
        case .on: return StatusChip(id: "cleanup", text: "Clean up · \(s.title)", tone: .accent, symbol: .sparkle, page: .cleanup)
        case .translateOnly:
            return StatusChip(id: "cleanup", text: "Clean up · \(s.title) · translate key", tone: .accent, symbol: .sparkle, page: .cleanup)
        }
    }

    /// The sidebar's `!` on Permissions: a permission dictation needs is missing (Accessibility too: without it
    /// takes end at `Copied`).
    public static func permissionsNeedAttention(_ p: PermissionSnapshot, needsRestart: Bool, singleKey: Bool = false) -> Bool {
        p.microphone != .granted || !p.canPaste || needsRestart || (singleKey && !p.inputMonitoring)
            || p.systemAudio == .silent || p.calendars == .denied           // #80-5: the ⚠ rows of For calls
    }
}

// MARK: 55d rows

public enum PermissionStatus: Equatable, Sendable {
    case allowed, notAllowed, notAsked, waiting, notNeeded, restart
    /// P5 S4 (#80-5): System Audio Recording before any call / after a call whose Others were silent; Calendars off.
    case askedAtFirstCall, othersSilent, off

    public var word: String {
        switch self {
        case .allowed: return "Allowed"
        case .notAllowed: return "Not allowed"
        case .notAsked: return "Not asked yet"
        case .waiting: return "Waiting…"
        case .notNeeded: return "Not needed"
        case .restart: return "Restart to finish"
        case .askedAtFirstCall: return "Asked at your first call"
        case .othersSilent: return "Others were silent"
        case .off: return "Off"
        }
    }
}

public enum PermissionButton: Equatable, Sendable {
    case allowMicrophone          // the system prompt (first time only)
    case openMicrophoneSettings   // after a denial
    case openAccessibilitySettings
    case restart                  // AccessWatch: macOS hands post-event access over at launch only
    case allowInputMonitoring     // #59d: the system prompt the first time, then Privacy & Security → Input Monitoring
    case openSystemAudioSettings  // #80-5: Privacy & Security → Screen & System Audio Recording
    case openCalendarsSettings    // #80-5: Privacy & Security → Calendars

    public var title: String {
        switch self {
        case .allowInputMonitoring: return "Allow Input Monitoring…"
        case .allowMicrophone: return "Allow Microphone…"
        case .openMicrophoneSettings, .openAccessibilitySettings, .openSystemAudioSettings, .openCalendarsSettings:
            return "Open System Settings"
        case .restart: return "Restart Whisper Dictate"
        }
    }
}

public struct PermissionRow: Equatable, Sendable, Identifiable {
    public enum Kind: String, Sendable { case microphone, accessibility, inputMonitoring, systemAudio, calendars }
    public var kind: Kind
    public var id: String { kind.rawValue }
    public var title: String
    public var why: String
    public var status: PermissionStatus
    public var button: PermissionButton?
    /// The button is the row's main action (filled blue in the mockup).
    public var prominent: Bool
    public var buttonEnabled: Bool
}

public struct PermissionsContent: Equatable, Sendable {
    public var title: String
    public var subtitle: String
    public var rows: [PermissionRow]
    /// P5 S4 (#80-5): the `For calls` group (Settings → Permissions only; the first-run window never shows it).
    public var callRows: [PermissionRow] = []
    public var done: Bool
    /// `Done` is enabled once the microphone is allowed; `Later` is hidden when everything is set.
    public var doneEnabled: Bool
    public var showLater: Bool

    public struct Input: Sendable {
        public var permissions = PermissionSnapshot(microphone: .notDetermined, accessibility: false, postEvent: false)
        /// The owner opened System Settings for Accessibility and it is not granted yet.
        public var waitingForAccessibility = false
        public var needsRestart = false
        /// A take is live: restarting would lose it (the button waits).
        public var takeLive = false
        public var dictateChord = "⌃⌥D"
        /// Fix round S1: a single Dictate key is worded as in 59b (`Hold Right ⌘ …` / `Tap Right ⌘ …`), with the mode.
        public var dictateSingle: SingleKey? = nil
        public var mode: ShortcutMode = .toggle
        /// #59d: the single key in use (Dictate's, else Translate's); nil = chords only → `Not needed`.
        public var singleKey: SingleKey? = nil
        public var bubble = true
        /// #77-11: `Step 2 of 2` leads the subtitle when the first run came through the Connect step.
        public var step: String? = nil
        public init() {}
    }

    public static let micWhy = "To hear you while you dictate. Required."
    public static let axWhy = "To paste the text where your cursor is. Without it, the text is copied and you press ⌘V."
    public static let axWhyAllowed = "Pastes the text where your cursor is."
    /// Markdown: **bold** as drawn in the mockup (the views render `why` as Markdown).
    public static let axWaiting = "Turn on **Whisper Dictate** in the list, then come back — this updates by itself."
    public static let imWhy = "Only for Hold to talk on a single key such as Fn."
    /// 59d: `To hear Right ⌘ on its own (your single-key shortcut). Not needed for key combinations.`
    public static func imWhySingle(_ k: SingleKey) -> String {
        "To hear \(k.display) on its own (your single-key shortcut). Not needed for key combinations."
    }
    /// 59d: the amber row under the shortcut.
    public static let imOffTitle = "Input Monitoring is off"
    public static func imOffDetail(_ k: SingleKey) -> String { "Without it Whisper Dictate can't hear \(k.display) on its own." }

    public static let systemAudioWhy = "To hear the other side of a call — only the meeting app's sound."
    public static let calendarsWhy = "Titles and attendees from Apple Calendar for your call recordings."
    public static let calendarsOffWhy = "Optional · titles and attendees from Apple Calendar. Turn on in Calls."

    /// #80-5: System Audio Recording (inferred from the last call) and Calendars.
    public static func callRows(_ p: PermissionSnapshot) -> [PermissionRow] {
        func row(_ k: PermissionRow.Kind, _ t: String, _ why: String, _ s: PermissionStatus, _ b: PermissionButton? = nil) -> PermissionRow {
            PermissionRow(kind: k, title: t, why: why, status: s, button: b, prominent: false, buttonEnabled: true)
        }
        let audio: PermissionRow
        switch p.systemAudio {
        case .unknown: audio = row(.systemAudio, "System Audio Recording", systemAudioWhy, .askedAtFirstCall)
        case .ok: audio = row(.systemAudio, "System Audio Recording", systemAudioWhy, .allowed)
        case .silent: audio = row(.systemAudio, "System Audio Recording", systemAudioWhy, .othersSilent, .openSystemAudioSettings)
        }
        let cal: PermissionRow
        switch p.calendars {
        case .off, .notDetermined: cal = row(.calendars, "Calendars", calendarsOffWhy, .off)
        case .granted: cal = row(.calendars, "Calendars", calendarsWhy, .allowed)
        case .denied: cal = row(.calendars, "Calendars", calendarsWhy, .notAllowed, .openCalendarsSettings)
        }
        return [audio, cal]
    }

    public static func make(_ i: PermissionsContent.Input) -> PermissionsContent {
        let p = i.permissions
        let mic: PermissionRow
        switch p.microphone {
        case .granted:
            mic = PermissionRow(kind: .microphone, title: "Microphone", why: micWhy, status: .allowed, button: nil,
                                prominent: false, buttonEnabled: false)
        case .notDetermined:
            mic = PermissionRow(kind: .microphone, title: "Microphone", why: micWhy, status: .notAsked,
                                button: .allowMicrophone, prominent: true, buttonEnabled: true)
        case .denied:
            mic = PermissionRow(kind: .microphone, title: "Microphone", why: micWhy, status: .notAllowed,
                                button: .openMicrophoneSettings, prominent: true, buttonEnabled: true)
        }
        let ax: PermissionRow
        if p.canPaste {
            // The mockup: the short line once everything is set, the full reason while the window still asks.
            let done = p.microphone == .granted
            ax = PermissionRow(kind: .accessibility, title: "Accessibility", why: done ? axWhyAllowed : axWhy, status: .allowed,
                               button: nil, prominent: false, buttonEnabled: false)
        } else if i.needsRestart {
            ax = PermissionRow(kind: .accessibility, title: "Accessibility",
                               why: "macOS applies the Accessibility permission after a restart." + (i.takeLive ? " The button waits for this take to finish." : ""),
                               status: .restart, button: .restart, prominent: true, buttonEnabled: !i.takeLive)
        } else if i.waitingForAccessibility {
            ax = PermissionRow(kind: .accessibility, title: "Accessibility", why: axWaiting, status: .waiting,
                               button: .openAccessibilitySettings, prominent: false, buttonEnabled: true)
        } else {
            ax = PermissionRow(kind: .accessibility, title: "Accessibility", why: axWhy, status: .notAllowed,
                               button: .openAccessibilitySettings, prominent: p.microphone == .granted, buttonEnabled: true)
        }
        let im: PermissionRow
        if let k = i.singleKey {
            let why = imWhySingle(k)
            im = p.inputMonitoring
                ? PermissionRow(kind: .inputMonitoring, title: "Input Monitoring", why: why, status: .allowed, button: nil,
                                prominent: false, buttonEnabled: false)
                : PermissionRow(kind: .inputMonitoring, title: "Input Monitoring", why: why, status: .notAllowed,
                                button: .allowInputMonitoring, prominent: true, buttonEnabled: true)
        } else {
            im = PermissionRow(kind: .inputMonitoring, title: "Input Monitoring", why: imWhy, status: .notNeeded,
                               button: nil, prominent: false, buttonEnabled: false)
        }
        let done = p.microphone == .granted && p.canPaste
        let hint: String
        if let k = i.dictateSingle {
            hint = UIText.modeHint(i.mode, shortcut: .single(k)) + (i.bubble ? " Or hold the mic bubble." : "")
        } else {
            hint = i.bubble ? "Press \(i.dictateChord) anywhere to dictate, or hold the mic bubble."
                            : "Press \(i.dictateChord) anywhere to dictate."
        }
        return PermissionsContent(
            title: done ? "You're set" : "Two permissions, then you're set",
            subtitle: (i.step.map { "\($0) · " } ?? "")
                + (done ? hint : "Each one is asked once. Change them later in System Settings → Privacy & Security."),
            rows: [mic, ax, im], callRows: callRows(p), done: done, doneEnabled: p.microphone == .granted, showLater: !done)
    }

    /// The first-run window opens by itself only when the microphone was never asked (a fresh install), or a take
    /// just found it not asked; a denial or a missing Accessibility is shown in Settings → Permissions instead.
    public static func shouldOpenAtLaunch(_ p: PermissionSnapshot) -> Bool { p.microphone == .notDetermined }
}
