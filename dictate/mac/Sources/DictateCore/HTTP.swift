// Whisper Dictate (macOS) — an injectable HTTP transport (the real one is URLSession; tests use a fake
// transport or the in-process fake app) and the multipart body builder (dictate_core.py `_multipart`).
import Foundation

public struct HTTPRequest: Sendable, Equatable {
    public var method: String
    public var url: URL
    public var headers: [String: String]
    public var body: Data
    /// A body too big for memory (a call's audio): streamed from this file instead of `body` (the real transport only).
    public var bodyFile: URL?
    public var timeout: TimeInterval

    public init(method: String, url: URL, headers: [String: String] = [:], body: Data = Data(), bodyFile: URL? = nil,
                timeout: TimeInterval) {
        self.method = method
        self.url = url
        self.headers = headers
        self.body = body
        self.bodyFile = bodyFile
        self.timeout = timeout
    }
}

public struct HTTPResponse: Sendable, Equatable {
    public var status: Int
    public var headers: [String: String]
    public var body: Data

    public init(status: Int, headers: [String: String] = [:], body: Data = Data()) {
        self.status = status
        self.headers = headers
        self.body = body
    }

    public func header(_ name: String) -> String? {
        headers.first { $0.key.caseInsensitiveCompare(name) == .orderedSame }?.value
    }
}

/// The request never reached an HTTP answer (refused, DNS, timeout, TLS, cancelled).
public struct TransportError: Error, Sendable, Equatable, CustomStringConvertible {
    public let description: String
    /// P8.1 item 6: why the request was stopped before anything was sent, when it was on purpose.
    public enum Stop: Equatable, Sendable {
        case certificate(CertificateIssue)
        /// The console password over plain http to another machine (`ALLOW_PLAIN_PASSWORD` not set for the origin).
        case plainPassword(origin: String)
    }
    public let stop: Stop?
    public init(_ description: String, stop: Stop? = nil) {
        self.description = description
        self.stop = stop
    }

    /// URLSession's error in the words the pill and the log use. App Transport Security (the bundle allows plain
    /// http only through NSAllowsLocalNetworking: IP addresses, `.local` and bare names such as `gpu-laptop`)
    /// blocks plain http to a dotted name such as `gpu-laptop.lan` or `box.home.arpa`: say so and how to fix it.
    public static func from(_ e: URLError, url: URL?) -> TransportError {
        switch e.code {
        case .timedOut:
            return TransportError("timed out")
        case .appTransportSecurityRequiresSecureConnection:
            let host = url?.host ?? "this address"
            return TransportError("macOS blocks plain http to \(host): use its IP address, a .local name, "
                                  + "a bare host name (e.g. gpu-laptop) or https in APP_URL")
        default:
            return TransportError(e.localizedDescription)
        }
    }
}

public protocol HTTPTransport: Sendable {
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse
}

/// URLSession, ephemeral (no cookies, no cache, nothing on disk). A reply is read up to `maxReplyBytes`
/// (Linux reads 4 MB of a reply, `response.read(4 * 1024 * 1024)`): past the cap the download is cancelled and
/// the first `maxReplyBytes` are returned, so a runaway or hostile server can never fill memory. A cut JSON
/// reply then fails to parse and the take ends as Linux's does (`http-error`, "the app's reply had no text").
public final class URLSessionTransport: HTTPTransport, @unchecked Sendable {
    /// Uses `TrustStore.shared`: the app loads the pin of its APP_URL into it.
    public static let shared = URLSessionTransport(trust: TrustStore.shared)
    public static let defaultMaxReplyBytes = 4 * 1024 * 1024
    public let maxReplyBytes: Int
    /// P8.1 item 6: the pins every https handshake is judged by (system trust alone when there is none).
    public let trust: TrustStore
    private let lock = NSLock()
    private var _session: URLSession
    private var _sessionResets = 0
    private let loader: CappedLoader
    private var listener = 0

    public init(trust: TrustStore = TrustStore(), maxReplyBytes: Int = URLSessionTransport.defaultMaxReplyBytes) {
        self.trust = trust
        self.maxReplyBytes = max(0, maxReplyBytes)
        loader = CappedLoader(cap: self.maxReplyBytes, trust: trust)
        _session = Self.makeSession(loader)
        // Review W5: a pin approved, forgotten or replaced drops the kept-alive connections — the next request makes a
        // new handshake that is judged by the new pin (a connection accepted under the old one is never reused).
        listener = trust.addPinListener { [weak self] _ in self?.resetConnections() }
    }

    deinit {
        trust.removePinListener(listener)
        lock.withLock { _session }.finishTasksAndInvalidate()
    }

    private static func makeSession(_ loader: CappedLoader) -> URLSession {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.requestCachePolicy = .reloadIgnoringLocalCacheData
        cfg.urlCache = nil
        cfg.httpCookieStorage = nil
        return URLSession(configuration: cfg, delegate: loader, delegateQueue: nil)
    }

