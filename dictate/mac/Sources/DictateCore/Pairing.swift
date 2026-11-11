// Whisper Dictate (macOS) — getting a per-device `wak_` key by pairing code (P8.1 item 6, plan §2.2, contract §3).
// The console shows a code (`ABCD-EFG2`, 10 minutes, one use); this Mac trades it for a key with
// `POST /v1/dictate/pair` — a route outside the sign-in gate, the code IS the credential — and the key goes to the
// Keychain. The key never passes through the clipboard and is never logged. Unpair revokes the key on the server
// (`DELETE /v1/dictate/pair` with the key as Bearer, 204) when it is reachable; the Keychain item goes either way.
import Foundation

public enum PairingCode {
    /// The #50 alphabet: `^[A-HJ-NP-Z]{4}-[A-HJ-NP-Z2-9]{4}$`.
    public static let pattern = "^[A-HJ-NP-Z]{4}-[A-HJ-NP-Z2-9]{4}$"
    public static let length = 8

    /// A dash of any kind (macOS smart dashes turn `-` into an en dash) or a space: not part of the code.
    static func isSeparator(_ c: Character) -> Bool {
        c.isWhitespace || c.unicodeScalars.contains { $0.properties.generalCategory == .dashPunctuation || $0.value == 0x2212 }
    }

    /// Typed or pasted text → `ABCD-EFG2`, or nil. Accepts lower case, spaces and any dash, with or without.
    public static func normalise(_ raw: String) -> String? {
        let letters = raw.uppercased().filter { !isSeparator($0) }
        guard letters.count == length else { return nil }
        let code = String(letters.prefix(4)) + "-" + String(letters.suffix(4))
        return code.range(of: pattern, options: .regularExpression) != nil ? code : nil
    }

    /// What the field shows while typing: upper case, at most 8 characters, the dash after the fourth.
    public static func formatTyping(_ raw: String) -> String {
        let letters = String(raw.uppercased().filter { !isSeparator($0) }.prefix(length))
        return letters.count > 4 ? String(letters.prefix(4)) + "-" + String(letters.dropFirst(4)) : letters
    }
}

/// The device as the server will name its key: `Whisper Dictate — <name>`.
public enum PairingDevice {
    public static let maxNameLength = 64

    /// The Mac's ComputerName with control characters stripped, whitespace trimmed, capped at 64 characters.
    public static func name(fromComputerName raw: String) -> String {
        let clean = raw.unicodeScalars.filter { !PairingDevice.isControl($0) }
        let text = String(String.UnicodeScalarView(clean)).trimmingCharacters(in: .whitespacesAndNewlines)
        let capped = String(text.prefix(maxNameLength)).trimmingCharacters(in: .whitespaces)
        return capped.isEmpty ? "Mac" : capped
    }

    static func isControl(_ s: Unicode.Scalar) -> Bool {
        switch s.properties.generalCategory {
        case .control, .lineSeparator, .paragraphSeparator: return true
        default: return false
        }
    }

    /// `mac/0.1.0`.
    public static func client(version: String) -> String { "mac/\(version)" }
}

public struct PairedKey: Equatable, Sendable {
    public var key: String
    public var keyID: String
    /// The name the server gave the key (`Whisper Dictate — Studio Mac`).
    public var name: String
    public var scopes: [String]
    public var appVersion: String
}

/// Why pairing did not work, and the sentence for it.
public enum PairingFailure: Error, Equatable, Sendable {
    /// 401 `bad_code`: unknown, expired or cancelled.
    case badCode
    /// 409 `code_used`.
    case codeUsed
    /// 409 `too_many_keys` (or another 409).
    case keyLimit(String)
    /// 422 `bad_device`.
    case badDevice
    /// 429.
    case tooManyTries(retryAfter: Int?)
    /// 404 / 405: an app without pairing.
    case unsupported
    case http(Int, String)
    /// 201 without a key.
    case badReply
    /// Not reached.
    case unreachable(String)
    /// The server's certificate is not trusted yet / changed: nothing was sent (the code is NOT used up).
    case certificate(CertificateIssue)
    /// The code did not look like a code: nothing was sent.
    case malformedCode

    public static let codeDidNotWork = "That code didn't work — it may have expired, or the server restarted since it was made. Make a new code in the console."
    public static let codeAlreadyUsed = "That code was already used. Make a new code in the console."

    public var message: String {
        switch self {
        case .malformedCode: return "A code looks like ABCD-EFG2 — check the characters."
        // 77-7 state 5 (approved image): one sentence for a wrong, expired or used code.
        case .badCode: return Self.codeDidNotWork
        case .codeUsed: return Self.codeAlreadyUsed
        case let .keyLimit(detail): return "This server has reached its limit of API keys" + (detail.isEmpty ? "." : " (\(detail)).")
            + " Revoke one in the console, then try again."
        case .badDevice: return "The server didn't accept this Mac's name. Try again, or use a key instead."
        case let .tooManyTries(after):
            return after.map { "Too many tries — wait \($0) s, then try again." } ?? "Too many tries — wait a minute, then try again."
        case .unsupported: return "This server is too old to pair with a code. Update Whisper ASR, or use a key instead."
        case let .http(code, detail): return "The server answered HTTP \(code)" + (detail.isEmpty ? "." : ": \(detail)")
        case .badReply: return "The server's answer had no key. Try again."
        case let .unreachable(detail): return "Can't reach the server" + (detail.isEmpty ? "." : " (\(detail)).")
        case let .certificate(issue): return issue.error.message
        }
    }
}

