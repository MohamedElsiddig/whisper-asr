// Whisper Dictate (macOS) — one running app per user (G1-S4). Two instances would fight over the Carbon hot keys
// and both write permissions.json, so a second launch (Finder, `open -n`, the LaunchAgent next to a running copy)
// logs and exits. The guard is an advisory flock on `<state>/dictate.lock`, held for the process lifetime (the
// kernel drops it on any exit, crash included, so it never goes stale), plus a check for another running app
// with the same bundle id that started earlier (the spike, which has no lock).
// The AccessWatch "Restart to finish" flow (Relauncher, review S9) starts the new instance BEFORE the old one
// quits: it passes `--relaunched-from <old pid>`, and the new instance waits for exactly that pid to let go.
import AppKit
import DictateCore
import Foundation

public enum SingleInstance {
    public static let relaunchFlag = "--relaunched-from"
    /// How long a relaunched instance waits for the old one to quit.
    public static let relaunchWait = 15.0

    public static var lockPath: String { DictatePaths.stateDir + "/dictate.lock" }

    /// The pid after `--relaunched-from`, when it is a positive number that is not ours.
    public static func relaunchedFrom(_ args: [String], me: pid_t = getpid()) -> pid_t? {
        guard let i = args.firstIndex(of: relaunchFlag), i + 1 < args.count,
              let pid = pid_t(args[i + 1]), pid > 0, pid != me else { return nil }
        return pid
    }
}

/// The lock file. `acquire` returns once; keep the object alive for the whole run (its fd holds the lock).
public final class InstanceLock: @unchecked Sendable {
    public enum Outcome: Equatable, Sendable {
        case acquired
        /// Another live instance holds it (its pid when the file says so).
        case held(by: pid_t?)
        /// The lock file could not be opened (the app runs unguarded rather than not at all).
        case unavailable(String)
    }

    public let path: String
    private var fd: Int32 = -1

    public init(path: String = SingleInstance.lockPath) { self.path = path }

    deinit { release() }

    /// Drop the lock (the process exit does this too).
    public func release() {
        guard fd >= 0 else { return }
        close(fd)
        fd = -1
    }

    /// Try once; with `waitFor` (the relaunching pid), retry every `poll` s while that pid still holds the lock,
    /// up to `timeout` s. A holder other than `waitFor` is a real second instance: no wait.
    public func acquire(waitFor: pid_t? = nil, timeout: Double = SingleInstance.relaunchWait, poll: Double = 0.1) -> Outcome {
        if fd < 0 {
            do {
                try AtomicFile.ensureDirectory((path as NSString).deletingLastPathComponent)
            } catch {
                return .unavailable(error.description)
            }
            fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC, 0o600)
            guard fd >= 0 else { return .unavailable("cannot open \(path): \(String(cString: strerror(errno)))") }
        }
        let deadline = Date().addingTimeInterval(max(0, timeout))
        while true {
            if flock(fd, LOCK_EX | LOCK_NB) == 0 {
                writePID()
                return .acquired
            }
            guard errno == EWOULDBLOCK else {
                return .unavailable("flock \(path): \(String(cString: strerror(errno)))")
            }
            let holder = Self.readPID(path)
            guard let waitFor, holder == nil || holder == waitFor, Date() < deadline else { return .held(by: holder) }
            Thread.sleep(forTimeInterval: poll)
        }
    }

    /// The pid recorded by the holder ("" or garbage → nil).
    public static func readPID(_ path: String) -> pid_t? {
        guard let s = try? String(contentsOfFile: path, encoding: .utf8) else { return nil }
        return pid_t(s.trimmingCharacters(in: .whitespacesAndNewlines))
    }

    private func writePID() {
        let bytes = Array("\(getpid())\n".utf8)
        guard ftruncate(fd, 0) == 0, lseek(fd, 0, SEEK_SET) == 0 else { return }
        _ = bytes.withUnsafeBytes { write(fd, $0.baseAddress, $0.count) }
    }
}

extension SingleInstance {
    /// Running apps with our bundle id that started BEFORE this process (the spike, or a copy launched outside the
    /// lock), minus `ignoring` (the relauncher, still quitting). Only older ones count, so two launches at the same
    /// moment never both give way: the younger one exits, the older one keeps running.
    @MainActor public static func olderInstances(bundleID: String?, ignoring: pid_t?) -> [pid_t] {
        guard let bundleID, !bundleID.isEmpty else { return [] }
        let me = getpid()
        guard let mine = startTime(me) else { return [] }
        return NSRunningApplication.runningApplications(withBundleIdentifier: bundleID)
            .map(\.processIdentifier)
            .filter { $0 > 0 && $0 != me && $0 != ignoring }
            .filter { pid in startTime(pid).map { started(($0, pid), before: (mine, me)) } ?? false }
    }

    /// Earlier start wins; the same microsecond falls back to the lower pid.
    public static func started(_ a: (Double, pid_t), before b: (Double, pid_t)) -> Bool {
        a.0 < b.0 || (a.0 == b.0 && a.1 < b.1)
    }

    /// The kernel's start time of `pid` (seconds since 1970), nil when it is gone.
    public static func startTime(_ pid: pid_t) -> Double? {
        var info = kinfo_proc()
        var size = MemoryLayout<kinfo_proc>.stride
        var mib: [Int32] = [CTL_KERN, KERN_PROC, KERN_PROC_PID, pid]
        guard sysctl(&mib, u_int(mib.count), &info, &size, nil, 0) == 0, size > 0 else { return nil }
        let t = info.kp_proc.p_un.__p_starttime
        return Double(t.tv_sec) + Double(t.tv_usec) / 1e6
    }
}
