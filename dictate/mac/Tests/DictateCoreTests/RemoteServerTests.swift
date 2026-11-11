// P8.1 item 6 (remote server), core logic: the DER/SPKI walker on the shared vectors, the TrustStore and the hard stop,
// the Keychain store (a throwaway keychain FILE, never the login keychain), the URL policy vectors and the plain-http
// password block, dictate.conf's new keys, the state route + /api fallback, pairing and unpairing.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

enum TLSVectors {
    struct Vector { var name: String; var der: Data; var spki: String; var short: String; var version: Int }
    static let all: [Vector] = {
        let d = try! TestData.json("tls_pins.json")
        return (d["vectors"] as! [[String: Any]]).map {
            Vector(name: $0["name"] as! String, der: Data(base64Encoded: $0["cert_der_b64"] as! String)!,
                   spki: $0["spki_sha256_b64"] as! String, short: $0["short"] as! String, version: $0["x509_version"] as! Int)
        }
    }()
    static func der(_ name: String) -> Data { all.first { $0.name == name }!.der }
    static let a = der("rsa2048_v3")
    static let b = der("ec_p256_v3")
    static let v1 = der("rsa2048_v1_no_version_field")
    static func fp(_ der: Data) -> TLSFingerprint { CertificateInfo.parse(der: der)!.fingerprint }
}

@Suite("remote server: DER walker and pins (shared vectors)")
struct TLSPinVectorTests {
    @Test func spkiHashesMatchTheSharedVectors() {
        #expect(TLSVectors.all.count >= 3)
        for v in TLSVectors.all {
            let info = CertificateInfo.parse(der: v.der)
            #expect(info?.fingerprint.sha256.base64EncodedString() == v.spki, Comment(rawValue: v.name))
            #expect(info?.fingerprint.short == v.short, Comment(rawValue: v.name))
            #expect(info?.fingerprint.pin == "sha256/" + v.spki, Comment(rawValue: v.name))
        }
        #expect(TLSVectors.all.contains { $0.version == 1 }, "a v1 certificate without [0] is in the vectors")
    }

    @Test func malformedInputsGiveNoPinAndNeverCrash() throws {
        let d = try TestData.json("tls_pins.json")
        for m in d["malformed"] as! [[String: Any]] {
            let raw = Data(base64Encoded: m["cert_der_b64"] as! String) ?? Data()
            #expect(CertificateInfo.parse(der: raw) == nil, Comment(rawValue: m["name"] as! String))
        }
        // Every truncation of a good certificate is refused (the walker checks each length against its parent).
        let good = [UInt8](TLSVectors.a)
        for n in stride(from: 0, to: good.count - 1, by: 37) { #expect(CertificateInfo.parse(der: Data(good.prefix(n))) == nil, Comment(rawValue: "cut at \(n)")) }
        #expect(CertificateInfo.parse(der: Data([0x30, 0x84, 0xFF, 0xFF, 0xFF, 0xFF])) == nil, "huge length")
        #expect(CertificateInfo.parse(der: Data([0x30, 0x80, 0x00, 0x00])) == nil, "indefinite length")
    }

    @Test func subjectAndExpiryAreRead() {
        let info = CertificateInfo.parse(der: TLSVectors.a)!
        #expect(info.subject == "rsa.test.invalid")
        let y = Calendar(identifier: .gregorian).dateComponents(in: TimeZone(identifier: "UTC")!, from: info.notAfter!).year
        #expect(y == 2036)
    }

    @Test func fingerprintFormsAndPinParsing() {
        let f = TLSVectors.fp(TLSVectors.a)
        #expect(f.hex.count == 64 && f.hex == f.hex.uppercased())
        #expect(f.short.split(separator: " ").count == 8 && f.short.split(separator: " ").allSatisfy { $0.count == 4 })
        #expect(f.shortLines.count == 2 && f.shortLines[0].split(separator: " ").count == 4)
        #expect(TLSFingerprint(pin: f.pin) == f)
        #expect(TLSFingerprint(pin: "sha256/AAAA") == nil && TLSFingerprint(pin: "md5/xx") == nil && TLSFingerprint(pin: "") == nil)
    }
}

@Suite("remote server: TrustStore and the hard stop")
struct TrustStoreTests {
    let origin = "https://gpu-laptop.local:8443"

