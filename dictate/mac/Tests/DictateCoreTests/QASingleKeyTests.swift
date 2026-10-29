// QA (qa-engineer, #59): independent checks of the lone-key rules with the flag bits real CGEvents carry
// (NX_NONCOALESCED, caps lock latched, the other side's device bit), key repeat, Fn + arrow, a lost release, the
// boundaries, and the shortcuts.json round trip. Pure DictateCore: no tap, no TCC.
@testable import DictateCore
import Foundation
import Testing

@Suite struct QALoneKeyRealFlagsTests {
    /// NX_NONCOALESCED (0x100) is set on every real flagsChanged event; NX_ALPHASHIFTMASK is caps lock latched.
    static let nonCoalesced: UInt64 = 0x100
    static let capsLock: UInt64 = 0x0001_0000

    static func flags(_ k: SingleKey) -> UInt64 {
        switch k {
        case .rightMeta: return ModifierBits.command | ModifierBits.rightCommand
        case .rightAlt: return ModifierBits.option | ModifierBits.rightOption
        case .fn: return ModifierBits.secondaryFn
        }
    }
    func down(_ k: SingleKey, extra: UInt64 = 0) -> LoneKeyEvent {
        .flagsChanged(keyCode: k.keyCode, flags: Self.flags(k) | Self.nonCoalesced | extra)
    }
    func up(_ k: SingleKey, extra: UInt64 = 0) -> LoneKeyEvent { .flagsChanged(keyCode: k.keyCode, flags: Self.nonCoalesced | extra) }

    @Test(arguments: SingleKey.allCases) func realEventBitsStillCountAsAlone(_ k: SingleKey) {
        var d = LoneKeyDetector(key: k)
        #expect(d.handle(down(k), at: 1) == .pressedAlone)
        guard case let .releasedAlone(held) = d.handle(up(k), at: 1.2) else { Issue.record("\(k): not released alone"); return }
        #expect(abs(held - 0.2) < 1e-9)
    }

    @Test(arguments: SingleKey.allCases) func capsLockLatchedOnStillWorks(_ k: SingleKey) {
        var d = LoneKeyDetector(key: k)
        #expect(d.handle(down(k, extra: Self.capsLock), at: 1) == .pressedAlone)
        if case .releasedAlone = d.handle(up(k, extra: Self.capsLock), at: 1.1) {} else { Issue.record("\(k): not released alone") }
    }

    @Test func togglingCapsLockWhileHeldIsAnotherKey() {
        var d = LoneKeyDetector(key: .rightMeta)
        _ = d.handle(down(.rightMeta), at: 1)
        #expect(d.handle(.flagsChanged(keyCode: 0x39, flags: Self.flags(.rightMeta) | Self.capsLock), at: 1.1) == .spoiled)
        #expect(d.handle(up(.rightMeta, extra: Self.capsLock), at: 1.2) == .none)
    }

