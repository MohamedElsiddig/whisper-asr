// #59 single-key shortcuts, the device half: HotKeyCenter drives the take from a FAKE listen-only tap (no real
// CGEventTap, no Input Monitoring prompt), every lone-key rule end to end; the tap exists only while a single key is
// set; Input Monitoring is asked once and only through the injected system calls.
import AppKit
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

@MainActor @Suite(.serialized) struct SingleKeyHotKeyTests {
    func scratch() -> String {
        let d = NSTemporaryDirectory() + "dictate-59d-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
        return d
    }

    @MainActor struct Rig {
        let dir: String
        let session: DeviceSession
        let tap: FakeSingleKeyBackend
        let carbon: FakeHotKeyBackend
        let probe: FakeProbe
        let timers: FakeTimers
        let workspace: NotificationCenter
        let distributed: NotificationCenter
        var take: TakeCoordinator { session.take }
        var hk: HotKeyCenter { session.hotkeys }
    }

    func rig(dictate: String = "RightMeta", translate: String = Chord.defaultTranslate, mode: ShortcutMode = .toggle,
             allowed: Bool = true) throws -> Rig {
        let dir = scratch()
        try ShortcutsState().with(.dictate, chord: dictate).with(.translate, chord: translate).with(mode: mode)
            .save(path: dir + "/shortcuts.json")
        let tap = FakeSingleKeyBackend(allowed: allowed)
        let carbon = FakeHotKeyBackend()
        let probe = FakeProbe(inputMonitoring: allowed)
        tap.allowed = { [probe] in probe.inputMonitoring() }
        let timers = FakeTimers(), ws = NotificationCenter(), dn = NotificationCenter()
        let s = DeviceSession(config: DictateConfig(),
                              paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                              logger: DeviceLogger(path: nil), capture: FakeCapture(), devices: FakeDevices.standard,
                              probe: probe, pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: carbon,
                              singleKeyBackend: tap, singleKeyTimer: timers.after,
                              interruptions: SystemInterruptions(workspace: ws, distributed: dn), keyRepeatDelay: 0.5)
        s.hotkeys.currentFlags = { 0 }
        s.start()
        return Rig(dir: dir, session: s, tap: tap, carbon: carbon, probe: probe, timers: timers, workspace: ws, distributed: dn)
    }

    func done(_ r: Rig) {
        r.session.stop()
        try? FileManager.default.removeItem(atPath: r.dir)
    }

    // MARK: the tap's life

    @Test func chordsOnlyNeverInstallsTheTap() throws {
        let r = try rig(dictate: Chord.defaultDictate)
        defer { done(r) }
        #expect(r.tap.starts == 0 && !r.hk.singleKeyListening && !r.hk.singleKeyBlocked)
        #expect(r.carbon.registered[HotKeyCenter.dictateID] != nil, "⌃⌥D still a Carbon hot key")
    }

    @Test func aSingleKeyInstallsTheTapAndNoCarbonKeyForIt() throws {
        let r = try rig()
        defer { done(r) }
        #expect(r.hk.singleKeyListening && r.tap.starts == 1)
        #expect(r.carbon.registered[HotKeyCenter.dictateID] == nil, "Right ⌘ is not a Carbon hot key")
        #expect(r.carbon.registered[HotKeyCenter.translateID] != nil, "⌃⌥T unchanged")
        let d = try #require(r.hk.statuses.first { $0.name == "dictate" })
        #expect(d.single && d.registered && d.display == "Right ⌘" && d.json["single_key"] as? Bool == true)
    }

    @Test func restoreDefaultsRemovesTheTap() throws {
        let r = try rig()
        defer { done(r) }
        r.hk.apply(ShortcutsState())
        #expect(!r.hk.singleKeyListening && r.tap.stops == 1 && r.hk.detectors.isEmpty)
        #expect(r.carbon.registered[HotKeyCenter.dictateID] != nil, "⌃⌥D registered again")
    }

    @Test func chordToSingleKeyAndBack() throws {
        let r = try rig(dictate: Chord.defaultDictate)
        defer { done(r) }
        r.hk.apply(r.hk.shortcuts.with(.dictate, chord: "RightAlt"))
        #expect(r.carbon.registered[HotKeyCenter.dictateID] == nil && r.hk.singleKeyListening)
        r.hk.apply(r.hk.shortcuts.with(.dictate, chord: "Ctrl+Alt+D"))
        #expect(r.carbon.registered[HotKeyCenter.dictateID] != nil && !r.hk.singleKeyListening)
    }

