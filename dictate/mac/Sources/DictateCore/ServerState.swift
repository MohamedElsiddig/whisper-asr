// Whisper Dictate (macOS) — `GET /v1/dictate/state` (P8.1 item 6, plan §2.5 / contract §3): ONE read that replaces the
// six `/api` reads a `wak_` key can never open. Health, the vocabulary, the text model, the GPU policy, the assistant,
// preview and history switches, and `auth.can_change_settings` (false for a key: Clean up is read-only). An older app
// answers 404/405: the client then falls back to today's `/api` reads.
import Foundation

public struct ServerState: Equatable, Sendable {
    public enum Via: String, Sendable { case key, password, open, loopback, unknown }

    public var appName = "Whisper ASR"
    public var appVersion = ""
    public var via = Via.unknown
    /// `auth.key`: the key this request used (never its secret).
    public var keyName: String? = nil
    public var keyPrefix: String? = nil
    public var keyID: String? = nil
    /// `auth.can_change_settings`: true for the password, loopback or an open server; false for a key.
    public var canChangeSettings = true
    public var workerOnline = false
    public var workerModel: String? = nil
    public var loadedModel: String? = nil
    public var vocabularyOn = true
    public var vocabularyTerms = 0
    /// The `Names and terms: …` prompt (`AppClient.vocabularyPrompt(from:)` on the same `{on, budget, terms}` body).
    public var vocabularyPrompt = ""
    public var textModel: TextModelInfo? = nil
    public var gpuPolicy: GpuPolicy? = nil
    public var assistantEnabled: Bool? = nil
    public var previewEnabled: Bool? = nil
    public var historyEnabled: Bool? = nil
    /// `jobs.default_worker`: the worker's name when new jobs go to a cloud worker (the call pill says so); nil = local or unknown.
    public var jobsCloudName: String? = nil

    public init() {}

    /// The worker model to show: what it has loaded, else what it is set to.
    public var shownModel: String? { loadedModel ?? workerModel }

