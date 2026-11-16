// Whisper Dictate (macOS) — P8.1 item 4 (#75-4 A, approved 10 Nov): the assistant's words in the pill — listening,
// thinking, running (part n of m), refused, no match, needs a text model, took too long, reading aloud, expired — and
// the 360 pt answer card the pill grows into (understood line, answer max 8 lines then scroll, sources, the cloud note,
// Read aloud · Open · Copy ↩), the confirm card (Cancel esc · Go ↩) and the choose card (keys 1–3). Pure: the app's
// PillView lays it out and the tests read every string. Teal is the assistant's colour; never the only signal.
import DictateCore
import Foundation

/// What the pill is told about the assistant (a snapshot of the coordinator).
public struct AssistantPillInput: Equatable, Sendable {
    /// The command as sent (memory only).
    public var command: String? = nil
    public var reply: AssistantReply? = nil
    public var failure: AssistantFailure? = nil
    public var speaking: AnswerSpeech? = nil
    public var speakingPosition: Double = 0
    /// This Mac can play a spoken answer and a voice exists (`TakeCoordinator.canSpeakAnswer`).
    public var canSpeak = false
    /// Seconds since the confirm / choose card was shown (its token expires `expires_sec` later).
    public var shownFor: Double = 0
    /// The pill's Retry is offered (`TakeCoordinator.canRetryAssistant`).
    public var canRetry = false
    public init() {}
}

/// One button on the card.
public struct AssistantCardButton: Equatable, Sendable {
    public var action: PillAction
    public var label: String
    public var enabled = true
    /// The default button (Return): filled, with `↩`.
    public var isDefault = false
    /// `esc` after the label (Cancel).
    public var escHint = false
    /// Review W1: a documents / cloud (paid) Go is never the plain Return — `⌘↩` (or a click) only.
    public var commandReturn = false
    /// P9 #79-15: drawn filled like the default button, but still ⌘↩ only (`Add ⌘↩` on the note_add confirm).
    public var filled = false
    public var help: String
    public init(action: PillAction, label: String, enabled: Bool = true, isDefault: Bool = false, escHint: Bool = false,
                commandReturn: Bool = false, help: String) {
        self.commandReturn = commandReturn
        self.action = action
        self.label = label
        self.enabled = enabled
        self.isDefault = isDefault
        self.escHint = escHint
        self.help = help
    }
}

/// The 360 pt card (#75-4 A states 4–9).
public struct AssistantCard: Equatable, Sendable {
    public enum Kind: Equatable, Sendable { case answer, confirm, choose }
    /// P9 #79-15: `added` = the teal check bubble (added to a note), `problem` = the red question bubble (couldn't add).
    public enum Glyph: Equatable, Sendable { case ask, warning, list, added, problem }

    public struct Link: Equatable, Sendable {
        public var label: String
        public var path: String
    }

    public struct Choice: Equatable, Sendable {
        /// 1…3 (the key that picks it).
        public var key: Int
        public var title: String
        public var meta: String
    }

    public var kind: Kind
    public var glyph: Glyph
    /// The understood line (answer), the question (confirm), `Which one?` (choose).
    public var title: String
    public var meta: String
    /// The answer text (pre-line, bullets kept) or the confirm's sentence.
    public var body: String
    public var rtl: Bool
    public var sourcesLabel: String
    public var sources: [Link]
    /// "Answered by OpenCode Go (cloud): the matching transcript lines left this Mac. Audio stayed here."
    public var cloudNote: String?
    public var buttons: [AssistantCardButton]
    public var choices: [Choice]
    /// `Press 1–3` (choose).
    public var footer: String?
    /// P9 #79-15: a wrapped line above the buttons (`Your words are kept — …`).
    public var note: String? = nil
    /// P9 #79-15: the body is a quote (a teal bar on its leading edge).
    public var quote = false
    /// The meta line wraps to this many lines (#79-15's older-server line wraps; elsewhere one line, cut in the middle).
    public var metaLines = 1
    /// Review W1: a Return within this long of the card showing is ignored (a stray key from the app you were in).
    public static let returnGuard = 0.6

