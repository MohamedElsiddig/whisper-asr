// P12 N3 (plan §5.3/§10): saved copies — the cache files, and the model's saved mode.
@testable import DictateConsole
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

private func tempRoot() -> String { FileManager.default.temporaryDirectory.path + "/console-cache-test-" + UUID().uuidString }

private func setDate(_ path: String, daysAgo: Double) {
    try? FileManager.default.setAttributes([.modificationDate: Date().addingTimeInterval(-daysAgo * 86400)], ofItemAtPath: path)
}

private func jobFiles(_ c: ConsoleCache) -> Set<String> {
    Set(((try? FileManager.default.contentsOfDirectory(atPath: c.dir)) ?? []).filter { $0.hasPrefix("job-") })
}

@Suite("console cache files", .serialized)
struct ConsoleCacheTests {
    let origin = "https://gpu-laptop.local:8443"

    @Test func writesAndReadsTheRawBytesWithPrivateModes() throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let c = ConsoleCache(root: root, origin: origin)
        let raw = Data(#"{"items": [], "extra": "kept as it came"}"#.utf8)
        #expect(c.saveJobs(raw, retentionDays: nil) && c.saveJob("job-1", raw, retentionDays: nil))
        #expect(c.jobs() == raw && c.job("job-1") == raw && c.job("job-2") == nil)
        #expect(try AtomicFile.mode(c.dir + "/jobs.json") == 0o600 && AtomicFile.mode(c.dir + "/job-job-1.json") == 0o600)
        #expect(try AtomicFile.mode(c.dir) == 0o700)
        #expect(ConsoleCache(root: root, origin: "https://other.local").jobs() == nil, "one folder per origin")
    }

