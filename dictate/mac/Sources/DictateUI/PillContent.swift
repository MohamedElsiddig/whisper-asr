// Whisper Dictate (macOS) — the recording pill's content per take state (#55b, approved 29 Oct): the Linux
// `pill_model` copy with ⌘V, plus the Mac's `Translating…`, `Microphone is off`, hover cancel and the
// unplugged-microphone notice. Pure: the app's PillView lays it out and the tests read every string.
import DictateCore
import Foundation

/// Settings sidebar pages (55c D1 + 58a Clean up), in sidebar order.
public enum SettingsPage: String, CaseIterable, Sendable, Identifiable {
    case general, shortcuts, languageModel, cleanup, recording, paste, permissions

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .general: return "General"
        case .shortcuts: return "Shortcuts"
        case .languageModel: return "Language & Model"
        case .cleanup: return "Clean up"
        case .recording: return "Recording"
        case .paste: return "Paste"
        case .permissions: return "Permissions"
        }
    }
}

public enum PillGlyph: Equatable, Sendable {
    /// The level bars (listening).
    case bars
    /// The auto-stop counting (#45d: the bars turn into dots).
    case quiet
    case spinner
    /// No level slot: the text starts at the inset (results, errors).
    case none
}

public enum PillTone: Equatable, Sendable { case normal, muted, error }

public enum PillAction: Equatable, Sendable {
    /// The red stop button (listening).
    case stop
    case copy
    /// Re-send / re-translate / re-paste the kept take, or a new take when nothing was kept.
    case retry
    case openSettings(SettingsPage)
    /// `Microphone is off` → the first-run window (not asked yet) or System Settings (denied).
    case openMicrophone

    public var label: String {
        switch self {
        case .stop: return "Stop"
        case .copy: return "Copy"
        case .retry: return "Retry"
        case .openSettings, .openMicrophone: return "Open"
        }
    }
}

/// What the pill is told about the take (a snapshot; the app builds it from the coordinator ~10× a second).
public struct PillInput: Equatable, Sendable {
    public var phase: TakePhase
    public var mode: TakeMode = .dictate
    public var target: String = TranslateTargets.defaultCode
    public var language: String = "auto"
    public var model: String = "large-v3-turbo"
    /// Seconds recorded (live while listening, frozen after).
    public var elapsed: Double = 0
    /// `quiet 1.2 s` while the auto-stop counts.
    public var quiet: Double? = nil
    public var stopReason: StopReason? = nil
    /// The delivered text (done states).
    public var text: String = ""
    public var appURL: String = DictateConfig.defaultAppURL
    /// Seconds in the current phase (transcribing for more than `waitingAfter` reads "still waiting").
    public var phaseSeconds: Double = 0
    /// The microphone fallback, worded (`micNotice`), shown for the first seconds of the take: the short line
    /// (`Using MacBook Pro Microphone`, never cut) and the full reason (tooltip / VoiceOver).
    public var micNotice: String? = nil
    public var micNoticeDetail: String? = nil

    public init(phase: TakePhase) { self.phase = phase }
}

public struct PillContent: Equatable, Sendable {
    public var title: String
    public var subtitle: String
    public var glyph: PillGlyph
    public var tone: PillTone
    public var action: PillAction?
    /// Seconds before the pill hides (nil = stays while the take is live). Hover pins it (#45).
    public var dwell: Double?
    public var tooltip: String?
    /// Hovering turns the level slot into `×` (Cancel · esc). Only while listening (#42a: no cancel once sent).
    public var cancellable: Bool
    /// The bars are tinted for a translate take (mockup: blue bars on `Translate → English`).
    public var translating: Bool
    /// A small × next to the action hides the pill (the "Settings changed" retry offer).
    public var dismissible = false

