// Whisper Dictate (macOS) — the logic behind Settings → Server (design #77-6/7/9/10, plan §2): the address and its
// plain-http rules, the sign-in states (pair with a code · key · password · paired), the certificate row and the two
// certificate windows' content, Unpair. Headless: no AppKit/SwiftUI, every collaborator injected (config through
// `SettingsModel.updateServer`, the secret through a `SecretStore`, the network through an `HTTPTransport`, the pins
// through a `TrustStore`), so the views only draw what is here and call these methods.
//
// Where things live: `APP_URL`, `AUTH`, `TLS_PIN`, `ALLOW_PLAIN_PASSWORD` in dictate.conf; the secret of a REMOTE server in
// the login Keychain (account = origin), of this Mac's own server in dictate.conf's PASSWORD (owner answer 2). A
// credential is never carried from one origin to another: switching the address picks the new origin's own item.
import DictateCore
import Foundation
import Observation

/// 77-9: the Certificate row of the Server page.
public enum CertificateRow: Equatable, Sendable {
    /// Plain http: no row.
    case hidden
    /// https, nothing seen yet.
    case notChecked
    /// A CA vouches for it (no pin kept).
    case trustedByCA
    case pinned(TLSFingerprint)
    /// First connection: `Review…`.
    case notTrustedYet(CertificateApproval)
    /// A pinned server presented another key: `Review…`.
    case changed(CertificateChange)

    public var text: String {
        switch self {
        case .hidden: return ""
        case .notChecked: return "Not checked yet"
        case .trustedByCA: return "Trusted certificate"
        case let .pinned(f): return "Pinned · \(f.row)"
        case .notTrustedYet: return "Not trusted yet"
        case .changed: return "Changed"
        }
    }

    public enum Tone: Sendable { case neutral, ok, warn, error }
    public var tone: Tone {
        switch self {
        case .hidden, .notChecked: return .neutral
        case .trustedByCA, .pinned: return .ok
        case .notTrustedYet: return .warn
        case .changed: return .error
        }
    }

    /// The button: `Forget` (pinned) or `Review…` (not trusted yet / changed); nil = none.
    public var buttonTitle: String? {
        switch self {
        case .pinned: return "Forget"
        case .notTrustedYet, .changed: return "Review…"
        default: return nil
        }
    }
}

/// 77-9 (B, own alert window): what the certificate windows say. The first-contact window and the changed window,
/// with the second confirm for "Trust the New Certificate…".
public struct CertificatePrompt: Equatable, Sendable {
    public enum Kind: Sendable { case firstContact, changed }
    public var kind: Kind
    public var title: String
    public var message: String
    /// The fingerprint(s) as 2 lines × 4 groups (mono): first contact shows `fingerprint`; changed shows both.
    public var fingerprint: [String]
    public var pinned: [String]
    public var issuedTo: String?
    public var validUntil: String?
    /// The default button first: `Trust This Server` (first contact) / `Keep Blocked` (changed).
    public var cancelTitle: String
    public var trustTitle: String
    /// Changed only: `Trust the New Certificate…` opens a second confirm with `confirmTitle` / `confirmMessage`, whose
    /// default button is Cancel.
    public var confirmTitle: String?
    public var confirmMessage: String?
    public var issue: CertificateIssue

    /// 77-9 B, as drawn (`10 Nov 2028`).
    public static func validUntil(_ d: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_GB")
        f.dateFormat = "d MMM yyyy"
        return f.string(from: d)
    }

