// P12 S4/S8/N1–N3 — the native console window's state (no views here; the SwiftUI window reads it). One `@Observable`
// model: the p12d-02 connecting states, the p12w-5 "Starting the server…" states, History, the job page and the saved
// copies (ConsoleCache).
import DictateCore
import Foundation
import Observation

@MainActor @Observable public final class ConsoleModel {
    /// The approved p12d-02 / p12w-5 states.
    public enum State: Equatable, Sendable {
        case connecting
        /// 401: ask for the console password; `wrong` = one was already tried.
        case needsPassword(wrong: Bool)
        /// The pin stop (changed, or a first contact to approve); nothing was sent.
        case certificate(CertificateIssue)
        /// Network error / other HTTP answer.
        case unreachable(String)
        /// `app.api` above the app's `ConsoleAPI.consoleAPI`: the app still works, the list loads under the banner.
        case serverNewer
        /// `app.api` missing or lower, or a route answers 404/405: *Server is older — update the server*.
        case serverOlder
        case connected
        /// p12w-5 a: this Mac's container was started; `seconds` = how long it has been waited for.
        case starting(seconds: Int)
        /// p12w-5 b: no such container (`make up` never ran here).
        case notSetUp
        /// p12w-5 c: docker missing or Kiri not running.
        case cannotStart
        /// The container exists but docker could not start it; docker's own words.
        case startFailed(String)
        /// p12w-5 d: started, but no answer after `startTimeout`.
        case noAnswer
    }

    public private(set) var state = State.connecting
    public private(set) var health: ConsoleHealth?
    public private(set) var settings: ConsoleSettings?
    public private(set) var jobs: [ConsoleJob] = []
    public private(set) var nextCursor: String?
    /// The change feed is connected (false = capsule *Not updating*).
    public private(set) var feedLive = false
    /// A Keychain problem in words (the window shows it); the password still works for this run.
    public private(set) var notice: String?
    /// The job page (G2a): the open job, and its audio for the player.
    public private(set) var openJob: JobDetail?
    public private(set) var audio = AudioState.none
    public enum AudioState: Equatable, Sendable {
        case none, loading
        /// A temp file the player opens; `closeJob()` deletes it.
        case ready(URL)
        /// 410: the retention policy deleted it ("audio deleted").
        case deleted
        case failed
    }
    /// Saved copies (N3): History and opened jobs read from the Mac, read-only, after the server was unreachable.
    public private(set) var savedMode = false
    /// Saved mode only: the job that was opened has no saved copy (the page says *Not saved*).
    public private(set) var notSavedID: String?
    /// The History filters; call `reload()` after changing them.
    public var query = JobsQuery()

    public let appURL: String
    public let trust: TrustStore
    @ObservationIgnored private var password: String
    @ObservationIgnored private var unsaved: String?
    @ObservationIgnored private let allowPlainPassword: String
    @ObservationIgnored private let secrets: any SecretStore
    @ObservationIgnored private let transport: any HTTPTransport
    @ObservationIgnored private let sse: SSEClient
    @ObservationIgnored private let clientID = "mac-" + UUID().uuidString.lowercased()
    @ObservationIgnored private(set) var feed: Task<Void, Never>?
    /// Bumped by stopFeed/startFeed: a connect() that was in flight when the window closed starts no feed.
    @ObservationIgnored private var feedGen = 0
    @ObservationIgnored private var helloSeen = false
    @ObservationIgnored private let server: LocalServer?
    @ObservationIgnored private let pollInterval: Duration
    @ObservationIgnored private let startTimeout: Duration
    /// Bumped by every start: an older start that wakes up finds it was replaced (or cancelled) and leaves the state alone.
    @ObservationIgnored private var startGen = 0
    /// Bumped by open/closeJob: a download that was in flight for another job finds it was replaced.
    @ObservationIgnored private var jobGen = 0
    @ObservationIgnored private let cache: ConsoleCache?
    /// The last failure was `ConsoleError.unreachable` (not 401, a pin stop or an HTTP status): the only one saved copies answer.
    @ObservationIgnored private var lastUnreachable = false
    @ObservationIgnored private var audioTask: Task<Result<URL, ConsoleError>, Never>?

