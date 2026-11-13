// P8.1 item 3 — the UI words of edit by voice (#74-3 pill states, #74-4 menu + Settings row + header chip), and the
// shortcut recorder / writer with three actions. Pure models and fakes only.
@testable import DictateCore
@testable import DictateDevices
@testable import DictateUI
import DictateTestSupport
import Foundation
import Testing

@Suite("#74-3 pill: the edit take")
struct EditPillTests {
    func pill(_ p: TakePhase, _ f: (inout PillInput) -> Void = { _ in }) -> PillContent {
        var i = PillInput(phase: p)
        i.mode = .edit
        i.textModel = "google/sample-7b-instruct"
        f(&i)
        return PillContent.make(i)
    }

    @Test func listeningShowsTheFirstWordsInPurple() {
        let c = pill(.listening) { $0.elapsed = 3; $0.selectionPreview = EditRules.preview("hey can u send me the file by tmrw thx") }
        #expect(c.title == "00:03" && c.subtitle == "Edit · “hey can u send me the file by…”")
        #expect(c.glyph == .bars && c.cleaning && !c.translating && c.action == .stop && c.cancellable)
        #expect(pill(.listening) { $0.quiet = 1.2; $0.selectionPreview = "“x”" }.subtitle == "Edit · quiet 1.2 s")
    }

    @Test func readingTranscribingEditing() {
        #expect(pill(.reading).title == "Edit selection" && pill(.reading).subtitle == "Reading the selection…")
        #expect(pill(.reading).glyph == .spinner && pill(.reading).dismissible, "review W6: × / esc stop the read")
        #expect(pill(.editing) { $0.instruction = "x"; $0.instructionShortened = true }.subtitle == "Instruction shortened · sample-7b")
        #expect(pill(.transcribing) { $0.elapsed = 1.6 }.subtitle == "the instruction · 1.6 s of audio")
        let e = pill(.editing) { $0.instruction = "make it formal"; $0.phaseSeconds = 15; $0.editTimeout = 30 }
        #expect(e.title == "Editing…" && e.subtitle == "“make it formal” · sample-7b" && e.cleaning)
        #expect(e.dismissible && e.progress == 0.5 && e.action == nil, "× cancels; the purple bar is the budget")
        let typing = pill(.typing) { $0.instruction = "x" }
        #expect(typing.title == "Editing…" && !typing.dismissible && typing.progress == nil)
    }

    @Test func replacedHasOriginalAndResult() {
        let c = pill(.edited)
        #expect(c.title == "Replaced" && c.subtitle == "⌘Z to undo" && c.glyph == .symbol(.edit))
        #expect(c.action == .copyOriginal && c.secondAction == .copyResult && c.dwell == 8)
        #expect(PillAction.copyOriginal.label == "Original" && PillAction.copyResult.label == "Result")
        #expect(PillAction.copyOriginal.help == "Copy the original text" && PillAction.copyResult.help == "Copy the edited text")
        #expect(PillSymbol.edit.systemName == "pencil.line" && PillSymbol.lock.systemName == "lock")
    }

    @Test func copiedInsteadSaysWhy() {
        let words: [(EditCopyReason, String)] = [(.terminal, "Terminal · press ⌘V"), (.moved, "Selection changed · press ⌘V"),
                                                 (.readOnly, "Read-only text · press ⌘V"), (.noAccess, "Accessibility is off · press ⌘V")]
        for (why, line) in words {
            let c = pill(.editCopied(why))
            #expect(c.title == "Edited text copied" && c.subtitle == line && c.action == .copy && c.dwell == 8, "\(why)")
        }
    }

