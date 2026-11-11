// P8.1 item 4 — #75-4 A (the pill grows into the 360 pt answer card; the 16 states) and #75-5 (Settings → Shortcuts'
// fourth row + header chip; menu Ask Assistant ⌃⌥A and Last Answer…). Pure models only; every card string is measured
// against the card's 360 pt.
import AppKit
@testable import DictateCore
@testable import DictateUI
import Foundation
import Testing

enum AssistantSample {
    static func reply(_ status: AssistantReply.Status, _ f: (inout AssistantReply) -> Void = { _ in }) -> AssistantReply {
        var r = AssistantReply(id: "task-1", status: status)
        r.intent = "summarise"
        r.understood = "Summarise “Weekly sync” (10 Nov, 42 min)"
        r.model = "sample-7b-instruct"
        r.provider = "LM Studio"
        r.engine = "local"
        r.sec = 6.8
        f(&r)
        return r
    }

    static func answered(_ text: String = "[sample] Weekly sync: the launch moves to 24 Nov; Sara owns the pricing page.",
                         _ f: (inout AssistantReply) -> Void = { _ in }) -> AssistantReply {
        reply(.done) {
            $0.answer = AssistantReply.Answer(text: text, lang: "en")
            $0.actions = [.copy(label: "Copy", text: text), .open(label: "Open recording", path: "/#/job/j1")]
            $0.sources = [AssistantReply.Source(title: "Weekly sync", t: nil, path: "/#/job/j1")]
            f(&$0)
        }
    }
}

@MainActor @Suite("#75-4 A: the assistant in the pill")
struct AssistantPillTests {
    func content(_ phase: TakePhase, _ f: (inout PillInput) -> Void = { _ in }) -> PillContent {
        var i = PillInput(phase: phase)
        i.mode = .assistant
        i.elapsed = 2
        f(&i)
        return PillContent.make(i)
    }

    func with(_ r: AssistantReply?, failure: AssistantFailure? = nil, _ f: @escaping (inout AssistantPillInput) -> Void = { _ in })
        -> (inout PillInput) -> Void {
        { i in
            i.assistant.reply = r
            i.assistant.failure = failure
            i.assistant.command = "summarise my last recording"
            f(&i.assistant)
        }
    }

    /// The card's title / meta / buttons fit the 360 pt card (title 2 lines, meta 1 line, buttons in one row).
    func fits(_ card: AssistantCard, _ name: String) {
        let width: CGFloat = 360 - 28 - 22 - 10 - 22 - 10
        let title = NSAttributedString(string: card.title, attributes: [.font: NSFont.systemFont(ofSize: 13.5, weight: .semibold)])
        let rect = title.boundingRect(with: NSSize(width: width, height: 1000), options: [.usesLineFragmentOrigin])
        #expect(rect.height <= 2 * 17.5, "\(name): the title fits two lines")
        let buttons = card.buttons.reduce(CGFloat(0)) { w, b in
            w + NSAttributedString(string: b.label + (b.isDefault ? " ↩" : "") + (b.escHint ? " esc" : "") + (b.commandReturn ? " ⌘↩" : ""),
                                   attributes: [.font: NSFont.systemFont(ofSize: 13, weight: .medium)]).size().width + 24 + 8
        }
        #expect(buttons <= 360 - 28, "\(name): the buttons fit one row (\(buttons))")
    }

    @Test func listeningIsTealAndSaysWhatToDo() {
        let c = content(.listening)
        #expect(c.title == "00:02" && c.subtitle == "Ask about your recordings" && c.action == .stop)
        #expect(c.assistant && c.glyph == .bars && c.cancellable && c.card == nil && c.preview == nil)
    }

    @Test func transcribingNamesTheQuestion() {
        let c = content(.transcribing) { $0.elapsed = 1.4 }
        #expect(c.title == "Transcribing…" && c.subtitle == "your question · 1.4 s of audio")
    }

    @Test func thinkingAndRunning() {
        let thinking = content(.asking, with(nil))
        #expect(thinking.title == "Thinking…" && thinking.subtitle == "“summarise my last recording”")
        #expect(thinking.dismissible && thinking.glyph == .spinner && thinking.assistant)
        let known = content(.asking, with(AssistantSample.reply(.running)))
        #expect(known.subtitle == "Summarise “Weekly sync” (10 Nov, 42 min)", "the understood line as soon as it is known")
        let running = content(.asking, with(AssistantSample.reply(.running) {
            $0.progress = AssistantReply.Progress(step: "summarising part 2 of 4", done: 1, total: 4)
        }))
        #expect(running.title == "Summarising… part 2 of 4" && running.progress == 0.25 && running.dismissible)
        #expect(running.subtitle == "Summarise “Weekly sync” (10 Nov, 42 min) · sample-7b", "the model's short name, as the clean-up pill")
        #expect(PillContent.stepTitle("writing documents") == "Writing… documents")
        #expect(PillContent.stepTitle("thinking") == "Thinking…")
    }

