// Whisper Dictate (macOS) — the recording pill's content per take state (#55b, approved 29 Oct): the Linux
// `pill_model` copy with ⌘V, plus the Mac's `Translating…`, `Microphone is off`, hover cancel and the
// unplugged-microphone notice. Pure: the app's PillView lays it out and the tests read every string.
import DictateCore
import Foundation

/// Settings sidebar pages (55c D1 + 58a Clean up), in sidebar order.
public enum SettingsPage: String, CaseIterable, Sendable, Identifiable {
    /// P8.1 item 6 (#77-6 A): `server` right after General (URL, Sign-in, Certificate, Test).
    case general, server, shortcuts, languageModel, cleanup, recording, calls, paste, permissions

    public var id: String { rawValue }

    public var title: String {
        switch self {
        case .general: return "General"
        case .server: return "Server"
        case .shortcuts: return "Shortcuts"
        case .languageModel: return "Language & Model"
        case .cleanup: return "Clean up"
        case .recording: return "Recording"
        case .calls: return "Calls"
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
    /// A state glyph (GS-5, #58b): never colour alone — the shape says what happened.
    case symbol(PillSymbol)
    /// No level slot: the text starts at the inset (results, errors).
    case none
    /// P5 S4 (#80-3 A): a call's two level meters, 0…1 — dark You (the mic), blue Others (the meeting app).
    case callLevels(you: Double, others: Double)
}

public enum PillTone: Equatable, Sendable { case normal, muted, error }

/// #58b glyphs: the sparkle marks cleaned text, the struck lines raw text, the book the dictionary guard.
public enum PillSymbol: String, Equatable, Sendable {
    case sparkle, asSpoken, info, dictionary
    /// P8.1 item 3 (#74-3): the edit's pencil (purple, the text model's colour) and the password field's lock.
    case edit, lock
    /// P8.1 item 4 (#75-4): the assistant's speech bubble with "?" (teal) and Read aloud's speaker.
    case ask, speaker
    /// P5 S4 calls: Call ended? (pause), the transcribing job (document), Upload failed (warning).
    case pause, document, warning

    /// The SF Symbol the app draws.
    public var systemName: String {
        switch self {
        case .sparkle: return "sparkles"
        case .asSpoken: return "text.badge.xmark"
        case .info: return "info.circle"
        case .dictionary: return "book.closed"
        case .edit: return "pencil.line"
        case .lock: return "lock"
        case .ask: return "questionmark.bubble"
        case .speaker: return "speaker.wave.2"
        case .pause: return "pause.circle"
        case .document: return "doc.text"
        case .warning: return "exclamationmark.triangle"
        }
    }
}

public enum PillAction: Equatable, Sendable {
    /// The red stop button (listening).
    case stop
    case copy
    /// Re-send / re-translate / re-paste the kept take, or a new take when nothing was kept.
    case retry
    case openSettings(SettingsPage)
    /// `Microphone is off` → the first-run window (not asked yet) or System Settings (denied).
    case openMicrophone
    /// GS-5 `Cleaning up…` → paste the transcript now and drop the clean-up.
    case pasteAsSpoken
    /// GS-5 `Pasted as spoken` → clean the kept transcript again and copy it (never pastes twice).
    case retryCleanup
    /// GS-5 no text model → the console's System → Text model.
    case openWording
    /// P8.1 item 3 `Replaced`: copy the original / the edited text (never pastes; ⌘Z in the app is the undo).
    case copyOriginal
    case copyResult
    /// P8.1 item 3: send the kept selection + instruction to `/v1/text/edit` again.
    case retryEdit
    /// P8.1 item 4 (#75-4): the answer card — Copy (never pastes), Open (a server-built console path), a source link,
    /// Read aloud / Stop, Retry the same question, Go / Cancel on a confirm, a choice (1–3), the console's Assistant
    /// settings (`The assistant is off`).
    case copyAnswer, openAnswer, speakAnswer, stopSpeaking, retryAssistant, confirmGo, confirmCancel, openAssistantSettings
    case openLink(String)
    case choose(Int)
    /// P8.1 item 6 (#77-12): `Sign-in refused` / `Password not sent` → Settings → Server.
    case openServerSettings
    /// P8.1 item 6 (#77-12): `Certificate changed` / `Approve the server` → the certificate window (77-9).
    case reviewCertificate
    /// P9 (#79-13 A, #79-15): `Added to Notes` → Undo (8 s) / Open the note in the console; the note card's Done.
    case undoNote, openNote, dismissCard
    /// P5 S4 call pill (UI later): Stop / Keep going on `Call ended — stop?` / Mark / the system-audio fix / Retry upload.
    case stopCall, keepCall, addMark, fixSystemAudio, retryCallUpload
    /// The uploaded call's job in the console (`Transcribing… · Open`).
    case openCall

    public var label: String {
        switch self {
        case .stop: return "Stop"
        case .copy: return "Copy"
        case .retry, .retryCleanup, .retryEdit: return "Retry"
        case .copyOriginal: return "Original"
        case .copyResult: return "Result"
        case .openSettings, .openMicrophone, .openServerSettings: return "Open"
        case .reviewCertificate: return "Review"
        case .pasteAsSpoken: return "As spoken"
        case .openWording: return "Set Up"
        case .copyAnswer: return "Copy"
        case .openAnswer, .openLink, .openAssistantSettings: return "Open"
        case .speakAnswer: return "Read aloud"
        case .stopSpeaking: return "Stop"
        case .retryAssistant: return "Retry"
        case .confirmGo: return "Go"
        case .confirmCancel: return "Cancel"
        case let .choose(n): return "\(n)"
        case .undoNote: return "Undo"
        case .openNote: return "Open"
        case .dismissCard: return "Done"
        case .stopCall: return "Stop"
        case .keepCall: return "Keep"
        case .addMark: return "Mark"
        case .fixSystemAudio: return "Fix"
        case .retryCallUpload: return "Retry"
        case .openCall: return "Open"
        }
    }

    /// The tooltip and accessible name (the label is kept short so line 2 never truncates at 300 pt).
    public var help: String {
        switch self {
        case .copy: return "Copy the text"
        case .retry: return "Retry"
        case .openSettings: return "Open Settings"
        case .openServerSettings: return "Open Settings → Server"
        case .reviewCertificate: return "Review the server's certificate"
        case .openMicrophone: return "Open the Microphone permission"
        case .stop: return "Stop and transcribe"
        case .pasteAsSpoken: return "Paste as spoken"
        case .retryCleanup: return "Retry clean-up — copies the cleaned text"
        case .openWording: return "Set up a text model in Whisper ASR → System → Text model"
        case .copyOriginal: return "Copy the original text"
        case .copyResult: return "Copy the edited text"
        case .retryEdit: return "Retry the edit — the text stays as it is until it works"
        case .copyAnswer: return "Copy the answer — nothing is pasted"
        case .openAnswer: return "Open in the browser"
        case .openLink: return "Open the source in the browser"
        case .speakAnswer: return "Read the answer aloud"
        case .stopSpeaking: return "Stop reading aloud"
        case .retryAssistant: return "Ask the same question again"
        case .confirmGo: return "Go ahead"
        case .confirmCancel: return "Cancel — nothing is done"
        case let .choose(n): return "Pick \(n)"
        case .openAssistantSettings: return "Open the Assistant settings in Whisper ASR"
        case .undoNote: return "Undo — take it out of the note"
        case .openNote: return "Open the note in Whisper ASR"
        case .dismissCard: return "Done"
        case .stopCall: return "Stop recording and upload the call"
        case .keepCall: return "Keep recording"
        case .addMark: return "Mark this moment"
        case .fixSystemAudio: return "Open the System Audio Recording permission"
        case .retryCallUpload: return "Upload the call again"
        case .openCall: return "Open the call in Whisper ASR"
        }
    }
}

/// P8.1 item 5 (#76-1 A): the words above today's row — the tail of the preview, settled words in the label colour,
/// still-changing ones dimmed (`T2`); all dimmed (`T3`) while paused or once released. Never pasted, never logged.
public struct PillPreview: Equatable, Sendable {
    /// The settled part of the shown tail (may start with "…").
    public var stable: String
    /// The still-changing words at the end.
    public var tentative: String
    /// Paused (busy > 5 s) or released (the final pass is running): every word dimmed.
    public var dimmed: Bool
    public var direction: PreviewDirection

    public init(stable: String, tentative: String, dimmed: Bool, direction: PreviewDirection) {
        self.stable = stable
        self.tentative = tentative
        self.dimmed = dimmed
        self.direction = direction
    }

    /// The pill's preview from a snapshot (nil = no words: today's 56 pt pill, never an empty box).
    public static func make(_ s: PreviewSnapshot, released: Bool, max: Int = PreviewRules.pillCharacters) -> PillPreview? {
        guard s.hasWords else { return nil }
        switch s.state {
        case .live, .paused, .waiting: break
        case .off, .failed: return nil
        }
        let shown = PreviewRules.split(stable: s.stable, tentative: s.tentative, max: max)
        let text = [shown.stable, shown.tentative].filter { !$0.isEmpty }.joined(separator: " ")
        return PillPreview(stable: shown.stable, tentative: shown.tentative, dimmed: released || s.state == .paused,
                           direction: PreviewRules.direction(text.replacingOccurrences(of: "…", with: "")))
    }

    /// What VoiceOver reads: the settled words only (the changing ones are not announced).
    public var spoken: String { stable.replacingOccurrences(of: "…", with: "").trimmingCharacters(in: .whitespaces) }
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
    /// P8.1 item 6: what signs in to the server (a refused key says "pair again in Settings → Server").
    public var credential: CredentialKind = .password
    /// Review W2: the take was refused before recording (a changed certificate / a blocked password).
    public var notRecorded = false
    /// Seconds in the current phase (transcribing for more than `waitingAfter` reads "still waiting").
    public var phaseSeconds: Double = 0
    /// The microphone fallback, worded (`micNotice`), shown for the first seconds of the take: the short line
    /// (`Using MacBook Pro Microphone`, never cut) and the full reason (tooltip / VoiceOver).
    public var micNotice: String? = nil
    public var micNoticeDetail: String? = nil
    /// GS-5: the take's frozen clean-up style (nil = this take is not cleaned up).
    public var cleanupStyle: CleanupStyle? = nil
    /// CLEANUP_TIMEOUT_SEC (the purple budget bar while cleaning up).
    public var cleanupTimeout: Double = Double(CleanupTimeout.defaultSeconds)
    /// The app's text model, when known (`gemma-4-26b-a4b-qat`).
    public var textModel: String? = nil
    /// A Retry clean-up is running (no `As spoken`: the text is already typed).
    public var cleanupRetry = false
    /// The delivered text is the clean-up (`Done · cleaned up`).
    public var cleaned = false
    /// P8.1 item 3: the selection's first words (`“hey can u send me the file…”`, never more), the spoken instruction,
    /// the edit key as shown (`⌃⌥E`) and EDIT_TIMEOUT_SEC (the purple budget bar while editing).
    public var selectionPreview: String? = nil
    public var instruction: String? = nil
    public var editKey: String = "⌃⌥E"
    /// P8.1 item 4: the assistant key as shown (`⌃⌥A`).
    public var assistantKey: String = "⌃⌥A"
    public var editTimeout: Double = Double(EditRules.defaultTimeoutSec)
    /// The app sent the refused rewrite (`rejected_text`): `Not changed` offers Result (copy only).
    public var hasRejectedText = false
    /// The instruction was cut to the server's 500 characters (S8).
    public var instructionShortened = false
    /// P8.1 item 5: the take's streaming preview (`.off` = none: today's pill exactly).
    public var preview = PreviewSnapshot()
    /// P8.1 item 4: the assistant's command, reply, failure and Read aloud.
    public var assistant = AssistantPillInput()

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
    /// P8.1 item 3 (#74-3, owner: two compact buttons in the 300 pt pill): `Replaced · [Original] [Result]`.
    public var secondAction: PillAction? = nil
    /// GS-5: the clean-up's spinner and budget bar are purple.
    public var cleaning = false
    /// 0…1 of the clean-up's time budget used (the purple bar under `Cleaning up…`); nil = no bar.
    public var progress: Double? = nil
    /// P8.1 item 5 (#76-1 A): the preview's words; the pill grows upward to two lines (300 × 94 pt) while set.
    public var preview: PillPreview? = nil
    /// P8.1 item 4 (#75-4 A): the pill grows into the 360 pt answer / confirm / choose card while set.
    public var card: AssistantCard? = nil
    /// P8.1 item 4: the assistant's teal (bars, spinner, glyph, bar).
    public var assistant = false
    /// The dwell does not count (Read aloud plays).
    public var pinned = false
    /// #75-4: the answer card hides 30 s after the LAST hover (leaving the card starts the 30 s again).
    public var resetsDwellOnHover = false
    /// P5 S4: the one button drawn filled blue (Fix, Call ended's Stop); a call's `stopCall` is otherwise the red stop.
    public var filled: PillAction? = nil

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
    /// P8.1 item 3: a refusal before anything was recorded (no selection, a password field, …) shows for 2 s.
    public static let noticeHide = 2.0
    /// Transcribing longer than this says the app is busy (Linux WAITING_AFTER).
    public static let waitingAfter = 20.0
    /// The microphone notice replaces line 2 for this long at the start of a take.
    public static let noticeSeconds = 4.0
    public static let pastedTooltip = "Pasted with ⌘V — if nothing appeared, press Copy."
    public static let cancelTooltip = "Cancel · esc"
    public static let bubbleTooltip = "Hold to dictate"

    public var isEmpty: Bool { title.isEmpty && subtitle.isEmpty }

    /// #76-1 A: today's pill, and the two-line pill with the preview's words above today's row.
    public static let rowHeight = 56.0
    public static let previewHeight = 94.0
    public var height: Double { preview == nil ? Self.rowHeight : Self.previewHeight }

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
        if let c = assistant(i) { return c }
        switch i.phase {
        case .idle:
            return PillContent(title: "", subtitle: "")
        case .listening:
            return listening(i)
        case .limitReached:
            var c = PillContent(title: "Limit reached", subtitle: "Transcribing \(UIText.humanDuration(i.elapsed)) of audio",
                                glyph: .spinner)
            c.preview = PillPreview.make(i.preview, released: true)
            return c
        case .transcribing:
            return transcribing(i)
        case .translating:
            return translatingContent(i)
        case .reading:
            var c = PillContent(title: "Edit selection", subtitle: "Reading the selection…", glyph: .spinner,
                                tooltip: "Reading the selected text — × or esc stops; nothing is sent.")
            c.cleaning = true
            c.dismissible = true                       // review W6: × / esc cancel the read (and the take)
            return c
        case .editing:
            return editingContent(i)
        case .edited:
            var c = PillContent(title: "Replaced", subtitle: "⌘Z to undo", glyph: .symbol(.edit), action: .copyOriginal,
                                dwell: pasteHide, tooltip: "The edited text replaced the selection — ⌘Z in the app brings the original back.")
            c.secondAction = .copyResult
            c.cleaning = true
            return c
        case let .editCopied(why):
            var c = PillContent(title: "Edited text copied", subtitle: editCopiedLine(why), glyph: .symbol(.edit),
                                action: .copy, dwell: pasteHide, tooltip: editCopiedTooltip(why))
            c.cleaning = true
            return c
        case let .editUnchanged(reason, op):
            // #74-3 state 8: Result copies the refused rewrite (never pastes); only when the app sent it.
            let result = i.hasRejectedText && reason != "guard:empty"
            return PillContent(title: "Not changed", subtitle: EditRules.reasonWords(reason, op: op), glyph: .symbol(.info),
                               action: result ? .copyResult : nil, dwell: errorHide,
                               tooltip: "The text model's rewrite was refused — the text is unchanged."
                                   + (result ? " Result copies the refused rewrite." : ""))
        case .typing:
            // A paste takes milliseconds: keep what the pill said while the text was being made.
            if i.mode == .edit {
                var c = editingContent(i)
                c.dismissible = false
                c.progress = nil
                return c
            }
            if i.mode == .translate && TranslateTargets.usesTextModel(i.target) { return translatingContent(i) }
            if i.cleanupStyle != nil {
                var c = cleaningContent(i)
                c.action = nil
                c.progress = nil
                return c
            }
            return transcribing(i)
        case .cleaningUp:
            return cleaningContent(i)
        case .pasted where i.cleaned:
            var c = PillContent(title: "Done · cleaned up", subtitle: UIText.quote(i.text), glyph: .symbol(.sparkle),
                                action: .copy, dwell: pasteHide, tooltip: cleanedTooltip(i))
            c.cleaning = true
            return c
        case .pasted:
            return PillContent(title: "Done · pasted", subtitle: UIText.quote(i.text), action: .copy, dwell: pasteHide,
                               tooltip: pastedTooltip)
        case .copied where i.cleaned:
            var c = PillContent(title: "Copied · cleaned up", subtitle: "Press ⌘V to paste", glyph: .symbol(.sparkle),
                                tone: .muted, action: .copy, dwell: pasteHide)
            c.cleaning = true
            return c
        case .copied:
            return PillContent(title: "Copied", subtitle: "Press ⌘V to paste", tone: .muted, action: .copy, dwell: pasteHide)
        case let .pastedRaw(f):
            return asSpoken(f, title: "Pasted as spoken", copied: false)
        case let .copiedRaw(f):
            return asSpoken(f, title: "Copied as spoken", copied: true)
        case .cleanedCopied:
            var c = PillContent(title: "Cleaned text copied", subtitle: "Press ⌘V to use it", glyph: .symbol(.sparkle),
                                action: .copy, dwell: pasteHide, tooltip: "The cleaned text is on the clipboard — the text already typed is unchanged.")
            c.cleaning = true
            return c
        case let .failed(e):
            return failed(e, i)
        case .asking, .answered:
            return PillContent(title: "", subtitle: "")          // `assistant(_:)` answered these
        }
    }

    static func listening(_ i: PillInput) -> PillContent {
        var second: String
        if i.mode == .assistant {
            // #75-4 state 1: teal bars, `Ask about your recordings`.
            var c = PillContent(title: UIText.mmss(i.elapsed), subtitle: i.quiet.map { String(format: "\(askLine) · quiet %.1f s", $0) } ?? askLine,
                                glyph: i.quiet == nil ? .bars : .quiet, action: .stop,
                                tooltip: "Ask about your recordings — the answer is shown, never pasted. esc cancels.", cancellable: true)
            if let notice = i.micNotice, i.elapsed < noticeSeconds {
                c.subtitle = notice
                c.tooltip = i.micNoticeDetail
            }
            c.assistant = true
            return c
        }
        if i.mode == .edit {
            // #74-3 state 1: `Edit · “first words…”`; the countdown replaces the words.
            second = "Edit"
            if i.quiet == nil, let p = i.selectionPreview { second += " · \(p)" }
        } else if i.mode == .translate {
            // 45d: while the auto-stop counts, the target name gives way to the countdown.
            second = "Translate"
            if i.quiet == nil { second += " → \(TranslateTargets.name(i.target))" }
        } else {
            second = "Dictate"
            if let name = UIText.languageNames[i.language] { second += " · \(name)" }
        }
        // P8.1 item 5 (#76-1): the words wait while the worker is busy; a preview that was on and stopped says so.
        let words = PillPreview.make(i.preview, released: false)
        if i.quiet == nil {
            if i.preview.state == .paused, words != nil {
                second = "\(i.mode == .edit ? "Edit" : i.mode == .translate ? "Translate" : "Dictate") · preview paused"
            } else if i.mode == .translate, words != nil {
                second += " · on release"
            } else if i.preview.failed {
                second += " · no preview"
            }
        }
        if let q = i.quiet { second += String(format: " · quiet %.1f s", q) }
        var tip: String? = nil
        if let notice = i.micNotice, i.elapsed < noticeSeconds {
            second = notice
            tip = i.micNoticeDetail
        }
        if tip == nil, words != nil { tip = previewTooltip }
        var c = PillContent(title: UIText.mmss(i.elapsed), subtitle: second, glyph: i.quiet == nil ? .bars : .quiet,
                            action: .stop, tooltip: tip, cancellable: true, translating: i.mode == .translate)
            .tinted(edit: i.mode == .edit)
        c.preview = words
        return c
    }

    /// The preview's tooltip (the words are a preview; what is pasted is transcribed again at release).
    public static let previewTooltip = "A preview of what you're saying — when you stop, the whole take is transcribed again, then pasted."

    /// The edit take's bars are purple (the text model's colour, #74 owner answer 5).
    func tinted(edit: Bool) -> PillContent {
        var c = self
        if edit { c.cleaning = true }
        return c
    }

    /// #74-3 state 3: `Editing…` / `“make it formal” · <model>`, purple spinner and budget bar, × cancels.
    static func editingContent(_ i: PillInput) -> PillContent {
        let said = i.instructionShortened ? "Instruction shortened" : i.instruction.map { EditRules.preview($0) } ?? "the instruction"
        var c = PillContent(title: "Editing…", subtitle: "\(said) · \(shortModel(i.textModel))", glyph: .spinner,
                            tooltip: "Editing with the text model\(i.textModel.map { " (\($0))" } ?? ""). × or esc stops it — the text stays as it is.")
        c.cleaning = true
        c.dismissible = true
        c.progress = min(1, max(0, i.phaseSeconds / max(1, i.editTimeout)))
        return c
    }

    static func editCopiedLine(_ why: EditCopyReason) -> String {
        switch why {
        case .terminal: return "Terminal · press ⌘V"
        case .readOnly: return "Read-only text · press ⌘V"
        case .moved: return "Selection changed · press ⌘V"
        case .noAccess: return "Accessibility is off · press ⌘V"
        }
    }

    static func editCopiedTooltip(_ why: EditCopyReason) -> String {
        switch why {
        case .terminal: return "Terminals are copy-only (a pasted line break could run a command). The edited text is on the clipboard."
        case .readOnly: return "The selected text can't be changed there. The edited text is on the clipboard."
        case .moved: return "Another app came to the front or the selection changed, so nothing was pasted. The edited text is on the clipboard."
        case .noAccess: return "Without Accessibility nothing can be pasted. The edited text is on the clipboard."
        }
    }

    static func transcribing(_ i: PillInput) -> PillContent {
        var c = transcribingRow(i)
        // #76 (owner, open question 2): the words stay, dimmed, while the final pass runs.
        if i.phase == .transcribing { c.preview = PillPreview.make(i.preview, released: true) }
        return c
    }

    static func transcribingRow(_ i: PillInput) -> PillContent {
        let audio = UIText.humanDuration(i.elapsed)
        if i.stopReason == .limit {
            return PillContent(title: "Limit reached", subtitle: "Transcribing \(audio) of audio", glyph: .spinner)
        }
        let second: String
        if i.mode == .edit && i.phaseSeconds < waitingAfter && i.stopReason != .limit {
            return PillContent(title: "Transcribing…", subtitle: "the instruction · \(audio) of audio", glyph: .spinner)
        }
        if i.mode == .assistant && i.phaseSeconds < waitingAfter && i.stopReason != .limit {
            return PillContent(title: "Transcribing…", subtitle: "your question · \(audio) of audio", glyph: .spinner)
        }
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

    /// The model's short name, as #58b draws it: `gemma-4-26b` from `google/gemma-4-26b-a4b-qat` — the publisher
    /// dropped and the name cut after its size (`26b`, `1.7b`, `2b`), so line 2 never ends in … for a known model.
    /// A name without a size is kept whole (the full id is in the tooltip).
    public static func shortModel(_ m: String?) -> String {
        guard let m, !m.isEmpty else { return "text model" }
        let base = m.split(separator: "/").last.map(String.init) ?? m
        let parts = base.split(separator: "-", omittingEmptySubsequences: false)
        if let i = parts.firstIndex(where: { isSize($0) }) { return parts[...i].joined(separator: "-") }
        return base
    }

    /// `26b`, `1.7b`, `350m` (case-insensitive).
    static func isSize(_ s: Substring) -> Bool {
        let l = s.lowercased()
        guard let last = l.last, last == "b" || last == "m" else { return false }
        let n = l.dropLast()
        return !n.isEmpty && n.allSatisfy { $0.isNumber || $0 == "." } && n.first!.isNumber
    }

    /// #58b state 2: `Cleaning up…` / `00:02 · gemma-4-26b` + `As spoken`, the purple bar = the timeout budget.
    static func cleaningContent(_ i: PillInput) -> PillContent {
        let line = i.cleanupRetry ? "Retrying · \(shortModel(i.textModel))" : "\(UIText.mmss(i.phaseSeconds)) · \(shortModel(i.textModel))"
        let model = i.textModel.map { " (\($0))" } ?? ""
        var c = PillContent(title: "Cleaning up…", subtitle: line, glyph: .spinner,
                            action: i.cleanupRetry ? nil : .pasteAsSpoken,
                            tooltip: i.cleanupRetry ? "Cleaning the text again\(model) — it is copied when ready. × stops it."
                                                    : "Cleaning up with the text model\(model). As spoken pastes the words now.")
        c.cleaning = true
        // Fix round (QA): a Retry clean-up only copies, so it can be dismissed (× drops it; a new press does too).
        c.dismissible = i.cleanupRetry
        c.progress = min(1, max(0, i.phaseSeconds / max(1, i.cleanupTimeout)))
        return c
    }

    static func cleanedTooltip(_ i: PillInput) -> String {
        let style = i.cleanupStyle.map { " (\($0.title))" } ?? ""
        return "Cleaned by \(shortModel(i.textModel))\(style), pasted with ⌘V."
    }

    /// The pill's line 2 for a fallback (#58b states 4, 6, 7).
    public static func fallbackLine(_ f: CleanupFallback) -> String {
        switch f {
        case .tooSlow: return "Clean-up took too long"
        case .noTextModel: return "No text model — set one in System → Text model"
        case let .failed(why): return "Couldn't clean up: \(UIText.oneLine(why))"
        }
    }

    /// The pill's own line 2 for a fallback: the server's reason alone for a failure (the title already says the text
    /// went in as spoken; `fallbackLine` with "Couldn't clean up:" is the tooltip), so it stays readable at 300 pt.
    public static func pillLine(_ f: CleanupFallback) -> String {
        guard case let .failed(why) = f else { return fallbackLine(f) }
        let r = UIText.oneLine(why)
        return r.prefix(1).uppercased() + r.dropFirst()
    }

    static func asSpoken(_ f: CleanupFallback, title: String, copied: Bool) -> PillContent {
        let line = pillLine(f)
        let lead = copied ? "The text as spoken is on the clipboard — press ⌘V. " : "The text was typed as spoken. "
        switch f {
        case .noTextModel:
            return PillContent(title: title, subtitle: line, glyph: .symbol(.info), action: .openWording, dwell: errorHide,
                               tooltip: lead + "No text model is set up — pick one in Whisper ASR → System → Text model.")
        case .tooSlow, .failed:
            return PillContent(title: title, subtitle: line, glyph: .symbol(.asSpoken), action: .retryCleanup, dwell: errorHide,
                               tooltip: lead + fallbackLine(f) + ".")
        }
    }

    static func translatingContent(_ i: PillInput) -> PillContent {
        PillContent(title: "Translating…", subtitle: "into \(TranslateTargets.name(i.target)) · text model", glyph: .spinner)
    }

    static func failed(_ e: DictateError, _ i: PillInput) -> PillContent {
        func error(_ title: String, _ second: String, _ action: PillAction? = .retry) -> PillContent {
            PillContent(title: title, subtitle: UIText.oneLine(second), tone: .error, action: action, dwell: errorHide,
                        tooltip: UIText.oneLine(e.message))
        }
        // P8.1 item 6 (#77-12): a server that is not this Mac, and the three certificate / password stops.
        if let r = ServerStatusText.pill(e, server: ServerContext(appURL: i.appURL, credential: i.credential),
                                         notRecorded: i.notRecorded) {
            switch r.kind {
            case let .error(a): return error(r.title, r.subtitle, a)
            case let .neutral(a):
                return PillContent(title: r.title, subtitle: UIText.oneLine(r.subtitle), tone: .normal, action: a, dwell: errorHide,
                                   tooltip: UIText.oneLine(e.message))
            }
        }
        switch e {
        case .untrustedCertificate, .certificateChanged, .plainPasswordBlocked:
            return error("Server", e.message)               // handled by `ServerStatusText.pill` above
        case .unreachable:
            return error("Can't reach the app", UIText.hostPort(i.appURL))
        case .wrongPassword:
            return error("Wrong password", "Check Settings → Server", .openSettings(.server))
        case let .rateLimited(after):
            return error("Wrong password", "Locked for \(after ?? 30) s — check Settings → Server", .openSettings(.server))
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
        case .noSpeech where i.mode == .edit, .tooShort where i.mode == .edit:
            return PillContent(title: "Didn't hear an instruction", subtitle: "Text unchanged", tone: .muted, dwell: errorHide,
                               tooltip: "Nothing was heard — select the text again, press \(i.editKey) and say the change.")
        case .noSpeech where i.mode == .assistant, .tooShort where i.mode == .assistant:
            var c = PillContent(title: "Didn't hear a question", subtitle: "Press \(i.assistantKey) and ask again", tone: .muted,
                                dwell: errorHide, tooltip: "Nothing was heard — press the assistant key and ask about your recordings.")
            c.assistant = true
            return c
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
        case .noSelection:
            return PillContent(title: "Select some text first", subtitle: "Then press \(i.editKey) and say the change",
                               glyph: .symbol(.info), dwell: noticeHide)
        case .secureField:
            return PillContent(title: "Can't edit a password field", subtitle: "Nothing was read", glyph: .symbol(.lock),
                               dwell: noticeHide)
        case .secureInput:
            return PillContent(title: "Secure input is on", subtitle: "Nothing was read", glyph: .symbol(.lock),
                               dwell: noticeHide, tooltip: "An app is protecting what you type (a password prompt, a terminal's Secure Keyboard Entry). Nothing was read.")
        case .selectionTooLong:
            return PillContent(title: "Selection too long to edit", subtitle: "Max 20 000 characters", glyph: .symbol(.info),
                               dwell: noticeHide)
        case .keysHeld:
            return PillContent(title: "Release the keys", subtitle: "then try again", glyph: .symbol(.info), dwell: noticeHide,
                               tooltip: "The selection is copied with ⌘C once the shortcut's keys are up.")
        case .editNeedsAccessibility:
            return PillContent(title: "Needs Accessibility", subtitle: "Edit reads the selection and pastes",
                               glyph: .symbol(.info), action: .openSettings(.permissions), dwell: errorHide,
                               tooltip: UIText.oneLine(e.message))
        case .notAnEdit:
            return PillContent(title: "That isn't an edit", subtitle: "Try “make it shorter”", glyph: .symbol(.info),
                               dwell: errorHide, tooltip: "Say how to change the selected text — a question or a command is refused. The text is unchanged.")
        case let .editTimeout(seconds):
            return PillContent(title: "Edit took too long", subtitle: "Text unchanged · \(seconds) s", tone: .error,
                               action: .retryEdit, dwell: errorHide, tooltip: UIText.oneLine(e.message))
        case let .editFailed(code, detail):
            if code == "no_text_model" {
                return PillContent(title: "No text model", subtitle: "Set one in System → Text model · text unchanged", tone: .error,
                                   action: .openWording, dwell: errorHide, tooltip: UIText.oneLine(e.message))
            }
            return error("Couldn't edit", detail.isEmpty ? "text unchanged" : detail, .retryEdit)
        case .dictionaryEcho:
            // #58b state 8: nothing typed (always on, even with Clean up off).
            // Review S2: Copy keeps the words reachable (nothing was typed).
            return PillContent(title: "Didn't paste", subtitle: "That sounded like your dictionary list",
                               glyph: .symbol(.dictionary), tone: .error, action: .copy, dwell: errorHide,
                               tooltip: e.message + " — Copy puts what was heard on the clipboard.")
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
