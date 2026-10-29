// Whisper Dictate (macOS) — the dictate.conf line format, ported from dictate/linux/dictate_core.py
// (`_ASSIGN_RE`, `_strip_shell_comment`, `shell_value` = shlex.split in POSIX mode, `shell_quote`,
// `parse_bool`, `bool_value`, and the `:g` float spelling of `Config.save`). The shared vectors in
// dictate/testdata/conf.json run against this file and the Python one, so the two cannot drift.
import Foundation

public enum ShellConf {
    /// `KEY=value` (optionally after `export`), or nil for comments, blank lines and anything else.
    /// Same as `^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$`.
    public static func splitAssignment(_ line: String) -> (key: String, raw: String)? {
        var s = Substring(line)
        func dropSpace() { while let c = s.first, isSpace(c) { s.removeFirst() } }
        dropSpace()
        if s.hasPrefix("export"), let after = s.dropFirst(6).first, isSpace(after) {
            s = s.dropFirst(6)
            dropSpace()
        }
        guard let eq = s.firstIndex(of: "=") else { return nil }
        let key = s[..<eq]
        guard let first = key.first, first == "_" || isASCIILetter(first),
              key.allSatisfy({ $0 == "_" || isASCIILetter($0) || ($0.isASCII && $0.isNumber) }) else { return nil }
        return (String(key), String(s[s.index(after: eq)...]))
    }

