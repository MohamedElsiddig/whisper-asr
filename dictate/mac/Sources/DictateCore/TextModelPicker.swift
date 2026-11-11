// Whisper Dictate (macOS) — #61a: choose the app's text model from Settings → Clean up.
//
// Reads `GET /api/textmodel` (the saved choice + the Built-in rows; no model call) and, only when the menu opens or
// the page shows the saved local source, `GET /api/textmodel/models?source=lmstudio|ollama` (the app's 60 s cached
// detection; `refresh=1` = Refresh List). Writes through `PUT /api/textmodel` exactly like the console card:
// LM Studio / Ollama `{source, model}`, Built-in `{source: "builtin", builtin_model: <key>}`. Never the cloud
// (D3: dictation never uses a cloud text model), never a provider id.
import Foundation

/// One Built-in row of `GET /api/textmodel` → `builtin.models`.
public struct BuiltinTextModel: Equatable, Sendable {
    public var key: String
    public var label: String
    public var installed: Bool
    public var sizeBytes: Int?
    /// The worker's own verdict on this machine (nil = a worker from before it existed).
    public var allowed: Bool?

    public init(key: String, label: String, installed: Bool, sizeBytes: Int? = nil, allowed: Bool? = nil) {
        self.key = key
        self.label = label
        self.installed = installed
        self.sizeBytes = sizeBytes
        self.allowed = allowed
    }

    /// Pickable from dictation: downloaded and not refused by the worker.
    public var pickable: Bool { installed && allowed != false }
}

/// `GET /api/textmodel` (also the answer of `PUT /api/textmodel`), reduced to what the pop-up needs.
public struct TextModelInfo: Equatable, Sendable {
    public var source: String
    /// The shared model id (LM Studio / Ollama / Cloud); the Built-in's choice is `builtinKey`.
    public var model: String
    public var ready: Bool
    public var reason: String
    public var baseURL: String?
    public var builtinAvailable: Bool
    public var builtinModels: [BuiltinTextModel]
    public var builtinKey: String?
    /// The Built-in key the worker has in memory now (nil = none / unknown).
    public var builtinLoaded: String?
    public var cloudAvailable: Bool
    /// The header / pill status, exactly as `TextModelStatus.from(json:)` reads the same answer.
    public var status: TextModelStatus

    public init(source: String = "lmstudio", model: String = "", ready: Bool = false, reason: String = "",
                baseURL: String? = nil, builtinAvailable: Bool = false, builtinModels: [BuiltinTextModel] = [],
                builtinKey: String? = nil, builtinLoaded: String? = nil, cloudAvailable: Bool = false,
                status: TextModelStatus? = nil) {
        self.source = source
        self.model = model
        self.ready = ready
        self.reason = reason
        self.baseURL = baseURL
        self.builtinAvailable = builtinAvailable
        self.builtinModels = builtinModels
        self.builtinKey = builtinKey
        self.builtinLoaded = builtinLoaded
        self.cloudAvailable = cloudAvailable
        self.status = status ?? Self.derivedStatus(source: source, model: model, ready: ready, reason: reason,
                                                   builtinKey: builtinKey)
    }

    static func derivedStatus(source: String, model: String, ready: Bool, reason: String, builtinKey: String?) -> TextModelStatus {
        var json: [String: Any] = ["source": source, "model": model, "ready": ready, "reason": reason]
        if let builtinKey { json["builtin"] = ["model": builtinKey] }
        return TextModelStatus.from(json: json)
    }

