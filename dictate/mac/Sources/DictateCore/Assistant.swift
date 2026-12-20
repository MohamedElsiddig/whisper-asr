// Whisper Dictate (macOS) — P8.1 item 4, the assistant key (docs/plans/P8.1-PLAN.md "Item 4", API-CONTRACT "P8.1 — Assistant
// key", design #75 approved 10 Nov): press ⌃⌥A, ask about your recordings. The command is transcribed with
// `X-Dictation-Mode: assistant`, sent to `POST /v1/assistant`, a `202 running` task is polled every second, confirm /
// choose cards are answered with single-use tokens, and the answer is SHOWN (Copy / Open / Read aloud) — never pasted.
// The server builds every path and sentence; the client opens only `/#/…` console paths under APP_URL. Nothing here
// logs, stores or returns the command or the answer text (lengths, intent, status and codes only).
import Foundation

public enum AssistantRules {
    public static let path = "/v1/assistant"
    public static let confirmPath = "/v1/assistant/confirm"
    public static let speechPath = "/v1/audio/speech"
    public static let settingsPath = "/api/dictation/assistant"
    /// The server's cap on the command (code points); a longer one is cut at a word boundary (as the edit instruction).
    public static let maxCommandChars = 500
    /// `wait_sec`: how long the server holds a request before answering `202 running`.
    public static let waitSec = 20.0
    /// `timeout_sec`: the server's budget for one task.
    public static let timeoutSec = 120.0
    /// The client gives up `timeout_sec + 5 s` after the task started (a late answer is ignored).
    public static let clientSlack = 5.0
    /// Poll cadence while a task is `running`.
    public static let pollInterval = 1.0
    /// The answer card hides this long after the last hover (#75-4 A); errors and refusals 8 s.
    public static let answerDwell = 30.0
    public static let noticeDwell = 8.0
    /// A confirm / choose token lives 120 s.
    public static let tokenSeconds = 120.0
    /// The answer shows at most this many lines before it scrolls (#75-4 A).
    public static let answerLines = 8
    /// The card's width (pt).
    public static let cardWidth = 360.0

    /// The command as sent: whitespace collapsed, cut at a word boundary to the server's 500 characters.
    public static func command(_ heard: String) -> String {
        let flat = heard.split(whereSeparator: { $0.isWhitespace || $0.isNewline }).joined(separator: " ")
        return EditRules.shortenInstruction(flat)
    }

    /// Opens only what the server built: a console path `/#/…` (no scheme, host, `..`, backslash, whitespace or
    /// control character), prefixed with APP_URL. nil = refused (never opened).
    public static func openURL(appURL: String, path: String) -> URL? {
        guard path.hasPrefix("/#/"), path.count <= 512, !path.contains(".."), !path.contains("\\"), !path.contains("//", after: 1),
              path.unicodeScalars.allSatisfy({ !$0.properties.isWhitespace && $0.properties.generalCategory != .control }),
              let base = URL(string: appURL), base.scheme == "http" || base.scheme == "https", base.host != nil else { return nil }
        var root = appURL
        while root.hasSuffix("/") { root.removeLast() }
        guard let u = URL(string: root + path), u.host == base.host, u.scheme == base.scheme, u.port == base.port else { return nil }
        return u
    }

    /// `2:00` (minutes:seconds) for "expires in 2:00".
    public static func clock(_ seconds: Double) -> String {
        let s = max(0, Int(seconds.rounded(.up)))
        return String(format: "%d:%02d", s / 60, s % 60)
    }
}

private extension String {
    /// `//` anywhere at or after `offset` (a `/#//evil.example` path must not become a scheme-relative URL).
    func contains(_ s: String, after offset: Int) -> Bool {
        guard count > offset else { return false }
        return String(dropFirst(offset)).contains(s)
    }
}

/// `POST /v1/assistant`'s answer (also the poll's, the confirm's and the cancel's): the contract's `AssistantReply`.
public struct AssistantReply: Equatable, Sendable {
    public enum Status: String, Sendable { case done, running, confirm, choose, refused, failed, cancelled }

