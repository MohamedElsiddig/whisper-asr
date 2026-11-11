// `--render-p77 <dir>`: #77 (built) — Whisper Dictate against a remote server, every Mac state of the approved sheets
// (design/whisper-ui/mockups/p77-remote-server.md §4): 77-6 Settings → Server and General, 77-7 the seven sign-in
// states, 77-9 the certificate window (first contact, changed, second confirm) and the four Certificate rows, 77-10 plain
// http, 77-11 the first-run Connect step + permissions Step 2 of 2, 77-12 the menu states and the pills, 77-13 Clean up
// read-only. Light + dark, 2×. The app's own views, drawn offscreen from [sample] data (gpu-laptop.local, 192.168.1.50,
// "Studio Mac", a made-up key and fingerprint): no status item, no hot key, no TCC prompt, no request (the transport
// refuses everything), no Keychain (a MemorySecretStore), nothing written outside <dir> and a temp directory.
import AppKit
import DictateCore
import DictateDevices
import DictateUI
import SwiftUI

/// The renders never reach a network.
private struct NoNetwork: HTTPTransport {
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse { throw TransportError("render: no network") }
}

extension RenderUI {
    static let p77Remote = "https://gpu-laptop.local:8443"
    static let p77Key = StoredSecret(value: "wak_k3x9sample0000000000000000000000", device: "Studio Mac", keyID: "key_sample")
    static var p77A: TLSFingerprint { fingerprint("AB12CD34EF5678901A2B3C4D5E6F7A8B") }
    static var p77B: TLSFingerprint { fingerprint("9F3E61C0D7A422B9E8154C6D0B3A7F52") }

    static func fingerprint(_ hex32: String) -> TLSFingerprint {
        let hex = hex32 + String(repeating: "0", count: 32)
        var d = Data()
        var i = hex.startIndex
        while i < hex.endIndex {
            let j = hex.index(i, offsetBy: 2)
            d.append(UInt8(hex[i..<j], radix: 16) ?? 0)
            i = j
        }
        return TLSFingerprint(sha256: d)!
    }

    static var p77Approval: CertificateApproval {
        CertificateApproval(origin: p77Remote, fingerprint: p77A, subject: "gpu-laptop.local · 192.168.1.50",
                            notAfter: DateComponents(calendar: Calendar(identifier: .gregorian), timeZone: .gmt,
                                                     year: 2028, month: 11, day: 10, hour: 12).date)
    }
    static var p77Change: CertificateChange { CertificateChange(origin: p77Remote, pinned: p77A, now: p77B) }

    /// 14:02 today (the `Last test 14:02` of the sheets).
    static var p77LastRun: Date { Calendar.current.date(bySettingHour: 14, minute: 2, second: 0, of: Date()) ?? Date() }

    static var p77Passed: [TestLine] {
        [TestLine(check: .reach, status: .ok, text: TestTexts.reached(host: "gpu-laptop.local", ms: 42)),
         TestLine(check: .secureLink, status: .ok, text: TestTexts.pinned),
         TestLine(check: .signIn, status: .ok, text: TestTexts.signedInWithKey("Whisper Dictate — Studio Mac")),
         TestLine(check: .server, status: .ok, text: TestTexts.server(name: "Whisper ASR", version: "0.9", model: "large-v3-turbo")),
         TestLine(check: .features, status: .info, text: "Vocabulary 12 terms · Clean-up on · Assistant on · Live words on")]
    }

    struct P77Setup {
        var model: DictateModel
        var server: ServerSettings
        var test: ServerTestRunner
    }

