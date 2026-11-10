// P8 GS-5: dictation clean-up — config keys, the client's dictionary-echo guard, the /v1/text/cleanup answers and
// the take flows, against dictate/testdata/cleanup.json (shared with the Linux client) plus the Mac-only paths
// (Retry clean-up copies, "As spoken", Retry B with clean-up, no text in the logs). Fakes only: no model, no live app.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

let rawTranscript = "um so we uh we meet tuesday"
let cleanedText = "So we meet Tuesday."

/// A healthy app whose clean-up answers `cleanup` (nil = no route: 404).
func cleanupRoutes(_ cleanup: HTTPResponse?, transcript: String = rawTranscript,
                   vocabulary: String = #"{"on": true, "budget": 550, "terms": [{"term": "SABIC"}, {"term": "Nawaf"}]}"#) -> [String: HTTPResponse] {
    var r = healthyRoutes(transcript: transcript, translation: transcript)
    r["/api/vocabulary"] = json(200, vocabulary)
    if let cleanup { r["/v1/text/cleanup"] = cleanup }
    return r
}

func cleanedReply(_ text: String = cleanedText) -> HTTPResponse {
    HTTPResponse(status: 200, body: try! JSONSerialization.data(withJSONObject: ["text": text, "cleaned": true,
                                                                                 "style": "light", "model": "sample-model"]))
}

func jsonBody(_ status: Int, _ obj: Any) -> HTTPResponse {
    HTTPResponse(status: status, body: try! JSONSerialization.data(withJSONObject: obj))
}

@Suite("GS-5 clean-up: shared vectors (dictate/testdata/cleanup.json)")
struct CleanupVectorTests {
    let v: [String: Any]
    init() throws { v = try TestData.json("cleanup.json") }

    @Test func configDefaults() {
        let c = v["config"] as! [String: Any]
        let stored = DictateConfig().storedValues
        // P8.1 item 2: tones.json `config.new_setup` overrides cleanup.json's default style (a new setup is Per app).
        let newSetup = (try! TestData.json("tones.json")["config"] as! [String: Any])["new_setup"] as! [String: String]
        for (k, want) in (c["defaults"] as! [String: String]).merging(newSetup, uniquingKeysWith: { _, b in b }) {
            #expect(stored[k] == want, "\(k)")
        }
        #expect(Array(DictateConfig.sharedKeys.suffix(3)) == c["keys"] as! [String], "appended after SHOW_MIC_BUBBLE")
    }

    @Test func configFiles() throws {
        let s = Scratch(); defer { s.cleanup() }
        for f in (v["config"] as! [String: Any])["files"] as! [[String: Any]] {
            let name = f["name"] as! String
            let cfg = try DictateConfig.load(path: s.write(f["text"] as! String))
            for (k, want) in f["expect"] as! [String: String] { #expect(cfg.storedValues[k] == want, "\(name): \(k)") }
        }
    }

    @Test func savedFileRoundTrips() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("CLEANUP=Translate-Only\nCLEANUP_STYLE=chatty\nCLEANUP_TIMEOUT_SEC=600\n")
        var c = try DictateConfig.load(path: p)
        try c.save(path: p)
        let text = try String(contentsOfFile: p, encoding: .utf8)
        #expect(text.contains("CLEANUP=translate-only\nCLEANUP_STYLE=light\nCLEANUP_TIMEOUT_SEC=120\n"),
                "a bad value is rewritten as its default on the next save")
    }

    @Test func echoGuard() {
        let e = v["echo"] as! [String: Any]
        for c in e["cases"] as! [[String: Any]] {
            let prompt = (c["prompt"] as? String) ?? (e["prompt"] as! String)
            let text = c["text"] as! String
            #expect(VocabularyEcho.isEcho(text, prompt: prompt) == (c["echo"] as! Bool), "\(text)")
        }
    }

    @Test func answers() {
        for a in v["answers"] as! [[String: Any]] {
            let name = a["name"] as! String
            let got: CleanupResult
            if let t = a["transport"] as? String {
                got = t == "timed out" ? .fallback(.tooSlow) : .fallback(.failed("the app didn't answer"))
                // (the transport path itself is exercised in CleanupFlowTests.clientTimeout / networkError)
            } else {
                got = AppClient.classifyCleanup(jsonBody(a["status"] as! Int, a["body"]!))
            }
            switch a["result"] as! String {
            case "cleaned": #expect(got == .cleaned(text: a["text"] as! String, model: "sample-model"), "\(name)")
            case "guarded": #expect(got == .guarded(text: a["text"] as! String, reason: a["reason"] as! String), "\(name)")
            case "dictionary-echo": #expect(got == .dictionaryEcho, "\(name)")
            default:
                guard case let .fallback(f) = got else { Issue.record("\(name): \(got)"); continue }
                #expect(f.key == a["fallback"] as! String, "\(name)")
                if let r = a["reason"] as? String { #expect(f == .failed(r), "\(name)") }
            }
        }
    }
}

