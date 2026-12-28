// G1-S3 view logic, headless: every pill / menu / header / permission string and state mapping against the
// approved #55 copy, the shortcut recorder rules, Settings writing dictate.conf (0600, other lines kept), the
// microphone picker list and the connection monitor. No window, no display, no network beyond a fake transport.
import DictateCore
import DictateDevices
@testable import DictateUI
import Foundation
import Testing

func pill(_ p: TakePhase, _ f: (inout PillInput) -> Void = { _ in }) -> PillContent {
    var i = PillInput(phase: p)
    f(&i)
    return PillContent.make(i)
}

@Suite struct FormattingTests {
    @Test func durationsAndClock() {
        #expect(UIText.mmss(12.7) == "00:12" && UIText.mmss(300) == "05:00" && UIText.mmss(-1) == "00:00")
        #expect(UIText.humanDuration(7.84) == "7.8 s" && UIText.humanDuration(12.4) == "12 s" && UIText.humanDuration(300) == "5:00")
    }

    @Test func quoteAndHost() {
        #expect(UIText.quote("  a \n b ") == "“a b”" && UIText.quote("") == "")
        let long = String(repeating: "x", count: 60)
        #expect(UIText.quote(long) == "“" + String(repeating: "x", count: 45) + "…”")
        #expect(UIText.hostPort("http://127.0.0.1:9000/") == "127.0.0.1:9000")
        #expect(UIText.hostPort("https://gpu-laptop") == "gpu-laptop")
        #expect(UIText.hostPort("http://[::1]:9000") == "[::1]:9000")
    }

    @Test func modeWords() {
        #expect(UIText.modeTitle(.toggle) == "Press to Start and Stop" && UIText.modeTitle(.hold) == "Hold to Talk")
        #expect(UIText.modeHint(.toggle, chord: "⌃⌥D") == "Press ⌃⌥D to start, press again to stop.")
        #expect(UIText.modeHint(.hold, chord: "⌃⌥D") == "Hold ⌃⌥D and speak — let go to stop.")
    }
}

@Suite struct PillTests {
    @Test func listeningLines() {
        let d = pill(.listening) { $0.elapsed = 12.3; $0.language = "ar" }
        #expect(d.title == "00:12" && d.subtitle == "Dictate · Arabic" && d.glyph == .bars && d.action == .stop)
        #expect(d.cancellable && d.dwell == nil && !d.translating)
        #expect(pill(.listening) { $0.language = "auto" }.subtitle == "Dictate")
        let t = pill(.listening) { $0.mode = .translate; $0.elapsed = 7 }
        #expect(t.title == "00:07" && t.subtitle == "Translate → English" && t.translating)
        let q = pill(.listening) { $0.elapsed = 15; $0.quiet = 1.2 }
        #expect(q.subtitle == "Dictate · quiet 1.2 s" && q.glyph == .quiet)
        let tq = pill(.listening) { $0.mode = .translate; $0.target = "vi"; $0.quiet = 2.5 }
        #expect(tq.subtitle == "Translate · quiet 2.5 s", "45d: the target gives way to the countdown")
    }

    @Test func microphoneNoticeOnlyAtTheStart() {
        let n = "Using MacBook Pro Microphone"
        let p = pill(.listening) { $0.elapsed = 1; $0.micNotice = n; $0.micNoticeDetail = "why" }
        #expect(p.subtitle == n && p.tooltip == "why")
        #expect(pill(.listening) { $0.elapsed = 5; $0.micNotice = n }.subtitle == "Dictate")
        let a = PillContent.micNotice(missingNotConnected: true, failedDevice: nil, fallbackName: "MacBook Pro Microphone")
        #expect(a?.line == n && a?.detail == "Your saved microphone isn't connected — recording from MacBook Pro Microphone.")
        let b = PillContent.micNotice(missingNotConnected: false, failedDevice: "Yeti", fallbackName: "Built-in")
        #expect(b?.line == "Using Built-in" && b?.detail == "Yeti didn't start — recording from Built-in.")
        #expect(PillContent.micNotice(missingNotConnected: true, failedDevice: nil, fallbackName: nil)?.line == "Using the system default")
        #expect(PillContent.micNotice(missingNotConnected: false, failedDevice: nil, fallbackName: nil) == nil)
    }

