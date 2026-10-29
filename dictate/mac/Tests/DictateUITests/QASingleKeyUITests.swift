// QA (qa-engineer, #59): the headless UI rules — the same-key refusal both ways and the chord checks unchanged
// (regression), the ▾ menu for Fn, the Permissions row for a translate-only single key, header chips, plus edge
// cases of the #59-round fixes (GpuPolicySync read tokens, CleanupPoller hide/show, SegmentedKeys). No TCC.
import DictateCore
import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

@MainActor @Suite struct QASingleKeyCaptureTests {
    let defT = Shortcut.chord(try! Chord.parse(Chord.defaultTranslate))
    let defD = Shortcut.chord(try! Chord.parse(Chord.defaultDictate))

    @Test func sameSingleKeyRefusedInBothDirections() {
        #expect(ShortcutCapture.checkShortcut("RightMeta", for: .translate, other: .single(.rightMeta))
                == .refused("Right ⌘ is already the Dictate key — pick another."))
        #expect(ShortcutCapture.checkShortcut("RightAlt", for: .dictate, other: .single(.rightAlt))
                == .refused("Right ⌥ is already the Translate key — pick another."))
        #expect(ShortcutCapture.checkShortcut(" fn ", for: .translate, other: .single(.fn))
                == .refused("Fn 🌐 is already the Dictate key — pick another."))
    }

    @Test func differentKeysAndMixedRowsAreAccepted() {
        #expect(ShortcutCapture.checkShortcut("fn", for: .dictate, other: .single(.rightAlt)) == .accepted(.single(.fn)))
        #expect(ShortcutCapture.checkShortcut("RightMeta", for: .dictate, other: defT) == .accepted(.single(.rightMeta)))
        // ⌃⌥D is free while Dictate is a single key.
        #expect(ShortcutCapture.checkShortcut("Ctrl+Alt+D", for: .translate, other: .single(.rightMeta))
                == .accepted(defD))
    }

    @Test func chordRulesAreUnchanged() {
        // Regression: chord vs chord gives exactly the pre-#59 verdicts.
        for (text, name, other) in [("Ctrl+Alt+D", TakeMode.translate, defD), ("Cmd+V", .dictate, defT),
                                    ("Shift+D", .dictate, defT), ("Ctrl+Alt+K", .dictate, defT)] {
            let old = ShortcutCapture.check(text, for: name, other: other.chord)
            let new = ShortcutCapture.checkShortcut(text, for: name, other: other)
            switch (old, new) {
            case let (.accepted(a), .accepted(b)): #expect(b == .chord(a), "\(text)")
            case let (.refused(a), .refused(b)): #expect(a == b, "\(text)")
            default: Issue.record("\(text): \(old) vs \(new)")
            }
        }
    }

    @Test func fnMenuForDictateAndTranslate() {
        let d = ShortcutMenu.items(for: .dictate, current: .single(.fn), other: defT)
        guard case let .action(_, _, checked, enabled, action, vo) = d[4] else { Issue.record("Fn row"); return }
        #expect(checked && enabled && action == .single(.fn) && vo == "Function (Globe)")
        let t = ShortcutMenu.items(for: .translate, current: defT, other: .single(.fn))
        guard case let .action(_, key, _, en, _, _) = t[4] else { Issue.record("Fn row"); return }
        #expect(key == "Dictate · 🌐" && !en)
        #expect(ShortcutMenu.storage(.useDefault, for: .translate) == "Ctrl+Alt+T")
        #expect(ShortcutMenu.storage(.record, for: .dictate) == nil)
    }
}

@MainActor @Suite struct QASingleKeyChromeTests {
    func chip(_ m: DictateModel, _ id: String) -> StatusChip? { m.header.rows.flatMap { $0 }.first { $0.id == id } }

    @Test func translateOnlySingleKeyDrivesThePermissionsRow() {
        let m = singleKeyModel(Chord.defaultDictate, "RightAlt", im: false)
        let row = m.permissionsContent.rows.first { $0.kind == .inputMonitoring }
        #expect(row?.status == .notAllowed && row?.why.contains("Right ⌥") == true)
    }

