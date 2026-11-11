// Whisper Dictate (macOS) — Settings → Server → Test (design #77-8, plan §2.1): five ordered checks, one line each —
// reach → secure link → sign-in → server → features. Each line appears as it finishes; the first failure ends the run,
// gets the fix sentence, and the later checks stay `–` (skipped). The features line is informational, never a failure;
// a worker that is offline is an amber warning, not a failure. A 401 tells the monitor to stop polling. Nothing is
// sent that the take would not send: while the console password is blocked over plain http the request goes out
// WITHOUT the secret.
import DictateCore
import Foundation
import Observation

public struct TestLine: Equatable, Identifiable, Sendable {
    public enum Check: String, CaseIterable, Sendable { case reach, secureLink, signIn, server, features }
    public enum Status: Equatable, Sendable {
        /// Not reached yet / skipped after a failure (`–` grey).
        case pending
        case running
        case ok
        /// Amber: not a failure, the run goes on.
        case warn
        case failed
        /// ⓘ, the features line.
        case info
        case skipped
    }

    public var check: Check
    public var status: Status = .pending
    public var text = ""
    /// The fix sentence of the failing check (part of `text`'s second sentence; nil elsewhere).
    public var fix: String? = nil
    /// The certificate the secure-link check stopped on (the line offers `Review…`).
    public var certificate: CertificateIssue? = nil
    /// The sign-in check stopped because the console password would cross plain http (`Pair Instead` / `Send Anyway`).
    public var offersSendAnyway = false

    public init(check: Check, status: Status = .pending, text: String = "", fix: String? = nil,
                certificate: CertificateIssue? = nil, offersSendAnyway: Bool = false) {
        self.check = check
        self.status = status
        self.text = text
        self.fix = fix
        self.certificate = certificate
        self.offersSendAnyway = offersSendAnyway
    }

    public var id: Check { check }
    public var title: String {
        switch check {
        case .reach: return "Reach"
        case .secureLink: return "Secure link"
        case .signIn: return "Sign-in"
        case .server: return "Server"
        case .features: return "Features"
        }
    }
    /// ✓ ⚠ ✕ ⓘ – (never colour alone).
    public var glyph: String {
        switch status {
        case .ok: return "✓"
        case .warn: return "⚠"
        case .failed: return "✕"
        case .info: return "ⓘ"
        case .pending, .running, .skipped: return "–"
        }
    }
}

/// The plan's §2.1 table, verbatim, as functions of what the server answered.
public enum TestTexts {
    public static func reached(host: String, ms: Int) -> String { "Reached \(host) · \(ms) ms" }
    public static func cantReach(origin: String) -> String {
        "Can't reach \(origin) — is the app running and this Mac on the same network?"
    }
    public static let pinned = "Encrypted · pinned certificate"
    public static let trusted = "Encrypted · trusted certificate"
    public static let notEncrypted = "Not encrypted (http)"
    /// This Mac's own server: nothing to encrypt (a case the plan's table does not list).
    public static let thisMac = "This Mac · no encryption needed"
    public static let certificateChanged = "The certificate changed — not sending anything."
    public static let certificateNew = "This server's certificate isn't trusted yet — review it first."
    public static func signedInWithKey(_ name: String?) -> String {
        name.map { "Signed in with key \"\($0)\"" } ?? "Signed in with a key"
    }
    public static let signedInPassword = "Signed in with the console password"
    public static let openServer = "Open server (no sign-in needed)"
    public static let keyRefused = "The key was refused — it may have been revoked. Pair again."
    public static let passwordRefused = "The password was refused — check it in Sign-in."
    public static let noCredential = "This server needs a key or the console password — pair this Mac."
    /// 77-10 (approved image): the stop line and, under it, what to do.
    public static let passwordPlain = "This sends the console password unencrypted."
    public static let passwordPlainFix = "Pair with a key instead, or send it anyway. Remembered for this server."
    public static func rateLimited(_ after: Int?) -> String {
        "The server is refusing this Mac for now (too many wrong attempts)" + (after.map { " — try again in \($0) s." } ?? " — try again in a minute.")
    }
    public static func server(name: String, version: String, model: String?) -> String {
        let m = (model ?? "").isEmpty ? "" : " \(model!)"
        return "\(name)\(version.isEmpty ? "" : " \(version)") · worker\(m) ready"
    }
    public static let workerOffline = "Server answered, but its worker is offline."
    public static func httpStatus(_ code: Int) -> String { "The server answered HTTP \(code)." }
}

