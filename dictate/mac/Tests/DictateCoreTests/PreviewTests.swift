// P8.1 item 5 — the streaming preview (API-CONTRACT "P8.1 — Streaming preview", Mac task): the shared vectors in
// dictate/testdata/preview.json (direction, tail, seq), the client rules (busy is not an error, 5 s of busy pauses, the
// first error stops it), the wire (open / push / close / status), the streamer off the main actor, and the take end to
// end against the in-process fake app: the final upload is byte-identical with the preview on or off, and every
// preview failure still uploads and pastes. No network beyond 127.0.0.1.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

enum PreviewData {
    nonisolated(unsafe) static let vectors: [String: Any] = try! TestData.json("preview.json")
    static func list(_ k: String) -> [[String: Any]] { vectors[k] as! [[String: Any]] }
}

@Suite("P8.1 item 5: shared preview vectors")
struct PreviewVectorTests {
    @Test func direction() {
        let v = PreviewData.list("direction")
        #expect(v.count >= 10)
        for x in v {
            #expect(PreviewRules.direction(x["text"] as! String).rawValue == x["dir"] as! String, "\(x["text"]!)")
        }
    }

    @Test func tail() {
        for x in PreviewData.list("tail") {
            let got = PreviewRules.tail(x["text"] as! String, max: (x["max"] as! NSNumber).intValue)
            #expect(got == x["shown"] as! String, "\(x["text"]!)")
            #expect(got.count <= (x["max"] as! NSNumber).intValue)
        }
    }

    @Test func seq() {
        for x in PreviewData.list("seq") {
            let shown = (x["shown"] as! NSNumber).intValue, answer = (x["answer"] as! NSNumber).intValue
            #expect(PreviewRules.shouldApply(shown: shown, answer: answer) == x["apply"] as! Bool)
            // …and the tracker follows the same rule.
            var t = PreviewTracker()
            if shown > 0 { t.answer(PreviewAnswer(seq: shown, stable: "shown", tentative: ""), now: 0) }
            t.answer(PreviewAnswer(seq: answer, stable: "answer", tentative: ""), now: 0)
            #expect(t.snapshot.stable == ((x["apply"] as! Bool) ? "answer" : "shown"))
        }
    }

    @Test func splitKeepsTheChangingWordsAtTheEnd() {
        let a = PreviewRules.split(stable: "Hi Sam, the report is ready and", tentative: "I'll send it", max: 72)
        #expect(a.stable == "Hi Sam, the report is ready and" && a.tentative == "I'll send it")
        let b = PreviewRules.split(stable: "one two three four five six", tentative: "seven eight", max: 20)
        #expect(b.stable == "…six" && b.tentative == "seven eight", "the vector's tail: …six seven eight")
        let c = PreviewRules.split(stable: "settled", tentative: "a very long changing tail of words", max: 12)
        #expect(c.stable.isEmpty && c.tentative == "…of words")
        let d = PreviewRules.split(stable: "", tentative: "  only   changing ", max: 72)
        #expect(d.stable.isEmpty && d.tentative == "only changing")
    }
}

@Suite("P8.1 item 5: the client rules")
struct PreviewTrackerTests {
    @Test func busyIsNotAnErrorAndPausesAfterFiveSeconds() {
        var t = PreviewTracker()
        t.answer(PreviewAnswer(seq: 1, stable: "hello", tentative: "there"), now: 0)
        #expect(t.snapshot.state == .live)
        t.answer(PreviewAnswer(seq: 1, stable: "hello", tentative: "there", busy: true), now: 1)
        #expect(t.snapshot.state == .live, "busy for 0 s")
        t.answer(PreviewAnswer(seq: 1, stable: "hello", tentative: "there", busy: true), now: 5.9)
        #expect(t.snapshot.state == .live, "busy for 4.9 s")
        t.answer(PreviewAnswer(seq: 1, stable: "hello", tentative: "there", busy: true), now: 6.0)
        #expect(t.snapshot.state == .paused && t.snapshot.stable == "hello", "busy for 5 s: paused, the words kept")
        t.answer(PreviewAnswer(seq: 2, stable: "hello there", tentative: "friend"), now: 6.4)
        #expect(t.snapshot.state == .live && t.snapshot.seq == 2, "back on the next answer that ran")
    }

