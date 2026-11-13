// P8 GS-5: the clean-up UI logic (#58a Settings page, #58b pill + menu + icon), the G1-S3 open item (a dictate.conf
// fixed on disk clears loadFailed and the "Fix dictate.conf first" hints through the watcher's external() path) and
// the owner-found stale Shortcut mode in Settings. Headless; fakes only.
import DictateCore
import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Darwin
import Foundation
import Testing

@MainActor @Suite struct GS5SettingsTests {
    func file(_ content: String, mode: Int = 0o600) -> String {
        let dir = NSTemporaryDirectory() + "dictate-gs5-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let p = dir + "/dictate.conf"
        FileManager.default.createFile(atPath: p, contents: Data(content.utf8), attributes: [.posixPermissions: mode])
        return p
    }

    /// Review open item (G1-S3): the watcher brings a now-readable file → loadFailed and the hints are cleared.
    @Test func externalClearsLoadFailedAndTheFixFileFirstHints() throws {
        let path = file("APP_URL=http://192.168.1.50:8010\nPASSWORD=x\nMAX_SECONDS=abc\n")
        let s = SettingsModel(path: path)
        #expect(s.loadFailed)
        s.appURL = "not a url"
        #expect(!s.commit([.autoStop, .launchAtLogin]))
        #expect(s.errors[.autoStop] == SettingsModel.fixFileFirst && s.errors[.launchAtLogin] == SettingsModel.fixFileFirst)
        _ = s.commit([.appURL])
        // Fixed in an editor; the watcher (AppDelegate.configReloaded) hands the new file to external().
        try "APP_URL=http://192.168.1.50:8010\nPASSWORD=x\n".write(toFile: path, atomically: false, encoding: .utf8)
        chmod(path, 0o600)
        s.external(try DictateConfig.load(path: path))
        #expect(!s.loadFailed && s.fileError == nil)
        #expect(s.errors.values.allSatisfy { $0 != SettingsModel.fixFileFirst }, "every Fix-the-file hint is gone")
        #expect(s.password == "x", "fields not being edited take the file's values")
        #expect(s.appURL == "not a url", "an edit in progress is kept")
        #expect(s.commit([.autoStop]), "writes are allowed again")
    }

    @Test func cleanupFieldsWriteDictateConf() throws {
        let path = file("APP_URL=http://127.0.0.1:9000\nPASSWORD=keep\n")
        let s = SettingsModel(path: path)
        #expect(s.cleanup == .off && s.cleanupStyle == .light && s.cleanupTimeout == "15", "the owner's defaults")
        s.cleanup = .translateOnly
        #expect(s.commit([.cleanup]))
        s.cleanupStyle = .standard
        #expect(s.commit([.cleanupStyle]))
        s.cleanupTimeout = "30"
        #expect(s.commit([.cleanupTimeout]))
        let c = try DictateConfig.load(path: path)
        #expect(c.cleanup == .translateOnly && c.cleanupStyle == .standard && c.cleanupTimeoutSec == 30 && c.password == "keep")
        let text = try String(contentsOfFile: path, encoding: .utf8)
        #expect(text.contains("CLEANUP=translate-only\n") && text.contains("CLEANUP_STYLE=standard\n") && text.contains("CLEANUP_TIMEOUT_SEC=30\n"))
        s.cleanupTimeout = "200"
        #expect(!s.commit([.cleanupTimeout]))
        #expect(s.errors[.cleanupTimeout] == "Whole seconds from 3 to 120")
        #expect(try DictateConfig.load(path: path).cleanupTimeoutSec == 30, "the last good value stays")
    }

    @Test func anOutsideEditOfTheCleanupKeysReachesTheFields() throws {
        let path = file("CLEANUP=off\n")
        let s = SettingsModel(path: path)
        var c = try DictateConfig.load(path: path)
        c.cleanup = .on
        c.cleanupStyle = .formal
        s.external(c)
        #expect(s.cleanup == .on && s.cleanupStyle == .formal)
    }