    @Test func theAnswerCard() throws {
        let c = content(.answered(.done), with(AssistantSample.answered()))
        let card = try #require(c.card)
        #expect(card.kind == .answer && card.glyph == .ask && card.title == "Summarise “Weekly sync” (10 Nov, 42 min)")
        #expect(card.meta == "sample-7b-instruct · 6.8 s" && card.body.hasPrefix("[sample] Weekly sync"))
        #expect(card.sources == [AssistantCard.Link(label: "Weekly sync", path: "/#/job/j1")] && card.sourcesLabel == "Source")
        #expect(card.cloudNote == nil && !card.rtl)
        #expect(card.buttons.map(\.label) == ["Read aloud", "Open recording", "Copy"])
        let read = card.buttons[0]
        #expect(!read.enabled && read.help == "No voice installed — download one in System → Voices")
        #expect(card.buttons.last?.isDefault == true && card.buttons.last?.action == .copyAnswer, "Copy ↩ is the default")
        #expect(c.dwell == 30 && c.resetsDwellOnHover)
        fits(card, "answer")
    }

    @Test func readAloudIsOfferedOnlyWithAVoice() throws {
        let r = AssistantSample.answered { $0.speech = AssistantReply.Speech(available: true, model: "paradee", voice: "Paradee", reason: nil) }
        let on = try #require(content(.answered(.done), with(r) { $0.canSpeak = true }).card)
        #expect(on.buttons[0].enabled && on.buttons[0].help == "Read the answer aloud")
        let offline = AssistantSample.answered { $0.speech = AssistantReply.Speech(available: false, reason: "companion_offline") }
        #expect(try #require(content(.answered(.done), with(offline)).card).buttons[0].help.contains("offline"))
        let off = AssistantSample.answered { $0.speech = AssistantReply.Speech(available: false, reason: "off") }
        #expect(try #require(content(.answered(.done), with(off)).card).buttons.map(\.label) == ["Open recording", "Copy"],
                "the console switched voice answers off: no button")
    }

    @Test func arabicIsRightToLeft() throws {
        let r = AssistantSample.answered("اجتماع التخطيط: تأجيل الإطلاق أسبوعاً واحداً.") {
            $0.answer?.lang = "ar"
            $0.understood = "لخّص «تخطيط الإطلاق»"
        }
        let card = try #require(content(.answered(.done), with(r)).card)
        #expect(card.rtl && card.sourcesLabel == "المصدر")
    }

    @Test func aCloudAnswerSaysSo() throws {
        let r = AssistantSample.answered {
            $0.cloud = true
            $0.engine = "cloud"
            $0.provider = "OpenCode Go"
            $0.model = "sample-cloud-model"
            $0.sources = [AssistantReply.Source(title: "Weekly sync", t: 812, path: "/#/job/j1?t=812"),
                          AssistantReply.Source(title: "Budget review", t: 95, path: "/#/job/j2?t=95")]
        }
        let card = try #require(content(.answered(.done), with(r)).card)
        #expect(card.cloudNote == "Answered by OpenCode Go (cloud): the matching transcript lines left this Mac. Audio stayed here.")
        #expect(card.meta == "sample-cloud-model · OpenCode Go · 6.8 s")
        #expect(card.sources.map(\.label) == ["[1] Weekly sync 13:32", "[2] Budget review 01:35"] && card.sourcesLabel == "Sources")
    }

    @Test func theConfirmCards() throws {
        let docs = AssistantSample.reply(.confirm) {
            $0.intent = "documents"
            $0.understood = "“Weekly sync” · 42 min"
            $0.confirm = AssistantReply.Confirm(token: "t", prompt: "Generate documents with Claude · Anthropic (cloud, paid)?")
        }
        let c = content(.answered(.confirm), with(docs))
        let card = try #require(c.card)
        #expect(card.kind == .confirm && card.glyph == .warning && card.title == "Generate documents?")
        #expect(card.meta == "“Weekly sync” · 42 min · expires in 2:00")
        #expect(card.body == "Generate documents with Claude · Anthropic (cloud, paid)?", "the provider is named")
        #expect(card.buttons.map(\.label) == ["Cancel", "Generate"] && card.buttons[0].escHint)
        #expect(!card.buttons[1].isDefault && card.buttons[1].commandReturn, "review W1: documents never confirm on a plain Return")
        #expect(c.dwell == 120)
        fits(card, "confirm documents")
        let later = try #require(content(.answered(.confirm), with(docs) { $0.shownFor = 75 }).card)
        #expect(later.meta.hasSuffix("expires in 0:45"))
        let long = AssistantSample.reply(.confirm) {
            $0.confirm = AssistantReply.Confirm(token: "t", prompt: "This recording is 64 min long. Summarising it takes about 3 minutes on sample-7b-instruct. Go ahead?")
        }
        let lc = try #require(content(.answered(.confirm), with(long)).card)
        #expect(lc.title == "Summarise this recording?" && lc.buttons.map(\.label) == ["Cancel", "Summarise"])
        #expect(lc.buttons[1].isDefault && !lc.buttons[1].commandReturn, "a local long summary: Return is Go")
        fits(lc, "confirm long summary")
    }

    /// Review W1: a stray Return never acts in the first 600 ms; a documents / cloud Go needs ⌘Return.
    @Test func returnIsGuarded() throws {
        let answer = try #require(content(.answered(.done), with(AssistantSample.answered())).card)
        #expect(answer.returnAction(shownFor: 0.2, command: false) == nil && answer.returnAction(shownFor: 0.59, command: true) == nil)
        #expect(answer.returnAction(shownFor: 0.6, command: false) == .copyAnswer)
        func confirm(_ f: (inout AssistantReply) -> Void) throws -> AssistantCard {
            try #require(content(.answered(.confirm), with(AssistantSample.reply(.confirm) {
                $0.confirm = AssistantReply.Confirm(token: "t", prompt: "Go ahead?")
                f(&$0)
            })).card)
        }
        let local = try confirm { _ in }
        #expect(local.returnAction(shownFor: 0.1, command: false) == nil && local.returnAction(shownFor: 1, command: false) == .confirmGo)
        let docs = try confirm { $0.intent = "documents" }
        #expect(docs.returnAction(shownFor: 5, command: false) == nil, "Return never confirms documents")
        #expect(docs.returnAction(shownFor: 0.3, command: true) == nil && docs.returnAction(shownFor: 5, command: true) == .confirmGo)
        let cloud = try confirm { $0.intent = "ask"; $0.cloud = true }
        #expect(cloud.returnAction(shownFor: 5, command: false) == nil && cloud.returnAction(shownFor: 5, command: true) == .confirmGo)
        let paid = try confirm { $0.intent = "summarise"; $0.confirm?.prompt = "Summarise it — the transcript text will be sent to OpenCode Go (cloud). Go ahead?" }
        #expect(paid.returnAction(shownFor: 5, command: false) == nil)
    }

    /// Review W2: a click elsewhere gives the keys back without closing; the card or a new card takes them again.
    @Test func focusIsGivenBackNotDismissed() throws {
        let a = try #require(content(.answered(.done), with(AssistantSample.answered())).card)
        var f = CardFocus()
        f.show(a)
        #expect(f.wantsKey(keyable: true) && !f.wantsKey(keyable: false))
        f.clickedElsewhere()
        #expect(!f.wantsKey(keyable: true) && f.shown == a, "the card stays")
        f.show(a)
        #expect(!f.wantsKey(keyable: true), "a tick re-showing the same card does not steal the keys back")
        f.show(nil)                                       // Read aloud's pill
        #expect(!f.wantsKey(keyable: true))
        f.show(a)                                         // back from Read aloud
        #expect(!f.wantsKey(keyable: true), "still given back")
        f.clickedCard()
        #expect(f.wantsKey(keyable: true))
        f.clickedElsewhere()
        var b = a
        b.title = "Another answer"
        f.show(b)
        #expect(f.wantsKey(keyable: true), "a new card takes the keys")
    }

    @Test func theChooseCard() throws {
        let r = AssistantSample.reply(.choose) {
            $0.answer = AssistantReply.Answer(text: "Which one?")
            $0.choices = [.init(token: "a", label: "Design review · 10 Nov"), .init(token: "b", label: "Design review — follow-up · 6 Nov"),
                          .init(token: "c", label: "Design review notes · 2 Nov")]
        }
        let card = try #require(content(.answered(.choose), with(r)).card)
        #expect(card.kind == .choose && card.title == "Which one?" && card.footer == "Press 1–3")
        #expect(card.choices.map(\.key) == [1, 2, 3] && card.choices[1].title == "Design review — follow-up" && card.choices[1].meta == "6 Nov")
        #expect(card.meta == "3 recordings match · expires in 2:00" && card.buttons.map(\.label) == ["Cancel"])
        fits(card, "choose")
    }

    @Test func theShortPills() {
        func refused(_ code: String, _ text: String = "x", open: Bool = false) -> PillContent {
            content(.answered(.refused), with(AssistantSample.reply(.refused) {
                $0.errorCode = code
                $0.answer = AssistantReply.Answer(text: text)
                if open { $0.actions = [.open(label: "Open Providers", path: "/#/system")] }
            }))
        }
        let no = refused("unsupported")
        #expect(no.title == "I can't do that" && no.subtitle == "Try “summarise my last recording”" && no.dwell == 8 && no.card == nil)
        #expect(refused("no_match", "I couldn't find a recording called “design sync”.").title == "Couldn't find it")
        let prov = refused("no_provider", open: true)
        #expect(prov.title == "No document provider" && prov.action == .openAnswer)
        func failed(_ code: String) -> PillContent {
            content(.answered(.failed), with(nil, failure: AssistantFailure(code: code, detail: "d")) { $0.canRetry = true })
        }
        let model = failed("no_text_model")
        #expect(model.title == "Needs a text model" && model.tone == .error && model.subtitle == "Set one in the console")
        #expect(model.action == .openWording && model.action?.label == "Set Up")
        let slow = failed("client_timeout")
        #expect(slow.title == "The answer took too long" && slow.subtitle == "Nothing changed · 2:05" && slow.action == .retryAssistant)
        #expect(failed("expired").title == "That question expired" && failed("expired").subtitle == "Ask again")
        #expect(failed("not_found").subtitle == "The app restarted — ask again")
        #expect(failed("assistant_off").title == "The assistant is off" && failed("assistant_off").action == .openAssistantSettings)
        let timeout = content(.answered(.failed), with(AssistantSample.reply(.failed) { $0.errorCode = "timeout"; $0.sec = 125 }) { $0.canRetry = true })
        #expect(timeout.title == "The answer took too long" && timeout.subtitle == "Nothing changed · 2:05" && timeout.tone == .error)
        let heard = content(.failed(.noSpeech))
        #expect(heard.title == "Didn't hear a question" && heard.subtitle == "Press ⌃⌥A and ask again")
    }

    @Test func readingAloud() {
        let c = content(.answered(.done), with(AssistantSample.answered()) {
            $0.speaking = AnswerSpeech(model: "paradee", voice: "Paradee", duration: 41)
            $0.speakingPosition = 12
        })
        #expect(c.title == "Reading aloud…" && c.subtitle == "Paradee · 0:12 of 0:41" && c.action == .stopSpeaking)
        #expect(c.glyph == .symbol(.speaker) && c.pinned && c.card == nil)
    }

    @Test func everyStateHasWords() {
        for k in [AssistantShown.done, .confirm, .choose, .refused, .failed, .cancelled] {
            let c = content(.answered(k), with(AssistantSample.answered()))
            #expect(!c.title.isEmpty, "\(k)")
        }
    }
}

