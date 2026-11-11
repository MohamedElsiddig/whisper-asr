// Whisper Dictate (macOS) — certificate pinning for a self-signed server (P8.1 item 6, plan §2.3).
// The identity of a server is the SHA-256 of its leaf certificate's SubjectPublicKeyInfo (the KEY, not the
// certificate: a re-issued certificate with the same key still matches). A small DER walker finds the SPKI
// (`Certificate → tbsCertificate → [0] version? → serial, signature, issuer, validity, subject, SPKI`); the shared
// vectors are dictate/testdata/tls_pins.json. `TrustStore` keeps one pin per origin and decides each handshake:
//   system-trusted and no pin → proceed · pin and same key → proceed (hostname/SAN ignored) · pin and another key →
//   HARD STOP (`changed`) · no pin and not system-trusted → stop and ask (`untrusted`, trust on first use).
import CryptoKit
import Foundation

/// The SHA-256 of a SubjectPublicKeyInfo.
public struct TLSFingerprint: Equatable, Hashable, Sendable {
    public let sha256: Data

    public init?(sha256: Data) {
        guard sha256.count == 32 else { return nil }
        self.sha256 = sha256
    }

    /// `sha256/<base64>`, the dictate.conf `TLS_PIN` value.
    public init?(pin: String) {
        guard pin.hasPrefix("sha256/"), let d = Data(base64Encoded: String(pin.dropFirst(7))) else { return nil }
        self.init(sha256: d)
    }

    public var pin: String { "sha256/" + sha256.base64EncodedString() }
    /// All 64 hex characters, upper-case (the Details row).
    public var hex: String { sha256.map { String(format: "%02X", $0) }.joined() }
    /// The first 32 hex characters as 8 groups of 4 (`AB12 CD34 …`): the display form, shown on the console too.
    public var short: String { Self.groups(String(hex.prefix(32)), size: 4).joined(separator: " ") }
    /// The same 32 characters on two lines of 4 groups (the certificate window, 77-9).
    public var shortLines: [String] {
        let g = Self.groups(String(hex.prefix(32)), size: 4)
        return [g[0..<4].joined(separator: " "), g[4..<8].joined(separator: " ")]
    }
    /// The short form's first 4 groups (`AB12 CD34 EF56 7890`, the Certificate row: "Pinned · AB12 CD34 EF56 7890").
    public var row: String { shortLines[0] }

    static func groups(_ s: String, size: Int) -> [String] {
        stride(from: 0, to: s.count, by: size).map { i in
            let a = s.index(s.startIndex, offsetBy: i), b = s.index(a, offsetBy: min(size, s.count - i))
            return String(s[a..<b])
        }
    }
}

/// What the walker reads from a leaf certificate.
public struct CertificateInfo: Equatable, Sendable {
    public var fingerprint: TLSFingerprint
    /// The common name, else the organisation, else "".
    public var subject: String
    public var notAfter: Date?

    /// nil for anything that is not a well-formed certificate (empty, truncated, other DER): never a crash.
    public static func parse(der: Data) -> CertificateInfo? {
        let b = [UInt8](der)
        guard let cert = DER.node(b, at: 0, limit: b.count), cert.tag == 0x30,
              let top = DER.children(b, of: cert), let tbs = top.first, tbs.tag == 0x30,
              let f = DER.children(b, of: tbs) else { return nil }
        let i = (f.first?.tag == 0xA0) ? 1 : 0                  // the optional [0] version (v1 has none)
        guard f.count >= i + 6, f[i + 5].tag == 0x30 else { return nil }
        let spki = f[i + 5]
        guard let fp = TLSFingerprint(sha256: Data(SHA256.hash(data: b[spki.start..<spki.end]))) else { return nil }
        return CertificateInfo(fingerprint: fp, subject: DER.subjectName(b, f[i + 4]), notAfter: DER.notAfter(b, f[i + 3]))
    }
}

/// Just enough DER to walk an X.509 certificate.
enum DER {
    struct Node {
        var tag: UInt8
        var start: Int            // the tag byte
        var contentStart: Int
        var end: Int
    }