    @Test func styleCopyIsTheApprovedSheets() {
        #expect(SettingsModel.styleHint(.light) == "Punctuation and capitals; removes um, uh and stutters. No rewording.")
        #expect(SettingsModel.styleExample(.light) == "e.g. “um so we uh we meet tuesday” → “So we meet Tuesday.”")
        #expect(SettingsModel.modeTitle(.translateOnly) == "Only the translate key")
        #expect(SettingsModel.gpuTitle(.always) == "Always swap")
        #expect(SettingsModel.gpuHint(.smart).lead == "Smart")
    }

    @Test func headerChipFollowsCleanup() {
        var i = StatusHeader.Input()
        // #74-4: the fourth row is the edit chip alone while clean-up is off, then the clean-up chip comes first.
        // #75-5: the assistant chip has its own fifth line.
        #expect(StatusHeader.make(i).rows.count == 5 && StatusHeader.make(i).rows[3].map(\.id) == ["edit"], "no chip while clean-up is off")
        i.cleanup = .on
        #expect(StatusHeader.make(i).rows[3].map(\.id) == ["cleanup", "edit"])
        let chip = StatusHeader.make(i).rows[3].first!
        #expect(chip.text == "Clean up · Light" && chip.tone == .accent && chip.symbol == .sparkle && chip.page == .cleanup)
        i.cleanup = .translateOnly
        i.cleanupStyle = .formal
        #expect(StatusHeader.make(i).rows[3].first!.text == "Clean up · Formal · translate key")
        i.phase = .cleaningUp
        #expect(StatusHeader.make(i).state == "Cleaning up…")
    }
}

/// Owner bug (GS-5): Settings showed "Press to start and stop" after the menu switched to Hold to Talk.
@MainActor @Suite struct GS5ShortcutModeTests {
    func rig() -> (DeviceSession, ShortcutWriter, DictateModel, String) {
        let dir = NSTemporaryDirectory() + "dictate-gs5-sw-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let s = DeviceSession(config: DictateConfig(), paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                              logger: DeviceLogger(path: nil), capture: FakeCapture(), devices: FakeDevices.standard, probe: FakeProbe(),
                              pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: FakeHotKeyBackend(), keyRepeatDelay: 0.5)
        let model = DictateModel(settings: SettingsModel(path: dir + "/dictate.conf"))
        // The app's wiring (AppDelegate.hotkeysChanged).
        s.hotkeys.onStatusChange = { [weak model, weak s] _ in if let s { model?.follow(s.hotkeys) } }
        s.start()
        return (s, ShortcutWriter(session: s), model, dir)
    }

    @Test func aMenuDrivenModeChangeReachesTheModelSettingsReads() {
        let (s, w, model, dir) = rig(); defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        #expect(model.shortcuts.mode == .toggle)
        w.setMode(.hold)                              // StatusMenu → handlers.setMode → ShortcutWriter.setMode
        #expect(model.shortcuts.mode == .hold, "the Shortcuts picker")
        #expect(UIText.modeHint(model.shortcuts.mode, chord: model.dictateShortcut.display) == "Hold ⌃⌥D and speak — let go to stop.")
        let chip = model.header.rows[2].first { $0.id == "dictate" }!
        #expect(chip.text == "· Hold to talk", "the header chip on every page")
        #expect(s.hotkeys.shortcuts.mode == .hold, "the menu's ✓ (read from the session)")
        w.setMode(.toggle)                            // Settings → the picker → actions.setMode
        #expect(model.shortcuts.mode == .toggle && s.hotkeys.shortcuts.mode == .toggle)
    }

    @Test func shortcutsJSONEditedOnDiskReachesTheModel() throws {
        let (s, _, model, dir) = rig(); defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        try ShortcutsState().with(mode: .hold).save(path: s.paths.shortcuts)
        s.reload(s.paths.shortcuts)                   // what the file watcher calls
        #expect(model.shortcuts.mode == .hold)
    }
}

