// QA (qa-engineer, #59): HotKeyCenter + DeviceSession with a FAKE listen-only tap and FAKE Carbon backend —
// boundaries (0.25 s / 0.5 s), a translate single key next to the dictate chord (chord regression), switching keys,
// Restore Defaults mid-hold, a busy take, and the real tap class refusing to create a tap without Input Monitoring
// (the guard runs before CGEvent.tapCreate, so this never prompts). No real tap, no TCC.
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

@MainActor @Suite(.serialized) struct QASingleKeyDevicesTests {
    @MainActor struct Rig {
        let dir: String
        let session: DeviceSession
        let tap: FakeSingleKeyBackend
        let carbon: FakeHotKeyBackend
        let probe: FakeProbe
        let timers: FakeTimers                                // #59 fix round: the 0.25 s Hold start, fired by hand
        var take: TakeCoordinator { session.take }
        var hk: HotKeyCenter { session.hotkeys }
    }

    func rig(dictate: String = "RightMeta", translate: String = Chord.defaultTranslate, mode: ShortcutMode = .toggle,
             allowed: Bool = true) throws -> Rig {
        let dir = NSTemporaryDirectory() + "dictate-qa59d-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        try ShortcutsState().with(.dictate, chord: dictate).with(.translate, chord: translate).with(mode: mode)
            .save(path: dir + "/shortcuts.json")
        let tap = FakeSingleKeyBackend(allowed: allowed)
        let carbon = FakeHotKeyBackend()
        let probe = FakeProbe(inputMonitoring: allowed)
        tap.allowed = { [probe] in probe.inputMonitoring() }
        let timers = FakeTimers()
        let s = DeviceSession(config: DictateConfig(),
                              paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                              logger: DeviceLogger(path: nil), capture: FakeCapture(), devices: FakeDevices.standard,
                              probe: probe, pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: carbon,
                              singleKeyBackend: tap, singleKeyTimer: timers.after,
                              interruptions: SystemInterruptions(workspace: NotificationCenter(), distributed: NotificationCenter()),
                              keyRepeatDelay: 0.5)
        s.start()
        return Rig(dir: dir, session: s, tap: tap, carbon: carbon, probe: probe, timers: timers)
    }

    func done(_ r: Rig) {
        r.session.stop()
        try? FileManager.default.removeItem(atPath: r.dir)
    }

    // MARK: boundaries

