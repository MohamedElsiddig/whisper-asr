// DictateDevices unit tests: device filter, hot-key mapping, permissions.json format, paster rules, watcher,
// logger. Fakes only: no microphone, no hot key, no pasteboard, no TCC prompt.
import CoreAudio
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

func tempDir() -> String {
    let d = NSTemporaryDirectory() + "dictate-devices-tests-\(UUID().uuidString)"
    try! FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
    return d
}

@Suite("audio devices")
struct AudioDeviceTests {
    let all = FakeDevices.standard.list

    @Test func pickerHidesVirtualAndAggregate() {
        #expect(AudioDevices.pickable(all).map(\.uid) == ["BuiltInMicrophoneDevice", "AppleUSBAudioEngine:Yeti:1"])
        let auto = InputDevice(id: 30, uid: "auto", name: "Auto", isDefault: false, transport: kAudioDeviceTransportTypeAutoAggregate)
        #expect(AudioDevices.pickable([auto]).isEmpty)
    }

    @Test func pickerKeepsTheConfiguredDeviceAndUnknownTransports() {
        #expect(AudioDevices.pickable(all, keepUID: "~:AMS2_Aggregate:0").map(\.id) == [10, 11, 13])
        let bt = InputDevice(id: 40, uid: "bt", name: "AirPods", isDefault: false, transport: kAudioDeviceTransportTypeBluetooth)
        let odd = InputDevice(id: 41, uid: "odd", name: "Odd", isDefault: false, transport: 0x6F646421)
        #expect(AudioDevices.pickable([bt, odd]).count == 2, "Bluetooth and unknown four-char codes stay")
    }

    @Test func selectHonoursMicDeviceWithFallback() {
        #expect(AudioDevices.select(uid: "", in: all) == .systemDefault(all[0]))
        #expect(AudioDevices.select(uid: "MSTeamsAudioDevice_UID", in: all) == .picked(all[2]), "a chosen virtual input is honoured")
        let gone = AudioDevices.select(uid: "Gone", in: all)
        #expect(gone == .fallback(missingUID: "Gone", to: all[0]) && gone.device?.id == 10)
        #expect(gone.logDescription.contains("is not connected"))
        let noDefault = all.map { InputDevice(id: $0.id, uid: $0.uid, name: $0.name, isDefault: false, transport: $0.transport) }
        #expect(AudioDevices.select(uid: "", in: noDefault).device == nil)
    }

    @Test func transportNamesAndDescription() {
        #expect(AudioDevices.transportName(kAudioDeviceTransportTypeUSB) == "usb")
        #expect(AudioDevices.transportName(kAudioDeviceTransportTypeVirtual) == "virtual")
        #expect(AudioDevices.transportName(0x6F646421) == "'odd!'")
        #expect(AudioDevices.transportName(0x01) == "0x1")
        let d = AudioDevices.describe(all)
        #expect(d.contains("MacBook Pro Microphone [built-in] default") && d.contains("Microsoft Teams Audio [virtual] HIDDEN"))
    }
}

@Suite("hot keys", .serialized)
@MainActor
struct HotKeyTests {
    func rig(_ state: ShortcutsState = ShortcutsState()) -> (FakeHotKeyBackend, HotKeyCenter, TakeCoordinator, FakeCapture) {
        let backend = FakeHotKeyBackend()
        let center = HotKeyCenter(backend: backend)
        let capture = FakeCapture()
        let rec = AudioRecorder(capture: capture, devices: FakeDevices.standard, permissions: FakeProbe())
        let take = TakeCoordinator(config: DictateConfig(), recorder: rec,
                                   paster: Paster(pasteboard: FakePasteboard(), poster: FakeKeyPoster(), canPost: { true }),
                                   configPath: "/nonexistent/dictate.conf")
        center.attach(take)
        center.apply(state)
        return (backend, center, take, capture)
    }