    @Test func withoutInputMonitoringTheKeyIsBlockedThenWorksOnceAllowed() throws {
        let r = try rig(allowed: false)
        defer { done(r) }
        #expect(!r.hk.singleKeyListening && r.hk.singleKeyBlocked)
        let d = try #require(r.hk.statuses.first { $0.name == "dictate" })
        #expect(d.single && !d.registered && d.message == HotKeyCenter.blockedMessage)
        #expect(r.session.permissions.isPolling, "waits for Input Monitoring while a single key is set")
        var told = 0
        r.hk.onStatusChange = { _ in told += 1 }
        r.probe.set(inputMonitoring: true)
        r.session.permissions.refresh()                        // the monitor's poll tick
        #expect(r.hk.singleKeyListening && !r.hk.singleKeyBlocked && told == 1)
        #expect(r.hk.statuses.first { $0.name == "dictate" }?.registered == true)
    }

    @Test func translateGetsItsOwnKey() throws {
        let r = try rig(translate: "RightAlt")
        defer { done(r) }
        #expect(Set(r.hk.detectors.keys) == [.dictate, .translate] && r.tap.starts == 1, "one tap for both keys")
        r.tap.down(.rightAlt, at: 1)
        r.tap.up(.rightAlt, at: 1.1)
        #expect(r.take.phase == .listening && r.take.mode == .translate)
    }

    @Test func sameKeyOnBothRowsListensForDictateOnly() throws {
        let r = try rig(translate: "RightMeta")
        defer { done(r) }
        #expect(Set(r.hk.detectors.keys) == [.dictate])
        #expect(r.carbon.registered[HotKeyCenter.translateID] != nil, "translate falls back to ⌃⌥T")
    }

    // MARK: Press to start and stop

    @Test func aTapStartsAndTheNextTapStops() throws {
        let r = try rig()
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        #expect(r.take.phase == .idle, "the down alone does nothing in Press mode")
        r.tap.up(.rightMeta, at: 1.2)
        #expect(r.take.phase == .listening && r.take.mode == .dictate)
        r.tap.down(.rightMeta, at: 3)
        r.tap.up(.rightMeta, at: 3.1)
        #expect(r.take.phase != .listening, "the second tap stops")
    }

    @Test func aLongPressIsNotATap() throws {
        let r = try rig()
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.tap.up(.rightMeta, at: 1.6)
        #expect(r.take.phase == .idle && r.hk.singleKeyLog.last?.contains("not a tap") == true)
    }

    @Test func rightCommandPlusCNeverStartsATake() throws {
        let r = try rig()
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.tap.send(.keyDown(keyCode: 8, isRepeat: false), at: 1.05)
        r.tap.up(.rightMeta, at: 1.1)
        #expect(r.take.phase == .idle && r.take.history.isEmpty)
    }