    @Test func aTapJustUnderHalfASecondCountsAndHalfASecondDoesNot() throws {
        let r = try rig()
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1); r.tap.up(.rightMeta, at: 1.5)
        #expect(r.take.phase == .idle, "0.5 s is not a tap")
        r.tap.down(.rightMeta, at: 3); r.tap.up(.rightMeta, at: 3.49)
        #expect(r.take.phase == .listening, "0.49 s is a tap")
        _ = r.take.cancel()
    }

    @Test func aHoldOfExactlyAQuarterSecondIsKept() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()                                    // owner, 30 Oct: the take starts at 0.25 s held alone
        r.tap.up(.rightMeta, at: 1.25)
        #expect(r.take.history.first == "listening" && !r.take.history.contains("cancelled"),
                "0.25 s is long enough: \(r.take.history)")
        #expect(r.take.phase != .listening)
    }

    // MARK: chords keep working (regression)

    @Test func translateSingleKeyNextToTheDictateChord() throws {
        let r = try rig(dictate: Chord.defaultDictate, translate: "RightAlt")
        defer { done(r) }
        #expect(r.tap.isRunning, "the tap is needed for the translate key")
        #expect(r.carbon.registered[HotKeyCenter.dictateID] != nil, "⌃⌥D is still a Carbon hot key")
        #expect(r.carbon.registered[HotKeyCenter.translateID] == nil, "no Carbon key for a single key")
        // Right ⌥ tapped: a translate take.
        r.tap.down(.rightAlt, at: 1); r.tap.up(.rightAlt, at: 1.1)
        #expect(r.take.phase == .listening && r.take.mode == .translate)
        _ = r.take.cancel()
        // The chord still starts and stops dictation exactly as before.
        r.carbon.press(HotKeyCenter.dictateID); r.carbon.release(HotKeyCenter.dictateID)
        #expect(r.take.phase == .listening && r.take.mode == .dictate)
        _ = r.take.cancel()
        // Right ⌘ (not configured) does nothing.
        r.tap.down(.rightMeta, at: 5); r.tap.up(.rightMeta, at: 5.1)
        #expect(r.take.phase == .idle)
    }

    @Test func translateChordStillWorksNextToADictateSingleKey() throws {
        let r = try rig()
        defer { done(r) }
        #expect(r.carbon.registered[HotKeyCenter.dictateID] == nil, "Right ⌘ is not a Carbon key")
        r.carbon.press(HotKeyCenter.translateID); r.carbon.release(HotKeyCenter.translateID)
        #expect(r.take.phase == .listening && r.take.mode == .translate)
        _ = r.take.cancel()
    }

    @Test func chordsOnlyInHoldModeAreUnchanged() throws {
        let r = try rig(dictate: Chord.defaultDictate, mode: .hold)
        defer { done(r) }
        #expect(r.tap.starts == 0)
        r.carbon.press(HotKeyCenter.dictateID)
        #expect(r.take.phase == .listening)
        #expect(r.hk.pillDelay == 0, "chord takes show their pill at once")
        r.carbon.release(HotKeyCenter.dictateID)
        #expect(r.take.phase != .listening)
    }

    @Test func statusJSONMarksTheSingleKey() throws {
        let r = try rig()
        defer { done(r) }
        let d = r.hk.statuses.first { $0.name == "dictate" }!
        #expect(d.single && d.registered && d.chord == "RightMeta" && d.display == "Right ⌘")
        #expect(d.json["single_key"] as? Bool == true)
        let t = r.hk.statuses.first { $0.name == "translate" }!
        #expect(!t.single && t.json["single_key"] == nil)
    }

    // MARK: switching / removing

    @Test func switchingKeysKeepsOneTapAndListensForTheNewKeyOnly() throws {
        let r = try rig()
        defer { done(r) }
        #expect(r.tap.starts == 1)
        r.hk.apply(r.hk.shortcuts.with(.dictate, chord: "Fn"))
        #expect(r.tap.isRunning && r.tap.stops == 0 && r.tap.starts == 1, "no stop/start churn")
        r.tap.down(.rightMeta, at: 1); r.tap.up(.rightMeta, at: 1.1)
        #expect(r.take.phase == .idle, "the old key no longer counts")
        r.tap.down(.fn, at: 2); r.tap.up(.fn, at: 2.1)
        #expect(r.take.phase == .listening)
        _ = r.take.cancel()
    }

    @Test func restoreDefaultsMidHoldRemovesTheTapAndForgetsTheHold() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()
        #expect(r.hk.singleHoldTake == .dictate)
        r.hk.apply(ShortcutsState())
        #expect(!r.tap.isRunning && r.tap.stops == 1 && r.hk.detectors.isEmpty)
        #expect(r.hk.singleHoldTake == nil && r.hk.pillDelay == 0)
        #expect(r.carbon.registered[HotKeyCenter.dictateID] != nil, "⌃⌥D is back")
        _ = r.take.cancel()
    }

    @Test func unregisterAllRemovesTheTap() throws {
        let r = try rig()
        defer { done(r) }
        r.hk.unregisterAll()
        #expect(!r.tap.isRunning && r.hk.detectors.isEmpty)
    }

    // MARK: Hold to talk details

    @Test func aHoldWhileTheLastTakeIsStillBusyStartsNothing() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.carbon.press(HotKeyCenter.translateID)              // a chord take is listening
        #expect(r.take.phase == .listening && r.take.mode == .translate)
        r.tap.down(.rightMeta, at: 1)
        #expect(r.hk.singleHoldTake == nil, "the single key does not own that take")
        r.tap.up(.rightMeta, at: 2)
        #expect(r.take.phase == .listening && r.take.mode == .translate, "and its release does not stop it")
        _ = r.take.cancel()
    }

    @Test func aRepeatingKeyAfterTheDropCancelsOnlyOnce() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()                                    // the take started (0.25 s held alone) …
        r.tap.send(.keyDown(keyCode: 8, isRepeat: false), at: 1.3)          // … then ⌘C and its auto-repeats
        for i in 0..<4 { r.tap.send(.keyDown(keyCode: 8, isRepeat: true), at: 1.4 + Double(i) * 0.03) }
        r.tap.up(.rightMeta, at: 1.7)
        #expect(r.take.history == ["listening", "cancelled"], "\(r.take.history)")
        #expect(r.take.phase == .idle)
    }

    @Test func modeChangeAppliesToTheNextPress() throws {
        let r = try rig()
        defer { done(r) }
        r.hk.apply(r.hk.shortcuts.with(mode: .hold))
        #expect(r.tap.starts == 1 && r.tap.isRunning, "a mode change does not reinstall the tap")
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()
        #expect(r.take.phase == .listening, "Hold: held alone 0.25 s starts")
        _ = r.take.cancel()
    }

    // MARK: Input Monitoring

    @Test func blockedKeyIsNotARefusedShortcutAndNeverPrompts() throws {
        let r = try rig(allowed: false)
        defer { done(r) }
        #expect(r.hk.singleKeyBlocked && !r.tap.isRunning)
        let d = r.hk.statuses.first { $0.name == "dictate" }!
        #expect(!d.registered && d.message == HotKeyCenter.blockedMessage && d.single)
        // Events while blocked never arrive (no tap); nothing starts.
        r.tap.down(.rightMeta, at: 1); r.tap.up(.rightMeta, at: 1.1)
        #expect(r.take.phase == .idle)
        #expect(r.session.permissions.isPolling, "waiting for the permission")
        r.probe.set(inputMonitoring: true)
        r.session.permissions.refresh()
        #expect(r.tap.isRunning && !r.hk.singleKeyBlocked)
        #expect(r.hk.statuses.first { $0.name == "dictate" }!.registered)
        r.tap.down(.rightMeta, at: 2); r.tap.up(.rightMeta, at: 2.1)
        #expect(r.take.phase == .listening)
        _ = r.take.cancel()
    }

    @Test func theRealTapRefusesToStartWithoutPermission() {
        // allowed=false: returns before CGEvent.tapCreate, so no tap is created and macOS is never asked.
        let t = EventTapSingleKeys(allowed: { false })
        #expect(!t.start() && !t.isRunning)
        t.stop()                                              // safe with nothing installed
        #expect(!t.isRunning)
    }

    @Test func accessAskedOnceAcrossLaunches() {
        let name = "dictate-qa59-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        defer { defaults.removePersistentDomain(forName: name) }
        var requests = 0, panes = 0
        var allowed = false
        let sys = InputMonitoringAccess.System(preflight: { allowed }, request: { requests += 1; return false },
                                               openPane: { panes += 1 })
        #expect(InputMonitoringAccess(system: sys, defaults: defaults).request(automatic: true) == .prompted)
        // A relaunch (new instance, same defaults): choosing a key again never prompts, the button opens Settings.
        let again = InputMonitoringAccess(system: sys, defaults: defaults)
        #expect(again.request(automatic: true) == nil && requests == 1 && panes == 0)
        #expect(again.request() == .openedSettings && panes == 1)
        allowed = true
        #expect(again.request() == .alreadyAllowed && panes == 1)
    }
}
