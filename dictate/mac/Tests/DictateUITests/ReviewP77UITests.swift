// P8.1 item 6 code-review fixes (UI logic): C1 the certificate window's policy by who opened it, C2 one store shared by
// Settings / Test / the monitor (pair and Unpair seen everywhere), W2 the record gate and its pill words (300 pt), W4 a
// 429 backs the monitor off, S2 a password in a key's shape is refused. Network only to the in-process FakeApp; secrets
// in a throwaway keychain FILE or memory.
import AppKit
import DictateCore
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

private let laptopHTTPS = "https://gpu-laptop.local:8443"
private let laptopHTTP = "http://gpu-laptop.local:9000"

private func reviewConf(_ text: String) -> (path: String, cleanup: () -> Void) {
    let dir = NSTemporaryDirectory() + "dictate-review77-\(UUID().uuidString)"
    try! FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
    let path = dir + "/dictate.conf"
    FileManager.default.createFile(atPath: path, contents: Data(text.utf8), attributes: [.posixPermissions: 0o600])
    return (path, { try? FileManager.default.removeItem(atPath: dir) })
}

private struct NoNetwork: HTTPTransport {
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse { throw TransportError("no network in this test") }
}

private func fingerprint(_ byte: UInt8) -> TLSFingerprint { TLSFingerprint(sha256: Data(repeating: byte, count: 32))! }

@MainActor @Suite("review P77: the certificate window policy (C1)", .serialized)
struct ReviewCertificatePolicyTests {
    @Test func theOwnersWindowIsTheApprovedOneAndAnAutomaticOneCannotBeTrustedByAccident() {
        let userFirst = CertificateWindowPolicy.make(kind: .firstContact, opener: .user)
        #expect(userFirst == CertificateWindowPolicy(takesFocus: true, trustDelay: 0, trustIsDefault: true, cancelIsDefault: false),
                "Review…: today's 77-9 B window, Trust This Server is the default")
        let autoFirst = CertificateWindowPolicy.make(kind: .firstContact, opener: .automatic)
        #expect(!autoFirst.takesFocus && !autoFirst.trustIsDefault, "after a take: no key focus, Return does not trust")
        #expect(autoFirst.trustDelay >= 1.0, "Trust stays disabled for about a second")
        let userChanged = CertificateWindowPolicy.make(kind: .changed, opener: .user)
        let autoChanged = CertificateWindowPolicy.make(kind: .changed, opener: .automatic)
        #expect(userChanged.cancelIsDefault && !userChanged.trustIsDefault && userChanged.takesFocus, "Keep Blocked stays the default")
        #expect(autoChanged.cancelIsDefault && !autoChanged.trustIsDefault && !autoChanged.takesFocus && autoChanged.trustDelay >= 1.0)
    }

    @Test func whoOpenedTheWindowIsKept() {
        let (path, cleanup) = reviewConf("APP_URL=\(laptopHTTPS)\nAUTH=keychain\n")
        defer { cleanup() }
        let trust = TrustStore()
        let s = ServerSettings(settings: SettingsModel(path: path), secrets: MemorySecretStore(), trust: trust, transport: NoNetwork())
        let approval = CertificateApproval(origin: laptopHTTPS, fingerprint: fingerprint(1), subject: "", notAfter: nil)
        #expect(s.certificateWindowPolicy == nil)
        // A take met it: the window opens on its own.
        s.certificateSeen(.untrusted(approval), openedBy: .automatic)
        #expect(s.certificateOpener == .automatic && s.certificateWindowPolicy?.takesFocus == false)
        #expect(s.certificateWindowPolicy?.trustIsDefault == false)
        s.dismissCertificate()
        // The owner opens it (Review… with the monitor's issue, Test, the first run): the approved window.
        s.certificateSeen(.untrusted(approval))
        #expect(s.certificateOpener == .user && s.certificateWindowPolicy?.trustIsDefault == true)
        // A take meeting the same matter while the owner's window is up does not demote it.
        s.certificateSeen(.untrusted(approval), openedBy: .automatic)
        #expect(s.certificateOpener == .user)
        // A changed certificate, opened on its own: Keep Blocked is the default, nothing takes focus.
        s.certificateSeen(.changed(CertificateChange(origin: laptopHTTPS, pinned: fingerprint(1), now: fingerprint(2))), openedBy: .automatic)
        #expect(s.certificateWindowPolicy == CertificateWindowPolicy.make(kind: .changed, opener: .automatic))
    }
}