    @Test func busyStreakRestartsAfterARun() {
        var t = PreviewTracker()
        t.answer(PreviewAnswer(seq: 1, stable: "a", tentative: "", busy: true), now: 0)
        t.answer(PreviewAnswer(seq: 2, stable: "a b", tentative: "", busy: false), now: 4)
        t.answer(PreviewAnswer(seq: 2, stable: "a b", tentative: "", busy: true), now: 5)
        t.answer(PreviewAnswer(seq: 2, stable: "a b", tentative: "", busy: true), now: 9)
        #expect(t.snapshot.state == .live, "4 s of busy since the last run")
    }

    @Test func theFirstErrorStopsForGood() {
        var t = PreviewTracker()
        t.answer(PreviewAnswer(seq: 1, stable: "words", tentative: ""), now: 0)
        let failed = t.fail("worker_failed")
        #expect(failed)
        #expect(t.snapshot == PreviewSnapshot(state: .failed(reason: "worker_failed")), "the words are dropped")
        let late = t.answer(PreviewAnswer(seq: 9, stable: "late", tentative: ""), now: 1)
        let again = t.fail("again"), off = t.off()
        #expect(!late && !again && !off, "a late answer or error changes nothing")
    }

    @Test func emptyAnswersWaitForWords() {
        var t = PreviewTracker()
        let changed = t.answer(PreviewAnswer(seq: 0, stable: "", tentative: ""), now: 0)
        #expect(!changed)
        #expect(t.snapshot.state == .waiting)
        t.answer(PreviewAnswer(seq: 1, stable: "", tentative: "  "), now: 0)
        #expect(t.snapshot.state == .waiting, "whitespace is no words")
    }
}

@Suite("P8.1 item 5: the wire")
struct PreviewWireTests {
    let client: AppClient = {
        var c = DictateConfig()
        c.appURL = "http://127.0.0.1:9"
        c.password = "pw"
        return AppClient(config: c, transport: FakeTransport { _ throws(TransportError) in throw TransportError("unused") })
    }()
    let tag = DictationTag(id: "0f8fad5b-d9cb-469f-a165-70867728950e", clientVersion: "1.2", mode: .translate,
                           target: "en", app: DictationApp(id: "com.apple.mail", name: "Mail"))