    static func node(_ b: [UInt8], at i: Int, limit: Int) -> Node? {
        guard i >= 0, i + 2 <= limit, limit <= b.count else { return nil }
        let tag = b[i]
        guard tag & 0x1F != 0x1F else { return nil }            // multi-byte tags do not occur in a certificate's frame
        var len = Int(b[i + 1])
        var p = i + 2
        if len & 0x80 != 0 {
            let n = len & 0x7F
            guard n >= 1, n <= 4, p + n <= limit else { return nil }
            len = 0
            for k in 0..<n { len = (len << 8) | Int(b[p + k]) }
            p += n
        }
        guard len >= 0, p + len <= limit else { return nil }
        return Node(tag: tag, start: i, contentStart: p, end: p + len)
    }

    static func children(_ b: [UInt8], of n: Node) -> [Node]? {
        var out: [Node] = []
        var p = n.contentStart
        while p < n.end {
            guard let c = node(b, at: p, limit: n.end) else { return nil }
            out.append(c)
            p = c.end
        }
        return out
    }

    /// RelativeDistinguishedNames → the common name, else the organisation.
    static func subjectName(_ b: [UInt8], _ name: Node) -> String {
        var cn: String? = nil, org: String? = nil
        for rdn in children(b, of: name) ?? [] {
            for atv in children(b, of: rdn) ?? [] {
                guard let parts = children(b, of: atv), parts.count == 2, parts[0].tag == 0x06 else { continue }
                let oid = Array(b[parts[0].contentStart..<parts[0].end])
                let text = string(b, parts[1]) ?? ""
                if oid == [0x55, 0x04, 0x03], cn == nil { cn = text }
                if oid == [0x55, 0x04, 0x0A], org == nil { org = text }
            }
        }
        return cn ?? org ?? ""
    }

    static func string(_ b: [UInt8], _ n: Node) -> String? {
        let bytes = Array(b[n.contentStart..<n.end])
        switch n.tag {
        case 0x1E:                                                // BMPString
            var u: [UInt16] = []
            var i = 0
            while i + 1 < bytes.count { u.append(UInt16(bytes[i]) << 8 | UInt16(bytes[i + 1])); i += 2 }
            return String(decoding: u, as: UTF16.self)
        case 0x0C: return String(bytes: bytes, encoding: .utf8)
        default: return String(bytes: bytes, encoding: .utf8) ?? String(bytes: bytes, encoding: .isoLatin1)
        }
    }

    /// Validity ::= SEQUENCE { notBefore, notAfter } (UTCTime or GeneralizedTime).
    static func notAfter(_ b: [UInt8], _ validity: Node) -> Date? {
        guard let t = children(b, of: validity), t.count == 2 else { return nil }
        let text = String(bytes: b[t[1].contentStart..<t[1].end], encoding: .ascii) ?? ""
        var digits = text.hasSuffix("Z") ? String(text.dropLast()) : text
        guard digits.allSatisfy(\.isNumber) else { return nil }
        if t[1].tag == 0x17 {                                     // UTCTime YYMMDDHHMM[SS]
            guard digits.count == 10 || digits.count == 12, let yy = Int(digits.prefix(2)) else { return nil }
            digits = (yy >= 50 ? "19" : "20") + digits
        } else if t[1].tag != 0x18 {                              // GeneralizedTime YYYYMMDDHHMM[SS]
            return nil
        }
        guard digits.count == 12 || digits.count == 14 else { return nil }
        if digits.count == 12 { digits += "00" }
        let n = digits.map { Int(String($0))! }
        func v(_ a: Int, _ c: Int) -> Int { n[a..<c].reduce(0) { $0 * 10 + $1 } }
        var comps = DateComponents()
        comps.year = v(0, 4); comps.month = v(4, 6); comps.day = v(6, 8)
        comps.hour = v(8, 10); comps.minute = v(10, 12); comps.second = v(12, 14)
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        return cal.date(from: comps)
    }
}

// MARK: what a handshake found

