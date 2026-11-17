// P5 S4: a call on disk (stereo parts, roll, recovery), the streamed meeting upload against the fake app, consent,
// /api/calendar/now and the default-worker cloud flag.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

enum CallFixture {
    static func root() -> String { NSTemporaryDirectory() + "dictate-calls-\(UUID().uuidString)" }

    static func u32(_ d: Data, _ at: Int) -> UInt32 { d.subdata(in: at..<at + 4).withUnsafeBytes { $0.loadUnaligned(as: UInt32.self) } }
    static func u16(_ d: Data, _ at: Int) -> UInt16 { d.subdata(in: at..<at + 2).withUnsafeBytes { $0.loadUnaligned(as: UInt16.self) } }

    /// A call folder with `frames` frames (You = 1000 + i, Others = -(i)), parts of `partFrames` frames.
    @discardableResult
    static func make(_ root: String, id: String = "c1000", frames: Int, partFrames: Int = 1000, app: String? = "zoom",
                     close: Bool = true) throws -> String {
        let dir = CallStore.dir(id, root: root)
        let w = try CallPartsWriter(dir: dir, app: app, partBytes: partFrames * 4)
        try w.append(you: (0..<frames).map { Int16(1000 + $0) }, others: (0..<frames).map { Int16(-$0) })
        if close { try w.close() }
        return dir
    }

    static func client(_ url: String, language: String = "auto", password: String = "") -> AppClient {
        var c = DictateConfig()
        c.appURL = url
        c.password = password
        c.language = language
        return AppClient(config: c, transport: URLSessionTransport(), configPath: "/c")
    }
}

@Suite("call parts (stereo WAV, roll, recovery)")
struct CallPartsTests {
    @Test func rollsEveryPartAndInterleavesYouLeftOthersRight() throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, frames: 2500)
        let parts = CallStore.parts(dir)
        #expect(parts.map(\.lastPathComponent) == ["part-001.wav", "part-002.wav", "part-003.wav"])
        #expect(parts.map { CallStore.pcmBytes($0) } == [4000, 4000, 2000])
        let second = try Data(contentsOf: parts[1])
        // part 2 starts at frame 1000: L = You, R = Others
        #expect(Int16(bitPattern: CallFixture.u16(second, 44)) == 2000 && Int16(bitPattern: CallFixture.u16(second, 46)) == -1000)
    }

    @Test func headerIsFixedOnClose() throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, frames: 300)
        let d = try Data(contentsOf: CallStore.parts(dir)[0])
        #expect(d.count == 44 + 1200 && String(decoding: d.prefix(4), as: UTF8.self) == "RIFF")
        #expect(CallFixture.u32(d, 4) == 36 + 1200 && CallFixture.u32(d, 40) == 1200)
        #expect(CallFixture.u16(d, 22) == 2 && CallFixture.u32(d, 24) == 16_000 && CallFixture.u32(d, 28) == 64_000 && CallFixture.u16(d, 32) == 4)
    }

    @Test func filesAreOwnerOnlyAndCallJSONHasTheContract() throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, id: "c1700000000", frames: 10, app: "teams")
        func mode(_ p: String) -> Int { (try! FileManager.default.attributesOfItem(atPath: p)[.posixPermissions] as! NSNumber).intValue }
        #expect(mode(dir) == 0o700 && mode(dir + "/call.json") == 0o600 && mode(dir + "/part-001.wav") == 0o600)
        let o = try #require(try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: dir + "/call.json"))) as? [String: Any])
        #expect(o["call_id"] as? String == "c1700000000" && o["app"] as? String == "teams" && (o["marks"] as? [Any])?.isEmpty == true)
        let at = try #require(o["started_at"] as? String)
        #expect(at.range(of: #"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(Z|[+-]\d\d:\d\d)$"#, options: .regularExpression) != nil, "an offset: \(at)")
        try CallStore.update(dir) { $0.marks.append(.init(t: 12.5, note: "budget")); $0.event = MeetingEvent(title: "Sync") }
        let m = try #require(CallStore.meta(dir))
        #expect(m.marks == [.init(t: 12.5, note: "budget")] && m.event?.title == "Sync")
    }

    @Test func aCrashedPartStillCountsFromItsFileSize() throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, frames: 500, close: false)       // never closed: header says 0 bytes
        let part = CallStore.parts(dir)[0]
        let h = try FileHandle(forWritingTo: part); try h.seekToEnd(); try h.write(contentsOf: Data([1, 2, 3])); try h.close()   // a torn frame
        #expect(CallFixture.u32(try Data(contentsOf: part), 40) == 0)
        #expect(CallStore.pcmBytes(part) == 2000, "whole frames only")
        let p = try #require(CallStore.pending(root: root).first)
        #expect(p.id == "c1000" && p.appName == "Zoom" && p.size == 2044)
    }

    @Test func pendingListsCallsWithAudioOldestFirstAndDeleteRemovesOne() throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        try CallFixture.make(root, id: "c2", frames: 10)
        try CallFixture.make(root, id: "c1", frames: 10)
        try CallStore.update(CallStore.dir("c1", root: root)) { $0.startedAt = "2020-01-01T10:00:00+03:00"; $0.event = MeetingEvent(title: "Old") }
        try CallFixture.make(root, id: "empty", frames: 0)
        let list = CallStore.pending(root: root)
        #expect(list.map(\.id) == ["c1", "c2"] && list[0].title == "Old", "oldest first; a call with no audio is not listed")
        CallStore.delete("../c2", root: root)
        #expect(CallStore.pending(root: root).count == 2, "an id that is a path deletes nothing")
        CallStore.delete("c1", root: root)
        #expect(CallStore.pending(root: root).map(\.id) == ["c2"])
    }
}

