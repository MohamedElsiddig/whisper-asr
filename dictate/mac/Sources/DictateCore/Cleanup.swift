// Whisper Dictate (macOS) — P8 GS-5: dictation clean-up (docs/plans/GPU-SHARING-PLAN.md §4.4, design #58, owner decisions
// 29 Oct: CLEANUP off by default, Light, 15 s; on any clean-up failure the transcript is pasted AS SPOKEN and the pill
// says why; Retry clean-up copies the cleaned text, never pastes twice). The three shared dictate.conf keys, the
// client's own dictionary-echo guard (always on, even with clean-up off) and `POST /v1/text/cleanup`. The same
// rules are pinned for the Linux client in dictate/testdata/cleanup.json. Nothing here ever logs or returns the
// dictated text in an error.
import Foundation

/// `CLEANUP` = off | on | translate-only (default off). `on` cleans both keys; `translate-only` only the translate
/// key (the style rides on `/v1/text/translate`; Whisper's English translation gets a clean-up call).
public enum CleanupMode: String, CaseIterable, Sendable {
    case off, on
    case translateOnly = "translate-only"

    /// A hand-edited value: `translate-only`, or any on/off word (`yes`, `1`, `false`, …); anything else is off.
    public static func parse(_ raw: String?) -> CleanupMode {
        let t = ShellConf.trimPython(raw ?? "").lowercased()
        if t == CleanupMode.translateOnly.rawValue { return .translateOnly }
        return ShellConf.parseBool(t, default: false) ? .on : .off
    }

    /// Does a take of `mode` get cleaned up?
    public func applies(to mode: TakeMode) -> Bool {
        switch self {
        case .off: return false
        case .on: return true
        case .translateOnly: return mode == .translate
        }
    }
}

/// `CLEANUP_STYLE` = auto | light | standard | formal | casual | plain. P8.1 item 2 (tone per app, #73-5): `auto` is
/// shown as "Per app" — the app resolves the tone from the frontmost app (and browser site) and the owner's rules in the
/// console. A new setup (no dictate.conf) starts at `auto`; a file without the key, or an unknown or empty value, is
/// `light` (today's meaning, so an existing setup never changes by itself). The order is the Settings pop-up's.
public enum CleanupStyle: String, CaseIterable, Sendable {
    case auto, light, standard, formal, casual, plain

    /// A new setup's style (owner, 10 Nov: Per app for new setups; the owner's existing value stays).
    public static let newSetup = CleanupStyle.auto

    public static func parse(_ raw: String?) -> CleanupStyle {
        CleanupStyle(rawValue: ShellConf.trimPython(raw ?? "").lowercased()) ?? .light
    }

    /// P8.1 item 2 styles: an app older than item 2 answers `422 bad_style` to them (→ one retry with light).
    public var isItem2: Bool { self == .auto || self == .casual || self == .plain }

    public var title: String { self == .auto ? "Per app" : rawValue.prefix(1).uppercased() + rawValue.dropFirst() }
}

public enum CleanupTimeout {
    public static let range = 3...120
    public static let defaultSeconds = 15
    /// The client waits this much longer than the server's own deadline (`timeout_sec`).
    public static let clientSlack = 2.0

    /// `CLEANUP_TIMEOUT_SEC`: a number of seconds (Python `float()`), rounded half-to-even to whole seconds and
    /// clamped to 3–120; not a number (or empty) is the default 15.
    public static func parse(_ raw: String?) -> Int {
        guard let raw, let v = DictateConfig.parseDecimal(raw) else { return defaultSeconds }
        return clamp(v)
    }

    public static func clamp(_ v: Double) -> Int {
        guard v.isFinite else { return defaultSeconds }
        let r = v.rounded(.toNearestOrEven)
        return Int(min(Double(range.upperBound), max(Double(range.lowerBound), r)))
    }
}

/// Why a take was pasted as spoken (the pill's `Pasted as spoken — <reason>`). Never contains the dictated text.
public enum CleanupFallback: Equatable, Sendable {
    /// The server's 504, or nothing within `CLEANUP_TIMEOUT_SEC + 2` s.
    case tooSlow
    /// 409 `no_text_model` (also the cloud source: the cloud is never used for dictation).
    case noTextModel
    /// 502 `model_failed`, a network error, any other answer; the server's reason (credentials already scrubbed).
    case failed(String)

    /// The vector / log key.
    public var key: String {
        switch self {
        case .tooSlow: return "too-slow"
        case .noTextModel: return "no-text-model"
        case .failed: return "failed"
        }
    }