    @Test func aComboDuringATakeDoesNotStopIt() throws {
        let r = try rig()
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1); r.tap.up(.rightMeta, at: 1.1)
        #expect(r.take.phase == .listening)
        r.tap.down(.rightMeta, at: 2)
        r.tap.send(.mouseDown, at: 2.05)
        r.tap.up(.rightMeta, at: 2.1)
        #expect(r.take.phase == .listening, "⌘-click is not the stop tap")
    }

    @Test func otherKeysAloneNeverStartATake() throws {
        let r = try rig()
        defer { done(r) }
        r.tap.send(.flagsChanged(keyCode: 0x37, flags: ModifierBits.command | ModifierBits.leftCommand), at: 1)
        r.tap.send(.flagsChanged(keyCode: 0x37, flags: 0), at: 1.1)          // left ⌘ tapped
        r.tap.down(.rightAlt, at: 2); r.tap.up(.rightAlt, at: 2.1)              // Right ⌥ is not the key
        #expect(r.take.phase == .idle)
    }

    @Test func eventsAfterTheTapIsRemovedAreIgnored() throws {
        let r = try rig()
        defer { done(r) }
        r.hk.apply(ShortcutsState())
        r.tap.down(.rightMeta, at: 1); r.tap.up(.rightMeta, at: 1.1)
        #expect(r.take.phase == .idle)
    }

    // MARK: Hold to talk — owner, 30 Oct: the take starts after 0.25 s held alone (no mic before that)

    @Test func theDefaultIsTheDelayedStart() {
        #expect(HotKeyCenter.defaultHoldStart == .afterHoldMinimum)
    }

    @Test func holdAloneStartsAfterAQuarterSecondAndReleaseStops() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        #expect(r.take.phase == .idle && r.take.history.isEmpty, "no microphone yet")
        #expect(r.timers.count == 1 && r.timers.lastSeconds == LoneKeyDetector.holdMinimum && r.hk.pendingHold == .dictate)
        r.timers.fireAll()
        #expect(r.take.phase == .listening && r.hk.singleHoldTake == .dictate)
        #expect(r.hk.pillDelay == 0, "the take starts at 0.25 s, so its pill shows at once")
        r.tap.up(.rightMeta, at: 2.5)
        #expect(r.take.phase != .listening && r.take.phase != .idle, "released: transcribing (\(r.take.phase.name))")
        #expect(r.hk.singleHoldTake == nil)
    }

    @Test func aComboInsideTheQuarterSecondNeverOpensTheMic() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.tap.send(.keyDown(keyCode: 8, isRepeat: false), at: 1.05)      // Right ⌘ + C
        #expect(r.timers.count == 0 && r.hk.pendingHold == nil, "the start was cancelled")
        r.timers.fireAll()
        r.tap.up(.rightMeta, at: 1.1)
        #expect(r.take.phase == .idle && r.take.history.isEmpty, "no take at all: \(r.take.history)")
        #expect(r.hk.singleKeyLog.contains { $0.contains("nothing started") })
    }

    @Test func aClickInsideTheQuarterSecondNeverOpensTheMic() throws {
        let r = try rig(dictate: "Fn", mode: .hold)
        defer { done(r) }
        r.tap.down(.fn, at: 1)
        r.tap.send(.mouseDown, at: 1.1)
        r.timers.fireAll()
        #expect(r.take.history.isEmpty)
    }

    @Test func aReleaseInsideTheQuarterSecondStartsNothing() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.tap.up(.rightMeta, at: 1.2)
        r.timers.fireAll()
        #expect(r.take.history.isEmpty && r.hk.singleKeyLog.last?.contains("too short") == true)
    }

    @Test func aTimerThatFiresAfterTheKeyWentStaleStartsNothing() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.hk.apply(r.hk.shortcuts.with(mode: .toggle))                     // mode changed meanwhile
        r.timers.fireAll()
        #expect(r.take.history.isEmpty)
    }

    @Test func aComboAfterTheStartDropsTheTake() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()
        r.tap.send(.keyDown(keyCode: 8, isRepeat: false), at: 1.4)
        #expect(r.take.phase == .idle && r.take.history == ["listening", "cancelled"])
        r.tap.up(.rightMeta, at: 1.5)
        #expect(r.take.phase == .idle)
        r.tap.down(.rightMeta, at: 5)
        r.timers.fireAll()
        #expect(r.take.phase == .listening, "the next clean hold works again")
    }

    @Test func holdDownWhileAnotherModifierIsHeldNeverStarts() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1, extra: ModifierBits.shift)
        r.timers.fireAll()
        #expect(r.take.phase == .idle && r.timers.count == 0)
    }

    @Test func chordHoldsAreStillInstant() throws {
        let r = try rig(dictate: Chord.defaultDictate, mode: .hold)
        defer { done(r) }
        r.carbon.press(HotKeyCenter.dictateID)
        #expect(r.take.phase == .listening && r.timers.count == 0)
        _ = r.take.cancel()
    }

    // The other policy stays covered: switching is the one line `defaultHoldStart`.

    @Test func atKeyDownPolicyStartsAtOnceWithADelayedPill() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.hk.holdStart = .atKeyDown
        r.tap.down(.rightMeta, at: 1)
        #expect(r.take.phase == .listening && r.hk.pillDelay == LoneKeyDetector.holdMinimum && r.timers.count == 0)
        r.tap.up(.rightMeta, at: 1.2)
        #expect(r.take.phase == .idle && r.take.history == ["listening", "cancelled"], "too short: dropped")
        r.tap.down(.rightMeta, at: 2)
        r.tap.send(.keyDown(keyCode: 8, isRepeat: false), at: 2.1)
        #expect(r.take.phase == .idle, "a combo drops it")
    }

    @Test func escStillCancelsASingleKeyTake() throws {
        let r = try rig()
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1); r.tap.up(.rightMeta, at: 1.1)
        #expect(r.hk.escapeRegistered)
        r.carbon.press(HotKeyCenter.escapeID)
        #expect(r.take.phase == .idle)
    }

    // MARK: fix round W2 — a lost key-up

    @Test func aTapResetMidHoldDropsTheTakeAndSeedsTheKey() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()
        r.hk.currentFlags = { FakeSingleKeyBackend.flags(.rightMeta) }   // still physically held
        r.tap.send(.reset, at: 1.5)
        #expect(r.take.phase == .idle && r.hk.singleHoldTake == nil, "never an endless take")
        #expect(r.hk.detectors[.dictate]?.down == true && r.hk.detectors[.dictate]?.clean == false, "seeded from the flags")
        r.tap.up(.rightMeta, at: 2)
        #expect(r.take.phase == .idle, "its release is not a stop or a tap")
        r.tap.down(.rightMeta, at: 3)
        r.timers.fireAll()
        #expect(r.take.phase == .listening, "the next hold works")
    }

    @Test func aResetCancelsAPendingStart() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.tap.send(.reset, at: 1.1)
        r.timers.fireAll()
        #expect(r.take.history.isEmpty && r.hk.pendingHold == nil)
    }

    @Test(arguments: ["sleep", "session", "lock"]) func sleepSessionSwitchAndLockDropAHoldTake(_ what: String) throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()
        #expect(r.take.phase == .listening)
        switch what {
        case "sleep": r.workspace.post(name: NSWorkspace.willSleepNotification, object: nil)
        case "session": r.workspace.post(name: NSWorkspace.sessionDidResignActiveNotification, object: nil)
        default: r.distributed.post(name: SystemInterruptions.screenLocked, object: nil)
        }
        #expect(r.take.phase == .idle && r.hk.singleHoldTake == nil, "\(what)")
        #expect(r.hk.singleKeyLog.contains { $0.hasPrefix("reset (") })
    }

    @Test func aLockDoesNotTouchAPressModeTake() throws {
        let r = try rig()
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1); r.tap.up(.rightMeta, at: 1.1)
        r.distributed.post(name: SystemInterruptions.screenLocked, object: nil)
        #expect(r.take.phase == .listening, "a tapped take has no key-up to lose")
        _ = r.take.cancel()
    }

    @Test func interruptionsStopWithTheSession() throws {
        let r = try rig(mode: .hold)
        #expect(r.session.interruptions.isRunning)
        done(r)
        #expect(!r.session.interruptions.isRunning)
    }

    @Test func aHoldTakeThatAutoStoppedIsNoLongerTheKeys() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()
        #expect(r.take.interrupt("test: device gone"))
        #expect(r.hk.singleHoldTake == nil, "cleared when the take left listening")
    }

    @Test func changingTheKeyMidHoldForgetsTheHold() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()
        #expect(r.hk.singleHoldTake == .dictate)
        r.hk.apply(r.hk.shortcuts.with(.dictate, chord: "RightAlt"))
        #expect(r.hk.singleHoldTake == nil)
        _ = r.take.cancel()
        r.tap.down(.rightAlt, at: 3)
        r.hk.apply(r.hk.shortcuts.with(.dictate, chord: "Fn"))
        r.timers.fireAll()
        #expect(r.take.history.filter { $0 == "listening" }.count == 1, "a pending start of the old key never fires")
    }

    // MARK: fix round W1 — Input Monitoring revoked / tap refused

    @Test func revokedAtRuntimeStopsTheTapAndAFreshOneComesBack() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        #expect(r.tap.isRunning && r.session.permissions.pollInterval == PermissionMonitor.slowInterval,
                "allowed: still watched, slowly")
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()
        r.probe.set(inputMonitoring: false)
        r.session.permissions.refresh()                                  // the slow poll tick
        #expect(!r.tap.isRunning && r.tap.stops == 1 && r.hk.singleKeyBlocked)
        #expect(r.take.phase == .idle, "the hold take can't hear its release any more: dropped")
        #expect(r.session.permissions.pollInterval == 1, "missing: back to the fast poll")
        r.probe.set(inputMonitoring: true)
        r.session.permissions.refresh()
        #expect(r.tap.isRunning && r.tap.starts == 2, "a fresh tap")
    }

    @Test func aTapMacOSRefusesIsRetriedOnTheNextPoll() throws {
        let r = try rig()
        defer { done(r) }
        r.hk.apply(ShortcutsState())
        r.tap.refuseCreate = true
        r.hk.apply(r.hk.shortcuts.with(.dictate, chord: "RightMeta"))
        #expect(!r.tap.isRunning && r.hk.singleKeyBlocked)
        let starts = r.tap.starts
        r.session.permissions.refresh()
        #expect(r.tap.starts == starts + 1, "tried again on the poll")
        r.tap.refuseCreate = false
        r.session.permissions.refresh()
        #expect(r.tap.isRunning && !r.hk.singleKeyBlocked)
    }

    @Test func chordsOnlyStopPollingForInputMonitoring() throws {
        let r = try rig(dictate: Chord.defaultDictate)
        defer { done(r) }
        #expect(r.session.permissions.pollInterval == nil)
    }
}

