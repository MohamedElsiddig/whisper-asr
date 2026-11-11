// Whisper Dictate (macOS) — P8.1 item 5, the streaming preview (docs/API-CONTRACT.md "P8.1 — Streaming preview", design
// #76-1 A). While a take listens, the new microphone samples go to `/v1/dictations/{take_id}/preview/audio` every ~0.4 s
// and the app answers with the words so far (`stable` + `tentative`, `seq`, `busy`). The words are shown in the pill
// only: they are never pasted, copied, logged or stored. The preview is best effort and can never change a take —
// the recorder, the final upload, the clean-up and the paste don't read anything from here; the first error just stops
// it (busy is not an error). Everything runs off the main actor; the coordinator applies snapshots on the main queue.
import Foundation

// MARK: shared rules (dictate/testdata/preview.json, also the Linux GTK pill)

public enum PreviewDirection: String, Sendable { case ltr, rtl }

public enum PreviewRules {
    /// The client's push cadence when the app does not say (`push_ms`).
    public static let pushInterval = 0.4
    /// The client deadline per push; past it the preview stops for the take.
    public static let pushDeadline = 2.0
    /// The open call answers at once (the app prepares the worker in the background).
    public static let openDeadline = 3.0
    /// Continuous `busy` answers for this long show `preview paused`.
    public static let pausedAfter = 5.0
    /// A push carries at most 5 s (the app refuses more with `413 push_too_large`).
    public static let maxPushSamples = 5 * WAV.sampleRate
    /// The app refuses a longer prompt (`422`): the preview then goes without one.
    public static let maxPrompt = 2000
    /// The pill's two 13 pt lines hold about this many characters (the tail is kept, with a leading "…").
    public static let pillCharacters = 72

    /// The paragraph direction: the first STRONG character (Latin = ltr, Arabic/Hebrew = rtl; digits, spaces and
    /// punctuation are skipped; none = ltr).
    public static func direction(_ text: String) -> PreviewDirection {
        for u in text.unicodeScalars {
            switch u.properties.generalCategory {
            case .uppercaseLetter, .lowercaseLetter, .titlecaseLetter, .modifierLetter, .otherLetter:
                return isRTL(u) ? .rtl : .ltr
            default: continue
            }
        }
        return .ltr
    }

    /// Hebrew, Arabic, Syriac, Thaana, NKo, Samaritan, Mandaic and their presentation forms / supplements.
    static func isRTL(_ u: Unicode.Scalar) -> Bool {
        switch u.value {
        case 0x0590...0x08FF, 0xFB1D...0xFDFF, 0xFE70...0xFEFF, 0x10800...0x10FFF, 0x1E800...0x1EFFF: return true
        default: return false
        }
    }

    public static func collapse(_ s: String) -> String { s.split(whereSeparator: \.isWhitespace).joined(separator: " ") }

    /// Whitespace collapsed; a text longer than `max` characters becomes "…" plus the last whole words that fit in `max`
    /// characters in total (the ellipsis counts 1); a single word longer than that is cut from its start.
    public static func tail(_ text: String, max: Int) -> String {
        let t = collapse(text)
        guard t.count > max else { return t }
        let budget = Swift.max(0, max - 1)
        var kept = ""
        for w in t.split(separator: " ").reversed() {
            let next = kept.isEmpty ? String(w) : "\(w) \(kept)"
            if next.count > budget { break }
            kept = next
        }
        if kept.isEmpty, let last = t.split(separator: " ").last { kept = String(last.suffix(budget)) }
        return "…" + kept
    }

    /// Ignore an answer whose `seq` is not newer than the one shown.
    public static func shouldApply(shown: Int, answer: Int) -> Bool { answer > shown }

    /// The shown tail split back into its settled and still-changing parts (joined by one space when both are there).
    public static func split(stable: String, tentative: String, max: Int) -> (stable: String, tentative: String) {
        let s = collapse(stable), t = collapse(tentative)
        let full = [s, t].filter { !$0.isEmpty }.joined(separator: " ")
        let shown = tail(full, max: max)
        guard !t.isEmpty else { return (shown, "") }
        if shown.hasSuffix(t), shown.count > t.count {
            var head = String(shown.dropLast(t.count))
            if head.hasSuffix(" ") { head.removeLast() }
            return (head == "…" ? "…" : head, t)
        }
        return ("", shown)                              // the changing words alone fill the pill
    }
}

// MARK: the preview's state for the pill

