// P8.1 item 6, stage S5b (the Mac app's views and wiring for #77-6…13): what the views draw and decide — the page
// order, the Sign-in row in all seven states, the Certificate row, the address line, Test's header and spoken lines,
// Clean up read-only, the first-run Connect step, the login-item choice, Move to Applications, the dictate.json
// `remote` report, the menu / pill words and that the new pill strings fit 300 pt. No network beyond the in-process
// FakeApp on 127.0.0.1; secrets in a MemorySecretStore; no SMAppService (a fake service).
import AppKit
import DictateCore
import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

private let laptop = "https://gpu-laptop.local:8443"
private let laptopHTTP = "http://gpu-laptop.local:9000"

private func conf(_ text: String) -> (path: String, cleanup: () -> Void) {
    let dir = NSTemporaryDirectory() + "dictate-s5b-\(UUID().uuidString)"
    try! FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
    let path = dir + "/dictate.conf"
    FileManager.default.createFile(atPath: path, contents: Data(text.utf8), attributes: [.posixPermissions: 0o600])
    return (path, { try? FileManager.default.removeItem(atPath: dir) })
}

private struct Refuse: HTTPTransport {
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse { throw TransportError("no network in this test") }
}

@MainActor private func server(_ url: String, secret: StoredSecret? = nil, pin: TLSFingerprint? = nil)
    -> (ServerSettings, SettingsModel, MemorySecretStore, () -> Void) {
    let (path, cleanup) = conf("APP_URL=\(url)\n")
    let settings = SettingsModel(path: path)
    let origin = ServerURL.origin(of: url)!
    let secrets = MemorySecretStore(secrets: secret.map { [origin: $0] } ?? [:])
    let trust = TrustStore(pins: pin.map { [origin: $0] } ?? [:])
    let s = ServerSettings(settings: settings, secrets: secrets, trust: trust, transport: Refuse(),
                           computerName: { "Studio Mac" }, clientVersion: "0.2.0")
    return (s, settings, secrets, cleanup)
}

private func fp(_ byte: UInt8) -> TLSFingerprint { TLSFingerprint(sha256: Data(repeating: byte, count: 32))! }

@Suite(.serialized) @MainActor struct ServerPageViewsTests {
    // MARK: 77-6

    @Test func theServerPageComesRightAfterGeneralAndTheHeaderChipOpensIt() {
        #expect(Array(SettingsPage.allCases.prefix(2)) == [.general, .server] && SettingsPage.server.title == "Server")
        var i = StatusHeader.Input()
        i.appURL = laptop
        i.credential = .key
        for c: ConnectionState in [.connected(model: "m", milliseconds: 42), .unreachable, .signInRefused, .checking, .http("HTTP 500")] {
            i.connection = c
            #expect(StatusHeader.make(i).rows[0][0].page == .server, "\(c): the connection chip opens Settings → Server")
        }
        i.connection = .connected(model: "large-v3-turbo", milliseconds: 42)
        #expect(StatusHeader.make(i).rows[0][0].text == "Connected · gpu-laptop.local · 42 ms")
        i.connection = .unreachable
        #expect(StatusHeader.make(i).rows[0][0].text == "Can't reach gpu-laptop.local")
    }

    @Test func theFixesThatUsedToSayGeneralNowSayServer() {
        let w = PillContent.make(PillInput(phase: .failed(.wrongPassword(configPath: ""))))
        #expect(w.subtitle == "Check Settings → Server" && w.action == .openSettings(.server))
        let sync = GpuPolicySync()
        let id = sync.beginWrite()
        #expect(sync.finishWrite(id, .wrongPassword) == .failed("Couldn't change it — wrong password (Settings → Server).", reread: true))
    }

    // MARK: 77-7 the seven sign-in states

