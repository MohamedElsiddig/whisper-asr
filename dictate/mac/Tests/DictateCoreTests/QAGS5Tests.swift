// QA (independent verification) for P8 GS-5 clean-up: the gaps the implementer's CleanupTests did not pin.
// Fakes only: no model, no live app, no network beyond the in-process transports.
@testable import DictateCore
import Foundation
import Testing

/// Clean-up answers only when the test calls `release()`, and IGNORES cancellation (a server that still answers
/// after the client dropped the request). Anything else answers at once from `routes`.
final class GatedCleanupTransport: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    private var waiting: [CheckedContinuation<Void, Never>] = []
    private var released = false
    private var _answered = 0
    let routes: [String: HTTPResponse]
    let answer: HTTPResponse
    init(routes: [String: HTTPResponse], answer: HTTPResponse) { self.routes = routes; self.answer = answer }

    var answered: Int { lock.withLock { _answered } }

    func release() {
        let ws: [CheckedContinuation<Void, Never>] = lock.withLock { released = true; let w = waiting; waiting = []; return w }
        for w in ws { w.resume() }
    }

    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        if request.url.path == "/v1/text/cleanup" {
            await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
                let now = lock.withLock { () -> Bool in
                    if released { return true }
                    waiting.append(c)
                    return false
                }
                if now { c.resume() }
            }
            lock.withLock { _answered += 1 }
            return answer
        }
        return routes[request.url.path] ?? HTTPResponse(status: 404)
    }
}

@Suite("QA GS-5: dictate.conf clean-up keys")
struct QAGS5ConfigTests {
    func load(_ text: String) throws -> DictateConfig {
        let s = Scratch(); defer { s.cleanup() }
        return try DictateConfig.load(path: s.write(text))
    }

    @Test(arguments: [("on", CleanupMode.on), ("1", .on), ("true", .on), ("ON", .on), ("Yes ", .on),
                      ("off", .off), ("0", .off), ("no", .off), ("FALSE", .off), ("translate_only", .off),
                      ("TRANSLATE-ONLY", .translateOnly), ("\"translate-only\"", .translateOnly)])
    func cleanupWords(raw: String, want: CleanupMode) throws {
        #expect(try load("CLEANUP=\(raw)\n").cleanup == want, "\(raw)")
    }

    @Test(arguments: [("FORMAL", CleanupStyle.formal), (" standard ", .standard), ("Light", .light),
                      ("formal-ish", .light), ("1", .light)])
    func styleWords(raw: String, want: CleanupStyle) throws {
        #expect(try load("CLEANUP_STYLE='\(raw)'\n").cleanupStyle == want, "\(raw)")
    }

    /// Python `round()` (half to even) + clamp 3–120; non-numbers and non-finite values are the default.
    @Test(arguments: [("2.5", 3), ("3.5", 4), ("14.5", 14), ("15.5", 16), ("119.5", 120), ("120.5", 120),
                      ("-5", 3), ("0", 3), ("1e1", 10), ("1_5", 15), ("+20", 20), (" 30 ", 30), ("30.", 30), (".5e2", 50),
                      ("nan", 15), ("-inf", 15), ("1e400", 15), ("0x10", 15), ("15s", 15), ("1__5", 15)])
    func timeoutParsing(raw: String, want: Int) throws {
        #expect(try load("CLEANUP_TIMEOUT_SEC=\(raw)\n").cleanupTimeoutSec == want, "\(raw)")
    }

    @Test func badValuesNeverFailTheLoadAndAreRewrittenOnSave() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("PASSWORD=x\nCLEANUP=sometimes\nCLEANUP_STYLE=chatty\nCLEANUP_TIMEOUT_SEC=soon\n# keep me\n")
        var c = try DictateConfig.load(path: p)
        try c.save(path: p)
        let text = try String(contentsOfFile: p, encoding: .utf8)
        #expect(text.contains("CLEANUP=off\n") && text.contains("CLEANUP_STYLE=light\n") && text.contains("CLEANUP_TIMEOUT_SEC=15\n"))
        #expect(text.contains("# keep me") && text.contains("PASSWORD=x"))
    }

    @Test func anOutOfRangeValueInMemoryIsClampedOnSave() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.path()
        var c = DictateConfig()
        c.cleanupTimeoutSec = 999
        try c.save(path: p)
        #expect(try DictateConfig.load(path: p).cleanupTimeoutSec == 120)
        c.cleanupTimeoutSec = -4
        try c.save(path: p)
        #expect(try DictateConfig.load(path: p).cleanupTimeoutSec == 3)
    }

    @Test func linuxOnlyKeysSurviveACleanupSave() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("PASTE_PORTAL=on\nPASTE_CHORD=shift+insert\nCLEANUP=on\n")
        var c = try DictateConfig.load(path: p)
        c.cleanupStyle = .formal
        try c.save(path: p)
        let text = try String(contentsOfFile: p, encoding: .utf8)
        #expect(text.contains("PASTE_PORTAL=on\n") && text.contains("PASTE_CHORD=shift+insert\n"))
        #expect(text.contains("CLEANUP=on\n") && text.contains("CLEANUP_STYLE=formal\n"))
    }
}

