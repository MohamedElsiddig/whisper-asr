// #59 single-key shortcuts, the pure half: the storage spellings, the lone-key rules (held alone · tapped alone ·
// never inside a combo · repeats ignored), the 🌐 setting's wording, shortcuts.json with single keys, and the shared
// vectors in dictate/testdata/single-keys.json. No event tap, no TCC.
import DictateCore
import Foundation
import Testing

@Suite struct SingleKeySpellingTests {
    @Test func storageIsTrimmedAndCaseInsensitive() {
        #expect(SingleKey(storage: "RightMeta") == .rightMeta)
        #expect(SingleKey(storage: " rightmeta ") == .rightMeta)
        #expect(SingleKey(storage: "FN") == .fn)
        #expect(SingleKey(storage: "rightalt") == .rightAlt)
        #expect(SingleKey(storage: "Meta") == nil && SingleKey(storage: "LeftMeta") == nil && SingleKey(storage: "") == nil)
        #expect(SingleKey.allCases.map(\.storage) == ["RightMeta", "Fn", "RightAlt"], "Right ⌘ first (recommended)")
    }

    @Test func wordingMatchesTheSpec() {
        #expect(SingleKey.allCases.map(\.display) == ["Right ⌘", "Fn 🌐", "Right ⌥"])
        #expect(SingleKey.allCases.map(\.menuTitle) == ["Right Command", "Fn / Globe", "Right Option"])
        #expect(SingleKey.allCases.map(\.voiceOver) == ["Right Command", "Function (Globe)", "Right Option"])
        #expect(SingleKey.rightMeta.comboExample == "Right ⌘ + C still copies")
        #expect(SingleKey.fn.comboExample == "Fn + ↑ still pages up")
        #expect(SingleKey.rightAlt.comboExample == "Right ⌥ + E still types an accent")
        #expect(SingleKey.allCases.map(\.keyCode) == [0x36, 0x3F, 0x3D])
        #expect(SingleKey.conflictMessage(.rightMeta, takenBy: .dictate) == "Right ⌘ is already the Dictate key — pick another.")
        #expect(SingleKey.conflictMessage(.fn, takenBy: .translate) == "Fn 🌐 is already the Translate key — pick another.")
    }

    @Test func singleKeysAreNeverChords() {
        for k in SingleKey.allCases { #expect(!Chord.isValid(k.storage), "\(k.storage) must not parse as a chord") }
    }

    @Test func clashes() {
        let d = Shortcut.chord(try! Chord.parse("Ctrl+Alt+D"))
        #expect(Shortcut.single(.rightMeta).clashes(with: .single(.rightMeta)))
        #expect(!Shortcut.single(.rightMeta).clashes(with: .single(.rightAlt)))
        #expect(!Shortcut.single(.rightMeta).clashes(with: d) && !d.clashes(with: .single(.fn)))
        #expect(d.clashes(with: .chord(try! Chord.parse("alt+ctrl+d"))))
    }

    @Test func fnUsageWording() {
        #expect(FnUsage(0) == .doNothing && FnUsage(1) == .changeInputSource && FnUsage(2) == .emoji && FnUsage(3) == .dictation)
        #expect(FnUsage(nil) == .unknown && FnUsage(9) == .unknown)
        #expect(FnUsage.doNothing.warning == nil && FnUsage.doNothing.isDoNothing)
        #expect(FnUsage.emoji.warning == "macOS opens Emoji & Symbols on 🌐")
        #expect(FnUsage.changeInputSource.warning == "macOS changes the input source on 🌐")
        #expect(FnUsage.dictation.warning == "macOS starts its own Dictation on 🌐")
        #expect(FnUsage.unknown.warning != nil, "unknown = macOS's own default may act on 🌐")
        #expect(FnUsage.warningDetail == "Set “Press 🌐 key to” to Do Nothing, or both will happen.")
        #expect(FnUsage.okLine == "macOS 🌐 key is set to Do Nothing · works on Apple keyboards")
    }
}

/// The lone-key rules, event by event (CGEvent flags with the device bits, as macOS reports them).
@Suite struct LoneKeyDetectorTests {
    static func flags(_ k: SingleKey) -> UInt64 {
        switch k {
        case .rightMeta: return ModifierBits.command | ModifierBits.rightCommand
        case .rightAlt: return ModifierBits.option | ModifierBits.rightOption
        case .fn: return ModifierBits.secondaryFn
        }
    }
    func down(_ k: SingleKey, extra: UInt64 = 0) -> LoneKeyEvent { .flagsChanged(keyCode: k.keyCode, flags: Self.flags(k) | extra) }
    func up(_ k: SingleKey, extra: UInt64 = 0) -> LoneKeyEvent { .flagsChanged(keyCode: k.keyCode, flags: extra) }

