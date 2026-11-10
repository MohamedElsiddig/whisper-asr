// Whisper Dictate (macOS) — the app's HTTP contract (docs/API-CONTRACT.md), same wire shape and result
// classification as dictate_core.py `post_audio`, `fetch_vocabulary_prompt`, `translate_text`,
// `test_connection`. `Authorization: Bearer <PASSWORD>` only when PASSWORD is set. The password and the
// transcript are never put into an error message.
import Foundation

public enum AudioTask: String, Sendable {
    case transcribe, translate          // translate = Whisper's own task, any language → English
    var path: String { self == .translate ? "/v1/audio/translations" : "/v1/audio/transcriptions" }
}

public struct HealthReport: Equatable, Sendable {
    public enum Reason: String, Sendable { case ok, password, http, unreachable }
    public var reason: Reason
    public var model: String?
    public var milliseconds: Int
    public var message: String
    public var ok: Bool { reason == .ok }
}

public struct AppClient: Sendable {
    public static let requestTimeout: TimeInterval = 180     // the app waits for the job
    public static let vocabularyTimeout: TimeInterval = 10
    public static let healthTimeout: TimeInterval = 5
    public static let textTranslatePath = "/v1/text/translate"
    public static let defaultVocabularyBudget = 550

    public var appURL: String
    public var password: String
    public var model: String
    public var language: String
    public var configPath: String
    public let transport: any HTTPTransport

    public init(config: DictateConfig, transport: any HTTPTransport = URLSessionTransport.shared,
                configPath: String = DictatePaths.config) {
        appURL = config.appURL
        password = config.password
        model = config.model
        language = config.language
        self.configPath = configPath
        self.transport = transport
    }

    // MARK: requests

    func url(_ path: String) throws(DictateError) -> URL {
        guard let u = URL(string: appURL + path), u.scheme == "http" || u.scheme == "https", u.host != nil else {
            throw .unreachable(appURL: appURL, detail: "APP_URL is not a valid address")
        }
        return u
    }

    func authorised(_ headers: [String: String]) -> [String: String] {
        var h = headers
        if !password.isEmpty { h["Authorization"] = "Bearer \(password)" }
        return h
    }

    /// The multipart request for one take (exposed for tests).
    /// P8.1: `dictation` adds the take's `X-Dictation-*` headers (nil = today's request, byte for byte).
    public func audioRequest(_ audio: Data, filename: String, task: AudioTask, prompt: String,
                             boundary: String = Multipart.newBoundary(),
                             dictation: DictationTag? = nil) throws(DictateError) -> HTTPRequest {
        var fields: [(String, String)] = [("model", model), ("response_format", "json")]
        if !language.isEmpty && language != "auto" { fields.append(("language", language)) }
        if !prompt.isEmpty { fields.append(("prompt", prompt)) }
        let (b, body) = Multipart.build(fields: fields, filename: filename, audio: audio, boundary: boundary)
        var headers = ["Content-Type": "multipart/form-data; boundary=\(b)", "Accept": "application/json"]
        if let dictation { headers.merge(dictation.headers) { a, _ in a } }
        return HTTPRequest(method: "POST", url: try url(task.path), headers: authorised(headers),
                           body: body, timeout: Self.requestTimeout)
    }

    /// POST the take; the collapsed text, or a typed failure.
    public func transcribe(_ audio: Data, filename: String = "take.wav", task: AudioTask = .transcribe,
                           prompt: String = "") async throws(DictateError) -> String {
        try await transcribeTake(audio, filename: filename, task: task, prompt: prompt).text.get()
    }

    /// The upload's outcome and the `X-Dictation-Id` it was answered with (on a success OR an error; nil = absent:
    /// history off, no id sent, an older app, or no answer at all).
    public struct AudioAnswer: Sendable {
        public var text: Result<String, DictateError>
        public var dictationID: String?
    }

