// Whisper Dictate (macOS) — P8.1 item 1, dictation history (docs/API-CONTRACT.md "P8.1 — Dictation history", Mac task
// S5): the take id and the `X-Dictation-*` headers, the fire-and-forget outcome report, the failed take kept on disk
// (one take) and the menu's `GET /v1/dictations?limit=5`. Without an `X-Dictation-Id` in the upload's answer (history
// off, an older app) nothing here changes a take: no report is sent. Nothing here logs or returns a dictated text.
import Foundation

// MARK: the take id and the headers

public enum DictationID {
    /// `[A-Za-z0-9_-]{8,64}` (the contract's id rule).
    public static func isValid(_ s: String) -> Bool {
        (8...64).contains(s.utf8.count) && s.unicodeScalars.allSatisfy { allowed($0) }
    }

    static func allowed(_ u: Unicode.Scalar) -> Bool {
        switch u {
        case "A"..."Z", "a"..."z", "0"..."9", "_", "-": return true
        default: return false
        }
    }

    /// A new take id: a UUID v4, lower case (36 characters).
    public static func make() -> String { UUID().uuidString.lowercased() }

    /// The id the app answered with (`X-Dictation-Id`), when it is one; nil = absent or malformed (no report).
    public static func from(_ resp: HTTPResponse) -> String? {
        guard let raw = resp.header("X-Dictation-Id") else { return nil }
        let v = raw.trimmingCharacters(in: .whitespaces)
        return isValid(v) ? v : nil
    }
}

/// The frontmost app when the take started (bundle id + localized name; labels only, never a window title).
/// P8.1 item 2: `site` is a key of `SiteHint.sites` matched on this Mac from a known browser's window title; the title
/// itself is never kept, logged or sent.
public struct DictationApp: Equatable, Sendable {
    public var id: String?
    public var name: String?
    public var site: String?
    /// The category the app declares about itself (Info.plist `LSApplicationCategoryType`, e.g.
    /// `public.app-category.developer-tools`; API-CONTRACT "Category auto-detect"). Sent as `X-Dictation-App-Category`
    /// with the other app headers; never logged.
    public var category: String? = nil
    /// The process (for the site hint's Accessibility read only; never sent).
    public var pid: Int32? = nil
    public init(id: String?, name: String?, site: String? = nil, category: String? = nil) {
        self.id = id
        self.name = name
        self.site = site
        self.category = category
    }

    /// `LSApplicationCategoryType` from a bundle's Info.plist (nil when missing, not a string, or blank).
    public static func category(fromInfo info: [String: Any]?) -> String? {
        guard let raw = info?["LSApplicationCategoryType"] as? String else { return nil }
        let t = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        return t.isEmpty ? nil : t
    }
}

/// What a take's audio upload says about itself (`X-Dictation-*` request headers).
public struct DictationTag: Equatable, Sendable {
    public var id: String
    public var clientVersion: String
    public var mode: TakeMode
    /// The translate target (sent only with mode `translate`).
    public var target: String?
    public var app: DictationApp?

    public init(id: String, clientVersion: String, mode: TakeMode, target: String?, app: DictationApp?) {
        self.id = id
        self.clientVersion = clientVersion
        self.mode = mode
        self.target = target
        self.app = app
    }

    public static let appIDLimit = 200
    public static let appNameLimit = 120
    /// The server keeps at most 80 characters of a declared category.
    public static let appCategoryLimit = 80

    /// `mac/<version>`: the version as the contract allows it (≤ 32 of `[A-Za-z0-9._+-]`), else `dev`.
    public var client: String { "mac/\(Self.version(clientVersion))" }

    static func version(_ v: String) -> String {
        let ok = !v.isEmpty && v.utf8.count <= 32 && v.unicodeScalars.allSatisfy {
            switch $0 {
            case "A"..."Z", "a"..."z", "0"..."9", ".", "_", "+", "-": return true
            default: return false
            }
        }
        return ok ? v : "dev"
    }

    /// The headers of `/v1/audio/transcriptions` and `/v1/audio/translations`.
    public var headers: [String: String] {
        var h = ["X-Dictation-Id": id, "X-Dictation-Client": client, "X-Dictation-Mode": mode.rawValue]
        if mode == .translate, let target, !target.isEmpty { h["X-Dictation-Target"] = target }
        return h.merging(Self.appHeaders(app)) { a, _ in a }
    }