    @Test(arguments: SingleKey.allCases) func aloneDownThenUp(_ k: SingleKey) {
        var d = LoneKeyDetector(key: k)
        #expect(d.handle(down(k), at: 10) == .pressedAlone)
        #expect(d.down && d.clean)
        guard case let .releasedAlone(h) = d.handle(up(k), at: 10.3) else { Issue.record("not released alone"); return }
        #expect(abs(h - 0.3) < 1e-9)
        #expect(!d.down && !d.clean)
    }

    @Test func heldForIsMeasured() {
        var d = LoneKeyDetector(key: .rightMeta)
        _ = d.handle(down(.rightMeta), at: 1.0)
        guard case let .releasedAlone(h) = d.handle(up(.rightMeta), at: 1.2) else { Issue.record("not released alone"); return }
        #expect(abs(h - 0.2) < 1e-9)
    }

    @Test func rightCommandPlusCIsACombo() {
        var d = LoneKeyDetector(key: .rightMeta)
        #expect(d.handle(down(.rightMeta), at: 0) == .pressedAlone)
        #expect(d.handle(.keyDown(keyCode: 8, isRepeat: false), at: 0.1) == .spoiled, "⌘C: the take is dropped")
        #expect(d.handle(.keyDown(keyCode: 8, isRepeat: true), at: 0.2) == .none, "spoiled once only")
        #expect(d.handle(up(.rightMeta), at: 0.3) == .none, "never a tap / never a stop of a take")
    }

    @Test func aClickWhileHeldIsACombo() {
        var d = LoneKeyDetector(key: .rightAlt)
        _ = d.handle(down(.rightAlt), at: 0)
        #expect(d.handle(.mouseDown, at: 0.1) == .spoiled)
        #expect(d.handle(up(.rightAlt), at: 0.2) == .none)
    }

    @Test func anotherModifierWhileHeldIsACombo() {
        var d = LoneKeyDetector(key: .rightMeta)
        _ = d.handle(down(.rightMeta), at: 0)
        // ⇧ goes down while Right ⌘ is held.
        #expect(d.handle(.flagsChanged(keyCode: 0x38, flags: Self.flags(.rightMeta) | ModifierBits.shift), at: 0.1) == .spoiled)
        #expect(d.handle(.flagsChanged(keyCode: 0x38, flags: Self.flags(.rightMeta)), at: 0.15) == .none)
        #expect(d.handle(up(.rightMeta), at: 0.2) == .none)
    }

    @Test func pressedWhileAnotherModifierIsHeldIsNotAlone() {
        var d = LoneKeyDetector(key: .rightMeta)
        // ⌃ held, then Right ⌘: a chord in the making, never a single-key start.
        #expect(d.handle(down(.rightMeta, extra: ModifierBits.control), at: 0) == .none)
        #expect(d.handle(up(.rightMeta, extra: ModifierBits.control), at: 0.1) == .none)
        // Left ⌘ held, then Right ⌘.
        var e = LoneKeyDetector(key: .rightMeta)
        #expect(e.handle(down(.rightMeta, extra: ModifierBits.leftCommand), at: 0) == .none)
        // Fn held, then Right ⌥.
        var f = LoneKeyDetector(key: .rightAlt)
        #expect(f.handle(down(.rightAlt, extra: ModifierBits.secondaryFn), at: 0) == .none)
    }

    @Test func leftCommandAloneIsNotRightCommand() {
        var d = LoneKeyDetector(key: .rightMeta)
        // Left ⌘ (0x37) down / up: another key, nothing to spoil (the key is not down).
        #expect(d.handle(.flagsChanged(keyCode: 0x37, flags: ModifierBits.command | ModifierBits.leftCommand), at: 0) == .none)
        #expect(d.handle(.flagsChanged(keyCode: 0x37, flags: 0), at: 0.1) == .none)
        #expect(!d.down)
    }

