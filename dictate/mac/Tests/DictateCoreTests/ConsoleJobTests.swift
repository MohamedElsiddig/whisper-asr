// P12 N2: the job page's routes (detail, audio into a temp file, exports) against dictate/testdata/console/job.json and FakeApp.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

@Suite("console job page API", .serialized)
struct ConsoleJobTests {
    func api(_ url: String, password: String = "") -> ConsoleAPI {
        ConsoleAPI(appURL: url, password: password, clientID: "mac-test", transport: URLSessionTransport())
    }

    func scratch() throws -> URL {
        let d = FileManager.default.temporaryDirectory.appendingPathComponent("job-test-" + UUID().uuidString)
        try FileManager.default.createDirectory(at: d, withIntermediateDirectories: true)
        return d
    }

    @Test func detailDecodesTheVector() async throws {
        let v = try TestData.json("console/job.json")
        let want = v["want"] as! [String: Any]
        let app = FakeApp()
        app.update { $0.jobDetailBody = String(decoding: try! JSONSerialization.data(withJSONObject: v["detail"]!), as: UTF8.self) }
        let url = try await app.start()
        defer { app.stop() }
        let d = try await api(url).job("job-1")
        #expect(app.requests.last?.path == "/api/jobs/job-1")
        #expect(d.job.id == want["id"] as? String && d.job.meeting?.title == want["title"] as? String && d.job.audioAvailable == true)
        #expect(d.segments.count == want["segments"] as? Int)
        #expect(d.segments.map(\.speaker) == (want["speakers"] as! [Any]).map { $0 as? String })
        #expect(d.segments.map(\.speakerName) == (want["speakerNames"] as! [Any]).map { $0 as? String })
        #expect(d.segments[1].start == 4.2 && d.segments[1].end == 9.8 && d.segments[1].text.hasPrefix("Thanks"))
        #expect(d.marks == [ConsoleMark(t: 12.5, note: "Decision: ship Friday")])
    }

    @Test func detailWithoutSegmentsOrMarksIsEmptyAndABadReplyIsTyped() async throws {
        let app = FakeApp()
        app.update { $0.jobDetailBody = jobMinimal }
        let url = try await app.start()
        defer { app.stop() }
        let d = try await api(url).job("job-1")
        #expect(d.segments.isEmpty && d.marks.isEmpty)
        app.update { $0.jobDetailBody = "not json" }
        do { _ = try await api(url).job("job-1"); Issue.record("expected badReply") } catch { #expect(error == .badReply("JobDetail")) }
        app.update { $0.jobDetailStatus = 404 }
        do { _ = try await api(url).job("job-1"); Issue.record("expected 404") } catch { #expect(error.status == 404) }
    }

    @Test func exportsCarryTheServersFileName() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        let c = api(url)
        #expect(try await c.export("job-1", "txt").fileName == "standup_transcript.txt")
        #expect(try await c.export("job-1", "txt", timestamps: true).fileName == "standup_transcript_timestamps.txt")
        #expect(app.requests.last?.query == "timestamps=1")
        #expect(try await c.export("job-1", "srt").fileName == "standup.srt")
        #expect(try await c.export("job-1", "vtt").data == Data("hello transcript\n".utf8))
        #expect(ConsoleAPI.fileName("attachment; filename=\"a_b.txt\"") == "a_b.txt")
        #expect(ConsoleAPI.fileName("attachment; filename=\"_.txt\"; filename*=UTF-8''%D8%A7.txt") == "ا.txt")
        #expect(ConsoleAPI.fileName("inline") == nil)
    }

    @Test func audioIsWrittenInChunksToAPrivateFile() async throws {
        let bytes = Data((0..<2500).map { UInt8($0 % 251) })
        let app = FakeApp()
        app.update { $0.jobAudio = bytes }
        let url = try await app.start()
        defer { app.stop() }
        let dir = try scratch()
        defer { try? FileManager.default.removeItem(at: dir) }
        let f = try await api(url).audio("job-1", in: dir, chunk: 1000)
        #expect(try Data(contentsOf: f) == bytes)
        #expect(app.requests(path: "/api/jobs/job-1/audio").map { $0.header("range") } == ["bytes=0-999", "bytes=1000-1999", "bytes=2000-2999"])
        let mode = try FileManager.default.attributesOfItem(atPath: f.path)[.posixPermissions] as? Int
        #expect(mode == 0o600 && f.deletingLastPathComponent().path == dir.path)
    }

    @Test func audioRefusalsLeaveNoFile() async throws {
        let app = FakeApp()
        app.update { $0.consolePassword = "pw"; $0.jobAudio = Data(count: 100) }
        let url = try await app.start()
        defer { app.stop() }
        let dir = try scratch()
        defer { try? FileManager.default.removeItem(at: dir) }
        do { _ = try await api(url, password: "bad").audio("job-1", in: dir); Issue.record("expected 401") } catch { #expect(error.status == 401) }
        app.update { $0.jobAudioStatus = 410 }
        do { _ = try await api(url, password: "pw").audio("job-1", in: dir); Issue.record("expected 410") } catch { #expect(error.status == 410) }
        app.update { $0.jobAudioStatus = 200 }
        do { _ = try await api(url, password: "pw").audio("job-1", in: dir, maxBytes: 50); Issue.record("expected too large") } catch {
            #expect(error == .badReply("audio too large"))
        }
        #expect(try FileManager.default.contentsOfDirectory(atPath: dir.path).isEmpty)
    }
}

let jobMinimal = #"{"id": "job-1", "filename": "a.wav", "source": "upload", "status": "done", "created_at": "2026-11-09T14:05:00Z"}"#
