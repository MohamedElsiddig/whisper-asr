// QA (independent verification) for P8 GS-5 UI logic: the shortcut-mode fan-out and pill/menu edge cases.
// Headless; fakes only.
import DictateCore
import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

@MainActor @Suite struct QAGS5ShortcutModeTests {
    func rig() -> (DeviceSession, ShortcutWriter, DictateModel, String, Counter) {
        let dir = NSTemporaryDirectory() + "dictate-qa-gs5-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let s = DeviceSession(config: DictateConfig(), paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                              logger: DeviceLogger(path: nil), capture: FakeCapture(), devices: FakeDevices.standard, probe: FakeProbe(),
                              pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: FakeHotKeyBackend(), keyRepeatDelay: 0.5)
        let model = DictateModel(settings: SettingsModel(path: dir + "/dictate.conf"))
        let n = Counter()
        s.hotkeys.onStatusChange = { [weak model, weak s] _ in n.value += 1; if let s { model?.follow(s.hotkeys) } }
        s.start()
        return (s, ShortcutWriter(session: s), model, dir, n)
    }

    @MainActor final class Counter { var value = 0 }

    /// The early-return fix: a mode-only apply notifies; re-applying the same state does not (no churn).
    @Test func modeOnlyApplyNotifiesOnceAndIdenticalApplyIsSilent() {
        let (s, _, model, dir, n) = rig(); defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        let base = n.value
        s.hotkeys.apply(s.hotkeys.shortcuts.with(mode: .hold))
        #expect(n.value == base + 1 && model.shortcuts.mode == .hold && s.take.shortcutMode == .hold)
        s.hotkeys.apply(s.hotkeys.shortcuts)
        #expect(n.value == base + 1, "same chords, same mode: nothing to tell")
    }

    /// Settings → menu: the picker writes through actions.setMode; the menu reads session.hotkeys (its ✓) and the
    /// model (the header chip) — both agree, and the file on disk has the mode.
    @Test func settingsPickerReachesTheMenuAndTheFile() throws {
        let (s, w, model, dir, _) = rig(); defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        model.actions.setMode = { w.setMode($0) }
        model.actions.setMode(.hold)
        #expect(s.hotkeys.shortcuts.mode == .hold && model.shortcuts.mode == .hold)
        var i = MenuContent.Input(); i.shortcutMode = s.hotkeys.shortcuts.mode
        #expect(MenuContent.make(i).mode == .hold)
        #expect(ShortcutsState.load(path: s.paths.shortcuts).mode == .hold)
        // shortcuts.json edited back by another writer → both follow.
        try ShortcutsState.load(path: s.paths.shortcuts).with(mode: .toggle).save(path: s.paths.shortcuts)
        s.reload(s.paths.shortcuts)
        #expect(s.hotkeys.shortcuts.mode == .toggle && model.shortcuts.mode == .toggle)
    }
}

@MainActor @Suite struct QAGS5PillTests {
    @Test func progressIsClampedAndTypingAfterAsSpokenHasNoButton() {
        var i = PillInput(phase: .cleaningUp)
        i.cleanupStyle = .light
        i.phaseSeconds = 40; i.cleanupTimeout = 15
        #expect(PillContent.make(i).progress == 1)
        i.phaseSeconds = -1
        #expect(PillContent.make(i).progress == 0)
        i.phase = .typing
        let t = PillContent.make(i)
        #expect(t.action == nil && t.progress == nil, "As spoken already chosen: no second button")
    }

    @Test func aMultiLineServerReasonIsOneLineOnThePill() {
        #expect(PillContent.fallbackLine(.failed("model\n  crashed")) == "Couldn't clean up: model crashed")
    }

    @Test func noModelNameFallsBackToTextModel() {
        var i = PillInput(phase: .cleaningUp); i.cleanupStyle = .light; i.phaseSeconds = 2
        #expect(PillContent.make(i).subtitle == "00:02 · text model")
    }

    @Test func menuOffersNoRetryLastTakeForAsSpoken() {
        var i = MenuContent.Input(); i.phase = .pastedRaw(.tooSlow); i.canRetry = false
        #expect(!MenuContent.make(i).showRetry && !MenuContent.make(i).showPasteAsSpoken)
    }
}
