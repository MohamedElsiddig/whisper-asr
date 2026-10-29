// Whisper Dictate (macOS) — the menu-bar host process: one DeviceSession (take, recorder, paste, hot keys,
// permissions, watchers) and the G1-S3 windows around it — the #55a status item + menu, the #55b pill and mic
// bubble, #55c D1 Settings and the #55d first-run permissions window. Everything a window shows is copied into one
// observable DictateModel; the take is followed through its observer list (`take.observe`), never by chaining
// `onChange`. Launch it through LaunchServices (`open -b local.whisper-asr.dictate`) or launchd, never from a
// shell: TCC would attribute the prompts to the terminal.
import AppKit
import DictateCore
import DictateDevices
import DictateUI
import Foundation

@MainActor final class AppDelegate: NSObject, NSApplicationDelegate {
    /// The single-instance lock, held for the whole run once acquired.
    let lock: InstanceLock
    /// `--relaunched-from <pid>`: the instance that started this one and is about to quit.
    let relaunchedFrom: pid_t?
    private var lockWait: Timer? = nil
    let logger = DeviceLogger()
    private(set) var session: DeviceSession? = nil
    private var item: NSStatusItem? = nil
    private let statusMenu = StatusMenu()
    private var model: DictateModel? = nil
    private var connection: ConnectionMonitor? = nil
    private var pill: PillController? = nil
    private var settingsWindow: SettingsWindowController? = nil
    private var permissionsWindow: PermissionsWindowController? = nil
    private var menuTicker: Timer? = nil
    private var shortcuts: ShortcutWriter? = nil
    private var iconKind: StatusIconKind? = nil
    /// GS-5: GPU sharing reads never undo a change still being saved.
    private let gpuSync = GpuPolicySync()

    init(lock: InstanceLock, relaunchedFrom: pid_t?) {
        self.lock = lock
        self.relaunchedFrom = relaunchedFrom
        super.init()
    }

