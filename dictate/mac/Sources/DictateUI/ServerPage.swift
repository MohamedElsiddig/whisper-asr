// Whisper Dictate (macOS) — the words and choices the Server page, the first-run Connect step, Clean up's read-only
// group, the login item and "Move to Applications" draw (P8.1 item 6, design #77-6/7/9/10/11/13, plan §2.6). Pure: the
// views in WhisperDictate only lay these out, so every sentence and every decision here is unit-tested.
import DictateCore
import DictateDevices
import Foundation

// MARK: 77-6 / 77-10 the Server URL row

public enum ServerPageText {
    public static let urlTitle = "Server URL"
    public static let urlHint = "The Whisper ASR app this Mac sends to."
    public static let signInTitle = "Sign-in"
    public static let certificateTitle = "Certificate"
    public static let testTitle = "Test"
    public static let notTested = "Not tested yet — Test checks the address, the link, the sign-in and the server."
    public static let testing = "Testing…"

    /// The line under the address: amber (allowed, not encrypted) or red (refused, not saved); nil = nothing. With the
    /// console password the amber line names the password (77-10's third image), otherwise the key.
    public static func urlNote(verdict: ServerURL.Verdict, error: String?, credential: CredentialKind) -> (text: String, refused: Bool)? {
        if let error { return (error, true) }
        switch verdict {
        case .allow: return nil
        case let .refuse(t): return (t, true)
        case let .warn(t):
            return (credential == .password ? t.replacingOccurrences(of: "and the key.", with: "and the password.") : t, false)
        }
    }

    /// `Last test 14:02` / `Testing…` beside the Test button (nil = never run).
    public static func lastTest(running: Bool, lastRun: Date?, calendar: Calendar = .current) -> String? {
        if running { return testing }
        guard let lastRun else { return nil }
        let c = calendar.dateComponents([.hour, .minute], from: lastRun)
        return String(format: "Last test %02d:%02d", c.hour ?? 0, c.minute ?? 0)
    }

    /// What VoiceOver reads for one Test line as it appears (the glyph in words, then the line).
    public static func spoken(_ line: TestLine) -> String {
        let word: String
        switch line.status {
        case .ok: word = "Passed"
        case .warn: word = "Warning"
        case .failed: word = line.offersSendAnyway ? "Stopped" : "Failed"
        case .info: word = "Note"
        case .running: word = "Checking"
        case .pending, .skipped: word = "Skipped"
        }
        let body = line.text.isEmpty ? line.title : line.text
        let sep = body.hasSuffix(".") || body.hasSuffix("?") ? " " : ". "
        return "\(word): \(body)" + (line.fix.map { $0 == body || body.contains($0) ? "" : sep + $0 } ?? "")
    }

    /// A line is drawn once it has finished (each one appears as it finishes, 77-8); a skipped one shows `– <check>`.
    public static func visible(_ lines: [TestLine]) -> [TestLine] {
        lines.filter { $0.status != .pending && $0.status != .running }
    }
}

// MARK: 77-7 the Sign-in row

/// The Sign-in row for one `ServerSettings` state: hint (left), control (right), an error / note line and the link.
public struct SignInRow: Equatable, Sendable {
    public enum Control: Equatable, Sendable {
        /// 1: `Pair with a Code…` (the one primary button).
        case pairButton
        /// 2 / 5: the 120 pt code field + `Cancel` + `Pair` (default).
        case codeField
        /// 3: spinner + words + `Cancel`.
        case pairing(String)
        /// 4: `Studio Mac  wak_k3x9…  Unpair` (a pasted key: no device, `Remove`; the password: `Sign Out`).
        case signedIn(device: String?, prefix: String?, button: String)
        /// 6 / 7: a secure field (Return saves).
        case secureKey
        case securePassword
    }

    public enum Link: Equatable, Sendable {
        case useKeyOrPassword
        case pairWithCode
        case usePassword
        case useKey

        public var title: String {
            switch self {
            case .useKeyOrPassword: return "Use a key or password instead"
            case .pairWithCode: return "Pair with a code instead"
            case .usePassword: return "Use the console password instead"
            case .useKey: return "Use a key instead"
            }
        }
    }

