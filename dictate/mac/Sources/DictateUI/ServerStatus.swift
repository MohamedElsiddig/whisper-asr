// Whisper Dictate (macOS) — the words for a server that is not this Mac (P8.1 item 6, design #77-12 / 77-8 / 77-10):
// the menu's status block, the connection chip, the pill's error titles and the Server page's one-line states. Pure
// (no AppKit/SwiftUI): the views only draw these. Everything that depends on WHICH server and WHAT signs in lives here.
import DictateCore
import Foundation

/// The server a menu / header / pill is talking about.
public struct ServerContext: Equatable, Sendable {
    public var appURL: String
    /// What the secret is (a `wak_` key, the console password, none): the sign-in refused text differs.
    public var credential: CredentialKind

    public init(appURL: String = DictateConfig.defaultAppURL, credential: CredentialKind = .password) {
        self.appURL = appURL
        self.credential = credential
    }

    /// `gpu-laptop.local` (no port).
    public var host: String { ServerURL.displayHost(of: appURL) }
    /// Not this Mac's own server: the remote wording applies.
    public var isRemote: Bool { ServerURL.isRemote(appURL) }
    public var isHTTPS: Bool { ServerURL.parse(appURL)?.isHTTPS ?? false }
    public var origin: String { ServerURL.origin(of: appURL) ?? appURL }
    /// A pair-again fix applies (a key, or any remote server): "Pair Again…" instead of "check the password".
    public var refusedNeedsPairing: Bool { credential == .key || isRemote }
}

/// The menu's red/amber block for the states of a remote server (77-12).
public struct MenuAlert: Equatable, Sendable {
    public enum Kind: String, Sendable { case remoteOffline, signInRefused, certificateChanged, approveCertificate, passwordBlocked }
    public enum Tone: Sendable { case error, warn }
    public enum Action: String, Sendable {
        /// `Try Again` — ask the server now.
        case tryAgain
        /// `Pair Again…` / `Open Settings…` — Settings → Server.
        case openServerSettings
        /// `Review Certificate…` — the certificate window (77-9).
        case reviewCertificate
    }

    public var kind: Kind
    public var title: String
    public var detail: String
    public var actionTitle: String
    public var action: Action
    public var tone: Tone
    /// Only a changed certificate stops the keys: `Start Dictation` is disabled (nothing may be sent).
    public var disablesStart: Bool

    /// The alert for a connection state, or nil (connected, checking, today's local offline block, a plain http error).
    public static func make(_ c: ConnectionState, server s: ServerContext) -> MenuAlert? {
        switch c {
        case .unreachable where s.isRemote:
            return MenuAlert(kind: .remoteOffline, title: "Can't reach \(s.host)",
                             detail: "Is it awake and on this network? Your takes are kept.", actionTitle: "Try Again",
                             action: .tryAgain, tone: .error, disablesStart: true)
        case .signInRefused:
            let key = s.refusedNeedsPairing
            return MenuAlert(kind: .signInRefused, title: key ? "Sign-in refused — pair again" : "Wrong password",
                             detail: key ? "The key for \(s.host) was revoked or is wrong." : "The password was refused.",
                             actionTitle: key ? "Pair Again…" : "Open Settings…", action: .openServerSettings, tone: .warn,
                             disablesStart: false)
        case .certificateChanged:
            return MenuAlert(kind: .certificateChanged, title: "Server certificate changed",
                             detail: "Nothing is sent until you review it.", actionTitle: "Review Certificate…",
                             action: .reviewCertificate, tone: .error, disablesStart: true)
        case .approveCertificate:
            return MenuAlert(kind: .approveCertificate, title: "Approve the server's certificate",
                             detail: "First connection to \(s.host).", actionTitle: "Review Certificate…",
                             action: .reviewCertificate, tone: .warn, disablesStart: false)
        case .passwordBlocked:
            return MenuAlert(kind: .passwordBlocked, title: "Password not sent",
                             detail: "The link to \(s.host) isn't encrypted.", actionTitle: "Open Settings…",
                             action: .openServerSettings, tone: .warn, disablesStart: false)
        default:
            return nil
        }
    }
}