    /// A sample model talking to `url`, with `secret` stored for its origin and (https) the A key pinned.
    static func p77(tmp: String, _ name: String, url: String = p77Remote, secret: StoredSecret? = p77Key, pinned: Bool = true,
                    extra: String = "") throws -> P77Setup {
        let path = "\(tmp)/\(name).conf"
        let remote = ServerURL.isRemote(url)
        let conf = "APP_URL=\(url)\nAUTH=\(remote ? "keychain" : "conf")\nCLEANUP=on\nCLEANUP_STYLE=auto\n" + extra
        FileManager.default.createFile(atPath: path, contents: Data(conf.utf8), attributes: [.posixPermissions: 0o600])
        let m = model(tmp: tmp, path: path)
        m.config = m.settings.saved
        m.version = "0.2.0"
        let origin = ServerURL.origin(of: url) ?? url
        let secrets = MemorySecretStore(secrets: secret.map { [origin: $0] } ?? [:])
        let trust = TrustStore(pins: pinned && url.hasPrefix("https") ? [origin: p77A] : [:])
        let s = ServerSettings(settings: m.settings, secrets: secrets, trust: trust, transport: NoNetwork(),
                               computerName: { "Studio Mac" }, clientVersion: "0.2.0")
        let t = ServerTestRunner(config: { [weak m] in m?.settings.saved ?? DictateConfig() }, transport: NoNetwork(),
                                 secrets: secrets, trust: trust)
        m.serverSettings = s
        m.serverTest = t
        m.credential = s.context.credential
        m.connection = .connected(model: "large-v3-turbo", milliseconds: 42)
        return P77Setup(model: m, server: s, test: t)
    }

    @MainActor static func runP77(dir: String) throws -> [String] {
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let tmp = NSTemporaryDirectory() + "whisper-dictate-render77-\(getpid())"
        try FileManager.default.createDirectory(atPath: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: tmp) }
        var written: [String] = []
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            func out(_ base: String) -> String { "\(dir)/\(base)-\(name).png" }
            func emit<V: View>(_ base: String, _ v: V) throws {
                try write(v, appearance, out(base))
                written.append(out(base))
            }
            func settings(_ base: String, _ x: P77Setup, page: SettingsPage, height: CGFloat) throws {
                x.model.page = page
                try emit(base, SettingsRoot(app: x.model, s: x.model.settings, editor: ShortcutEditor())
                    .frame(width: Theme.settingsSize.width, height: height))
            }
            func group(_ x: P77Setup, fields: ServerFields = ServerFields(), test: Bool = false) -> some View {
                VStack(alignment: .leading, spacing: 18) {
                    ServerPage(app: x.model, server: x.server, test: x.test, fields: fields, showTest: test)
                }
                .padding(18).frame(width: 640, alignment: .leading).background(Theme.windowBackground.color)
            }

            // 77-6 A: Settings → Server after a passing Test (paired, pinned) · General keeps Startup only.
            do {
                let x = try p77(tmp: tmp, "6-\(name)")
                x.test.preview(lines: p77Passed, lastRun: p77LastRun)
                try settings("77-6-settings-server", x, page: .server, height: 720)
                try settings("77-6-settings-general", x, page: .general, height: 620)
            }

            // 77-7 B: the seven sign-in states.
            do {
                let x1 = try p77(tmp: tmp, "7-1-\(name)", secret: nil)
                try emit("77-7-signin-1-not-signed-in", group(x1))
                let x2 = try p77(tmp: tmp, "7-2-\(name)", secret: nil)
                x2.server.beginPairing()
                let f2 = ServerFields()
                f2.code = "KXPT-7M3Q"
                try emit("77-7-signin-2-typing-code", group(x2, fields: f2))
                let x3 = try p77(tmp: tmp, "7-3-\(name)", secret: nil, pinned: false)
                x3.server.preview(mode: .pairing, prompt: CertificatePrompt.make(.untrusted(p77Approval)))
                try emit("77-7-signin-3-pairing", group(x3))
                let x4 = try p77(tmp: tmp, "7-4-\(name)")
                try emit("77-7-signin-4-paired", group(x4))
                let x5 = try p77(tmp: tmp, "7-5-\(name)", secret: nil)
                x5.server.preview(mode: .enteringCode, pairError: PairingFailure.badCode.message)
                let f5 = ServerFields()
                f5.code = "KXPT-7M3Q"
                try emit("77-7-signin-5-code-error", group(x5, fields: f5))
                let x6 = try p77(tmp: tmp, "7-6-\(name)", secret: nil)
                x6.server.useKeyInstead()
                let f6 = ServerFields()
                f6.key = "wak_samplesamplesample"
                try emit("77-7-signin-6-key", group(x6, fields: f6))
                let x7 = try p77(tmp: tmp, "7-7-\(name)", secret: nil)
                x7.server.usePasswordInstead()
                let f7 = ServerFields()
                f7.password = "sample-pass"
                try emit("77-7-signin-7-password", group(x7, fields: f7))
            }