/// The server presented a key nobody has approved yet (trust on first use).
public struct CertificateApproval: Equatable, Sendable {
    public var origin: String
    public var fingerprint: TLSFingerprint
    public var subject: String
    public var notAfter: Date?

    public init(origin: String, fingerprint: TLSFingerprint, subject: String, notAfter: Date?) {
        self.origin = origin
        self.fingerprint = fingerprint
        self.subject = subject
        self.notAfter = notAfter
    }

    public var host: String { ServerURL.displayHost(of: origin) }
}

/// A pinned origin presented another key. Nothing is sent to it.
public struct CertificateChange: Equatable, Sendable {
    public var origin: String
    public var pinned: TLSFingerprint
    public var now: TLSFingerprint

    public init(origin: String, pinned: TLSFingerprint, now: TLSFingerprint) {
        self.origin = origin
        self.pinned = pinned
        self.now = now
    }

    public var host: String { ServerURL.displayHost(of: origin) }
}

public enum CertificateIssue: Equatable, Sendable {
    case untrusted(CertificateApproval)
    case changed(CertificateChange)

    public var origin: String {
        switch self {
        case let .untrusted(a): return a.origin
        case let .changed(c): return c.origin
        }
    }

    public var error: DictateError {
        switch self {
        case let .untrusted(a): return .untrustedCertificate(origin: a.origin, spki: a.fingerprint, subject: a.subject, notAfter: a.notAfter)
        case let .changed(c): return .certificateChanged(origin: c.origin, pinned: c.pinned, now: c.now)
        }
    }
}

/// One pin per origin, and the verdict on each handshake. Thread-safe: URLSession calls it from its own queue.
public final class TrustStore: @unchecked Sendable {
    /// The process-wide store behind `URLSessionTransport.shared`. The app loads the pin of the current APP_URL from
    /// dictate.conf into it (`apply(config:)`); tests make their own.
    public static let shared = TrustStore()

    /// How the last accepted handshake of an origin was trusted (the Test's secure-link line).
    public enum Link: Equatable, Sendable { case pinned, trustedByCA }

    public enum Decision: Equatable, Sendable {
        case proceed(Link)
        case untrusted(CertificateApproval)
        case changed(CertificateChange)
    }

    private let lock = NSLock()
    private var pins: [String: TLSFingerprint]
    private var issues: [String: CertificateIssue] = [:]
    private var links: [String: Link] = [:]
    /// Review S1: the key a CA vouched for this run (no pin). Another key that no CA vouches for is then a change.
    private var caKeys: [String: TLSFingerprint] = [:]
    /// Review S4: handshakes judged per origin, so a failed request only takes a certificate issue its own window saw.
    private var handshakes: [String: Int] = [:]
    /// Review W5: transports that must drop their kept-alive connections when a pin changes.
    private var pinListeners: [Int: @Sendable (String) -> Void] = [:]
    private var nextListener = 0
    /// Called after an explicit approve / forget / load changed a pin (the app saves TLS_PIN and the Keychain copy).
    private var _onPinChange: (@Sendable (String, TLSFingerprint?) -> Void)?

    public init(pins: [String: TLSFingerprint] = [:]) { self.pins = pins }

    public var onPinChange: (@Sendable (String, TLSFingerprint?) -> Void)? {
        get { lock.withLock { _onPinChange } }
        set { lock.withLock { _onPinChange = newValue } }
    }

    public func pin(for origin: String) -> TLSFingerprint? { lock.withLock { pins[origin] } }
    public func issue(for origin: String) -> CertificateIssue? { lock.withLock { issues[origin] } }
    public func link(for origin: String) -> Link? { lock.withLock { links[origin] } }

    /// Load a pin without telling `onPinChange` (dictate.conf is where it came from). nil removes it. A pin that differs
    /// from the one held still drops the transports' open connections (W5) and, like `set`, the key a CA vouched for this
    /// run (S1): a pin loaded or removed is the owner's word on this origin. Re-loading the same (or no) pin keeps it, so
    /// re-reading an unchanged dictate.conf does not wipe S1's memory.
    public func load(pin: TLSFingerprint?, for origin: String) {
        let listeners: [@Sendable (String) -> Void] = lock.withLock {
            let differs = pins[origin] != pin
            pins[origin] = pin
            issues[origin] = nil
            links[origin] = nil
            if differs { caKeys[origin] = nil }
            return differs ? Array(pinListeners.values) : []
        }
        for l in listeners { l(origin) }
    }