    /// What Return (`command`: ⌘Return) does `shownFor` seconds after the card showed (nil = nothing).
    public func returnAction(shownFor: Double, command: Bool) -> PillAction? {
        guard shownFor >= Self.returnGuard else { return nil }
        if command, let b = buttons.first(where: { $0.commandReturn && $0.enabled }) { return b.action }
        return buttons.first(where: { $0.isDefault && $0.enabled })?.action
    }

    /// VoiceOver: the card is a dialog labelled by its title; the answer is read once.
    public var accessibilityLabel: String { [title, body].filter { !$0.isEmpty }.joined(separator: ". ") }
}

extension PillAction {
    /// The card's and the assistant pill's actions.
    public var isAssistant: Bool {
        switch self {
        case .copyAnswer, .openAnswer, .openLink, .speakAnswer, .stopSpeaking, .retryAssistant, .confirmGo, .confirmCancel,
             .choose, .openAssistantSettings:
            return true
        default: return false
        }
    }
}

extension PillContent {
    /// The listening line (#75-4 state 1).
    public static let askLine = "Ask about your recordings"
    public static let noVoiceHelp = "No voice installed — download one in System → Voices"
    public static let companionOfflineHelp = "The voice companion is offline — start it in System → Voices"

    /// The assistant phases' content (nil = not an assistant phase: `make` carries on).
    static func assistant(_ i: PillInput) -> PillContent? {
        let a = i.assistant
        switch i.phase {
        case .asking:
            return asking(i, a)
        case let .answered(kind):
            if let s = a.speaking { return speakingContent(s, position: a.speakingPosition) }
            return answered(kind, i, a)
        default:
            return nil
        }
    }

    /// `Thinking…` / the understood line (or the question), × cancels; a running task shows its step and a bar.
    static func asking(_ i: PillInput, _ a: AssistantPillInput) -> PillContent {
        let said = a.command.map { UIText.quote($0) } ?? "your question"
        var c: PillContent
        if let r = a.reply, r.status == .running, let p = r.progress, !p.step.isEmpty {
            let line = [r.understood ?? said, r.model.map { shortModel($0) }].compactMap { $0 }.joined(separator: " · ")
            c = PillContent(title: stepTitle(p.step), subtitle: line, glyph: .spinner,
                            tooltip: "The assistant is working on it. × or esc cancels.")
            if p.total > 0 { c.progress = min(1, max(0, Double(p.done) / Double(p.total))) }
        } else {
            c = PillContent(title: "Thinking…", subtitle: a.reply?.understood ?? said, glyph: .spinner,
                            tooltip: "The assistant is working on it. × or esc cancels; nothing is pasted.")
        }
        c.dismissible = true
        c.assistant = true
        return c
    }

    /// `summarising part 2 of 4` → `Summarising… part 2 of 4`; any other step → capitalised with `…`.
    public static func stepTitle(_ step: String) -> String {
        let s = UIText.oneLine(step)
        guard let first = s.split(separator: " ").first else { return "Working…" }
        let head = first.prefix(1).uppercased() + first.dropFirst()
        let rest = s.dropFirst(first.count).trimmingCharacters(in: .whitespaces)
        return rest.isEmpty ? "\(head)…" : "\(head)… \(rest)"
    }

    static func speakingContent(_ s: AnswerSpeech, position: Double) -> PillContent {
        let voice = (s.voice ?? s.model).map { $0.prefix(1).uppercased() + $0.dropFirst() } ?? "Voice"
        let line = s.duration.map { "\(voice) · \(UIText.mmss(position).dropLeadingZero) of \(UIText.mmss($0).dropLeadingZero)" }
            ?? "\(voice) · getting ready…"
        var c = PillContent(title: "Reading aloud…", subtitle: line, glyph: .symbol(.speaker), action: .stopSpeaking,
                            dwell: AssistantRules.answerDwell, tooltip: "Reading the answer aloud — Stop or esc ends it.")
        c.assistant = true
        c.pinned = true
        return c
    }

