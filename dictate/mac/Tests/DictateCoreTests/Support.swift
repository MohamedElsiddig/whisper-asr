// Test doubles: no microphone, no pasteboard, no network beyond 127.0.0.1, no TCC prompt.
@testable import DictateCore
import Foundation

enum TestData {
    /// dictate/testdata (shared with the Linux suite).
    static let dir: String = {
        let here = URL(fileURLWithPath: #filePath)            // …/dictate/mac/Tests/DictateCoreTests/Support.swift
        return here.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("testdata").path
    }()

    static func json(_ name: String) throws -> [String: Any] {
        let data = try Data(contentsOf: URL(fileURLWithPath: dir + "/" + name))
        return try JSONSerialization.jsonObject(with: data) as! [String: Any]
    }

    static func text(_ name: String) throws -> String {
        try String(contentsOfFile: dir + "/" + name, encoding: .utf8)
    }
}

/// A private temp directory per test, removed by `cleanup()`.
struct Scratch {
    let dir: String
    init() {
        dir = NSTemporaryDirectory() + "dictate-core-tests-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
    }
    func path(_ name: String = "dictate.conf") -> String { dir + "/" + name }
    @discardableResult
    func write(_ text: String, name: String = "dictate.conf", mode: Int = 0o600) -> String {
        let p = path(name)
        FileManager.default.createFile(atPath: p, contents: Data(text.utf8), attributes: [.posixPermissions: mode])
        return p
    }
    func mode(_ name: String = "dictate.conf") -> Int {
        ((try? FileManager.default.attributesOfItem(atPath: path(name)))?[.posixPermissions] as? NSNumber)?.intValue ?? -1
    }
    func cleanup() { try? FileManager.default.removeItem(atPath: dir) }
}

final class FakeClock: TakeClock, @unchecked Sendable {
    private let lock = NSLock()
    private var t: Double
    init(_ start: Double = 1000) { t = start }
    func now() -> Double { lock.withLock { t } }
    func advance(_ s: Double) { lock.withLock { t += s } }
}

/// Answers from a closure and records every request.
final class FakeTransport: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    private var _requests: [HTTPRequest] = []
    private let handler: @Sendable (HTTPRequest) throws(TransportError) -> HTTPResponse

    init(_ handler: @escaping @Sendable (HTTPRequest) throws(TransportError) -> HTTPResponse) { self.handler = handler }

    /// Fixed answers per path; anything else is 404.
    convenience init(routes: [String: HTTPResponse]) {
        self.init { req throws(TransportError) in routes[req.url.path] ?? HTTPResponse(status: 404, body: Data(#"{"detail":"Not Found"}"#.utf8)) }
    }

    var requests: [HTTPRequest] { lock.withLock { _requests } }
    func requests(_ path: String) -> [HTTPRequest] { requests.filter { $0.url.path == path } }

    /// Answer `path` with `response` from now on (before the handler: the app changed between two calls).
    private var overrides: [String: HTTPResponse] = [:]
    func override(_ path: String, _ response: HTTPResponse) { lock.withLock { overrides[path] = response } }

    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        let fixed: HTTPResponse? = lock.withLock {
            _requests.append(request)
            return overrides[request.url.path]
        }
        if let fixed { return fixed }
        return try handler(request)
    }
}

func json(_ status: Int, _ body: String, headers: [String: String] = [:]) -> HTTPResponse {
    HTTPResponse(status: status, headers: headers, body: Data(body.utf8))
}

func textReply(_ text: String) -> HTTPResponse {
    HTTPResponse(status: 200, body: try! JSONSerialization.data(withJSONObject: ["text": text]))
}

/// The routes of a healthy app: transcript, English translation, text translation, two vocabulary terms.
func healthyRoutes(transcript: String = "hello world", translation: String = "english text",
                   textTranslation: String = "texte traduit") -> [String: HTTPResponse] {
    [
        "/v1/audio/transcriptions": textReply(transcript),
        "/v1/audio/translations": textReply(translation),
        "/v1/text/translate": textReply(textTranslation),
        "/api/vocabulary": json(200, #"{"on": true, "budget": 550, "terms": [{"term": "SABIC"}, {"term": "Nawaf"}]}"#),
    ]
}

@MainActor final class FakeRecorder: TakeRecorder {
    var startError: DictateError? = nil
    var audio = RecordedAudio(wav: WAV.encode(samples: Array(repeating: 1000, count: 16_000)), seconds: 1.0)
    private(set) var startedWith: [String] = []
    private(set) var stops = 0
    private(set) var cancels = 0

    func start(deviceUID: String) throws(DictateError) {
        if let e = startError { throw e }
        startedWith.append(deviceUID)
    }
    func stop() -> RecordedAudio { stops += 1; return audio }
    func cancel() { cancels += 1 }
}

@MainActor final class FakePaster: TextPaster {
    var outcome: PasteOutcome = .pasted
    var error: DictateError? = nil
    private(set) var delivered: [(text: String, restore: Bool)] = []

    func deliver(_ text: String, restoreClipboard: Bool) async throws(DictateError) -> PasteOutcome {
        delivered.append((text, restoreClipboard))
        if let error { throw error }
        return outcome
    }
    var copyError: DictateError? = nil
    private(set) var copied: [String] = []
    func copy(_ text: String) throws(DictateError) {
        if let copyError { throw copyError }
        copied.append(text)
    }
}

final class LogSink: @unchecked Sendable {
    private let lock = NSLock()
    private var _lines: [String] = []
    var lines: [String] { lock.withLock { _lines } }
    var write: @Sendable (String) -> Void { { [self] line in lock.withLock { _lines.append(line) } } }
}