    /// `X-Dictation-App-Id` / `-App-Name` / `-App-Category` (encoded labels) and `X-Dictation-Site` (only a key of the
    /// fixed site list): on the audio upload, (P8.1 item 2) on `/v1/text/cleanup` and `/v1/text/translate` with
    /// `style: auto`, and (item 3) on `/v1/text/edit`.
    public static func appHeaders(_ app: DictationApp?) -> [String: String] {
        var h: [String: String] = [:]
        if let v = app?.id.flatMap({ label($0, limit: appIDLimit) }) { h["X-Dictation-App-Id"] = v }
        if let v = app?.name.flatMap({ label($0, limit: appNameLimit) }) { h["X-Dictation-App-Name"] = v }
        if let v = app?.category.flatMap({ label($0, limit: appCategoryLimit) }) { h["X-Dictation-App-Category"] = v }
        if let k = app?.site, SiteHint.keys.contains(k) { h["X-Dictation-Site"] = k }
        return h
    }

    /// A label header value: control characters dropped, cut to `limit` code points, percent-encoded UTF-8
    /// (only `A-Z a-z 0-9 - . _ ~` stay as they are). nil when nothing is left.
    public static func label(_ s: String, limit: Int) -> String? {
        let clean = String(String.UnicodeScalarView(s.unicodeScalars.filter { $0.properties.generalCategory != .control }))
            .trimmingCharacters(in: .whitespaces)
        guard !clean.isEmpty else { return nil }
        // Code points, as the server counts them (a grapheme count could pass more than `limit`).
        let cut = String(String.UnicodeScalarView(clean.unicodeScalars.prefix(limit)))
        var unreserved = CharacterSet()
        unreserved.insert(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
        return cut.addingPercentEncoding(withAllowedCharacters: unreserved)
    }
}

// MARK: the outcome report (`POST /v1/dictations/{id}/report`)

/// What reached the cursor or the clipboard.
public enum DeliveredText: String, Sendable { case cleaned, translated, spoken, none
    /// P8.1 item 3: the edit's result reached the document (pasted over the selection) or the clipboard.
    case edited
    /// P8.1 item 4: an assistant answer was shown (never pasted).
    case answered
}

/// The report body, once per terminal phase of a take whose upload was answered with an `X-Dictation-Id`.
public struct DictationReport: Equatable, Sendable {
    public enum PasteStatus: String, Sendable { case pasted, copied, denied, failed }
    public enum CleanupStatus: String, Sendable {
        case clientTimeout = "client-timeout"
        case asSpoken = "as-spoken"
    }
    /// P8.1 item 3 `edit: {status}`: the client gave up waiting, or copied the result instead of pasting it.
    public enum EditStatus: String, Sendable {
        case clientTimeout = "client-timeout"
        case keptOriginal = "kept-original"
    }

    /// Why a text was copied instead of pasted (`paste.reason`): terminal | moved | readonly | access.
    public enum PasteReason: String, Sendable {
        case terminal, moved, readonly, access
    }

    /// nil = no paste happened (an edit the client gave up on): the report carries no `paste` object.
    public var paste: PasteStatus?
    /// `cmd-v` (pasted) · `clipboard` (copied) · nil (a failed paste).
    public var via: String?
    public var error: String?
    public var delivered: DeliveredText?
    public var cleanup: CleanupStatus?
    public var cleanupSec: Double?
    public var totalSec: Double?
    public var edit: EditStatus? = nil
    /// `paste.reason` (with `copied`).
    public var reason: PasteReason? = nil
    /// `edit.via`: how the edit's selection was read (Accessibility or the ⌘C fallback).
    public var editVia: SelectionVia? = nil
    /// P8.1 item 4 `assistant: {outcome}`: what the user did with the answer card.
    public var assistant: AssistantOutcome? = nil

    public init(paste: PasteStatus?, via: String?, error: String? = nil, delivered: DeliveredText? = nil,
                cleanup: CleanupStatus? = nil, cleanupSec: Double? = nil, totalSec: Double? = nil) {
        self.paste = paste
        self.via = via
        self.error = error
        self.delivered = delivered
        self.cleanup = cleanup
        self.cleanupSec = cleanupSec
        self.totalSec = totalSec
    }

    public static let errorLimit = 300

