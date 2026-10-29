// #59 single-key shortcuts, the UI half (headless): the ▾ menu items, the same-key refusal (59e), hints (59b),
// header chip + sidebar ! (59d / 59c / 59f), the Permissions row, the menu-bar key column and Shortcut Mode value,
// the pill's 0.25 s reveal; plus the #59-round fixes: GPU sharing PUT replies in order, SegmentedChoice arrow keys,
// and Settings → Clean up following a console change (poller + a fake app). Fakes only, no TCC.
import DictateCore
import DictateDevices
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

@MainActor func sampleModel() -> DictateModel {
    DictateModel(settings: SettingsModel(path: NSTemporaryDirectory() + "dictate-59ui-\(UUID().uuidString)/dictate.conf"))
}

@MainActor func singleKeyModel(_ d: String = "RightMeta", _ t: String = Chord.defaultTranslate, mode: ShortcutMode = .toggle,
                               im: Bool = true, fn: FnUsage = .doNothing) -> DictateModel {
    let m = sampleModel()
    m.connection = .connected(model: "m", milliseconds: 9)
    m.shortcuts = ShortcutsState().with(.dictate, chord: d).with(.translate, chord: t).with(mode: mode)
    m.permissions = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true, inputMonitoring: im)
    m.fnUsage = fn
    let r = m.shortcuts.resolvedShortcuts()
    func st(_ n: String, _ s: Shortcut?) -> ChordStatus {
        switch s {
        case let .single(k)?: return ChordStatus(name: n, chord: k.storage, display: k.display, registered: im,
                                                 status: im ? 0 : -1, message: im ? "" : HotKeyCenter.blockedMessage, single: true)
        case let .chord(c)?: return ChordStatus(name: n, chord: c.storage, display: c.display, registered: true, status: 0, message: "")
        case nil: return ChordStatus(name: n, chord: "", display: "", registered: false, status: 0, message: "same")
        }
    }
    m.chordStatuses = [st("dictate", r.dictate), st("translate", r.translate)]
    return m
}

@MainActor @Suite struct ShortcutMenuTests {
    let def = Shortcut.chord(try! Chord.parse(Chord.defaultTranslate))

    @Test func itemsAndOrder() {
        let items = ShortcutMenu.items(for: .dictate, current: .single(.rightMeta), other: def)
        let titles: [String] = items.map {
            switch $0 {
            case let .action(t, k, c, _, _, _): return "\(c ? "✓ " : "")\(t)|\(k)"
            case let .header(h): return "[\(h)]"
            case .separator: return "---"
            }
        }
        #expect(titles == ["Record a Shortcut…|", "---", "[Single key]", "✓ Right Command|⌘", "Fn / Globe|🌐",
                           "Right Option|⌥", "---", "Use Default|⌃⌥D"])
    }

    @Test func translateMenuGreysTheDictateKey() {
        let items = ShortcutMenu.items(for: .translate, current: def, other: .single(.rightMeta))
        guard case let .action(_, key, checked, enabled, _, vo) = items[3] else { Issue.record("not an item"); return }
        #expect(key == "Dictate · ⌘" && !enabled && !checked && vo == "Right Command, already the Dictate key")
        guard case let .action(title, k, _, _, _, _) = items.last! else { return }
        #expect(title == "Use Default" && k == "⌃⌥T")
    }

    @Test func actionsWriteTheirStorage() {
        #expect(ShortcutMenu.storage(.record, for: .dictate) == nil)
        #expect(ShortcutMenu.storage(.single(.fn), for: .dictate) == "Fn")
        #expect(ShortcutMenu.storage(.useDefault, for: .dictate) == Chord.defaultDictate)
        #expect(ShortcutMenu.storage(.useDefault, for: .translate) == Chord.defaultTranslate)
    }

    @Test func sameSingleKeyIsRefusedAcrossRows() {
        #expect(ShortcutCapture.checkShortcut("RightMeta", for: .translate, other: .single(.rightMeta))
                == .refused("Right ⌘ is already the Dictate key — pick another."))
        #expect(ShortcutCapture.checkShortcut("RightAlt", for: .dictate, other: .single(.rightAlt))
                == .refused("Right ⌥ is already the Translate key — pick another."))
        #expect(ShortcutCapture.checkShortcut("RightAlt", for: .translate, other: .single(.rightMeta)) == .accepted(.single(.rightAlt)))
        #expect(ShortcutCapture.checkShortcut("Ctrl+Alt+T", for: .translate, other: .single(.rightMeta))
                == .accepted(.chord(try! Chord.parse("Ctrl+Alt+T"))), "a chord never clashes with a single key")
        if case .refused = ShortcutCapture.checkShortcut("Ctrl+Alt+D", for: .translate, other: .chord(try! Chord.parse("Ctrl+Alt+D"))) {
        } else { Issue.record("chord vs chord unchanged") }
    }

    @Test func handEditedSameKeyShowsTheRedLineOnTranslate() {
        let m = singleKeyModel("RightMeta", "RightMeta")
        #expect(m.shortcutProblem(.translate) == "Right ⌘ is already the Dictate key — pick another.")
        #expect(m.translateShortcut == .chord(try! Chord.parse("Ctrl+Alt+T")), "⌃⌥T kept")
        #expect(m.shortcutProblem(.dictate) == nil)
    }
}

