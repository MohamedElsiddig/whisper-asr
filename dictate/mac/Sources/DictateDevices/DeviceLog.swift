// Whisper Dictate (macOS) — one log sink for the device layer and the take: every line goes through
// DictateLog.scrub with the CURRENT password (Settings can change it at runtime), then to dictate.log (0600),
// an optional test sink, and optionally stderr. Callers never pass transcript text, only lengths.
import DictateCore
import Foundation

public final class DeviceLogger: @unchecked Sendable {
    private let lock = NSLock()
    private var _secret = ""
    private let path: String?
    private let echo: Bool
    private let sink: (@Sendable (String) -> Void)?

    /// `path` nil = no file (tests). `echo` = also stderr (CLI flags).
    public init(path: String? = DictatePaths.log, echo: Bool = false, sink: (@Sendable (String) -> Void)? = nil) {
        self.path = path
        self.echo = echo
        self.sink = sink
    }

    /// The password to scrub; set it whenever dictate.conf is (re)loaded.
    public var secret: String {
        get { lock.withLock { _secret } }
        set { lock.withLock { _secret = newValue } }
    }

    public func callAsFunction(_ message: String) {
        let line = DictateLog.singleLine(DictateLog.scrub(message, secret: secret))
        if let path { DictateLog.append(line, path: path) }
        sink?(line)
        if echo { FileHandle.standardError.write(Data("whisper-dictate: \(line)\n".utf8)) }
    }

    /// As a plain closure (TakeCoordinator's `log:`).
    public var closure: @Sendable (String) -> Void { { [self] in self($0) } }
}