    @Test func openRequest() throws {
        let r = try client.previewOpenRequest(PreviewOpenRequest(model: "large-v3-turbo", language: "auto",
                                                                 prompt: "Names and terms: SABIC", mode: .translate), tag: tag)
        #expect(r.method == "POST" && r.url.absoluteString == "http://127.0.0.1:9/v1/dictations/\(tag.id)/preview")
        #expect(r.headers["Authorization"] == "Bearer pw" && r.headers["Content-Type"] == "application/json")
        #expect(r.headers["X-Dictation-Id"] == tag.id && r.headers["X-Dictation-Mode"] == "translate"
                && r.headers["X-Dictation-Client"] == "mac/1.2" && r.headers["X-Dictation-App-Id"] == "com.apple.mail")
        let body = try JSONSerialization.jsonObject(with: r.body) as! [String: String]
        #expect(body == ["model": "large-v3-turbo", "language": "auto", "prompt": "Names and terms: SABIC", "mode": "translate"])
        // Only the contract's four fields (unknown fields are 422); a prompt over 2000 characters is left out.
        let long = PreviewOpenRequest(model: "m", language: "ar", prompt: String(repeating: "x", count: 2001), mode: .edit)
        #expect(try JSONSerialization.jsonObject(with: long.body) as! [String: String] == ["model": "m", "language": "ar", "mode": "edit"])
    }

    @Test func pushRequestIsLittleEndianL16() throws {
        let r = try client.previewPushRequest(id: tag.id, offset: 6400, samples: [1, -2, 0x1234])
        #expect(r.url.absoluteString == "http://127.0.0.1:9/v1/dictations/\(tag.id)/preview/audio?offset=6400")
        #expect(r.headers["Content-Type"] == "audio/L16; rate=16000" && r.headers["Authorization"] == "Bearer pw")
        #expect(Array(r.body) == [0x01, 0x00, 0xFE, 0xFF, 0x34, 0x12])
        #expect(r.timeout == PreviewRules.pushDeadline)
    }

    @Test func openAnswers() {
        func c(_ status: Int, _ body: String) -> PreviewOpenResult { AppClient.classifyPreviewOpen(json(status, body)) }
        #expect(c(201, #"{"preview": "on", "model": "large-v3-turbo", "language": null, "push_ms": 400, "max_sec": 305}"#) == .opened(pushMs: 400))
        #expect(c(200, #"{"preview": "on"}"#) == .opened(pushMs: nil), "the same id twice: the same session")
        let off = #"{"error": {"message": "x", "type": "invalid_request_error", "param": null, "code": "preview_unavailable", "reason": "preview_off"}, "reason": "preview_off"}"#
        #expect(c(409, off) == .off, "the console's switch: no note")
        for reason in ["cloud", "english_only", "model", "model_missing", "too_many", "vram"] {
            #expect(c(409, #"{"error": {"code": "preview_unavailable", "reason": "\#(reason)"}}"#) == .refused(reason: reason))
        }
        #expect(c(404, #"{"detail": "Not Found"}"#) == .off, "an older app has no preview")
        #expect(c(404, #"{"error": {"code": "preview_not_found"}}"#) == .refused(reason: "preview_not_found"))
        #expect(c(503, #"{"error": {"code": "worker_offline"}}"#) == .refused(reason: "offline"))
        #expect(c(401, #"{"error": {"code": "invalid_api_key"}}"#) == .refused(reason: "password"))
        #expect(c(422, #"{"error": {"code": "bad_id"}}"#) == .refused(reason: "bad_id"))
        #expect(c(201, #"{"nope": 1}"#) == .refused(reason: "bad_answer"))
    }

    @Test func pushAnswers() {
        func c(_ status: Int, _ body: String) -> PreviewPushResult { AppClient.classifyPreviewPush(json(status, body)) }
        #expect(c(200, #"{"seq": 7, "stable": "Hi Sam", "tentative": "I'll send it", "language": "en", "busy": false, "audio_sec": 4.4}"#)
                == .answer(PreviewAnswer(seq: 7, stable: "Hi Sam", tentative: "I'll send it", language: "en", busy: false)))
        #expect(c(200, #"{"seq": 7, "stable": "", "tentative": "", "language": null, "busy": true}"#)
                == .answer(PreviewAnswer(seq: 7, stable: "", tentative: "", language: nil, busy: true)))
        #expect(c(404, #"{"error": {"code": "preview_not_found"}}"#) == .failed("preview_not_found"))
        #expect(c(413, #"{"error": {"code": "too_long"}}"#) == .failed("too_long"))
        #expect(c(502, #"{"error": {"code": "worker_failed"}}"#) == .failed("worker_failed"))
        #expect(c(500, "oops") == .failed("http-500"))
        #expect(c(200, #"{"seq": true}"#) == .failed("bad_answer"))
    }

    @Test func statusAndClose() async {
        let t = FakeTransport(routes: [
            AppClient.previewStatusPath: json(200, #"{"enabled": false, "push_ms": 400}"#),
            "/v1/dictations/\(tag.id)/preview": HTTPResponse(status: 204),
        ])
        var c = DictateConfig()
        c.appURL = "http://127.0.0.1:9"
        let client = AppClient(config: c, transport: t)
        #expect(await client.previewStatus() == PreviewMaster(enabled: false, pushMs: 400))
        #expect(await client.previewClose(id: tag.id))
        #expect(t.requests.last?.method == "DELETE")
        #expect(!(await client.previewClose(id: "bad id")), "never sent with an invalid id")
        let old = AppClient(config: c, transport: FakeTransport(routes: [:]))
        #expect(await old.previewStatus() == nil, "an older app: unknown")
    }
}

