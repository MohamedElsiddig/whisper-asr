// P8.1 item 4 — the assistant key, Mac task (API-CONTRACT "P8.1 — Assistant key", plan "Item 4", design #75): the shared
// vectors (dictate/testdata/assistant.json), the fourth shortcut (⌃⌥A, chords.assistant, four-way clash), the reply
// shape, the four routes, the open-path rule, and the take with the in-process fake app — listening → transcribing →
// asking → assistant-done | -confirm | -choose | -refused | -failed, polling a 202, Go / Cancel / a choice, cancel,
// the client deadline, Copy (never pastes), Open, Read aloud with a fake player, the reports, Last Answer, and neither
// the command nor the answer in a log line. No network beyond 127.0.0.1.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

enum AssistantData {
    nonisolated(unsafe) static let v: [String: Any] = try! TestData.json("assistant.json")
    static var commands: [[String: Any]] { v["commands"] as! [[String: Any]] }
}

@Suite("P8.1 assistant: shared vectors (dictate/testdata/assistant.json)")
struct AssistantVectorTests {
    @Test func everyCommandIsSentAsSpoken() {
        let cmds = AssistantData.commands
        #expect(cmds.count > 50 && cmds.contains { ($0["say"] as? String)?.unicodeScalars.contains { $0.value >= 0x0600 && $0.value <= 0x06FF } == true },
                "English and Arabic commands")
        for c in cmds {
            let say = c["say"] as! String
            let sent = AssistantRules.command(say)
            #expect(sent == say.split(whereSeparator: \.isWhitespace).joined(separator: " "), "\(say)")
            #expect(sent.unicodeScalars.count <= AssistantRules.maxCommandChars)
        }
    }

    @Test func theIntentsAreTheContractsList() {
        let known: Set<String> = ["summarise", "ask", "copy_transcript", "translate_transcript", "documents", "open", "record",
                                  "speak", "status", "help", "note_add", "none"]   // none = the refusal
        for c in AssistantData.commands {
            if let i = c["intent"] as? String { #expect(known.contains(i), "\(i)") }
        }
    }

    @Test func aLongCommandIsCutAtAWord() {
        let long = Array(repeating: "summarise", count: 80).joined(separator: " ")
        let sent = AssistantRules.command(long)
        #expect(sent.unicodeScalars.count <= 500 && sent.hasSuffix("summarise") && long.hasPrefix(sent))
    }
}

@Suite("P8.1 assistant: the fourth shortcut")
struct AssistantShortcutTests {
    func state(_ chords: [String: String]) -> ShortcutsState {
        var s = ShortcutsState()
        s.chords = chords
        return s
    }

