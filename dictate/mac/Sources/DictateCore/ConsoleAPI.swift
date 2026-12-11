// P12 — the desktop app's own `/api` client (docs/API-CONTRACT.md "P12 / Native clients"): the same `/api` routes as the web
// console, HTTP Basic with the console password, no `Origin` header, `X-Client-Id` on writes. Models mirror only the
// fields G0 (health, settings) and G1 (History) read. Behaviour vectors: dictate/testdata/console/history.json.
import Foundation

/// A request that did not give data. The HTTP status is a typed value, never parsed from text.
public enum ConsoleError: Error, Equatable, Sendable {
    case http(status: Int, retryAfter: Int?)
    case certificate(CertificateIssue)
    /// The console password would cross plain http to another machine (or an SSE address that is not https / this Mac).
    case blocked(origin: String)
    case unreachable(String)
    case badReply(String)

    public var status: Int? { if case let .http(s, _) = self { return s }; return nil }

    init(_ e: TransportError) {
        switch e.stop {
        case let .certificate(issue)?: self = .certificate(issue)
        case let .plainPassword(origin)?: self = .blocked(origin: origin)
        case nil: self = .unreachable(e.description)
        }
    }
}

public struct ConsoleHealth: Decodable, Equatable, Sendable {
    public struct App: Decodable, Equatable, Sendable { public var version: String?; public var api: Int? }
    public struct Worker: Decodable, Equatable, Sendable {
        public var online: Bool?; public var device: String?; public var model: String?; public var loadedModel: String?
    }
    public struct Queue: Decodable, Equatable, Sendable { public var waiting: Int?; public var running: Int? }
    public struct Limits: Decodable, Equatable, Sendable { public var maxUploadMb: Int? }
    public var status: String
    public var error: String?
    public var app: App?
    public var worker: Worker?
    public var queue: Queue?
    public var limits: Limits?
    /// The boolean flags of `features` (other kinds of value are left out).
    public var features: [String: Bool]

    private enum Keys: String, CodingKey { case status, error, app, worker, queue, limits, features }
    private struct Flag: Decodable { let on: Bool?; init(from d: any Decoder) throws { on = try? d.singleValueContainer().decode(Bool.self) } }

    public init(from d: any Decoder) throws {
        let c = try d.container(keyedBy: Keys.self)
        status = (try? c.decode(String.self, forKey: .status)) ?? ""
        error = try? c.decode(String.self, forKey: .error)
        app = try? c.decode(App.self, forKey: .app)
        worker = try? c.decode(Worker.self, forKey: .worker)
        queue = try? c.decode(Queue.self, forKey: .queue)
        limits = try? c.decode(Limits.self, forKey: .limits)
        features = ((try? c.decode([String: Flag].self, forKey: .features)) ?? [:]).compactMapValues(\.on)
    }
}

public struct ConsoleSettings: Decodable, Equatable, Sendable {
    public var accessPasswordSet: Bool?
    public var defaultLanguage: String?
    /// null = keep transcripts for ever.
    public var transcriptRetentionDays: Int?
}

public struct ConsoleJob: Decodable, Equatable, Sendable, Identifiable {
    public struct Meeting: Decodable, Equatable, Sendable {
        public var id: String?; public var title: String?; public var platform: String?
        public var attendees: Int?; public var openActionItems: Int?
    }
    public struct ModelPart: Decodable, Equatable, Sendable { public var model: String?; public var chunks: Int?; public var audioSec: Double? }
    public var id: String
    public var filename: String
    public var source: String
    public var audioSec: Double?
    public var languageReq: String?
    public var language: String?
    public var languageSource: String?
    public var languageConfidence: String?
    public var status: String
    public var progress: Double?
    public var queuePosition: Int?
    public var error: String?
    public var createdAt: String
    public var speedX: Double?
    public var segmentCount: Int?
    public var audioAvailable: Bool?
    public var channels: Int?
    public var model: String?
    public var modelParts: [ModelPart]?
    /// Set when Parakeet was asked for and Whisper ran (some of) it (the Model filter's "Fell back to Whisper").
    public var fallbackReason: String?
    /// The CSV export's columns.
    public var workerLabel: String?
    public var processingSec: Double?
    /// Absent on an older server and on SSE `job` events.
    public var meeting: Meeting?
}

