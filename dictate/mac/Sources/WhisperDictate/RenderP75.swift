// `--render-p75 <dir>`: #75 (built) — the assistant in the pill and the 360 pt answer card in every state of the approved
// sheet (design/whisper-ui/mockups/p75-assistant.md §6.2, states 1–16), Settings → Shortcuts with the fourth row and the
// header chip (75-5), and the menu's Ask Assistant / Last Answer… items, light + dark, 2×. The app's own PillView,
// AnswerCardView and Settings page, drawn offscreen from [sample] questions and answers: no status item, no hot key, no
// TCC prompt, no request.
import AppKit
import DictateCore
import DictateUI
import SwiftUI

extension RenderUI {
    struct P75Case {
        var key: String
        var input: PillInput
    }

    static var p75Cases: [P75Case] {
        func i(_ p: TakePhase, _ f: (inout PillInput) -> Void = { _ in }) -> PillInput {
            var x = PillInput(phase: p)
            x.mode = .assistant
            x.elapsed = 2
            x.assistant.command = "summarise my last recording"
            f(&x)
            return x
        }
        func reply(_ s: AssistantReply.Status, _ f: (inout AssistantReply) -> Void = { _ in }) -> AssistantReply {
            var r = AssistantReply(id: "task-1", status: s)
            r.intent = "summarise"
            r.understood = "Summarise “Weekly sync” (10 Nov, 42 min)"
            r.model = "sample-7b-instruct"
            r.provider = "LM Studio"
            r.engine = "local"
            r.sec = 6.8
            r.speech = AssistantReply.Speech(available: false, reason: "no_voice")
            f(&r)
            return r
        }
        let summary = """
        [sample] Weekly sync: the launch moves to 24 Nov; Sara owns the pricing page.
        • Launch date moved from 17 to 24 Nov (QA needs one more week).
        • Sara updates the pricing page by Thursday.
        • Open question: do we keep the free tier for existing teams?
        """
        let answer = reply(.done) {
            $0.answer = AssistantReply.Answer(text: summary, lang: "en")
            $0.actions = [.copy(label: "Copy", text: summary), .open(label: "Open recording", path: "/#/job/sample")]
            $0.sources = [AssistantReply.Source(title: "Weekly sync", path: "/#/job/sample")]
        }
        let arabic = reply(.done) {
            $0.understood = "لخّص «تخطيط الإطلاق»"
            let t = "[عينة] اجتماع التخطيط: تأجيل الإطلاق أسبوعاً واحداً.\n• نُقل موعد الإطلاق إلى ٢٤ نوفمبر.\n• سارة تحدّث صفحة الأسعار قبل الخميس."
            $0.answer = AssistantReply.Answer(text: t, lang: "ar")
            $0.actions = [.copy(label: "Copy", text: t), .open(label: "Open recording", path: "/#/job/sample")]
            $0.sources = [AssistantReply.Source(title: "تخطيط الإطلاق", path: "/#/job/sample")]
        }
        let cloud = reply(.done) {
            $0.intent = "ask"
            $0.understood = "What did we say about the budget?"
            let t = "[sample] You agreed to cap the Q1 tools budget at 4 000 and to review it again in January [1]. Ahmed asked for the hosting costs to be split per team [2]."
            $0.answer = AssistantReply.Answer(text: t, lang: "en")
            $0.actions = [.copy(label: "Copy", text: t), .open(label: "Open recording", path: "/#/job/sample")]
            $0.sources = [AssistantReply.Source(title: "Weekly sync", t: 812, path: "/#/job/sample?t=812"),
                          AssistantReply.Source(title: "Budget review", t: 95, path: "/#/job/sample2?t=95")]
            $0.cloud = true
            $0.engine = "cloud"
            $0.provider = "OpenCode Go"
            $0.model = "sample-cloud-model"
            $0.sec = 4.1
        }
        let docs = reply(.confirm) {
            $0.intent = "documents"
            $0.understood = "“Weekly sync” · 42 min"
            $0.confirm = AssistantReply.Confirm(token: "t", prompt: "Generate documents with Claude · Anthropic (cloud, paid)? The transcript is sent to Anthropic; the documents open in the console when they're ready.")
        }
        let long = reply(.confirm) {
            $0.understood = "“All-hands” · 10 Nov"
            $0.confirm = AssistantReply.Confirm(token: "t", prompt: "This recording is 64 min long. Summarising it takes about 3 minutes on sample-7b-instruct. Go ahead?")
        }
        let choose = reply(.choose) {
            $0.answer = AssistantReply.Answer(text: "Which one?")
            $0.choices = [.init(token: "a", label: "Design review · 10 Nov · 35 min"), .init(token: "b", label: "Design review — follow-up · 6 Nov · 18 min"),
                          .init(token: "c", label: "Design review notes · 2 Nov · 9 min")]
        }
        let refused = reply(.refused) { $0.errorCode = "unsupported"; $0.answer = AssistantReply.Answer(text: "I can't do that.") }
        let noMatch = reply(.refused) { $0.errorCode = "no_match"; $0.answer = AssistantReply.Answer(text: "I couldn't find a recording called “design sync”.") }
        let running = reply(.running) { $0.progress = AssistantReply.Progress(step: "summarising part 2 of 4", done: 1, total: 4) }
        let writing = reply(.running) {
            $0.intent = "documents"
            $0.understood = "“Weekly sync” · Claude · Anthropic"
            $0.progress = AssistantReply.Progress(step: "writing documents", done: 0, total: 0)
        }
        let ready = reply(.done) {
            $0.intent = "documents"
            $0.understood = "Documents ready"
            $0.answer = AssistantReply.Answer(text: "The documents are ready. Open the recording to see them.")
            $0.actions = [.open(label: "Open", path: "/#/job/sample")]
        }
        return [
            P75Case(key: "01-listening", input: i(.listening)),
            P75Case(key: "02-thinking", input: i(.asking) { $0.assistant.reply = reply(.running) }),
            P75Case(key: "03-running", input: i(.asking) { $0.assistant.reply = running }),
            P75Case(key: "04-answer", input: i(.answered(.done)) { $0.assistant.reply = answer }),
            P75Case(key: "05-answer-arabic", input: i(.answered(.done)) { $0.assistant.reply = arabic }),
            P75Case(key: "06-answer-cloud", input: i(.answered(.done)) { $0.assistant.reply = cloud }),
            P75Case(key: "07-confirm-documents", input: i(.answered(.confirm)) { $0.assistant.reply = docs }),
            P75Case(key: "08-confirm-long-summary", input: i(.answered(.confirm)) { $0.assistant.reply = long }),
            P75Case(key: "09-choose", input: i(.answered(.choose)) { $0.assistant.reply = choose }),
            P75Case(key: "10-refused", input: i(.answered(.refused)) { $0.assistant.reply = refused }),
            P75Case(key: "11-no-match", input: i(.answered(.refused)) { $0.assistant.reply = noMatch }),
            P75Case(key: "12-needs-text-model", input: i(.answered(.failed)) {
                $0.assistant.failure = AssistantFailure(code: "no_text_model", detail: "no text model")
            }),
            P75Case(key: "13-took-too-long", input: i(.answered(.failed)) {
                $0.assistant.failure = AssistantFailure(code: "client_timeout", detail: "")
                $0.assistant.canRetry = true
            }),
            P75Case(key: "14a-documents-running", input: i(.asking) { $0.assistant.reply = writing }),
            P75Case(key: "14b-documents-ready", input: i(.answered(.done)) { $0.assistant.reply = ready }),
            P75Case(key: "15-reading-aloud", input: i(.answered(.done)) {
                $0.assistant.reply = answer
                $0.assistant.speaking = AnswerSpeech(model: "paradee", voice: "Paradee", duration: 41)
                $0.assistant.speakingPosition = 12
            }),
            P75Case(key: "16-expired", input: i(.answered(.failed)) { $0.assistant.failure = AssistantFailure(code: "expired", detail: "") }),
        ]
    }