    static func answered(_ kind: AssistantShown, _ i: PillInput, _ a: AssistantPillInput) -> PillContent {
        if let f = a.failure { return failure(f, i, a) }
        guard let r = a.reply else { return failure(AssistantFailure(code: "", detail: ""), i, a) }
        switch kind {
        case .done:
            var c = PillContent(title: r.understood ?? "Answer", subtitle: "", glyph: .symbol(.ask), action: .copyAnswer,
                                dwell: AssistantRules.answerDwell)
            c.card = r.intent == "note_add" && r.note != nil ? noteCard(r, a) : answerCard(r, a)
            c.assistant = true
            c.resetsDwellOnHover = true
            return c
        case .confirm:
            var c = PillContent(title: "Go ahead?", subtitle: "", glyph: .symbol(.info), action: .confirmGo,
                                dwell: max(1, (r.confirm?.expiresSec ?? AssistantRules.tokenSeconds) - a.shownFor))
            c.card = confirmCard(r, a)
            c.assistant = true
            return c
        case .choose:
            var c = PillContent(title: "Which one?", subtitle: "", glyph: .symbol(.info),
                                dwell: max(1, AssistantRules.tokenSeconds - a.shownFor))
            c.card = chooseCard(r, a)
            c.assistant = true
            return c
        case .refused:
            return refused(r)
        case .failed:
            return failedReply(r, a)
        case .cancelled:
            var c = PillContent(title: "Cancelled", subtitle: r.answer.map { UIText.oneLine($0.text) } ?? "Nothing was done",
                                glyph: .symbol(.info), tone: .muted, dwell: AssistantRules.noticeDwell,
                                tooltip: r.answer.map { UIText.oneLine($0.text) })
            c.assistant = true
            return c
        }
    }

    // MARK: the small pills (#75-4 states 10–13, 16)

    static func notice(_ title: String, _ line: String, action: PillAction? = nil, tone: PillTone = .normal,
                       glyph: PillGlyph = .symbol(.info), tooltip: String? = nil) -> PillContent {
        var c = PillContent(title: title, subtitle: line, glyph: tone == .error ? .none : glyph, tone: tone, action: action,
                            dwell: AssistantRules.noticeDwell, tooltip: tooltip)
        c.assistant = true
        return c
    }

    static func refused(_ r: AssistantReply) -> PillContent {
        let said = r.answer.map { UIText.oneLine($0.text) }
        switch r.errorCode {
        case "no_match":
            return notice("Couldn't find it", said ?? "No recording has that name", tooltip: said)
        case "no_provider":
            return notice("No document provider", "Add one in the console", action: r.openAction == nil ? nil : .openAnswer,
                          tooltip: said)
        default:
            if r.status == .choose { return notice("Couldn't find it", said ?? "No recording matched", tooltip: said) }
            return notice("I can't do that", "Try “summarise my last recording”", tooltip: said)
        }
    }

    static func failedReply(_ r: AssistantReply, _ a: AssistantPillInput) -> PillContent {
        let retry: PillAction? = a.canRetry ? .retryAssistant : nil
        let said = r.answer.map { UIText.oneLine($0.text) } ?? r.errorDetail.map(UIText.oneLine)
        switch r.errorCode {
        case "timeout":
            let took = r.sec.map { " · \(UIText.mmss($0).dropLeadingZero)" } ?? ""
            return notice("The answer took too long", "Nothing changed\(took)", action: retry, tone: .error, tooltip: said)
        case "model_failed":
            return notice("The text model failed", said ?? "Nothing changed", action: retry, tone: .error, tooltip: said)
        case "bad_summary":
            return notice("Couldn't write a summary", "Nothing changed — try again", action: retry, tone: .error, tooltip: said)
        case "expired":
            return notice("That question expired", "Ask again", tooltip: said)
        default:
            return notice("The assistant failed", said ?? "Nothing changed", action: retry, tone: .error, tooltip: said)
        }
    }

