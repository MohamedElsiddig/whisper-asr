// QA (independent verification of G1-S3, 29 Oct): gaps the implementer's UITests / S3HooksTests left open.
// Settings → dictate.conf (Linux keys + CLEANUP lines kept, 0600 on a new file in a new folder, applies to the
// next take at once, a half-typed APP_URL is never written by itself), shortcuts.json (0600 even over a 0644
// file, a refused chord rolls back to the old registration), the connection monitor's polling cadence and a
// check asked for while another is in flight (regression for review W3). Tests named "BUG:" reproduce open QA findings (they fail until fixed).
import DictateCore
@testable import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

private func scratchDir() -> String {
    let d = NSTemporaryDirectory() + "dictate-qa-s3-\(UUID().uuidString)"
    try! FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
    return d
}

private func mode(_ path: String) -> Int? {
    (try? FileManager.default.attributesOfItem(atPath: path)[.posixPermissions] as? NSNumber)?.intValue
}

@MainActor @Suite struct QASettingsFileTests {
    @Test func linuxOnlyAndCleanupLinesSurviveASave() throws {
        let dir = scratchDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/dictate.conf"
        let original = """
        # Whisper Dictate settings (written on the laptop)
        APP_URL=http://127.0.0.1:9000
        PASTE_PORTAL=on
        PASTE_KEY=shift-insert
        CLEANUP=on
        CLEANUP_STYLE=formal
        CLEANUP_TIMEOUT_SEC=30
        # trailing comment

        """
        FileManager.default.createFile(atPath: path, contents: Data(original.utf8), attributes: [.posixPermissions: 0o600])
        let s = SettingsModel(path: path)
        s.maxSeconds = "120"
        #expect(s.commit())
        let text = try String(contentsOfFile: path, encoding: .utf8)
        for line in ["# Whisper Dictate settings (written on the laptop)", "PASTE_PORTAL=on", "PASTE_KEY=shift-insert",
                     "CLEANUP=on", "CLEANUP_STYLE=formal", "CLEANUP_TIMEOUT_SEC=30", "# trailing comment", "MAX_SECONDS=120"] {
            #expect(text.contains(line + "\n"), "kept: \(line)\n---\n\(text)")
        }
        #expect(mode(path) == 0o600)
    }

    @Test func aFirstSaveCreatesTheFolderAndA0600File() throws {
        let dir = scratchDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/config/whisper-asr/dictate.conf"
        let s = SettingsModel(path: path)
        s.password = "s3cret"
        #expect(s.commit(), "\(String(describing: s.fileError))")
        #expect(mode(path) == 0o600)
        let loadedPassword = try DictateConfig.load(path: path).password
        #expect(loadedPassword == "s3cret")
    }

    @Test func passwordsWithShellCharactersRoundTrip() throws {
        let dir = scratchDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/dictate.conf"
        for pw in [#"a b"#, #"$(rm -rf ~)"#, #"it's"#, #"q"uote"#, #"back\slash"#, "#hash", "eq=uals", " lead", "trail "] {
            let s = SettingsModel(path: path)
            s.password = pw
            #expect(s.commit(), "\(pw): \(String(describing: s.fileError))")
            let roundTrip = try DictateConfig.load(path: path).password
            #expect(roundTrip == pw, "round trip: \(pw)")
            #expect(SettingsModel(path: path).password == pw, "re-opened Settings shows: \(pw)")
        }
    }

    @Test func aHalfTypedAppURLIsNotWrittenUntilACommit() async throws {
        let dir = scratchDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/dictate.conf"
        FileManager.default.createFile(atPath: path, contents: Data("APP_URL=http://127.0.0.1:9000\n".utf8),
                                       attributes: [.posixPermissions: 0o600])
        let s = SettingsModel(path: path)
        var saves = 0
        s.onSaved = { _, _ in saves += 1 }
        s.appURL = "http://gpu-lap"                         // typing, no Return yet
        try await Task.sleep(nanoseconds: 1_200_000_000)    // a typing pause: nothing may be written by itself
        let onDisk = try DictateConfig.load(path: path).appURL
        #expect(saves == 0 && onDisk == "http://127.0.0.1:9000")
        // Documented behaviour (README "another change"): flipping a switch commits every field, so the half-typed
        // address is written too. Recorded here so a change to that rule is a conscious one.
        s.showBubble.toggle()
        #expect(s.commit())
        let written = try DictateConfig.load(path: path).appURL
        #expect(written == "http://gpu-lap")
    }