@MainActor @Suite("review P77: one store for Settings, Test and the monitor (C2)", .serialized)
struct ReviewSharedStoreTests {
    @Test func aPairingAndAnUnpairInSettingsAreWhatTheMonitorAndTestSendNext() async throws {
        DictateCoreTestHooks.resetStateMemory()
        let key = "wak_paired_key_123456"
        let app = FakeApp()
        let base = try await app.start()
        defer { app.stop() }
        app.update {
            $0.password = "console-pw"
            $0.acceptedKeys = [key]
            $0.stateBody = FakeApp.stateJSON(via: "key", keyName: "Studio Mac")
        }
        let kc = try TempKeychain()
        defer { kc.delete() }
        let store = kc.store                                        // the app's ONE store (KeychainStore.login in the app)
        let (path, cleanup) = reviewConf("APP_URL=\(laptopHTTP)\nAUTH=keychain\n")
        defer { cleanup() }
        let settings = SettingsModel(path: path)
        let map = HostMapTransport(map: [laptopHTTP: base])
        let server = ServerSettings(settings: settings, secrets: store, trust: TrustStore(), transport: map)
        let monitor = ConnectionMonitor(config: { settings.saved }, transport: map, secrets: store)
        let test = ServerTestRunner(config: { settings.saved }, transport: map, secrets: store, trust: TrustStore())

        await monitor.check()
        #expect(monitor.state == .signInRefused, "nothing paired yet (the miss is now cached in the store)")
        #expect(server.saveKey(key))
        await monitor.check()
        #expect(monitor.state.isConnected, "the monitor sends the key Settings just stored (no stale nil)")
        #expect(map.seen.last?.headers["Authorization"] == "Bearer \(key)")
        await test.run()
        #expect(test.report?.ok == true, "Test reads it too")

        await server.unpair()
        DictateCoreTestHooks.resetStateMemory()
        let before = map.seen.count
        await monitor.check()
        #expect(map.seen.count > before)
        #expect(map.seen[before...].allSatisfy { $0.headers["Authorization"] == nil }, "the revoked key is never sent again")
        #expect(monitor.state == .signInRefused)
    }
}

@MainActor @Suite("review P77: the record gate and its pill (W2)")
struct ReviewRecordGateTests {
    @Test func onlyAChangedCertificateOrABlockedPasswordStopsARecording() {
        let change = CertificateChange(origin: laptopHTTPS, pinned: fingerprint(1), now: fingerprint(2))
        #expect(ServerStatusText.recordGate(.certificateChanged(change), appURL: laptopHTTPS)
                == .certificateChanged(origin: laptopHTTPS, pinned: fingerprint(1), now: fingerprint(2)))
        #expect(ServerStatusText.recordGate(.passwordBlocked, appURL: laptopHTTP + "/") == .plainPasswordBlocked(origin: laptopHTTP))
        let approval = CertificateApproval(origin: laptopHTTPS, fingerprint: fingerprint(1), subject: "", notAfter: nil)
        for c: ConnectionState in [.approveCertificate(approval), .unreachable, .signInRefused, .unknown, .checking,
                                   .connected(model: "m", milliseconds: 1), .http("HTTP 500")] {
            #expect(ServerStatusText.recordGate(c, appURL: laptopHTTPS) == nil, "\(c): records (audio kept)")
        }
    }

    @Test func theNothingRecordedPillsFit300Points() {
        func pill(_ e: DictateError, url: String, _ cred: CredentialKind) -> PillContent {
            var i = PillInput(phase: .failed(e))
            i.appURL = url
            i.credential = cred
            i.notRecorded = true
            return PillContent.make(i)
        }
        let cases: [(PillContent, String, String, PillAction)] = [
            (pill(.certificateChanged(origin: laptopHTTPS, pinned: fingerprint(1), now: fingerprint(2)), url: laptopHTTPS, .key),
             "Certificate changed", "nothing recorded · review it", .reviewCertificate),
            (pill(.plainPasswordBlocked(origin: laptopHTTP), url: laptopHTTP, .password),
             "Password not sent", "nothing recorded · not encrypted", .openServerSettings),
        ]
        for (c, title, sub, action) in cases {
            #expect(c.title == title && c.subtitle == sub && c.action == action && c.tone == .error)
            let button = NSAttributedString(string: c.action?.label ?? "", attributes: [.font: NSFont.systemFont(ofSize: 13, weight: .medium)])
                .size().width + 28
            let room = 300 - 18 - 14 - 10 - button
            let t = NSAttributedString(string: c.title, attributes: [.font: NSFont.systemFont(ofSize: 14, weight: .semibold)]).size().width
            let s = NSAttributedString(string: c.subtitle, attributes: [.font: NSFont.systemFont(ofSize: 11.5)]).size().width
            #expect(t <= room, "\(title): the title fits (\(t) ≤ \(room))")
            #expect(s <= room, "\(title): the second line fits (\(s) ≤ \(room))")
        }
        // A take that did record keeps today's words.
        var i = PillInput(phase: .failed(.certificateChanged(origin: laptopHTTPS, pinned: fingerprint(1), now: fingerprint(2))))
        i.appURL = laptopHTTPS
        #expect(PillContent.make(i).subtitle == "nothing was sent · audio kept")
    }
}