    @Test func firstContactIsUntrustedUnlessACAVouches() {
        let s = TrustStore()
        let leaf = CertificateInfo.parse(der: TLSVectors.a)!
        guard case let .untrusted(a) = s.decide(origin: origin, leaf: leaf, systemTrusted: false) else { Issue.record("not untrusted"); return }
        #expect(a.fingerprint == leaf.fingerprint && a.subject == "rsa.test.invalid" && a.origin == origin)
        #expect(s.issue(for: origin) == .untrusted(a) && s.link(for: origin) == nil)
        #expect(s.decide(origin: origin, leaf: leaf, systemTrusted: true) == .proceed(.trustedByCA), "a real CA and no pin: proceed")
        #expect(s.issue(for: origin) == nil && s.link(for: origin) == .trustedByCA)
    }

    @Test func aPinnedKeyMatchesAndAnotherKeyIsAHardStop() {
        let s = TrustStore()
        s.load(pin: TLSVectors.fp(TLSVectors.a), for: origin)
        let a = CertificateInfo.parse(der: TLSVectors.a)!, b = CertificateInfo.parse(der: TLSVectors.b)!
        #expect(s.decide(origin: origin, leaf: a, systemTrusted: false) == .proceed(.pinned), "system trust is not needed")
        // Another key is stopped even when a CA vouches for it: the pin is the identity.
        guard case let .changed(c) = s.decide(origin: origin, leaf: b, systemTrusted: true) else { Issue.record("not changed"); return }
        #expect(c.pinned == a.fingerprint && c.now == b.fingerprint)
        #expect(s.issue(for: origin) == .changed(c))
    }

    @Test func approveForgetAndTheCallback() {
        let s = TrustStore()
        let saw = LockedBox<[String]>([])
        s.onPinChange = { o, p in saw.mutate { $0.append("\(o) \(p?.short ?? "nil")") } }
        let b = CertificateInfo.parse(der: TLSVectors.b)!
        guard case let .untrusted(a) = s.decide(origin: origin, leaf: b, systemTrusted: false) else { return }
        s.approve(.untrusted(a))
        #expect(s.pin(for: origin) == b.fingerprint && s.issue(for: origin) == nil)
        #expect(s.decide(origin: origin, leaf: b, systemTrusted: false) == .proceed(.pinned))
        s.forget(origin: origin)
        #expect(s.pin(for: origin) == nil)
        #expect(saw.value == ["\(origin) \(b.fingerprint.short)", "\(origin) nil"])
        // Trust the new certificate after a change.
        s.load(pin: TLSVectors.fp(TLSVectors.a), for: origin)
        guard case let .changed(c) = s.decide(origin: origin, leaf: b, systemTrusted: false) else { return }
        s.approve(.changed(c))
        #expect(s.pin(for: origin) == b.fingerprint)
    }

    @Test func pinsAreKeptPerOriginAndConfigOnlyTouchesItsOwn() {
        let s = TrustStore()
        let other = "https://192.168.1.50:8443"
        s.load(pin: TLSVectors.fp(TLSVectors.a), for: origin)
        s.load(pin: TLSVectors.fp(TLSVectors.b), for: other)
        var cfg = DictateConfig()
        cfg.appURL = other
        cfg.tlsPin = ""
        s.apply(config: cfg)
        #expect(s.pin(for: other) == nil, "the current origin follows TLS_PIN (empty = none)")
        #expect(s.pin(for: origin) == TLSVectors.fp(TLSVectors.a), "another origin's pin is left alone: switching back is free")
        cfg.tlsPin = TLSVectors.fp(TLSVectors.b).pin
        s.apply(config: cfg)
        #expect(s.pin(for: other) == TLSVectors.fp(TLSVectors.b))
    }