    static func failure(_ f: AssistantFailure, _ i: PillInput, _ a: AssistantPillInput) -> PillContent {
        let retry: PillAction? = a.canRetry ? .retryAssistant : nil
        let detail = UIText.oneLine(f.detail)
        switch f.code {
        case "no_text_model":
            return notice("Needs a text model", "Set one in the console", action: .openWording, tone: .error,
                          tooltip: "Summaries and questions need a text model — set one in Whisper ASR → System → Text model.")
        case "assistant_off":
            return notice("The assistant is off", "Turn it on in the console", action: .openAssistantSettings,
                          tooltip: "The Assistant switch is off in Whisper ASR → System → Assistant.")
        case "busy":
            return notice("The assistant is busy", "Try again in a moment", action: retry)
        case "expired", "used", "unknown_token":
            return notice("That question expired", "Ask again")
        case "not_found":
            return notice("That question expired", "The app restarted — ask again")
        case "unauthorized":
            return notice("Wrong password", "Check Settings → Server", action: .openSettings(.server), tone: .error)
        case "unreachable", "bad_url":
            return notice("Can't reach the app", UIText.hostPort(i.appURL), action: retry, tone: .error, tooltip: detail)
        case "timeout", "client_timeout":
            let waited = UIText.mmss(AssistantRules.timeoutSec + AssistantRules.clientSlack).dropLeadingZero
            return notice("The answer took too long", "Nothing changed · \(waited)", action: retry, tone: .error)
        case "no_notes":
            var c = notice("Couldn't add to notes", NotesPill.olderServer(NotesPill.host(i.appURL)), action: .copyAnswer, tone: .error)
            c.card = AssistantCard(kind: .answer, glyph: .problem, title: "Couldn't add to notes",
                                   meta: NotesPill.olderServer(NotesPill.host(i.appURL)),
                                   body: AssistantRules.noteContent(a.command ?? ""),
                                   rtl: PreviewRules.direction(AssistantRules.noteContent(a.command ?? "")) == .rtl, sourcesLabel: "", sources: [],
                                   cloudNote: nil, buttons: [
                                       AssistantCardButton(action: .retryAssistant, label: "Try Again", help: "Ask again (after the update)"),
                                       AssistantCardButton(action: .copyAnswer, label: "Copy", isDefault: true,
                                                           help: "Copy your words — nothing is pasted (Return)"),
                                   ], choices: [], footer: nil)
            c.card?.note = "Your words are kept — copy them or try again after the update."
            c.card?.metaLines = 2
            c.card?.quote = true
            c.dwell = AssistantRules.answerDwell
            c.resetsDwellOnHover = true
            return c
        case "no_assistant_endpoint":
            return notice("No assistant in this app", "Update Whisper ASR to ask questions", tooltip: detail)
        case "text_too_long", "text_required", "bad_request":
            return notice("I can't do that", "Try a shorter question", tooltip: detail)
        default:
            return notice("The assistant failed", detail.isEmpty ? "Nothing changed" : detail, action: retry, tone: .error,
                          tooltip: detail)
        }
    }

    // MARK: the cards (#75-4 states 4–9)

    static func answerCard(_ r: AssistantReply, _ a: AssistantPillInput) -> AssistantCard {
        let meta = [r.model, r.cloud ? r.provider : nil, r.sec.map { String(format: "%.1f s", $0) }]
            .compactMap { $0 }.joined(separator: " · ")
        var buttons: [AssistantCardButton] = []
        if r.hasSpeak || r.speech.available || r.speech.reason == "no_voice" || r.speech.reason == "companion_offline" {
            let help = a.canSpeak ? "Read the answer aloud"
                : r.speech.reason == "companion_offline" ? companionOfflineHelp : noVoiceHelp
            buttons.append(AssistantCardButton(action: .speakAnswer, label: "Read aloud", enabled: a.canSpeak, help: help))
        }
        if let o = r.openAction {
            buttons.append(AssistantCardButton(action: .openAnswer, label: o.label, help: "\(o.label) in the browser"))
        }
        if r.copyText != nil {
            buttons.append(AssistantCardButton(action: .copyAnswer, label: "Copy", isDefault: true,
                                               help: "Copy the answer — nothing is pasted (Return)"))
        }
        let rtl = r.rtl
        let numbered = r.sources.count > 1
        let links = r.sources.prefix(5).enumerated().map { n, s in
            AssistantCard.Link(label: (numbered ? "[\(n + 1)] " : "") + s.title + (s.t.map { " " + UIText.mmss($0) } ?? ""),
                               path: s.path)
        }
        let cloud = r.cloud ? "Answered by \(r.provider ?? "a cloud model") (cloud): the matching transcript lines left this Mac. Audio stayed here." : nil
        return AssistantCard(kind: .answer, glyph: .ask, title: r.understood ?? "Answer", meta: meta,
                             body: r.answer?.text ?? "", rtl: rtl,
                             sourcesLabel: rtl ? "المصدر" : links.count > 1 ? "Sources" : "Source", sources: Array(links),
                             cloudNote: cloud, buttons: buttons, choices: [], footer: nil)
    }

