// P8.1 item 6 (remote server), the logic the Server page, the menu, the pill and Test draw: the connection monitor's
// 401 stop-polling timing (injectable clock), the certificate states, the Test runner's five ordered checks, the
// ServerSettings flows (address rules, pairing, Keychain vs dictate.conf, Unpair, certificate prompts), the menu / header
// / pill words for a remote, and Clean up read-only with a key. Network only to the in-process FakeApp on 127.0.0.1
// (a remote-looking address is mapped onto it); secrets go to a MemorySecretStore, never the login keychain.
import DictateCore
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

final class StepClock: TakeClock, @unchecked Sendable {
    private let lock = NSLock()
    private var t: Double
    init(_ start: Double = 1000) { t = start }
    func now() -> Double { lock.withLock { t } }
    func advance(_ s: Double) { lock.withLock { t += s } }
}

/// Counts requests, answers from a closure, and moves a clock by `latency` per request (so Test shows `· 42 ms`).
final class CountingTransport: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    private var _requests: [HTTPRequest] = []
    private var _answer: @Sendable (HTTPRequest) -> Result<HTTPResponse, TransportError>
    let clock: StepClock?
    let latency: Double
    init(clock: StepClock? = nil, latency: Double = 0, _ answer: @escaping @Sendable (HTTPRequest) -> Result<HTTPResponse, TransportError>) {
        self.clock = clock
        self.latency = latency
        _answer = answer
    }
    var requests: [HTTPRequest] { lock.withLock { _requests } }
    var count: Int { requests.count }
    func requests(_ path: String) -> [HTTPRequest] { requests.filter { $0.url.path == path } }
    func answer(_ a: @escaping @Sendable (HTTPRequest) -> Result<HTTPResponse, TransportError>) { lock.withLock { _answer = a } }
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        let a: @Sendable (HTTPRequest) -> Result<HTTPResponse, TransportError> = lock.withLock { _requests.append(request); return _answer }
        clock?.advance(latency)
        switch a(request) {
        case let .success(r): return r
        case let .failure(e): throw e
        }
    }
}

private func okBody(_ body: String) -> Result<HTTPResponse, TransportError> { .success(HTTPResponse(status: 200, body: Data(body.utf8))) }
private func httpStatus(_ code: Int) -> Result<HTTPResponse, TransportError> { .success(HTTPResponse(status: code)) }

private func scratchConf(_ text: String = "APP_URL=http://127.0.0.1:9000\n") -> (path: String, cleanup: () -> Void) {
    let dir = NSTemporaryDirectory() + "dictate-remote-ui-\(UUID().uuidString)"
    try! FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
    let path = dir + "/dictate.conf"
    FileManager.default.createFile(atPath: path, contents: Data(text.utf8), attributes: [.posixPermissions: 0o600])
    return (path, { try? FileManager.default.removeItem(atPath: dir) })
}

private let remoteHTTP = "http://gpu-laptop.local:9000"
private let remoteHTTPS = "https://gpu-laptop.local:8443"

// MARK: the monitor

@MainActor @Suite("remote server: 401 stops the polling", .serialized)
struct SignInRefusedPollingTests {
    func monitor(_ t: any HTTPTransport, clock: StepClock, sleep: (@Sendable (Double) async -> Void)? = nil) -> ConnectionMonitor {
        var cfg = DictateConfig()
        cfg.appURL = remoteHTTP
        cfg.password = "wak_revoked_key_12345"
        return ConnectionMonitor(config: { cfg }, transport: t, clock: clock, onlineInterval: 30, offlineInterval: 10,
                                 refusedRetryAfter: 300,
                                 secrets: MemorySecretStore(secrets: [remoteHTTP: StoredSecret(value: "wak_revoked_key_12345")]),
                                 sleep: sleep)
    }

    @Test func aRefusedSignInIsNotAskedAgainForFiveMinutes() async {
        let clock = StepClock()
        let t = CountingTransport { _ in httpStatus(401) }
        let m = monitor(t, clock: clock)
        #expect(await m.tick() == true)
        #expect(m.state == .signInRefused && t.count >= 1)
        let after = t.count
        clock.advance(10)                                       // the offline poll interval
        #expect(await m.tick() == false && t.count == after, "10 s later: nothing is sent")
        clock.advance(280)                                      // 290 s since the refusal
        #expect(await m.tick() == false && t.count == after && m.skippedWhileRefused == 2)
        clock.advance(11)                                       // 301 s
        #expect(await m.tick() == true && t.count > after, "after 5 minutes it asks once")
        #expect(m.state == .signInRefused)
        let again = t.count
        clock.advance(100)
        #expect(await m.tick() == false && t.count == again, "a repeated 401 starts the 5 minutes again")
    }

    @Test func theBackgroundLoopSendsOneRequestWhileRefused() async {
        let clock = StepClock()
        let t = CountingTransport { _ in httpStatus(401) }
        let slept = LockedBox<Int>(0)
        let m = monitor(t, clock: clock) { _ in
            slept.mutate { $0 += 1 }
            if slept.value > 40 { try? await Task.sleep(nanoseconds: 5_000_000_000) } else { await Task.yield() }
        }
        m.start()
        for _ in 0..<500 where slept.value < 40 { try? await Task.sleep(nanoseconds: 4_000_000) }
        m.stop()
        #expect(slept.value >= 40, "the loop kept ticking")
        #expect(t.count == 1, "…but sent one request (the one that was refused): \(t.count)")
        #expect(m.skippedWhileRefused >= 30)
    }

    @Test func testSettingsChangeAndATakeAskAgainAtOnce() async {
        let clock = StepClock()
        let t = CountingTransport { _ in httpStatus(401) }
        let m = monitor(t, clock: clock)
        await m.check()
        let n = t.count
        await m.check()                                         // Test: always asks
        #expect(t.count == n + 1)
        m.configChanged()                                       // a Settings change: asks, and the refused wait is gone
        for _ in 0..<200 where t.count < n + 2 { try? await Task.sleep(nanoseconds: 5_000_000) }
        #expect(t.count == n + 2)
        // A take that works asks too (the header's model and latency).
        t.answer { _ in okBody(FakeApp.stateJSON(via: "key")) }
        m.observe(.pasted)
        for _ in 0..<200 where !m.state.isConnected { try? await Task.sleep(nanoseconds: 5_000_000) }
        #expect(m.state.isConnected && m.server?.via == .key)
    }

    @Test func aTakeThatGets401KeepsItsAudioAndDoesNotRetry() {
        let e = DictateError.wrongPassword(configPath: "")
        #expect(e.keepsAudio && e.outcome == "wrong-password")
        let clock = StepClock()
        let t = CountingTransport { _ in httpStatus(200) }
        let m = monitor(t, clock: clock)
        m.observe(.failed(e))
        #expect(m.state == .signInRefused && t.count == 0, "the take's 401 flips the state at once; nothing is re-sent")
    }