    @Test func transcribingLines() {
        #expect(pill(.transcribing) { $0.elapsed = 7.8 }.subtitle == "7.8 s of audio · large-v3-turbo")
        let a = pill(.transcribing) { $0.elapsed = 3.2; $0.stopReason = .silence }
        #expect(a.title == "Transcribing…" && a.subtitle == "Auto-stopped · 3.2 s of audio" && a.glyph == .spinner)
        #expect(!a.cancellable && a.action == nil, "#42a: no cancel once the POST is in")
        #expect(pill(.transcribing) { $0.elapsed = 3.2; $0.stopReason = .interrupted }.subtitle == "Microphone changed · 3.2 s of audio")
        #expect(pill(.transcribing) { $0.phaseSeconds = 21 }.subtitle == "still waiting — the app is busy")
        let l = pill(.transcribing) { $0.elapsed = 300; $0.stopReason = .limit }
        #expect(l.title == "Limit reached" && l.subtitle == "Transcribing 5:00 of audio")
        #expect(pill(.limitReached) { $0.elapsed = 300 }.title == "Limit reached")
        let tr = pill(.translating) { $0.target = "ar" }
        #expect(tr.title == "Translating…" && tr.subtitle == "into Arabic · text model")
        #expect(pill(.typing) { $0.mode = .translate; $0.target = "ar" }.title == "Translating…")
        #expect(pill(.typing) { $0.mode = .translate; $0.target = "en" }.title == "Transcribing…")
    }

    @Test func resultsAndTimings() {
        let p = pill(.pasted) { $0.text = "[sample] Moving the review to Thursday" }
        #expect(p.title == "Done · pasted" && p.subtitle == "“[sample] Moving the review to Thursday”")
        #expect(p.action == .copy && p.dwell == 8 && p.tooltip == "Pasted with ⌘V — if nothing appeared, press Copy.")
        let c = pill(.copied)
        #expect(c.title == "Copied" && c.subtitle == "Press ⌘V to paste" && c.action == .copy && c.dwell == 8 && c.tone == .muted)
        #expect(pill(.idle).isEmpty)
    }

    @Test func errorsWithTheApprovedCopy() {
        let u = pill(.failed(.unreachable(appURL: "x", detail: "refused"))) { $0.appURL = "http://127.0.0.1:9000" }
        #expect(u.title == "Can't reach the app" && u.subtitle == "127.0.0.1:9000" && u.action == .retry && u.tone == .error && u.dwell == 8)
        let w = pill(.failed(.wrongPassword(configPath: "/c")))
        #expect(w.title == "Wrong password" && w.subtitle == "Check Settings → Server" && w.action == .openSettings(.server))
        let m = pill(.failed(.microphoneDenied))
        #expect(m.title == "Microphone is off" && m.subtitle == "Allow it in System Settings" && m.action == .openMicrophone)
        #expect(m.action?.label == "Open")
        let n = pill(.failed(.noSpeech)) { $0.elapsed = 0.4 }
        #expect(n.title == "Nothing heard" && n.subtitle == "0.4 s of audio — try again" && n.action == .retry && n.tone == .muted)
        let t = pill(.failed(.translateFailed(detail: "Couldn't translate — no text model on the app")))
        #expect(t.title == "Couldn't translate" && t.subtitle == "no text model on the app" && t.action == .retry)
        #expect(pill(.failed(.translateFailed(detail: ""))).subtitle == "the app didn't answer")
        #expect(pill(.failed(.recorderFailed(detail: ""))).title == "Couldn't record")
        #expect(pill(.failed(.tooLarge(detail: ""))).action == nil, "nothing kept, nothing to retry")
        #expect(pill(.failed(.rateLimited(retryAfter: 42))).subtitle == "Locked for 42 s — check Settings → Server")
        #expect(pill(.failed(.http(code: 500, detail: "boom"))).subtitle == "HTTP 500 · boom")
        #expect(pill(.failed(.pasteFailed(detail: ""))).title == "Couldn't type")
    }

