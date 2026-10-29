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
}

public protocol HTTPTransport: Sendable {
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse
}

/// URLSession, ephemeral (no cookies, no cache, nothing on disk).
public final class URLSessionTransport: HTTPTransport {
    public static let shared = URLSessionTransport()
    private let session: URLSession

    public init() {
        let cfg = URLSessionConfiguration.ephemeral
        cfg.requestCachePolicy = .reloadIgnoringLocalCacheData
        cfg.urlCache = nil
        cfg.httpCookieStorage = nil
        session = URLSession(configuration: cfg)
    }

    public func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        var req = URLRequest(url: request.url, cachePolicy: .reloadIgnoringLocalCacheData,
                             timeoutInterval: request.timeout)
        req.httpMethod = request.method
        if request.method != "GET" { req.httpBody = request.body }
        for (k, v) in request.headers { req.setValue(v, forHTTPHeaderField: k) }
        do {
            let (data, response) = try await session.data(for: req)
            guard let http = response as? HTTPURLResponse else { throw TransportError("not an HTTP response") }
            var headers: [String: String] = [:]
            for (k, v) in http.allHeaderFields { headers["\(k)"] = "\(v)" }
            return HTTPResponse(status: http.statusCode, headers: headers, body: data)
        } catch let e as TransportError {
            throw e
        } catch let e as URLError {
            throw TransportError(e.code == .timedOut ? "timed out" : e.localizedDescription)
        } catch {
            throw TransportError(error.localizedDescription)
        }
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