    public static func from(json: [String: Any]) -> TextModelInfo {
        let b = json["builtin"] as? [String: Any] ?? [:]
        let rows: [BuiltinTextModel] = (b["models"] as? [Any] ?? []).compactMap { raw in
            guard let r = raw as? [String: Any], let key = (r["key"] as? String) ?? (r["id"] as? String), !key.isEmpty
            else { return nil }
            let label = (r["label"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? key
            return BuiltinTextModel(key: key, label: label, installed: (r["installed"] as? Bool) ?? false,
                                    sizeBytes: positiveInt(r["size_bytes"]), allowed: r["allowed"] as? Bool)
        }
        let sources = json["sources"] as? [Any] ?? []
        let cloud = sources.compactMap { $0 as? [String: Any] }.first { ($0["id"] as? String) == "cloud" }
        return TextModelInfo(source: json["source"] as? String ?? "lmstudio",
                             model: ((json["model"] as? String) ?? "").trimmingCharacters(in: .whitespaces),
                             ready: (json["ready"] as? Bool) ?? false,
                             reason: (json["reason"] as? String) ?? "",
                             baseURL: json["base_url"] as? String,
                             builtinAvailable: (b["available"] as? Bool) ?? false,
                             builtinModels: rows,
                             builtinKey: b["model"] as? String,
                             builtinLoaded: b["loaded"] as? String,
                             cloudAvailable: (cloud?["available"] as? Bool) ?? false,
                             status: TextModelStatus.from(json: json))
    }

    /// The Built-in row's label for a key (the key itself when the worker does not list it).
    public func builtinLabel(_ key: String?) -> String? {
        guard let key else { return nil }
        return builtinModels.first { $0.key == key }?.label ?? key
    }

    /// The saved model as the owner reads it: the Built-in's label, else the model id (empty = none).
    public var displayName: String {
        source == "builtin" ? (builtinLabel(builtinKey) ?? "") : model
    }

    /// Is `choice` what is saved now?
    public func isCurrent(_ choice: TextModelChoice) -> Bool {
        switch choice {
        case let .local(s, m): return source == s && model == m
        case let .builtin(k): return source == "builtin" && builtinKey == k
        }
    }
}

/// One model in a `GET /api/textmodel/models` answer.
public struct TextModelListed: Equatable, Sendable {
    public var id: String
    public var contextTokens: Int?
    public var loaded: Bool?
    public var sizeBytes: Int?
    /// #61c `context_source: "max"`: `contextTokens` is the model's maximum, not a loaded instance's own context.
    public var contextIsMax: Bool

    public init(id: String, contextTokens: Int? = nil, loaded: Bool? = nil, sizeBytes: Int? = nil, contextIsMax: Bool = false) {
        self.id = id
        self.contextTokens = contextTokens
        self.loaded = loaded
        self.sizeBytes = sizeBytes
        self.contextIsMax = contextIsMax
    }
}

/// `GET /api/textmodel/models?source=lmstudio|ollama`: is the server up, which models, which is loaded.
public struct TextModelProbe: Equatable, Sendable {
    public var source: String
    public var running: Bool
    public var models: [TextModelListed]
    public var detail: String?
    public var baseURL: String?
    /// #54 residency: is the saved model loaded in LM Studio (nil = unknown) — and which model that is about.
    public var residencyLoaded: Bool?
    public var residencyModel: String?
    /// #56n4: "required" / "refused" when LM Studio wants its token.
    public var auth: String?

    public init(source: String, running: Bool, models: [TextModelListed] = [], detail: String? = nil,
                baseURL: String? = nil, residencyLoaded: Bool? = nil, residencyModel: String? = nil, auth: String? = nil) {
        self.source = source
        self.running = running
        self.models = models
        self.detail = detail
        self.baseURL = baseURL
        self.residencyLoaded = residencyLoaded
        self.residencyModel = residencyModel
        self.auth = auth
    }

    public static func from(json: [String: Any]) -> TextModelProbe? {
        guard let source = json["source"] as? String else { return nil }
        let models: [TextModelListed] = (json["models"] as? [Any] ?? []).compactMap { raw in
            guard let m = raw as? [String: Any], let id = m["id"] as? String, !id.isEmpty else { return nil }
            return TextModelListed(id: id, contextTokens: positiveInt(m["context_tokens"]), loaded: m["loaded"] as? Bool,
                                   sizeBytes: positiveInt(m["size_bytes"]),
                                   contextIsMax: (m["context_source"] as? String) == "max")
        }
        let res = json["residency"] as? [String: Any]
        return TextModelProbe(source: source, running: (json["running"] as? Bool) ?? false, models: models,
                              detail: (json["detail"] as? String).flatMap { $0.isEmpty ? nil : $0 },
                              baseURL: json["base_url"] as? String,
                              residencyLoaded: res?["loaded"] as? Bool, residencyModel: res?["model"] as? String,
                              auth: (json["auth"] as? String) ?? (res?["auth"] as? String))
    }

    /// Is `id` loaded? The list's own flag first, then the residency answer about the saved model.
    public func isLoaded(_ id: String) -> Bool? {
        if let l = models.first(where: { $0.id == id })?.loaded { return l }
        if residencyModel == id { return residencyLoaded }
        return nil
    }
}

/// What a pick writes (`PUT /api/textmodel`). Cloud is not a case: it is never picked from dictation.
public enum TextModelChoice: Equatable, Sendable, Hashable {
    case local(source: String, model: String)
    case builtin(key: String)

    /// The JSON body (sorted keys; exposed for tests and the shared vectors).
    public var body: Data {
        let payload: [String: String]
        switch self {
        case let .local(s, m): payload = ["source": s, "model": m]
        case let .builtin(k): payload = ["source": "builtin", "builtin_model": k]
        }
        return (try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])) ?? Data()
    }
}