    /// P8.1: POST the take with its `X-Dictation-*` headers.
    public func transcribeTake(_ audio: Data, filename: String = "take.wav", task: AudioTask = .transcribe,
                               prompt: String = "", dictation: DictationTag? = nil) async -> AudioAnswer {
        let req: HTTPRequest
        do { req = try audioRequest(audio, filename: filename, task: task, prompt: prompt, dictation: dictation) } catch {
            return AudioAnswer(text: .failure(error), dictationID: nil)
        }
        let resp: HTTPResponse
        do { resp = try await transport.send(req) } catch {
            return AudioAnswer(text: .failure(.unreachable(appURL: appURL, detail: error.description)), dictationID: nil)
        }
        let id = DictationID.from(resp)
        do { return AudioAnswer(text: .success(try Self.classifyAudio(resp, task: task, configPath: configPath)), dictationID: id) } catch {
            return AudioAnswer(text: .failure(error), dictationID: id)
        }
    }

    /// Linux `post_audio`'s status handling.
    public static func classifyAudio(_ resp: HTTPResponse, task: AudioTask,
                                     configPath: String = DictatePaths.config) throws(DictateError) -> String {
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        if resp.status == 200 {
            guard let raw = json?["text"] as? String else { throw .noText }
            let text = collapse(raw)
            if text.isEmpty { throw .noSpeech }
            return text
        }
        let detail = errorDetail(json)
        switch resp.status {
        case 401: throw .wrongPassword(configPath: configPath)
        case 413: throw .tooLarge(detail: detail)
        case 429: throw .rateLimited(retryAfter: resp.header("Retry-After").flatMap { Int($0) })
        case 503 where detail.lowercased().contains("history is being cleared"): throw .historyClearing
        case 503: throw .workerOffline(detail: detail)
        case 404 where task == .translate && ["", "Method Not Allowed", "Not Found", "Not Found."].contains(detail),
             405 where task == .translate && ["", "Method Not Allowed", "Not Found", "Not Found."].contains(detail):
            throw .noTranslateEndpoint
        default: throw .http(code: resp.status, detail: detail)
        }
    }

    /// POST /v1/text/translate (targets other than English). `source` nil = auto.
    public func translateText(_ text: String, target: String, source: String?) async throws(DictateError) -> String {
        try await translate(text, target: target, source: source, style: nil).text
    }

    /// `/v1/text/translate`'s answer: the text, and `skipped` (source == target: the text came back untouched).
    public struct TranslateReply: Equatable, Sendable {
        public var text: String
        public var skipped: Bool
        /// P8.1 item 2: the style the app applied (nil = none, e.g. a resolved `off` / `plain`, or an older app).
        public var resolvedStyle: String? = nil
        /// The app refused an item 2 style (`422 bad_style`, an older app): asked again with `light`.
        public var autoFellBack = false

        public init(text: String, skipped: Bool) {
            self.text = text
            self.skipped = skipped
        }
    }

    /// POST /v1/text/translate. `style` (GS-5) asks the translator to clean up as it translates (one model call).
    /// P8.1 item 2: `style: auto` also sends the take's app; an older app's `422 bad_style` to auto / casual / plain
    /// is retried once with light.
    public func translate(_ text: String, target: String, source: String?,
                          style: CleanupStyle?, dictationID: String? = nil,
                          app: DictationApp? = nil) async throws(DictateError) -> TranslateReply {
        var (resp, json) = try await translateOnce(text, target: target, source: source, style: style,
                                                   dictationID: dictationID, app: app)
        var fellBack = false
        if style?.isItem2 == true, resp.status == 422, (json?["code"] as? String) == "bad_style" {
            (resp, json) = try await translateOnce(text, target: target, source: source, style: .light,
                                                   dictationID: dictationID, app: nil)
            fellBack = true
        }
        var reply = try Self.translateReply(resp, json)
        reply.autoFellBack = fellBack
        return reply
    }