@Suite("call upload (streamed multipart, fake app)", .serialized)
struct CallUploadTests {
    @Test func multipartFileHoldsFieldsOneHeaderAndEveryPartsAudio() throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, frames: 2500)
        let out = URL(fileURLWithPath: root + "/body")
        let b = try Multipart.writeFile(fields: [("source", "meeting")], wavParts: CallStore.parts(dir), to: out, boundary: "BB")
        let req = FakeApp.Request(method: "POST", path: "/api/jobs", headers: ["content-type": "multipart/form-data; boundary=\(b)"],
                                  body: try Data(contentsOf: out))
        #expect(req.formFields == ["source": "meeting"])
        let wav = try #require(req.fileBytes)
        #expect(wav.count == 44 + 10_000 && CallFixture.u32(wav, 40) == 10_000 && CallFixture.u16(wav, 22) == 2)
        #expect(Int16(bitPattern: CallFixture.u16(wav, 44 + 2499 * 4)) == Int16(1000 + 2499), "the last frame of the last part")
        #expect(throws: DictateError.noAudio) { _ = try Multipart.writeFile(fields: [], wavParts: [], to: out) }
    }

    @Test func uploadCallSendsTheMeetingFieldsAndReturnsTheJobID() async throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, id: "c1700000000", frames: 800)
        try CallStore.update(dir) {
            $0.marks = [.init(t: 3, note: "ask Omar")]
            $0.event = MeetingEvent(icalUid: "uid-1", title: "Budget", attendees: [.init(name: "Alex Example", email: "alex@example.com")])
        }
        let app = FakeApp(); app.update { $0.password = "pw" }
        let url = try await app.start(); defer { app.stop() }
        let id = try await CallFixture.client(url, language: "ar", password: "pw").uploadCall(dir: dir)
        #expect(id == "job-call-1")
        let r = try #require(app.requests(path: "/api/jobs").first)
        #expect(r.header("authorization") == "Bearer pw")
        let f = r.formFields
        #expect(f["source"] == "meeting" && f["channels"] == "2" && f["language"] == "ar" && f["model"] == "large-v3-turbo")
        #expect(f["recorded_at"] == CallStore.meta(dir)?.startedAt)
        #expect(f["marks"] == #"[{"note":"ask Omar","t":3}]"#)
        let raw = try #require(f["meeting"])
        let meeting = try #require(try JSONSerialization.jsonObject(with: Data(raw.utf8)) as? [String: Any])
        #expect(meeting["title"] as? String == "Budget")
        #expect(meeting["detected_app"] as? String == "zoom" && meeting["platform"] as? String == "zoom"
                && (meeting["event"] as? [String: Any])?["ical_uid"] as? String == "uid-1")
        #expect(r.fileBytes.map { CallFixture.u32($0, 40) } == 3200)
        #expect(!FileManager.default.fileExists(atPath: dir + "/upload.body"), "the body file is removed")
    }

    @Test func autoLanguageIsNotSent() async throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, frames: 100, app: nil)
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        _ = try await CallFixture.client(url).uploadCall(dir: dir)
        #expect(try #require(app.requests(path: "/api/jobs").first).formFields["language"] == nil)
    }

    @Test func aServerErrorKeepsTheFolder() async throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, frames: 100)
        let app = FakeApp(); app.update { $0.callStatus = 500 }
        let url = try await app.start(); defer { app.stop() }
        do { _ = try await CallFixture.client(url).uploadCall(dir: dir); Issue.record("expected a failure") } catch {
            guard case let .http(code, detail) = error else { Issue.record("got \(error)"); return }
            #expect(code == 500 && detail == "refused by the fake")
        }
        #expect(CallStore.parts(dir).count == 1 && CallStore.meta(dir) != nil && !FileManager.default.fileExists(atPath: dir + "/upload.body"))
        app.update { $0.password = "right" }
        await #expect(throws: DictateError.wrongPassword(configPath: "/c")) { _ = try await CallFixture.client(url, password: "wrong").uploadCall(dir: dir) }
    }

    @Test func consentReadAndAcknowledge() async throws {
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        let c = CallFixture.client(url)
        #expect(await c.consent() == false)
        #expect(await c.acknowledgeConsent())
        #expect(await c.consent() == true)
        let post = try #require(app.requests(path: "/api/consent").first { $0.method == "POST" })
        #expect(post.json?["acknowledged"] as? Bool == true && post.json?["client"] as? String == "mac")
        #expect(await CallFixture.client("http://127.0.0.1:1").consent() == nil, "no answer = unknown")
    }

    @Test func calendarNowMapsTheFirstEvent() async throws {
        let app = FakeApp()
        app.update { $0.calendarNowBody = #"{"items": [{"account_id": "a1", "uid": "u-9", "starts_at": "2026-11-16T10:00:00+03:00", "ends_at": "2026-11-16T10:30:00+03:00", "title": "Weekly", "attendees": [{"name": "Alex Example", "email": "alex@example.com"}, {"name": "", "email": "sam@example.com"}]}, {"uid": "u-10", "title": "Later"}]}"# }
        let url = try await app.start(); defer { app.stop() }
        let e = try #require(await CallFixture.client(url).calendarNow())
        #expect(e == MeetingEvent(icalUid: "u-9", startsAt: "2026-11-16T10:00:00+03:00", endsAt: "2026-11-16T10:30:00+03:00", title: "Weekly",
                                  attendees: [.init(name: "Alex Example", email: "alex@example.com"), .init(name: "sam@example.com", email: "sam@example.com")]))
        #expect(app.requests(path: "/api/calendar/now").first?.query == "margin_min=5")
        app.update { $0.calendarNowBody = #"{"items": []}"# }
        #expect(await CallFixture.client(url).calendarNow() == nil)
    }

    @Test func stateParsesTheDefaultWorkerOnlyWhenItIsCloud() {
        func parse(_ jobs: String) -> ServerState? {
            ServerState.parse(Data(#"{"app": {"version": "1"}, "auth": {"via": "open"}\#(jobs)}"#.utf8))
        }
        #expect(parse(#", "jobs": {"default_worker": {"name": "OpenAI", "cloud": true}}"#)?.jobsCloudName == "OpenAI")
        #expect(parse(#", "jobs": {"default_worker": {"name": "GPU laptop", "cloud": false}}"#)?.jobsCloudName == nil)
        #expect(parse(#", "jobs": {"default_worker": null}"#)?.jobsCloudName == nil)
        #expect(parse("")?.jobsCloudName == nil, "an older app has no jobs block")
    }
}