    /// The JSON object (keys sorted when serialised).
    public var json: [String: Any] {
        var o: [String: Any] = [:]
        if let paste {
            var p: [String: Any] = ["status": paste.rawValue]
            if let via { p["via"] = via }
            if let reason { p["reason"] = reason.rawValue }
            if let error { p["error"] = String(error.prefix(Self.errorLimit)) }
            o["paste"] = p
        }
        if edit != nil || editVia != nil {
            var e: [String: Any] = [:]
            if let edit { e["status"] = edit.rawValue }
            if let editVia { e["via"] = editVia.rawValue }
            o["edit"] = e
        }
        if let assistant { o["assistant"] = ["outcome": assistant.rawValue] }
        if let delivered { o["delivered"] = delivered.rawValue }
        if let cleanup {
            var c: [String: Any] = ["status": cleanup.rawValue]
            if let cleanupSec { c["sec"] = Self.round1(cleanupSec) }
            o["cleanup"] = c
        }
        if let totalSec { o["total_sec"] = Self.round1(totalSec) }
        return o
    }

    public var body: Data { (try? JSONSerialization.data(withJSONObject: json, options: [.sortedKeys])) ?? Data() }

    static func round1(_ v: Double) -> Double { (max(0, v) * 10).rounded() / 10 }

    /// The facts of a finished take the report is made from (Take.swift fills it).
    public struct Outcome: Equatable, Sendable {
        public var phase: TakePhase
        /// What the delivered text is (pasted / copied phases).
        public var delivered: DeliveredText
        /// The clean-up fell back on `tooSlow` with no answer from the app (the client gave up).
        public var cleanupClientTimeout = false
        /// The user chose As spoken while the clean-up ran.
        public var asSpoken = false
        /// Seconds the client waited for the clean-up (with `cleanupClientTimeout`).
        public var cleanupSec: Double? = nil
        public var totalSec: Double? = nil
        /// P8.1 item 3: the client gave up on `/v1/text/edit` with no answer from the app.
        public var editClientTimeout = false
        /// P8.1 item 3: how the edit take's selection was read (nil = not an edit, or nothing was read).
        public var editVia: SelectionVia? = nil

        public init(phase: TakePhase, delivered: DeliveredText) {
            self.phase = phase
            self.delivered = delivered
        }
    }

    /// The contract's mapping (Mac task 3). nil = no report (a failure before a transcript exists, a live phase).
    public static func make(_ o: Outcome) -> DictationReport? {
        var r: DictationReport
        switch o.phase {
        case .pasted:
            r = DictationReport(paste: .pasted, via: "cmd-v", delivered: o.delivered)
        case .copied:
            r = DictationReport(paste: .copied, via: "clipboard", delivered: o.delivered)
            r.reason = .access                       // no Accessibility / post-event access: left on the clipboard
        case .pastedRaw:
            r = DictationReport(paste: .pasted, via: "cmd-v", delivered: o.delivered == .cleaned ? .spoken : o.delivered)
        case .copiedRaw:
            r = DictationReport(paste: .copied, via: "clipboard", delivered: o.delivered == .cleaned ? .spoken : o.delivered)
            r.reason = .access
        case .cleanedCopied:
            r = DictationReport(paste: .copied, via: "clipboard", delivered: .cleaned)
        case let .failed(.pasteFailed(detail)):
            r = DictationReport(paste: .failed, via: nil, error: detail.isEmpty ? "paste failed" : detail)
        case .edited:
            r = DictationReport(paste: .pasted, via: "cmd-v", delivered: .edited)
        case let .editCopied(why):
            r = DictationReport(paste: .copied, via: "clipboard", delivered: .edited)
            r.reason = why.reportReason
            // Copied by a rule (terminal, read-only, the selection moved): the document kept the original.
            if why != .noAccess { r.edit = .keptOriginal }
        case .failed(.editTimeout) where o.editClientTimeout:
            r = DictationReport(paste: nil, via: nil, delivered: DeliveredText.none)
            r.edit = .clientTimeout
        case .editUnchanged, .failed(.notAnEdit), .failed(.editTimeout), .failed(.editFailed):
            // The document is unchanged; the app knows why (steps.edit) — only how the selection was read is new.
            guard o.editVia != nil else { return nil }
            r = DictationReport(paste: nil, via: nil)
        default:
            return nil
        }
        switch o.phase {
        case .pastedRaw, .copiedRaw:
            if o.cleanupClientTimeout { r.cleanup = .clientTimeout; r.cleanupSec = o.cleanupSec }
        case .pasted, .copied:
            if o.asSpoken { r.cleanup = .asSpoken }
        default: break
        }
        r.totalSec = o.totalSec
        r.editVia = o.editVia
        return r
    }
}

// MARK: the failed take on disk (owner answer 6: one take, 0600, replaced by the next failure, deleted on success)

public struct FailedTake: Equatable, Sendable {
    public var id: String
    public var audio: RecordedAudio
    public var mode: TakeMode
    public var target: String?
}

/// `~/Library/Application Support/Whisper ASR/dictate/failed.wav` + `failed.json` `{id, mode?, target?}`. A Retry after
/// a quit re-sends the same audio with the same id. Never throws into a take: a disk error is only logged.
public struct FailedTakeStore: Sendable {
    public let dir: String
    /// The atomic write (tests inject a failing one).
    let write: @Sendable (Data, String) throws(FileError) -> Void