            // 77-9 B: the window (first contact, changed, the second confirm) and the four Certificate rows.
            do {
                let first = CertificatePrompt.make(.untrusted(p77Approval))
                let changed = CertificatePrompt.make(.changed(p77Change))
                try emit("77-9-window-1-first-contact", CertificatePromptView(prompt: first, confirm: CertificateConfirm(),
                                                                              cancel: {}, trust: {}))
                try emit("77-9-window-2-changed", CertificatePromptView(prompt: changed, confirm: CertificateConfirm(),
                                                                        cancel: {}, trust: {}))
                let ask = CertificateConfirm()
                ask.asking = true
                try emit("77-9-window-3-confirm", CertificatePromptView(prompt: changed, confirm: ask, cancel: {}, trust: {}))
                // Review C1: opened on its own after a take — Trust disabled for its first second, no key focus.
                let waiting = CertificateConfirm()
                waiting.trustArmed = false
                try emit("77-9-window-4-first-contact-after-take",
                         CertificatePromptView(prompt: first, policy: .make(kind: .firstContact, opener: .automatic),
                                               confirm: waiting, cancel: {}, trust: {}))
                let rows: [(String, CertificateRow)] = [("not-trusted-yet", .notTrustedYet(p77Approval)), ("pinned", .pinned(p77A)),
                                                        ("changed", .changed(p77Change)), ("trusted-ca", .trustedByCA)]
                for (key, row) in rows {
                    try emit("77-9-row-\(key)", SettingsGroup(title: nil) { CertificateRowView(row: row, review: {}, forget: {}) }
                        .padding(18).frame(width: 640).background(Theme.windowBackground.color))
                }
            }

            // 77-10: plain http — LAN + key (amber), a real domain (refused), the password stop in Test, the pill.
            do {
                let a = try p77(tmp: tmp, "10-a-\(name)", url: "http://192.168.1.50:9000")
                try emit("77-10-lan-key-amber", group(a))
                let b = try p77(tmp: tmp, "10-b-\(name)", secret: nil)
                b.server.preview(mode: .signedOut, urlText: "http://app.example.org")
                _ = b.server.commitURL("http://app.example.org")
                try emit("77-10-domain-refused", group(b))
                let c = try p77(tmp: tmp, "10-c-\(name)", url: "http://gpu-laptop.local:9000",
                                secret: StoredSecret(value: "sample-console-password"))
                c.server.preview(mode: .enteringPassword)
                c.test.preview(lines: [
                    TestLine(check: .reach, status: .ok, text: TestTexts.reached(host: "gpu-laptop.local", ms: 9)),
                    TestLine(check: .secureLink, status: .warn, text: TestTexts.notEncrypted),
                    TestLine(check: .signIn, status: .failed, text: TestTexts.passwordPlain, fix: TestTexts.passwordPlainFix,
                             offersSendAnyway: true),
                    TestLine(check: .server, status: .skipped), TestLine(check: .features, status: .skipped),
                ], lastRun: p77LastRun)
                let f = ServerFields()
                f.password = "sample-pass"
                try emit("77-10-password-test-stop", group(c, fields: f, test: true))
                var pi = PillInput(phase: .failed(.plainPasswordBlocked(origin: "http://gpu-laptop.local:9000")))
                pi.appURL = "http://gpu-laptop.local:9000"
                pi.credential = .password
                try emit("77-10-pill-password-not-sent", pill(pi))
            }

            // 77-11: the Connect step (fresh, pairing, paired → Continue, plain http) and Step 2 of 2.
            do {
                func connect(_ x: P77Setup) -> FirstRunConnect { FirstRunConnect(server: x.server, test: x.test) }
                func view(_ c: FirstRunConnect) -> some View {
                    ConnectStepView(connect: c, server: c.server, test: c.test, later: {}, proceed: {})
                }
                let fresh = try p77(tmp: tmp, "11-1-\(name)", url: DictateConfig.defaultAppURL, secret: nil)
                let c1 = connect(fresh)
                c1.serverText = "https://"
                try emit("77-11-connect-1-fresh", view(c1))
                let pairing = try p77(tmp: tmp, "11-2-\(name)", secret: nil, pinned: false)
                let c2 = connect(pairing)
                c2.codeText = "KXPT-7M3Q"
                pairing.server.preview(mode: .pairing, prompt: CertificatePrompt.make(.untrusted(p77Approval)))
                try emit("77-11-connect-2-pairing", view(c2))
                let paired = try p77(tmp: tmp, "11-4-\(name)")
                paired.test.preview(lines: p77Passed, lastRun: p77LastRun,
                                    report: HealthReport(reason: .ok, model: "large-v3-turbo", milliseconds: 42, message: ""))
                try emit("77-11-connect-4-paired", view(connect(paired)))
                let plain = try p77(tmp: tmp, "11-5-\(name)", url: "http://192.168.1.50:9000", secret: nil)
                let c5 = connect(plain)
                c5.codeText = "KXPT-7M3Q"
                try emit("77-11-connect-5-plain-http", view(c5))
                let perms = try p77(tmp: tmp, "11-6-\(name)")
                perms.model.permissions = PermissionSnapshot(microphone: .notDetermined, accessibility: false, postEvent: false)
                perms.model.firstRunStep = FirstRunConnect.step2
                try emit("77-11-permissions-step-2", PermissionsWindowView(app: perms.model))
            }