    @Test func testReportsA401ToTheMonitor() async {
        let clock = StepClock()
        let t = CountingTransport { _ in httpStatus(401) }
        let m = monitor(t, clock: clock)
        var cfg = DictateConfig()
        cfg.appURL = remoteHTTP
        cfg.password = "wak_revoked_key_12345"
        let runner = ServerTestRunner(config: { cfg }, transport: t, secrets: MemorySecretStore(), trust: TrustStore(), clock: clock)
        runner.onSignInRefused = { m.noteSignInRefused() }
        await runner.run()
        #expect(m.state == .signInRefused)
        let n = t.count
        clock.advance(60)
        #expect(await m.tick() == false && t.count == n, "no background poll after Test saw the 401")
    }
}

@MainActor @Suite("remote server: certificate states in the monitor", .serialized)
struct CertificateMonitorTests {
    @Test func approveThenConnectedThenChangedWithNothingSent() async throws {
        StateSupport_reset()
        let app = FakeApp()
        app.update { $0.stateBody = FakeApp.stateJSON(via: "open") }
        let url = try await app.start()
        defer { app.stop() }
        let store = TrustStore()
        let tls = TLSGateTransport(inner: HostMapTransport(map: [remoteHTTPS: url]), trust: store, presented: TLSVectors_a)
        var cfg = DictateConfig()
        cfg.appURL = remoteHTTPS
        let m = ConnectionMonitor(config: { cfg }, transport: tls, secrets: MemorySecretStore())
        var served: [ServerState?] = []
        m.onServerState = { served.append($0) }
        await m.check()
        guard case let .approveCertificate(a) = m.state else { Issue.record("\(m.state)"); return }
        #expect(a.host == "gpu-laptop.local" && a.fingerprint.short.count == 39)
        #expect(app.requests.isEmpty, "first contact: nothing reached the app")
        store.approve(.untrusted(a))
        await m.check()
        #expect(m.state.isConnected && served.count == 1 && served[0]?.via == .open)
        tls.present(TLSVectors_b)
        await m.check()
        guard case let .certificateChanged(c) = m.state else { Issue.record("\(m.state)"); return }
        #expect(c.pinned == a.fingerprint && m.state.blocksSending)
        #expect(app.requests.count == 1, "only the one request made before the key changed")
    }
}

// MARK: Test

@MainActor @Suite("remote server: Test, five ordered checks", .serialized)
struct ServerTestRunnerTests {
    func run(url: String = remoteHTTP, pw: String = "", allow: String = "", app: FakeApp? = nil, serve: String? = nil,
             secrets: MemorySecretStore = MemorySecretStore(), trust: TrustStore = TrustStore(),
             transport custom: ((String) -> any HTTPTransport)? = nil, cfgChange: (inout DictateConfig) -> Void = { _ in },
             refused: LockedBox<Int>? = nil) async throws -> (ServerTestRunner, FakeApp) {
        StateSupport_reset()
        let fake = app ?? FakeApp()
        if let serve { fake.update { $0.stateBody = serve } }
        let base = try await fake.start()
        let clock = StepClock()
        let origin = ServerURL.origin(of: url)!
        let map = HostMapTransport(map: [origin: base])
        // A remote server's secret lives in the Keychain (review W3: the conf's PASSWORD never goes to another machine).
        if !pw.isEmpty, ServerURL.isRemote(url) { try secrets.setSecret(StoredSecret(value: pw), for: origin) }
        var cfg = DictateConfig()
        cfg.appURL = url
        cfg.password = pw
        cfg.allowPlainPassword = allow
        cfg.cleanup = .on
        cfg.preview = true
        cfgChange(&cfg)
        let transport = custom?(base) ?? LatencyTransport(inner: map, clock: clock, latency: 0.042)
        let r = ServerTestRunner(config: { cfg }, transport: transport, secrets: secrets, trust: trust, clock: clock)
        r.onSignInRefused = { refused?.mutate { $0 += 1 } }
        await r.run()
        return (r, fake)
    }

    func text(_ r: ServerTestRunner, _ c: TestLine.Check) -> String { r.lines.first { $0.check == c }!.text }
    func status(_ r: ServerTestRunner, _ c: TestLine.Check) -> TestLine.Status { r.lines.first { $0.check == c }!.status }

    @Test func everythingOkOverPlainHttpWithAKey() async throws {
        let app = FakeApp()
        app.update { $0.password = "console"; $0.acceptedKeys = ["wak_k3x9test0123"] }
        let (r, fake) = try await run(pw: "wak_k3x9test0123", app: app,
                                      serve: FakeApp.stateJSON(via: "key", keyName: "Whisper Dictate — Studio Mac", version: "0.9.0"))
        defer { fake.stop() }
        #expect(r.lines.map(\.status) == [.ok, .warn, .ok, .ok, .info])
        #expect(text(r, .reach) == "Reached gpu-laptop.local · 42 ms")
        #expect(text(r, .secureLink) == "Not encrypted (http)")
        #expect(text(r, .signIn) == "Signed in with key \"Whisper Dictate — Studio Mac\"")
        #expect(text(r, .server) == "Whisper ASR 0.9.0 · worker large-v3-turbo ready")
        #expect(text(r, .features) == "Vocabulary 2 terms · Clean-up on · Assistant on · Live words on")
        #expect(r.lines.map(\.glyph) == ["✓", "⚠", "✓", "✓", "ⓘ"] && r.failedCheck == nil && r.lastRun != nil)
        #expect(r.lines.map(\.title) == ["Reach", "Secure link", "Sign-in", "Server", "Features"])
    }

    @Test func loopbackAndOpenServerAndPasswordTexts() async throws {
        let (r, f1) = try await run(url: "http://127.0.0.1:9000", serve: FakeApp.stateJSON(via: "loopback"))
        defer { f1.stop() }
        #expect(text(r, .secureLink) == "This Mac · no encryption needed" && status(r, .secureLink) == .ok)
        #expect(text(r, .signIn) == "Open server (no sign-in needed)")
        let app = FakeApp()
        app.update { $0.password = "console" }
        let (p, f2) = try await run(pw: "console", allow: remoteHTTP, app: app, serve: FakeApp.stateJSON(via: "password"))
        defer { f2.stop() }
        #expect(text(p, .signIn) == "Signed in with the console password" && p.lines.allSatisfy { $0.status != .failed })
    }

