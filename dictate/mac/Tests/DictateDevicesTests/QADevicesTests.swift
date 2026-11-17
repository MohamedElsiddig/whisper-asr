// QA (G1-S2 independent verification): gaps in hot-key re-registration, paster restore rules, permissions.json
// semantics, session reload and log hygiene. Fakes only: no microphone, hot key, pasteboard or TCC prompt.
import CoreAudio
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

/// A hot-key backend that records every register/unregister call in order (the shared fake only keeps state).
@MainActor final class CallLogBackend: HotKeyBackend {
    var onEvent: (@MainActor (UInt32, Bool) -> Void)? = nil
    var calls: [String] = []
    var live: Set<UInt32> = []
    func install() -> Int32 { 0 }
    func register(id: UInt32, keyCode: UInt32, modifiers: UInt32) -> Int32 {
        calls.append("reg \(id)"); live.insert(id); return 0
    }
    func unregister(id: UInt32) {
        if live.remove(id) != nil { calls.append("unreg \(id)") }
    }
}

final class FakeTime: TakeClock, @unchecked Sendable {
    private let lock = NSLock()
    private var t = 500.0
    func now() -> Double { lock.withLock { t } }
    func advance(_ s: Double) { lock.withLock { t += s } }
}

@MainActor func qaTake(clock: any TakeClock = SystemClock(), window: Double = 1.0) -> (TakeCoordinator, FakeCapture) {
    let cap = FakeCapture()
    let rec = AudioRecorder(capture: cap, devices: FakeDevices.standard, permissions: FakeProbe())
    let take = TakeCoordinator(config: DictateConfig(), recorder: rec,
                               paster: Paster(pasteboard: FakePasteboard(), poster: FakeKeyPoster(), canPost: { true }),
                               clock: clock, configPath: "/nonexistent/dictate.conf", repeatWindow: window)
    return (take, cap)
}

@Suite("QA hot keys", .serialized)
@MainActor
struct QAHotKeyTests {
    @Test func onlyTheChangedChordIsReRegistered() {
        let b = CallLogBackend()
        let c = HotKeyCenter(backend: b)
        c.apply(ShortcutsState())
        b.calls = []
        var s = ShortcutsState()
        s.chords = ["dictate": "Ctrl+Alt+D", "translate": "Ctrl+Alt+Y"]     // translate changed, dictate not
        c.apply(s)
        #expect(!b.calls.contains("unreg 1") && !b.calls.contains("reg 1"),
                "dictate is unchanged: a held ⌃⌥D must keep its release (calls: \(b.calls))")
        #expect(b.calls.contains("reg 2"))
    }

    @Test func modeOnlyChangeTouchesNoRegistration() {
        let b = CallLogBackend()
        let c = HotKeyCenter(backend: b)
        let (take, _) = qaTake()
        c.attach(take)
        c.apply(ShortcutsState())
        b.calls = []
        var s = ShortcutsState()
        s.mode = .hold
        c.apply(s)
        #expect(b.calls.isEmpty && take.shortcutMode == .hold && c.statusJSON["mode"] as? String == "hold")
    }

    @Test func keyRepeatWithinTheWindowIsIgnoredAndAPauseCountsAgain() {
        let clock = FakeTime()
        let (take, _) = qaTake(clock: clock, window: 1.0)
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        c.attach(take)
        c.apply(ShortcutsState())
        b.press(1)
        #expect(take.phase == .listening)
        clock.advance(0.5); b.press(1)                         // auto-repeat, no release yet
        clock.advance(0.5); b.press(1)
        #expect(take.phase == .listening, "repeats do not stop a toggle take")
        clock.advance(1.5); b.press(1)                         // lost release: a press after a pause counts
        #expect(take.phase != .listening)
        withExtendedLifetime(c) {}
    }

    @Test func holdModeReleaseStopsAndOtherKeyReleaseDoesNot() {
        let clock = FakeTime()
        let (take, _) = qaTake(clock: clock)
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        c.attach(take)
        var s = ShortcutsState(); s.mode = .hold
        c.apply(s)
        b.press(1)
        #expect(take.phase == .listening && take.holdOwner == .key(.dictate))
        b.release(2)
        #expect(take.phase == .listening, "a translate release does not end a dictate hold")
        clock.advance(1)
        b.release(1)
        #expect(take.phase == .transcribing && take.stopReason == .holdRelease)
        withExtendedLifetime(c) {}
    }

    @Test func escReleaseAndEscAfterStopDoNothing() {
        let (take, _) = qaTake()
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        c.attach(take)
        c.apply(ShortcutsState())
        b.press(1)
        c.handle(id: HotKeyCenter.escapeID, pressed: false)
        #expect(take.phase == .listening, "esc release does not cancel")
        b.press(1)                                             // inside the repeat window: ignored
        b.release(1)
        #expect(c.escapeRegistered)
        withExtendedLifetime(c) {}
    }

    @Test func refusedEscIsNotClaimed() {
        let (take, _) = qaTake()
        let b = FakeHotKeyBackend()
        b.refuse[0x35] = -9878
        let c = HotKeyCenter(backend: b)
        c.attach(take)
        c.apply(ShortcutsState())
        b.press(1)
        #expect(take.phase == .listening && !c.escapeRegistered)
        withExtendedLifetime(c) {}
    }
}

