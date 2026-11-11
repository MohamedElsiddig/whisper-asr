// P8.1 item 6 code-review fixes (core): C2 one shared secret store (a pairing / Unpair is seen by every reader), W1 no
// redirects, W2 the take's start gate, W3 a remote origin never gets the conf PASSWORD, W5 a pin change drops the
// transport's connections, S1 a CA-vouched origin that turns self-signed is a hard stop, S4 an old certificate issue
// never relabels a later failure, S5 a malformed-DER fuzz loop. Secrets in a throwaway keychain FILE or memory only.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

@Suite("review P77: one secret store (C2) and the conf PASSWORD (W3)")
struct ReviewSecretStoreTests {
    @Test func theLoginStoreIsOneObjectAndIsOffInTests() {
        #expect(KeychainStore.login === KeychainStore.login, "one store, one cache for the whole run")
        #expect(getenv(KeychainStore.noLoginKeychainEnv) != nil, "the runner turned the login keychain off")
        #expect(throws: SecretStoreError.self) { try KeychainStore.login.secret(for: "https://gpu-laptop.local:8443") }
    }

    /// Pair through one consumer (the store Settings writes to), read through another (a take's / the monitor's
    /// AppClient); Unpair is seen at once too — no stale cache in a second store object.
    @Test func aPairingAndAnUnpairAreSeenByEveryReader() throws {
        let kc = try TempKeychain()
        defer { kc.delete() }
        let shared = kc.store
        let origin = "https://gpu-laptop.local:8443"
        var cfg = DictateConfig()
        cfg.appURL = origin
        cfg.auth = .keychain
        #expect(AppClient(config: cfg, secrets: shared).password == "", "nothing paired yet (and the miss is cached)")
        try shared.setSecret(StoredSecret(value: "wak_paired_key_123456", device: "Studio Mac", keyID: "key-1"), for: origin)
        #expect(AppClient(config: cfg, secrets: shared).password == "wak_paired_key_123456", "the next request carries the new key")
        try shared.deleteSecret(for: origin)
        #expect(AppClient(config: cfg, secrets: shared).password == "", "after Unpair the revoked key is never sent again")
    }

    @Test func aRemoteOriginWithAuthConfNeverGetsTheConfPassword() async {
        let t = FakeTransport(routes: healthyRoutes())
        var cfg = DictateConfig()
        cfg.appURL = "https://gpu-laptop.local:8443"
        cfg.auth = .conf
        cfg.password = "local-console-password"
        let client = AppClient(config: cfg, transport: t, secrets: MemorySecretStore())
        #expect(client.password == "")
        _ = await client.transcribeTake(Data(repeating: 1, count: 3000))
        _ = await client.health()
        #expect(!t.requests.isEmpty)
        #expect(t.requests.allSatisfy { $0.headers["Authorization"] == nil }, "no PASSWORD on any request")
        // This Mac's own server keeps today's behaviour.
        cfg.appURL = "http://127.0.0.1:9000"
        #expect(AppClient(config: cfg, transport: t, secrets: MemorySecretStore()).password == "local-console-password")
    }
}