    public struct Answer: Equatable, Sendable {
        public var text: String
        public var lang: String?
        public var truncated: Bool
        public init(text: String, lang: String? = nil, truncated: Bool = false) {
            self.text = text
            self.lang = lang
            self.truncated = truncated
        }
    }

    public struct Source: Equatable, Sendable {
        public var title: String
        /// Seconds into the recording (nil = the whole recording).
        public var t: Double?
        public var path: String
        public init(title: String, t: Double? = nil, path: String) {
            self.title = title
            self.t = t
            self.path = path
        }
    }

    /// `actions[]`. Unknown kinds are dropped (render as nothing).
    public enum Action: Equatable, Sendable {
        case copy(label: String, text: String)
        case open(label: String, path: String)
        case speak(label: String)
    }

    public struct Progress: Equatable, Sendable {
        public var step: String
        public var done: Int
        public var total: Int
        public init(step: String, done: Int, total: Int) {
            self.step = step
            self.done = done
            self.total = total
        }
    }

    public struct Confirm: Equatable, Sendable {
        public var token: String
        public var prompt: String
        public var expiresSec: Double
        public init(token: String, prompt: String, expiresSec: Double = AssistantRules.tokenSeconds) {
            self.token = token
            self.prompt = prompt
            self.expiresSec = expiresSec
        }
    }

    public struct Choice: Equatable, Sendable {
        public var token: String
        public var label: String
        public init(token: String, label: String) {
            self.token = token
            self.label = label
        }
    }

    public struct Speech: Equatable, Sendable {
        public var available: Bool
        public var model: String?
        public var voice: String?
        /// `no_voice | companion_offline | off` (nil when available).
        public var reason: String?
        public init(available: Bool = false, model: String? = nil, voice: String? = nil, reason: String? = "no_voice") {
            self.available = available
            self.model = model
            self.voice = voice
            self.reason = reason
        }
    }

    public var id: String
    public var status: Status
    public var intent: String?
    public var source: String?
    public var understood: String?
    public var answer: Answer?
    public var sources: [Source] = []
    public var actions: [Action] = []
    public var progress: Progress?
    public var confirm: Confirm?
    public var choices: [Choice] = []
    public var speech = Speech()
    /// The client should read the answer aloud (the request's `speak` or the setting, and a voice exists).
    public var speak = false
    public var errorCode: String?
    public var errorDetail: String?
    public var model: String?
    public var engine: String?
    public var cloud = false
    public var provider: String?
    public var sec: Double?
    /// P9: a `done` `note_add` reply's `note` (Undo / Open Note on the card).
    public var note: NoteAppend?

    public init(id: String, status: Status) {
        self.id = id
        self.status = status
    }

    /// The text Copy copies: the copy action's text, else the answer.
    public var copyText: String? {
        for a in actions { if case let .copy(_, t) = a, !t.isEmpty { return t } }
        if let t = answer?.text, !t.isEmpty, status == .done { return t }
        return nil
    }

    /// The first `open` action (the card's Open button).
    public var openAction: (label: String, path: String)? {
        for a in actions { if case let .open(l, p) = a { return (l, p) } }
        return nil
    }

    public var hasSpeak: Bool { actions.contains { if case .speak = $0 { return true }; return false } }

    /// The answer reads right to left (`lang: ar`, or Arabic / Hebrew first).
    public var rtl: Bool {
        if answer?.lang == "ar" { return true }
        return PreviewRules.direction(answer?.text ?? understood ?? "") == .rtl
    }