    @Test func signInRowDrawsEveryState() {
        func row(_ m: ServerSettings.SignInMode, remote: Bool = true, error: String? = nil, checking: Bool = false) -> SignInRow {
            SignInRow.make(mode: m, pairError: error, credentialError: nil, unpairNote: nil, isRemote: remote,
                           host: "gpu-laptop.local", checkingCertificate: checking)
        }
        let r1 = row(.signedOut)
        #expect(r1.control == .pairButton && r1.links == [.useKeyOrPassword] && r1.links[0].title == "Use a key or password instead")
        #expect(r1.hint == "Not signed in. Get a code in the console: System → Storage & access → API keys → Pair Whisper Dictate.")
        let r2 = row(.enteringCode)
        #expect(r2.control == .codeField && r2.hint == "Code from the console · works once, for 10 minutes." && r2.error == nil)
        #expect(row(.pairing).control == .pairing("Pairing…") && row(.pairing).hint == "Pairing with gpu-laptop.local…")
        #expect(row(.pairing, checking: true).control == .pairing("Checking the certificate"))
        let r4 = row(.signedIn(kind: .key, device: "Studio Mac", prefix: "wak_k3x9…"))
        #expect(r4.control == .signedIn(device: "Studio Mac", prefix: "wak_k3x9…", button: "Unpair"))
        #expect(r4.hint == "Paired · key kept in your login Keychain.")
        let r5 = row(.enteringCode, error: PairingFailure.badCode.message)
        #expect(r5.error == "That code didn't work — it may have expired, or the server restarted since it was made. Make a new code in the console.")
        let r6 = row(.enteringKey)
        #expect(r6.control == .secureKey && r6.links.first == .pairWithCode && r6.links[0].title == "Pair with a code instead")
        #expect(r6.hint == "API key from the console (Transcription API). Kept in your login Keychain.")
        let r7 = row(.enteringPassword)
        #expect(r7.control == .securePassword && r7.links.first == .pairWithCode)
        #expect(r7.hint == "Console password — for this Mac's own server or older setups. It opens the whole console.")
        // A pasted key (no device) and the password are worded as what they are.
        #expect(row(.signedIn(kind: .key, device: nil, prefix: "wak_abcd…")).control == .signedIn(device: nil, prefix: "wak_abcd…", button: "Remove"))
        let local = row(.signedIn(kind: .password, device: nil, prefix: nil), remote: false)
        #expect(local.control == .signedIn(device: nil, prefix: nil, button: "Sign Out"))
        #expect(local.hint == "Console password · stored 0600 in ~/.config/whisper-asr/dictate.conf.")
    }

    @Test func useAKeyOrPasswordOpensTheKeyForAnotherMachineAndThePasswordForThisMac() {
        let (remote, _, _, c1) = server(laptop)
        defer { c1() }
        remote.useKeyOrPassword()
        #expect(remote.mode == .enteringKey)
        remote.follow(.usePassword)
        #expect(remote.mode == .enteringPassword)
        remote.follow(.pairWithCode)
        #expect(remote.mode == .enteringCode)
        let (local, _, _, c2) = server("http://127.0.0.1:9000")
        defer { c2() }
        local.useKeyOrPassword()
        #expect(local.mode == .enteringPassword)
    }

    @Test func theSignInRowFollowsTheStoredCredential() {
        let (s, _, _, c) = server(laptop, secret: StoredSecret(value: "wak_k3x9sample12345", device: "Studio Mac", keyID: "k"))
        defer { c() }
        #expect(s.signInRow.control == .signedIn(device: "Studio Mac", prefix: "wak_k3x9…", button: "Unpair"))
        s.preview(mode: .pairing, prompt: CertificatePrompt.make(.untrusted(CertificateApproval(origin: laptop, fingerprint: fp(1),
                                                                                                subject: "", notAfter: nil))))
        #expect(s.signInRow.control == .pairing("Checking the certificate"))
        s.refresh()
        s.cancelEntry()
        #expect(s.signInRow.control == .signedIn(device: "Studio Mac", prefix: "wak_k3x9…", button: "Unpair"))
    }

    // MARK: 77-10 the address line