    func applicationDidFinishLaunching(_ note: Notification) {
        if let previous = relaunchedFrom { logger("launch: relaunched by pid \(previous) — waiting for it to quit") }
        guard !claimInstance() else { return startSession() }
        guard let previous = relaunchedFrom else { return }
        // Review W2: wait for the old instance on a timer (the main thread stays free), up to relaunchWait.
        let deadline = Date().addingTimeInterval(SingleInstance.relaunchWait)
        let t = Timer(timeInterval: 0.1, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                if self.claimInstance() {
                    self.stopLockWait()
                    self.startSession()
                } else if Date() > deadline {
                    self.logger("launch: pid \(previous) did not quit within \(Int(SingleInstance.relaunchWait)) s — this copy exits")
                    exit(0)
                }
            }
        }
        RunLoop.main.add(t, forMode: .common)
        lockWait = t
    }

    private func stopLockWait() {
        lockWait?.invalidate()
        lockWait = nil
    }

    /// True = this is the one instance. Exits when another (not the relauncher) is running. False = keep waiting.
    private func claimInstance() -> Bool {
        switch lock.acquire(waitFor: relaunchedFrom, timeout: 0) {
        case .acquired:
            break
        case let .held(pid):
            if let previous = relaunchedFrom, pid == nil || pid == previous { return false }
            logger("launch: Whisper Dictate is already running\(pid.map { " (pid \($0))" } ?? "") — this copy exits")
            exit(0)
        case let .unavailable(why):
            logger("launch: single-instance lock unavailable (\(why)) — running without it")
        }
        let older = SingleInstance.olderInstances(bundleID: Bundle.main.bundleIdentifier, ignoring: relaunchedFrom)
        if !older.isEmpty {
            logger("launch: another Whisper Dictate is running (pid \(older.map(String.init).joined(separator: ", "))) — this copy exits")
            exit(0)
        }
        return true
    }

    private func startSession() {
        let info = Bundle.main.infoDictionary ?? [:]
        logger("launch pid=\(getpid()) bundle=\(Bundle.main.bundleIdentifier ?? "-") version=\(info["CFBundleShortVersionString"] ?? "?") (\(info["CFBundleVersion"] ?? "?"))")
        var configError: String? = nil
        let config: DictateConfig
        do {
            config = try DictateConfig.load()
        } catch {
            // Settings shows why; the watcher applies the file once it is readable again.
            logger("dictate.conf not loaded: \(error.description) — using the defaults")
            configError = error.description
            config = DictateConfig()
        }
        let session = DeviceSession(config: config, logger: logger)
        self.session = session
        shortcuts = ShortcutWriter(session: session, log: { [logger] in logger($0) })

        let model = DictateModel(settings: SettingsModel(path: session.paths.config))
        model.config = config
        model.configError = configError
        model.version = info["CFBundleShortVersionString"] as? String ?? "dev"
        model.devices = session.devices.inputs()
        model.permissions = session.permissions.snapshot
        self.model = model
        model.actions = makeActions()
        model.settings.onSaved = { [weak self] saved, connectionChanged in self?.settingsSaved(saved, connectionChanged) }

        let connection = ConnectionMonitor(config: { [weak session] in session?.take.config ?? DictateConfig() })
        connection.onChange = { [weak self] s in
            guard let self, let model = self.model else { return }
            let before = model.connection
            model.connection = s
            // GS-5: the text model's name for the pill, once the app comes back — and only when clean-up is in use.
            if CleanupInfoRefresh.onConnection(from: before, to: s, cleanup: model.config.cleanup) { self.refreshCleanup() }
            self.refreshChrome()
        }
        self.connection = connection

        let pill = PillController(take: session.take, app: model)
        pill.model.onAction = { [weak self] a in self?.pillAction(a) }
        pill.micNotice = { [weak session] in session.flatMap(Self.micNotice) }
        self.pill = pill
        settingsWindow = SettingsWindowController(app: model)
        let perms = PermissionsWindowController(app: model)
        perms.onClose = { [weak self] in self?.model?.waitingForAccessibility = false }
        permissionsWindow = perms

        // The take, through the observer list (HotKeyCenter registers its own observer in start()).
        session.take.observe { [weak self] take in self?.takeChanged(take) }
        session.recorder.onLevel = { [weak pill] rms in pill?.level(rms) }
        let undetermined = session.recorder.onMicrophoneUndetermined
        session.recorder.onMicrophoneUndetermined = { [weak self] in
            undetermined?()
            self?.logger("permissions: microphone not asked yet — opening the first-run window")
            self?.permissionsWindow?.show()
        }
        session.onInterrupted = { [weak self] why in self?.logger("take: input interrupted (\(why)) — ended the take") }
        session.permissions.onChange = { [weak self] snap in self?.permissionsChanged(snap) }
        session.permissions.onRestartOffer = { [weak self, weak session] in
            guard let snap = session?.permissions.snapshot else { return }
            self?.permissionsChanged(snap)
        }
        session.hotkeys.onStatusChange = { [weak self] statuses in self?.hotkeysChanged(statuses) }
        session.onConfigReload = { [weak self] result in self?.configReloaded(result) }
        session.deviceWatcher.onChange = { [weak self] in
            guard let self, let session = self.session else { return }
            self.model?.devices = session.devices.inputs()
        }

        installMainMenu()
        installStatusItem()
        session.start()
        hotkeysChanged(session.hotkeys.statuses)
        permissionsChanged(session.permissions.snapshot)
        connection.start()
        pill.takeChanged()                                 // the bubble at rest (SHOW_MIC_BUBBLE)
        if PermissionsContent.shouldOpenAtLaunch(session.permissions.snapshot) {
            logger("permissions: microphone not asked yet — opening the first-run window")
            perms.show()
        }
    }

    func applicationWillTerminate(_ note: Notification) {
        connection?.stop()
        session?.stop()
        logger("quit pid=\(getpid())")
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    // MARK: status item + menu

    private func installStatusItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        item.button?.image = StatusIcon.idle.image
        item.button?.setAccessibilityLabel(StatusIconKind.idle.accessibilityLabel)
        statusMenu.handlers = StatusMenu.Handlers(
            dictate: { [weak self] in self?.session?.take.pressed(.menu(.dictate)) },
            translate: { [weak self] in self?.session?.take.pressed(.menu(.translate)) },
            cancel: { [weak self] in _ = self?.session?.take.cancel() },
            tryAgain: { [weak self] in self?.testConnection() },
            copyLast: { [weak self] in self?.copy(self?.model?.lastText ?? "") },
            retryLast: { [weak self] in if let take = self?.session?.take { self?.retry(take) } },
            pasteAsSpoken: { [weak self] in _ = self?.session?.take.pasteAsSpoken() },
            setMode: { [weak self] m in self?.shortcuts?.setMode(m) },
            restart: { [weak self] in self?.restart() },
            openConsole: { [weak self] in self?.openConsole() },
            openSettings: { [weak self] in self?.settingsWindow?.show() })
        statusMenu.onOpen = { [weak self] in self?.refreshChrome() }
        statusMenu.onWillOpen = { [weak self] in self?.menuOpened(true) }
        statusMenu.onDidClose = { [weak self] in self?.menuOpened(false) }
        item.menu = statusMenu.menu
        self.item = item
        refreshChrome()
    }

    /// The icon and the menu, from the take + connection + permissions.
    private func refreshChrome() {
        guard let session, let model else { return }
        let take = session.take
        let kind = StatusIconKind.kind(phase: take.phase, mode: take.mode, connection: model.connection)
        if kind != iconKind {
            iconKind = kind
            item?.button?.image = StatusIcon(kind).image
            item?.button?.setAccessibilityLabel(kind.accessibilityLabel)
        }
        var i = MenuContent.Input()
        i.phase = take.phase
        i.mode = take.mode
        i.target = take.phase.isLive ? take.target : take.config.translateTarget
        i.elapsed = take.elapsed()
        i.connection = model.connection
        i.appURL = take.config.appURL
        i.lastText = model.lastText
        i.shortcutMode = session.hotkeys.shortcuts.mode
        i.needsRestart = session.permissions.needsRestart
        i.canRetry = take.canRetry
        i.cleanupRetry = take.cleanupRetrying
        let c = MenuContent.make(i)
        if c != statusMenu.content { statusMenu.update(c) }
    }

    private func takeChanged(_ take: TakeCoordinator) {
        guard let model else { return }
        logger("take: \(take.phase.name)")
        model.phase = take.phase
        model.mode = take.mode
        if case .pasted = take.phase, let t = take.last?.text { model.lastText = t }
        if case .copied = take.phase, let t = take.last?.text { model.lastText = t }
        switch take.phase {
        case .pastedRaw, .copiedRaw, .cleanedCopied: if let t = take.last?.text { model.lastText = t }
        // Review S2: nothing was pasted, but the words are kept for Copy Last Transcript.
        case .failed(.dictionaryEcho): if let t = take.last?.transcript, !t.isEmpty { model.lastText = t }
        default: break
        }
        connection?.observe(take.phase)
        pill?.takeChanged()
        refreshChrome()
    }

    /// The menu opened or closed: esc belongs to the menu while it is open (it closes it, never cancels the take,
    /// review S7), and the `Recording 00:12` header ticks only while it is open (S5).
    private func menuOpened(_ open: Bool) {
        session?.hotkeys.escapeSuspended = open
        menuTicker?.invalidate()
        menuTicker = nil
        guard open else { return }
        let t = Timer(timeInterval: 0.5, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.refreshChrome() } }
        RunLoop.main.add(t, forMode: .common)
        menuTicker = t
    }

    private func permissionsChanged(_ snap: PermissionSnapshot) {
        guard let model, let session else { return }
        model.permissions = snap
        model.needsRestart = session.permissions.needsRestart
        if snap.canPaste { model.waitingForAccessibility = false }
        refreshChrome()
    }

    private func hotkeysChanged(_ statuses: [ChordStatus]) {
        guard let model, let session else { return }
        model.follow(session.hotkeys)             // chords AND the mode: an open Settings window follows at once
        let r = session.hotkeys.shortcuts.resolved()
        statusMenu.setChords(dictate: r.dictate, translate: r.translate)
        refreshChrome()
    }

    private func configReloaded(_ result: Result<DictateConfig, ConfigError>) {
        guard let model else { return }
        switch result {
        case let .success(c):
            let before = model.config
            model.config = c
            model.configError = nil
            if CleanupInfoRefresh.onConfig(from: before, to: c) { refreshCleanup() }
            // A change made outside Settings (the console, an editor, the other app): `saved` follows the file and the
            // fields you are not editing take it, so Settings never writes an old value back (review W2).
            model.settings.external(c)
            if c.appURL != before.appURL || c.password != before.password { connection?.configChanged() }
            pill?.configChanged()
        case let .failure(e):
            model.configError = e.description
        }
        refreshChrome()
    }

    /// Settings saved dictate.conf: apply it to the next take now (the watcher would within a second).
    private func settingsSaved(_ saved: DictateConfig, _ connectionChanged: Bool) {
        guard let session else { return }
        logger("settings: dictate.conf saved")
        // The reload reaches configReloaded, which re-checks the connection when APP_URL / PASSWORD changed.
        session.reload(session.paths.config)
        // Owner B2 (A): the fix for a failed take was probably this — offer to retry it with the new settings.
        if PillContent.offersRetry(connectionChanged: connectionChanged, canRetry: session.take.canRetry) {
            logger("settings: the address or password changed — offering Retry for the last take")
            pill?.offerRetry()
        }
        refreshChrome()
    }

    // MARK: actions

    private func makeActions() -> DictateActions {
        var a = DictateActions()
        a.startDictation = { [weak self] in self?.session?.take.pressed(.menu(.dictate)) }
        a.startTranslation = { [weak self] in self?.session?.take.pressed(.menu(.translate)) }
        a.cancel = { [weak self] in _ = self?.session?.take.cancel() }
        a.testConnection = { [weak self] in self?.testConnection() }
        a.openSettings = { [weak self] page in self?.settingsWindow?.show(page) }
        a.openConsole = { [weak self] in self?.openConsole() }
        a.showSettingsFile = { [weak self] in self?.showSettingsFile() }
        a.requestMicrophone = { [weak self] in self?.requestMicrophone() }
        a.openPrivacy = { anchor in PermissionPrompts.openPrivacyPane(anchor) }
        a.openAccessibility = { [weak self] in self?.openAccessibility() }
        a.restart = { [weak self] in self?.restart() }
        a.setShortcut = { [weak self] name, storage in self?.shortcuts?.set(name, storage) }
        a.resetShortcuts = { [weak self] in self?.shortcuts?.reset() }
        a.setMode = { [weak self] m in self?.shortcuts?.setMode(m) }
        a.pauseHotKeys = { [weak self] pause in self?.shortcuts?.pause(pause) }
        a.closePermissions = { [weak self] in self?.permissionsWindow?.close() }
        a.openWording = { [weak self] in self?.openWording() }
        a.refreshCleanup = { [weak self] in self?.refreshCleanup() }
        a.setGpuPolicy = { [weak self] p in self?.setGpuPolicy(p) }
        return a
    }

    private func pillAction(_ a: PillAction) {
        guard let take = session?.take else { return }
        switch a {
        case .stop:
            if take.phase == .listening { take.pressed(.menu(take.mode)) }
        case .copy:
            // A take that pasted nothing (the dictionary-echo guard) copies its transcript.
            let text = take.last.map { $0.text.isEmpty ? $0.transcript : $0.text } ?? ""
            copy(text.isEmpty ? model?.lastText ?? "" : text)
        case .retry:
            retry(take)
        case let .openSettings(page):
            settingsWindow?.show(page)
        case .openMicrophone:
            if session?.permissions.snapshot.microphone == .notDetermined { permissionsWindow?.show() }
            else { PermissionPrompts.openPrivacyPane("Privacy_Microphone") }
        case .pasteAsSpoken:
            _ = take.pasteAsSpoken()
        case .retryCleanup:
            _ = take.retryCleanup()
        case .openWording:
            openWording()
        }
    }

    // MARK: clean-up (GS-5)

    /// The console's System → Wording (where the text model is chosen).
    private func openWording() {
        let base = session?.take.config.appURL ?? DictateConfig.defaultAppURL
        guard let url = URL(string: base + "/#/system?tab=text") else { return }
        NSWorkspace.shared.open(url)
    }

    /// Read the app's text model and GPU sharing policy (never calls a model). Nothing about a take is sent.
    private func refreshCleanup() {
        guard let session else { return }
        let client = AppClient(config: session.take.config, configPath: session.paths.config)
        let token = gpuSync.beginRead()
        Task { [weak self] in
            async let status = client.textModelStatus()
            async let policy = client.gpuPolicy()
            let (t, p) = await (status, policy)
            guard let self, let model = self.model else { return }
            if model.textModel != t { model.textModel = t }
            // A PUT started meanwhile (or is pending): its value wins over this older read.
            if self.gpuSync.accept(read: token), model.gpuPolicy != p { model.gpuPolicy = p }
        }
    }

    /// The one GPU sharing setting (`PUT /api/gpu-share`), shown at once and put back when the app refuses it.
    private func setGpuPolicy(_ p: GpuPolicy) {
        guard let session, let model, model.gpuPolicy != p else { return }
        let before = model.gpuPolicy
        model.gpuPolicy = p
        model.gpuPolicyError = nil
        let client = AppClient(config: session.take.config, configPath: session.paths.config)
        gpuSync.beginWrite()
        Task { [weak self] in
            let answer = await client.setGpuPolicy(p)
            guard let self, let model = self.model else { return }
            self.gpuSync.endWrite()
            switch answer {
            case let .set(now):
                model.gpuPolicy = now
                self.logger("settings: GPU sharing is now \(now.rawValue)")
            case .wrongPassword:
                model.gpuPolicy = before
                model.gpuPolicyError = "Couldn't change it — wrong password (Settings → General)."
                self.logger("settings: GPU sharing change refused — wrong password")
            case .failed:
                model.gpuPolicy = before
                model.gpuPolicyError = "Couldn't change it — Whisper ASR didn't accept the change."
                self.logger("settings: GPU sharing change to \(p.rawValue) refused or unanswered")
            }
        }
    }

    /// Retry (55b, owner option B): re-send the kept audio / re-translate / re-paste with the CURRENT APP_URL and
    /// PASSWORD; when nothing was kept (nothing heard, the microphone failed), start a new take in the same mode.
    private func retry(_ take: TakeCoordinator) {
        guard !take.phase.isLive else { return }          // a second click while the retry is already sending
        if take.canRetryCleanup, take.retryCleanup() { return }   // GS-5: copies the cleaned text, never pastes twice
        if case .failed(.translateFailed) = take.phase, take.retryTranslate() { return }
        if take.retry() { return }
        let mode = take.last?.mode ?? take.mode
        take.settle()
        take.pressed(.menu(mode))
    }

    private func copy(_ text: String) {
        guard !text.isEmpty else { return }
        let pb = NSPasteboard.general
        pb.clearContents()
        pb.setString(text, forType: .string)
        logger("copied \(text.count) characters (menu / pill)")
    }

    private func testConnection() {
        guard let connection else { return }
        Task { await connection.check() }
    }

    private func openConsole() {
        guard let url = URL(string: session?.take.config.appURL ?? DictateConfig.defaultAppURL) else { return }
        NSWorkspace.shared.open(url)
    }

    private func showSettingsFile() {
        let path = session?.paths.config ?? DictatePaths.config
        if FileManager.default.fileExists(atPath: path) {
            NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: path)])
        } else {
            NSWorkspace.shared.open(URL(fileURLWithPath: (path as NSString).deletingLastPathComponent))
        }
    }

    private func requestMicrophone() {
        logger("permissions: asking for the microphone (first-run window)")
        PermissionPrompts.requestMicrophone { [weak self] ok in
            self?.logger("permissions: microphone \(ok ? "granted" : "denied")")
            self?.session?.permissions.refresh()
        }
    }

    private func openAccessibility() {
        logger("permissions: opening System Settings → Accessibility")
        if session?.permissions.snapshot.accessibility == false { PermissionPrompts.promptAccessibility() }
        PermissionPrompts.openPrivacyPane("Privacy_Accessibility")
        model?.waitingForAccessibility = true
        session?.permissions.refresh()
    }

    // MARK: microphone notice

    /// The pill's line when the take did not record from MIC_DEVICE (S2: `lastChoice` / `lastFallback`).
    static func micNotice(_ session: DeviceSession) -> (line: String, detail: String)? {
        guard let fallback = session.recorder.lastFallback else { return nil }
        let to = session.recorder.lastChoice?.device?.name
        switch fallback {
        case .notConnected: return PillContent.micNotice(missingNotConnected: true, failedDevice: nil, fallbackName: to)
        case let .failedToStart(device, _): return PillContent.micNotice(missingNotConnected: false, failedDevice: device, fallbackName: to)
        }
    }

    // MARK: main menu (Settings and the first-run window need ⌘C/⌘V/⌘W while they are key)

    private func installMainMenu() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        let appMenu = NSMenu(title: "Whisper Dictate")
        let settings = NSMenuItem(title: "Settings…", action: #selector(openSettingsFromMenu), keyEquivalent: ",")
        settings.target = self
        appMenu.addItem(settings)
        appMenu.addItem(.separator())
        appMenu.addItem(NSMenuItem(title: "Quit Whisper Dictate", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"))
        appItem.submenu = appMenu
        main.addItem(appItem)
        let editItem = NSMenuItem()
        let edit = NSMenu(title: "Edit")
        edit.addItem(NSMenuItem(title: "Undo", action: Selector(("undo:")), keyEquivalent: "z"))
        let redo = NSMenuItem(title: "Redo", action: Selector(("redo:")), keyEquivalent: "z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        edit.addItem(redo)
        edit.addItem(.separator())
        edit.addItem(NSMenuItem(title: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x"))
        edit.addItem(NSMenuItem(title: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c"))
        edit.addItem(NSMenuItem(title: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v"))
        edit.addItem(NSMenuItem(title: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a"))
        editItem.submenu = edit
        main.addItem(editItem)
        let windowItem = NSMenuItem()
        let window = NSMenu(title: "Window")
        window.addItem(NSMenuItem(title: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w"))
        window.addItem(NSMenuItem(title: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m"))
        windowItem.submenu = window
        main.addItem(windowItem)
        NSApp.mainMenu = main
    }

    @objc private func openSettingsFromMenu() { settingsWindow?.show() }

    /// "Restart Whisper Dictate to finish" (review S9): Relauncher passes `--relaunched-from <pid>`, so the new
    /// instance's single-instance guard waits for this one to quit instead of exiting. Only when no take is live.
    @objc private func restart() {
        guard let session, !session.take.phase.isLive else { return }
        let lock = self.lock
        Relauncher.relaunch(beforeLaunch: {
            session.hotkeys.unregisterAll()                 // the new instance registers them
            lock.release()                                  // and takes the lock at once (W2); it waits otherwise
        }, failed: { [weak self] _ in
            if case let .held(pid) = lock.acquire() { self?.logger("relaunch: lock now held by pid \(pid.map(String.init) ?? "?")") }
            session.hotkeys.apply(ShortcutsState.load(path: session.paths.shortcuts))
        }, log: logger.closure)
    }
}