    /// The hard stop: a pinned origin presenting another key sends NOTHING — no audio, no text, no secret.
    @Test func certificateChangedSendsNothing() async {
        let app = FakeApp()
        let url = try! await app.start()
        defer { app.stop() }
        let store = TrustStore()
        let origin = "https://gpu-laptop.local:8443"
        store.load(pin: TLSVectors.fp(TLSVectors.a), for: origin)
        let tls = TLSGateTransport(inner: HostMapTransport(map: [origin: url]), trust: store, presented: TLSVectors.b)
        var cfg = DictateConfig()
        cfg.appURL = origin
        cfg.password = "wak_secret_key_value"
        let client = AppClient(config: cfg, transport: tls)
        let answer = await client.transcribeTake(Data(repeating: 7, count: 4000), task: .transcribe, prompt: "p")
        guard case let .failure(e) = answer.text, case let .certificateChanged(o, pinned, now) = e else { Issue.record("\(answer.text)"); return }
        #expect(o == origin && pinned == TLSVectors.fp(TLSVectors.a) && now == TLSVectors.fp(TLSVectors.b))
        #expect(e.keepsAudio && e.outcome == "certificate-changed")
        #expect(tls.bodyBytesSent == 0 && tls.requestsSent == 0 && app.requests.isEmpty, "zero bytes reached the server")
        // Every other call is stopped the same way (text, vocabulary, state, health).
        _ = try? await client.translateText("hello", target: "ar", source: nil)
        _ = await client.vocabularyPrompt()
        let h = await client.health()
        #expect(h.reason == .certificate && h.certificate == .changed(CertificateChange(origin: origin, pinned: TLSVectors.fp(TLSVectors.a), now: TLSVectors.fp(TLSVectors.b))))
        #expect(tls.requestsSent == 0 && app.requests.isEmpty)
        // The owner trusts the new certificate explicitly: from then on it goes through.
        store.approve(h.certificate!)
        let ok = await client.transcribeTake(Data(repeating: 7, count: 4000), task: .transcribe, prompt: "")
        #expect((try? ok.text.get()) == "hello from dictation" && tls.requestsSent == 1)
    }

    @Test func firstContactStopsAndAnApprovedOriginThenWorks() async {
        let app = FakeApp()
        let url = try! await app.start()
        defer { app.stop() }
        let store = TrustStore()
        let origin = "https://gpu-laptop.local:8443"
        let tls = TLSGateTransport(inner: HostMapTransport(map: [origin: url]), trust: store, presented: TLSVectors.a)
        var cfg = DictateConfig()
        cfg.appURL = origin
        let client = AppClient(config: cfg, transport: tls)
        let first = await client.transcribeTake(Data(repeating: 1, count: 3000))
        guard case let .failure(.untrustedCertificate(o, spki, subject, notAfter)) = first.text else { Issue.record("\(first.text)"); return }
        #expect(o == origin && spki == TLSVectors.fp(TLSVectors.a) && subject == "rsa.test.invalid" && notAfter != nil)
        #expect(tls.bodyBytesSent == 0 && app.requests.isEmpty)
        store.approve(DictateError.untrustedCertificate(origin: o, spki: spki, subject: subject, notAfter: notAfter).certificateIssue!)
        #expect((try? (await client.transcribeTake(Data(repeating: 1, count: 3000))).text.get()) == "hello from dictation")
        #expect(store.link(for: origin) == .pinned)
        // A re-issued certificate with the SAME key still matches: same SPKI, nothing to approve.
        tls.present(TLSVectors.a)
        #expect(store.decide(origin: origin, leaf: CertificateInfo.parse(der: TLSVectors.a)!, systemTrusted: false) == .proceed(.pinned))
    }
}

/// A tiny lock-protected box for test callbacks.
final class LockedBox<T: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var v: T
    init(_ v: T) { self.v = v }
    var value: T { lock.withLock { v } }
    func mutate(_ f: (inout T) -> Void) { lock.withLock { f(&v) } }
}

@Suite("remote server: Keychain store (throwaway keychain file)")
struct KeychainStoreTests {
    @Test func storesUpdatesAndDeletesASecretAndKeepsPinCopies() throws {
        let kc = try TempKeychain()
        defer { kc.delete() }
        #expect(FileManager.default.fileExists(atPath: kc.path), "a file in a temp dir, not the login keychain")
        let store = kc.store
        let origin = "https://gpu-laptop.local:8443", other = "https://192.168.1.50:8443"
        #expect(try store.secret(for: origin) == nil)
        try store.setSecret(StoredSecret(value: "wak_k3x9abcdef", device: "Studio Mac", keyID: "key-7"), for: origin)
        // A new store object (a new run of the app) reads it back, device and key id included.
        let again = kc.store
        let got = try #require(try again.secret(for: origin))
        #expect(got == StoredSecret(value: "wak_k3x9abcdef", device: "Studio Mac", keyID: "key-7"))
        #expect(got.prefix == "wak_k3x9…")
        // Another origin is another item.
        #expect(try again.secret(for: other) == nil)
        try store.setSecret(StoredSecret(value: "second"), for: other)
        // Update in place.
        try store.setSecret(StoredSecret(value: "wak_replaced12345"), for: origin)
        #expect(try kc.store.secret(for: origin)?.value == "wak_replaced12345" && kc.store.secret(for: origin)?.device == "")
        #expect(try kc.store.secret(for: other)?.value == "second")
        // Pin copies (not secret) live beside it.
        let pin = TLSVectors.fp(TLSVectors.a)
        try store.setPin(pin, for: origin)
        #expect(try kc.store.pin(for: origin) == pin && kc.store.pin(for: other) == nil)
        try store.setPin(nil, for: origin)
        #expect(try kc.store.pin(for: origin) == nil)
        try store.deleteSecret(for: origin)
        #expect(try kc.store.secret(for: origin) == nil && kc.store.secret(for: other)?.value == "second")
        try store.deleteSecret(for: origin)                  // deleting nothing is not an error
    }