    public init(dir: String = DictatePaths.failedTakeDir) {
        self.init(dir: dir, write: { (d: Data, p: String) throws(FileError) in try AtomicFile.write(d, to: p) })
    }

    init(dir: String, write: @escaping @Sendable (Data, String) throws(FileError) -> Void) {
        self.dir = dir
        self.write = write
    }

    public var wavPath: String { dir + "/failed.wav" }
    public var jsonPath: String { dir + "/failed.json" }

    public func save(_ take: FailedTake) throws(FileError) {
        var meta: [String: Any] = ["id": take.id, "mode": take.mode.rawValue]
        if let t = take.target { meta["target"] = t }
        let json = (try? JSONSerialization.data(withJSONObject: meta, options: [.sortedKeys])) ?? Data()
        // Review W3: the old id goes first, the new id last. A failure (or a crash) anywhere in between leaves no
        // json, so `load()` finds nothing — new audio is never paired with the previous take's id.
        if FileManager.default.fileExists(atPath: jsonPath) {
            do { try FileManager.default.removeItem(atPath: jsonPath) } catch {
                throw FileError("cannot remove \(jsonPath): \(error.localizedDescription)")
            }
        }
        try write(take.audio.wav, wavPath)
        try write(json, jsonPath)
    }

    /// The kept take, or nil (none, unreadable, or the two files don't belong together).
    public func load() -> FailedTake? {
        guard let meta = try? Data(contentsOf: URL(fileURLWithPath: jsonPath)),
              let o = try? JSONSerialization.jsonObject(with: meta) as? [String: Any],
              let id = o["id"] as? String, DictationID.isValid(id),
              let wav = try? Data(contentsOf: URL(fileURLWithPath: wavPath)), wav.count > 44 else { return nil }
        let mode = (o["mode"] as? String).flatMap(TakeMode.init(rawValue:)) ?? .dictate
        // 16 kHz mono 16-bit (the recorder's format): 32 000 bytes a second.
        let seconds = Double(wav.count - 44) / 32_000
        return FailedTake(id: id, audio: RecordedAudio(wav: wav, seconds: seconds), mode: mode, target: o["target"] as? String)
    }

    public func clear() {
        try? FileManager.default.removeItem(atPath: wavPath)
        try? FileManager.default.removeItem(atPath: jsonPath)
    }

    public var exists: Bool { FileManager.default.fileExists(atPath: jsonPath) || FileManager.default.fileExists(atPath: wavPath) }
}

// MARK: the client routes

/// One row of `GET /v1/dictations` (the `Dictation` shape, reduced to what the menu shows).
public struct RecentDictation: Equatable, Sendable {
    public enum Status: String, Sendable { case running, ok, partial, failed }
    public var id: String
    public var createdAt: Date?
    public var status: Status
    /// `text.copy` (cleaned ?? translated ?? spoken), nil = no text.
    public var copy: String?
    public var client: String
    public var appName: String?
    /// `steps.transcribe.code` (e.g. `worker_offline`) when the transcription failed.
    public var failureCode: String?
    /// P8.1 item 4: `mode` (`assistant` rows show the question) and the spoken command (`text.command`).
    public var mode: String? = nil
    public var command: String? = nil