    @Test func refusalsAndErrors() {
        let unchanged = pill(.editUnchanged(reason: "guard:length", op: "shorter"))
        #expect(unchanged.title == "Not changed" && unchanged.subtitle == "Rewrite wasn't shorter" && unchanged.action == nil)
        // The approved [Result]: only when the app sent the refused rewrite, never for guard:empty.
        #expect(pill(.editUnchanged(reason: "guard:language", op: "casual")) { $0.hasRejectedText = true }.action == .copyResult)
        #expect(pill(.editUnchanged(reason: "guard:empty", op: "free")) { $0.hasRejectedText = true }.action == nil)
        let cases: [(DictateError, String, String, PillAction?, Double)] = [
            (.noSelection, "Select some text first", "Then press ⌃⌥E and say the change", nil, 2),
            (.secureField, "Can't edit a password field", "Nothing was read", nil, 2),
            (.secureInput, "Secure input is on", "Nothing was read", nil, 2),
            (.selectionTooLong, "Selection too long to edit", "Max 20 000 characters", nil, 2),
            (.keysHeld, "Release the keys", "then try again", nil, 2),
            (.notAnEdit, "That isn't an edit", "Try “make it shorter”", nil, 8),
            (.editTimeout(seconds: 30), "Edit took too long", "Text unchanged · 30 s", .retryEdit, 8),
            (.editFailed(code: "no_text_model", detail: "x"), "No text model", "Set one in System → Text model · text unchanged", .openWording, 8),
            (.editFailed(code: "model_failed", detail: "the text model failed"), "Couldn't edit", "the text model failed", .retryEdit, 8),
            (.editNeedsAccessibility, "Needs Accessibility", "Edit reads the selection and pastes", .openSettings(.permissions), 8),
            (.noSpeech, "Didn't hear an instruction", "Text unchanged", nil, 8),
        ]
        for (e, title, line, action, dwell) in cases {
            let c = pill(.failed(e))
            #expect(c.title == title && c.subtitle == line && c.action == action && c.dwell == dwell, "\(e): \(c)")
        }
        #expect(pill(.failed(.editTimeout(seconds: 30))).tone == .error)
        #expect(pill(.failed(.secureField)).glyph == .symbol(.lock))
        var dictate = PillInput(phase: .failed(.noSpeech))
        dictate.mode = .dictate
        #expect(PillContent.make(dictate).title == "Nothing heard", "dictation keeps its words")
    }
}

@Suite("#74-4 menu, header chip, Settings row")
struct EditMenuTests {
    func menu(_ f: (inout MenuContent.Input) -> Void = { _ in }) -> MenuContent {
        var i = MenuContent.Input()
        i.connection = .connected(model: "m", milliseconds: 1)
        f(&i)
        return MenuContent.make(i)
    }

    @Test func editSelectionByVoiceAndCopyLastEditOriginal() {
        let idle = menu()
        #expect(idle.edit == MenuItemState("Edit Selection by Voice", enabled: true) && idle.editKeyText == nil)
        #expect(!idle.showCopyEditOriginal)
        #expect(menu { $0.hasEditOriginal = true }.showCopyEditOriginal)
        let off = menu { $0.accessibility = false }
        #expect(!off.edit.enabled && off.editKeyText == "Needs Accessibility")
        #expect(menu { $0.editSingle = .rightAlt }.editKeyText == "Right ⌥")
    }

    @Test func liveTakesDisableTheOtherActions() {
        let listening = menu { $0.phase = .listening; $0.mode = .edit }
        #expect(listening.edit == MenuItemState("Stop and Edit", enabled: true) && !listening.dictate.enabled && !listening.translate.enabled)
        let dictating = menu { $0.phase = .listening; $0.mode = .dictate }
        #expect(!dictating.edit.enabled)
        let editing = menu { $0.phase = .editing; $0.mode = .edit }
        #expect(editing.header == "Whisper Dictate · Editing…" && editing.edit == MenuItemState("Editing…", enabled: false))
        #expect(menu { $0.phase = .edited; $0.mode = .edit }.edit.enabled)
        #expect(StatusIconKind.kind(phase: .editing, mode: .edit, connection: .unknown) == .cleaning)
        #expect(StatusIconKind.kind(phase: .reading, mode: .edit, connection: .unknown) == .transcribing)
        #expect(StatusIconKind.kind(phase: .edited, mode: .edit, connection: .unknown) == .idle)
        #expect(!menu { $0.connection = .unreachable }.edit.enabled)
    }

    @Test func headerChip() {
        var i = StatusHeader.Input()
        let chip = StatusHeader.make(i).rows[3].last!          // #75-5: the assistant chip is on the next line
        #expect(chip.id == "edit" && chip.lead == "⌃⌥E" && chip.text == "Edit selection" && chip.symbol == .pencil && chip.page == .shortcuts)
        i.cleanup = .on
        #expect(StatusHeader.make(i).rows[3].map(\.id) == ["cleanup", "edit"], "after Clean up · Per app, on the same row")
        i.editProblem = "used by another app"
        #expect(StatusHeader.make(i).rows[3][1].tone == .error)
        i.editProblem = nil
        i.permissions = PermissionSnapshot(microphone: .granted, accessibility: false, postEvent: false)
        let ax = StatusHeader.make(i).rows[3][1]
        #expect(ax.tone == .warn && ax.text == "Edit selection · needs Accessibility" && ax.page == .permissions)
        i.phase = .editing
        #expect(StatusHeader.make(i).state == "Editing…")
    }

    @Test func settingsRowHint() {
        #expect(UIText.editHint(.chord(try! Chord.parse("Ctrl+Alt+E")), accessibility: true) == "Select text, press, say how to change it.")
        #expect(UIText.editHint(nil, accessibility: false) == "Needs Accessibility — it reads the selection and pastes.")
    }
}