    /// How many times the session was rebuilt after a pin change (tests).
    public var sessionResets: Int { lock.withLock { _sessionResets } }

    /// A new session for the next requests; the old one lets its running tasks finish, then closes its connections.
    func resetConnections() {
        let old: URLSession = lock.withLock {
            let o = _session
            _session = Self.makeSession(loader)
            _sessionResets += 1
            return o
        }
        old.finishTasksAndInvalidate()
    }

    public func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        var req = URLRequest(url: request.url, cachePolicy: .reloadIgnoringLocalCacheData,
                             timeoutInterval: request.timeout)
        req.httpMethod = request.method
        if request.method != "GET", request.bodyFile == nil { req.httpBody = request.body }
        for (k, v) in request.headers { req.setValue(v, forHTTPHeaderField: k) }
        let origin = request.url.host.map { ServerURL.origin(scheme: request.url.scheme ?? "https", host: $0, port: request.url.port) }
        let before = origin.map { trust.handshakeCount(for: $0) } ?? 0
        let session = lock.withLock { _session }
        let task: URLSessionTask = request.bodyFile.map { session.uploadTask(with: req, fromFile: $0) } ?? session.dataTask(with: req)
        let loader = self.loader
        do {
            return try await withTaskCancellationHandler {
                try await withCheckedThrowingContinuation { (cont: CheckedContinuation<HTTPResponse, any Error>) in
                    loader.register(task, cont)
                    task.resume()
                }
            } onCancel: {
                task.cancel()
            }
        } catch let e as TransportError {
            throw e
        } catch let e as URLError {
            if !Task.isCancelled, let stop = Self.certificateStop(e, origin: origin, trust: trust, handshakesBefore: before) {
                throw stop
            }
            throw TransportError.from(e, url: request.url)
        } catch {
            throw TransportError(error.localizedDescription)
        }
    }

    /// A handshake the pin check stopped surfaces as "cancelled" (or a TLS error): say why, with what the server
    /// presented — but only when a handshake of this origin was judged while this request was out (review S4), so an
    /// old `changed` / `untrusted` never relabels a later timeout or refused connection.
    static func certificateStop(_ e: URLError, origin: String?, trust: TrustStore, handshakesBefore: Int) -> TransportError? {
        let tls: Set<URLError.Code> = [.cancelled, .serverCertificateUntrusted, .secureConnectionFailed, .serverCertificateHasBadDate,
                                       .serverCertificateNotYetValid, .serverCertificateHasUnknownRoot]
        guard tls.contains(e.code), let origin, trust.handshakeCount(for: origin) > handshakesBefore,
              let issue = trust.issue(for: origin) else { return nil }
        return TransportError(issue.error.message, stop: .certificate(issue))
    }
}