    /// The plan's wording (§4.4), lower case, for the log and the menu.
    public var message: String {
        switch self {
        case .tooSlow: return "clean-up took too long"
        case .noTextModel: return "no text model — set one in System → Text model"
        case let .failed(why): return "couldn't clean up: \(why)"
        }
    }
}

/// What `POST /v1/text/cleanup` came to.
public enum CleanupResult: Equatable, Sendable {
    /// 200 `cleaned: true`: paste `text`.
    case cleaned(text: String, model: String?)
    /// 200 `cleaned: false`: a server guard refused the reply and returned the input; paste it silently (the
    /// reason, e.g. `guard:length`, goes to the log only).
    case guarded(text: String, reason: String)
    /// 422 `dictionary_echo`: the input is the vocabulary recited back; nothing is pasted.
    case dictionaryEcho
    /// Anything else: paste the transcript as spoken.
    case fallback(CleanupFallback)
}

// MARK: the client's dictionary-echo guard (plan §4.3-1, the server's `vocabulary_echo`, always on)

public enum VocabularyEcho {
    /// The app's vocabulary prompt lead-in (`vocabulary.PREFIX`), counted as covered words like the terms.
    public static let prefix = "Names and terms: "
    public static let minTerms = 3
    public static let share = 0.7

    /// The terms of a prompt we sent (`Names and terms: A, B, C`). A term containing ", " splits in two here (the
    /// prompt carries no other separator); that only ever adds terms, never hides one.
    public static func terms(fromPrompt prompt: String) -> [String] {
        guard prompt.hasPrefix(prefix) else { return [] }
        return prompt.dropFirst(prefix.count).components(separatedBy: ", ").filter { !words($0).isEmpty }
    }

    /// Python `re.findall(r"\w+", text.casefold())`: runs of letters, digits and `_` (marks split words).
    public static func words(_ text: String) -> [String] {
        var out: [String] = []
        var cur = String.UnicodeScalarView()
        func flush() {
            if !cur.isEmpty { out.append(String(cur).folding(options: [.caseInsensitive], locale: nil)); cur = .init() }
        }
        for s in text.unicodeScalars {
            if isWord(s) { cur.append(s) } else { flush() }
        }
        flush()
        return out
    }

    static func isWord(_ s: Unicode.Scalar) -> Bool {
        if s == "_" { return true }
        switch s.properties.generalCategory {
        case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter,
             .decimalNumber, .letterNumber, .otherNumber:
            return true
        default:
            return false
        }
    }

    /// True when `text` is the dictionary recited back: ≥ 3 terms appear, terms + the lead-in cover ≥ 70 % of the
    /// words, and it reads as a list (`,` or `،`).
    public static func isEcho(_ text: String, terms: [String]) -> Bool {
        guard !text.isEmpty, !terms.isEmpty, text.contains(",") || text.contains("،") else { return false }
        let w = words(text)
        guard !w.isEmpty else { return false }
        let phrases = terms.map { (words($0), true) } + [(words(prefix), false)]
        // Review S4: a cheap upper bound first — if even the words that appear in any term (or the lead-in) are
        // under 70 % of the text, no phrase match can reach it. Ordinary dictation stops here.
        let vocab = Set(phrases.flatMap(\.0))
        guard Double(w.filter { vocab.contains($0) }.count) / Double(w.count) >= share else { return false }
        var covered = Array(repeating: false, count: w.count)
        var matched = 0
        for (tw, isTerm) in phrases where !tw.isEmpty && tw.count <= w.count {
            var hit = false
            for i in 0...(w.count - tw.count) where Array(w[i..<(i + tw.count)]) == tw {
                hit = true
                for j in i..<(i + tw.count) { covered[j] = true }
            }
            if hit && isTerm { matched += 1 }
        }
        return matched >= minTerms && Double(covered.filter { $0 }.count) / Double(w.count) >= share
    }

    /// The guard on a transcript against the prompt that was sent with it.
    public static func isEcho(_ text: String, prompt: String) -> Bool { isEcho(text, terms: terms(fromPrompt: prompt)) }
}

// MARK: the app's text model and GPU sharing (Settings → Clean up, read-only model + the one GPU setting)

/// `GET /api/textmodel`, reduced to what Settings → Clean up shows.
public enum TextModelStatus: Equatable, Sendable {
    case ready(model: String, source: String)
    /// No model, or the source is not ready (`reason` from the app, may be empty).
    case noModel(reason: String)
    /// The cloud source: never used for dictation (409 on every clean-up).
    case cloud
    /// Could not be read (the app is offline, an old build, the password).
    case unknown(String)