public enum PreviewState: Equatable, Sendable {
    /// No preview for this take: switched off here or in the console, or an app without the preview. Today's pill.
    case off
    /// Asked for; no words yet (also in Auto until the language check). Today's pill.
    case waiting
    /// Words are coming.
    case live
    /// The worker has been busy for more than 5 s: the words wait (dimmed, `preview paused`).
    case paused
    /// Refused (cloud worker, Parakeet + Auto, model missing, …) or stopped by an error: `· no preview`.
    case failed(reason: String)
}

public struct PreviewSnapshot: Equatable, Sendable {
    public var state: PreviewState = .off
    public var stable = ""
    public var tentative = ""
    public var seq = 0

    public init() {}
    public init(state: PreviewState, stable: String = "", tentative: String = "", seq: Int = 0) {
        self.state = state
        self.stable = stable
        self.tentative = tentative
        self.seq = seq
    }

    public var hasWords: Bool { !PreviewRules.collapse(stable).isEmpty || !PreviewRules.collapse(tentative).isEmpty }

    /// The preview was on for this take and stopped or was refused (the pill's `· no preview`).
    public var failed: Bool { if case .failed = state { return true }; return false }
}

/// One answer to a push (never logged: it holds the words).
public struct PreviewAnswer: Equatable, Sendable {
    public var seq: Int
    public var stable: String
    public var tentative: String
    public var language: String?
    public var busy: Bool

    public init(seq: Int, stable: String, tentative: String, language: String? = nil, busy: Bool = false) {
        self.seq = seq
        self.stable = stable
        self.tentative = tentative
        self.language = language
        self.busy = busy
    }
}

/// The client rules on the answers: newest `seq` only, `busy` is not an error, 5 s of busy pauses, the first error
/// stops the preview for good (this take).
public struct PreviewTracker: Equatable, Sendable {
    public private(set) var snapshot = PreviewSnapshot(state: .waiting)
    private var busySince: Double? = nil

    public init() {}

    public var stopped: Bool { snapshot.failed || snapshot.state == .off }

    /// Apply one answer at `now` (seconds, monotonic). True when the snapshot changed.
    @discardableResult
    public mutating func answer(_ a: PreviewAnswer, now: Double) -> Bool {
        guard !stopped else { return false }
        let before = snapshot
        if PreviewRules.shouldApply(shown: snapshot.seq, answer: a.seq) {
            snapshot.seq = a.seq
            snapshot.stable = a.stable
            snapshot.tentative = a.tentative
        }
        if a.busy {
            if busySince == nil { busySince = now }
        } else {
            busySince = nil
        }
        let paused = busySince.map { now - $0 >= PreviewRules.pausedAfter } ?? false
        snapshot.state = paused ? .paused : (snapshot.hasWords ? .live : .waiting)
        return snapshot != before
    }

    /// The first error (or a refused open): the preview stops for this take; the words already shown are dropped.
    @discardableResult
    public mutating func fail(_ reason: String) -> Bool {
        guard !stopped else { return false }
        snapshot = PreviewSnapshot(state: .failed(reason: reason))
        return true
    }

    /// Switched off in the console, or an app without the preview: today's pill, no note.
    @discardableResult
    public mutating func off() -> Bool {
        guard !stopped else { return false }
        snapshot = PreviewSnapshot(state: .off)
        return true
    }
}

// MARK: the wire (AppClient)

/// What the open call carries (the take's MODEL / LANGUAGE / vocabulary prompt; `mode` only labels the preview).
public struct PreviewOpenRequest: Equatable, Sendable {
    public var model: String
    public var language: String
    public var prompt: String
    public var mode: TakeMode

    public init(model: String, language: String, prompt: String, mode: TakeMode) {
        self.model = model
        self.language = language
        self.prompt = prompt
        self.mode = mode
    }

