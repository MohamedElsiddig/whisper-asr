// Whisper Dictate (macOS) — what `APP_URL` may be (P8.1 item 6, plan §2.4, shared vectors
// dictate/testdata/server_url_policy.json): the origin a credential and a certificate pin belong to, the
// plain-http rules (allow / amber warning / refuse) and the "password over plain http" stop.
import Foundation

/// A parsed server address. `host` is lower-case, without the brackets of an IPv6 literal.
public struct ServerAddress: Equatable, Sendable {
    public var scheme: String
    public var host: String
    public var port: Int?

    public var isHTTPS: Bool { scheme == "https" }
    public var isIPv4: Bool { ServerURL.isIPv4(host) }
    public var isIPv6: Bool { host.contains(":") }
    /// 127.0.0.0/8, `localhost`, `::1`.
    public var isLoopback: Bool {
        host == "localhost" || host == "::1" || (isIPv4 && host.hasPrefix("127."))
    }

    /// `https://gpu-laptop.local:8443` (the default port of the scheme is left out): the Keychain account, the pin's key.
    public var origin: String { ServerURL.origin(scheme: scheme, host: host, port: port) }
    /// The host as shown to a person (`gpu-laptop.local`, `192.168.1.50`, `[::1]`).
    public var displayHost: String { isIPv6 ? "[\(host)]" : host }
}

public enum ServerURL {
    /// The amber line under a plain-http address (77-10).
    public static let plainWarning = "Not encrypted — someone on this network could read your dictations and the key."
    /// The red line for plain http to a real domain (77-10): the value is not saved.
    public static let domainRefusal = "Use https:// for a domain name (macOS blocks plain http)."
    /// Every malformed value.
    public static let malformed = "Use a full address, e.g. http://127.0.0.1:9000"

    public enum Verdict: Equatable, Sendable {
        case allow
        /// Allowed; show this amber text.
        case warn(String)
        /// Not saved; show this red text.
        case refuse(String)

        public var isRefused: Bool { if case .refuse = self { return true }; return false }
        public var text: String? {
            switch self {
            case .allow: return nil
            case let .warn(t), let .refuse(t): return t
            }
        }
    }

    /// Strict parse: http/https, a host of letters, digits, `.` and `-` (or an IPv6 literal), an optional port 1…65535,
    /// no spaces, no credentials. A path, query or fragment is ignored.
    public static func parse(_ raw: String) -> ServerAddress? {
        let text = raw.trimmingCharacters(in: .whitespaces)
        guard !text.isEmpty, !text.unicodeScalars.contains(where: { $0.properties.isWhitespace || $0.value < 0x20 }),
              let sep = text.range(of: "://") else { return nil }
        let scheme = text[..<sep.lowerBound].lowercased()
        guard scheme == "http" || scheme == "https" else { return nil }
        let rest = text[sep.upperBound...]
        let authority = rest.prefix { !"/?#".contains($0) }
        guard !authority.contains("@"), !authority.isEmpty else { return nil }
        var host: String
        var portText: Substring? = nil
        if authority.hasPrefix("[") {
            guard let close = authority.firstIndex(of: "]") else { return nil }
            host = String(authority[authority.index(after: authority.startIndex)..<close]).lowercased()
            let after = authority[authority.index(after: close)...]
            if !after.isEmpty {
                guard after.hasPrefix(":") else { return nil }
                portText = after.dropFirst()
            }
            guard !host.isEmpty, host.contains(":"),
                  host.unicodeScalars.allSatisfy({ CharacterSet(charactersIn: "0123456789abcdef:.").contains($0) })
            else { return nil }
        } else {
            let parts = authority.split(separator: ":", maxSplits: 1, omittingEmptySubsequences: false)
            host = String(parts[0]).lowercased()
            if parts.count == 2 { portText = parts[1] }
            guard !host.isEmpty,
                  host.unicodeScalars.allSatisfy({ CharacterSet(charactersIn: "abcdefghijklmnopqrstuvwxyz0123456789.-").contains($0) })
            else { return nil }
        }
        var port: Int? = nil
        if let portText {
            guard !portText.isEmpty, portText.allSatisfy(\.isASCII), portText.allSatisfy(\.isNumber),
                  let p = Int(portText), (1...65535).contains(p) else { return nil }
            port = p
        }
        return ServerAddress(scheme: scheme, host: host, port: port)
    }

    /// `scheme://host[:port]`, lower-case, the scheme's default port left out. Same text for a URL and for a TLS challenge.
    public static func origin(scheme: String, host: String, port: Int?) -> String {
        let s = scheme.lowercased()
        var h = host.lowercased()
        if h.contains(":") && !h.hasPrefix("[") { h = "[\(h)]" }
        let defaultPort = s == "https" ? 443 : 80
        if let port, port != defaultPort { return "\(s)://\(h):\(port)" }
        return "\(s)://\(h)"
    }

    /// The origin of an `APP_URL` (nil when it does not parse).
    public static func origin(of url: String) -> String? { parse(url)?.origin }

    /// The host to show (`gpu-laptop.local`); the raw text's best guess when it does not parse.
    public static func displayHost(of url: String) -> String {
        if let a = parse(url) { return a.displayHost }
        return url.replacingOccurrences(of: "https://", with: "").replacingOccurrences(of: "http://", with: "")
            .split(separator: "/").first.map(String.init) ?? url
    }

    /// Not this Mac's own server: Keychain, certificate pin and the remote wording apply.
    public static func isRemote(_ url: String) -> Bool {
        guard let a = parse(url) else { return false }
        return !a.isLoopback
    }

    public static func isIPv4(_ host: String) -> Bool {
        let p = host.split(separator: ".", omittingEmptySubsequences: false)
        return p.count == 4 && p.allSatisfy { !$0.isEmpty && $0.count <= 3 && $0.allSatisfy(\.isASCII) && $0.allSatisfy(\.isNumber) && Int($0)! <= 255 }
    }

    /// §2.4 for a typed Server URL.
    public static func evaluate(_ raw: String) -> Verdict {
        guard let a = parse(raw) else { return .refuse(malformed) }
        if a.isHTTPS || a.isLoopback { return .allow }
        // macOS lets plain http through only for IP addresses, `.local` names and bare names.
        if a.isIPv4 || a.isIPv6 || a.host.hasSuffix(".local") || !a.host.contains(".") { return .warn(plainWarning) }
        return .refuse(domainRefusal)
    }

    /// The password would cross the network unencrypted: plain http, not this Mac, and the owner has not said
    /// `Send anyway` for this origin (`ALLOW_PLAIN_PASSWORD`). A `wak_` key is never blocked (revocable, opens no console).
    public static func passwordBlocked(appURL: String, credential: CredentialKind, allowPlainPassword: String) -> Bool {
        guard credential == .password, let a = parse(appURL), !a.isHTTPS, !a.isLoopback else { return false }
        return allowPlainPassword != a.origin
    }
}

/// What the stored secret is: a `wak_` per-device key, the console password, or nothing.
public enum CredentialKind: String, Sendable {
    case none, key, password

    public static let keyPrefix = "wak_"

    public static func of(secret: String) -> CredentialKind {
        secret.isEmpty ? .none : (secret.hasPrefix(keyPrefix) ? .key : .password)
    }
}