    /// Parse a reply object (nil = not an `AssistantReply`: no id or an unknown status).
    public static func parse(_ o: [String: Any]) -> AssistantReply? {
        guard let id = o["id"] as? String, !id.isEmpty, let st = (o["status"] as? String).flatMap(Status.init(rawValue:)) else {
            return nil
        }
        func str(_ v: Any?) -> String? { (v as? String).flatMap { $0.isEmpty ? nil : $0 } }
        func num(_ v: Any?) -> Double? {
            guard let n = v as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }
            return n.doubleValue
        }
        var r = AssistantReply(id: id, status: st)
        r.intent = str(o["intent"])
        r.source = str(o["source"])
        r.understood = str(o["understood"])
        if let a = o["answer"] as? [String: Any], let t = a["text"] as? String {
            r.answer = Answer(text: t, lang: str(a["lang"]), truncated: (a["truncated"] as? Bool) ?? false)
        }
        for case let s as [String: Any] in (o["sources"] as? [Any]) ?? [] {
            guard let p = str(s["path"]) else { continue }
            r.sources.append(Source(title: str(s["title"]) ?? "Recording", t: num(s["t"]), path: p))
        }
        for case let a as [String: Any] in (o["actions"] as? [Any]) ?? [] {
            let label = str(a["label"])
            switch a["kind"] as? String {
            case "copy": if let t = a["text"] as? String { r.actions.append(.copy(label: label ?? "Copy", text: t)) }
            case "open": if let p = str(a["path"]) { r.actions.append(.open(label: label ?? "Open", path: p)) }
            case "speak": r.actions.append(.speak(label: label ?? "Read aloud"))
            default: break
            }
        }
        if let p = o["progress"] as? [String: Any] {
            r.progress = Progress(step: str(p["step"]) ?? "", done: Int(num(p["done"]) ?? 0), total: Int(num(p["total"]) ?? 0))
        }
        if let c = o["confirm"] as? [String: Any], let tok = str(c["token"]) {
            r.confirm = Confirm(token: tok, prompt: str(c["prompt"]) ?? "", expiresSec: num(c["expires_sec"]) ?? AssistantRules.tokenSeconds)
        }
        for case let c as [String: Any] in (o["choices"] as? [Any]) ?? [] {
            if let tok = str(c["token"]) { r.choices.append(Choice(token: tok, label: str(c["label"]) ?? "Recording")) }
        }
        r.choices = Array(r.choices.prefix(3))
        if let s = o["speech"] as? [String: Any] {
            r.speech = Speech(available: (s["available"] as? Bool) ?? false, model: str(s["model"]), voice: str(s["voice"]),
                              reason: str(s["reason"]))
        }
        r.speak = (o["speak"] as? Bool) ?? false
        if let e = o["error"] as? [String: Any] {
            r.errorCode = str(e["code"])
            r.errorDetail = str(e["detail"])
        }
        r.model = str(o["model"])
        r.engine = str(o["engine"])
        r.cloud = (o["cloud"] as? Bool) ?? false || r.engine == "cloud"
        r.provider = str(o["provider"])
        r.sec = num(o["sec"])
        r.note = (o["note"] as? [String: Any]).flatMap(AppClient.noteAppend)
        return r
    }
}

/// What one assistant call came to.
public enum AssistantResult: Equatable, Sendable {
    /// A reply (`200` or `202 running`).
    case reply(AssistantReply)
    /// Refused before a task (`{error, code, detail}`: `no_text_model`, `assistant_off`, `busy`, `expired`, `used`,
    /// `unknown_token`, `not_found`, …), or no answer at all (`code` `unreachable` / `timeout`, `answered` false).
    case failed(code: String, detail: String, answered: Bool)

    public var reply: AssistantReply? { if case let .reply(r) = self { return r }; return nil }
}

/// The client's report of what the user did with an answer (`report.assistant.outcome`).
public enum AssistantOutcome: String, Sendable {
    case copied, opened, spoken, confirmed, declined, dismissed
    case clientTimeout = "client-timeout"
}

