// QA (G1-S4 verification): gaps in the single-instance guard (a real second PROCESS holding the lock, simultaneous
// launches, stale/garbage lock files, the relaunch wait against another process, the spike's bundle id), the
// pasteboard refusal while a restore is still pending, the tap size range, and the isolated deinit.
// Nothing is launched (only /usr/bin/perl as a lock holder), no hot key is registered, the pasteboard is a fake.
import AppKit
import AVFoundation
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

/// Holds `path` with flock(LOCK_EX) in a separate process (perl ships with macOS), writes its pid like the app
/// does, and lets go after `seconds`.
private func perlHolder(_ path: String, seconds: Double) throws -> Process {
    let p = Process()
    p.executableURL = URL(fileURLWithPath: "/usr/bin/perl")
    p.arguments = ["-e", """
        use Fcntl qw(:flock); open(my $f, '>>', $ARGV[0]) or die; flock($f, LOCK_EX) or die;
        truncate($f, 0); syswrite($f, "$$\\n"); print STDOUT "locked\\n"; STDOUT->flush; select(undef, undef, undef, $ARGV[1]);
        """, path, String(seconds)]
    let out = Pipe()
    p.standardOutput = out
    try p.run()
    // Wait until it holds the lock.
    let line = out.fileHandleForReading.availableData
    guard String(decoding: line, as: UTF8.self).contains("locked") else { throw CocoaError(.fileLocking) }
    return p
}

@Suite("QA single instance (G1-S4)", .serialized)
struct QASingleInstanceTests {
    let dir = NSTemporaryDirectory() + "wd-qa-lock-\(UUID().uuidString)"
    var path: String { dir + "/dictate.lock" }

    @Test func anotherProcessHoldingTheLockRefusesThisOneAtOnce() throws {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let holder = try perlHolder(path, seconds: 3)
        defer { holder.terminate(); holder.waitUntilExit() }
        let t0 = Date()
        #expect(InstanceLock(path: path).acquire() == .held(by: holder.processIdentifier))
        // A relaunch naming some OTHER pid does not wait for a real second instance.
        #expect(InstanceLock(path: path).acquire(waitFor: holder.processIdentifier &+ 7, timeout: 5) == .held(by: holder.processIdentifier))
        #expect(Date().timeIntervalSince(t0) < 1)
    }

    /// Review S9 across processes: the relaunched instance waits for exactly the old pid, then takes the lock.
    @Test func aRelaunchWaitsForTheOldProcessToExit() throws {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let holder = try perlHolder(path, seconds: 0.5)
        defer { holder.terminate(); holder.waitUntilExit() }
        let lock = InstanceLock(path: path)
        let t0 = Date()
        #expect(lock.acquire(waitFor: holder.processIdentifier, timeout: 10, poll: 0.02) == .acquired)
        #expect(Date().timeIntervalSince(t0) >= 0.3)
        #expect(InstanceLock.readPID(path) == getpid(), "the new instance records its own pid")
    }

    /// The old process killed mid-hold (crash): the kernel drops the flock, the next launch takes it.
    @Test func aCrashedHolderLeavesNoStaleLock() throws {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let holder = try perlHolder(path, seconds: 30)
        let dead = holder.processIdentifier
        kill(dead, SIGKILL)
        holder.waitUntilExit()
        #expect(InstanceLock.readPID(path) == dead, "the file still names the dead pid")
        #expect(InstanceLock(path: path).acquire() == .acquired)
        #expect(InstanceLock.readPID(path) == getpid())
    }

    @Test func garbageOrALongerOldPidIsOverwritten() throws {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        try "999999999999 garbage\nmore\n".write(toFile: path, atomically: true, encoding: .utf8)
        #expect(InstanceLock.readPID(path) == nil)
        let a = InstanceLock(path: path)
        #expect(a.acquire() == .acquired)
        #expect(try String(contentsOfFile: path, encoding: .utf8) == "\(getpid())\n", "truncated, not left with a tail")
    }

