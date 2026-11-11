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

    private var _keychainSecret = ""

    /// The password to scrub; set it whenever dictate.conf is (re)loaded.
    public var secret: String {
        get { lock.withLock { _secret } }
        set { lock.withLock { _secret = newValue } }
    }

    /// P8.1 item 6: the secret in use from the login Keychain (a `wak_` key or the console password of a remote
    /// server). Scrubbed like the conf's PASSWORD; set whenever the credential or the address changes.
    public var keychainSecret: String {
        get { lock.withLock { _keychainSecret } }
        set { lock.withLock { _keychainSecret = newValue } }
    }

    /// Every secret in a line becomes `***` (the longer first, so one that contains the other is not half-scrubbed).
    public func scrub(_ message: String) -> String {
        let (a, b) = lock.withLock { (_secret, _keychainSecret) }
        let ordered = a.count >= b.count ? [a, b] : [b, a]
        return ordered.reduce(message) { DictateLog.scrub($0, secret: $1) }
    }

    public func callAsFunction(_ message: String) {
        let line = DictateLog.singleLine(scrub(message))
        if let path { DictateLog.append(line, path: path) }
        sink?(line)
        if echo { FileHandle.standardError.write(Data("whisper-dictate: \(line)\n".utf8)) }
    }

    /// As a plain closure (TakeCoordinator's `log:`).
    public var closure: @Sendable (String) -> Void { { [self] in self($0) } }
}
