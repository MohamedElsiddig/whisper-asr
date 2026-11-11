// P8.1 item 3 — the device side of edit by voice: SelectionReader (secure check, Accessibility's selected text, the ⌘C
// fallback that waits for the keys and puts the owner's clipboard back at once, the "same selection?" re-read) and the
// third hot key (id 4, ⌃⌥E; esc cancels while editing). Fakes only: no Accessibility, no pasteboard, no hot key.
@testable import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

/// Counts the reader's polling sleeps (each one is `SelectionReader.step`).
final class SleepCounter: @unchecked Sendable {
    private let lock = NSLock()
    private var n = 0
    var count: Int { lock.withLock { n } }
    var sleep: @Sendable (Double) async -> Void { { [self] _ in lock.withLock { n += 1 } } }
}

@Suite("P8.1 edit: SelectionReader", .serialized)
@MainActor
struct SelectionReaderTests {
    func reader(_ ax: FakeAccessibility, pb: FakePasteboard = FakePasteboard(text: "owner"), poster: FakeKeyPoster = FakeKeyPoster(),
                flags: @escaping @MainActor () -> UInt64 = { 0 }, sleeps: SleepCounter = SleepCounter(),
                sleep: (@Sendable (Double) async -> Void)? = nil,
                idle: @escaping @MainActor () -> Double = { .infinity },
                uptime: @escaping @MainActor () -> Double = { 100 }) -> SelectionReader {
        SelectionReader(ax: ax, pasteboard: pb, poster: poster, flags: flags, sleep: sleep ?? sleeps.sleep, inputIdle: idle,
                        uptime: uptime)
    }

    @Test func accessibilityFindsTheSelection() async {
        let r = reader(FakeAccessibility(text: "selected words", editable: false))
        #expect(await r.read() == .found(EditSelection(text: "selected words", via: .ax, editable: false)))
        #expect(r.kept != nil)
        r.forget()
        #expect(r.kept == nil)
    }

    @Test func secureAndNoAccessReadNothing() async {
        let secure = FakeAccessibility(text: "hunter2")
        secure.set(secureInput: true)
        #expect(await reader(secure).read() == .secureInput, "review S7: global secure input is its own case")
        #expect(await reader(FakeAccessibility(text: "x", secure: true)).read() == .secure, "a password field's subrole")
        #expect(await reader(FakeAccessibility(trusted: false, text: "x")).read() == .noAccess)
        #expect(await reader(FakeAccessibility(text: nil)).read() == .empty)
        #expect(await reader(FakeAccessibility(text: " \n ")).read() == .empty)
        let pb = FakePasteboard(text: "owner")
        let poster = FakeKeyPoster()
        let r = reader(secure, pb: pb, poster: poster)
        #expect(await r.readByCopy() == .secureInput && poster.copies == 0, "no ⌘C while secure input is on")
    }