@Suite("QA paster", .serialized)
@MainActor
struct QAPasterTests {
    @Test func twoPastesInARowRestoreTheOriginal() async throws {
        let pb = FakePasteboard(text: "owner")
        let gate = Gate()
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0,
                       sleep: { _ in await gate.wait() })
        #expect(try await p.deliver("one", restoreClipboard: true) == .pasted)
        #expect(try await p.deliver("two", restoreClipboard: true) == .pasted)
        await gate.open()
        await p.pendingRestore?.value
        #expect(pb.string == "owner" && pb.restores == 1)
    }

    @Test func aClipboardChangedAfterOurWriteIsNotRestored() async throws {
        let pb = FakePasteboard(text: "owner")
        let gate = Gate()
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0,
                       sleep: { _ in await gate.wait() })
        _ = try await p.deliver("one", restoreClipboard: true)
        pb.otherAppCopies("newer")
        await gate.open()
        await p.pendingRestore?.value
        #expect(pb.string == "newer" && pb.restores == 0)
    }

    @Test func restoreOffNeitherRestoresNorMarksTransient() async throws {
        let pb = FakePasteboard(text: "owner")
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0)
        #expect(try await p.deliver("one", restoreClipboard: false) == .pasted)
        #expect(p.pendingRestore == nil && pb.string == "one" && !pb.lastTransient)
    }

    @Test func noAccessGivesCopiedAndNoKeystroke() async throws {
        let pb = FakePasteboard(text: "owner")
        let poster = FakeKeyPoster()
        let probe = FakeProbe(ax: true, postEvent: false)            // AX trusted, post-event not yet
        let p = Paster(pasteboard: pb, poster: poster, canPost: { PermissionSnapshot(probe).canPaste }, restoreDelay: 0)
        #expect(try await p.deliver("one", restoreClipboard: true) == .copied)
        #expect(poster.posts == 0 && pb.string == "one")
    }

    /// README: the TransientType marker is for the ⌘V carrier. With no access the text is meant to STAY on the
    /// clipboard for the user's own ⌘V; marking it transient makes clipboard managers skip it.
    @Test func copiedTextIsNotMarkedTransient() async throws {
        let pb = FakePasteboard(text: "owner")
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { false }, restoreDelay: 0)
        _ = try await p.deliver("one", restoreClipboard: true)
        #expect(!pb.lastTransient, "done-copied text is marked org.nspasteboard.TransientType")
    }

    /// A refused write while a restore is pending: the owner's original is dropped (clipboard ends empty).
    @Test func refusedWriteDuringPendingRestoreKeepsTheOriginal() async throws {
        let pb = FakePasteboard(text: "owner")
        let gate = Gate()
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0,
                       sleep: { _ in await gate.wait() })
        _ = try await p.deliver("one", restoreClipboard: true)
        pb.refuseWrites = true
        await #expect(throws: DictateError.self) { try await p.deliver("two", restoreClipboard: true) }
        await gate.open()
        await p.pendingRestore?.value
        #expect(pb.string == "owner", "the owner's clipboard is lost after a refused write (now: \(pb.string ?? "empty"))")
    }
}

@Suite("QA permissions", .serialized)
@MainActor
struct QAPermissionTests {
    func read(_ path: String) throws -> [String: Any] {
        try #require(try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path))) as? [String: Any])
    }