@Suite("review P77: the transport (W1 redirects, W5 pin change, S4 stale issue)", .serialized)
struct ReviewTransportTests {
    @Test func aRedirectIsNotFollowedAndSurfacesAsAnHTTPError() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        app.update {
            $0.audioStatus = 302
            $0.extraHeaders = ["Location": "/api/health"]
        }
        var cfg = DictateConfig()
        cfg.appURL = url
        cfg.password = "pw"
        let a = await AppClient(config: cfg, transport: URLSessionTransport(), secrets: MemorySecretStore()).transcribeTake(Data(repeating: 1, count: 3000))
        guard case let .failure(e) = a.text, case let .http(code, _) = e else { Issue.record("not an HTTP error: \(a.text)"); return }
        #expect(code == 302)
        #expect(!app.requests.contains { $0.path == "/api/health" }, "the Location was never requested")
    }

    @Test func aPinChangeRebuildsTheSessionAndRequestsStillWork() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        let trust = TrustStore()
        let t = URLSessionTransport(trust: trust)
        let origin = "https://gpu-laptop.local:8443"
        let a = TLSVectors.fp(TLSVectors.a), b = TLSVectors.fp(TLSVectors.b)
        #expect(t.sessionResets == 0)
        let leaf = CertificateInfo.parse(der: TLSVectors.a)!
        guard case let .untrusted(ap) = trust.decide(origin: origin, leaf: leaf, systemTrusted: false) else { Issue.record("not untrusted"); return }
        trust.approve(.untrusted(ap))
        #expect(t.sessionResets == 1, "Trust This Server drops the open connections")
        trust.forget(origin: origin)
        #expect(t.sessionResets == 2, "Forget drops them too")
        trust.load(pin: nil, for: origin)
        #expect(t.sessionResets == 2, "loading the same (no) pin changes nothing")
        trust.load(pin: b, for: origin)
        #expect(t.sessionResets == 3, "another pin loaded from dictate.conf drops them")
        _ = a
        // The rebuilt session still answers (plain http to the fake app).
        let r = try await t.send(HTTPRequest(method: "GET", url: URL(string: url + "/api/health")!, timeout: 5))
        #expect(r.status == 200)
        // A transport that is gone is no longer told.
        weak var gone: URLSessionTransport?
        do {
            let tmp = URLSessionTransport(trust: trust)
            gone = tmp
        }
        trust.forget(origin: origin)
        #expect(gone == nil && t.sessionResets == 4)
    }

    @Test func anOldIssueDoesNotRelabelALaterFailure() {
        let trust = TrustStore()
        let origin = "https://gpu-laptop.local:8443"
        trust.load(pin: TLSVectors.fp(TLSVectors.a), for: origin)
        let before = trust.handshakeCount(for: origin)
        _ = trust.decide(origin: origin, leaf: CertificateInfo.parse(der: TLSVectors.b)!, systemTrusted: false)
        // The request whose handshake was refused: a certificate stop.
        let stop = URLSessionTransport.certificateStop(URLError(.cancelled), origin: origin, trust: trust, handshakesBefore: before)
        if case .certificate(.changed)? = stop?.stop {} else { Issue.record("the refused handshake is a certificate stop") }
        // A later request that never reached a handshake (timed out / cancelled before TLS): not a certificate matter.
        let later = trust.handshakeCount(for: origin)
        #expect(URLSessionTransport.certificateStop(URLError(.cancelled), origin: origin, trust: trust, handshakesBefore: later) == nil)
        #expect(URLSessionTransport.certificateStop(URLError(.timedOut), origin: origin, trust: trust, handshakesBefore: before) == nil)
        // Each handshake starts clean: a matching key leaves no issue behind.
        _ = trust.decide(origin: origin, leaf: CertificateInfo.parse(der: TLSVectors.a)!, systemTrusted: false)
        #expect(trust.issue(for: origin) == nil)
    }
}

@Suite("review P77: TrustStore S1 and the DER fuzz (S5)")
struct ReviewTrustTests {
    let origin = "https://gpu-laptop.local:8443"

    @Test func aCAVouchedOriginThatTurnsSelfSignedIsAHardStop() {
        let s = TrustStore()
        let a = CertificateInfo.parse(der: TLSVectors.a)!, b = CertificateInfo.parse(der: TLSVectors.b)!
        #expect(s.decide(origin: origin, leaf: a, systemTrusted: true) == .proceed(.trustedByCA))
        guard case let .changed(c) = s.decide(origin: origin, leaf: b, systemTrusted: false) else {
            Issue.record("another key no CA vouches for after a CA-trusted one must be a change, not a first contact"); return
        }
        #expect(c.pinned == a.fingerprint && c.now == b.fingerprint && s.issue(for: origin) == .changed(c))
        // The same key that a CA no longer vouches for (expired, say) is not an impostor: the usual first contact.
        if case .untrusted = s.decide(origin: origin, leaf: a, systemTrusted: false) {} else { Issue.record("same key → untrusted") }
        // Trusting the new key on purpose pins it.
        s.approve(.changed(c))
        #expect(s.decide(origin: origin, leaf: b, systemTrusted: false) == .proceed(.pinned))
        // Another origin is never affected.
        if case .untrusted = s.decide(origin: "https://192.168.1.50:8443", leaf: b, systemTrusted: false) {} else { Issue.record("other origin") }
    }