    @Test func aRefusedKeyEndsTheRunAndTheRestIsSkipped() async throws {
        let app = FakeApp()
        app.update { $0.password = "console" }                      // the key is not accepted (revoked)
        let refused = LockedBox<Int>(0)
        let (r, f) = try await run(pw: "wak_revoked_key_12345", app: app, serve: FakeApp.stateJSON(), refused: refused)
        defer { f.stop() }
        #expect(r.lines.map(\.status) == [.ok, .warn, .failed, .skipped, .skipped])
        #expect(text(r, .signIn) == "The key was refused — it may have been revoked. Pair again.")
        #expect(r.lines.map(\.glyph) == ["✓", "⚠", "✕", "–", "–"] && r.failedCheck == .signIn)
        #expect(text(r, .server).isEmpty && text(r, .features).isEmpty, "only the failing check gets the fix sentence")
        #expect(refused.value == 1, "the monitor is told: stop polling")
    }

    @Test func aWrongPasswordAndNoCredentialHaveTheirOwnWords() async throws {
        let app = FakeApp()
        app.update { $0.password = "console" }
        let (r, f) = try await run(url: "http://127.0.0.1:9000", pw: "nope", app: app, serve: FakeApp.stateJSON())
        defer { f.stop() }
        #expect(text(r, .signIn) == "The password was refused — check it in Sign-in.")
        let app2 = FakeApp()
        app2.update { $0.password = "console" }
        let (n, f2) = try await run(app: app2, serve: FakeApp.stateJSON())
        defer { f2.stop() }
        #expect(text(n, .signIn) == "This server needs a key or the console password — pair this Mac.")
    }

    @Test func thePlainPasswordStopSendsNoPasswordAndOffersSendAnyway() async throws {
        let app = FakeApp()
        app.update { $0.password = "console" }
        let (r, f) = try await run(pw: "console", app: app, serve: FakeApp.stateJSON())
        defer { f.stop() }
        #expect(status(r, .signIn) == .failed && text(r, .signIn) == "This sends the console password unencrypted.")
        #expect(r.lines.first { $0.check == .signIn }!.fix == "Pair with a key instead, or send it anyway. Remembered for this server.")
        #expect(r.lines.first { $0.check == .signIn }!.offersSendAnyway)
        #expect(app.requests.allSatisfy { $0.header("authorization") == nil }, "the reach request went out WITHOUT the password")
    }

    @Test func unreachableEndsAtReach() async throws {
        let app = FakeApp()
        let (r, f) = try await run(url: "http://gpu-other.local:9000", app: app, transport: { _ in HostMapTransport(map: [:]) })   // nothing is mapped there
        defer { f.stop() }
        #expect(r.lines.map(\.status) == [.failed, .skipped, .skipped, .skipped, .skipped])
        #expect(text(r, .reach) == "Can't reach http://gpu-other.local:9000 — is the app running and this Mac on the same network?")
    }

    @Test func aCertificateStopEndsAtSecureLinkAndKeepsTheIssue() async throws {
        let store = TrustStore()
        let box = LockedBox<TLSGateTransport?>(nil)
        let (r, app) = try await run(url: remoteHTTPS, serve: FakeApp.stateJSON(), trust: store, transport: { base in
            let t = TLSGateTransport(inner: HostMapTransport(map: [remoteHTTPS: base]), trust: store, presented: TLSVectors_a)
            box.mutate { $0 = t }
            return t
        })
        defer { app.stop() }
        let tls = box.value!
        #expect(r.lines.map(\.status) == [.ok, .failed, .skipped, .skipped, .skipped])
        #expect(text(r, .secureLink) == "This server's certificate isn't trusted yet — review it first.")
        guard case .untrusted? = r.lines[1].certificate else { Issue.record("no issue on the line"); return }
        store.approve(r.lines[1].certificate!)
        await r.run()
        #expect(text(r, .secureLink) == "Encrypted · pinned certificate" && r.failedCheck == nil)
        tls.present(TLSVectors_b)
        await r.run()
        #expect(text(r, .secureLink) == "The certificate changed — not sending anything." && r.lines.map(\.status) == [.ok, .failed, .skipped, .skipped, .skipped])
        #expect(tls.requestsSent == 1 + 0, "the changed run sent nothing (one request was the run that worked)")
    }

    @Test func aCaVouchedCertificateIsTrustedNotPinned() async throws {
        let store = TrustStore()
        let (r, app) = try await run(url: remoteHTTPS, serve: FakeApp.stateJSON(via: "open"), trust: store, transport: { base in
            TLSGateTransport(inner: HostMapTransport(map: [remoteHTTPS: base]), trust: store, presented: TLSVectors_a, systemTrusted: true)
        })
        defer { app.stop() }
        #expect(text(r, .secureLink) == "Encrypted · trusted certificate")
    }

    @Test func aWorkerThatIsOfflineIsAnAmberWarningNotAFailure() async throws {
        let (r, f) = try await run(serve: FakeApp.stateJSON(via: "open", workerOnline: false))
        defer { f.stop() }
        #expect(status(r, .server) == .warn && text(r, .server) == "Server answered, but its worker is offline.")
        #expect(status(r, .features) == .info, "the run goes on to the features line")
        #expect(r.failedCheck == nil)
    }

    @Test func anOlderAppIsTestedThroughItsApiReads() async throws {
        let (r, f) = try await run()                                   // no state route: /api/health
        defer { f.stop() }
        #expect(r.failedCheck == nil && text(r, .server) == "Whisper ASR · worker large-v3-turbo ready")
        #expect(text(r, .features) == "Clean-up on · Assistant on · Live words on")
        #expect(f.requests(path: "/api/health").count == 1)
    }

    @Test func aServerErrorFailsTheServerCheck() async throws {
        let t = CountingTransport { _ in httpStatus(500) }
        let (r, f) = try await run(transport: { _ in t })
        defer { f.stop() }
        #expect(r.lines.map(\.status) == [.ok, .warn, .ok, .failed, .skipped])
        #expect(text(r, .server) == "The server answered HTTP 500.")
    }

    @Test func tooManyWrongAttemptsFailTheSignInCheckWithTheWait() async throws {
        let t = CountingTransport { _ in .success(HTTPResponse(status: 429, headers: ["Retry-After": "45"])) }
        let (r, f) = try await run(transport: { _ in t })
        defer { f.stop() }
        #expect(status(r, .signIn) == .failed && text(r, .signIn) == "The server is refusing this Mac for now (too many wrong attempts) — try again in 45 s.")
    }

    @Test func eachLineAppearsAsItFinishes() async {
        StateSupport_reset()
        let gate = AsyncGate()
        let t = GatedStateTransport(gate: gate, body: FakeApp.stateJSON(via: "open"))
        var cfg = DictateConfig()
        cfg.appURL = remoteHTTP
        let r = ServerTestRunner(config: { cfg }, transport: t, secrets: MemorySecretStore(), trust: TrustStore())
        #expect(r.lines.allSatisfy { $0.status == .pending })
        let run = Task { await r.run() }
        for _ in 0..<400 where r.lines[0].status != .running { try? await Task.sleep(nanoseconds: 2_000_000) }
        #expect(r.running && r.lines.map(\.status) == [.running, .pending, .pending, .pending, .pending], "the first check is running, the others wait")
        gate.open()
        await run.value
        #expect(!r.running && r.lines.map(\.status) == [.ok, .warn, .ok, .ok, .info])
    }
}