@MainActor @Suite("#75-4 A: the card's shape and dwell")
struct AssistantPillModelTests {
    @Test func theAnswerGrowsIntoTheCardAndHides30sAfterTheLastHover() {
        let m = PillModel()
        m.bubbleEnabled = false
        var i = PillInput(phase: .answered(.done))
        i.mode = .assistant
        i.assistant.reply = AssistantSample.answered()
        let c = PillContent.make(i)
        #expect(m.update(phase: .answered(.done), previous: .asking, content: c) == .show(reposition: false))
        #expect(m.shape == .card && m.dwellLeft == 30)
        _ = m.tick(20)
        m.hover(true)
        #expect(m.hovering && !m.tick(100), "hover pins it")
        m.hover(false)
        #expect(m.dwellLeft == 30, "leaving the card starts the 30 s again")
        #expect(m.tick(30.5) && m.shape == .hidden)
    }

    @Test func readAloudDoesNotCountDown() {
        let m = PillModel()
        var i = PillInput(phase: .answered(.done))
        i.mode = .assistant
        i.assistant.reply = AssistantSample.answered()
        i.assistant.speaking = AnswerSpeech(model: "paradee", voice: "Paradee", duration: 41)
        m.update(phase: .answered(.done), previous: .asking, content: PillContent.make(i))
        #expect(m.shape == .pill && !m.tick(100) && m.shape == .pill)
    }
}