    public var hint: String
    public var control: Control
    /// The red line (a code that didn't work, a key that doesn't look like one, a Keychain failure).
    public var error: String?
    /// A neutral line (what Unpair came to).
    public var note: String?
    public var links: [Link]

    public static let notSignedIn = "Not signed in. Get a code in the console: System → Storage & access → API keys → "
        + "Pair Whisper Dictate."
    public static let codeHint = "Code from the console · works once, for 10 minutes."
    public static let keyHint = "API key from the console (Transcription API). Kept in your login Keychain."
    public static let keyHintLocal = "API key from the console (Transcription API). Stored 0600 in ~/.config/whisper-asr/dictate.conf."
    public static let passwordHint = "Console password — for this Mac's own server or older setups. It opens the whole console."
    public static let codePlaceholder = "XXXX-XXXX"

    public static func make(mode: ServerSettings.SignInMode, pairError: String?, credentialError: String?, unpairNote: String?,
                            isRemote: Bool, host: String, checkingCertificate: Bool) -> SignInRow {
        let kept = isRemote ? "kept in your login Keychain." : "stored 0600 in ~/.config/whisper-asr/dictate.conf."
        // This Mac's own server usually signs in with the password; another machine with a key (owner answer 1).
        let other: [Link] = isRemote ? [.pairWithCode, .usePassword] : [.pairWithCode, .useKey]
        switch mode {
        case .signedOut:
            return SignInRow(hint: notSignedIn, control: .pairButton, error: credentialError, note: unpairNote,
                             links: [.useKeyOrPassword])
        case .enteringCode:
            return SignInRow(hint: codeHint, control: .codeField, error: pairError ?? credentialError, note: nil, links: [])
        case .pairing:
            return SignInRow(hint: "Pairing with \(host)…",
                             control: .pairing(checkingCertificate ? "Checking the certificate" : "Pairing…"),
                             error: nil, note: nil, links: [])
        case let .signedIn(kind, device, prefix):
            switch kind {
            case .key where device != nil:
                return SignInRow(hint: "Paired · key \(kept)", control: .signedIn(device: device, prefix: prefix, button: "Unpair"),
                                 error: credentialError, note: nil, links: [])
            case .key:
                return SignInRow(hint: "Key · \(kept)", control: .signedIn(device: nil, prefix: prefix, button: "Remove"),
                                 error: credentialError, note: nil, links: [])
            case .password, .none:
                return SignInRow(hint: "Console password · \(kept)", control: .signedIn(device: nil, prefix: nil, button: "Sign Out"),
                                 error: credentialError, note: nil, links: [])
            }
        case .enteringKey:
            return SignInRow(hint: isRemote ? keyHint : keyHintLocal, control: .secureKey, error: credentialError, note: nil,
                             links: isRemote ? other : [.pairWithCode, .usePassword])
        case .enteringPassword:
            return SignInRow(hint: passwordHint, control: .securePassword, error: credentialError, note: nil,
                             links: isRemote ? [.pairWithCode, .useKey] : other)
        }
    }
}

extension ServerSettings {
    /// The Sign-in row as drawn now.
    public var signInRow: SignInRow {
        SignInRow.make(mode: mode, pairError: pairError, credentialError: credentialError, unpairNote: unpairNote,
                       isRemote: isRemote, host: ServerURL.displayHost(of: appURL), checkingCertificate: certificatePrompt != nil)
    }

    /// "Use a key or password instead": this Mac's own server asks for the password, another machine for a key.
    public func useKeyOrPassword() {
        if isRemote { useKeyInstead() } else { usePasswordInstead() }
    }

    public func follow(_ link: SignInRow.Link) {
        switch link {
        case .useKeyOrPassword: useKeyOrPassword()
        case .pairWithCode: pairInstead()
        case .usePassword: usePasswordInstead()
        case .useKey: useKeyInstead()
        }
    }

    /// The amber / red line under the address, worded for what signs in.
    public var urlNote: (text: String, refused: Bool)? {
        ServerPageText.urlNote(verdict: urlVerdict, error: urlError, credential: context.credential)
    }
}

// MARK: 77-9 the Certificate row

extension CertificateRow {
    /// The row's hint (left, under `Certificate`).
    public var hint: String {
        switch self {
        case .hidden: return ""
        case .notChecked: return "Checked on the first connection."
        case .trustedByCA: return "Issued by a trusted authority."
        case .pinned: return "Checked on every request. If it changes, nothing is sent."
        case .notTrustedYet: return "First connection — self-signed."
        case .changed: return "Changed — nothing is sent until you review it."
        }
    }