    /// P9 #79-15: a `done` `note_add` — `Added to your Inbox note`, the words, `Inbox · Personal · 7 entries` (opens the
    /// note), Undo (the first 8 s) · Open Note · Done ↩.
    static func noteCard(_ r: AssistantReply, _ a: AssistantPillInput) -> AssistantCard {
        let n = r.note!
        let at = RecentDictationsMenu.clock(Date().addingTimeInterval(-a.shownFor), timeZone: .current)
        var buttons: [AssistantCardButton] = []
        if a.shownFor < NotesPill.undoSeconds {
            buttons.append(AssistantCardButton(action: .undoNote, label: "Undo", help: "Undo — take it out of the note"))
        }
        buttons.append(AssistantCardButton(action: .openNote, label: "Open Note", help: "Open the note in Whisper ASR"))
        buttons.append(AssistantCardButton(action: .dismissCard, label: "Done", isDefault: true, help: "Done (Return)"))
        let path = DictationID.isValid(n.noteID) ? "/#/note/\(n.noteID)" : "/#/notes"
        // An Arabic understood line sits in a bidi isolate so `· 13:05` stays after it in the left-to-right header.
        let said = (r.understood ?? a.command.map { UIText.quote($0) })
            .map { PreviewRules.direction($0) == .rtl ? "\u{2068}\($0)\u{2069}" : $0 }
        var card = AssistantCard(kind: .answer, glyph: .added, title: "Added to your \(n.title) note",
                                 meta: [said, at].compactMap { $0 }.joined(separator: " · "), body: r.answer?.text ?? "",
                                 rtl: r.rtl, sourcesLabel: "\(n.title) · \(n.folder) · \(n.entries) entries ·",
                                 sources: [AssistantCard.Link(label: "Open in Notes", path: path)],
                                 cloudNote: nil, buttons: buttons, choices: [], footer: nil)
        card.quote = true
        return card
    }

    /// P9 #79-15: a model-picked `note_add` asks first — teal `?`, the words as a quote, `Goes to Inbox · Personal`,
    /// Cancel esc · Add ⌘↩ (a side effect: never on a plain Return).
    static func noteConfirmCard(_ r: AssistantReply, _ a: AssistantPillInput) -> AssistantCard {
        let prompt = r.confirm?.prompt ?? r.answer?.text ?? ""
        let left = max(0, (r.confirm?.expiresSec ?? AssistantRules.tokenSeconds) - a.shownFor)
        var add = AssistantCardButton(action: .confirmGo, label: "Add", commandReturn: true,
                                      help: "Add to your Inbox note — click or press ⌘Return")
        add.filled = true
        var card = AssistantCard(kind: .confirm, glyph: .ask, title: "Add this to your notes?",
                                 meta: "the model picked “add to notes” · expires in \(AssistantRules.clock(left))",
                                 body: prompt, rtl: PreviewRules.direction(prompt) == .rtl, sourcesLabel: "", sources: [],
                                 cloudNote: nil, buttons: [
                                     AssistantCardButton(action: .confirmCancel, label: "Cancel", escHint: true,
                                                         help: "Cancel — nothing is added (esc)"),
                                     add,
                                 ], choices: [], footer: nil)
        card.quote = true
        card.note = "Goes to Inbox · Personal"
        card.metaLines = 2
        return card
    }

