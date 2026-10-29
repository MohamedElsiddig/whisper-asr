// Whisper Dictate (macOS) — an in-process fake of the Whisper ASR app on 127.0.0.1 (ephemeral port),
// answering the routes the dictation client uses: POST /v1/audio/transcriptions, /v1/audio/translations,
// /v1/text/translate, GET /api/vocabulary, /api/health, and (GS-5) POST /v1/text/cleanup, GET /api/textmodel,
// GET/PUT /api/gpu-share — scripted answers only, no model is ever called. Used by the test suite and, from S2, by the app's
// `--self-test` (the Linux `FakeApp` in dictate_core.py is the model). Never touches the live app.
import DictateCore
import Foundation
import Network

public final class FakeApp: @unchecked Sendable {
    public struct Request: Sendable {
        public var method: String
        public var path: String
        public var headers: [String: String]      // lower-cased names
        public var body: Data

        public init(method: String, path: String, headers: [String: String], body: Data) {
            self.method = method
            self.path = path
            self.headers = headers
            self.body = body
        }

        public func header(_ name: String) -> String? { headers[name.lowercased()] }

        /// Text fields of a multipart body (the audio part is under `file`, as raw bytes in `fileBytes`).
        public var formFields: [String: String] { Self.multipart(body, contentType: header("content-type") ?? "").fields }
        public var fileBytes: Data? { Self.multipart(body, contentType: header("content-type") ?? "").file }
        public var json: [String: Any]? { try? JSONSerialization.jsonObject(with: body) as? [String: Any] }

        static func multipart(_ body: Data, contentType: String) -> (fields: [String: String], file: Data?) {
            guard let r = contentType.range(of: "boundary=") else { return ([:], nil) }
            let boundary = Data(("--" + contentType[r.upperBound...]).utf8)
            var fields: [String: String] = [:]
            var file: Data? = nil
            var parts: [Data] = []
            var search = body.startIndex
            var starts: [Data.Index] = []
            while let found = body.range(of: boundary, in: search..<body.endIndex) {
                starts.append(found.upperBound)
                search = found.upperBound
            }
            for (i, s) in starts.enumerated() where i + 1 < starts.count {
                let end = body.range(of: boundary, in: s..<body.endIndex)!.lowerBound
                parts.append(body[s..<end])
            }
            for part in parts {
                guard let sep = part.range(of: Data("\r\n\r\n".utf8)) else { continue }
                let head = String(decoding: part[part.startIndex..<sep.lowerBound], as: UTF8.self)
                var value = part[sep.upperBound..<part.endIndex]
                if value.suffix(2) == Data("\r\n".utf8) { value = value.dropLast(2) }
                guard let n = head.range(of: "name=\"") else { continue }
                let name = String(head[n.upperBound...].prefix { $0 != "\"" })
                if name == "file" { file = Data(value) } else { fields[name] = String(decoding: value, as: UTF8.self) }
            }
            return (fields, file)
        }
    }

    /// What the fake answers. Change it between requests with `update`.
    public struct Script: Sendable {
        public var transcript = "hello from dictation"
        public var translation = "english text"
        public var textTranslation = "texte traduit"
        public var audioStatus = 200
        public var audioBody: String? = nil              // overrides the JSON for /v1/audio/*
        public var translateStatus = 200
        public var translateBody: String? = nil
        public var password = ""                          // when set, a missing/wrong Bearer is 401
        public var vocabulary: String = #"{"on": true, "budget": 550, "terms": [{"term": "SABIC", "enabled": true}, {"term": "Nawaf Al-Harbi", "enabled": true}]}"#
        public var vocabularyStatus = 200
        public var healthBody = #"{"status": "ok", "worker": {"loaded_model": "large-v3-turbo"}}"#
        public var extraHeaders: [String: String] = [:]
        /// GS-5 clean-up: `cleanupBody` overrides the JSON; otherwise 200 {text: cleanupText ?? "Cleaned: <input>", cleaned: true}.
        public var cleanupStatus = 200
        public var cleanupBody: String? = nil
        public var cleanupText: String? = nil
        /// Seconds before the clean-up answers (a slow text model).
        public var cleanupDelay: Double = 0
        public var textModelBody = #"{"source": "lmstudio", "model": "sample-text-model", "ready": true, "reason": null}"#
        public var gpuPolicy = "smart"
        public init() {}
    }

    private let lock = NSLock()
    private var _script = Script()
    private var _requests: [Request] = []
    private var listener: NWListener? = nil
    private let queue = DispatchQueue(label: "whisper-dictate.fake-app")
    public private(set) var port: UInt16 = 0

    public init(_ script: Script = Script()) { _script = script }

    public var requests: [Request] { lock.withLock { _requests } }
    public var script: Script { lock.withLock { _script } }
    public func update(_ change: (inout Script) -> Void) { lock.withLock { change(&_script) } }
    public func requests(path: String) -> [Request] { requests.filter { $0.path == path } }

    public var url: String { "http://127.0.0.1:\(port)" }

    /// Start listening on 127.0.0.1 and return the base URL.
    public func start() async throws -> String {
        let params = NWParameters.tcp
        params.requiredLocalEndpoint = .hostPort(host: "127.0.0.1", port: .any)
        params.allowLocalEndpointReuse = true
        let l = try NWListener(using: params)
        listener = l
        l.newConnectionHandler = { [weak self] c in self?.serve(c) }
        let port: UInt16 = try await withCheckedThrowingContinuation { cont in
            let once = OnceFlag()
            l.stateUpdateHandler = { state in
                switch state {
                case .ready:
                    if once.claim() { cont.resume(returning: l.port?.rawValue ?? 0) }
                case let .failed(e):
                    if once.claim() { cont.resume(throwing: e) }
                default: break
                }
            }
            l.start(queue: queue)
        }
        self.port = port
        return url
    }