    public static func make(_ issue: CertificateIssue, now: Date = Date()) -> CertificatePrompt {
        switch issue {
        case let .untrusted(a):
            return CertificatePrompt(
                kind: .firstContact, title: "First connection to \(a.host)",
                message: "Its certificate is self-signed. Compare this fingerprint with the one in the console — System → "
                    + "Storage & access → API keys (the pairing card) or Access password → HTTPS — before you trust it.",
                fingerprint: a.fingerprint.shortLines, pinned: [], issuedTo: a.subject.isEmpty ? nil : a.subject,
                validUntil: a.notAfter.map(validUntil), cancelTitle: "Cancel", trustTitle: "Trust This Server",
                confirmTitle: nil, confirmMessage: nil, issue: issue)
        case let .changed(c):
            return CertificatePrompt(
                kind: .changed, title: "The certificate of \(c.host) changed",
                message: "Nothing was sent. This is expected only if the server was set up again with a new key "
                    + "(make tls ROTATE_KEY=1). It can also mean another machine is pretending to be \(c.host). "
                    + "Ask whoever runs it before you trust the new one.",
                fingerprint: c.now.shortLines, pinned: c.pinned.shortLines, issuedTo: nil, validUntil: nil,
                cancelTitle: "Keep Blocked", trustTitle: "Trust the New Certificate…",
                confirmTitle: "Trust the new certificate for \(c.host)?",
                confirmMessage: "Only do this if you know the server's key was changed on purpose. From now on this Mac "
                    + "sends your dictation and key to the machine holding it.",
                issue: issue)
        }
    }

    /// The second confirm's buttons: `Cancel` (default) and `Trust It`.
    public static let confirmCancel = "Cancel"
    public static let confirmTrust = "Trust It"
}

/// Review C1: how the certificate window behaves, by who opened it. Opened by the owner (Review…, pairing, Test, the
/// first run) it is today's approved 77-9 B window: it takes focus and Return presses the default button. Opened on its
/// own (a take or the monitor met the certificate) it never takes key focus and `Trust …` stays disabled for
/// `armDelay`, so a Return or a click meant for another app can never pin a key. The changed window's default is
/// always `Keep Blocked`.
public struct CertificateWindowPolicy: Equatable, Sendable {
    public enum Opener: Equatable, Sendable { case user, automatic }

    /// Seconds an automatically opened window keeps `Trust …` disabled after it appears.
    public static let armDelay: Double = 1.0

    /// Activate the app and make the window key.
    public var takesFocus: Bool
    /// Seconds before `Trust This Server` / `Trust the New Certificate…` can be pressed (0 = at once).
    public var trustDelay: Double
    /// Return presses `Trust This Server` (first contact, opened by the owner).
    public var trustIsDefault: Bool
    /// Return presses `Keep Blocked` / `Cancel`.
    public var cancelIsDefault: Bool

    public static func make(kind: CertificatePrompt.Kind, opener: Opener) -> CertificateWindowPolicy {
        let auto = opener == .automatic
        switch kind {
        case .firstContact:
            return CertificateWindowPolicy(takesFocus: !auto, trustDelay: auto ? armDelay : 0, trustIsDefault: !auto,
                                           cancelIsDefault: false)
        case .changed:
            return CertificateWindowPolicy(takesFocus: !auto, trustDelay: auto ? armDelay : 0, trustIsDefault: false,
                                           cancelIsDefault: true)
        }
    }
}

@MainActor @Observable public final class ServerSettings {
    /// 77-7's seven states.
    public enum SignInMode: Equatable, Sendable {
        /// 1: not signed in — `Pair with a Code…` and "Use a key or password instead".
        case signedOut
        /// 2: typing the code.
        case enteringCode
        /// 3: pairing… (spinner; the certificate window may open on top).
        case pairing
        /// 4: paired (`Studio Mac  wak_k3x9…  Unpair`), or a pasted key / saved password (`device` nil).
        case signedIn(kind: CredentialKind, device: String?, prefix: String?)
        /// 6: a secure field for a key.
        case enteringKey
        /// 7: a secure field for the console password.
        case enteringPassword
    }

    public static let passwordCaption = "For this Mac's own server or older setups. It opens the whole console."
    public static let keyShape = "That doesn't look like a key — keys start with wak_."
    public static let passwordLooksLikeKey = "That looks like a key (wak_…) — use a key instead."

