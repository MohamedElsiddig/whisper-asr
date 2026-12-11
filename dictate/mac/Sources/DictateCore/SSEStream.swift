// P12 S4 — a Server-Sent Events reader for `GET /api/events`, on the same pinned-certificate machinery as
// URLSessionTransport (CappedLoader's server-trust challenge judges every handshake by the pin; never an unpinned session).
import Foundation

public struct SSEEvent: Equatable, Sendable {
    public let name: String
    public let data: String
}

/// Incremental SSE line parser (kept apart from the network so the tests feed it bytes).
public struct SSEParser: Sendable {
    private var line = [UInt8]()
    private var name = ""
    private var data: [String] = []
    public init() {}

    /// Feed one byte; an event comes out when its blank line arrives.
    // shortcut: byte at a time (AsyncBytes.lines drops the blank line that ends an event); fine at SSE rates, batch if the feed gets chatty.
    public mutating func feed(_ b: UInt8) -> SSEEvent? {
        if b != 10 { line.append(b); return nil }
        var s = String(decoding: line, as: UTF8.self)
        line.removeAll(keepingCapacity: true)
        if s.hasSuffix("\r") { s.removeLast() }
        if s.isEmpty {
            defer { name = ""; data = [] }
            return data.isEmpty ? nil : SSEEvent(name: name.isEmpty ? "message" : name, data: data.joined(separator: "\n"))
        }
        if s.hasPrefix(":") { return nil }                       // comment / keepalive
        let k: String, v: String
        if let i = s.firstIndex(of: ":") {
            k = String(s[..<i])
            v = String(s[s.index(after: i)...].drop { $0 == " " })
        } else { (k, v) = (s, "") }
        if k == "event" { name = v } else if k == "data" { data.append(v) }
        return nil
    }
}

public final class SSEClient: @unchecked Sendable {
    private let loader: CappedLoader
    private let session: URLSession
    private let trust: TrustStore

    public init(trust: TrustStore = TrustStore.shared) {
        self.trust = trust
        loader = CappedLoader(cap: 0, trust: trust)
        let cfg = URLSessionConfiguration.ephemeral
        cfg.urlCache = nil
        cfg.httpCookieStorage = nil
        cfg.timeoutIntervalForRequest = 45        // the app sends a keepalive every 15 s: 3 missed = a dead stream
        session = URLSession(configuration: cfg, delegate: loader, delegateQueue: nil)
    }
    deinit { session.invalidateAndCancel() }

    /// https, or plain http to this Mac only: a console password never rides an unencrypted network.
    /// shortcut: ignores allowPlainPassword (REST allows it), so a plain-http LAN server gets the list but no live feed; share SecretGate's rule if an owner runs one.
    static func allowed(_ url: URL) -> Bool {
        url.scheme == "https" || (url.scheme == "http" && ServerURL.parse(url.absoluteString)?.isLoopback == true)
    }

    /// One connection: events until the server ends the stream (returns) or an error (throws, typed: a pin refusal is
    /// `.certificate`, a refused request `.http(status:)`).
    // shortcut: a pin approved while the stream is open applies from the next reconnect, the open connection is not reset.
    public func stream(_ url: URL, authorization: String?, onConnect: @Sendable () -> Void,
                       onEvent: @Sendable (SSEEvent) -> Void) async throws(ConsoleError) {
        guard Self.allowed(url) else {
            throw .blocked(origin: ServerURL.origin(of: url.absoluteString) ?? url.absoluteString)
        }
        var req = URLRequest(url: url)
        req.setValue("text/event-stream", forHTTPHeaderField: "Accept")
        if let authorization { req.setValue(authorization, forHTTPHeaderField: "Authorization") }
        let origin = url.host.map { ServerURL.origin(scheme: url.scheme ?? "https", host: $0, port: url.port) }
        let before = origin.map { trust.handshakeCount(for: $0) } ?? 0
        do {
            let (bytes, resp) = try await session.bytes(for: req, delegate: ChallengeForwarder(loader))
            guard let http = resp as? HTTPURLResponse else { throw ConsoleError.unreachable("not an HTTP response") }
            guard http.statusCode == 200 else { throw ConsoleError.http(status: http.statusCode, retryAfter: nil) }
            onConnect()
            // Cancel the request itself on cancellation: a quiet stream (keepalive comments only) must not outlive its task.
            let task = bytes.task
            try await withTaskCancellationHandler {
                var parser = SSEParser()
                for try await b in bytes { if let e = parser.feed(b) { onEvent(e) } }
            } onCancel: { task.cancel() }
        } catch let e as ConsoleError {
            throw e
        } catch let e as URLError {
            if !Task.isCancelled, let stop = URLSessionTransport.certificateStop(e, origin: origin, trust: trust, handshakesBefore: before),
               case let .certificate(issue)? = stop.stop { throw .certificate(issue) }
            throw .unreachable(TransportError.from(e, url: url).description)
        } catch {
            throw .unreachable(error.localizedDescription)
        }
    }

    /// Reconnects after `retry` seconds until cancelled. Returns the error that ended it when a retry cannot fix it
    /// (401/403, a certificate refusal, a refused plain-http address); nil when cancelled.
    public func run(_ url: URL, authorization: String?, retry: TimeInterval = 3, onConnect: @escaping @Sendable () -> Void,
                    onDrop: @escaping @Sendable () -> Void, onEvent: @escaping @Sendable (SSEEvent) -> Void) async -> ConsoleError? {
        while !Task.isCancelled {
            do {
                try await stream(url, authorization: authorization, onConnect: onConnect, onEvent: onEvent)
            } catch {
                switch error {
                case .http(401, _), .http(403, _), .certificate, .blocked: return error
                default: break
                }
            }
            if Task.isCancelled { break }
            onDrop()
            try? await Task.sleep(nanoseconds: UInt64(retry * 1_000_000_000))
        }
        return nil
    }
}

/// `session.bytes(for:)` does not hand the server-trust challenge to the session delegate; a task delegate does, so
/// forward it to the very same pin check the request path uses (and refuse redirects, as that path does).
private final class ChallengeForwarder: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    let loader: CappedLoader
    init(_ l: CappedLoader) { loader = l }
    func urlSession(_ session: URLSession, task: URLSessionTask, didReceive challenge: URLAuthenticationChallenge,
                    completionHandler: @escaping @Sendable (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        loader.urlSession(session, didReceive: challenge, completionHandler: completionHandler)
    }
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}
