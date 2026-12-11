// P12 N3 (plan §5.3) — saved copies: the raw JSON of the first History page and of the 50 most recently opened jobs, one folder
// per server origin. Read only when the server is unreachable. No audio, ever. Best effort: a failed write is not an error for
// the window (the copy is an extra), so writes answer true/false and nothing throws.
import CryptoKit
import DictateCore
import Foundation

public struct ConsoleCache: Sendable {
    public static let maxJobs = 50
    public static var defaultRoot: String { DictatePaths.home + "/Library/Application Support/Whisper Dictate/console-cache" }

    let root: String
    let dir: String

    public init(root: String = defaultRoot, origin: String) {
        self.root = root
        dir = root + "/" + SHA256.hash(data: Data(origin.utf8)).map { String(format: "%02x", $0) }.joined()
    }

    /// Job ids come from the server: only plain names become file names (no `/`, bounded; dots are fine inside `job-<id>.json`).
    static func safe(_ id: String) -> Bool {
        (1...64).contains(id.utf8.count) && id.utf8.allSatisfy { ($0 >= 48 && $0 <= 57) || ($0 >= 65 && $0 <= 90) || ($0 >= 97 && $0 <= 122) || $0 == 46 || $0 == 45 || $0 == 95 }
    }

    private func path(_ id: String) -> String { dir + "/job-" + id + ".json" }

    /// The saved History without the jobs the server's retention has deleted by now (by the job's own date, last known window).
    public func jobs() -> Data? {
        guard let data = FileManager.default.contents(atPath: dir + "/jobs.json") else { return nil }
        guard let days = retentionDays, var o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any],
              let items = o["items"] as? [[String: Any]] else { return data }
        let kept = items.filter { !Self.expired($0, days) }
        guard kept.count < items.count else { return data }
        o["items"] = kept
        return (try? JSONSerialization.data(withJSONObject: o)) ?? data
    }

    public func job(_ id: String) -> Data? {
        guard Self.safe(id), let data = FileManager.default.contents(atPath: path(id)) else { return nil }
        return expired(data) ? nil : data
    }

    /// This job has a saved copy: History rows in saved mode, per cell redraw, so no read (expired rows are already out of `jobs()`).
    public func has(_ id: String) -> Bool { Self.safe(id) && FileManager.default.fileExists(atPath: path(id)) }

    /// The History file exists (no read).
    public var hasJobs: Bool { FileManager.default.fileExists(atPath: dir + "/jobs.json") }

    /// The server's last known `transcript_retention_days`, kept beside the copies for the offline read (nil = keep).
    private var retentionDays: Int? {
        FileManager.default.contents(atPath: dir + "/retention").flatMap { Int(String(decoding: $0, as: UTF8.self)) }
    }

    private func setRetention(_ days: Int?) {
        if let days { _ = try? AtomicFile.write(Data(String(days).utf8), to: dir + "/retention") } else { try? FileManager.default.removeItem(atPath: dir + "/retention") }
    }

    /// The server's rule: `COALESCE(finished_at, created_at)` older than the window.
    private static func expired(_ o: [String: Any], _ days: Int) -> Bool {
        guard days >= 0, let s = (o["finished_at"] as? String) ?? (o["created_at"] as? String) else { return false }
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        guard let d = f.date(from: s) ?? ISO8601DateFormatter().date(from: s) else { return false }
        return d <= Date().addingTimeInterval(-Double(days) * 86400)
    }

    private func expired(_ data: Data) -> Bool {
        guard let days = retentionDays, let o = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else { return false }
        return Self.expired(o, days)
    }

    /// `retentionDays`: the server's `transcript_retention_days` (nil = keep); older copies go before this write.
    @discardableResult
    public func saveJobs(_ data: Data, retentionDays: Int?) -> Bool {
        guard (try? AtomicFile.write(data, to: dir + "/jobs.json")) != nil else { return false }
        setRetention(retentionDays)
        prune()
        return true
    }

    @discardableResult
    public func saveJob(_ id: String, _ data: Data, retentionDays: Int?) -> Bool {
        guard Self.safe(id) else { return false }
        guard (try? AtomicFile.write(data, to: path(id))) != nil else { return false }
        setRetention(retentionDays)
        prune()
        let fm = FileManager.default
        let names = ((try? fm.contentsOfDirectory(atPath: dir)) ?? []).filter { $0.hasPrefix("job-") }
        if names.count > Self.maxJobs {
            let newestFirst = names.sorted { (date($0), $1) > (date($1), $0) }
            for n in newestFirst.dropFirst(Self.maxJobs) { try? fm.removeItem(atPath: dir + "/" + n) }
        }
        return true
    }

    /// A `job_deleted` event, or a 404.
    public func remove(_ id: String) { if Self.safe(id) { try? FileManager.default.removeItem(atPath: path(id)) } }

    /// This origin's whole folder (Forget server / server change).
    public func removeAll() { try? FileManager.default.removeItem(atPath: dir) }

    /// Every other origin's folder: the server changed (the app's settings save, and every healthy connect).
    public func removeOthers() {
        let mine = (dir as NSString).lastPathComponent
        for n in (try? FileManager.default.contentsOfDirectory(atPath: root)) ?? [] where n != mine {
            try? FileManager.default.removeItem(atPath: root + "/" + n)
        }
    }

    private func date(_ name: String) -> Date {
        ((try? FileManager.default.attributesOfItem(atPath: dir + "/" + name))?[.modificationDate] as? Date) ?? .distantPast
    }

    /// Expired copies go (the read path hides them too; this frees the disk).
    private func prune() {
        for n in (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? [] where n.hasPrefix("job-") && n.hasSuffix(".json") {
            if let data = FileManager.default.contents(atPath: dir + "/" + n), expired(data) { try? FileManager.default.removeItem(atPath: dir + "/" + n) }
        }
    }
}
