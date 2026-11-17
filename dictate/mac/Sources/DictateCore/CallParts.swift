// Whisper Dictate (macOS) — P5 S4: a call on disk. `calls/<id>/part-001.wav …` (stereo 16 kHz s16, L = You (mic),
// R = Others (the app's audio), a new part every 10 minutes) and `call.json` {call_id, started_at, app, event, marks}.
// Files 0600, folders 0700. A part's header is fixed when it closes; a crash leaves a stale header, so every length
// is read from the file size (`pcmBytes`) and the upload writes one fresh header.
import Foundation

public struct CallMeta: Codable, Equatable, Sendable {
    public struct Mark: Codable, Equatable, Sendable {
        public var t: Double
        public var note: String
        public init(t: Double, note: String = "") { self.t = t; self.note = note }
    }
    public var callId: String
    /// ISO 8601 with the local offset (the upload's `recorded_at`).
    public var startedAt: String
    /// `MeetingApp.id`; nil = all system audio / a manual call.
    public var app: String?
    public var event: MeetingEvent?
    public var marks: [Mark]
}

public enum CallStore {
    public static let headerBytes = 44
    public static let frameBytes = 4
    /// 10 minutes of stereo 16 kHz s16.
    public static let partBytes = 600 * WAV.sampleRate * frameBytes
    public static var root: String {
        let r = DictatePaths.failedTakeDir + "/calls"
        try? FileManager.default.createDirectory(atPath: r, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
        return r
    }

    /// A call id is a folder name (`c<epoch>`): never a path.
    public static func isValid(_ id: String) -> Bool {
        !id.isEmpty && id.count <= 64 && id.allSatisfy { $0.isASCII && ($0.isLetter || $0.isNumber || $0 == "-" || $0 == "_") }
    }
    public static func dir(_ id: String, root: String = root) -> String { root + "/" + id }

    static let lock = NSLock()

    public static func iso(_ d: Date) -> String {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        f.timeZone = .current
        return f.string(from: d)
    }

    static func coders() -> (JSONEncoder, JSONDecoder) {
        let e = JSONEncoder(), d = JSONDecoder()
        e.keyEncodingStrategy = .convertToSnakeCase
        e.outputFormatting = [.sortedKeys, .prettyPrinted]
        d.keyDecodingStrategy = .convertFromSnakeCase
        return (e, d)
    }

    public static func meta(_ dir: String) -> CallMeta? {
        guard let data = FileManager.default.contents(atPath: dir + "/call.json") else { return nil }
        return try? coders().1.decode(CallMeta.self, from: data)
    }

    /// Read-modify-write `call.json` (the writer queue adds marks while the app adds the calendar event).
    public static func update(_ dir: String, _ change: (inout CallMeta) -> Void) throws(DictateError) {
        lock.lock(); defer { lock.unlock() }
        guard var m = meta(dir) else { throw .recorderFailed(detail: "call.json is missing in \(dir)") }
        change(&m)
        try write(m, dir)
    }

    static func write(_ m: CallMeta, _ dir: String) throws(DictateError) {
        do {
            try AtomicFile.write(try coders().0.encode(m), to: dir + "/call.json")
        } catch {
            throw .recorderFailed(detail: "cannot write call.json: \(error)")
        }
    }

    /// The part files of a call, in order.
    public static func parts(_ dir: String) -> [URL] {
        let names = (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []
        return names.filter { $0.hasPrefix("part-") && $0.hasSuffix(".wav") }.sorted().map { URL(fileURLWithPath: dir + "/" + $0) }
    }

    /// Audio bytes in a part, from its size (a crashed part's header says 0): whole frames only.
    public static func pcmBytes(_ url: URL) -> Int {
        let size = ((try? FileManager.default.attributesOfItem(atPath: url.path))?[.size] as? Int) ?? 0
        return max(0, size - headerBytes) / frameBytes * frameBytes
    }

    /// Calls left on disk (upload failed, or the app quit / crashed mid-call), oldest first.
    public static func pending(root: String = root) -> [PendingCall] {
        let ids = (try? FileManager.default.contentsOfDirectory(atPath: root)) ?? []
        let rows: [PendingCall] = ids.filter(isValid).compactMap { id in
            let d = dir(id, root: root)
            let p = parts(d)
            guard p.contains(where: { pcmBytes($0) > 0 }) else { return nil }
            let m = meta(d)
            let started = m.flatMap { ISO8601DateFormatter().date(from: $0.startedAt) }
                ?? ((try? FileManager.default.attributesOfItem(atPath: d))?[.modificationDate] as? Date) ?? Date(timeIntervalSince1970: 0)
            let size = p.reduce(Int64(0)) { $0 + Int64(pcmBytes($1) + headerBytes) }
            return PendingCall(id: id, title: m?.event?.title, appName: m?.app.flatMap { MeetingApps.app(id: $0)?.name },
                               startedAt: started, size: size)
        }
        return rows.sorted { $0.startedAt < $1.startedAt }
    }

    public static func delete(_ id: String, root: String = root) {
        if isValid(id) { try? FileManager.default.removeItem(atPath: dir(id, root: root)) }
    }
}

/// Writes one call's parts. Used from one queue (the capture's writer queue); not thread-safe.
public final class CallPartsWriter {
    private let dir: String
    private let partBytes: Int
    private var handle: FileHandle? = nil
    private var written = 0
    public private(set) var partCount = 0

    /// Creates `dir` (0700) and `call.json` unless the app already wrote it. `partBytes` is injectable for tests.
    public init(dir: String, app: String?, now: Date = Date(), partBytes: Int = CallStore.partBytes) throws(DictateError) {
        self.dir = dir
        self.partBytes = max(CallStore.frameBytes, partBytes / CallStore.frameBytes * CallStore.frameBytes)
        do { try AtomicFile.ensureDirectory(dir) } catch { throw .recorderFailed(detail: "\(error)") }
        if CallStore.meta(dir) == nil {
            CallStore.lock.lock(); defer { CallStore.lock.unlock() }
            try CallStore.write(CallMeta(callId: (dir as NSString).lastPathComponent, startedAt: CallStore.iso(now),
                                         app: app, event: nil, marks: []), dir)
        }
        partCount = CallStore.parts(dir).count         // resuming a folder never overwrites an older part
    }

    /// `you` and `others` are 16 kHz mono; the shorter one sets the length (the capture feeds equal counts).
    public func append(you: [Int16], others: [Int16]) throws(DictateError) {
        let n = min(you.count, others.count)
        var i = 0
        while i < n {
            if handle == nil { try openPart() }
            let room = (partBytes - written) / CallStore.frameBytes
            let take = min(room, n - i)
            var pcm = [Int16](repeating: 0, count: take * 2)
            for k in 0..<take { pcm[2 * k] = you[i + k].littleEndian; pcm[2 * k + 1] = others[i + k].littleEndian }
            try put(pcm.withUnsafeBytes { Data($0) })
            i += take
            if written >= partBytes { try closePart() }
        }
    }

    public func close() throws(DictateError) { try closePart() }

    private func put(_ data: Data) throws(DictateError) {
        do { try handle?.write(contentsOf: data) } catch { throw .recorderFailed(detail: "cannot write the call audio: \(error.localizedDescription)") }
        written += data.count
    }

    private func openPart() throws(DictateError) {
        partCount += 1
        let path = dir + "/" + String(format: "part-%03d.wav", partCount)
        let fd = open(path, O_RDWR | O_CREAT | O_EXCL, 0o600)
        guard fd >= 0 else { throw .recorderFailed(detail: "cannot create \(path): \(String(cString: strerror(errno)))") }
        handle = FileHandle(fileDescriptor: fd, closeOnDealloc: true)
        written = 0
        try put(WAV.header(dataBytes: 0, channels: 2))
        written = 0
    }

    private func closePart() throws(DictateError) {
        guard let h = handle else { return }
        handle = nil
        do {
            try h.seek(toOffset: 0)
            try h.write(contentsOf: WAV.header(dataBytes: UInt32(written), channels: 2))
            try h.close()
        } catch { throw .recorderFailed(detail: "cannot finish the call audio: \(error.localizedDescription)") }
    }
}