    @Test func theLabelNamesTheHost() {
        #expect(keychainLabel(origin: "https://gpu-laptop.local:8443") == "Whisper Dictate — gpu-laptop.local")
        #expect(KeychainStore.service == "local.whisper-asr.dictate.server")
    }

    @Test func authKeychainReadsTheSecretOfTheOriginOnly() throws {
        let mem = MemorySecretStore()
        try mem.setSecret(StoredSecret(value: "wak_remote_key_12345"), for: "https://gpu-laptop.local:8443")
        var cfg = DictateConfig()
        cfg.appURL = "https://gpu-laptop.local:8443"
        cfg.password = "local-console-password"
        cfg.auth = .keychain
        #expect(AppClient(config: cfg, secrets: mem).password == "wak_remote_key_12345", "the conf PASSWORD is never sent to a remote server")
        cfg.appURL = "https://192.168.1.50:8443"
        #expect(AppClient(config: cfg, secrets: mem).password == "", "another origin has no key of its own")
        cfg.auth = .conf
        // Review W3: a remote origin never gets the conf PASSWORD, whatever AUTH says.
        #expect(AppClient(config: cfg, secrets: mem).password == "", "remote + AUTH=conf: the conf PASSWORD is not sent")
        cfg.appURL = "https://gpu-laptop.local:8443"
        #expect(AppClient(config: cfg, secrets: mem).password == "wak_remote_key_12345", "remote + AUTH=conf reads the Keychain")
        cfg.appURL = "http://127.0.0.1:9000"
        #expect(AppClient(config: cfg, secrets: mem).password == "local-console-password", "this Mac + AUTH=conf is today's behaviour")
        cfg.appURL = "https://192.168.1.50:8443"
        mem.failWith = SecretStoreError(status: -25293, description: "denied")
        cfg.auth = .keychain
        #expect(AppClient(config: cfg, secrets: mem).password == "", "an unreadable Keychain sends no secret")
    }
}

@Suite("remote server: dictate.conf keys")
struct ServerConfigTests {
    @Test func newKeysAreWrittenOnlyWhenSetAndAPasswordStillWorks() throws {
        let s = Scratch(); defer { s.cleanup() }
        let path = s.write("APP_URL=http://127.0.0.1:9000\nPASSWORD=pw\n# mine\n")
        var cfg = try DictateConfig.load(path: path)
        #expect(cfg.auth == .conf && cfg.tlsPin == "" && cfg.allowPlainPassword == "" && cfg.password == "pw")
        try cfg.save(path: path)
        let plain = try String(contentsOfFile: path, encoding: .utf8)
        #expect(!plain.contains("AUTH") && !plain.contains("TLS_PIN") && !plain.contains("ALLOW_PLAIN"), "a file that never used them is not changed by them")
        #expect(plain.contains("PASSWORD=pw") && plain.contains("# mine"))

        cfg.appURL = "https://gpu-laptop.local:8443"
        cfg.auth = .keychain
        cfg.tlsPin = TLSVectors.fp(TLSVectors.a).pin
        cfg.allowPlainPassword = "http://192.168.1.50:9000"
        try cfg.save(path: path)
        let text = try String(contentsOfFile: path, encoding: .utf8)
        #expect(text.contains("AUTH=keychain") && text.contains("TLS_PIN='\(cfg.tlsPin)'") || text.contains("TLS_PIN=\(cfg.tlsPin)"))
        #expect(text.contains("ALLOW_PLAIN_PASSWORD") && text.contains("PASSWORD=pw"), "the local password stays for the local server")
        let back = try DictateConfig.load(path: path)
        #expect(back.auth == .keychain && back.tlsPin == cfg.tlsPin && back.allowPlainPassword == "http://192.168.1.50:9000")
        #expect(s.mode() == 0o600)

        // Back to defaults: the lines stay (rewritten), no duplicates.
        var again = back
        again.auth = .conf; again.tlsPin = ""; again.allowPlainPassword = ""
        try again.save(path: path)
        let final = try String(contentsOfFile: path, encoding: .utf8)
        #expect(final.components(separatedBy: "AUTH").count == 2 && final.contains("AUTH=conf"))
    }