// MARK: the streamer, with a fake channel and source

final class FakeSource: PreviewSampleSource, @unchecked Sendable {
    private let lock = NSLock()
    private var buf: [Int16] = []
    private var ended = false
    func feed(_ n: Int, value: Int16 = 900) { lock.withLock { buf += Array(repeating: value, count: n) } }
    func end() { lock.withLock { ended = true } }
    func samples(since offset: Int) -> (offset: Int, samples: [Int16])? {
        lock.withLock {
            if ended { return nil }
            let from = min(max(0, offset), buf.count)
            return (from, Array(buf[from...]))
        }
    }
}

final class FakeChannel: PreviewChannel, @unchecked Sendable {
    private let lock = NSLock()
    var openResult: PreviewOpenResult = .opened(pushMs: 400)
    var pushResults: [PreviewPushResult] = []
    var pushDelay: Double = 0
    private(set) var opens = 0
    private(set) var pushes: [(offset: Int, count: Int)] = []
    private(set) var closes = 0
    func set(_ f: (FakeChannel) -> Void) { lock.withLock { f(self) } }
    var snapshot: (opens: Int, pushes: [(offset: Int, count: Int)], closes: Int) { lock.withLock { (opens: opens, pushes: pushes, closes: closes) } }

    func open(_ request: PreviewOpenRequest) async -> PreviewOpenResult { lock.withLock { opens += 1; return openResult } }
    func push(offset: Int, samples: [Int16]) async -> PreviewPushResult {
        let (r, d): (PreviewPushResult, Double) = lock.withLock {
            pushes.append((offset, samples.count))
            let n = pushes.count
            let r = pushResults.isEmpty ? .answer(PreviewAnswer(seq: n, stable: "w\(n)", tentative: ""))
                : pushResults[min(n, pushResults.count) - 1]
            return (r, pushDelay)
        }
        if d > 0 { try? await Task.sleep(nanoseconds: UInt64(d * 1e9)) }
        return r
    }
    func close() async { lock.withLock { closes += 1 } }
}

final class Snapshots: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [PreviewSnapshot] = []
    func add(_ s: PreviewSnapshot) { lock.withLock { items.append(s) } }
    var all: [PreviewSnapshot] { lock.withLock { items } }
    var last: PreviewSnapshot? { all.last }
}

@MainActor func until(_ timeout: Double = 3, _ cond: () -> Bool) async -> Bool {
    let end = Date().addingTimeInterval(timeout)
    while Date() < end {
        if cond() { return true }
        try? await Task.sleep(nanoseconds: 10_000_000)
    }
    return cond()
}

@MainActor @Suite("P8.1 item 5: the streamer", .serialized)
struct PreviewStreamerTests {
    let fast = PreviewStreamer.Timing(interval: 0.02, pushDeadline: 0.3, openDeadline: 0.5, useServerInterval: false)

    func streamer(_ ch: FakeChannel, _ src: FakeSource, _ snaps: Snapshots) -> PreviewStreamer {
        PreviewStreamer(channel: ch, source: src, request: PreviewOpenRequest(model: "m", language: "en", prompt: "", mode: .dictate),
                        timing: fast) { snaps.add($0) }
    }

    @Test func pushesOnlyTheNewSamplesWithContiguousOffsetsAndClosesOnStop() async {
        let ch = FakeChannel(), src = FakeSource(), snaps = Snapshots()
        let s = streamer(ch, src, snaps)
        s.start()
        for _ in 0..<5 {
            src.feed(3200)
            #expect(await until { ch.snapshot.pushes.reduce(0) { $0 + $1.count } >= src.samples(since: 0)!.samples.count })
        }
        s.stop()
        await s.finished()
        let p = ch.snapshot.pushes
        var next = 0
        for x in p {
            #expect(x.offset == next && x.count > 0, "no gap, no overlap, never empty")
            next = x.offset + x.count
        }
        #expect(next == 16_000)
        #expect(ch.snapshot.opens == 1 && ch.snapshot.closes == 1)
        #expect(await until { snaps.last?.state == .live })
    }