/// `GET /api/textmodel`, read.
public enum TextModelRead: Equatable, Sendable {
    case info(TextModelInfo)
    /// Could not be read (same words as `TextModelStatus.unknown`).
    case unknown(String)

    public var status: TextModelStatus {
        switch self {
        case let .info(i): return i.status
        case let .unknown(why): return .unknown(why)
        }
    }
}

/// `GET /api/textmodel/models`, read.
public enum TextModelListAnswer: Equatable, Sendable {
    case probe(TextModelProbe)
    case failed(String)
}

/// What `PUT /api/textmodel` came to.
public enum TextModelPutAnswer: Equatable, Sendable {
    case saved(TextModelInfo)
    case wrongPassword
    /// 409: the worker is busy with a job (a Built-in switch while a job runs).
    case busy
    /// Any other refusal: the app's own sentence.
    case refused(String)
    /// No answer at all (offline, timed out, not JSON).
    case noAnswer
}

/// Sizes and context lengths as the menu prints them (`15.6 GB`, `850 MB`, `128K`).
public enum TextModelFormat {
    public static func size(_ bytes: Int?) -> String? {
        guard let bytes, bytes > 0 else { return nil }
        // QA-1: round first, then pick the unit (999.6 MB → `1.0 GB`, never `1000 MB`)
        let mb = max(1, Int((Double(bytes) / 1_000_000).rounded()))
        if mb >= 1000 { return String(format: "%.1f GB", Double(bytes) / 1_000_000_000) }
        return "\(mb) MB"
    }

    public static func context(_ tokens: Int?) -> String? {
        guard let tokens, tokens > 0 else { return nil }
        if tokens < 1024 { return "\(tokens)" }
        let k = Double(tokens) / 1024
        return k == k.rounded() ? "\(Int(k))K" : String(format: "%.1fK", k)
    }

    /// `http://host.docker.internal:1234/v1` → `localhost:1234` (the host the owner knows from LM Studio).
    public static func hostPort(_ url: String?, fallback: String) -> String {
        guard let url, let u = URL(string: url), let host = u.host else { return fallback }
        let h = host == "host.docker.internal" || host == "127.0.0.1" ? "localhost" : host
        return u.port.map { "\(h):\($0)" } ?? h
    }
}