/// The session delegate: collects each task's reply up to `cap` bytes (state per task, behind a lock).
final class CappedLoader: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    private struct Pending {
        var cont: CheckedContinuation<HTTPResponse, any Error>
        var response: HTTPURLResponse? = nil
        var data = Data()
        var truncated = false
    }

    let cap: Int
    let trust: TrustStore
    private let lock = NSLock()
    /// Keyed by the task object: a rebuilt session (W5) numbers its tasks from 1 again.
    private var pending: [ObjectIdentifier: Pending] = [:]

    init(cap: Int, trust: TrustStore) {
        self.cap = cap
        self.trust = trust
    }

    /// The session-level server-trust challenge (plan §2.3). Only the leaf's key is compared against a pin; hostname and
    /// SAN are ignored because the pin IS the identity. Anything but a match is cancelled before a byte of the request
    /// is written.
    func urlSession(_ session: URLSession, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust, let secTrust = space.serverTrust else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        let origin = ServerURL.origin(scheme: "https", host: space.host, port: space.port)
        let chain = SecTrustCopyCertificateChain(secTrust) as? [SecCertificate] ?? []
        guard let leafCert = chain.first, let info = CertificateInfo.parse(der: SecCertificateCopyData(leafCert) as Data) else {
            trust.clearIssue(origin: origin)
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        var info2 = info
        if info2.subject.isEmpty { info2.subject = SecCertificateCopySubjectSummary(leafCert) as String? ?? "" }
        let systemTrusted = SecTrustEvaluateWithError(secTrust, nil)
        switch trust.decide(origin: origin, leaf: info2, systemTrusted: systemTrusted) {
        case .proceed(.pinned): completionHandler(.useCredential, URLCredential(trust: secTrust))
        case .proceed(.trustedByCA): completionHandler(.performDefaultHandling, nil)
        case .untrusted, .changed: completionHandler(.cancelAuthenticationChallenge, nil)
        }
    }

    /// Review W1: no redirects — the contract has none, and a redirect could carry the Bearer to another origin. The 3xx
    /// comes back as the answer (an HTTP error to the caller).
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func register(_ task: URLSessionTask, _ cont: CheckedContinuation<HTTPResponse, any Error>) {
        lock.withLock { pending[ObjectIdentifier(task)] = Pending(cont: cont) }
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping @Sendable (URLSession.ResponseDisposition) -> Void) {
        lock.withLock { pending[ObjectIdentifier(dataTask)]?.response = response as? HTTPURLResponse }
        completionHandler(.allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        let full: Bool = lock.withLock {
            guard var p = pending[ObjectIdentifier(dataTask)], !p.truncated else { return false }
            let room = cap - p.data.count
            if data.count > room {
                p.data.append(data.prefix(max(0, room)))
                p.truncated = true
            } else {
                p.data.append(data)
            }
            pending[ObjectIdentifier(dataTask)] = p
            return p.truncated
        }
        if full {
            finish(dataTask, error: nil)        // answer with what we have, then stop the download
            dataTask.cancel()
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: (any Error)?) {
        finish(task, error: error)
    }

    private func finish(_ task: URLSessionTask, error: (any Error)?) {
        guard let p = lock.withLock({ pending.removeValue(forKey: ObjectIdentifier(task)) }) else { return }
        if let error, !p.truncated { p.cont.resume(throwing: error); return }
        guard let http = p.response else { p.cont.resume(throwing: TransportError("not an HTTP response")); return }
        var headers: [String: String] = [:]
        for (k, v) in http.allHeaderFields { headers["\(k)"] = "\(v)" }
        p.cont.resume(returning: HTTPResponse(status: http.statusCode, headers: headers, body: p.data))
    }
}

public enum Multipart {
    public static func newBoundary() -> String {
        "----whisperdictate" + UUID().uuidString.replacingOccurrences(of: "-", with: "").lowercased()
    }

    /// Text fields, then the audio as `file` (audio/wav) — the shape the Linux app sends.
    public static func build(fields: [(String, String)], filename: String, audio: Data,
                             boundary: String = newBoundary()) -> (boundary: String, body: Data) {
        var body = Data()
        for (name, value) in fields {
            body.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"\r\n\r\n\(value)\r\n".utf8))
        }
        let safeName = filename.replacingOccurrences(of: "\"", with: "_").replacingOccurrences(of: "\r", with: "")
            .replacingOccurrences(of: "\n", with: "")
        body.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"\(safeName)\"\r\nContent-Type: audio/wav\r\n\r\n".utf8))
        body.append(audio)
        body.append(Data("\r\n--\(boundary)--\r\n".utf8))
        return (boundary, body)
    }

    /// A meeting upload on disk: the text fields, then ONE WAV `file` whose header covers `wavParts` (stereo parts of
    /// `CallStore`; each part's audio is its file size less the header, so a crashed part still counts) followed by their
    /// audio, streamed in 1 MB pieces: nothing is concatenated in memory. Returns the boundary.
    /// shortcut: the WAV header's size is 32-bit (4 GB, about 18 hours of stereo 16 kHz); a longer call is refused.
    public static func writeFile(fields: [(String, String)], wavParts: [URL], to out: URL,
                                 boundary: String = newBoundary()) throws(DictateError) -> String {
        let total = wavParts.reduce(0) { $0 + CallStore.pcmBytes($1) }
        guard total > 0 else { throw .noAudio }
        guard total <= Int(UInt32.max) - 36 else { throw .tooLarge(detail: "a call over 4 GB cannot be uploaded as one WAV") }
        var head = Data()
        for (name, value) in fields {
            head.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(name)\"\r\n\r\n\(value)\r\n".utf8))
        }
        head.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"call.wav\"\r\nContent-Type: audio/wav\r\n\r\n".utf8))
        head.append(WAV.header(dataBytes: UInt32(total), channels: 2))
        // shortcut: the body is a second copy of the call on disk, so an upload needs free space equal to the call; stream it if disks get tight.
        var built = false
        defer { if !built { try? FileManager.default.removeItem(at: out) } }       // no partial body after a failed write
        do {
            guard FileManager.default.createFile(atPath: out.path, contents: nil, attributes: [.posixPermissions: 0o600]) else {
                throw DictateError.recorderFailed(detail: "cannot create \(out.path)")
            }
            let w = try FileHandle(forWritingTo: out)
            defer { try? w.close() }
            try w.write(contentsOf: head)
            for part in wavParts {
                let r = try FileHandle(forReadingFrom: part)
                defer { try? r.close() }
                try r.seek(toOffset: UInt64(CallStore.headerBytes))
                var left = CallStore.pcmBytes(part)
                while left > 0, let chunk = try r.read(upToCount: min(left, 1 << 20)), !chunk.isEmpty {
                    try w.write(contentsOf: chunk)
                    left -= chunk.count
                }
            }
            try w.write(contentsOf: Data("\r\n--\(boundary)--\r\n".utf8))
            built = true
        } catch let e as DictateError {
            throw e
        } catch {
            throw .recorderFailed(detail: "cannot build the upload: \(error.localizedDescription)")
        }
        return boundary
    }
}