    @Test func aRefusedOpenNeverPushesOrCloses() async {
        let ch = FakeChannel(), src = FakeSource(), snaps = Snapshots()
        ch.set { $0.openResult = .refused(reason: "cloud") }
        src.feed(16_000)
        let s = streamer(ch, src, snaps)
        s.start()
        await s.finished()
        #expect(ch.snapshot.pushes.isEmpty && ch.snapshot.closes == 0)
        #expect(await until { snaps.last?.state == .failed(reason: "cloud") })
    }

    @Test func theConsoleSwitchOffIsOffWithNoNote() async {
        let ch = FakeChannel(), src = FakeSource(), snaps = Snapshots()
        ch.set { $0.openResult = .off }
        let s = streamer(ch, src, snaps)
        s.start()
        await s.finished()
        #expect(await until { snaps.last?.state == .off })
        #expect(ch.snapshot.closes == 0)
    }

    @Test func thePushErrorStopsThePreviewAndClosesIt() async {
        let ch = FakeChannel(), src = FakeSource(), snaps = Snapshots()
        ch.set { $0.pushResults = [.answer(PreviewAnswer(seq: 1, stable: "hi", tentative: "")), .failed("worker_failed")] }
        let s = streamer(ch, src, snaps)
        s.start()
        src.feed(6400)
        #expect(await until { ch.snapshot.pushes.count == 1 })
        src.feed(6400)
        await s.finished()                                 // the loop ended by itself
        #expect(ch.snapshot.pushes.count == 2 && ch.snapshot.closes == 1)
        #expect(await until { snaps.last?.state == .failed(reason: "worker_failed") })
    }

    @Test func notFoundNeedsNoClose() async {
        let ch = FakeChannel(), src = FakeSource(), snaps = Snapshots()
        ch.set { $0.pushResults = [.failed("preview_not_found")] }
        src.feed(6400)
        let s = streamer(ch, src, snaps)
        s.start()
        await s.finished()
        #expect(ch.snapshot.closes == 0)
    }

    @Test func aSlowPushPastTheDeadlineStopsThePreview() async {
        let ch = FakeChannel(), src = FakeSource(), snaps = Snapshots()
        ch.set { $0.pushDelay = 2 }
        src.feed(6400)
        let s = streamer(ch, src, snaps)
        let t0 = Date()
        s.start()
        await s.finished()
        #expect(Date().timeIntervalSince(t0) < 1.5, "gave up after the 0.3 s deadline")
        #expect(await until { snaps.last?.state == .failed(reason: "timeout") })
        #expect(ch.snapshot.closes == 1)
    }

    @Test func aPushIsAtMostFiveSeconds() async {
        let ch = FakeChannel(), src = FakeSource(), snaps = Snapshots()
        src.feed(7 * 16_000)
        let s = streamer(ch, src, snaps)
        s.start()
        #expect(await until { ch.snapshot.pushes.count >= 2 })
        s.stop()
        await s.finished()
        #expect(ch.snapshot.pushes[0] == (0, 80_000) || ch.snapshot.pushes[0].count == 80_000)
        #expect(ch.snapshot.pushes[1].offset == 80_000 && ch.snapshot.pushes[1].count == 32_000)
    }

    @Test func theRecordingEndingEndsTheLoop() async {
        let ch = FakeChannel(), src = FakeSource(), snaps = Snapshots()
        let s = streamer(ch, src, snaps)
        s.start()
        src.end()
        await s.finished()
        #expect(ch.snapshot.closes == 1, "the session is still closed")
    }
}

// MARK: the take, end to end against the fake app