    @Test func theAddressLineIsAmberForTheLANRedForADomainAndNamesThePassword() {
        #expect(ServerPageText.urlNote(verdict: .allow, error: nil, credential: .key) == nil)
        let amber = ServerPageText.urlNote(verdict: ServerURL.evaluate("http://192.168.1.50:9000"), error: nil, credential: .key)
        #expect(amber?.text == "Not encrypted — someone on this network could read your dictations and the key." && amber?.refused == false)
        let pw = ServerPageText.urlNote(verdict: ServerURL.evaluate(laptopHTTP), error: nil, credential: .password)
        #expect(pw?.text == "Not encrypted — someone on this network could read your dictations and the password.")
        let red = ServerPageText.urlNote(verdict: ServerURL.evaluate("http://app.example.org"), error: nil, credential: .none)
        #expect(red?.text == "Use https:// for a domain name (macOS blocks plain http)." && red?.refused == true)
    }

    @Test func theURLFieldKeepsWhatIsTypedUntilItIsCommitted() {
        let (s, settings, _, c) = server("http://127.0.0.1:9000")
        defer { c() }
        #expect(s.urlText == "http://127.0.0.1:9000")
        s.urlEdited("http://app.example.org")
        #expect(s.urlText == "http://app.example.org" && s.urlNote?.refused == true)
        #expect(s.commitPendingURL() == false && settings.saved.appURL == "http://127.0.0.1:9000", "a refused address is never saved")
        s.urlEdited(laptopHTTP)
        #expect(s.commitPendingURL() && settings.saved.appURL == laptopHTTP && s.urlText == laptopHTTP)
        #expect(s.commitPendingURL(), "nothing typed since: nothing to do")
        // The half-typed address is never written by Settings' generic commit (its own field stays the saved one).
        s.urlEdited("http://half")
        settings.commit()
        #expect(settings.saved.appURL == laptopHTTP)
    }

    // MARK: 77-9 the Certificate row

    @Test func theCertificateRowSaysWhatItIsInWordsAndShapes() {
        let a = CertificateApproval(origin: laptop, fingerprint: fp(0xAB), subject: "gpu-laptop.local", notAfter: nil)
        let change = CertificateChange(origin: laptop, pinned: fp(0xAB), now: fp(0x9F))
        #expect(CertificateRow.notTrustedYet(a).hint == "First connection — self-signed." && CertificateRow.notTrustedYet(a).buttonProminent)
        #expect(CertificateRow.notTrustedYet(a).detail == "Not trusted yet" && CertificateRow.notTrustedYet(a).buttonTitle == "Review…")
        #expect(CertificateRow.pinned(fp(0xAB)).detail == "Pinned ABAB ABAB ABAB ABAB" && CertificateRow.pinned(fp(0xAB)).buttonTitle == "Forget")
        #expect(CertificateRow.pinned(fp(0xAB)).hint == "Checked on every request. If it changes, nothing is sent.")
        #expect(CertificateRow.changed(change).detail == "was ABAB ABAB · now 9F9F 9F9F" && !CertificateRow.changed(change).buttonProminent)
        #expect(CertificateRow.changed(change).hint == "Changed — nothing is sent until you review it.")
        #expect(CertificateRow.trustedByCA.detail == "Trusted" && CertificateRow.trustedByCA.hint == "Issued by a trusted authority.")
        #expect(CertificateRow.changed(change).spoken.hasPrefix("Certificate changed."))
    }

    @Test func theCertificateWindowWordsMatchTheApprovedSheet() {
        let a = CertificateApproval(origin: laptop, fingerprint: fp(0xAB), subject: "gpu-laptop.local · 192.168.1.50",
                                    notAfter: DateComponents(calendar: Calendar(identifier: .gregorian), timeZone: .gmt,
                                                             year: 2028, month: 11, day: 10, hour: 12).date)
        let first = CertificatePrompt.make(.untrusted(a))
        #expect(first.message.hasPrefix("Its certificate is self-signed. Compare this fingerprint with the one in the console"))
        #expect(first.validUntil == "10 Nov 2028" && first.trustTitle == "Trust This Server" && first.cancelTitle == "Cancel")
        #expect(first.fingerprint.count == 2 && first.fingerprint[0] == "ABAB ABAB ABAB ABAB")
        let changed = CertificatePrompt.make(.changed(CertificateChange(origin: laptop, pinned: fp(0xAB), now: fp(0x9F))))
        #expect(changed.cancelTitle == "Keep Blocked" && changed.trustTitle == "Trust the New Certificate…")
        #expect(changed.message.hasPrefix("Nothing was sent.") && changed.message.contains("make tls ROTATE_KEY=1"))
        #expect(changed.confirmTitle == "Trust the new certificate for gpu-laptop.local?")
        #expect(CertificatePrompt.confirmCancel == "Cancel" && CertificatePrompt.confirmTrust == "Trust It")
    }

