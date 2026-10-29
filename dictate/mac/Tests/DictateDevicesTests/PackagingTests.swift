// G1-S4: the single-instance guard (+ the relaunch handoff, review S9), the pasteboard reporting whether it
// cleared before a refusal (G1-S2 review), and the macOS 27 tap size. No app is launched, nothing is registered.
import AVFoundation
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

@Suite("single instance", .serialized)
struct SingleInstanceTests {
    let dir = NSTemporaryDirectory() + "wd-lock-\(UUID().uuidString)"
    var path: String { dir + "/state/dictate.lock" }

    @Test func firstAcquiresAndRecordsItsPid() throws {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let a = InstanceLock(path: path)
        #expect(a.acquire() == .acquired)
        #expect(InstanceLock.readPID(path) == getpid())
        let mode = try FileManager.default.attributesOfItem(atPath: path)[.posixPermissions] as? Int
        #expect(mode == 0o600)
    }

    @Test func aSecondInstanceIsRefusedAtOnce() {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let a = InstanceLock(path: path)
        #expect(a.acquire() == .acquired)
        let b = InstanceLock(path: path)
        let t0 = Date()
        #expect(b.acquire() == .held(by: getpid()))
        // Waiting for some other pid (not the holder) is no reason to wait either.
        #expect(b.acquire(waitFor: getpid() &+ 99_999, timeout: 5) == .held(by: getpid()))
        #expect(Date().timeIntervalSince(t0) < 1, "a real second instance must not wait")
    }

    @Test func theLockIsFreeAgainAfterRelease() {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let a = InstanceLock(path: path)
        #expect(a.acquire() == .acquired)
        a.release()
        #expect(InstanceLock(path: path).acquire() == .acquired)
    }

    /// Review S9: the relaunched instance starts while the old one still holds the lock, and waits for it.
    @Test func aRelaunchedInstanceWaitsForTheOldOne() {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let old = InstanceLock(path: path)
        #expect(old.acquire() == .acquired)
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.3) { old.release() }
        let t0 = Date()
        #expect(InstanceLock(path: path).acquire(waitFor: getpid(), timeout: 5, poll: 0.02) == .acquired)
        #expect(Date().timeIntervalSince(t0) >= 0.25)
    }

    @Test func aRelaunchGivesUpAfterTheTimeout() {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let old = InstanceLock(path: path)
        #expect(old.acquire() == .acquired)
        #expect(InstanceLock(path: path).acquire(waitFor: getpid(), timeout: 0.2, poll: 0.02) == .held(by: getpid()))
    }

    @Test func anUnwritableDirectoryIsUnavailableNotACrash() {
        let lock = InstanceLock(path: "/dev/null/dictate.lock")
        if case .unavailable = lock.acquire() {} else { Issue.record("expected .unavailable") }
    }

    @Test func relaunchFlagParsing() {
        #expect(SingleInstance.relaunchedFrom(["--relaunched-from", "123"], me: 1) == 123)
        #expect(SingleInstance.relaunchedFrom(["-psn_0_1", "--relaunched-from", "77"], me: 1) == 77)
        #expect(SingleInstance.relaunchedFrom(["--relaunched-from"], me: 1) == nil)
        #expect(SingleInstance.relaunchedFrom(["--relaunched-from", "x"], me: 1) == nil)
        #expect(SingleInstance.relaunchedFrom(["--relaunched-from", "0"], me: 1) == nil)
        #expect(SingleInstance.relaunchedFrom(["--relaunched-from", "-5"], me: 1) == nil)
        #expect(SingleInstance.relaunchedFrom(["--relaunched-from", "42"], me: 42) == nil, "never wait for ourselves")
        #expect(SingleInstance.relaunchedFrom([], me: 1) == nil)
    }

    @Test func olderStartsWinTiesGoToTheLowerPid() {
        #expect(SingleInstance.started((1.0, 500), before: (2.0, 10)))
        #expect(!SingleInstance.started((2.0, 10), before: (1.0, 500)))
        #expect(SingleInstance.started((1.0, 10), before: (1.0, 11)))
        #expect(!SingleInstance.started((1.0, 11), before: (1.0, 11)))
    }

    @Test func startTimeOfThisProcessAndOfAGonePid() {
        let mine = SingleInstance.startTime(getpid())
        #expect(mine != nil && mine! <= Date().timeIntervalSince1970 && mine! > 1_700_000_000)
        #expect(SingleInstance.startTime(Int32.max) == nil)
    }

    @MainActor @Test func noOtherInstanceForAnUnusedBundleID() {
        #expect(SingleInstance.olderInstances(bundleID: "local.whisper-asr.test.\(UUID().uuidString)", ignoring: nil).isEmpty)
        #expect(SingleInstance.olderInstances(bundleID: nil, ignoring: nil).isEmpty)
    }
}