    @Test func keepsTheFiftyMostRecentlyOpened() throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let c = ConsoleCache(root: root, origin: origin)
        for i in 0..<50 { c.saveJob("j\(i)", Data("x".utf8), retentionDays: nil); setDate(c.dir + "/job-j\(i).json", daysAgo: Double(100 - i) / 100) }
        c.saveJob("j0", Data("again".utf8), retentionDays: nil)           // opened again: now the newest
        c.saveJob("new", Data("x".utf8), retentionDays: nil)               // the 51st: the oldest (j1) goes
        let files = jobFiles(c)
        #expect(files.count == 50 && files.contains("job-j0.json") && files.contains("job-new.json") && !files.contains("job-j1.json"))
    }

    @Test func refusesUnsafeJobIds() throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let c = ConsoleCache(root: root, origin: origin)
        for bad in ["", "../x", "a/b", "..\\x", "a b", String(repeating: "a", count: 65), "é"] {
            #expect(!c.saveJob(bad, Data("x".utf8), retentionDays: nil), "\(bad)")
            #expect(c.job(bad) == nil)
        }
        #expect(!FileManager.default.fileExists(atPath: root + "/x.json") && jobFiles(c).isEmpty)
        #expect(c.saveJob("01J8.Z-k_9", Data("x".utf8), retentionDays: nil), "ids with dots, dashes and underscores are fine")
    }

    private func jobAt(_ id: String, daysAgo: Double) -> Data {
        let f = ISO8601DateFormatter()
        return Data(#"{"id": "\#(id)", "created_at": "\#(f.string(from: Date().addingTimeInterval(-daysAgo * 86400)))"}"#.utf8)
    }

    @Test func retentionUsesTheJobsOwnDateAndReadHidesExpiredOffline() throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let c = ConsoleCache(root: root, origin: origin)
        c.saveJob("old", jobAt("old", daysAgo: 8), retentionDays: nil)
        c.saveJob("fresh", jobAt("fresh", daysAgo: 1), retentionDays: nil)
        c.saveJobs(Data(#"{"items": [{"id": "old", "created_at": "2020-01-01T00:00:00.000Z"}, {"id": "fresh", "created_at": "2999-01-01T00:00:00Z"}], "next_cursor": null}"#.utf8), retentionDays: nil)
        #expect(c.job("old") != nil, "no retention window = kept")
        c.saveJob("old", jobAt("old", daysAgo: 8), retentionDays: 7)     // re-opened: the file is new, the job is not
        #expect(c.job("old") == nil && c.job("fresh") != nil, "a re-opened old job is dropped")
        // offline: no write, only the last known window (kept in the folder) hides what the server has deleted
        c.saveJob("later", jobAt("later", daysAgo: 1), retentionDays: 7)
        setDate(c.dir + "/job-later.json", daysAgo: 0)
        let offline = ConsoleCache(root: root, origin: origin)
        let raw = try #require(offline.jobs())
        let items = (try JSONSerialization.jsonObject(with: raw) as? [String: Any])?["items"] as? [[String: Any]]
        #expect(items?.map { $0["id"] as? String } == ["fresh"], "the expired row is hidden when read")
        try Data(jobAt("fresh", daysAgo: 10)).write(to: URL(fileURLWithPath: c.dir + "/job-fresh.json"))
        #expect(offline.job("fresh") == nil && offline.job("later") != nil)
    }

    @Test func removeOneAllAndOtherOrigins() {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let c = ConsoleCache(root: root, origin: origin), other = ConsoleCache(root: root, origin: "https://old.local")
        c.saveJob("a", Data("x".utf8), retentionDays: nil); c.saveJob("b", Data("x".utf8), retentionDays: nil)
        other.saveJobs(Data("{}".utf8), retentionDays: nil)
        c.remove("a")
        #expect(c.job("a") == nil && c.job("b") != nil)
        c.removeOthers()
        #expect(other.jobs() == nil && c.job("b") != nil, "the server changed: only the current origin's folder stays")
        c.removeAll()
        #expect(c.job("b") == nil)
    }
}

@MainActor @Suite("console saved mode", .serialized)
struct ConsoleSavedModeTests {
    let origin = "https://gpu-laptop.local:8443"
    let page = #"{"items": [\#(jobJSON("j1")), \#(jobJSON("j2"))], "next_cursor": null}"#

    func seeded(_ root: String) -> ConsoleCache {
        let c = ConsoleCache(root: root, origin: origin)
        c.saveJobs(Data(page.utf8), retentionDays: nil)
        c.saveJob("j1", Data(jobJSON("j1").replacingOccurrences(of: "}", with: #", "segments": [], "marks": []}"#).utf8), retentionDays: nil)
        return c
    }

    func model(_ root: String, _ transport: any HTTPTransport, url: String? = nil) -> ConsoleModel {
        let m = ConsoleModel(appURL: url ?? origin, secrets: MemorySecretStore(), transport: transport, trust: TrustStore(), cacheRoot: root)
        m.query = HistoryFilters().query()
        return m
    }

    @Test func aSuccessfulFirstPageAndOpenAreSavedAndAJobDeletedEventPurgesIt() async throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let app = FakeApp()
        app.update { $0.healthBody = healthJSON(api: 1); $0.jobsBody = page; $0.jobDetailBody = jobJSON("j1").replacingOccurrences(of: "}", with: #", "segments": [], "marks": []}"#) }
        let url = try await app.start()
        defer { app.stop() }
        let m = model(root, URLSessionTransport(), url: url)
        await m.connect(autoStart: false)
        m.stopFeed()
        try await m.open("j1")
        let c = ConsoleCache(root: root, origin: ServerURL.origin(of: url)!)
        #expect(c.jobs() != nil && c.job("j1") != nil)
        await m.handle(.jobDeleted(id: "j1"))
        #expect(c.job("j1") == nil && c.jobs() != nil)
    }

    @Test func aFilteredListIsNotSaved() async throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let app = FakeApp()
        app.update { $0.healthBody = healthJSON(api: 1); $0.jobsBody = page }
        let url = try await app.start()
        defer { app.stop() }
        let m = model(root, URLSessionTransport(), url: url)
        m.query.q = "standup"
        await m.connect(autoStart: false)
        m.stopFeed()
        #expect(ConsoleCache(root: root, origin: ServerURL.origin(of: url)!).jobs() == nil)
    }

    @Test func a404OnOpenRemovesTheCopy() async throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let c = seeded(root)
        let app = FakeApp()
        app.update { $0.healthBody = healthJSON(api: 1); $0.jobDetailStatus = 404 }
        let url = try await app.start()
        defer { app.stop() }
        let own = ConsoleCache(root: root, origin: ServerURL.origin(of: url)!)
        own.saveJob("j1", Data("{}".utf8), retentionDays: nil)
        let m = model(root, URLSessionTransport(), url: url)
        do { try await m.open("j1"); Issue.record("expected 404") } catch { #expect(error.status == 404) }
        #expect(own.job("j1") == nil && c.job("j1") != nil, "only this origin's copy")
    }

    @Test func retentionFromTheServerSettingsIsAppliedOnWrite() async throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let app = FakeApp()
        app.update { $0.healthBody = healthJSON(api: 1); $0.jobsBody = page; $0.settingsBody = #"{"transcript_retention_days": 7}"# }
        let url = try await app.start()
        defer { app.stop() }
        let own = ConsoleCache(root: root, origin: ServerURL.origin(of: url)!)
        own.saveJob("stale", Data(#"{"created_at": "2020-01-01T00:00:00Z"}"#.utf8), retentionDays: nil)
        let m = model(root, URLSessionTransport(), url: url)
        await m.connect(autoStart: false)
        m.stopFeed()
        #expect(m.settings?.transcriptRetentionDays == 7 && own.job("stale") == nil && own.jobs() != nil)
    }

    @Test func aCorruptHistoryFileIsRemovedSoTheButtonGoesAway() async {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let c = seeded(root)
        try? Data("not json".utf8).write(to: URL(fileURLWithPath: c.dir + "/jobs.json"))
        let m = model(root, FailingTransport(error: TransportError("connection refused")))
        await m.connect(autoStart: false)
        #expect(m.hasSavedCopy && m.isSaved("j1"))
        m.showSavedCopies()
        #expect(!m.savedMode && !m.hasSavedCopy && !m.isSaved("j1"))
    }

    @Test func tryAgainFromSavedModeAgainstAnOlderServerLeavesSavedMode() async throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let app = FakeApp()
        app.update { $0.healthBody = healthJSON(api: 0); $0.jobsBody = page }
        let url = try await app.start()
        defer { app.stop() }
        let own = ConsoleCache(root: root, origin: ServerURL.origin(of: url)!)
        own.saveJobs(Data(page.utf8), retentionDays: nil)
        let up = Flag()
        let m = model(root, GatedTransport(up: up), url: url)
        await m.connect(autoStart: false)
        m.showSavedCopies()
        #expect(m.savedMode)
        up.set()
        await m.connect(autoStart: false)
        #expect(m.state == .serverOlder && !m.savedMode && !m.hasSavedCopy)
    }

    @Test func connectingDropsTheOldServersFolder() async throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let old = seeded(root)                                          // origin = gpu-laptop; the app is now another server
        let app = FakeApp()
        app.update { $0.healthBody = healthJSON(api: 1); $0.jobsBody = page }
        let url = try await app.start()
        defer { app.stop() }
        let m = model(root, URLSessionTransport(), url: url)
        await m.connect(autoStart: false)
        m.stopFeed()
        #expect(old.jobs() == nil && ConsoleCache(root: root, origin: ServerURL.origin(of: url)!).jobs() != nil)
    }

    @Test func unreachableOffersSavedCopiesReadOnlyAndTryAgainLeaves() async throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        _ = seeded(root)
        let app = FakeApp()
        app.update { $0.healthBody = healthJSON(api: 1); $0.jobsBody = page }
        let url = try await app.start()
        defer { app.stop() }
        let own = ConsoleCache(root: root, origin: ServerURL.origin(of: url)!)
        own.saveJobs(Data(page.utf8), retentionDays: nil)
        own.saveJob("j1", Data(jobJSON("j1").replacingOccurrences(of: "}", with: #", "segments": [], "marks": []}"#).utf8), retentionDays: nil)
        let up = Flag()
        let m = model(root, GatedTransport(up: up), url: url)
        await m.connect(autoStart: false)
        guard case .unreachable = m.state else { Issue.record("\(m.state)"); return }
        #expect(m.hasSavedCopy && !m.savedMode)
        m.showSavedCopies()
        #expect(m.savedMode && m.state == .connected && m.jobs.map(\.id) == ["j1", "j2"] && m.nextCursor == nil)
        #expect(m.capsule == ("Can't reach \(m.host)", .warn) && m.footer == "Saved copies", "the chrome still says the server is away")
        try await m.open("j1")
        #expect(m.openJob?.job.id == "j1" && m.audio == .none && m.notSavedID == nil)
        try await m.open("j2")
        #expect(m.openJob == nil && m.notSavedID == "j2", "an uncached job says Not saved")
        do { try await m.retry("j1"); Issue.record("expected a refusal") } catch { #expect(error == ConsoleError.unreachable("Offline — showing saved copies")) }
        do { try await m.delete("j1"); Issue.record("expected a refusal") } catch { #expect(m.jobs.count == 2) }
        up.set()                                                        // Try Again
        await m.connect(autoStart: false)
        m.stopFeed()
        #expect(!m.savedMode && m.state == .connected && !m.hasSavedCopy)
    }

    @Test func qaOnlineOpensThenServerStopsSavedCopiesFromRealFiles() async throws {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let app = FakeApp()
        func detail(_ id: String) -> String { jobJSON(id).replacingOccurrences(of: "}", with: #", "segments": [], "marks": []}"#) }
        app.update { $0.healthBody = healthJSON(api: 1); $0.jobsBody = page; $0.jobAudio = Data(repeating: 7, count: 4096) }
        let url = try await app.start()
        let online = model(root, URLSessionTransport(), url: url)
        await online.connect(autoStart: false)
        online.stopFeed()
        for id in ["j1", "j2"] { app.update { $0.jobDetailBody = detail(id) }; try await online.open(id) }
        online.closeJob()
        app.stop()                                                      // the server goes away
        let m = model(root, GatedTransport(up: Flag()), url: url)       // a new launch, same origin
        await m.connect(autoStart: false)
        #expect(m.hasSavedCopy)
        m.showSavedCopies()
        #expect(m.savedMode && m.jobs.map(\.id) == ["j1", "j2"])
        try await m.open("j2")
        #expect(m.openJob?.job.id == "j2" && m.audio == .none)
        let c = ConsoleCache(root: root, origin: ServerURL.origin(of: url)!)
        let names = try FileManager.default.contentsOfDirectory(atPath: c.dir).sorted()
        #expect(names == ["job-j1.json", "job-j2.json", "jobs.json"], "no audio, no temp file in the cache: \(names)")
        for n in names { #expect(try AtomicFile.mode(c.dir + "/" + n) == 0o600) }
        #expect(try AtomicFile.mode(c.dir) == 0o700)
    }

    @Test func onlyUnreachableOffersSavedCopies() async {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        _ = seeded(root)
        let issue = CertificateIssue.changed(CertificateChange(origin: origin, pinned: TLSFingerprint(sha256: Data(repeating: 1, count: 32))!,
                                                               now: TLSFingerprint(sha256: Data(repeating: 2, count: 32))!))
        let transports: [(String, any HTTPTransport)] = [
            ("401", StubTransport { _ in (401, #"{"error": "authentication required"}"#) }),
            ("500", StubTransport { _ in (500, #"{"error": "boom"}"#) }),
            ("pin", FailingTransport(error: TransportError("changed", stop: .certificate(issue)))),
        ]
        for (name, t) in transports {
            let m = model(root, t)
            await m.connect(autoStart: false)
            #expect(!m.hasSavedCopy, "\(name)")
            m.showSavedCopies()
            #expect(!m.savedMode, "\(name)")
        }
        let down = model(root, FailingTransport(error: TransportError("connection refused")))
        await down.connect(autoStart: false)
        #expect(down.hasSavedCopy, "the same files are offered once the server is unreachable")
    }

    @Test func noSavedFirstPageMeansNoButton() async {
        let root = tempRoot()
        defer { try? FileManager.default.removeItem(atPath: root) }
        let m = model(root, FailingTransport(error: TransportError("connection refused")))
        await m.connect(autoStart: false)
        #expect(!m.hasSavedCopy)
    }
}
