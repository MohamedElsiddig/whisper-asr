// Whisper Dictate (macOS) — test doubles for the remote-server work (P8.1 item 6): a fake TLS layer in front of any
// transport (it asks the real `TrustStore` about the certificate a server "presents" before a single byte of the
// request is passed on, and counts what was sent), and a transport that maps a remote-looking address onto the local
// `FakeApp`. Real TLS end to end is the QA stage's job (an nginx container); these keep the logic honest without it.
import DictateCore
import Foundation

/// Stands in for the TLS handshake of an https server. `presented` is the leaf certificate (DER) the server shows;
/// `systemTrusted` is whether a CA vouches for it. A handshake the pin check refuses fails with the same
/// `TransportError.stop` the real transport gives, and the inner transport never sees the request.
public final class TLSGateTransport: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    private let inner: any HTTPTransport
    public let trust: TrustStore
    private var _presented: Data
    private var _systemTrusted: Bool
    private var _bodyBytesSent = 0
    private var _requestsSent = 0
    private var _handshakes = 0

    public init(inner: any HTTPTransport, trust: TrustStore, presented: Data, systemTrusted: Bool = false) {
        self.inner = inner
        self.trust = trust
        _presented = presented
        _systemTrusted = systemTrusted
    }

    /// The server now presents another certificate.
    public func present(_ der: Data, systemTrusted: Bool = false) {
        lock.withLock { _presented = der; _systemTrusted = systemTrusted }
    }
    /// Bytes of request bodies (and headers' values) that reached the server side. Must stay 0 after a refused handshake.
    public var bodyBytesSent: Int { lock.withLock { _bodyBytesSent } }
    public var requestsSent: Int { lock.withLock { _requestsSent } }
    public var handshakes: Int { lock.withLock { _handshakes } }

    public func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        guard request.url.scheme == "https" else {
            lock.withLock { _requestsSent += 1; _bodyBytesSent += request.body.count }
            return try await inner.send(request)
        }
        let (der, sys) = lock.withLock { (_presented, _systemTrusted) }
        let origin = ServerURL.origin(scheme: "https", host: request.url.host ?? "", port: request.url.port)
        lock.withLock { _handshakes += 1 }
        guard let leaf = CertificateInfo.parse(der: der) else { throw TransportError("unreadable certificate") }
        switch trust.decide(origin: origin, leaf: leaf, systemTrusted: sys) {
        case .proceed: break
        case let .untrusted(a): throw TransportError("untrusted certificate", stop: .certificate(.untrusted(a)))
        case let .changed(c): throw TransportError("certificate changed", stop: .certificate(.changed(c)))
        }
        lock.withLock { _requestsSent += 1; _bodyBytesSent += request.body.count }
        return try await inner.send(request)
    }
}

/// Sends a request meant for `fromOrigin` (an address that looks remote, e.g. `http://gpu-laptop.local:9000`) to the
/// local `FakeApp` instead, over plain http: the app logic sees a remote server, the bytes stay on 127.0.0.1.
public final class HostMapTransport: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    private let inner: any HTTPTransport
    private let map: [String: String]
    private var _seen: [HTTPRequest] = []

    /// `map`: origin (`http://gpu-laptop.local:9000`, `https://gpu-laptop.local:8443`) → FakeApp url (`http://127.0.0.1:50123`).
    public init(map: [String: String], inner: any HTTPTransport = URLSessionTransport()) {
        self.map = map
        self.inner = inner
    }

    /// The requests as the app made them (before the rewrite).
    public var seen: [HTTPRequest] { lock.withLock { _seen } }

    public func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        lock.withLock { _seen.append(request) }
        let origin = ServerURL.origin(scheme: request.url.scheme ?? "http", host: request.url.host ?? "", port: request.url.port)
        guard let target = map[origin], var c = URLComponents(string: target) else { throw TransportError("no route to \(origin)") }
        c.path = request.url.path
        c.percentEncodedQuery = request.url.query
        var r = request
        r.url = c.url ?? request.url
        return try await inner.send(r)
    }
}