    public private(set) var mode: SignInMode = .signedOut
    /// 5: the red line under the code field.
    public private(set) var pairError: String? = nil
    /// The red line under the address (a refused value is not saved) / the amber one (allowed, not encrypted).
    public private(set) var urlVerdict: ServerURL.Verdict = .allow
    public private(set) var urlError: String? = nil
    public private(set) var certificateRow: CertificateRow = .hidden
    /// The certificate window to show (nil = none).
    public private(set) var certificatePrompt: CertificatePrompt? = nil
    /// Who opened `certificatePrompt` (review C1): every path is the owner's except `certificateSeen(…, openedBy: .automatic)`.
    public private(set) var certificateOpener: CertificateWindowPolicy.Opener = .user
    /// How the window behaves for the prompt shown now (nil = none shown).
    public var certificateWindowPolicy: CertificateWindowPolicy? {
        certificatePrompt.map { CertificateWindowPolicy.make(kind: $0.kind, opener: certificateOpener) }
    }
    /// What Unpair came to (a line under the sign-in row).
    public private(set) var unpairNote: String? = nil
    public private(set) var credentialError: String? = nil
    /// The Server URL field's text (what is typed until it is committed; follows the file otherwise).
    public private(set) var urlText = ""
    @ObservationIgnored private var urlDirty = false
    /// The code being traded while the certificate window is open.
    @ObservationIgnored private var pendingCode: String? = nil

    @ObservationIgnored public let settings: SettingsModel
    @ObservationIgnored private let secrets: any SecretStore
    @ObservationIgnored private let trust: TrustStore
    @ObservationIgnored private let transport: any HTTPTransport
    @ObservationIgnored private let computerName: @MainActor () -> String
    @ObservationIgnored private let clientVersion: String
    @ObservationIgnored private let log: @MainActor (String) -> Void
    /// The credential, address or pin changed: ask the server again now (`ConnectionMonitor.configChanged`).
    @ObservationIgnored public var onChanged: (@MainActor () -> Void)? = nil

    public init(settings: SettingsModel, secrets: any SecretStore = KeychainStore.login, trust: TrustStore = .shared,
                transport: any HTTPTransport = URLSessionTransport.shared,
                computerName: @escaping @MainActor () -> String = { Host.current().localizedName ?? "Mac" },
                clientVersion: String = "dev", log: @escaping @MainActor (String) -> Void = { _ in }) {
        self.settings = settings
        self.secrets = secrets
        self.trust = trust
        self.transport = transport
        self.computerName = computerName
        self.clientVersion = clientVersion
        self.log = log
        refresh()
    }

    // MARK: derived

    private var config: DictateConfig { settings.saved }
    public var appURL: String { config.appURL }
    public var origin: String { ServerURL.origin(of: config.appURL) ?? config.appURL }
    public var isRemote: Bool { ServerURL.isRemote(config.appURL) }
    public var context: ServerContext { ServerContext(appURL: config.appURL, credential: storedCredential?.kind ?? .none) }

    /// The secret of the current origin and what it is. nil = nothing stored.
    private var storedCredential: (secret: StoredSecret, kind: CredentialKind)? {
        let s: StoredSecret?
        if config.auth == .keychain || isRemote {
            s = (try? secrets.secret(for: origin)) ?? nil
        } else {
            s = config.password.isEmpty ? nil : StoredSecret(value: config.password)
        }
        guard let s, !s.value.isEmpty else { return nil }
        return (s, CredentialKind.of(secret: s.value))
    }

    /// Re-read everything shown: the sign-in state, the certificate row, the address checks.
    public func refresh() {
        if !urlDirty { urlText = config.appURL }
        urlVerdict = ServerURL.evaluate(urlDirty ? urlText : config.appURL)
        if let c = storedCredential {
            switch mode {
            case .enteringCode, .pairing, .enteringKey, .enteringPassword: break
            default: mode = .signedIn(kind: c.kind, device: c.secret.device.isEmpty ? nil : c.secret.device,
                                       prefix: c.kind == .key ? c.secret.prefix : nil)
            }
        } else if case .signedIn = mode {
            mode = .signedOut
        }
        certificateRow = computeCertificateRow()
    }