    /// Drop a `#` comment only where the shell would: at the start of a word, outside quotes.
    public static func stripComment(_ raw: String) -> String {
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

    /// The value a POSIX shell would assign, the way the Linux app reads it: `shlex.split` (POSIX mode)
    /// joined by one space. Inside double quotes a backslash escapes only `"` and `\` (shlex, not sh).
    /// An unterminated quote or a trailing backslash returns the stripped text unchanged (shlex raises).
    public static func value(_ raw: String) -> String {
        let text = trimPython(stripComment(raw))
        if text.isEmpty { return "" }
        let chars = Array(text)
        var words: [String] = []
        var cur = ""
        var inWord = false
        var i = 0
        while i < chars.count {
            let c = chars[i]
            switch c {
            case "'":
                inWord = true
                guard let end = chars[(i + 1)...].firstIndex(of: "'") else { return text }
                cur.append(contentsOf: chars[(i + 1)..<end])
                i = end + 1
            case "\"":
                inWord = true
                var j = i + 1
                var closed = false
                while j < chars.count {
                    let d = chars[j]
                    if d == "\"" { closed = true; break }
                    if d == "\\", j + 1 < chars.count, chars[j + 1] == "\"" || chars[j + 1] == "\\" {
                        cur.append(chars[j + 1])
                        j += 2
                        continue
                    }
                    cur.append(d)
                    j += 1
                }
                guard closed else { return text }
                i = j + 1
            case "\\":
                guard i + 1 < chars.count else { return text }
                cur.append(chars[i + 1])
                inWord = true
                i += 2
            case " ", "\t", "\r", "\n":
                if inWord { words.append(cur); cur = ""; inWord = false }
                i += 1
            default:
                cur.append(c)
                inWord = true
                i += 1
            }
        }
        if inWord { words.append(cur) }
        return words.joined(separator: " ")
    }

    /// `shell_quote`: bare when every character is in `[A-Za-z0-9_@%+=:,./-]`, else single quotes.
    public static func quote(_ value: String) -> String {
        let safe = value.unicodeScalars.allSatisfy { u in
            (u.isASCII && (CharacterSet.alphanumerics.contains(u))) || "_@%+=:,./-".unicodeScalars.contains(u)
        }
        if safe { return value }
        return "'" + value.replacingOccurrences(of: "'", with: "'\\''") + "'"
    }

    static let trueWords: Set<String> = ["1", "true", "yes", "on", "y", "enabled"]
    static let falseWords: Set<String> = ["0", "false", "no", "off", "n", "disabled"]

    /// `on`/`1`/`true`/`yes` → true, `off`/`0`/`false`/`no` → false, empty/unknown → `default`.
    public static func parseBool(_ raw: String?, default def: Bool) -> Bool {
        let t = trimPython(raw ?? "").lowercased()
        if trueWords.contains(t) { return true }
        if falseWords.contains(t) { return false }
        return def
    }

    /// What a boolean is written as: `on` / `off`.
    public static func boolValue(_ flag: Bool) -> String { flag ? "on" : "off" }

    /// Python's `f"{x:g}"` (C `%g`): 2.5 → "2.5", 2.0 → "2", 0.01 → "0.01", 1e-05 → "1e-05".
    public static func formatG(_ x: Double) -> String { String(format: "%g", x) }

    /// Python's `str.isspace()` set (what `strip()`, `split()` and regex `\s` use on str).
    static let pythonWhitespace: Set<Unicode.Scalar> = {
        var set: Set<Unicode.Scalar> = ["\t", "\n", "\u{0B}", "\u{0C}", "\r", "\u{1C}", "\u{1D}", "\u{1E}", "\u{1F}", " ",
                                        "\u{85}", "\u{A0}", "\u{1680}", "\u{2028}", "\u{2029}", "\u{202F}", "\u{205F}",
                                        "\u{3000}"]
        for v in 0x2000...0x200A { set.insert(Unicode.Scalar(v)!) }
        return set
    }()

    /// Python's `str.strip()`.
    static func trimPython(_ s: String) -> String {
        let u = s.unicodeScalars
        guard let first = u.firstIndex(where: { !pythonWhitespace.contains($0) }),
              let last = u.lastIndex(where: { !pythonWhitespace.contains($0) }) else { return "" }
        return String(u[first...last])
    }

    static func isSpace(_ c: Character) -> Bool {
        c.unicodeScalars.count == 1 && pythonWhitespace.contains(c.unicodeScalars.first!) && c != "\n"
    }

    /// Python `int()` / `float()` on a str, normalised to ASCII for Swift's parser: surrounding whitespace,
    /// an optional sign, Unicode decimal digits with single `_` between digits (PEP 515); for a float also one
    /// `.` and an exponent. nil for anything Python refuses (hex, `1__0`, `_1`) and for inf/nan (refused on the
    /// Mac on purpose; pinned in dictate/testdata/conf.json).
    static func pythonNumber(_ raw: String, fraction: Bool) -> String? {
        let u = Array(trimPython(raw).unicodeScalars)
        var i = 0
        var out = ""
        func digitGroup() -> Bool {                     // digits, `_` only between two digits
            var n = 0
            while i < u.count {
                if let v = decimalValue(u[i]) { out.append(String(v)); n += 1; i += 1; continue }
                if u[i] == "_", n > 0, i + 1 < u.count, decimalValue(u[i + 1]) != nil { i += 1; continue }
                break
            }
            return n > 0
        }
        if i < u.count, u[i] == "+" || u[i] == "-" { out.append(Character(u[i])); i += 1 }
        let whole = digitGroup()
        var frac = false
        if fraction, i < u.count, u[i] == "." {
            if !whole { out.append("0") }
            out.append("."); i += 1
            frac = digitGroup()
            if !frac { out.append("0") }
        }
        guard whole || frac else { return nil }
        if fraction, i < u.count, u[i] == "e" || u[i] == "E" {
            out.append("e"); i += 1
            if i < u.count, u[i] == "+" || u[i] == "-" { out.append(Character(u[i])); i += 1 }
            guard digitGroup() else { return nil }
        }
        return i == u.count ? out : nil
    }

    static func decimalValue(_ u: Unicode.Scalar) -> Int? {
        guard u.properties.numericType == .decimal, let v = u.properties.numericValue else { return nil }
        return Int(v)
    }
    static func isASCIILetter(_ c: Character) -> Bool { c.isASCII && c.isLetter }
}