    public init(title: String, subtitle: String, glyph: PillGlyph = .none, tone: PillTone = .normal,
                action: PillAction? = nil, dwell: Double? = nil, tooltip: String? = nil, cancellable: Bool = false,
                translating: Bool = false) {
        self.title = title
        self.subtitle = subtitle
        self.glyph = glyph
        self.tone = tone
        self.action = action
        self.dwell = dwell
        self.tooltip = tooltip
        self.cancellable = cancellable
        self.translating = translating
    }

    /// Hide timings (#45, 55b): pasted, copied and errors 8 s; done 5 s.
    public static let doneHide = 5.0
    public static let pasteHide = 8.0
    public static let errorHide = 8.0
    /// Transcribing longer than this says the app is busy (Linux WAITING_AFTER).
    public static let waitingAfter = 20.0
    /// The microphone notice replaces line 2 for this long at the start of a take.
    public static let noticeSeconds = 4.0
    public static let pastedTooltip = "Pasted with ⌘V — if nothing appeared, press Copy."
    public static let cancelTooltip = "Cancel · esc"
    public static let bubbleTooltip = "Hold to dictate"

    public var isEmpty: Bool { title.isEmpty && subtitle.isEmpty }

    /// Owner B2 (A): Settings saved a new APP_URL or PASSWORD while the last take failed with something to retry.
    public static let retryOffer = PillContent(title: "Settings changed", subtitle: "Retry the last take?", action: .retry,
                                               dwell: pasteHide, tooltip: "Retry with the new settings (the same language and mode)",
                                               dismissibleFlag: true)

    /// Offer Retry after a settings save? Only when the address or password changed and the take can be retried.
    public static func offersRetry(connectionChanged: Bool, canRetry: Bool) -> Bool { connectionChanged && canRetry }

    init(title: String, subtitle: String, action: PillAction, dwell: Double, tooltip: String, dismissibleFlag: Bool) {
        self.init(title: title, subtitle: subtitle, action: action, dwell: dwell, tooltip: tooltip)
        dismissible = dismissibleFlag
    }

    public static func make(_ i: PillInput) -> PillContent {
        switch i.phase {
        case .idle:
            return PillContent(title: "", subtitle: "")
        case .listening:
            return listening(i)
        case .limitReached:
            return PillContent(title: "Limit reached", subtitle: "Transcribing \(UIText.humanDuration(i.elapsed)) of audio",
                               glyph: .spinner)
        case .transcribing:
            return transcribing(i)
        case .translating:
            return translatingContent(i)
        case .typing:
            // A paste takes milliseconds: keep what the pill said while the text was being made.
            return i.mode == .translate && TranslateTargets.usesTextModel(i.target) ? translatingContent(i) : transcribing(i)
        case .pasted:
            return PillContent(title: "Done · pasted", subtitle: UIText.quote(i.text), action: .copy, dwell: pasteHide,
                               tooltip: pastedTooltip)
        case .copied:
            return PillContent(title: "Copied", subtitle: "Press ⌘V to paste", tone: .muted, action: .copy, dwell: pasteHide)
        case let .failed(e):
            return failed(e, i)
        }
    }

    static func listening(_ i: PillInput) -> PillContent {
        var second: String
        if i.mode == .translate {
            // 45d: while the auto-stop counts, the target name gives way to the countdown.
            second = "Translate"
            if i.quiet == nil { second += " → \(TranslateTargets.name(i.target))" }
        } else {
            second = "Dictate"
            if let name = UIText.languageNames[i.language] { second += " · \(name)" }
        }
        if let q = i.quiet { second += String(format: " · quiet %.1f s", q) }
        var tip: String? = nil
        if let notice = i.micNotice, i.elapsed < noticeSeconds {
            second = notice
            tip = i.micNoticeDetail
        }
        return PillContent(title: UIText.mmss(i.elapsed), subtitle: second, glyph: i.quiet == nil ? .bars : .quiet,
                           action: .stop, tooltip: tip, cancellable: true, translating: i.mode == .translate)
    }