    @Test func noPillLineCarriesAPassword() {
        // The copy is built from state names and the host, never from PASSWORD.
        let u = pill(.failed(.unreachable(appURL: "", detail: ""))) { $0.appURL = "http://127.0.0.1:9000" }
        #expect(!u.subtitle.contains("pw") && !(u.tooltip ?? "").contains("secret"))
    }
}

@Suite struct MenuAndIconTests {
    func menu(_ f: (inout MenuContent.Input) -> Void) -> MenuContent {
        var i = MenuContent.Input()
        i.connection = .connected(model: "large-v3-turbo", milliseconds: 9)
        f(&i)
        return MenuContent.make(i)
    }

    @Test func idleMenu() {
        let m = menu { $0.lastText = "[sample] Moving the review to Thursday at ten o'clock please" }
        #expect(m.header == "Whisper Dictate · Idle" && m.offline == nil)
        #expect(m.dictate == MenuItemState("Start Dictation", enabled: true))
        #expect(m.translate == MenuItemState("Translate into English", enabled: true))
        #expect(!m.showCancel && m.showShortcutMode && m.mode == .toggle && m.restart == nil)
        #expect(m.lastQuote == "“[sample] Moving the review to Thursday at ten…”")
        #expect(menu { _ in }.lastQuote == nil, "no section before the first take")
        #expect(menu { $0.target = "ar" }.translate.title == "Translate into Arabic")
    }

    @Test func recordingMenus() {
        let r = menu { $0.phase = .listening; $0.elapsed = 12 }
        #expect(r.header == "Whisper Dictate · Recording 00:12" && r.showCancel)
        #expect(r.dictate == MenuItemState("Stop and Transcribe", enabled: true) && !r.translate.enabled)
        let t = menu { $0.phase = .listening; $0.mode = .translate }
        #expect(t.translate == MenuItemState("Stop and Translate", enabled: true) && !t.dictate.enabled)
        let b = menu { $0.phase = .transcribing }
        #expect(b.header == "Whisper Dictate · Transcribing…" && b.dictate == MenuItemState("Transcribing…", enabled: false))
        #expect(!b.translate.enabled && !b.showCancel)
        #expect(menu { $0.phase = .translating; $0.mode = .translate }.translate.title == "Translating…")
        #expect(menu { $0.phase = .failed(.wrongPassword(configPath: "")) }.header == "Whisper Dictate · Wrong password")
    }

    @Test func offlineMenu() {
        let o = menu { $0.connection = .unreachable; $0.lastText = "x" }
        #expect(o.header == nil && o.offline?.title == "Can't reach the app")
        #expect(o.offline?.detail == "127.0.0.1:9000 — is Whisper ASR running?")
        #expect(!o.dictate.enabled && !o.translate.enabled && o.lastQuote == nil && !o.showShortcutMode)
        let f = menu { $0.phase = .failed(.unreachable(appURL: "", detail: "")) }
        #expect(f.offline != nil, "a take that could not reach the app shows the offline block too")
        let live = menu { $0.connection = .unreachable; $0.phase = .listening }
        #expect(live.offline == nil && live.dictate.enabled, "a live take is never hidden behind the offline block")
    }

    @Test func restartItemWaitsForAnIdleTake() {
        #expect(menu { $0.needsRestart = true }.restart == MenuItemState("Restart Whisper Dictate to finish", enabled: true))
        #expect(menu { $0.needsRestart = true; $0.phase = .listening }.restart?.enabled == false)
        #expect(MenuContent.restartTitle == AccessWatch.restartTitle)
    }

    @Test func iconStates() {
        let ok = ConnectionState.connected(model: "m", milliseconds: 1)
        func k(_ p: TakePhase, _ m: TakeMode = .dictate, _ c: ConnectionState = ok) -> StatusIconKind {
            StatusIconKind.kind(phase: p, mode: m, connection: c)
        }
        #expect(k(.idle) == .idle && k(.pasted) == .idle && k(.copied) == .idle)
        #expect(k(.listening) == .recording && k(.limitReached) == .recording)
        #expect(k(.transcribing) == .transcribing && k(.typing) == .transcribing)
        #expect(k(.listening, .translate) == .translating && k(.transcribing, .translate) == .translating)
        #expect(k(.translating, .translate) == .translating)
        #expect(k(.failed(.noSpeech)) == .error && k(.failed(.microphoneDenied)) == .error)
        #expect(k(.failed(.unreachable(appURL: "", detail: ""))) == .offline)
        #expect(k(.idle, .dictate, .unreachable) == .offline && k(.listening, .dictate, .unreachable) == .recording)
        #expect(StatusIconKind.allCases.count == 7)
    }
}

