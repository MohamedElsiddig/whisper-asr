// Whisper Dictate (macOS) — the same file locations as the Linux app (dictate_core.py `config_path`,
// `state_dir`, `log_path`), so the host helper and the console read one layout on both platforms.
import Foundation

public enum DictatePaths {
    static func env(_ name: String) -> String? {
        guard let v = ProcessInfo.processInfo.environment[name], !v.isEmpty else { return nil }
        return v
    }

    public static var home: String { env("HOME") ?? NSHomeDirectory() }

    /// `$XDG_CONFIG_HOME/whisper-asr/dictate.conf`, default `~/.config/whisper-asr/dictate.conf`.
    public static var config: String { (env("XDG_CONFIG_HOME") ?? home + "/.config") + "/whisper-asr/dictate.conf" }

    /// `$XDG_STATE_HOME/whisper-asr`, default `~/.local/state/whisper-asr`.
    public static var stateDir: String { (env("XDG_STATE_HOME") ?? home + "/.local/state") + "/whisper-asr" }

    public static var log: String { stateDir + "/dictate.log" }
    public static var shortcuts: String { stateDir + "/shortcuts.json" }
    public static var permissions: String { stateDir + "/permissions.json" }
    public static var failedWAV: String { stateDir + "/failed.wav" }
    /// P8.1 (owner answer 6): the Mac's failed take (`failed.wav` + `failed.json`), one take.
    public static var failedTakeDir: String { home + "/Library/Application Support/Whisper ASR/dictate" }
}
