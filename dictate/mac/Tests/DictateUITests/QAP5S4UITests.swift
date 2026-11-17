// P5 S4 QA: the call controller edges the plan's rules imply.
import DictateCore
import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

@MainActor @Suite("P5 S4 QA: call controller edges")
struct QACallControllerTests {
    /// Calls waiting is the recovery list: the call being recorded right now is not "waiting" (Retry would upload a
    /// half call and delete the folder the recorder is still writing).
    @Test func theCallBeingRecordedIsNotInCallsWaiting() async throws {
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        app.update { $0.consentAt = "2026-11-16T09:00:00Z" }
        let r = CallRig(); r.url = url
        r.model.actions = DictateActions(); r.controller.wire(&r.model.actions)
        r.model.actions.recordCall()
        await r.until { if case .recording = r.model.call { return true }; return false }
        guard case let .recording(rec) = r.model.call else { Issue.record("not recording: \(r.model.call)"); return }
        let w = try CallPartsWriter(dir: CallStore.dir(rec.callID, root: r.dir + "/calls"), app: nil)     // what the real capture writes
        try w.append(you: [1, 2, 3, 4], others: [4, 3, 2, 1])
        r.controller.refreshPending()                       // any upload finishing / a stop elsewhere does this
        #expect(r.model.pendingCalls.isEmpty, "the live call must not be offered for Retry/Delete")
        try w.close()
    }

    @Test func stoppingTwiceUploadsOnce() async throws {
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        app.update { $0.consentAt = "2026-11-16T09:00:00Z" }
        let r = CallRig(); r.url = url
        r.model.actions = DictateActions(); r.controller.wire(&r.model.actions)
        r.model.actions.recordCall()
        await r.until { if case .recording = r.model.call { return true }; return false }
        guard case let .recording(rec) = r.model.call else { Issue.record("not recording"); return }
        let w = try CallPartsWriter(dir: CallStore.dir(rec.callID, root: r.dir + "/calls"), app: nil)
        try w.append(you: [1, 2], others: [3, 4]); try w.close()
        r.model.actions.stopCall(); r.model.actions.stopCall()
        await r.until { if case .done = r.model.call { return true }; return false }
        #expect(app.requests(path: "/api/jobs").count == 1 && r.capture.stops == 1)
    }

    @Test func detectOffInTheConfigNeverPromptsEvenWithAnAllowlistedApp() {
        let r = CallRig()
        r.model.config.meetingDetect = false
        r.mics.current = [r.teams]
        r.run(30)
        #expect(r.model.call == .idle)
    }
}