    @Test func commandCReadsAndPutsTheClipboardBackAtOnce() async {
        let pb = FakePasteboard(text: "owner's clipboard")
        let poster = FakeKeyPoster()
        poster.onCommandC = { pb.otherAppCopies("copied selection") }
        let r = reader(FakeAccessibility(text: nil), pb: pb, poster: poster)
        #expect(await r.readByCopy() == .found(EditSelection(text: "copied selection", via: .copy, editable: nil)))
        #expect(poster.copies == 1 && pb.string == "owner's clipboard" && pb.restores == 1)
        #expect(await r.stillSelected(EditSelection(text: "copied selection", via: .copy, editable: nil), quietFor: 5),
                "⌘C path: no input since → the paste may go ahead")
    }

    @Test func nothingCopiedLeavesTheClipboardAlone() async {
        let pb = FakePasteboard(text: "owner")
        let sleeps = SleepCounter()
        let r = reader(FakeAccessibility(text: nil), pb: pb, sleeps: sleeps)
        #expect(await r.readByCopy() == .empty)
        #expect(pb.restores == 0 && pb.string == "owner")
        #expect(sleeps.count == Int((SelectionReader.copyWait / SelectionReader.step).rounded()), "waited 300 ms in 20 ms steps")
        #expect(r.copyReadAt == nil)
    }

    @Test func theKeysMustBeUpFirst() async {
        var calls = 0
        let pb = FakePasteboard(text: "owner")
        let poster = FakeKeyPoster()
        poster.onCommandC = { pb.otherAppCopies("sel") }
        // ⌃⌥ held for three polls, then let go.
        let held = SelectionReader.modifierMask & (1 << 18 | 1 << 19)
        let r = reader(FakeAccessibility(text: nil), pb: pb, poster: poster, flags: { calls += 1; return calls <= 3 ? held : 0 })
        #expect(await r.readByCopy() == .found(EditSelection(text: "sel", via: .copy, editable: nil)))
        #expect(calls == 4 && poster.copies == 1)
        // Still held after 1.5 s: no ⌘C at all.
        let sleeps = SleepCounter()
        let stuck = reader(FakeAccessibility(text: nil), pb: pb, poster: poster, flags: { held }, sleeps: sleeps)
        #expect(await stuck.readByCopy() == .keysHeld && poster.copies == 1)
        #expect(sleeps.count == Int((SelectionReader.keysWait / SelectionReader.step).rounded()))
    }

    @Test func theSameSelectionIsCheckedBeforeThePaste() async {
        let ax = FakeAccessibility(text: "words")
        let r = reader(ax)
        guard case let .found(s) = await r.read() else { Issue.record("no selection"); return }
        #expect(await r.stillSelected(s, quietFor: 0))
        ax.set(now: .some("other words"))
        #expect(!(await r.stillSelected(s, quietFor: 0)))
        ax.set(now: .some(nil))
        #expect(!(await r.stillSelected(s, quietFor: 0)), "no answer: not the same")
        r.forget()
        ax.set(now: .some("words"))
        #expect(!(await r.stillSelected(s, quietFor: 0)), "the element was dropped: can't verify, so no")
    }

    // Review W2: a ⌘C selection can't be re-read — any key press or click after the stop (or the read) means copy.
    @Test func aCopySelectionPastesOnlyWithNoInputSince() async {
        var idle = 10.0
        var now = 100.0
        let pb = FakePasteboard(text: "owner")
        let poster = FakeKeyPoster()
        poster.onCommandC = { pb.otherAppCopies("sel") }
        let r = reader(FakeAccessibility(text: nil), pb: pb, poster: poster, idle: { idle }, uptime: { now })
        guard case let .found(s) = await r.readByCopy() else { Issue.record("no selection"); return }
        now = 104                                         // read 4 s ago; the recording stopped 2 s ago
        idle = 2.05                                       // the stop key itself, a moment before the stop
        #expect(await r.stillSelected(s, quietFor: 2))
        idle = 1.0                                        // a key or click after the stop
        #expect(!(await r.stillSelected(s, quietFor: 2)))
        idle = 4.5                                        // the stop 9 s ago, the read 4 s ago: input before the read is fine
        #expect(await r.stillSelected(s, quietFor: 9))
        idle = 3.0
        #expect(!(await r.stillSelected(s, quietFor: 9)), "input after the read (3 s ago < 4 s)")
        idle = 2.0
        now = 101                                         // read 1 s ago, stop 9 s ago: input 2 s ago is before the read
        #expect(await r.stillSelected(s, quietFor: 9))
        idle = 0.5
        #expect(!(await r.stillSelected(s, quietFor: 9)), "input after the read")
    }

    // Review W3: the clipboard is read only once it stopped changing.
    @Test func theClipboardMustSettleAfterCommandC() async {
        let pb = FakePasteboard(text: "owner")
        let poster = FakeKeyPoster()
        poster.onCommandC = { pb.otherAppCopies("first write") }
        let calls = SleepCounter()
        let r = reader(FakeAccessibility(text: nil), pb: pb, poster: poster, sleep: { [calls] d in
            await calls.sleep(d)
            if calls.count == 1 { await MainActor.run { pb.otherAppCopies("second write") } }
        })
        #expect(await r.readByCopy() == .found(EditSelection(text: "second write", via: .copy, editable: nil)))
        #expect(pb.string == "owner" && calls.count >= 3, "\(calls.count) polls")
    }

    // Review W4: a clipboard with data that can't be copied (a promise) is left alone rather than restored half.
    @Test func anIncompleteClipboardIsNeverRestoredHalf() async {
        let pb = FakePasteboard(text: "owner")
        pb.incompleteSnapshot = true
        let poster = FakeKeyPoster()
        poster.onCommandC = { pb.otherAppCopies("sel") }
        let r = reader(FakeAccessibility(text: nil), pb: pb, poster: poster)
        #expect(await r.readByCopy() == .found(EditSelection(text: "sel", via: .copy, editable: nil)))
        #expect(pb.restores == 0)
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0, sleep: { _ in })
        _ = try? await p.deliver("pasted", restoreClipboard: true)
        await p.pendingRestore?.value
        #expect(pb.restores == 0 && p.pendingRestore == nil, "nothing to put back")
    }

    @Test func aPendingPasteRestoreIsDoneBeforeTheCopyRead() async {
        let pb = FakePasteboard(text: "owner")
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 60,
                       sleep: { try? await Task.sleep(nanoseconds: UInt64($0 * 1e9)) })
        _ = try? await p.deliver("dictated", restoreClipboard: true)
        #expect(pb.string == "dictated" && p.pendingRestore != nil)
        let poster = FakeKeyPoster()
        poster.onCommandC = { pb.otherAppCopies("sel") }
        let r = reader(FakeAccessibility(text: nil), pb: pb, poster: poster)
        r.beforeCopy = { p.flushPendingRestore() }
        _ = await r.readByCopy()
        #expect(pb.string == "owner" && p.pendingRestore == nil, "the owner's clipboard, not our carrier")
    }
}