    @Test func aSaveAppliesToTheNextTakeAtOnce() throws {
        let dir = scratchDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let paths = DeviceSession.Paths(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil)
        let session = DeviceSession(config: DictateConfig(), paths: paths, logger: DeviceLogger(path: nil),
                                    capture: FakeCapture(), devices: FakeDevices.standard, probe: FakeProbe(),
                                    pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: FakeHotKeyBackend(),
                                    keyRepeatDelay: 0.5)
        let s = SettingsModel(path: paths.config)
        var changed: [Bool] = []
        s.onSaved = { _, c in changed.append(c); session.reload(paths.config) }   // what AppDelegate.settingsSaved does
        s.appURL = "http://192.168.1.50:8010"
        s.password = "pw"
        s.language = "ar"
        #expect(s.commit())
        #expect(session.take.config.appURL == "http://192.168.1.50:8010" && session.take.config.password == "pw")
        #expect(session.take.config.language == "ar")
        #expect(changed == [true])
        s.language = "en"
        #expect(s.commit())
        #expect(changed == [true, false], "only the language changed: no new connection check")
    }
}

@MainActor @Suite struct QAShortcutsFileTests {
    func session(_ dir: String, backend: FakeHotKeyBackend) -> DeviceSession {
        DeviceSession(config: DictateConfig(), paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                      logger: DeviceLogger(path: nil), capture: FakeCapture(), devices: FakeDevices.standard, probe: FakeProbe(),
                      pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: backend, keyRepeatDelay: 0.5)
    }

    @Test func saveIs0600EvenOverAWorldReadableFileAndInANewFolder() throws {
        let dir = scratchDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/shortcuts.json"
        FileManager.default.createFile(atPath: path, contents: Data("{}".utf8), attributes: [.posixPermissions: 0o644])
        try ShortcutsState().with(mode: .hold).save(path: path)
        #expect(mode(path) == 0o600)
        let fresh = dir + "/state/whisper-asr/shortcuts.json"
        try ShortcutsState().save(path: fresh)
        #expect(mode(fresh) == 0o600 && ShortcutsState.load(path: fresh) .mode == .toggle)
        let leftovers = try FileManager.default.contentsOfDirectory(atPath: dir).filter { $0 != "shortcuts.json" && $0 != "state" }
        #expect(leftovers.isEmpty, "no temp file left: \(leftovers)")
    }

    @Test func encodedJSONHasExactlyTheInstallerKeys() throws {
        let json = try JSONSerialization.jsonObject(with: ShortcutsState().encode(now: 1)) as! [String: Any]
        #expect(Set(json.keys) == ["mode", "requested", "chords", "hold_available", "written_at"])
    }

    /// AppDelegate.setShortcut's rollback, at the session level: the new chord is refused (-9878), the previous
    /// state is written back and the previous chord is registered again.
    @Test func aRefusedChordRollsBackToTheOldRegistration() throws {
        let dir = scratchDir(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let b = FakeHotKeyBackend()
        b.refuse[KeyCodes.code(for: "K")!] = HotKeyCenter.existsErr
        let s = session(dir, backend: b)
        s.start()
        let before = s.hotkeys.shortcuts
        #expect(b.registered[HotKeyCenter.dictateID]?.keyCode == KeyCodes.code(for: "D"))
        try before.with(.dictate, chord: "Ctrl+Alt+K").save(path: s.paths.shortcuts)
        s.reload(s.paths.shortcuts)
        let st = try #require(s.hotkeys.statuses.first { $0.name == "dictate" })
        #expect(ShortcutCapture.registrationMessage(registered: st.registered, status: st.status, display: st.display)
                == ShortcutCapture.takenMessage)
        try before.save(path: s.paths.shortcuts)            // the rollback
        s.reload(s.paths.shortcuts)
        let allRegistered = s.hotkeys.statuses.allSatisfy { $0.registered }
        #expect(allRegistered, "\(s.hotkeys.statuses)")
        #expect(b.registered[HotKeyCenter.dictateID]?.keyCode == KeyCodes.code(for: "D"))
        #expect(ShortcutsState.load(path: s.paths.shortcuts).chord(.dictate).storage == "Ctrl+Alt+D")
        b.press(HotKeyCenter.dictateID)
        #expect(s.take.phase == .listening, "⌃⌥D works again after the rollback")
        _ = s.take.cancel()
        s.stop()
    }
}

