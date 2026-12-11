// P12 S4 — what the console window shows that is not drawing: the sidebar sections and their web routes (p12d-01), the
// History filter bar → `JobsQuery` + the page-side filters, and the CSV export (p12d-03). The words and rules are the web
// console's (web/src/lib/router.ts hrefFor, components/Shell.tsx TITLES, lib/history.ts, lib/search.ts, lib/models.ts).
import DictateCore
import Foundation

/// The sidebar, in order (⌘1–⌘6).
public enum ConsoleSection: Int, CaseIterable, Identifiable, Sendable {
    case transcribe, history, notes, dictation, people, system
    public var id: Int { rawValue }

    public var title: String { ["Transcribe", "History", "Notes", "Dictation", "People", "System"][rawValue] }
    /// The web top bar's crumb, without its `/ `.
    public var subtitle: String {
        ["new", "all recordings", "all notes", "every take", "who the app can name", "Machines & models · This machine"][rawValue]
    }
    /// The web console's hash route (`hrefFor`).
    public var route: String { ["#/", "#/history", "#/notes", "#/dictation", "#/people", "#/system"][rawValue] }
    /// Only History is native in S4; the rest open in the web console.
    public var isNative: Bool { self == .history }

    /// `<server>/#/<route>`.
    public func webURL(appURL: String) -> URL? { ConsoleSection.webURL(appURL: appURL, route: route) }

    /// `<server>/` + a hash route (`#/job/<id>`); nil for an address that is not http(s).
    public static func webURL(appURL: String, route: String) -> URL? {
        guard var c = URLComponents(string: appURL), c.scheme == "http" || c.scheme == "https", c.host != nil else { return nil }
        c.percentEncodedPath = "/"
        c.query = nil
        guard let base = c.url?.absoluteString else { return nil }
        return URL(string: base + route)
    }

    /// `#/job/<id>` (the job page is S5; until then a row opens there).
    public static func jobRoute(_ id: String) -> String {
        // encodeURIComponent's unreserved set (ASCII only).
        let keep = CharacterSet(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_.!~*'()")
        return "#/job/" + (id.addingPercentEncoding(withAllowedCharacters: keep) ?? id)
    }
}

/// The History filter bar (web `HistoryFilters`). Language, time and status go to the API; model and source are page-side.
public struct HistoryFilters: Equatable, Sendable {
    public var q = ""
    public var lang = ""            // "" · ar · en
    public var range = "any"        // any · 7d · 30d · 1y
    public var model = ""
    public var source = ""
    public var status = ""
    /// "Search by meaning" / "Include filtered lines": line search, which is web-only in S4.
    public var byMeaning = false
    public var filtered = false
    public init() {}

    public static let langs = [("", "All"), ("ar", "Arabic"), ("en", "English")]
    public static let ranges = [("any", "Any time"), ("7d", "Last 7 days"), ("30d", "Last 30 days"), ("1y", "Last year")]
    public static let models = [("", "Any model"), ("turbo", "Turbo"), ("large-v3", "Large-v3"), ("parakeet-v2", "Parakeet v2"),
                                ("turbo-ar", "Turbo · Arabic dialects"), ("fallback", "Fell back to Whisper"), ("other", "Other model")]
    public static let sources = [("", "Any source"), ("upload", "Upload"), ("record", "Recording"), ("call", "Call"), ("meeting", "Meeting"),
                                 ("link", "Link"), ("api", "API"), ("dictation", "Dictation")]
    public static let statuses = [("", "All statuses"), ("done", "ok"), ("failed", "failed"), ("running", "running"),
                                  ("fetching", "fetching"), ("queued", "queued"), ("cancelled", "cancelled")]

    /// Any filter set (the empty state then says *No recordings match*).
    public var isFiltered: Bool { !q.trimmingCharacters(in: .whitespaces).isEmpty || !lang.isEmpty || !model.isEmpty || !source.isEmpty || !status.isEmpty || range != "any" }

