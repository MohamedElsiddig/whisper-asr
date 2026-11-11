// QA (G1-S3 fix round): review W1 restart semantics (a device change mid-take restarts the capture into the
// same buffer; the take ends only after AudioRecorder.maxRestarts or when no input starts), the fallback the pill
// words after such a restart (B4), and the shortcuts.json route for chords the Settings recorder refuses (W5/B3).
import CoreAudio
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

/// An input list that changes while the take runs (unplug, replug).
final class MutableDevices: AudioDeviceSource, @unchecked Sendable {
    private let lock = NSLock()
    private var _list: [InputDevice]
    init(_ list: [InputDevice]) { _list = list }
    var list: [InputDevice] {
        get { lock.withLock { _list } }
        set { lock.withLock { _list = newValue } }
    }
    func inputs() -> [InputDevice] { list }
}

@MainActor @Suite struct QAFixRoundDevicesTests {
    func scratch() -> String {
        let d = NSTemporaryDirectory() + "dictate-qa-fix-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
        return d
    }

    func session(_ dir: String, capture: FakeCapture, devices: any AudioDeviceSource = FakeDevices.standard,
                 backend: FakeHotKeyBackend = FakeHotKeyBackend(), config: DictateConfig = DictateConfig()) -> DeviceSession {
        var c = config
        c.maxSeconds = 0
        return DeviceSession(config: c, paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                             logger: DeviceLogger(path: nil), capture: capture, devices: devices, probe: FakeProbe(),
                             pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: backend, keyRepeatDelay: 0.5)
    }

    func waitMain(_ cond: () -> Bool) async {
        for _ in 0..<200 where !cond() { try? await Task.sleep(nanoseconds: 5_000_000) }
    }

    /// Every sample of every segment is kept across the maximum number of restarts.
    @Test func samplesFromEverySegmentAreKeptAcrossThreeRestarts() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let s = session(dir, capture: cap)
        var restarted = 0, ended = 0
        s.recorder.onRestarted = { _ in restarted += 1 }
        s.onInterrupted = { _ in ended += 1 }
        s.take.pressed(.menu(.dictate))
        await cap.feed(speech(4_000))
        for i in 1...AudioRecorder.maxRestarts {
            cap.interrupted("change \(i)")
            await waitMain { s.recorder.restarts == i }
            await cap.feed(speech(4_000))
        }
        #expect(restarted == 3 && ended == 0 && s.take.phase == .listening)
        #expect(cap.startedWith.count == 4, "one start + three restarts: \(cap.startedWith)")
        let audio = s.recorder.stop()
        #expect(abs(audio.seconds - 1.0) < 0.001, "4 × 0.25 s kept: \(audio.seconds)")
    }

    /// The restart budget is per take: a new take after a flapping one can restart again.
    @Test func theRestartBudgetResetsForTheNextTake() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let s = session(dir, capture: cap)
        s.take.pressed(.menu(.dictate))
        for i in 1...AudioRecorder.maxRestarts {
            cap.interrupted("flap \(i)")
            await waitMain { s.recorder.restarts == i }
        }
        _ = s.take.cancel()
        #expect(!s.recorder.isRunning)
        s.take.pressed(.menu(.dictate))
        #expect(s.recorder.restarts == 0 && s.take.phase == .listening)
        cap.interrupted("first change of the new take")
        await waitMain { s.recorder.restarts == 1 }
        #expect(s.take.phase == .listening, "restarted, not ended: \(s.take.history)")
        _ = s.take.cancel()
    }

    /// No input left at all (the only mic unplugged): the take ends with what it has, stop reason `interrupted`.
    @Test func noInputLeftEndsTheTake() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let devs = MutableDevices(FakeDevices.standard.list)
        let s = session(dir, capture: cap, devices: devs)
        var ended: [String] = []
        s.onInterrupted = { ended.append($0) }
        s.take.pressed(.menu(.dictate))
        await cap.feed(speech(16_000))
        devs.list = []
        cap.interrupted("unplugged")
        await waitMain { s.take.phase != .listening }
        #expect(ended == ["unplugged"] && s.take.stopReason == .interrupted)
        #expect(cap.startedWith.count == 1, "nothing to restart on: \(cap.startedWith)")
        #expect(!s.recorder.isRunning && !cap.running)
    }

    /// A configuration change delivered after the take was stopped (or cancelled) must not restart a capture.
    @Test func aLateChangeAfterTheTakeIsIgnored() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let s = session(dir, capture: cap)
        var restarted = 0
        s.recorder.onRestarted = { _ in restarted += 1 }
        s.take.pressed(.menu(.dictate))
        _ = s.take.cancel()
        cap.interrupted("late")
        try? await Task.sleep(nanoseconds: 50_000_000)
        #expect(restarted == 0 && cap.startedWith.count == 1 && !s.recorder.isRunning && s.take.phase == .idle)
    }

    /// B4 after a W1 restart: the saved mic (Yeti) is unplugged mid-take and the recorder goes on with the system
    /// default. The pill's notice is built from `lastFallback` + `lastChoice` (AppDelegate.micNotice); `lastChoice`
    /// must name the device actually recording, or the pill says "Using Yeti Stereo Microphone" for the Yeti that
    /// was just unplugged.
    @Test func afterAnUnplugRestartTheChoiceNamesTheDefault() async {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let cap = FakeCapture()
        let devs = MutableDevices(FakeDevices.standard.list)
        var c = DictateConfig()
        c.micDevice = "AppleUSBAudioEngine:Yeti:1"
        let s = session(dir, capture: cap, devices: devs, config: c)
        s.take.pressed(.menu(.dictate))
        #expect(s.recorder.lastChoice?.device?.name == "Yeti Stereo Microphone" && s.recorder.lastFallback == nil)
        devs.list = devs.list.filter { $0.id != 11 }               // the Yeti is gone
        cap.interrupted("unplugged")
        await waitMain { s.recorder.restarts == 1 }
        #expect(cap.startedWith == [11, 10] && s.take.phase == .listening)
        #expect(s.recorder.lastFallback == .notConnected)
        #expect(s.recorder.lastChoice?.device?.name == "MacBook Pro Microphone",
                "BUG: lastChoice still names the unplugged mic after the restart: \(String(describing: s.recorder.lastChoice))")
        _ = s.take.cancel()
    }

    /// W5/B3 defence in depth: the Settings recorder refuses ⌘V / ⌘C / ⇧D, but shortcuts.json can also be written by
    /// hand or by the G2-S1 installer. A ⌘V hot key would swallow the paster's own ⌘V.
    @Test func shortcutsJsonWithCommandVIsNotRegistered() throws {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let b = FakeHotKeyBackend()
        let s = session(dir, capture: FakeCapture(), backend: b)
        s.start()
        try ShortcutsState().with(.dictate, chord: "Meta+V").with(.translate, chord: "Shift+D").save(path: s.paths.shortcuts)
        s.reload(s.paths.shortcuts)
        let regs = s.hotkeys.statuses.filter(\.registered).map(\.chord)
        // Fixed in the G1-S3 fix round 2: refused chords from the file are skipped; each action keeps its default.
        #expect(!regs.contains("Meta+V") && !regs.contains("Shift+D"), "registered from shortcuts.json: \(regs)")
        #expect(regs == ["Ctrl+Alt+D", "Ctrl+Alt+T", "Ctrl+Alt+E", "Ctrl+Alt+A"], "the defaults instead: \(regs)")
        s.stop()
    }
}