    /// Simultaneous launches: of many contenders racing for the lock, exactly one wins.
    @Test func simultaneousLaunchesExactlyOneWins() {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let n = 16
        let locks = (0..<n).map { _ in InstanceLock(path: path) }
        let results = Results(n)
        DispatchQueue.concurrentPerform(iterations: n) { i in results.set(i, locks[i].acquire()) }
        let all = results.all
        #expect(all.filter { $0 == .acquired }.count == 1, "\(all)")
        #expect(all.filter { if case .held = $0 { true } else { false } }.count == n - 1)
    }

    /// The holder's pid not written yet (or emptied): a relaunch keeps waiting (it cannot tell), until the timeout.
    @Test func anUnnamedHolderMakesARelaunchWaitOnlyUntilTheTimeout() throws {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let a = InstanceLock(path: path)
        #expect(a.acquire() == .acquired)
        try "".write(toFile: path, atomically: false, encoding: .utf8)
        let t0 = Date()
        #expect(InstanceLock(path: path).acquire(waitFor: 4242, timeout: 0.2, poll: 0.02) == .held(by: nil))
        let waited = Date().timeIntervalSince(t0)
        #expect(waited >= 0.18 && waited < 2)
        #expect(InstanceLock(path: path).acquire() == .held(by: nil), "no waitFor: refused at once")
    }

    @Test func acquireTwiceOnTheSameObjectAndReacquireAfterRelease() {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let a = InstanceLock(path: path)
        #expect(a.acquire() == .acquired)
        #expect(a.acquire() == .acquired, "the same holder asking again is not a second instance")
        a.release()
        a.release()                                         // idempotent
        #expect(a.acquire() == .acquired)
        #expect(InstanceLock(path: path).acquire() == .held(by: getpid()))
    }

    @Test func theLockIsDroppedWhenTheObjectGoesAway() {
        defer { try? FileManager.default.removeItem(atPath: dir) }
        do {
            let a = InstanceLock(path: path)
            #expect(a.acquire() == .acquired)
        }
        #expect(InstanceLock(path: path).acquire() == .acquired)
    }

    /// The spike (and any copy) shares the bundle id: every running app with it started before this test process,
    /// so all of them are "older" and the new app gives way; `ignoring` (the relauncher) is left out.
    @MainActor @Test func olderInstancesSeesEveryRunningCopyOfTheBundleID() {
        let id = "local.whisper-asr.dictate"
        let running = Set(NSRunningApplication.runningApplications(withBundleIdentifier: id).map(\.processIdentifier))
        let older = SingleInstance.olderInstances(bundleID: id, ignoring: nil)
        #expect(Set(older) == running, "running \(running.sorted()) older \(older)")
        if let first = running.first {
            #expect(!SingleInstance.olderInstances(bundleID: id, ignoring: first).contains(first))
        }
        #expect(SingleInstance.olderInstances(bundleID: "", ignoring: nil).isEmpty)
    }

    /// A process started after us is younger: it never counts (so two simultaneous launches never both exit).
    @Test func aYoungerProcessIsNotOlder() throws {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/sleep")
        p.arguments = ["2"]
        try p.run()
        defer { p.terminate(); p.waitUntilExit() }
        let mine = try #require(SingleInstance.startTime(getpid()))
        let theirs = try #require(SingleInstance.startTime(p.processIdentifier))
        #expect(!SingleInstance.started((theirs, p.processIdentifier), before: (mine, getpid())))
        #expect(SingleInstance.started((mine, getpid()), before: (theirs, p.processIdentifier)))
    }

    @Test func relaunchFlagAmongOtherArguments() {
        #expect(SingleInstance.relaunchedFrom(["--relaunched-from", "12", "--relaunched-from", "13"], me: 1) == 12)
        #expect(SingleInstance.relaunchedFrom(["--relaunched-from", " 12"], me: 1) == nil)
        #expect(SingleInstance.relaunchedFrom(["--relaunched-from", "99999999999"], me: 1) == nil, "overflows pid_t")
    }
}