    static func confirmCard(_ r: AssistantReply, _ a: AssistantPillInput) -> AssistantCard {
        if r.intent == "note_add" { return noteConfirmCard(r, a) }
        let prompt = r.confirm?.prompt ?? r.answer?.text ?? ""
        let left = max(0, (r.confirm?.expiresSec ?? AssistantRules.tokenSeconds) - a.shownFor)
        let (question, go): (String, String)
        switch r.intent {
        case "documents": (question, go) = ("Generate documents?", "Generate")
        case "summarise": (question, go) = ("Summarise this recording?", "Summarise")
        case "record": (question, go) = ("Open the Record page?", "Open")
        case "translate_transcript": (question, go) = ("Translate this transcript?", "Translate")
        case "ask": (question, go) = ("Answer this question?", "Go")
        default: (question, go) = ("Go ahead?", "Go")
        }
        let rtl = r.rtl || PreviewRules.direction(prompt) == .rtl
        let meta = [r.understood.map { rtl ? $0 : $0 }, "expires in \(AssistantRules.clock(left))"].compactMap { $0 }
            .joined(separator: " · ")
        // Review W1: documents and anything that goes to a cloud / paid provider never confirm on a plain Return.
        let guarded = r.intent == "documents" || r.cloud || prompt.contains("(cloud") || prompt.contains("سحابي")
        let buttons = [
            AssistantCardButton(action: .confirmCancel, label: "Cancel", escHint: true, help: "Cancel — nothing is done (esc)"),
            guarded ? AssistantCardButton(action: .confirmGo, label: go, commandReturn: true,
                                          help: "\(go) — click or press ⌘Return (it leaves this Mac or costs money)")
                    : AssistantCardButton(action: .confirmGo, label: go, isDefault: true, help: "\(go) (Return)"),
        ]
        return AssistantCard(kind: .confirm, glyph: .warning, title: rtl ? prompt : question, meta: meta,
                             body: rtl ? "" : prompt, rtl: rtl, sourcesLabel: "", sources: [], cloudNote: nil,
                             buttons: buttons, choices: [], footer: nil)
    }

    static func chooseCard(_ r: AssistantReply, _ a: AssistantPillInput) -> AssistantCard {
        let left = max(0, AssistantRules.tokenSeconds - a.shownFor)
        let choices = r.choices.prefix(3).enumerated().map { n, c -> AssistantCard.Choice in
            let parts = c.label.components(separatedBy: " · ")
            return AssistantCard.Choice(key: n + 1, title: parts.first ?? c.label,
                                        meta: parts.dropFirst().joined(separator: " · "))
        }
        let title = r.answer.map { UIText.oneLine($0.text) }.flatMap { $0.isEmpty ? nil : $0 } ?? "Which one?"
        let meta = "\(choices.count) recordings match · expires in \(AssistantRules.clock(left))"
        return AssistantCard(kind: .choose, glyph: .list, title: title, meta: meta, body: "", rtl: r.rtl,
                             sourcesLabel: "", sources: [], cloudNote: nil,
                             buttons: [AssistantCardButton(action: .confirmCancel, label: "Cancel", escHint: true,
                                                           help: "Cancel — nothing is done (esc)")],
                             choices: Array(choices), footer: choices.count > 1 ? "Press 1–\(choices.count)" : "Press 1")
    }
}

extension String {
    /// `00:41` → `0:41` (the card's short clock).
    var dropLeadingZero: String { hasPrefix("0") && count > 4 ? String(dropFirst()) : self }
}

/// Review W2: who has the keyboard while the card (or Read aloud) shows. The card takes it when it appears; a click in
/// another app gives it back WITHOUT closing the card or stopping the audio; a click on the card takes it again; a new
/// card takes it again.
public struct CardFocus: Equatable, Sendable {
    public private(set) var shown: AssistantCard? = nil
    public private(set) var givenBack = false
    public init() {}

    /// The panel shows `card` (nil = no card: Read aloud's pill, or nothing). A different card takes the keys again.
    private var last: AssistantCard? = nil

    public mutating func show(_ card: AssistantCard?) {
        // The same card again (a tick, back from Read aloud) keeps the choice; only a different card takes the keys.
        if let c = card, c.kind != last?.kind || c.title != last?.title || c.body != last?.body {
            givenBack = false
            last = c
        }
        shown = card
    }

    public mutating func clickedElsewhere() { givenBack = true }
    public mutating func clickedCard() { givenBack = false }

    /// The panel should be key now.
    public func wantsKey(keyable: Bool) -> Bool { keyable && !givenBack }
}