    public var body: Data {
        var o: [String: Any] = ["model": model, "language": language, "mode": mode.rawValue]
        let p = prompt.trimmingCharacters(in: .whitespacesAndNewlines)
        if !p.isEmpty && p.count <= PreviewRules.maxPrompt { o["prompt"] = p }
        return (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data("{}".utf8)
    }
}

public enum PreviewOpenResult: Equatable, Sendable {
    /// `push_ms` (nil = the default 400).
    case opened(pushMs: Int?)
    /// The console switch is off (`preview_off`) or the app has no preview route (an older app): no note.
    case off
    /// `409 preview_unavailable` + reason, `503`, `401`, anything else: `· no preview`.
    case refused(reason: String)
}

public enum PreviewPushResult: Equatable, Sendable {
    case answer(PreviewAnswer)
    /// The error's code (`preview_not_found`, `too_long`, `worker_failed`, `http-502`, `unreachable`, …).
    case failed(String)
}

/// The master switch as the app reports it (`GET /v1/dictations/preview/status`).
public struct PreviewMaster: Equatable, Sendable {
    public var enabled: Bool
    public var pushMs: Int?
}

extension AppClient {
    public static let previewStatusPath = "/v1/dictations/preview/status"
    public static let previewPushTimeout: TimeInterval = PreviewRules.pushDeadline
    public static let previewCloseTimeout: TimeInterval = 2

    public static func previewPath(_ id: String) -> String { "\(dictationsPath)/\(id)/preview" }

    /// `POST /v1/dictations/{id}/preview` with the take's `X-Dictation-*` labels (exposed for tests).
    public func previewOpenRequest(_ open: PreviewOpenRequest, tag: DictationTag) throws(DictateError) -> HTTPRequest {
        var h = ["Content-Type": "application/json", "Accept": "application/json"]
        h.merge(tag.headers) { a, _ in a }
        return HTTPRequest(method: "POST", url: try url(Self.previewPath(tag.id)), headers: authorised(h),
                           body: open.body, timeout: PreviewRules.openDeadline)
    }

    /// `POST …/preview/audio?offset=<n>`: s16le mono 16 kHz, the samples since the last push (exposed for tests).
    public func previewPushRequest(id: String, offset: Int, samples: [Int16]) throws(DictateError) -> HTTPRequest {
        var body = Data(capacity: samples.count * 2)
        for s in samples {
            let v = UInt16(bitPattern: s.littleEndian)
            body.append(UInt8(v & 0xff))
            body.append(UInt8(v >> 8))
        }
        return HTTPRequest(method: "POST", url: try url("\(Self.previewPath(id))/audio?offset=\(max(0, offset))"),
                           headers: authorised(["Content-Type": "audio/L16; rate=16000", "Accept": "application/json"]),
                           body: body, timeout: Self.previewPushTimeout)
    }

    public func previewOpen(_ open: PreviewOpenRequest, tag: DictationTag) async -> PreviewOpenResult {
        guard DictationID.isValid(tag.id), let req = try? previewOpenRequest(open, tag: tag) else {
            return .refused(reason: "bad_request")
        }
        guard let resp = try? await transport.send(req) else { return .refused(reason: "unreachable") }
        return Self.classifyPreviewOpen(resp)
    }

    public static func classifyPreviewOpen(_ resp: HTTPResponse) -> PreviewOpenResult {
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        if resp.status == 200 || resp.status == 201 {
            guard json?["preview"] as? String == "on" else { return .refused(reason: "bad_answer") }
            return .opened(pushMs: (json?["push_ms"] as? NSNumber).map(\.intValue))
        }
        let reason = previewReason(json)
        if resp.status == 409, reason == "preview_off" { return .off }
        if (resp.status == 404 || resp.status == 405), previewCode(json) == nil { return .off }   // an older app
        if resp.status == 409, let reason { return .refused(reason: reason) }
        switch resp.status {
        case 401: return .refused(reason: "password")
        case 503: return .refused(reason: "offline")
        default: return .refused(reason: previewCode(json) ?? "http-\(resp.status)")
        }
    }

    public func previewPush(id: String, offset: Int, samples: [Int16]) async -> PreviewPushResult {
        guard let req = try? previewPushRequest(id: id, offset: offset, samples: samples) else { return .failed("bad_request") }
        let resp: HTTPResponse
        do { resp = try await transport.send(req) } catch {
            return .failed(error.description == "timed out" ? "timeout" : "unreachable")
        }
        return Self.classifyPreviewPush(resp)
    }

    public static func classifyPreviewPush(_ resp: HTTPResponse) -> PreviewPushResult {
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        guard resp.status == 200 else { return .failed(previewCode(json) ?? "http-\(resp.status)") }
        guard let json, let seq = json["seq"] as? NSNumber, CFGetTypeID(seq) != CFBooleanGetTypeID() else {
            return .failed("bad_answer")
        }
        return .answer(PreviewAnswer(seq: seq.intValue, stable: json["stable"] as? String ?? "",
                                     tentative: json["tentative"] as? String ?? "",
                                     language: json["language"] as? String, busy: json["busy"] as? Bool ?? false))
    }