    @Test func defaultChordsMapToCarbonCodes() {
        let (b, c, _, _) = rig()
        #expect(b.installs == 1)
        #expect(b.registered[1]?.keyCode == 0x02 && b.registered[1]?.modifiers == 0x1000 | 0x0800)
        #expect(b.registered[2]?.keyCode == 0x11 && b.registered[2]?.modifiers == 0x1800)
        #expect(c.statuses.map(\.display) == ["⌃⌥D", "⌃⌥T", "⌃⌥E", "⌃⌥A"]
                && c.statuses.map(\.chord) == ["Ctrl+Alt+D", "Ctrl+Alt+T", "Ctrl+Alt+E", "Ctrl+Alt+A"])
        #expect(b.registered[HotKeyCenter.editID]?.keyCode == 0x0E && b.registered[HotKeyCenter.editID]?.modifiers == 0x1800)
        let json = c.statusJSON
        #expect(json["mode"] as? String == "toggle")
        #expect((json["dictate"] as? [String: Any])?["registered"] as? Bool == true)
    }

    @Test func shortcutsJSONChordsAndModeAreUsed() {
        var s = ShortcutsState()
        s.mode = .hold
        s.chords = ["dictate": "Meta+Shift+F5", "translate": "F13"]
        let (b, c, take, _) = rig(s)
        #expect(b.registered[1]?.keyCode == 0x60 && b.registered[1]?.modifiers == 0x0100 | 0x0200)
        #expect(b.registered[2]?.keyCode == 0x69 && b.registered[2]?.modifiers == 0)
        #expect(take.shortcutMode == .hold && c.shortcuts.mode == .hold)
    }

    @Test func invalidOrAltOnlyChordsFallBackToDefaults() {
        var s = ShortcutsState()
        s.chords = ["dictate": "Alt+D", "translate": "Hyper+Q"]
        let (b, _, _, _) = rig(s)
        #expect(b.registered[1]?.keyCode == 0x02 && b.registered[2]?.keyCode == 0x11)
    }

    @Test func clashAndRefusalAreReported() {
        var s = ShortcutsState()
        s.chords = ["dictate": "Ctrl+Alt+T", "translate": "Ctrl+Alt+T"]
        let (b, c, _, _) = rig(s)
        #expect(b.registered[2] == nil && c.statuses[1].registered == false && c.statuses[1].chord.isEmpty)
        b.refuse[0x02] = -9878
        c.apply(ShortcutsState())
        #expect(c.statuses[0] == ChordStatus(name: "dictate", chord: "Ctrl+Alt+D", display: "⌃⌥D", registered: false,
                                              status: -9878, message: "another app already uses ⌃⌥D"))
        #expect(c.statuses[1].registered)
        b.refuse = [:]
        c.apply(ShortcutsState())
        #expect(c.statuses.allSatisfy { $0.registered }, "a failed chord is retried on the next apply")
    }

    @Test func handlerInstallFailureMarksBothDead() {
        let b = FakeHotKeyBackend()
        b.installStatus = -50
        let c = HotKeyCenter(backend: b)
        c.apply(ShortcutsState())
        #expect(b.registered.isEmpty && c.statuses.count == 4 && c.statuses.allSatisfy { !$0.registered })
    }

    @Test func pressReleaseRouteToTheTakeAndEscOnlyWhileListening() async {
        let (b, center, take, capture) = rig()
        defer { withExtendedLifetime(center) {} }          // the backend holds the center weakly (as the app's session does)
        b.press(2); b.release(2)
        #expect(take.phase == .listening && take.mode == .translate)
        #expect(b.registered[3]?.keyCode == 0x35 && b.registered[3]?.modifiers == 0)
        await capture.feed(speech(100))
        b.press(3)
        #expect(take.phase == .idle && b.registered[3] == nil)
        b.press(3)                                          // not registered at rest: nothing happens
        #expect(take.history.last == "cancelled")
    }

    @Test func escIsIgnoredOutsideListening() {
        let (_, c, take, _) = rig()
        c.handle(id: HotKeyCenter.escapeID, pressed: true)
        #expect(take.phase == .idle && take.history.isEmpty)
    }

    @Test func attachKeepsAnExistingOnChange() {
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        let take = TakeCoordinator(config: DictateConfig(),
                                   recorder: AudioRecorder(capture: FakeCapture(), devices: FakeDevices.standard, permissions: FakeProbe()),
                                   paster: Paster(pasteboard: FakePasteboard(), poster: FakeKeyPoster(), canPost: { true }),
                                   configPath: "/nonexistent/dictate.conf")
        var seen: [String] = []
        take.onChange = { seen.append($0.phase.name) }
        c.attach(take)
        c.apply(ShortcutsState())
        b.press(1)
        #expect(seen == ["listening"] && b.registered[3] != nil)
    }

    @Test func unregisterAllReleasesEverything() {
        let (b, c, take, _) = rig()
        b.press(1)
        #expect(take.phase == .listening)
        c.unregisterAll()
        #expect(b.registered.isEmpty && c.statuses.isEmpty && !c.escapeRegistered)
    }

    @Test func repeatWindow() {
        #expect(HotKeyCenter.repeatWindow(keyRepeatDelay: 0) == 1.0)
        #expect(HotKeyCenter.repeatWindow(keyRepeatDelay: 0.7) == 1.0)
        #expect(abs(HotKeyCenter.repeatWindow(keyRepeatDelay: 1.5) - 1.8) < 1e-9)
        #expect(HotKeyCenter.repeatWindow(keyRepeatDelay: .nan) == 1.0)
    }
}