    public static func sourceLabel(_ id: String) -> String {
        switch id {
        case "lmstudio": return "LM Studio"
        case "ollama": return "Ollama"
        case "builtin": return "Built-in"
        case "cloud": return "Cloud"
        default: return id
        }
    }

    public static func from(json: [String: Any]) -> TextModelStatus {
        let source = json["source"] as? String ?? ""
        if source == "cloud" { return .cloud }
        var model = (json["model"] as? String) ?? ""
        if source == "builtin", let b = json["builtin"] as? [String: Any], let m = b["model"] as? String { model = m }
        let ready = (json["ready"] as? Bool) ?? false
        guard ready, !model.isEmpty else { return .noModel(reason: (json["reason"] as? String) ?? "") }
        return .ready(model: model, source: sourceLabel(source))
    }
}

/// The app's one GPU sharing policy (`/api/gpu-share`), shared with System → Text model. Not a dictate.conf key.
public enum GpuPolicy: String, CaseIterable, Sendable {
    case off, smart, always
}

extension AppClient {
    public static let cleanupPath = "/v1/text/cleanup"
    public static let textModelPath = "/api/textmodel"
    public static let gpuSharePath = "/api/gpu-share"

    /// The JSON body of a clean-up request (exposed for tests): `{text, style, language?, timeout_sec}`.
    public static func cleanupBody(_ text: String, style: CleanupStyle, language: String?, timeoutSec: Int) -> Data {
        var payload: [String: Any] = ["text": text, "style": style.rawValue, "timeout_sec": timeoutSec]
        if let language, !language.isEmpty, language != "auto" { payload["language"] = language }
        return (try? JSONSerialization.data(withJSONObject: payload, options: [.sortedKeys])) ?? Data()
    }

    /// POST /v1/text/cleanup. The server enforces `timeoutSec`; this side gives up `timeoutSec + 2` s after sending
    /// (`deadline` overrides that for tests) and then pastes as spoken. Never throws: every failure is a fallback.
    public func cleanupText(_ text: String, style: CleanupStyle, language: String?, timeoutSec: Int,
                            deadline: Double? = nil, dictationID: String? = nil) async -> CleanupResult {
        await cleanupAnswer(text, style: style, language: language, timeoutSec: timeoutSec, deadline: deadline,
                            dictationID: dictationID).result
    }

    /// P8.1: the clean-up's result and whether the app itself answered it (false = the client's own deadline, a
    /// transport error or a cancel — the report then says `client-timeout` for a `tooSlow`).
    public struct CleanupAnswer: Equatable, Sendable {
        public var result: CleanupResult
        public var answered: Bool
        /// P8.1 item 2: the style the app applied (`answer.style`; `off` for a rule that turns it off) and why
        /// (`tone.source` · `tone.match`). nil from an older app.
        public var resolvedStyle: String? = nil
        public var toneSource: String? = nil
        public var toneMatch: String? = nil
        /// The app refused an item 2 style (`422 bad_style`, an older app): asked again with `light`.
        public var autoFellBack = false
        var badStyle = false

        public init(result: CleanupResult, answered: Bool) {
            self.result = result
            self.answered = answered
        }

        /// The log's words for the applied tone: `formal (category email)` · `casual (site site:slack)` · `light`.
        public var toneWords: String? {
            guard let s = resolvedStyle else { return nil }
            guard let src = toneSource, src != "explicit" else { return s }
            return "\(s) (\(src)\(toneMatch.map { " \($0)" } ?? ""))"
        }
    }

    /// The answer with its tone facts read (`style`, `tone {source, match}`).
    static func cleanupAnswer(_ resp: HTTPResponse) -> CleanupAnswer {
        var a = CleanupAnswer(result: classifyCleanup(resp), answered: true)
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        if resp.status == 200 {
            a.resolvedStyle = (json?["style"] as? String).flatMap(Self.toneWord)
            if let t = json?["tone"] as? [String: Any] {
                a.toneSource = (t["source"] as? String).flatMap(Self.toneWord)
                a.toneMatch = (t["match"] as? String).flatMap(Self.toneWord)
            }
        }
        a.badStyle = resp.status == 422 && (json?["code"] as? String) == "bad_style"
        return a
    }

