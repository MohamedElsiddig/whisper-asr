// P12 S4/S8/N1–N3: the native console window's connection states (p12d-02), History, the job page and the local server's auto-start (p12w-5).
@testable import DictateConsole
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

/// Poll until `cond` or ~5 s.
@MainActor func waitFor(_ cond: () -> Bool) async -> Bool {
    for _ in 0..<500 { if cond() { return true }; try? await Task.sleep(nanoseconds: 10_000_000) }
    return cond()
}

struct FailingTransport: HTTPTransport {
    let error: TransportError
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse { throw error }
}

/// Answers by request (status, JSON body), after the answer's own wait.
struct StubTransport: HTTPTransport {
    let answer: @Sendable (HTTPRequest) async -> (Int, String)
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        let (status, body) = await answer(request)
        return HTTPResponse(status: status, headers: ["Content-Type": "application/json"], body: Data(body.utf8))
    }
}

/// A plain `/api` server for the stub: health, settings and `jobs` (by request) answer 200.
func stubServer(jobs: @escaping @Sendable (HTTPRequest) async -> String = { _ in #"{"items": [], "next_cursor": null}"# }) -> StubTransport {
    StubTransport { r in
        switch r.url.path {
        case "/api/health": return (200, healthJSON(api: 1))
        case "/api/settings": return (200, #"{"access_password_set": false}"#)
        default: return (200, await jobs(r))
        }
    }
}

final class Flag: @unchecked Sendable {
    private let lock = NSLock()
    private var n = 0
    func set() { lock.withLock { n += 1 } }
    var isSet: Bool { count > 0 }
    var count: Int { lock.withLock { n } }
}

func healthJSON(api: Int?) -> String {
    #"{"status": "healthy", "app": {"version": "0.1.0"\#(api.map { ", \"api\": \($0)" } ?? "")}, "worker": {"online": true, "device": "mlx"}}"#
}

func jobJSON(_ id: String, status: String = "done", meeting: String? = nil) -> String {
    #"{"id": "\#(id)", "filename": "\#(id).wav", "source": "upload", "status": "\#(status)", "created_at": "2026-11-09T14:05:00Z"\#(meeting.map { ", \"meeting\": \($0)" } ?? "")}"#
}

/// Down (connection refused) until `up` is set; then the real URLSession answers (a FakeApp).
struct GatedTransport: HTTPTransport {
    let up: Flag
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        guard up.isSet else { throw TransportError("connection refused") }
        return try await URLSessionTransport().send(request)
    }
}

/// Records every command and answers the scripted result; `onRun` is what the command "does" (bring the server up).
final class FakeRunner: ProcessRunner, @unchecked Sendable {
    private let lock = NSLock()
    private var _calls: [[String]] = []
    let result: ProcessResult
    let onRun: @Sendable () -> Void
    init(_ result: ProcessResult, onRun: @escaping @Sendable () -> Void = {}) { self.result = result; self.onRun = onRun }
    var calls: [[String]] { lock.withLock { _calls } }
    func run(_ executable: String, _ arguments: [String]) async -> ProcessResult {
        lock.withLock { _calls.append([executable] + arguments) }
        onRun()
        return result
    }
}

@MainActor @Suite("console model", .serialized)
struct ConsoleModelTests {
    let origin = "https://gpu-laptop.local:8443"
    let mac = "http://127.0.0.1:9000"

    func app(api: Int? = 1, jobs: [String] = [jobJSON("j1"), jobJSON("j2")], password: String = "") async throws -> (FakeApp, String) {
        let app = FakeApp()
        app.update {
            $0.healthBody = healthJSON(api: api)
            $0.jobsBody = #"{"items": [\#(jobs.joined(separator: ","))], "next_cursor": null}"#
            $0.consolePassword = password
        }
        return (app, try await app.start())
    }

    func model(_ url: String, secrets: any SecretStore = MemorySecretStore(), password: String = "") -> ConsoleModel {
        ConsoleModel(appURL: url, password: password, secrets: secrets, transport: URLSessionTransport(), trust: TrustStore())
    }

    @Test func aWrongThenARightPasswordIsAskedOnceAndKept() async throws {
        let kc = try TempKeychain()
        defer { kc.delete() }
        let (app, url) = try await app(password: "s3cret")
        defer { app.stop() }
        let account = ConsoleModel.consoleAccount(try #require(ServerURL.origin(of: url)))
        let m = model(url, secrets: kc.store)
        await m.connect()
        #expect(m.state == .needsPassword(wrong: false))
        await m.submitPassword("nope")
        #expect(m.state == .needsPassword(wrong: true))
        #expect(try kc.store.secret(for: account) == nil, "a refused password is not saved")
        await m.submitPassword("s3cret")
        m.stopFeed()
        #expect(m.state == .connected)
        #expect(try kc.store.secret(for: account)?.value == "s3cret")
        #expect(try kc.store.secret(for: url) == nil, "the dictation item of the origin is not written")
        let again = model(url, secrets: kc.store)             // next launch: the saved password, no sheet
        await again.connect()
        again.stopFeed()
        #expect(again.state == .connected)
    }

    /// A paired remote Mac: the origin's item holds the `wak_` key. The console password goes in its own item beside it,
    /// so it is asked once (not every launch) and the key is never replaced nor sent to /api.
    @Test func aPairedDictationKeyStaysAndTheConsolePasswordIsAskedOnce() async throws {
        let kc = try TempKeychain()
        defer { kc.delete() }
        let (app, url) = try await app(password: "s3cret")
        defer { app.stop() }
        let key = StoredSecret(value: "wak_k3x9test0123456789abcdef", device: "mac", keyID: "key-1")
        try kc.store.setSecret(key, for: url)
        let m = model(url, secrets: kc.store)
        await m.connect()
        #expect(m.state == .needsPassword(wrong: false), "the key is not a console password")
        let keyAuth = "Basic " + Data("dictate:\(key.value)".utf8).base64EncodedString()
        #expect(!app.requests.contains { $0.header("authorization") == keyAuth }, "the key is never sent to /api")
        await m.submitPassword("s3cret")
        m.stopFeed()
        #expect(m.state == .connected && m.notice == nil)
        let fresh = KeychainStore(keychain: kc.keychain)          // no cache: what is really in the keychain file
        #expect(try fresh.secret(for: url)?.value == key.value)
        #expect(try fresh.secret(for: ConsoleModel.consoleAccount(try #require(ServerURL.origin(of: url))))?.value == "s3cret")
        let again = model(url, secrets: fresh)                    // next launch: no sheet
        await again.connect()
        again.stopFeed()
        #expect(again.state == .connected)
    }

    @Test func aConfPasswordForThisMacNeedsNoKeychain() async throws {
        let (app, url) = try await app(password: "s3cret")
        defer { app.stop() }
        let m = model(url, secrets: MemorySecretStore(), password: "s3cret")
        await m.connect()
        m.stopFeed()
        #expect(m.state == .connected)
    }

    @Test func pinMismatchIsCertificateChanged() async {
        let issue = CertificateIssue.changed(CertificateChange(origin: origin, pinned: TLSFingerprint(sha256: Data(repeating: 1, count: 32))!,
                                                               now: TLSFingerprint(sha256: Data(repeating: 2, count: 32))!))
        let m = ConsoleModel(appURL: origin, secrets: MemorySecretStore(), transport: FailingTransport(error: TransportError("changed", stop: .certificate(issue))),
                             trust: TrustStore())
        await m.connect()
        #expect(m.state == .certificate(issue))
    }

    @Test func unreachableRemoteServerIsNeverStarted() async {
        let runner = FakeRunner(ProcessResult(status: 0))
        let m = ConsoleModel(appURL: origin, secrets: MemorySecretStore(), transport: GatedTransport(up: Flag()), trust: TrustStore(),
                             server: LocalServer.forThisMac(appURL: origin, runner: runner))
        await m.connect()
        guard case .unreachable = m.state else { Issue.record("\(m.state)"); return }
        #expect(runner.calls.isEmpty)
        #expect(LocalServer.forThisMac(appURL: origin) == nil && LocalServer.forThisMac(appURL: mac) != nil)
    }

    @Test func aPlainHttpRemoteServerWithAPasswordIsBlocked() async {
        let m = ConsoleModel(appURL: "http://192.168.1.50:9000", password: "pw", secrets: MemorySecretStore(),
                             transport: GatedTransport(up: Flag()), trust: TrustStore())
        await m.connect()
        #expect(m.state == .unreachable("The console password is not sent over plain http (http://192.168.1.50:9000)"))
    }

    // MARK: S8 auto-start (fake runner, fake transport: the live container is never touched)

    /// Down until `up` is set; then `url` answers (a FakeApp: connect also loads the list and the feed, never this Mac's live server).
    func started(_ runner: FakeRunner, up: Flag, url: String? = nil, timeout: Duration = .seconds(2)) -> ConsoleModel {
        let server = LocalServer(docker: "/fake/docker", container: "whisper-asr-app-1", runner: runner)
        return ConsoleModel(appURL: url ?? mac, secrets: MemorySecretStore(), transport: GatedTransport(up: up), trust: TrustStore(),
                            server: server, pollInterval: .milliseconds(5), startTimeout: timeout)
    }

    @Test func aDownServerOnThisMacIsStartedAndWaitedFor() async throws {
        let (app, url) = try await app()
        defer { app.stop() }
        app.update { $0.eventsHoldOpen = true }                 // the feed stays up, so feedLive stays true
        let up = Flag()
        let runner = FakeRunner(ProcessResult(status: 0, output: "whisper-asr-app-1")) { up.set() }
        let m = started(runner, up: up, url: url)
        await m.connect()
        let live = await waitFor { m.feedLive }
        m.stopFeed()
        #expect(m.state == .connected && m.jobs.map(\.id) == ["j1", "j2"] && live, "the list loads and the feed goes live")
        #expect(runner.calls == [["/fake/docker", "start", "--", "whisper-asr-app-1"]], "only docker start, nothing else")
    }

    @Test func aServerThatAnswersIsNotStarted() async throws {
        let (app, url) = try await app()
        defer { app.stop() }
        let (locked, lockedURL) = try await self.app(password: "pw")
        defer { locked.stop() }
        let up = Flag()
        up.set()
        let runner = FakeRunner(ProcessResult(status: 0))
        let m = started(runner, up: up, url: url)
        await m.connect()
        m.stopFeed()
        #expect(m.state == .connected && runner.calls.isEmpty)
        let refused = started(runner, up: up, url: lockedURL)        // a 401 is an answer, not a down server
        await refused.connect()
        #expect(refused.state == .needsPassword(wrong: false) && runner.calls.isEmpty)
    }

    @Test func endingOneNotSetUp() async {
        let runner = FakeRunner(ProcessResult(status: 1, output: "Error response from daemon: No such container: whisper-asr-app-1"))
        let m = started(runner, up: Flag())
        await m.connect()
        #expect(m.state == .notSetUp)
    }

    @Test func endingTwoKiriNotRunning() async {
        let m = started(FakeRunner(ProcessResult(status: 1, output: "Cannot connect to the Docker daemon at unix:///x.sock")), up: Flag())
        await m.connect()
        #expect(m.state == .cannotStart)
        let noDocker = ConsoleModel(appURL: mac, secrets: MemorySecretStore(), transport: GatedTransport(up: Flag()), trust: TrustStore(),
                                    server: LocalServer(docker: nil, container: "x", runner: FakeRunner(ProcessResult(status: 0))))
        await noDocker.connect()
        #expect(noDocker.state == .cannotStart, "docker missing")
        let hung = started(FakeRunner(ProcessResult(status: nil, output: "")), up: Flag())
        await hung.connect()
        #expect(hung.state == .cannotStart, "docker killed after its timeout")
    }

    @Test func aContainerThatExistsButWillNotStartIsItsOwnEnding() async {
        let m = started(FakeRunner(ProcessResult(status: 1, output: "Error response from daemon: driver failed programming external connectivity: port is already allocated\n")), up: Flag())
        await m.connect()
        #expect(m.state == .startFailed("Error response from daemon: driver failed programming external connectivity: port is already allocated "))
    }

    @Test func aCancelledStartNeverLeavesStartingBehind() async {
        let m = started(FakeRunner(ProcessResult(status: 0)), up: Flag(), timeout: .seconds(30))
        let t = Task { await m.connect() }
        for _ in 0..<500 { if case .starting = m.state { break }; try? await Task.sleep(for: .milliseconds(10)) }
        t.cancel()                                                  // Try Again / reconnect() cancels the running connect
        await t.value
        #expect(m.state == .connecting)
    }

    @Test func aNewStartTakesOverFromACancelledOne() async throws {
        let (app, url) = try await app()
        defer { app.stop() }
        let up = Flag()
        let m = started(FakeRunner(ProcessResult(status: 0)), up: up, url: url, timeout: .seconds(30))
        let first = Task { await m.connect() }
        for _ in 0..<500 { if case .starting = m.state { break }; try? await Task.sleep(for: .milliseconds(10)) }
        first.cancel()
        let second = Task { await m.connect() }                     // reconnect(): the old one is cancelled, a new one starts
        await first.value
        up.set()
        await second.value
        m.stopFeed()
        #expect(m.state == .connected, "the old start woke up and left the new one's state alone")
    }

    @Test func theDeadlineIsTheClockNotASumOfSleeps() async {
        let m = started(FakeRunner(ProcessResult(status: 0)), up: Flag(), timeout: .milliseconds(120))
        let began = ContinuousClock.now
        await m.connect()
        #expect(m.state == .noAnswer && ContinuousClock.now - began < .seconds(2))
    }

    @Test func endingThreeNoAnswerAfterTheDeadline() async {
        let runner = FakeRunner(ProcessResult(status: 0))
        let m = started(runner, up: Flag(), timeout: .milliseconds(60))
        await m.connect()
        #expect(m.state == .noAnswer && runner.calls.count == 1)
    }

    @Test func tryAgainStartsAgain() async {
        let up = Flag()
        let runner = FakeRunner(ProcessResult(status: 1, output: "No such container"))
        let m = started(runner, up: up)
        await m.connect()
        #expect(m.state == .notSetUp)
        await m.connect()
        #expect(runner.calls.count == 2, "Try Again is a new attempt")
    }

    @Test func healthyLoadsHealthSettingsAndTheFirstPage() async throws {
        let (app, url) = try await app()
        defer { app.stop() }
        let m = model(url)
        await m.connect()
        m.stopFeed()
        #expect(m.state == .connected)
        #expect(m.health?.app?.api == 1 && m.health?.worker?.online == true && m.settings?.defaultLanguage == "en")
        #expect(m.jobs.map(\.id) == ["j1", "j2"])
    }

    @Test func unreachableKeepsTheLastList() async throws {
        let (app, url) = try await app()
        let m = model(url)
        await m.connect()
        m.stopFeed()
        #expect(m.jobs.count == 2)
        app.stop()
        await m.reload()
        guard case .unreachable = m.state else { Issue.record("\(m.state)"); return }
        #expect(m.jobs.map(\.id) == ["j1", "j2"], "the list stays, the window dims it")
    }

    @Test func serverNewerOlderAndMissingRoutes() async throws {
        for (api, want) in [(2, ConsoleModel.State.serverNewer), (0, .serverOlder), (nil, .serverOlder), (1, .connected)] as [(Int?, ConsoleModel.State)] {
            let (app, url) = try await app(api: api)
            let m = model(url)
            await m.connect()
            m.stopFeed()
            app.stop()
            #expect(m.state == want, Comment(rawValue: "app.api = \(String(describing: api))"))
            #expect(m.jobs.isEmpty == (want == .serverOlder), "server newer: the app still works, the list loads under the banner")
        }
        let (app, url) = try await app()
        defer { app.stop() }
        app.update { $0.jobsStatus = 404 }
        let m = model(url)
        await m.connect()
        #expect(m.state == .serverOlder, "a needed route answering 404")
        app.update { $0.jobsStatus = 405 }
        await m.reload()
        #expect(m.state == .serverOlder)
    }

    @Test func retryAndDeleteGoThroughTheClientAndUpdateTheList() async throws {
        let (app, url) = try await app()
        defer { app.stop() }
        let m = model(url)
        await m.connect()
        m.stopFeed()
        try await m.delete("j1")
        #expect(m.jobs.map(\.id) == ["j2"])
        #expect(app.requests.contains { $0.method == "DELETE" && $0.header("x-client-id")?.hasPrefix("mac-") == true })
        try await m.retry("j2")
        #expect(app.requests(path: "/api/jobs/j2/retry").count == 1)
        app.update { $0.deleteStatus = 404 }
        do { try await m.delete("j2"); Issue.record("expected 404") } catch { #expect(error.status == 404) }
        #expect(m.state == .connected, "a 404 on one job is not an older server")
    }

    @Test func feedEventsUpdateTheList() async throws {
        let (app, url) = try await app(jobs: [jobJSON("j1", status: "queued", meeting: #"{"id": "m1", "title": "Sync", "attendees": 2}"#), jobJSON("j2")])
        defer { app.stop() }
        app.update { $0.eventsBody = "event: hello\ndata: {}\n\nevent: job\ndata: \(jobJSON("j1", status: "running"))\n\n" }
        let m = model(url)
        await m.connect()
        let updated = await waitFor { m.jobs.first?.status == "running" }
        m.stopFeed()
        #expect(updated)
        #expect(m.jobs[0].meeting?.title == "Sync", "an SSE job has no meeting summary: the known one is kept")

        await m.handle(.jobDeleted(id: "j2"))
        #expect(m.jobs.map(\.id) == ["j1"])
        app.update { $0.jobsBody = #"{"items": [\#(jobJSON("j1")), \#(jobJSON("j3"))], "next_cursor": null}"# }
        await m.handle(.job(try ConsoleAPI.decode(Data(jobJSON("j3").utf8))))       // a job the list does not know: refetch
        #expect(m.jobs.map(\.id) == ["j1", "j3"])
        let before = app.requests(path: "/api/jobs").count
        await m.handle(.change(topic: "meetings", origin: m.api.clientID))
        #expect(app.requests(path: "/api/jobs").count == before, "our own change is skipped")
        await m.handle(.change(topic: "meetings", origin: nil))
        #expect(app.requests(path: "/api/jobs").count == before + 1)
        await m.handle(.hello)                                  // first hello of this run: nothing to refetch
        #expect(app.requests(path: "/api/jobs").count == before + 1)
        await m.handle(.hello)                                  // a reconnect: refetch
        #expect(app.requests(path: "/api/jobs").count == before + 2)
    }

    @Test func aFeedThatIsRefusedTurnsIntoThePasswordSheet() async throws {
        let (app, url) = try await app(password: "s3cret")
        defer { app.stop() }
        let m = model(url, password: "s3cret")
        await m.connect()
        app.update { $0.consolePassword = "changed" }           // the owner changed the password
        m.stopFeed()
        m.startFeed()
        let asked = await waitFor { m.state == .needsPassword(wrong: true) }
        m.stopFeed()
        #expect(asked)
    }

    // W1: a window closed while connect() was in flight must leave no feed behind.
    @Test func aConnectInFlightWhenTheWindowClosesStartsNoFeed() async throws {
        let asked = Flag()
        let m = ConsoleModel(appURL: "https://app.local", secrets: MemorySecretStore(), transport: stubServer(jobs: { _ in
            asked.set()
            try? await Task.sleep(nanoseconds: 200_000_000)
            return #"{"items": [\#(jobJSON("j1"))], "next_cursor": null}"#
        }), trust: TrustStore())
        let t = Task { await m.connect() }
        #expect(await waitFor { asked.isSet })
        m.stopFeed()                                            // the window closes while connect() waits for the list
        await t.value
        #expect(m.state == .connected && m.jobs.count == 1)
        #expect(m.feed == nil)

        let cancelled = Task { @MainActor in
            while !Task.isCancelled { await Task.yield() }
            m.startFeed()
        }
        cancelled.cancel()
        await cancelled.value
        #expect(m.feed == nil, "a cancelled task starts no feed")
    }

    @Test func aQuietFeedEndsWhenItsTaskIsCancelled() async throws {
        let (app, url) = try await app()
        defer { app.stop() }
        app.update { $0.eventsHoldOpen = true; $0.eventsBody = ": keepalive\n\n" }
        let (connected, ended) = (Flag(), Flag())
        let client = SSEClient(trust: TrustStore())
        let events = try #require(URL(string: url + "/api/events"))
        let t = Task.detached {
            _ = await client.run(events, authorization: nil, onConnect: { connected.set() }, onDrop: {}, onEvent: { _ in })
            ended.set()
        }
        #expect(await waitFor { connected.isSet })
        try? await Task.sleep(nanoseconds: 100_000_000)        // inside the byte loop, nothing arriving
        t.cancel()
        #expect(await waitFor { ended.isSet }, "the run loop exits without an event")
    }

    // W2: plain http to another machine: the list loads, the feed is refused, the window stays connected.
    @Test func aPlainHttpRemoteServerStaysConnectedWithoutAFeed() async {
        let m = ConsoleModel(appURL: "http://192.168.1.50:9000", secrets: MemorySecretStore(),
                             transport: stubServer(jobs: { _ in #"{"items": [\#(jobJSON("j1"))], "next_cursor": null}"# }), trust: TrustStore())
        await m.connect()
        #expect(await waitFor { m.feed == nil })
        #expect(m.state == .connected && m.jobs.map(\.id) == ["j1"])
        #expect(!m.feedLive && m.capsule.text == "Not updating")
    }

    // W3: an older filter's slower answer never replaces a newer one.
    @Test func aSlowAnswerForOldFiltersIsDropped() async {
        let oldAsked = Flag()
        let m = ConsoleModel(appURL: "https://app.local", secrets: MemorySecretStore(), transport: stubServer(jobs: { r in
            let old = r.url.query?.contains("q=old") == true
            if old { oldAsked.set(); try? await Task.sleep(nanoseconds: 200_000_000) }
            return #"{"items": [\#(jobJSON(old ? "old" : "new"))], "next_cursor": "\#(old ? "c-old" : "c-new")"}"#
        }), trust: TrustStore())
        m.query.q = "old"
        let slow = Task { await m.reload() }
        #expect(await waitFor { oldAsked.count == 1 })
        m.query.q = "new"
        await m.reload()
        await slow.value
        #expect(m.jobs.map(\.id) == ["new"] && m.nextCursor == "c-new")

        m.query.q = "old"                                      // Load more sent, then the filter changes
        m.preview(.connected, health: nil, jobs: m.jobs, nextCursor: "c-new")
        let more = Task { try await m.loadMore() }
        #expect(await waitFor { oldAsked.count == 2 })
        m.query.q = "new"
        _ = try? await more.value
        #expect(m.jobs.map(\.id) == ["new"], "a page for the old filters is not appended")
    }

    @Test func aFailedLoadMoreKeepsTheListAndTheState() async throws {
        let (app, url) = try await app()
        defer { app.stop() }
        app.update { $0.jobsBody = #"{"items": [\#(jobJSON("j1"))], "next_cursor": "c2"}"# }
        let m = model(url)
        await m.connect()
        m.stopFeed()
        app.update { $0.jobsStatus = 500 }
        do { try await m.loadMore(); Issue.record("expected 500") } catch { #expect(error.status == 500) }
        #expect(m.state == .connected && m.jobs.map(\.id) == ["j1"] && m.nextCursor == "c2")
    }

    // MARK: job page (N2)

    func jobApp(_ audio: Data = Data(count: 64)) async throws -> (FakeApp, String) {
        let (app, url) = try await app(jobs: [jobJSON("job-1")])
        app.update { $0.jobAudio = audio; $0.jobDetailBody = jobJSON("job-1").replacingOccurrences(of: "}", with: #", "audio_available": true, "segments": [], "marks": []}"#) }
        return (app, url)
    }

    @Test func openLoadsTheDetailAndTheAudioFileClosingDeletesIt() async throws {
        let (app, url) = try await jobApp()
        defer { app.stop() }
        let m = model(url)
        try await m.open("job-1")
        #expect(m.openJob?.job.id == "job-1")
        guard case let .ready(f) = m.audio else { Issue.record("expected a file, got \(m.audio)"); return }
        #expect(FileManager.default.fileExists(atPath: f.path))
        m.closeJob()
        #expect(m.openJob == nil && m.audio == .none && !FileManager.default.fileExists(atPath: f.path))
    }

    @Test func retryAudioDownloadsAgainAndKeepsTheOpenJob() async throws {
        let (app, url) = try await jobApp()
        defer { app.stop() }
        let m = model(url)
        try await m.open("job-1")
        app.update { $0.jobAudioStatus = 500 }
        await m.retryAudio()
        #expect(m.audio == .failed && m.openJob?.job.id == "job-1")
        app.update { $0.jobAudioStatus = 200 }
        await m.retryAudio()
        guard case let .ready(f) = m.audio else { Issue.record("expected a file, got \(m.audio)"); return }
        m.closeJob()
        #expect(!FileManager.default.fileExists(atPath: f.path))
    }

    @Test func goneAudioIsAStateNotAnError() async throws {
        let (app, url) = try await jobApp()
        defer { app.stop() }
        app.update { $0.jobAudioStatus = 410 }
        let m = model(url)
        try await m.open("job-1")
        #expect(m.openJob != nil && m.audio == .deleted)
        app.update { $0.jobDetailBody = jobJSON("job-1").replacingOccurrences(of: "}", with: #", "audio_available": false}"#) }
        try await m.open("job-1")
        #expect(m.audio == .deleted)
        #expect(app.requests(path: "/api/jobs/job-1/audio").count == 1, "audio_available false asks for nothing")
    }

    @Test func a401AsksForThePassword() async throws {
        let (app, url) = try await app(password: "pw")
        defer { app.stop() }
        let m = model(url, password: "bad")
        do { try await m.open("job-1"); Issue.record("expected 401") } catch { #expect(error.status == 401) }
        #expect(m.state == .needsPassword(wrong: true) && m.openJob == nil)
    }

    @Test func aDeletedJobClosesThePageAndAChangedOneRefetches() async throws {
        let (app, url) = try await jobApp()
        defer { app.stop() }
        let m = model(url)
        await m.connect()
        m.stopFeed()
        try await m.open("job-1")
        app.update { $0.jobDetailBody = jobJSON("job-1", status: "failed").replacingOccurrences(of: "}", with: #", "audio_available": true, "segments": [], "marks": []}"#) }
        await m.handle(.job(try ConsoleAPI.decode(Data(jobJSON("job-1", status: "failed").utf8))))
        #expect(m.openJob?.job.status == "failed", "the open job's status changed: refetched")
        await m.handle(.jobDeleted(id: "job-1"))
        #expect(m.openJob == nil && m.audio == .none)
    }

    // MARK: LocalServer

    @Test func theDockerPathAndContainerNameFollowTheRepo() {
        let kiri = LocalServer.forThisMac(appURL: mac, environment: [:], home: "/Users/you", fileExists: { $0 == "/Users/you/.kiri/bin/docker" || $0 == "/usr/local/bin/docker" })
        #expect(kiri?.docker == "/Users/you/.kiri/bin/docker" && kiri?.container == "whisper-asr-app-1")
        let brew = LocalServer.forThisMac(appURL: "https://localhost:9000", environment: ["APP_CONTAINER": "my-app"], home: "/Users/you",
                                          fileExists: { $0 == "/opt/homebrew/bin/docker" })
        #expect(brew?.docker == "/opt/homebrew/bin/docker" && brew?.container == "my-app")
        #expect(LocalServer.forThisMac(appURL: mac, environment: [:], home: "/Users/you", fileExists: { _ in false })?.docker == nil)
    }
}