    /// `password`: what dictate.conf holds for this Mac's own server (leave empty to read the Keychain entry of the origin).
    /// `server`: nil = never start anything (a remote server, or a test).
    public init(appURL: String, password: String = "", allowPlainPassword: String = "", secrets: any SecretStore = KeychainStore.login,
                transport: any HTTPTransport = URLSessionTransport.shared, trust: TrustStore = .shared, server: LocalServer? = nil,
                pollInterval: Duration = .seconds(2), startTimeout: Duration = .seconds(120),
                cacheRoot: String? = nil) {
        self.appURL = appURL
        self.password = password
        self.allowPlainPassword = allowPlainPassword
        self.secrets = secrets
        self.transport = transport
        self.trust = trust
        self.server = server
        self.pollInterval = pollInterval
        self.startTimeout = startTimeout
        cache = cacheRoot.map { ConsoleCache(root: $0, origin: ServerURL.origin(of: appURL) ?? appURL) }   // nil = no saved copies (tests, previews)
        sse = SSEClient(trust: trust)
    }

    /// A quit or crash left temp audio behind: delete ours from earlier runs.
    public static func sweepAudio() {
        let dir = FileManager.default.temporaryDirectory
        for f in (try? FileManager.default.contentsOfDirectory(atPath: dir.path)) ?? [] where f.hasPrefix(ConsoleAPI.audioPrefix) {
            try? FileManager.default.removeItem(at: dir.appendingPathComponent(f))
        }
    }

    public var api: ConsoleAPI {
        ConsoleAPI(appURL: appURL, password: password, allowPlainPassword: allowPlainPassword, clientID: clientID, transport: transport)
    }

    /// Show Saved Copies: the server is unreachable (not 401, a pin stop or an HTTP status) and this origin has a saved History.
    public var hasSavedCopy: Bool { lastUnreachable && cache?.hasJobs == true }

    /// Saved mode: this job has a saved copy (History rows show the rest as not saved).
    public func isSaved(_ id: String) -> Bool { cache?.has(id) == true }

    /// The saved copy of a job (saved mode's open and Copy text).
    public func savedJob(_ id: String) -> JobDetail? { cache?.job(id).flatMap { try? ConsoleAPI.decode($0) } }

    /// *Show Saved Copies*: History from `jobs.json`, read-only (needs `hasSavedCopy`; a bad file says so and stays on *Can't reach*).
    public func showSavedCopies() {
        guard hasSavedCopy, let data = cache?.jobs() else { return }
        guard let page: JobPage = try? ConsoleAPI.decode(data) else { cache?.removeAll(); return }   // corrupt: the button goes away
        stopFeed()
        closeJob()
        jobs = page.items
        nextCursor = nil
        savedMode = true
        state = .connected
    }

    public static func versionState(_ h: ConsoleHealth) -> State? {
        guard let api = h.app?.api else { return .serverOlder }
        return api > ConsoleAPI.consoleAPI ? .serverNewer : api < ConsoleAPI.consoleAPI ? .serverOlder : nil
    }

    /// Render and tests only: put the model in one state with [sample] data, without a server (also the S8 states).
    public func preview(_ state: State, health: ConsoleHealth?, jobs: [ConsoleJob] = [], feedLive: Bool = true, nextCursor: String? = nil,
                        openJob: JobDetail? = nil, audio: AudioState = .none, savedMode: Bool = false, notSavedID: String? = nil) {
        self.state = state
        self.savedMode = savedMode
        self.notSavedID = notSavedID
        self.openJob = openJob
        self.audio = audio
        self.health = health
        self.jobs = jobs
        self.feedLive = feedLive
        self.nextCursor = nextCursor
        if case .unreachable = state { lastUnreachable = true }   // Show Saved Copies when a cache is given
    }