/// Moves a clock per request (a latency), then forwards.
final class LatencyTransport: HTTPTransport, @unchecked Sendable {
    let inner: any HTTPTransport
    let clock: StepClock
    let latency: Double
    init(inner: any HTTPTransport, clock: StepClock, latency: Double) { self.inner = inner; self.clock = clock; self.latency = latency }
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        clock.advance(latency)
        let r = try await inner.send(request)
        clock.advance(0)
        return r
    }
}

final class AsyncGate: @unchecked Sendable {
    private let lock = NSLock()
    private var cont: CheckedContinuation<Void, Never>?
    private var opened = false
    func wait() async {
        await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
            let now = lock.withLock { () -> Bool in if opened { return true }; cont = c; return false }
            if now { c.resume() }
        }
    }
    func open() { lock.withLock { opened = true; let c = cont; cont = nil; return c }?.resume() }
}

final class GatedStateTransport: HTTPTransport, @unchecked Sendable {
    let gate: AsyncGate
    let body: String
    init(gate: AsyncGate, body: String) { self.gate = gate; self.body = body }
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        await gate.wait()
        return HTTPResponse(status: 200, body: Data(body.utf8))
    }
}

// MARK: Settings → Server

@MainActor @Suite("remote server: Settings → Server logic", .serialized)
struct ServerSettingsTests {
    struct Rig {
        let settings: SettingsModel
        let server: ServerSettings
        let secrets: MemorySecretStore
        let trust: TrustStore
        let app: FakeApp
        let conf: String
        let cleanup: () -> Void
        let changed: LockedBox<Int>
        let map: HostMapTransport
        let transport: any HTTPTransport

        var confText: String { (try? String(contentsOfFile: conf, encoding: .utf8)) ?? "" }
        func stop() { app.stop(); cleanup() }
    }

    func rig(url: String, confExtra: String = "", presented: Data? = nil, systemTrusted: Bool = false,
             app custom: FakeApp? = nil) async throws -> Rig {
        StateSupport_reset()
        let app = custom ?? FakeApp()
        let base = try await app.start()
        let (path, cleanup) = scratchConf("APP_URL=\(url)\n\(confExtra)")
        let settings = SettingsModel(path: path)
        let secrets = MemorySecretStore()
        let trust = TrustStore()
        let map = HostMapTransport(map: Dictionary([ServerURL.origin(of: url)!, remoteHTTP, remoteHTTPS].map { ($0, base) }, uniquingKeysWith: { a, _ in a }))
        let transport: any HTTPTransport = presented.map { TLSGateTransport(inner: map, trust: trust, presented: $0, systemTrusted: systemTrusted) } ?? map
        let changed = LockedBox<Int>(0)
        let server = ServerSettings(settings: settings, secrets: secrets, trust: trust, transport: transport,
                                    computerName: { "Studio Mac" }, clientVersion: "0.1.0")
        server.onChanged = { changed.mutate { $0 += 1 } }
        return Rig(settings: settings, server: server, secrets: secrets, trust: trust, app: app, conf: path, cleanup: cleanup,
                   changed: changed, map: map, transport: transport)
    }

    @Test func theAddressRulesAreLiveAndACommitRefusesARealDomain() async throws {
        let r = try await rig(url: "http://127.0.0.1:9000")
        defer { r.stop() }
        r.server.urlEdited("http://gpu-laptop.local:9000")
        #expect(r.server.urlVerdict == .warn(ServerURL.plainWarning))
        r.server.urlEdited("http://127.0.0.1:9000")
        #expect(r.server.urlVerdict == .allow)
        #expect(r.server.commitURL("http://app.example.org:9000") == false)
        #expect(r.server.urlError == "Use https:// for a domain name (macOS blocks plain http).")
        #expect(r.settings.saved.appURL == "http://127.0.0.1:9000" && !r.confText.contains("app.example.org"), "not saved")
        #expect(r.server.commitURL("http://gpu-laptop.local:9000") == true && r.server.urlError == nil)
        #expect(r.settings.saved.appURL == "http://gpu-laptop.local:9000" && r.server.urlVerdict == .warn(ServerURL.plainWarning))
        #expect(r.settings.saved.auth == .keychain, "a remote server's secret lives in the Keychain")
        #expect(SettingsModel.checkAppURL("http://app.example.org") == ServerURL.domainRefusal)
    }

    @Test func switchingTheOriginKeepsTheOldItemAndPinAndNeverCarriesACredential() async throws {
        let r = try await rig(url: remoteHTTPS, confExtra: "PASSWORD=local-console-pw\n")
        defer { r.stop() }
        try r.secrets.setSecret(StoredSecret(value: "wak_for_the_laptop_1234"), for: remoteHTTPS)
        r.trust.load(pin: TLSVectors_fp(TLSVectors_a), for: remoteHTTPS)
        r.settings.updateServer { $0.tlsPin = TLSVectors_fp(TLSVectors_a).pin; $0.auth = .keychain }
        r.server.refresh()
        #expect(r.server.mode == .signedIn(kind: .key, device: nil, prefix: "wak_for_…"))
        #expect(r.server.certificateRow == .pinned(TLSVectors_fp(TLSVectors_a)))
        // To another server: no pin, no key — the laptop's key is NOT sent to the new address.
        #expect(r.server.commitURL("https://192.168.1.50:8443"))
        #expect(r.settings.saved.tlsPin == "" && r.server.mode == .signedOut && r.settings.saved.auth == .keychain)
        #expect(AppClient(config: r.settings.saved, secrets: r.secrets).password == "")
        #expect(try r.secrets.secret(for: remoteHTTPS)?.value == "wak_for_the_laptop_1234", "the old origin's item stays")
        #expect(try r.secrets.pin(for: remoteHTTPS) == TLSVectors_fp(TLSVectors_a), "…and a copy of its pin")
        // Back: key and pin are found again, for free.
        #expect(r.server.commitURL(remoteHTTPS))
        #expect(r.settings.saved.tlsPin == TLSVectors_fp(TLSVectors_a).pin && r.trust.pin(for: remoteHTTPS) == TLSVectors_fp(TLSVectors_a))
        #expect(r.server.mode == .signedIn(kind: .key, device: nil, prefix: "wak_for_…"))
        // To this Mac's own server: dictate.conf again, and the local password is untouched.
        #expect(r.server.commitURL("http://127.0.0.1:9000"))
        #expect(r.settings.saved.auth == .conf && r.settings.saved.password == "local-console-pw")
        #expect(r.changed.value >= 3)
    }