    /// A credential was stored: leave the entry states and show what is stored.
    private func settle() {
        mode = .signedOut
        refresh()
    }

    func computeCertificateRow() -> CertificateRow {
        guard ServerURL.parse(config.appURL)?.isHTTPS == true else { return .hidden }
        switch trust.issue(for: origin) {
        case let .changed(c)?: return .changed(c)
        case let .untrusted(a)?: return .notTrustedYet(a)
        case nil: break
        }
        if let pin = trust.pin(for: origin) { return .pinned(pin) }
        return trust.link(for: origin) == .trustedByCA ? .trustedByCA : .notChecked
    }

    /// The Test (or a take, or the monitor) saw a certificate matter: show it in the row, and the window when asked.
    /// `openedBy: .automatic` (a take, the monitor) = the window may not take focus or be trusted at once (C1).
    public func certificateSeen(_ issue: CertificateIssue, openWindow: Bool = true,
                                openedBy: CertificateWindowPolicy.Opener = .user) {
        certificateRow = computeCertificateRow()
        if openWindow { showPrompt(CertificatePrompt.make(issue), openedBy) }
    }

    private func showPrompt(_ p: CertificatePrompt?, _ opener: CertificateWindowPolicy.Opener = .user) {
        // An owner's window stays the owner's: a take meeting the same matter does not demote it.
        if p != nil, !(opener == .automatic && certificatePrompt == p) { certificateOpener = opener }
        certificatePrompt = p
    }

    // MARK: address (77-10)

    /// Live check while typing: the amber / red line. Nothing is saved.
    public func urlEdited(_ raw: String) {
        urlText = raw
        urlDirty = ShellConf_trim(raw) != config.appURL
        let t = ShellConf_trim(raw)
        urlVerdict = t.isEmpty ? .allow : ServerURL.evaluate(t)
        urlError = nil
    }

    /// Commit the address (Return, leaving the field). A refused value (a real domain over plain http, not an address)
    /// is not saved and says why. Another ORIGIN keeps the old origin's Keychain item and a copy of its pin, picks the
    /// new origin's own pin and credential (never the old one's), and clears `Send anyway` for the old origin.
    @discardableResult
    public func commitURL(_ raw: String) -> Bool {
        let url = ShellConf_trim(raw)
        if let why = SettingsModel.checkAppURL(url) {
            urlError = why
            urlVerdict = ServerURL.evaluate(url)
            return false
        }
        urlError = nil
        urlVerdict = ServerURL.evaluate(url)
        urlDirty = false
        urlText = url
        let oldOrigin = origin
        guard let newOrigin = ServerURL.origin(of: url) else { return false }
        if newOrigin == oldOrigin {
            let ok = settings.updateServer { $0.appURL = url }
            refresh()
            return ok
        }
        if let old = trust.pin(for: oldOrigin) { try? secrets.setPin(old, for: oldOrigin) }
        let newPin = trust.pin(for: newOrigin) ?? ((try? secrets.pin(for: newOrigin)) ?? nil)
        let remote = ServerURL.isRemote(url)
        let ok = settings.updateServer {
            $0.appURL = url
            $0.tlsPin = newPin?.pin ?? ""
            $0.auth = remote ? .keychain : .conf
            if $0.allowPlainPassword != newOrigin { $0.allowPlainPassword = "" }
        }
        guard ok else { return false }
        trust.load(pin: newPin, for: newOrigin)
        mode = .signedOut
        pairError = nil
        unpairNote = nil
        refresh()
        log("settings: server is now \(newOrigin)")
        onChanged?()
        return true
    }

