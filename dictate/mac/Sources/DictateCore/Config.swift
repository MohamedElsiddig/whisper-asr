// Whisper Dictate (macOS) — ~/.config/whisper-asr/dictate.conf, the SAME file format as the Linux app
// (dictate_core.py `Config.load` / `validate` / `save`):
//   * shared keys, same meaning and spelling on both: APP_URL PASSWORD MODEL LANGUAGE MAX_SECONDS
//     TRANSLATE_TARGET AUTO_STOP_SILENCE SILENCE_SEC SILENCE_RMS SHOW_MIC_BUBBLE, and (P8 GS-5, plan §4.4) the clean-up
//     keys CLEANUP CLEANUP_STYLE CLEANUP_TIMEOUT_SEC (bad values fall back to off / light / 15, never an error;
//     P8.1 item 2: CLEANUP_STYLE also takes casual, plain and auto = Per app, the default of a new setup)
//     (APP_URL and PASSWORD are per machine in practice; the format is the same);
//   * Mac-only keys: MIC_DEVICE (CoreAudio UID, empty = system default), RESTORE_CLIPBOARD, LAUNCH_AT_LOGIN, and
//     (P8.1 item 3, #74 owner: dictate.conf only, no Settings row) EDIT_TIMEOUT_SEC (3–120, default 30) and
//     EDIT_COPY_FALLBACK (the ⌘C selection read when Accessibility finds none; default on);
//   * P8.1 item 5: PREVIEW (show the words in the pill while speaking; default on). A shared key by contract (the
//     Linux GTK pill adds it later); written with the Mac keys until then, and Linux keeps it untouched;
//   * Linux-only keys (PASTE_PORTAL, PASTE_CHORD), unknown keys and comments are kept untouched on save
//     (and never added by the Mac), exactly as the Linux app keeps the Mac-only keys.
// Mode 0600: a group/world-accessible file is refused on load; save writes 0600 atomically.
import Foundation

public struct ConfigError: Error, CustomStringConvertible, Equatable, Sendable {
    public let description: String
    public init(_ description: String) { self.description = description }
}

/// `AUTH` in dictate.conf (P8.1 item 6): where the app's secret lives.
public enum AuthStorage: String, Sendable {
    case conf, keychain

    static func parse(_ raw: String?) -> AuthStorage {
        raw.map { ShellConf.trimPython($0).lowercased() } == "keychain" ? .keychain : .conf
    }
}

public struct DictateConfig: Equatable, Sendable {
    /// Mac default is this Mac's app port (9000, Makefile APP_HOST_PORT); Linux's is 8010 (the laptop's).
    /// The installer writes APP_URL on both, so the default only matters before the first Enable.
    public static let defaultAppURL = "http://127.0.0.1:9000"

    public var appURL = defaultAppURL
    public var password = ""
    public var model = "large-v3-turbo"
    public var language = "auto"
    public var maxSeconds = 300
    public var translateTarget = TranslateTargets.defaultCode
    public var autoStopSilence = true
    public var silenceSec = 2.5
    public var silenceRMS = 0.01
    public var showMicBubble = true
    /// GS-5 clean-up (shared with Linux, dictate/testdata/cleanup.json): off by default until the owner tests it.
    public var cleanup = CleanupMode.off
    /// P8.1 item 2: a new setup (no file) is Per app; a file without CLEANUP_STYLE keeps today's light (`parse`).
    public var cleanupStyle = CleanupStyle.newSetup
    public var cleanupTimeoutSec = CleanupTimeout.defaultSeconds
    // Mac-only (per machine).
    public var micDevice = ""
    public var restoreClipboard = true
    public var launchAtLogin = true
    /// P8.1 item 3: the edit's server deadline (the client waits 2 s more) and the ⌘C fallback switch.
    public var editTimeoutSec = EditRules.defaultTimeoutSec
    public var editCopyFallback = true
    /// P8.1 item 5 (#76-2): "Show words while speaking" — the streaming preview in the pill. The console's master
    /// switch (`dictation_live_preview`) can still turn it off for every device.
    public var preview = true
    /// P8.1 item 6 (remote server): where the secret is kept (`conf` = PASSWORD in this file, today's way and the one
    /// for this Mac's own server; `keychain` = the login Keychain, account = the APP_URL origin), the pinned certificate
    /// key of the CURRENT APP_URL origin (`sha256/<base64>`, empty = none) and the origin the owner said `Send anyway` to
    /// for the console password over plain http. All three are written only when set, so a file that never used them
    /// stays byte for byte what it was.
    public var auth = AuthStorage.conf
    public var tlsPin = ""
    public var allowPlainPassword = ""
    /// P5 S4 calls (shared names with the Linux app; written only when not at their default, like the server keys):
    /// MEETING_DETECT, MEETING_APPS (the on apps' ids, table order), MEETING_TAP (`app` = the meeting app's audio,
    /// `all` = everything), APPLE_CALENDAR (the calendar id; empty = off).
    public var meetingDetect = true
    public var meetingApps = MeetingApps.allIDs
    public var meetingTap = "app"
    public var appleCalendar = ""
    /// False when the file did not exist (defaults); not a config value.
    public var exists = false