/// One transcript line of `GET /api/jobs/{id}`. `speaker` is the two-channel call side ("you" | "others"); `speakerKey` /
/// `speakerName` ("s1"…) appear once speakers were found.
public struct ConsoleSegment: Decodable, Equatable, Sendable {
    public var idx: Int
    public var start: Double
    public var end: Double
    public var text: String
    public var speaker: String?
    public var speakerKey: String?
    public var speakerName: String?
}

/// An owner mark: a note at `t` seconds.
public struct ConsoleMark: Decodable, Equatable, Sendable { public var t: Double; public var note: String }

/// `GET /api/jobs/{id}`: the job fields (`job.meeting` has the title) plus what the transcript page shows.
public struct JobDetail: Decodable, Equatable, Sendable {
    public var job: ConsoleJob
    public var segments: [ConsoleSegment]
    public var marks: [ConsoleMark]

    private enum Keys: String, CodingKey { case segments, marks }
    public init(from d: any Decoder) throws {
        job = try ConsoleJob(from: d)
        let c = try d.container(keyedBy: Keys.self)
        segments = try c.decodeIfPresent([ConsoleSegment].self, forKey: .segments) ?? []
        marks = try c.decodeIfPresent([ConsoleMark].self, forKey: .marks) ?? []
    }
}

/// A downloaded export: the bytes and the server's file name (`Content-Disposition`; nil when it sent none).
public struct ConsoleExport: Equatable, Sendable { public var data: Data; public var fileName: String? }

public struct JobPage: Decodable, Equatable, Sendable {
    public var items: [ConsoleJob]
    public var nextCursor: String?
}

/// The History filters of `GET /api/jobs`; an empty string / 0 is "not set".
public struct JobsQuery: Equatable, Sendable {
    public var q = "", status = "", language = "", since = "", source = "", excludeSource = "", cursor = ""
    public var limit = 0
    public init() {}

    /// Same names and order as the web's `jobsQueryString`; `q` is trimmed.
    public var items: [URLQueryItem] {
        let pairs: [(String, String)] = [("q", q.trimmingCharacters(in: .whitespacesAndNewlines)), ("status", status),
                                         ("language", language), ("since", since), ("limit", limit > 0 ? String(limit) : ""),
                                         ("cursor", cursor), ("source", source), ("exclude_source", excludeSource)]
        return pairs.filter { !$0.1.isEmpty }.map { URLQueryItem(name: $0.0, value: $0.1) }
    }
}

public struct ConsoleAPI: Sendable {
    /// The `/api` surface this app is built for; the server says its own in `GET /api/health` → `app.api` (gap P12-G1).
    public static let consoleAPI = 1
    public static let timeout: TimeInterval = 15

    public let appURL: String
    public let password: String
    /// Sent as `X-Client-Id` on writes so the console can skip its own change events (`[A-Za-z0-9._-]{1,64}`).
    public let clientID: String
    let transport: any HTTPTransport

    public init(appURL: String, password: String = "", allowPlainPassword: String = "", clientID: String,
                transport: any HTTPTransport = URLSessionTransport.shared) {
        self.appURL = appURL
        self.password = password
        self.clientID = clientID
        self.transport = SecretGate(inner: transport,
                                    blocked: ServerURL.passwordBlocked(appURL: appURL, credential: CredentialKind.of(secret: password),
                                                                      allowPlainPassword: allowPlainPassword),
                                    origin: ServerURL.origin(of: appURL) ?? appURL)
    }

    /// `Authorization` for this password (any username, as the server accepts); nil when there is none (an open server).
    public var authorization: String? {
        password.isEmpty ? nil : "Basic " + Data("dictate:\(password)".utf8).base64EncodedString()
    }

    /// The address of a route; the query is built from `URLQueryItem`s, never concatenated.
    public func url(_ path: String, _ items: [URLQueryItem] = []) throws(ConsoleError) -> URL {
        guard var c = URLComponents(string: appURL), c.scheme == "http" || c.scheme == "https", c.host != nil else {
            throw .unreachable("APP_URL is not a valid address")
        }
        c.percentEncodedPath = path
        if !items.isEmpty {
            c.queryItems = items
            // URLComponents leaves "+" as it is, which a server reads as a space.
            c.percentEncodedQuery = c.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        }
        guard let u = c.url else { throw .unreachable("APP_URL is not a valid address") }
        return u
    }

