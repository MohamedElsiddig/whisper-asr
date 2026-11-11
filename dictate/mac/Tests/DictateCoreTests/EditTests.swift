// P8.1 item 3 — edit by voice, Mac task (API-CONTRACT "P8.1 — Edit by voice", plan "Item 3", design #74): the shared
// vectors (dictate/testdata/edit.json), `/v1/text/edit`'s request and answers, and the take flow with a fake selection —
// reading → listening → transcribing → editing → typing → done-edited | done-edit-copied | edit-unchanged | <error>,
// the paste rules (terminal / read-only / moved / no access → copy), the ⌘C fallback (at the press, or at the release of a
// Hold take), Retry edit, cancel, the report, and the selection never in a log line. Fakes only.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

enum EditData {
    nonisolated(unsafe) static let v: [String: Any] = try! TestData.json("edit.json")
}

func editReply(_ text: String = "Could you send me the file by tomorrow?", op: String = "formal") -> HTTPResponse {
    HTTPResponse(status: 200, body: try! JSONSerialization.data(withJSONObject: [
        "text": text, "edited": true, "op": op, "target": NSNull(), "model": "sample-7b-instruct", "engine": "local"]))
}

@Suite("P8.1 edit by voice: shared vectors (dictate/testdata/edit.json)")
struct EditVectorTests {
    let v = EditData.v

    @Test func defaultsAndLimits() throws {
        let d = v["defaults"] as! [String: String]
        #expect(d["mac"] == Chord.defaultEdit && TakeMode.edit.defaultChord == Chord.defaultEdit)
        #expect(try Chord.parse(Chord.defaultEdit).display == d["mac_display"])
        let l = v["limits"] as! [String: Int]
        #expect(l["max_text_chars"] == EditRules.maxTextChars && l["timeout_default"] == EditRules.defaultTimeoutSec)
        #expect(l["timeout_min"] == EditRules.timeoutRange.lowerBound && l["timeout_max"] == EditRules.timeoutRange.upperBound)
        #expect(Double(l["client_slack_sec"]!) == EditRules.clientSlack && l["preview_chars"] == EditRules.previewChars)
        #expect(DictateConfig().editTimeoutSec == EditRules.defaultTimeoutSec && DictateConfig().editCopyFallback)
    }

    @Test func timeoutConf() throws {
        let s = Scratch(); defer { s.cleanup() }
        for c in v["timeout_conf"] as! [[String: Any]] {
            let raw = c["raw"] as? String
            #expect(EditRules.parseTimeout(raw) == c["seconds"] as? Int, "\(raw ?? "nil")")
            if let raw {
                let cfg = try DictateConfig.load(path: s.write("EDIT_TIMEOUT_SEC=\(raw)\nEDIT_COPY_FALLBACK=off\n"))
                #expect(cfg.editTimeoutSec == c["seconds"] as? Int && !cfg.editCopyFallback, "\(raw)")
            }
        }
    }