    private func translateOnce(_ text: String, target: String, source: String?, style: CleanupStyle?,
                               dictationID: String?, app: DictationApp?) async throws(DictateError)
        -> (HTTPResponse, [String: Any]?) {
        var payload: [String: Any] = ["text": text, "target": target, "source": source.map { $0 as Any } ?? NSNull()]
        if let style { payload["style"] = style.rawValue }
        let body = (try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])) ?? Data()
        let req = HTTPRequest(method: "POST", url: try url(Self.textTranslatePath),
                              headers: authorised(["Content-Type": "application/json", "Accept": "application/json"]
                                  .merging(Self.dictationHeader(dictationID)) { a, _ in a }
                                  .merging(Self.toneHeaders(style, app: app)) { a, _ in a }),
                              body: body, timeout: Self.requestTimeout)
        let resp: HTTPResponse
        do { resp = try await transport.send(req) } catch {
            throw .translateFailed(detail: "the app didn't answer")
        }
        return (resp, try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any])
    }

    static func translateReply(_ resp: HTTPResponse, _ json: [String: Any]?) throws(DictateError) -> TranslateReply {
        guard resp.status == 200 else {
            let d = Self.errorDetail(json)
            throw .translateFailed(detail: d.isEmpty ? "the app answered HTTP \(resp.status)" : d)
        }
        guard let t = json?["text"] as? String, !Self.collapse(t).isEmpty else {
            throw .translateFailed(detail: "the app returned no text")
        }
        var reply = TranslateReply(text: Self.collapse(t), skipped: (json?["skipped"] as? Bool) ?? false)
        reply.resolvedStyle = (json?["style"] as? String).flatMap(Self.toneWord)
        return reply
    }

    /// GET /api/vocabulary → the `Names and terms: …` prompt; nil when it could not be read (never fails a take).
    public func vocabularyPrompt() async -> String? {
        guard let u = try? url("/api/vocabulary") else { return nil }
        let req = HTTPRequest(method: "GET", url: u, headers: authorised(["Accept": "application/json"]),
                              timeout: Self.vocabularyTimeout)
        guard let resp = try? await transport.send(req), resp.status == 200,
              let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any] else { return nil }
        return Self.vocabularyPrompt(from: json)
    }

    /// The saved terms in the shape the app itself sends, capped by the budget (Linux `fetch_vocabulary_prompt`).
    public static func vocabularyPrompt(from json: [String: Any]) -> String {
        if let on = json["on"], !ShortcutsState.truthy(on) { return "" }      // `not data.get("on", True)`
        var budget = defaultVocabularyBudget
        if let n = json["budget"] as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(),
           n.doubleValue == n.doubleValue.rounded(), n.intValue > 0 {
            budget = n.intValue
        }
        var block = ""
        for case let term as [String: Any] in (json["terms"] as? [Any]) ?? [] {
            if let enabled = term["enabled"], !ShortcutsState.truthy(enabled) { continue }   // null/false/0/"" skip
            let text = collapse(termText(term["term"]))
            if text.isEmpty { continue }
            let sep = block.isEmpty ? "Names and terms: " : ", "
            // Python len() = code points, the server's own measure.
            if block.unicodeScalars.count + sep.unicodeScalars.count + text.unicodeScalars.count > budget { break }
            block += sep + text
        }
        return block
    }

    /// Linux `str(term.get("term") or "")`, limited to what a term can sanely be: a string, or a non-zero
    /// number (spelled as Python does). null, false/true, 0, lists and objects give no term.
    static func termText(_ v: Any?) -> String {
        if let s = v as? String { return s }
        guard let n = v as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID(), n.doubleValue != 0 else { return "" }
        let type = String(cString: n.objCType)
        if ["f", "d"].contains(type) {
            let d = n.doubleValue
            return d == d.rounded() && abs(d) < 1e16 ? String(format: "%.1f", d) : "\(d)"
        }
        return n.stringValue
    }

    /// GET /api/health — Settings' Test (`Connected · model · 96 ms`, wrong password, unreachable).
    public func health(clock: any TakeClock = SystemClock()) async -> HealthReport {
        guard let u = try? url("/api/health") else {
            return HealthReport(reason: .unreachable, milliseconds: 0, message: "Can't reach \(appURL)")
        }
        let req = HTTPRequest(method: "GET", url: u, headers: authorised(["Accept": "application/json"]),
                              timeout: Self.healthTimeout)
        let t0 = clock.now()
        guard let resp = try? await transport.send(req) else {
            return HealthReport(reason: .unreachable, milliseconds: 0, message: "Can't reach \(appURL)")
        }
        let ms = Int(((clock.now() - t0) * 1000).rounded())
        if resp.status == 401 {
            return HealthReport(reason: .password, milliseconds: ms, message: "Wrong password — the app answered 401.")
        }
        guard (200..<300).contains(resp.status) else {
            return HealthReport(reason: .http, milliseconds: ms, message: "The app answered HTTP \(resp.status).")
        }
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        let worker = json?["worker"] as? [String: Any]
        let loaded = (worker?["loaded_model"] as? String).flatMap { $0.isEmpty ? nil : $0 }
            ?? (worker?["model"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        return HealthReport(reason: .ok, model: loaded ?? model, milliseconds: ms, message: "")
    }

    // MARK: helpers

    static func collapse(_ s: String) -> String { s.split(whereSeparator: \.isWhitespace).joined(separator: " ") }

    /// `_error_message`: OpenAI `{"error": {"message"|"code"}}`, `{"error": "…"}` or `{"detail": "…"}`.
    static func errorDetail(_ json: [String: Any]?) -> String {
        guard let json else { return "" }
        if let err = json["error"] as? [String: Any] {
            let m = (err["message"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? (err["code"] as? String) ?? ""
            return ShellConf.trimPython(m)
        }
        if let err = json["error"] as? String { return ShellConf.trimPython(err) }
        if let d = json["detail"] as? String { return ShellConf.trimPython(d) }
        return ""
    }
}

/// The vocabulary prompt, fetched in the background when a take starts and reused when a fetch fails
/// (a stale prompt beats none; Linux sends none). Values older than `maxAge` are refreshed. The cache is keyed
/// by APP_URL + password: a changed app or password drops the old prompt and never reuses its fetch.
public actor VocabularyCache {
    public private(set) var prompt: String? = nil
    public private(set) var fetchedAt: Double? = nil
    public private(set) var fetches = 0
    private var key: String? = nil
    private var inFlight: (id: Int, key: String, task: Task<String?, Never>)? = nil
    private var nextID = 0
    public let maxAge: Double
    private let clock: any TakeClock

    public init(maxAge: Double = 30, clock: any TakeClock = SystemClock()) {
        self.maxAge = maxAge
        self.clock = clock
    }

    static func key(_ client: AppClient) -> String { client.appURL + "\u{0}" + client.password }

    /// Start a refresh unless one is running for the same app or the cached value is fresh.
    public func prefetch(_ client: AppClient) {
        let k = Self.key(client)
        if k != key {
            key = k
            prompt = nil
            fetchedAt = nil
        }
        if let f = inFlight, f.key == k { return }
        if let at = fetchedAt, clock.now() - at < maxAge { return }
        fetches += 1
        nextID += 1
        inFlight = (nextID, k, Task { await client.vocabularyPrompt() })
    }

    /// The prompt to send now: waits for a running refresh (bounded by its own 10 s timeout).
    public func current(_ client: AppClient) async -> String {
        prefetch(client)
        guard let f = inFlight else { return prompt ?? "" }
        let fresh = await f.task.value
        if inFlight?.id == f.id { inFlight = nil }        // a newer fetch may have started meanwhile
        if let fresh, key == f.key {
            prompt = fresh
            fetchedAt = clock.now()
        }
        return key == f.key ? (prompt ?? "") : ""
    }

    /// Force the next take to fetch again (e.g. after Settings changes the vocabulary or the app).
    public func invalidate() { fetchedAt = nil }
}
