// P5 S4 QA: the edges the vectors do not pin (exact second boundaries, output-only, helper processes, one call at a
// time), a crashed call's upload, the 4 GB guard, the upload's exact field set and its error mapping.
@testable import DictateCore
import DictateTestSupport
import Foundation
import Testing

@Suite("P5 S4 QA: call machine boundaries")
struct QAMeetingTests {
    static func zoom(input: Bool = true) -> CallEvent { .micUsers([MicUser(bundleID: "us.zoom.xos", pid: 1, input: input, output: true)]) }
    static func prompting(at t: Double = 0) -> CallMachine {
        var m = CallMachine()
        _ = m.step(Self.zoom(), now: t); _ = m.step(.tick, now: t + 8)
        return m
    }
    static func recording(consent: Bool = true) -> CallMachine {
        var m = Self.prompting()
        if consent { _ = m.step(.consentAcknowledged, now: 8) }
        _ = m.step(.answer(.record), now: 9)
        return m
    }

    @Test func debounceIsExactlyEightSecondsAndAReleaseRestartsIt() {
        var m = CallMachine()
        _ = m.step(Self.zoom(), now: 0)
        _ = m.step(.tick, now: 7.9)
        #expect(m.state == .idle)
        _ = m.step(.micUsers([]), now: 5); _ = m.step(Self.zoom(), now: 6)      // released and back: counts from 6
        _ = m.step(.tick, now: 13.9)
        #expect(m.state == .idle)
        #expect(m.step(.tick, now: 14) == [.showPrompt(PromptInfo(app: MeetingApps.app(id: "zoom"), title: nil))])
    }

    @Test func anAppOnlyPlayingAudioIsNotACall() {
        var m = CallMachine()
        _ = m.step(Self.zoom(input: false), now: 0)
        _ = m.step(.tick, now: 60)
        #expect(m.state == .idle)
    }

    @Test func promptTimesOutAtThirtySecondsNotBefore() {
        var m = Self.prompting()
        _ = m.step(.tick, now: 37.9)
        guard case .prompt = m.state else { Issue.record("closed early: \(m.state)"); return }
        #expect(m.step(.tick, now: 38) == [.hidePrompt] && m.state == .idle)
    }

    @Test func notThisCallComesBackOnlyAfterTheMicWasFreeSixtySeconds() {
        func run(gap: Double) -> Bool {
            var m = Self.prompting()
            _ = m.step(Self.zoom(), now: 8)                                  // the poll that last saw it
            _ = m.step(.answer(.notThisCall), now: 9)
            _ = m.step(.micUsers([]), now: 10)
            _ = m.step(Self.zoom(), now: 8 + gap)                            // last seen at t=8
            _ = m.step(.tick, now: 8 + gap + 8)
            if case .prompt = m.state { return true }
            return false
        }
        #expect(!run(gap: 59.9) && run(gap: 60))
    }

    @Test func noSecondPromptWhileRecordingAndNoneForTheSameSessionAfterwards() {
        var m = Self.recording()
        _ = m.step(.micUsers([MicUser(bundleID: "us.zoom.xos", pid: 1, input: true, output: true),
                              MicUser(bundleID: "com.google.Chrome.helper", pid: 2, input: true, output: true)]), now: 10)
        _ = m.step(.tick, now: 30)
        guard case .recording = m.state else { Issue.record("a prompt interrupted the call: \(m.state)"); return }
        _ = m.step(.stop, now: 31)
        _ = m.step(.uploaded(jobURL: "j"), now: 32)
        _ = m.step(.micUsers([MicUser(bundleID: "us.zoom.xos", pid: 1, input: true, output: true)]), now: 33)
        _ = m.step(.tick, now: 50)
        #expect(m.state == .idle, "Zoom was already asked in this mic session")
    }