    /// A tone fact fit for the log: a short label of `[A-Za-z0-9._:-]` (an app id, `site:<key>`, a style), else nil.
    static func toneWord(_ s: String) -> String? {
        let ok = !s.isEmpty && s.utf8.count <= 80 && s.unicodeScalars.allSatisfy {
            switch $0 {
            case "A"..."Z", "a"..."z", "0"..."9", ".", "_", ":", "-": return true
            default: return false
            }
        }
        return ok ? s : nil
    }

    /// P8.1 item 2: `style: auto` also sends the take's app (`X-Dictation-App-Id` / `-App-Name` / `-Site`); an
    /// explicit style never does. An older app answering `422 bad_style` to `auto` is asked once more with `light`
    /// (`autoFellBack`, logged by the take); so is `casual` / `plain` (review S3: styles an older app doesn't know).
    public func cleanupAnswer(_ text: String, style: CleanupStyle, language: String?, timeoutSec: Int,
                              deadline: Double? = nil, dictationID: String? = nil,
                              app: DictationApp? = nil) async -> CleanupAnswer {
        var a = await cleanupOnce(text, style: style, language: language, timeoutSec: timeoutSec, deadline: deadline,
                                  dictationID: dictationID, app: app)
        if style.isItem2, a.badStyle {
            a = await cleanupOnce(text, style: .light, language: language, timeoutSec: timeoutSec, deadline: deadline,
                                  dictationID: dictationID, app: nil)
            a.autoFellBack = true
        }
        return a
    }

    /// The headers a text call carries for the take's app: only with `style: auto` (P8.1 item 2).
    public static func toneHeaders(_ style: CleanupStyle?, app: DictationApp?) -> [String: String] {
        style == .auto ? DictationTag.appHeaders(app) : [:]
    }

    private func cleanupOnce(_ text: String, style: CleanupStyle, language: String?, timeoutSec: Int,
                             deadline: Double?, dictationID: String?, app: DictationApp?) async -> CleanupAnswer {
        let wait = deadline ?? (Double(timeoutSec) + CleanupTimeout.clientSlack)
        let req: HTTPRequest
        do {
            req = HTTPRequest(method: "POST", url: try url(Self.cleanupPath),
                              headers: authorised(["Content-Type": "application/json", "Accept": "application/json"]
                                  .merging(Self.dictationHeader(dictationID)) { a, _ in a }
                                  .merging(Self.toneHeaders(style, app: app)) { a, _ in a }),
                              body: Self.cleanupBody(text, style: style, language: language, timeoutSec: timeoutSec),
                              timeout: wait)
        } catch {
            return CleanupAnswer(result: .fallback(.failed("APP_URL is not a valid address")), answered: false)
        }
        let transport = self.transport
        let race = CleanupRace()
        return await withTaskCancellationHandler {
            await withCheckedContinuation { (cont: CheckedContinuation<CleanupAnswer, Never>) in
                race.begin(cont)
                race.add(Task {
                    let r: CleanupAnswer
                    do { r = Self.cleanupAnswer(try await transport.send(req)) } catch {
                        r = CleanupAnswer(result: .fallback((error as? TransportError)?.description == "timed out" ? .tooSlow
                                                            : .failed("the app didn't answer")), answered: false)
                    }
                    race.finish(r)
                })
                race.add(Task {
                    try? await Task.sleep(nanoseconds: UInt64(max(0, wait) * 1_000_000_000))
                    if !Task.isCancelled { race.finish(CleanupAnswer(result: .fallback(.tooSlow), answered: false)) }
                })
            }
        } onCancel: {
            race.finish(CleanupAnswer(result: .fallback(.failed("cancelled")), answered: false))
        }
    }

    /// The answer, classified (plan §4.1 / API-CONTRACT "Dictation clean-up").
    public static func classifyCleanup(_ resp: HTTPResponse) -> CleanupResult {
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        let code = json?["code"] as? String ?? ""
        let detail = errorDetail(json)
        switch resp.status {
        case 200:
            guard let t = json?["text"] as? String, !collapseKeepingLines(t).isEmpty else {
                return .fallback(.failed("the app returned no text"))
            }
            let text = collapseKeepingLines(t)
            if (json?["cleaned"] as? Bool) == false {
                return .guarded(text: text, reason: (json?["reason"] as? String).map(ShellConf.trimPython) ?? "guard")
            }
            return .cleaned(text: text, model: json?["model"] as? String)
        case 422 where code == "dictionary_echo":
            return .dictionaryEcho
        case 409 where code == "no_text_model" || code.isEmpty:
            return .fallback(.noTextModel)
        case 504:
            return .fallback(.tooSlow)
        case 401:
            return .fallback(.failed("the app rejected the password"))
        case 404, 405:
            return .fallback(.failed("this app build has no clean-up yet"))
        default:
            return .fallback(.failed(reason(detail, status: resp.status)))
        }
    }