@Suite("G1-S4 review fixes", .serialized)
@MainActor
struct PackagingReviewFixTests {
    /// A write refused BEFORE clearing changed nothing: no restore (that would be a needless clipboard change
    /// that clipboard managers record), the owner's clipboard and change count untouched.
    @Test func aWriteRefusedBeforeClearingRestoresNothing() async {
        let pb = FakePasteboard(text: "owner")
        pb.refuseBeforeClearing = true
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0)
        let before = pb.changeCount
        await #expect(throws: DictateError.pasteFailed(detail: "the clipboard refused the text")) {
            try await p.deliver("x", restoreClipboard: true)
        }
        #expect(pb.restores == 0 && pb.changeCount == before && pb.string == "owner" && p.pendingRestore == nil)
    }

    /// A write refused AFTER clearing: the owner's items are put back (unchanged G1-S2 behaviour).
    @Test func aWriteRefusedAfterClearingRestoresTheOwner() async {
        let pb = FakePasteboard(text: "owner")
        pb.refuseWrites = true
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0)
        await #expect(throws: DictateError.self) { try await p.deliver("x", restoreClipboard: true) }
        #expect(pb.restores == 1 && pb.string == "owner")
    }

    /// A refusal before clearing while a restore is still PENDING (gated sleep, not awaited): the pending restore
    /// survives and brings the owner's clipboard back; nothing else is written.
    @Test func refusedBeforeClearingKeepsThePendingRestore() async throws {
        let pb = FakePasteboard(text: "owner")
        let gate = Gate()
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0.4,
                       sleep: { _ in await gate.wait() })
        _ = try await p.deliver("one", restoreClipboard: true)
        #expect(p.pendingRestore != nil && pb.string == "one")
        pb.refuseBeforeClearing = true
        let restores = pb.restores
        await #expect(throws: DictateError.self) { try await p.deliver("two", restoreClipboard: true) }
        #expect(p.pendingRestore != nil, "the pending restore was dropped")
        #expect(pb.restores == restores && pb.string == "one", "nothing is written by a refusal before clearing")
        await gate.open()
        await p.pendingRestore?.value
        #expect(pb.string == "owner" && pb.restores == restores + 1)
    }

    @Test func tapBufferStaysInside100To400ms() {
        #expect(EngineCapture.tapFrames(48_000) == 4800)
        #expect(EngineCapture.tapFrames(44_100) == 4410)
        #expect(EngineCapture.tapFrames(96_000) == 9600)
        #expect(EngineCapture.tapFrames(16_000) == 4096, "4096 still fits (≤ 6400)")
        #expect(EngineCapture.tapFrames(8_000) == 3200, "4096 would be 512 ms: clamped to 400 ms")
        #expect(EngineCapture.tapFrames(22_050) == 4096)
        #expect(EngineCapture.tapFrames(192_000) == 19_200)
        for sr in [8_000.0, 11_025, 16_000, 22_050, 44_100, 48_000, 88_200, 96_000, 192_000] {
            let ms = Double(EngineCapture.tapFrames(sr)) / sr
            #expect(ms >= 0.1 && ms <= 0.4, "\(sr) Hz → \(ms) s")
        }
        #expect(EngineCapture.tapFrames(0) == 4096 && EngineCapture.tapFrames(.nan) == 4096)
    }
}