    /// The field lost focus / the window closed with a typed address: commit it (a refused one keeps its red line).
    @discardableResult
    public func commitPendingURL() -> Bool {
        guard urlDirty else { return true }
        return commitURL(urlText)
    }

    // MARK: sign-in (77-7)

    /// 1 → 2: `Pair with a Code…`.
    public func beginPairing() {
        pairError = nil
        credentialError = nil
        mode = .enteringCode
    }

    /// Back out of pairing, a key or a password field.
    public func cancelEntry() {
        pairError = nil
        credentialError = nil
        pendingCode = nil
        certificatePrompt = nil
        mode = .signedOut
        refresh()
    }

    public func useKeyInstead() { pairError = nil; credentialError = nil; mode = .enteringKey }
    public func usePasswordInstead() { pairError = nil; credentialError = nil; mode = .enteringPassword }
    /// `Pair with a code instead` / `Pair Instead` (from 6, 7 or the plain-http stop).
    public func pairInstead() { beginPairing() }

    /// The code field's text as typed → upper case, dash after the fourth character.
    public func codeEdited(_ raw: String) -> String { PairingCode.formatTyping(raw) }

    /// 2 → 3 → 4 (or 5, or the certificate window on the way). The key goes to the Keychain (this Mac's own server:
    /// dictate.conf) and never to the clipboard or the log.
    public func pair(code raw: String) async {
        guard let code = PairingCode.normalise(raw) else {
            pairError = PairingFailure.malformedCode.message
            return
        }
        pairError = nil
        mode = .pairing
        pendingCode = code
        let client = PairingClient(appURL: config.appURL, transport: transport)
        let name = PairingDevice.name(fromComputerName: computerName())
        switch await client.pair(code: code, deviceName: name, clientVersion: clientVersion) {
        case let .success(key):
            pendingCode = nil
            guard store(StoredSecret(value: key.key, device: name, keyID: key.keyID)) else { mode = .enteringCode; return }
            log("settings: paired as \"\(name)\" (key \(key.keyID))")
            settle()
            onChanged?()
        case let .failure(.certificate(issue)):
            // Nothing was sent: the code is not used up. Ask the owner, then try again with the same code.
            showPrompt(CertificatePrompt.make(issue))
            certificateRow = computeCertificateRow()
        case let .failure(f):
            pendingCode = nil
            pairError = f.message
            mode = .enteringCode
        }
    }

    /// 6: a key pasted by hand.
    @discardableResult
    public func saveKey(_ raw: String) -> Bool {
        let key = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard key.hasPrefix(CredentialKind.keyPrefix), key.count > 8, !key.contains(where: \.isWhitespace) else {
            credentialError = Self.keyShape
            return false
        }
        guard store(StoredSecret(value: key)) else { return false }
        credentialError = nil
        settle()
        onChanged?()
        return true
    }

    /// 7: the console password.
    @discardableResult
    public func savePassword(_ raw: String) -> Bool {
        guard !raw.isEmpty, !raw.contains(where: { $0.isNewline }), !raw.contains("\0") else {
            credentialError = "The password can't be empty or contain a line break"
            return false
        }
        // Review S2: what is stored is told apart by its shape (`wak_` = a key), so a "password" in a key's shape would
        // be sent where a password is blocked. A key goes through "Use a key".
        guard !raw.hasPrefix(CredentialKind.keyPrefix) else {
            credentialError = Self.passwordLooksLikeKey
            return false
        }
        guard store(StoredSecret(value: raw)) else { return false }
        credentialError = nil
        settle()
        onChanged?()
        return true
    }

    /// Remote → Keychain (and `AUTH=keychain`), this Mac's own server → dictate.conf. False says why in `credentialError`.
    private func store(_ s: StoredSecret) -> Bool {
        if isRemote {
            do { try secrets.setSecret(s, for: origin) } catch {
                credentialError = "Couldn't save to the Keychain: \(error.description)"
                return false
            }
            guard settings.updateServer({ $0.auth = .keychain }) else { credentialError = settings.fileError; return false }
        } else {
            guard settings.updateServer({ $0.auth = .conf; $0.password = s.value }) else {
                credentialError = settings.fileError
                return false
            }
        }
        unpairNote = nil
        return true
    }