    @Test func bothSingleKeysWarnOnceOnTheDictateChip() {
        let m = singleKeyModel("Fn", "RightAlt", im: false)
        #expect(chip(m, "dictate")?.tone == .warn)
        #expect(chip(m, "translate")?.tone == .neutral, "only one chip says it")
    }

    @Test func fnDoNothingIsNeutralAndAllowedHasNoBang() {
        let m = singleKeyModel("Fn", fn: .doNothing)
        #expect(chip(m, "dictate")?.tone == .neutral && chip(m, "dictate")?.lead == "Fn 🌐")
        #expect(!m.permissionsNeedAttention)
    }

    @Test func holdHintsNameTheKey() {
        let m = singleKeyModel(mode: .hold)
        #expect(chip(m, "dictate")?.text == "· Hold to talk")
    }
}

@MainActor @Suite struct QAGpuPolicySyncEdgeTests {
    @Test func aReadThatOverlappedAFinishedWriteIsStillDropped() {
        let s = GpuPolicySync()
        let r = s.beginRead()                          // GET sent
        let w = s.beginWrite()                         // PUT sent
        #expect(s.finishWrite(w, .set(.off)) == .show(.off))
        #expect(!s.accept(read: r), "the GET may have been answered before the PUT applied")
    }

    @Test func aReadStartedDuringAPendingWriteIsNeverKept() {
        let s = GpuPolicySync()
        let w = s.beginWrite()
        let r = s.beginRead()
        #expect(r == -1)
        _ = s.finishWrite(w, .set(.smart))
        #expect(!s.accept(read: r))
    }

    @Test func threeWritesOutOfOrder() {
        let s = GpuPolicySync()
        let a = s.beginWrite(), b = s.beginWrite(), c = s.beginWrite()
        #expect(s.finishWrite(b, .set(.off)) == .drop)
        #expect(s.finishWrite(c, .failed) == .failed("Couldn't change it — Whisper ASR didn't accept the change.", reread: true))
        #expect(s.finishWrite(a, .set(.always)) == .reread, "a straggler after the latest finished: ask the app")
        #expect(s.accept(read: s.beginRead()))
    }
}

@MainActor @Suite struct QACleanupPollerEdgeTests {
    final class Clock { var ticks: [@MainActor () -> Void] = []; var cancels = 0 }

    func poller(_ c: Clock, _ reads: @escaping @MainActor () -> Void) -> CleanupPoller {
        CleanupPoller(schedule: { _, tick in c.ticks.append(tick); return { c.cancels += 1 } }, refresh: reads)
    }

    @Test func miniaturiseThenRestoreResumes() {
        let c = Clock()
        var reads = 0
        let p = poller(c) { reads += 1 }
        p.page(visible: true); p.window(visible: true)
        p.window(visible: false)
        #expect(!p.isPolling && c.cancels == 1)
        c.ticks[0]()
        #expect(reads == 0, "a tick after hiding reads nothing")
        p.window(visible: true)
        #expect(p.isPolling && c.ticks.count == 2)
    }

    @Test func neverPollsWhileClosedEvenOnTheCleanupPage() {
        let c = Clock()
        let p = poller(c) {}
        p.page(visible: true)
        p.page(visible: true)
        #expect(!p.isPolling && c.ticks.isEmpty)
    }

    @Test func repeatedVisibilityCallsKeepOneTimer() {
        let c = Clock()
        let p = poller(c) {}
        p.page(visible: true)
        for _ in 0..<3 { p.window(visible: true) }
        #expect(c.ticks.count == 1 && c.cancels == 0)
    }
}

@Suite struct QASegmentedKeysTests {
    @Test func singleSegmentNeverMoves() {
        #expect(SegmentedKeys.next(from: 0, count: 1, forward: true) == nil)
        #expect(SegmentedKeys.next(from: 0, count: 1, forward: false) == nil)
    }

    @Test func anOutOfRangeSelectionStartsAtAnEnd() {
        #expect(SegmentedKeys.next(from: 7, count: 3, forward: true) == 0)
        #expect(SegmentedKeys.next(from: -1, count: 3, forward: false) == 2)
    }
}
