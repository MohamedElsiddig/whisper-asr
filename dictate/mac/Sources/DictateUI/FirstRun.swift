// Whisper Dictate (macOS) — #77-11: the first-run Connect step ("Connect to Whisper ASR · Step 1 of 2"), shown before
// today's permissions window when there is no dictate.conf. Server field · Pairing code + Pair · "Use a key or password
// instead" · "Whisper ASR runs on this Mac" (a link: fills http://127.0.0.1:9000) · a status line · Later / Continue
// (enabled once Test passes). The work is ServerSettings' (address, pairing, Keychain, certificate) and
// ServerTestRunner's (the five checks); this model only sequences them and words the status line.
import DictateCore
import Foundation
import Observation

@MainActor @Observable public final class FirstRunConnect {
    public static let title = "Connect to Whisper ASR"
    public static let subtitle = "Step 1 of 2 · Where your dictation is transcribed. Change it later in Settings → Server."
    public static let serverTitle = "Server"
    public static let serverHint = "The Mac or PC that runs Whisper ASR, e.g. https://server.local:8443"
    public static let codeTitle = "Pairing code"
    public static let codeHint = "In the console: System → Storage & access → API keys → Pair Whisper Dictate."
    public static let secretTitle = "Key or password"
    public static let secretHint = "An API key (wak_…) from the console, or the console password for this Mac's own server."
    public static let thisMacLink = "Whisper ASR runs on this Mac"
    public static let keyLink = "Use a key or password instead"
    public static let codeLink = "Pair with a code instead"
    public static let thisMacURL = "http://127.0.0.1:9000"
    public static let step2 = "Step 2 of 2"

    public enum Tone: Equatable, Sendable { case neutral, busy, ok, warn, error }

    public var serverText = ""
    public var codeText = ""
    public var secretText = ""
    /// The key / password field is shown instead of the pairing code.
    public private(set) var usingSecret = false
    public private(set) var busy = false
    /// The last thing that went wrong outside the Test lines (a refused address, a code, a key).
    public private(set) var problem: String? = nil

    @ObservationIgnored public let server: ServerSettings
    @ObservationIgnored public let test: ServerTestRunner

    public init(server: ServerSettings, test: ServerTestRunner) {
        self.server = server
        self.test = test
        serverText = server.isRemote || server.settings.saved.exists ? server.appURL : ""
    }

    /// Test ran and nothing failed (the features line is only information).
    public var testPassed: Bool {
        test.lastRun != nil && !test.running && test.failedCheck == nil
            && test.lines.first { $0.check == .signIn }?.status == .ok
    }

    public var continueEnabled: Bool { testPassed && !busy }

    /// `✓ Paired as Studio Mac` in the pairing row once paired.
    public var pairedLabel: String? {
        if case let .signedIn(.key, device?, _) = server.mode { return "Paired as \(device)" }
        return nil
    }

    /// The status line, bottom left.
    public var status: (text: String, tone: Tone) {
        if server.mode == .pairing {
            return (server.certificatePrompt != nil ? "Pairing… checking the certificate" : "Pairing…", .busy)
        }
        if busy || test.running { return ("Testing the connection…", .busy) }
        if let problem { return (problem, .error) }
        if testPassed {
            let host = ServerURL.displayHost(of: server.appURL)
            let ms = test.report?.milliseconds ?? 0
            let link = ServerURL.parse(server.appURL)?.isHTTPS == true ? "encrypted"
                : (server.isRemote ? "not encrypted" : "this Mac")
            return ("Connected · \(host) · \(link) · \(ms) ms", .ok)
        }
        if let failed = test.lines.first(where: { $0.status == .failed }) { return (failed.text, .error) }
        if let note = server.urlNote, !note.refused { return (note.text, .warn) }
        return ("Not connected yet", .neutral)
    }

    /// Save the typed address (Return / leaving the field / before pairing). An empty field keeps the default.
    @discardableResult
    public func commitServer() -> Bool {
        let t = serverText.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !t.isEmpty else {
            problem = "Type the address of the Mac or PC that runs Whisper ASR."
            return false
        }
        if t == server.appURL, server.settings.saved.exists {
            problem = nil
            return true
        }
        guard server.commitURL(t) else {
            problem = server.urlError ?? server.settings.fileError
            return false
        }
        problem = nil
        return true
    }

    /// The live amber / red check while typing.
    public func serverEdited(_ raw: String) {
        serverText = raw
        problem = nil
        server.urlEdited(raw)
    }

    /// The code field's text as typed → `KXPT-7M3Q`.
    public func codeEdited(_ raw: String) { codeText = server.codeEdited(raw) }

    /// "Whisper ASR runs on this Mac": http://127.0.0.1:9000, then Test (no pairing for this Mac's own server).
    public func useThisMac() async {
        serverText = Self.thisMacURL
        guard commitServer() else { return }
        await runTest()
    }

    public func toggleSecret() {
        usingSecret.toggle()
        problem = nil
        secretText = ""
    }

    /// Pair: the address first, then the code (the certificate window may open on the way), then Test.
    public func pair() async {
        guard commitServer() else { return }
        busy = true
        server.beginPairing()
        await server.pair(code: codeText)
        busy = false
        if case .signedIn = server.mode {
            problem = nil
            await runTest()
        } else if server.certificatePrompt == nil {
            problem = server.pairError
        }
    }

    /// The certificate window was answered while a pairing waited: the pairing goes on inside ServerSettings; Test
    /// follows once it is signed in.
    public func certificateAnswered() async {
        if case .signedIn = server.mode { await runTest() } else { problem = server.pairError }
    }

    /// A key (wak_…) or the console password, then Test.
    public func saveSecret() async {
        guard commitServer() else { return }
        let s = secretText
        let ok = s.hasPrefix(CredentialKind.keyPrefix) ? server.saveKey(s) : server.savePassword(s)
        guard ok else {
            problem = server.credentialError
            return
        }
        secretText = ""
        problem = nil
        await runTest()
    }

    public func runTest() async {
        busy = false
        await test.run()
        if let line = test.lines.first(where: { $0.status == .failed }), let issue = line.certificate {
            server.certificateSeen(issue)
        }
    }
}