@MainActor @Suite struct SingleKeyHintTests {
    @Test func hints() {
        let k = Shortcut.single(.rightMeta)
        #expect(UIText.dictateHint(k) == "Counts only on its own — Right ⌘ + C still copies.")
        #expect(UIText.dictateHint(.single(.fn)) == "Counts only on its own — Fn + ↑ still pages up.")
        #expect(UIText.dictateHint(.chord(try! Chord.parse("Ctrl+Alt+D"))) == "Start and stop a take.")
        #expect(UIText.modeHint(.hold, shortcut: k) == "Hold Right ⌘ and speak — let go to stop.")
        #expect(UIText.modeHint(.toggle, shortcut: k) == "Tap Right ⌘ to start, tap again to stop.")
        #expect(UIText.modeHint(.toggle, shortcut: .chord(try! Chord.parse("Ctrl+Alt+D"))) == "Press ⌃⌥D to start, press again to stop.")
        #expect(UIText.translateHint(.single(.rightAlt), target: "English")
                == "Into English · on its own only — Right ⌥ + E still types an accent.")
        #expect(UIText.translateHint(nil, target: "English") == "A take translated into the target (English).")
        #expect(UIText.shortcutsFooter(k)
                == "Hold to talk: *Hold Right ⌘ and speak — let go to stop.* · Single key: *pressed with another key it never starts a take.*")
        #expect(UIText.shortcutsFooter(.chord(try! Chord.parse("Ctrl+Alt+D"))).contains("A taken combination"))
    }
}

@MainActor @Suite struct SingleKeyHeaderTests {
    func chip(_ m: DictateModel, _ id: String) -> StatusChip? { m.header.rows.flatMap { $0 }.first { $0.id == id } }

    @Test func chipReadsTheKeyAndMode() {
        #expect(chip(singleKeyModel(), "dictate").map { "\($0.lead) \($0.text)" } == "Right ⌘ · Press to start and stop")
        let hold = chip(singleKeyModel(mode: .hold), "dictate")
        #expect(hold?.lead == "Right ⌘" && hold?.text == "· Hold to talk" && hold?.tone == .neutral)
    }

    @Test func inputMonitoringOffWarnsInAmberAndOpensPermissions() {
        let m = singleKeyModel(im: false)
        let c = chip(m, "dictate")
        #expect(c?.text == "· needs Input Monitoring" && c?.tone == .warn && c?.symbol == .warning && c?.page == .permissions)
        #expect(m.inputMonitoringMissing && m.permissionsNeedAttention, "sidebar ! on Permissions")
        #expect(m.shortcutProblem(.dictate) == nil, "not shown as a refused shortcut")
    }

    @Test func chordsNeverNeedInputMonitoring() {
        let m = singleKeyModel(Chord.defaultDictate, im: false)
        #expect(!m.inputMonitoringMissing && !m.permissionsNeedAttention)
        #expect(chip(m, "dictate")?.tone == .neutral)
    }