@Suite("P8.1 edit: the third hot key", .serialized)
@MainActor
struct EditHotKeyTests {
    @Test func controlOptionEIsIdFourAndDrivesAnEditTake() async {
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        let take = TakeCoordinator(config: DictateConfig(), recorder: AudioRecorder(capture: FakeCapture(), devices: FakeDevices.standard,
                                                                                   permissions: FakeProbe()),
                                   paster: Paster(pasteboard: FakePasteboard(), poster: FakeKeyPoster(), canPost: { true }),
                                   transport: FailingTransport())
        let sel = FakeSelection.text("words")
        take.selection = sel
        c.attach(take)
        c.apply(ShortcutsState())
        #expect(b.registered[HotKeyCenter.editID]?.keyCode == 0x0E && c.statuses.map(\.name) == ["dictate", "translate", "edit", "assistant"])
        #expect(c.statusJSON["edit"] != nil)
        b.press(HotKeyCenter.editID); b.release(HotKeyCenter.editID)
        #expect(take.mode == .edit && take.phase == .reading)
        await take.waitForWork()
        #expect(take.phase == .listening && sel.reads == 1)
        #expect(b.registered[HotKeyCenter.escapeID] != nil, "esc cancels while listening")
        b.press(HotKeyCenter.escapeID)
        #expect(take.phase == .idle)
        c.unregisterAll()
        #expect(b.registered.isEmpty)
    }

    @Test func aClashingEditChordIsNotRegisteredTwice() {
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        var s = ShortcutsState()
        s.chords = ["dictate": "Ctrl+Alt+E", "edit": "Ctrl+Alt+E"]
        c.apply(s)
        #expect(b.registered[HotKeyCenter.dictateID]?.keyCode == 0x0E && b.registered[HotKeyCenter.editID] == nil)
        #expect(c.statuses[2].chord.isEmpty && c.statuses[2].message.contains("same key as another action"))
        // Moving dictate away registers edit, without touching translate.
        let t = c.statuses[1]
        s.chords = ["dictate": "Ctrl+Alt+D"]
        c.apply(s)
        #expect(b.registered[HotKeyCenter.editID]?.keyCode == 0x0E && c.statuses[1] == t)
    }

    @Test func aSingleKeyForEditUsesTheTap() {
        let b = FakeHotKeyBackend()
        let tap = FakeSingleKeyBackend()
        let c = HotKeyCenter(backend: b, singleKeyBackend: tap)
        var s = ShortcutsState()
        s.chords = ["edit": "RightAlt"]
        c.apply(s)
        #expect(c.detectors[.edit]?.key == .rightAlt && tap.isRunning && b.registered[HotKeyCenter.editID] == nil)
        #expect(c.statuses[2].single && c.statuses[2].registered)
    }

    @Test func escCancelsWhileEditing() {
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        c.apply(ShortcutsState())
        c.phaseChanged(.reading)
        #expect(b.registered[HotKeyCenter.escapeID]?.keyCode == 0x35, "review W6: also while the selection is read")
        c.phaseChanged(.editing)
        #expect(b.registered[HotKeyCenter.escapeID]?.keyCode == 0x35)
        c.phaseChanged(.edited)
        #expect(b.registered[HotKeyCenter.escapeID] == nil)
    }
}

/// Every request fails (the hot key test never gets that far).
final class FailingTransport: HTTPTransport, @unchecked Sendable {
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse { throw TransportError("offline") }
}
