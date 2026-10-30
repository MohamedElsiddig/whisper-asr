// #59 review suggestions (folded into #61): (1) the single-key rules are re-seeded from the live modifier flags when
// the Mac wakes, the screen is unlocked or the session becomes active again, so the first press after a reset is not
// lost to a stale "key down"; (2) HotKeyCenter.singleKeyLog keeps the last 200 lines only. Fakes only.
import AppKit
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

extension SingleKeyHotKeyTests {
    /// The key was held when the Mac went to sleep (the reset seeds `down`), released while asleep (key-up lost).
    func stuckDown(_ r: Rig) {
        r.hk.currentFlags = { FakeSingleKeyBackend.flags(.rightMeta) }
        r.workspace.post(name: NSWorkspace.willSleepNotification, object: nil)
        #expect(r.hk.detectors[.dictate]?.down == true)
        r.hk.currentFlags = { 0 }               // … and released while asleep
    }

    @Test func withoutAResumeTheFirstPressAfterTheGapIsLost() throws {
        let r = try rig()
        defer { done(r) }
        stuckDown(r)
        r.tap.down(.rightMeta, at: 10); r.tap.up(.rightMeta, at: 10.1)
        #expect(r.take.phase == .idle, "control: this is the bug the re-seed fixes")
    }

    @Test(arguments: ["wake", "unlock", "session"]) func aResumeReseedsSoTheFirstPressWorks(_ what: String) throws {
        let r = try rig()
        defer { done(r) }
        stuckDown(r)
        switch what {
        case "wake": r.workspace.post(name: NSWorkspace.didWakeNotification, object: nil)
        case "session": r.workspace.post(name: NSWorkspace.sessionDidBecomeActiveNotification, object: nil)
        default: r.distributed.post(name: SystemInterruptions.screenUnlocked, object: nil)
        }
        #expect(r.hk.detectors[.dictate]?.down == false, "\(what)")
        #expect(r.hk.singleKeyLog.last == "re-seeded dictate (\(["wake": "the Mac woke", "session": "the user session is active again"][what] ?? "the screen was unlocked"))")
        r.tap.down(.rightMeta, at: 10); r.tap.up(.rightMeta, at: 10.1)
        #expect(r.take.phase == .listening, "\(what): the first press after the gap starts the take")
        _ = r.take.cancel()
    }

    /// Review W1: a resume only corrects a STALE state. Press mode: a take that is running stays running, and a key
    /// that is up both in the detector and in the live flags is left alone (nothing logged).
    @Test func aResumeNeverTouchesARunningTake() throws {
        let r = try rig()
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1); r.tap.up(.rightMeta, at: 1.1)
        #expect(r.take.phase == .listening)
        let lines = r.hk.singleKeyLog.count
        r.distributed.post(name: SystemInterruptions.screenUnlocked, object: nil)
        #expect(r.take.phase == .listening)
        #expect(r.hk.singleKeyLog.count == lines, "state already matched: nothing re-seeded")
        _ = r.take.cancel()
    }

    /// W1: Hold to talk — the key is held across the resume (the live flags agree with the detector), so the
    /// detector keeps its clean press and the release still stops the take.
    @Test(arguments: ["wake", "unlock", "session"]) func aHoldAcrossAResumeStillStopsOnRelease(_ what: String) throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()
        #expect(r.take.phase == .listening && r.hk.singleHoldTake == .dictate)
        r.hk.currentFlags = { FakeSingleKeyBackend.flags(.rightMeta) }      // still held
        switch what {
        case "wake": r.workspace.post(name: NSWorkspace.didWakeNotification, object: nil)
        case "session": r.workspace.post(name: NSWorkspace.sessionDidBecomeActiveNotification, object: nil)
        default: r.distributed.post(name: SystemInterruptions.screenUnlocked, object: nil)
        }
        #expect(r.hk.detectors[.dictate]?.clean == true, "\(what): the press is still clean")
        r.tap.up(.rightMeta, at: 2.5)
        #expect(r.take.phase != .listening && r.take.phase != .idle, "\(what): released → stops (\(r.take.phase.name))")
        #expect(r.hk.singleHoldTake == nil)
    }

    /// W1: a press right after an unlock, inside the 0.25 s Hold minimum, is not lost — the resume does not cancel
    /// the pending start.
    @Test func aPressRightAfterUnlockInsideTheQuarterSecondIsNotLost() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        #expect(r.hk.pendingHold == .dictate)
        r.hk.currentFlags = { FakeSingleKeyBackend.flags(.rightMeta) }
        r.distributed.post(name: SystemInterruptions.screenUnlocked, object: nil)   // arrives a moment late
        #expect(r.hk.pendingHold == .dictate, "the pending start keeps running")
        r.timers.fireAll()
        #expect(r.take.phase == .listening && r.hk.singleHoldTake == .dictate)
        _ = r.take.cancel()
    }

    /// Delta W-a: the key went down → up while asleep / locked (key-up lost) and it owned a Hold take: the resume
    /// ends that take instead of letting it record on.
    @Test(arguments: ["wake", "unlock", "session"]) func aLostReleaseEndsTheHoldTakeOnResume(_ what: String) throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        r.timers.fireAll()
        #expect(r.take.phase == .listening && r.hk.singleHoldTake == .dictate)
        r.hk.currentFlags = { 0 }                       // released while the tap saw nothing
        switch what {
        case "wake": r.workspace.post(name: NSWorkspace.didWakeNotification, object: nil)
        case "session": r.workspace.post(name: NSWorkspace.sessionDidBecomeActiveNotification, object: nil)
        default: r.distributed.post(name: SystemInterruptions.screenUnlocked, object: nil)
        }
        #expect(r.take.phase != .listening && r.hk.singleHoldTake == nil, "\(what): \(r.take.phase.name)")
        #expect(r.hk.detectors[.dictate]?.down == false)
    }

    /// W-a: the same for a Hold start still waiting for its 0.25 s — it never opens the microphone.
    @Test func aLostReleaseCancelsAPendingHoldStart() throws {
        let r = try rig(mode: .hold)
        defer { done(r) }
        r.tap.down(.rightMeta, at: 1)
        #expect(r.hk.pendingHold == .dictate)
        r.hk.currentFlags = { 0 }
        r.distributed.post(name: SystemInterruptions.screenUnlocked, object: nil)
        #expect(r.hk.pendingHold == nil)
        r.timers.fireAll()
        #expect(r.take.phase == .idle && r.take.history.isEmpty)
    }

    @Test func chordsOnlyIgnoreTheResume() throws {
        let r = try rig(dictate: Chord.defaultDictate)
        defer { done(r) }
        r.workspace.post(name: NSWorkspace.didWakeNotification, object: nil)
        #expect(r.hk.singleKeyLog.isEmpty)
    }

    @Test func theLogKeepsTheLast200Lines() throws {
        let r = try rig()
        defer { done(r) }
        for i in 0..<260 { r.hk.resetSingleKeys("test \(i)") }
        #expect(r.hk.singleKeyLog.count == HotKeyCenter.singleKeyLogMax && HotKeyCenter.singleKeyLogMax == 200)
        #expect(r.hk.singleKeyLog.last == "reset (test 259)" && r.hk.singleKeyLog.first == "reset (test 60)")
    }

    @Test func theResumeObserversStopWithTheSession() throws {
        let r = try rig()
        done(r)
        r.hk.currentFlags = { FakeSingleKeyBackend.flags(.rightMeta) }
        let before = r.hk.singleKeyLog.count
        r.workspace.post(name: NSWorkspace.didWakeNotification, object: nil)
        #expect(r.hk.singleKeyLog.count == before)
    }
}