@MainActor @Observable public final class ServerTestRunner {
    public private(set) var lines: [TestLine] = ServerTestRunner.blank
    public private(set) var running = false
    /// When the last run finished (`Last test 14:02`).
    public private(set) var lastRun: Date? = nil
    /// The check that ended the last run, if one failed.
    public var failedCheck: TestLine.Check? { lines.first { $0.status == .failed }?.check }
    /// The report of the last run (the app lets the monitor adopt it).
    public private(set) var report: HealthReport? = nil

    @ObservationIgnored public var config: @MainActor () -> DictateConfig
    @ObservationIgnored private let transport: any HTTPTransport
    @ObservationIgnored private let secrets: any SecretStore
    @ObservationIgnored private let trust: TrustStore
    @ObservationIgnored private let clock: any TakeClock
    @ObservationIgnored private let now: @MainActor () -> Date
    /// A 401: stop the background polling (`ConnectionMonitor.noteSignInRefused`).
    @ObservationIgnored public var onSignInRefused: (@MainActor () -> Void)? = nil
    /// The finished run's report (`ConnectionMonitor.adopt`).
    @ObservationIgnored public var onReport: (@MainActor (HealthReport) -> Void)? = nil

    static var blank: [TestLine] { TestLine.Check.allCases.map { TestLine(check: $0) } }

    /// `--render-p77` and the UI tests: show finished lines without a run (nothing is sent).
    public func preview(lines: [TestLine], lastRun: Date?, running: Bool = false, report: HealthReport? = nil) {
        var all = Self.blank
        for l in lines { if let i = all.firstIndex(where: { $0.check == l.check }) { all[i] = l } }
        self.lines = all
        self.lastRun = lastRun
        self.running = running
        self.report = report
    }

    public init(config: @escaping @MainActor () -> DictateConfig, transport: any HTTPTransport = URLSessionTransport.shared,
                secrets: any SecretStore = KeychainStore.login, trust: TrustStore = .shared,
                clock: any TakeClock = SystemClock(), now: @escaping @MainActor () -> Date = { Date() }) {
        self.config = config
        self.transport = transport
        self.secrets = secrets
        self.trust = trust
        self.clock = clock
        self.now = now
    }

    private func set(_ check: TestLine.Check, _ status: TestLine.Status, _ text: String = "", fix: String? = nil,
                     certificate: CertificateIssue? = nil, sendAnyway: Bool = false) {
        guard let i = lines.firstIndex(where: { $0.check == check }) else { return }
        lines[i].status = status
        lines[i].text = text
        lines[i].fix = fix
        lines[i].certificate = certificate
        lines[i].offersSendAnyway = sendAnyway
    }

    private func stop(after check: TestLine.Check) {
        var skip = false
        for i in lines.indices {
            if skip, lines[i].status == .pending { lines[i].status = .skipped }
            if lines[i].check == check { skip = true }
        }
    }