    @Test func axWithoutPostEventIsDeniedInTheFile() throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/permissions.json"
        let probe = FakeProbe(mic: .granted, ax: true, postEvent: false)
        let mon = PermissionMonitor(probe: probe, path: path, interval: 60)
        mon.start()
        let j = try read(path)
        #expect(j["accessibility"] as? String == "denied" && j["post_event"] as? String == "denied")
        #expect(j["restart_needed"] as? Bool == false, "trusted at launch: a restart would not help")
        #expect(j["pid"] as? Int == Int(ProcessInfo.processInfo.processIdentifier))
        #expect(Set(j.keys) == ["accessibility", "at", "calendars", "input_monitoring", "microphone", "pid", "post_event", "restart_needed", "system_audio"])
        let mode = try FileManager.default.attributesOfItem(atPath: path)[.posixPermissions] as? NSNumber
        #expect(mode?.intValue == 0o600)
        mon.stop()
    }

    @Test func grantWhileRunningWritesRestartNeededThenGranted() throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/permissions.json"
        let probe = FakeProbe(mic: .granted, ax: false, postEvent: false)
        let mon = PermissionMonitor(probe: probe, path: path, interval: 60)
        var offers = 0
        mon.onRestartOffer = { offers += 1 }
        mon.start()
        #expect(try read(path)["accessibility"] as? String == "denied" && mon.isPolling)
        probe.set(ax: true)
        mon.refresh()
        var j = try read(path)
        #expect(j["accessibility"] as? String == "denied" && j["restart_needed"] as? Bool == true && offers == 1)
        probe.set(postEvent: true)
        mon.refresh()
        j = try read(path)
        #expect(j["accessibility"] as? String == "granted" && j["restart_needed"] as? Bool == false && !mon.isPolling)
        #expect(try FileManager.default.contentsOfDirectory(atPath: dir) == ["permissions.json"], "no temp leftovers")
        mon.stop()
    }

    @Test func aWorldReadablePreviousFileBecomes0600() throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/permissions.json"
        FileManager.default.createFile(atPath: path, contents: Data("{}".utf8), attributes: [.posixPermissions: 0o644])
        try PermissionsFile.write(PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true),
                                  restartNeeded: false, path: path)
        let mode = try FileManager.default.attributesOfItem(atPath: path)[.posixPermissions] as? NSNumber
        #expect(mode?.intValue == 0o600)
    }
}

@Suite("QA watcher + session", .serialized)
@MainActor
struct QASessionTests {
    func session(_ dir: String, password: String = "old-pw", probe: FakeProbe = FakeProbe(),
                 backend: FakeHotKeyBackend = FakeHotKeyBackend(), logPath: String? = nil,
                 transport: any HTTPTransport = URLSessionTransport.shared,
                 pasteboard: FakePasteboard = FakePasteboard()) -> DeviceSession {
        var cfg = DictateConfig()
        cfg.password = password
        let paths = DeviceSession.Paths(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json",
                                        permissions: dir + "/permissions.json")
        let logger = DeviceLogger(path: logPath)
        return DeviceSession(config: cfg, paths: paths, logger: logger, capture: FakeCapture(),
                             devices: FakeDevices.standard, probe: probe, pasteboard: pasteboard,
                             poster: FakeKeyPoster(), hotKeyBackend: backend, transport: transport,
                             keyRepeatDelay: 0.5, pollInterval: 60)
    }

