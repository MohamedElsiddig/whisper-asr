// Whisper Dictate (macOS) — real TLS end to end (P8.1 item 6, plan §6 "TLS end to end"), driven by dictate/mac/test_tls.sh.
// The REAL DictateCore client (URLSessionTransport + TrustStore + CappedLoader challenge, AppClient, PairingClient) and the
// DictateUI ConnectionMonitor / ServerTestRunner talk over a real TLS handshake to a throwaway nginx container that
// proxies to an upstream that records every request. Nothing here touches the login keychain, the real dictate.conf or
// the owner's app: MemorySecretStore, a scratch config path, DICTATE_NO_LOGIN_KEYCHAIN=1 and a scratch HOME.
// Configuration comes from the environment (set by the script): TLS_E2E_PORT (nginx), TLS_E2E_UP / TLS_E2E_OTHER (the two
// upstream control+plain-http ports), TLS_E2E_SWAP (script that swaps nginx's certificate: `<script> --swap A|B|A2|A3`),
// TLS_E2E_SPKI_A / _B (base64 SHA-256 of each key's SubjectPublicKeyInfo, computed with openssl, NOT by this code),
// TLS_E2E_AUDIO (a real recording), TLS_E2E_SCRATCH.
import DictateCore
import DictateTestSupport
import DictateUI
import Foundation

nonisolated(unsafe) var rows: [(id: String, ok: Bool, text: String)] = []

func check(_ id: String, _ ok: Bool, _ text: String) {
    rows.append((id, ok, text))
    print("\(ok ? "PASS" : "FAIL") \(id) — \(text)")
    fflush(stdout)
}

func env(_ k: String) -> String {
    guard let v = ProcessInfo.processInfo.environment[k], !v.isEmpty else {
        FileHandle.standardError.write(Data("test_tls: \(k) is not set (run dictate/mac/test_tls.sh)\n".utf8))
        exit(2)
    }
    return v
}

struct Entry: Decodable, Equatable { var method: String; var path: String; var body_len: Int; var auth: String; var host: String }

/// The upstream's control port (plain http, 127.0.0.1, never through nginx).
struct Up {
    let port: String
    private func call(_ method: String, _ path: String, _ body: Data? = nil) async -> Data {
        var r = URLRequest(url: URL(string: "http://127.0.0.1:\(port)\(path)")!)
        r.httpMethod = method
        r.httpBody = body
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 10
        return (try? await URLSession(configuration: cfg).data(for: r).0) ?? Data()
    }
    func reset() async { _ = await call("POST", "/__reset") }
    func log() async -> [Entry] { (try? JSONDecoder().decode([Entry].self, from: await call("GET", "/__log"))) ?? [] }
    func mode(_ m: [String: Any]) async { _ = await call("POST", "/__mode", try? JSONSerialization.data(withJSONObject: m)) }
}

final class FakeClock: TakeClock, @unchecked Sendable {
    private let lock = NSLock()
    private var t = 1000.0
    func now() -> Double { lock.withLock { t } }
    func advance(_ s: Double) { lock.withLock { t += s } }
}

func swapCertificate(_ name: String) -> Bool {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/bin/bash")
    p.arguments = [env("TLS_E2E_SWAP"), "--swap", name]
    p.standardOutput = FileHandle.standardError
    guard (try? p.run()) != nil else { return false }
    p.waitUntilExit()
    return p.terminationStatus == 0
}

func take(_ c: AppClient, _ audio: Data) async -> DictateError? {
    do { _ = try await c.transcribe(audio, filename: "Al Dawahi Street.m4a"); return nil } catch { return error as DictateError }
}

