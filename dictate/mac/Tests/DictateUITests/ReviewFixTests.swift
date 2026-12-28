// G1-S3 code review fixes: the pill's hover never sticks and the dwell runs (C1), outside dictate.conf edits are
// never undone by Settings (W2), a settings change during an in-flight health check re-checks (W3), ⌘ chords
// that are standard Mac shortcuts are refused (W5), and the app's shortcuts.json writer (rollback, pause, mode).
import DictateCore
import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

@MainActor @Suite struct PillModelTests {
    let listening = PillContent.make({ var i = PillInput(phase: .listening); i.elapsed = 3; return i }())
    let pasted = PillContent.make({ var i = PillInput(phase: .pasted); i.text = "hi"; return i }())

    @Test func hoverIsClearedWhenTheTakeIsCancelledUnderThePointer() {
        let m = PillModel()
        #expect(m.update(phase: .listening, previous: .idle, content: listening) == .show(reposition: true))
        m.hover(true)
        #expect(m.hovering && m.shape == .pill)
        // × → cancel: the take goes idle while the pointer is still on the pill (no mouseExited ever comes).
        _ = m.update(phase: .idle, previous: .listening, content: PillContent.make(PillInput(phase: .idle)))
        #expect(m.shape == .bubble && !m.hovering)
        _ = m.update(phase: .listening, previous: .idle, content: listening)
        #expect(m.shape == .pill && !m.hovering, "the next take shows its bars, not ×")
    }

    @Test func hoverOnlyCountsOnThePill() {
        let m = PillModel()
        _ = m.rest()
        m.hover(true)
        #expect(m.shape == .bubble && !m.hovering)
        m.bubbleEnabled = false
        _ = m.rest()
        #expect(m.shape == .hidden && !m.hovering)
    }

    @Test func theDwellRunsPausesOnHoverAndEndsAtRest() {
        let m = PillModel()
        _ = m.update(phase: .listening, previous: .idle, content: listening)
        _ = m.update(phase: .pasted, previous: .typing, content: pasted)
        #expect(m.dwellLeft == 8 && m.shape == .pill)
        #expect(!m.tick(4) && abs(m.drain - 0.5) < 0.001)
        m.hover(true)
        #expect(!m.tick(10) && m.dwellLeft == 4, "hover pins it")
        m.hover(false)
        _ = m.update(phase: .pasted, previous: .pasted, content: pasted)
        #expect(m.dwellLeft == 4, "a repeated update of the same result does not restart the dwell")
        #expect(m.tick(4.01) && m.shape == .bubble && m.dwellLeft == nil && !m.hovering)
        #expect(!m.tick(1), "no dwell, nothing to do")
    }

    @Test func aNewTakeStopsTheDwell() {
        let m = PillModel()
        _ = m.update(phase: .copied, previous: .typing, content: PillContent.make(PillInput(phase: .copied)))
        #expect(m.dwellLeft != nil)
        _ = m.update(phase: .listening, previous: .copied, content: listening)
        #expect(m.dwellLeft == nil && !m.tick(100) && m.shape == .pill)
    }

    @Test func bubbleHoldAndAMissedRelease() {
        let m = PillModel()
        #expect(!m.bubblePressed(), "no bubble on screen")
        _ = m.rest()
        #expect(m.bubblePressed() && !m.bubblePressed(), "one hold at a time")
        _ = m.update(phase: .listening, previous: .idle, content: listening)
        #expect(!m.bubbleReleased(buttonDown: true), "still held")
        #expect(m.bubbleReleased(buttonDown: false) && !m.bubbleHeld)
        #expect(!m.bubbleReleased(), "released once")
    }
}

@MainActor @Suite struct OutsideEditTests {
    func file(_ text: String) -> String {
        let d = NSTemporaryDirectory() + "dictate-ui-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
        let p = d + "/dictate.conf"
        FileManager.default.createFile(atPath: p, contents: Data(text.utf8), attributes: [.posixPermissions: 0o600])
        return p
    }