    public init() {}

    /// What a take and Settings use while dictate.conf exists but cannot be loaded (review S1): the defaults, except
    /// the style stays today's light — only a genuinely new setup (no file) is Per app.
    public static var unreadableDefaults: DictateConfig {
        var c = DictateConfig()
        c.cleanupStyle = .light
        return c
    }

    /// Linux `DEFAULTS` order minus the Linux-only keys — the order missing keys are appended in.
    public static let sharedKeys = ["APP_URL", "PASSWORD", "MODEL", "LANGUAGE", "MAX_SECONDS", "TRANSLATE_TARGET",
                                    "AUTO_STOP_SILENCE", "SILENCE_SEC", "SILENCE_RMS", "SHOW_MIC_BUBBLE",
                                    "CLEANUP", "CLEANUP_STYLE", "CLEANUP_TIMEOUT_SEC"]
    public static let macKeys = ["MIC_DEVICE", "RESTORE_CLIPBOARD", "LAUNCH_AT_LOGIN", "EDIT_TIMEOUT_SEC", "EDIT_COPY_FALLBACK",
                                  "PREVIEW"]
    /// Read and written only by the Linux app; the Mac never adds, changes or drops them.
    public static let linuxKeys = ["PASTE_PORTAL", "PASTE_CHORD"]
    /// P8.1 item 6: written only when not at their default (`render`); the Linux app keeps them untouched.
    /// (P5 S4 adds the four call keys here for the same reason.)
    public static let serverKeys = ["AUTH", "TLS_PIN", "ALLOW_PLAIN_PASSWORD",
                                    "MEETING_DETECT", "MEETING_APPS", "MEETING_TAP", "APPLE_CALENDAR"]
    public static var ownedKeys: [String] { sharedKeys + macKeys }

    static let header = """
        # Whisper Dictate — macOS. Same format as the Linux app's dictate.conf (shared keys keep their meaning;
        # MIC_DEVICE, RESTORE_CLIPBOARD and LAUNCH_AT_LOGIN are Mac-only). Keep the mode 0600: it may hold the
        # app's access password.

        """

    public func endpoint(translate: Bool) -> String {
        translate ? "/v1/audio/translations" : "/v1/audio/transcriptions"
    }

    // MARK: reading

    /// Read `path`. A missing file gives the defaults (`exists == false`); a group/world-accessible file is refused.
    public static func load(path: String = DictatePaths.config) throws(ConfigError) -> DictateConfig {
        let mode: mode_t?
        do { mode = try AtomicFile.mode(path) } catch { throw ConfigError(error.description) }
        guard let mode else { return DictateConfig() }
        if mode & 0o077 != 0 {
            throw ConfigError("config \(path) is group/world accessible (mode \(String(mode, radix: 8))) — run: chmod 600 \(path)")
        }
        let text: String
        do { text = try String(contentsOfFile: path, encoding: .utf8) } catch {
            throw ConfigError("cannot read \(path): \(error.localizedDescription)")
        }
        return try parse(text: text, path: path)
    }

