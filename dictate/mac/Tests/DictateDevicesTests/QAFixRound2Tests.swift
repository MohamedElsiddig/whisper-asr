// QA (G1-S3 fix round 2 re-verification): the pill's microphone notice after a W1 restart that lands BACK on
// MIC_DEVICE. The take started on the system default (MIC_DEVICE unplugged, or it failed to start); MIC_DEVICE then
// comes back and a configuration change restarts the capture on it. `lastChoice` becomes `.picked(MIC_DEVICE)`, so
// `lastFallback` must be cleared too — else AppDelegate.micNotice still says "<MIC_DEVICE> isn't connected / didn't
// start · Using <MIC_DEVICE>" while recording from it.
import CoreAudio
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

@MainActor @Suite struct QAFixRound2DevicesTests {
    func scratch() -> String {
        let d = NSTemporaryDirectory() + "dictate-qa-fix2-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
        return d
    }

    func session(_ dir: String, capture: FakeCapture, devices: any AudioDeviceSource) -> DeviceSession {
        var c = DictateConfig()
        c.maxSeconds = 0
        c.micDevice = "AppleUSBAudioEngine:Yeti:1"
        return DeviceSession(config: c, paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                             logger: DeviceLogger(path: nil), capture: capture, devices: devices, probe: FakeProbe(),
                             pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: FakeHotKeyBackend(),
                             keyRepeatDelay: 0.5)
    }

    func waitMain(_ cond: () -> Bool) async {
        for _ in 0..<200 where !cond() { try? await Task.sleep(nanoseconds: 5_000_000) }
    }

    /// Yeti unplugged at the start (default used), plugged back in: the restart records from the Yeti, no notice.
    @Test func aReplugRestartOnTheSavedMicClearsTheNotConnectedFallback() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let devs = MutableDevices(FakeDevices.standard.list.filter { $0.id != 11 })
        let s = session(dir, capture: cap, devices: devs)
        s.take.pressed(.menu(.dictate))
        #expect(cap.startedWith == [10] && s.recorder.lastFallback == .notConnected)
        devs.list = FakeDevices.standard.list                       // the Yeti is back
        cap.interrupted("the input device changed")
        await waitMain { s.recorder.restarts == 1 }
        #expect(cap.startedWith == [10, 11] && s.take.phase == .listening)
        #expect(s.recorder.lastChoice?.device?.name == "Yeti Stereo Microphone")
        // Open bug (QA round 2 re-verify): Recorder.restart never clears lastFallback when it lands on MIC_DEVICE.
        #expect(s.recorder.lastFallback == nil,
                "stale fallback while recording from MIC_DEVICE: \(String(describing: s.recorder.lastFallback))")
        _ = s.take.cancel()
    }

    /// Yeti listed but failed to start (default used), then starts on the restart: no "didn't start" notice.
    @Test func aRestartThatStartsTheSavedMicClearsTheFailedToStartFallback() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        cap.failDeviceID = 11
        let s = session(dir, capture: cap, devices: FakeDevices.standard)
        s.take.pressed(.menu(.dictate))
        guard case .failedToStart? = s.recorder.lastFallback else {
            Issue.record("expected failedToStart at the start: \(String(describing: s.recorder.lastFallback))"); return
        }
        cap.failDeviceID = nil
        cap.interrupted("profile switch")
        await waitMain { s.recorder.restarts == 1 }
        #expect(cap.startedWith == [10, 11] && s.take.phase == .listening)
        #expect(s.recorder.lastChoice?.device?.name == "Yeti Stereo Microphone")
        // Open bug (QA round 2 re-verify): Recorder.restart never clears lastFallback when it lands on MIC_DEVICE.
        #expect(s.recorder.lastFallback == nil,
                "stale fallback while recording from MIC_DEVICE: \(String(describing: s.recorder.lastFallback))")
        _ = s.take.cancel()
    }

    /// The control case (bug 1, fixed): a restart that stays on the default keeps the notice and names the default.
    @Test func aRestartThatStaysOnTheDefaultKeepsTheNotice() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let devs = MutableDevices(FakeDevices.standard.list.filter { $0.id != 11 })
        let s = session(dir, capture: cap, devices: devs)
        s.take.pressed(.menu(.dictate))
        cap.interrupted("another change")
        await waitMain { s.recorder.restarts == 1 }
        #expect(cap.startedWith == [10, 10])
        #expect(s.recorder.lastFallback == .notConnected && s.recorder.lastChoice?.device?.name == "MacBook Pro Microphone")
        _ = s.take.cancel()
    }
}