    /// `DELETE …/preview` (2 s): true on 204. A 404 (already closed or expired) is fine.
    @discardableResult
    public func previewClose(id: String) async -> Bool {
        guard DictationID.isValid(id), let u = try? url(Self.previewPath(id)) else { return false }
        let req = HTTPRequest(method: "DELETE", url: u, headers: authorised(["Accept": "application/json"]),
                              timeout: Self.previewCloseTimeout)
        guard let resp = try? await transport.send(req) else { return false }
        return resp.status == 204
    }

    /// `GET /v1/dictations/preview/status` → the console's master switch; nil = unknown (no answer, an older app).
    public func previewStatus() async -> PreviewMaster? {
        guard let u = try? url(Self.previewStatusPath) else { return nil }
        let req = HTTPRequest(method: "GET", url: u, headers: authorised(["Accept": "application/json"]),
                              timeout: Self.healthTimeout)
        guard let resp = try? await transport.send(req), resp.status == 200,
              let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any],
              let on = json["enabled"] as? Bool else { return nil }
        return PreviewMaster(enabled: on, pushMs: (json["push_ms"] as? NSNumber).map(\.intValue))
    }

    /// `reason` at the top level or under `error` (`{error: {…, reason?}, reason?}`).
    static func previewReason(_ json: [String: Any]?) -> String? {
        if let r = json?["reason"] as? String, !r.isEmpty { return r }
        if let r = (json?["error"] as? [String: Any])?["reason"] as? String, !r.isEmpty { return r }
        return nil
    }

    /// The contract's `code` (`preview_not_found`, `too_long`, …); nil for a plain `{"detail": "Not Found"}`.
    static func previewCode(_ json: [String: Any]?) -> String? {
        if let c = (json?["error"] as? [String: Any])?["code"] as? String, !c.isEmpty { return c }
        if let c = json?["code"] as? String, !c.isEmpty { return c }
        return nil
    }
}

// MARK: the streamer

/// The take's recorded samples, read as a COPY from any thread (the take's buffer is untouched). nil = the take's
/// recording ended (stopped, cancelled or a newer take).
public protocol PreviewSampleSource: Sendable {
    func samples(since offset: Int) -> (offset: Int, samples: [Int16])?
}

/// One take's preview session on the app (open / push / close). The real one is `AppPreviewChannel`; tests fake it.
public protocol PreviewChannel: Sendable {
    func open(_ request: PreviewOpenRequest) async -> PreviewOpenResult
    func push(offset: Int, samples: [Int16]) async -> PreviewPushResult
    func close() async
}

public struct AppPreviewChannel: PreviewChannel {
    public let client: AppClient
    public let tag: DictationTag

    public init(client: AppClient, tag: DictationTag) {
        self.client = client
        self.tag = tag
    }

    public func open(_ request: PreviewOpenRequest) async -> PreviewOpenResult { await client.previewOpen(request, tag: tag) }
    public func push(offset: Int, samples: [Int16]) async -> PreviewPushResult {
        await client.previewPush(id: tag.id, offset: offset, samples: samples)
    }
    public func close() async { await client.previewClose(id: tag.id) }
}

/// The value of `op`, or nil when `seconds` pass first (the operation is cancelled) or the caller is cancelled.
public func previewDeadline<T: Sendable>(_ seconds: Double, _ op: @escaping @Sendable () async -> T) async -> T? {
    await withTaskGroup(of: T?.self) { g in
        g.addTask { await op() }
        g.addTask {
            try? await Task.sleep(nanoseconds: UInt64(max(0, seconds) * 1_000_000_000))
            return nil
        }
        let first = await g.next() ?? nil
        g.cancelAll()
        return first
    }
}

/// Opens the preview, pushes the new samples every `push_ms`, applies the answers (`PreviewTracker`) and closes it.
/// Runs detached (never on the main actor); `onUpdate` is called with each new snapshot, in order, on the main queue.
/// `stop()` ends the loop at once; the `DELETE` follows by itself (fire and forget) whenever a session may exist.
public final class PreviewStreamer: @unchecked Sendable {
    public struct Timing: Sendable {
        public var interval: Double
        public var pushDeadline: Double
        public var openDeadline: Double
        /// Honour the app's `push_ms` (tests use a fast fixed cadence).
        public var useServerInterval: Bool
        public init(interval: Double = PreviewRules.pushInterval, pushDeadline: Double = PreviewRules.pushDeadline,
                    openDeadline: Double = PreviewRules.openDeadline, useServerInterval: Bool = true) {
            self.interval = interval
            self.pushDeadline = pushDeadline
            self.openDeadline = openDeadline
            self.useServerInterval = useServerInterval
        }
    }