public enum ServerStatusText {
    /// The menu's status line under the header while connected to a server that is not this Mac:
    /// `🔒 gpu-laptop.local · 42 ms` (https) or `gpu-laptop.local · 42 ms` (plain http).
    public static func menuLine(_ c: ConnectionState, server s: ServerContext) -> String? {
        guard s.isRemote, case let .connected(_, ms) = c else { return nil }
        return (s.isHTTPS ? "🔒 " : "") + "\(s.host) · \(ms) ms"
    }

    /// The menu item that opens the console: `Open Whisper ASR on gpu-laptop.local` for a remote server.
    public static func openConsoleTitle(_ s: ServerContext) -> String {
        s.isRemote ? "Open Whisper ASR on \(s.host)" : "Open Whisper ASR"
    }

    /// Settings' status chip text while connected: `Connected · gpu-laptop.local · 42 ms` (remote) or today's
    /// `Connected · large-v3-turbo · 96 ms`.
    public static func connectedChip(model: String, milliseconds ms: Int, server s: ServerContext) -> String {
        s.isRemote ? "Connected · \(s.host) · \(ms) ms" : "Connected · \(model) · \(ms) ms"
    }

    /// The chip for a state that is not "connected"/"checking" (nil = use today's text).
    public static func chip(_ c: ConnectionState, server s: ServerContext) -> (text: String, tone: ServerTone)? {
        switch c {
        case .signInRefused:
            return s.refusedNeedsPairing ? ("Sign-in refused", .error) : nil
        case .certificateChanged: return ("Certificate changed", .error)
        case .approveCertificate: return ("Approve the certificate", .warn)
        case .passwordBlocked: return ("Password not sent", .warn)
        default: return nil
        }
    }

    public enum ServerTone: Sendable { case ok, warn, error }

    /// The pill for a take that failed against a server that is not this Mac (77-12). The generic `PillContent` cases
    /// call this for the three states and the remote-offline and refused variants.
    /// `notRecorded`: the take was refused before the microphone started (`TakeCoordinator.startGate`, review W2).
    public static func pill(_ e: DictateError, server s: ServerContext,
                            notRecorded: Bool = false) -> (title: String, subtitle: String, kind: PillKind)? {
        switch e {
        case .certificateChanged where notRecorded:
            return ("Certificate changed", "nothing recorded · review it", .error(.reviewCertificate))
        case .plainPasswordBlocked where notRecorded:
            return ("Password not sent", "nothing recorded · not encrypted", .error(.openServerSettings))
        case .unreachable where s.isRemote:
            return ("Can't reach \(s.host)", "audio kept — Retry when it's back", .error(.retry))
        case .wrongPassword where s.refusedNeedsPairing:
            return ("Sign-in refused", "pair again in Settings → Server", .error(.openServerSettings))
        case .certificateChanged:
            return ("Certificate changed", "nothing was sent · audio kept", .error(.reviewCertificate))
        case .untrustedCertificate:
            return ("Approve the server", "first connection — check its certificate", .neutral(.reviewCertificate))
        case .plainPasswordBlocked:
            return ("Password not sent", "the link isn't encrypted · audio kept", .error(.openServerSettings))
        default:
            return nil
        }
    }

    /// Review W2: before a take records — a changed certificate or a blocked password means nothing may be recorded
    /// (the take ends at once, "nothing recorded"); anything else (approve the certificate, offline, refused) records as
    /// usual and keeps the audio.
    public static func recordGate(_ c: ConnectionState, appURL: String) -> DictateError? {
        switch c {
        case let .certificateChanged(ch): return .certificateChanged(origin: ch.origin, pinned: ch.pinned, now: ch.now)
        case .passwordBlocked: return .plainPasswordBlocked(origin: ServerURL.origin(of: appURL) ?? appURL)
        default: return nil
        }
    }

    public enum PillKind: Equatable, Sendable {
        case error(PillAction)
        /// A neutral title (not red): the server is new, not broken.
        case neutral(PillAction)
    }
}