    /// Parse the file's text (the last assignment of a key wins, as when the shell sources it).
    public static func parse(text: String, path: String = DictatePaths.config) throws(ConfigError) -> DictateConfig {
        var values: [String: String] = [:]
        let known = Set(ownedKeys + serverKeys)
        for line in splitLines(text) {
            guard let (key, raw) = ShellConf.splitAssignment(line), known.contains(key) else { continue }
            values[key] = ShellConf.value(raw)
        }
        var cfg = DictateConfig()
        cfg.exists = true
        if let v = values["APP_URL"] { cfg.appURL = v }
        if let v = values["PASSWORD"] { cfg.password = v }
        if let v = values["MODEL"] { cfg.model = v }
        if let v = values["LANGUAGE"] { cfg.language = v }
        if let v = values["TRANSLATE_TARGET"] { cfg.translateTarget = v }
        if let v = values["MIC_DEVICE"] { cfg.micDevice = v }
        cfg.autoStopSilence = ShellConf.parseBool(values["AUTO_STOP_SILENCE"], default: true)
        cfg.showMicBubble = ShellConf.parseBool(values["SHOW_MIC_BUBBLE"], default: true)
        cfg.restoreClipboard = ShellConf.parseBool(values["RESTORE_CLIPBOARD"], default: true)
        cfg.launchAtLogin = ShellConf.parseBool(values["LAUNCH_AT_LOGIN"], default: true)
        cfg.cleanup = CleanupMode.parse(values["CLEANUP"])
        cfg.cleanupStyle = CleanupStyle.parse(values["CLEANUP_STYLE"])
        cfg.cleanupTimeoutSec = CleanupTimeout.parse(values["CLEANUP_TIMEOUT_SEC"])
        cfg.editTimeoutSec = EditRules.parseTimeout(values["EDIT_TIMEOUT_SEC"])
        cfg.editCopyFallback = ShellConf.parseBool(values["EDIT_COPY_FALLBACK"], default: true)
        cfg.preview = ShellConf.parseBool(values["PREVIEW"], default: true)
        cfg.auth = AuthStorage.parse(values["AUTH"])
        cfg.meetingDetect = ShellConf.parseBool(values["MEETING_DETECT"], default: true)
        if let raw = values["MEETING_APPS"] {                  // unknown ids dropped; present but empty = every app off
            let on = Set(raw.split(separator: ",").map { ShellConf.trimPython(String($0)) })
            cfg.meetingApps = MeetingApps.allIDs.filter(on.contains)
        }
        cfg.meetingTap = values["MEETING_TAP"].map(ShellConf.trimPython) == "all" ? "all" : "app"
        cfg.appleCalendar = values["APPLE_CALENDAR"].map(ShellConf.trimPython) ?? ""
        // A bad pin or origin is dropped, never an error: no pin only means "ask before trusting a certificate".
        cfg.tlsPin = values["TLS_PIN"].flatMap { TLSFingerprint(pin: ShellConf.trimPython($0)) }?.pin ?? ""
        cfg.allowPlainPassword = values["ALLOW_PLAIN_PASSWORD"].flatMap { ServerURL.origin(of: ShellConf.trimPython($0)) } ?? ""
        if let raw = values["MAX_SECONDS"] {
            guard let n = parseInt(raw) else {
                throw ConfigError("MAX_SECONDS in \(path) must be a number of seconds (0 = no limit)")
            }
            cfg.maxSeconds = n
        }
        if let raw = values["SILENCE_SEC"] {
            guard let s = parseDecimal(raw), s.isFinite else {
                throw ConfigError("SILENCE_SEC in \(path) must be a number of seconds (0 = never stop)")
            }
            cfg.silenceSec = s
        }
        if let raw = values["SILENCE_RMS"] {
            guard let r = parseDecimal(raw), r.isFinite else {
                throw ConfigError("SILENCE_RMS in \(path) must be a level between 0 and 1")
            }
            cfg.silenceRMS = r
        }
        try cfg.validate(path: path)
        return cfg
    }