    @Test func keyRepeatOfAnotherKeySpoilsOnceOnly() {
        var d = LoneKeyDetector(key: .rightMeta)
        _ = d.handle(down(.rightMeta), at: 1)
        #expect(d.handle(.keyDown(keyCode: 8, isRepeat: false), at: 1.05) == .spoiled)
        for i in 0..<5 { #expect(d.handle(.keyDown(keyCode: 8, isRepeat: true), at: 1.1 + Double(i) * 0.03) == .none) }
        #expect(d.handle(up(.rightMeta), at: 1.5) == .none, "Right ⌘ + C (held, repeating) never counts")
        // The next clean press works again.
        #expect(d.handle(down(.rightMeta), at: 3) == .pressedAlone)
    }

    @Test func fnPlusArrowIsACombo() {
        var d = LoneKeyDetector(key: .fn)
        _ = d.handle(down(.fn), at: 1)
        // ↑ (0x7E) arrives as keyDown with the Fn flag set by macOS.
        #expect(d.handle(.keyDown(keyCode: 0x7E, isRepeat: false), at: 1.1) == .spoiled)
        #expect(d.handle(up(.fn), at: 1.2) == .none, "Fn + ↑ pages up, never a take")
    }

    @Test func leftCommandNeverCountsEvenWithRightCommandAround() {
        var d = LoneKeyDetector(key: .rightMeta)
        let left = ModifierBits.command | ModifierBits.leftCommand | Self.nonCoalesced
        // Left ⌘ alone: nothing.
        #expect(d.handle(.flagsChanged(keyCode: 0x37, flags: left), at: 1) == .none)
        // Right ⌘ while left ⌘ is held: not alone.
        #expect(d.handle(.flagsChanged(keyCode: 0x36, flags: left | ModifierBits.rightCommand), at: 1.1) == .none)
        // Left goes up first (generic ⌘ bit stays because right is still down), then right: never a take.
        #expect(d.handle(.flagsChanged(keyCode: 0x37, flags: ModifierBits.command | ModifierBits.rightCommand | Self.nonCoalesced), at: 1.2) == .none)
        #expect(d.handle(up(.rightMeta), at: 1.3) == .none)
        #expect(!d.down && !d.clean)
    }

    @Test func rightCommandReleasedWhileLeftStillHeldIsSeenAsUp() {
        var d = LoneKeyDetector(key: .rightMeta)
        _ = d.handle(down(.rightMeta), at: 1)
        #expect(d.handle(.flagsChanged(keyCode: 0x37, flags: Self.flags(.rightMeta) | ModifierBits.leftCommand), at: 1.1) == .spoiled)
        // Right up while left still down: generic ⌘ still set, right device bit gone.
        #expect(d.handle(.flagsChanged(keyCode: 0x36, flags: ModifierBits.command | ModifierBits.leftCommand), at: 1.2) == .none)
        #expect(!d.down, "the right key is known to be up")
    }

    @Test func rightOptionWithLeftOptionHeldIsNotAlone() {
        var d = LoneKeyDetector(key: .rightAlt)
        let leftAlt = ModifierBits.option | ModifierBits.leftOption
        #expect(d.handle(.flagsChanged(keyCode: 0x3D, flags: leftAlt | ModifierBits.rightOption), at: 1) == .none)
        #expect(d.handle(.flagsChanged(keyCode: 0x3D, flags: leftAlt), at: 1.1) == .none)
    }

    @Test func rightCommandWithFnHeldIsNotAlone() {
        var d = LoneKeyDetector(key: .rightMeta)
        #expect(d.handle(down(.rightMeta, extra: ModifierBits.secondaryFn), at: 1) == .none)
    }

    @Test func aRightOptionTapSpoilsAHeldRightCommand() {
        var d = LoneKeyDetector(key: .rightMeta)
        _ = d.handle(down(.rightMeta), at: 1)
        #expect(d.handle(.flagsChanged(keyCode: 0x3D, flags: Self.flags(.rightMeta) | Self.flags(.rightAlt)), at: 1.1) == .spoiled)
    }

    /// A lost key-up (secure input, a tap hiccup without the reset event): the next real down is a duplicate and
    /// ignored; the next up then ends the old press — it is never a tap (held too long).
    @Test func aLostReleaseIsNeverATapLater() {
        var d = LoneKeyDetector(key: .rightMeta)
        _ = d.handle(down(.rightMeta), at: 1)
        // (the up at 1.1 was never seen)
        #expect(d.handle(down(.rightMeta), at: 30) == .none)
        guard case let .releasedAlone(held) = d.handle(up(.rightMeta), at: 30.1) else { Issue.record("not released"); return }
        #expect(held >= LoneKeyDetector.tapWindow, "never mistaken for a tap")
    }

    @Test func boundaries() {
        #expect(LoneKeyDetector.holdMinimum == 0.25 && LoneKeyDetector.tapWindow == 0.5)
    }
}

@Suite struct QAShortcutsSingleKeyTests {
    @Test func aTranslateChordNextToADictateSingleKeyIsKept() {
        // Dictate = Right ⌘ leaves ⌃⌥D free: the translate row may take it (no Carbon clash with a tap key).
        let s = ShortcutsState().with(.dictate, chord: "RightMeta").with(.translate, chord: "Ctrl+Alt+D")
        let r = s.resolvedShortcuts()
        #expect(r.dictate == .single(.rightMeta))
        #expect(r.translate?.chord?.storage == "Ctrl+Alt+D")
        #expect(s.translateSingleConflict == nil)
    }

    @Test func sameKeyInAnyCaseIsTheConflict() {
        let s = ShortcutsState().with(.dictate, chord: "FN").with(.translate, chord: " fn ")
        #expect(s.translateSingleConflict == "Fn 🌐 is already the Dictate key — pick another.")
        #expect(s.resolvedShortcuts().translate == .chord(try! Chord.parse(Chord.defaultTranslate)))
        #expect(s.usesSingleKey)
    }

    @Test func chordsOnlyNeverUseTheTap() {
        #expect(!ShortcutsState().usesSingleKey)
        #expect(!ShortcutsState().with(.dictate, chord: "Meta").usesSingleKey, "an unknown word is a refused chord, not a key")
        #expect(ShortcutsState().with(.dictate, chord: "Meta").shortcut(.dictate) == .chord(try! Chord.parse(Chord.defaultDictate)))
    }

    @Test(arguments: SingleKey.allCases) func fileRoundTrip(_ k: SingleKey) throws {
        let dir = NSTemporaryDirectory() + "dictate-qa59-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/shortcuts.json"
        try ShortcutsState().with(.dictate, chord: k.storage.lowercased()).with(mode: .hold).save(path: path)
        let raw = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path))) as! [String: Any]
        let chords = raw["chords"] as! [String: String]
        #expect(chords["dictate"] == k.storage, "written in its storage spelling")
        #expect(chords["translate"] == "Ctrl+Alt+T")
        let back = ShortcutsState.load(path: path)
        #expect(back.shortcut(.dictate) == .single(k) && back.mode == .hold)
        let mode = try FileManager.default.attributesOfItem(atPath: path)[.posixPermissions] as? Int
        #expect(mode == 0o600)
    }

    @Test func fnUsageOutOfRangeIsUnknown() {
        for v: Int? in [nil, -1, 4, 99] { #expect(FnUsage(v) == .unknown && FnUsage(v).warning != nil) }
        #expect(FnUsage(0).warning == nil && FnUsage(0).isDoNothing)
    }
}
