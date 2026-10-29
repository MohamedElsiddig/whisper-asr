// Whisper Dictate (macOS) — `_atomic_write` from dictate_core.py: a temp file in the same directory,
// mode 0600 before any byte is written, fsync, rename over the target, fsync the directory.
import Darwin
import Foundation

public struct FileError: Error, CustomStringConvertible, Equatable, Sendable {
    public let description: String
    public init(_ description: String) { self.description = description }
}

public enum AtomicFile {
    /// Create `dir` (and parents) with mode 0700 when missing; an existing directory keeps its mode.
    public static func ensureDirectory(_ dir: String) throws(FileError) {
        do {
            try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true,
                                                    attributes: [.posixPermissions: 0o700])
        } catch {
            throw FileError("cannot create \(dir): \(error.localizedDescription)")
        }
    }

    public static func write(_ data: Data, to path: String) throws(FileError) {
        let dir = (path as NSString).deletingLastPathComponent.isEmpty ? "." : (path as NSString).deletingLastPathComponent
        try ensureDirectory(dir)
        let base = (path as NSString).lastPathComponent
        var template = Array("\(dir)/.\(base).XXXXXX.tmp".utf8CString)
        let fd = template.withUnsafeMutableBufferPointer { mkstemps($0.baseAddress!, 4) }
        guard fd >= 0 else { throw FileError("cannot create a temp file in \(dir): \(errnoText())") }
        let tmp = template.withUnsafeBufferPointer { String(cString: $0.baseAddress!) }
        var ok = false
        defer {
            if !ok { unlink(tmp) }
        }
        guard fchmod(fd, 0o600) == 0 else { close(fd); throw FileError("cannot chmod \(tmp): \(errnoText())") }
        var failure: String? = nil
        data.withUnsafeBytes { (buf: UnsafeRawBufferPointer) in
            var off = 0
            while off < buf.count {
                let n = Darwin.write(fd, buf.baseAddress! + off, buf.count - off)
                if n < 0 {
                    if errno == EINTR { continue }
                    failure = errnoText(); return
                }
                off += n
            }
        }
        if failure == nil, fsync(fd) != 0 { failure = errnoText() }
        close(fd)
        if let failure { throw FileError("cannot write \(path): \(failure)") }
        guard rename(tmp, path) == 0 else { throw FileError("cannot replace \(path): \(errnoText())") }
        ok = true
        let dfd = open(dir, O_RDONLY)
        if dfd >= 0 { _ = fsync(dfd); close(dfd) }
    }

    /// Permission bits of `path` following symlinks (as `os.stat`), nil when it does not exist.
    public static func mode(_ path: String) throws(FileError) -> mode_t? {
        var st = stat()
        if stat(path, &st) != 0 {
            if errno == ENOENT { return nil }
            throw FileError("cannot read the mode of \(path) (stat failed): \(errnoText())")
        }
        return st.st_mode & 0o7777
    }

    static func errnoText() -> String { String(cString: strerror(errno)) }
}