    /// Run the five checks. A second call while one runs does nothing.
    public func run() async {
        guard !running else { return }
        running = true
        lines = Self.blank
        defer {
            running = false
            lastRun = now()
        }
        let cfg = config()
        let client = AppClient(config: cfg, transport: transport, secrets: secrets)
        let address = ServerURL.parse(cfg.appURL)
        let host = address?.displayHost ?? ServerURL.displayHost(of: cfg.appURL)
        let origin = address?.origin ?? cfg.appURL
        let blocked = ServerURL.passwordBlocked(appURL: cfg.appURL, credential: client.credential,
                                                allowPlainPassword: cfg.allowPlainPassword)

        set(.reach, .running)
        let rep = await (blocked ? client.withoutSecret() : client).health(clock: clock, forget: true)
        report = rep
        defer { if let r = report { onReport?(r) } }

        // 1. reach — any answer at all, even a refusal or a certificate stop (the handshake got there).
        if rep.reason == .unreachable {
            set(.reach, .failed, TestTexts.cantReach(origin: origin), fix: "is the app running and this Mac on the same network?")
            stop(after: .reach)
            return
        }
        set(.reach, .ok, TestTexts.reached(host: host, ms: rep.milliseconds))
        await Task.yield()

        // 2. secure link
        if rep.reason == .certificate, let issue = rep.certificate {
            switch issue {
            case .changed: set(.secureLink, .failed, TestTexts.certificateChanged, certificate: issue)
            case .untrusted: set(.secureLink, .failed, TestTexts.certificateNew, certificate: issue)
            }
            stop(after: .secureLink)
            return
        }
        if address?.isHTTPS == true {
            let link = trust.link(for: origin) ?? (trust.pin(for: origin) != nil ? .pinned : .trustedByCA)
            set(.secureLink, .ok, link == .pinned ? TestTexts.pinned : TestTexts.trusted)
        } else if address?.isLoopback == true {
            set(.secureLink, .ok, TestTexts.thisMac)
        } else {
            set(.secureLink, .warn, TestTexts.notEncrypted)
        }
        await Task.yield()

        // 3. sign-in
        let state = rep.state
        switch rep.reason {
        case .password:
            let text: String
            switch client.credential {
            case _ where blocked: text = TestTexts.passwordPlain
            case .key: text = TestTexts.keyRefused
            case .password: text = TestTexts.passwordRefused
            case .none: text = TestTexts.noCredential
            }
            set(.signIn, .failed, text, fix: blocked ? TestTexts.passwordPlainFix : nil, sendAnyway: blocked)
            onSignInRefused?()
            stop(after: .signIn)
            return
        case .http where rep.retryAfter != nil || rep.message.contains("429"):
            set(.signIn, .failed, TestTexts.rateLimited(rep.retryAfter))
            stop(after: .signIn)
            return
        default:
            let text: String
            switch state?.via {
            case .key?: text = TestTexts.signedInWithKey(state?.keyName)
            case .password?: text = TestTexts.signedInPassword
            case .open?, .loopback?: text = TestTexts.openServer
            default:
                switch client.credential {
                case .key: text = TestTexts.signedInWithKey(nil)
                case .password: text = TestTexts.signedInPassword
                case .none: text = rep.reason == .http ? "No sign-in sent" : TestTexts.openServer
                }
            }
            set(.signIn, .ok, text)
        }
        await Task.yield()

        // 4. server
        if rep.reason == .http {
            set(.server, .failed, TestTexts.httpStatus(Int(rep.message.filter(\.isNumber)) ?? 0))
            stop(after: .server)
            return
        }
        if let s = state, !s.workerOnline {
            set(.server, .warn, TestTexts.workerOffline)
        } else {
            set(.server, .ok, TestTexts.server(name: state?.appName ?? "Whisper ASR", version: state?.appVersion ?? "",
                                               model: rep.model))
        }
        await Task.yield()

        // 5. features (informational)
        set(.features, .info, await features(state, cfg: cfg, client: blocked ? client.withoutSecret() : client))
    }

    func features(_ s: ServerState?, cfg: DictateConfig, client: AppClient) async -> String {
        var parts: [String] = []
        if let s {
            parts.append(s.vocabularyOn ? "Vocabulary \(s.vocabularyTerms) term\(s.vocabularyTerms == 1 ? "" : "s")" : "Vocabulary off")
            parts.append(cfg.cleanup == .off ? "Clean-up off" : "Clean-up on")
            if let a = s.assistantEnabled { parts.append(a ? "Assistant on" : "Assistant off") }
            parts.append((s.previewEnabled ?? true) && cfg.preview ? "Live words on" : "Live words off")
        } else {
            // An older app: the reads it has.
            parts.append(cfg.cleanup == .off ? "Clean-up off" : "Clean-up on")
            if let a = await client.assistantEnabled() { parts.append(a ? "Assistant on" : "Assistant off") }
            parts.append(cfg.preview ? "Live words on" : "Live words off")
        }
        return parts.joined(separator: " · ")
    }
}