    @Test func callEndedAsksAtThirtySecondsAndStopsAtTwoMinutes() {
        var m = Self.recording()
        _ = m.step(Self.zoom(), now: 10); _ = m.step(.micUsers([]), now: 11)       // the app released the mic at 10
        _ = m.step(.tick, now: 39.9)
        guard case .recording = m.state else { Issue.record("asked early: \(m.state)"); return }
        _ = m.step(.tick, now: 40)
        guard case .callEnded = m.state else { Issue.record("no ask at 30 s: \(m.state)"); return }
        _ = m.step(.tick, now: 159.9)
        guard case .callEnded = m.state else { Issue.record("stopped early: \(m.state)"); return }
        #expect(m.step(.tick, now: 160).contains(.stopRecording))
    }

    @Test func aManualCallNeverAsksCallEnded() {
        var m = CallMachine()
        _ = m.step(.consentAcknowledged, now: 0); _ = m.step(.manualRecord, now: 1)
        _ = m.step(.micUsers([]), now: 500)
        guard case .recording = m.state else { Issue.record("a manual call ended by itself: \(m.state)"); return }
    }

    @Test func helperProcessesMapToTheirAppAndBrowsersCarryNoPlatform() {
        let cases = [("com.google.Chrome.helper.Renderer", "chrome"), ("com.microsoft.edgemac.helper", "edge"),
                     ("company.thebrowser.Browser.helper", "arc"), ("com.brave.Browser.helper", "brave"),
                     ("org.mozilla.firefox", "firefox"), ("com.tinyspeck.slackmacgap.helper", "slack"),
                     ("Cisco-Systems.Spark", "webex"), ("us.zoom.xos", "zoom"), ("com.apple.FaceTime", "facetime")]
        for (bundle, id) in cases { #expect(MeetingApps.match(bundleID: bundle)?.id == id, "\(bundle)") }
        #expect(MeetingApps.all.filter(\.isBrowser).allSatisfy { $0.platform == nil })
        #expect(MeetingApps.all.filter { !$0.isBrowser }.allSatisfy { $0.platform != nil })
        #expect(MeetingApps.match(bundleID: "local.whisper-asr.dictate") == nil, "the dictation app itself is never a call")
    }

    @Test func neverOnlyDropsThatAppAndTheMachineReportsIt() {
        var m = Self.prompting()
        #expect(m.step(.answer(.never), now: 9) == [.disableApp("zoom"), .hidePrompt])
        #expect(!m.enabled.contains("zoom") && m.enabled.contains("teams"))
    }
}

@Suite("P5 S4 QA: a crashed call and the upload body")
struct QACallUploadTests {
    @Test func aCrashedCallUploadsItsRealDurationAndItsStoredMeeting() async throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, id: "c1700000001", frames: 2500, close: false)     // 3 parts, the last one never closed
        try CallStore.update(dir) { $0.event = MeetingEvent(icalUid: "u", title: "Crash sync") }
        let last = CallStore.parts(dir)[2]
        let h = try FileHandle(forWritingTo: last); try h.seekToEnd(); try h.write(contentsOf: Data([9, 9])); try h.close()     // a torn frame
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        _ = try await CallFixture.client(url).uploadCall(dir: dir)
        let r = try #require(app.requests(path: "/api/jobs").first)
        let wav = try #require(r.fileBytes)
        #expect(CallFixture.u32(wav, 40) == 10_000 && wav.count == 44 + 10_000, "2500 frames, the torn half-frame dropped")
        #expect(CallFixture.u32(wav, 4) == 36 + 10_000)
        #expect(r.formFields["meeting"]?.contains("Crash sync") == true && r.formFields["recorded_at"] == CallStore.meta(dir)?.startedAt)
    }

    @Test func aHeaderOnlyOrEmptyPartCountsAsNoAudio() throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, frames: 0)
        try Data().write(to: URL(fileURLWithPath: dir + "/part-001.wav"))            // a crash before the header was written
        try Data(count: 20).write(to: URL(fileURLWithPath: dir + "/part-002.wav"))   // shorter than a header
        #expect(CallStore.parts(dir).allSatisfy { CallStore.pcmBytes($0) == 0 })
        #expect(throws: DictateError.noAudio) {
            _ = try Multipart.writeFile(fields: [], wavParts: CallStore.parts(dir), to: URL(fileURLWithPath: root + "/b"))
        }
        #expect(CallStore.pending(root: root).isEmpty)
    }

    @Test func aCallOverFourGigabytesIsRefusedBeforeAnythingIsWritten() throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, frames: 0)
        let big = URL(fileURLWithPath: dir + "/part-001.wav")
        try Data().write(to: big)
        let h = try FileHandle(forWritingTo: big); try h.truncate(atOffset: UInt64(UInt32.max) + 100); try h.close()      // sparse
        let out = URL(fileURLWithPath: root + "/body")
        do { _ = try Multipart.writeFile(fields: [], wavParts: [big], to: out); Issue.record("expected tooLarge") } catch {
            guard case .tooLarge = error else { Issue.record("got \(error)"); return }
        }
        #expect(!FileManager.default.fileExists(atPath: out.path))
    }

    @Test func theUploadSendsExactlyTheMeetingFieldsAndNoSecondFile() async throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, frames: 50, app: nil)
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        _ = try await CallFixture.client(url).uploadCall(dir: dir)
        let r = try #require(app.requests(path: "/api/jobs").first)
        #expect(Set(r.formFields.keys) == ["model", "source", "channels", "recorded_at", "marks", "meeting"], "no file_others, no language on auto")
        #expect(r.formFields["marks"] == "[]" && r.formFields["meeting"] == "{}")
        let body = String(decoding: r.body, as: UTF8.self)
        #expect(body.contains(#"name="file"; filename="call.wav""#) && !body.contains("file_others"))
    }

    @Test func serverAnswersMapToTheErrorsThePillShows() async throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, frames: 50)
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        for status in [413, 429, 503, 400, 422] {
            app.update { $0.callStatus = status }
            do { _ = try await CallFixture.client(url).uploadCall(dir: dir); Issue.record("\(status) was accepted") } catch {
                switch (status, error) {
                case (413, .tooLarge), (429, .rateLimited), (503, .workerOffline): break
                case (400, .http(400, _)), (422, .http(422, _)): break
                default: Issue.record("\(status) -> \(error)")
                }
            }
            #expect(CallStore.parts(dir).count == 1, "\(status) keeps the folder")
        }
    }

    @Test func consentAnOlderAppOrAKeyCannotAnswerIsUnknownNotNo() async throws {
        let app = FakeApp(); app.update { $0.password = "pw" }
        let url = try await app.start(); defer { app.stop() }
        #expect(await CallFixture.client(url, password: "wrong").consent() == nil, "401 = unknown")
        #expect(await CallFixture.client(url, password: "wrong").acknowledgeConsent() == false)
        #expect(await CallFixture.client(url, password: "pw").consent() == false, "answered, not acknowledged")
    }

    @Test func resumingAFolderNeverOverwritesAnOlderPart() throws {
        let root = CallFixture.root(); defer { try? FileManager.default.removeItem(atPath: root) }
        let dir = try CallFixture.make(root, frames: 10)
        let before = try Data(contentsOf: CallStore.parts(dir)[0])
        let w = try CallPartsWriter(dir: dir, app: "teams")
        try w.append(you: [5, 6], others: [7, 8]); try w.close()
        let after = try Data(contentsOf: CallStore.parts(dir)[0])
        #expect(CallStore.parts(dir).count == 2 && after == before)
        #expect(CallStore.meta(dir)?.app == "zoom", "call.json kept")
    }

    @Test func callIDsThatArePathsAreNeverValid() {
        for bad in ["", "../x", "a/b", "a b", ".", "..", String(repeating: "a", count: 65), "é1"] { #expect(!CallStore.isValid(bad), "\(bad)") }
        #expect(CallStore.isValid("c1700000000") && CallStore.isValid("c_1-2"))
    }
}