    @Test func capsLockDoesNotCountAsAnotherModifier() {
        var d = LoneKeyDetector(key: .rightMeta)
        let capsLock: UInt64 = 0x0001_0000
        #expect(d.handle(down(.rightMeta, extra: capsLock), at: 0) == .pressedAlone)
    }

    @Test func repeatedDownReportsAreIgnored() {
        var d = LoneKeyDetector(key: .fn)
        #expect(d.handle(down(.fn), at: 0) == .pressedAlone)
        #expect(d.handle(down(.fn), at: 0.05) == .none, "a duplicate down report is not a second press")
        #expect(d.handle(down(.fn), at: 0.6) == .none)
        #expect(d.clean, "and it does not spoil the hold")
        if case .releasedAlone = d.handle(up(.fn), at: 0.8) {} else { Issue.record("should be released alone") }
        #expect(d.handle(up(.fn), at: 0.9) == .none, "a duplicate up report too")
    }

    @Test func eventsWhileTheKeyIsUpDoNothing() {
        var d = LoneKeyDetector(key: .rightMeta)
        #expect(d.handle(.keyDown(keyCode: 8, isRepeat: false), at: 0) == .none)
        #expect(d.handle(.mouseDown, at: 0) == .none)
    }

    @Test func aResetForgetsAHeldKey() {
        var d = LoneKeyDetector(key: .rightMeta)
        _ = d.handle(down(.rightMeta), at: 0)
        #expect(d.handle(.reset, at: 0.1) == .none)
        #expect(!d.down && !d.clean)
        #expect(d.handle(up(.rightMeta), at: 0.2) == .none, "no release of a press it no longer trusts")
    }

    @Test func fnDetectorIgnoresCommandKeysOfItsOwn() {
        var d = LoneKeyDetector(key: .fn)
        #expect(d.handle(down(.fn, extra: ModifierBits.command), at: 0) == .none, "⌘ held: not alone")
    }
}

@Suite struct ShortcutsStateSingleKeyTests {
    func state(_ d: String, _ t: String) -> ShortcutsState { ShortcutsState().with(.dictate, chord: d).with(.translate, chord: t) }

    @Test func readsSingleKeysAndChords() {
        let s = state("RightMeta", "Ctrl+Alt+T")
        #expect(s.shortcut(.dictate) == .single(.rightMeta))
        #expect(s.shortcut(.translate) == .chord(try! Chord.parse("Ctrl+Alt+T")))
        #expect(s.usesSingleKey)
        #expect(!ShortcutsState().usesSingleKey, "chords only: no event tap")
        #expect(s.refusal(.dictate) == nil, "a single key is not logged as a refused chord")
    }

    @Test func sameSingleKeyOnBothFallsBackToTheTranslateDefault() {
        let s = state("RightMeta", "rightmeta")
        let r = s.resolvedShortcuts()
        #expect(r.dictate == .single(.rightMeta))
        #expect(r.translate == .chord(try! Chord.parse(Chord.defaultTranslate)))
        #expect(s.translateSingleConflict == "Right ⌘ is already the Dictate key — pick another.")
        #expect(state("RightMeta", "RightAlt").translateSingleConflict == nil)
    }

    @Test func translateSingleKeyAloneStillNeedsTheTap() {
        let s = state("Ctrl+Alt+D", "RightAlt")
        #expect(s.usesSingleKey && s.resolvedShortcuts().translate == .single(.rightAlt))
    }

    @Test func singleKeysAreWrittenInTheirStorageSpelling() throws {
        let dir = NSTemporaryDirectory() + "dictate-59-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/shortcuts.json"
        let s = state("fn", "RightAlt").with(mode: .hold)
        try s.save(path: path)
        let json = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path))) as! [String: Any]
        let chords = json["chords"] as! [String: String]
        #expect(chords == ["dictate": "Fn", "translate": "RightAlt", "edit": Chord.defaultEdit,
                           "assistant": Chord.defaultAssistant])     // P8.1 items 3 and 4: always written
        #expect(json["mode"] as? String == "hold")
        let back = ShortcutsState.load(path: path)
        #expect(back.shortcut(.dictate) == .single(.fn) && back.shortcut(.translate) == .single(.rightAlt))
    }

    @Test func restoreDefaultsClearsTheSingleKey() {
        let s = state("RightMeta", "RightAlt")
        let reset = s.with(.dictate, chord: Chord.defaultDictate).with(.translate, chord: Chord.defaultTranslate)
        #expect(!reset.usesSingleKey)
    }
}

