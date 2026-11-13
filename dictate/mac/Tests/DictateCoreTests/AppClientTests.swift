@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

@Suite("app client (fake transport)")
struct AppClientTests {
    func client(_ t: FakeTransport, password: String = "", language: String = "auto") -> AppClient {
        var c = DictateConfig()
        c.appURL = "http://127.0.0.1:9000"
        c.password = password
        c.language = language
        return AppClient(config: c, transport: t, configPath: "/Users/you/.config/whisper-asr/dictate.conf")
    }

    func fields(_ r: HTTPRequest) -> [String: String] {
        FakeApp.Request(method: r.method, path: r.url.path,
                        headers: Dictionary(uniqueKeysWithValues: r.headers.map { ($0.key.lowercased(), $0.value) }),
                        body: r.body).formFields
    }

    @Test func requestShapeLikeLinux() async throws {
        let t = FakeTransport(routes: healthyRoutes())
        let text = try await client(t, language: "ar").transcribe(Data("RIFFxxxx".utf8), prompt: "Names and terms: SABIC")
        #expect(text == "hello world")
        let r = try #require(t.requests.first)
        #expect(r.method == "POST" && r.url.absoluteString == "http://127.0.0.1:9000/v1/audio/transcriptions")
        #expect(r.timeout == 180)
        #expect(r.headers["Authorization"] == nil, "no Bearer without a password")
        #expect(r.headers["Content-Type"]?.hasPrefix("multipart/form-data; boundary=----whisperdictate") == true)
        #expect(fields(r) == ["model": "large-v3-turbo", "response_format": "json", "language": "ar",
                              "prompt": "Names and terms: SABIC"])
        let body = String(decoding: r.body, as: UTF8.self)
        #expect(body.contains("name=\"file\"; filename=\"take.wav\"\r\nContent-Type: audio/wav\r\n\r\nRIFFxxxx\r\n"))
        // Field order as Linux: model, response_format, language, prompt, then the file.
        let order = ["\"model\"", "\"response_format\"", "\"language\"", "\"prompt\"", "\"file\""]
            .map { body.range(of: $0)!.lowerBound }
        #expect(order == order.sorted())
    }

    @Test func autoLanguageAndEmptyPromptAreOmittedAndBearerWhenSet() async throws {
        let t = FakeTransport(routes: healthyRoutes())
        _ = try await client(t, password: "pw 1").transcribe(Data([1, 2]), task: .translate)
        let r = try #require(t.requests.first)
        #expect(r.url.path == "/v1/audio/translations")
        #expect(fields(r) == ["model": "large-v3-turbo", "response_format": "json"])
        #expect(r.headers["Authorization"] == "Bearer pw 1")
    }

    @Test func classification() {
        let path = "/c/dictate.conf"
        func run(_ r: HTTPResponse, _ task: AudioTask = .transcribe) -> Result<String, DictateError> {
            do { return .success(try AppClient.classifyAudio(r, task: task, configPath: path)) } catch { return .failure(error) }
        }
        #expect(run(textReply("  hello \n  world ")) == .success("hello world"))
        #expect(run(textReply("   ")) == .failure(.noSpeech))
        #expect(run(json(200, #"{"segments": []}"#)) == .failure(.noText))
        #expect(run(json(200, "not json")) == .failure(.noText))
        #expect(run(json(401, #"{"error": {"message": "invalid", "code": "invalid_api_key"}}"#)) == .failure(.wrongPassword(configPath: path)))
        #expect(run(json(429, #"{"error": "locked"}"#, headers: ["retry-after": "30"])) == .failure(.rateLimited(retryAfter: 30)))
        #expect(run(json(429, "")) == .failure(.rateLimited(retryAfter: nil)))
        #expect(run(json(503, #"{"error": {"message": "no worker"}}"#)) == .failure(.workerOffline(detail: "no worker")))
        #expect(run(json(503, #"{"error": "history is being cleared — try again in a moment"}"#)) == .failure(.historyClearing))
        #expect(run(json(404, #"{"detail": "Not Found"}"#), .translate) == .failure(.noTranslateEndpoint))
        #expect(run(json(405, #"{"detail": "Method Not Allowed"}"#), .translate) == .failure(.noTranslateEndpoint))
        #expect(run(json(404, #"{"detail": "Not Found"}"#)) == .failure(.http(code: 404, detail: "Not Found")))
        #expect(run(json(404, #"{"detail": "job missing"}"#), .translate) == .failure(.http(code: 404, detail: "job missing")))
        #expect(run(json(413, #"{"error": {"message": "file too large", "code": "file_too_large"}}"#)) == .failure(.tooLarge(detail: "file too large")))
        #expect(run(json(500, #"{"error": {"code": "boom"}}"#)) == .failure(.http(code: 500, detail: "boom")))
        #expect(run(json(502, "<html>")) == .failure(.http(code: 502, detail: "")))
    }

    @Test func transportFailureIsUnreachable() async {
        let t = FakeTransport { _ throws(TransportError) in throw TransportError("Could not connect to the server.") }
        await #expect(throws: DictateError.unreachable(appURL: "http://127.0.0.1:9000", detail: "Could not connect to the server.")) {
            try await client(t).transcribe(Data([1]))
        }
    }

    @Test func badAppURLIsUnreachableNotACrash() async {
        var c = DictateConfig()
        c.appURL = "http://exa mple"
        let t = FakeTransport(routes: [:])
        let cl = AppClient(config: c, transport: t)
        await #expect(throws: DictateError.self) { try await cl.transcribe(Data([1])) }
        #expect(t.requests.isEmpty)
    }

    @Test func textTranslate() async throws {
        let t = FakeTransport(routes: healthyRoutes(textTranslation: " texte \n traduit "))
        #expect(try await client(t, password: "pw").translateText("hello", target: "fr", source: nil) == "texte traduit")
        let r = try #require(t.requests.first)
        #expect(r.url.path == "/v1/text/translate" && r.method == "POST" && r.timeout == 180)
        #expect(r.headers["Authorization"] == "Bearer pw" && r.headers["Content-Type"] == "application/json")
        let body = try #require(try JSONSerialization.jsonObject(with: r.body) as? [String: Any])
        #expect(body["text"] as? String == "hello" && body["target"] as? String == "fr" && body["source"] is NSNull)
        _ = try await client(t).translateText("x", target: "ar", source: "en")
        let b2 = try JSONSerialization.jsonObject(with: t.requests[1].body) as! [String: Any]
        #expect(b2["source"] as? String == "en")
    }

    @Test func textTranslateFailures() async {
        func failing(_ r: HTTPResponse) -> FakeTransport { FakeTransport(routes: ["/v1/text/translate": r]) }
        await #expect(throws: DictateError.translateFailed(detail: "Couldn't translate — model timed out")) {
            try await client(failing(json(502, #"{"error": "Couldn't translate — model timed out", "detail": "x"}"#))).translateText("a", target: "ar", source: nil)
        }
        await #expect(throws: DictateError.translateFailed(detail: "No text model is configured — pick one in System → Text model")) {
            try await client(failing(json(409, #"{"error": "No text model is configured — pick one in System → Text model"}"#))).translateText("a", target: "ar", source: nil)
        }
        await #expect(throws: DictateError.translateFailed(detail: "the app answered HTTP 500")) {
            try await client(failing(json(500, ""))).translateText("a", target: "ar", source: nil)
        }
        await #expect(throws: DictateError.translateFailed(detail: "the app returned no text")) {
            try await client(failing(textReply("  "))).translateText("a", target: "ar", source: nil)
        }
        let down = FakeTransport { _ throws(TransportError) in throw TransportError("refused") }
        await #expect(throws: DictateError.translateFailed(detail: "the app didn't answer")) {
            try await client(down).translateText("a", target: "ar", source: nil)
        }
        #expect(DictateError.translateFailed(detail: "Couldn't translate — x").message == "Couldn't translate — x")
        #expect(DictateError.translateFailed(detail: "model  gone").message == "Couldn't translate — model gone")
        #expect(DictateError.translateFailed(detail: "").message == "Couldn't translate — the app didn't answer")
    }

    @Test func vocabularyPrompt() async {
        let t = FakeTransport(routes: healthyRoutes())
        #expect(await client(t, password: "pw").vocabularyPrompt() == "Names and terms: SABIC, Nawaf")
        let v = t.requests("/api/vocabulary")
        #expect(v[0].method == "GET" && v[0].timeout == 10 && v[0].headers["Authorization"] == "Bearer pw")
        func p(_ s: String) -> String { AppClient.vocabularyPrompt(from: try! JSONSerialization.jsonObject(with: Data(s.utf8)) as! [String: Any]) }
        #expect(p(#"{"on": false, "terms": [{"term": "A"}]}"#) == "")
        #expect(p(#"{"terms": [{"term": " A  B "}, {"term": "off", "enabled": false}, {"term": ""}, "junk", {"term": "C"}]}"#) == "Names and terms: A B, C")
        #expect(p(#"{"budget": 22, "terms": [{"term": "Alpha"}, {"term": "Beta"}, {"term": "Gamma"}]}"#) == "Names and terms: Alpha", "stops at the budget")
        #expect(p(#"{"budget": 0, "terms": [{"term": "Alpha"}]}"#) == "Names and terms: Alpha", "bad budget → 550")
        #expect(p(#"{"budget": true, "terms": [{"term": "Alpha"}]}"#) == "Names and terms: Alpha", "a bool is not a budget")
        let locked = FakeTransport(routes: ["/api/vocabulary": json(401, "{}")])
        #expect(await client(locked).vocabularyPrompt() == nil)
        let garbage = FakeTransport(routes: ["/api/vocabulary": json(200, "[1,2]")])
        #expect(await client(garbage).vocabularyPrompt() == nil)
    }

    @Test func vocabularyCacheFetchesOnceAndKeepsAStalePromptOnFailure() async {
        let clock = FakeClock()
        let failing = LockedFlag()
        let t = FakeTransport { req throws(TransportError) in
            if failing.value { throw TransportError("down") }
            return healthyRoutes()[req.url.path] ?? json(404, #"{"detail":"Not Found"}"#)
        }
        let cache = VocabularyCache(maxAge: 30, clock: clock)
        let c = client(t)
        #expect(await cache.current(c) == "Names and terms: SABIC, Nawaf")
        #expect(await cache.current(c) == "Names and terms: SABIC, Nawaf")
        let fetches = await cache.fetches
        #expect(t.requests("/api/vocabulary").count == 1 && fetches == 1)
        clock.advance(31)
        failing.value = true
        #expect(await cache.current(c) == "Names and terms: SABIC, Nawaf", "stale beats none")
        #expect(t.requests("/api/vocabulary").count == 2)
        let empty = VocabularyCache(clock: clock)
        #expect(await empty.current(c) == "", "never fetched and down: no prompt")
    }

    @Test func health() async {
        let clock = FakeClock()
        let ok = FakeTransport(routes: ["/api/health": json(200, #"{"worker": {"loaded_model": "large-v3"}}"#)])
        let r = await client(ok, password: "pw").health(clock: clock)
        #expect(r.ok && r.model == "large-v3" && r.reason == .ok)
        #expect(ok.requests[0].timeout == 5 && ok.requests[0].headers["Authorization"] == "Bearer pw")
        let noWorker = FakeTransport(routes: ["/api/health": json(200, #"{"worker": null}"#)])
        #expect(await client(noWorker).health(clock: clock).model == "large-v3-turbo", "falls back to MODEL")
        #expect(await client(FakeTransport(routes: ["/api/health": json(401, "{}")])).health().reason == .password)
        #expect(await client(FakeTransport(routes: ["/api/health": json(500, "{}")])).health().reason == .http)
        let down = FakeTransport { _ throws(TransportError) in throw TransportError("refused") }
        let d = await client(down).health()
        #expect(d.reason == .unreachable && d.message == "Can't reach http://127.0.0.1:9000")
    }

    @Test func errorsNameTheirLinuxOutcomeAndNeverThePassword() {
        let all: [DictateError] = [
            .unreachable(appURL: "http://127.0.0.1:9000", detail: "refused"), .wrongPassword(configPath: "/c"),
            .rateLimited(retryAfter: 30), .workerOffline(detail: ""), .historyClearing, .noTranslateEndpoint,
            .tooLarge(detail: ""), .http(code: 500, detail: "x"), .noText, .noSpeech, .tooShort, .noAudio,
            .recorderFailed(detail: "x"), .microphoneDenied, .translateFailed(detail: "x"), .pasteFailed(detail: ""),
        ]
        let outcomes = Set(all.map(\.outcome))
        #expect(outcomes == ["app-unreachable", "wrong-password", "rate-limited", "worker-offline", "http-error",
                             "no-translate", "nothing-heard", "recorder-failed", "mic-unavailable", "translate-failed",
                             "typing-failed"])
        for e in all { #expect(!e.message.isEmpty && e.description.hasPrefix(e.outcome)) }
        #expect(DictateError.wrongPassword(configPath: "/c").message == "the app rejected the password — set PASSWORD in /c (chmod 600)")
        #expect(DictateError.noSpeech.message == "nothing was heard — press the key, speak, then press it again")
        #expect(DictateError.unreachable(appURL: "http://h:1", detail: "").message == "cannot reach the app at http://h:1 — is it running? (make status)")
    }
}

/// The same client over real HTTP on 127.0.0.1 (URLSession ↔ the in-process fake app).
@Suite("app client over loopback HTTP", .serialized)
struct LoopbackTests {
    func config(_ url: String, password: String = "") -> DictateConfig {
        var c = DictateConfig()
        c.appURL = url
        c.password = password
        return c
    }

    @Test func transcribeEndToEnd() async throws {
        let app = FakeApp()
        app.update { $0.password = "s3cret"; $0.transcript = "مرحبا  بالعالم" }
        let url = try await app.start()
        defer { app.stop() }
        let client = AppClient(config: config(url, password: "s3cret"), transport: URLSessionTransport())
        let wav = WAV.encode(samples: Array(repeating: 100, count: 3200))
        #expect(try await client.transcribe(wav, prompt: "Names and terms: SABIC") == "مرحبا بالعالم")
        let req = try #require(app.requests(path: "/v1/audio/transcriptions").first)
        #expect(req.header("authorization") == "Bearer s3cret")
        #expect(req.formFields == ["model": "large-v3-turbo", "response_format": "json", "prompt": "Names and terms: SABIC"])
        #expect(req.fileBytes == wav)
        #expect(await client.vocabularyPrompt() == "Names and terms: SABIC, Nawaf Al-Harbi")
        #expect(try await client.translateText("hi", target: "fr", source: nil) == "texte traduit")
        #expect(await client.health().model == "large-v3-turbo")
    }

    @Test func wrongPasswordOverHTTP() async throws {
        let app = FakeApp()
        app.update { $0.password = "right" }
        let url = try await app.start()
        defer { app.stop() }
        let client = AppClient(config: config(url, password: "wrong"), transport: URLSessionTransport(), configPath: "/c")
        await #expect(throws: DictateError.wrongPassword(configPath: "/c")) { try await client.transcribe(Data([1, 2, 3])) }
        #expect(await client.health().reason == .password)
        #expect(await client.vocabularyPrompt() == nil)
    }

    @Test func closedPortIsUnreachable() async throws {
        let app = FakeApp()
        let url = try await app.start()
        app.stop()
        try await Task.sleep(nanoseconds: 100_000_000)
        let client = AppClient(config: config(url), transport: URLSessionTransport())
        do {
            _ = try await client.transcribe(Data([1]))
            Issue.record("expected unreachable")
        } catch {
            guard case let .unreachable(u, detail) = error else { Issue.record("got \(error)"); return }
            #expect(u == url && !detail.isEmpty)
        }
        #expect(await client.health().reason == .unreachable)
    }
}

final class LockedFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var v = false
    var value: Bool {
        get { lock.withLock { v } }
        set { lock.withLock { v = newValue } }
    }
}
