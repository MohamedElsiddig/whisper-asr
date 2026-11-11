// Code review G1-S2 fixes: per-chord re-registration (W1), clipboard kept on a refused write (W2), transient only
// for a ⌘V carrier (W3), shortcuts.json parse errors keep the current chords (S3), downmix (S4), fallback reason (S7).
import AVFoundation
import DictateCore
@testable import DictateDevices
import DictateTestSupport
import Foundation
import Testing

@Suite("review fixes G1-S2", .serialized)
@MainActor
struct ReviewFixDeviceTests {
    @Test func swappedChordsRegisterBothWithoutColliding() {
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        c.apply(ShortcutsState())
        var s = ShortcutsState()
        s.chords = ["dictate": "Ctrl+Alt+T", "translate": "Ctrl+Alt+D"]
        b.refuse = [:]
        c.apply(s)
        #expect(b.registered[1]?.keyCode == 0x11 && b.registered[2]?.keyCode == 0x02)
        #expect(c.statuses.map(\.display) == ["⌃⌥T", "⌃⌥D", "⌃⌥E", "⌃⌥A"] && c.statuses.allSatisfy { $0.registered })
    }

    @Test func aDeadTranslateIsRetriedWithoutTouchingDictate() {
        let b = FakeHotKeyBackend()
        b.refuse[0x11] = HotKeyCenter.existsErr                 // someone else owns ⌃⌥T
        let c = HotKeyCenter(backend: b)
        c.apply(ShortcutsState())
        #expect(b.registerCalls == 4 && c.statuses[0].registered && !c.statuses[1].registered && c.statuses[2].registered)
        c.apply(ShortcutsState())
        #expect(b.registerCalls == 5, "only translate is tried again")
        #expect(b.registered[1]?.keyCode == 0x02 && c.statuses[0].registered)
        b.refuse = [:]
        c.apply(ShortcutsState())
        #expect(c.statuses.allSatisfy { $0.registered } && b.registerCalls == 6)
    }

    @Test func dictateChangeKeepsTheTranslateStatus() {
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        c.apply(ShortcutsState())
        let before = c.statuses[1]
        var s = ShortcutsState()
        s.chords = ["dictate": "Ctrl+Alt+K"]
        c.apply(s)
        #expect(b.registerCalls == 5 && c.statuses[1] == before && b.registered[1]?.keyCode == 0x28)
    }

    @Test func translateClashWhenDictateMovesOntoIt() {
        let b = FakeHotKeyBackend()
        let c = HotKeyCenter(backend: b)
        c.apply(ShortcutsState())
        var s = ShortcutsState()
        s.chords = ["dictate": "Ctrl+Alt+T", "translate": "Ctrl+Alt+T"]
        c.apply(s)
        #expect(b.registered[1]?.keyCode == 0x11 && b.registered[2] == nil && c.statuses[1].chord.isEmpty)
        let calls = b.registerCalls
        c.apply(s)
        #expect(b.registerCalls == calls, "a settled clash is not re-applied")
    }

    @Test func aRefusedWriteWithoutAPendingRestorePutsTheClipboardBack() async {
        let pb = FakePasteboard(text: "owner")
        pb.refuseWrites = true
        let p = Paster(pasteboard: pb, poster: FakeKeyPoster(), canPost: { true }, restoreDelay: 0)
        await #expect(throws: DictateError.self) { try await p.deliver("x", restoreClipboard: true) }
        #expect(pb.string == "owner" && p.pendingRestore == nil)
    }

    @Test func aFailedKeystrokeLeavesANormalClipboardEntry() async throws {
        let pb = FakePasteboard(text: "owner")
        let poster = FakeKeyPoster()
        poster.fails = true
        let p = Paster(pasteboard: pb, poster: poster, canPost: { true }, restoreDelay: 0)
        #expect(try await p.deliver("text", restoreClipboard: true) == .copied)
        #expect(pb.string == "text" && !pb.lastTransient && p.pendingRestore == nil)
    }

    @Test func shortcutsParseErrorKeepsTheCurrentChords() throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let b = FakeHotKeyBackend()
        let paths = DeviceSession.Paths(config: dir + "/c", shortcuts: dir + "/shortcuts.json", permissions: nil)
        let s = DeviceSession(config: DictateConfig(), paths: paths, logger: DeviceLogger(path: nil), capture: FakeCapture(),
                              devices: FakeDevices.standard, probe: FakeProbe(), pasteboard: FakePasteboard(),
                              poster: FakeKeyPoster(), hotKeyBackend: b, keyRepeatDelay: 0.5, pollInterval: 60)
        try AtomicFile.write(Data(#"{"mode":"hold","chords":{"dictate":"Ctrl+Alt+K"}}"#.utf8), to: paths.shortcuts)
        s.start()
        defer { s.stop() }
        #expect(b.registered[1]?.keyCode == 0x28 && s.take.shortcutMode == .hold)
        try AtomicFile.write(Data(#"{"mode":"toggle","chords":{"dictate":"#.utf8), to: paths.shortcuts)   // half-written
        s.reload(paths.shortcuts)
        #expect(b.registered[1]?.keyCode == 0x28 && s.take.shortcutMode == .hold, "kept")
        try FileManager.default.removeItem(atPath: paths.shortcuts)
        s.reload(paths.shortcuts)
        #expect(b.registered[1]?.keyCode == 0x02 && s.take.shortcutMode == .toggle, "missing = defaults")
    }

    @Test func shortcutsReadReportsMissingInvalidAndState() throws {
        let dir = tempDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let p = dir + "/s.json"
        #expect(ShortcutsState.read(path: p) == .missing)
        try Data("[1]".utf8).write(to: URL(fileURLWithPath: p))
        if case .invalid = ShortcutsState.read(path: p) {} else { Issue.record("a JSON array is invalid") }
        try Data(#"{"mode":"hold"}"#.utf8).write(to: URL(fileURLWithPath: p))
        if case let .state(s) = ShortcutsState.read(path: p) { #expect(s.mode == .hold) } else { Issue.record("state") }
    }

    @Test func multichannelInputIsDownmixed() throws {
        let fmt = AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 2)!
        let r = try Resampler(from: fmt)
        let buf = AVAudioPCMBuffer(pcmFormat: fmt, frameCapacity: 4800)!
        buf.frameLength = 4800
        for i in 0..<4800 {
            buf.floatChannelData![0][i] = 0                                     // channel 1 silent
            buf.floatChannelData![1][i] = 0.5 * sinf(Float(i) * 2 * .pi * 440 / 48_000)   // the mic on input 2
        }
        let out = try #require(r.convert(buf))
        #expect((out.map { abs(Int($0)) }.max() ?? 0) > 3000, "the second channel reaches the take")
    }

    @Test func fallbackReasonDistinguishesNotConnectedFromFailedToStart() throws {
        let c = FakeCapture()
        let r = AudioRecorder(capture: c, devices: FakeDevices.standard, permissions: FakeProbe())
        try r.start(deviceUID: "Gone:1")
        #expect(r.lastFallback == .notConnected)
        r.cancel()
        c.failDeviceID = 11
        try r.start(deviceUID: "AppleUSBAudioEngine:Yeti:1")
        #expect(r.lastFallback == .failedToStart(device: "Yeti Stereo Microphone", detail: "the microphone didn't start (device 11 refused)"))
        r.cancel()
        c.failDeviceID = nil
        try r.start(deviceUID: "")
        #expect(r.lastFallback == nil && r.lastChoice == .systemDefault(FakeDevices.standard.list[0]))
        r.cancel()
    }
}