    static func segment(_ id: String) -> String {
        id.addingPercentEncoding(withAllowedCharacters: CharacterSet.urlPathAllowed.subtracting(CharacterSet(charactersIn: "/"))) ?? id
    }

    func send(_ method: String, _ path: String, _ items: [URLQueryItem] = []) async throws(ConsoleError) -> Data {
        try await request(method, path, items).body
    }

    func request(_ method: String, _ path: String, _ items: [URLQueryItem] = [], headers extra: [String: String] = [:], accept: String = "application/json") async throws(ConsoleError) -> HTTPResponse {
        var headers = ["Accept": accept].merging(extra) { _, new in new }
        if let authorization { headers["Authorization"] = authorization }
        if method != "GET" { headers["X-Client-Id"] = clientID }
        let req = HTTPRequest(method: method, url: try url(path, items), headers: headers, timeout: Self.timeout)
        let r: HTTPResponse
        do { r = try await transport.send(req) } catch { throw ConsoleError(error) }
        guard (200..<300).contains(r.status) else {
            throw .http(status: r.status, retryAfter: r.header("Retry-After").flatMap { Int($0) })
        }
        return r
    }

    public static func decode<T: Decodable>(_ data: Data) throws(ConsoleError) -> T {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        do { return try d.decode(T.self, from: data) } catch { throw .badReply(String(describing: T.self)) }
    }

    public func health() async throws(ConsoleError) -> ConsoleHealth { try Self.decode(await send("GET", "/api/health")) }
    public func settings() async throws(ConsoleError) -> ConsoleSettings { try Self.decode(await send("GET", "/api/settings")) }
    public func jobs(_ q: JobsQuery = JobsQuery()) async throws(ConsoleError) -> JobPage {
        try Self.decode(await jobsRaw(q))
    }
    /// The answers' own bytes: the saved copies keep them as they came.
    public func jobsRaw(_ q: JobsQuery = JobsQuery()) async throws(ConsoleError) -> Data { try await send("GET", "/api/jobs", q.items) }
    public func jobRaw(_ id: String) async throws(ConsoleError) -> Data { try await send("GET", "/api/jobs/\(Self.segment(id))") }
    public func retry(_ id: String) async throws(ConsoleError) -> ConsoleJob {
        try Self.decode(await send("POST", "/api/jobs/\(Self.segment(id))/retry"))
    }
    public func delete(_ id: String) async throws(ConsoleError) {
        _ = try await send("DELETE", "/api/jobs/\(Self.segment(id))")
    }
    public func job(_ id: String) async throws(ConsoleError) -> JobDetail { try Self.decode(await jobRaw(id)) }

    /// `format`: txt, srt, vtt or json. `timestamps` only changes the .txt.
    public func export(_ id: String, _ format: String, timestamps: Bool = false) async throws(ConsoleError) -> ConsoleExport {
        let r = try await request("GET", "/api/jobs/\(Self.segment(id))/export.\(format)", timestamps ? [URLQueryItem(name: "timestamps", value: "1")] : [])
        return ConsoleExport(data: r.body, fileName: r.header("Content-Disposition").flatMap(Self.fileName))
    }

    /// `filename*=UTF-8''…` when there is one, else `filename="…"`.
    static func fileName(_ disposition: String) -> String? {
        for key in ["filename*=UTF-8''", "filename=\""] {
            guard let r = disposition.range(of: key) else { continue }
            let rest = disposition[r.upperBound...].prefix { $0 != "\"" && $0 != ";" }
            return key.hasPrefix("filename*") ? String(rest).removingPercentEncoding : String(rest)
        }
        return nil
    }

    /// Our temp files start with this (the model sweeps stale ones at start).
    public static let audioPrefix = "whisper-audio-"
    static let audioExt = ["audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/mpeg": "mp3", "audio/wav": "wav", "audio/x-wav": "wav",
                           "audio/webm": "webm", "audio/ogg": "ogg", "audio/flac": "flac"]