    static func transcribing(_ i: PillInput) -> PillContent {
        let audio = UIText.humanDuration(i.elapsed)
        if i.stopReason == .limit {
            return PillContent(title: "Limit reached", subtitle: "Transcribing \(audio) of audio", glyph: .spinner)
        }
        let second: String
        if i.phaseSeconds >= waitingAfter {
            second = "still waiting — the app is busy"
        } else if i.stopReason == .silence {
            second = "Auto-stopped · \(audio) of audio"
        } else if i.stopReason == .interrupted {
            second = "Microphone changed · \(audio) of audio"
        } else {
            second = "\(audio) of audio · \(i.model)"
        }
        return PillContent(title: "Transcribing…", subtitle: second, glyph: .spinner)
    }

    static func translatingContent(_ i: PillInput) -> PillContent {
        PillContent(title: "Translating…", subtitle: "into \(TranslateTargets.name(i.target)) · text model", glyph: .spinner)
    }

    static func failed(_ e: DictateError, _ i: PillInput) -> PillContent {
        func error(_ title: String, _ second: String, _ action: PillAction? = .retry) -> PillContent {
            PillContent(title: title, subtitle: UIText.oneLine(second), tone: .error, action: action, dwell: errorHide,
                        tooltip: UIText.oneLine(e.message))
        }
        switch e {
        case .unreachable:
            return error("Can't reach the app", UIText.hostPort(i.appURL))
        case .wrongPassword:
            return error("Wrong password", "Check Settings → General", .openSettings(.general))
        case let .rateLimited(after):
            return error("Wrong password", "Locked for \(after ?? 30) s — check Settings → General", .openSettings(.general))
        case .workerOffline:
            return error("No worker online", "start the GPU worker, then Retry")
        case .historyClearing:
            return error("Busy", "the app is clearing its history — Retry in a moment")
        case .noTranslateEndpoint:
            return error("No translation endpoint", "this app build can't translate yet")
        case let .tooLarge(detail):
            return error("Too long for the app", detail.isEmpty ? "the take is larger than the app accepts" : detail, nil)
        case let .http(code, detail):
            return error("Error", "HTTP \(code)" + (detail.isEmpty ? "" : " · \(detail)"))
        case .noText:
            return error("Error", "the app's reply had no text")
        case .noSpeech, .tooShort:
            return PillContent(title: "Nothing heard", subtitle: "\(UIText.humanDuration(i.elapsed)) of audio — try again",
                               tone: .muted, action: .retry, dwell: errorHide)
        case .noAudio:
            return error("Couldn't record", "no audio was recorded")
        case let .recorderFailed(detail):
            return error("Couldn't record", detail.isEmpty ? "the microphone didn't start" : detail)
        case .microphoneDenied:
            return error("Microphone is off", "Allow it in System Settings", .openMicrophone)
        case let .translateFailed(detail):
            let full = DictateError.translateMessage(detail)
            let prefix = "Couldn't translate — "
            let reason = full.hasPrefix(prefix) ? String(full.dropFirst(prefix.count)) : full
            return error("Couldn't translate", reason)
        case let .pasteFailed(detail):
            return error("Couldn't type", detail.isEmpty ? "the clipboard refused the text" : detail)
        }
    }

    /// The pill's notice for a take that did not record from MIC_DEVICE (`AudioRecorder.lastFallback`), as a
    /// short line that fits next to the Stop button (QA B4: the device name is never cut) and the full reason.
    /// `fallbackName` = the device recorded from instead (the system default).
    public static func micNotice(missingNotConnected: Bool, failedDevice: String?,
                                 fallbackName: String?) -> (line: String, detail: String)? {
        guard missingNotConnected || failedDevice != nil else { return nil }
        let to = fallbackName ?? "the system default"
        let line = "Using " + (fallbackName ?? "the system default")
        if let failedDevice { return (line, "\(failedDevice) didn't start — recording from \(to).") }
        return (line, "Your saved microphone isn't connected — recording from \(to).")
    }

}
