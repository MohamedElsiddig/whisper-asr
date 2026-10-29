// The menu-bar app: NSStatusItem + menu, ⌃⌥D / ⌃⌥T hotkeys (press + release logged), record → POST → paste.
// Spike rules: hybrid hold/toggle (a press starts; a release after ≥ 0.4 s stops = hold; otherwise the next
// press stops = toggle). Every terminal state settles back to idle.
import AppKit
import Observation
import SwiftUI
import UserNotifications

final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    enum State: String { case idle, recording, transcribing }

    private var item: NSStatusItem!
    private let hotkeys = HotkeyManager()
    private let recorder = Recorder()
    private var config = DictateConfig()
    private var state = State.idle
    private var translateTake = false
    private var pressedAt = Date.distantPast
    private var silence = SilenceTracker()
    private var startedAt = Date()
    private var window: NSWindow?
    private var access = AccessWatch()
    private var accessTimer: Timer?
    private var lastAccess: (ax: Bool, postEvent: Bool)?
    private var restartAlertPending = false
    private var loggedMics = ""

    func applicationDidFinishLaunching(_ note: Notification) {
        DictateLog.toFile = true
        DictateLog.write("launch pid=\(ProcessInfo.processInfo.processIdentifier) bundle=\(Bundle.main.bundleIdentifier ?? "-")")
        do { config = try DictateConfig.load() } catch {
            DictateLog.write("config: \(error) — using defaults")
        }
        DictateLog.write("permissions at launch: \(Permissions.report().filter { $0.key != "at" })")
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        item.button?.image = StatusIcon.idle.image
        let menu = NSMenu()
        menu.delegate = self
        item.menu = menu

        DictateLog.write("hotkeys: install handler status=\(hotkeys.installHandler())")
        hotkeys.onEvent = { [weak self] name, pressed in self?.hotkey(name: name, pressed: pressed) }
        registerHotkeys()
        recorder.onLevel = { [weak self] rms in
            DispatchQueue.main.async { self?.level(rms) }
        }
        _ = pickableMics()
        checkAccess()
    }

    private func registerHotkeys() {
        for (name, spelling) in [("dictate", "Ctrl+Alt+D"), ("translate", "Ctrl+Alt+T")] {
            do {
                let chord = try Chord.parse(spelling)
                let st = hotkeys.register(name: name, chord: chord)
                DictateLog.write("hotkeys: register \(name) \(chord.display) status=\(st)\(st == noErr ? "" : " (DEAD — not available)")")
            } catch { DictateLog.write("hotkeys: \(name): \(error)") }
        }
    }

    // MARK: Accessibility watch (poll 1 s while untrusted; "Restart to finish" when only a relaunch helps)

    private func checkAccess() {
        let now = Permissions.pasteAccess()
        if lastAccess == nil || lastAccess! != now {
            DictateLog.write("permissions: ax_trusted=\(now.ax) post_event=\(now.postEvent)")
            lastAccess = now
        }
        let step = access.observe(ax: now.ax, postEvent: now.postEvent)
        if step.poll && accessTimer == nil {
            DictateLog.write("permissions: polling Accessibility every 1 s")
            let t = Timer(timeInterval: 1, repeats: true) { [weak self] _ in self?.checkAccess() }
            RunLoop.main.add(t, forMode: .common)       // .common: keeps firing while the menu is open
            accessTimer = t
        } else if !step.poll, let t = accessTimer {
            t.invalidate()
            accessTimer = nil
            DictateLog.write("permissions: polling stopped (ax_trusted=\(now.ax) post_event=\(now.postEvent))")
        }
        if step.offerRestart {
            DictateLog.write("permissions: Accessibility granted but post-event access needs a restart — offering it")
            restartAlertPending = true
        }
        showRestartAlertIfIdle()
    }

    /// Never interrupt a take with a modal alert: wait until idle.
    private func showRestartAlertIfIdle() {
        guard restartAlertPending, state == .idle else { return }
        restartAlertPending = false
        guard access.needsRestart else { return }
        let alert = NSAlert()
        alert.messageText = AccessWatch.restartTitle
        alert.informativeText = AccessWatch.restartBody
        alert.addButton(withTitle: "Restart")
        alert.addButton(withTitle: "Later")
        NSApp.activate(ignoringOtherApps: true)
        if alert.runModal() == .alertFirstButtonReturn { relaunch() }
        else { DictateLog.write("permissions: restart postponed (menu item stays; paste copies only until then)") }
    }

    /// Start a new instance of this bundle, then quit. Hotkeys are released first so the new one can register them.
    @objc private func relaunch() {
        guard state == .idle else { DictateLog.write("relaunch: busy (\(state.rawValue)) — try again when idle"); return }
        let url = Bundle.main.bundleURL
        DictateLog.write("relaunch: opening a new instance of \(url.path)")
        hotkeys.unregisterAll()
        let cfg = NSWorkspace.OpenConfiguration()
        cfg.createsNewApplicationInstance = true
        cfg.activates = false
        NSWorkspace.shared.openApplication(at: url, configuration: cfg) { [weak self] app, error in
            DispatchQueue.main.async {
                if let error {
                    DictateLog.write("relaunch: failed: \(error) — staying up")
                    self?.registerHotkeys()
                    return
                }
                DictateLog.write("relaunch: new pid \(app.map { String($0.processIdentifier) } ?? "?") — quitting")
                NSApp.terminate(nil)
            }
        }
    }

    /// Picker inputs (virtual/aggregate hidden); logs the list whenever it changes.
    private func pickableMics() -> [InputDevice] {
        let all = AudioDevices.inputs()
        let shown = AudioDevices.pickable(all, keepUID: config.micDevice)
        let desc = all.map { d in
            "\(d.name) [\(AudioDevices.transportName(d.transport))]\(shown.contains { $0.uid == d.uid } ? "" : " HIDDEN")"
        }.joined(separator: ", ")
        if desc != loggedMics {
            DictateLog.write("mic: \(shown.count) of \(all.count) inputs shown: \(desc)")
            loggedMics = desc
        }
        return shown
    }

    // MARK: menu (rebuilt on open so permission/device state is current)

    func menuNeedsUpdate(_ menu: NSMenu) {
        menu.removeAllItems()
        let p = Permissions.report()
        func add(_ title: String, _ action: Selector?, key: String = "") -> NSMenuItem {
            let mi = NSMenuItem(title: title, action: action, keyEquivalent: key)
            mi.target = self
            menu.addItem(mi)
            return mi
        }
        _ = add("Whisper Dictate (spike) — \(state.rawValue)", nil)
        if access.needsRestart { _ = add(AccessWatch.restartTitle + "…", #selector(relaunch)) }
        _ = add(state == .recording ? "Stop and transcribe  ⌃⌥D" : "Start dictation  ⌃⌥D", #selector(menuToggle))
        _ = add("Translate to English  ⌃⌥T", #selector(menuTranslate))
        menu.addItem(.separator())
        let mics = NSMenuItem(title: "Microphone", action: nil, keyEquivalent: "")
        let sub = NSMenu()
        let sys = NSMenuItem(title: "System default", action: #selector(pickMic(_:)), keyEquivalent: "")
        sys.target = self; sys.representedObject = ""; sys.state = config.micDevice.isEmpty ? .on : .off
        sub.addItem(sys)
        for d in pickableMics() {
            let mi = NSMenuItem(title: d.name + (d.isDefault ? " (default)" : ""), action: #selector(pickMic(_:)), keyEquivalent: "")
            mi.target = self; mi.representedObject = d.uid; mi.state = config.micDevice == d.uid ? .on : .off
            sub.addItem(mi)
        }
        mics.submenu = sub
        menu.addItem(mics)
        menu.addItem(.separator())
        _ = add("Microphone: \(p["microphone"] ?? "?")", nil)
        _ = add("Accessibility: \(p["accessibility"] ?? "?") · post-event: \(p["post_event"] ?? "?")", nil)
        _ = add("Request Microphone access…", #selector(requestMic))
        _ = add("Request Accessibility (opens prompt)…", #selector(requestAX))
        _ = add("Open Privacy → Accessibility", #selector(openAX))
        _ = add("Paste test (types a sample via ⌘V)", #selector(pasteTest))
        _ = add("Test notification", #selector(testNotification))
        _ = add("Spike window (SwiftUI)…", #selector(showWindow))
        for r in hotkeys.registrations.values.sorted(by: { $0.name < $1.name }) {
            _ = add("Hotkey \(r.name) \(r.chord.display): \(r.status == noErr ? "registered" : "FAILED \(r.status)")", nil)
        }
        menu.addItem(.separator())
        _ = add("Quit", #selector(quit), key: "q")
    }

    @objc private func menuToggle() { press(translate: false); release(translate: false, force: false) }
    @objc private func menuTranslate() { press(translate: true); release(translate: true, force: false) }
    @objc private func pickMic(_ sender: NSMenuItem) {
        config.micDevice = sender.representedObject as? String ?? ""
        DictateLog.write("mic: picked \(config.micDevice.isEmpty ? "system default" : config.micDevice) (not saved in the spike)")
    }
    @objc private func requestMic() {
        Permissions.requestMicrophone { ok in DictateLog.write("permissions: microphone request → \(ok)") }
    }
    @objc private func requestAX() { Permissions.promptAccessibility() }
    @objc private func openAX() { Permissions.openPrivacyPane("Privacy_Accessibility") }
    @objc private func quit() { hotkeys.unregisterAll(); NSApp.terminate(nil) }

    @objc private func pasteTest() {
        DictateLog.write("paste test in 3 s — focus a text field (e.g. TextEdit)")
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { [weak self] in
            let out = Paster.paste("Whisper Dictate paste test — مرحبا ✓", restore: self?.config.restoreClipboard ?? true)
            DictateLog.write("paste test: \(out.rawValue)")
            self?.checkAccess()
        }
    }

    @objc private func testNotification() {
        let c = UNUserNotificationCenter.current()
        c.requestAuthorization(options: [.alert]) { ok, err in
            DictateLog.write("notifications: authorization \(ok) \(err.map { "\($0)" } ?? "")")
            guard ok else { return }
            let content = UNMutableNotificationContent()
            content.title = "Whisper Dictate"
            content.body = "Notification from an ad-hoc signed bundle."
            c.add(UNNotificationRequest(identifier: UUID().uuidString, content: content, trigger: nil)) { e in
                DictateLog.write("notifications: post \(e.map { "\($0)" } ?? "ok")")
            }
        }
    }

    @objc private func showWindow() {
        if window == nil {
            let w = NSWindow(contentViewController: NSHostingController(rootView: SpikeView()))
            w.title = "Whisper Dictate spike"
            w.isReleasedWhenClosed = false
            window = w
        }
        NSApp.activate(ignoringOtherApps: true)
        window?.makeKeyAndOrderFront(nil)
    }

    // MARK: hotkeys and takes

    private func hotkey(name: String, pressed: Bool) {
        DictateLog.write("hotkey \(name) \(pressed ? "PRESSED" : "RELEASED") state=\(state.rawValue)")
        if pressed { press(translate: name == "translate") } else { release(translate: name == "translate", force: false) }
    }

    private func press(translate: Bool) {
        pressedAt = Date()
        switch state {
        case .idle: startTake(translate: translate)
        case .recording: finishTake(reason: "toggle")
        case .transcribing: DictateLog.write("busy transcribing — press ignored")
        }
    }

    private func release(translate: Bool, force: Bool) {
        guard state == .recording, Date().timeIntervalSince(pressedAt) >= 0.4 || force else { return }
        finishTake(reason: "hold-release")
    }

    private func startTake(translate: Bool) {
        translateTake = translate
        silence = SilenceTracker(threshold: config.silenceRMS, seconds: config.autoStopSilence ? config.silenceSec : 0)
        do {
            try recorder.start(deviceUID: config.micDevice)
        } catch {
            DictateLog.write("recorder: cannot start: \(error)")
            return
        }
        startedAt = Date()
        state = .recording
        item.button?.image = StatusIcon.recording.image
        DictateLog.write("take: recording (\(translate ? "translate" : "dictate"))")
    }

    private func level(_ rms: Double) {
        guard state == .recording else { return }
        let now = Date().timeIntervalSince(startedAt)
        if silence.update(now: now, rms: rms) { finishTake(reason: "silence"); return }
        if config.maxSeconds > 0 && now >= Double(config.maxSeconds) { finishTake(reason: "max-seconds") }
    }

    private func finishTake(reason: String) {
        guard state == .recording else { return }
        let (wav, seconds) = recorder.stop()
        state = .transcribing
        item.button?.image = StatusIcon.idle.image
        DictateLog.write(String(format: "take: stopped (%@) %.1f s, %d bytes", reason, seconds, wav.count))
        if let dir = try? spikeTempDir() {
            let path = dir + "/last-take.wav"
            FileManager.default.createFile(atPath: path, contents: wav, attributes: [.posixPermissions: 0o600])
            DictateLog.write("take: saved \(path)")
        }
        guard wav.count >= 3200 else {
            DictateLog.write("take: too short"); state = .idle; showRestartAlertIfIdle(); return
        }
        let client = APIClient(config: config)
        let translate = translateTake
        let restore = config.restoreClipboard
        DispatchQueue.global(qos: .userInitiated).async {
            let t0 = Date()
            let r = client.post(audio: wav, translate: translate)
            let ms = Int(Date().timeIntervalSince(t0) * 1000)
            DispatchQueue.main.async {
                DictateLog.write("take: \(r.status.rawValue) \(r.code.map(String.init) ?? "-") \(ms) ms, \(r.text.count) chars \(r.message)")
                if r.status == .ok { DictateLog.write("paste: \(Paster.paste(r.text, restore: restore).rawValue)") }
                self.state = .idle
                self.checkAccess()
            }
        }
    }
}

func spikeTempDir() throws -> String {
    let dir = NSTemporaryDirectory() + "whisper-asr"
    try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true, attributes: [.posixPermissions: 0o700])
    return dir
}

/// Proves SwiftUI builds with plain swiftc (no #Preview, no Xcode). CLT has no SwiftUIMacros plugin, so
/// `@State`/`@Entry`/`@Previewable` (macros in this SDK) do not compile; `@Observable` (ObservationMacros,
/// shipped with CLT) holds the view state instead.
@Observable final class SpikeModel {
    var report = Permissions.reportJSON()
}

struct SpikeView: View {
    let model = SpikeModel()
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Whisper Dictate — G1-S0 spike").font(.headline)
            Text(model.report).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
            Button("Re-check permissions") { model.report = Permissions.reportJSON() }
        }
        .padding(20)
        .frame(minWidth: 380)
    }
}