@Suite struct HeaderAndPermissionTests {
    @Test func headerChipsAsDrawn() {
        var i = StatusHeader.Input()
        i.connection = .connected(model: "large-v3-turbo", milliseconds: 96)
        i.permissions = PermissionSnapshot(microphone: .granted, accessibility: false, postEvent: false)
        let h = StatusHeader.make(i)
        #expect(h.state == "Ready" && h.stateTone == .ok)
        #expect(h.rows.map { $0.map(\.text) } == [["Connected · large-v3-turbo · 96 ms"], ["Microphone", "Accessibility · copies instead"],
                                                  ["· Press to start and stop", "→ English"],
                                                  ["Edit selection · needs Accessibility"],     // #74-4: the edit chip
                                                  ["Ask assistant"]])                           // #75-5: its own line
        #expect(h.rows[2].map(\.lead) == ["⌃⌥D", "⌃⌥T"] && h.rows[1][1].tone == .warn && h.rows[1][1].page == .permissions)
        i.mode = .hold
        i.target = "ar"
        #expect(StatusHeader.make(i).rows[2].map(\.text) == ["· Hold to talk", "→ Arabic"])
        i.dictateProblem = "used by another app"
        #expect(StatusHeader.make(i).rows[2][0].tone == .error)
    }

    @Test func headerStateWords() {
        var i = StatusHeader.Input()
        i.connection = .unreachable
        #expect(StatusHeader.make(i).state == "Can't reach the app" && StatusHeader.make(i).rows[0][0].text == "Can't reach 127.0.0.1:9000")
        i.connection = .signInRefused
        #expect(StatusHeader.make(i).state == "Wrong password")
        i.permissions.microphone = .denied
        #expect(StatusHeader.make(i).state == "Needs the microphone")
        i.phase = .listening
        #expect(StatusHeader.make(i).state == "Recording")
        i.configError = "mode 644"
        #expect(StatusHeader.make(i).state == "Settings file not read")
        #expect(StatusHeader.permissionsNeedAttention(PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true), needsRestart: false) == false)
        #expect(StatusHeader.permissionsNeedAttention(PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: false), needsRestart: false))
    }

    func rows(_ f: (inout PermissionsContent.Input) -> Void) -> PermissionsContent {
        var i = PermissionsContent.Input()
        f(&i)
        return PermissionsContent.make(i)
    }

    @Test func freshInstall() {
        let c = rows { _ in }
        #expect(c.title == "Two permissions, then you're set" && !c.done && !c.doneEnabled && c.showLater)
        #expect(c.rows.map(\.status) == [.notAsked, .notAllowed, .notNeeded])
        #expect(c.rows[0].button == .allowMicrophone && c.rows[0].button?.title == "Allow Microphone…" && c.rows[0].prominent)
        #expect(c.rows[1].button == .openAccessibilitySettings && c.rows[1].button?.title == "Open System Settings")
        #expect(c.rows[2].button == nil && c.rows[2].why == "Only for Hold to talk on a single key such as Fn.")
        #expect(c.rows[0].why == "To hear you while you dictate. Required.")
        #expect(PermissionsContent.shouldOpenAtLaunch(PermissionSnapshot(microphone: .notDetermined, accessibility: true, postEvent: true)))
        #expect(!PermissionsContent.shouldOpenAtLaunch(PermissionSnapshot(microphone: .denied, accessibility: false, postEvent: false)))
    }

    @Test func waitingDeniedDoneAndRestart() {
        let w = rows { $0.permissions = PermissionSnapshot(microphone: .granted, accessibility: false, postEvent: false); $0.waitingForAccessibility = true }
        #expect(w.rows[0].status == .allowed && w.rows[1].status == .waiting && w.rows[1].why == PermissionsContent.axWaiting)
        #expect(w.doneEnabled && !w.done)
        let d = rows { $0.permissions = PermissionSnapshot(microphone: .denied, accessibility: true, postEvent: true) }
        #expect(d.rows[0].status == .notAllowed && d.rows[0].button == .openMicrophoneSettings && !d.doneEnabled)
        let done = rows { $0.permissions = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true) }
        #expect(done.done && done.title == "You're set" && !done.showLater)
        #expect(done.subtitle == "Press ⌃⌥D anywhere to dictate, or hold the mic bubble.")
        #expect(rows { $0.permissions = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true); $0.bubble = false }.subtitle == "Press ⌃⌥D anywhere to dictate.")
        let r = rows { $0.permissions = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: false); $0.needsRestart = true }
        #expect(r.rows[1].status == .restart && r.rows[1].button == .restart && r.rows[1].buttonEnabled)
        let rl = rows { $0.permissions = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: false); $0.needsRestart = true; $0.takeLive = true }
        #expect(!rl.rows[1].buttonEnabled, "Restart only when idle")
    }
}