private final class Results: @unchecked Sendable {
    private let lock = NSLock()
    private var r: [InstanceLock.Outcome?]
    init(_ n: Int) { r = Array(repeating: nil, count: n) }
    func set(_ i: Int, _ o: InstanceLock.Outcome) { lock.lock(); r[i] = o; lock.unlock() }
    var all: [InstanceLock.Outcome] { lock.lock(); defer { lock.unlock() }; return r.compactMap { $0 } }
}

@Suite("QA paster + recorder + hot keys (G1-S4)", .serialized)
@MainActor
struct QAPackagingDeviceTests {
    /// A write refused AFTER clearing while a restore is pending: the owner's kept items go back at once and the
    /// pending restore is cancelled (it must not fire later over whatever comes next).
    @Test func refusedAfterClearingWhileARestoreIsPending() async throws {
        let pb = FakePasteboard(text: "owner")
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0.3)
        #expect(try await p.deliver("one", restoreClipboard: true) == .pasted)
        let pending = try #require(p.pendingRestore)
        pb.refuseWrites = true
        await #expect(throws: DictateError.self) { try await p.deliver("two", restoreClipboard: true) }
        #expect(pb.string == "owner", "the owner's clipboard is back")
        #expect(p.pendingRestore == nil)
        pb.refuseWrites = false
        pb.otherAppCopies("later")
        let restores = pb.restores
        await pending.value
        #expect(pb.restores == restores && pb.string == "later", "the cancelled restore never fires")
    }

    /// A write refused BEFORE clearing while a restore is pending: nothing changed, so that restore still runs
    /// and puts the owner's items back (the transient "one" must not stay on the clipboard).
    @Test func refusedBeforeClearingWhileARestoreIsPendingKeepsIt() async throws {
        let pb = FakePasteboard(text: "owner")
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0.2)
        #expect(try await p.deliver("one", restoreClipboard: true) == .pasted)
        #expect(pb.string == "one")
        pb.refuseBeforeClearing = true
        await #expect(throws: DictateError.self) { try await p.deliver("two", restoreClipboard: true) }
        let pending = try #require(p.pendingRestore, "the pending restore still stands")
        #expect(pb.string == "one")
        await pending.value
        #expect(pb.string == "owner")
    }

    /// ⌘V events cannot be created: the text is re-written as a normal (non-transient) entry and left there.
    @Test func posterFailureLeavesANormalEntry() async throws {
        let pb = FakePasteboard(text: "owner")
        let poster = FakeKeyPoster()
        poster.fails = true
        let p = Paster(pasteboard: pb, poster: poster, canPost: { true }, restoreDelay: 0)
        #expect(try await p.deliver("hello", restoreClipboard: true) == .copied)
        #expect(pb.string == "hello" && !pb.lastTransient && p.pendingRestore == nil)
    }

    /// The documented range of the throwing tap is [100, 400] ms, for every rate a Mac input reports — including
    /// 8 kHz (Bluetooth HFP narrow-band), where the old 4096-frame floor was 512 ms (QA regression).
    @Test func tapBufferStaysInTheDocumentedRange() {
        for rate in [8_000.0, 11_025, 12_000, 16_000, 22_050, 24_000, 32_000, 44_100, 48_000, 88_200, 96_000, 176_400, 192_000, 384_000] {
            let ms = Double(EngineCapture.tapFrames(rate)) / rate * 1000
            #expect(ms >= 99.9 && ms <= 400, "\(rate) Hz → \(ms) ms")
        }
    }

    /// `isolated deinit`: the last reference dropped off the main actor must not trap (it hops to the main actor).
    @Test func carbonHotKeysReleasedOffTheMainActor() async {
        final class Box: @unchecked Sendable { var keys: CarbonHotKeys? }
        let box = Box()
        box.keys = CarbonHotKeys()                          // nothing registered: no hot key, no TCC
        await Task.detached { box.keys = nil }.value
        for _ in 0..<5 { await Task.yield() }
        #expect(box.keys == nil)
    }
}