    @MainActor static func runP75(dir: String) throws -> [String] {
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let tmp = NSTemporaryDirectory() + "whisper-dictate-render75-\(getpid())"
        try FileManager.default.createDirectory(atPath: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: tmp) }
        var cfg = DictateConfig()
        cfg.password = "sample-password"
        try cfg.save(path: tmp + "/dictate.conf")
        var written: [String] = []
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            func out(_ base: String) -> String { "\(dir)/\(base)-\(name).png" }
            for c in p75Cases {
                let m = PillModel()
                m.content = PillContent.make(c.input)
                m.levels = [0.02, 0.05, 0.09, 0.05, 0.03]
                m.drain = 0.62
                let size: NSSize = m.content.card.map {
                    NSSize(width: Theme.cardWidth + 2 * Theme.shadowRoom, height: PillController.cardHeight($0) + 2 * Theme.shadowRoom)
                } ?? NSSize(width: Theme.pillSize.width + 2 * Theme.shadowRoom, height: CGFloat(m.content.height) + 2 * Theme.shadowRoom)
                let base = "75b-pill-\(c.key)"
                try write(PillView(model: m).frame(width: size.width, height: size.height), appearance, out(base))
                written.append(out(base))
            }
            for (key, on) in [("shortcuts", true), ("shortcuts-assistant-off", false)] {
                let m = model(tmp: tmp, path: tmp + "/dictate.conf")
                m.page = .shortcuts
                m.assistantEnabled = on
                let view = SettingsRoot(app: m, s: m.settings, editor: ShortcutEditor())
                    .frame(width: Theme.settingsSize.width, height: 760)
                let base = "75b-settings-\(key)"
                try write(view, appearance, out(base))
                written.append(out(base))
            }
            try write(P75MenuSheet(), appearance, out("75b-menu"))
            written.append(out("75b-menu"))
        }
        return written
    }
}