    /// `GET /api/jobs` (web `toQuery` + `jobSourceQuery`): limit 50, dictation takes hidden unless Source is Dictation.
    public func query(now: Date = Date()) -> JobsQuery {
        var j = JobsQuery()
        j.q = q
        j.language = lang
        j.status = status
        j.limit = 50
        if source == "dictation" { j.source = "dictation" } else { j.excludeSource = "dictation" }
        var d = DateComponents()
        switch range {
        case "7d": d.day = -7
        case "30d": d.day = -30
        case "1y": d.year = -1
        default: return j
        }
        let iso = ISO8601DateFormatter()
        iso.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        j.since = Calendar.current.date(byAdding: d, to: now).map(iso.string) ?? ""
        return j
    }

    /// The page-side part (web `passesLocalFilters`): source (Call = 2-channel recording, API = anything else) and model.
    public func passes(_ j: ConsoleJob) -> Bool {
        if source.isEmpty, j.source == "dictation" { return false }
        if !source.isEmpty, Self.sourceOf(j) != source { return false }
        guard !model.isEmpty else { return true }
        if model == "fallback" { return !(j.fallbackReason ?? "").isEmpty }
        if model == "other" { return Self.modelKey(j.model) == nil && !(j.model ?? "").isEmpty }
        // a mixed job (Parakeet + Large-v3) is found under both of its models
        let ran = (j.modelParts ?? []).filter { ($0.chunks ?? 0) > 0 || ($0.audioSec ?? 0) > 0 }.compactMap { Self.modelKey($0.model) }
        return (ran + [Self.modelKey(j.model)].compactMap { $0 }).contains(model)
    }

    static func sourceOf(_ j: ConsoleJob) -> String {
        switch j.source {
        case "record": j.channels == 2 ? "call" : "record"
        case "meeting", "link", "upload", "dictation": j.source
        default: "api"
        }
    }

    /// web `modelKeyOf`.
    static func modelKey(_ s: String?) -> String? {
        guard let v = s?.lowercased(), !v.isEmpty else { return nil }
        if v == "turbo-ar" || v.hasSuffix("turbo-ar") || v.contains("arabic-dialectal") { return "turbo-ar" }
        if v.contains("parakeet") { return "parakeet-v2" }
        if v.contains("turbo") { return "turbo" }
        if v.contains("large-v3") { return "large-v3" }
        return nil
    }

    /// `<server>/#/history?…` with these filters (web `historyHref`): where line search (meaning, filtered lines) runs.
    public var webRoute: String {
        let pairs = [("q", q.trimmingCharacters(in: .whitespaces)), ("lang", lang), ("range", range == "any" ? "" : range), ("model", model),
                     ("source", source), ("status", status), ("filtered", filtered ? "1" : ""), ("by", byMeaning ? "meaning" : "")]
        var c = URLComponents()
        c.queryItems = pairs.filter { !$0.1.isEmpty }.map { URLQueryItem(name: $0.0, value: $0.1) }
        let s = (c.percentEncodedQuery ?? "").replacingOccurrences(of: "+", with: "%2B")    // URLSearchParams reads "+" as a space
        return s.isEmpty ? "#/history" : "#/history?" + s
    }
}

/// The web's Export CSV (`toCsv`): same header, same columns, same quoting.
public enum HistoryCSV {
    public static let header = ["id", "created_at", "filename", "source", "audio_sec", "language", "model", "worker", "status",
                                "processing_sec", "speed_x", "segments", "error"]

    public static func make(_ jobs: [ConsoleJob]) -> String {
        func esc(_ s: String) -> String {
            s.contains(where: { $0 == "\"" || $0 == "," || $0 == "\n" }) ? "\"" + s.replacingOccurrences(of: "\"", with: "\"\"") + "\"" : s
        }
        // JS `String(n)`: 12 → "12", 12.5 → "12.5".
        // shortcut: exponent forms (1e-7, 1e21) print the Swift way, not the JS way; fine for seconds and speeds.
        func num(_ d: Double?) -> String { d.map { $0 == $0.rounded() && abs($0) < 1e15 ? String(Int($0)) : String($0) } ?? "" }
        let lines = jobs.map { j in
            [j.id, j.createdAt, j.filename, j.source, num(j.audioSec), j.language ?? "", j.model ?? "", j.workerLabel ?? "", j.status,
             num(j.processingSec), num(j.speedX), j.segmentCount.map(String.init) ?? "", j.error ?? ""].map(esc).joined(separator: ",")
        }
        return ([header.joined(separator: ",")] + lines).joined(separator: "\n")
    }