    @Test func anOutsideEditWhileSettingsIsOpenIsNeverUndone() throws {
        let path = file("APP_URL=http://127.0.0.1:9000\nLANGUAGE=auto\nMAX_SECONDS=300\n")
        let s = SettingsModel(path: path)
        s.maxSeconds = "120"                         // typed, not committed yet
        // The console changes the language and the address meanwhile; the watcher reloads.
        try "APP_URL=http://192.168.1.50:8010\nLANGUAGE=ar\nMAX_SECONDS=300\n".write(toFile: path, atomically: false, encoding: .utf8)
        s.external(try DictateConfig.load(path: path))
        #expect(s.language == "ar" && s.appURL == "http://192.168.1.50:8010" && s.maxSeconds == "120")
        s.restoreClipboard = false
        #expect(s.commit())
        let c = try DictateConfig.load(path: path)
        #expect(c.language == "ar" && c.appURL == "http://192.168.1.50:8010", "the outside edit survives the next commit")
        #expect(c.maxSeconds == 120 && !c.restoreClipboard, "and so does what was typed")
    }

    /// Review round 2: the console changes the password, and Settings commits the address before the watcher has
    /// reported that edit (no `external` call) — the new password must survive.
    @Test func aCommitInsideTheWatcherDelayKeepsTheOutsideEdit() throws {
        let path = file("APP_URL=http://127.0.0.1:9000\nPASSWORD=old\n")
        let s = SettingsModel(path: path)
        s.appURL = "http://192.168.1.50:8010"
        try "APP_URL=http://127.0.0.1:9000\nPASSWORD=new\n".write(toFile: path, atomically: false, encoding: .utf8)
        #expect(s.commit([.appURL]))
        let c = try DictateConfig.load(path: path)
        #expect(c.password == "new" && c.appURL == "http://192.168.1.50:8010", "\(c.password) \(c.appURL)")
        #expect(s.password == "new" && s.saved.password == "new")
    }

    @Test func anEditedFieldKeepsTheEditAndTheModelMovesAsOne() throws {
        let path = file("MODEL=distil-large\n")
        let s = SettingsModel(path: path)
        s.modelChoice = "large-v3-turbo"
        var c = try DictateConfig.load(path: path)
        c.model = "large-v3-turbo-ar"
        s.external(c)
        #expect(s.modelChoice == "large-v3-turbo" && s.customModel == "distil-large", "both model fields stay on the edited side")
        let s2 = SettingsModel(path: path)
        s2.external(c)
        #expect(s2.modelChoice == SettingsModel.otherModel && s2.customModel == "large-v3-turbo-ar")
    }

    @Test func fieldMessagesSurviveAReload() {
        let path = file("MAX_SECONDS=300\n")
        let s = SettingsModel(path: path)
        s.maxSeconds = "ten"
        #expect(!s.commit() && s.errors[.maxSeconds] != nil)
        s.reload()
        #expect(s.errors[.maxSeconds] != nil && s.maxSeconds == "300")
    }
}

/// Answers per host; the first request can be held until `release()`.
final class GatedTransport: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    private var gate: CheckedContinuation<Void, Never>? = nil
    private var holdNext = true
    private(set) var hosts: [String] = []
    var count: Int { lock.withLock { hosts.count } }

    func release() { lock.withLock { let g = gate; gate = nil; return g }?.resume() }

    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        if request.url.path == "/v1/dictate/state" { return HTTPResponse(status: 404) }        // an older app: health instead
        let hold = lock.withLock { () -> Bool in
            hosts.append(request.url.host ?? "")
            defer { holdNext = false }
            return holdNext
        }
        if hold { await withCheckedContinuation { c in lock.withLock { gate = c } } }
        if request.url.host == "127.0.0.1" {
            return HTTPResponse(status: 200, body: Data(#"{"worker":{"loaded_model":"cohere"}}"#.utf8))
        }
        throw TransportError("refused")
    }
}

@MainActor @Suite struct ConnectionInFlightTests {
    @Test func aChangeDuringAnInFlightCheckIsCheckedAgainWithTheNewSettings() async {
        let t = GatedTransport()
        var cfg = DictateConfig()
        cfg.appURL = "http://127.0.0.1:9000"
        let m = ConnectionMonitor(config: { cfg }, transport: t)
        let first = Task { await m.check() }
        for _ in 0..<200 where t.count == 0 { try? await Task.sleep(nanoseconds: 2_000_000) }
        cfg.appURL = "http://192.168.1.50:8010"          // Settings saved a new address while the check was out
        m.configChanged()
        t.release()
        await first.value
        for _ in 0..<200 where m.state != .unreachable { try? await Task.sleep(nanoseconds: 2_000_000) }
        #expect(m.state == .unreachable, "the old address's 200 is not reported for the new one: \(m.state)")
        #expect(m.stale == 1 && t.hosts == ["127.0.0.1", "192.168.1.50"])
    }
}