    /// Linux `Config.validate`: normalise in place, refuse what would break a take.
    public mutating func validate(path: String = DictatePaths.config) throws(ConfigError) {
        // A line break or NUL would split or truncate the line on save (and an HTTP header on send).
        for (key, value) in [("APP_URL", appURL), ("PASSWORD", password), ("MODEL", model), ("MIC_DEVICE", micDevice),
                             ("TLS_PIN", tlsPin), ("ALLOW_PLAIN_PASSWORD", allowPlainPassword)]
        where value.unicodeScalars.contains(where: { $0 == "\r" || $0 == "\n" || $0 == "\0" }) {
            throw ConfigError("\(key) in \(path) must not contain a line break or a NUL character")
        }
        appURL = ShellConf.trimPython(appURL)
        guard appURL.hasPrefix("http://") || appURL.hasPrefix("https://") else {
            throw ConfigError("APP_URL in \(path) must start with http:// or https://")
        }
        while appURL.hasSuffix("/") { appURL.removeLast() }
        model = ShellConf.trimPython(model)
        guard !model.isEmpty else { throw ConfigError("MODEL in \(path) must not be empty") }
        language = ShellConf.trimPython(language.isEmpty ? "auto" : language).lowercased()
        guard !language.isEmpty, language.unicodeScalars.allSatisfy({ ("a"..."z").contains($0) }) else {
            throw ConfigError("LANGUAGE in \(path) must be a language code or auto")
        }
        guard maxSeconds >= 0 else { throw ConfigError("MAX_SECONDS in \(path) must not be negative") }
        // A target from another build (or a typo) must never block dictation: fall back to English.
        translateTarget = TranslateTargets.normalise(translateTarget)
        guard silenceSec.isFinite, silenceSec >= 0 else {
            throw ConfigError("SILENCE_SEC in \(path) must not be negative")
        }
        guard silenceRMS.isFinite, silenceRMS > 0, silenceRMS <= 1 else {
            throw ConfigError("SILENCE_RMS in \(path) must be above 0 and at most 1")
        }
        cleanupTimeoutSec = CleanupTimeout.clamp(Double(cleanupTimeoutSec))
        editTimeoutSec = EditRules.clampTimeout(Double(editTimeoutSec))
    }

    // MARK: writing

    /// The value each owned key is written as (Linux spelling: on/off, `%g` floats, shell-quoted strings).
    public var storedValues: [String: String] {
        [
            "APP_URL": appURL, "PASSWORD": password, "MODEL": model, "LANGUAGE": language,
            "MAX_SECONDS": String(maxSeconds), "TRANSLATE_TARGET": translateTarget,
            "AUTO_STOP_SILENCE": ShellConf.boolValue(autoStopSilence),
            "SILENCE_SEC": ShellConf.formatG(silenceSec), "SILENCE_RMS": ShellConf.formatG(silenceRMS),
            "SHOW_MIC_BUBBLE": ShellConf.boolValue(showMicBubble),
            "CLEANUP": cleanup.rawValue, "CLEANUP_STYLE": cleanupStyle.rawValue,
            "CLEANUP_TIMEOUT_SEC": String(cleanupTimeoutSec),
            "MIC_DEVICE": micDevice, "RESTORE_CLIPBOARD": ShellConf.boolValue(restoreClipboard),
            "LAUNCH_AT_LOGIN": ShellConf.boolValue(launchAtLogin),
            "EDIT_TIMEOUT_SEC": String(editTimeoutSec), "EDIT_COPY_FALLBACK": ShellConf.boolValue(editCopyFallback),
            "PREVIEW": ShellConf.boolValue(preview),
            "AUTH": auth.rawValue, "TLS_PIN": tlsPin, "ALLOW_PLAIN_PASSWORD": allowPlainPassword,
            "MEETING_DETECT": ShellConf.boolValue(meetingDetect), "MEETING_APPS": meetingApps.joined(separator: ","),
            "MEETING_TAP": meetingTap, "APPLE_CALENDAR": appleCalendar,
        ]
    }