    // MARK: connect

    /// Health (and the version check) → connected. A down server on this Mac is started once when `autoStart` (Open Console…,
    /// Try Again). Safe to call again.
    public func connect(autoStart: Bool = true) async {
        if password.isEmpty { loadSavedPassword() }
        let gen = feedGen
        do {
            let h = try await api.health()
            cache?.removeOthers()                                   // a server change drops the old server's copies
            health = h
            if let p = unsaved { save(p); unsaved = nil }        // the server answered: the password was not refused
            savedMode = false; lastUnreachable = false
            let v = Self.versionState(h)
            if v == .serverOlder { state = .serverOlder; return }
            // Server newer: the app still works (p12d-02 d), the list loads under the banner.
            settings = try await api.settings()
            try await load(query)
            state = v ?? .connected
            if gen == feedGen { startFeed() }
        } catch {
            if autoStart, let server, LocalServer.isDown(error) { savedMode = false; lastUnreachable = true; await start(server) } else { apply(error) }
        }
    }

    /// The password sheet's Sign In: try it, and keep it in the Keychain once the server has taken it.
    public func submitPassword(_ pw: String) async {
        stopFeed()                                                  // the feed carries the old password
        password = pw
        unsaved = pw
        await connect()
    }

    /// First page with the current filters (replaces the list). Errors keep the old list.
    public func reload() async {
        guard !savedMode else { return }
        do { try await load(query) } catch { apply(error) }
    }

    /// The next page. A failure keeps the list and the state (the window shows it in its alert); a 401 asks for the password.
    public func loadMore() async throws(ConsoleError) {
        guard !savedMode, let cursor = nextCursor else { return }
        let asked = query
        var q = asked
        q.cursor = cursor
        let page: JobPage
        do { page = try await api.jobs(q) } catch { noteAuth(error); throw error }
        guard asked == query else { return }                        // the filters changed meanwhile: that page is stale
        let known = Set(jobs.map(\.id))
        jobs += page.items.filter { !known.contains($0.id) }
        nextCursor = page.nextCursor
    }

    /// Retry a job (the answer is the new job); the list is refetched. Throws the typed error for the window's alert.
    public func retry(_ id: String) async throws(ConsoleError) {
        guard !savedMode else { throw Self.offline }
        do { _ = try await api.retry(id) } catch { noteAuth(error); throw error }
        await reload()
    }

    public func delete(_ id: String) async throws(ConsoleError) {
        guard !savedMode else { throw Self.offline }
        do { try await api.delete(id) } catch { noteAuth(error); throw error }
        cache?.remove(id)
        jobs.removeAll { $0.id == id }
    }

    private static let offline = ConsoleError.unreachable("Offline — showing saved copies")

    private func load(_ q: JobsQuery) async throws(ConsoleError) {
        var first = q
        first.cursor = ""
        let raw = try await api.jobsRaw(first)
        let page: JobPage = try ConsoleAPI.decode(raw)
        // Only the default History (no filters) is kept: a search or a filter is not what the offline list shows.
        if q == HistoryFilters().query() { cache?.saveJobs(raw, retentionDays: settings?.transcriptRetentionDays) }
        guard q == query else { return }                            // a newer filter's request answers for the list
        jobs = page.items
        nextCursor = page.nextCursor
    }

    /// Open the job page: the detail (throws the typed error; a 401 asks for the password), then the audio into a temp file
    /// (its failure only sets `audio`, the transcript still shows). Replaces any open job; stale answers are dropped.
    public func open(_ id: String) async throws(ConsoleError) {
        closeJob()
        let gen = jobGen
        if savedMode {
            if let d = savedJob(id) { openJob = d } else { notSavedID = id }
            return
        }
        let raw: Data
        let d: JobDetail
        do { raw = try await api.jobRaw(id); d = try ConsoleAPI.decode(raw) } catch {
            noteAuth(error)
            if error.status == 404 { cache?.remove(id) }
            throw error
        }
        guard gen == jobGen else { return }
        cache?.saveJob(id, raw, retentionDays: settings?.transcriptRetentionDays)
        openJob = d
        guard d.job.audioAvailable != false else { audio = .deleted; return }
        await loadAudio(id, d.job.filename, gen)
    }