    private let channel: any PreviewChannel
    private let source: any PreviewSampleSource
    private let request: PreviewOpenRequest
    private let timing: Timing
    private let clock: any TakeClock
    private let onUpdate: @Sendable (PreviewSnapshot) -> Void
    private let log: @Sendable (String) -> Void
    private let lock = NSLock()
    private var loop: Task<Void, Never>? = nil
    private var closing: Task<Void, Never>? = nil
    private var _pushes = 0

    public init(channel: any PreviewChannel, source: any PreviewSampleSource, request: PreviewOpenRequest,
                timing: Timing = Timing(), clock: any TakeClock = SystemClock(),
                log: @escaping @Sendable (String) -> Void = { _ in },
                onUpdate: @escaping @Sendable (PreviewSnapshot) -> Void) {
        self.channel = channel
        self.source = source
        self.request = request
        self.timing = timing
        self.clock = clock
        self.log = log
        self.onUpdate = onUpdate
    }

    /// Pushes answered so far (tests, the log's summary).
    public var pushes: Int { lock.withLock { _pushes } }

    public func start() {
        lock.withLock {
            guard loop == nil else { return }
            loop = Task.detached(priority: .utility) { [self] in await self.run() }
        }
    }

    /// End the loop now (release, cancel, Escape). Never waits; the close follows in the background.
    public func stop() {
        lock.withLock { loop }?.cancel()
    }

    /// Tests: wait until the loop ended and its close (if any) was answered.
    public func finished() async {
        await lock.withLock { loop }?.value
        await lock.withLock { closing }?.value
    }

    private func emit(_ s: PreviewSnapshot) {
        let f = onUpdate
        DispatchQueue.main.async { f(s) }
    }

    private func run() async {
        var tracker = PreviewTracker()
        let ch = channel, req = request
        let opened = await previewDeadline(timing.openDeadline) { await ch.open(req) }
        var mayExist = true
        defer {
            if mayExist {
                // Detached: the loop's cancellation must never cancel the close.
                let close = Task.detached(priority: .utility) { await ch.close() }
                lock.withLock { closing = close }
            }
        }
        if Task.isCancelled { return }
        var interval = timing.interval
        switch opened {
        case nil:
            log("preview: the app didn't answer the open in time — no preview for this take")
            tracker.fail("timeout")
            emit(tracker.snapshot)
            return
        case .off?:
            mayExist = false
            log("preview: off (the console switch, or this app has no preview)")
            tracker.off()
            emit(tracker.snapshot)
            return
        case let .refused(reason)?:
            mayExist = false
            log("preview: unavailable (\(reason)) — the take records as usual")
            tracker.fail(reason)
            emit(tracker.snapshot)
            return
        case let .opened(ms)?:
            if timing.useServerInterval, let ms, ms >= 100, ms <= 5000 { interval = Double(ms) / 1000 }
            log("preview: opened (push every \(Int((interval * 1000).rounded())) ms)")
            emit(tracker.snapshot)
        }
        var offset = 0
        let deadline = timing.pushDeadline
        while !Task.isCancelled {
            try? await Task.sleep(nanoseconds: UInt64(interval * 1_000_000_000))
            if Task.isCancelled { break }
            guard let chunk = source.samples(since: offset) else { break }     // the recording ended
            if chunk.samples.isEmpty { continue }                              // the app refuses an empty push
            let piece = Array(chunk.samples.prefix(PreviewRules.maxPushSamples))
            let at = chunk.offset
            let r = await previewDeadline(deadline) { await ch.push(offset: at, samples: piece) }
            if Task.isCancelled { break }
            switch r {
            case nil:
                log("preview: a push took over \(ShellConf.formatG(deadline)) s — preview stopped, the take goes on")
                tracker.fail("timeout")
                emit(tracker.snapshot)
                return
            case let .failed(code)?:
                if code == "preview_not_found" { mayExist = false }
                log("preview: stopped (\(code)) — the take goes on")
                tracker.fail(code)
                emit(tracker.snapshot)
                return
            case let .answer(a)?:
                offset = at + piece.count
                lock.withLock { _pushes += 1 }
                if tracker.answer(a, now: clock.now()) { emit(tracker.snapshot) }
            }
        }
    }
}