    /// The server keys' values while at their default: not written to a file that does not have them.
    var serverKeysAtDefault: Set<String> {
        var s = Set<String>()
        if auth == .conf { s.insert("AUTH") }
        if tlsPin.isEmpty { s.insert("TLS_PIN") }
        if allowPlainPassword.isEmpty { s.insert("ALLOW_PLAIN_PASSWORD") }
        if meetingDetect { s.insert("MEETING_DETECT") }
        if meetingApps == MeetingApps.allIDs { s.insert("MEETING_APPS") }
        if meetingTap == "app" { s.insert("MEETING_TAP") }
        if appleCalendar.isEmpty { s.insert("APPLE_CALENDAR") }
        return s
    }

    /// The new file text: every line of `existing` kept in place except the owned keys' assignments, which are
    /// rewritten (`KEY=value`); owned keys that were missing are appended after one blank line.
    public func render(existing: String?) -> String {
        let values = storedValues
        var lines = existing.map(Self.splitLines) ?? []
        if lines.isEmpty { lines = Self.splitLines(Self.header) }
        var out: [String] = []
        var seen = Set<String>()
        for line in lines {
            if let (key, _) = ShellConf.splitAssignment(line), let v = values[key] {
                seen.insert(key)
                out.append("\(key)=\(ShellConf.quote(v))")
            } else {
                out.append(line)
            }
        }
        let skip = serverKeysAtDefault
        let missing = Self.ownedKeys.filter { !seen.contains($0) } + Self.serverKeys.filter { !seen.contains($0) && !skip.contains($0) }
        if !missing.isEmpty {
            if let last = out.last, !ShellConf.trimPython(last).isEmpty { out.append("") }
            out += missing.map { "\($0)=\(ShellConf.quote(values[$0]!))" }
        }
        var text = out.joined(separator: "\n")
        while text.hasSuffix("\n") { text.removeLast() }
        return text + "\n"
    }

    /// Validate, then write atomically (0600) keeping every line the Mac does not own.
    public mutating func save(path: String = DictatePaths.config) throws(ConfigError) {
        var checked = self
        try checked.validate(path: path)
        let existing: String?
        if FileManager.default.fileExists(atPath: path) {
            do { existing = try String(contentsOfFile: path, encoding: .utf8) } catch {
                throw ConfigError("cannot read \(path): \(error.localizedDescription)")
            }
        } else {
            existing = nil
        }
        do { try AtomicFile.write(Data(checked.render(existing: existing).utf8), to: path) } catch {
            throw ConfigError(error.description)
        }
        checked.exists = true
        self = checked
    }

    // MARK: helpers

    /// Python `str.splitlines()`: `\n`, `\r\n`, `\r`, `\v`, `\f`, `\x1c`–`\x1e`, `\x85`, U+2028, U+2029.
    static let lineBreaks: Set<Unicode.Scalar> = ["\n", "\r", "\u{0B}", "\u{0C}", "\u{1C}", "\u{1D}", "\u{1E}", "\u{85}",
                                                 "\u{2028}", "\u{2029}"]

    static func splitLines(_ text: String) -> [String] {
        var lines: [String] = []
        var cur = ""
        var afterCR = false
        for s in text.unicodeScalars {
            if s == "\n" && afterCR {                  // `\r\n` is one separator
                afterCR = false
                continue
            }
            if lineBreaks.contains(s) {
                lines.append(cur); cur = ""; afterCR = s == "\r"
            } else {
                cur.unicodeScalars.append(s); afterCR = false
            }
        }
        if !cur.isEmpty { lines.append(cur) }
        return lines
    }

    /// Python `float()` (via `ShellConf.pythonNumber`), finite values only: inf/nan are refused on the Mac.
    static func parseDecimal(_ raw: String) -> Double? {
        ShellConf.pythonNumber(raw, fraction: true).flatMap { Double($0) }.flatMap { $0.isFinite ? $0 : nil }
    }

    /// Python `int()`. Values beyond Int (±9.2e18) are refused on the Mac (Python's ints have no limit).
    static func parseInt(_ raw: String) -> Int? {
        ShellConf.pythonNumber(raw, fraction: false).flatMap { Int($0) }
    }
}