    /// `Unpair` (or Remove for a pasted key / password): the key revokes itself on the server when it can be asked
    /// (`DELETE /v1/dictate/pair`), and the stored secret is deleted whatever the server said.
    public func unpair() async {
        guard let c = storedCredential else { return }
        var outcome: UnpairOutcome = .alreadyGone
        if c.kind == .key {
            outcome = await PairingClient(appURL: config.appURL, transport: transport).unpair(key: c.secret.value)
        }
        if isRemote {
            do { try secrets.deleteSecret(for: origin) } catch {
                credentialError = "Couldn't remove the key from the Keychain: \(error.description)"
                return
            }
        } else {
            settings.updateServer { $0.password = "" }
        }
        switch outcome {
        case .revoked: unpairNote = "Unpaired — the key was revoked on the server."
        case .alreadyGone: unpairNote = c.kind == .key ? "Unpaired — the server had already revoked the key." : "Signed out."
        case let .notReached(why):
            unpairNote = "Unpaired here, but the server couldn't be reached (\(why)) — revoke the key in the console too."
        }
        mode = .signedOut
        refresh()
        log("settings: unpaired")
        onChanged?()
    }

    /// 77-10: `Send Anyway` — the console password may go over plain http to this origin (remembered per origin).
    public func sendPasswordAnyway() {
        settings.updateServer { $0.allowPlainPassword = ServerURL.origin(of: $0.appURL) ?? "" }
        onChanged?()
    }

    /// `--render-p77` and the UI tests: show a sign-in state (and a certificate window) without the network. Nothing
    /// is stored; the next `refresh()` reads the real state again.
    public func preview(mode: SignInMode, pairError: String? = nil, credentialError: String? = nil,
                        prompt: CertificatePrompt? = nil, urlText: String? = nil) {
        self.mode = mode
        self.pairError = pairError
        self.credentialError = credentialError
        showPrompt(prompt)
        if let urlText { urlEdited(urlText) }
    }

    // MARK: certificate (77-9)

    /// `Trust This Server` / the second confirm's `Trust the New Certificate`: pin the key, keep a copy in the Keychain,
    /// save TLS_PIN, and — when a pairing was waiting for it — pair again with the same code.
    public func trustCertificate() async {
        guard let issue = certificatePrompt?.issue ?? currentIssue else { return }
        certificatePrompt = nil
        trust.approve(issue)
        let pin: TLSFingerprint? = trust.pin(for: issue.origin)
        try? secrets.setPin(pin, for: issue.origin)
        if issue.origin == origin { settings.updateServer { $0.tlsPin = pin?.pin ?? "" } }
        log("settings: pinned the certificate of \(issue.origin)")
        refresh()
        onChanged?()
        if let code = pendingCode, case .pairing = mode { await pair(code: code) }
    }

    /// `Cancel` / `Keep Blocked`: nothing changes; a pairing that was waiting is dropped.
    public func dismissCertificate() {
        certificatePrompt = nil
        if case .pairing = mode {
            pendingCode = nil
            pairError = "Pairing stopped — the server's certificate wasn't trusted."
            mode = .enteringCode
        }
    }

    /// `Review…` on the row.
    public func reviewCertificate() {
        if let i = currentIssue { showPrompt(CertificatePrompt.make(i)) }
    }

    private var currentIssue: CertificateIssue? { trust.issue(for: origin) }

    /// `Forget` on a pinned row: the next connection asks again.
    public func forgetCertificate() {
        trust.forget(origin: origin)
        try? secrets.setPin(nil, for: origin)
        settings.updateServer { $0.tlsPin = "" }
        refresh()
        onChanged?()
    }
}