@MainActor @Suite struct InputMonitoringAccessTests {
    final class Calls { var preflight = false; var requests = 0; var panes = 0 }

    func access(_ c: Calls) -> (InputMonitoringAccess, UserDefaults) {
        let name = "dictate-59-\(UUID().uuidString)"
        let d = UserDefaults(suiteName: name)!
        d.removePersistentDomain(forName: name)
        let sys = InputMonitoringAccess.System(preflight: { c.preflight }, request: { c.requests += 1; return false },
                                               openPane: { c.panes += 1 })
        return (InputMonitoringAccess(system: sys, defaults: d), d)
    }

    @Test func firstTimeThePromptThenSystemSettings() {
        let c = Calls()
        let (a, _) = access(c)
        #expect(a.request() == .prompted && c.requests == 1 && c.panes == 0)
        #expect(a.asked)
        #expect(a.request() == .openedSettings && c.panes == 1, "macOS never shows the prompt twice: Settings opens")
        #expect(c.requests == 2, "fix round S2: asked again first (re-lists the app after a TCC reset)")
    }

    @Test func choosingAKeyOnlyEverPromptsAndNeverOpensSettingsByItself() {
        let c = Calls()
        let (a, _) = access(c)
        #expect(a.request(automatic: true) == .prompted)
        #expect(a.request(automatic: true) == nil && c.panes == 0)
    }