    /// The job's audio in a 0600 file in `dir` (P12-G2 (a): AVPlayer cannot use Basic + the pinned certificate, so the bytes come
    /// over this transport and the player opens the file; the caller deletes it). Fetched in `chunk` byte Range requests, so
    /// nothing bigger than a chunk is in memory and the transport's reply cap never truncates it. 410 = the retention policy
    /// deleted the audio. A failed download leaves no file.
    /// shortcut: a server that ignores Range (a plain 200) is read whole, so the reply cap applies (4 MB) and a cut reply is refused; ours honours Range.
    public func audio(_ id: String, fileName: String? = nil, in dir: URL = FileManager.default.temporaryDirectory, chunk: Int = 2 << 20,
                      maxBytes: Int = 512 << 20) async throws(ConsoleError) -> URL {
        // AVPlayer sniffs the type from the extension, so the file needs the right one: from the first reply's Content-Type, else the job's file name.
        var file = dir.appendingPathComponent(Self.audioPrefix + UUID().uuidString)
        guard FileManager.default.createFile(atPath: file.path, contents: nil, attributes: [.posixPermissions: 0o600]) else {
            throw .unreachable("cannot write the audio to \(dir.path)")
        }
        var done = false
        defer { if !done { try? FileManager.default.removeItem(at: file) } }
        do {
            let out = try FileHandle(forWritingTo: file)
            defer { try? out.close() }
            var offset = 0, total = Int.max
            while offset < total {
                try Task.checkCancellation()   // Back on a big job stops the download
                let r = try await request("GET", "/api/jobs/\(Self.segment(id))/audio", headers: ["Range": "bytes=\(offset)-\(offset + chunk - 1)"], accept: "*/*")
                if offset == 0 {
                    let ext = r.header("Content-Type").flatMap { $0.split(separator: ";").first }.flatMap { Self.audioExt[$0.trimmingCharacters(in: .whitespaces).lowercased()] }
                        ?? fileName.flatMap { $0.isEmpty ? nil : URL(fileURLWithPath: $0).pathExtension } ?? ""
                    if !ext.isEmpty {
                        let named = file.appendingPathExtension(ext)
                        try FileManager.default.moveItem(at: file, to: named)   // the open handle follows the inode
                        file = named
                    }
                }
                if r.status == 206 {
                    let cr = r.header("Content-Range")?.split(separator: " ").last?.split(separator: "/")
                    guard let t = cr?.last.flatMap({ Int($0) }), cr?.first?.split(separator: "-").first.flatMap({ Int($0) }) == offset, !r.body.isEmpty else {
                        throw ConsoleError.badReply("audio range")
                    }
                    total = t
                } else {
                    // a plain 200 is the whole file: it must start at 0, be non-empty and not be cut by the transport's reply cap
                    guard offset == 0, !r.body.isEmpty else { throw ConsoleError.badReply("audio range") }
                    if let n = r.header("Content-Length").flatMap({ Int($0) }) {
                        guard n == r.body.count else { throw ConsoleError.badReply("audio too large") }
                    } else if r.body.count >= URLSessionTransport.defaultMaxReplyBytes { throw ConsoleError.badReply("audio too large") }
                    total = r.body.count
                }
                guard total <= maxBytes else { throw ConsoleError.badReply("audio too large") }
                try out.write(contentsOf: r.body)
                offset += r.body.count
            }
        } catch let e as ConsoleError {
            throw e
        } catch is CancellationError {
            throw .unreachable("cancelled")   // silent: closeJob already moved on
        } catch {
            throw .unreachable("cannot write the audio: \(error.localizedDescription)")
        }
        done = true
        return file
    }
}

/// One change-feed event, as the History screen needs it.
public enum ConsoleEvent: Equatable, Sendable {
    case hello
    case change(topic: String, origin: String?)
    case job(ConsoleJob)
    case jobDeleted(id: String)
    case health
    case other

    public init(_ e: SSEEvent) {
        let obj = (try? JSONSerialization.jsonObject(with: Data(e.data.utf8))) as? [String: Any]
        switch e.name {
        case "hello": self = .hello
        case "health": self = .health
        case "change": self = (obj?["topic"] as? String).map { .change(topic: $0, origin: obj?["origin"] as? String) } ?? .other
        case "job_deleted": self = (obj?["id"] as? String).map { .jobDeleted(id: $0) } ?? .other
        case "job": self = (try? ConsoleAPI.decode(Data(e.data.utf8)) as ConsoleJob).map { .job($0) } ?? .other
        default: self = .other
        }
    }
}
