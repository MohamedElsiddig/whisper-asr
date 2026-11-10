// P8.1 item 1 — dictation history, Mac task S5 (API-CONTRACT "P8.1 — Dictation history"): the take id and the
// X-Dictation-* headers on each call, the same id on Retry (also after a restart, via failed.json), the server-replaced
// id, one report body per outcome, a failing report never changes the phase, nothing reported when the app answers
// without X-Dictation-Id; the shared vectors in dictate/testdata/dictation.json. No network beyond 127.0.0.1.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

enum DHData {
    nonisolated(unsafe) static let vectors: [String: Any] = try! TestData.json("dictation.json")

    static func phase(_ name: String, error: String?) -> TakePhase {
        switch name {
        case "done-pasted": return .pasted
        case "done-copied": return .copied
        case "done-pasted-raw": return .pastedRaw(.tooSlow)
        case "done-copied-raw": return .copiedRaw(.failed("sample"))
        case "done-cleaned-copied": return .cleanedCopied
        case "typing-failed": return .failed(.pasteFailed(detail: error ?? ""))
        case "worker-offline": return .failed(.workerOffline(detail: ""))
        case "translate-failed": return .failed(.translateFailed(detail: ""))
        default: fatalError("unknown phase \(name)")
        }
    }
}

/// A fake app over FakeTransport that answers like "Keep dictation history" on: the audio routes echo the request's
/// `X-Dictation-Id` (or `replace`); the report route answers `reportStatus`. `failFirst` audio uploads fail first.
final class DictationTransport: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    var routes: [String: HTTPResponse]
    var history = true
    var replace: String? = nil
    var reportStatus = 200
    var reportThrows = false
    /// The first n audio uploads get this instead (nil response = no answer at all).
    var failFirst: [HTTPResponse?] = []
    private(set) var requests: [HTTPRequest] = []

    init(_ routes: [String: HTTPResponse] = healthyRoutes()) { self.routes = routes }

    func requests(_ path: String) -> [HTTPRequest] { lock.withLock { requests.filter { $0.url.path == path } } }
    var reports: [HTTPRequest] { lock.withLock { requests.filter { $0.url.path.hasSuffix("/report") } } }
    var audio: [HTTPRequest] { lock.withLock { requests.filter { $0.url.path.hasPrefix("/v1/audio/") } } }
    func set(_ f: (DictationTransport) -> Void) { lock.withLock { f(self) } }

    func send(_ req: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        let (resp, fail): (HTTPResponse?, Bool) = lock.withLock {
            requests.append(req)
            let path = req.url.path
            if path.hasSuffix("/report") {
                if reportThrows { return (nil, true) }
                return (json(history ? reportStatus : 404, #"{"id": "x"}"#), false)
            }
            var r: HTTPResponse? = routes[path] ?? json(404, #"{"detail":"Not Found"}"#)
            if path.hasPrefix("/v1/audio/"), !failFirst.isEmpty { r = failFirst.removeFirst() }
            guard var answer = r else { return (nil, true) }
            if history, path.hasPrefix("/v1/audio/"), let id = req.headers["X-Dictation-Id"] {
                answer.headers["X-Dictation-Id"] = replace ?? id
            }
            return (answer, false)
        }
        if fail { throw TransportError("Could not connect to the server.") }
        return resp!
    }
}

func reportJSON(_ r: HTTPRequest) -> [String: Any] {
    (try? JSONSerialization.jsonObject(with: r.body) as? [String: Any]) ?? [:]
}

@Suite("P8.1 dictation history: shared vectors")
struct DictationVectorTests {
    @Test func idRule() throws {
        let ids = try #require(DHData.vectors["ids"] as? [String: [String]])
        for v in ids["valid"]! { #expect(DictationID.isValid(v), "\(v)") }
        for v in ids["invalid"]! { #expect(!DictationID.isValid(v), "\(v)") }
        let made = DictationID.make()
        #expect(DictationID.isValid(made) && made.count == 36 && made == made.lowercased())
        #expect(DictationID.make() != made, "one id per take")
    }

    @Test func clientHeader() throws {
        for v in try #require(DHData.vectors["client_versions"] as? [[String: String]]) {
            let tag = DictationTag(id: "abc_DEF-12", clientVersion: v["in"]!, mode: .dictate, target: nil, app: nil)
            #expect(tag.client == v["out"]!, "\(v["in"]!)")
        }
    }

    @Test func appLabels() throws {
        for v in try #require(DHData.vectors["app_labels"] as? [[String: Any]]) {
            let got = DictationTag.label(v["in"] as! String, limit: v["limit"] as! Int)
            #expect(got == v["out"] as? String, "\(v["in"]!)")
        }
    }

    @Test func reportBodies() throws {
        for v in try #require(DHData.vectors["reports"] as? [[String: Any]]) {
            let name = v["name"] as! String
            var o = DictationReport.Outcome(phase: DHData.phase(v["phase"] as! String, error: v["error"] as? String),
                                            delivered: DeliveredText(rawValue: v["delivered"] as? String ?? "spoken")!)
            o.cleanupClientTimeout = v["client_timeout"] as? Bool ?? false
            o.cleanupSec = v["cleanup_sec"] as? Double
            o.asSpoken = v["as_spoken"] as? Bool ?? false
            o.totalSec = (v["total_sec"] as? NSNumber)?.doubleValue
            let got = DictationReport.make(o)
            if let want = v["body"] as? [String: Any] {
                let r = try #require(got, "\(name)")
                #expect(NSDictionary(dictionary: r.json).isEqual(to: want), "\(name): \(r.json)")
                let parsed = try #require(try JSONSerialization.jsonObject(with: r.body) as? [String: Any])
                #expect(NSDictionary(dictionary: parsed).isEqual(to: want), "\(name): the wire body")
            } else {
                #expect(got == nil, "\(name): no report")
            }
        }
    }

    @Test func aLongPasteErrorIsCutAt300() {
        let r = DictationReport(paste: .failed, via: nil, error: String(repeating: "e", count: 400))
        #expect(((r.json["paste"] as? [String: Any])?["error"] as? String)?.count == 300)
    }
}

@Suite("P8.1 dictation history: the take", .serialized)
@MainActor
struct DictationTakeTests {
    func rig(_ t: DictationTransport, configure: (inout DictateConfig) -> Void = { _ in }) -> Rig {
        let r = Rig(http: t, configure: configure)
        r.take.clientVersion = "0.1.0"
        return r
    }

    @Test func theAudioUploadCarriesTheTakesHeaders() async throws {
        let t = DictationTransport()
        let r = rig(t)
        r.take.frontmostApp = { DictationApp(id: "com.apple.mail", name: "Café Notes") }
        await r.dictate()
        await r.take.waitForReports()
        #expect(r.take.phase == .pasted)
        let up = try #require(t.audio.first)
        let id = try #require(up.headers["X-Dictation-Id"])
        #expect(DictationID.isValid(id) && id == r.take.takeID && r.take.serverID == id)
        #expect(up.headers["X-Dictation-Client"] == "mac/0.1.0" && up.headers["X-Dictation-Mode"] == "dictate")
        #expect(up.headers["X-Dictation-Target"] == nil, "target only with mode translate")
        #expect(up.headers["X-Dictation-App-Id"] == "com.apple.mail" && up.headers["X-Dictation-App-Name"] == "Caf%C3%A9%20Notes")
        #expect(up.headers["Authorization"] == "Bearer pw-secret")
        #expect(t.requests("/api/vocabulary").allSatisfy { $0.headers["X-Dictation-Id"] == nil })
        // One report, after the paste.
        let rep = try #require(t.reports.first)
        #expect(t.reports.count == 1 && rep.url.path == "/v1/dictations/\(id)/report" && rep.method == "POST")
        #expect(rep.headers["Authorization"] == "Bearer pw-secret" && rep.timeout == 2)
        let body = reportJSON(rep)
        #expect(NSDictionary(dictionary: body["paste"] as! [String: Any]).isEqual(to: ["status": "pasted", "via": "cmd-v"]))
        #expect(body["delivered"] as? String == "spoken" && body["total_sec"] is NSNumber && body["cleanup"] == nil)
        let logs = r.logs.lines.joined(separator: "\n")
        #expect(!logs.contains("hello world") && !logs.contains("pw-secret") && logs.contains("report: pasted"))
    }

    @Test func eachTakeGetsANewIdAndNoAppHeadersWhenUnknown() async throws {
        let t = DictationTransport()
        let r = rig(t)
        await r.dictate()
        r.take.settle()
        await r.dictate()
        let ids = t.audio.compactMap { $0.headers["X-Dictation-Id"] }
        #expect(ids.count == 2 && ids[0] != ids[1])
        #expect(t.audio.allSatisfy { $0.headers["X-Dictation-App-Id"] == nil && $0.headers["X-Dictation-App-Name"] == nil })
    }

    @Test func englishTranslateWithCleanUpTagsBothCalls() async throws {
        let t = DictationTransport(healthyRoutes().merging(["/v1/text/cleanup": json(200, #"{"text": "Clean English.", "cleaned": true}"#)]) { _, b in b })
        let r = rig(t) { $0.cleanup = .on }
        await r.dictate(.menu(.translate))
        await r.take.waitForReports()
        #expect(r.take.phase == .pasted && r.paster.delivered.map(\.text) == ["Clean English."])
        let up = try #require(t.requests("/v1/audio/translations").first)
        #expect(up.headers["X-Dictation-Mode"] == "translate" && up.headers["X-Dictation-Target"] == "en")
        let clean = try #require(t.requests("/v1/text/cleanup").first)
        #expect(clean.headers["X-Dictation-Id"] == r.take.takeID && clean.headers["X-Dictation-Client"] == nil)
        #expect(reportJSON(try #require(t.reports.first))["delivered"] as? String == "cleaned")
    }

    @Test func anotherTargetSendsTheIdOnTheTextTranslation() async throws {
        let t = DictationTransport()
        let r = rig(t) { $0.translateTarget = "fr" }
        await r.dictate(.menu(.translate))
        await r.take.waitForReports()
        let up = try #require(t.requests("/v1/audio/transcriptions").first)
        #expect(up.headers["X-Dictation-Mode"] == "translate" && up.headers["X-Dictation-Target"] == "fr")
        let tr = try #require(t.requests("/v1/text/translate").first)
        #expect(tr.headers["X-Dictation-Id"] == r.take.takeID)
        #expect(tr.headers["X-Dictation-Client"] == nil && tr.headers["X-Dictation-Mode"] == nil, "the id only")
        #expect(reportJSON(try #require(t.reports.first))["delivered"] as? String == "translated")
    }

    @Test func theServersIdReplacesOursForEveryLaterCall() async throws {
        let t = DictationTransport()
        t.replace = "01JC0000000000000000000000"
        let r = rig(t) { $0.translateTarget = "fr" }
        await r.dictate(.menu(.translate))
        await r.take.waitForReports()
        let sent = try #require(t.audio.first?.headers["X-Dictation-Id"])
        #expect(sent != "01JC0000000000000000000000")
        #expect(r.take.takeID == "01JC0000000000000000000000" && r.take.serverID == "01JC0000000000000000000000")
        #expect(t.requests("/v1/text/translate").first?.headers["X-Dictation-Id"] == "01JC0000000000000000000000")
        #expect(t.reports.first?.url.path == "/v1/dictations/01JC0000000000000000000000/report")
    }

    @Test func anAnswerWithoutTheHeaderMeansNoReport() async {
        let t = DictationTransport()
        t.history = false
        let r = rig(t)
        await r.dictate()
        await r.take.waitForReports()
        #expect(r.take.phase == .pasted && r.take.serverID == nil && r.take.takeID != nil)
        #expect(t.reports.isEmpty, "history off / an older app: the report is skipped")
        #expect(r.paster.delivered.map(\.text) == ["hello world"], "the take itself is unchanged")
    }

    @Test func aMalformedHeaderIsTreatedAsAbsent() async {
        let t = DictationTransport()
        t.replace = "not valid!"
        let r = rig(t)
        await r.dictate()
        await r.take.waitForReports()
        #expect(r.take.phase == .pasted && r.take.serverID == nil && t.reports.isEmpty)
    }

    @Test func retryReusesTheSameId() async throws {
        let t = DictationTransport()
        t.failFirst = [nil]                                  // the app is unreachable once
        let r = rig(t)
        await r.dictate()
        guard case .failed(.unreachable) = r.take.phase else { Issue.record("\(r.take.phase)"); return }
        await r.take.waitForReports()
        #expect(t.reports.isEmpty, "no transcript yet: nothing to report")
        let first = try #require(t.audio.first?.headers["X-Dictation-Id"])
        #expect(r.take.retry())
        await r.take.waitForWork()
        await r.take.waitForReports()
        #expect(r.take.phase == .pasted)
        #expect(t.audio.map { $0.headers["X-Dictation-Id"] } == [first, first], "Retry re-sends with the same id")
        #expect(t.reports.count == 1 && t.reports[0].url.path == "/v1/dictations/\(first)/report")
    }

    @Test func retryAfterAWorkerOfflineAnswerUsesTheServersId() async throws {
        let t = DictationTransport()
        t.replace = "srv_0000000000000000000001"
        t.failFirst = [json(503, #"{"error": {"message": "worker offline", "code": "worker_offline"}}"#)]
        let r = rig(t)
        await r.dictate()
        guard case .failed(.workerOffline) = r.take.phase else { Issue.record("\(r.take.phase)"); return }
        await r.take.waitForReports()
        #expect(t.reports.isEmpty, "the server already knows about a failed transcription")
        #expect(r.take.takeID == "srv_0000000000000000000001", "the error answer's id is kept with the audio")
        #expect(r.take.retry())
        await r.take.waitForWork()
        #expect(t.audio.last?.headers["X-Dictation-Id"] == "srv_0000000000000000000001")
    }

    @Test func copiedAndPasteFailedReports() async throws {
        let t = DictationTransport()
        let r = rig(t)
        r.paster.outcome = .copied
        await r.dictate()
        await r.take.waitForReports()
        #expect(r.take.phase == .copied)
        #expect(NSDictionary(dictionary: reportJSON(t.reports[0])["paste"] as! [String: Any]).isEqual(to: ["status": "copied", "via": "clipboard", "reason": "access"]))

        let t2 = DictationTransport()
        let r2 = rig(t2)
        r2.paster.error = .pasteFailed(detail: "the clipboard refused the text")
        await r2.dictate()
        await r2.take.waitForReports()
        #expect(r2.take.phase == .failed(.pasteFailed(detail: "the clipboard refused the text")))
        let body = reportJSON(try #require(t2.reports.first))
        #expect(NSDictionary(dictionary: body["paste"] as! [String: Any]).isEqual(to: ["status": "failed", "error": "the clipboard refused the text"]))
        #expect(body["delivered"] == nil)
    }

    @Test func aFailingReportNeverChangesThePhase() async {
        for broken in [500, 404, -1] {
            let t = DictationTransport()
            if broken < 0 { t.reportThrows = true } else { t.reportStatus = broken }
            let r = rig(t)
            await r.dictate()
            let history = r.take.history
            await r.take.waitForReports()
            #expect(r.take.phase == .pasted && r.take.history == history, "report \(broken)")
            #expect(t.reports.count == 1, "fired once, never retried")
            #expect(r.logs.lines.contains { $0.contains("report: pasted") && $0.contains("not stored") })
        }
    }

    @Test func aServer504CleanUpIsNotAClientTimeout() async throws {
        let t = DictationTransport(healthyRoutes().merging(["/v1/text/cleanup": json(504, #"{"error": "timeout", "code": "timeout"}"#)]) { _, b in b })
        let r = rig(t) { $0.cleanup = .on }
        await r.dictate()
        await r.take.waitForReports()
        #expect(r.take.phase == .pastedRaw(.tooSlow))
        let body = reportJSON(try #require(t.reports.first))
        #expect(body["cleanup"] == nil && body["delivered"] as? String == "spoken")
    }

    @Test func retryCleanUpReportsTheCleanedCopy() async throws {
        let t = DictationTransport(healthyRoutes().merging(["/v1/text/cleanup": json(502, #"{"error": "model failed", "code": "model_failed"}"#)]) { _, b in b })
        let r = rig(t) { $0.cleanup = .on }
        await r.dictate()
        await r.take.waitForReports()
        guard case .pastedRaw = r.take.phase else { Issue.record("\(r.take.phase)"); return }
        t.set { $0.routes["/v1/text/cleanup"] = json(200, #"{"text": "Hello, world.", "cleaned": true}"#) }
        #expect(r.take.retryCleanup())
        await r.take.waitForWork()
        await r.take.waitForReports()
        #expect(r.take.phase == .cleanedCopied)
        #expect(t.requests("/v1/text/cleanup").map { $0.headers["X-Dictation-Id"] } == [r.take.takeID, r.take.takeID])
        #expect(t.reports.count == 2)
        let body = reportJSON(t.reports[1])
        #expect(body["delivered"] as? String == "cleaned")
        #expect(NSDictionary(dictionary: body["paste"] as! [String: Any]).isEqual(to: ["status": "copied", "via": "clipboard"]))
    }

    // MARK: end to end over real HTTP (the in-process fake app)

    @Test func clientTimeoutAndAsSpokenOverHTTP() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        app.update { $0.cleanupDelay = 1.5 }
        // The client gives up first: client-timeout.
        let r = Rig(http: URLSessionTransport()) { $0.appURL = url; $0.password = ""; $0.cleanup = .on }
        r.take.cleanupDeadline = 0.2
        await r.dictate()
        await r.take.waitForReports()
        #expect(r.take.phase == .pastedRaw(.tooSlow))
        let up = try #require(app.requests(path: "/v1/audio/transcriptions").first)
        let id = try #require(up.header("x-dictation-id"))
        #expect(up.header("x-dictation-client") == "mac/dev" && up.header("x-dictation-mode") == "dictate")
        let rep = try #require(app.requests.first { $0.path == "/v1/dictations/\(id)/report" })
        let c = try #require(rep.json?["cleanup"] as? [String: Any])
        #expect(c["status"] as? String == "client-timeout" && c["sec"] is NSNumber, "sec: the fake clock's wait")
        #expect(rep.json?["delivered"] as? String == "spoken")

        // As spoken chosen while cleaning up.
        r.take.settle()
        r.take.cleanupDeadline = nil
        r.take.pressed(.menu(.dictate))
        r.clock.advance(1)
        r.take.pressed(.menu(.dictate))
        for _ in 0..<200 where r.take.phase != .cleaningUp { try await Task.sleep(nanoseconds: 10_000_000) }
        #expect(r.take.pasteAsSpoken())
        await r.take.waitForWork()
        await r.take.waitForReports()
        #expect(r.take.phase == .pasted)
        let id2 = try #require(r.take.serverID)
        let rep2 = try #require(app.requests.first { $0.path == "/v1/dictations/\(id2)/report" })
        #expect((rep2.json?["cleanup"] as? [String: Any])?["status"] as? String == "as-spoken")
    }

    @Test func historyOffOverHTTPSendsNoReport() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        app.update { $0.dictationHistory = false }
        let r = Rig(http: URLSessionTransport()) { $0.appURL = url; $0.password = "" }
        await r.dictate()
        await r.take.waitForReports()
        #expect(r.take.phase == .pasted && app.requests.allSatisfy { !$0.path.hasPrefix("/v1/dictations") })
        #expect(app.requests(path: "/v1/audio/transcriptions").first?.header("x-dictation-id") != nil, "the id is always sent")
    }

    // MARK: the failed take on disk (owner answer 6)

    @Test func theFailedTakeIsKeptOnDiskAndRetriedAfterARestart() async throws {
        let scratch = Scratch()
        defer { scratch.cleanup() }
        let store = FailedTakeStore(dir: scratch.dir + "/Whisper ASR/dictate")
        let t = DictationTransport()
        t.failFirst = [nil]
        let r = rig(t)
        r.take.failedStore = store
        await r.dictate()
        guard case .failed(.unreachable) = r.take.phase else { Issue.record("\(r.take.phase)"); return }
        let id = try #require(r.take.takeID)
        let kept = try #require(store.load())
        #expect(kept.id == id && kept.audio.wav == r.recorder.audio.wav && kept.mode == .dictate)
        for p in [store.wavPath, store.jsonPath] {
            #expect(((try? FileManager.default.attributesOfItem(atPath: p))?[.posixPermissions] as? NSNumber)?.intValue == 0o600, "\(p)")
        }

        // The app quits; a new run finds the take and retries it with the SAME id.
        let t2 = DictationTransport()
        let r2 = rig(t2)
        r2.take.failedStore = store
        #expect(r2.take.restoreFailedTake())
        #expect(r2.take.phase == .idle && r2.take.canRetry && r2.take.restored)
        #expect(!r2.take.restoreFailedTake(), "once")
        #expect(r2.take.retry())
        await r2.take.waitForWork()
        await r2.take.waitForReports()
        #expect(r2.take.phase == .pasted && r2.paster.delivered.map(\.text) == ["hello world"])
        #expect(t2.audio.count == 1 && t2.audio[0].headers["X-Dictation-Id"] == id)
        #expect(t2.audio[0].body.range(of: r.recorder.audio.wav) != nil, "the same audio")
        #expect(!store.exists, "deleted after the successful Retry")
        #expect(t2.reports.first?.url.path == "/v1/dictations/\(id)/report")
    }

    @Test func theNextFailureReplacesTheKeptTakeAndASuccessDeletesIt() async throws {
        let scratch = Scratch()
        defer { scratch.cleanup() }
        let store = FailedTakeStore(dir: scratch.dir)
        let t = DictationTransport()
        t.failFirst = [nil, json(503, #"{"error": {"message": "worker offline"}}"#)]
        let r = rig(t)
        r.take.failedStore = store
        await r.dictate()
        let first = try #require(store.load()?.id)
        r.take.settle()
        await r.dictate(.menu(.translate))
        let second = try #require(store.load())
        #expect(second.id != first && second.mode == .translate && second.target == "en", "one take: replaced")
        r.take.settle()
        await r.dictate()
        #expect(r.take.phase == .pasted && !store.exists, "an upload that went through deletes it")
    }

    @Test func aTakeThatKeepsNoAudioLeavesTheDiskAlone() async throws {
        let scratch = Scratch()
        defer { scratch.cleanup() }
        let store = FailedTakeStore(dir: scratch.dir)
        let t = DictationTransport()
        t.failFirst = [json(413, #"{"error": {"message": "too large"}}"#)]
        let r = rig(t)
        r.take.failedStore = store
        await r.dictate()
        guard case .failed(.tooLarge) = r.take.phase else { Issue.record("\(r.take.phase)"); return }
        #expect(!store.exists)
        let r2 = rig(DictationTransport())
        r2.take.failedStore = store
        #expect(!r2.take.restoreFailedTake() && !r2.take.canRetry)
    }

    @Test func aFailedJSONWriteNeverPairsNewAudioWithTheOldId() throws {
        let scratch = Scratch()
        defer { scratch.cleanup() }
        let ok = FailedTakeStore(dir: scratch.dir)
        let wav1 = WAV.encode(samples: Array(repeating: 1, count: 16_000))
        try ok.save(FailedTake(id: "3f2b8c1e-9d4a-4b7e-8c21-5a6f0e9d1b23", audio: RecordedAudio(wav: wav1, seconds: 1), mode: .dictate, target: nil))
        let broken = FailedTakeStore(dir: scratch.dir) { (d: Data, p: String) throws(FileError) in
            if p.hasSuffix(".json") { throw FileError("disk full (test)") }
            try AtomicFile.write(d, to: p)
        }
        let wav2 = WAV.encode(samples: Array(repeating: 2, count: 8_000))
        #expect(throws: FileError.self) {
            try broken.save(FailedTake(id: "01JC0000000000000000000000", audio: RecordedAudio(wav: wav2, seconds: 0.5), mode: .dictate, target: nil))
        }
        #expect(ok.load() == nil, "no json left: the new audio is never retried under the old id")
        #expect(!FileManager.default.fileExists(atPath: ok.jsonPath))
    }

    @Test func aBrokenFailedJSONIsIgnored() throws {
        let scratch = Scratch()
        defer { scratch.cleanup() }
        let store = FailedTakeStore(dir: scratch.dir)
        scratch.write(#"{"id": "bad id!"}"#, name: "failed.json")
        FileManager.default.createFile(atPath: store.wavPath, contents: WAV.encode(samples: Array(repeating: 1, count: 16_000)))
        #expect(store.load() == nil)
        scratch.write(#"{"id": "3f2b8c1e-9d4a-4b7e-8c21-5a6f0e9d1b23"}"#, name: "failed.json")
        let f = try #require(store.load())
        #expect(f.mode == .dictate && f.target == nil && abs(f.audio.seconds - 1.0) < 0.01)
    }
}

@Suite("P8.1 dictation history: client routes")
struct DictationRoutesTests {
    @Test func theListIsParsed() throws {
        let list = try #require(DHData.vectors["list"] as? [String: Any])
        let body = try JSONSerialization.data(withJSONObject: list["answer"]!)
        guard case let .list(items, keep) = AppClient.classifyDictations(HTTPResponse(status: 200, body: body)) else {
            Issue.record("not a list"); return
        }
        #expect(keep && items.count == 6)
        #expect(items[0].id == "d-0001-aaaa" && items[0].appName == "Mail" && items[0].status == .ok && items[0].createdAt != nil)
        #expect(items[2].copy == nil && items[2].status == .failed && items[2].failureCode == "worker_offline")
        #expect(items[3].client == "linux" && items[3].appName == nil)
    }

    @Test func errorsAreWorded() {
        #expect(AppClient.classifyDictations(json(401, #"{"error": {"message": "invalid"}}"#)) == .failed("wrong password"))
        #expect(AppClient.classifyDictations(json(404, #"{"detail": "Not Found"}"#)) == .failed("this Whisper ASR has no dictation history yet"))
        #expect(AppClient.classifyDictations(json(500, "")) == .failed("the app answered HTTP 500"))
        #expect(AppClient.classifyDictations(json(200, #"{"nope": 1}"#)) == .failed("the app's answer had no list"))
        #expect(AppClient.classifyDictations(json(200, #"{"items": [], "keep_history": false}"#)) == .list(items: [], keepHistory: false))
    }

    @Test func theListRequestAndTheReportRequest() async throws {
        let t = FakeTransport(routes: ["/v1/dictations": json(200, #"{"items": [], "keep_history": true}"#)])
        var c = DictateConfig()
        c.appURL = "http://127.0.0.1:9000"
        c.password = "pw"
        let client = AppClient(config: c, transport: t)
        #expect(await client.recentDictations() == .list(items: [], keepHistory: true))
        let get = try #require(t.requests.first)
        #expect(get.method == "GET" && get.url.query == "limit=5" && get.headers["Authorization"] == "Bearer pw")
        let req = try client.reportRequest(id: "abc_DEF-12", DictationReport(paste: .pasted, via: "cmd-v", delivered: .spoken))
        #expect(req.url.absoluteString == "http://127.0.0.1:9000/v1/dictations/abc_DEF-12/report" && req.timeout == 2)
        #expect(await client.report(id: "not valid!", DictationReport(paste: .pasted, via: "cmd-v")) == false)
        #expect(t.requests.count == 1, "an invalid id is never sent")
    }

    @Test func noDictationHeadersWithoutATag() throws {
        var c = DictateConfig()
        c.appURL = "http://127.0.0.1:9000"
        let req = try AppClient(config: c, transport: FakeTransport(routes: [:]))
            .audioRequest(Data([1, 2]), filename: "take.wav", task: .transcribe, prompt: "", boundary: "b")
        #expect(req.headers.keys.allSatisfy { !$0.hasPrefix("X-Dictation") }, "today's request, byte for byte")
    }
}