    @Test func defaultsAndResolution() throws {
        #expect(Chord.defaultAssistant == "Ctrl+Alt+A" && TakeMode.assistant.defaultChord == Chord.defaultAssistant)
        #expect(try Chord.parse(Chord.defaultAssistant).display == "⌃⌥A" && TakeMode.assistant.title == "Ask assistant")
        #expect(ShortcutsState().resolvedShortcuts().assistant == .chord(try Chord.parse("Ctrl+Alt+A")))
        #expect(state(["assistant": "Ctrl+Alt+Q"]).resolvedShortcuts().assistant?.storage == "Ctrl+Alt+Q")
        for taken in ["Ctrl+Alt+D", "Ctrl+Alt+T", "Ctrl+Alt+E"] {
            #expect(state(["assistant": taken]).resolvedShortcuts().assistant?.storage == "Ctrl+Alt+A", "\(taken) → the default")
            #expect(state(["assistant": taken]).resolved().assistant?.storage == "Ctrl+Alt+A")
        }
        #expect(state(["edit": "Ctrl+Alt+A", "assistant": "Ctrl+Alt+A"]).resolvedShortcuts().assistant == nil, "even the default is taken")
        #expect(state(["assistant": "RightAlt"]).resolvedShortcuts().assistant == .single(.rightAlt))
        #expect(state(["edit": "RightAlt", "assistant": "RightAlt"]).assistantSingleConflict
                == "Right ⌥ is already the Edit selection key — pick another.")
        #expect(state(["assistant": "Fn"]).usesSingleKey)
        #expect(ShortcutsState().others(.dictate)[.assistant] == .chord(try Chord.parse("Ctrl+Alt+A")), "four-way clash checks")
    }

    @Test func theFileCarriesTheFourthChord() throws {
        let enc = try JSONSerialization.jsonObject(with: ShortcutsState().encode(now: 1)) as! [String: Any]
        let chords = enc["chords"] as! [String: String]
        #expect(chords == ["dictate": "Ctrl+Alt+D", "translate": "Ctrl+Alt+T", "edit": "Ctrl+Alt+E", "assistant": "Ctrl+Alt+A"])
        let read = ShortcutsState.parse(Data(#"{"mode": "hold", "chords": {"dictate": "Ctrl+Alt+D", "assistant": "Ctrl+Alt+K"}}"#.utf8))
        #expect(read.chord(.assistant).storage == "Ctrl+Alt+K" && read.mode == .hold)
        #expect(ShortcutsState.parse(Data("{}".utf8)).chord(.assistant).storage == "Ctrl+Alt+A", "absent = ⌃⌥A")
    }
}

@Suite("P8.1 assistant: the reply and the routes")
struct AssistantClientTests {
    nonisolated(unsafe) static let full: [String: Any] = [
        "id": "task-9", "status": "done", "intent": "ask", "args": ["scope": "recordings"], "source": "model",
        "understood": "What did we say about the budget?",
        "answer": ["text": "You agreed to cap it [1].", "lang": "en", "truncated": false],
        "sources": [["job_id": "<job-id>", "title": "Weekly sync", "t": 812.4, "path": "/#/job/<job-id>?t=812"]],
        "actions": [["kind": "copy", "label": "Copy", "text": "You agreed to cap it [1]."],
                    ["kind": "open", "label": "Open recording", "path": "/#/job/<job-id>"],
                    ["kind": "speak", "label": "Read aloud"], ["kind": "shell", "label": "Run"]],
        "progress": NSNull(), "confirm": NSNull(),
        "choices": [["token": "a", "label": "1"], ["token": "b", "label": "2"], ["token": "c", "label": "3"], ["token": "d", "label": "4"]],
        "speech": ["available": true, "model": "paradee", "voice": "Paradee", "reason": NSNull()], "speak": true,
        "error": NSNull(), "model": "sample-cloud-model", "engine": "cloud", "cloud": true, "provider": "OpenCode Go", "sec": 4.1,
    ]

    @Test func theReplyIsRead() throws {
        let r = try #require(AssistantReply.parse(Self.full))
        #expect(r.id == "task-9" && r.status == .done && r.intent == "ask" && r.source == "model")
        #expect(r.answer?.text == "You agreed to cap it [1]." && r.copyText == "You agreed to cap it [1].")
        #expect(r.sources == [AssistantReply.Source(title: "Weekly sync", t: 812.4, path: "/#/job/<job-id>?t=812")])
        #expect(r.actions.count == 3, "an unknown action kind renders as nothing")
        #expect(r.openAction?.path == "/#/job/<job-id>" && r.hasSpeak)
        #expect(r.choices.count == 3, "at most three choices")
        #expect(r.speech == AssistantReply.Speech(available: true, model: "paradee", voice: "Paradee", reason: nil) && r.speak)
        #expect(r.cloud && r.provider == "OpenCode Go" && r.sec == 4.1 && !r.rtl)
        #expect(AssistantReply.parse(["id": "x", "status": "weird"]) == nil && AssistantReply.parse(["status": "done"]) == nil)
        var ar = Self.full
        ar["answer"] = ["text": "اجتماع التخطيط", "lang": "ar"]
        #expect(AssistantReply.parse(ar)?.rtl == true)
    }

    @Test func answersAreClassified() throws {
        func resp(_ status: Int, _ o: [String: Any]) -> HTTPResponse {
            HTTPResponse(status: status, body: try! JSONSerialization.data(withJSONObject: o))
        }
        var running = Self.full
        running["status"] = "running"
        running["progress"] = ["step": "summarising part 2 of 4", "done": 1, "total": 4]
        let r = try #require(AppClient.classifyAssistant(resp(202, running)).reply)
        #expect(r.status == .running && r.progress == AssistantReply.Progress(step: "summarising part 2 of 4", done: 1, total: 4))
        let err: (String) -> [String: Any] = { ["error": "x", "code": $0, "detail": "x"] }
        #expect(AppClient.classifyAssistant(resp(409, err("no_text_model"))) == .failed(code: "no_text_model", detail: "x", answered: true))
        #expect(AppClient.classifyAssistant(resp(410, err("expired"))) == .failed(code: "expired", detail: "x", answered: true))
        guard case .failed("unauthorized", _, true) = AppClient.classifyAssistant(resp(401, ["error": ["message": "no"]])) else {
            Issue.record("401"); return
        }
        guard case .failed("no_assistant_endpoint", _, true) = AppClient.classifyAssistant(resp(404, ["detail": "Not Found"])) else {
            Issue.record("an older app"); return
        }
    }

    @Test func onlyServerBuiltConsolePathsOpen() {
        let base = "http://127.0.0.1:9000"
        #expect(AssistantRules.openURL(appURL: base, path: "/#/job/abc?t=812")?.absoluteString == "http://127.0.0.1:9000/#/job/abc?t=812")
        #expect(AssistantRules.openURL(appURL: base + "/", path: "/#/system?tab=text&sec=documents") != nil)
        for bad in ["https://evil.example/", "/#//evil.example", "/#/../etc", "javascript:alert(1)", "/job/x", "/#/a b",
                    "/#/a\nb", "//evil.example/#/x", "/#/x\\y", ""] {
            #expect(AssistantRules.openURL(appURL: base, path: bad) == nil, "\(bad)")
        }
        #expect(AssistantRules.openURL(appURL: "not a url", path: "/#/job/x") == nil)
    }

    @Test func theRequestsCarryTheTakeAndNothingElse() throws {
        var c = DictateConfig()
        c.appURL = "http://127.0.0.1:9000"
        c.password = "pw"
        let client = AppClient(config: c)
        let req = try client.assistantRequest("لخّص آخر تسجيل", dictationID: "take-0001",
                                              app: DictationApp(id: "com.apple.mail", name: "Mail"))
        #expect(req.url.path == "/v1/assistant" && req.method == "POST")
        #expect(req.headers["X-Dictation-Id"] == "take-0001" && req.headers["X-Dictation-App-Name"] == "Mail")
        #expect(req.headers["Authorization"] == "Bearer pw")
        let body = try JSONSerialization.jsonObject(with: req.body) as! [String: Any]
        #expect(Set(body.keys) == ["text", "speak", "wait_sec", "timeout_sec"], "unknown fields are a 422 on the server")
        #expect(body["text"] as? String == "لخّص آخر تسجيل" && body["speak"] as? Bool == false)
        let conf = try client.assistantConfirmRequest(token: "tok", accept: true, dictationID: "take-0001")
        let cb = try JSONSerialization.jsonObject(with: conf.body) as! [String: Any]
        #expect(conf.url.path == "/v1/assistant/confirm" && cb["token"] as? String == "tok" && cb["accept"] as? Bool == true)
        #expect(conf.headers["X-Dictation-Id"] == "take-0001")
        let sp = try client.speechRequest("hi", model: "paradee", voice: nil)
        let sb = try JSONSerialization.jsonObject(with: sp.body) as! [String: Any]
        #expect(sp.url.path == "/v1/audio/speech" && Set(sb.keys) == ["model", "input", "response_format"])
    }

    @Test func theReportCarriesTheOutcome() throws {
        var r = DictationReport(paste: nil, via: nil, delivered: .answered)
        r.assistant = .copied
        #expect(NSDictionary(dictionary: r.json) == NSDictionary(dictionary: ["assistant": ["outcome": "copied"], "delivered": "answered"]))
        r.assistant = .clientTimeout
        r.delivered = nil
        #expect(NSDictionary(dictionary: r.json) == NSDictionary(dictionary: ["assistant": ["outcome": "client-timeout"]]))
    }
}

/// Waits (≤ 3 s) until `f` holds — for the fire-and-forget calls (a declined token, a cancel).
@MainActor func eventually(_ f: () -> Bool) async {
    for _ in 0..<300 where !f() { try? await Task.sleep(nanoseconds: 10_000_000) }
}

@Suite("P8.1 assistant: the take", .serialized)
@MainActor
struct AssistantTakeTests {
    static let heard = "summarise my last recording"

    func setup(_ answers: [String], _ f: (inout FakeApp.Script) -> Void = { _ in }) async throws -> (Rig, FakeApp) {
        var s = FakeApp.Script()
        s.transcript = Self.heard
        s.assistantAnswers = answers
        f(&s)
        let app = FakeApp(s)
        let url = try await app.start()
        let rig = Rig(http: URLSessionTransport(), configure: { $0.appURL = url; $0.password = ""; $0.language = "ar" })
        rig.take.assistantPollInterval = 0.01
        rig.take.frontmostApp = { DictationApp(id: "com.apple.mail", name: "Mail") }
        return (rig, app)
    }

    func ask(_ rig: Rig, _ trigger: Trigger = .menu(.assistant)) async {
        rig.take.pressed(trigger); rig.take.released(trigger)
        rig.clock.advance(1)
        rig.take.pressed(trigger); rig.take.released(trigger)
        await rig.take.waitForWork()
    }

    func reports(_ app: FakeApp) -> [[String: Any]] {
        app.requests.filter { $0.path.hasSuffix("/report") }.compactMap(\.json)
    }

    static func done(_ answer: String = "[sample] Weekly sync: the launch moves to 24 Nov.", extra: [String: Any] = [:]) -> String {
        FakeApp.assistantReply(status: "done", answer: answer, extra: extra)
    }

    @Test func aQuestionIsAnsweredAndNothingIsPasted() async throws {
        let (rig, app) = try await setup([Self.done()])
        defer { app.stop() }
        await ask(rig)
        #expect(rig.take.history == ["listening", "transcribing", "asking", "assistant-done"])
        #expect(rig.take.phase == .answered(.done) && rig.take.phase.isTerminal && !rig.take.phase.isLive)
        #expect(rig.paster.delivered.isEmpty && rig.paster.copied.isEmpty, "never pasted, never copied on its own")
        let audio = try #require(app.requests(path: "/v1/audio/transcriptions").last)
        #expect(audio.header("x-dictation-mode") == "assistant")
        #expect(audio.formFields["language"] == nil, "language auto (the config says ar)")
        let post = try #require(app.requests(path: "/v1/assistant").last)
        #expect(post.json?["text"] as? String == Self.heard)
        #expect(post.header("x-dictation-id") == rig.take.takeID && post.header("x-dictation-app-name") == "Mail")
        #expect(rig.take.assistantReply?.answer?.text.hasPrefix("[sample] Weekly sync") == true)
        #expect(rig.take.lastAnswer == rig.take.assistantReply)
        #expect(rig.recorder.startedWith.count == 1 && app.requests.filter { $0.path.hasSuffix("/preview") }.isEmpty,
                "no streaming preview for a command")
        let log = rig.logs.lines.joined(separator: "\n")
        #expect(!log.contains("summarise my last") && !log.contains("launch moves"), "neither the command nor the answer is logged")
        #expect(log.contains("assistant: command heard (\(Self.heard.count) characters)"))
    }

    @Test func everyVectorCommandReachesTheServerAsSaid() async throws {
        let picks = AssistantData.commands.compactMap { $0["say"] as? String }.enumerated().filter { $0.offset % 15 == 0 }.map(\.element)
        for say in picks + ["لخّص آخر تسجيل"] {
            let (rig, app) = try await setup([Self.done()]) { $0.transcript = say }
            await ask(rig)
            #expect(app.requests(path: "/v1/assistant").last?.json?["text"] as? String == AssistantRules.command(say), "\(say)")
            app.stop()
        }
    }

    @Test func aRunningTaskIsPolledUntilItIsDone() async throws {
        let step: (Int) -> [String: Any] = { ["progress": ["step": "summarising part \($0) of 4", "done": $0 - 1, "total": 4]] }
        let (rig, app) = try await setup([FakeApp.assistantReply(status: "running", extra: step(1)),
                                          FakeApp.assistantReply(status: "running", extra: step(2)), Self.done()])
        defer { app.stop() }
        await ask(rig)
        #expect(rig.take.phase == .answered(.done))
        let polls = app.requests.filter { $0.method == "GET" && $0.path == "/v1/assistant/task-1" }
        #expect(polls.count == 2 && polls.allSatisfy { $0.header("x-dictation-id") == rig.take.takeID })
        #expect(rig.take.history == ["listening", "transcribing", "asking", "assistant-done"], "polling stays in asking")
    }

    @Test func theClientGivesUpAfterItsDeadline() async throws {
        let (rig, app) = try await setup([FakeApp.assistantReply(status: "running")])
        defer { app.stop() }
        rig.take.assistantDeadline = -1
        await ask(rig)
        #expect(rig.take.phase == .answered(.failed) && rig.take.assistantFailure?.code == "client_timeout")
        await eventually { !app.requests(path: "/v1/assistant/task-1/cancel").isEmpty }
        #expect(app.requests(path: "/v1/assistant/task-1/cancel").count == 1, "the task is cancelled")
        await rig.take.waitForReports()
        #expect(reports(app).contains { ($0["assistant"] as? [String: String])?["outcome"] == "client-timeout" })
        #expect(rig.take.canRetryAssistant)
    }

    @Test func escCancelsAWorkingTask() async throws {
        let (rig, app) = try await setup([FakeApp.assistantReply(status: "running")])
        defer { app.stop() }
        rig.take.assistantPollInterval = 30
        rig.take.pressed(.menu(.assistant)); rig.take.released(.menu(.assistant))
        rig.clock.advance(1)
        rig.take.pressed(.menu(.assistant)); rig.take.released(.menu(.assistant))
        await eventually { rig.take.assistantReply?.status == .running }
        #expect(rig.take.phase == .asking && rig.take.phase.isLive)
        #expect(rig.take.cancelAssistant() && rig.take.phase == .idle)
        await eventually { !app.requests(path: "/v1/assistant/task-1/cancel").isEmpty }
        #expect(app.requests(path: "/v1/assistant/task-1/cancel").count == 1)
        #expect(!rig.take.cancelAssistant(), "only while asking")
    }

    @Test func goRunsAConfirmedTask() async throws {
        let confirm = FakeApp.assistantReply(status: "confirm", intent: "documents", answer: nil, extra: [
            "confirm": ["token": "tok-1", "prompt": "Generate documents with Claude · Anthropic (cloud, paid)?", "expires_sec": 120]])
        let (rig, app) = try await setup([confirm, Self.done("The documents are being written.")])
        defer { app.stop() }
        await ask(rig)
        #expect(rig.take.phase == .answered(.confirm) && rig.take.assistantShown == .confirm)
        #expect(rig.take.answerConfirm(true))
        await rig.take.waitForWork()
        #expect(rig.take.phase == .answered(.done))
        let c = try #require(app.requests(path: "/v1/assistant/confirm").last)
        #expect(c.json?["token"] as? String == "tok-1" && c.json?["accept"] as? Bool == true)
        #expect(c.header("x-dictation-id") == rig.take.takeID)
        await rig.take.waitForReports()
        #expect(reports(app).contains { ($0["assistant"] as? [String: String])?["outcome"] == "confirmed" })
    }

    @Test func cancelDeclinesAndNothingRuns() async throws {
        let confirm = FakeApp.assistantReply(status: "confirm", answer: nil, extra: ["confirm": ["token": "tok-2", "prompt": "Go ahead?"]])
        let (rig, app) = try await setup([confirm])
        defer { app.stop() }
        await ask(rig)
        #expect(rig.take.answerConfirm(false) && rig.take.phase == .idle)
        await eventually { !app.requests(path: "/v1/assistant/confirm").isEmpty }
        #expect(app.requests(path: "/v1/assistant/confirm").last?.json?["accept"] as? Bool == false)
        await rig.take.waitForReports()
        let outcomes = reports(app).compactMap { ($0["assistant"] as? [String: String])?["outcome"] }
        #expect(outcomes == ["declined"], "declined once, never also dismissed")
    }

    @Test func aChoiceSendsItsToken() async throws {
        let choose = FakeApp.assistantReply(status: "choose", answer: "Which one?", extra: ["choices": [
            ["token": "c1", "label": "Design review · 10 Nov"], ["token": "c2", "label": "Design review — follow-up · 6 Nov"]]])
        let (rig, app) = try await setup([choose, Self.done()])
        defer { app.stop() }
        await ask(rig)
        #expect(rig.take.phase == .answered(.choose) && !rig.take.choose(5))
        #expect(rig.take.choose(1))
        await rig.take.waitForWork()
        #expect(app.requests(path: "/v1/assistant/confirm").last?.json?["token"] as? String == "c2")
        #expect(rig.take.phase == .answered(.done))
    }

    @Test func refusalsBeforeATaskAreShown() async throws {
        let (rig, app) = try await setup([]) { $0.assistantStatus = 409; $0.assistantCode = "no_text_model" }
        defer { app.stop() }
        await ask(rig)
        #expect(rig.take.phase == .answered(.failed) && rig.take.assistantFailure?.code == "no_text_model")
        #expect(!rig.take.canRetryAssistant, "a text model has to be set first")
        var off = false
        rig.take.onAssistantOff = { off = true }
        app.update { $0.assistantCode = "assistant_off" }
        rig.take.settle()
        await ask(rig)
        #expect(off && rig.take.assistantFailure?.code == "assistant_off")
        app.update { $0.assistantStatus = 429; $0.assistantCode = "busy" }
        rig.take.settle()
        await ask(rig)
        #expect(rig.take.canRetryAssistant)
        app.update { $0.assistantStatus = 200; $0.assistantAnswers = [Self.done()] }
        #expect(rig.take.retryAssistant())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .answered(.done))
        #expect(app.requests(path: "/v1/audio/transcriptions").count == 3, "Retry re-asks, it does not re-record")
    }

    @Test func refusedAndFailedRepliesAreShown() async throws {
        let refused = FakeApp.assistantReply(status: "refused", intent: nil, answer: "I can't do that.",
                                             extra: ["error": ["code": "unsupported", "detail": "x"]])
        let (rig, app) = try await setup([refused])
        defer { app.stop() }
        await ask(rig)
        #expect(rig.take.phase == .answered(.refused) && rig.take.lastAnswer == nil)
        app.update { $0.assistantAnswers = [FakeApp.assistantReply(status: "failed", answer: nil, extra: ["error": ["code": "model_failed", "detail": "x"]])] }
        rig.take.settle()
        await ask(rig)
        #expect(rig.take.phase == .answered(.failed) && rig.take.canRetryAssistant)
    }

    /// P9 #79-15: an older server refuses "add to my notes …" — `GET /api/health` has no `features.notes`, so the take
    /// fails with `no_notes` (Try Again · Copy, the words copied); a server with Notes keeps its own refusal.
    @Test func anOlderServerRefusingANoteAddSaysNoNotes() async throws {
        let refused = FakeApp.assistantReply(status: "refused", intent: nil, answer: "I can't do that.")
        let (rig, app) = try await setup([refused]) { $0.transcript = "add to my notes ask Omar about the deposit" }
        defer { app.stop() }
        await ask(rig)
        #expect(rig.take.phase == .answered(.failed) && rig.take.assistantFailure?.code == "no_notes" && rig.take.canRetryAssistant)
        #expect(rig.take.copyAnswer() && rig.paster.copied == ["ask Omar about the deposit"], "the words, not the command")
        app.update { $0.healthBody = #"{"status": "ok", "features": {"notes": true}}"# }
        rig.take.settle()
        await ask(rig)
        #expect(rig.take.phase == .answered(.refused), "a server with Notes refused it for its own reason")
        app.update { $0.healthBody = #"{"status": "ok"}"#; $0.transcript = Self.heard }
        rig.take.settle()
        await ask(rig)
        #expect(rig.take.phase == .answered(.refused), "not a notes command: today's refusal")
    }

    @Test func aNoteAddReplyCarriesTheNote() async throws {
        let note: [String: Any] = ["note_id": "note-inbox-1", "entry_id": "entry-0001", "title": "Inbox", "folder": "Personal", "entries": 7]
        let (rig, app) = try await setup([FakeApp.assistantReply(status: "done", intent: "note_add", answer: "Ask Omar.", extra: ["note": note])])
        defer { app.stop() }
        await ask(rig)
        #expect(rig.take.phase == .answered(.done)
                && rig.take.assistantReply?.note == NoteAppend(noteID: "note-inbox-1", entryID: "entry-0001", entries: 7))
    }

    @Test func copyCopiesOnPressOnlyAndReports() async throws {
        let (rig, app) = try await setup([Self.done()])
        defer { app.stop() }
        await ask(rig)
        #expect(rig.paster.copied.isEmpty)
        #expect(rig.take.copyAnswer())
        #expect(rig.paster.copied == ["[sample] Weekly sync: the launch moves to 24 Nov."] && rig.paster.delivered.isEmpty)
        rig.take.dismissAssistant()
        #expect(rig.take.phase == .idle)
        await rig.take.waitForReports()
        let r = reports(app)
        #expect(r.count == 1 && (r[0]["assistant"] as? [String: String])?["outcome"] == "copied" && r[0]["delivered"] as? String == "answered")
        #expect(r[0]["paste"] == nil, "nothing was pasted")
    }

    @Test func openUsesOnlyTheServersPath() async throws {
        let (rig, app) = try await setup([Self.done(extra: ["actions": [["kind": "open", "label": "Open recording", "path": "/#/job/j1"]]])])
        defer { app.stop() }
        var opened: [URL] = []
        rig.take.openURL = { opened.append($0) }
        await ask(rig)
        #expect(rig.take.openAnswer())
        #expect(opened.map(\.absoluteString) == [app.url + "/#/job/j1"])
        #expect(!rig.take.openAnswer(path: "https://evil.example/") && opened.count == 1)
        await rig.take.waitForReports()
        #expect(reports(app).contains { ($0["assistant"] as? [String: String])?["outcome"] == "opened" })
    }

    @Test func anUnusedAnswerIsReportedDismissedAndANewPressReplacesIt() async throws {
        let (rig, app) = try await setup([Self.done()])
        defer { app.stop() }
        await ask(rig)
        rig.take.pressed(.menu(.assistant))                  // a new key press replaces the card
        #expect(rig.take.phase == .listening && rig.take.assistantReply == nil)
        _ = rig.take.cancel()
        await rig.take.waitForReports()
        #expect(reports(app).compactMap { ($0["assistant"] as? [String: String])?["outcome"] } == ["dismissed"])
    }

    @Test func readAloudPlaysOnlyWithAVoice() async throws {
        let speech: [String: Any] = ["speech": ["available": true, "model": "paradee", "voice": "Paradee", "reason": NSNull()],
                                     "actions": [["kind": "copy", "label": "Copy", "text": "x"], ["kind": "speak", "label": "Read aloud"]]]
        let (rig, app) = try await setup([Self.done(extra: speech)])
        defer { app.stop() }
        let player = FakeAnswerPlayer()
        await ask(rig)
        #expect(!rig.take.canSpeakAnswer, "no player on this Mac")
        rig.take.answerPlayer = player
        #expect(rig.take.canSpeakAnswer && rig.take.speakAnswer())
        await eventually { player.playing }
        #expect(player.played.count == 1 && rig.take.speaking?.duration == 41)
        let sp = try #require(app.requests(path: "/v1/audio/speech").last)
        #expect(sp.json?["model"] as? String == "paradee" && sp.json?["voice"] as? String == "Paradee")
        player.finish()
        #expect(rig.take.speaking == nil && rig.take.phase == .answered(.done))
        #expect(rig.take.speakAnswer())
        await eventually { player.playing }
        #expect(rig.take.stopSpeaking() && player.stops >= 1 && rig.take.speaking == nil)
        await rig.take.waitForReports()
        #expect(reports(app).contains { ($0["assistant"] as? [String: String])?["outcome"] == "spoken" })

        app.update { $0.assistantAnswers = [Self.done()] }    // speech: no_voice
        rig.take.settle()
        await ask(rig)
        #expect(!rig.take.canSpeakAnswer && !rig.take.speakAnswer())
    }

    @Test func speakTrueReadsTheAnswerAtOnce() async throws {
        let extra: [String: Any] = ["speak": true, "speech": ["available": true, "model": "supertonic", "voice": "Layla", "reason": NSNull()]]
        let (rig, app) = try await setup([Self.done("لخص", extra: extra)])
        defer { app.stop() }
        let player = FakeAnswerPlayer()
        rig.take.answerPlayer = player
        await ask(rig)
        await eventually { player.playing }
        #expect(player.played.count == 1)
        rig.take.dismissAssistant()
        #expect(!player.playing && rig.take.speaking == nil, "closing the card stops it")
    }

    @Test func lastAnswerReopensTheCard() async throws {
        let (rig, app) = try await setup([Self.done()])
        defer { app.stop() }
        #expect(!rig.take.showLastAnswer())
        await ask(rig)
        let id = rig.take.takeID
        rig.take.dismissAssistant()
        await rig.dictate()                                    // another take in between
        #expect(rig.take.showLastAnswer())
        #expect(rig.take.phase == .answered(.done) && rig.take.mode == .assistant && rig.take.takeID == id)
        #expect(rig.take.assistantReply?.answer?.text == "[sample] Weekly sync: the launch moves to 24 Nov.")
    }

    @Test func holdWorksForTheAssistantKey() async throws {
        let (rig, app) = try await setup([Self.done()])
        defer { app.stop() }
        rig.take.shortcutMode = .hold
        rig.take.pressed(.key(.assistant))
        #expect(rig.take.phase == .listening && rig.take.mode == .assistant)
        rig.clock.advance(1)
        rig.take.released(.key(.assistant))
        await rig.take.waitForWork()
        #expect(rig.take.phase == .answered(.done))
    }
}
