// P5 S4 review fixes: write failure stops the call, start failure removes its folder, manual call attaches the event.
import DictateCore
import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

@MainActor @Suite("P5 S4 review fixes")
struct P5S4ReviewFixTests {
    private func recording(_ r: CallRig) async -> RecInfo? {
        r.model.actions = DictateActions(); r.controller.wire(&r.model.actions)
        r.model.actions.recordCall()
        await r.until { if case .recording = r.model.call { return true }; return false }
        if case let .recording(rec) = r.model.call { return rec }
        return nil
    }

    @Test func aWriteFailureStopsTheCallAndUploadsWhatExists() async throws {
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        app.update { $0.consentAt = "2026-11-16T09:00:00Z" }
        let r = CallRig(); r.url = url
        guard let rec = await recording(r) else { Issue.record("not recording"); return }
        let w = try CallPartsWriter(dir: CallStore.dir(rec.callID, root: r.dir + "/calls"), app: nil)
        try w.append(you: [1, 2], others: [3, 4]); try w.close()
        r.capture.onFailure?()
        await r.until { if case .done = r.model.call { return true }; return false }
        #expect(r.capture.stops == 1 && app.requests(path: "/api/jobs").count == 1)
        r.capture.onFailure?()                              // a late second report does nothing
        #expect(app.requests(path: "/api/jobs").count == 1)
    }

    @Test func aStartFailureDeletesTheEmptyFolderAndRetryJustDismisses() async throws {
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        app.update { $0.consentAt = "2026-11-16T09:00:00Z" }
        let r = CallRig(); r.url = url
        r.capture.startError = .microphoneDenied
        r.clock = 5_000
        let folder = CallStore.dir("c5000", root: r.dir + "/calls")
        try FileManager.default.createDirectory(atPath: folder, withIntermediateDirectories: true)   // what a real capture leaves
        r.model.actions = DictateActions(); r.controller.wire(&r.model.actions)
        r.model.actions.recordCall()
        await r.until { if case .failed = r.model.call { return true }; return false }
        guard case .failed = r.model.call else { Issue.record("got \(r.model.call)"); return }
        #expect(!FileManager.default.fileExists(atPath: folder))
        r.model.actions.retryCall("c5000")
        #expect(r.model.call == .idle && app.requests(path: "/api/jobs").isEmpty)
    }

    @Test func aManualCallWithConsentKnownStillGetsTheCalendarEvent() async throws {
        let app = FakeApp(); let url = try await app.start(); defer { app.stop() }
        app.update { $0.consentAt = "2026-11-16T09:00:00Z" }
        let r = CallRig(); r.url = url
        r.model.config.appleCalendar = "cal-1"
        r.calendar.event = MeetingEvent(title: "Q4 launch sync")
        guard await recording(r) != nil else { Issue.record("first call"); return }
        r.model.actions.stopCall()
        await r.until { if case .done = r.model.call { return true }; return false }
        r.model.actions.dismissCall()
        r.calendar.event = MeetingEvent(title: "Design review")
        r.clock += 100
        r.model.actions.recordCall()                        // consent is known: no prompt, no prepare()
        await r.until { r.model.callEvent?.title == "Design review" }
        #expect(r.model.callEvent?.title == "Design review")
    }

    @Test func prefixesMatchOnADotBoundaryOnly() {
        #expect(MeetingApps.match(bundleID: "com.apple.WebKit")?.id == "safari")
        #expect(MeetingApps.match(bundleID: "com.apple.WebKit.GPU")?.id == "safari")
        #expect(MeetingApps.match(bundleID: "com.apple.WebKitX") == nil)
        #expect(MeetingApps.match(bundleID: "com.google.ChromeRemoteDesktop") == nil)
        #expect(MeetingApps.match(bundleID: "com.google.Chrome.helper.Renderer")?.id == "chrome")
        #expect(MeetingApps.match(bundleID: "com.microsoft.edgemac.helper")?.id == "edge")
        #expect(MeetingApps.match(bundleID: "com.microsoft.teams2")?.id == "teams")
    }
}