@Suite struct CommandChordTests {
    @Test func standardMacShortcutsAreRefused() throws {
        let t = try Chord.parse("Ctrl+Alt+T")
        #expect(ShortcutCapture.check("Meta+V", for: .dictate, other: t) == .refused("⌘V is how Whisper Dictate pastes — pick another."))
        #expect(ShortcutCapture.check("Meta+C", for: .dictate, other: t) == .refused("⌘C is a standard Mac shortcut — add ⌃ or ⌥."))
        #expect(ShortcutCapture.check("Shift+Meta+Z", for: .dictate, other: t) == .refused("⇧⌘Z is a standard Mac shortcut — add ⌃ or ⌥."))
        #expect(ShortcutCapture.check("Meta+Tab", for: .dictate, other: t) == .refused("⌘⇥ is a standard Mac shortcut — add ⌃ or ⌥."))
        for ok in ["Ctrl+Meta+D", "Alt+Meta+D", "Meta+F13"] {
            if case .accepted = ShortcutCapture.check(ok, for: .dictate, other: t) {} else { Issue.record("\(ok) should be allowed") }
        }
    }
}

@MainActor @Suite struct ShortcutWriterTests {
    func rig() -> (DeviceSession, FakeHotKeyBackend, ShortcutWriter, String) {
        let dir = NSTemporaryDirectory() + "dictate-sw-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let b = FakeHotKeyBackend()
        let s = DeviceSession(config: DictateConfig(), paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                              logger: DeviceLogger(path: nil), capture: FakeCapture(), devices: FakeDevices.standard, probe: FakeProbe(),
                              pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: b, keyRepeatDelay: 0.5)
        s.start()
        return (s, b, ShortcutWriter(session: s), dir)
    }

    @Test func aNewChordIsSavedAndRegistered() throws {
        let (s, b, w, dir) = rig(); defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        #expect(w.set(.dictate, "Ctrl+Shift+D") == nil)
        #expect(s.hotkeys.statuses.first?.display == "⌃⇧D" && b.registered[HotKeyCenter.dictateID]?.keyCode == KeyCodes.code(for: "D"))
        #expect(ShortcutsState.load(path: s.paths.shortcuts).chords["dictate"] == "Ctrl+Shift+D")
    }

    @Test func aChordAnotherAppHoldsIsRolledBack() throws {
        let (s, b, w, dir) = rig(); defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        b.refuse[KeyCodes.code(for: "K")!] = HotKeyCenter.existsErr
        #expect(w.set(.dictate, "Ctrl+Alt+K") == "That combination is used by another app — try another.")
        #expect(s.hotkeys.statuses.first?.display == "⌃⌥D" && s.hotkeys.statuses.first?.registered == true)
        #expect(ShortcutsState.load(path: s.paths.shortcuts).chord(.dictate).storage == "Ctrl+Alt+D")
    }

    @Test func refusalsWriteNothing() throws {
        let (s, _, w, dir) = rig(); defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        #expect(w.set(.dictate, "Ctrl+Alt+T") == "That's already the Translate shortcut — try another.")
        #expect(w.set(.translate, "Meta+V") == "⌘V is how Whisper Dictate pastes — pick another.")
        #expect(!FileManager.default.fileExists(atPath: s.paths.shortcuts))
    }

    @Test func pauseReleasesAndResumeRegistersAgain() throws {
        let (s, b, w, dir) = rig(); defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        w.pause(true)
        #expect(w.paused && b.registered.isEmpty)
        w.pause(true)
        w.pause(false)
        #expect(!w.paused && b.registered.count == 4)
        s.take.pressed(.menu(.dictate))
        w.pause(true)
        #expect(!w.paused && b.registered.count >= 2, "never mid-take")
        _ = s.take.cancel()
    }

    @Test func aChordSavedWhilePausedRegistersEverything() throws {
        let (s, b, w, dir) = rig(); defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        w.pause(true)
        #expect(w.set(.translate, "Ctrl+Alt+Y") == nil)
        #expect(!w.paused && b.registered.count == 4 && s.hotkeys.statuses[1].display == "⌃⌥Y")
    }