@Suite("shared vectors (dictate/testdata/single-keys.json)") struct SingleKeyVectorTests {
    let v = try! TestData.json("single-keys.json")

    @Test func keys() {
        for k in v["keys"] as! [[String: Any]] {
            let text = k["text"] as! String
            let key = SingleKey(storage: text)
            #expect(key?.display == k["mac"] as? String, "\(text)")
            #expect(key?.voiceOver == k["mac_voiceover"] as? String, "\(text)")
            #expect(key.map { Int($0.keyCode) } == k["mac_keycode"] as? Int, "\(text)")
        }
        #expect((v["keys"] as! [[String: Any]]).count == SingleKey.allCases.count, "every Mac single key has a vector")
    }

    @Test func spellings() {
        for s in v["spellings"] as! [[String: Any]] {
            let text = s["text"] as! String
            #expect(SingleKey(storage: text)?.storage == s["single"] as? String, "'\(text)'")
        }
    }

    @Test func files() {
        for f in v["files"] as! [[String: Any]] {
            let chords = f["chords"] as! [String: String]
            let mac = f["mac"] as! [String: Any]
            let s = ShortcutsState().with(.dictate, chord: chords["dictate"]!).with(.translate, chord: chords["translate"]!)
            let r = s.resolvedShortcuts()
            #expect(r.dictate.display == mac["dictate"] as? String, "\(chords)")
            #expect(r.translate?.display == mac["translate"] as? String, "\(chords)")
            #expect(s.translateSingleConflict == mac["conflict"] as? String, "\(chords)")
        }
    }

    @Test func written() throws {
        for w in v["written"] as! [[String: Any]] {
            let s = ShortcutsState().with(.dictate, chord: w["set"] as! String)
            #expect(s.shortcut(.dictate).storage == w["stored"] as? String)
        }
    }
}

/// #59 fix round S6 + W2: keyboards without device bits, and seeding after a reset.
@Suite struct LoneKeyFallbackTests {
    @Test(arguments: [(SingleKey.rightMeta, ModifierBits.command), (.rightAlt, ModifierBits.option)])
    func noDeviceBitsFallsBackToTheGenericBit(_ k: SingleKey, _ generic: UInt64) {
        var d = LoneKeyDetector(key: k)
        #expect(d.handle(.flagsChanged(keyCode: k.keyCode, flags: generic), at: 0) == .pressedAlone)
        #expect(d.handle(.flagsChanged(keyCode: k.keyCode, flags: generic), at: 0.1) == .none, "a duplicate is still ignored")
        guard case .releasedAlone = d.handle(.flagsChanged(keyCode: k.keyCode, flags: 0), at: 0.2) else {
            Issue.record("released alone"); return
        }
    }

    @Test func deviceBitsStillDecideLeftAndRight() {
        var d = LoneKeyDetector(key: .rightMeta)
        // Right ⌘ released while left ⌘ is still held: the device bits say right is up (no generic fallback).
        _ = d.handle(.flagsChanged(keyCode: 0x36, flags: ModifierBits.command | ModifierBits.rightCommand), at: 0)
        _ = d.handle(.flagsChanged(keyCode: 0x37, flags: ModifierBits.command | ModifierBits.rightCommand | ModifierBits.leftCommand), at: 0.1)
        #expect(d.handle(.flagsChanged(keyCode: 0x36, flags: ModifierBits.command | ModifierBits.leftCommand), at: 0.2) == .none)
        #expect(!d.down, "right is up although ⌘ is still held (left)")
        #expect(!LoneKeyDetector(key: .rightMeta).isDown(ModifierBits.command | ModifierBits.leftCommand), "left ⌘ is never right ⌘")
        #expect(!LoneKeyDetector(key: .rightAlt).isDown(ModifierBits.option | ModifierBits.leftOption))
    }

    @Test func seedTakesTheKeyFromTheFlagsNeverClean() {
        var d = LoneKeyDetector(key: .rightMeta)
        d.seed(ModifierBits.command | ModifierBits.rightCommand)
        #expect(d.down && !d.clean)
        #expect(d.handle(.flagsChanged(keyCode: 0x36, flags: 0), at: 1) == .none, "its release is not a tap")
        d.seed(0)
        #expect(!d.down)
        #expect(d.handle(.flagsChanged(keyCode: 0x36, flags: ModifierBits.command | ModifierBits.rightCommand), at: 2) == .pressedAlone)
    }
}