    @Test func pairingStoresTheKeyInTheKeychainNotInTheConf() async throws {
        let r = try await rig(url: remoteHTTP)
        defer { r.stop() }
        r.server.beginPairing()
        #expect(r.server.mode == .enteringCode)
        #expect(r.server.codeEdited("abcdefg2") == "ABCD-EFG2")
        await r.server.pair(code: "abcd-efg2")
        #expect(r.server.mode == .signedIn(kind: .key, device: "Studio Mac", prefix: "wak_k3x9…") && r.server.pairError == nil)
        let stored = try #require(try r.secrets.secret(for: remoteHTTP))
        #expect(stored.value == "wak_k3x9test0123456789abcdef" && stored.device == "Studio Mac" && stored.keyID == "key-1")
        #expect(r.settings.saved.auth == .keychain && r.settings.saved.password == "")
        #expect(!r.confText.contains("wak_"), "the key is never written to dictate.conf")
        #expect(r.confText.contains("AUTH=keychain"))
        #expect(r.changed.value >= 1)
        let req = try #require(r.app.requests(path: "/v1/dictate/pair").first)
        #expect((req.json?["device"] as? [String: Any])?["client"] as? String == "mac/0.1.0")
    }

    @Test func pairingWithAWrongOrUsedCodeSaysSo() async throws {
        let app = FakeApp()
        app.update { $0.pairStatus = 409 }
        let r = try await rig(url: remoteHTTP, app: app)
        defer { r.stop() }
        r.server.beginPairing()
        await r.server.pair(code: "ABCD-EFG2")
        #expect(r.server.mode == .enteringCode && r.server.pairError == PairingFailure.codeAlreadyUsed)
        app.update { $0.pairStatus = 401 }
        await r.server.pair(code: "ABCD-EFG2")
        #expect(r.server.pairError == PairingFailure.codeDidNotWork)
        await r.server.pair(code: "nonsense")
        #expect(r.server.pairError == "A code looks like ABCD-EFG2 — check the characters.")
        #expect(try r.secrets.secret(for: remoteHTTP) == nil && r.settings.saved.auth == .conf, "nothing stored, nothing changed")
        r.server.cancelEntry()
        #expect(r.server.mode == .signedOut && r.server.pairError == nil)
    }

    @Test func thisMacsOwnServerKeepsItsSecretInTheConf() async throws {
        let r = try await rig(url: "http://127.0.0.1:9000")
        defer { r.stop() }
        #expect(r.server.savePassword("console-pw") && r.settings.saved.password == "console-pw" && r.settings.saved.auth == .conf)
        #expect(try r.secrets.secret(for: "http://127.0.0.1:9000") == nil && r.confText.contains("PASSWORD=console-pw"))
        #expect(r.server.mode == .signedIn(kind: .password, device: nil, prefix: nil))
        await r.server.unpair()
        #expect(r.settings.saved.password == "" && r.server.mode == .signedOut && r.server.unpairNote == "Signed out.")
    }

    @Test func aPastedKeyAndAPasswordForARemoteServerGoToTheKeychain() async throws {
        let r = try await rig(url: remoteHTTP)
        defer { r.stop() }
        #expect(r.server.saveKey("password123") == false && r.server.credentialError == "That doesn't look like a key — keys start with wak_.")
        #expect(r.server.saveKey("  wak_pasted_key_abcdef12  ") && r.server.credentialError == nil)
        #expect(try r.secrets.secret(for: remoteHTTP)?.value == "wak_pasted_key_abcdef12" && !r.confText.contains("wak_"))
        #expect(r.server.mode == .signedIn(kind: .key, device: nil, prefix: "wak_past…"))
        #expect(r.server.savePassword("console-pw"))
        #expect(try r.secrets.secret(for: remoteHTTP)?.value == "console-pw" && !r.confText.contains("console-pw"))
        #expect(r.server.savePassword("") == false && r.server.savePassword("a\nb") == false)
    }

    @Test func unpairRevokesOnTheServerThenDeletesTheItem() async throws {
        let r = try await rig(url: remoteHTTP)
        defer { r.stop() }
        await r.server.pair(code: "ABCD-EFG2")
        #expect(r.app.script.acceptedKeys.count == 1)
        await r.server.unpair()
        #expect(r.app.script.acceptedKeys.isEmpty, "the key revoked itself on the server")
        #expect(try r.secrets.secret(for: remoteHTTP) == nil && r.server.mode == .signedOut)
        #expect(r.server.unpairNote == "Unpaired — the key was revoked on the server.")
        let del = try #require(r.app.requests(path: "/v1/dictate/pair").last)
        #expect(del.method == "DELETE" && del.header("authorization") == "Bearer wak_k3x9test0123456789abcdef")
    }

    @Test func unpairOfAKeyTheOpenServerAlreadyRemovedSaysSo() async throws {
        let r = try await rig(url: remoteHTTP)
        defer { r.stop() }
        await r.server.pair(code: "ABCD-EFG2")
        r.app.update { $0.acceptedKeys = []; $0.unpairDeadKeyStatus = 410 }       // revoked and purged in the console
        await r.server.unpair()
        #expect(try r.secrets.secret(for: remoteHTTP) == nil && r.server.mode == .signedOut)
        #expect(r.server.unpairNote == "Already removed on the server.")
    }

    @Test func unpairWhenTheServerIsGoneStillDeletesTheItem() async throws {
        let r = try await rig(url: remoteHTTP)
        defer { r.cleanup() }
        await r.server.pair(code: "ABCD-EFG2")
        r.app.stop()
        await r.server.unpair()
        #expect(try r.secrets.secret(for: remoteHTTP) == nil && r.server.mode == .signedOut)
        #expect(r.server.unpairNote?.hasPrefix("Unpaired here, but the server couldn't be reached") == true)
        #expect(r.server.unpairNote?.hasSuffix("revoke the key in the console too.") == true)
    }

    @Test func aKeychainThatRefusesLeavesTheSignInAsItWas() async throws {
        let r = try await rig(url: remoteHTTP)
        defer { r.stop() }
        r.secrets.failWith = SecretStoreError(status: -128, description: "User canceled")
        #expect(r.server.saveKey("wak_pasted_key_abcdef12") == false)
        #expect(r.server.credentialError == "Couldn't save to the Keychain: User canceled")
        r.secrets.failWith = nil
        #expect(try r.secrets.secret(for: remoteHTTP) == nil)
    }

    @Test func sendAnywayIsRememberedPerOrigin() async throws {
        let r = try await rig(url: remoteHTTP)
        defer { r.stop() }
        r.server.sendPasswordAnyway()
        #expect(r.settings.saved.allowPlainPassword == remoteHTTP && r.confText.contains("ALLOW_PLAIN_PASSWORD"))
        #expect(r.server.commitURL("http://192.168.1.50:9000"))
        #expect(r.settings.saved.allowPlainPassword == "", "another origin does not inherit it")
    }

