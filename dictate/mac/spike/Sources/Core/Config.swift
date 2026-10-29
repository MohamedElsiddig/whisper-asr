// Whisper Dictate (macOS spike) — dictate.conf reader. Pure Foundation, mirrors dictate/linux/dictate_core.py
// `Config.load` + `shell_value`: shell-quoted KEY=value lines, mode must be 0600 (no group/world bits),
// Linux-only keys (PASTE_PORTAL, PASTE_CHORD) and unknown keys are ignored on read.
import Foundation

struct ConfigError: Error, CustomStringConvertible {
    let description: String
}

struct DictateConfig: Equatable {
    // Mac default is the Mac app's port (9000); Linux's default is 8010. The installer writes APP_URL anyway.
    var appURL = "http://127.0.0.1:9000"
    var password = ""
    var model = "large-v3-turbo"
    var language = "auto"
    var maxSeconds = 300
    var translateTarget = "en"
    var autoStopSilence = true
    var silenceSec = 2.5
    var silenceRMS = 0.01
    var showMicBubble = true
    // Mac-only keys (per machine).
    var micDevice = ""            // CoreAudio device UID; empty = system default
    var restoreClipboard = true
    var exists = false

    static let sharedKeys = ["APP_URL", "PASSWORD", "MODEL", "LANGUAGE", "MAX_SECONDS", "TRANSLATE_TARGET",
                             "AUTO_STOP_SILENCE", "SILENCE_SEC", "SILENCE_RMS", "SHOW_MIC_BUBBLE"]
    static let macKeys = ["MIC_DEVICE", "RESTORE_CLIPBOARD"]
    static let translateTargets = ["en", "ar", "fr", "es", "de", "it", "pt", "nl", "tr", "ru", "uk", "pl", "fa",
                                   "ur", "hi", "zh", "ja", "ko", "he", "sv", "id", "cs", "ro", "el", "vi", "th"]

    static var defaultPath: String {
        let base = ProcessInfo.processInfo.environment["XDG_CONFIG_HOME"].flatMap { $0.isEmpty ? nil : $0 }
            ?? (NSHomeDirectory() + "/.config")
        return base + "/whisper-asr/dictate.conf"
    }

    func endpoint(translate: Bool) -> String {
        translate ? "/v1/audio/translations" : "/v1/audio/transcriptions"
    }

    /// Read `path`. A missing file gives the defaults (`exists == false`); a group/world-accessible file is refused.
    static func load(path: String = defaultPath) throws -> DictateConfig {
        let fm = FileManager.default
        guard fm.fileExists(atPath: path) else { return DictateConfig() }
        let attrs: [FileAttributeKey: Any]
        do { attrs = try fm.attributesOfItem(atPath: path) } catch {
            throw ConfigError(description: "cannot read the mode of \(path): \(error.localizedDescription)")
        }
        let mode = (attrs[.posixPermissions] as? NSNumber)?.intValue ?? 0o777
        if mode & 0o077 != 0 {
            throw ConfigError(description: "config \(path) is group/world accessible (mode \(String(mode, radix: 8))) — run: chmod 600 \(path)")
        }
        let text: String
        do { text = try String(contentsOfFile: path, encoding: .utf8) } catch {
            throw ConfigError(description: "cannot read \(path): \(error.localizedDescription)")
        }
        return try parse(text: text, path: path)
    }

    static func parse(text: String, path: String = defaultPath) throws -> DictateConfig {
        var values: [String: String] = [:]
        let known = Set(sharedKeys + macKeys)
        for line in text.components(separatedBy: "\n") {
            guard let (key, raw) = splitAssignment(line), known.contains(key) else { continue }
            values[key] = shellValue(raw)
        }
        var cfg = DictateConfig()
        cfg.exists = true
        if let v = values["APP_URL"] { cfg.appURL = v }
        if let v = values["PASSWORD"] { cfg.password = v }
        if let v = values["MODEL"] { cfg.model = v }
        if let v = values["LANGUAGE"] { cfg.language = v }
        if let v = values["TRANSLATE_TARGET"] { cfg.translateTarget = v }
        if let v = values["MIC_DEVICE"] { cfg.micDevice = v }
        cfg.autoStopSilence = parseBool(values["AUTO_STOP_SILENCE"], default: true)
        cfg.showMicBubble = parseBool(values["SHOW_MIC_BUBBLE"], default: true)
        cfg.restoreClipboard = parseBool(values["RESTORE_CLIPBOARD"], default: true)

        cfg.appURL = cfg.appURL.trimmingCharacters(in: .whitespaces)
        guard cfg.appURL.hasPrefix("http://") || cfg.appURL.hasPrefix("https://") else {
            throw ConfigError(description: "APP_URL in \(path) must start with http:// or https://")
        }
        while cfg.appURL.hasSuffix("/") { cfg.appURL.removeLast() }
        cfg.model = cfg.model.trimmingCharacters(in: .whitespaces)
        guard !cfg.model.isEmpty else { throw ConfigError(description: "MODEL in \(path) must not be empty") }
        cfg.language = cfg.language.trimmingCharacters(in: .whitespaces).lowercased()
        if cfg.language.isEmpty { cfg.language = "auto" }
        guard cfg.language.allSatisfy({ $0 >= "a" && $0 <= "z" }) else {
            throw ConfigError(description: "LANGUAGE in \(path) must be a language code or auto")
        }
        if let raw = values["MAX_SECONDS"] {
            guard let n = Int(raw.trimmingCharacters(in: .whitespaces)) else {
                throw ConfigError(description: "MAX_SECONDS in \(path) must be a number of seconds (0 = no limit)")
            }
            guard n >= 0 else { throw ConfigError(description: "MAX_SECONDS in \(path) must not be negative") }
            cfg.maxSeconds = n
        }
        let target = cfg.translateTarget.trimmingCharacters(in: .whitespaces).lowercased()
        cfg.translateTarget = translateTargets.contains(target) ? target : "en"   // never block dictation
        if let raw = values["SILENCE_SEC"] {
            guard let s = Double(raw.trimmingCharacters(in: .whitespaces)), s.isFinite else {
                throw ConfigError(description: "SILENCE_SEC in \(path) must be a number of seconds (0 = never stop)")
            }
            guard s >= 0 else { throw ConfigError(description: "SILENCE_SEC in \(path) must not be negative") }
            cfg.silenceSec = s
        }
        if let raw = values["SILENCE_RMS"] {
            guard let r = Double(raw.trimmingCharacters(in: .whitespaces)), r.isFinite else {
                throw ConfigError(description: "SILENCE_RMS in \(path) must be a level between 0 and 1")
            }
            guard r > 0 && r <= 1 else {
                throw ConfigError(description: "SILENCE_RMS in \(path) must be above 0 and at most 1")
            }
            cfg.silenceRMS = r
        }
        return cfg
    }

