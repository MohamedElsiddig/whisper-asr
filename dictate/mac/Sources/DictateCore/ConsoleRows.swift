// P12 S4 — the words of a History row, as the web console writes them (web/src/pages/History.tsx, lib/format.ts, lib/history.ts,
// lib/meetings.ts, lib/models.ts). Vectors: dictate/testdata/console/history.json.
import Foundation

extension ConsoleJob {
    /// A meeting shows its title; the file name moves to the sub-line.
    public var title: String { meeting?.title.flatMap { $0.isEmpty ? nil : $0 } ?? filename }

    /// Under the title of a meeting row: `Zoom · 3 attendees · 2 open action items · file.wav` (nil for a plain recording).
    public var subLine: String? {
        guard let m = meeting else { return nil }
        let platforms = ["teams": "Teams", "meet": "Google Meet", "zoom": "Zoom", "webex": "Webex", "facetime": "FaceTime", "other": "Other"]
        func plural(_ n: Int, _ one: String) -> String { "\(n) \(n == 1 ? one : one + "s")" }
        let open = m.openActionItems ?? 0
        let parts = [m.platform.flatMap { platforms[$0] }, plural(m.attendees ?? 0, "attendee"),
                     open > 0 ? plural(open, "open action item") : "no action items", filename]
        return parts.compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · ")
    }

    /// `mm:ss.s` or `h:mm:ss.s`; `—` when unknown.
    public var duration: String {
        guard let sec = audioSec, sec.isFinite else { return "—" }
        let tenths = Int((sec * 10).rounded())
        let h = tenths / 36000, m = tenths % 36000 / 600, s = Double(tenths % 600) / 10
        let ss = String(format: "%04.1f", s)
        return h > 0 ? "\(h):" + String(format: "%02d", m) + ":" + ss : String(format: "%02d", m) + ":" + ss
    }

    /// `9 Nov 14:05` in `zone` (the Mac's own by default); `—` when the date does not parse.
    public func dateLabel(in zone: TimeZone = .current) -> String {
        let frac = ISO8601DateFormatter()
        frac.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        guard let d = frac.date(from: createdAt) ?? ISO8601DateFormatter().date(from: createdAt) else { return "—" }
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.timeZone = zone
        f.dateFormat = "d MMM HH:mm"
        return f.string(from: d)
    }

    /// Upload, Recording, Call, Meeting, Link, API, Dictation.
    public var sourceWord: String {
        switch source {
        case "record": channels == 2 ? "Call" : "Recording"
        case "meeting": "Meeting"
        case "link": "Link"
        case "upload": "Upload"
        case "dictation": "Dictation"
        default: "API"
        }
    }

    /// `1.5×` once done, else `—`.
    public var speed: String {
        guard status == "done", let x = speedX, x.isFinite else { return "—" }
        return String(format: "%.1f×", x)
    }

    /// ok · failed · running · 40% · fetching · queued · #2 · cancelled (a failed job's reason is `error`).
    public var statusWord: String {
        switch status {
        case "done": "ok"
        case "running": "running · \(Int(((progress ?? 0) * 100).rounded()))%"
        case "queued": "queued" + (queuePosition.map { $0 > 0 ? " · #\($0)" : "" } ?? "")
        default: status
        }
    }

    /// The Language column (`Arabic (ar)`, `English (en) (auto-detected)`, `No speech`, …).
    public var languageWord: String {
        func label(_ c: String) -> String {
            ["ar": "Arabic", "en": "English", "auto": "Auto"][c] ?? Locale(identifier: "en").localizedString(forLanguageCode: c) ?? c.uppercased()
        }
        func name(_ c: String?) -> String { c.flatMap { $0.isEmpty ? nil : "\(label($0)) (\($0))" } ?? "—" }
        let req = languageReq ?? "auto"
        if status == "done", segmentCount == 0 { return "No speech" }
        if status == "fetching", language == nil { return req == "auto" ? "Auto" : name(req) }
        if let l = language, !l.isEmpty {
            if languageSource == "model" { return "\(label(l)) (set by the model)" }
            if languageSource == "detected" { return "\(label(l)) (auto-detected)" + (languageConfidence == "unsure" ? " · unsure" : "") }
            return name(l)
        }
        if req == "auto" { return status == "running" ? "detecting language…" : status == "queued" ? "auto language" : "—" }
        return name(req)
    }

    /// Turbo, Large-v3, Parakeet v2, `Parakeet v2 + Large-v3` for a job that ran on both; the raw name for another model; `—`.
    public var modelWord: String {
        func key(_ s: String?) -> (order: Int, label: String)? {
            guard let v = s?.lowercased(), !v.isEmpty else { return nil }
            if v == "turbo-ar" || v.hasSuffix("turbo-ar") || v.contains("arabic-dialectal") { return (1, "Whisper Turbo · Arabic dialects") }
            if v.contains("parakeet") { return (0, "Parakeet v2") }
            if v.contains("turbo") { return (1, "Turbo") }
            if v.contains("large-v3") { return (1, "Large-v3") }
            return nil
        }
        var seen: [(order: Int, label: String)] = []
        for k in (modelParts ?? []).compactMap({ key($0.model) }) where !seen.contains(where: { $0.label == k.label }) { seen.append(k) }
        if seen.count > 1 { return seen.sorted { $0.order < $1.order }.map(\.label).joined(separator: " + ") }
        return key(model)?.label ?? model.flatMap { $0.isEmpty ? nil : $0 } ?? "—"
    }
}
