// Whisper Dictate (macOS) — an in-process fake of the Whisper ASR app on 127.0.0.1 (ephemeral port),
// answering the routes the dictation client uses: POST /v1/audio/transcriptions, /v1/audio/translations,
// /v1/text/translate, GET /api/vocabulary, /api/health, and (GS-5) POST /v1/text/cleanup, GET /api/textmodel,
// GET/PUT /api/gpu-share, and (P8.1) GET /v1/dictations + POST /v1/dictations/{id}/report with the `X-Dictation-Id`
// answer header, and (P8.1 item 5, opt-in with `preview`) the streaming preview's open / audio / close / status routes,
// and (P8.1 item 4) the assistant: POST /v1/assistant, GET /v1/assistant/{id}, POST …/{id}/cancel, POST
// /v1/assistant/confirm, GET /api/dictation/assistant and POST /v1/audio/speech, and (P9) POST /v1/notes/append + DELETE /v1/notes/append/{id} —
// scripted answers only, no model is ever called. Used by the test suite and, from S2, by the app's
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
        /// The query string after `?` ("" when none).
        public var query: String

        public init(method: String, path: String, headers: [String: String], body: Data, query: String = "") {
            self.method = method
            self.path = path
            self.headers = headers
            self.body = body
            self.query = query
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
        /// P8.1 item 6: `wak_` keys accepted as the Bearer when `password` is set (a paired Mac). Revoked by `DELETE /v1/dictate/pair`.
        public var acceptedKeys: Set<String> = []
        /// `GET /v1/dictate/state`: nil = 404 (an older app); otherwise this JSON (`FakeApp.stateJSON(...)` builds one).
        public var stateBody: String? = nil
        /// `POST /v1/dictate/pair` (outside the gate): the code it accepts (`ABCD-EFG2`), what it answers with and the key
        /// it creates. `pairStatus` ≠ 201 answers `pairCode`-style errors: 401 bad_code / 409 code_used / 422 / 429.
        public var pairCode = "ABCD-EFG2"
        public var pairStatus = 201
        public var pairErrorCode = ""
        public var pairKey = "wak_k3x9test0123456789abcdef"
        public var pairKeyID = "key-1"
        /// `DELETE /v1/dictate/pair` with a key that is not live: 401 (locked server) or 410 (open server).
        public var unpairDeadKeyStatus = 401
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
        /// #61a: `PUT /api/textmodel` — `textModelPutStatus` 200 answers `textModelPutBody` (default: the GET body
        /// with the pick applied, which also becomes the next GET); `textModelPutDelay` seconds before answering.
        public var textModelPutStatus = 200
        public var textModelPutBody: String? = nil
        public var textModelPutDelay: Double = 0
        /// #61a: `GET /api/textmodel/models?source=` answers, per source (missing = 404).
        public var textModelLists: [String: String] = [:]
        public var textModelListDelay: Double = 0
        /// P8.1: "Keep dictation history". On: an audio answer to a request with `X-Dictation-Id` carries it back
        /// (or `dictationServerID`, the server replacing the id); off: no header, the report is 404.
        public var dictationHistory = true
        public var dictationServerID: String? = nil
        /// `GET /v1/dictations` (nil = `{"items": [], "keep_history": <dictationHistory>}`).
        public var dictationsStatus = 200
        public var dictationsBody: String? = nil
        /// `POST /v1/dictations/{id}/report` (nil = 200 when history is on, else 404).
        public var reportStatus: Int? = nil
        /// P8.1 item 3 `POST /v1/text/edit`: `editBody` overrides the JSON; otherwise 200 {text: editText ?? "Edited: <input>",
        /// edited: true, op: editOp}; `editDelay` seconds before answering.
        public var editStatus = 200
        public var editBody: String? = nil
        public var editText: String? = nil
        public var editOp = "formal"
        public var editDelay: Double = 0
        /// P8.1 item 5 streaming preview. Off = the routes answer 404 `{"detail": "Not Found"}` (an older app).
        public var preview = false
        /// The console's master switch: off = every open is `409 preview_unavailable` + `preview_off`.
        public var previewMaster = true
        /// The open's status (201) and, for a 409, its reason.
        public var previewOpenStatus = 201
        public var previewOpenReason: String? = nil
        /// The push answers, in push order (the last one repeats); empty = `{seq: n, stable: "", tentative: "word n"}`.
        public var previewAnswers: [String] = []
        /// A push status other than 200 answers `{error: {code: previewPushCode}}`.
        public var previewPushStatus = 200
        public var previewPushCode = "worker_failed"
        public var previewPushDelay: Double = 0
        /// P8.1 item 4 assistant. `assistantAnswers` is ONE sequence served in order to POST /v1/assistant, GET
        /// /v1/assistant/{id} (polls) and an accepted POST /v1/assistant/confirm (the last one repeats); a `running`
        /// reply is answered 202. `assistantStatus` ≠ 200 refuses the POST with `{error, code: assistantCode, detail}`.
        public var assistantAnswers: [String] = [FakeApp.assistantReply(status: "done", answer: "[sample] the answer")]
        public var assistantStatus = 200
        public var assistantCode = "no_text_model"
        /// A declined token / a cancelled task: `cancelled`; `confirmStatus` ≠ 200 refuses the confirm (`410 expired`).
        public var confirmStatus = 200
        public var confirmCode = "expired"
        public var assistantDelay: Double = 0
        /// `GET /api/dictation/assistant` → `settings.enabled` (nil = 404, an older app).
        public var assistantEnabled: Bool? = true
        /// `POST /v1/audio/speech`: 200 answers a short silent WAV.
        public var speechStatus = 200
        /// P9 Mac notes: `POST /v1/notes/append` + `DELETE /v1/notes/append/{entry_id}`. Off = 404 (an older app).
        /// A status other than 200 / 204 answers the OpenAI-style error with `notesCode` / `undoCode`.
        public var notes = false
        public var notesStatus = 200
        public var notesCode = "too_long"
        public var undoStatus = 204
        public var undoCode = "edited"
        /// P5 S4: `POST /api/jobs` (a call upload) answers `callStatus` with `callBody`; `GET/POST /api/consent` keeps
        /// `consentAt` (nil = not acknowledged); `GET /api/calendar/now` answers `calendarNowBody`.
        public var callStatus = 201
        public var callBody = #"{"id": "job-call-1", "source": "meeting"}"#
        public var consentAt: String? = nil
        public var calendarNowBody = #"{"items": []}"#
        /// P12 S4 console: when set, every `/api/*` route needs HTTP Basic with this password (any user name), else 401.
        public var consolePassword = ""
        /// `GET /api/jobs` (status ≠ 200 answers `{"error": …}`), `GET /api/settings`, `GET /api/events` (an SSE body, then the
        /// stream closes: the client reconnects), `POST /api/jobs/{id}/retry`, `DELETE /api/jobs/{id}`, `GET /api/jobs/{id}/export.txt`.
        public var jobsStatus = 200
        public var jobsBody = #"{"items": [], "next_cursor": null}"#
        public var settingsBody = #"{"access_password_set": true, "default_language": "en"}"#
        public var eventsBody = "event: hello\ndata: {\"boot\": \"b1\", \"versions\": {}}\n\n"
        /// `GET /api/events` sends its head and `eventsBody`, then stays open and quiet (no Content-Length, never closed).
        public var eventsHoldOpen = false
        public var retryStatus = 200
        public var retryBody = #"{"id": "job-retry", "filename": "a.wav", "source": "upload", "status": "queued", "created_at": "2026-11-09T14:05:00Z"}"#
        public var deleteStatus = 204
        public var exportText = "hello transcript\n"
        /// N2 G2a: `GET /api/jobs/{id}` answers `jobDetailBody` (status `jobDetailStatus`); `GET …/audio` serves `jobAudio` with
        /// Range → 206 + Content-Range (`jobAudioStatus` ≠ 200 answers that status, e.g. 410); `export.<fmt>` names the file
        /// `standup_transcript[_timestamps].txt` / `standup.<fmt>` in Content-Disposition (as the server does).
        public var jobDetailStatus = 200
        public var jobDetailBody = #"{"id": "job-1", "filename": "standup.m4a", "source": "upload", "status": "done", "created_at": "2026-11-09T14:05:00Z", "segments": [], "marks": []}"#
        public var jobAudio = Data()
        public var jobAudioStatus = 200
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
    public func update(_ change: (inout Script) -> Void) {
        let base = assistantCalls.count
        lock.withLock {
            let before = _script.assistantAnswers
            change(&_script)
            // New assistant answers start from their first one again.
            if _script.assistantAnswers != before { _assistantBase = base }
        }
    }
    private var _assistantBase = 0
    var assistantBase: Int { lock.withLock { _assistantBase } }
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
                let sc = self.script
                let delay = req.path == "/v1/text/cleanup" ? sc.cleanupDelay
                    : req.path == "/v1/text/edit" ? sc.editDelay
                    : (req.method, req.path) == ("PUT", "/api/textmodel") ? sc.textModelPutDelay
                    : req.path == "/api/textmodel/models" ? sc.textModelListDelay
                    : req.path.hasSuffix("/preview/audio") ? sc.previewPushDelay
                    : req.path.hasPrefix("/v1/assistant") ? sc.assistantDelay : 0
                let send: @Sendable () -> Void = { c.send(content: Self.encode(resp), completion: .contentProcessed { _ in c.cancel() }) }
                if req.path == "/api/events" && sc.eventsHoldOpen {
                    let head = "HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n"
                    c.send(content: Data(head.utf8) + resp.body, completion: .contentProcessed { _ in })
                    return
                }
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
        let target = String(first[1]).split(separator: "?", maxSplits: 1, omittingEmptySubsequences: false)
        return Request(method: String(first[0]), path: String(target[0]),
                       headers: headers, body: Data(body.prefix(length)), query: target.count > 1 ? String(target[1]) : "")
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
        // P8.1 item 6: pairing is outside the gate (the code is the credential); unpairing is the key's own call.
        if req.path == "/v1/dictate/pair" { return pairRoute(req, s, json) }
        if !s.consolePassword.isEmpty, req.path.hasPrefix("/api/") {
            let basic = Data(base64Encoded: String((req.header("authorization") ?? "").dropFirst(6))).map { String(decoding: $0, as: UTF8.self) } ?? ""
            if !(req.header("authorization") ?? "").hasPrefix("Basic ") || !basic.hasSuffix(":" + s.consolePassword) {
                return json(401, #"{"error": "authentication required", "detail": "password"}"#)
            }
        }
        let bearer = req.header("authorization") ?? ""
        if !s.password.isEmpty && bearer != "Bearer \(s.password)" && !s.acceptedKeys.contains(where: { bearer == "Bearer \($0)" }) {
            return req.path.hasPrefix("/v1/")
                ? json(401, #"{"error": {"message": "invalid password", "type": "authentication_error", "param": null, "code": "invalid_api_key"}}"#)
                : json(401, #"{"error": "authentication required", "detail": "password"}"#)
        }
        func tagged(_ r: HTTPResponse) -> HTTPResponse {
            guard s.dictationHistory, let id = req.header("x-dictation-id"), !id.isEmpty else { return r }
            var r = r
            r.headers["X-Dictation-Id"] = s.dictationServerID ?? id
            return r
        }
        if req.path.hasPrefix("/v1/dictations/"), req.path.hasSuffix("/preview") || req.path.hasSuffix("/preview/audio")
            || req.path == "/v1/dictations/preview/status" {
            return previewRoute(req, s, json)
        }
        if req.path.hasPrefix("/v1/assistant") || req.path == "/api/dictation/assistant" || req.path == "/v1/audio/speech" {
            return assistantRoute(req, s, json)
        }
        if s.notes, req.path.hasPrefix(AppClient.notesAppendPath) {
            func err(_ status: Int, _ code: String) -> HTTPResponse {
                json(status, #"{"error": {"message": "refused by the fake", "type": "invalid_request_error", "code": "\#(code)"}}"#)
            }
            if req.method == "POST", req.path == AppClient.notesAppendPath {
                return s.notesStatus == 200
                    ? json(200, #"{"note_id": "note-inbox-1", "entry_id": "entry-0001", "title": "Inbox", "folder": "Personal", "entries": 7}"#)
                    : err(s.notesStatus, s.notesCode)
            }
            if req.method == "DELETE" { return s.undoStatus == 204 ? HTTPResponse(status: 204) : err(s.undoStatus, s.undoCode) }
        }
        if req.method == "POST", req.path.hasPrefix("/v1/dictations/"), req.path.hasSuffix("/report") {
            let status = s.reportStatus ?? (s.dictationHistory ? 200 : 404)
            return status == 200 ? json(200, #"{"id": "fake"}"#)
                : json(status, #"{"error": {"message": "Dictation not found.", "type": "invalid_request_error", "param": null, "code": "dictation_not_found"}}"#)
        }
        if req.path.hasPrefix("/api/jobs/") {
            let id = req.path.dropFirst("/api/jobs/".count)
            if req.method == "POST", id.hasSuffix("/retry") { return json(s.retryStatus, s.retryBody) }
            if req.method == "DELETE", !id.contains("/") { return s.deleteStatus == 204 ? HTTPResponse(status: 204) : json(s.deleteStatus, #"{"error": "refused by the fake"}"#) }
            if req.method == "GET", let dot = id.range(of: "/export.") {
                let fmt = String(id[dot.upperBound...])
                let name = fmt == "txt" ? "standup_transcript\(req.query.contains("timestamps=1") ? "_timestamps" : "").txt" : "standup.\(fmt)"
                return HTTPResponse(status: 200, headers: ["Content-Type": "text/plain; charset=utf-8",
                                                           "Content-Disposition": "attachment; filename=\"\(name)\"; filename*=UTF-8''\(name)"],
                                    body: Data(s.exportText.utf8))
            }
            if req.method == "GET", id.hasSuffix("/audio") {
                guard s.jobAudioStatus == 200 else { return json(s.jobAudioStatus, #"{"error": "audio was deleted by the retention policy"}"#) }
                let all = s.jobAudio
                guard let range = req.header("range")?.dropFirst("bytes=".count).split(separator: "-").compactMap({ Int($0) }), range.count == 2,
                      range[0] < all.count else { return HTTPResponse(status: 200, headers: ["Content-Type": "audio/mp4"], body: all) }
                let last = min(range[1], all.count - 1)
                return HTTPResponse(status: 206, headers: ["Content-Type": "audio/mp4", "Content-Range": "bytes \(range[0])-\(last)/\(all.count)"],
                                    body: all.subdata(in: range[0]..<(last + 1)))
            }
            if req.method == "GET", !id.contains("/") { return json(s.jobDetailStatus, s.jobDetailBody) }
        }
        switch (req.method, req.path) {
        case ("GET", "/api/jobs"): return json(s.jobsStatus, s.jobsStatus == 200 ? s.jobsBody : #"{"error": "refused by the fake"}"#)
        case ("GET", "/api/settings"): return json(200, s.settingsBody)
        case ("GET", "/api/events"):
            return HTTPResponse(status: 200, headers: ["Content-Type": "text/event-stream"], body: Data(s.eventsBody.utf8))
        case ("POST", "/api/jobs"): return json(s.callStatus, s.callStatus == 201 ? s.callBody : #"{"error": "refused by the fake", "detail": "fake upload refusal"}"#)
        case ("GET", "/api/consent"), ("POST", "/api/consent"):
            if req.method == "POST" { lock.withLock { _script.consentAt = "2026-11-16T09:00:00Z" } }
            let at = lock.withLock { _script.consentAt }.map { "\"\($0)\"" } ?? "null"
            return json(200, #"{"acknowledged_at": \#(at), "version": 1}"#)
        case ("GET", "/api/calendar/now"): return json(200, s.calendarNowBody)
        case ("POST", "/v1/audio/transcriptions"):
            return tagged(json(s.audioStatus, s.audioBody ?? quoted(s.transcript)))
        case ("POST", "/v1/audio/translations"):
            return tagged(json(s.audioStatus, s.audioBody ?? quoted(s.translation)))
        case ("GET", "/v1/dictations"):
            return json(s.dictationsStatus, s.dictationsBody ?? #"{"items": [], "keep_history": \#(s.dictationHistory)}"#)
        case ("POST", "/v1/text/translate"):
            return json(s.translateStatus, s.translateBody ?? quoted(s.textTranslation))
        case ("GET", "/api/vocabulary"):
            return json(s.vocabularyStatus, s.vocabulary)
        case ("GET", "/api/health"):
            return json(200, s.healthBody)
        case ("GET", "/v1/dictate/state"):
            guard let body = s.stateBody else { return json(404, #"{"detail": "Not Found"}"#) }
            return json(200, body)
        case ("POST", "/v1/text/cleanup"):
            if let b = s.cleanupBody { return json(s.cleanupStatus, b) }
            let input = (req.json?["text"] as? String) ?? ""
            let out = s.cleanupText ?? "Cleaned: \(input)"
            let body = try! JSONSerialization.data(withJSONObject: ["text": out, "cleaned": true,
                                                                    "style": req.json?["style"] ?? "light", "model": "sample-text-model"])
            return json(s.cleanupStatus, String(decoding: body, as: UTF8.self))
        case ("POST", "/v1/text/edit"):
            if let b = s.editBody { return json(s.editStatus, b) }
            let input = (req.json?["text"] as? String) ?? ""
            let body = try! JSONSerialization.data(withJSONObject: [
                "text": s.editText ?? "Edited: \(input)", "edited": true, "op": s.editOp, "target": NSNull(),
                "model": "sample-text-model", "engine": "local", "sec": 0.1, "gpu": NSNull(), "tone": NSNull()])
            return json(s.editStatus, String(decoding: body, as: UTF8.self))
        case ("GET", "/api/textmodel"):
            return json(200, s.textModelBody)
        case ("PUT", "/api/textmodel"):
            guard s.textModelPutStatus == 200 else {
                let msg = s.textModelPutStatus == 409 ? "The worker is busy with a job." : "refused by the fake"
                return json(s.textModelPutStatus, #"{"error": "\#(msg)", "detail": "\#(msg)"}"#)
            }
            if let b = s.textModelPutBody { return json(200, b) }
            var state = (try? JSONSerialization.jsonObject(with: Data(s.textModelBody.utf8)) as? [String: Any]) ?? [:]
            let patch = req.json ?? [:]
            if let src = patch["source"] as? String { state["source"] = src }
            if let m = patch["model"] as? String { state["model"] = m }
            if let k = patch["builtin_model"] as? String {
                var b = state["builtin"] as? [String: Any] ?? [:]
                b["model"] = k
                state["builtin"] = b
            }
            state["ready"] = true
            state["reason"] = NSNull()
            let body = String(decoding: try! JSONSerialization.data(withJSONObject: state, options: [.sortedKeys]), as: UTF8.self)
            update { $0.textModelBody = body }
            return json(200, body)
        case ("GET", "/api/textmodel/models"):
            let source = req.query.split(separator: "&").first { $0.hasPrefix("source=") }.map { String($0.dropFirst(7)) } ?? ""
            if let b = s.textModelLists[source] { return json(200, b) }
            return json(404, #"{"detail": "Not Found"}"#)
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

extension FakeApp {
    /// A `GET /v1/dictate/state` body (contract §3). `via` key → can_change_settings false.
    public static func stateJSON(via: String = "password", keyName: String? = nil, version: String = "0.9.0",
                                 workerOnline: Bool = true, model: String = "large-v3-turbo",
                                 terms: [String] = ["SABIC", "Nawaf Al-Harbi"], assistant: Bool = true, preview: Bool = true,
                                 gpu: String = "smart", textModel: String? = nil) -> String {
        let key: Any = keyName.map { ["id": "key-1", "name": $0, "prefix": "wak_k3x9"] as [String: Any] } ?? NSNull()
        let tm: Any = (textModel.flatMap { try? JSONSerialization.jsonObject(with: Data($0.utf8)) })
            ?? ["source": "lmstudio", "model": "sample-text-model", "ready": true, "reason": NSNull()] as [String: Any]
        let o: [String: Any] = [
            "app": ["name": "Whisper ASR", "version": version],
            "auth": ["via": via, "key": key, "can_change_settings": via != "key"],
            "worker": ["online": workerOnline, "model": model, "loaded_model": (workerOnline ? model as Any : NSNull())],
            "vocabulary": ["on": true, "budget": 550, "terms": terms.map { ["term": $0, "enabled": true] }],
            "text_model": tm, "gpu_share": ["policy": gpu], "assistant": ["enabled": assistant],
            "preview": ["enabled": preview], "history": ["enabled": true]]
        return String(decoding: try! JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]), as: UTF8.self)
    }

    fileprivate func pairRoute(_ req: Request, _ s: Script, _ json: (Int, String) -> HTTPResponse) -> HTTPResponse {
        func err(_ status: Int, _ code: String) -> HTTPResponse {
            json(status, #"{"error": {"message": "refused by the fake", "type": "invalid_request_error", "param": null, "code": "\#(code)"}}"#)
        }
        switch req.method {
        case "POST":
            guard s.pairStatus == 201 else {
                let code = s.pairErrorCode.isEmpty ? (s.pairStatus == 401 ? "bad_code" : s.pairStatus == 409 ? "code_used" : "bad_device") : s.pairErrorCode
                var r = err(s.pairStatus, code)
                if s.pairStatus == 429 { r.headers["Retry-After"] = "30" }
                return r
            }
            guard (req.json?["code"] as? String) == s.pairCode else { return err(401, "bad_code") }
            let name = ((req.json?["device"] as? [String: Any])?["name"] as? String) ?? "Mac"
            update { $0.acceptedKeys.insert($0.pairKey) }
            let body: [String: Any] = ["key": s.pairKey, "key_id": s.pairKeyID, "name": "Whisper Dictate — \(name)",
                                       "scopes": ["v1"], "app": ["version": "0.9.0"]]
            var r = json(201, String(decoding: try! JSONSerialization.data(withJSONObject: body), as: UTF8.self))
            r.headers["Cache-Control"] = "no-store"
            return r
        case "DELETE":
            let bearer = req.header("authorization") ?? ""
            guard s.acceptedKeys.contains(where: { bearer == "Bearer \($0)" }) else {
                return s.unpairDeadKeyStatus == 410 ? err(410, "already_revoked") : err(401, "invalid_api_key")
            }
            update { sc in sc.acceptedKeys = sc.acceptedKeys.filter { bearer != "Bearer \($0)" } }
            return HTTPResponse(status: 204)
        default:
            return json(405, #"{"detail": "Method Not Allowed"}"#)
        }
    }

    /// The assistant requests that consume `assistantAnswers` (asks, polls, accepted confirms), in order.
    public var assistantCalls: [Request] {
        requests.filter {
            ($0.method == "POST" && $0.path == "/v1/assistant") || ($0.method == "GET" && $0.path.hasPrefix("/v1/assistant/"))
                || ($0.method == "POST" && $0.path == "/v1/assistant/confirm" && ($0.json?["accept"] as? Bool) == true)
        }
    }

    /// A reply body (`AssistantReply`) for scripts. `extra` keys are merged in last.
    public static func assistantReply(id: String = "task-1", status: String, intent: String? = "summarise",
                                      understood: String? = "Summarise “Weekly sync” (10 Nov, 42 min)",
                                      answer: String? = nil, lang: String = "en", extra: [String: Any] = [:]) -> String {
        var o: [String: Any] = [
            "id": id, "status": status, "intent": intent ?? NSNull(), "args": [:], "source": "pattern",
            "understood": understood ?? NSNull(),
            "answer": answer.map { ["text": $0, "lang": lang, "truncated": false] as [String: Any] } ?? NSNull(),
            "sources": [], "actions": answer.map { [["kind": "copy", "label": "Copy", "text": $0]] } ?? [],
            "progress": NSNull(), "confirm": NSNull(), "choices": NSNull(),
            "speech": ["available": false, "model": NSNull(), "voice": NSNull(), "reason": "no_voice"],
            "speak": false, "error": NSNull(), "model": "sample-7b-instruct", "engine": "local", "cloud": false,
            "provider": "LM Studio", "sec": 1.2, "gpu": NSNull()]
        for (k, v) in extra { o[k] = v }
        return String(decoding: try! JSONSerialization.data(withJSONObject: o, options: [.sortedKeys]), as: UTF8.self)
    }

    fileprivate func assistantRoute(_ req: Request, _ s: Script, _ json: (Int, String) -> HTTPResponse) -> HTTPResponse {
        func next() -> HTTPResponse {
            let n = assistantCalls.count - assistantBase          // this request is already recorded
            let body = s.assistantAnswers.isEmpty ? FakeApp.assistantReply(status: "done", answer: "[sample]")
                : s.assistantAnswers[min(n, s.assistantAnswers.count) - 1]
            let o = (try? JSONSerialization.jsonObject(with: Data(body.utf8))) as? [String: Any]
            let running = (o?["status"] as? String) == "running"
            return json(running ? 202 : 200, body)
        }
        func refused(_ status: Int, _ code: String) -> HTTPResponse {
            json(status, #"{"error": "refused by the fake", "code": "\#(code)", "detail": "refused by the fake"}"#)
        }
        switch (req.method, req.path) {
        case ("GET", "/api/dictation/assistant"):
            guard let on = s.assistantEnabled else { return json(404, #"{"detail": "Not Found"}"#) }
            return json(200, #"{"settings": {"enabled": \#(on), "speak_answers": false, "confirm_long_min": 30, "documents": "confirm"}, "model": {}, "speech": {}, "commands": []}"#)
        case ("POST", "/v1/audio/speech"):
            guard s.speechStatus == 200 else { return json(s.speechStatus, #"{"error": {"message": "no voice", "code": "model_not_found"}}"#) }
            var wav = WAV.encode(samples: [Int16](repeating: 0, count: 1600))
            if wav.isEmpty { wav = Data(count: 64) }
            return HTTPResponse(status: 200, headers: ["Content-Type": "audio/wav"], body: wav)
        case ("POST", "/v1/assistant"):
            if s.assistantStatus != 200 { return refused(s.assistantStatus, s.assistantCode) }
            return next()
        case ("POST", "/v1/assistant/confirm"):
            if s.confirmStatus != 200 { return refused(s.confirmStatus, s.confirmCode) }
            if (req.json?["accept"] as? Bool) == true { return next() }
            return json(200, FakeApp.assistantReply(status: "cancelled", answer: "Okay, not doing it."))
        case let ("POST", path) where path.hasSuffix("/cancel"):
            return json(200, FakeApp.assistantReply(status: "cancelled", answer: "Cancelled."))
        case let ("GET", path) where path.hasPrefix("/v1/assistant/"):
            return next()
        default:
            return json(404, #"{"detail": "Not Found"}"#)
        }
    }

    /// Pushes answered so far (the `/preview/audio` requests).
    public var previewPushes: [Request] { requests.filter { $0.path.hasSuffix("/preview/audio") } }

    fileprivate func previewRoute(_ req: Request, _ s: Script, _ json: (Int, String) -> HTTPResponse) -> HTTPResponse {
        guard s.preview else { return json(404, #"{"detail": "Not Found"}"#) }
        func refused(_ status: Int, _ code: String, _ reason: String?) -> HTTPResponse {
            let r = reason.map { #", "reason": "\#($0)""# } ?? ""
            return json(status, #"{"error": {"message": "refused by the fake", "type": "invalid_request_error", "param": null, "code": "\#(code)"\#(r)}\#(r)}"#)
        }
        if req.path == "/v1/dictations/preview/status" {
            return json(200, #"{"enabled": \#(s.previewMaster), "push_ms": 400}"#)
        }
        switch req.method {
        case "POST" where req.path.hasSuffix("/preview"):
            if !s.previewMaster { return refused(409, "preview_unavailable", "preview_off") }
            if s.previewOpenStatus == 409 { return refused(409, "preview_unavailable", s.previewOpenReason ?? "cloud") }
            if s.previewOpenStatus != 200 && s.previewOpenStatus != 201 { return refused(s.previewOpenStatus, "worker_offline", nil) }
            let model = (req.json?["model"] as? String) ?? "large-v3-turbo"
            return json(s.previewOpenStatus, #"{"preview": "on", "model": "\#(model)", "language": null, "push_ms": 400, "max_sec": 305}"#)
        case "POST":
            guard s.previewPushStatus == 200 else { return refused(s.previewPushStatus, s.previewPushCode, nil) }
            let n = previewPushes.count                   // this push is already recorded
            if !s.previewAnswers.isEmpty { return json(200, s.previewAnswers[min(n, s.previewAnswers.count) - 1]) }
            return json(200, #"{"seq": \#(n), "stable": "", "tentative": "word \#(n)", "language": "en", "busy": false, "audio_sec": 0.4}"#)
        case "DELETE":
            return HTTPResponse(status: 204)
        default:
            return json(405, #"{"detail": "Method Not Allowed"}"#)
        }
    }
}

/// A one-shot latch for continuations resumed from a state handler that can fire twice.
final class OnceFlag: @unchecked Sendable {
    private let lock = NSLock()
    private var done = false
    func claim() -> Bool { lock.withLock { defer { done = true }; return !done } }
}