    /// Review W5: called (on any thread) after a pin of `origin` changed — approve, Forget, or another pin loaded. The
    /// transport rebuilds its session so no connection accepted under the old pin carries the next request.
    func addPinListener(_ f: @escaping @Sendable (String) -> Void) -> Int {
        lock.withLock {
            nextListener += 1
            pinListeners[nextListener] = f
            return nextListener
        }
    }

    func removePinListener(_ token: Int) { lock.withLock { pinListeners[token] = nil } }

    /// How many handshakes of `origin` were judged so far (review S4).
    func handshakeCount(for origin: String) -> Int { lock.withLock { handshakes[origin] ?? 0 } }

    /// dictate.conf → the pin of its APP_URL origin (empty TLS_PIN = none). Other origins' pins are left alone.
    public func apply(config: DictateConfig) {
        guard let origin = ServerURL.origin(of: config.appURL) else { return }
        load(pin: TLSFingerprint(pin: config.tlsPin), for: origin)
    }

    /// The owner said `Trust This Server` / `Trust the New Certificate`.
    public func approve(_ issue: CertificateIssue) {
        switch issue {
        case let .untrusted(a): set(a.fingerprint, for: a.origin)
        case let .changed(c): set(c.now, for: c.origin)
        }
    }

    /// `Forget`.
    public func forget(origin: String) { set(nil, for: origin) }

    private func set(_ pin: TLSFingerprint?, for origin: String) {
        let (cb, listeners): ((@Sendable (String, TLSFingerprint?) -> Void)?, [@Sendable (String) -> Void]) = lock.withLock {
            pins[origin] = pin
            issues[origin] = nil
            links[origin] = nil
            caKeys[origin] = nil
            return (_onPinChange, Array(pinListeners.values))
        }
        for l in listeners { l(origin) }
        cb?(origin, pin)
    }

    /// The verdict on one handshake (and what it leaves behind for `issue(for:)` / `link(for:)`).
    public func decide(origin: String, leaf: CertificateInfo, systemTrusted: Bool) -> Decision {
        lock.withLock {
            // S4: every handshake starts clean — only what THIS one finds is left behind.
            handshakes[origin, default: 0] += 1
            issues[origin] = nil
            links[origin] = nil
            if let pinned = pins[origin] {
                if pinned == leaf.fingerprint {
                    issues[origin] = nil
                    links[origin] = .pinned
                    return .proceed(.pinned)
                }
                let c = CertificateChange(origin: origin, pinned: pinned, now: leaf.fingerprint)
                issues[origin] = .changed(c)
                links[origin] = nil
                return .changed(c)
            }
            if systemTrusted {
                issues[origin] = nil
                links[origin] = .trustedByCA
                caKeys[origin] = leaf.fingerprint
                return .proceed(.trustedByCA)
            }
            if let seen = caKeys[origin], seen != leaf.fingerprint {
                // S1: a CA vouched for this origin earlier in this run and now another key no CA vouches for shows up —
                // not a friendly first contact: the same hard stop as a pinned key that changed.
                let c = CertificateChange(origin: origin, pinned: seen, now: leaf.fingerprint)
                issues[origin] = .changed(c)
                return .changed(c)
            }
            let a = CertificateApproval(origin: origin, fingerprint: leaf.fingerprint, subject: leaf.subject, notAfter: leaf.notAfter)
            issues[origin] = .untrusted(a)
            links[origin] = nil
            return .untrusted(a)
        }
    }

    /// A handshake whose leaf could not be read (not a certificate we can judge) leaves no issue behind; it still
    /// counts as a handshake of this origin (S4).
    func clearIssue(origin: String) {
        lock.withLock {
            handshakes[origin, default: 0] += 1
            issues[origin] = nil
        }
    }
}