    /// The words beside the button (right): `Pinned AB12 CD34 EF56 7890`, `was AB12 CD34 · now 9F3E 61C0`, …
    public var detail: String {
        switch self {
        case .hidden: return ""
        case .notChecked: return "Not checked yet"
        case .trustedByCA: return "Trusted"
        case let .pinned(f): return "Pinned \(f.row)"
        case .notTrustedYet: return "Not trusted yet"
        case let .changed(c): return "was \(Self.two(c.pinned)) · now \(Self.two(c.now))"
        }
    }

    /// The first two 4-character groups (`AB12 CD34`).
    static func two(_ f: TLSFingerprint) -> String { f.short.split(separator: " ").prefix(2).joined(separator: " ") }

    /// `Review…` is the primary button on a first connection (77-9 states image).
    public var buttonProminent: Bool { if case .notTrustedYet = self { return true }; return false }

    /// Spoken (the fingerprint as separate groups is fine for VoiceOver; the state words come first).
    public var spoken: String {
        switch self {
        case .hidden: return ""
        case let .changed(c): return "Certificate changed. Was \(c.pinned.row), now \(c.now.row). Nothing is sent until you review it."
        default: return "Certificate: \(detail). \(hint)"
        }
    }
}

// MARK: 77-13 Clean up read-only with a key

@MainActor public enum CleanupReadOnly {
    public static let badge = "Set in the console"
    public static let footer = "Read-only: this Mac signs in with a key. Change them in the console."
    public static let openConsole = "Open console ↗"

    /// `sample-7b-instruct · LM Studio` (plain secondary text, no pop-up).
    public static func textModel(_ status: TextModelStatus?) -> String {
        switch status {
        case let .ready(model, source)?: return source.isEmpty ? model : "\(model) · \(source)"
        case .noModel?: return "No text model"
        case .cloud?: return "Cloud (not used for dictation)"
        case .unknown?, nil: return "—"
        }
    }

    public static func gpu(_ p: GpuPolicy?) -> String { p.map(SettingsModel.gpuTitle) ?? "—" }

    /// `Smart — frees Whisper only when the text model doesn't fit.`
    public static func gpuHint(_ p: GpuPolicy?) -> String {
        guard p != nil else { return "Can't read it from Whisper ASR right now." }
        let h = SettingsModel.gpuHint(p)
        return h.lead + h.rest
    }
}

// MARK: plan §2.6 Launch at login

/// Who starts Whisper Dictate at login: the console helper's LaunchAgent (today's install) or the system's Login Items
/// (`SMAppService.mainApp`, a standalone install). Never both.
public enum LoginItemPlan {
    public static let helperAgentName = "local.whisper-asr.dictate.plist"
    public static func helperAgentPath(home: String = NSHomeDirectory()) -> String {
        (home as NSString).appendingPathComponent("Library/LaunchAgents/\(helperAgentName)")
    }

    public enum Method: Equatable, Sendable {
        /// The helper's plist exists: LAUNCH_AT_LOGIN in dictate.conf is the switch (its agent obeys it); nothing else.
        case helperAgent
        /// No helper: `SMAppService.mainApp` register / unregister.
        case appService
    }

    /// `SMAppService.Status`, mirrored so the decision is testable without ServiceManagement.
    public enum Status: Equatable, Sendable { case notRegistered, enabled, requiresApproval, notFound }

    public enum Step: Equatable, Sendable { case none, register, unregister }

    public static func method(helperPlistExists: Bool) -> Method { helperPlistExists ? .helperAgent : .appService }

    public static func step(want: Bool, method: Method, status: Status) -> Step {
        guard method == .appService else { return .none }
        switch (want, status) {
        case (true, .notRegistered), (true, .notFound): return .register
        case (false, .enabled), (false, .requiresApproval): return .unregister
        default: return .none
        }
    }

    /// The Startup row's hint.
    public static let hint = "Starts with your Mac, in the menu bar (System Settings → Login Items)."
    public static let approvalHint = "Allow Whisper Dictate in System Settings → General → Login Items to finish."
}