/// What revoking the key on the server came to (the Keychain item is deleted whichever it is).
public enum UnpairOutcome: Equatable, Sendable {
    /// 204: the server revoked the key.
    case revoked
    /// 401 (locked server) or 410 `already_revoked` (open server): the key was already revoked or never worked.
    case alreadyGone
    /// The server could not be asked (offline, certificate): the key stays on the server until revoked in the console.
    case notReached(String)
}

public struct PairingClient: Sendable {
    public static let path = "/v1/dictate/pair"
    public static let timeout: TimeInterval = 10

    public var appURL: String
    public let transport: any HTTPTransport

    public init(appURL: String, transport: any HTTPTransport = URLSessionTransport.shared) {
        self.appURL = appURL
        self.transport = transport
    }

    func url() -> URL? {
        guard ServerURL.parse(appURL) != nil else { return nil }
        return URL(string: appURL.trimmingCharacters(in: .whitespaces).trimmingSuffix("/") + Self.path)
    }

    /// `POST /v1/dictate/pair`. No Authorization header: the code is the credential.
    public func request(code: String, deviceName: String, clientVersion: String) -> HTTPRequest? {
        guard let u = url() else { return nil }
        let body: [String: Any] = ["code": code,
                                   "device": ["name": PairingDevice.name(fromComputerName: deviceName),
                                              "client": PairingDevice.client(version: clientVersion)]]
        return HTTPRequest(method: "POST", url: u, headers: ["Content-Type": "application/json", "Accept": "application/json"],
                           body: (try? JSONSerialization.data(withJSONObject: body, options: [.sortedKeys])) ?? Data(),
                           timeout: Self.timeout)
    }

    public func pair(code rawCode: String, deviceName: String, clientVersion: String) async -> Result<PairedKey, PairingFailure> {
        guard let code = PairingCode.normalise(rawCode) else { return .failure(.malformedCode) }
        guard let req = request(code: code, deviceName: deviceName, clientVersion: clientVersion) else {
            return .failure(.unreachable("the address is not valid"))
        }
        let resp: HTTPResponse
        do { resp = try await transport.send(req) } catch {
            if case let .certificate(issue)? = error.stop { return .failure(.certificate(issue)) }
            return .failure(.unreachable(error.description))
        }
        return Self.classify(resp)
    }

    public static func classify(_ resp: HTTPResponse) -> Result<PairedKey, PairingFailure> {
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        let code = AppClient.errorDetailCode(json)
        let detail = AppClient.errorDetail(json)
        switch resp.status {
        case 201:
            guard let key = json?["key"] as? String, !key.isEmpty else { return .failure(.badReply) }
            return .success(PairedKey(key: key, keyID: (json?["key_id"] as? String) ?? "", name: (json?["name"] as? String) ?? "",
                                      scopes: (json?["scopes"] as? [String]) ?? [],
                                      appVersion: ((json?["app"] as? [String: Any])?["version"] as? String) ?? ""))
        case 401: return .failure(.badCode)
        case 409 where code == "code_used": return .failure(.codeUsed)
        case 409: return .failure(.keyLimit(code == "too_many_keys" ? "" : detail))
        case 422: return .failure(.badDevice)
        case 429: return .failure(.tooManyTries(retryAfter: resp.header("Retry-After").flatMap { Int($0) }))
        case 404, 405: return .failure(.unsupported)
        default: return .failure(.http(resp.status, detail))
        }
    }

    /// `DELETE /v1/dictate/pair` with the key as Bearer: the key revokes itself.
    public func unpair(key: String) async -> UnpairOutcome {
        guard let u = url() else { return .notReached("the address is not valid") }
        let req = HTTPRequest(method: "DELETE", url: u, headers: ["Authorization": "Bearer \(key)", "Accept": "application/json"],
                              timeout: Self.timeout)
        do {
            let resp = try await transport.send(req)
            switch resp.status {
            case 200, 204: return .revoked
            case 401, 404, 410: return .alreadyGone
            default: return .notReached("HTTP \(resp.status)")
            }
        } catch { return .notReached(error.description) }
    }
}

private extension String {
    func trimmingSuffix(_ s: Character) -> String {
        var t = self
        while t.last == s { t.removeLast() }
        return t
    }
}

extension AppClient {
    /// The server's machine-readable code (`{"error": {"code": "code_used"}}` or `{"code": …}`), "" when none.
    static func errorDetailCode(_ json: [String: Any]?) -> String {
        if let e = json?["error"] as? [String: Any], let c = e["code"] as? String { return c }
        return (json?["code"] as? String) ?? ""
    }
}