@Suite("permissions.json")
struct PermissionsFileTests {
    @Test func exactFormat() throws {
        let s = PermissionSnapshot(microphone: .notDetermined, accessibility: true, postEvent: false)
        let text = String(decoding: PermissionsFile.encode(s, restartNeeded: true, pid: 4242, at: 1761739200.5), as: UTF8.self)
        #expect(text == #"{"accessibility":"denied","at":1761739200.5,"calendars":"off","input_monitoring":"granted","microphone":"not_determined","pid":4242,"post_event":"denied","restart_needed":true,"system_audio":"unknown"}"# + "\n")
        let ok = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true)
        let obj = PermissionsFile.payload(ok, restartNeeded: false, pid: 1, at: 0)
        #expect(obj["accessibility"] as? String == "granted" && obj["microphone"] as? String == "granted")
        #expect(Set(obj.keys) == ["accessibility", "at", "calendars", "input_monitoring", "microphone", "pid", "post_event", "restart_needed", "system_audio"])
    }

    @Test func atomicWrite0600WithoutTempLeftovers() throws {
        let dir = tempDir()
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/state/permissions.json"
        let s = PermissionSnapshot(microphone: .denied, accessibility: false, postEvent: false)
        try PermissionsFile.write(s, restartNeeded: false, path: path, pid: 7, at: 1)
        try PermissionsFile.write(s, restartNeeded: true, path: path, pid: 7, at: 2)
        let mode = try FileManager.default.attributesOfItem(atPath: path)[.posixPermissions] as? NSNumber
        #expect(mode?.intValue == 0o600)
        #expect(try FileManager.default.contentsOfDirectory(atPath: dir + "/state") == ["permissions.json"])
        let json = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path))) as? [String: Any]
        #expect(json?["restart_needed"] as? Bool == true && json?["microphone"] as? String == "denied")
    }

    @Test func accessWatchFlow() {
        var w = AccessWatch()
        #expect(w.observe(ax: true, postEvent: false) == .init(poll: false, offerRestart: false), "trusted at launch: no offer")
        #expect(!w.needsRestart)
        w = AccessWatch()
        #expect(w.observe(ax: false, postEvent: false) == .init(poll: true, offerRestart: false))
        #expect(w.observe(ax: true, postEvent: false) == .init(poll: true, offerRestart: true))
        #expect(w.needsRestart)
        #expect(w.observe(ax: true, postEvent: false) == .init(poll: true, offerRestart: false), "offered once")
        #expect(w.observe(ax: true, postEvent: true) == .init(poll: false, offerRestart: false), "access arrived live")
        #expect(!w.needsRestart)
        #expect(w.observe(ax: false, postEvent: false).poll, "revoked again: poll")
    }

    @Test @MainActor func monitorReportsChangesAndPolls() async {
        let probe = FakeProbe(mic: .granted, ax: true, postEvent: true)
        let mon = PermissionMonitor(probe: probe, path: nil, interval: 0.02)
        var changes: [PermissionSnapshot] = []
        mon.onChange = { changes.append($0) }
        mon.start()
        #expect(!mon.isPolling && mon.writes == 0, "path nil: nothing written")
        probe.set(mic: .denied)
        mon.refresh()
        #expect(mon.isPolling && changes.count == 1 && changes[0].microphone == .denied)
        probe.set(mic: .granted)
        for _ in 0..<100 where mon.isPolling { try? await Task.sleep(nanoseconds: 10_000_000) }
        #expect(!mon.isPolling && changes.count == 2, "the poll timer notices the grant by itself")
        mon.stop()
    }
}

@Suite("paster", .serialized)
@MainActor
struct PasterTests {
    @Test func emptyClipboardIsRestoredEmpty() async throws {
        let pb = FakePasteboard()
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0)
        #expect(try await p.deliver("hi", restoreClipboard: true) == .pasted)
        await p.pendingRestore?.value
        #expect(pb.items.isEmpty && pb.restores == 1)
    }

    @Test func copiedLeavesNoPendingRestore() async throws {
        let pb = FakePasteboard(text: "mine")
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { false }, restoreDelay: 0)
        #expect(try await p.deliver("hi", restoreClipboard: true) == .copied)
        #expect(p.pendingRestore == nil && pb.string == "hi")
    }

    @Test func afterDecisionRunsEvenOnFailure() async {
        let pb = FakePasteboard()
        pb.refuseWrites = true
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true })
        var calls = 0
        p.afterDecision = { calls += 1 }
        await #expect(throws: DictateError.pasteFailed(detail: "the clipboard refused the text")) {
            try await p.deliver("x", restoreClipboard: false)
        }
        #expect(calls == 1)
    }

    @Test func aPasteAfterAnotherAppCopiedSnapshotsTheNewClipboard() async throws {
        let pb = FakePasteboard(text: "first")
        let gate = Gate()
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0,
                       sleep: { _ in await gate.wait() })
        _ = try await p.deliver("a", restoreClipboard: true)
        pb.otherAppCopies("second")
        _ = try await p.deliver("b", restoreClipboard: true)
        await gate.open()
        await p.pendingRestore?.value
        #expect(pb.string == "second", "the newer owner copy is what comes back")
    }
}