            // 77-12: the menu states (facsimile from MenuContent) and the four (+1) pills.
            do {
                func menu(_ c: ConnectionState, retry: Bool = false) -> MenuContent {
                    var i = MenuContent.Input()
                    i.appURL = p77Remote
                    i.credential = .key
                    i.connection = c
                    i.lastText = sampleText
                    i.canRetry = retry
                    return MenuContent.make(i)
                }
                let states: [(String, MenuContent)] = [
                    ("1-idle", menu(.connected(model: "large-v3-turbo", milliseconds: 42))),
                    ("2-offline", menu(.unreachable, retry: true)),
                    ("3-sign-in-refused", menu(.signInRefused)),
                    ("4-certificate-changed", menu(.certificateChanged(p77Change))),
                    ("5-approve-certificate", menu(.approveCertificate(p77Approval))),
                ]
                for (key, c) in states {
                    try emit("77-12-menu-\(key)", MenuBox(rows: MenuBox.rows(c, dictate: "⌃⌥D", translate: "⌃⌥T"))
                        .padding(20).background(Theme.windowBackground.color))
                }
                func remote(_ e: DictateError, _ cred: CredentialKind = .key) -> PillInput {
                    var i = PillInput(phase: .failed(e))
                    i.appURL = p77Remote
                    i.credential = cred
                    return i
                }
                let pills: [(String, PillInput)] = [
                    ("1-offline", remote(.unreachable(appURL: p77Remote, detail: ""))),
                    ("2-sign-in-refused", remote(.wrongPassword(configPath: ""))),
                    ("3-certificate-changed", remote(.certificateChanged(origin: p77Remote, pinned: p77A, now: p77B))),
                    ("4-approve", remote(.untrustedCertificate(origin: p77Remote, spki: p77A, subject: "gpu-laptop.local", notAfter: nil))),
                ]
                for (key, i) in pills { try emit("77-12-pill-\(key)", pill(i)) }
                // Review W2: the shortcut was refused before recording (a changed certificate / a blocked password).
                var gatedCert = remote(.certificateChanged(origin: p77Remote, pinned: p77A, now: p77B))
                gatedCert.notRecorded = true
                try emit("77-12-pill-5-certificate-changed-not-recorded", pill(gatedCert))
                var gatedPassword = PillInput(phase: .failed(.plainPasswordBlocked(origin: "http://gpu-laptop.local:9000")))
                gatedPassword.appURL = "http://gpu-laptop.local:9000"
                gatedPassword.credential = .password
                gatedPassword.notRecorded = true
                try emit("77-12-pill-6-password-not-recorded", pill(gatedPassword))
            }

            // 77-13: Clean up with a key — Text model + GPU sharing read-only.
            do {
                let x = try p77(tmp: tmp, "13-\(name)")
                x.model.canChangeSettings = false
                x.model.textModel = .ready(model: "sample-7b-instruct", source: "LM Studio")
                x.model.gpuPolicy = .smart
                try settings("77-13-cleanup-readonly", x, page: .cleanup, height: 860)
            }
        }
        return written
    }

    static func pill(_ i: PillInput) -> some View {
        let m = PillModel()
        m.content = PillContent.make(i)
        m.drain = 0.62
        return PillView(model: m).frame(width: Theme.pillSize.width + 2 * Theme.shadowRoom,
                                        height: CGFloat(m.content.height) + 2 * Theme.shadowRoom)
    }
}