    @Test func firstContactWithAnHttpsServerAsksThenPairsWithTheSameCode() async throws {
        let r = try await rig(url: remoteHTTPS, presented: TLSVectors_a)
        defer { r.stop() }
        #expect(r.server.certificateRow == .notChecked)
        await r.server.pair(code: "ABCD-EFG2")
        #expect(r.server.mode == .pairing, "waiting for the owner")
        let prompt = try #require(r.server.certificatePrompt)
        #expect(prompt.kind == .firstContact && prompt.title == "First connection to gpu-laptop.local")
        #expect(prompt.trustTitle == "Trust This Server" && prompt.cancelTitle == "Cancel")
        #expect(prompt.fingerprint == TLSVectors_fp(TLSVectors_a).shortLines && prompt.issuedTo == "rsa.test.invalid" && prompt.validUntil != nil)
        #expect(r.app.requests.isEmpty, "the code and everything else stayed here")
        if case .notTrustedYet = r.server.certificateRow {} else { Issue.record("\(r.server.certificateRow)") }
        await r.server.trustCertificate()
        #expect(r.server.certificatePrompt == nil && r.server.mode == .signedIn(kind: .key, device: "Studio Mac", prefix: "wak_k3x9…"))
        #expect(r.trust.pin(for: remoteHTTPS) == TLSVectors_fp(TLSVectors_a))
        #expect(r.settings.saved.tlsPin == TLSVectors_fp(TLSVectors_a).pin && r.confText.contains("TLS_PIN"))
        #expect(try r.secrets.pin(for: remoteHTTPS) == TLSVectors_fp(TLSVectors_a), "a copy in the Keychain, for switching back")
        #expect(r.server.certificateRow == .pinned(TLSVectors_fp(TLSVectors_a)) && r.server.certificateRow.text == "Pinned · \(TLSVectors_fp(TLSVectors_a).row)")
        #expect(try r.secrets.secret(for: remoteHTTPS)?.value == "wak_k3x9test0123456789abcdef")
    }

    @Test func cancellingTheCertificateWindowStopsThePairing() async throws {
        let r = try await rig(url: remoteHTTPS, presented: TLSVectors_a)
        defer { r.stop() }
        await r.server.pair(code: "ABCD-EFG2")
        r.server.dismissCertificate()
        #expect(r.server.mode == .enteringCode && r.server.pairError == "Pairing stopped — the server's certificate wasn't trusted.")
        #expect(r.trust.pin(for: remoteHTTPS) == nil && r.app.requests.isEmpty)
    }

    @Test func aChangedCertificateNeedsAnExplicitSecondStep() async throws {
        let r = try await rig(url: remoteHTTPS, confExtra: "TLS_PIN=\(TLSVectors_fp(TLSVectors_a).pin)\nAUTH=keychain\n", presented: TLSVectors_b)
        defer { r.stop() }
        r.trust.apply(config: r.settings.saved)
        try r.secrets.setSecret(StoredSecret(value: "wak_secret_not_to_leak_1"), for: remoteHTTPS)
        r.server.refresh()
        let client = AppClient(config: r.settings.saved, transport: r.transport, secrets: r.secrets)
        let a = await client.transcribeTake(Data(repeating: 1, count: 3000))
        guard case let .failure(e) = a.text, let issue = e.certificateIssue, case .changed = issue else { Issue.record("\(a.text)"); return }
        #expect(r.app.requests.isEmpty, "no audio, text or secret reached the server")
        r.server.certificateSeen(issue)
        let prompt = try #require(r.server.certificatePrompt)
        #expect(prompt.kind == .changed && prompt.title == "The certificate of gpu-laptop.local changed")
        #expect(prompt.cancelTitle == "Keep Blocked" && prompt.trustTitle == "Trust the New Certificate…")
        #expect(prompt.pinned == TLSVectors_fp(TLSVectors_a).shortLines && prompt.fingerprint == TLSVectors_fp(TLSVectors_b).shortLines)
        #expect(prompt.confirmTitle != nil && prompt.confirmMessage != nil, "a second confirm follows")
        if case .changed = r.server.certificateRow {} else { Issue.record("\(r.server.certificateRow)") }
        r.server.dismissCertificate()                                      // Keep Blocked
        #expect(r.trust.pin(for: remoteHTTPS) == TLSVectors_fp(TLSVectors_a) && r.settings.saved.tlsPin == TLSVectors_fp(TLSVectors_a).pin)
        await r.server.trustCertificate()                                  // the second confirm said yes
        #expect(r.trust.pin(for: remoteHTTPS) == TLSVectors_fp(TLSVectors_b) && r.settings.saved.tlsPin == TLSVectors_fp(TLSVectors_b).pin)
    }

    @Test func forgetAPinnedCertificate() async throws {
        let r = try await rig(url: remoteHTTPS, confExtra: "TLS_PIN=\(TLSVectors_fp(TLSVectors_a).pin)\n")
        defer { r.stop() }
        r.trust.apply(config: r.settings.saved)
        r.server.refresh()
        #expect(r.server.certificateRow.buttonTitle == "Forget")
        r.server.forgetCertificate()
        #expect(r.trust.pin(for: remoteHTTPS) == nil && r.settings.saved.tlsPin == "" && r.server.certificateRow == .notChecked)
        #expect(try r.secrets.pin(for: remoteHTTPS) == nil)
    }