    @Test func modeAndDefaults() throws {
        let (s, _, w, dir) = rig(); defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        w.setMode(.hold)
        #expect(s.hotkeys.shortcuts.mode == .hold && s.take.shortcutMode == .hold)
        _ = w.set(.dictate, "Ctrl+Shift+D")
        w.reset()
        let st = ShortcutsState.load(path: s.paths.shortcuts)
        #expect(st.mode == .hold && st.chord(.dictate).storage == "Ctrl+Alt+D" && st.chord(.translate).storage == "Ctrl+Alt+T")
    }
}

/// Round 4 (final review): an unreadable dictate.conf is never overwritten with the defaults (W-A), and a file deleted
/// while Settings is open keeps the loaded settings (S-a).
@MainActor @Suite struct UnreadableFileTests {
    func file(_ text: String, mode: Int = 0o600) -> String {
        let d = NSTemporaryDirectory() + "dictate-r4-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
        let p = d + "/dictate.conf"
        FileManager.default.createFile(atPath: p, contents: Data(text.utf8), attributes: [.posixPermissions: mode])
        return p
    }

    func text(_ p: String) -> String { (try? String(contentsOfFile: p, encoding: .utf8)) ?? "" }

    @Test(arguments: [("APP_URL=http://192.168.1.50:8010\nPASSWORD=x\n", 0o644),
                      ("APP_URL=http://192.168.1.50:8010\nPASSWORD=x\nMAX_SECONDS=abc\n", 0o600)])
    func anUnreadableFileIsNotOverwritten(_ content: String, _ mode: Int) throws {
        let path = file(content, mode: mode)
        let s = SettingsModel(path: path)
        #expect(s.loadFailed && s.fileError != nil && s.password == "")
        var saves = 0
        s.onSaved = { _, _ in saves += 1 }
        s.autoStop.toggle()
        #expect(!s.commit([.autoStop]))
        #expect(s.errors[.autoStop] == SettingsModel.fixFileFirst)
        #expect(!s.commit(), "a full commit (window closed) is refused too")
        #expect(text(path) == content && saves == 0, "PASSWORD=x and the address are still on disk")
        // Fixed on disk (chmod / the bad value removed), then reloaded: commits work again.
        try "APP_URL=http://192.168.1.50:8010\nPASSWORD=x\n".write(toFile: path, atomically: false, encoding: .utf8)
        chmod(path, 0o600)
        s.reload()
        #expect(!s.loadFailed && s.fileError == nil && s.password == "x")
        s.autoStop = false
        #expect(s.commit([.autoStop]) && saves == 1)
        let c = try DictateConfig.load(path: path)
        #expect(c.password == "x" && c.appURL == "http://192.168.1.50:8010" && !c.autoStopSilence)
    }

    @Test func aFileFixedOnDiskIsPickedUpByTheNextCommit() throws {
        let path = file("PASSWORD=x\n", mode: 0o644)
        let s = SettingsModel(path: path)
        #expect(s.loadFailed)
        chmod(path, 0o600)
        s.restoreClipboard = false
        #expect(s.commit([.restoreClipboard]) && !s.loadFailed)
        let c = try DictateConfig.load(path: path)
        #expect(c.password == "x" && !c.restoreClipboard)
    }

    @Test func aDeletedFileKeepsTheLoadedSettings() throws {
        let path = file("APP_URL=http://192.168.1.50:8010\nPASSWORD=x\n")
        let s = SettingsModel(path: path)
        try FileManager.default.removeItem(atPath: path)
        s.language = "ar"
        #expect(s.commit([.language]))
        let c = try DictateConfig.load(path: path)
        #expect(c.exists && c.password == "x" && c.appURL == "http://192.168.1.50:8010" && c.language == "ar",
                "the defaults were not merged in: \(c.appURL)")
        #expect(s.password == "x" && s.appURL == "http://192.168.1.50:8010")
    }

    @Test func unknownShortcutsKeysTakeTheValueOnDisk() throws {
        let d = NSTemporaryDirectory() + "dictate-r4-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: d) }
        let p = d + "/shortcuts.json"
        try Data(#"{"mode":"toggle","installer":"v1"}"#.utf8).write(to: URL(fileURLWithPath: p))
        let st = ShortcutsState.load(path: p)                          // read "v1"
        try Data(#"{"mode":"toggle","installer":"v2"}"#.utf8).write(to: URL(fileURLWithPath: p))   // the installer writes again
        try st.with(mode: .hold).save(path: p, now: 1)
        let json = try JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: p))) as! [String: Any]
        #expect(json["installer"] as? String == "v2" && json["mode"] as? String == "hold")
    }
}