extension AppClient {
    /// `{text, language?, speak, wait_sec, timeout_sec}` (exposed for tests). Unknown fields are a 422 on the server.
    public static func assistantBody(_ text: String, speak: Bool, language: String?, waitSec: Double,
                                     timeoutSec: Double) -> Data {
        var o: [String: Any] = ["text": text, "speak": speak, "wait_sec": waitSec, "timeout_sec": timeoutSec]
        if let language, ["auto", "en", "ar"].contains(language) { o["language"] = language }
        return (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data()
    }

    /// `X-Dictation-Id` (the take, on every call) + the take's app labels.
    func assistantHeaders(_ dictationID: String?, app: DictationApp?) -> [String: String] {
        authorised(["Content-Type": "application/json", "Accept": "application/json"]
            .merging(Self.dictationHeader(dictationID)) { a, _ in a }
            .merging(DictationTag.appHeaders(app)) { a, _ in a })
    }

    /// The request (exposed for tests).
    public func assistantRequest(_ text: String, speak: Bool = false, language: String? = nil,
                                 waitSec: Double = AssistantRules.waitSec, timeoutSec: Double = AssistantRules.timeoutSec,
                                 dictationID: String?, app: DictationApp?) throws(DictateError) -> HTTPRequest {
        HTTPRequest(method: "POST", url: try url(AssistantRules.path), headers: assistantHeaders(dictationID, app: app),
                    body: Self.assistantBody(text, speak: speak, language: language, waitSec: waitSec, timeoutSec: timeoutSec),
                    timeout: waitSec + 10)
    }

    /// POST /v1/assistant. Never throws.
    public func assistant(_ text: String, speak: Bool = false, language: String? = nil,
                          waitSec: Double = AssistantRules.waitSec, timeoutSec: Double = AssistantRules.timeoutSec,
                          dictationID: String?, app: DictationApp? = nil) async -> AssistantResult {
        guard let req = try? assistantRequest(text, speak: speak, language: language, waitSec: waitSec,
                                              timeoutSec: timeoutSec, dictationID: dictationID, app: app) else {
            return .failed(code: "bad_url", detail: "APP_URL is not a valid address", answered: false)
        }
        return await sendAssistant(req)
    }

    /// GET /v1/assistant/{id} (the poll of a `running` task).
    public func assistantTask(_ id: String, dictationID: String?) async -> AssistantResult {
        guard let safe = Self.taskID(id), let u = try? url("\(AssistantRules.path)/\(safe)") else {
            return .failed(code: "not_found", detail: "bad task id", answered: false)
        }
        var h = assistantHeaders(dictationID, app: nil)
        h["Content-Type"] = nil
        return await sendAssistant(HTTPRequest(method: "GET", url: u, headers: h, timeout: 10))
    }

    /// POST /v1/assistant/{id}/cancel.
    public func assistantCancel(_ id: String, dictationID: String?) async -> AssistantResult {
        guard let safe = Self.taskID(id), let u = try? url("\(AssistantRules.path)/\(safe)/cancel") else {
            return .failed(code: "not_found", detail: "bad task id", answered: false)
        }
        return await sendAssistant(HTTPRequest(method: "POST", url: u, headers: assistantHeaders(dictationID, app: nil),
                                               body: Data("{}".utf8), timeout: 10))
    }

    /// The confirm request (exposed for tests): `{token, accept, wait_sec}`.
    public func assistantConfirmRequest(token: String, accept: Bool, waitSec: Double = AssistantRules.waitSec,
                                        dictationID: String?) throws(DictateError) -> HTTPRequest {
        let body = (try? JSONSerialization.data(withJSONObject: ["token": token, "accept": accept, "wait_sec": waitSec],
                                                options: [.sortedKeys])) ?? Data()
        return HTTPRequest(method: "POST", url: try url(AssistantRules.confirmPath),
                           headers: assistantHeaders(dictationID, app: nil), body: body, timeout: waitSec + 10)
    }

    /// POST /v1/assistant/confirm {token, accept} — Go / Cancel on a confirm card, or a picked choice.
    public func assistantConfirm(token: String, accept: Bool, waitSec: Double = AssistantRules.waitSec,
                                 dictationID: String?) async -> AssistantResult {
        guard let req = try? assistantConfirmRequest(token: token, accept: accept, waitSec: waitSec, dictationID: dictationID) else {
            return .failed(code: "bad_url", detail: "APP_URL is not a valid address", answered: false)
        }
        return await sendAssistant(req)
    }

    /// A task id as a path segment (the server's ids are url-safe; anything else is refused, never escaped into a path).
    static func taskID(_ id: String) -> String? {
        DictationID.isValid(id) || (1...128).contains(id.utf8.count) && id.unicodeScalars.allSatisfy { DictationID.allowed($0) }
            ? id : nil
    }

    private func sendAssistant(_ req: HTTPRequest) async -> AssistantResult {
        do { return Self.classifyAssistant(try await transport.send(req)) } catch {
            return .failed(code: error.description == "timed out" ? "timeout" : "unreachable",
                           detail: error.description, answered: false)
        }
    }

    /// The answer, classified (API-CONTRACT "P8.1 — Assistant key").
    public static func classifyAssistant(_ resp: HTTPResponse) -> AssistantResult {
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        if resp.status == 200 || resp.status == 202, let json, let r = AssistantReply.parse(json) { return .reply(r) }
        var code = (json?["code"] as? String) ?? ""
        if code.isEmpty, let e = json?["error"] as? [String: Any] { code = (e["code"] as? String) ?? "" }
        let detail = errorDetail(json).split(whereSeparator: \.isWhitespace).joined(separator: " ")
        switch resp.status {
        case 200, 202: return .failed(code: "bad_reply", detail: "the app's answer was not a reply", answered: true)
        case 401: return .failed(code: "unauthorized", detail: "the app rejected the password", answered: true)
        case 404 where code.isEmpty, 405 where code.isEmpty:
            return .failed(code: "no_assistant_endpoint", detail: "this app build has no assistant yet", answered: true)
        default:
            return .failed(code: code.isEmpty ? "http_\(resp.status)" : code,
                           detail: detail.isEmpty ? "the app answered HTTP \(resp.status)" : detail, answered: true)
        }
    }

    /// GET /api/dictation/assistant → `settings.enabled` (nil = unknown: no answer, an older app, a refusal).
    public func assistantEnabled() async -> Bool? {
        let a = await dictateState()
        if let s = a.state { return s.assistantEnabled }
        guard a.fallsBack else { return nil }
        return await legacyAssistantEnabled()
    }

    func legacyAssistantEnabled() async -> Bool? {
        guard let u = try? url(AssistantRules.settingsPath) else { return nil }
        let req = HTTPRequest(method: "GET", url: u, headers: authorised(["Accept": "application/json"]), timeout: Self.healthTimeout)
        guard let resp = try? await transport.send(req), resp.status == 200,
              let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any],
              let s = json["settings"] as? [String: Any], let on = s["enabled"] as? Bool else { return nil }
        return on
    }

