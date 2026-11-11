// P8.1 item 4 — the device side of the assistant key: the fourth hot key (id 5, ⌃⌥A) drives an assistant take, esc
// cancels while it listens and while the assistant works, the console's switch unregisters it, and a single key works
// for it as for the other three. Fakes only: no microphone, no hot key, no network (the transport refuses).
@testable import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

@Suite("P8.1 assistant: the fourth hot key", .serialized)
@MainActor
struct AssistantHotKeyTests {
    func take() -> TakeCoordinator {
        TakeCoordinator(config: DictateConfig(), recorder: AudioRecorder(capture: FakeCapture(), devices: FakeDevices.standard,
                                                                         permissions: FakeProbe()),
                        paster: Paster(pasteboard: FakePasteboard(), poster: FakeKeyPoster(), canPost: { true }),
                        transport: FailingTransport())
    }

    @Test func controlOptionAIsIdFiveAndStartsAnAssistantTake() {
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        let t = take()
        c.attach(t)
        c.apply(ShortcutsState())
        #expect(HotKeyCenter.assistantID == 5 && HotKeyCenter.id(.assistant) == 5)
        #expect(b.registered[HotKeyCenter.assistantID]?.keyCode == 0x00 && b.registered[HotKeyCenter.assistantID]?.modifiers == 0x1800)
        #expect(c.statusJSON["assistant"] != nil)
        b.press(HotKeyCenter.assistantID); b.release(HotKeyCenter.assistantID)
        #expect(t.mode == .assistant && t.phase == .listening)
        #expect(b.registered[HotKeyCenter.escapeID] != nil, "esc cancels while listening")
        b.press(HotKeyCenter.escapeID)
        #expect(t.phase == .idle)
        c.unregisterAll()
        #expect(b.registered.isEmpty)
    }

    @Test func escIsAHotKeyWhileTheAssistantWorks() {
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        c.attach(take())
        c.apply(ShortcutsState())
        c.phaseChanged(.asking)
        #expect(b.registered[HotKeyCenter.escapeID] != nil)
        c.phaseChanged(.answered(.done))
        #expect(b.registered[HotKeyCenter.escapeID] == nil, "the card takes esc itself (its panel is key)")
    }

    @Test func theConsolesSwitchUnregistersTheKey() {
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        c.attach(take())
        c.apply(ShortcutsState())
        #expect(b.registered[HotKeyCenter.assistantID] != nil)
        c.assistantEnabled = false
        #expect(b.registered[HotKeyCenter.assistantID] == nil && !c.statuses.contains { $0.name == "assistant" })
        #expect(b.registered[HotKeyCenter.dictateID] != nil && b.registered[HotKeyCenter.editID] != nil, "the others stay")
        c.assistantEnabled = true
        #expect(b.registered[HotKeyCenter.assistantID]?.keyCode == 0x00 && c.statuses.last?.name == "assistant")
    }

    @Test func aClashingAssistantChordIsNotRegisteredTwice() {
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        var s = ShortcutsState()
        s.chords = ["edit": "Ctrl+Alt+A", "assistant": "Ctrl+Alt+A"]
        c.apply(s)
        #expect(b.registered[HotKeyCenter.editID]?.keyCode == 0x00 && b.registered[HotKeyCenter.assistantID] == nil)
        let st = c.statuses.first { $0.name == "assistant" }
        #expect(st?.registered == false && st?.chord == "")
    }

    @Test func aSingleKeyCanBeTheAssistantKey() {
        let b = FakeHotKeyBackend()
        let sk = FakeSingleKeyBackend()
        let c = HotKeyCenter(backend: b, singleKeyBackend: sk)
        var s = ShortcutsState()
        s.chords = ["assistant": "RightAlt"]
        c.apply(s)
        #expect(c.detectors[.assistant]?.key == .rightAlt && b.registered[HotKeyCenter.assistantID] == nil)
        c.assistantEnabled = false
        #expect(c.detectors[.assistant] == nil, "off in the console: not listened for")
    }
}