    /// Try Again on the player: download only the audio again, the open job stays.
    public func retryAudio() async {
        guard let j = openJob?.job else { return }
        await loadAudio(j.id, j.filename, jobGen)
    }

    private func loadAudio(_ id: String, _ fileName: String, _ gen: Int) async {
        audio = .loading
        let api = api
        let task = Task { () async -> Result<URL, ConsoleError> in
            do throws(ConsoleError) { return .success(try await api.audio(id, fileName: fileName)) } catch { return .failure(error) }
        }
        audioTask?.cancel()
        audioTask = task
        let file: URL
        do { file = try await task.value.get() } catch {
            noteAuth(error)
            if gen == jobGen { audio = error.status == 410 ? .deleted : .failed }
            return
        }
        if gen == jobGen { audio = .ready(file) } else { try? FileManager.default.removeItem(at: file) }
    }

    /// The page closed (or the job is gone): forget it and delete the temp audio.
    public func closeJob() {
        jobGen += 1
        audioTask?.cancel()
        audioTask = nil
        if case let .ready(f) = audio { try? FileManager.default.removeItem(at: f) }
        openJob = nil
        notSavedID = nil
        audio = .none
    }

    private func noteAuth(_ e: ConsoleError) { if e.status == 401 { state = .needsPassword(wrong: !password.isEmpty) } }

    /// p12w-5: `docker start`, then poll health every `pollInterval` until `startTimeout` has passed on the clock.
    private func start(_ server: LocalServer) async {
        startGen += 1
        let gen = startGen
        state = .starting(seconds: 0)
        let result = await server.start()
        guard stillCurrent(gen) else { return }
        switch result {
        case .notSetUp: state = .notSetUp; return
        case .kiriNotRunning: state = .cannotStart; return
        case let .failed(why): state = .startFailed(why); return
        case .started: break
        }
        let clock = ContinuousClock()
        let began = clock.now
        let deadline = began.advanced(by: startTimeout)
        while clock.now < deadline {
            try? await Task.sleep(for: pollInterval)
            guard stillCurrent(gen) else { return }
            let down: Bool
            do { _ = try await api.health(); down = false } catch { down = LocalServer.isDown(error) }
            guard stillCurrent(gen) else { return }
            if !down { await connect(autoStart: false); return }  // any answer (even a 401 or a pin stop) = it is up
            state = .starting(seconds: Int((clock.now - began).components.seconds))
        }
        state = .noAnswer
    }

    /// False when a newer start took over (it owns the state), or this one was cancelled (never leave "Starting…" behind).
    private func stillCurrent(_ gen: Int) -> Bool {
        if gen != startGen { return false }
        if Task.isCancelled {
            if case .starting = state { state = .connecting }
            return false
        }
        return true
    }

    private func apply(_ e: ConsoleError) {
        savedMode = false
        lastUnreachable = false
        switch e {
        case .http(401, _): state = .needsPassword(wrong: !password.isEmpty)
        case .http(404, _), .http(405, _): state = .serverOlder
        case let .http(status, _): state = .unreachable("The server answered \(status)")
        case let .certificate(issue): state = .certificate(issue)
        case let .blocked(origin): state = .unreachable("The console password is not sent over plain http (\(origin))")
        case let .unreachable(d): state = .unreachable(d); lastUnreachable = true
        case .badReply: state = .unreachable("The server's answer was not understood")
        }
    }

    // MARK: Keychain (the existing store; its own item, so a paired `wak_` key of the same origin is never replaced)