@Suite struct QAShortcutCaptureTests {
    /// ⇧ + a letter types a capital letter in every app; as a global hot key it would swallow it everywhere,
    /// exactly like the bare letter the README says is refused.
    @Test func BUG_shiftPlusALetterIsRefusedLikeABareLetter() {
        let t = try! Chord.parse("Ctrl+Alt+T")
        if case .accepted = ShortcutCapture.check("Shift+D", for: .dictate, other: t) {
            Issue.record("BUG: Shift+D is accepted — every capital D typed anywhere would start a take")
        }
    }
}

/// A health transport whose replies are held until the test lets them go, recording the URL of every request.
final class GatedHealth: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    private var waiters: [CheckedContinuation<Void, Never>] = []
    private var _urls: [String] = []
    var urls: [String] { lock.withLock { _urls } }
    var pending: Int { lock.withLock { waiters.count } }
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        await withCheckedContinuation { (c: CheckedContinuation<Void, Never>) in
            lock.withLock { _urls.append(request.url.absoluteString); waiters.append(c) }
        }
        return HTTPResponse(status: 200, body: Data(#"{"worker":{"loaded_model":"large-v3-turbo"}}"#.utf8))
    }
    func releaseAll() { let w = lock.withLock { let w = waiters; waiters = []; return w }; w.forEach { $0.resume() } }
}

@MainActor @Suite struct QAConnectionTests {
    @Test func pollsFasterWhileOfflineThanWhileConnected() async throws {
        let t = HealthTransport()
        t.answer = nil                                      // unreachable
        let m = ConnectionMonitor(config: { DictateConfig() }, transport: t, onlineInterval: 0.4, offlineInterval: 0.05)
        m.start()
        // Timing under a loaded machine (parallel suites) is noisy: wait until four offline polls happened, within 2 s.
        for _ in 0..<200 where m.checks < 4 { try await Task.sleep(nanoseconds: 10_000_000) }
        let offline = m.checks
        #expect(offline >= 4 && m.state == .unreachable, "offline checks in 0.4 s: \(offline)")
        t.answer = HTTPResponse(status: 200, body: Data(#"{"worker":{"loaded_model":"large-v3"}}"#.utf8))
        for _ in 0..<40 where !m.state.isConnected { try await Task.sleep(nanoseconds: 10_000_000) }
        #expect(m.state.isConnected)
        let atConnect = m.checks
        try await Task.sleep(nanoseconds: 300_000_000)
        #expect(m.checks - atConnect <= 1, "connected: at most one check in 0.3 s at a 0.4 s interval (\(m.checks - atConnect))")
        m.stop()
        let stopped = m.checks
        try await Task.sleep(nanoseconds: 500_000_000)
        #expect(m.checks <= stopped + 1, "stop() ends the loop")
    }

    /// Fix APP_URL in Settings while a health check of the old address is still waiting (up to 5 s for an
    /// unreachable host): the new address must be asked, not only at the next poll 10–30 s later.
    @Test func aConfigChangeDuringACheckAsksTheNewAddress() async throws {
        let t = GatedHealth()
        var c = DictateConfig()
        c.appURL = "http://192.168.1.50:9000"
        let m = ConnectionMonitor(config: { c }, transport: t)
        var done = false
        Task { await m.check(); done = true }
        for _ in 0..<100 where t.pending == 0 { try await Task.sleep(nanoseconds: 5_000_000) }
        #expect(t.urls.count == 1)
        c.appURL = "http://127.0.0.1:9000"                  // Settings saved a new address
        m.configChanged()
        try await Task.sleep(nanoseconds: 50_000_000)
        // Let every reply go (bounded): the old check, and the new one if it was asked.
        for _ in 0..<200 where !done || t.pending > 0 { t.releaseAll(); try await Task.sleep(nanoseconds: 5_000_000) }
        try await Task.sleep(nanoseconds: 50_000_000)
        t.releaseAll()
        #expect(t.urls.contains { $0.hasPrefix("http://127.0.0.1:9000") },
                "the check for the new address was dropped while the old one was in flight (review W3); asked: \(t.urls)")
    }
}