    @Test func translateSingleKeyWarnsOnTheTranslateChip() {
        let m = singleKeyModel(Chord.defaultDictate, "RightAlt", im: false)
        #expect(chip(m, "translate")?.text == "· needs Input Monitoring" && chip(m, "dictate")?.tone == .neutral)
        #expect(m.singleKey == .rightAlt && m.permissionsNeedAttention)
    }

    @Test(arguments: [(FnUsage.doNothing, false), (.changeInputSource, true), (.emoji, true), (.dictation, true), (.unknown, true)])
    func fnSettingWarns(_ usage: FnUsage, _ warns: Bool) {
        let c = chip(singleKeyModel("Fn", fn: usage), "dictate")
        #expect((c?.text == "· set 🌐 key to Do Nothing" && c?.tone == .warn) == warns, "\(usage)")
        // The 🌐 setting never matters for other keys.
        #expect(chip(singleKeyModel("RightMeta", fn: usage), "dictate")?.tone == .neutral)
    }

    @Test func inputMonitoringWinsOverTheFnSetting() {
        #expect(chip(singleKeyModel("Fn", im: false, fn: .emoji), "dictate")?.text == "· needs Input Monitoring")
    }
}

@MainActor @Suite struct SingleKeyPermissionsTests {
    func row(_ m: DictateModel) -> PermissionRow? { m.permissionsContent.rows.first { $0.kind == .inputMonitoring } }

    @Test func notNeededWithChords() {
        let r = row(singleKeyModel(Chord.defaultDictate, im: false))
        #expect(r?.status == .notNeeded && r?.button == nil && r?.why == PermissionsContent.imWhy)
    }

    @Test func notAllowedWithASingleKey() {
        let r = row(singleKeyModel(im: false))
        #expect(r?.status == .notAllowed && r?.button == .allowInputMonitoring && r?.buttonEnabled == true)
        #expect(r?.why == "To hear Right ⌘ on its own (your single-key shortcut). Not needed for key combinations.")
        #expect(PermissionButton.allowInputMonitoring.title == "Allow Input Monitoring…")
        #expect(PermissionsContent.imOffTitle == "Input Monitoring is off")
        #expect(PermissionsContent.imOffDetail(.rightMeta) == "Without it Whisper Dictate can't hear Right ⌘ on its own.")
    }

    @Test func allowed() {
        let r = row(singleKeyModel())
        #expect(r?.status == .allowed && r?.button == nil)
    }
}

@MainActor @Suite struct SingleKeyMenuBarTests {
    @Test func keyColumnAndModeValue() {
        var i = MenuContent.Input()
        i.connection = .connected(model: "m", milliseconds: 9)
        i.dictateSingle = .rightMeta
        i.shortcutMode = .hold
        let c = MenuContent.make(i)
        #expect(c.dictateKeyText == "Right ⌘" && c.translateKeyText == nil)
        #expect(c.modeValue == "Hold to Talk" && c.dictationKeyFooter == "Dictation key: Right ⌘")
        var l = i
        l.phase = .listening
        let rec = MenuContent.make(l)
        #expect(rec.dictate.title == "Stop and Transcribe" && rec.dictateKeyText == "Right ⌘")
    }

    @Test func chordsHaveNoKeyText() {
        let c = MenuContent.make(MenuContent.Input())
        #expect(c.dictateKeyText == nil && c.dictationKeyFooter == nil && c.modeValue == "Press to Start and Stop")
        var i = MenuContent.Input()
        i.translateSingle = .rightAlt
        let t = MenuContent.make(i)
        #expect(t.translateKeyText == "Right ⌥" && t.dictationKeyFooter == nil, "the footer names the Dictation key only")
        #expect(t != c, "a key change redraws the menu")
    }
}

@MainActor @Suite struct SingleKeyPillTests {
    let content = PillContent.make(PillInput(phase: .listening))

    @Test func aHoldTakeShowsItsPillAfterTheDelay() {
        let p = PillModel()
        #expect(p.update(phase: .listening, previous: .idle, content: content, revealDelay: 0.25) == .revealAfter(0.25))
        #expect(p.shape != .pill && p.revealPending)
        #expect(p.update(phase: .listening, previous: .listening, content: content) == .none, "a tick keeps waiting")
        #expect(p.reveal(live: true) == .show(reposition: true) && p.shape == .pill)
    }