/// A recorder whose samples the test feeds; shares them for the preview while it runs.
@MainActor final class StreamingRecorder: TakeRecorder {
    let source = FakeSource()
    private(set) var running = false
    func start(deviceUID: String) throws(DictateError) { running = true }
    func stop() -> RecordedAudio {
        running = false
        let s = source.samples(since: 0)?.samples ?? []
        source.end()
        return RecordedAudio(wav: WAV.encode(samples: s), seconds: Double(s.count) / 16_000)
    }
    func cancel() { running = false; source.end() }
    func previewSource() -> (any PreviewSampleSource)? { running ? source : nil }
}

@MainActor @Suite("P8.1 item 5: the take with the preview", .serialized)
struct PreviewTakeTests {
    static let words = "secret preview words"

    /// The preview as the pill saw it when the take moved to each phase.
    @MainActor final class Seen {
        var at: [String: PreviewSnapshot] = [:]
    }

    struct Run {
        let take: TakeCoordinator
        let recorder: StreamingRecorder
        let paster: FakePaster
        let log: LogSink
        let seen: Seen
    }

    func run(_ app: FakeApp, url: String, preview: Bool = true, deadline: Double = 0.5, mode: TakeMode = .dictate,
             during: (Run) async -> Void = { _ in }, cancel: Bool = false) async -> Run {
        var cfg = DictateConfig()
        cfg.appURL = url
        cfg.preview = preview
        cfg.autoStopSilence = false
        let rec = StreamingRecorder(), paster = FakePaster(), log = LogSink()
        let take = TakeCoordinator(config: cfg, recorder: rec, paster: paster, transport: URLSessionTransport(),
                                   configPath: NSTemporaryDirectory() + "no-such-dictate-\(UUID().uuidString).conf", log: log.write)
        take.previewTiming = PreviewStreamer.Timing(interval: 0.02, pushDeadline: deadline, openDeadline: 1, useServerInterval: false)
        let seen = Seen()
        take.observe { t in seen.at[t.phase.name] = t.preview }
        let r = Run(take: take, recorder: rec, paster: paster, log: log, seen: seen)
        take.pressed(.menu(mode))
        for i in 0..<5 {
            rec.source.feed(3200, value: Int16(800 + i))
            try? await Task.sleep(nanoseconds: 40_000_000)
        }
        await during(r)
        if cancel { take.cancel() } else { take.pressed(.menu(mode)) }
        await take.waitForWork()
        await take.previewStreamerForTests?.finished()
        return r
    }

    func start(_ f: (inout FakeApp.Script) -> Void = { _ in }) async throws -> (FakeApp, String) {
        let app = FakeApp()
        app.update { $0.transcript = "the final transcript"; f(&$0) }
        return (app, try await app.start())
    }

    func previewRequests(_ app: FakeApp) -> [FakeApp.Request] { app.requests.filter { $0.path.contains("/preview") } }