    // MARK: shell helpers (same rules as dictate_core.py)

    /// `KEY=value` (optionally prefixed by `export`), or nil for comments/blank/other lines.
    static func splitAssignment(_ line: String) -> (String, String)? {
        var s = Substring(line)
        while let c = s.first, c == " " || c == "\t" { s.removeFirst() }
        if s.hasPrefix("export ") || s.hasPrefix("export\t") {
            s = s.dropFirst(6)
            while let c = s.first, c == " " || c == "\t" { s.removeFirst() }
        }
        guard let eq = s.firstIndex(of: "=") else { return nil }
        let key = s[..<eq]
        guard let first = key.first, first == "_" || first.isASCII && first.isLetter,
              key.allSatisfy({ $0 == "_" || ($0.isASCII && ($0.isLetter || $0.isNumber)) }) else { return nil }
        return (String(key), String(s[s.index(after: eq)...]))
    }

    /// Drop a `#` comment only where the shell would: at the start of a word, outside quotes.
    static func stripComment(_ raw: String) -> String {
        var quote: Character? = nil
        var prev: Character? = nil
        var out = ""
        for c in raw {
            if let q = quote {
                if c == q { quote = nil }
            } else if c == "'" || c == "\"" {
                quote = c
            } else if c == "#" && (prev == nil || prev == " " || prev == "\t") {
                return out
            }
            out.append(c)
            prev = c
        }
        return out
    }

    /// The value a POSIX shell would assign: shlex-style word split, words joined by one space.
    /// An unterminated quote returns the stripped text unchanged (as the Python port does).
    static func shellValue(_ raw: String) -> String {
        let text = stripComment(raw).trimmingCharacters(in: .whitespaces)
        if text.isEmpty { return "" }
        var words: [String] = []
        var cur = ""
        var inWord = false
        var i = text.startIndex
        while i < text.endIndex {
            let c = text[i]
            if c == "'" {
                inWord = true
                guard let end = text[text.index(after: i)...].firstIndex(of: "'") else { return text }
                cur += text[text.index(after: i)..<end]
                i = text.index(after: end)
                continue
            }
            if c == "\"" {
                inWord = true
                var j = text.index(after: i)
                var closed = false
                while j < text.endIndex {
                    let d = text[j]
                    if d == "\"" { closed = true; break }
                    if d == "\\", text.index(after: j) < text.endIndex, "\\\"$`".contains(text[text.index(after: j)]) {
                        j = text.index(after: j)
                        cur.append(text[j])
                    } else {
                        cur.append(d)
                    }
                    j = text.index(after: j)
                }
                guard closed else { return text }
                i = text.index(after: j)
                continue
            }
            if c == "\\" {
                let n = text.index(after: i)
                guard n < text.endIndex else { return text }
                cur.append(text[n]); inWord = true
                i = text.index(after: n)
                continue
            }
            if c == " " || c == "\t" {
                if inWord { words.append(cur); cur = ""; inWord = false }
            } else {
                cur.append(c); inWord = true
            }
            i = text.index(after: i)
        }
        if inWord { words.append(cur) }
        return words.joined(separator: " ")
    }

    static func parseBool(_ raw: String?, default def: Bool) -> Bool {
        let t = (raw ?? "").trimmingCharacters(in: .whitespaces).lowercased()
        if ["1", "true", "yes", "on", "y", "enabled"].contains(t) { return true }
        if ["0", "false", "no", "off", "n", "disabled"].contains(t) { return false }
        return def
    }
}
