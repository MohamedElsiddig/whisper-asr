// Whisper Dictate (macOS) — ~/.local/state/whisper-asr/dictate.log (dictate_core.py `log`): one
// timestamped line per event, mode 0600, the password replaced by `***` whenever it would appear.
// Callers never pass transcript text, only lengths.
import Foundation

public enum DictateLog {
    /// `secret` (the password) is replaced wherever it appears; empty secrets are ignored.
    public static func scrub(_ message: String, secret: String) -> String {
        guard !secret.isEmpty else { return message }
        return message.replacingOccurrences(of: secret, with: "***")
    }

    /// One line per event: line breaks become spaces (Linux replaces `\n`; the Mac also folds `\r`).
    public static func singleLine(_ message: String) -> String {
        String(String.UnicodeScalarView(message.unicodeScalars.map { $0 == "\n" || $0 == "\r" ? " " : $0 }))
    }

    public static func line(_ message: String, secret: String = "", date: Date = Date()) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd HH:mm:ss"
        return "\(f.string(from: date)) \(singleLine(scrub(message, secret: secret)))\n"
    }

    /// Append one line; failures are reported to stderr (a log must never stop a take).
    public static func append(_ message: String, secret: String = "", path: String = DictatePaths.log) {
        let text = line(message, secret: secret)
        do {
            try AtomicFile.ensureDirectory((path as NSString).deletingLastPathComponent)
        } catch {
            FileHandle.standardError.write(Data("whisper-dictate: log: \(error.description)\n".utf8))
            return
        }
        let fd = open(path, O_WRONLY | O_APPEND | O_CREAT, 0o600)
        guard fd >= 0 else {
            FileHandle.standardError.write(Data("whisper-dictate: log: cannot open \(path)\n".utf8))
            return
        }
        defer { close(fd) }
        let bytes = Array(text.utf8)
        _ = bytes.withUnsafeBufferPointer { write(fd, $0.baseAddress, $0.count) }
    }
}
