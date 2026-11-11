// G1-S3 review notes folded into the device layer: the take's observer list (S2), ending the take when the
// input device changes mid-take (S5), the microphone fallback the pill words (lastChoice / lastFallback), and the
// app-written shortcuts.json (Settings → Shortcuts, menu → Shortcut Mode).
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

@MainActor @Suite struct S3HooksTests {
    func scratch() -> String {
        let d = NSTemporaryDirectory() + "dictate-s3-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
        return d
    }

    func session(_ dir: String, capture: FakeCapture = FakeCapture(), backend: FakeHotKeyBackend = FakeHotKeyBackend(),
                 config: DictateConfig = DictateConfig()) -> DeviceSession {
        DeviceSession(config: config, paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                      logger: DeviceLogger(path: nil), capture: capture, devices: FakeDevices.standard, probe: FakeProbe(),
                      pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: backend, keyRepeatDelay: 0.5)
    }

    @Test func observersAreCalledInOrderWhateverSetsOnChange() {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let b = FakeHotKeyBackend()
        let s = session(dir, backend: b)
        var seen: [String] = []
        let first = s.take.observe { seen.append("a:" + $0.phase.name) }
        s.start()                                            // HotKeyCenter registers its own observer here
        s.take.observe { seen.append("b:" + $0.phase.name) }
        s.take.onChange = { seen.append("o:" + $0.phase.name) }   // set late: replaces nothing of the others
        b.press(HotKeyCenter.dictateID)
        #expect(s.take.phase == .listening)
        #expect(seen == ["o:listening", "a:listening", "b:listening"], "\(seen)")
        #expect(s.hotkeys.escapeRegistered, "the hot keys' observer still follows the phase (esc while listening)")
        s.take.removeObserver(first)
        _ = s.take.cancel()
        #expect(seen.suffix(2) == ["o:idle", "b:idle"] && !s.hotkeys.escapeRegistered)
        #expect(s.take.observerCount == 2)                  // b + the hot keys
        s.stop()
    }

    @Test func reattachingTheHotKeysDoesNotDoubleTheirObserver() {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let s = session(dir)
        s.hotkeys.attach(s.take)
        s.hotkeys.attach(s.take)
        #expect(s.take.observerCount == 1)
    }

    func waitMain(_ cond: () -> Bool) async {
        for _ in 0..<100 where !cond() { try? await Task.sleep(nanoseconds: 5_000_000) }
    }

