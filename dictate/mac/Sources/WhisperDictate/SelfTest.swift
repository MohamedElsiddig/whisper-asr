// `--self-test`: the device layer end to end, headless. Fake microphone (samples fed from a background queue,
// like the audio thread), fake hot-key events (Carbon ids), fake pasteboard and ⌘V poster, fake TCC probe, and
// the in-process fake app on 127.0.0.1 answering the four routes over real HTTP (URLSessionTransport). Every
// file goes to a private temp directory. No microphone, no Accessibility, no display, no TCC prompt, no real
// hot key (it would take ⌃⌥D from the running app), and the real pasteboard is never touched.
// Plain assert runner, so the shipped app does not depend on the CLT's Testing.framework.
import AVFoundation
import CoreAudio
import DictateCore
import DictateDevices
import DictateTestSupport
import DictateUI
import Foundation

final class LineBox: @unchecked Sendable {
    private let lock = NSLock()
    private var items: [String] = []
    var lines: [String] { lock.withLock { items } }
    var text: String { lines.joined(separator: "\n") }
    func add(_ s: String) { lock.withLock { items.append(s) } }
}

@MainActor final class SelfTest {
    private var passed = 0
    private var failed: [String] = []
    private let scratch = NSTemporaryDirectory() + "whisper-dictate-selftest-\(ProcessInfo.processInfo.processIdentifier)"

    func check(_ name: String, _ ok: Bool, _ detail: @autoclosure () -> String = "") {
        if ok {
            passed += 1
            print("  ok    \(name)")
        } else {
            let d = detail()
            failed.append(name)
            print("  FAIL  \(name)\(d.isEmpty ? "" : " — \(d)")")
        }
    }

