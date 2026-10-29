// Whisper Dictate (macOS) — an injectable HTTP transport (the real one is URLSession; tests use a fake
// transport or the in-process fake app) and the multipart body builder (dictate_core.py `_multipart`).
import Foundation

public struct HTTPRequest: Sendable, Equatable {
    public var method: String
    public var url: URL
    public var headers: [String: String]
    public var body: Data
    public var timeout: TimeInterval

    public init(method: String, url: URL, headers: [String: String] = [:], body: Data = Data(), timeout: TimeInterval) {
        self.method = method
        self.url = url
        self.headers = headers
        self.body = body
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
    public init(_ description: String) { self.description = description }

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
public final class URLSessionTransport: HTTPTransport {
    public static let shared = URLSessionTransport()
    public static let defaultMaxReplyBytes = 4 * 1024 * 1024
    public let maxReplyBytes: Int
    private let session: URLSession
    private let loader: CappedLoader

    public init(maxReplyBytes: Int = URLSessionTransport.defaultMaxReplyBytes) {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.requestCachePolicy = .reloadIgnoringLocalCacheData
        cfg.urlCache = nil
        cfg.httpCookieStorage = nil
        self.maxReplyBytes = max(0, maxReplyBytes)
        loader = CappedLoader(cap: self.maxReplyBytes)
        session = URLSession(configuration: cfg, delegate: loader, delegateQueue: nil)
    }

    deinit { session.finishTasksAndInvalidate() }

    public func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        var req = URLRequest(url: request.url, cachePolicy: .reloadIgnoringLocalCacheData,
                             timeoutInterval: request.timeout)
        req.httpMethod = request.method
        if request.method != "GET" { req.httpBody = request.body }
        for (k, v) in request.headers { req.setValue(v, forHTTPHeaderField: k) }
        let task = session.dataTask(with: req)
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
            throw TransportError.from(e, url: request.url)
        } catch {
            throw TransportError(error.localizedDescription)
        }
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
    private let lock = NSLock()
    private var pending: [Int: Pending] = [:]

    init(cap: Int) { self.cap = cap }

    func register(_ task: URLSessionTask, _ cont: CheckedContinuation<HTTPResponse, any Error>) {
        lock.withLock { pending[task.taskIdentifier] = Pending(cont: cont) }
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive response: URLResponse,
                    completionHandler: @escaping @Sendable (URLSession.ResponseDisposition) -> Void) {
        lock.withLock { pending[dataTask.taskIdentifier]?.response = response as? HTTPURLResponse }
        completionHandler(.allow)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        let full: Bool = lock.withLock {
            guard var p = pending[dataTask.taskIdentifier], !p.truncated else { return false }
            let room = cap - p.data.count
            if data.count > room {
                p.data.append(data.prefix(max(0, room)))
                p.truncated = true
            } else {
                p.data.append(data)
            }
            pending[dataTask.taskIdentifier] = p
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
        guard let p = lock.withLock({ pending.removeValue(forKey: task.taskIdentifier) }) else { return }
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
}