    /// Trust and Forget tell the app (`onChanged`), which — as AppDelegate wires it — has the ConnectionMonitor ask again
    /// right away, so Take.startGate never reads a connection state up to 10 s stale after the owner's answer.
    @Test func trustAndForgetMakeTheConnectionMonitorAskAgainNow() async throws {
        let r = try await rig(url: remoteHTTPS, presented: TLSVectors_a)
        defer { r.stop() }
        let t = CountingTransport { _ in okBody(#"{"ok":true}"#) }
        let monitor = ConnectionMonitor(config: { r.settings.saved }, transport: t, secrets: MemorySecretStore(),
                                        sleep: { _ in })
        r.server.onChanged = { [changed = r.changed] in
            changed.mutate { $0 += 1 }
            monitor.configChanged()                                        // AppDelegate: server.onChanged → configChanged()
        }
        func waitForChecks(_ n: Int) async {
            for _ in 0..<200 where monitor.checks < n { try? await Task.sleep(nanoseconds: 5_000_000) }
        }
        await r.server.pair(code: "ABCD-EFG2")
        _ = try #require(r.server.certificatePrompt)
        let before = r.changed.value
        await r.server.trustCertificate()
        #expect(r.changed.value > before, "Trust This Server tells the app")
        await waitForChecks(1)
        #expect(monitor.checks >= 1 && t.count >= 1, "the monitor asked again right after Trust")
        let afterTrust = monitor.checks
        r.server.forgetCertificate()
        #expect(monitor.state == .checking, "Forget drops the old answer at once")
        await waitForChecks(afterTrust + 1)
        #expect(monitor.checks > afterTrust, "and the monitor asked again right after Forget")
        let dismissedBefore = r.changed.value
        r.server.dismissCertificate()
        #expect(r.changed.value == dismissedBefore, "Cancel / Keep Blocked changes nothing")
    }

    @Test func theCertificateRowHasItsFourStatesAndNoneForHttp() async throws {
        #expect(CertificateRow.hidden.text == "" && CertificateRow.trustedByCA.text == "Trusted certificate")
        #expect(CertificateRow.trustedByCA.tone == .ok && CertificateRow.hidden.buttonTitle == nil)
        let a = CertificateApproval(origin: remoteHTTPS, fingerprint: TLSVectors_fp(TLSVectors_a), subject: "x", notAfter: nil)
        #expect(CertificateRow.notTrustedYet(a).text == "Not trusted yet" && CertificateRow.notTrustedYet(a).tone == .warn
                && CertificateRow.notTrustedYet(a).buttonTitle == "Review…")
        let c = CertificateChange(origin: remoteHTTPS, pinned: TLSVectors_fp(TLSVectors_a), now: TLSVectors_fp(TLSVectors_b))
        #expect(CertificateRow.changed(c).text == "Changed" && CertificateRow.changed(c).tone == .error && CertificateRow.changed(c).buttonTitle == "Review…")
        let r = try await rig(url: "http://127.0.0.1:9000")
        defer { r.stop() }
        #expect(r.server.certificateRow == .hidden, "plain http: no Certificate row")
    }
}

// MARK: menu, header, pill

@MainActor @Suite("remote server: the words of the menu, header and pill")
struct RemoteWordsTests {
    let remote = "https://gpu-laptop.local:8443"
    func menu(_ c: ConnectionState, url: String = "https://gpu-laptop.local:8443", cred: CredentialKind = .key,
              phase: TakePhase = .idle) -> MenuContent {
        var i = MenuContent.Input()
        i.connection = c
        i.appURL = url
        i.credential = cred
        i.phase = phase
        return MenuContent.make(i)
    }
    let approval = CertificateApproval(origin: "https://gpu-laptop.local:8443", fingerprint: TLSVectors_fp(TLSVectors_a), subject: "x", notAfter: nil)
    let change = CertificateChange(origin: "https://gpu-laptop.local:8443", pinned: TLSVectors_fp(TLSVectors_a), now: TLSVectors_fp(TLSVectors_b))

    @Test func connectedRemoteShowsTheHostAndTheLatency() {
        let m = menu(.connected(model: "large-v3-turbo", milliseconds: 42))
        #expect(m.serverLine == "🔒 gpu-laptop.local · 42 ms" && m.consoleTitle == "Open Whisper ASR on gpu-laptop.local" && m.alert == nil)
        #expect(menu(.connected(model: "x", milliseconds: 9), url: "http://gpu-laptop.local:9000").serverLine == "gpu-laptop.local · 9 ms", "no lock for plain http")
        let local = menu(.connected(model: "x", milliseconds: 9), url: "http://127.0.0.1:9000", cred: .password)
        #expect(local.serverLine == nil && local.consoleTitle == "Open Whisper ASR", "this Mac's own server reads as today")
    }

    @Test func remoteOffline() {
        let m = menu(.unreachable)
        #expect(m.offline?.title == "Can't reach gpu-laptop.local" && m.offline?.detail == "Is it awake and on this network? Your takes are kept.")
        #expect(m.alert?.kind == .remoteOffline && m.alert?.actionTitle == "Try Again" && m.dictate.enabled == false)
        let local = menu(.unreachable, url: "http://127.0.0.1:9000", cred: .password)
        #expect(local.offline?.title == "Can't reach the app" && local.alert == nil)
    }

    @Test func signInRefusedSaysPairAgainForAKeyAndWrongPasswordForTheLocalPassword() {
        let key = menu(.signInRefused)
        #expect(key.alert?.title == "Sign-in refused — pair again" && key.alert?.actionTitle == "Pair Again…" && key.alert?.action == .openServerSettings)
        #expect(key.alert?.tone == .warn && key.dictate.enabled, "amber, and the keys still work (the take keeps its audio)")
        let pw = menu(.signInRefused, url: "http://127.0.0.1:9000", cred: .password)
        #expect(pw.alert?.title == "Wrong password" && pw.alert?.actionTitle == "Open Settings…")
    }

    @Test func certificateChangedDisablesStartAndApproveIsAmber() {
        let ch = menu(.certificateChanged(change))
        #expect(ch.alert?.title == "Server certificate changed" && ch.alert?.actionTitle == "Review Certificate…" && ch.alert?.tone == .error)
        #expect(ch.dictate.enabled == false && ch.translate.enabled == false && ch.alert?.disablesStart == true)
        let ap = menu(.approveCertificate(approval))
        #expect(ap.alert?.title == "Approve the server's certificate" && ap.alert?.tone == .warn && ap.dictate.enabled == true)
        #expect(menu(.passwordBlocked).alert?.title == "Password not sent")
    }

    @Test func menuBarIconAndBadge() {
        func kind(_ c: ConnectionState) -> StatusIconKind { StatusIconKind.kind(phase: .idle, mode: .dictate, connection: c) }
        #expect(kind(.unreachable) == .offline && kind(.certificateChanged(change)) == .offline && kind(.signInRefused) == .error)
        #expect(kind(.approveCertificate(approval)) == .error && kind(.connected(model: "", milliseconds: 1)) == .idle)
        #expect(StatusIconKind.badge(connection: .unreachable) == .red && StatusIconKind.badge(connection: .certificateChanged(change)) == .red)
        #expect(StatusIconKind.badge(connection: .signInRefused) == .amber && StatusIconKind.badge(connection: .approveCertificate(approval)) == .amber)
        #expect(StatusIconKind.badge(connection: .connected(model: "", milliseconds: 1)) == nil)
    }