    @Test func copyOnlyApps() {
        let c = v["copy_only"] as! [String: Any]
        #expect(Set(c["mac"] as! [String]) == EditRules.copyOnlyApps, "the Mac list is the vector's")
        for id in c["mac"] as! [String] { #expect(EditRules.isCopyOnly(id), "\(id)") }
        for id in c["not"] as! [Any] { #expect(!EditRules.isCopyOnly(id as? String), "\(id)") }
    }

    @Test func instructionCap() {
        #expect((v["limits"] as! [String: Int])["max_instruction_chars"] == EditRules.maxInstructionChars)
        for c in v["instruction_cap"] as! [[String: String]] {
            #expect(EditRules.shortenInstruction(c["say"]!) == c["sent"], "\(c["say"]!.prefix(20))")
        }
    }

    @Test func previews() {
        for p in v["previews"] as! [[String: String]] { #expect(EditRules.preview(p["text"]!) == p["pill"], "\(p["text"]!)") }
    }

    @Test func reasons() {
        for r in v["reasons"] as! [[String: String]] {
            #expect(EditRules.reasonWords(r["reason"]!, op: r["op"]) == r["words"], "\(r["reason"]!) \(r["op"]!)")
        }
    }

    @Test func answers() throws {
        for a in v["answers"] as! [[String: Any]] {
            let name = a["name"] as! String
            let body = try JSONSerialization.data(withJSONObject: a["body"]!)
            let r = AppClient.classifyEdit(HTTPResponse(status: a["status"] as! Int, body: body))
            switch a["kind"] as! String {
            case "edited": #expect(r == .edited(text: a["text"] as! String, op: a["op"] as? String, model: (a["body"] as! [String: Any])["model"] as? String), "\(name)")
            case "unchanged": #expect(r == .unchanged(reason: a["reason"] as! String, op: a["op"] as? String, rejected: a["rejected"] as? String), "\(name)")
            case "not_an_edit": #expect(r == .notAnEdit, "\(name)")
            case "too_slow": #expect(r == .tooSlow, "\(name)")
            case "failed":
                guard case let .failed(code, _) = r else { Issue.record("\(name): \(r)"); continue }
                #expect(code == a["code"] as? String, "\(name)")
            default: Issue.record("unknown kind in \(name)")
            }
        }
    }

    @Test func reports() throws {
        for c in v["reports"] as! [[String: Any]] {
            let name = c["name"] as! String
            let phase: TakePhase
            switch c["outcome"] as! String {
            case "done-edited": phase = .edited
            case "done-edit-copied": phase = .editCopied(EditCopyReason(rawValue: c["copy_reason"] as! String)!)
            case "edit-timeout": phase = .failed(.editTimeout(seconds: 30))
            case "edit-unchanged": phase = .editUnchanged(reason: "guard:length", op: "shorter")
            case "done-copied": phase = .copied
            default: Issue.record("unknown outcome \(name)"); continue
            }
            let edit = (c["mode"] as? String) != "dictate"
            var o = DictationReport.Outcome(phase: phase, delivered: edit ? .edited : .spoken)
            o.editClientTimeout = (c["client_timeout"] as? Bool) ?? false
            o.editVia = (c["via"] as? String).flatMap(SelectionVia.init(rawValue:))
            let r = try #require(DictationReport.make(o), "\(name)")
            #expect(NSDictionary(dictionary: r.json) == NSDictionary(dictionary: c["body"] as! [String: Any]), "\(name): \(r.json)")
        }
    }

    /// The server's map travels with the client vectors (clients never parse instructions, the table is for Linux/QA).
    @Test func opsAreThere() {
        let ops = v["ops"] as! [[String: Any]]
        #expect(ops.count > 40 && ops.contains { $0["op"] as? String == "translate" })
    }
}

@Suite("P8.1 edit by voice: /v1/text/edit")
struct EditClientTests {
    @Test func theRequestCarriesTheSelectionAsSelectedAndTheAppHeaders() throws {
        var c = DictateConfig()
        c.password = "pw"
        let client = AppClient(config: c, transport: FakeTransport(routes: [:]))
        var app = DictationApp(id: "com.apple.mail", name: "Mail", category: "public.app-category.productivity")
        app.pid = 9
        let req = try client.editRequest("  two\nlines ", instruction: "make it formal", timeoutSec: 30, wait: 32,
                                         dictationID: "abcdefgh-1234", app: app)
        #expect(req.url.path == "/v1/text/edit" && req.method == "POST" && req.timeout == 32)
        let body = try JSONSerialization.jsonObject(with: req.body) as! [String: Any]
        #expect(body["text"] as? String == "  two\nlines " && body["instruction"] as? String == "make it formal")
        #expect(body["timeout_sec"] as? Int == 30 && body.count == 3, "no language: the selection is auto-detected")
        #expect(req.headers["X-Dictation-Id"] == "abcdefgh-1234" && req.headers["X-Dictation-App-Id"] == "com.apple.mail")
        #expect(req.headers["X-Dictation-App-Category"] == "public.app-category.productivity")
        #expect(req.headers["Authorization"] == "Bearer pw")
    }

    @Test func theClientGivesUpAfterItsDeadline() async {
        let t = SlowEditTransport(delay: 1)
        let client = AppClient(config: DictateConfig(), transport: t)
        let a = await client.edit("text", instruction: "shorter", timeoutSec: 3, deadline: 0.05)
        #expect(a == AppClient.EditAnswer(result: .tooSlow, answered: false))
    }
}

/// `/v1/text/edit` answers after `delay` seconds; everything else as a healthy app (with dictation history on).
final class SlowEditTransport: HTTPTransport, @unchecked Sendable {
    let delay: Double
    let inner = DictationTransport()
    init(delay: Double) {
        self.delay = delay
        inner.routes["/v1/text/edit"] = editReply()
    }
    func send(_ req: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        if req.url.path == "/v1/text/edit" { try? await Task.sleep(nanoseconds: UInt64(delay * 1e9)) }
        return try await inner.send(req)
    }
}

@Suite("P8.1 edit by voice: the take", .serialized)
@MainActor
struct EditTakeTests {
    static let selected = "hey can u send me the file by tmrw thx"

    func setup(_ sel: FakeSelection = .text(selected), routes: (inout [String: HTTPResponse]) -> Void = { _ in },
             http: (any HTTPTransport)? = nil, app: DictationApp? = DictationApp(id: "com.apple.mail", name: "Mail"),
             configure: (inout DictateConfig) -> Void = { _ in }) -> (Rig, DictationTransport) {
        var r = healthyRoutes(transcript: "make it formal")
        r["/v1/text/edit"] = editReply()
        routes(&r)
        let t = DictationTransport(r)
        let rig = Rig(http: http ?? t, configure: configure)
        rig.take.selection = sel
        var a = app
        a?.pid = 42
        rig.take.frontmostApp = { a }
        return (rig, t)
    }

    /// Toggle: press (the selection is read, the microphone opens), speak, press again, wait for everything.
    func edit(_ rig: Rig, _ trigger: Trigger = .menu(.edit)) async {
        rig.take.pressed(trigger); rig.take.released(trigger)
        await rig.take.waitForWork()
        rig.clock.advance(1)
        rig.take.pressed(trigger); rig.take.released(trigger)
        await rig.take.waitForWork()
    }

    @Test func aSelectionIsEditedAndPastedOverIt() async throws {
        let (rig, t) = setup(configure: { $0.language = "ar" })
        await edit(rig)
        #expect(rig.take.history == ["reading", "listening", "transcribing", "editing", "typing", "done-edited"])
        #expect(rig.take.phase == .edited && rig.paster.delivered.map(\.text) == ["Could you send me the file by tomorrow?"])
        let audio = try #require(t.audio.last)
        #expect(audio.headers["X-Dictation-Mode"] == "edit")
        #expect(!String(decoding: audio.body, as: UTF8.self).contains("name=\"language\""),
                "the instruction is always auto-detected (the config says ar)")
        let e = try #require(t.requests("/v1/text/edit").last)
        let body = try JSONSerialization.jsonObject(with: e.body) as! [String: Any]
        #expect(body["text"] as? String == Self.selected && body["instruction"] as? String == "make it formal")
        #expect(e.headers["X-Dictation-Id"] == rig.take.takeID && e.headers["X-Dictation-App-Name"] == "Mail")
        #expect(rig.take.last?.editOriginal == Self.selected && rig.take.last?.editOp == "formal")
        #expect(rig.take.lastEditOriginal == Self.selected && rig.take.editResultText == rig.paster.delivered.last?.text)
        await rig.take.waitForReports()
        let report = try JSONSerialization.jsonObject(with: try #require(t.reports.last).body) as! [String: Any]
        #expect(report["delivered"] as? String == "edited" && (report["paste"] as? [String: Any])?["status"] as? String == "pasted")
        #expect((report["edit"] as? [String: Any])?["via"] as? String == "ax")
        #expect(!rig.logs.lines.joined().contains("tmrw") && !rig.logs.lines.joined().contains("Could you"),
                "neither the selection nor the result is logged")
        #expect(rig.logs.lines.contains { $0.contains("selection read (\(Self.selected.count) characters, via ax)") })
    }

    @Test func noSelectionThroughAccessibilityFallsBackToCommandC() async {
        let sel = FakeSelection(.empty, copy: .found(EditSelection(text: "from copy", via: .copy, editable: nil)))
        let (rig, t) = setup(sel)
        await edit(rig)
        #expect(sel.copyReads == 1 && rig.take.phase == .edited)
        #expect(sel.stillChecks == 1, "asked, and the ⌘C path answers true")
        #expect(t.requests("/v1/text/edit").count == 1)
    }

    @Test func nothingSelectedRecordsNothing() async {
        let (rig, t) = setup(FakeSelection(.empty, copy: .empty))
        rig.take.pressed(.menu(.edit))
        await rig.take.waitForWork()
        #expect(rig.take.phase == .failed(.noSelection) && rig.take.history == ["reading", "edit-no-selection"])
        #expect(rig.recorder.startedWith.isEmpty && t.audio.isEmpty && t.requests("/v1/text/edit").isEmpty, "no recording, no server call")
    }

    @Test func theCopyFallbackCanBeTurnedOff() async {
        let sel = FakeSelection(.empty, copy: .found(EditSelection(text: "x", via: .copy, editable: nil)))
        let (rig, _) = setup(sel, configure: { $0.editCopyFallback = false })
        rig.take.pressed(.menu(.edit))
        await rig.take.waitForWork()
        #expect(rig.take.phase == .failed(.noSelection) && sel.copyReads == 0)
    }

    @Test func refusalsBeforeRecording() async {
        let cases: [(FakeSelection, DictateError)] = [
            (FakeSelection(.secure), .secureField),
            (FakeSelection(.noAccess), .editNeedsAccessibility),
            (FakeSelection(.empty, copy: .keysHeld), .keysHeld),
            (FakeSelection(.empty, copy: .secure), .secureField),
            (.text("   \n "), .noSelection),
            (.text(String(repeating: "a", count: EditRules.maxTextChars + 1)), .selectionTooLong),
        ]
        for (sel, want) in cases {
            let (rig, _) = setup(sel)
            rig.take.pressed(.menu(.edit))
            await rig.take.waitForWork()
            #expect(rig.take.phase == .failed(want) && rig.recorder.startedWith.isEmpty, "\(want)")
            #expect(sel.forgets >= 1)
        }
        let (none, _) = setup()
        none.take.selection = nil
        none.take.pressed(.menu(.edit))
        #expect(none.take.phase == .failed(.editNeedsAccessibility), "no reader wired: Needs Accessibility")
        let (r2, _) = setup(.text(String(repeating: "a", count: EditRules.maxTextChars)))
        r2.take.pressed(.menu(.edit))
        await r2.take.waitForWork()
        #expect(r2.take.phase == .listening, "exactly the limit is fine")
        r2.take.cancel()
    }

    @Test func holdReadsWithCommandCAtTheRelease() async {
        let sel = FakeSelection(.empty, copy: .found(EditSelection(text: "held copy", via: .copy, editable: nil)))
        let (rig, t) = setup(sel)
        rig.take.shortcutMode = .hold
        rig.take.pressed(.key(.edit))
        await rig.take.waitForWork()
        #expect(rig.take.phase == .listening && sel.copyReads == 0, "the keys are down: no ⌘C yet")
        rig.clock.advance(1)
        rig.take.released(.key(.edit))
        await rig.take.waitForWork()
        #expect(sel.copyReads == 1 && rig.take.phase == .edited)
        #expect(rig.take.history == ["reading", "listening", "reading", "transcribing", "editing", "typing", "done-edited"])
        #expect((try? JSONSerialization.jsonObject(with: t.requests("/v1/text/edit")[0].body) as? [String: Any])?["text"] as? String == "held copy")
    }

    @Test func holdWithNothingCopiedUploadsNothing() async {
        let (rig, t) = setup(FakeSelection(.empty, copy: .empty))
        rig.take.shortcutMode = .hold
        rig.take.pressed(.key(.edit))
        await rig.take.waitForWork()
        rig.clock.advance(1)
        rig.take.released(.key(.edit))
        await rig.take.waitForWork()
        #expect(rig.take.phase == .failed(.noSelection) && t.audio.isEmpty, "the instruction audio is dropped")
    }

    @Test func holdLetGoBeforeTheReadIsNothing() async {
        let (rig, _) = setup()
        rig.take.shortcutMode = .hold
        rig.take.pressed(.key(.edit))
        rig.take.released(.key(.edit))                     // before the read task ran
        await rig.take.waitForWork()
        #expect(rig.take.phase == .idle && rig.take.history.last == "cancelled" && rig.recorder.startedWith.isEmpty)
    }

    @Test func pasteRulesCopyInsteadOfPasting() async {
        // A terminal is copy-only.
        var (rig, t) = setup(app: DictationApp(id: "com.googlecode.iterm2", name: "iTerm2"))
        await edit(rig)
        #expect(rig.take.phase == .editCopied(.terminal) && rig.paster.delivered.isEmpty && rig.paster.copied.count == 1)
        await rig.take.waitForReports()
        let r = try! JSONSerialization.jsonObject(with: t.reports.last!.body) as! [String: Any]
        #expect((r["paste"] as? [String: Any])?["reason"] as? String == "terminal")
        #expect((r["edit"] as? [String: Any])?["status"] as? String == "kept-original")
        // Read-only text.
        (rig, t) = self.setup(.text(Self.selected, editable: false))
        await edit(rig)
        #expect(rig.take.phase == .editCopied(.readOnly) && rig.paster.delivered.isEmpty)
        // Another app came to the front.
        (rig, t) = self.setup()
        rig.take.pressed(.menu(.edit))
        await rig.take.waitForWork()
        rig.take.frontmostApp = { var a = DictationApp(id: "com.apple.Notes", name: "Notes"); a.pid = 77; return a }
        rig.take.pressed(.menu(.edit))
        await rig.take.waitForWork()
        #expect(rig.take.phase == .editCopied(.moved) && rig.paster.delivered.isEmpty)
        // The selection changed in the same app.
        let sel = FakeSelection.text(Self.selected)
        sel.still = false
        (rig, t) = self.setup(sel)
        await edit(rig)
        #expect(rig.take.phase == .editCopied(.moved) && rig.paster.delivered.isEmpty)
        // No post-event access: the paster leaves it on the clipboard.
        (rig, t) = self.setup()
        rig.paster.outcome = .copied
        await edit(rig)
        #expect(rig.take.phase == .editCopied(.noAccess) && rig.paster.delivered.count == 1)
        await rig.take.waitForReports()
        let r2 = try! JSONSerialization.jsonObject(with: t.reports.last!.body) as! [String: Any]
        #expect((r2["paste"] as? [String: Any])?["reason"] as? String == "access" && r2["edit"] as? [String: String] == ["via": "ax"])
    }

    @Test func refusedEditsLeaveTheTextAlone() async {
        let answers: [(HTTPResponse, TakePhase)] = [
            (json(200, #"{"text": "x", "edited": false, "reason": "guard:length", "op": "shorter"}"#), .editUnchanged(reason: "guard:length", op: "shorter")),
            (json(422, #"{"error": "That isn't an edit — try 'make it shorter'", "code": "not_an_edit", "detail": "x"}"#), .failed(.notAnEdit)),
            (json(504, #"{"error": "Edit took longer than 30 s", "code": "timeout"}"#), .failed(.editTimeout(seconds: 30))),
        ]
        for (resp, want) in answers {
            let (rig, t) = setup(routes: { $0["/v1/text/edit"] = resp })
            await edit(rig)
            #expect(rig.take.phase == want && rig.paster.delivered.isEmpty && rig.paster.copied.isEmpty, "\(want)")
            await rig.take.waitForReports()
            var r = try! JSONSerialization.jsonObject(with: t.reports.last!.body) as! [String: Any]
            r["total_sec"] = nil
            #expect(r as NSDictionary == ["edit": ["via": "ax"]] as NSDictionary, "only how the selection was read: \(r)")
        }
        let (rig, _) = setup(routes: { $0["/v1/text/edit"] = json(409, #"{"error": "No text model", "code": "no_text_model"}"#) })
        await edit(rig)
        #expect(rig.take.phase == .failed(.editFailed(code: "no_text_model", detail: "no text model")))
    }

    @Test func retryEditSendsTheKeptSelectionAgain() async {
        let (rig, t) = setup(routes: { $0["/v1/text/edit"] = json(502, #"{"error": "Couldn't edit", "code": "model_failed", "detail": "boom"}"#) })
        await edit(rig)
        #expect(rig.take.canRetryEdit && rig.recorder.startedWith.count == 1)
        t.set { $0.routes["/v1/text/edit"] = editReply("Better.") }
        #expect(rig.take.retryEdit())
        #expect(rig.take.phase == .editing, "live at once: a second Retry is refused")
        #expect(!rig.take.retryEdit())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .edited && rig.paster.delivered.map(\.text) == ["Better."])
        #expect(rig.recorder.startedWith.count == 1 && t.audio.count == 1, "nothing recorded or transcribed again")
        #expect(t.requests("/v1/text/edit").count == 2)
        #expect(!rig.take.canRetryEdit)
    }

    @Test func theClientDeadlineIsReportedAndRetryWorks() async throws {
        let slow = SlowEditTransport(delay: 2)
        let (rig, _) = setup(http: slow)
        rig.take.editDeadline = 0.05
        await edit(rig)
        #expect(rig.take.phase == .failed(.editTimeout(seconds: 30)) && rig.paster.delivered.isEmpty)
        await rig.take.waitForReports()
        var r = try JSONSerialization.jsonObject(with: try #require(slow.inner.reports.last).body) as! [String: Any]
        r["total_sec"] = nil
        #expect(r as NSDictionary == ["delivered": "none", "edit": ["status": "client-timeout", "via": "ax"]] as NSDictionary)
        #expect(rig.take.canRetryEdit)
    }

    @Test func cancelWhileEditingDropsTheAnswer() async {
        let slow = SlowEditTransport(delay: 0.3)
        let (rig, _) = setup(http: slow)
        rig.take.pressed(.menu(.edit))
        await rig.take.waitForWork()
        rig.take.pressed(.menu(.edit))
        for _ in 0..<200 where rig.take.phase != .editing { try? await Task.sleep(nanoseconds: 5_000_000) }
        #expect(rig.take.phase == .editing)
        #expect(rig.take.cancelEdit())
        #expect(rig.take.phase == .idle && rig.take.history.last == "cancelled")
        try? await Task.sleep(nanoseconds: 400_000_000)
        await rig.take.waitForWork()
        #expect(rig.take.phase == .idle && rig.paster.delivered.isEmpty, "the late answer is ignored")
        #expect(!rig.take.cancelEdit())
    }

    // Review C1: a cancel while the selection is re-read must never paste, whatever the re-read answers.
    @Test func aCancelDuringTheSameSelectionCheckNeverPastes() async {
        let sel = FakeSelection.text(Self.selected)
        let (rig, _) = setup(sel)
        sel.duringStill = { [weak take = rig.take] in _ = take?.cancelEdit() }
        await edit(rig)
        #expect(sel.stillChecks == 1 && rig.take.phase == .idle && rig.take.history.last == "cancelled")
        #expect(rig.paster.delivered.isEmpty && rig.paster.copied.isEmpty, "nothing pasted or copied")
    }

    @Test func theAppInFrontIsCheckedAgainAfterTheReRead() async {
        let sel = FakeSelection.text(Self.selected)
        let (rig, _) = setup(sel)
        sel.duringStill = { [weak take = rig.take] in
            take?.frontmostApp = { var a = DictationApp(id: "com.apple.Notes", name: "Notes"); a.pid = 77; return a }
        }
        await edit(rig)
        #expect(rig.take.phase == .editCopied(.moved) && rig.paster.delivered.isEmpty)
    }

    @Test func theReReadIsToldHowLongAgoTheRecordingStopped() async {
        let sel = FakeSelection.text(Self.selected)
        let (rig, t) = setup(sel)
        t.set { $0.routes["/v1/text/edit"] = editReply() }
        rig.take.pressed(.menu(.edit))
        await rig.take.waitForWork()
        rig.clock.advance(1)
        rig.take.pressed(.menu(.edit))
        await rig.take.waitForWork()
        #expect(sel.lastQuietFor == 0, "the fake clock did not move after the stop")
    }

    // Review W5: an app that couldn't be named at the press is never pasted into; more terminals are copy-only.
    @Test func anUnknownAppIsCopiedAndNewTerminalsAreCopyOnly() async {
        let (rig, _) = setup(app: nil)
        await edit(rig)
        #expect(rig.take.phase == .editCopied(.moved) && rig.paster.delivered.isEmpty)
        for id in ["com.github.wez.wezterm", "co.zeit.hyper", "org.tabby", "com.raphaelamorim.rio"] {
            #expect(EditRules.isCopyOnly(id), "\(id)")
        }
    }

    // Review W6: the read can be stopped (× / esc), also a Hold take's ⌘C read after the recording.
    @Test func theReadCanBeCancelled() async {
        let (rig, t) = setup(FakeSelection(.empty, copy: .found(EditSelection(text: "x", via: .copy, editable: nil))))
        rig.take.shortcutMode = .hold
        rig.take.pressed(.key(.edit))
        await rig.take.waitForWork()
        rig.clock.advance(1)
        rig.take.released(.key(.edit))
        #expect(rig.take.phase == .reading, "the ⌘C read after the recording")
        #expect(rig.take.cancelEdit())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .idle && t.audio.isEmpty, "nothing uploaded")
    }

    @Test func secureInputIsNotAPasswordField() async {
        let (rig, _) = setup(FakeSelection(.secureInput))
        rig.take.pressed(.menu(.edit))
        await rig.take.waitForWork()
        #expect(rig.take.phase == .failed(.secureInput))
    }

    // Review S8: an instruction over 500 characters is cut at a word boundary (no 413).
    @Test func aLongInstructionIsShortened() async throws {
        let long = String(repeating: "please make ", count: 60)
        let (rig, t) = setup(routes: { $0["/v1/audio/transcriptions"] = textReply(long) })
        await edit(rig)
        let body = try JSONSerialization.jsonObject(with: try #require(t.requests("/v1/text/edit").last).body) as! [String: Any]
        let sent = body["instruction"] as! String
        #expect(sent.count <= 500 && sent.count > 480 && (sent.hasSuffix("please") || sent.hasSuffix("make")) && rig.take.instructionShortened, "cut at a word: \(sent.suffix(12))")
        #expect(rig.take.phase == .edited)
    }

    // The refused rewrite (`rejected_text`) is kept for the pill's Result — never pasted or copied by itself.
    @Test func theRefusedRewriteIsKeptForResult() async {
        let (rig, _) = setup(routes: { $0["/v1/text/edit"] = json(200, #"{"text": "orig", "edited": false, "reason": "guard:language", "op": "casual", "rejected_text": "le texte"}"#) })
        await edit(rig)
        #expect(rig.take.phase == .editUnchanged(reason: "guard:language", op: "casual") && rig.take.editRejectedText == "le texte")
        #expect(rig.paster.delivered.isEmpty && rig.paster.copied.isEmpty)
        #expect(rig.take.retryEdit() == false)
    }

    @Test func noInstructionHeard() async {
        let (rig, t) = setup(routes: { $0["/v1/audio/transcriptions"] = textReply("  ") })
        await edit(rig)
        #expect(rig.take.phase == .failed(.noSpeech) && t.requests("/v1/text/edit").isEmpty)
    }

    @Test func anEditTakeIsNeverKeptOnDisk() async {
        let s = Scratch(); defer { s.cleanup() }
        let (rig, _) = setup(routes: { $0["/v1/audio/transcriptions"] = json(503, #"{"error": "no worker"}"#) })
        rig.take.failedStore = FailedTakeStore(dir: s.dir)
        await edit(rig)
        #expect(rig.take.phase.name == "worker-offline" && rig.take.canRetry, "kept in memory for Retry")
        #expect(!rig.take.failedStore!.exists, "the selection is memory only, so the audio is too")
    }

    @Test func aNewTakeDropsTheKeptEdit() async {
        let (rig, _) = setup(routes: { $0["/v1/text/edit"] = json(502, #"{"error": "x", "code": "model_failed"}"#) })
        await edit(rig)
        #expect(rig.take.canRetryEdit)
        await rig.dictate()
        #expect(rig.take.editSelection == nil && rig.take.editInstruction == nil && !rig.take.canRetryEdit)
        #expect(rig.take.lastEditOriginal == nil, "no edit produced a result")
    }
}

@Suite("P8.1 edit: shortcuts.json for three actions")
struct EditShortcutTests {
    func state(_ chords: [String: String]) -> ShortcutsState {
        var s = ShortcutsState()
        s.chords = chords
        return s
    }

    @Test func theEditChordResolvesAgainstTheOtherTwo() throws {
        #expect(ShortcutsState().resolvedShortcuts().edit == .chord(try Chord.parse("Ctrl+Alt+E")))
        #expect(state(["edit": "Ctrl+Alt+Space"]).resolvedShortcuts().edit?.storage == "Ctrl+Alt+Space")
        #expect(state(["edit": "Ctrl+Alt+D"]).resolvedShortcuts().edit?.storage == "Ctrl+Alt+E", "dictate's key → the default")
        #expect(state(["edit": "Ctrl+Alt+T"]).resolved().edit?.storage == "Ctrl+Alt+E")
        #expect(state(["dictate": "Ctrl+Alt+E", "edit": "Ctrl+Alt+E"]).resolvedShortcuts().edit == nil, "even the default is taken")
        #expect(state(["edit": "Meta+V"]).chord(.edit).storage == "Ctrl+Alt+E", "a refused hot key → the default")
        #expect(state(["edit": "RightAlt"]).resolvedShortcuts().edit == .single(.rightAlt))
        #expect(state(["dictate": "RightAlt", "edit": "RightAlt"]).editSingleConflict == "Right ⌥ is already the Dictate key — pick another.")
        #expect(state(["translate": "Fn", "edit": "Fn"]).editSingleConflict == "Fn 🌐 is already the Translate key — pick another.")
        #expect(state(["edit": "RightAlt"]).usesSingleKey)
        // P8.1 item 4: the clash checks span all four actions.
        #expect(ShortcutsState().others(.edit).keys.sorted { $0.rawValue < $1.rawValue } == [.assistant, .dictate, .translate])
    }

    @Test func editIsWrittenAndAnotherWritersEditIsKept() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write(#"{"mode": "toggle", "chords": {"dictate": "Ctrl+Alt+D", "translate": "Ctrl+Alt+T", "edit": "Ctrl+Alt+Space"}}"#, name: "s.json")
        let st = ShortcutsState.load(path: p)
        #expect(st.chord(.edit).storage == "Ctrl+Alt+Space")
        try st.with(.dictate, chord: "Ctrl+Alt+K").save(path: p)
        let json = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: p))) as! [String: Any]
        #expect(json["chords"] as? [String: String] == ["dictate": "Ctrl+Alt+K", "translate": "Ctrl+Alt+T", "edit": "Ctrl+Alt+Space",
                                                        "assistant": Chord.defaultAssistant])     // P8.1 item 4: always written
    }
}

@Suite("Category auto-detect: X-Dictation-App-Category (dictate/testdata/tones.json `categories`)")
@MainActor
struct AppCategoryTests {
    @Test func vectors() {
        let c = (ToneData.v["categories"] as! [String: Any])["cases"] as! [[String: Any]]
        for v in c {
            let info = v["info"] as? [String: Any]
            let cat = DictationApp.category(fromInfo: info)
            let header = DictationTag.appHeaders(DictationApp(id: "x.y", name: nil, category: cat))["X-Dictation-App-Category"]
            #expect(header == v["header"] as? String, "\(String(describing: info))")
        }
    }

    @Test func theCategoryRidesWithTheOtherAppHeaders() async throws {
        let t = DictationTransport(healthyRoutes())
        let rig = Rig(http: t, configure: { $0.cleanup = .on; $0.cleanupStyle = .auto })
        t.set { $0.routes["/v1/text/cleanup"] = json(200, #"{"text": "Hello.", "cleaned": true, "style": "light"}"#) }
        rig.take.frontmostApp = { DictationApp(id: "com.microsoft.VSCode", name: "Code", category: "public.app-category.developer-tools") }
        await rig.dictate()
        #expect(t.audio.last?.headers["X-Dictation-App-Category"] == "public.app-category.developer-tools")
        #expect(t.requests("/v1/text/cleanup").last?.headers["X-Dictation-App-Category"] == "public.app-category.developer-tools")
        // An explicit style sends no app headers at all (item 2 rule), so no category either.
        #expect(AppClient.toneHeaders(.formal, app: DictationApp(id: "a", name: "b", category: "c")).isEmpty)
        #expect(!rig.logs.lines.joined().contains("developer-tools"), "never logged")
    }
}
