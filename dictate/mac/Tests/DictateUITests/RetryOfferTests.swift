// Owner decision B2 (29 Oct, "both"): (A) after Settings saves a changed APP_URL or PASSWORD while the last take
// failed with something to retry, the pill offers "Settings changed · Retry the last take?" (Retry + ×); (B) the
// menu shows "Retry Last Take" while such a take exists. Retry uses the CURRENT address/password (option B).
import DictateCore
import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

@MainActor @Suite struct RetryOfferTests {
    @Test func theOfferPill() {
        let c = PillContent.retryOffer
        #expect(c.title == "Settings changed" && c.subtitle == "Retry the last take?" && c.action == .retry)
        #expect(c.dismissible && c.dwell == 8 && !c.cancellable)
        #expect(PillContent.offersRetry(connectionChanged: true, canRetry: true))
        #expect(!PillContent.offersRetry(connectionChanged: false, canRetry: true), "another setting: no offer")
        #expect(!PillContent.offersRetry(connectionChanged: true, canRetry: false), "nothing to retry: no offer")
        let m = PillModel()
        _ = m.rest()
        #expect(m.offer(c) == .show(reposition: true) && m.shape == .pill && m.dwellLeft == 8)
        m.hover(true)
        #expect(m.dismiss() == .show(reposition: true) && m.shape == .bubble && !m.hovering && m.dwellLeft == nil)
        _ = m.offer(c)
        #expect(m.tick(8.01) && m.shape == .bubble, "the normal dwell")
    }

    @Test func theMenuItemFollowsCanRetry() {
        var i = MenuContent.Input()
        i.connection = .connected(model: "m", milliseconds: 1)
        i.phase = .failed(.wrongPassword(configPath: ""))
        i.canRetry = true
        #expect(MenuContent.make(i).showRetry)
        i.canRetry = false
        #expect(!MenuContent.make(i).showRetry)
        i.phase = .failed(.unreachable(appURL: "", detail: ""))
        i.canRetry = true
        let off = MenuContent.make(i)
        #expect(off.offline != nil && off.showRetry, "also under Can't reach the app")
        i.phase = .transcribing
        #expect(!MenuContent.make(i).showRetry, "never during a live take")
    }

    func session(_ dir: String, appURL: String, capture: FakeCapture) -> DeviceSession {
        var c = DictateConfig()
        c.appURL = appURL
        c.maxSeconds = 0
        return DeviceSession(config: c, paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                             logger: DeviceLogger(path: nil), capture: capture, devices: FakeDevices.standard, probe: FakeProbe(),
                             pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: FakeHotKeyBackend(), keyRepeatDelay: 0.5)
    }

    func waitTerminal(_ take: TakeCoordinator) async {
        for _ in 0..<500 where !take.phase.isTerminal { try? await Task.sleep(nanoseconds: 10_000_000) }
    }

    /// The whole flow: a take fails (the app is not at the saved address), Settings saves the right address, the
    /// offer is due, the menu item is there, and Retry sends the kept audio to the NEW address.
    @Test func settingsSaveOffersRetryAndRetryGoesToTheNewAddress() async throws {
        let dir = NSTemporaryDirectory() + "dictate-retry-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        let cap = FakeCapture()
        let s = session(dir, appURL: "http://127.0.0.1:1", capture: cap)     // nothing listens on port 1
        s.take.pressed(.menu(.dictate))
        await cap.feed(speech(16_000))
        s.take.pressed(.menu(.dictate))
        await waitTerminal(s.take)
        #expect(s.take.phase.name == "app-unreachable" && s.take.canRetry, "\(s.take.history)")

        let settings = SettingsModel(path: s.paths.config)
        var offered: [Bool] = []
        settings.onSaved = { _, changed in
            s.reload(s.paths.config)
            offered.append(PillContent.offersRetry(connectionChanged: changed, canRetry: s.take.canRetry))
        }
        settings.appURL = url
        #expect(settings.commit([.appURL]))
        #expect(offered == [true])

        #expect(s.take.retry())
        await waitTerminal(s.take)
        #expect(s.take.phase == .pasted && app.requests(path: "/v1/audio/transcriptions").count == 1, "\(s.take.history)")
        #expect(!s.take.canRetry, "the item and the offer go once retried")
    }

    @Test func aNewTakeOrACancelRemovesTheRetry() async throws {
        let dir = NSTemporaryDirectory() + "dictate-retry-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let s = session(dir, appURL: "http://127.0.0.1:1", capture: cap)
        s.take.pressed(.menu(.dictate))
        await cap.feed(speech(16_000))
        s.take.pressed(.menu(.dictate))
        await waitTerminal(s.take)
        #expect(s.take.canRetry)
        s.take.pressed(.menu(.dictate))                     // a new take replaces it
        #expect(s.take.phase == .listening && !s.take.canRetry)
        _ = s.take.cancel()
        #expect(!s.take.canRetry)
    }
}