@Suite struct ShortcutCaptureTests {
    @Test func keyPressToStorage() {
        #expect(ShortcutCapture.storage(keyCode: 0x02, control: true, option: true, shift: false, command: false) == "Ctrl+Alt+D")
        #expect(ShortcutCapture.storage(keyCode: 0x69, control: false, option: false, shift: false, command: false) == "F13")
        #expect(ShortcutCapture.storage(keyCode: 0x11, control: true, option: false, shift: true, command: true) == "Ctrl+Shift+Meta+T")
        #expect(ShortcutCapture.storage(keyCode: 0x3F, control: true, option: false, shift: false, command: false) == nil, "fn: not a key")
    }

    @Test func refusalsAndClashes() throws {
        let t = try Chord.parse("Ctrl+Alt+T")
        #expect(ShortcutCapture.check("Ctrl+Alt+D", for: .dictate, other: t) == .accepted(try Chord.parse("Ctrl+Alt+D")))
        #expect(ShortcutCapture.check("Ctrl+Alt+T", for: .dictate, other: t) == .refused("That's already the Translate shortcut — try another."))
        #expect(ShortcutCapture.check("Ctrl+Alt+D", for: .translate, other: try Chord.parse("Alt+Ctrl+D")) == .refused("That's already the Dictate shortcut — try another."))
        #expect(ShortcutCapture.check("Alt+D", for: .dictate, other: t) == .refused("macOS ignores ⌥ or ⌥⇧ alone — add ⌃ or ⌘."))
        #expect(ShortcutCapture.check("Alt+Shift+D", for: .dictate, other: t) == .refused("macOS ignores ⌥ or ⌥⇧ alone — add ⌃ or ⌘."))
        #expect(ShortcutCapture.check("D", for: .dictate, other: t) == .refused("Add ⌃, ⌥, ⇧ or ⌘ — only F1–F20 work alone."))
        if case .accepted = ShortcutCapture.check("F13", for: .dictate, other: t) {} else { Issue.record("F13 alone works") }
        #expect(ShortcutCapture.registrationMessage(registered: false, status: -9878, display: "⌃⌥D") == "That combination is used by another app — try another.")
        #expect(ShortcutCapture.registrationMessage(registered: true, status: 0, display: "⌃⌥D") == nil)
    }
}

@MainActor @Suite struct SettingsModelTests {
    func scratch() -> String {
        let d = NSTemporaryDirectory() + "dictate-ui-\(UUID().uuidString)"
        try! FileManager.default.createDirectory(atPath: d, withIntermediateDirectories: true)
        return d
    }