@MainActor @Suite struct GS5PillMenuTests {
    func input(_ p: TakePhase, _ f: (inout PillInput) -> Void = { _ in }) -> PillInput {
        var i = PillInput(phase: p)
        i.text = "So we meet Tuesday."
        i.cleanupStyle = .light
        i.textModel = "google/gemma-4-26b-a4b-qat"
        f(&i)
        return i
    }

    @Test func cleaningUp() {
        let c = PillContent.make(input(.cleaningUp) { $0.phaseSeconds = 3; $0.cleanupTimeout = 15 })
        #expect(c.title == "Cleaning up…" && c.subtitle == "00:03 · gemma-4-26b", "#58b's short name, never cut")
        #expect(c.tooltip?.contains("google/gemma-4-26b-a4b-qat") == true, "the full id in the tooltip")
        #expect(c.action == .pasteAsSpoken && c.action?.label == "As spoken" && c.action?.help == "Paste as spoken")
        #expect(c.cleaning && c.progress == 0.2 && c.glyph == .spinner && c.dwell == nil)
        let retry = PillContent.make(input(.cleaningUp) { $0.cleanupRetry = true })
        #expect(retry.action == nil && retry.dismissible, "the text is already typed: no As spoken; × drops the retry")
        #expect(!c.dismissible)
    }

    @Test func doneStates() {
        let done = PillContent.make(input(.pasted) { $0.cleaned = true })
        #expect(done.title == "Done · cleaned up" && done.glyph == .symbol(.sparkle) && done.action == .copy)
        #expect(done.tooltip == "Cleaned by gemma-4-26b (Light), pasted with ⌘V.")
        #expect(PillContent.make(input(.pasted)).title == "Done · pasted", "not cleaned (guard / off)")
        let copied = PillContent.make(input(.cleanedCopied))
        #expect(copied.title == "Cleaned text copied" && copied.subtitle == "Press ⌘V to use it")
    }

    @Test func asSpokenStates() {
        let slow = PillContent.make(input(.pastedRaw(.tooSlow)))
        #expect(slow.title == "Pasted as spoken" && slow.subtitle == "Clean-up took too long")
        #expect(slow.action == .retryCleanup && slow.action?.help == "Retry clean-up — copies the cleaned text")
        #expect(slow.glyph == .symbol(.asSpoken) && slow.dwell == 8)
        let none = PillContent.make(input(.pastedRaw(.noTextModel)))
        #expect(none.subtitle == "No text model — set one in System → Text model" && none.action == .openWording && none.action?.label == "Set Up")
        let failed = PillContent.make(input(.pastedRaw(.failed("LM Studio isn't answering"))))
        // Fix round (QA): line 2 is the reason alone so it stays readable; the tooltip keeps "Couldn't clean up: …".
        #expect(failed.subtitle == "LM Studio isn't answering")
        #expect(failed.tooltip?.contains("Couldn't clean up: LM Studio isn't answering") == true)
        #expect(PillContent.make(input(.copiedRaw(.tooSlow))).title == "Copied as spoken")
    }

    @Test func dictionaryEcho() {
        let c = PillContent.make(input(.failed(.dictionaryEcho)))
        #expect(c.title == "Didn't paste" && c.subtitle == "That sounded like your dictionary list")
        #expect(c.tone == .error && c.glyph == .symbol(.dictionary) && c.action == .copy, "review S2: Copy")
    }

    @Test func menuAndIcon() {
        var i = MenuContent.Input()
        i.phase = .cleaningUp
        let m = MenuContent.make(i)
        #expect(m.header == "Whisper Dictate · Cleaning up…" && m.showPasteAsSpoken && !m.dictate.enabled)
        i.cleanupRetry = true
        #expect(!MenuContent.make(i).showPasteAsSpoken)
        i.phase = .pastedRaw(.tooSlow)
        #expect(!MenuContent.make(i).showPasteAsSpoken && MenuContent.make(i).header == "Whisper Dictate · Idle")
        #expect(StatusIconKind.kind(phase: .cleaningUp, mode: .translate, connection: .unknown) == .cleaning)
        #expect(StatusIconKind.kind(phase: .cleaningUp, mode: .dictate, connection: .unknown) == .cleaning)
        #expect(StatusIconKind.kind(phase: .pastedRaw(.tooSlow), mode: .dictate, connection: .unknown) == .idle)
    }
}