    /// The speech request (exposed for tests): `{model, input, voice?, response_format: wav}`.
    public func speechRequest(_ text: String, model: String, voice: String?) throws(DictateError) -> HTTPRequest {
        var o: [String: Any] = ["model": model, "input": text, "response_format": "wav"]
        if let voice { o["voice"] = voice }
        let body = (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data()
        return HTTPRequest(method: "POST", url: try url(AssistantRules.speechPath),
                           headers: authorised(["Content-Type": "application/json", "Accept": "audio/wav"]),
                           body: body, timeout: Self.requestTimeout)
    }

    /// POST /v1/audio/speech → WAV bytes (Read aloud). nil detail on success.
    public func speech(_ text: String, model: String, voice: String?) async -> Result<Data, DictateError> {
        let req: HTTPRequest
        do { req = try speechRequest(text, model: model, voice: voice) } catch { return .failure(error) }
        let resp: HTTPResponse
        do { resp = try await transport.send(req) } catch {
            return .failure(failure(error))
        }
        guard resp.status == 200, resp.body.count > 44 else {
            let d = Self.errorDetail(try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any])
            return .failure(.http(code: resp.status, detail: d))
        }
        return .success(resp.body)
    }
}

/// Plays a spoken answer (DictateDevices: AVAudioPlayer; tests use a fake).
@MainActor public protocol AnswerPlayer: AnyObject {
    /// Start playing; returns the length in seconds. `onEnd` runs once when it finished by itself (not after `stop`).
    func play(_ wav: Data, onEnd: @escaping @MainActor () -> Void) throws(DictateError) -> Double
    func stop()
    /// Seconds played so far.
    var position: Double { get }
}