    public init(id: String, createdAt: Date?, status: Status, copy: String?, client: String, appName: String?,
                failureCode: String? = nil) {
        self.id = id
        self.createdAt = createdAt
        self.status = status
        self.copy = copy
        self.client = client
        self.appName = appName
        self.failureCode = failureCode
    }

    static func from(_ o: [String: Any]) -> RecentDictation? {
        guard let id = o["id"] as? String else { return nil }
        let text = o["text"] as? [String: Any]
        let copy = (text?["copy"] as? String).flatMap { $0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : $0 }
        let app = o["app"] as? [String: Any]
        let name = (app?["name"] as? String).flatMap { $0.isEmpty ? nil : $0 }
        let steps = o["steps"] as? [String: Any]
        let tr = steps?["transcribe"] as? [String: Any]
        let code = (tr?["status"] as? String) == "failed" ? (tr?["code"] as? String) : nil
        var d = RecentDictation(id: id, createdAt: (o["created_at"] as? String).flatMap(parseDate),
                                status: Status(rawValue: o["status"] as? String ?? "") ?? (copy == nil ? .failed : .ok),
                                copy: copy, client: o["client"] as? String ?? "other", appName: name, failureCode: code)
        d.mode = o["mode"] as? String
        d.command = (text?["command"] as? String).flatMap { $0.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? nil : $0 }
        return d
    }

    static func parseDate(_ s: String) -> Date? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        if let d = f.date(from: s) { return d }
        f.formatOptions = [.withInternetDateTime]
        return f.date(from: s)
    }
}

/// What `GET /v1/dictations?limit=5` came to.
public enum RecentDictationsAnswer: Equatable, Sendable {
    case list(items: [RecentDictation], keepHistory: Bool)
    /// No answer (refused, timed out).
    case unreachable
    /// An answer that isn't a list (401, an older app without the route, a 5xx).
    case failed(String)
}

extension AppClient {
    public static let dictationsPath = "/v1/dictations"
    public static let reportTimeout: TimeInterval = 2
    public static let recentLimit = 5

    /// `X-Dictation-Id` on `/v1/text/translate` and `/v1/text/cleanup` (nothing else there).
    static func dictationHeader(_ id: String?) -> [String: String] {
        guard let id, DictationID.isValid(id) else { return [:] }
        return ["X-Dictation-Id": id]
    }

    /// The report request (exposed for tests).
    public func reportRequest(id: String, _ report: DictationReport) throws(DictateError) -> HTTPRequest {
        HTTPRequest(method: "POST", url: try url("\(Self.dictationsPath)/\(id)/report"),
                    headers: authorised(["Content-Type": "application/json", "Accept": "application/json"]),
                    body: report.body, timeout: Self.reportTimeout)
    }

    /// POST /v1/dictations/{id}/report — fire and forget (2 s): true when the app answered 200.
    @discardableResult
    public func report(id: String, _ report: DictationReport) async -> Bool {
        guard DictationID.isValid(id), let req = try? reportRequest(id: id, report) else { return false }
        guard let resp = try? await transport.send(req) else { return false }
        return resp.status == 200
    }

    /// GET /v1/dictations?limit=5 (the menu's Recent Dictations).
    public func recentDictations(limit: Int = AppClient.recentLimit) async -> RecentDictationsAnswer {
        guard let u = try? url("\(Self.dictationsPath)?limit=\(max(1, min(20, limit)))") else { return .unreachable }
        let req = HTTPRequest(method: "GET", url: u, headers: authorised(["Accept": "application/json"]),
                              timeout: Self.healthTimeout)
        guard let resp = try? await transport.send(req) else { return .unreachable }
        return Self.classifyDictations(resp)
    }

    public static func classifyDictations(_ resp: HTTPResponse) -> RecentDictationsAnswer {
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        guard resp.status == 200 else {
            switch resp.status {
            case 401: return .failed("wrong password")
            case 404, 405: return .failed("this Whisper ASR has no dictation history yet")
            default:
                let d = errorDetail(json)
                return .failed(d.isEmpty ? "the app answered HTTP \(resp.status)" : d)
            }
        }
        guard let json, let items = json["items"] as? [Any] else { return .failed("the app's answer had no list") }
        let keep = (json["keep_history"] as? Bool) ?? true
        return .list(items: items.compactMap { ($0 as? [String: Any]).flatMap(RecentDictation.from) }, keepHistory: keep)
    }
}
