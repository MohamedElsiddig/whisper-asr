// Whisper Dictate (macOS) — notices when shortcuts.json (written by the installer / console) or dictate.conf
// (Settings, the console, an editor) changes. A stat poll (device, inode, size, mtime) on the main queue: atomic
// saves replace the inode, which breaks per-file kqueue watches, and a missing file or directory just reads as
// "absent" until it appears. Two stat calls per second.
import Darwin
import Foundation

@MainActor public final class FileChangeWatcher {
    struct Signature: Equatable {
        var dev: Int32, ino: UInt64, size: Int64, sec: Int, nsec: Int
    }

    public let paths: [String]
    private let interval: Double
    private let onChange: @MainActor (String) -> Void
    private var seen: [String: Signature?] = [:]
    private var timer: (any DispatchSourceTimer)? = nil

    public init(paths: [String], interval: Double = 1.0, onChange: @escaping @MainActor (String) -> Void) {
        self.paths = paths
        self.interval = interval
        self.onChange = onChange
        for p in paths { seen[p] = Self.signature(p) }
    }

    public func start() {
        guard timer == nil else { return }
        let t = DispatchSource.makeTimerSource(queue: .main)
        t.schedule(deadline: .now() + interval, repeating: interval)
        t.setEventHandler { [weak self] in MainActor.assumeIsolated { self?.checkNow() } }
        t.resume()
        timer = t
    }

    public func stop() {
        timer?.cancel()
        timer = nil
    }

    /// Compare every path with what was seen last; call `onChange` for each that differs (created, written,
    /// replaced or removed).
    public func checkNow() {
        for p in paths {
            let now = Self.signature(p)
            if seen[p] ?? nil != now {
                seen[p] = now
                onChange(p)
            }
        }
    }

    static func signature(_ path: String) -> Signature? {
        var st = stat()
        guard stat(path, &st) == 0 else { return nil }
        return Signature(dev: st.st_dev, ino: st.st_ino, size: st.st_size,
                         sec: st.st_mtimespec.tv_sec, nsec: st.st_mtimespec.tv_nsec)
    }
}
