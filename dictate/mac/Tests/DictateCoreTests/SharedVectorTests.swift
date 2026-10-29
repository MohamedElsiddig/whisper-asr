// The same vectors as dictate/linux/test_shared_vectors.py (dictate/testdata/*.json): if either parser
// changes behaviour, one of the two suites fails.
@testable import DictateCore
import Foundation
import Testing

@Suite("shared vectors (dictate/testdata)")
struct SharedVectorTests {
    let conf: [String: Any]
    let chords: [String: Any]

    init() throws {
        conf = try TestData.json("conf.json")
        chords = try TestData.json("chords.json")
    }

    func list(_ key: String, in d: [String: Any]) -> [[String: Any]] { d[key] as! [[String: Any]] }

    @Test func shellValues() {
        for v in list("shell_values", in: conf) {
            let raw = v["raw"] as! String
            #expect(ShellConf.value(raw) == v["value"] as! String, "raw: \(raw)")
        }
    }

    @Test func quoteAndBack() {
        for v in list("quote", in: conf) {
            let value = v["value"] as! String
            #expect(ShellConf.quote(value) == v["quoted"] as! String, "value: \(value)")
            #expect(ShellConf.value(ShellConf.quote(value)) == value, "round trip: \(value)")
        }
    }

    @Test func bools() {
        for v in list("bools", in: conf) {
            #expect(ShellConf.parseBool(v["raw"] as? String, default: v["default"] as! Bool) == v["value"] as! Bool,
                    "raw: \(v["raw"]!)")
        }
    }

    @Test func floats() {
        for v in list("floats", in: conf) {
            #expect(ShellConf.formatG((v["value"] as! NSNumber).doubleValue) == v["stored"] as! String)
        }
    }

    @Test func defaults() {
        let d = conf["defaults"] as! [String: Any]
        let stored = DictateConfig().storedValues
        for (k, v) in d["shared"] as! [String: String] { #expect(stored[k] == v, "\(k)") }
        for (k, v) in d["mac"] as! [String: String] { #expect(stored[k] == v, "\(k)") }
        #expect(stored["APP_URL"] == (d["app_url"] as! [String: String])["mac"])
    }

    @Test func files() {
        let scratch = Scratch()
        defer { scratch.cleanup() }
        for vec in list("files", in: conf) {
            let name = vec["name"] as! String
            let path = scratch.write(vec["text"] as! String)
            if let key = vec["error"] as? String {
                do {
                    _ = try DictateConfig.load(path: path)
                    Issue.record("\(name): expected a ConfigError about \(key)")
                } catch {
                    #expect(error.description.contains(key), "\(name): \(error.description)")
                }
                continue
            }
            do {
                let stored = try DictateConfig.load(path: path).storedValues
                for (k, v) in vec["expect"] as! [String: String] { #expect(stored[k] == v, "\(name): \(k)") }
                for (k, v) in (vec["mac"] as? [String: String]) ?? [:] { #expect(stored[k] == v, "\(name): \(k)") }
            } catch {
                Issue.record("\(name): \(error)")
            }
        }
    }

    /// The intended Linux/Mac differences, pinned: this is the Mac column.
    @Test func platformFiles() {
        let scratch = Scratch()
        defer { scratch.cleanup() }
        for vec in list("files", in: conf["platform_files"] as! [String: Any]) {
            let name = vec["name"] as! String
            let side = vec["mac"] as! [String: Any]
            let path = scratch.write(vec["text"] as! String)
            do {
                let stored = try DictateConfig.load(path: path).storedValues
                if let key = side["error"] as? String { Issue.record("\(name): expected a ConfigError about \(key)"); continue }
                for (k, v) in side["expect"] as! [String: String] { #expect(stored[k] == v, "\(name): \(k)") }
            } catch {
                if let key = side["error"] as? String {
                    #expect(error.description.contains(key), "\(name): \(error.description)")
                } else {
                    Issue.record("\(name): \(error)")
                }
            }
        }
    }

    /// Linux wrote conf-linux-saved.conf; the Mac loads it, applies its changes and must write exactly
    /// conf-mac-saved.conf (which the Linux suite reads back). `REGEN=1` rewrites the Mac fixture.
    @Test func roundTripThroughBothApps() throws {
        let rt = conf["roundtrip"] as! [String: Any]
        let scratch = Scratch()
        defer { scratch.cleanup() }
        let path = scratch.write(try TestData.text(rt["linux_saved"] as! String))
        var cfg = try DictateConfig.load(path: path)
        for (k, v) in rt["mac_changes"] as! [String: String] {
            switch k {
            case "MODEL": cfg.model = v
            case "MIC_DEVICE": cfg.micDevice = v
            case "RESTORE_CLIPBOARD": cfg.restoreClipboard = ShellConf.parseBool(v, default: true)
            default: Issue.record("unhandled change \(k)")
            }
        }
        try cfg.save(path: path)
        #expect(scratch.mode() == 0o600)
        let written = try String(contentsOfFile: path, encoding: .utf8)
        let fixture = TestData.dir + "/" + (rt["mac_saved"] as! String)
        if ProcessInfo.processInfo.environment["REGEN"] == "1" {
            try written.write(toFile: fixture, atomically: true, encoding: .utf8)
        }
        #expect(written == (try String(contentsOfFile: fixture, encoding: .utf8)))
        let lines = written.components(separatedBy: "\n")
        for kept in rt["kept_lines"] as! [String] { #expect(lines.contains(kept), "kept: \(kept)") }
        let reread = try DictateConfig.load(path: path).storedValues
        for (k, v) in rt["mac_saved_expect"] as! [String: String] { #expect(reread[k] == v, "\(k)") }
        for (k, v) in rt["mac_saved_mac"] as! [String: String] { #expect(reread[k] == v, "\(k)") }
        // Saving again changes nothing (idempotent).
        var again = try DictateConfig.load(path: path)
        try again.save(path: path)
        #expect(try String(contentsOfFile: path, encoding: .utf8) == written)
    }

    @Test func chordVectors() {
        for v in list("chords", in: chords) {
            let text = v["text"] as! String
            let linux = v["linux"] as? [String]
            let mac = v["mac"] as? String
            if let linux {
                #expect((try? Chord.grammar(text)) == linux, "grammar: \(text)")
            } else {
                #expect((try? Chord.grammar(text)) == nil, "grammar must refuse: \(text)")
            }
            if let mac {
                let c = try? Chord.parse(text)
                #expect(c?.display == mac, "display: \(text)")
                #expect(c?.storage == linux?.joined(separator: "+"), "storage: \(text)")
            } else {
                #expect((try? Chord.parse(text)) == nil, "mac must refuse: \(text)")
            }
        }
    }

    @Test func chordDefaults() throws {
        let d = (chords["defaults"] as! [String: Any])["mac"] as! [String: String]
        #expect(d["dictate"] == Chord.defaultDictate)
        #expect(d["translate"] == Chord.defaultTranslate)
        #expect(try Chord.parse(Chord.defaultDictate).display == "⌃⌥D")
        #expect(try Chord.parse(Chord.defaultTranslate).display == "⌃⌥T")
    }
}