    func run() async -> Int32 {
        try? FileManager.default.createDirectory(atPath: scratch, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: scratch) }
        print("Whisper Dictate (macOS) device self-test")
        devices()
        resampler()
        await recorder()
        await paster()
        hotkeys()
        permissions()
        await session()
        await streamingPreview()
        await editByVoice()
        await assistantKey()
        await replyCap()
        packaging()
        await windows()
        print("\n\(passed) passed, \(failed.count) failed")
        if !failed.isEmpty { print("failed: " + failed.joined(separator: "; ")) }
        return failed.isEmpty ? 0 : 1
    }

    /// P8.1 item 3: edit by voice end to end — the device session (⌃⌥E as hot key id 4), the SelectionReader with a fake
    /// Accessibility side and its ⌘C fallback on the fake pasteboard, the fake app's /v1/text/edit, the ⌘V paste.
    func editByVoice() async {
        print("edit by voice (fake app on 127.0.0.1)")
        let app = FakeApp()
        app.update { $0.transcript = "make it formal"; $0.editText = "Could you send me the file by tomorrow?" }
        guard let url = try? await app.start() else { check("fake app starts", false); return }
        defer { app.stop() }
        let dir = scratch + "/edit"
        let paths = DeviceSession.Paths(config: dir + "/config/dictate.conf", shortcuts: dir + "/state/shortcuts.json",
                                        permissions: nil)
        try? AtomicFile.write(Data("APP_URL=\(url)\nRESTORE_CLIPBOARD=on\n".utf8), to: paths.config)
        let cfg = (try? DictateConfig.load(path: paths.config)) ?? DictateConfig()
        let lines = LineBox()
        let capture = FakeCapture()
        let pb = FakePasteboard(text: "owner's clipboard")
        let poster = FakeKeyPoster()
        let backend = FakeHotKeyBackend()
        let ax = FakeAccessibility(text: "hey can u send me the file by tmrw thx", editable: true)
        let s = DeviceSession(config: cfg, paths: paths, logger: DeviceLogger(path: nil, sink: lines.add),
                              capture: capture, devices: FakeDevices.standard, probe: FakeProbe(), pasteboard: pb,
                              poster: poster, hotKeyBackend: backend, accessibility: ax, modifierFlags: { 0 },
                              selectionSleep: { _ in await Task.yield() }, inputIdle: { .infinity }, transport: URLSessionTransport(),
                              keyRepeatDelay: 0.5, pollInterval: 0.05, restoreDelay: 0.01, tickInterval: 0.02)
        s.take.frontmostApp = { var a = DictationApp(id: "com.apple.mail", name: "Mail"); a.pid = 42; return a }
        s.start()
        check("⌃⌥E is registered as hot key id 4", backend.registered[HotKeyCenter.editID]?.keyCode == 0x0E)

        func editTake() async {
            backend.press(HotKeyCenter.editID); backend.release(HotKeyCenter.editID)
            await s.take.waitForWork()                       // the selection is read, the microphone opens
            await capture.feed(speech(8000))
            backend.press(HotKeyCenter.editID); backend.release(HotKeyCenter.editID)
            await s.take.waitForWork()
        }

        await editTake()
        check("⌃⌥E: reading → listening → transcribing → editing → typing → done-edited",
              s.take.history == ["reading", "listening", "transcribing", "editing", "typing", "done-edited"], "\(s.take.history)")
        let audio = app.requests(path: "/v1/audio/transcriptions").last
        check("the instruction is uploaded with X-Dictation-Mode: edit", audio?.header("x-dictation-mode") == "edit")
        let edit = app.requests(path: "/v1/text/edit").last
        check("/v1/text/edit gets the selection as selected and the instruction",
              edit?.json?["text"] as? String == "hey can u send me the file by tmrw thx"
                && edit?.json?["instruction"] as? String == "make it formal" && edit?.json?["timeout_sec"] as? Int == 30)
        check("…with the take id and the app headers", edit?.header("x-dictation-id") == s.take.takeID
              && edit?.header("x-dictation-app-id") == "com.apple.mail")
        check("the result is pasted over the selection with ⌘V", poster.posts == 1 && s.take.last?.text == "Could you send me the file by tomorrow?")
        await s.paster.pendingRestore?.value
        check("…and the owner's clipboard comes back", pb.string == "owner's clipboard")
        check("Copy Last Edit Original has the original", s.take.lastEditOriginal == "hey can u send me the file by tmrw thx")
        await s.take.waitForReports()
        let report = app.requests.last { $0.path.hasSuffix("/report") }
        check("the report says pasted, delivered edited", (report?.json?["delivered"] as? String) == "edited"
              && ((report?.json?["paste"] as? [String: Any])?["status"] as? String) == "pasted")
        check("the selection is never in the log", !lines.text.contains("tmrw"), lines.text)

        // The ⌘C fallback: Accessibility answers nothing; the app copies its selection on ⌘C; the clipboard is put back.
        ax.set(focus: AXFocusRead(), now: .some(nil))
        poster.onCommandC = { pb.otherAppCopies("selected via copy") }
        let copiesBefore = poster.copies
        await editTake()
        check("⌘C fallback: one ⌘C, the selection read, the owner's clipboard put back before anything else",
              poster.copies == copiesBefore + 1 && (app.requests(path: "/v1/text/edit").last?.json?["text"] as? String) == "selected via copy",
              "\(s.take.history)")
        check("…and the result is pasted", s.take.phase == .edited)

        // A password field: nothing read, nothing recorded.
        ax.set(secureInput: true)
        let starts = capture.startedWith.count
        backend.press(HotKeyCenter.editID); backend.release(HotKeyCenter.editID)
        await s.take.waitForWork()
        check("secure input: Secure input is on, nothing recorded",
              s.take.phase == .failed(.secureInput) && capture.startedWith.count == starts)
        ax.set(secureInput: false, focus: AXFocusRead())
        poster.onCommandC = nil
        backend.press(HotKeyCenter.editID); backend.release(HotKeyCenter.editID)
        await s.take.waitForWork()
        check("no selection (AX empty, ⌘C copies nothing): Select some text first",
              s.take.phase == .failed(.noSelection) && capture.startedWith.count == starts)

        // A terminal is copy-only.
        ax.set(focus: AXFocusRead(text: "ls -la", editable: true, element: ElementBox(NSObject())), now: .some("ls -la"))
        s.take.frontmostApp = { var a = DictationApp(id: "com.apple.Terminal", name: "Terminal"); a.pid = 7; return a }
        let posts = poster.posts
        await editTake()
        check("Terminal: the edit is copied, never pasted", s.take.phase == .editCopied(.terminal) && poster.posts == posts
              && pb.string == "Could you send me the file by tomorrow?")
        s.stop()
    }

    /// P8.1 item 4: the assistant key end to end — the device session (⌃⌥A as hot key id 5), the fake app's
    /// /v1/assistant (a 202 polled to done, a confirm answered with Go), Copy on the fake pasteboard (never ⌘V), Read
    /// aloud with a fake player, the reports, and neither the command nor the answer in the log.
    func assistantKey() async {
        print("assistant key (fake app on 127.0.0.1)")
        let app = FakeApp()
        let answer = "[sample] Weekly sync: the launch moves to 24 Nov."
        let voice: [String: Any] = ["speech": ["available": true, "model": "paradee", "voice": "Paradee", "reason": NSNull()]]
        app.update {
            $0.transcript = "summarise my last recording"
            $0.assistantAnswers = [FakeApp.assistantReply(status: "running", extra: ["progress": ["step": "summarising part 1 of 2", "done": 0, "total": 2]]),
                                   FakeApp.assistantReply(status: "done", answer: answer, extra: voice)]
        }
        guard let url = try? await app.start() else { check("fake app starts", false); return }
        defer { app.stop() }
        let dir = scratch + "/assistant"
        let paths = DeviceSession.Paths(config: dir + "/config/dictate.conf", shortcuts: dir + "/state/shortcuts.json",
                                        permissions: nil)
        try? AtomicFile.write(Data("APP_URL=\(url)\n".utf8), to: paths.config)
        let cfg = (try? DictateConfig.load(path: paths.config)) ?? DictateConfig()
        let lines = LineBox()
        let capture = FakeCapture()
        let pb = FakePasteboard(text: "owner's clipboard")
        let poster = FakeKeyPoster()
        let backend = FakeHotKeyBackend()
        let s = DeviceSession(config: cfg, paths: paths, logger: DeviceLogger(path: nil, sink: lines.add),
                              capture: capture, devices: FakeDevices.standard, probe: FakeProbe(), pasteboard: pb,
                              poster: poster, hotKeyBackend: backend, transport: URLSessionTransport(),
                              keyRepeatDelay: 0.5, pollInterval: 0.05, restoreDelay: 0.01, tickInterval: 0.02)
        let player = FakeAnswerPlayer()
        s.take.answerPlayer = player
        s.take.assistantPollInterval = 0.02
        s.start()
        check("⌃⌥A is registered as hot key id 5", backend.registered[HotKeyCenter.assistantID]?.keyCode == 0x00
              && backend.registered[HotKeyCenter.assistantID]?.modifiers == 0x1800)

        backend.press(HotKeyCenter.assistantID); backend.release(HotKeyCenter.assistantID)
        await capture.feed(speech(8000))
        backend.press(HotKeyCenter.assistantID); backend.release(HotKeyCenter.assistantID)
        await s.take.waitForWork()
        check("⌃⌥A: listening → transcribing → asking → assistant-done",
              s.take.history == ["listening", "transcribing", "asking", "assistant-done"], "\(s.take.history)")
        check("the command is uploaded with X-Dictation-Mode: assistant",
              app.requests(path: "/v1/audio/transcriptions").last?.header("x-dictation-mode") == "assistant")
        check("/v1/assistant gets the command and the take id",
              app.requests(path: "/v1/assistant").last?.json?["text"] as? String == "summarise my last recording"
                && app.requests(path: "/v1/assistant").last?.header("x-dictation-id") == s.take.takeID)
        check("the 202 task is polled until it is done", app.requests(path: "/v1/assistant/task-1").count == 1)
        check("nothing is pasted (no ⌘V) and the clipboard is untouched", poster.posts == 0 && pb.string == "owner's clipboard")
        check("Copy puts the answer on the clipboard", s.take.copyAnswer() && pb.string == answer && poster.posts == 0)
        check("Read aloud plays the answer with the reply's voice", s.take.speakAnswer())
        for _ in 0..<200 where !player.playing { try? await Task.sleep(nanoseconds: 10_000_000) }
        check("…on this Mac", player.played.count == 1
              && app.requests(path: "/v1/audio/speech").last?.json?["voice"] as? String == "Paradee")
        s.take.dismissAssistant()
        check("closing the card stops it", !player.playing && s.take.phase == .idle)
        await s.take.waitForReports()
        let outcomes = app.requests.filter { $0.path.hasSuffix("/report") }
            .compactMap { ($0.json?["assistant"] as? [String: Any])?["outcome"] as? String }
        check("the reports say copied and spoken", outcomes == ["copied", "spoken"], "\(outcomes)")
        check("neither the command nor the answer is logged",
              !lines.text.contains("summarise my last") && !lines.text.contains("launch moves"), lines.text)

        app.update {
            $0.assistantAnswers = [FakeApp.assistantReply(status: "confirm", intent: "documents", answer: nil, extra: [
                "confirm": ["token": "tok-1", "prompt": "Generate documents with Claude · Anthropic (cloud, paid)?", "expires_sec": 120]]),
                FakeApp.assistantReply(status: "done", answer: "The documents are being written.")]
        }
        backend.press(HotKeyCenter.assistantID); backend.release(HotKeyCenter.assistantID)
        await capture.feed(speech(8000))
        backend.press(HotKeyCenter.assistantID); backend.release(HotKeyCenter.assistantID)
        await s.take.waitForWork()
        check("documents ask first (confirm card)", s.take.phase == .answered(.confirm))
        check("Go answers the token", s.take.answerConfirm(true))
        await s.take.waitForWork()
        check("…and the task runs", s.take.phase == .answered(.done)
              && app.requests(path: "/v1/assistant/confirm").last?.json?["token"] as? String == "tok-1")
        s.stop()
    }

    /// G1-S4: what the bundle build and the menu bar rely on (offscreen drawing only, no window, no status item).
    func packaging() {
        print("packaging")
        let idle = StatusIcon.idle.coverage(), rec = StatusIcon.recording.coverage()
        check("the idle Voice-bars icon draws (template, 18 pt)", idle > 0.05 && StatusIcon.idle.image.isTemplate, "coverage \(idle)")
        check("the recording icon is the filled tile (more ink than idle)", rec > idle + 0.2, "idle \(idle) recording \(rec)")
        check("the app icon renders at 1024 px", AppIcon.bitmap(px: 1024)?.pixelsWide == 1024)
        let set = (try? AppIcon.writeIconset(into: scratch)) ?? ""
        let files = (try? FileManager.default.contentsOfDirectory(atPath: set)) ?? []
        check("the .iconset has the ten files iconutil wants", Set(files) == Set(AppIcon.iconset.map(\.name)), "\(files.sorted())")
        check("--version reads the bundle's versions",
              WhisperDictateMain.versionLine(["CFBundleShortVersionString": "0.1.0", "CFBundleVersion": "7"]) == "Whisper Dictate 0.1.0 (7)")
        check("--version outside the bundle says dev", WhisperDictateMain.versionLine(nil) == "Whisper Dictate dev")
        let lock = InstanceLock(path: scratch + "/lock/dictate.lock")
        check("the single-instance lock is taken", lock.acquire() == .acquired)
        check("a second launch is refused at once", InstanceLock(path: lock.path).acquire() == .held(by: getpid()))
        lock.release()
        check("the relaunch flag names the old pid", SingleInstance.relaunchedFrom([SingleInstance.relaunchFlag, "4242"], me: 1) == 4242)
    }

    /// G1-S3: the windows' content follows the real coordinator — every pill state reached through a session with
    /// fakes, the seven icons distinct, the pill controller's observer added next to the hot keys'.
    func windows() async {
        print("windows (G1-S3)")
        let prints = StatusIcon.allCases.compactMap { $0.fingerprint() }
        check("the seven menu-bar icons draw and differ", prints.count == 7 && Set(prints).count == 7)
        check("every icon is a template image", StatusIcon.allCases.allSatisfy { $0.image.isTemplate })
        let app = FakeApp()
        guard let url = try? await app.start() else { check("fake app starts", false); return }
        defer { app.stop() }
        var cfg = DictateConfig()
        cfg.appURL = url
        cfg.maxSeconds = 0
        let dir = scratch + "/windows"
        try? FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let cap = FakeCapture()
        let s = DeviceSession(config: cfg, paths: .init(config: dir + "/dictate.conf", shortcuts: dir + "/shortcuts.json", permissions: nil),
                              logger: DeviceLogger(path: nil), capture: cap, devices: FakeDevices.standard, probe: FakeProbe(),
                              pasteboard: FakePasteboard(), poster: FakeKeyPoster(), hotKeyBackend: FakeHotKeyBackend(), keyRepeatDelay: 0.5)
        let model = DictateModel(settings: SettingsModel(path: dir + "/dictate.conf"))
        let pill = PillController(take: s.take, app: model)
        var titles: [String] = []
        s.take.observe { _ in
            let c = PillContent.make(pill.input())
            if titles.last != c.title { titles.append(c.title) }
        }
        s.start()
        check("the pill observes next to the hot keys (two observers)", s.take.observerCount == 2)
        s.take.pressed(.menu(.dictate))
        await cap.feed(speech(16_000))
        s.take.pressed(.menu(.dictate))
        _ = await until(5) { s.take.phase.isTerminal }
        check("a take walks the pill through listening → Transcribing… → Done · pasted",
              titles.first == "00:00" && titles.contains("Transcribing…") && titles.last == "Done · pasted", "\(titles)")
        check("the done pill offers Copy and an 8 s dwell", PillContent.make(pill.input()).action == .copy && PillContent.make(pill.input()).dwell == 8)
        app.update { $0.password = "right-one" }
        titles = []
        s.take.pressed(.menu(.dictate))
        await cap.feed(speech(16_000))
        s.take.pressed(.menu(.dictate))
        _ = await until(5) { s.take.phase.isTerminal }
        check("a 401 ends at Wrong password / Open", titles.last == "Wrong password" && PillContent.make(pill.input()).action == .openSettings(.server), "\(titles)")
        check("…and the menu header says so", { var i = MenuContent.Input(); i.phase = s.take.phase; return MenuContent.make(i).header }() == "Whisper Dictate · Wrong password")
        s.take.pressed(.menu(.dictate))
        check("hover cancel: cancel() discards the take", s.take.cancel() && s.take.phase == .idle)
        s.stop()
        await recentMenu(app, url)
    }

    /// #72-4: the status menu's Recent Dictations › (the NSMenu itself), against the fake app's sample list.
    func recentMenu(_ app: FakeApp, _ url: String) async {
        let menu = StatusMenu()
        let titles = menu.menu.items.map(\.title)
        // #74-4: Copy Last Edit Original sits between them (hidden until an edit gave a result).
        check("the menu has Recent Dictations › after Copy Last Transcript (and Add Last Dictation to Notes, Last Answer…, Copy Last Edit Original), no Last transcript quote",
              menu.recent.submenu === menu.recentMenu && !titles.contains("Last transcript")
                && (titles.firstIndex(of: "Add Last Dictation to Notes") ?? -1) == (titles.firstIndex(of: "Copy Last Transcript") ?? -9) + 1
                && (titles.firstIndex(of: MenuContent.lastAnswerTitle) ?? -1) == (titles.firstIndex(of: "Copy Last Transcript") ?? -9) + 2
                && (titles.firstIndex(of: "Copy Last Edit Original") ?? -1) == (titles.firstIndex(of: "Copy Last Transcript") ?? -9) + 3
                && (titles.firstIndex(of: "Recent Dictations") ?? -1) == (titles.firstIndex(of: "Copy Last Transcript") ?? -9) + 4, "\(titles)")
        check("#79-13 A: Add Last Dictation to Notes is always enabled (Q7); #79-14: Open Notes follows Open Whisper ASR",
              menu.addToNotes.isEnabled && menu.addToNotes.target === menu
                && (titles.firstIndex(of: "Open Notes") ?? -1) == (titles.firstIndex(of: "Open Whisper ASR") ?? -9) + 1, "\(titles)")
        check("P12 S4: Open Console… sits right before Open Whisper ASR and targets the menu",
              menu.consoleWindow.target === menu && (titles.firstIndex(of: "Open Console…") ?? -1) == (titles.firstIndex(of: "Open Whisper ASR") ?? -9) - 1, "\(titles)")
        check("#74-4: Edit Selection by Voice follows Translate", (titles.firstIndex(of: MenuContent.editTitle) ?? -1)
                == (titles.firstIndex(of: "Translate into English") ?? -9) + 1, "\(titles)")
        check("#75-5: Ask Assistant follows Edit Selection by Voice", (titles.firstIndex(of: MenuContent.assistantTitle) ?? -1)
                == (titles.firstIndex(of: MenuContent.editTitle) ?? -9) + 1, "\(titles)")
        check("before the first read it says Loading…", menu.recentMenu.items.first?.title == "Loading…" && menu.recentMenu.items.first?.isEnabled == false)
        let ok = #"{"id": "self-test-0001", "created_at": "2026-11-09T13:21:00Z", "status": "ok", "client": "mac", "app": {"id": "com.apple.mail", "name": "Mail"}, "text": {"copy": "[sample] Hi Sara"}, "steps": {}}"#
        let bad = #"{"id": "self-test-0002", "created_at": "2026-11-09T12:37:00Z", "status": "failed", "client": "mac", "app": null, "text": {"copy": null}, "steps": {"transcribe": {"status": "failed", "code": "worker_offline"}}}"#
        app.update { $0.dictationsBody = #"{"items": [\#(ok), \#(bad)], "keep_history": true}"#; $0.password = "" }
        var cfg = DictateConfig()
        cfg.appURL = url
        let loader = RecentDictationsLoader(client: { AppClient(config: cfg, transport: URLSessionTransport(), secrets: MemorySecretStore()) })
        loader.onChange = { [weak menu] m in menu?.updateRecent(m) }
        var clicked: [RecentDictationsAction] = []
        menu.handlers.recent = { clicked.append($0) }
        await loader.menuWillOpen()?.value
        let items = menu.recentMenu.items
        check("the list replaces Loading…: header, 2 rows, separator, Open Dictation History…",
              items.count == 5 && items[0].title == "Click to copy" && items[4].title == "Open Dictation History…", "\(items.map(\.title))")
        check("a failed take is a disabled row with a red Failed",
              items.count == 5 && !items[2].isEnabled && (items[2].attributedTitle?.string.hasSuffix("Failed") ?? false))
        check("a row reads time · line · app and has its VoiceOver label",
              items.count == 5 && items[1].isEnabled && (items[1].attributedTitle?.string.contains("[sample] Hi Sara") ?? false)
                && items[1].accessibilityLabel()?.hasSuffix("Mail, [sample] Hi Sara, copy") == true)
        if items.count == 5, let a = items[1].action { _ = (items[1].target as? NSObject)?.perform(a, with: items[1]) }
        check("a click hands the row's copy action to the app (never a paste)", clicked == [.copy(id: "self-test-0001")], "\(clicked)")
        check("…and the copied text is the whole text.copy", loader.item("self-test-0001")?.text == "[sample] Hi Sara")
        app.update { $0.dictationHistory = false; $0.dictationsBody = nil }
        loader.invalidate()
        await loader.menuWillOpen()?.value
        check("history off: Dictation history is off + Turn On in Whisper ASR…",
              menu.recentMenu.items.map(\.title) == ["Dictation history is off", "Turn On in Whisper ASR…"], "\(menu.recentMenu.items.map(\.title))")
    }

    /// Wait (yielding the main actor, so main-queue timers and level hops run) until `cond` or `timeout`.
    func until(_ timeout: Double = 3, _ cond: () -> Bool) async -> Bool {
        let end = Date().addingTimeInterval(timeout)
        while !cond() {
            if Date() > end { return false }
            try? await Task.sleep(nanoseconds: 5_000_000)
        }
        return true
    }

    // MARK: devices

    func devices() {
        print("devices")
        let all = FakeDevices.standard.list
        let shown = AudioDevices.pickable(all).map(\.name)
        check("the picker hides virtual and aggregate inputs",
              shown == ["MacBook Pro Microphone", "Yeti Stereo Microphone"], "\(shown)")
        check("a configured virtual input stays in the picker",
              AudioDevices.pickable(all, keepUID: "MSTeamsAudioDevice_UID").count == 3)
        let unknown = InputDevice(id: 20, uid: "x", name: "Odd", isDefault: false, transport: 0)
        check("an unknown transport is never hidden", AudioDevices.pickable([unknown]).count == 1)
        check("empty MIC_DEVICE records from the system default",
              AudioDevices.select(uid: "", in: all) == .systemDefault(all[0]))
        check("MIC_DEVICE picks that device", AudioDevices.select(uid: "AppleUSBAudioEngine:Yeti:1", in: all) == .picked(all[1]))
        check("an unplugged MIC_DEVICE falls back to the default",
              AudioDevices.select(uid: "Gone:1", in: all) == .fallback(missingUID: "Gone:1", to: all[0]))
        check("no inputs at all gives no device", AudioDevices.select(uid: "", in: []).device == nil)
        check("transport names", AudioDevices.transportName(kAudioDeviceTransportTypeBluetooth) == "bluetooth"
              && AudioDevices.transportName(0) == "unknown")
    }

    func resampler() {
        print("resampler")
        do {
            let fmt = AVAudioFormat(standardFormatWithSampleRate: 48_000, channels: 2)!
            let r = try Resampler(from: fmt)
            var total = 0
            var peak: Int16 = 0
            for _ in 0..<10 {
                let buf = AVAudioPCMBuffer(pcmFormat: fmt, frameCapacity: 4800)!
                buf.frameLength = 4800
                for ch in 0..<2 {
                    for i in 0..<4800 { buf.floatChannelData![ch][i] = 0.5 * sinf(Float(i) * 2 * .pi * 440 / 48_000) }
                }
                let out = r.convert(buf) ?? []
                total += out.count
                peak = max(peak, out.map { abs($0) }.max() ?? 0)
            }
            check("48 kHz stereo float → 16 kHz mono s16 (1 s ≈ 16 000 samples)", abs(total - 16_000) < 400, "\(total)")
            check("the level survives conversion", peak > 8_000 && peak < 20_000, "\(peak)")
            check("the output format is 16 kHz mono s16",
                  r.output.sampleRate == 16_000 && r.output.channelCount == 1 && r.output.commonFormat == .pcmFormatInt16)
        } catch {
            check("resampler builds", false, error.message)
        }
        let bad = AVAudioFormat(standardFormatWithSampleRate: 0, channels: 1)
        check("a format without a rate is a recorder failure",
              bad.map { (try? Resampler(from: $0)) == nil } ?? true)
    }

    // MARK: recorder

    func recorder() async {
        print("recorder")
        let probe = FakeProbe(mic: .denied)
        let capture = FakeCapture()
        let rec = AudioRecorder(capture: capture, devices: FakeDevices.standard, permissions: probe, tickInterval: 0.02)
        var thrown: DictateError? = nil
        do { try rec.start(deviceUID: "") } catch { thrown = error }
        check("microphone denied → .microphoneDenied (mic-unavailable)", thrown == .microphoneDenied && capture.startedWith.isEmpty)
        probe.set(mic: .notDetermined)
        var asked = false
        rec.onMicrophoneUndetermined = { asked = true }
        thrown = nil
        do { try rec.start(deviceUID: "") } catch { thrown = error }
        check("not asked yet → .microphoneDenied, never a prompt from the recorder", thrown == .microphoneDenied && asked)
        probe.set(mic: .granted)
        capture.startError = .recorderFailed(detail: "engine")
        thrown = nil
        do { try rec.start(deviceUID: "") } catch { thrown = error }
        check("an engine failure → .recorderFailed", thrown == .recorderFailed(detail: "engine"))
        capture.startError = nil
        let empty = AudioRecorder(capture: FakeCapture(), devices: FakeDevices([]), permissions: probe)
        thrown = nil
        do { try empty.start(deviceUID: "") } catch { thrown = error }
        check("no microphone at all → .recorderFailed", thrown == .recorderFailed(detail: "no microphone found"))

        do {
            try rec.start(deviceUID: "AppleUSBAudioEngine:Yeti:1")
            check("MIC_DEVICE opens that device", capture.startedWith.last == 11 && rec.lastChoice?.device?.id == 11)
            await capture.feed(speech(8000))
            let audio = rec.stop()
            check("the take is a 16 kHz mono WAV of what was fed",
                  audio.wav.count == 44 + 16_000 && audio.seconds == 0.5, "\(audio.wav.count)")
            capture.feedLate(speech(800))
            try rec.start(deviceUID: "")
            check("a late chunk of the last take is dropped", rec.stop().wav.count == 44)
            try rec.start(deviceUID: "Unplugged:1")
            check("an unplugged MIC_DEVICE records from the default",
                  capture.startedWith.last == 10 && rec.lastChoice == .fallback(missingUID: "Unplugged:1", to: FakeDevices.standard.list[0]))
            rec.cancel()
            capture.failDeviceID = 11
            try rec.start(deviceUID: "AppleUSBAudioEngine:Yeti:1")
            check("a picked device that fails to start falls back to the default", capture.startedWith.last == 10)
            rec.cancel()
            capture.failDeviceID = nil
        } catch {
            check("recorder starts", false, error.message)
        }

        // Levels and ticks reach the take on the main actor.
        let paster = Paster(pasteboard: FakePasteboard(), poster: FakeKeyPoster(), canPost: { true })
        var cfg = DictateConfig()
        cfg.maxSeconds = 1
        cfg.silenceSec = 0.2
        let take = TakeCoordinator(config: cfg, recorder: rec, paster: paster,
                                   transport: FakeTransportless(), configPath: scratch + "/none.conf")
        rec.take = take
        var levels: [Double] = []
        rec.onLevel = { levels.append($0) }
        take.pressed(.menu(.dictate))
        await capture.feed(speech())
        check("levels reach the pill and the take", await until { !levels.isEmpty } && levels[0] > 0.2, "\(levels)")
        check("the ~100 ms tick ends a take at MAX_SECONDS without levels",
              await until(3) { take.stopReason == .limit }, "\(take.history)")
        await take.waitForWork()
        take.settle()
        take.config.maxSeconds = 30
        take.pressed(.menu(.dictate))
        await capture.feed(speech())
        // Quiet chunks over real time (the tracker counts clock seconds between levels, like the audio thread).
        var silenced = false
        for _ in 0..<40 where !silenced {
            await capture.feed(quiet(1600))
            silenced = await until(0.05) { take.phase != .listening }
        }
        check("quiet after speech auto-stops via the fed levels", silenced && take.stopReason == .silence,
              "\(take.stopReason?.rawValue ?? "-") \(take.history)")
        await take.waitForWork()
        rec.onLevel = nil
        rec.take = nil
    }

    // MARK: paster

    func paster() async {
        print("paster")
        let pb = FakePasteboard(text: "owner's clipboard")
        let poster = FakeKeyPoster()
        let access = Toggle(true)
        let p = Paster(pasteboard: pb, poster: poster, canPost: { access.on }, restoreDelay: 0.01)
        let out = try? await p.deliver("hello", restoreClipboard: true)
        check("with access: ⌘V posted once → .pasted", out == .pasted && poster.posts == 1)
        check("the dictated text is marked transient for clipboard managers", pb.string == "hello" && pb.lastTransient)
        await p.pendingRestore?.value
        check("the owner's clipboard comes back after the delay", pb.string == "owner's clipboard" && pb.restores == 1)

        _ = try? await p.deliver("second", restoreClipboard: true)
        pb.otherAppCopies("copied meanwhile")
        await p.pendingRestore?.value
        check("a clipboard changed meanwhile is not overwritten", pb.string == "copied meanwhile" && pb.restores == 1)

        _ = try? await p.deliver("one", restoreClipboard: true)
        _ = try? await p.deliver("two", restoreClipboard: true)
        await p.pendingRestore?.value
        check("two pastes in a row still restore the owner's clipboard", pb.string == "copied meanwhile")

        _ = try? await p.deliver("keep me", restoreClipboard: false)
        await p.pendingRestore?.value
        check("RESTORE_CLIPBOARD off leaves the text", pb.string == "keep me" && !pb.lastTransient)

        access.on = false
        let posts = poster.posts
        let copied = try? await p.deliver("copy only", restoreClipboard: true)
        check("without Accessibility/post-event: .copied, no ⌘V, text stays",
              copied == .copied && poster.posts == posts && pb.string == "copy only")
        access.on = true
        poster.fails = true
        check("⌘V that cannot be created → .copied", (try? await p.deliver("x", restoreClipboard: false)) == .copied)
        poster.fails = false
        pb.refuseWrites = true
        var err: DictateError? = nil
        do { _ = try await p.deliver("y", restoreClipboard: true) } catch { err = error }
        check("a clipboard that refuses the text → .pasteFailed (typing-failed)", err?.outcome == "typing-failed")
    }

    // MARK: hot keys

    func hotkeys() {
        print("hot keys")
        let backend = FakeHotKeyBackend()
        let center = HotKeyCenter(backend: backend)
        center.apply(ShortcutsState())
        let d = backend.registered[HotKeyCenter.dictateID]
        let t = backend.registered[HotKeyCenter.translateID]
        check("⌃⌥D registers key 0x02 with ⌃⌥ (0x1800)", d?.keyCode == 0x02 && d?.modifiers == 0x1800)
        check("⌃⌥T registers key 0x11 with ⌃⌥", t?.keyCode == 0x11 && t?.modifiers == 0x1800)
        let e = backend.registered[HotKeyCenter.editID]
        check("⌃⌥E (P8.1 item 3) registers key 0x0E with ⌃⌥ as id 4", e?.keyCode == 0x0E && e?.modifiers == 0x1800)
        let a = backend.registered[HotKeyCenter.assistantID]
        check("⌃⌥A (P8.1 item 4) registers key 0x00 with ⌃⌥ as id 5", a?.keyCode == 0x00 && a?.modifiers == 0x1800)
        check("all four report registered", center.statuses.map(\.registered) == [true, true, true, true])
        let calls = backend.registerCalls
        center.apply(ShortcutsState())
        check("unchanged chords are not re-registered", backend.registerCalls == calls)
        var clash = ShortcutsState()
        clash.chords = ["dictate": "Ctrl+Alt+T", "translate": "Alt+Ctrl+T"]
        center.apply(clash)
        check("a clash leaves translate unregistered with a reason",
              backend.registered[HotKeyCenter.translateID] == nil && center.statuses[1].message.contains("same key"))
        backend.refuse[0x02] = HotKeyCenter.existsErr
        center.apply(ShortcutsState())
        check("a refused chord is reported, never claimed",
              center.statuses[0].registered == false && center.statuses[0].message == "another app already uses ⌃⌥D")
        check("repeat window = max(1.0, keyRepeatDelay + 0.3)",
              HotKeyCenter.repeatWindow(keyRepeatDelay: 0.25) == 1.0 && abs(HotKeyCenter.repeatWindow(keyRepeatDelay: 2.0) - 2.3) < 1e-9)
    }

    // MARK: permissions

    func permissions() {
        print("permissions")
        let path = scratch + "/state/permissions.json"
        let probe = FakeProbe(mic: .notDetermined, ax: false, postEvent: false)
        let mon = PermissionMonitor(probe: probe, path: path, interval: 0.05)
        var offers = 0
        mon.onRestartOffer = { offers += 1 }
        mon.start()
        let json = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as? [String: Any]
        check("permissions.json is written at start", json?["microphone"] as? String == "not_determined"
              && json?["accessibility"] as? String == "denied" && json?["pid"] as? Int == Int(getpid()))
        let mode = (try? FileManager.default.attributesOfItem(atPath: path))?[.posixPermissions] as? NSNumber
        check("permissions.json is 0600", mode?.intValue == 0o600)
        check("polls while something is missing", mon.isPolling)
        probe.set(ax: true)
        mon.refresh()
        check("Accessibility granted while running, post-event still off → offer a restart once",
              offers == 1 && mon.needsRestart)
        mon.refresh()
        check("the restart is offered only once", offers == 1)
        let again = (try? JSONSerialization.jsonObject(with: Data(contentsOf: URL(fileURLWithPath: path)))) as? [String: Any]
        check("permissions.json says restart_needed", again?["restart_needed"] as? Bool == true)
        probe.set(mic: .granted, postEvent: true)
        mon.refresh()
        check("all granted: polling stops and the file says granted", !mon.isPolling && !mon.needsRestart
              && ((try? String(contentsOfFile: path, encoding: .utf8)) ?? "").contains(#""accessibility":"granted""#))
        let writes = mon.writes
        mon.refresh()
        check("an unchanged state is not rewritten", mon.writes == writes)
        mon.stop()
    }

    // MARK: session (hot key → mic → fake app → paste)

    func session() async {
        print("session (fake app on 127.0.0.1)")
        let app = FakeApp()
        app.update { $0.password = "s3cret-pw"; $0.transcript = "hello from dictation" }
        guard let url = try? await app.start() else { check("fake app starts", false); return }
        defer { app.stop() }
        let dir = scratch + "/session"
        let paths = DeviceSession.Paths(config: dir + "/config/dictate.conf", shortcuts: dir + "/state/shortcuts.json",
                                        permissions: dir + "/state/permissions.json")
        try? AtomicFile.write(Data("APP_URL=\(url)\nPASSWORD=s3cret-pw\nRESTORE_CLIPBOARD=on\n".utf8), to: paths.config)
        let cfg = (try? DictateConfig.load(path: paths.config)) ?? DictateConfig()
        let lines = LineBox()
        let capture = FakeCapture()
        let pb = FakePasteboard(text: "before")
        let poster = FakeKeyPoster()
        let backend = FakeHotKeyBackend()
        let probe = FakeProbe()
        let s = DeviceSession(config: cfg, paths: paths, logger: DeviceLogger(path: dir + "/dictate.log", sink: lines.add),
                              capture: capture, devices: FakeDevices.standard, probe: probe, pasteboard: pb,
                              poster: poster, hotKeyBackend: backend, transport: URLSessionTransport(),
                              keyRepeatDelay: 0.5, pollInterval: 0.05, restoreDelay: 0.01, tickInterval: 0.02)
        var pill: [String] = []
        s.take.onChange = { pill.append($0.phase.name) }
        s.start()
        check("start registers the four shortcuts", s.hotkeys.statuses.allSatisfy(\.registered) && backend.registered.count == 4)
        check("start writes permissions.json", FileManager.default.fileExists(atPath: paths.permissions!))

        func takeOnce(_ id: UInt32, samples: Int = 8000) async {
            backend.press(id); backend.release(id)
            await capture.feed(speech(samples))
            backend.press(id); backend.release(id)
            await s.take.waitForWork()
        }

        await takeOnce(HotKeyCenter.dictateID)
        check("⌃⌥D press/release → listening → transcribing → typing → done-pasted",
              s.take.history == ["listening", "transcribing", "typing", "done-pasted"], "\(s.take.history)")
        check("the S3 onChange still sees every state (chained)", pill == ["listening", "transcribing", "typing", "done-pasted"], "\(pill)")
        check("the transcript is pasted with ⌘V", pb.string == "hello from dictation" && poster.posts == 1)
        let post = app.requests(path: "/v1/audio/transcriptions").last
        check("the Bearer header carries the password", post?.header("authorization") == "Bearer s3cret-pw")
        check("the WAV sent is the recorded audio", post?.fileBytes?.count == 44 + 16_000)
        check("the vocabulary prompt is sent", post?.formFields["prompt"]?.hasPrefix("Names and terms: SABIC") == true)
        check("esc is not a hot key at rest", backend.registered[HotKeyCenter.escapeID] == nil)

        await takeOnce(HotKeyCenter.translateID)
        check("⌃⌥T posts to /v1/audio/translations", app.requests(path: "/v1/audio/translations").count == 1
              && pb.string == "english text")

        backend.press(HotKeyCenter.dictateID); backend.release(HotKeyCenter.dictateID)
        check("esc becomes a hot key while listening", backend.registered[HotKeyCenter.escapeID]?.keyCode == 0x35)
        backend.press(HotKeyCenter.escapeID)
        check("esc cancels the take and is released again",
              s.take.phase == .idle && s.take.history.last == "cancelled" && backend.registered[HotKeyCenter.escapeID] == nil)

        // Hold mode via shortcuts.json (the watcher notices the file).
        let hold = #"{"mode": "hold", "requested": "hold", "chords": {"dictate": "Ctrl+Shift+Space", "translate": "Ctrl+Alt+T"}, "hold_available": true, "written_at": 1}"#
        try? AtomicFile.write(Data(hold.utf8), to: paths.shortcuts)
        check("a shortcuts.json change re-registers the new chord",
              await until { backend.registered[HotKeyCenter.dictateID]?.keyCode == 0x31 } && s.take.shortcutMode == .hold)
        backend.press(HotKeyCenter.dictateID)
        await capture.feed(speech(8000))
        backend.release(HotKeyCenter.dictateID)
        await s.take.waitForWork()
        check("hold: the release stops and pastes", s.take.stopReason == .holdRelease && s.take.phase == .pasted)

        // Wrong password, fix dictate.conf, Retry (owner decision 55b: current APP_URL / PASSWORD).
        app.update { $0.password = "new-pw" }
        backend.press(HotKeyCenter.dictateID)
        await capture.feed(speech(8000))
        backend.release(HotKeyCenter.dictateID)
        await s.take.waitForWork()
        check("a wrong password ends wrong-password", s.take.phase.name == "wrong-password")
        try? AtomicFile.write(Data("APP_URL=\(url)\nPASSWORD=new-pw\n".utf8), to: paths.config)
        check("a dictate.conf change reaches the next take", await until { s.take.config.password == "new-pw" })
        let starts = capture.startedWith.count
        check("Retry re-sends the kept audio with the new password", s.take.retry())
        await s.take.waitForWork()
        check("…and pastes without recording again", s.take.phase == .pasted && capture.startedWith.count == starts)

        probe.set(mic: .denied)
        backend.press(HotKeyCenter.dictateID); backend.release(HotKeyCenter.dictateID)
        check("microphone off → mic-unavailable", s.take.phase.name == "mic-unavailable")
        probe.set(mic: .granted, ax: false)
        backend.press(HotKeyCenter.dictateID)
        await capture.feed(speech(8000))
        backend.release(HotKeyCenter.dictateID)
        await s.take.waitForWork()
        check("no Accessibility → done-copied", s.take.phase == .copied)
        check("the paste decision refreshes permissions.json",
              ((try? String(contentsOfFile: paths.permissions!, encoding: .utf8)) ?? "").contains(#""accessibility":"denied""#))

        let log = lines.text + ((try? String(contentsOfFile: dir + "/dictate.log", encoding: .utf8)) ?? "")
        check("the passwords never reach the log", !log.contains("s3cret-pw") && !log.contains("new-pw"))
        check("the transcript never reaches the log", !log.contains("hello from dictation"))
        check("hot key registrations are logged", log.contains("hotkeys: register dictate ⌃⌥D status=0"))
        s.stop()
        check("stop releases every hot key", backend.registered.isEmpty)
    }

    // MARK: P8.1 item 5 streaming preview

    /// The preview end to end through the real AudioRecorder (fake capture) and the device session: the samples are read
    /// as a copy while listening, pushed in order, the words reach the take, the DELETE goes out at the release, and the
    /// upload and paste are today's. Then a preview that fails mid-take still pastes.
    func streamingPreview() async {
        print("streaming preview (fake app on 127.0.0.1)")
        let app = FakeApp()
        app.update {
            $0.preview = true
            $0.previewAnswers = [#"{"seq": 1, "stable": "zebra preview", "tentative": "words", "language": "en", "busy": false}"#]
        }
        guard let url = try? await app.start() else { check("fake app starts", false); return }
        defer { app.stop() }
        let dir = scratch + "/preview"
        let paths = DeviceSession.Paths(config: dir + "/config/dictate.conf", shortcuts: dir + "/state/shortcuts.json",
                                        permissions: dir + "/state/permissions.json")
        try? AtomicFile.write(Data("APP_URL=\(url)\nAUTO_STOP_SILENCE=off\n".utf8), to: paths.config)
        let cfg = (try? DictateConfig.load(path: paths.config)) ?? DictateConfig()
        check("PREVIEW is on by default", cfg.preview)
        let lines = LineBox()
        let capture = FakeCapture()
        let pb = FakePasteboard(text: "before")
        let backend = FakeHotKeyBackend()
        let s = DeviceSession(config: cfg, paths: paths, logger: DeviceLogger(path: dir + "/dictate.log", sink: lines.add),
                              capture: capture, devices: FakeDevices.standard, probe: FakeProbe(), pasteboard: pb,
                              poster: FakeKeyPoster(), hotKeyBackend: backend, transport: URLSessionTransport(),
                              keyRepeatDelay: 0.5, pollInterval: 0.05, restoreDelay: 0.01, tickInterval: 0.02)
        s.take.previewTiming = PreviewStreamer.Timing(interval: 0.05, pushDeadline: 1, openDeadline: 1, useServerInterval: false)
        s.start()
        defer { s.stop() }
        var atTranscribing: PreviewSnapshot? = nil
        s.take.observe { t in if t.phase == .transcribing { atTranscribing = t.preview } }
        backend.press(HotKeyCenter.dictateID); backend.release(HotKeyCenter.dictateID)
        for _ in 0..<6 {
            await capture.feed(speech(3200))
            try? await Task.sleep(nanoseconds: 60_000_000)
        }
        check("the words reach the take while listening", await until { s.take.preview.state == .live && s.take.preview.stable == "zebra preview" })
        let copy = s.recorder.samples(since: 6400)
        check("Recorder.samples(since:) is a copy from the offset", copy.offset == 6400 && copy.samples.count == 19_200 - 6400)
        backend.press(HotKeyCenter.dictateID); backend.release(HotKeyCenter.dictateID)
        await s.take.waitForWork()
        await s.take.previewStreamerForTests?.finished()
        check("the take pastes the final transcript, not the preview", s.take.phase == .pasted && pb.string == "hello from dictation")
        check("the upload is the whole recording", app.requests(path: "/v1/audio/transcriptions").last?.fileBytes?.count == 44 + 38_400)
        var next = 0, ordered = true
        for p in app.previewPushes {
            if p.query != "offset=\(next)" { ordered = false }
            next += p.body.count / 2
        }
        check("the pushes carry the samples in order, no gap, no overlap", ordered && next > 0 && next <= 19_200, "\(next)")
        check("the DELETE goes out at the release", await until { app.requests.contains { $0.method == "DELETE" } })
        check("the words stay (dimmed by the pill) while transcribing", atTranscribing?.stable == "zebra preview")
        check("…and go once the take is over", s.take.preview == PreviewSnapshot())

        app.update { $0.previewPushStatus = 502 }
        backend.press(HotKeyCenter.dictateID); backend.release(HotKeyCenter.dictateID)
        for _ in 0..<4 {
            await capture.feed(speech(3200))
            try? await Task.sleep(nanoseconds: 60_000_000)
        }
        check("a failed push stops the preview (· no preview)", await until { s.take.preview.failed })
        backend.press(HotKeyCenter.dictateID); backend.release(HotKeyCenter.dictateID)
        await s.take.waitForWork()
        check("…and the take still uploads and pastes", s.take.phase == .pasted && pb.string == "hello from dictation")
        let log = lines.text + ((try? String(contentsOfFile: dir + "/dictate.log", encoding: .utf8)) ?? "")
        check("the preview's words never reach the log", !log.contains("zebra") && log.contains("preview: opened"))
    }

    // MARK: reply cap

    func replyCap() async {
        print("reply cap")
        let app = FakeApp()
        app.update { $0.audioBody = #"{"text": ""# + String(repeating: "a", count: 5 * 1024 * 1024) + #""}"# }
        guard let url = try? await app.start() else { check("fake app starts", false); return }
        defer { app.stop() }
        var c = DictateConfig()
        c.appURL = url
        var err: DictateError? = nil
        do { _ = try await AppClient(config: c, transport: URLSessionTransport(), secrets: MemorySecretStore()).transcribe(Data([1, 2, 3])) } catch { err = error }
        check("a reply over 4 MB is cut and ends as http-error (no text)", err == .noText, "\(String(describing: err))")
    }
}

@MainActor final class Toggle {
    var on: Bool
    init(_ on: Bool) { self.on = on }
}

/// A transport that answers every request with 503 (the recorder checks never reach the app).
struct FakeTransportless: HTTPTransport {
    func send(_ request: HTTPRequest) async throws(TransportError) -> HTTPResponse {
        HTTPResponse(status: 503, body: Data(#"{"detail": "no worker"}"#.utf8))
    }
}