    /// Review W1: a configuration change in the first second (a Bluetooth headset switching profile as the take
    /// starts) restarts the capture into the same buffer; the take goes on and keeps every sample.
    @Test func aDeviceChangeInTheFirstSecondRestartsTheCaptureAndKeepsTheSamples() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let s = session(dir, capture: cap)
        var ended: [String] = [], restarted: [String] = []
        s.onInterrupted = { ended.append($0) }
        s.recorder.onRestarted = { restarted.append($0) }
        s.take.pressed(.menu(.dictate))
        await cap.feed(speech(8_000))                       // 0.5 s
        cap.interrupted("the input device changed or was unplugged")
        await waitMain { !restarted.isEmpty }
        #expect(restarted.count == 1 && ended.isEmpty && s.take.phase == .listening, "\(s.take.history)")
        #expect(cap.startedWith == [10, 10] && s.recorder.restarts == 1 && s.recorder.isRunning)
        await cap.feed(speech(8_000))
        let audio = s.recorder.stop()
        #expect(abs(audio.seconds - 1.0) < 0.001, "both halves kept: \(audio.seconds) s")
    }

    /// Review round 2: a Bluetooth profile switch posts several configuration changes; the second one, queued from
    /// the same capture start, must not restart the fresh capture (nor use up the restart budget).
    @Test func twoNotificationsFromOneCaptureRestartOnce() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let s = session(dir, capture: cap)
        var restarted = 0
        s.recorder.onRestarted = { _ in restarted += 1 }
        s.take.pressed(.menu(.dictate))
        let first = cap.interruptSink()
        first?("the input device changed or was unplugged")
        first?("the input device changed or was unplugged")       // queued before the first one was handled
        await waitMain { restarted >= 1 }
        try? await Task.sleep(nanoseconds: 50_000_000)
        #expect(restarted == 1 && s.recorder.restarts == 1 && cap.startedWith.count == 2, "\(cap.startedWith)")
        #expect(s.take.phase == .listening)
        cap.interrupted("a later, real change")                      // from the new capture: restarts again
        await waitMain { restarted >= 2 }
        #expect(restarted == 2 && s.recorder.restarts == 2)
        _ = s.take.cancel()
    }

    /// The pill's notice after a restart where the saved mic is listed but does not start: the default took over.
    @Test func aListedMicThatFailsOnRestartIsAFallbackToTheDefault() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        var c = DictateConfig()
        c.micDevice = "AppleUSBAudioEngine:Yeti:1"
        let s = session(dir, capture: cap, config: c)
        s.take.pressed(.menu(.dictate))
        #expect(s.recorder.lastFallback == nil)
        cap.failDeviceID = 11
        cap.interrupted("profile switch")
        await waitMain { s.recorder.restarts == 1 }
        #expect(s.recorder.lastChoice?.device?.name == "MacBook Pro Microphone")
        #expect(s.recorder.lastFallback == .failedToStart(device: "Yeti Stereo Microphone", detail: "the microphone didn't start (device 11 refused)"))
        _ = s.take.cancel()
    }

    @Test func aChangeThatCannotBeRestartedEndsTheTakeWithWhatWasRecorded() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let s = session(dir, capture: cap)
        var ended: [String] = []
        s.onInterrupted = { ended.append($0) }
        s.take.pressed(.menu(.dictate))
        await cap.feed(speech(16_000))
        cap.startError = .recorderFailed(detail: "the device is gone")
        cap.interrupted("the input device changed or was unplugged")
        await waitMain { s.take.phase != .listening }
        #expect(s.take.stopReason == .interrupted && s.take.history.prefix(2) == ["listening", "transcribing"], "\(s.take.history)")
        #expect(ended == ["the input device changed or was unplugged"] && !s.recorder.isRunning)
    }

    @Test func aFlappingDeviceEndsTheTakeAfterThreeRestarts() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let s = session(dir, capture: cap)
        s.take.pressed(.menu(.dictate))
        for i in 1...AudioRecorder.maxRestarts {
            cap.interrupted("flap \(i)")
            await waitMain { s.recorder.restarts == i }
        }
        #expect(s.take.phase == .listening)
        cap.interrupted("flap again")
        await waitMain { s.take.phase != .listening }
        #expect(s.take.stopReason == .interrupted)
    }

    @Test func anUnpluggedPickedMicRestartsOnTheDefault() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        var c = DictateConfig()
        c.micDevice = "AppleUSBAudioEngine:Yeti:1"
        let s = session(dir, capture: cap, config: c)
        s.take.pressed(.menu(.dictate))
        cap.failDeviceID = 11                                  // the Yeti no longer starts
        cap.interrupted("unplugged")
        await waitMain { s.recorder.restarts == 1 }
        #expect(cap.startedWith == [11, 10] && s.take.phase == .listening)
        _ = s.take.cancel()
    }

    /// Review S7: while the menu is open, esc only closes it — the esc hot key is released and comes back after.
    @Test func escIsSuspendedWhileTheMenuIsOpen() {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let b = FakeHotKeyBackend()
        let s = session(dir, backend: b)
        s.start()
        b.press(HotKeyCenter.dictateID)
        #expect(s.hotkeys.escapeRegistered)
        s.hotkeys.escapeSuspended = true
        #expect(!s.hotkeys.escapeRegistered && b.registered[HotKeyCenter.escapeID] == nil)
        s.hotkeys.escapeSuspended = false
        #expect(s.hotkeys.escapeRegistered && s.take.phase == .listening)
        s.stop()
    }

    @Test func interruptOutsideListeningIsIgnored() {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let s = session(dir)
        #expect(s.take.interrupt("x") == false && s.take.phase == .idle)
    }

    @Test func theFallbackIsVisibleForThePill() throws {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        var c = DictateConfig()
        c.micDevice = "unplugged-usb-mic"
        let s = session(dir, config: c)
        s.take.pressed(.menu(.dictate))
        #expect(s.recorder.lastFallback == .notConnected)
        #expect(s.recorder.lastChoice?.device?.name == "MacBook Pro Microphone")
        _ = s.take.cancel()
    }

    @Test func shortcutsJsonWrittenByTheAppIsAppliedAndKeepsTheLinuxShape() throws {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let b = FakeHotKeyBackend()
        let s = session(dir, backend: b)
        s.start()
        let st = ShortcutsState().with(.dictate, chord: "Ctrl+Shift+D").with(mode: .hold)
        try st.save(path: s.paths.shortcuts, now: 1_800_000_000)
        s.reload(s.paths.shortcuts)
        #expect(s.hotkeys.shortcuts.mode == .hold && s.take.shortcutMode == .hold)
        #expect(s.hotkeys.statuses.first?.display == "⌃⇧D" && s.hotkeys.statuses.first?.registered == true)
        let json = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: s.paths.shortcuts))) as! [String: Any]
        #expect(json["mode"] as? String == "hold" && json["requested"] as? String == "hold")
        #expect((json["chords"] as? [String: String]) == ["dictate": "Ctrl+Shift+D", "translate": "Ctrl+Alt+T", "edit": "Ctrl+Alt+E",
                                                          "assistant": "Ctrl+Alt+A"])
        #expect(json["hold_available"] as? Bool == true && (json["written_at"] as? NSNumber)?.doubleValue == 1_800_000_000)
        let mode = (try FileManager.default.attributesOfItem(atPath: s.paths.shortcuts)[.posixPermissions] as? NSNumber)?.intValue
        #expect(mode == 0o600)
        #expect(ShortcutsState.load(path: s.paths.shortcuts) == {
            var x = st; x.holdAvailable = true; x.writtenAt = 1_800_000_000
            x.chords = ["dictate": "Ctrl+Shift+D", "translate": "Ctrl+Alt+T", "edit": "Ctrl+Alt+E", "assistant": "Ctrl+Alt+A"]; return x }())
        s.stop()
    }

    @Test func aTakenChordReportsItsStatus() throws {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let b = FakeHotKeyBackend()
        b.refuse[KeyCodes.code(for: "K")!] = HotKeyCenter.existsErr
        let s = session(dir, backend: b)
        s.start()
        try ShortcutsState().with(.dictate, chord: "Ctrl+Alt+K").save(path: s.paths.shortcuts)
        s.reload(s.paths.shortcuts)
        let d = try #require(s.hotkeys.statuses.first { $0.name == "dictate" })
        #expect(!d.registered && d.status == HotKeyCenter.existsErr)
        s.stop()
    }
}