    @Test func aDroppedTakeNeverShowsAPill() {
        let p = PillModel()
        let rest = p.shape
        _ = p.update(phase: .listening, previous: .idle, content: content, revealDelay: 0.25)
        #expect(p.update(phase: .idle, previous: .listening, content: content) == .none, "no flash, no reposition")
        #expect(p.shape == rest)
        #expect(p.reveal(live: false) == .none, "the timer firing late shows nothing")
    }

    @Test func transcribingBeforeTheDelayShowsAtOnce() {
        let p = PillModel()
        _ = p.update(phase: .listening, previous: .idle, content: content, revealDelay: 0.25)
        #expect(p.update(phase: .transcribing, previous: .listening, content: content) == .show(reposition: true))
    }

    @Test func chordTakesShowAtOnce() {
        let p = PillModel()
        #expect(p.update(phase: .listening, previous: .idle, content: content) == .show(reposition: true))
    }
}

@MainActor @Suite struct GpuPolicyOrderTests {
    @Test func onlyTheLatestReplyIsApplied() {
        let s = GpuPolicySync()
        let a = s.beginWrite(), b = s.beginWrite()
        #expect(s.finishWrite(a, .set(.always)) == .drop, "older reply while the newer is pending")
        #expect(s.finishWrite(b, .set(.off)) == .show(.off))
    }

    @Test func anOlderReplyAfterTheLatestRereads() {
        let s = GpuPolicySync()
        let a = s.beginWrite(), b = s.beginWrite()
        #expect(s.finishWrite(b, .set(.off)) == .show(.off))
        #expect(s.finishWrite(a, .set(.always)) == .reread, "the app's order is unknown: ask it")
        #expect(s.accept(read: s.beginRead()), "and that read is kept")
    }

    @Test func aFailedLatestWriteRereadsNotReverts() {
        let s = GpuPolicySync()
        let a = s.beginWrite()
        #expect(s.finishWrite(a, .failed) == .failed("Couldn't change it — Whisper ASR didn't accept the change.", reread: true))
        let b = s.beginWrite()
        #expect(s.finishWrite(b, .wrongPassword) == .failed("Couldn't change it — wrong password (Settings → General).", reread: true))
    }

    @Test func aFailedOlderWriteIsDropped() {
        let s = GpuPolicySync()
        let a = s.beginWrite(), b = s.beginWrite()
        #expect(s.finishWrite(a, .failed) == .drop)
        #expect(s.finishWrite(b, .set(.smart)) == .show(.smart))
    }

    @Test func readsStillNeverUndoAPendingWrite() {
        let s = GpuPolicySync()
        let r = s.beginRead()
        let w = s.beginWrite()
        #expect(!s.accept(read: r) && !s.accept(read: s.beginRead()))
        _ = s.finishWrite(w, .set(.smart))
        #expect(s.accept(read: s.beginRead()))
    }
}

@Suite struct SegmentedKeysTests {
    @Test func arrowsMoveWithoutWrapping() {
        #expect(SegmentedKeys.next(from: 0, count: 3, forward: true) == 1)
        #expect(SegmentedKeys.next(from: 2, count: 3, forward: true) == nil)
        #expect(SegmentedKeys.next(from: 0, count: 3, forward: false) == nil)
        #expect(SegmentedKeys.next(from: 2, count: 3, forward: false) == 1)
        #expect(SegmentedKeys.next(from: nil, count: 3, forward: true) == 0)
        #expect(SegmentedKeys.next(from: nil, count: 3, forward: false) == 2)
        #expect(SegmentedKeys.next(from: 0, count: 0, forward: true) == nil)
    }
}

@MainActor @Suite struct CleanupPollerTests {
    final class Clock {
        var ticks: [@MainActor () -> Void] = []
        var cancels = 0
        var interval: Double = 0
    }

    func poller(_ c: Clock, _ reads: @escaping @MainActor () -> Void) -> CleanupPoller {
        CleanupPoller(schedule: { interval, tick in
            c.interval = interval
            c.ticks.append(tick)
            return { c.cancels += 1 }
        }, refresh: reads)
    }

