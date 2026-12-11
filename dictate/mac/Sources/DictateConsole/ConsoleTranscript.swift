// P12 N2 — the transcript page's words (p12d-04), as the web console writes them (web/src/lib/format.ts fmtChip,
// transcriptText, transcriptWithTimestamps; components/Transcript.tsx activeIndex).
import DictateCore
import Foundation

extension ConsoleSegment {
    /// The speaker's display name (web `whoOf`): a found speaker's name, else the call side ("You" / "Others"), else "".
    public var who: String {
        if let n = speakerName, !n.isEmpty { return n }
        return speaker == "you" ? "You" : speaker == "others" ? "Others" : ""
    }
    /// This Mac's side of a call: the right-hand bubble, no name.
    public var isYou: Bool { speakerKey == "you" || (speakerKey == nil && speaker == "you") }
}

public enum Transcript {
    /// `00:06`, `1:02:03` (web `fmtChip`).
    public static func chip(_ sec: Double) -> String {
        let t = Int(max(0, sec.isFinite ? sec : 0))
        let h = t / 3600, m = t % 3600 / 60, s = t % 60
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, s) : String(format: "%02d:%02d", m, s)
    }

    /// Copy text: `Alex: ` at each speaker change (same as the .txt export).
    public static func text(_ segs: [ConsoleSegment]) -> String {
        var prev = ""
        return segs.map { s in
            let tag = !s.who.isEmpty && s.who != prev ? "\(s.who): " : ""
            prev = s.who
            return tag + s.text.trimmingCharacters(in: .whitespacesAndNewlines)
        }.joined(separator: "\n")
    }

    /// Copy with timestamps: `[00:06] Alex: …` on every line.
    public static func withTimestamps(_ segs: [ConsoleSegment]) -> String {
        segs.map { "[\(chip($0.start))] \($0.who.isEmpty ? "" : "\($0.who): ")\($0.text.trimmingCharacters(in: .whitespacesAndNewlines))" }
            .joined(separator: "\n")
    }

    /// The line playing at `t`: the last one that started (web `activeIndex`); nil before the first.
    public static func playing(_ segs: [ConsoleSegment], at t: Double) -> Int? {
        segs.lastIndex { $0.start <= t + 0.05 }
    }

    /// The name colour of each other speaker (0, 1, 2, then round again) in order of first appearance; keyed by `speakerKey`
    /// (or the name for a call side without one).
    public static func colours(_ segs: [ConsoleSegment]) -> [String: Int] {
        var out: [String: Int] = [:]
        for s in segs where !s.isYou && !s.who.isEmpty {
            let k = s.speakerKey ?? s.who
            if out[k] == nil { out[k] = out.count % 3 }
        }
        return out
    }
}

extension ConsoleJob {
    /// The header's status word, leading the meta line (web `JobHeader`: text and colour, never colour alone).
    public var statusLead: String {
        switch status {
        case "done": "✓ Done"
        case "running": "● Running"
        case "fetching": "● Fetching"
        case "queued": "Queued · #" + (queuePosition.map(String.init) ?? "?")
        case "failed": "✗ Failed"
        default: "Cancelled"
        }
    }

    /// The rest of the meta line: length · language · segments (done) · date · on <worker> · model.
    public var metaParts: [String] {
        var p: [String] = []
        if let s = audioSec, s.isFinite { p.append(s < 60 ? String(format: "%.1f s", s) : duration) }
        if languageWord != "—" { p.append(languageWord) }
        if status == "done", let n = segmentCount { p.append("\(n) \(n == 1 ? "segment" : "segments")") }
        p.append(dateLabel())
        if let w = workerLabel, !w.isEmpty, status != "queued" { p.append("on \(w)") }
        if modelWord != "—" { p.append(modelWord) }
        return p
    }
}