@MainActor @Suite struct GS5FixRoundUITests {
    @Test func cleanupInfoIsReadOnlyWhenItMatters() {
        let up = ConnectionState.connected(model: "m", milliseconds: 90)
        #expect(CleanupInfoRefresh.onConnection(from: .unreachable, to: up, cleanup: .on))
        #expect(CleanupInfoRefresh.onConnection(from: .checking, to: up, cleanup: .translateOnly))
        #expect(!CleanupInfoRefresh.onConnection(from: .connected(model: "m", milliseconds: 40), to: up, cleanup: .on),
                "a latency change on the 30 s poll reads nothing")
        #expect(!CleanupInfoRefresh.onConnection(from: .unreachable, to: up, cleanup: .off), "clean-up off: nothing")
        var off = DictateConfig(), on = DictateConfig()
        on.cleanup = .on
        #expect(CleanupInfoRefresh.onConfig(from: off, to: on) && !CleanupInfoRefresh.onConfig(from: on, to: on))
        off.cleanupStyle = .formal
        #expect(!CleanupInfoRefresh.onConfig(from: off, to: off))
    }

    @Test func aReadNeverUndoesAPendingWrite() {
        let sync = GpuPolicySync()
        let early = sync.beginRead()
        sync.beginWrite()
        #expect(!sync.accept(read: early), "started before the write")
        let during = sync.beginRead()
        #expect(!sync.accept(read: during), "the write is still pending")
        sync.endWrite()
        #expect(!sync.accept(read: during))
        #expect(sync.accept(read: sync.beginRead()), "a read after the write is kept")
    }

    @Test func shortModelNames() {
        #expect(PillContent.shortModel("google/gemma-4-26b-a4b-qat") == "gemma-4-26b")
        #expect(PillContent.shortModel("qwen3.5-2b") == "qwen3.5-2b")
        #expect(PillContent.shortModel("lfm3-1.7b-instruct") == "lfm3-1.7b")
        #expect(PillContent.shortModel("my-custom-model") == "my-custom-model")
        #expect(PillContent.shortModel(nil) == "text model")
    }

    @Test func headerWarnsWhenCleanupHasNoTextModel() {
        let m = DictateModel(settings: SettingsModel(path: NSTemporaryDirectory() + "gs5-none-\(UUID().uuidString)/dictate.conf"))
        m.connection = .connected(model: "m", milliseconds: 9)
        m.config.cleanup = .on
        m.textModel = .noModel(reason: "")
        #expect(m.header.state == "Ready · no text model" && m.header.stateTone == .warn)
        let chip = m.header.rows[3].first!
        #expect(chip.text == "Clean up · Per app · no text model" && chip.tone == .warn && chip.symbol == .warning,
                "no dictate.conf yet: a new setup is Per app (P8.1 item 2)")
        m.textModel = .cloud
        #expect(m.header.stateTone == .warn)
        m.textModel = .ready(model: "x", source: "LM Studio")
        #expect(m.header.state == "Ready" && m.header.rows[3].first!.tone == .accent)
        m.config.cleanup = .off
        m.textModel = .noModel(reason: "")
        #expect(m.header.state == "Ready", "clean-up off: no warning")
    }

    @Test func menuDuringARetryCleanupLetsANewTakeStart() {
        var i = MenuContent.Input()
        i.phase = .cleaningUp
        i.cleanupRetry = true
        let m = MenuContent.make(i)
        #expect(m.dictate.enabled && m.translate.enabled && m.dictate.title == "Start Dictation" && !m.showPasteAsSpoken)
        #expect(m.header == "Whisper Dictate · Cleaning up…")
    }
}