    @Test func savesAtOnceKeepingOtherLines() throws {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/dictate.conf"
        let original = "# mine\nPASTE_PORTAL=on\nAPP_URL=http://127.0.0.1:9000\nUNKNOWN_KEY=keep\n"
        FileManager.default.createFile(atPath: path, contents: Data(original.utf8), attributes: [.posixPermissions: 0o600])
        let s = SettingsModel(path: path)
        var saved: [(DictateConfig, Bool)] = []
        s.onSaved = { saved.append(($0, $1)) }
        #expect(s.appURL == "http://127.0.0.1:9000" && s.fileError == nil)
        #expect(s.commit() && saved.isEmpty, "nothing changed: no write")
        s.password = "hunter2"
        s.language = "ar"
        s.target = "fr"
        s.restoreClipboard = false
        s.micDevice = "usb-1"
        #expect(s.commit())
        let text = try String(contentsOfFile: path, encoding: .utf8)
        #expect(text.hasPrefix("# mine\nPASTE_PORTAL=on\n") && text.contains("UNKNOWN_KEY=keep"))
        #expect(text.contains("PASSWORD=hunter2") && text.contains("LANGUAGE=ar") && text.contains("TRANSLATE_TARGET=fr"))
        #expect(text.contains("RESTORE_CLIPBOARD=off") && text.contains("MIC_DEVICE=usb-1"))
        let mode = (try FileManager.default.attributesOfItem(atPath: path)[.posixPermissions] as? NSNumber)?.intValue
        #expect(mode == 0o600)
        #expect(saved.count == 1 && saved[0].1 == true, "the password changed: the connection is checked again")
        let back = try DictateConfig.load(path: path)
        #expect(back.password == "hunter2" && back.translateTarget == "fr" && !back.restoreClipboard)
    }

    @Test func badFieldsKeepTheLastGoodValueAndSayWhy() throws {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/dictate.conf"
        let s = SettingsModel(path: path)
        s.appURL = "127.0.0.1:9000"
        s.silenceSec = "-1"
        s.maxSeconds = "ten"
        s.showBubble = false
        #expect(!s.commit())
        #expect(s.errors[.appURL] != nil && s.errors[.silenceSec] != nil && s.errors[.maxSeconds] != nil)
        let c = try DictateConfig.load(path: path)
        #expect(c.exists && c.appURL == DictateConfig.defaultAppURL && !c.showMicBubble, "the good field is still saved")
        s.appURL = "http://192.168.1.50:8010/"
        s.silenceSec = "1,5"
        s.maxSeconds = "60"
        #expect(s.commit() && s.errors.isEmpty)
        let c2 = try DictateConfig.load(path: path)
        #expect(c2.appURL == "http://192.168.1.50:8010" && c2.silenceSec == 1.5 && c2.maxSeconds == 60)
    }

    @Test func openingSettingsNeverCreatesTheFile() {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let s = SettingsModel(path: dir + "/dictate.conf")
        #expect(s.commit())
        #expect(!FileManager.default.fileExists(atPath: dir + "/dictate.conf"))
    }

    @Test func modelOtherAndLanguageKept() throws {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/dictate.conf"
        FileManager.default.createFile(atPath: path, contents: Data("MODEL=distil-large\nLANGUAGE=fr\n".utf8), attributes: [.posixPermissions: 0o600])
        let s = SettingsModel(path: path)
        #expect(s.modelChoice == SettingsModel.otherModel && s.customModel == "distil-large" && s.model == "distil-large")
        #expect(s.languageOptions.map(\.code) == ["auto", "ar", "en", "fr"])
        s.modelChoice = "large-v3-turbo"
        #expect(s.commit())
        #expect(try DictateConfig.load(path: path).model == "large-v3-turbo")
        s.modelChoice = SettingsModel.otherModel
        s.customModel = " "
        #expect(!s.commit() && s.errors[.model] != nil)
    }

    @Test func aRefusedFileIsShownNotOverwritten() {
        let dir = scratch(); defer { try? FileManager.default.removeItem(atPath: dir) }
        let path = dir + "/dictate.conf"
        FileManager.default.createFile(atPath: path, contents: Data("PASSWORD=x\n".utf8), attributes: [.posixPermissions: 0o644])
        let s = SettingsModel(path: path)
        #expect(s.fileError?.contains("group/world") == true)
    }