@MainActor @Suite("#75-5: menu, header and Settings")
struct AssistantMenuTests {
    @Test func askAssistantAndLastAnswer() {
        var i = MenuContent.Input()
        var c = MenuContent.make(i)
        #expect(c.assistant == MenuItemState("Ask Assistant", enabled: true) && c.showAssistant && !c.showLastAnswer)
        i.hasLastAnswer = true
        #expect(MenuContent.make(i).showLastAnswer)
        i.assistantEnabled = false
        c = MenuContent.make(i)
        #expect(!c.showAssistant && !c.showLastAnswer, "hidden when the console turned the assistant off")
        i.assistantEnabled = true
        i.phase = .listening
        i.mode = .assistant
        c = MenuContent.make(i)
        #expect(c.assistant == MenuItemState("Stop and Ask", enabled: true) && !c.dictate.enabled && !c.edit.enabled)
        i.phase = .asking
        c = MenuContent.make(i)
        #expect(c.header == "Whisper Dictate · Thinking…" && c.assistant == MenuItemState("Thinking…", enabled: false))
        i.mode = .dictate
        i.phase = .transcribing
        #expect(!MenuContent.make(i).assistant.enabled, "disabled while another take runs")
        i.phase = .answered(.done)
        #expect(MenuContent.make(i).assistant.enabled && MenuContent.make(i).header == "Whisper Dictate · Idle")
        i.assistantSingle = .rightAlt
        #expect(MenuContent.make(i).assistantKeyText == "Right ⌥")
        #expect(StatusIconKind.kind(phase: .asking, mode: .assistant, connection: .unknown) == .cleaning)
    }