    /// `load(pin:)` forgets the CA-vouched key like `set` does when a pin is loaded or removed — but re-loading the
    /// same (no) pin, as re-reading an unchanged dictate.conf does, keeps S1's memory.
    @Test func loadingOrRemovingAPinClearsTheCAVouchedKey() {
        let a = CertificateInfo.parse(der: TLSVectors.a)!, b = CertificateInfo.parse(der: TLSVectors.b)!
        // Same (no) pin re-loaded: S1 still holds.
        let s = TrustStore()
        #expect(s.decide(origin: origin, leaf: a, systemTrusted: true) == .proceed(.trustedByCA))
        s.load(pin: nil, for: origin)
        if case .changed = s.decide(origin: origin, leaf: b, systemTrusted: false) {} else { Issue.record("unchanged conf must keep S1") }
        // A pin loaded, then removed: the old CA-vouched key is gone, so B is a plain first contact.
        let t = TrustStore()
        #expect(t.decide(origin: origin, leaf: a, systemTrusted: true) == .proceed(.trustedByCA))
        t.load(pin: b.fingerprint, for: origin)
        #expect(t.decide(origin: origin, leaf: b, systemTrusted: false) == .proceed(.pinned))
        t.load(pin: nil, for: origin)
        if case .untrusted = t.decide(origin: origin, leaf: b, systemTrusted: false) {} else { Issue.record("removed pin → first contact") }
        // A pin loaded straight after a CA-vouched contact, then removed (no handshake in between): same.
        let u = TrustStore()
        #expect(u.decide(origin: origin, leaf: a, systemTrusted: true) == .proceed(.trustedByCA))
        u.load(pin: b.fingerprint, for: origin)
        u.load(pin: nil, for: origin)
        if case .untrusted = u.decide(origin: origin, leaf: b, systemTrusted: false) {} else { Issue.record("load clears caKeys like set") }
        // Another origin keeps its own.
        #expect(u.decide(origin: "https://192.168.1.50:8443", leaf: a, systemTrusted: true) == .proceed(.trustedByCA))
        u.load(pin: b.fingerprint, for: origin)
        if case .changed = u.decide(origin: "https://192.168.1.50:8443", leaf: b, systemTrusted: false) {} else { Issue.record("other origin untouched") }
    }

    /// Random byte flips (and cuts) over every good vector: the walker returns a value or nil, never crashes.
    @Test func malformedDERFuzzNeverCrashes() {
        var rng = SplitMix(seed: 0x77)
        var parsed = 0, refused = 0
        for v in TLSVectors.all {
            let good = [UInt8](v.der)
            for _ in 0..<1500 {
                var b = good
                for _ in 0..<Int(rng.next() % 6 + 1) {
                    let i = Int(rng.next() % UInt64(b.count))
                    b[i] = UInt8(truncatingIfNeeded: rng.next())
                }
                if rng.next() % 4 == 0 { b = Array(b.prefix(Int(rng.next() % UInt64(b.count + 1)))) }
                if CertificateInfo.parse(der: Data(b)) != nil { parsed += 1 } else { refused += 1 }
            }
        }
        #expect(parsed + refused == TLSVectors.all.count * 1500)
        #expect(refused > 0)
    }
}

/// A tiny deterministic generator (the fuzz loop is the same on every run).
struct SplitMix {
    var state: UInt64
    init(seed: UInt64) { state = seed }
    mutating func next() -> UInt64 {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        return z ^ (z >> 31)
    }
}

@MainActor @Suite("review P77: the take's start gate (W2)")
struct ReviewStartGateTests {
    func take(_ t: FakeTransport, _ rec: FakeRecorder) -> TakeCoordinator {
        var cfg = DictateConfig()
        cfg.appURL = "https://gpu-laptop.local:8443"
        let take = TakeCoordinator(config: cfg, recorder: rec, paster: FakePaster(), clock: FakeClock(), transport: t)
        take.secrets = MemorySecretStore()
        return take
    }

    @Test func aChangedCertificateOrABlockedPasswordRecordsNothing() async {
        let origin = "https://gpu-laptop.local:8443"
        let changed = DictateError.certificateChanged(origin: origin, pinned: TLSVectors.fp(TLSVectors.a), now: TLSVectors.fp(TLSVectors.b))
        for stop in [changed, DictateError.plainPasswordBlocked(origin: "http://gpu-laptop.local:9000")] {
            let t = FakeTransport(routes: healthyRoutes())
            let rec = FakeRecorder()
            let take = take(t, rec)
            take.startGate = { stop }
            take.pressed(.key(.dictate))
            await take.waitForWork()
            #expect(take.phase == .failed(stop), "\(stop.outcome)")
            #expect(take.notRecorded && rec.startedWith.isEmpty && !take.canRetry, "no microphone, nothing kept")
            try? await Task.sleep(nanoseconds: 50_000_000)
            #expect(t.requests.isEmpty, "nothing sent, not even the vocabulary")
        }
    }

    @Test func anOpenGateRecordsAsUsualAndClearsTheFlag() async {
        let t = FakeTransport(routes: healthyRoutes())
        let rec = FakeRecorder()
        let take = take(t, rec)
        var blocked = true
        take.startGate = { blocked ? .plainPasswordBlocked(origin: "http://gpu-laptop.local:9000") : nil }
        take.pressed(.key(.dictate))
        #expect(take.notRecorded)
        blocked = false
        take.pressed(.key(.translate))
        #expect(take.phase == .listening && !take.notRecorded && rec.startedWith.count == 1)
        _ = take.cancel()
    }
}