@MainActor @Suite("review P77: 429 backs the monitor off (W4)", .serialized)
struct ReviewRateLimitTests {
    final class Clock: TakeClock, @unchecked Sendable {
        private let lock = NSLock()
        private var t = 1000.0
        func now() -> Double { lock.withLock { t } }
        func advance(_ s: Double) { lock.withLock { t += s } }
    }

    final class Answer: HTTPTransport, @unchecked Sendable {
        private let lock = NSLock()
        private var _status = 429
        private var _retryAfter: String? = "120"
        private var _count = 0
        var count: Int { lock.withLock { _count } }
        func set(_ status: Int, retryAfter: String?) { lock.withLock { _status = status; _retryAfter = retryAfter } }
        func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
            let (s, r): (Int, String?) = lock.withLock { _count += 1; return (_status, _retryAfter) }
            if s == 200 { return HTTPResponse(status: 200, body: Data(FakeApp.stateJSON().utf8)) }
            return HTTPResponse(status: s, headers: r.map { ["Retry-After": $0] } ?? [:])
        }
    }

    func monitor(_ t: Answer, _ clock: Clock) -> ConnectionMonitor {
        var cfg = DictateConfig()
        cfg.appURL = laptopHTTP
        return ConnectionMonitor(config: { cfg }, transport: t, clock: clock, secrets: MemorySecretStore())
    }

    @Test func aRateLimitIsLeftAloneForRetryAfterOrAtLeastAMinute() async {
        DictateCoreTestHooks.resetStateMemory()
        let clock = Clock(), t = Answer()
        let m = monitor(t, clock)
        #expect(await m.tick())
        let sent = t.count
        clock.advance(10)
        #expect(await m.tick() == false && t.count == sent, "10 s later: nothing is sent")
        clock.advance(100)
        #expect(await m.tick() == false && t.count == sent, "still inside Retry-After (120 s)")
        #expect(m.skippedWhileRateLimited == 2)
        clock.advance(11)
        t.set(200, retryAfter: nil)
        #expect(await m.tick() && t.count > sent, "after Retry-After it asks again")
        #expect(m.state.isConnected)
    }

    @Test func aShortOrMissingRetryAfterStillWaitsSixtySeconds() async {
        DictateCoreTestHooks.resetStateMemory()
        let clock = Clock(), t = Answer()
        t.set(429, retryAfter: nil)
        let m = monitor(t, clock)
        #expect(await m.tick())
        let sent = t.count
        clock.advance(59)
        #expect(await m.tick() == false && t.count == sent)
        t.set(429, retryAfter: "5")
        clock.advance(2)
        #expect(await m.tick() && t.count > sent)
        let again = t.count
        clock.advance(30)
        #expect(await m.tick() == false && t.count == again, "Retry-After: 5 still waits the 60 s floor")
    }
}

@MainActor @Suite("review P77: a password in a key's shape (S2)")
struct ReviewPasswordShapeTests {
    @Test func aPasswordThatLooksLikeAKeyIsRefused() {
        let (path, cleanup) = reviewConf("APP_URL=\(laptopHTTP)\n")
        defer { cleanup() }
        let secrets = MemorySecretStore()
        let s = ServerSettings(settings: SettingsModel(path: path), secrets: secrets, trust: TrustStore(), transport: NoNetwork())
        #expect(s.savePassword("wak_not_really_a_password") == false)
        #expect(s.credentialError == ServerSettings.passwordLooksLikeKey)
        #expect(secrets.origins.isEmpty, "nothing stored")
        #expect(s.savePassword("an ordinary password"))
        #expect(try! secrets.secret(for: laptopHTTP)?.value == "an ordinary password")
    }
}