/// The login item service (the app passes `SMAppService.mainApp`; tests a fake). Nothing here touches the system.
@MainActor public protocol LoginItemService: AnyObject {
    var status: LoginItemPlan.Status { get }
    func register() throws
    func unregister() throws
}

@MainActor public final class LoginItemController {
    private let service: any LoginItemService
    private let helperPlistExists: @MainActor () -> Bool
    private let log: @MainActor (String) -> Void

    public init(service: any LoginItemService, helperPlistExists: @escaping @MainActor () -> Bool,
                log: @escaping @MainActor (String) -> Void = { _ in }) {
        self.service = service
        self.helperPlistExists = helperPlistExists
        self.log = log
    }

    public var method: LoginItemPlan.Method { LoginItemPlan.method(helperPlistExists: helperPlistExists()) }
    public var needsApproval: Bool { method == .appService && service.status == .requiresApproval }

    /// Make the login item follow LAUNCH_AT_LOGIN. Returns what it did.
    @discardableResult
    public func apply(want: Bool) -> LoginItemPlan.Step {
        let m = method
        let step = LoginItemPlan.step(want: want, method: m, status: m == .appService ? service.status : .notFound)
        do {
            switch step {
            case .none: break
            case .register:
                try service.register()
                log("login item: registered (Login Items)")
            case .unregister:
                try service.unregister()
                log("login item: unregistered (Login Items)")
            }
        } catch {
            log("login item: \(step == .register ? "register" : "unregister") failed: \(error)")
        }
        return step
    }
}

// MARK: 77-11 "Move to Applications"

public enum MoveToApplications {
    public static let appName = "Whisper Dictate.app"
    public static let suppressKey = "MoveToApplicationsDeclined"
    public static let title = "Move Whisper Dictate to Applications?"
    public static let message = "It's running from your Downloads folder. In Applications it keeps its permissions and "
        + "can start at login."
    public static let move = "Move to Applications"
    public static let notNow = "Not Now"
    public static let manual = "Drag Whisper Dictate into the Applications folder, then open it from there."

    /// Offer the move when the bundle runs from Downloads, a disk image or a translocated (quarantined) copy — never
    /// from an Applications folder (the helper installs into ~/Applications), never for a bare binary, and never once
    /// the owner said Not Now with "Don't ask again".
    public static func shouldOffer(bundlePath: String, home: String, isAppBundle: Bool, isTranslocated: Bool,
                                   suppressed: Bool) -> Bool {
        guard isAppBundle, !suppressed else { return false }
        let p = (bundlePath as NSString).standardizingPath
        let homeApps = (home as NSString).appendingPathComponent("Applications") + "/"
        if p.hasPrefix("/Applications/") || p.hasPrefix(homeApps) { return false }
        if isTranslocated || p.contains("/AppTranslocation/") { return true }
        let downloads = (home as NSString).appendingPathComponent("Downloads") + "/"
        return p.hasPrefix(downloads) || p.hasPrefix("/Volumes/")
    }

    /// Where the copy goes: /Applications when it can be written, else ~/Applications.
    public static func destination(home: String, systemWritable: Bool) -> String {
        systemWritable ? "/Applications/\(appName)" : (home as NSString).appendingPathComponent("Applications/\(appName)")
    }
}

// MARK: dictate.json "remote" (console 77-3)

/// `RemoteReport` (DictateDevices: it rides in permissions.json) from the connection state.
extension RemoteReport {
    /// nil when APP_URL is this Mac (nothing to report).
    public static func make(appURL: String, connection: ConnectionState, credential: CredentialKind,
                            server: ServerState?) -> RemoteReport? {
        guard ServerURL.isRemote(appURL) else { return nil }
        let reachable: Bool?
        switch connection {
        case .unknown, .checking: reachable = nil
        case .unreachable: reachable = false
        default: reachable = true
        }
        var auth: String?
        if connection.isConnected, let s = server {
            switch s.via {
            case .key: auth = "key"
            case .password: auth = "password"
            case .open, .loopback: auth = "open"
            default: auth = nil
            }
        }
        if auth == nil {
            switch credential {
            case .key: auth = "key"
            case .password: auth = "password"
            case .none: auth = connection.isConnected ? "open" : nil
            }
        }
        return RemoteReport(reachable: reachable, auth: auth)
    }
}