    @Test func theHeaderChip() {
        var i = StatusHeader.Input()
        var h = StatusHeader.make(i)
        let chip = h.rows.flatMap { $0 }.first { $0.id == "assistant" }
        #expect(chip?.lead == "⌃⌥A" && chip?.text == "Ask assistant" && chip?.symbol == .ask && chip?.page == .shortcuts)
        #expect(h.rows.last?.map(\.id) == ["assistant"], "on its own chip line after Edit selection")
        i.assistantEnabled = false
        h = StatusHeader.make(i)
        #expect(!h.rows.flatMap { $0 }.contains { $0.id == "assistant" })
        i.assistantEnabled = true
        i.assistantProblem = "used by another app"
        #expect(StatusHeader.make(i).rows.flatMap { $0 }.first { $0.id == "assistant" }?.tone == .error)
        i.phase = .asking
        #expect(StatusHeader.make(i).state == "Thinking…")
    }

    @Test func theModelAndTheRow() {
        let m = DictateModel(settings: SettingsModel(path: "/nonexistent/dictate.conf"))
        #expect(m.assistantShortcut == .chord(try! Chord.parse("Ctrl+Alt+A")) && m.showsAssistant)
        #expect(m.header.rows.flatMap { $0 }.contains { $0.id == "assistant" })
        m.assistantEnabled = false
        #expect(!m.showsAssistant && !m.header.rows.flatMap { $0 }.contains { $0.id == "assistant" })
        #expect(UIText.assistantHint(.chord(try! Chord.parse("Ctrl+Alt+A"))) == "Press, ask about your recordings.")
        var s = ShortcutsState()
        s.chords = ["dictate": "RightAlt", "assistant": "RightAlt"]
        m.shortcuts = s
        #expect(m.shortcutProblem(.assistant) == "Right ⌥ is already the Dictate key — pick another.")
    }

    @Test func recentRowsShowTheQuestion() {
        var d = RecentDictation(id: "e1", createdAt: nil, status: .ok, copy: "The launch moves to 24 Nov.", client: "mac/0.1.0", appName: "Mail")
        d.mode = "assistant"
        d.command = "summarise my last recording"
        let row = RecentDictationsMenu.row(d)
        #expect(row.line == "? “summarise my last recording”" && row.enabled)
        let parsed = RecentDictation.from(["id": "e2", "mode": "assistant", "status": "ok",
                                           "text": ["command": "what did we say?", "answer": "x", "copy": "x"]])
        #expect(parsed?.command == "what did we say?" && parsed?.copy == "x", "a click copies the answer")
    }
}