    @Test func theFinalUploadIsByteIdenticalWithThePreviewOnOrOff() async throws {
        let (app, url) = try await start {
            $0.preview = true
            $0.previewAnswers = [#"{"seq": 1, "stable": "secret preview", "tentative": "words", "language": "en", "busy": false}"#]
        }
        defer { app.stop() }
        let on = await run(app, url: url, preview: true) { r in
            #expect(await until { r.take.preview.state == .live })
            #expect(r.take.preview.stable == "secret preview" && r.take.preview.tentative == "words")
        }
        let upOn = app.requests(path: "/v1/audio/transcriptions").last!
        let before = app.requests.count
        let off = await run(app, url: url, preview: false)
        let upOff = app.requests(path: "/v1/audio/transcriptions").last!
        #expect(!app.requests[before...].contains { $0.path.contains("/preview") }, "PREVIEW=off: no preview call at all")
        #expect(upOn.fileBytes == upOff.fileBytes && upOn.fileBytes?.count == 44 + 32_000)
        #expect(upOn.formFields == upOff.formFields)
        func stable(_ h: [String: String]) -> [String: String] { h.filter { !["x-dictation-id", "content-type"].contains($0.key) } }
        #expect(stable(upOn.headers) == stable(upOff.headers))
        #expect(upOn.body.count == upOff.body.count)
        // The pasted text is the final transcript, never the preview.
        #expect(on.paster.delivered.map(\.text) == ["the final transcript"] && off.paster.delivered.map(\.text) == ["the final transcript"])
        #expect(on.take.history == off.take.history)
        // The preview opened with the take's id, labels and model; the DELETE went out; the words stay for the pill.
        let opens = previewRequests(app).filter { $0.method == "POST" && $0.path.hasSuffix("/preview") }
        #expect(opens.count == 1 && opens[0].header("x-dictation-id") == upOn.header("x-dictation-id"))
        #expect(opens[0].json?["model"] as? String == "large-v3-turbo" && opens[0].json?["mode"] as? String == "dictate")
        #expect(opens[0].json?["prompt"] == nil || (opens[0].json?["prompt"] as? String)?.hasPrefix("Names and terms") == true)
        #expect(await until { app.requests.contains { $0.method == "DELETE" } })
        #expect(on.seen.at["transcribing"]?.stable == "secret preview", "kept (dimmed by the pill) while transcribing")
        #expect(on.take.preview == PreviewSnapshot(), "dropped once the take is over")
        // Never logged.
        #expect(!on.log.lines.joined().contains("secret") && !on.log.lines.joined().contains("preview words"))
        #expect(on.log.lines.contains { $0.hasPrefix("preview: opened") })
        // The pushes covered the audio in order.
        var next = 0
        for p in app.previewPushes {
            let q = p.query.replacingOccurrences(of: "offset=", with: "")
            #expect(Int(q) == next && p.header("content-type") == "audio/L16; rate=16000")
            next += p.body.count / 2
        }
        #expect(next > 0 && next <= 16_000)
    }

    @Test func everyPreviewFailureStillUploadsAndPastes() async throws {
        let cases: [(String, (inout FakeApp.Script) -> Void, PreviewState)] = [
            ("open refused (cloud worker)", { $0.previewOpenStatus = 409; $0.previewOpenReason = "cloud" }, .failed(reason: "cloud")),
            ("worker offline", { $0.previewOpenStatus = 503 }, .failed(reason: "offline")),
            ("push 502", { $0.previewPushStatus = 502 }, .failed(reason: "worker_failed")),
            ("push 404 (expired)", { $0.previewPushStatus = 404; $0.previewPushCode = "preview_not_found" }, .failed(reason: "preview_not_found")),
            ("push 413", { $0.previewPushStatus = 413; $0.previewPushCode = "too_long" }, .failed(reason: "too_long")),
            ("push past the deadline", { $0.previewPushDelay = 1.0 }, .failed(reason: "timeout")),
            ("console switch off", { $0.previewMaster = false }, .off),
        ]
        for (name, f, want) in cases {
            let (app, url) = try await start { $0.preview = true; f(&$0) }
            var master: [Bool?] = []
            var reached = false
            let r = await run(app, url: url, deadline: 0.25) { r in
                r.take.onPreviewMaster = { master.append($0) }
                reached = await until(2) { r.take.preview.state == want }
            }
            #expect(r.take.phase == .pasted, "\(name): \(r.take.phase)")
            #expect(r.paster.delivered.map(\.text) == ["the final transcript"], "\(name)")
            #expect(app.requests(path: "/v1/audio/transcriptions").last?.fileBytes?.count == 44 + 32_000, "\(name)")
            #expect(reached && r.seen.at["transcribing"]?.state == want, "\(name): \(String(describing: r.seen.at["transcribing"]))")
            if want == .off { #expect(master.allSatisfy { $0 == nil }, "\(name): never reported as on") }
            app.stop()
        }
    }

    @Test func aFinishedTakeDropsItsWordsSoRetryNeverShowsThem() async throws {
        let (app, url) = try await start { $0.preview = true; $0.audioStatus = 503 }
        defer { app.stop() }
        let r = await run(app, url: url) { r in _ = await until { r.take.preview.state == .live } }
        #expect(r.take.phase.name == "worker-offline" && r.take.canRetry)
        #expect(r.take.preview == PreviewSnapshot(), "dropped at the end of the take")
        app.update { $0.audioStatus = 200 }
        #expect(r.take.retry())
        #expect(r.take.phase == .transcribing && !r.take.preview.hasWords)
        await r.take.waitForWork()
        #expect(r.take.phase == .pasted && app.requests.filter { $0.path.hasSuffix("/preview") && $0.method == "POST" }.count == 1,
                "a Retry never opens a preview")
    }

    @Test func anOlderAppWithoutThePreviewIsOff() async throws {
        let (app, url) = try await start()          // preview routes answer 404 {"detail": "Not Found"}
        defer { app.stop() }
        let r = await run(app, url: url) { r in _ = await until(1) { r.take.preview.state == .off } }
        #expect(r.take.preview.state == .off && r.take.phase == .pasted)
        #expect(!app.requests.contains { $0.method == "DELETE" }, "nothing to close")
    }

    @Test func cancelDropsTheWordsAndCloses() async throws {
        let (app, url) = try await start { $0.preview = true }
        defer { app.stop() }
        let r = await run(app, url: url, during: { r in _ = await until { r.take.preview.state == .live } }, cancel: true)
        #expect(r.take.phase == .idle && r.take.preview == PreviewSnapshot())
        #expect(await until { app.requests.contains { $0.method == "DELETE" } })
        #expect(app.requests(path: "/v1/audio/transcriptions").isEmpty)
    }

    @Test func aNewTakeNeverShowsTheLastTakesWords() async throws {
        let (app, url) = try await start { $0.preview = true }
        defer { app.stop() }
        let r = await run(app, url: url) { r in _ = await until { r.take.preview.state == .live } }
        #expect(r.seen.at["transcribing"]?.hasWords == true)
        app.update { $0.previewOpenStatus = 409 }
        r.take.pressed(.menu(.dictate))
        #expect(r.take.phase == .listening && r.take.preview.state == .waiting && !r.take.preview.hasWords)
        _ = r.take.cancel()
    }

    @Test func theEditKeyPreviewsTheInstructionInAuto() async throws {
        // The edit key needs a selection; the open only labels the preview `edit` with language auto.
        let (app, url) = try await start { $0.preview = true }
        defer { app.stop() }
        var cfg = DictateConfig()
        cfg.appURL = url
        cfg.language = "ar"
        cfg.autoStopSilence = false
        let rec = StreamingRecorder()
        let take = TakeCoordinator(config: cfg, recorder: rec, paster: FakePaster(), transport: URLSessionTransport(),
                                   configPath: NSTemporaryDirectory() + "none-\(UUID().uuidString).conf")
        take.previewTiming = PreviewStreamer.Timing(interval: 0.02, pushDeadline: 0.5, openDeadline: 1, useServerInterval: false)
        take.selection = FixedSelection()
        take.pressed(.menu(.edit))
        #expect(await until { take.phase == .listening })
        rec.source.feed(6400)
        #expect(await until { app.requests.contains { $0.path.hasSuffix("/preview") && $0.method == "POST" } })
        let open = app.requests.first { $0.path.hasSuffix("/preview") && $0.method == "POST" }!
        #expect(open.json?["mode"] as? String == "edit" && open.json?["language"] as? String == "auto")
        #expect(open.json?["text"] == nil && !String(decoding: open.body, as: UTF8.self).contains("selected text here"),
                "the selection is never sent")
        _ = take.cancel()
        await take.previewStreamerForTests?.finished()
    }
}

@MainActor final class FixedSelection: SelectionSource {
    func read() async -> SelectionRead {
        .found(EditSelection(text: "selected text here", via: .ax, editable: true))
    }
    func readByCopy() async -> SelectionRead { .empty }
    func stillSelected(_ s: EditSelection, quietFor: Double) async -> Bool { true }
    func forget() {}
}
