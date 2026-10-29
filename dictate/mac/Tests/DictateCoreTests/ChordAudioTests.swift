@testable import DictateCore
import Foundation
import Testing

@Suite("chords")
struct ChordTests {
    @Test func defaultsAreCtrlOptionDAndT() throws {
        let d = try Chord.parse(Chord.defaultDictate)
        #expect(d.mods == [.ctrl, .alt] && d.key == "D" && d.keyCode == 0x02)
        #expect(d.carbonModifiers == 0x1000 | 0x0800)
        #expect(try Chord.parse(Chord.defaultTranslate).keyCode == 0x11)
    }

    @Test func metaIsCommandAndDisplayUsesAppleOrder() throws {
        let c = try Chord.parse("Meta+Shift+Alt+Ctrl+K")
        #expect(c.display == "⌃⌥⇧⌘K")
        #expect(c.storage == "Meta+Shift+Alt+Ctrl+K", "storage keeps the Linux spelling as written")
        #expect(c.carbonModifiers == 0x1000 | 0x0800 | 0x0200 | 0x0100)
    }

    @Test func optionOnlyIsRefusedWithAReason() {
        for text in ["Alt+D", "Alt+Shift+D", "Shift+Alt+Space"] {
            do { _ = try Chord.parse(text); Issue.record("\(text) must be refused") } catch {
                #expect(error.description.contains("macOS 15"), "\(text): \(error)")
            }
            #expect((try? Chord.grammar(text)) != nil, "\(text) is still valid Linux grammar")
        }
        #expect(Chord.isValid("Ctrl+Alt+D") && Chord.isValid("Alt+Meta+D") && !Chord.isValid("Alt+D"))
    }

    @Test func soloKeysAndFunctionKeys() throws {
        #expect(try Chord.parse("F8").carbonModifiers == 0)
        #expect(try Chord.parse("Print").keyCode == 0x69)
        #expect(Chord.isSoloKey("F24") && Chord.isSoloKey("ScrollLock") && !Chord.isSoloKey("D"))
        #expect(!Chord.isFunctionKey("F") && !Chord.isFunctionKey("F100") && !Chord.isFunctionKey("Fx"))
    }

    @Test func everyKeyCodeIsUnique() {
        // Print/ScrollLock/Pause deliberately alias F13/F14/F15 (Apple keyboards).
        let aliases: Set<String> = ["Print", "ScrollLock", "Pause"]
        let codes = KeyCodes.table.filter { !aliases.contains($0.key) }.map(\.value)
        #expect(Set(codes).count == codes.count)
    }
}

@Suite("WAV, levels and silence")
struct AudioTests {
    @Test func wavHeaderAndSamples() {
        let d = WAV.encode(samples: [0, 1, -1, 32767, -32768])
        #expect(d.count == 44 + 10)
        #expect(String(decoding: d[0..<4], as: UTF8.self) == "RIFF")
        #expect(String(decoding: d[8..<16], as: UTF8.self) == "WAVEfmt ")
        #expect(String(decoding: d[36..<40], as: UTF8.self) == "data")
        func u32(_ o: Int) -> UInt32 { d[o..<o + 4].enumerated().reduce(0) { $0 | UInt32($1.element) << (8 * $1.offset) } }
        func u16(_ o: Int) -> UInt16 { UInt16(d[o]) | UInt16(d[o + 1]) << 8 }
        #expect(u32(4) == 36 + 10 && u32(16) == 16 && u16(20) == 1 && u16(22) == 1)
        #expect(u32(24) == 16_000 && u32(28) == 32_000 && u16(32) == 2 && u16(34) == 16 && u32(40) == 10)
        #expect(Array(d[44...]) == [0x00, 0x00, 0x01, 0x00, 0xFF, 0xFF, 0xFF, 0x7F, 0x00, 0x80])
        #expect(WAV.duration(of: WAV.encode(samples: Array(repeating: 0, count: 8000))) == 0.5)
        #expect(WAV.duration(of: Data()) == 0)
    }

    @Test func rmsMatchesLinux() {
        #expect(WAV.rms([Int16]()) == 0)
        #expect(WAV.rms([0, 0, 0] as [Int16]) == 0)
        #expect(WAV.rms([16384, -16384] as [Int16]) == 0.5)
        #expect(abs(WAV.rms([32767, -32767] as [Int16]) - 32767.0 / 32768.0) < 1e-12)
    }

    @Test func barHeights() {
        #expect(LevelMeter.barHeight(0) == 6 && LevelMeter.barHeight(-1) == 6)
        #expect(LevelMeter.barHeight(1) == 22 && LevelMeter.barHeight(0.5) == 22)
        #expect(LevelMeter.barHeight(0.05) == 6 + Int((16 * 0.3).rounded(.toNearestOrEven)))
        #expect(LevelMeter.heights([]) == [6, 6, 6, 6, 6])
        let loudThenQuiet: [Int16] = Array(repeating: 16384, count: 50) + Array(repeating: 0, count: 50)
        #expect(LevelMeter.heights(loudThenQuiet, bars: 2) == [22, 6])
        #expect(LevelMeter.heights([16384, 16384, 16384], bars: 5) == [22, 22, 22, 6, 6], "short input: missing bars are minimal")
    }