    /// The console password's Keychain account: the origin + `/#console`, beside the origin's dictation item.
    public static func consoleAccount(_ origin: String) -> String { origin + "/#console" }

    private func loadSavedPassword() {
        guard let origin = ServerURL.origin(of: appURL) else { return }
        do {
            // The console's own item; else the origin's item when it is a password (one saved before S4).
            // A paired `wak_` key opens /v1 only: never sent to /api.
            for account in [Self.consoleAccount(origin), origin] {
                if let s = try secrets.secret(for: account), CredentialKind.of(secret: s.value) == .password { password = s.value; return }
            }
        } catch { notice = "Could not read the Keychain: \(error)" }
    }

    private func save(_ pw: String) {
        guard let origin = ServerURL.origin(of: appURL) else { return }
        do { try secrets.setSecret(StoredSecret(value: pw), for: Self.consoleAccount(origin)) } catch {
            notice = "Could not save the password in the Keychain: \(error)"
        }
    }

    // MARK: change feed

    private enum FeedItem: Sendable { case live(Bool), event(ConsoleEvent), ended(ConsoleError) }

    /// Start the feed (connect() does it once the first page is in). Needs `https`, or http to this Mac.
    public func startFeed() {
        guard feed == nil, !Task.isCancelled else { return }
        feedGen += 1
        let gen = feedGen
        let url: URL
        do { url = try api.url("/api/events") } catch { apply(error); return }
        let (items, out) = AsyncStream<FeedItem>.makeStream()
        let (client, auth) = (sse, api.authorization)
        let run = Task.detached {
            let err = await client.run(url, authorization: auth, onConnect: { out.yield(.live(true)) }, onDrop: { out.yield(.live(false)) },
                                       onEvent: { out.yield(.event(ConsoleEvent($0))) })
            if let err { out.yield(.ended(err)) }
            out.finish()
        }
        feed = Task { [weak self] in
            for await item in items {
                guard let self else { break }
                switch item {
                case let .live(on): feedLive = on
                case let .event(e): await handle(e)
                case let .ended(e):
                    guard gen == feedGen else { break }                // a stopped feed's last word
                    feed = nil
                    feedLive = false
                    // Plain http to another machine: the list works, it just does not update (capsule *Not updating*).
                    if case .blocked = e { break }
                    apply(e)
                }
            }
            run.cancel()
        }
    }

    public func stopFeed() {
        feed?.cancel()
        feed = nil
        feedGen += 1
        helloSeen = false
        feedLive = false
    }

    /// A feed event → the smallest refetch. Every `hello` after the first means events may have been missed.
    func handle(_ e: ConsoleEvent) async {
        switch e {
        case .hello:
            if helloSeen { await reload(); await refreshHealth() }
            helloSeen = true
        case let .change(topic, origin):
            guard origin != clientID else { return }                       // our own change
            if topic == "meetings" { await reload() }                      // titles and sub-lines
            if topic == "auth" || topic == "settings" { await connect() }  // a 401 turns into the password sheet
        case let .job(j):
            guard let i = jobs.firstIndex(where: { $0.id == j.id }) else { await reload(); return }
            var j = j
            j.meeting = j.meeting ?? jobs[i].meeting                       // SSE `job` events carry no meeting summary
            let changed = openJob?.job.id == j.id && (openJob?.job.status != j.status || openJob?.job.segmentCount != j.segmentCount)
            jobs[i] = j
            let gen = jobGen
            if changed, let d = try? await api.job(j.id), gen == jobGen, openJob?.job.id == j.id { openJob = d }   // the lines arrived: keep the audio
        case let .jobDeleted(id):
            jobs.removeAll { $0.id == id }
            cache?.remove(id)
            if openJob?.job.id == id { closeJob() }
        case .health: await refreshHealth()
        case .other: break
        }
    }

    private func refreshHealth() async {
        do {
            let h = try await api.health()
            health = h
            if state == .connected, let v = Self.versionState(h) { state = v }
        } catch { apply(error) }
    }
}