/// The menu's items as MenuContent says them (a facsimile — NSMenu can't be drawn offscreen): idle, after an answer
/// (Last Answer…), while the assistant listens and works, and with the assistant off in the console.
private struct P75MenuSheet: View {
    var body: some View {
        HStack(alignment: .top, spacing: 18) {
            column("Idle", { _ in })
            column("After an answer", { $0.hasLastAnswer = true })
            column("Listening for a question", { $0.phase = .listening; $0.mode = .assistant; $0.hasLastAnswer = true })
            column("Thinking", { $0.phase = .asking; $0.mode = .assistant })
            column("Assistant off in the console", { $0.assistantEnabled = false; $0.hasLastAnswer = true })
        }
        .padding(20)
        .background(Color(nsColor: .windowBackgroundColor))
    }

    func column(_ title: String, _ f: (inout MenuContent.Input) -> Void) -> some View {
        var i = MenuContent.Input()
        i.connection = .connected(model: "large-v3-turbo", milliseconds: 96)
        i.lastText = "[sample] text"
        i.elapsed = 2
        f(&i)
        let c = MenuContent.make(i)
        var rows: [(String, String, Bool)] = []
        rows.append((c.dictate.title, "⌃⌥D", c.dictate.enabled))
        if c.showCancel { rows.append(("Cancel", "esc", true)) }
        rows.append((c.translate.title, "⌃⌥T", c.translate.enabled))
        rows.append((c.edit.title, "⌃⌥E", c.edit.enabled))
        if c.showAssistant { rows.append((c.assistant.title, "⌃⌥A", c.assistant.enabled)) }
        rows.append(("—", "", false))
        if c.lastQuote != nil { rows.append(("Copy Last Transcript", "", true)) }
        if c.showLastAnswer { rows.append((MenuContent.lastAnswerTitle, "", true)) }
        rows.append(("Recent Dictations ›", "", true))
        return VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.system(size: 11, weight: .semibold)).foregroundStyle(.secondary)
            VStack(alignment: .leading, spacing: 0) {
                Text(c.header ?? "").font(.system(size: 13)).foregroundStyle(.secondary).padding(.horizontal, 14).frame(height: 24)
                ForEach(Array(rows.enumerated()), id: \.offset) { _, r in
                    if r.0 == "—" {
                        Divider().padding(.vertical, 4)
                    } else {
                        HStack {
                            Text(r.0).font(.system(size: 13)).foregroundStyle(r.2 ? .primary : .tertiary)
                            Spacer()
                            Text(r.1).font(.system(size: 13)).foregroundStyle(.secondary)
                        }
                        .padding(.horizontal, 14).frame(height: 22)
                    }
                }
            }
            .padding(.vertical, 5)
            .frame(width: 250)
            .background(RoundedRectangle(cornerRadius: 8).fill(Color(nsColor: .controlBackgroundColor)))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Color.primary.opacity(0.12)))
        }
    }
}