private func positiveInt(_ v: Any?) -> Int? {
    guard let n = v as? NSNumber, CFGetTypeID(n) != CFBooleanGetTypeID() else { return nil }
    let i = n.intValue
    return i > 0 && Double(i) == n.doubleValue ? i : nil
}

extension AppClient {
    public static let textModelListPath = "/api/textmodel/models"
    /// Detection waits for LM Studio (4 s) plus its residency read; a little more than both.
    public static let textModelListTimeout: TimeInterval = 15

    /// GET /api/textmodel, whole (never calls a model).
    public func textModelInfo() async -> TextModelRead {
        switch await dictateState() {
        case let .state(s, _):
            // An app with the route but no text model section: the status is simply not known.
            return s.textModel.map { .info($0) } ?? .unknown("the app didn't say")
        case .notSupported, .invalid:
            return await legacyTextModelInfo()
        case .unauthorised: return .unknown("wrong password")
        case .rateLimited: return .unknown("the app answered HTTP 429")
        case let .http(code, _): return .unknown("the app answered HTTP \(code)")
        case .failed: return .unknown("the app didn't answer")
        }
    }

    func legacyTextModelInfo() async -> TextModelRead {
        guard let u = try? url(Self.textModelPath) else { return .unknown("APP_URL is not a valid address") }
        let req = HTTPRequest(method: "GET", url: u, headers: authorised(["Accept": "application/json"]),
                              timeout: Self.healthTimeout)
        guard let resp = try? await transport.send(req) else { return .unknown("the app didn't answer") }
        if resp.status == 401 { return .unknown("wrong password") }
        guard resp.status == 200, let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any] else {
            return .unknown("the app answered HTTP \(resp.status)")
        }
        return .info(TextModelInfo.from(json: json))
    }

    /// GET /api/textmodel/models?source=… (`refresh` = Refresh List: skip the app's 60 s cache).
    public func textModelList(source: String, refresh: Bool = false) async -> TextModelListAnswer {
        let q = "?source=\(source)" + (refresh ? "&refresh=1" : "")
        guard let u = try? url(Self.textModelListPath + q) else { return .failed("APP_URL is not a valid address") }
        let req = HTTPRequest(method: "GET", url: u, headers: authorised(["Accept": "application/json"]),
                              timeout: Self.textModelListTimeout)
        guard let resp = try? await transport.send(req) else { return .failed("the app didn't answer") }
        if resp.status == 401 { return .failed("wrong password") }
        guard resp.status == 200, let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any],
              let p = TextModelProbe.from(json: json) else {
            return .failed("the app answered HTTP \(resp.status)")
        }
        return .probe(p)
    }

    /// PUT /api/textmodel with one pick (the console card's own payloads).
    public func setTextModel(_ choice: TextModelChoice) async -> TextModelPutAnswer {
        guard let u = try? url(Self.textModelPath) else { return .noAnswer }
        let req = HTTPRequest(method: "PUT", url: u,
                              headers: authorised(["Content-Type": "application/json", "Accept": "application/json"]),
                              body: choice.body, timeout: Self.healthTimeout)
        guard let resp = try? await transport.send(req) else { return .noAnswer }
        return Self.classifyTextModelPut(resp)
    }

    public static func classifyTextModelPut(_ resp: HTTPResponse) -> TextModelPutAnswer {
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        switch resp.status {
        case 200:
            guard let json, json["source"] is String else { return .noAnswer }
            return .saved(TextModelInfo.from(json: json))
        case 401: return .wrongPassword
        case 409:
            // S1: the worker's "busy" refusal gets the spec's sentence; any other 409 keeps the app's own words
            let d = errorDetail(json)
            return d.isEmpty || d.lowercased().contains("busy") ? .busy : .refused(d)
        default:
            let d = errorDetail(json)
            return .refused(d.isEmpty ? "the app answered HTTP \(resp.status)" : d)
        }
    }
}