    /// `#expect` cannot call a mutating method: feed through this.
    func feed(_ t: inout SilenceTracker, _ now: Double, _ rms: Double) -> Bool { t.update(now: now, rms: rms) }

    @Test func silenceNeverFiresBeforeSpeech() {
        var t = SilenceTracker(threshold: 0.01, seconds: 2.5)
        var fired = false
        for i in 0..<100 { fired = fired || feed(&t, Double(i), 0.001) }
        #expect(!fired && !t.speechStarted && t.quietElapsed(now: 100) == nil)
    }

    @Test func silenceFiresOnceAfterSpeechAndQuiet() {
        var t = SilenceTracker(threshold: 0.01, seconds: 2.5)
        let steps: [(Double, Double, Bool)] = [
            (0, 0.2, false), (1, 0.0, false),                  // speech, then quiet starts at 1
            (3.4, 0.0, false), (3.45, 0.05, false),            // speech again: the wait restarts
            (4, 0.0, false), (6.4, 0.0, false), (6.5, 0.0, true), (9, 0.0, false),
        ]
        for (i, (now, rms, expected)) in steps.enumerated() {
            let got = feed(&t, now, rms)
            #expect(got == expected, "step \(i) at \(now)")
            if i == 1 { #expect(t.quietElapsed(now: 2.0) == 1.0) }
            if i == 3 { #expect(t.quietElapsed(now: 4) == nil) }
        }
        #expect(t.fired && t.quietElapsed(now: 100) == 2.5, "fires once; capped at seconds")
        t.reset()
        #expect(!t.fired && !t.speechStarted)
    }

    @Test func silenceZeroSecondsMeansNever() {
        var t = SilenceTracker(threshold: 0.01, seconds: 0)
        var fired = feed(&t, 0, 0.5)
        for i in 1..<50 { fired = fired || feed(&t, Double(i), 0) }
        #expect(!fired)
    }
}

@Suite("translate targets, shortcuts.json, log")
struct MiscTests {
    @Test func targetsMatchLinux() {
        #expect(TranslateTargets.codes.count == 26 && TranslateTargets.codes.first == "en")
        #expect(Set(TranslateTargets.codes) == Set(TranslateTargets.names.keys))
        let ordered = TranslateTargets.ordered
        #expect(ordered.first?.code == "en" && ordered.count == 26)
        let rest = ordered.dropFirst().map(\.name)
        #expect(rest == rest.sorted())
        #expect(TranslateTargets.normalise(" AR ") == "ar" && TranslateTargets.normalise("xx") == "en")
        #expect(TranslateTargets.name("zz") == "English" && TranslateTargets.displayName("zz") == "ZZ")
        #expect(!TranslateTargets.usesTextModel("en") && TranslateTargets.usesTextModel("ar"))
    }

    @Test func shortcutsStateDefaultsAndParsing() {
        let none = ShortcutsState.parse(Data("garbage".utf8))
        #expect(none == ShortcutsState() && none.mode == .toggle)
        #expect(none.chord(.dictate).display == "⌃⌥D" && none.chord(.translate).display == "⌃⌥T")
        let s = ShortcutsState.parse(Data(#"{"mode": "HOLD", "requested": "bogus", "chords": {"dictate": "Ctrl+Meta+D", "translate": "Alt+T", "x": 3, "y": "  "}, "hold_available": 1, "written_at": 1761700000.5}"#.utf8))
        #expect(s.mode == .hold && s.requested == .hold && s.holdAvailable && s.writtenAt == 1761700000.5)
        #expect(s.chords == ["dictate": "Ctrl+Meta+D", "translate": "Alt+T"])
        #expect(s.chord(.dictate).display == "⌃⌘D")
        #expect(s.chord(.translate).display == "⌃⌥T", "an ⌥-only chord falls back to the Mac default")
        let s2 = ShortcutsState.parse(Data(#"{"mode": "toggle", "requested": "hold", "hold_available": false}"#.utf8))
        #expect(s2.mode == .toggle && s2.requested == .hold && !s2.holdAvailable)
        #expect(ShortcutsState.load(path: "/nonexistent/shortcuts.json") == ShortcutsState())
    }

    @Test func logScrubsThePasswordAndIsPrivate() throws {
        #expect(DictateLog.scrub("Bearer hunter2 sent", secret: "hunter2") == "Bearer *** sent")
        #expect(DictateLog.scrub("nothing", secret: "") == "nothing")
        let s = Scratch(); defer { s.cleanup() }
        let p = s.dir + "/state/dictate.log"
        DictateLog.append("first hunter2", secret: "hunter2", path: p)
        DictateLog.append("second", path: p)
        let text = try String(contentsOfFile: p, encoding: .utf8)
        #expect(text.components(separatedBy: "\n").count == 3 && text.contains("first ***") && !text.contains("hunter2"))
        let mode = (try FileManager.default.attributesOfItem(atPath: p)[.posixPermissions] as! NSNumber).intValue
        #expect(mode == 0o600)
    }
}