@Suite("GS-5 clean-up: take flows", .serialized)
@MainActor
struct CleanupFlowTests {
    static func answer(_ key: String) -> (HTTPResponse?, throwing: String?) {
        switch key {
        case "200": return (cleanedReply(), nil)
        case "200-guard": return (jsonBody(200, ["text": rawTranscript, "cleaned": false, "reason": "guard:length"]), nil)
        case "409": return (jsonBody(409, ["error": "No text model is configured", "code": "no_text_model"]), nil)
        case "422-echo": return (jsonBody(422, ["error": "Heard only your dictionary words", "code": "dictionary_echo"]), nil)
        case "502": return (jsonBody(502, ["error": "Couldn't clean up — LM Studio isn't answering", "code": "model_failed"]), nil)
        case "504": return (jsonBody(504, ["error": "Clean-up took longer than 15 s", "code": "timeout"]), nil)
        case "timeout": return (nil, "timed out")
        default: return (nil, "connection refused")
        }
    }

    /// A rig whose clean-up route answers `key`.
    static func rig(_ key: String, configure: (inout DictateConfig) -> Void) -> Rig {
        let (resp, err) = answer(key)
        let routes = cleanupRoutes(resp)
        let t = FakeTransport { req throws(TransportError) in
            if req.url.path == "/v1/text/cleanup", let err { throw TransportError(err) }
            return routes[req.url.path] ?? HTTPResponse(status: 404, body: Data(#"{"detail":"Not Found"}"#.utf8))
        }
        return Rig(transport: t, configure: configure)
    }

    @Test func sharedFlows() async throws {
        let v = try TestData.json("cleanup.json")
        for f in (v["flows"] as! [String: Any])["cases"] as! [[String: Any]] {
            let name = f["name"] as! String
            let rig = Self.rig(f["answer"] as! String) {
                $0.cleanup = CleanupMode(rawValue: f["cleanup"] as! String)!
                $0.translateTarget = f["target"] as! String
                $0.cleanupStyle = .light          // an existing file's style (a new setup is Per app: ToneTests)
            }
            let mode = f["mode"] as! String == "translate" ? TakeMode.translate : .dictate
            await rig.dictate(.menu(mode))
            #expect(rig.take.history == f["history"] as! [String], "\(name)")
            #expect(rig.paster.delivered.map(\.text) == f["pasted"] as! [String], "\(name)")
            let calls = rig.transport.requests("/v1/text/cleanup")
            #expect(calls.count == f["cleanup_calls"] as! Int, "\(name)")
            if let lang = f["cleanup_language"] as? String, let c = calls.first {
                let body = try JSONSerialization.jsonObject(with: c.body) as! [String: Any]
                #expect(body["language"] as? String == lang, "\(name)")
            }
            if f.keys.contains("translate_style"), let t = rig.transport.requests("/v1/text/translate").first {
                let body = try JSONSerialization.jsonObject(with: t.body) as! [String: Any]
                #expect(body["style"] as? String == f["translate_style"] as? String, "\(name)")
            }
        }
    }

    @Test(arguments: CleanupStyle.allCases)
    func eachStyleIsSentWithTheTimeout(style: CleanupStyle) async throws {
        let rig = Self.rig("200") { $0.cleanup = .on; $0.cleanupStyle = style; $0.cleanupTimeoutSec = 9; $0.language = "ar" }
        await rig.dictate()
        let call = try #require(rig.transport.requests("/v1/text/cleanup").first)
        let body = try JSONSerialization.jsonObject(with: call.body) as! [String: Any]
        #expect(body["style"] as? String == style.rawValue)
        #expect(body["timeout_sec"] as? Int == 9 && body["text"] as? String == rawTranscript && body["language"] as? String == "ar")
        #expect(call.timeout == 11, "the client waits CLEANUP_TIMEOUT_SEC + 2 s")
        #expect(call.headers["Authorization"] == "Bearer pw-secret")
        #expect(rig.take.phase == .pasted && rig.take.last?.cleaned == true && rig.take.last?.cleanupModel == "sample-model")
    }

    @Test func autoLanguageIsNotSent() async throws {
        let rig = Self.rig("200") { $0.cleanup = .on }
        await rig.dictate()
        let body = try JSONSerialization.jsonObject(with: try #require(rig.transport.requests("/v1/text/cleanup").first).body) as! [String: Any]
        #expect(body["language"] == nil)
    }

    @Test func timeoutPastesAsSpokenAndKeepsItForRetry() async {
        let rig = Self.rig("timeout") { $0.cleanup = .on }
        await rig.dictate()
        #expect(rig.take.phase == .pastedRaw(.tooSlow))
        #expect(rig.paster.delivered.map(\.text) == [rawTranscript], "never lose the dictation")
        #expect(rig.take.keptRaw == rawTranscript && rig.take.canRetryCleanup && !rig.take.canRetry)
    }

    @Test func serverErrorPastesAsSpokenWithTheReason() async {
        let rig = Self.rig("502") { $0.cleanup = .on }
        await rig.dictate()
        #expect(rig.take.phase == .pastedRaw(.failed("LM Studio isn't answering")))
        #expect(rig.logs.lines.contains { $0.contains("couldn't clean up: LM Studio isn't answering") })
    }

    @Test func networkErrorPastesAsSpoken() async {
        let rig = Self.rig("network") { $0.cleanup = .on }
        await rig.dictate()
        #expect(rig.take.phase == .pastedRaw(.failed("the app didn't answer")))
    }

    @Test func guardRejectionPastesTheInputSilently() async {
        let rig = Self.rig("200-guard") { $0.cleanup = .on }
        await rig.dictate()
        #expect(rig.take.phase == .pasted && rig.take.last?.cleaned == false)
        #expect(rig.take.keptRaw == nil, "a guard is not a failure: no Retry clean-up")
        #expect(rig.logs.lines.contains { $0.contains("guard:length") })
    }

    @Test func noAccessibilityCopiesAsSpoken() async {
        let rig = Self.rig("504") { $0.cleanup = .on }
        rig.paster.outcome = .copied
        await rig.dictate()
        #expect(rig.take.phase == .copiedRaw(.tooSlow) && rig.take.canRetryCleanup)
    }

    /// The deadline is enforced on the client too: a clean-up that never answers ends at `cleanupDeadline`.
    @Test func clientDeadlineWinsTheRace() async {
        let routes = cleanupRoutes(cleanedReply())
        let t = SlowCleanupTransport(routes: routes, delay: 5)
        let rig = Rig(http: t) { $0.cleanup = .on }
        rig.take.cleanupDeadline = 0.2
        let t0 = Date()
        await rig.dictate()
        #expect(Date().timeIntervalSince(t0) < 3, "did not wait for the slow model")
        #expect(rig.take.phase == .pastedRaw(.tooSlow))
        #expect(rig.paster.delivered.map(\.text) == [rawTranscript])
    }

    @Test func pasteAsSpokenWhileCleaningDropsTheCleanUp() async {
        let t = SlowCleanupTransport(routes: cleanupRoutes(cleanedReply()), delay: 5)
        let rig = Rig(http: t) { $0.cleanup = .on }
        rig.take.pressed(.menu(.dictate)); rig.clock.advance(1); rig.take.pressed(.menu(.dictate))
        for _ in 0..<200 where rig.take.phase != .cleaningUp { try? await Task.sleep(nanoseconds: 5_000_000) }
        #expect(rig.take.phase == .cleaningUp)
        #expect(rig.take.pasteAsSpoken())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pasted && rig.paster.delivered.map(\.text) == [rawTranscript])
        #expect(!rig.take.pasteAsSpoken(), "only while cleaning up")
        try? await Task.sleep(nanoseconds: 50_000_000)
        #expect(rig.paster.delivered.count == 1, "the dropped clean-up never pastes later")
    }

    @Test func retryCleanUpCopiesAndNeverPastesTwice() async throws {
        let rig = Self.rig("504") { $0.cleanup = .on; $0.cleanupStyle = .formal }
        await rig.dictate()
        #expect(rig.take.phase == .pastedRaw(.tooSlow))
        // The model is back.
        rig.transport.override("/v1/text/cleanup", cleanedReply())
        #expect(rig.take.retryCleanup())
        #expect(rig.take.phase == .cleaningUp && rig.take.cleanupRetrying)
        await rig.take.waitForWork()
        #expect(rig.take.phase == .cleanedCopied && rig.take.history == ["cleaning-up", "done-cleaned-copied"])
        #expect(rig.paster.copied == [cleanedText])
        #expect(rig.paster.delivered.map(\.text) == [rawTranscript], "the ⌘V paste happened once, as spoken")
        let retryBody = try JSONSerialization.jsonObject(with: rig.transport.requests("/v1/text/cleanup").last!.body) as! [String: Any]
        #expect(retryBody["style"] as? String == "formal" && retryBody["text"] as? String == rawTranscript)
        #expect(!rig.take.canRetryCleanup && !rig.take.retryCleanup())
    }

    @Test func retryCleanUpThatFailsAgainStaysAsSpoken() async {
        let rig = Self.rig("502") { $0.cleanup = .on }
        await rig.dictate()
        rig.transport.override("/v1/text/cleanup", jsonBody(504, ["code": "timeout"]))
        #expect(rig.take.retryCleanup())
        await rig.take.waitForWork()
        #expect(rig.take.phase == .pastedRaw(.tooSlow) && rig.take.canRetryCleanup)
        #expect(rig.paster.copied.isEmpty && rig.paster.delivered.count == 1)
    }

    /// Owner B2 with clean-up: a failed take (wrong password) retried with the CURRENT password re-runs the take's
    /// FROZEN clean-up (on, formal) even though dictate.conf now says off.
    @Test func retryWithCleanupUsesCurrentPasswordAndFrozenCleanup() async throws {
        let s = Scratch(); defer { s.cleanup() }
        let path = s.path()
        let routes = cleanupRoutes(cleanedReply())
        let t = FakeTransport { req throws(TransportError) in
            if req.headers["Authorization"] != "Bearer right" { return json(401, #"{"error": {"message": "invalid password"}}"#) }
            return routes[req.url.path] ?? HTTPResponse(status: 404)
        }
        let rig = Rig(transport: t, configPath: path) { $0.password = "wrong"; $0.cleanup = .on; $0.cleanupStyle = .formal }
        await rig.dictate()
        #expect(rig.take.phase == .failed(.wrongPassword(configPath: path)) && rig.take.canRetry)
        var now = DictateConfig()
        now.password = "right"
        now.cleanup = .off
        try now.save(path: path)
        #expect(rig.take.retry())
        await rig.take.waitForWork()
        #expect(rig.take.history == ["transcribing", "cleaning-up", "typing", "done-pasted"])
        let body = try JSONSerialization.jsonObject(with: try #require(rig.transport.requests("/v1/text/cleanup").last).body) as! [String: Any]
        #expect(body["style"] as? String == "formal")
        #expect(rig.paster.delivered.map(\.text) == [cleanedText])
        #expect(!rig.logs.lines.joined(separator: "\n").contains("Bearer"))
    }

    @Test func clientEchoGuardIsOnEvenWithCleanupOff() async {
        let vocab = #"{"on": true, "terms": [{"term": "SABIC"}, {"term": "Aramco"}, {"term": "Riyadh"}]}"#
        let rig = Rig(routes: cleanupRoutes(cleanedReply(), transcript: "SABIC, Aramco, Riyadh", vocabulary: vocab))
        await rig.dictate()
        #expect(rig.take.phase == .failed(.dictionaryEcho))
        #expect(rig.paster.delivered.isEmpty && rig.transport.requests("/v1/text/cleanup").isEmpty)
        #expect(!rig.take.canRetry, "nothing kept: a new take")
    }

    @Test func translateSkippedThenCleanedUp() async throws {
        var routes = cleanupRoutes(cleanedReply())
        routes["/v1/text/translate"] = jsonBody(200, ["text": rawTranscript, "skipped": true])
        let rig = Rig(routes: routes) { $0.cleanup = .on; $0.translateTarget = "ar"; $0.language = "ar" }
        await rig.dictate(.menu(.translate))
        #expect(rig.take.history == ["listening", "transcribing", "translating", "cleaning-up", "typing", "done-pasted"])
        #expect(rig.paster.delivered.map(\.text) == [cleanedText])
    }

    @Test func logsNeverHoldTheTextThePasswordOrTheCleanedText() async {
        for key in ["200", "200-guard", "409", "502", "504", "timeout", "422-echo"] {
            let rig = Self.rig(key) { $0.cleanup = .on }
            await rig.dictate()
            _ = rig.take.retryCleanup()
            await rig.take.waitForWork()
            let all = rig.logs.lines.joined(separator: "\n")
            #expect(!all.contains(rawTranscript) && !all.contains(cleanedText) && !all.contains("tuesday"), "\(key)")
            #expect(!all.contains("pw-secret"), "\(key)")
        }
    }

    /// End to end over real HTTP to the in-process fake app (127.0.0.1), never the live app.
    @Test func fakeAppEndToEnd() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        app.update { $0.transcript = rawTranscript; $0.cleanupText = cleanedText }
        let rig = Rig(http: URLSessionTransport()) { $0.appURL = url; $0.password = ""; $0.cleanup = .on; $0.cleanupStyle = .light }
        await rig.dictate()
        #expect(rig.take.phase == .pasted && rig.paster.delivered.map(\.text) == [cleanedText])
        let req = try #require(app.requests(path: "/v1/text/cleanup").first)
        #expect(req.json?["style"] as? String == "light" && req.json?["timeout_sec"] as? Int == 15)
        app.update { $0.cleanupStatus = 502; $0.cleanupBody = #"{"error": "Couldn't clean up — model crashed", "code": "model_failed"}"# }
        await rig.dictate()
        #expect(rig.take.phase == .pastedRaw(.failed("model crashed")))
        let c = AppClient(config: rig.take.config, transport: URLSessionTransport())
        #expect(await c.textModelStatus() == .ready(model: "sample-text-model", source: "LM Studio"))
        #expect(await c.gpuPolicy() == .smart)
        #expect(await c.setGpuPolicy(.always) == .set(.always) && app.script.gpuPolicy == "always")
    }

    @Test func textModelStates() {
        #expect(TextModelStatus.from(json: ["source": "cloud", "model": "x", "ready": true]) == .cloud)
        #expect(TextModelStatus.from(json: ["source": "lmstudio", "model": "", "ready": false, "reason": "No model selected."])
                == .noModel(reason: "No model selected."))
        #expect(TextModelStatus.from(json: ["source": "builtin", "model": "", "ready": true, "builtin": ["model": "qwen3.5-2b"]])
                == .ready(model: "qwen3.5-2b", source: "Built-in"))
    }
}

/// A transport whose clean-up answers only after `delay` seconds (a slow text model); everything else at once.
final class SlowCleanupTransport: HTTPTransport, @unchecked Sendable {
    let routes: [String: HTTPResponse]
    let delay: Double
    init(routes: [String: HTTPResponse], delay: Double) { self.routes = routes; self.delay = delay }
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        if request.url.path == "/v1/text/cleanup" {
            try? await Task.sleep(nanoseconds: UInt64(delay * 1e9))
            if Task.isCancelled { throw TransportError("cancelled") }
        }
        return routes[request.url.path] ?? HTTPResponse(status: 404)
    }
}
