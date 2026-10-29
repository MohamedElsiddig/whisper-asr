@testable import DictateCore
import Foundation
import Testing

@Suite("dictate.conf load and save")
struct ConfigTests {
    @Test func missingFileGivesDefaults() throws {
        let s = Scratch(); defer { s.cleanup() }
        let c = try DictateConfig.load(path: s.path("nope.conf"))
        #expect(!c.exists)
        #expect(c == DictateConfig())
        #expect(c.appURL == "http://127.0.0.1:9000" && c.model == "large-v3-turbo" && c.maxSeconds == 300)
        #expect(c.restoreClipboard && c.launchAtLogin && c.micDevice.isEmpty)
    }

    @Test(arguments: [0o644, 0o640, 0o604, 0o660, 0o666])
    func groupOrWorldAccessibleIsRefused(mode: Int) {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("MODEL=large-v3\n", mode: mode)
        #expect(throws: ConfigError.self) { try DictateConfig.load(path: p) }
        do { _ = try DictateConfig.load(path: p) } catch {
            #expect(error.description.contains("chmod 600"))
        }
    }

    @Test(arguments: [0o600, 0o400])
    func ownerOnlyIsAccepted(mode: Int) throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("MODEL=large-v3\n", mode: mode)
        #expect(try DictateConfig.load(path: p).model == "large-v3")
    }

    @Test func symlinkModeIsTheTargets() throws {
        let s = Scratch(); defer { s.cleanup() }
        s.write("MODEL=large-v3\n", name: "real.conf", mode: 0o644)
        try FileManager.default.createSymbolicLink(atPath: s.path(), withDestinationPath: s.path("real.conf"))
        #expect(throws: ConfigError.self) { try DictateConfig.load(path: s.path()) }
    }

    /// The spike's owner-tested sample keeps loading the same way.
    @Test func spikeSample() throws {
        let c = try DictateConfig.parse(text: """
            # sample dictate.conf (shared keys + Linux-only keys + an unknown key)
            APP_URL=http://127.0.0.1:9000/   # trailing slash and a comment
            PASSWORD='s3cr#t pass'
            MODEL="large-v3"
            LANGUAGE=AR
            TRANSLATE_TARGET=fr
            AUTO_STOP_SILENCE=off
            SILENCE_SEC=1.5
            SILENCE_RMS=0.02
            MAX_SECONDS=120
            SHOW_MIC_BUBBLE=no
            PASTE_PORTAL=off
            PASTE_CHORD=shift+insert
            SOMETHING_ELSE=kept-but-ignored
            export MIC_DEVICE=BuiltInMicrophoneDevice
            RESTORE_CLIPBOARD=off
            LAUNCH_AT_LOGIN=off
            """)
        #expect(c.appURL == "http://127.0.0.1:9000")
        #expect(c.password == "s3cr#t pass")
        #expect(c.model == "large-v3" && c.language == "ar" && c.translateTarget == "fr")
        #expect(!c.autoStopSilence && c.silenceSec == 1.5 && c.silenceRMS == 0.02 && c.maxSeconds == 120)
        #expect(!c.showMicBubble && c.micDevice == "BuiltInMicrophoneDevice" && !c.restoreClipboard && !c.launchAtLogin)
        #expect(c.exists)
    }

    @Test func bothExampleFilesLoad() throws {
        let linux = try String(contentsOfFile: TestData.dir + "/../linux/dictate.conf.example", encoding: .utf8)
        let l = try DictateConfig.parse(text: linux)
        #expect(l.appURL == "http://127.0.0.1:8010" && l.model == "large-v3-turbo" && l.silenceRMS == 0.01)
        let mac = try String(contentsOfFile: TestData.dir + "/../mac/dictate.conf.example", encoding: .utf8)
        var m = try DictateConfig.parse(text: mac)
        #expect(m.appURL == "http://127.0.0.1:9000" && m.micDevice.isEmpty && m.restoreClipboard && m.launchAtLogin)
        m.exists = false
        #expect(m == DictateConfig(), "the Mac example documents the defaults")
    }

    @Test func newFileGetsHeaderAllOwnedKeysAndNoLinuxKeys() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.dir + "/sub/dir/dictate.conf"
        var c = DictateConfig()
        c.password = "pa ss"
        try c.save(path: p)
        #expect(c.exists)
        let text = try String(contentsOfFile: p, encoding: .utf8)
        #expect(text.hasPrefix("# Whisper Dictate — macOS."))
        for key in DictateConfig.ownedKeys { #expect(text.contains("\n\(key)="), "\(key)") }
        for key in DictateConfig.linuxKeys { #expect(!text.contains(key), "\(key) must never be added by the Mac") }
        #expect(text.contains("PASSWORD='pa ss'\n"))
        let attrs = try FileManager.default.attributesOfItem(atPath: p)
        #expect((attrs[.posixPermissions] as! NSNumber).intValue == 0o600)
        let dirAttrs = try FileManager.default.attributesOfItem(atPath: s.dir + "/sub/dir")
        #expect((dirAttrs[.posixPermissions] as! NSNumber).intValue == 0o700)
        #expect(try DictateConfig.load(path: p) == c)
    }

    @Test func saveKeepsForeignLinesAndRewritesEveryCopy() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("""
            # top comment
            PASTE_PORTAL=bogus-value   # Linux decides what this means
            MODEL=one
            UNKNOWN_KEY='x y'
            export MODEL=two

            weird line without equals
            """)
        var c = try DictateConfig.load(path: p)
        #expect(c.model == "two")
        c.model = "large-v3"
        try c.save(path: p)
        let lines = try String(contentsOfFile: p, encoding: .utf8).components(separatedBy: "\n")
        #expect(lines[0] == "# top comment")
        #expect(lines[1] == "PASTE_PORTAL=bogus-value   # Linux decides what this means")
        #expect(lines[2] == "MODEL=large-v3")
        #expect(lines[3] == "UNKNOWN_KEY='x y'")
        #expect(lines[4] == "MODEL=large-v3", "export form rewritten like Linux does")
        #expect(lines[5] == "")
        #expect(lines[6] == "weird line without equals")
        #expect(lines[7] == "", "one blank line before appended keys")
        #expect(lines[8] == "APP_URL=http://127.0.0.1:9000")
        #expect(lines.last == "", "ends with one newline")
        #expect(!lines.contains("PASTE_CHORD=ctrl+v"))
    }

    @Test func invalidValuesAreNotWritten() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("MODEL=large-v3\n")
        var c = try DictateConfig.load(path: p)
        c.appURL = "ftp://nope"
        #expect(throws: ConfigError.self) { try c.save(path: p) }
        c.appURL = "http://127.0.0.1:9000"
        c.silenceRMS = 0
        #expect(throws: ConfigError.self) { try c.save(path: p) }
        #expect(try String(contentsOfFile: p, encoding: .utf8) == "MODEL=large-v3\n")
    }

    @Test func lineBreaksAndNULAreRefusedBeforeAnythingIsWritten() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("MODEL=large-v3\n")
        let bad: [(String, WritableKeyPath<DictateConfig, String>)] = [
            ("APP_URL", \.appURL), ("PASSWORD", \.password), ("MODEL", \.model), ("MIC_DEVICE", \.micDevice)]
        for (key, path) in bad {
            for junk in ["\n", "\r", "\0"] {
                var c = try DictateConfig.load(path: p)
                c[keyPath: path] = (key == "APP_URL" ? "http://127.0.0.1:9000" : "x") + junk + "INJECTED=1"
                do { try c.save(path: p); Issue.record("\(key) with \(junk.debugDescription) was saved") } catch {
                    #expect(error.description == "\(key) in \(p) must not contain a line break or a NUL character")
                }
            }
        }
        #expect(try String(contentsOfFile: p, encoding: .utf8) == "MODEL=large-v3\n")
    }

    @Test func strictDecimals() {
        #expect(DictateConfig.parseDecimal(" 2.5 ") == 2.5 && DictateConfig.parseDecimal("-1e-2") == -0.01)
        #expect(DictateConfig.parseDecimal(".5") == 0.5 && DictateConfig.parseDecimal("5.") == 5)
        #expect(DictateConfig.parseDecimal("1_0.2_5") == 10.25 && DictateConfig.parseDecimal("1e1_0") == 1e10)
        #expect(DictateConfig.parseDecimal("٢.٥") == 2.5 && DictateConfig.parseDecimal("\u{A0}3\u{2003}") == 3)
        for bad in ["", ".", "e3", "1e", "1e+", "0x10", "0x1p3", "1__0", "_1", "1_", "1_.5", "inf", "nan", "infinity",
                    "1.2.3", "1 2", "+", "1e999"] {
            #expect(DictateConfig.parseDecimal(bad) == nil, "\(bad)")
        }
        #expect(DictateConfig.parseInt(" +30 ") == 30 && DictateConfig.parseInt("-0") == 0)
        #expect(DictateConfig.parseInt("1_0") == 10 && DictateConfig.parseInt("٣٠") == 30)
        #expect(DictateConfig.parseInt("9223372036854775807") == Int.max)
        for bad in ["", "+", "1__0", "_1", "1e3", "3.0", "0x1F", "99999999999999999999999"] {
            #expect(DictateConfig.parseInt(bad) == nil, "\(bad)")
        }
    }

    @Test func saveNormalisesAndLeavesNoTempFiles() throws {
        let s = Scratch(); defer { s.cleanup() }
        let p = s.write("APP_URL=http://127.0.0.1:9000///\r\nLANGUAGE=EN\r\n")
        var c = try DictateConfig.load(path: p)
        c.translateTarget = "XX"
        try c.save(path: p)
        #expect(c.translateTarget == "en" && c.appURL == "http://127.0.0.1:9000" && c.language == "en")
        let text = try String(contentsOfFile: p, encoding: .utf8)
        #expect(!text.contains("\r"))
        #expect(try FileManager.default.contentsOfDirectory(atPath: s.dir) == ["dictate.conf"])
    }

    @Test func passwordsSurviveQuoting() throws {
        let s = Scratch(); defer { s.cleanup() }
        for pw in ["", "simple", "with space", "it's", "a\"b", "#hash", "$HOME", "back\\slash", "كلمة سر", "tab\there"] {
            var c = DictateConfig()
            c.password = pw
            try c.save(path: s.path())
            #expect(try DictateConfig.load(path: s.path()).password == pw, "password \(pw)")
        }
    }

    @Test func endpointAndValidateDefaults() throws {
        var c = DictateConfig()
        #expect(c.endpoint(translate: false) == "/v1/audio/transcriptions")
        #expect(c.endpoint(translate: true) == "/v1/audio/translations")
        c.language = ""
        try c.validate()
        #expect(c.language == "auto")
        c.maxSeconds = -1
        #expect(throws: ConfigError.self) { try c.validate() }
    }

    @Test func pathsFollowXDGLikeLinux() {
        #expect(DictatePaths.config.hasSuffix("/whisper-asr/dictate.conf"))
        #expect(DictatePaths.log.hasSuffix("/whisper-asr/dictate.log"))
        #expect(DictatePaths.shortcuts.hasSuffix("/whisper-asr/shortcuts.json"))
        #expect(DictatePaths.permissions.hasSuffix("/whisper-asr/permissions.json"))
    }
}