    // MARK: 77-8 Test header and VoiceOver

    @Test func testHeaderAndTheLinesAsSpoken() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = .gmt
        let at = DateComponents(calendar: cal, timeZone: .gmt, year: 2026, month: 11, day: 11, hour: 14, minute: 2).date!
        #expect(ServerPageText.lastTest(running: false, lastRun: nil) == nil)
        #expect(ServerPageText.lastTest(running: false, lastRun: at, calendar: cal) == "Last test 14:02")
        #expect(ServerPageText.lastTest(running: true, lastRun: at, calendar: cal) == "Testing…")
        let ok = TestLine(check: .reach, status: .ok, text: "Reached gpu-laptop.local · 42 ms")
        #expect(ServerPageText.spoken(ok) == "Passed: Reached gpu-laptop.local · 42 ms")
        let stop = TestLine(check: .signIn, status: .failed, text: TestTexts.passwordPlain, fix: TestTexts.passwordPlainFix,
                            offersSendAnyway: true)
        #expect(ServerPageText.spoken(stop) == "Stopped: This sends the console password unencrypted. Pair with a key instead, or send it anyway. Remembered for this server.")
        #expect(ServerPageText.spoken(TestLine(check: .server, status: .skipped)) == "Skipped: Server")
        let lines = [ok, TestLine(check: .secureLink, status: .running), TestLine(check: .signIn)]
        #expect(ServerPageText.visible(lines).map(\.check) == [.reach], "a line is drawn once it has finished")
    }

    // MARK: 77-13 Clean up read-only

    @Test func cleanUpWithAKeyIsReadOnlyPlainValues() {
        #expect(CleanupReadOnly.badge == "Set in the console")
        #expect(CleanupReadOnly.footer == "Read-only: this Mac signs in with a key. Change them in the console.")
        #expect(CleanupReadOnly.openConsole == "Open console ↗")
        #expect(CleanupReadOnly.textModel(.ready(model: "sample-7b-instruct", source: "LM Studio")) == "sample-7b-instruct · LM Studio")
        #expect(CleanupReadOnly.textModel(nil) == "—" && CleanupReadOnly.textModel(.noModel(reason: "")) == "No text model")
        #expect(CleanupReadOnly.gpu(.smart) == "Smart" && CleanupReadOnly.gpu(nil) == "—")
        #expect(CleanupReadOnly.gpuHint(.smart) == "Smart — frees Whisper only when the text model doesn't fit.")
        let m = DictateModel(settings: SettingsModel(path: NSTemporaryDirectory() + "none-\(UUID().uuidString).conf"))
        #expect(m.canChangeSettings, "today's controls until the server says otherwise")
    }

    // MARK: plan §2.6 login item

    @MainActor final class FakeLoginItem: LoginItemService {
        var status: LoginItemPlan.Status = .notRegistered
        var calls: [String] = []
        func register() throws { calls.append("register"); status = .enabled }
        func unregister() throws { calls.append("unregister"); status = .notRegistered }
    }

    @Test func theLoginItemIsTheHelpersAgentOrLoginItemsNeverBoth() {
        #expect(LoginItemPlan.method(helperPlistExists: true) == .helperAgent)
        #expect(LoginItemPlan.method(helperPlistExists: false) == .appService)
        for st in [LoginItemPlan.Status.notRegistered, .enabled, .requiresApproval, .notFound] {
            #expect(LoginItemPlan.step(want: true, method: .helperAgent, status: st) == .none)
            #expect(LoginItemPlan.step(want: false, method: .helperAgent, status: st) == .none)
        }
        #expect(LoginItemPlan.step(want: true, method: .appService, status: .notRegistered) == .register)
        #expect(LoginItemPlan.step(want: true, method: .appService, status: .enabled) == .none)
        #expect(LoginItemPlan.step(want: true, method: .appService, status: .requiresApproval) == .none)
        #expect(LoginItemPlan.step(want: false, method: .appService, status: .enabled) == .unregister)
        #expect(LoginItemPlan.step(want: false, method: .appService, status: .notRegistered) == .none)
        #expect(LoginItemPlan.helperAgentPath(home: "/Users/you") == "/Users/you/Library/LaunchAgents/local.whisper-asr.dictate.plist")

        var plist = true
        let fake = FakeLoginItem()
        let c = LoginItemController(service: fake, helperPlistExists: { plist })
        #expect(c.apply(want: true) == .none && c.apply(want: false) == .none && fake.calls.isEmpty, "the helper's agent: never Login Items")
        plist = false
        #expect(c.apply(want: true) == .register && fake.status == .enabled)
        #expect(c.apply(want: true) == .none, "already registered")
        #expect(c.apply(want: false) == .unregister && fake.calls == ["register", "unregister"])
        fake.status = .requiresApproval
        #expect(c.needsApproval)
    }

    // MARK: 77-11 Move to Applications

    @Test func moveToApplicationsIsOfferedOnlyFromDownloadsADiskImageOrATranslocatedCopy() {
        let home = "/Users/you"
        func offer(_ p: String, translocated: Bool = false, suppressed: Bool = false, bundle: Bool = true) -> Bool {
            MoveToApplications.shouldOffer(bundlePath: p, home: home, isAppBundle: bundle, isTranslocated: translocated,
                                           suppressed: suppressed)
        }
        #expect(offer("/Users/you/Downloads/Whisper Dictate.app"))
        #expect(offer("/Users/you/Downloads/zip/Whisper Dictate.app"))
        #expect(offer("/Volumes/Whisper Dictate/Whisper Dictate.app"))
        #expect(offer("/private/var/folders/xy/T/AppTranslocation/ABC/d/Whisper Dictate.app"))
        #expect(offer("/Users/you/Desktop/Whisper Dictate.app", translocated: true))
        #expect(!offer("/Applications/Whisper Dictate.app"))
        #expect(!offer("/Users/you/Applications/Whisper Dictate.app"), "the console helper's install is never moved")
        #expect(!offer("/Users/you/Applications/Whisper Dictate.app", translocated: true))
        #expect(!offer("/Users/you/Desktop/Whisper Dictate.app"), "elsewhere: the owner put it there")
        #expect(!offer("/Users/you/Downloads/Whisper Dictate.app", suppressed: true), "Don't ask again")
        #expect(!offer("/Users/you/Downloads/WhisperDictate", bundle: false), "a bare binary (tests, build) is never moved")
        #expect(MoveToApplications.destination(home: home, systemWritable: true) == "/Applications/Whisper Dictate.app")
        #expect(MoveToApplications.destination(home: home, systemWritable: false) == "/Users/you/Applications/Whisper Dictate.app")
    }

    // MARK: console 77-3 — dictate.json `remote`

    @Test func theRemoteReportForTheConsole() {
        #expect(RemoteReport.make(appURL: "http://127.0.0.1:9000", connection: .unreachable, credential: .password, server: nil) == nil)
        #expect(RemoteReport.make(appURL: laptop, connection: .checking, credential: .key, server: nil)
                == RemoteReport(reachable: nil, auth: "key"))
        #expect(RemoteReport.make(appURL: laptop, connection: .unreachable, credential: .key, server: nil)
                == RemoteReport(reachable: false, auth: "key"))
        var st = ServerState()
        st.via = .open
        #expect(RemoteReport.make(appURL: laptop, connection: .connected(model: "", milliseconds: 4), credential: .none, server: st)
                == RemoteReport(reachable: true, auth: "open"))
        st.via = .password
        #expect(RemoteReport.make(appURL: laptopHTTP, connection: .connected(model: "", milliseconds: 4), credential: .password, server: st)
                == RemoteReport(reachable: true, auth: "password"))
        #expect(RemoteReport.make(appURL: laptop, connection: .signInRefused, credential: .key, server: nil)
                == RemoteReport(reachable: true, auth: "key"), "a refusal still means the server answered")
        #expect(RemoteReport.make(appURL: laptop, connection: .unknown, credential: .none, server: nil)
                == RemoteReport(reachable: nil, auth: nil))
    }

    // MARK: 77-12 menu + pills

    @Test func theMenuBlocksMatchTheApprovedSheet() {
        func menu(_ c: ConnectionState) -> MenuContent {
            var i = MenuContent.Input()
            i.appURL = laptop
            i.credential = .key
            i.connection = c
            return MenuContent.make(i)
        }
        let idle = menu(.connected(model: "m", milliseconds: 42))
        #expect(idle.serverLine == "🔒 gpu-laptop.local · 42 ms" && idle.consoleTitle == "Open Whisper ASR on gpu-laptop.local")
        let refused = menu(.signInRefused).alert
        #expect(refused?.title == "Sign-in refused — pair again" && refused?.detail == "The key for gpu-laptop.local was revoked or is wrong.")
        #expect(refused?.actionTitle == "Pair Again…" && refused?.action == .openServerSettings)
        let changed = menu(.certificateChanged(CertificateChange(origin: laptop, pinned: fp(1), now: fp(2))))
        #expect(changed.alert?.title == "Server certificate changed" && changed.alert?.detail == "Nothing is sent until you review it.")
        #expect(!changed.dictate.enabled && !changed.translate.enabled, "Start is disabled: nothing may be sent")
        let approve = menu(.approveCertificate(CertificateApproval(origin: laptop, fingerprint: fp(1), subject: "", notAfter: nil)))
        #expect(approve.alert?.title == "Approve the server's certificate" && approve.alert?.detail == "First connection to gpu-laptop.local.")
        let offline = menu(.unreachable)
        #expect(offline.offline?.title == "Can't reach gpu-laptop.local"
                && offline.offline?.detail == "Is it awake and on this network? Your takes are kept.")
        #expect(StatusIconKind.kind(phase: .idle, mode: .dictate, connection: .certificateChanged(CertificateChange(origin: laptop, pinned: fp(1), now: fp(2)))) == .offline)
    }

    /// The pill's title must fit one line beside its button in the 300 pt pill; the subtitle may only truncate where
    /// the approved sheet truncates it (Approve the server's line), and then the tooltip carries the whole sentence.
    @Test func theNewPillStringsFit300Points() {
        func pill(_ e: DictateError, _ cred: CredentialKind = .key, url: String = laptop) -> PillContent {
            var i = PillInput(phase: .failed(e))
            i.appURL = url
            i.credential = cred
            return PillContent.make(i)
        }
        let a = fp(1), b = fp(2)
        let cases: [(PillContent, String, String, Bool)] = [
            (pill(.unreachable(appURL: laptop, detail: "")), "Can't reach gpu-laptop.local", "audio kept — Retry when it's back", true),
            (pill(.wrongPassword(configPath: "")), "Sign-in refused", "pair again in Settings → Server", true),
            (pill(.certificateChanged(origin: laptop, pinned: a, now: b)), "Certificate changed", "nothing was sent · audio kept", true),
            (pill(.untrustedCertificate(origin: laptop, spki: a, subject: "", notAfter: nil)), "Approve the server",
             "first connection — check its certificate", false),
            (pill(.plainPasswordBlocked(origin: laptopHTTP), .password, url: laptopHTTP), "Password not sent",
             "the link isn't encrypted · audio kept", true),
        ]
        for (c, title, sub, subFits) in cases {
            #expect(c.title == title && c.subtitle == sub)
            let button = NSAttributedString(string: c.action?.label ?? "", attributes: [.font: NSFont.systemFont(ofSize: 13, weight: .medium)])
                .size().width + 28
            let room = 300 - 18 - 14 - 10 - button
            let t = NSAttributedString(string: c.title, attributes: [.font: NSFont.systemFont(ofSize: 14, weight: .semibold)]).size().width
            let s = NSAttributedString(string: c.subtitle, attributes: [.font: NSFont.systemFont(ofSize: 11.5)]).size().width
            #expect(t <= room, "\(title): the title fits (\(t) ≤ \(room))")
            if subFits { #expect(s <= room, "\(title): the second line fits (\(s) ≤ \(room))") }
            else { #expect(!(c.tooltip ?? "").isEmpty, "\(title): a truncated line keeps its words in the tooltip") }
        }
    }

    // MARK: 77-11 first run

    @Test func theConnectStepStepsAndItsStatusLine() async throws {
        let (s, settings, secrets, c) = server("http://127.0.0.1:9000")
        defer { c() }
        let test = ServerTestRunner(config: { settings.saved }, transport: Refuse(), secrets: secrets, trust: TrustStore())
        let connect = FirstRunConnect(server: s, test: test)
        #expect(connect.status.text == "Not connected yet" && connect.status.tone == .neutral && !connect.continueEnabled)
        #expect(FirstRunConnect.subtitle.hasPrefix("Step 1 of 2"))
        connect.serverEdited("http://192.168.1.50:9000")
        #expect(connect.status.tone == .warn && connect.status.text == ServerURL.plainWarning)
        connect.serverText = ""
        #expect(!connect.commitServer() && connect.status.tone == .error)
        connect.serverEdited("http://app.example.org")
        #expect(!connect.commitServer() && connect.status.text == ServerURL.domainRefusal)
        connect.codeEdited("kxpt7m3q")
        #expect(connect.codeText == "KXPT-7M3Q")
        connect.toggleSecret()
        #expect(connect.usingSecret)
        // A passing Test (sign-in ok) enables Continue and says how it is connected.
        connect.serverEdited("https://gpu-laptop.local:8443")
        #expect(connect.commitServer())
        try secrets.setSecret(StoredSecret(value: "wak_k3x9sample12345", device: "Studio Mac"), for: laptop)
        s.refresh()
        test.preview(lines: [TestLine(check: .reach, status: .ok), TestLine(check: .secureLink, status: .ok),
                             TestLine(check: .signIn, status: .ok), TestLine(check: .server, status: .ok),
                             TestLine(check: .features, status: .info)],
                     lastRun: Date(), report: HealthReport(reason: .ok, milliseconds: 42, message: ""))
        #expect(connect.continueEnabled && connect.pairedLabel == "Paired as Studio Mac")
        #expect(connect.status.text == "Connected · gpu-laptop.local · encrypted · 42 ms" && connect.status.tone == .ok)
        test.preview(lines: [TestLine(check: .reach, status: .failed, text: "Can't reach https://gpu-laptop.local:8443 — x")], lastRun: Date())
        #expect(!connect.continueEnabled && connect.status.tone == .error)
    }

    @Test func runsOnThisMacIsALinkThatFillsTheLocalAddressAndTests() async throws {
        let app = FakeApp()
        let base = try await app.start()
        defer { app.stop() }
        let (s, settings, secrets, c) = server(laptop)
        defer { c() }
        // The fake app stands in for this Mac's own server (its port is not 9000).
        let map = HostMapTransport(map: ["http://127.0.0.1:9000": base])
        let test = ServerTestRunner(config: { settings.saved }, transport: map, secrets: secrets, trust: TrustStore())
        let connect = FirstRunConnect(server: s, test: test)
        await connect.useThisMac()
        #expect(settings.saved.appURL == FirstRunConnect.thisMacURL && connect.serverText == "http://127.0.0.1:9000")
        #expect(test.lastRun != nil, "Test ran right away (no pairing for this Mac's own server)")
        #expect(connect.continueEnabled, "\(test.lines.map { "\($0.check) \($0.status) \($0.text)" })")
    }

    @Test func permissionsBecomeStepTwoAfterConnect() {
        var i = PermissionsContent.Input()
        i.permissions = PermissionSnapshot(microphone: .notDetermined, accessibility: false, postEvent: false)
        #expect(!PermissionsContent.make(i).subtitle.hasPrefix("Step"))
        i.step = FirstRunConnect.step2
        #expect(PermissionsContent.make(i).subtitle == "Step 2 of 2 · Each one is asked once. Change them later in System Settings → Privacy & Security.")
    }
}