    @Test func alreadyAllowedAsksNothing() {
        let c = Calls()
        c.preflight = true
        let (a, _) = access(c)
        #expect(a.request() == .alreadyAllowed && c.requests == 0 && c.panes == 0 && !a.asked)
    }
}

@MainActor @Suite struct InputMonitoringPermissionTests {
    @Test func theSnapshotCarriesInputMonitoring() {
        let p = FakeProbe(inputMonitoring: false)
        #expect(!PermissionSnapshot(p).inputMonitoring)
        p.set(inputMonitoring: true)
        #expect(PermissionSnapshot(p).inputMonitoring)
        #expect(PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true).inputMonitoring,
                "defaults to allowed (nothing to show with chords)")
    }

    @Test func pollsOnlyWhileASingleKeyWaitsForIt() {
        let p = FakeProbe(inputMonitoring: false)
        let m = PermissionMonitor(probe: p, path: nil, interval: 60, log: { _ in })
        m.start()
        defer { m.stop() }
        #expect(!m.isPolling, "chords only: Input Monitoring is not needed")
        var refreshes = 0
        m.onRefresh = { _ in refreshes += 1 }
        m.wantsInputMonitoring = { true }
        m.refresh()
        #expect(m.isPolling)
        var internalSeen = 0
        m.onChangeInternal = { _ in internalSeen += 1 }
        p.set(inputMonitoring: true)
        m.refresh()
        #expect(refreshes == 2, "onRefresh on every read")
        #expect(m.pollInterval == max(60, PermissionMonitor.slowInterval))
        #expect(internalSeen == 1 && m.isPolling, "allowed: still watched, slowly (W1)")
    }
}