@Suite("QA GS-5: /v1/text/cleanup answers and the client deadline")
struct QAGS5AnswerTests {
    func r(_ status: Int, _ body: String) -> CleanupResult {
        AppClient.classifyCleanup(HTTPResponse(status: status, body: Data(body.utf8)))
    }

    @Test func oddAnswers() {
        #expect(r(409, "") == .fallback(.noTextModel), "409 without a body")
        #expect(r(409, #"{"error": "busy", "code": "gpu_busy"}"#) == .fallback(.failed("busy")), "another 409 code is not 'no model'")
        #expect(r(405, "") == .fallback(.failed("this app build has no clean-up yet")))
        #expect(r(500, "") == .fallback(.failed("the app answered HTTP 500")))
        #expect(r(200, "not json") == .fallback(.failed("the app returned no text")))
        #expect(r(200, #"{"text": "   \n ", "cleaned": true}"#) == .fallback(.failed("the app returned no text")))
        #expect(r(200, #"{"text": "  a\nb  ", "cleaned": false}"#) == .guarded(text: "a\nb", reason: "guard"), "keeps line breaks")
        #expect(r(422, #"{"error": "x", "code": "other"}"#) == .fallback(.failed("x")))
        #expect(r(502, #"{"error": "Couldn't clean up — "}"#) != .fallback(.failed("")), "never an empty reason")
        #expect(r(200, #"{"text": "Hi.", "cleaned": true}"#) == .cleaned(text: "Hi.", model: nil))
    }