    @Test func pollsOnlyWhileThePageIsVisibleInAVisibleWindow() {
        let c = Clock()
        var reads = 0
        let p = poller(c) { reads += 1 }
        p.page(visible: true)
        #expect(!p.isPolling, "window not shown yet")
        p.window(visible: true)
        #expect(p.isPolling && c.interval == 10)
        c.ticks.last!()
        #expect(reads == 1)
        p.page(visible: false)
        #expect(!p.isPolling && c.cancels == 1, "another page: stops")
        c.ticks.last!()
        #expect(reads == 1, "a late tick reads nothing")
        p.page(visible: true)
        p.window(visible: false)
        #expect(!p.isPolling && c.cancels == 2, "closed / miniaturised: stops")
    }

    @Test func becomingKeyReadsAtOnceOnTheCleanupPage() {
        let c = Clock()
        var reads = 0
        let p = poller(c) { reads += 1 }
        p.windowBecameKey()
        #expect(reads == 0 && !p.isPolling, "another page: nothing")
        p.page(visible: true)
        p.windowBecameKey()
        #expect(reads == 1 && p.isPolling)
        p.windowBecameKey()
        #expect(reads == 2 && c.ticks.count == 1, "one timer only")
    }
}

/// Owner bug: the text model changed in the console → Settings → Clean up follows (poll tick / window key), with the
/// GET-vs-PUT ordering kept. Real AppClient against the in-process fake app.
@MainActor @Suite(.serialized) struct CleanupFollowsTheConsoleTests {
    func loader(_ m: DictateModel, _ url: String) -> CleanupInfoLoader {
        var cfg = DictateConfig()
        cfg.appURL = url
        return CleanupInfoLoader(model: m, client: { AppClient(config: cfg) })
    }

    @Test func aConsoleChangeShowsOnTheNextPoll() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        let m = sampleModel()
        let l = loader(m, url)
        var pending: Task<Void, Never>? = nil
        var tick: (@MainActor () -> Void)? = nil
        let p = CleanupPoller(schedule: { _, t in tick = t; return {} }, refresh: { pending = l.refresh() })
        p.page(visible: true)
        p.window(visible: true)
        p.windowBecameKey()
        await pending?.value
        #expect(m.textModel == .ready(model: "sample-text-model", source: "LM Studio") && m.gpuPolicy == .smart, "\(m.textModel)")

        // The owner picks another model (and GPU policy) in the console.
        app.update {
            $0.textModelBody = #"{"source": "lmstudio", "model": "other-model", "ready": true, "reason": null}"#
            $0.gpuPolicy = "off"
        }
        tick?()
        await pending?.value
        #expect(m.textModel == .ready(model: "other-model", source: "LM Studio") && m.gpuPolicy == .off)
    }

    @Test func aReadDuringAPendingWriteKeepsTheWrite() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        let m = sampleModel()
        m.gpuPolicy = .smart
        let l = loader(m, url)
        let read = l.refresh()                  // GET starts first …
        let write = l.setGpuPolicy(.always)     // … then the PUT
        await read?.value
        #expect(m.gpuPolicy == .always, "the older GET never flips the change back")
        await write?.value
        #expect(m.gpuPolicy == .always && app.script.gpuPolicy == "always")
    }

    @Test func aFailedWriteRereadsTheAppsValue() async throws {
        let app = FakeApp()
        app.update { $0.password = "right"; $0.gpuPolicy = "off" }
        let url = try await app.start()
        defer { app.stop() }
        let m = sampleModel()
        m.gpuPolicy = .smart                     // stale: the console already set "off"
        let l = loader(m, url)                   // no password → 401
        await l.setGpuPolicy(.always)?.value
        #expect(m.gpuPolicyError == "Couldn't change it — wrong password (Settings → General).")
        #expect(m.gpuPolicy != .smart, "never put back to the stale value")
    }
}