actor Gate {
    private var opened = false
    private var waiters: [CheckedContinuation<Void, Never>] = []
    func wait() async {
        if opened { return }
        await withCheckedContinuation { waiters.append($0) }
    }
    func open() {
        opened = true
        waiters.forEach { $0.resume() }
        waiters = []
    }
}

@Suite("watcher, logger, session reload", .serialized)
@MainActor
struct WatcherTests {
    @Test func watcherSeesCreateReplaceAndRemove() throws {
        let dir = tempDir()
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/sub/shortcuts.json"
        var seen: [String] = []
        let w = FileChangeWatcher(paths: [path], interval: 60) { seen.append($0) }
        w.checkNow()
        #expect(seen.isEmpty)
        try AtomicFile.write(Data("{}".utf8), to: path)
        w.checkNow()
        #expect(seen == [path])
        w.checkNow()
        #expect(seen.count == 1, "unchanged: no call")
        try AtomicFile.write(Data("{}".utf8), to: path)         // same bytes, new inode
        w.checkNow()
        #expect(seen.count == 2)
        try FileManager.default.removeItem(atPath: path)
        w.checkNow()
        #expect(seen.count == 3)
    }

    @Test func loggerScrubsTheCurrentPassword() {
        let box = Lines()
        let log = DeviceLogger(path: nil, sink: { box.add($0) })
        log.secret = "hunter2"
        log("a hunter2 b\nc")
        log.secret = "new"
        log("hunter2 new")
        #expect(box.items == ["a *** b c", "hunter2 ***"])
    }

    @Test func sessionReloadKeepsSettingsOnABadConfig() throws {
        let dir = tempDir()
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let paths = DeviceSession.Paths(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil)
        var cfg = DictateConfig()
        cfg.password = "old"
        let s = DeviceSession(config: cfg, paths: paths, logger: DeviceLogger(path: nil), capture: FakeCapture(),
                              devices: FakeDevices.standard, probe: FakeProbe(), pasteboard: FakePasteboard(),
                              poster: FakeKeyPoster(), hotKeyBackend: FakeHotKeyBackend(), keyRepeatDelay: 0.5)
        #expect(s.take.repeatWindow == 1.0)
        var results: [Bool] = []
        s.onConfigReload = { r in if case .success = r { results.append(true) } else { results.append(false) } }
        FileManager.default.createFile(atPath: paths.config, contents: Data("PASSWORD=leaky\n".utf8),
                                       attributes: [.posixPermissions: 0o644])
        s.reload(paths.config)
        #expect(results == [false] && s.take.config.password == "old", "a world-readable file is refused")
        chmod(paths.config, 0o600)
        s.reload(paths.config)
        #expect(results == [false, true] && s.take.config.password == "leaky" && s.logger.secret == "leaky")
        try FileManager.default.removeItem(atPath: paths.config)
        s.reload(paths.config)
        #expect(s.take.config.password == "leaky", "a deleted file keeps the loaded settings")
    }

    @Test func sessionStartStop() {
        let dir = tempDir()
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let b = FakeHotKeyBackend()
        let s = DeviceSession(config: DictateConfig(),
                              paths: .init(config: dir + "/c", shortcuts: dir + "/s", permissions: dir + "/p.json"),
                              logger: DeviceLogger(path: nil), capture: FakeCapture(), devices: FakeDevices.standard,
                              probe: FakeProbe(), pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: b)
        s.start()
        s.start()
        #expect(b.installs == 1 && b.registered.count == 4 && FileManager.default.fileExists(atPath: dir + "/p.json"))
        b.press(1)
        #expect(s.take.phase == .listening)
        s.stop()
        #expect(b.registered.isEmpty && s.take.phase == .idle)
    }
}

final class Lines: @unchecked Sendable {
    private let lock = NSLock()
    private var _items: [String] = []
    var items: [String] { lock.withLock { _items } }
    func add(_ s: String) { lock.withLock { _items.append(s) } }
}