    /// The client gives up timeoutSec + 2 s after sending even when the transport never returns and ignores
    /// cancellation (no `deadline` override: the production slack).
    @Test func clientSlackWithAServerThatNeverAnswers() async throws {
        let t = GatedCleanupTransport(routes: [:], answer: HTTPResponse(status: 200, body: Data(#"{"text":"late","cleaned":true}"#.utf8)))
        var c = DictateConfig(); c.appURL = "http://127.0.0.1:9"; c.password = "pw"
        let client = AppClient(config: c, transport: t)
        let t0 = Date()
        let got = await client.cleanupText("hello", style: .light, language: nil, timeoutSec: 0)
        let took = Date().timeIntervalSince(t0)
        #expect(got == .fallback(.tooSlow))
        #expect(took >= 1.9 && took < 3.5, "waited \(took) s, expected ≈ 2 s of slack")
        t.release()                                  // the late answer arrives and is dropped
        try await Task.sleep(nanoseconds: 50_000_000)
        #expect(t.answered == 1)
    }

    @Test func defaultRequestTimeoutIsSeventeenSeconds() async throws {
        let t = FakeTransport(routes: ["/v1/text/cleanup": cleanedReply()])
        var c = DictateConfig(); c.appURL = "http://127.0.0.1:9"
        _ = await AppClient(config: c, transport: t).cleanupText("x", style: .light, language: "en", timeoutSec: 15)
        let req = try #require(t.requests("/v1/text/cleanup").first)
        #expect(req.timeout == 17 && req.method == "POST")
        let body = try JSONSerialization.jsonObject(with: req.body) as! [String: Any]
        #expect(body["timeout_sec"] as? Int == 15 && body["language"] as? String == "en")
    }

    @Test func cancellingTheCallerEndsTheCallAtOnce() async {
        let t = GatedCleanupTransport(routes: [:], answer: cleanedReply())
        var c = DictateConfig(); c.appURL = "http://127.0.0.1:9"
        let client = AppClient(config: c, transport: t)
        let task = Task { await client.cleanupText("x", style: .light, language: nil, timeoutSec: 30) }
        try? await Task.sleep(nanoseconds: 50_000_000)
        task.cancel()
        let t0 = Date()
        let got = await task.value
        #expect(Date().timeIntervalSince(t0) < 1)
        #expect(got == .fallback(.failed("cancelled")))
        t.release()
    }
}

@Suite("QA GS-5: take flows", .serialized)
@MainActor
struct QAGS5FlowTests {
    func waitFor(_ rig: Rig, _ p: TakePhase) async {
        for _ in 0..<400 where rig.take.phase != p { try? await Task.sleep(nanoseconds: 5_000_000) }
    }

    /// The owner's case: "As spoken" during clean-up, and the clean-up's answer DOES arrive later (a server that
    /// ignores the dropped request). The text is pasted once, as spoken; the late cleaned answer pastes nothing.
    @Test func asSpokenThenALateAnswerNeverPastesTwice() async throws {
        let t = GatedCleanupTransport(routes: cleanupRoutes(nil), answer: cleanedReply())
        let rig = Rig(http: t) { $0.cleanup = .on }
        rig.take.pressed(.menu(.dictate)); rig.clock.advance(1); rig.take.pressed(.menu(.dictate))
        await waitFor(rig, .cleaningUp)
        #expect(rig.take.phase == .cleaningUp)
        #expect(rig.take.pasteAsSpoken())
        #expect(!rig.take.pasteAsSpoken(), "a second click is refused (typing already)")
        await rig.take.waitForWork()
        #expect(rig.paster.delivered.map(\.text) == [rawTranscript])
        t.release()                                       // the dropped clean-up answers now
        for _ in 0..<40 where t.answered == 0 { try await Task.sleep(nanoseconds: 5_000_000) }
        try await Task.sleep(nanoseconds: 100_000_000)
        #expect(t.answered == 1, "the late answer did come back")
        #expect(rig.paster.delivered.map(\.text) == [rawTranscript], "and was dropped: no second paste")
        #expect(rig.paster.copied.isEmpty)
        #expect(rig.take.phase == .pasted && rig.take.last?.text == rawTranscript && rig.take.last?.cleaned == false)
        #expect(rig.take.history.suffix(3) == ["cleaning-up", "typing", "done-pasted"])
        let all = rig.logs.lines.joined(separator: "\n")
        #expect(all.contains("paste as spoken (chosen)") && !all.contains(rawTranscript))
    }

    /// A new take started after "As spoken" while the old clean-up is still out: its late answer must not touch it.
    @Test func aLateAnswerDoesNotLeakIntoTheNextTake() async throws {
        let t = GatedCleanupTransport(routes: cleanupRoutes(nil), answer: cleanedReply())
        let rig = Rig(http: t) { $0.cleanup = .off }
        rig.take.config.cleanup = .on
        rig.take.pressed(.menu(.dictate)); rig.clock.advance(1); rig.take.pressed(.menu(.dictate))
        await waitFor(rig, .cleaningUp)
        #expect(rig.take.pasteAsSpoken())
        await rig.take.waitForWork()
        rig.take.config.cleanup = .off
        rig.clock.advance(5)
        rig.take.pressed(.menu(.dictate)); rig.clock.advance(1); rig.take.pressed(.menu(.dictate))
        await rig.take.waitForWork()
        #expect(rig.paster.delivered.count == 2)
        t.release()
        try await Task.sleep(nanoseconds: 100_000_000)
        #expect(rig.paster.delivered.count == 2 && rig.take.phase == .pasted)
    }

    @Test func pasteAsSpokenIsRefusedDuringARetryCleanup() async {
        let rig = CleanupFlowTests.rig("504") { $0.cleanup = .on }
        await rig.dictate()
        #expect(rig.take.retryCleanup())
        #expect(rig.take.phase == .cleaningUp)
        #expect(!rig.take.pasteAsSpoken(), "the text is already typed")
        #expect(!rig.take.retryCleanup(), "a second Retry while one runs")
        await rig.take.waitForWork()
        #expect(rig.paster.delivered.count == 1)
    }

    @Test func aPressWhileCleaningUpIsIgnored() async {
        let t = GatedCleanupTransport(routes: cleanupRoutes(nil), answer: cleanedReply())
        let rig = Rig(http: t) { $0.cleanup = .on }
        rig.take.pressed(.menu(.dictate)); rig.clock.advance(1); rig.take.pressed(.menu(.dictate))
        await waitFor(rig, .cleaningUp)
        rig.clock.advance(5)
        rig.take.pressed(.key(.dictate)); rig.take.pressed(.menu(.translate))
        #expect(rig.take.phase == .cleaningUp && rig.recorder.startedWith.count == 1)
        #expect(!rig.take.cancel(), "cancel is only while listening")
        t.release()
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted && rig.paster.delivered.map(\.text) == [cleanedText])
    }

    @Test(arguments: [(401, #"{"error": {"message": "invalid password"}}"#, "the app rejected the password"),
                      (404, #"{"detail": "Not Found"}"#, "this app build has no clean-up yet")])
    func authAndMissingRoutePasteAsSpoken(status: Int, body: String, why: String) async {
        let rig = Rig(routes: cleanupRoutes(HTTPResponse(status: status, body: Data(body.utf8)))) { $0.cleanup = .on }
        await rig.dictate()
        #expect(rig.take.phase == .pastedRaw(.failed(why)))
        #expect(rig.paster.delivered.map(\.text) == [rawTranscript] && rig.take.canRetryCleanup)
        let all = rig.logs.lines.joined(separator: "\n")
        #expect(!all.contains(rawTranscript) && !all.contains("pw-secret") && !all.contains("Bearer"))
    }

    @Test func retryCleanupWhenTheClipboardRefusesStaysAsSpoken() async {
        let rig = CleanupFlowTests.rig("504") { $0.cleanup = .on }
        await rig.dictate()
        rig.transport.override("/v1/text/cleanup", cleanedReply())
        rig.paster.copyError = .pasteFailed(detail: "x")
        #expect(rig.take.retryCleanup())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pastedRaw(.failed("the clipboard refused the cleaned text")))
        #expect(rig.paster.delivered.count == 1 && rig.take.canRetryCleanup)
    }

    @Test func retryCleanupGuardAndEchoNeverPaste() async {
        for (resp, want) in [(jsonBody(200, ["text": rawTranscript, "cleaned": false, "reason": "guard:length"]),
                              TakePhase.pastedRaw(.failed("the text model's answer didn't look like a clean-up"))),
                             (jsonBody(422, ["code": "dictionary_echo"]), .pastedRaw(.failed("heard only your dictionary words")))] {
            let rig = CleanupFlowTests.rig("502") { $0.cleanup = .on }
            await rig.dictate()
            rig.transport.override("/v1/text/cleanup", resp)
            #expect(rig.take.retryCleanup())
            await rig.take.waitForWork()
            #expect(rig.take.phase == want)
            #expect(rig.paster.delivered.count == 1 && rig.paster.copied.isEmpty)
        }
    }

    /// Retry clean-up after a copied-as-spoken take stays "copied" when it fails again.
    @Test func retryCleanupKeepsCopiedWhenItFailsAgain() async {
        let rig = CleanupFlowTests.rig("504") { $0.cleanup = .on }
        rig.paster.outcome = .copied
        await rig.dictate()
        #expect(rig.take.retryCleanup())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .copiedRaw(.tooSlow))
    }

    /// Option B for Retry clean-up: the CURRENT password, the take's FROZEN style (conf now says standard).
    @Test func retryCleanupUsesCurrentPasswordAndFrozenStyle() async throws {
        let s = Scratch(); defer { s.cleanup() }
        let path = s.path()
        let routes = cleanupRoutes(cleanedReply())
        let t = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/text/cleanup", req.headers["Authorization"] != "Bearer right" {
                return json(401, #"{"error": {"message": "invalid password"}}"#)
            }
            return routes[req.url.path] ?? HTTPResponse(status: 404)
        }
        let rig = Rig(transport: t, configPath: path) { $0.password = "wrong"; $0.cleanup = .on; $0.cleanupStyle = .formal }
        await rig.dictate()
        #expect(rig.take.phase == .pastedRaw(.failed("the app rejected the password")))
        var now = DictateConfig(); now.appURL = "http://127.0.0.1:9000"; now.password = "right"; now.cleanupStyle = .standard; now.cleanup = .off
        try now.save(path: path)
        #expect(rig.take.retryCleanup())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .cleanedCopied && rig.paster.copied == [cleanedText])
        let body = try JSONSerialization.jsonObject(with: try #require(t.requests("/v1/text/cleanup").last).body) as! [String: Any]
        #expect(body["style"] as? String == "formal")
        #expect(!rig.logs.lines.joined(separator: "\n").contains("right"))
    }

    @Test func echoGuardOnTranslateKeyWithCleanupOff() async {
        let vocab = #"{"on": true, "terms": [{"term": "SABIC"}, {"term": "Aramco"}, {"term": "Riyadh"}]}"#
        var routes = cleanupRoutes(cleanedReply(), transcript: "SABIC, Aramco, Riyadh", vocabulary: vocab)
        routes["/v1/audio/translations"] = routes["/v1/audio/transcriptions"]
        let rig = Rig(routes: routes) { $0.cleanup = .off; $0.translateTarget = "en" }
        await rig.dictate(.menu(.translate))
        #expect(rig.take.phase == .failed(.dictionaryEcho))
        #expect(rig.paster.delivered.isEmpty && rig.paster.copied.isEmpty)
    }

    @Test func echoGuardRunsBeforeTheCleanupCall() async {
        let vocab = #"{"on": true, "terms": [{"term": "SABIC"}, {"term": "Aramco"}, {"term": "Riyadh"}]}"#
        let rig = Rig(routes: cleanupRoutes(cleanedReply(), transcript: "SABIC, Aramco, Riyadh.", vocabulary: vocab)) { $0.cleanup = .on }
        await rig.dictate()
        #expect(rig.take.phase == .failed(.dictionaryEcho) && rig.transport.requests("/v1/text/cleanup").isEmpty)
        #expect(rig.paster.delivered.isEmpty)
    }

    @Test func translateOnlyPutsTheStyleOnOtherTargets() async throws {
        let rig = Rig { $0.cleanup = .translateOnly; $0.cleanupStyle = .standard; $0.translateTarget = "fr" }
        await rig.dictate(.menu(.translate))
        let body = try JSONSerialization.jsonObject(with: try #require(rig.transport.requests("/v1/text/translate").first).body) as! [String: Any]
        #expect(body["style"] as? String == "standard")
        #expect(rig.transport.requests("/v1/text/cleanup").isEmpty && rig.take.last?.cleaned == true)
    }

    @Test func translateSkippedWithCleanupOffMakesNoCleanupCall() async {
        var routes = cleanupRoutes(cleanedReply())
        routes["/v1/text/translate"] = jsonBody(200, ["text": rawTranscript, "skipped": true])
        let rig = Rig(routes: routes) { $0.cleanup = .off; $0.translateTarget = "ar" }
        await rig.dictate(.menu(.translate))
        #expect(rig.transport.requests("/v1/text/cleanup").isEmpty)
        #expect(rig.paster.delivered.map(\.text) == [rawTranscript] && rig.take.phase == .pasted)
    }

    @Test func translateSkippedThenCleanupFailsPastesAsSpoken() async throws {
        var routes = cleanupRoutes(jsonBody(504, ["code": "timeout"]))
        routes["/v1/text/translate"] = jsonBody(200, ["text": rawTranscript, "skipped": true])
        let rig = Rig(routes: routes) { $0.cleanup = .on; $0.translateTarget = "ar"; $0.language = "ar" }
        await rig.dictate(.menu(.translate))
        #expect(rig.take.phase == .pastedRaw(.tooSlow) && rig.paster.delivered.map(\.text) == [rawTranscript])
        let body = try JSONSerialization.jsonObject(with: try #require(rig.transport.requests("/v1/text/cleanup").first).body) as! [String: Any]
        // Fix round (QA low, intentional change): after a skipped translation the text is in the target language,
        // so the clean-up is told that one — no longer "en".
        #expect(body["language"] as? String == "ar", "the target's language, not en")
    }

    /// No transcript, cleaned text or password in the logs, for the outcomes the implementer's loop did not cover.
    @Test func logsStayCleanForTheRemainingOutcomes() async {
        var cases: [Rig] = []
        for status in [401, 404] {
            let r = Rig(routes: cleanupRoutes(HTTPResponse(status: status, body: Data()))) { $0.cleanup = .on }
            await r.dictate(); cases.append(r)
        }
        let net = CleanupFlowTests.rig("network") { $0.cleanup = .on }
        await net.dictate(); cases.append(net)
        let fr = Rig { $0.cleanup = .on; $0.translateTarget = "fr" }
        await fr.dictate(.menu(.translate)); cases.append(fr)
        let retry = CleanupFlowTests.rig("504") { $0.cleanup = .on }
        await retry.dictate()
        retry.transport.override("/v1/text/cleanup", cleanedReply())
        _ = retry.take.retryCleanup(); await retry.take.waitForWork(); cases.append(retry)
        for r in cases {
            let all = r.logs.lines.joined(separator: "\n")
            #expect(!all.contains(rawTranscript) && !all.contains(cleanedText) && !all.contains("tuesday") && !all.contains("Tuesday"))
            #expect(!all.contains("pw-secret") && !all.contains("hello world") && !all.contains("english text"))
        }
    }
}