/// #59 fix round, owner (a): a single key is used as Hold to talk — the first single key chosen while the mode is
/// Press to start and stop switches it (with the row's note); afterwards the owner's own mode choice stands.
@MainActor @Suite(.serialized) struct SingleKeyModeSwitchTests {
    func rig(mode: ShortcutMode = .toggle) throws -> (DeviceSession, ShortcutWriter, String) {
        let dir = NSTemporaryDirectory() + "dictate-59-sw-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        try ShortcutsState().with(mode: mode).save(path: dir + "/shortcuts.json")
        let s = DeviceSession(config: DictateConfig(), paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                              logger: DeviceLogger(path: nil), capture: FakeCapture(), devices: FakeDevices.standard, probe: FakeProbe(),
                              pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: FakeHotKeyBackend(),
                              singleKeyBackend: FakeSingleKeyBackend(), singleKeyTimer: FakeTimers().after,
                              interruptions: SystemInterruptions(workspace: NotificationCenter(), distributed: NotificationCenter()),
                              keyRepeatDelay: 0.5)
        s.start()
        return (s, ShortcutWriter(session: s), dir)
    }

    @Test func theFirstSingleKeySwitchesPressToHoldWithANote() throws {
        let (s, w, dir) = try rig()
        defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        #expect(w.set(.dictate, "RightMeta") == nil)
        #expect(s.hotkeys.shortcuts.mode == .hold && ShortcutsState.load(path: s.paths.shortcuts).mode == .hold)
        #expect(w.note?.name == .dictate && w.note?.text == "Single keys work best as Hold to talk — mode changed.")
        // The owner goes back to Press: picking another single key keeps it.
        w.setMode(.toggle)
        #expect(w.set(.dictate, "Fn") == nil)
        #expect(s.hotkeys.shortcuts.mode == .toggle && w.note == nil)
        #expect(w.set(.translate, "RightAlt") == nil && s.hotkeys.shortcuts.mode == .toggle, "not the first single key")
    }

    @Test func alreadyHoldOrAChordChangesNothing() throws {
        let (s, w, dir) = try rig(mode: .hold)
        defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        #expect(w.set(.dictate, "RightMeta") == nil && w.note == nil && s.hotkeys.shortcuts.mode == .hold)
        let (s2, w2, dir2) = try rig()
        defer { s2.stop(); try? FileManager.default.removeItem(atPath: dir2) }
        #expect(w2.set(.dictate, "Ctrl+Alt+Shift+D") == nil && w2.note == nil && s2.hotkeys.shortcuts.mode == .toggle)
    }

    @Test func aRefusedSingleKeyChangesNoMode() throws {
        let (s, w, dir) = try rig()
        defer { s.stop(); try? FileManager.default.removeItem(atPath: dir) }
        #expect(ShortcutWriter.modeAfterChoosing(.single(.fn), current: ShortcutsState()) == .hold)
        #expect(ShortcutWriter.modeAfterChoosing(.single(.fn), current: ShortcutsState().with(mode: .hold)) == nil)
        #expect(ShortcutWriter.modeAfterChoosing(.chord(try! Chord.parse("Ctrl+Alt+D")), current: ShortcutsState()) == nil)
        // Translate = Right ⌥ by hand, the mode Press: Dictate = Right ⌥ is refused, mode untouched.
        try ShortcutsState().with(.translate, chord: "RightAlt").save(path: s.paths.shortcuts)
        s.reload(s.paths.shortcuts)
        #expect(w.set(.dictate, "RightAlt") == "Right ⌥ is already the Translate key — pick another.")
        #expect(s.hotkeys.shortcuts.mode == .toggle && w.note == nil)
    }
}

@MainActor @Suite struct SingleKeyFirstRunHintTests {
    @Test func permissionsHintUsesThe59bWording() {
        var i = PermissionsContent.Input()
        i.permissions = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true)
        i.dictateSingle = .rightMeta
        i.mode = .hold
        #expect(PermissionsContent.make(i).subtitle == "Hold Right ⌘ and speak — let go to stop. Or hold the mic bubble.")
        i.mode = .toggle
        i.bubble = false
        #expect(PermissionsContent.make(i).subtitle == "Tap Right ⌘ to start, tap again to stop.")
        i.dictateSingle = nil
        #expect(PermissionsContent.make(i).subtitle == "Press ⌃⌥D anywhere to dictate.", "chords unchanged")
        let m = singleKeyModel(mode: .hold)
        m.permissions = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true, inputMonitoring: true)
        #expect(m.permissionsContent.subtitle.hasPrefix("Hold Right ⌘ and speak"))
    }
}