    @Test func settingsChip() {
        func chip(_ c: ConnectionState, url: String = "https://gpu-laptop.local:8443", cred: CredentialKind = .key) -> StatusChip {
            var i = StatusHeader.Input()
            i.connection = c
            i.appURL = url
            i.credential = cred
            return StatusHeader.make(i).rows[0][0]
        }
        #expect(chip(.connected(model: "large-v3-turbo", milliseconds: 42)).text == "Connected · gpu-laptop.local · 42 ms")
        #expect(chip(.connected(model: "large-v3-turbo", milliseconds: 96), url: "http://127.0.0.1:9000", cred: .password).text == "Connected · large-v3-turbo · 96 ms")
        #expect(chip(.signInRefused).text == "Sign-in refused" && chip(.signInRefused).tone == .error)
        #expect(chip(.signInRefused, url: "http://127.0.0.1:9000", cred: .password).text == "Wrong password")
        #expect(chip(.certificateChanged(change)).text == "Certificate changed" && chip(.approveCertificate(approval)).tone == .warn)
        var i = StatusHeader.Input()
        i.connection = .certificateChanged(change)
        #expect(StatusHeader.make(i).state == "Certificate changed")
    }

    @Test func pillTitlesForTheServerStates() {
        func pill(_ e: DictateError, url: String = "https://gpu-laptop.local:8443", cred: CredentialKind = .key) -> PillContent {
            var i = PillInput(phase: .failed(e))
            i.appURL = url
            i.credential = cred
            return PillContent.make(i)
        }
        let off = pill(.unreachable(appURL: "https://gpu-laptop.local:8443", detail: "x"))
        #expect(off.title == "Can't reach gpu-laptop.local" && off.subtitle == "audio kept — Retry when it's back" && off.action == .retry && off.tone == .error)
        let refused = pill(.wrongPassword(configPath: ""))
        #expect(refused.title == "Sign-in refused" && refused.subtitle == "pair again in Settings → Server" && refused.action == .openServerSettings)
        #expect(refused.action?.label == "Open")
        let ch = pill(.certificateChanged(origin: "https://gpu-laptop.local:8443", pinned: TLSVectors_fp(TLSVectors_a), now: TLSVectors_fp(TLSVectors_b)))
        #expect(ch.title == "Certificate changed" && ch.subtitle == "nothing was sent · audio kept" && ch.action == .reviewCertificate && ch.tone == .error)
        #expect(ch.action?.label == "Review")
        let first = pill(.untrustedCertificate(origin: "https://gpu-laptop.local:8443", spki: TLSVectors_fp(TLSVectors_a), subject: "x", notAfter: nil))
        #expect(first.title == "Approve the server" && first.subtitle == "first connection — check its certificate" && first.tone == .normal)
        let blocked = pill(.plainPasswordBlocked(origin: "http://192.168.1.50:9000"), url: "http://192.168.1.50:9000", cred: .password)
        #expect(blocked.title == "Password not sent" && blocked.subtitle == "the link isn't encrypted · audio kept" && blocked.action == .openServerSettings)
        // This Mac's own server keeps today's words.
        let local = pill(.wrongPassword(configPath: ""), url: "http://127.0.0.1:9000", cred: .password)
        #expect(local.title == "Wrong password" && local.action == .openSettings(.server))
        #expect(pill(.unreachable(appURL: "", detail: ""), url: "http://127.0.0.1:9000", cred: .password).title == "Can't reach the app")
    }
}

// MARK: Clean up read-only with a key

@MainActor @Suite("remote server: Clean up with a key is read-only", .serialized)
struct CleanupReadOnlyTests {
    func rig(_ state: String?) async throws -> (FakeApp, DictateModel, CleanupInfoLoader) {
        StateSupport_reset()
        let app = FakeApp()
        app.update {
            $0.stateBody = state
            $0.textModelLists["lmstudio"] = #"{"source": "lmstudio", "running": true, "models": [{"id": "lfm3-1.7b"}], "loaded": []}"#
        }
        let url = try await app.start()
        var cfg = DictateConfig()
        cfg.appURL = url
        let m = DictateModel(settings: SettingsModel(path: NSTemporaryDirectory() + "none-\(UUID().uuidString)"))
        m.config = cfg
        let l = CleanupInfoLoader(model: m, client: { AppClient(config: cfg) })
        return (app, m, l)
    }

    @Test func aKeyReadsTheModelAndPolicyButNeverFetchesTheList() async throws {
        let (app, m, l) = try await rig(FakeApp.stateJSON(via: "key", keyName: "k", gpu: "always"))
        defer { app.stop() }
        l.page(visible: true)
        await l.refresh()?.value
        #expect(m.canChangeSettings == false && m.serverState?.via == .key)
        #expect(m.gpuPolicy == .always && m.textModel == .ready(model: "sample-text-model", source: "LM Studio"))
        await l.menuOpened()?.value
        await l.refreshList()?.value
        #expect(l.list("lmstudio") == nil && l.list("ollama") == nil)
        #expect(app.requests(path: "/api/textmodel/models").isEmpty, "the model list is not fetched with a key")
        #expect(app.requests(path: "/api/textmodel").isEmpty && app.requests(path: "/api/gpu-share").isEmpty, "read from the state route")
    }

    @Test func thePasswordOrAnOpenServerKeepsTodaysControls() async throws {
        let (app, m, l) = try await rig(FakeApp.stateJSON(via: "password"))
        defer { app.stop() }
        l.page(visible: true)
        await l.refresh()?.value
        #expect(m.canChangeSettings == true)
        await l.menuOpened()?.value
        #expect(app.requests(path: "/api/textmodel/models").count >= 1)
    }

    @Test func anOlderAppReadsTheApiRoutesAndKeepsTheControls() async throws {
        let (app, m, l) = try await rig(nil)
        defer { app.stop() }
        await l.refresh()?.value
        #expect(m.canChangeSettings == true && m.serverState == nil)
        #expect(m.gpuPolicy == .smart && app.requests(path: "/api/textmodel").count == 1)
    }
}

// MARK: shared fixtures

func StateSupport_reset() { DictateCoreTestHooks.resetStateMemory() }
let TLSVectors_a: Data = Data(base64Encoded: (try! TestVectors.cert("rsa2048_v3")))!
let TLSVectors_b: Data = Data(base64Encoded: (try! TestVectors.cert("ec_p256_v3")))!
func TLSVectors_fp(_ der: Data) -> TLSFingerprint { CertificateInfo.parse(der: der)!.fingerprint }

enum TestVectors {
    static func cert(_ name: String) throws -> String {
        let here = URL(fileURLWithPath: #filePath)     // …/dictate/mac/Tests/DictateUITests/RemoteServerUITests.swift
        let p = here.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("testdata/tls_pins.json")
        let d = try JSONSerialization.jsonObject(with: Data(contentsOf: p)) as! [String: Any]
        return ((d["vectors"] as! [[String: Any]]).first { $0["name"] as? String == name }!)["cert_der_b64"] as! String
    }
}

final class LockedBox<T: Sendable>: @unchecked Sendable {
    private let lock = NSLock()
    private var v: T
    init(_ v: T) { self.v = v }
    var value: T { lock.withLock { v } }
    func mutate(_ f: (inout T) -> Void) { lock.withLock { f(&v) } }
}