    @Test func micPicker() {
        let devices = [InputDevice(id: 1, uid: "builtin", name: "MacBook Pro Microphone", isDefault: true, transport: 0x626C746E),
                       InputDevice(id: 2, uid: "usb", name: "Yeti", isDefault: false, transport: 0x75736220),
                       InputDevice(id: 3, uid: "teams", name: "Microsoft Teams Audio", isDefault: false, transport: 0x76697274)]
        #expect(SettingsModel.micOptions(devices, selected: "").map(\.label) == ["System default (MacBook Pro Microphone)", "MacBook Pro Microphone", "Yeti"])
        #expect(SettingsModel.micOptions(devices, selected: "teams").map(\.id) == ["", "builtin", "usb", "teams"], "a chosen virtual input stays")
        let gone = SettingsModel.micOptions(devices, selected: "unplugged")
        #expect(gone.last?.id == "unplugged" && gone.last?.label.contains("not connected") == true)
        #expect(SettingsModel.micOptions([], selected: "").map(\.label) == ["System default"])
    }
}

final class HealthTransport: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    private var _answer: HTTPResponse? = HTTPResponse(status: 200, body: Data(#"{"worker":{"loaded_model":"large-v3-turbo"}}"#.utf8))
    private(set) var count = 0
    var answer: HTTPResponse? {
        get { lock.withLock { _answer } }
        set { lock.withLock { _answer = newValue } }
    }
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        // An older app: no /v1/dictate/state (not counted); a stopped app refuses it like every other route.
        if request.url.path == "/v1/dictate/state", answer != nil { return HTTPResponse(status: 404) }
        lock.withLock { count += 1 }
        guard let a = answer else { throw TransportError("refused") }
        return a
    }
}

@MainActor @Suite struct ConnectionTests {
    @Test func statesFromHealth() async {
        let t = HealthTransport()
        let m = ConnectionMonitor(config: { DictateConfig() }, transport: t)
        var seen: [ConnectionState] = []
        m.onChange = { seen.append($0) }
        await m.check()
        if case let .connected(model, _) = m.state { #expect(model == "large-v3-turbo") } else { Issue.record("\(m.state)") }
        t.answer = nil
        await m.check()
        #expect(m.state == .unreachable)
        t.answer = HTTPResponse(status: 401)
        await m.check()
        #expect(m.state == .signInRefused)
        #expect(seen.first == .checking && seen.count == 4)
    }

    @Test func takeOutcomesAreEvidence() async {
        let t = HealthTransport()
        let m = ConnectionMonitor(config: { DictateConfig() }, transport: t)
        m.observe(.failed(.unreachable(appURL: "", detail: "")))
        #expect(m.state == .unreachable)
        m.observe(.pasted)
        for _ in 0..<100 where !m.state.isConnected { try? await Task.sleep(nanoseconds: 5_000_000) }
        #expect(m.state.isConnected)
        m.observe(.failed(.wrongPassword(configPath: "")))
        #expect(m.state == .signInRefused)
    }
}

@MainActor @Suite struct ModelTests {
    @Test func modelDerivesHeaderPermissionsAndProblems() {
        let dir = NSTemporaryDirectory() + "dictate-ui-\(UUID().uuidString)"
        let m = DictateModel(settings: SettingsModel(path: dir + "/none.conf"))
        m.connection = .connected(model: "cohere", milliseconds: 40)
        m.chordStatuses = [
            ChordStatus(name: "dictate", chord: "Ctrl+Alt+D", display: "⌃⌥D", registered: false, status: -9878, message: "another app already uses ⌃⌥D"),
            ChordStatus(name: "translate", chord: "", display: "", registered: false, status: 0, message: "not registered: same key"),
        ]
        #expect(m.shortcutProblem(.dictate) == "That combination is used by another app — try another.")
        #expect(m.shortcutProblem(.translate) == "Not registered: it is the same key as Dictate.")
        #expect(m.header.rows[2][0].text == "· used by another app" && m.header.rows[2][0].tone == .error)
        #expect(m.connectionFooter == ("App: 127.0.0.1:9000 · connected", true))
        m.permissions = PermissionSnapshot(microphone: .notDetermined, accessibility: false, postEvent: false)
        #expect(m.permissionsNeedAttention && m.permissionsContent.rows[0].status == .notAsked)
        #expect(SettingsPage.allCases.map(\.title) == ["General", "Server", "Shortcuts", "Language & Model", "Clean up", "Recording", "Calls", "Paste", "Permissions"])
    }
}