@Suite("shortcut recorder with three actions", .serialized)
@MainActor
struct EditShortcutUITests {
    @Test func clashesAcrossAllThree() throws {
        let d = Shortcut.chord(try Chord.parse("Ctrl+Alt+D")), t = Shortcut.chord(try Chord.parse("Ctrl+Alt+T"))
        let others: [TakeMode: Shortcut] = [.dictate: d, .translate: t]
        #expect(ShortcutCapture.checkShortcut("Ctrl+Alt+T", for: .edit, others: others) == .refused("That's already the Translate shortcut — try another."))
        #expect(ShortcutCapture.checkShortcut("Ctrl+Alt+D", for: .edit, others: others) == .refused("That's already the Dictate shortcut — try another."))
        #expect(ShortcutCapture.checkShortcut("Ctrl+Alt+E", for: .translate, others: [.dictate: d, .edit: .chord(try Chord.parse("Ctrl+Alt+E"))])
                == .refused("That's already the Edit selection shortcut — try another."))
        #expect(ShortcutCapture.checkShortcut("RightAlt", for: .edit, others: [.dictate: .single(.rightAlt)])
                == .refused("Right ⌥ is already the Dictate key — pick another."))
        #expect(ShortcutCapture.checkShortcut("Ctrl+Alt+E", for: .edit, others: others) == .accepted(.chord(try Chord.parse("Ctrl+Alt+E"))))
        #expect(ShortcutMenu.storage(.useDefault, for: .edit) == "Ctrl+Alt+E")
    }

    @Test func theOptionsMenuGreysTheOtherActionsKeys() {
        let items = ShortcutMenu.items(for: .edit, current: .chord(try! Chord.parse("Ctrl+Alt+E")),
                                       others: [.dictate: .single(.rightMeta), .translate: .single(.fn)])
        var taken: [String] = []
        for case let .action(title, key, _, enabled, _, _) in items where !enabled { taken.append("\(title)|\(key)") }
        #expect(taken == ["Right Command|Dictate · ⌘", "Fn / Globe|Translate · 🌐"], "\(taken)")
        if case let .action(_, key, _, _, _, _)? = items.last { #expect(key == "⌃⌥E") }
    }

    @Test func theWriterSavesAndRegistersTheEditShortcut() throws {
        let dir = NSTemporaryDirectory() + "dictate-edit-sw-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: dir) }
        let b = FakeHotKeyBackend()
        let s = DeviceSession(config: DictateConfig(), paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                              logger: DeviceLogger(path: nil), capture: FakeCapture(), devices: FakeDevices.standard, probe: FakeProbe(),
                              pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: b, keyRepeatDelay: 0.5)
        s.start()
        defer { s.stop() }
        let w = ShortcutWriter(session: s)
        #expect(w.set(.edit, "Ctrl+Alt+D") == "That's already the Dictate shortcut — try another.")
        #expect(w.set(.edit, "Ctrl+Shift+E") == nil)
        #expect(b.registered[HotKeyCenter.editID]?.keyCode == 0x0E && s.hotkeys.shortcuts.chord(.edit).storage == "Ctrl+Shift+E")
        #expect(w.set(.dictate, "Ctrl+Shift+E") == "That's already the Edit selection shortcut — try another.")
        w.reset()
        #expect(s.hotkeys.shortcuts.chord(.edit).storage == "Ctrl+Alt+E")
        // A single key for edit as the first single key switches to Hold to talk (#59 rule).
        #expect(w.set(.edit, "RightAlt") == nil && s.hotkeys.shortcuts.mode == .hold && w.note?.name == .edit)
    }

    @Test func theModelNamesTheEditProblem() {
        let m = DictateModel(settings: SettingsModel(path: NSTemporaryDirectory() + "dictate-edit-\(UUID().uuidString).conf"))
        var st = ShortcutsState()
        st.chords = ["dictate": "RightAlt", "edit": "RightAlt"]
        m.shortcuts = st
        #expect(m.shortcutProblem(.edit) == "Right ⌥ is already the Dictate key — pick another.")
        #expect(m.editShortcut == .chord(try! Chord.parse("Ctrl+Alt+E")))
        m.chordStatuses = [ChordStatus(name: "edit", chord: "", display: "", registered: false, status: 0, message: "not registered: …")]
        m.shortcuts = ShortcutsState()
        #expect(m.shortcutProblem(.edit) == "Not registered: it is the same key as another shortcut.")
        #expect(m.header.rows[3].last!.text == "· not registered")
    }
}