@main
struct TLSEndToEnd {
    @MainActor static func main() async {
        let port = env("TLS_E2E_PORT")
        let up = Up(port: env("TLS_E2E_UP")), other = Up(port: env("TLS_E2E_OTHER"))
        let spkiA = env("TLS_E2E_SPKI_A"), spkiB = env("TLS_E2E_SPKI_B")
        let scratch = env("TLS_E2E_SCRATCH")
        guard let audio = try? Data(contentsOf: URL(fileURLWithPath: env("TLS_E2E_AUDIO"))) else { print("cannot read the recording"); exit(2) }
        print("test_tls: recording \(audio.count) bytes; nginx 127.0.0.1:\(port); upstream control \(up.port)")

        // `qa77b.localhost` resolves to loopback but is NOT loopback to the app's policy (isRemote = true): the Keychain
        // path, the pin and the plain-http rules all behave as for another machine.
        let appURL = "https://qa77b.localhost:\(port)"
        let origin = ServerURL.origin(of: appURL)!
        check("0 precondition", ServerURL.isRemote(appURL), "\(appURL) counts as a remote server (origin \(origin))")

        let trust = TrustStore()
        let transport = URLSessionTransport(trust: trust)
        let secrets = MemorySecretStore()
        var cfg = DictateConfig()
        cfg.appURL = appURL
        cfg.auth = .keychain
        let confPath = scratch + "/dictate.conf"
        func client() -> AppClient { AppClient(config: cfg, transport: transport, configPath: confPath, secrets: secrets) }
        func b64(_ f: TLSFingerprint) -> String { f.sha256.base64EncodedString() }
        let key = "wak_QA77BTESTKEY0000000000000000000000000000"

        // ── 1. First contact with A: nothing pinned → stop and ask; nothing reaches the upstream ──────────────────────
        await up.reset()
        let h1 = await client().health(forget: true)
        var issueA: CertificateIssue? = nil
        if case let .untrusted(a)? = h1.certificate { issueA = h1.certificate; check("1a spki", b64(a.fingerprint) == spkiA,
            "untrustedCertificate carries SPKI \(b64(a.fingerprint)) == openssl's \(spkiA); subject \"\(a.subject)\", notAfter \(a.notAfter.map { "\($0)" } ?? "nil")") }
        else { check("1a spki", false, "health: reason \(h1.reason), certificate \(String(describing: h1.certificate))") }
        let t1 = await take(client(), audio)
        if case let .untrustedCertificate(o, spki, _, _)? = t1 { check("1b take", o == origin && b64(spki) == spkiA, "40 MB take → untrustedCertificate(\(o))") }
        else { check("1b take", false, "take result \(String(describing: t1))") }
        let p1 = await PairingClient(appURL: appURL, transport: transport).pair(code: "ABCD-EFG2", deviceName: "QA Mac", clientVersion: "0.0")
        if case .failure(.certificate(.untrusted))? = Optional(p1) { check("1c pair", true, "pairing before approval → certificate stop (the code is not used up)") }
        else { check("1c pair", false, "pair result \(p1)") }
        let l1 = await up.log()
        check("1d upstream empty", l1.isEmpty, "upstream saw \(l1.count) requests during first contact (health + take + pair)")
        check("1e no pin", trust.pin(for: origin) == nil, "nothing was pinned automatically")

        // ── 2. Approve A → pair, state, upload ───────────────────────────────────────────────────────────────────────
        if let issueA { trust.approve(issueA) }
        check("2a pinned", trust.pin(for: origin).map(b64) == spkiA, "approve pins A")
        let p2 = await PairingClient(appURL: appURL, transport: transport).pair(code: "ABCD-EFG2", deviceName: "QA Mac", clientVersion: "0.0")
        var paired = ""
        if case let .success(k) = p2 { paired = k.key; check("2b pair", k.key == key && k.scopes == ["v1"], "paired: key prefix \(k.key.prefix(8))…, scopes \(k.scopes)") }
        else { check("2b pair", false, "pair result \(p2)") }
        try? secrets.setSecret(StoredSecret(value: paired, device: "QA Mac", keyID: "k1"), for: origin)
        let h2 = await client().health(forget: true)
        check("2c state", h2.ok && h2.state?.via == .key && h2.state?.keyName == "Whisper Dictate — QA", "state over pinned TLS: reason \(h2.reason), via \(String(describing: h2.state?.via)), key \(h2.state?.keyName ?? "nil")")
        let t2 = await take(client(), audio)
        check("2d upload", t2 == nil, "40 MB take over pinned TLS accepted (error: \(String(describing: t2)))")
        let l2 = await up.log()
        let up2 = l2.first { $0.path == "/v1/audio/transcriptions" }
        check("2e upstream log", l2.map(\.path).contains("/v1/dictate/pair") && l2.map(\.path).contains("/v1/dictate/state") && (up2?.body_len ?? 0) > audio.count && (up2?.auth.hasPrefix("Bearer wak_") ?? false),
              "upstream saw \(l2.map { "\($0.method) \($0.path) [\($0.body_len) B]" }); upload body ≥ recording: \(up2?.body_len ?? 0) > \(audio.count)")
        check("2f pair unauthenticated", l2.first { $0.path == "/v1/dictate/pair" }?.auth == "", "POST /v1/dictate/pair carried no Authorization header")
        let runner = ServerTestRunner(config: { cfg }, transport: transport, secrets: secrets, trust: trust)
        await runner.run()
        let rl = runner.lines.map { "\($0.title): \($0.status) \($0.text)" }
        check("2g Test run", runner.lines.map(\.status) == [.ok, .ok, .ok, .ok, .info] && runner.lines[1].text == "Encrypted · pinned certificate"
              && runner.lines[2].text == "Signed in with key \"Whisper Dictate — QA\"", rl.joined(separator: " | "))

        // ── 3. nginx swaps to B (a different key): hard stop, nothing sent ───────────────────────────────────────────
        check("3a swap", swapCertificate("B"), "nginx restarted with certificate B on the same port")
        let before3 = (await up.log()).count
        let h3 = await client().health(forget: true)
        var changed3: CertificateIssue? = nil
        if case let .changed(c)? = h3.certificate { changed3 = h3.certificate; check("3b health", b64(c.pinned) == spkiA && b64(c.now) == spkiB, "certificateChanged: pinned \(c.pinned.short) now \(c.now.short); matches openssl A/B SPKI: \(b64(c.pinned) == spkiA && b64(c.now) == spkiB)") }
        else { check("3b health", false, "health: reason \(h3.reason) \(String(describing: h3.certificate))") }
        let t3 = await take(client(), audio)
        if case let .certificateChanged(_, pinned, now)? = t3 { check("3c take", b64(pinned) == spkiA && b64(now) == spkiB, "40 MB take → certificateChanged, \(audio.count) B not sent") }
        else { check("3c take", false, "take result \(String(describing: t3))") }
        let t3b = await take(client(), audio)       // a second try (what keep-alive reuse would exploit): still stopped
        let p3 = await PairingClient(appURL: appURL, transport: transport).pair(code: "ABCD-EFG2", deviceName: "QA Mac", clientVersion: "0.0")
        let u3 = await PairingClient(appURL: appURL, transport: transport).unpair(key: key)
        check("3d repeated", { if case .certificateChanged? = t3b { return true }; return false }() && { if case .failure(.certificate(.changed)) = p3 { return true }; return false }()
              && { if case .notReached = u3 { return true }; return false }(), "second take, pair and Unpair are stopped too (unpair: \(u3))")
        await runner.run()
        check("3e Test line", runner.lines[1].status == .failed && runner.lines[1].text == "The certificate changed — not sending anything."
              && runner.lines[2...].allSatisfy { $0.status == .skipped || $0.status == .pending }, runner.lines.map { "\($0.title): \($0.status) \($0.text)" }.joined(separator: " | "))
        let mon3 = ConnectionMonitor(config: { cfg }, transport: transport, secrets: secrets)
        await mon3.check()
        if case .certificateChanged = mon3.state { check("3f monitor", mon3.state.blocksSending, "ConnectionMonitor state certificateChanged, blocksSending = true") } else { check("3f monitor", false, "state \(mon3.state)") }
        let after3 = await up.log()
        check("3g upstream zero", after3.count == before3, "upstream log \(before3) → \(after3.count) entries across health, 2 takes (80 MB), pair, unpair, Test, monitor")
        check("3h pin kept", trust.pin(for: origin).map(b64) == spkiA, "pin is still A (a change is never accepted automatically)")

        // ── 4. Re-approve B explicitly ───────────────────────────────────────────────────────────────────────────────
        if let c = trust.issue(for: origin) ?? changed3 { trust.approve(c) }
        let resets = transport.sessionResets
        check("4a pinned B", trust.pin(for: origin).map(b64) == spkiB, "pin is B after Trust the New Certificate (session rebuilt \(resets)×)")
        let h4 = await client().health(forget: true)
        let t4 = await take(client(), audio)
        check("4b works", h4.ok && t4 == nil, "state ok \(h4.ok), take error \(String(describing: t4))")

        // ── 5. Same key, other certificate (A' via scripts/tls.sh FORCE=1 with new SANs; A'' with a hostname mismatch) ─
        check("5a swap back to A", swapCertificate("A"), "nginx restarted with certificate A")
        let h5a = await client().health(forget: true)
        if case let .changed(c)? = h5a.certificate { trust.approve(.changed(c)); check("5b A is a change vs pinned B", b64(c.now) == spkiA, "B→A is a hard stop until approved; approved A explicitly") }
        else { check("5b A is a change vs pinned B", false, "reason \(h5a.reason)") }
        for variant in ["A2", "A3"] {
            check("5c swap \(variant)", swapCertificate(variant), "nginx restarted with \(variant) (\(variant == "A2" ? "scripts/tls.sh FORCE=1, new SANs, same key" : "same key, SAN only DNS:nas.invalid, other CN: hostname mismatch"))")
            let before = (await up.log()).count
            let hs = await client().health(forget: true)
            let ts = await take(client(), audio)
            let after = await up.log()
            check("5d \(variant) accepted silently", hs.ok && ts == nil && after.count == before + 2 && trust.link(for: origin) == .pinned && trust.pin(for: origin).map(b64) == spkiA,
                  "state ok \(hs.ok), take error \(String(describing: ts)), upstream +\(after.count - before) requests, link \(String(describing: trust.link(for: origin))), still pinned to A")
        }

        // ── 7. Forget while connected → the next request asks again (no reuse of the pinned connection) ──────────────
        let h7a = await client().health(forget: true)              // a live keep-alive connection now exists
        let before7 = (await up.log()).count
        let resets7 = transport.sessionResets
        trust.forget(origin: origin)
        let h7 = await client().health(forget: true)
        let t7 = await take(client(), audio)
        var asks = false
        if case .untrusted? = h7.certificate, case .untrustedCertificate? = t7 { asks = true }
        let after7 = (await up.log()).count
        check("7 forget", h7a.ok && asks && after7 == before7 && transport.sessionResets > resets7,
              "after Forget: state → \(h7.reason)/\(String(describing: h7.certificate).prefix(24))…, take → untrusted; upstream +\(after7 - before7); session rebuilt \(transport.sessionResets - resets7)×")
        if let i = h7.certificate { trust.approve(i) }             // pin A again for what follows

        // ── 6. Redirect: the client must not follow, and the Bearer never reaches another origin ─────────────────────
        await up.reset(); await other.reset()
        await up.mode(["redirect": "http://127.0.0.1:\(other.port)"])
        let h6 = await client().health(forget: true)
        let t6 = await take(client(), audio)
        let otherLog = await other.log(), upLog6 = await up.log()
        var t6ok = false
        if case let .http(code, _)? = t6 { t6ok = code == 307 }
        check("6a not followed", !h6.ok && h6.message.contains("307") && t6ok && otherLog.isEmpty,
              "state → \"\(h6.message)\", take → \(String(describing: t6)); other origin saw \(otherLog.count) requests; main upstream saw \(upLog6.map { "\($0.method) \($0.path)" })")
        // control: a plain redirect-following session DOES reach the other origin (so an empty log above means something)
        var r = URLRequest(url: URL(string: "http://127.0.0.1:\(up.port)/v1/dictate/state")!)
        r.setValue("Bearer \(key)", forHTTPHeaderField: "Authorization")
        _ = try? await URLSession(configuration: .ephemeral).data(for: r)
        let ctl = await other.log()
        check("6b control", !ctl.isEmpty, "control: a default URLSession following the same 307 reached the other origin \(ctl.count)× (auth seen there: \"\(ctl.first?.auth ?? "")\")")
        await up.mode(["redirect": NSNull()])

        // ── 8. 401 stops polling; 429 + Retry-After backs off ────────────────────────────────────────────────────────
        await up.reset()
        await up.mode(["state": "401"])
        let clock = FakeClock()
        let mon = ConnectionMonitor(config: { cfg }, transport: transport, clock: clock, secrets: secrets)
        let first = await mon.tick()
        var requests = 0
        for _ in 0..<20 { clock.advance(10); if await mon.tick() { requests += 1 } }       // 200 s < 300 s
        let n8 = (await up.log()).filter { $0.path == "/v1/dictate/state" }.count
        check("8a 401 stops", first && mon.state == .signInRefused && requests == 0 && n8 == 1 && mon.skippedWhileRefused == 20,
              "state \(mon.state); 1 request on the first poll, then 20 polls over 200 s sent \(requests) (upstream state hits \(n8), skipped \(mon.skippedWhileRefused))")
        clock.advance(101)
        let again = await mon.tick()
        let n8b = (await up.log()).filter { $0.path == "/v1/dictate/state" }.count
        check("8b retries after 5 min", again && n8b == 2, "after 301 s of refusal the poll asks once more")
        // real loop, real time: the 401 must not be polled at the offline interval
        await up.reset()
        let mon2 = ConnectionMonitor(config: { cfg }, transport: transport, onlineInterval: 0.05, offlineInterval: 0.05, secrets: secrets)
        mon2.start()
        try? await Task.sleep(nanoseconds: 1_500_000_000)
        mon2.stop()
        let n8c = (await up.log()).filter { $0.path == "/v1/dictate/state" }.count
        check("8c real loop", n8c == 1 && mon2.state == .signInRefused, "real start() loop at a 50 ms interval for 1.5 s → \(n8c) upstream state request(s) (30 would be polling); state \(mon2.state)")
        let tr = ServerTestRunner(config: { cfg }, transport: transport, secrets: secrets, trust: trust)
        nonisolated(unsafe) var refusedCalled = false
        tr.onSignInRefused = { refusedCalled = true }
        await tr.run()
        check("8d Test line", tr.lines[2].status == .failed && tr.lines[2].text == "The key was refused — it may have been revoked. Pair again." && refusedCalled,
              "sign-in line: \(tr.lines[2].text); onSignInRefused \(refusedCalled)")
        for (retry, label) in [(5, "Retry-After 5 (floor 60 s)"), (120, "Retry-After 120")] {
            await up.reset()
            await up.mode(["state": "429", "retry_after": retry])
            let c429 = FakeClock()
            let m = ConnectionMonitor(config: { cfg }, transport: transport, clock: c429, secrets: secrets)
            _ = await m.tick()
            var sent = 0
            let window = Double(max(retry, 60))
            var t = 0.0
            while t + 10 < window { c429.advance(10); t += 10; if await m.tick() { sent += 1 } }
            c429.advance(window - t + 1)
            let resumed = await m.tick()
            let n = (await up.log()).filter { $0.path == "/v1/dictate/state" }.count
            check("8e 429 \(label)", sent == 0 && resumed && n == 2 && m.skippedWhileRateLimited > 0,
                  "no request for \(Int(window)) s (skipped \(m.skippedWhileRateLimited)), then one; upstream hits \(n)")
        }
        await up.mode(["state": "ok", "retry_after": NSNull()])

        // ── 9. Plain http to another machine: the password is blocked before sending, Send Anyway is per origin ──────
        let verdicts = [("http://127.0.0.1:9000", "allow"), ("http://192.168.1.50:9000", "warn"), ("http://gpu-laptop.local:9000", "warn"),
                        ("http://gpu-laptop:9000", "warn"), ("http://app.example.org", "refuse"), ("https://gpu-laptop.local:8443", "allow")]
        let got = verdicts.map { v -> String in switch ServerURL.evaluate(v.0) { case .allow: "allow"; case .warn: "warn"; case .refuse: "refuse" } }
        check("9a policy", got == verdicts.map(\.1), "evaluate: \(zip(verdicts.map(\.0), got).map { "\($0) \($1)" })")
        let plain = "http://qa77b.localhost:\(up.port)"
        let plainOrigin = ServerURL.origin(of: plain)!
        var pc = DictateConfig(); pc.appURL = plain; pc.auth = .keychain
        try? secrets.setSecret(StoredSecret(value: "qa-password"), for: plainOrigin)
        await up.reset()
        func pclient() -> AppClient { AppClient(config: pc, transport: transport, configPath: confPath, secrets: secrets) }
        let hp = await pclient().health(forget: true)
        let tp = await take(pclient(), audio)
        var tpOK = false
        if case .plainPasswordBlocked? = tp { tpOK = true }
        let l9b = await up.log()
        check("9b password blocked", hp.reason == .blocked && tpOK && l9b.isEmpty,
              "password over \(plain): health \(hp.reason), take \(String(describing: tp)); upstream saw \(l9b.count) requests")
        let ptr = ServerTestRunner(config: { pc }, transport: transport, secrets: secrets, trust: trust)
        await ptr.run()
        let sentNoSecret = await up.log()
        check("9c Test blocked", ptr.lines[1].status == .warn && ptr.lines[1].text == "Not encrypted (http)" && ptr.lines[2].status == .failed
              && ptr.lines[2].text == "This sends the console password unencrypted." && ptr.lines[2].offersSendAnyway && sentNoSecret.allSatisfy { $0.auth.isEmpty },
              ptr.lines.map { "\($0.title): \($0.status) \($0.text)" }.joined(separator: " | ") + " — requests that left: \(sentNoSecret.map { "\($0.path) auth=\"\($0.auth)\"" })")
        pc.allowPlainPassword = "http://qa77b.localhost:\(other.port)"          // Send Anyway for ANOTHER origin
        let hOther = await pclient().health(forget: true)
        check("9d per origin", hOther.reason == .blocked, "Send Anyway remembered for another origin does not unblock this one (\(hOther.reason))")
        await up.reset()
        pc.allowPlainPassword = plainOrigin                                      // Send Anyway for this origin
        let hAllow = await pclient().health(forget: true)
        let tAllow = await take(pclient(), audio)
        let lAllow = await up.log()
        check("9e Send Anyway", hAllow.ok && tAllow == nil && lAllow.allSatisfy { $0.auth.hasPrefix("Bearer qa-pa") }, "after Send Anyway: state \(hAllow.ok), take \(String(describing: tAllow)); upstream saw \(lAllow.count) requests with the password")
        pc.allowPlainPassword = ""
        try? secrets.setSecret(StoredSecret(value: key), for: plainOrigin)       // a wak_ key over plain http: only a warning
        await up.reset()
        let hk = await pclient().health(forget: true)
        let tk = await take(pclient(), audio)
        let ktr = ServerTestRunner(config: { pc }, transport: transport, secrets: secrets, trust: trust)
        await ktr.run()
        check("9f key only warns", hk.ok && tk == nil && ktr.lines[1].status == .warn && ktr.lines[2].status == .ok,
              "wak_ key over plain http: state \(hk.ok), take \(String(describing: tk)), Test: \(ktr.lines[1].status) / \(ktr.lines[2].text)")

        // ── summary ──────────────────────────────────────────────────────────────────────────────────────────────────
        let failed = rows.filter { !$0.ok }
        print("\ntest_tls: \(rows.count - failed.count) passed, \(failed.count) failed")
        for f in failed { print("  FAILED \(f.id)") }
        exit(failed.isEmpty ? 0 : 1)
    }
}