    /// `Couldn't clean up — <reason>` → `<reason>`; empty → `the app answered HTTP n`.
    static func reason(_ detail: String, status: Int) -> String {
        let d = UIOneLine(detail)
        if d.isEmpty { return "the app answered HTTP \(status)" }
        for p in ["Couldn't clean up — ", "Couldn't clean up: ", "Couldn't clean up - "] where d.hasPrefix(p) {
            let rest = String(d.dropFirst(p.count))
            return rest.isEmpty ? d : rest
        }
        return d
    }

    /// A dictation keeps its line breaks (a cleaned list); only the ends are trimmed.
    static func collapseKeepingLines(_ s: String) -> String { ShellConf.trimPython(s) }

    // MARK: Settings → Clean up

    /// GET /api/textmodel (never calls a model), reduced to the header / pill status (#61a: `textModelInfo()` has all).
    public func textModelStatus() async -> TextModelStatus { await textModelInfo().status }

    /// GET /api/gpu-share → the policy (nil when it could not be read).
    public func gpuPolicy() async -> GpuPolicy? {
        let a = await dictateState()
        if let s = a.state { return s.gpuPolicy }
        guard a.fallsBack else { return nil }
        return await legacyGpuPolicy()
    }

    func legacyGpuPolicy() async -> GpuPolicy? {
        guard let u = try? url(Self.gpuSharePath) else { return nil }
        let req = HTTPRequest(method: "GET", url: u, headers: authorised(["Accept": "application/json"]),
                              timeout: Self.healthTimeout)
        return Self.policy(try? await transport.send(req))
    }

    /// What `PUT /api/gpu-share` came to.
    public enum GpuPolicyAnswer: Equatable, Sendable {
        case set(GpuPolicy)
        case wrongPassword
        case failed
    }

    /// PUT /api/gpu-share {policy} → the policy the app now has, or why not (401 is worded as a password problem).
    public func setGpuPolicy(_ p: GpuPolicy) async -> GpuPolicyAnswer {
        guard let u = try? url(Self.gpuSharePath) else { return .failed }
        let body = (try? JSONSerialization.data(withJSONObject: ["policy": p.rawValue])) ?? Data()
        let req = HTTPRequest(method: "PUT", url: u,
                              headers: authorised(["Content-Type": "application/json", "Accept": "application/json"]),
                              body: body, timeout: Self.healthTimeout)
        guard let resp = try? await transport.send(req) else { return .failed }
        if resp.status == 401 { return .wrongPassword }
        return Self.policy(resp).map { .set($0) } ?? .failed
    }

    static func policy(_ resp: HTTPResponse?) -> GpuPolicy? {
        guard let resp, resp.status == 200,
              let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any],
              let p = json["policy"] as? String else { return nil }
        return GpuPolicy(rawValue: p)
    }
}

private func UIOneLine(_ s: String) -> String { s.split(whereSeparator: \.isWhitespace).joined(separator: " ") }

/// The clean-up call's race (kept under its old name).
typealias CleanupRace = ReplyRace<AppClient.CleanupAnswer>

/// The first of (the answer, the deadline, a cancellation) resumes a text-model call (clean-up, P8.1 edit); the
/// others are dropped.
final class ReplyRace<R: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var cont: CheckedContinuation<R, Never>? = nil
    private var early: R? = nil
    private var done = false
    private var tasks: [Task<Void, Never>] = []

    func begin(_ c: CheckedContinuation<R, Never>) {
        let resumeNow: R? = lock.withLock {
            if let e = early { done = true; return e }
            cont = c
            return nil
        }
        if let r = resumeNow { c.resume(returning: r) }
    }

    func add(_ t: Task<Void, Never>) {
        let cancel = lock.withLock { () -> Bool in
            if done { return true }
            tasks.append(t)
            return false
        }
        if cancel { t.cancel() }
    }

    func finish(_ r: R) {
        let (c, ts): (CheckedContinuation<R, Never>?, [Task<Void, Never>]) = lock.withLock {
            if done { return (nil, []) }
            guard let c = cont else {
                if early == nil { early = r }            // cancelled before the continuation existed
                return (nil, [])
            }
            done = true
            cont = nil
            let ts = tasks
            tasks = []
            return (c, ts)
        }
        guard let c else { return }
        for t in ts { t.cancel() }
        c.resume(returning: r)
    }
}