    /// nil for a body that is not a JSON object.
    public static func parse(_ body: Data) -> ServerState? {
        guard let json = try? JSONSerialization.jsonObject(with: body) as? [String: Any],
              json["app"] is [String: Any] || json["auth"] is [String: Any] else { return nil }      // anything else is not our route
        var s = ServerState()
        if let app = json["app"] as? [String: Any] {
            if let n = app["name"] as? String, !n.isEmpty { s.appName = n }
            s.appVersion = (app["version"] as? String) ?? ""
        }
        if let auth = json["auth"] as? [String: Any] {
            s.via = (auth["via"] as? String).flatMap(Via.init(rawValue:)) ?? .unknown
            s.canChangeSettings = (auth["can_change_settings"] as? Bool) ?? true
            if let k = auth["key"] as? [String: Any] {
                s.keyName = k["name"] as? String
                s.keyPrefix = k["prefix"] as? String
                s.keyID = k["id"] as? String
            }
        }
        if let w = json["worker"] as? [String: Any] {
            s.workerOnline = (w["online"] as? Bool) ?? false
            s.workerModel = (w["model"] as? String).flatMap { $0.isEmpty ? nil : $0 }
            s.loadedModel = (w["loaded_model"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        }
        if let v = json["vocabulary"] as? [String: Any] {
            s.vocabularyOn = (v["on"] as? Bool) ?? true
            s.vocabularyTerms = (v["terms"] as? [Any] ?? []).filter { t in
                guard let d = t as? [String: Any] else { return false }
                return (d["enabled"] as? Bool) ?? true
            }.count
            s.vocabularyPrompt = AppClient.vocabularyPrompt(from: v)
        }
        if let t = json["text_model"] as? [String: Any] { s.textModel = TextModelInfo.from(json: t) }
        s.gpuPolicy = ((json["gpu_share"] as? [String: Any])?["policy"] as? String).flatMap(GpuPolicy.init(rawValue:))
        s.assistantEnabled = (json["assistant"] as? [String: Any])?["enabled"] as? Bool
        s.previewEnabled = (json["preview"] as? [String: Any])?["enabled"] as? Bool
        s.historyEnabled = (json["history"] as? [String: Any])?["enabled"] as? Bool
        if let w = (json["jobs"] as? [String: Any])?["default_worker"] as? [String: Any], (w["cloud"] as? Bool) == true {
            s.jobsCloudName = (w["name"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        }
        return s
    }
}

/// What asking for the state came to.
public enum StateAnswer: Equatable, Sendable {
    case state(ServerState, milliseconds: Int)
    /// 404 / 405: an app without the route — use the `/api` reads.
    case notSupported(milliseconds: Int)
    /// 200 that is not a state body (a proxy's page): also the `/api` reads.
    case invalid(milliseconds: Int)
    /// 401: the key or password was refused.
    case unauthorised(milliseconds: Int)
    case rateLimited(retryAfter: Int?, milliseconds: Int)
    case http(Int, milliseconds: Int)
    /// No answer at all (refused, timeout) or a stop on purpose (certificate, plain password): see `TransportError.stop`.
    case failed(TransportError, milliseconds: Int)

    public var state: ServerState? { if case let .state(s, _) = self { return s }; return nil }
    public var milliseconds: Int {
        switch self {
        case let .state(_, ms), let .notSupported(ms), let .invalid(ms), let .unauthorised(ms), let .failed(_, ms): return ms
        case let .rateLimited(_, ms), let .http(_, ms): return ms
        }
    }
    /// The `/api` reads should be tried instead.
    var fallsBack: Bool {
        switch self {
        case .notSupported, .invalid: return true
        default: return false
        }
    }
}

/// One state read shared by the calls of one `AppClient` that ask at about the same time (a refresh reads the text
/// model, the GPU policy and the assistant switch together): they wait for the same answer instead of three.
final class StateReader: @unchecked Sendable {
    private let lock = NSLock()
    private var inFlight: Task<StateAnswer, Never>? = nil
    private var last: (answer: StateAnswer, at: Double)? = nil
    let ttl: Double

    init(ttl: Double = 1.5) { self.ttl = ttl }

    func read(now: Double, _ fetch: @escaping @Sendable () async -> StateAnswer) async -> StateAnswer {
        let task: Task<StateAnswer, Never> = lock.withLock {
            if let l = last, case .state = l.answer, now - l.at < ttl { return Task { l.answer } }
            if let t = inFlight { return t }
            let t = Task { await fetch() }
            inFlight = t
            return t
        }
        let answer = await task.value
        lock.withLock {
            inFlight = nil
            last = (answer, now)
        }
        return answer
    }
}

/// Remembers for a few minutes that an app has no `/v1/dictate/state` (404/405), so an older app is not asked twice
/// for every read. Keyed by origin AND by the transport instance (a class), so two transports never share an answer.
final class StateSupport: @unchecked Sendable {
    static let shared = StateSupport()
    static let memory: Double = 300

    private let lock = NSLock()
    private var unsupportedUntil: [String: Double] = [:]

    static func key(origin: String, transport: any HTTPTransport) -> String {
        let t = (transport as AnyObject)
        // A struct transport boxes to a new object every time: no memory for it.
        let id = type(of: transport) is AnyClass ? "\(UInt(bitPattern: ObjectIdentifier(t).hashValue))" : "-"
        return origin + "\u{0}" + id
    }

    func isUnsupported(_ key: String, now: Double) -> Bool {
        lock.withLock { (unsupportedUntil[key] ?? 0) > now && !key.hasSuffix("\u{0}-") }
    }

    /// Tests: forget everything (a FakeApp's port can be reused by a later test).
    func reset() { lock.withLock { unsupportedUntil = [:] } }

    func mark(_ key: String, unsupported: Bool, now: Double) {
        lock.withLock { unsupportedUntil[key] = unsupported ? now + Self.memory : nil }
    }
}

/// Test-only switches of the module's process-wide memory (a FakeApp's port can be reused by a later test).
public enum DictateCoreTestHooks {
    public static func resetStateMemory() { StateSupport.shared.reset() }
}