    public func stop() {
        listener?.cancel()
        listener = nil
    }

    // MARK: serving

    private func serve(_ c: NWConnection) {
        c.start(queue: queue)
        receive(c, buffer: Data())
    }

    private func receive(_ c: NWConnection, buffer: Data) {
        c.receive(minimumIncompleteLength: 1, maximumLength: 1 << 20) { [weak self] data, _, done, error in
            guard let self else { c.cancel(); return }
            var buf = buffer
            if let data { buf.append(data) }
            if let req = Self.parse(buf) {
                self.lock.withLock { self._requests.append(req) }
                let resp = self.respond(req)
                let delay = req.path == "/v1/text/cleanup" ? self.script.cleanupDelay : 0
                let send: @Sendable () -> Void = { c.send(content: Self.encode(resp), completion: .contentProcessed { _ in c.cancel() }) }
                if delay > 0 { self.queue.asyncAfter(deadline: .now() + delay, execute: send) } else { send() }
            } else if done || error != nil {
                c.cancel()
            } else {
                self.receive(c, buffer: buf)
            }
        }
    }

    static func parse(_ buf: Data) -> Request? {
        guard let end = buf.range(of: Data("\r\n\r\n".utf8)) else { return nil }
        let head = String(decoding: buf[buf.startIndex..<end.lowerBound], as: UTF8.self)
        var lines = head.components(separatedBy: "\r\n")
        let first = lines.removeFirst().split(separator: " ")
        guard first.count >= 2 else { return nil }
        var headers: [String: String] = [:]
        for l in lines {
            guard let i = l.firstIndex(of: ":") else { continue }
            headers[l[..<i].lowercased()] = l[l.index(after: i)...].trimmingCharacters(in: .whitespaces)
        }
        let length = Int(headers["content-length"] ?? "0") ?? 0
        let body = buf[end.upperBound...]
        guard body.count >= length else { return nil }
        return Request(method: String(first[0]), path: String(first[1]).components(separatedBy: "?")[0],
                       headers: headers, body: Data(body.prefix(length)))
    }

    static func encode(_ r: HTTPResponse) -> Data {
        var head = "HTTP/1.1 \(r.status) \(r.status == 200 ? "OK" : "Status")\r\nContent-Length: \(r.body.count)\r\nConnection: close\r\n"
        for (k, v) in r.headers { head += "\(k): \(v)\r\n" }
        return Data((head + "\r\n").utf8) + r.body
    }

    private func respond(_ req: Request) -> HTTPResponse {
        let s = script
        func json(_ status: Int, _ body: String) -> HTTPResponse {
            HTTPResponse(status: status, headers: s.extraHeaders.merging(["Content-Type": "application/json"]) { a, _ in a },
                         body: Data(body.utf8))
        }
        func quoted(_ t: String) -> String {
            String(decoding: try! JSONSerialization.data(withJSONObject: ["text": t]), as: UTF8.self)
        }
        if !s.password.isEmpty && req.header("authorization") != "Bearer \(s.password)" {
            return req.path.hasPrefix("/v1/")
                ? json(401, #"{"error": {"message": "invalid password", "type": "authentication_error", "param": null, "code": "invalid_api_key"}}"#)
                : json(401, #"{"error": "authentication required", "detail": "password"}"#)
        }
        switch (req.method, req.path) {
        case ("POST", "/v1/audio/transcriptions"):
            return json(s.audioStatus, s.audioBody ?? quoted(s.transcript))
        case ("POST", "/v1/audio/translations"):
            return json(s.audioStatus, s.audioBody ?? quoted(s.translation))
        case ("POST", "/v1/text/translate"):
            return json(s.translateStatus, s.translateBody ?? quoted(s.textTranslation))
        case ("GET", "/api/vocabulary"):
            return json(s.vocabularyStatus, s.vocabulary)
        case ("GET", "/api/health"):
            return json(200, s.healthBody)
        case ("POST", "/v1/text/cleanup"):
            if let b = s.cleanupBody { return json(s.cleanupStatus, b) }
            let input = (req.json?["text"] as? String) ?? ""
            let out = s.cleanupText ?? "Cleaned: \(input)"
            let body = try! JSONSerialization.data(withJSONObject: ["text": out, "cleaned": true,
                                                                    "style": req.json?["style"] ?? "light", "model": "sample-text-model"])
            return json(s.cleanupStatus, String(decoding: body, as: UTF8.self))
        case ("GET", "/api/textmodel"):
            return json(200, s.textModelBody)
        case ("GET", "/api/gpu-share"):
            return json(200, #"{"policy": "\#(s.gpuPolicy)"}"#)
        case ("PUT", "/api/gpu-share"):
            if let p = req.json?["policy"] as? String, ["off", "smart", "always"].contains(p) {
                update { $0.gpuPolicy = p }
                return json(200, #"{"policy": "\#(p)"}"#)
            }
            return json(422, #"{"error": "bad policy"}"#)
        default:
            return json(404, #"{"detail": "Not Found"}"#)
        }
    }
}

/// A one-shot latch for continuations resumed from a state handler that can fire twice.
final class OnceFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var done = false
    func claim() -> Bool { lock.withLock { defer { done = true }; return !done } }
}