    @Test func badValuesAreDroppedNotFatal() throws {
        let s = Scratch(); defer { s.cleanup() }
        let path = s.write("APP_URL=https://gpu-laptop.local:8443\nTLS_PIN=sha256/notbase64!\nAUTH=Keychain\nALLOW_PLAIN_PASSWORD=not a url\n")
        let c = try DictateConfig.load(path: path)
        #expect(c.tlsPin == "" && c.auth == .keychain && c.allowPlainPassword == "")
    }
}

@Suite("remote server: URL policy and the plain-http password")
struct URLPolicyTests {
    @Test func sharedVectors() throws {
        let d = try TestData.json("server_url_policy.json")
        let cases = d["cases"] as! [[String: Any]]
        #expect(cases.count >= 30)
        for c in cases {
            let url = c["url"] as! String, want = c["expect"] as! String
            let got: String
            switch ServerURL.evaluate(url) {
            case .allow: got = "allow"
            case .warn: got = "warn"
            case .refuse: got = "refuse"
            }
            #expect(got == want, Comment(rawValue: "\(url) — \(c["why"] as! String)"))
        }
    }

    @Test func wordsAndOrigins() {
        #expect(ServerURL.evaluate("http://gpu-laptop.local:9000") == .warn("Not encrypted — someone on this network could read your dictations and the key."))
        #expect(ServerURL.evaluate("http://app.example.org") == .refuse("Use https:// for a domain name (macOS blocks plain http)."))
        #expect(ServerURL.evaluate("http://127.0.0.1:9000") == .allow)
        #expect(ServerURL.origin(of: "HTTPS://GPU-Laptop.local:8443/x") == "https://gpu-laptop.local:8443")
        #expect(ServerURL.origin(of: "https://gpu-laptop.local:443") == "https://gpu-laptop.local")
        #expect(ServerURL.origin(of: "http://[::1]:9000") == "http://[::1]:9000")
        #expect(ServerURL.displayHost(of: "https://gpu-laptop.local:8443") == "gpu-laptop.local")
        #expect(ServerURL.isRemote("http://192.168.1.50:9000") && !ServerURL.isRemote("http://127.0.0.1:9000") && !ServerURL.isRemote("http://localhost:9000"))
    }

    @Test func passwordOverPlainHttpIsBlockedUntilSendAnyway() async {
        let t = FakeTransport(routes: healthyRoutes())
        // A remote server's password lives in the Keychain (W3: never the conf's PASSWORD).
        let mem = MemorySecretStore(secrets: ["http://192.168.1.50:9000": StoredSecret(value: "console-password"),
                                              "http://192.168.1.51:9000": StoredSecret(value: "console-password")])
        var cfg = DictateConfig()
        cfg.appURL = "http://192.168.1.50:9000"
        cfg.password = "the-conf-password-is-never-sent"
        let blocked = AppClient(config: cfg, transport: t, secrets: mem)
        let a = await blocked.transcribeTake(Data(repeating: 1, count: 3000))
        guard case let .failure(e) = a.text, case let .plainPasswordBlocked(origin) = e else { Issue.record("\(a.text)"); return }
        #expect(origin == "http://192.168.1.50:9000" && e.keepsAudio && e.outcome == "password-blocked")
        #expect(t.requests.isEmpty, "the password (and the audio) never left")
        let h = await blocked.health()
        #expect(h.reason == .blocked && t.requests.isEmpty)
        // Send anyway (remembered per origin).
        cfg.allowPlainPassword = "http://192.168.1.50:9000"
        let allowed = AppClient(config: cfg, transport: t, secrets: mem)
        #expect((try? (await allowed.transcribeTake(Data(repeating: 1, count: 3000))).text.get()) == "hello world")
        #expect(t.requests.last?.headers["Authorization"] == "Bearer console-password")
        // Another origin is not covered by it.
        cfg.appURL = "http://192.168.1.51:9000"
        #expect(AppClient(config: cfg, transport: t, secrets: mem).transport is SecretGate)
        let again = await AppClient(config: cfg, transport: t, secrets: mem).transcribeTake(Data(repeating: 1, count: 3000))
        if case .failure(.plainPasswordBlocked) = again.text {} else { Issue.record("not blocked for another origin") }
        // A wak_ key over plain http is only a warning, loopback is never blocked, https is never blocked.
        for (url, secret) in [("http://192.168.1.50:9000", "wak_k3x9test01234"), ("http://127.0.0.1:9000", "pw"), ("https://gpu-laptop.local:8443", "pw")] {
            #expect(!ServerURL.passwordBlocked(appURL: url, credential: CredentialKind.of(secret: secret), allowPlainPassword: ""), Comment(rawValue: url))
        }
    }