    /// `whisper-jobs-2026-11-18.csv` (the web's name; the UTC date, as `toISOString`).
    public static func fileName(now: Date = Date()) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = TimeZone(identifier: "UTC")
        f.dateFormat = "yyyy-MM-dd"
        return "whisper-jobs-\(f.string(from: now)).csv"
    }
}

public enum ConsoleTone: Sendable { case ok, warn, error, neutral }

extension ConsoleModel {
    /// `app.local` (the sidebar footer, the banners, the password sheet).
    public var host: String { ServerURL.displayHost(of: appURL) }

    /// The one toolbar capsule: `● Healthy · large-v3-turbo · mlx` (web `healthView` labels), *Not updating* while the
    /// change feed is down, the host while signing in, the pin stop or the network error.
    // shortcut: the web's model-download / setup states read as their health status here, until the System page is native.
    public var capsule: (text: String, tone: ConsoleTone) {
        switch state {
        case .certificate(.changed): return ("Certificate changed", .error)
        case .unreachable: return ("Can't reach \(host)", .warn)
        case .starting: return ("Starting…", .warn)                         // p12w-5 a
        case .notSetUp: return ("Not set up", .error)                       // p12w-5 endings
        case .cannotStart, .startFailed: return ("Can't start", .warn)
        case .noAnswer: return ("Can't reach this Mac's server", .warn)
        case .connecting, .needsPassword, .certificate, .serverOlder:
            return (host, .neutral)
        case .connected, .serverNewer:
            guard !savedMode else { return ("Can't reach \(host)", .warn) }     // saved copies: the server is still away
            guard feedLive else { return ("Not updating", .neutral) }
            guard let h = health else { return (host, .neutral) }
            let (word, tone): (String, ConsoleTone) = h.error == "worker_auth" ? ("Worker auth failed", .error)
                : h.status == "healthy" ? ("Healthy", .ok) : h.status == "degraded" ? ("Degraded", .warn) : ("Worker offline", .error)
            return ([word, model, h.worker?.device].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "), tone)
        }
    }

    /// The model the worker has (sidebar footer and capsule).
    public var model: String? { health?.worker?.loadedModel ?? health?.worker?.model }

    /// The sidebar footer's second line: `Connected · large-v3-turbo`.
    public var footer: String {
        switch state {
        case .connected, .serverNewer: return savedMode ? "Saved copies" : (["Connected"] + [model].compactMap { $0 }).joined(separator: " · ")
        case .connecting: return "Connecting…"
        case .unreachable: return "Can't reach"
        default: return "Not connected"
        }
    }
}

/// Download .txt (p12d-03): `<file name without its extension>.txt` in `dir`, ` 2`, ` 3`… when taken (never overwrites).
public enum HistoryFiles {
    public static func freeURL(in dir: URL, name: String, ext: String, exists: (String) -> Bool = { FileManager.default.fileExists(atPath: $0) }) -> URL {
        var stem = (name as NSString).deletingPathExtension.replacingOccurrences(of: "/", with: "-").replacingOccurrences(of: ":", with: "-")
        if stem.trimmingCharacters(in: .whitespaces).isEmpty || stem.hasPrefix(".") { stem = "transcript" + stem }
        var url = dir.appendingPathComponent("\(stem).\(ext)")
        var n = 2
        while exists(url.path) {
            url = dir.appendingPathComponent("\(stem) \(n).\(ext)")
            n += 1
        }
        return url
    }
}
