// P5 S4: the call controller (CallController.swift) with fakes — tap choice and the `.app` → `.all` fallback, consent
// unknown/known, the acknowledge-before-record rule, "Never for <app>" writing MEETING_APPS, a start error, upload +
// recovery against the in-process fake app. No tap, no mic, no EventKit prompt, no real server.
import DictateCore
import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

@MainActor final class CallRig {
    let dir = NSTemporaryDirectory() + "call-ctl-\(UUID().uuidString)"
    let model: DictateModel
    let mics = FakeMicUsers(), capture = FakeCallCapture(), calendar = FakeCalendar()
    var clock = 1_000.0
    var url: String? = nil
    var controller: CallController!
    let teams = MicUser(bundleID: "com.microsoft.teams2", pid: 7, input: true, output: true)

    init() {
        model = DictateModel(settings: SettingsModel(path: dir + "/dictate.conf"))
        controller = CallController(model: model, mics: mics, capture: capture, calendar: calendar,
                                    client: { [weak self] in self?.url.map { u in
                                        var c = DictateConfig(); c.appURL = u
                                        return AppClient(config: c, configPath: "/c", secrets: MemorySecretStore())
                                    } },
                                    root: dir + "/calls", now: { [weak self] in self?.clock ?? 0 })
    }

    /// Seconds pass, one tick each (the mic-user poll runs every second tick).
    func run(_ seconds: Int) { for _ in 0..<seconds { clock += 1; controller.tick() } }

    /// The async tasks (consent, calendar, upload) settle.
    func until(_ ok: () -> Bool) async { for _ in 0..<200 where !ok() { try? await Task.sleep(nanoseconds: 20_000_000) } }

    deinit { try? FileManager.default.removeItem(atPath: dir) }
}

@MainActor @Suite("P5 S4: call controller")
struct CallControllerTests {
    @Test func tapIsTheAppsAudioUnlessAllIsChosenOrTheCallIsManual() {
        let teams = MeetingApps.app(id: "teams")
        #expect(CallController.tap(setting: "app", app: teams) == .app(prefixes: ["com.microsoft.teams", "com.microsoft.teams2"]))
        #expect(CallController.tap(setting: "all", app: teams) == .all)
        #expect(CallController.tap(setting: "app", app: nil) == .all)
    }

    @Test func consentUnknownShowsTheNoticeAndNothingRecordsBeforeItIsSaved() async {
        let r = CallRig()                                  // no client: consent() is unknown
        r.model.actions = DictateActions(); r.controller.wire(&r.model.actions)
        r.model.actions.recordCall()
        await r.until { r.model.callConsentNeeded }
        #expect(r.model.callConsentNeeded)
        guard case .notice = r.model.call else { Issue.record("expected the notice, got \(r.model.call)"); return }
        await r.controller.acknowledge()                   // the POST cannot be made: still the notice, still not recording
        guard case .notice = r.model.call else { Issue.record("still the notice, got \(r.model.call)"); return }
        #expect(r.capture.started.isEmpty)
    }

    @Test func acknowledgingRecordsAndATapThatFindsNoProcessFallsBackToAllSystemAudio() async throws {
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        let r = CallRig(); r.url = url
        r.capture.failsApp = true
        r.model.config.meetingTap = "app"
        r.model.actions = DictateActions(); r.controller.wire(&r.model.actions)
        r.mics.current = [r.teams]
        r.run(10)                                          // the prompt opens for Teams; the fake says: not acknowledged
        await r.until { r.model.callConsentNeeded }
        r.model.actions.promptAnswer(.record)
        guard case .notice = r.model.call else { Issue.record("expected the notice, got \(r.model.call)"); return }
        #expect(r.capture.started.isEmpty)
        await r.controller.acknowledge()
        guard case .recording = r.model.call else { Issue.record("expected recording, got \(r.model.call)"); return }
        #expect(r.capture.started.map(\.tap) == [.all], "the .app tap failed: all system audio instead")
        #expect(app.requests(path: "/api/consent").contains { $0.method == "POST" } && !r.model.callConsentNeeded)
    }

    @Test func aStartErrorEndsTheCallAsAFailedUploadWithTheReason() async throws {
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        app.update { $0.consentAt = "2026-11-16T09:00:00Z" }          // already acknowledged: Record goes straight to the capture
        let r = CallRig(); r.url = url
        r.capture.startError = .microphoneDenied
        r.model.actions = DictateActions(); r.controller.wire(&r.model.actions)
        r.model.actions.recordCall()
        await r.until { if case .failed = r.model.call { return true }; return false }
        guard case let .failed(_, reason) = r.model.call else { Issue.record("expected failed, got \(r.model.call)"); return }
        #expect(!reason.isEmpty && r.capture.started.isEmpty)
        r.model.actions.dismissCall()
        #expect(r.model.call == .idle)
    }

    @Test func neverForAnAppWritesMeetingApps() {
        let r = CallRig()
        r.model.config.meetingApps = MeetingApps.allIDs
        r.mics.current = [r.teams]
        r.model.actions = DictateActions(); r.controller.wire(&r.model.actions)
        r.run(10)
        guard case .prompt = r.model.call else { Issue.record("no prompt: \(r.model.call)"); return }
        r.model.actions.promptAnswer(.never)
        let saved = try? DictateConfig.load(path: r.dir + "/dictate.conf")
        #expect(saved?.meetingApps.contains("teams") == false && saved?.meetingApps.contains("zoom") == true)
    }

    @Test func aFailedUploadKeepsTheFolderAndARetryDeletesItOnceTheAppAnswers() async throws {
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        app.update { $0.callStatus = 503 }
        let r = CallRig(); r.url = url
        let dir = CallStore.dir("c1000", root: r.dir + "/calls")
        let w = try CallPartsWriter(dir: dir, app: nil)
        try w.append(you: [1, 2, 3, 4], others: [4, 3, 2, 1]); try w.close()
        r.controller.refreshPending()
        #expect(r.model.pendingCalls.map(\.id) == ["c1000"])
        r.model.actions = DictateActions(); r.controller.wire(&r.model.actions)
        r.model.actions.retryCall("c1000")
        await r.until { r.model.pendingCalls.first?.reason != nil }
        #expect(r.model.pendingCalls.map(\.id) == ["c1000"] && r.model.pendingCalls.first?.reason != nil, "kept, with the reason")
        app.update { $0.callStatus = 201 }
        r.model.actions.retryCall("c1000")
        await r.until { r.model.pendingCalls.isEmpty }
        #expect(r.model.pendingCalls.isEmpty && !FileManager.default.fileExists(atPath: dir))
    }

    @Test func aKeyBlocksRecording() {
        let r = CallRig()
        r.model.credential = .key
        r.model.actions = DictateActions(); r.controller.wire(&r.model.actions)
        r.model.actions.recordCall()
        #expect(r.model.call == .idle && r.capture.started.isEmpty)
    }

    @Test func theEventTimeJoinsThePromptLine() {
        let e = MeetingEvent(startsAt: "2026-11-16T10:00:00+00:00", endsAt: "2026-11-16T10:45:00+00:00", title: "Q4 launch sync")
        let range = CallPromptContent.timeRange(e)
        #expect(range?.count == 11 && range?.contains("–") == true)
        let c = CallPromptContent.make(.prompt(PromptInfo(app: MeetingApps.app(id: "teams"), title: "Q4 launch sync")), event: e,
                                       cloudName: nil, blockedByKey: false, consentNeeded: false)
        #expect(c?.line == "Teams · Q4 launch sync · \(range!)")
        #expect(CallPromptContent.timeRange(MeetingEvent(title: "x")) == nil)
    }
}