    @Test func pairingNeverCarriesASecret() async {
        let t = FakeTransport { req throws(TransportError) in json(401, #"{"error": {"code": "bad_code"}}"#) }
        _ = await PairingClient(appURL: "http://192.168.1.50:9000", transport: t).pair(code: "ABCD-EFG2", deviceName: "Mac", clientVersion: "0.1.0")
        #expect(t.requests.count == 1 && t.requests[0].headers["Authorization"] == nil)
    }
}

@Suite("remote server: GET /v1/dictate/state and the /api fallback", .serialized)
struct StateRouteTests {
    @Test func theStateIsReadOnceAndFeedsEveryRead() async throws {
        StateSupport.shared.reset()
        let app = FakeApp()
        app.update { $0.stateBody = FakeApp.stateJSON(via: "password", assistant: false, gpu: "always") }
        let url = try await app.start()
        defer { app.stop() }
        var cfg = DictateConfig()
        cfg.appURL = url
        let c = AppClient(config: cfg)
        async let a = c.assistantEnabled(), g = c.gpuPolicy(), t = c.textModelInfo(), v = c.vocabularyPrompt()
        let (assistant, gpu, text, vocab) = await (a, g, t, v)
        #expect(assistant == false && gpu == .always && vocab == "Names and terms: SABIC, Nawaf Al-Harbi")
        if case let .info(i) = text { #expect(i.model == "sample-text-model" && i.ready) } else { Issue.record("\(text)") }
        #expect(app.requests(path: "/v1/dictate/state").count == 1, "one state read for the calls that ask together")
        for p in ["/api/vocabulary", "/api/textmodel", "/api/gpu-share", "/api/dictation/assistant", "/api/health"] {
            #expect(app.requests(path: p).isEmpty, "\(p) is not asked when the state route answers")
        }
    }

    @Test func healthComesFromTheState() async throws {
        StateSupport.shared.reset()
        let app = FakeApp()
        app.update { $0.stateBody = FakeApp.stateJSON(via: "key", keyName: "Whisper Dictate — Studio Mac", model: "large-v3") }
        let url = try await app.start()
        defer { app.stop() }
        var cfg = DictateConfig()
        cfg.appURL = url
        let h = await AppClient(config: cfg).health()
        #expect(h.ok && h.model == "large-v3" && h.state?.via == .key && h.state?.canChangeSettings == false)
        #expect(h.state?.keyName == "Whisper Dictate — Studio Mac" && h.state?.keyPrefix == "wak_k3x9" && h.state?.appVersion == "0.9.0")
        #expect(app.requests(path: "/api/health").isEmpty)
    }

    @Test func anOlderAppFallsBackToTheApiReadsAndIsNotAskedAgain() async throws {
        StateSupport.shared.reset()
        let app = FakeApp()                                           // stateBody nil → 404
        let url = try await app.start()
        defer { app.stop() }
        var cfg = DictateConfig()
        cfg.appURL = url
        let c = AppClient(config: cfg)
        #expect(await c.vocabularyPrompt() == "Names and terms: SABIC, Nawaf Al-Harbi")
        let policy = await c.gpuPolicy(), assistant = await c.assistantEnabled()
        #expect(policy == .smart && assistant == true)
        if case let .info(i) = await c.textModelInfo() { #expect(i.model == "sample-text-model") } else { Issue.record("no text model") }
        let h = await c.health()
        #expect(h.ok && h.model == "large-v3-turbo" && h.state == nil)
        #expect(app.requests(path: "/v1/dictate/state").count == 1, "404 is remembered for a few minutes")
        #expect(app.requests(path: "/api/health").count == 1 && app.requests(path: "/api/vocabulary").count == 1)
        // Test asks again whatever was remembered (the app may have been updated).
        _ = await c.health(forget: true)
        #expect(app.requests(path: "/v1/dictate/state").count == 2)
    }

    @Test func aWrongSecretIsRefusedWithoutFallingBack() async throws {
        let app = FakeApp()
        app.update { $0.password = "right"; $0.stateBody = FakeApp.stateJSON() }
        let url = try await app.start()
        defer { app.stop() }
        var cfg = DictateConfig()
        cfg.appURL = url
        cfg.password = "wrong"
        let c = AppClient(config: cfg)
        let h = await c.health()
        #expect(h.reason == .password)
        #expect(await c.vocabularyPrompt() == nil)
        #expect(app.requests(path: "/api/vocabulary").isEmpty && app.requests(path: "/api/health").isEmpty, "a refusal is not retried on /api")
        if case .unknown("wrong password") = await c.textModelInfo() {} else { Issue.record("text model read") }
    }

    @Test func aKeyReadsTheStateWithoutTheApiRoutes() async throws {
        let app = FakeApp()
        app.update { $0.password = "console-pw"; $0.acceptedKeys = ["wak_k3x9test0123"]; $0.stateBody = FakeApp.stateJSON(via: "key", keyName: "Whisper Dictate — Studio Mac") }
        let url = try await app.start()
        defer { app.stop() }
        var cfg = DictateConfig()
        cfg.appURL = url
        cfg.password = "wak_k3x9test0123"
        let h = await AppClient(config: cfg).health()
        #expect(h.ok && h.state?.canChangeSettings == false)
    }

    @Test func aBodyThatIsNotOursIsInvalidNotAState() {
        #expect(ServerState.parse(Data(#"{"terms": []}"#.utf8)) == nil)
        #expect(ServerState.parse(Data("<html>".utf8)) == nil)
        #expect(ServerState.parse(Data(#"{"app": {"version": "1"}, "auth": {"via": "open", "can_change_settings": true}}"#.utf8))?.via == .open)
    }
}

@Suite("remote server: pairing", .serialized)
struct PairingTests {
    @Test func codeNormalisation() {
        for ok in ["ABCD-EFG2", "abcd-efg2", "abcdefg2", "ABCD EFG2", " abcd-efg2 ", "AbCd-EfG2", "ABCD–EFG2", "ABCD—EFG2", "ABCD−EFG2", "ABCD‐EFG2"] { #expect(PairingCode.normalise(ok) == "ABCD-EFG2", Comment(rawValue: ok)) }
        // The #50 alphabet: no I, O in the letters; the second half's digits are 2–9.
        for bad in ["", "ABCD", "ABCD-EFG", "ABCD-EFG22", "IBCD-EFG2", "OBCD-EFG2", "ABCD-EFG1", "ABCD-EFG0", "1BCD-EFG2", "ABC!-EFG2"] {
            #expect(PairingCode.normalise(bad) == nil, Comment(rawValue: bad))
        }
        #expect(PairingCode.formatTyping("abcdefg2xyz") == "ABCD-EFG2" && PairingCode.formatTyping("ab") == "AB" && PairingCode.formatTyping("abcd") == "ABCD")
        #expect(PairingCode.formatTyping("abcde") == "ABCD-E" && PairingCode.formatTyping("ABCD–EFG2") == "ABCD-EFG2")
    }

    @Test func deviceNameIsCleanedAndCapped() {
        #expect(PairingDevice.name(fromComputerName: "  Studio Mac\n") == "Studio Mac")
        #expect(PairingDevice.name(fromComputerName: "Mo\u{0}hamed\u{7}'s\tMac") == "Mohamed'sMac", "control characters are stripped")
        #expect(PairingDevice.name(fromComputerName: String(repeating: "x", count: 100)).count == 64)
        #expect(PairingDevice.name(fromComputerName: "\n\t ") == "Mac")
        #expect(PairingDevice.client(version: "0.1.0") == "mac/0.1.0")
    }

    @Test func theRequestShape() throws {
        let c = PairingClient(appURL: "https://gpu-laptop.local:8443/", transport: FakeTransport(routes: [:]))
        let r = try #require(c.request(code: "ABCD-EFG2", deviceName: "Studio Mac", clientVersion: "0.1.0"))
        #expect(r.method == "POST" && r.url.absoluteString == "https://gpu-laptop.local:8443/v1/dictate/pair" && r.headers["Authorization"] == nil)
        let body = try #require(try JSONSerialization.jsonObject(with: r.body) as? [String: Any])
        #expect(body["code"] as? String == "ABCD-EFG2")
        let dev = try #require(body["device"] as? [String: Any])
        #expect(dev["name"] as? String == "Studio Mac" && dev["client"] as? String == "mac/0.1.0")
    }

    @Test func pairingAgainstTheFakeApp() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        let c = PairingClient(appURL: url)
        let r = await c.pair(code: "abcd efg2", deviceName: "Studio Mac", clientVersion: "0.1.0")
        let key = try r.get()
        #expect(key.key == "wak_k3x9test0123456789abcdef" && key.keyID == "key-1" && key.scopes == ["v1"])
        #expect(key.name == "Whisper Dictate — Studio Mac" && key.appVersion == "0.9.0")
        #expect(app.requests(path: "/v1/dictate/pair").count == 1)
        // A wrong code the server refuses.
        let bad = await c.pair(code: "ZZZZ-ZZZ2", deviceName: "Studio Mac", clientVersion: "0.1.0")
        #expect(bad == .failure(.badCode))
        // Not a code at all: nothing is sent.
        #expect(await c.pair(code: "hello", deviceName: "Mac", clientVersion: "1") == .failure(.malformedCode))
        #expect(app.requests(path: "/v1/dictate/pair").count == 2)
    }

    @Test func everyServerAnswerHasItsOwnSentence() {
        func f(_ status: Int, _ body: String = "{}", _ headers: [String: String] = [:]) -> PairingFailure? {
            if case let .failure(e) = PairingClient.classify(json(status, body, headers: headers)) { return e }
            return nil
        }
        #expect(f(401, #"{"error": {"code": "bad_code"}}"#) == .badCode)
        #expect(f(409, #"{"error": {"code": "code_used"}}"#) == .codeUsed)
        #expect(f(409, #"{"error": {"code": "too_many_keys"}}"#) == .keyLimit(""))
        #expect(f(422) == .badDevice)
        #expect(f(429, "{}", ["Retry-After": "30"]) == .tooManyTries(retryAfter: 30))
        #expect(f(404) == .unsupported && f(405) == .unsupported)
        #expect(f(500, #"{"detail": "boom"}"#) == .http(500, "boom"))
        #expect(f(201, "{}") == .badReply)
        #expect(PairingFailure.badCode.message == "That code didn't work — it may have expired, or the server restarted since it was made. Make a new code in the console.")
        #expect(PairingFailure.codeUsed.message == "That code was already used. Make a new code in the console.")
        #expect(PairingFailure.tooManyTries(retryAfter: 30).message == "Too many tries — wait 30 s, then try again.")
    }

    @Test func aCertificateStopDoesNotUseUpTheCode() async {
        let store = TrustStore()
        let origin = "https://gpu-laptop.local:8443"
        let inner = FakeTransport(routes: [:])
        let tls = TLSGateTransport(inner: inner, trust: store, presented: TLSVectors.a)
        let r = await PairingClient(appURL: origin, transport: tls).pair(code: "ABCD-EFG2", deviceName: "Mac", clientVersion: "1")
        guard case let .failure(.certificate(issue)) = r, case let .untrusted(a) = issue else { Issue.record("\(r)"); return }
        #expect(a.origin == origin && inner.requests.isEmpty, "the code never left")
    }

    @Test func unpairRevokesTheKeyOnTheServer() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        let c = PairingClient(appURL: url)
        let key = try await c.pair(code: "ABCD-EFG2", deviceName: "Mac", clientVersion: "1").get().key
        #expect(app.script.acceptedKeys.contains(key))
        #expect(await c.unpair(key: key) == .revoked)
        let del = try #require(app.requests(path: "/v1/dictate/pair").last)
        #expect(del.method == "DELETE" && del.headers["authorization"] == "Bearer \(key)")
        #expect(!app.script.acceptedKeys.contains(key))
        #expect(await c.unpair(key: key) == .alreadyGone, "a second time: 401, already revoked")
        app.update { $0.unpairDeadKeyStatus = 410 }
        #expect(await c.unpair(key: key) == .alreadyGone, "an open server: 410 already_revoked")
        app.stop()
        if case .notReached = await c.unpair(key: key) {} else { Issue.record("an offline server is not reached") }
    }
}