    @Test func watcherSeesAnEditorStyleAtomicSaveWithSameSizeAndMtime() throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/dictate.conf"
        try Data("A=1\n".utf8).write(to: URL(fileURLWithPath: path))
        let mtime = try FileManager.default.attributesOfItem(atPath: path)[.modificationDate] as! Date
        var seen = 0
        let w = FileChangeWatcher(paths: [path], interval: 60) { _ in seen += 1 }
        // Same size, same mtime, different inode (temp + rename, then the mtime copied back).
        let tmp = dir + "/.dictate.conf.tmp"
        try Data("A=2\n".utf8).write(to: URL(fileURLWithPath: tmp))
        try FileManager.default.setAttributes([.modificationDate: mtime], ofItemAtPath: tmp)
        #expect(rename(tmp, path) == 0)
        w.checkNow()
        #expect(seen == 1)
    }

    @Test func aMalformedConfigIsRefusedAndKeepsTheLoadedSettings() throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let s = session(dir)
        var failures = 0
        s.onConfigReload = { if case .failure = $0 { failures += 1 } }
        FileManager.default.createFile(atPath: s.paths.config,
                                       contents: Data("PASSWORD=new-pw\nMAX_SECONDS=abc\n".utf8),
                                       attributes: [.posixPermissions: 0o600])
        s.reload(s.paths.config)
        #expect(failures == 1 && s.take.config.password == "old-pw" && s.logger.secret == "old-pw")
    }

    @Test func aShortcutsChangeThroughTheWatcherReRegisters() throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let b = FakeHotKeyBackend()
        let s = session(dir, backend: b)
        s.start()
        defer { s.stop() }
        #expect(b.registered[1]?.keyCode == 0x02)
        let json = #"{"mode":"hold","requested":"hold","chords":{"dictate":"Ctrl+Alt+K","translate":"Ctrl+Alt+T"},"hold_available":true,"written_at":1}"#
        try AtomicFile.write(Data(json.utf8), to: s.paths.shortcuts)
        s.watcher.checkNow()
        #expect(b.registered[1]?.keyCode == 0x28 && s.take.shortcutMode == .hold)
    }

    /// End to end through the session against the in-process fake app, with the log going to a real file.
    @Test func theLogFileHoldsNeitherPasswordNorTranscript() async throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let app = FakeApp()
        app.update { $0.password = "s3cret-new"; $0.transcript = "zebra quartz marmalade" }
        let url = try await app.start()
        defer { app.stop() }
        let logPath = dir + "/dictate.log"
        let pb = FakePasteboard()
        let cap = FakeCapture()
        var cfg = DictateConfig()
        cfg.password = "s3cret-old"
        cfg.appURL = url
        let paths = DeviceSession.Paths(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json",
                                        permissions: dir + "/permissions.json")
        let s = DeviceSession(config: cfg, paths: paths, logger: DeviceLogger(path: logPath), capture: cap,
                              devices: FakeDevices.standard, probe: FakeProbe(), pasteboard: pb,
                              poster: FakeKeyPoster(), hotKeyBackend: FakeHotKeyBackend(),
                              transport: URLSessionTransport(), keyRepeatDelay: 0.5, pollInterval: 60, restoreDelay: 0)
        s.start()
        defer { s.stop() }
        // Take 1 with the old password: wrong-password, audio kept.
        s.hotkeys.handle(id: 1, pressed: true)
        await cap.feed(speech(16_000))
        s.take.pressed(.menu(.dictate))
        await s.take.waitForWork()
        #expect(s.take.phase.name == "wrong-password")
        // Settings fixes the password; Retry re-sends with the new one.
        try "APP_URL=\(url)\nPASSWORD=s3cret-new\n".write(toFile: paths.config, atomically: false, encoding: .utf8)
        chmod(paths.config, 0o600)
        s.reload(paths.config)
        #expect(s.take.retry())
        await s.take.waitForWork()
        #expect(s.take.phase == .pasted, "phase \(s.take.phase.name)")
        #expect(app.requests(path: "/v1/audio/transcriptions").last?.header("authorization") == "Bearer s3cret-new")
        await s.paster.pendingRestore?.value
        let log = try String(contentsOfFile: logPath, encoding: .utf8)
        #expect(!log.contains("s3cret-old") && !log.contains("s3cret-new"), "a password is in dictate.log")
        #expect(!log.contains("zebra") && !log.contains("marmalade"), "the transcript text is in dictate.log")
        let mode = try FileManager.default.attributesOfItem(atPath: logPath)[.posixPermissions] as? NSNumber
        #expect(mode?.intValue == 0o600)
    }
}

@Suite("QA recorder", .serialized)
@MainActor
struct QARecorderTests {
    @Test func aPickedDeviceThatFailsFallsBackAndReportsFallback() throws {
        let c = FakeCapture()
        c.failDeviceID = 11
        let r = AudioRecorder(capture: c, devices: FakeDevices.standard, permissions: FakeProbe())
        try r.start(deviceUID: "AppleUSBAudioEngine:Yeti:1")
        #expect(c.startedWith == [10])
        if case let .fallback(uid, to)? = r.lastChoice { #expect(uid == "AppleUSBAudioEngine:Yeti:1" && to?.id == 10) }
        else { Issue.record("lastChoice \(String(describing: r.lastChoice))") }
        r.cancel()
    }

    @Test func theDefaultFailingIsNotRetried() {
        let c = FakeCapture()
        c.failDeviceID = 10
        let r = AudioRecorder(capture: c, devices: FakeDevices.standard, permissions: FakeProbe())
        #expect(throws: DictateError.self) { try r.start(deviceUID: "") }
        #expect(throws: DictateError.self) { try r.start(deviceUID: "BuiltInMicrophoneDevice") }
        #expect(throws: DictateError.self) { try r.start(deviceUID: "gone") }
        #expect(!r.isRunning)
    }

    @Test func undeterminedMicCallsTheHookAndNeverStartsCapture() {
        let c = FakeCapture()
        let r = AudioRecorder(capture: c, devices: FakeDevices.standard, permissions: FakeProbe(mic: .notDetermined))
        var hooks = 0
        r.onMicrophoneUndetermined = { hooks += 1 }
        #expect(throws: DictateError.microphoneDenied) { try r.start(deviceUID: "") }
        #expect(hooks == 1 && c.startedWith.isEmpty)
    }
}
