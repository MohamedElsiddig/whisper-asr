// Whisper Dictate (macOS) — the menu-bar host process: one DeviceSession (take, recorder, paste, hot keys,
// permissions, watchers) and the G1-S3 windows around it — the #55a status item + menu, the #55b pill and mic
// bubble, #55c D1 Settings and the #55d first-run permissions window. Everything a window shows is copied into one
// observable DictateModel; the take is followed through its observer list (`take.observe`), never by chaining
// `onChange`. Launch it through LaunchServices (`open -b local.whisper-asr.dictate`) or launchd, never from a
// shell: TCC would attribute the prompts to the terminal.
import AppKit
import DictateConsole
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
    /// P5 S4 (#80-1 A): `Record this call?` under the status item.
    private let callPrompt = CallPromptController()
    private var calls: CallController? = nil
    private var settingsWindow: SettingsWindowController? = nil
    private var permissionsWindow: PermissionsWindowController? = nil
    private var menuTicker: Timer? = nil
    private var shortcuts: ShortcutWriter? = nil
    private var iconKind: StatusIconKind? = nil
    /// GS-5 / #59 round: Settings → Clean up's reads and writes, ordered.
    private var cleanupLoader: CleanupInfoLoader? = nil
    /// #59d: the Input Monitoring prompt (once) / System Settings.
    private var inputMonitoring: InputMonitoringAccess? = nil
    /// Owner bug (#59 round): Settings → Clean up re-reads the text model while it is on screen.
    private var cleanupPoller: CleanupPoller? = nil
    /// #72-4: the menu's Recent Dictations › (GET /v1/dictations?limit=5 when the menu opens).
    private var recent: RecentDictationsLoader? = nil
    /// P9 #79-13 A: the last append (the pill's Undo / Open; memory only).
    private var lastNote: NoteAppend? = nil
    /// P8.1 item 6 (#77): Settings → Server's model + Test, the certificate window, the first-run Connect step and the
    /// login item (Login Items when the helper's LaunchAgent is absent).
    private var server: ServerSettings? = nil
    private var serverTest: ServerTestRunner? = nil
    private var certificateWindow: CertificateWindowController? = nil
    /// P12 S4: the native console window (Open Console… in the menu).
    private var consoleWindow: ConsoleWindowController? = nil
    private var connectWindow: ConnectWindowController? = nil
    private var loginItem: LoginItemController? = nil
    /// Review C2: the ONE store of remote secrets (login Keychain) — Settings, Test, the monitor, every take and every
    /// other request read and write through it, so a pairing or an Unpair is seen everywhere at once.
    private let secrets: any SecretStore = KeychainStore.login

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
        // #77-11: opened from Downloads (or a disk image / a translocated copy)? Offer the move before anything starts.
        if MoveToApplicationsOffer.offerIfNeeded(log: { [logger] in logger($0) }, relaunch: { [weak self] url in self?.relaunch(from: url) }) {
            return
        }
        var configError: String? = nil
        let config: DictateConfig
        do {
            config = try DictateConfig.load()
        } catch {
            // Settings shows why; the watcher applies the file once it is readable again.
            logger("dictate.conf not loaded: \(error.description) — using the defaults")
            configError = error.description
            config = DictateConfig.unreadableDefaults
        }
        let session = DeviceSession(config: config, logger: logger)
        self.session = session
        // P8.1 (dictation history): the take's X-Dictation-Client version, the frontmost app at take start (no new
        // permission: NSWorkspace names the active app) and the failed take kept on disk (one take, 0600).
        session.take.clientVersion = info["CFBundleShortVersionString"] as? String ?? "dev"
        session.take.frontmostApp = { Self.frontmostApp() }
        session.take.siteHint = { app in Self.siteHint(app) }
        session.take.failedStore = FailedTakeStore()
        session.take.secrets = secrets
        // Review W2: a changed certificate or a blocked password records nothing (the pill says so, with Review / Open).
        session.take.startGate = { [weak self] in
            guard let self, let model = self.model, let session = self.session else { return nil }
            return ServerStatusText.recordGate(model.connection, appURL: session.take.config.appURL)
        }
        // P8.1 item 4: the answer card's Open (a server-built console path under APP_URL) and Read aloud (AVAudioPlayer).
        session.take.openURL = { url in NSWorkspace.shared.open(url) }
        session.take.answerPlayer = AVAnswerPlayer()
        shortcuts = ShortcutWriter(session: session, log: { [logger] in logger($0) })

        let model = DictateModel(settings: SettingsModel(path: session.paths.config))
        model.config = config
        model.configError = configError
        model.version = info["CFBundleShortVersionString"] as? String ?? "dev"
        model.devices = session.devices.inputs()
        model.permissions = session.permissions.snapshot
        self.model = model
        cleanupLoader = CleanupInfoLoader(model: model, client: { [weak session, secrets] in
            session.map { AppClient(config: $0.take.config, configPath: $0.paths.config, secrets: secrets) }
        }, log: { [logger] in logger($0) })
        model.actions = makeActions()
        model.settings.onSaved = { [weak self] saved, connectionChanged in self?.settingsSaved(saved, connectionChanged) }
        let version = info["CFBundleShortVersionString"] as? String ?? "dev"
        let server = ServerSettings(settings: model.settings, secrets: secrets, clientVersion: version,
                                    log: { [logger] in logger($0) })
        let serverTest = ServerTestRunner(config: { [weak session] in session?.take.config ?? DictateConfig() }, secrets: secrets)
        self.server = server
        self.serverTest = serverTest
        model.serverSettings = server
        model.serverTest = serverTest
        loginItem = LoginItemController(service: SystemLoginItem(),
                                        helperPlistExists: { FileManager.default.fileExists(atPath: LoginItemPlan.helperAgentPath()) },
                                        log: { [logger] in logger($0) })

        let connection = ConnectionMonitor(config: { [weak session] in session?.take.config ?? DictateConfig() }, secrets: secrets)
        connection.onChange = { [weak self] s in
            guard let self, let model = self.model else { return }
            let before = model.connection
            model.connection = s
            // GS-5: the text model's name for the pill, once the app comes back — and only when clean-up is in use.
            if CleanupInfoRefresh.onConnection(from: before, to: s, cleanup: model.config.cleanup) { self.refreshCleanup() }
            if case .connected = s { if case .connected = before {} else { self.refreshPreviewMaster(); self.refreshAssistant() } }
            // #77-9: the Server page's Certificate row follows what the monitor met (the window opens from Review…).
            if let issue = Self.certificateIssue(s) { self.server?.certificateSeen(issue, openWindow: false) }
            self.publishRemote()
            self.refreshChrome()
        }
        // P8.1 item 6: `/v1/dictate/state` — the read-only clean-up (#77-13) and the features line follow it.
        connection.onServerState = { [weak self] st in
            guard let self, let model = self.model else { return }
            if model.serverState != st { model.serverState = st }
            if model.jobsCloudName != st?.jobsCloudName { model.jobsCloudName = st?.jobsCloudName; self.callChanged() }
            if let st, model.canChangeSettings != st.canChangeSettings { model.canChangeSettings = st.canChangeSettings }
            self.publishRemote()
        }
        self.connection = connection
        // Test tells the monitor what it found (no second request), and a 401 stops the polling.
        serverTest.onReport = { [weak connection] r in connection?.adopt(r) }
        serverTest.onSignInRefused = { [weak connection] in connection?.noteSignInRefused() }
        // The address, the credential or the pin changed in Settings → Server: ask again now.
        server.onChanged = { [weak self] in
            guard let self else { return }
            self.refreshCredential()
            self.connection?.configChanged()
            self.recent?.invalidate()
            self.pill?.configChanged()
        }
        let certificateWindow = CertificateWindowController(server: server)
        certificateWindow.onAnswered = { [weak self] _ in
            guard let self else { return }
            if self.connectWindow?.isVisible == true { Task { await self.connectWindow?.connect.certificateAnswered() } }
            self.consoleWindow?.reconnect()
        }
        self.certificateWindow = certificateWindow
        consoleWindow = ConsoleWindowController(config: { [weak session] in session?.take.config ?? DictateConfig() },
                                                reviewCertificate: { [weak server] in server?.certificateSeen($0) },
                                                log: { [logger] in logger($0) })
        consoleWindow?.startServerAtLaunch()
        refreshCredential()
        model.loginItemNeedsApproval = loginItem?.needsApproval ?? false

        let pill = PillController(take: session.take, app: model)
        pill.revealDelay = { [weak session] in session?.hotkeys.pillDelay ?? 0 }     // 59a: 0.25 s for a single-key hold
        pill.model.onAction = { [weak self] a in self?.pillAction(a) }
        pill.micNotice = { [weak session] in session.flatMap(Self.micNotice) }
        pill.callDismiss = { [weak model] in model?.actions.dismissCall() }
        self.pill = pill
        callPrompt.actions = { [weak model] in model?.actions ?? DictateActions() }
        callPrompt.anchor = { [weak self] in self?.item?.button?.window?.frame }
        let settingsWindow = SettingsWindowController(app: model)
        self.settingsWindow = settingsWindow
        // P5 S4: the call engine (detect, prompt, capture, upload, recovery, Apple Calendar).
        let calls = CallController(model: model, mics: CoreAudioMicUsers(), capture: CoreAudioCallCapture(log: logger.closure),
                                   calendar: AppleCalendar(),
                                   client: { [weak session, secrets] in
                                       session.map { AppClient(config: $0.take.config, configPath: $0.paths.config, secrets: secrets) }
                                   }, log: logger.closure)
        calls.changed = { [weak self] in self?.callChanged() }
        calls.onSystemAudio = { [weak session] in session?.permissions.systemAudio = $0 }
        calls.wire(&model.actions)
        self.calls = calls
        session.permissions.calendarsWanted = !config.appleCalendar.isEmpty
        inputMonitoring = InputMonitoringAccess(log: logger.closure)
        model.fnUsage = FnKeySetting.read()
        let poller = CleanupPoller(schedule: { interval, tick in
            let t = Timer(timeInterval: interval, repeats: true) { _ in MainActor.assumeIsolated { tick() } }
            RunLoop.main.add(t, forMode: .common)
            return { t.invalidate() }
        }, refresh: { [weak self] in self?.refreshCleanup() })
        cleanupPoller = poller
        settingsWindow.onBecameKey = { [weak poller, weak self] in
            poller?.windowBecameKey()
            self?.refreshPreviewMaster()
            self?.refreshAssistant()
        }
        // P8.1 item 4: the app answered `409 assistant_off` — hide the key until it is turned on again.
        session.take.onAssistantOff = { [weak self] in self?.setAssistantEnabled(false) }
        // P8.1 item 5: a take's open tells whether the console's Live preview switch is on; "off" is asked again.
        session.take.onPreviewMaster = { [weak self] on in
            if let on { self?.model?.previewMaster = on } else { self?.refreshPreviewMaster() }
        }
        settingsWindow.onVisible = { [weak poller] v in poller?.window(visible: v) }
        NotificationCenter.default.addObserver(forName: NSApplication.didBecomeActiveNotification, object: nil, queue: .main) { [weak self] _ in
            MainActor.assumeIsolated { self?.refreshFnUsage() }
        }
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
        session.take.restoreFailedTake()                   // a take that failed before a quit: Retry Last Take
        hotkeysChanged(session.hotkeys.statuses)
        permissionsChanged(session.permissions.snapshot)
        connection.start()
        pill.takeChanged()                                 // the bubble at rest (SHOW_MIC_BUBBLE)
        calls.start()
        if !config.exists && configError == nil {
            // #77-11: no dictate.conf (a standalone install): Connect first, then the permissions as Step 2 of 2.
            // A local install made by the console helper always has a conf and skips this step.
            logger("first run: no dictate.conf — opening the Connect step")
            let connect = ConnectWindowController(connect: FirstRunConnect(server: server, test: serverTest))
            connect.onDone = { [weak self] connected in self?.firstRunConnected(connected) }
            connectWindow = connect
            connect.show()
        } else if PermissionsContent.shouldOpenAtLaunch(session.permissions.snapshot) {
            logger("permissions: microphone not asked yet — opening the first-run window")
            perms.show()
        }
    }

    /// #77-11: Continue / Later on the Connect step → the permissions window as Step 2 of 2, then Launch at login.
    private func firstRunConnected(_ connected: Bool) {
        guard let model else { return }
        logger("first run: Connect step \(connected ? "done" : "skipped (Later)") — Step 2: permissions")
        model.firstRunStep = FirstRunConnect.step2
        permissionsWindow?.show()
        loginItem?.apply(want: model.settings.saved.launchAtLogin)
        model.loginItemNeedsApproval = loginItem?.needsApproval ?? false
    }

    /// The moved copy starts and waits for this pid (like Restart); this one quits.
    private func relaunch(from url: URL) {
        let cfg = NSWorkspace.OpenConfiguration()
        cfg.createsNewApplicationInstance = true
        cfg.arguments = [SingleInstance.relaunchFlag, String(ProcessInfo.processInfo.processIdentifier)]
        lock.release()
        NSWorkspace.shared.openApplication(at: url, configuration: cfg) { [logger] _, error in
            DispatchQueue.main.async {
                if let error { logger("launch: could not open the moved copy: \(error.localizedDescription)") }
                NSApp.terminate(nil)
            }
        }
    }

    /// The certificate matter in a connection state, if any.
    static func certificateIssue(_ s: ConnectionState) -> CertificateIssue? {
        switch s {
        case let .approveCertificate(a): return .untrusted(a)
        case let .certificateChanged(c): return .changed(c)
        default: return nil
        }
    }

    /// The certificate matter of a failed take, if any.
    static func certificateIssue(_ e: DictateError) -> CertificateIssue? {
        switch e {
        case let .untrustedCertificate(origin, spki, subject, notAfter):
            return .untrusted(CertificateApproval(origin: origin, fingerprint: spki, subject: subject, notAfter: notAfter))
        case let .certificateChanged(origin, pinned, now):
            return .changed(CertificateChange(origin: origin, pinned: pinned, now: now))
        default: return nil
        }
    }

    /// What signs in now (key / password / none) for the menu, header and pill words, and the Keychain secret in use
    /// for the log's redaction (the conf's PASSWORD is scrubbed already).
    private func refreshCredential() {
        guard let model, let session, let server else { return }
        server.refresh()
        let kind = server.context.credential
        if model.credential != kind { model.credential = kind }
        let c = session.take.config
        logger.keychainSecret = c.auth == .keychain || ServerURL.isRemote(c.appURL) ? AppClient(config: c, secrets: secrets).password : ""
        publishRemote()
        refreshChrome()
    }

    /// Console 77-3: permissions.json (→ dictate.json) carries `remote: {reachable, auth}` while APP_URL is another machine.
    private func publishRemote() {
        guard let model, let session else { return }
        session.permissions.remote = RemoteReport.make(appURL: session.take.config.appURL, connection: model.connection,
                                                       credential: model.credential, server: model.serverState)
    }

    /// Review Certificate… (menu, pill, row, Test line): the window for the current server's matter.
    private func reviewCertificate() {
        guard let server, let model else { return }
        server.reviewCertificate()
        if server.certificatePrompt == nil, let issue = Self.certificateIssue(model.connection) { server.certificateSeen(issue) }
        if server.certificatePrompt == nil { settingsWindow?.show(.server) }
    }

    /// The header's `Test…`: Settings → Server, then its Test.
    private func testServer() {
        settingsWindow?.show(.server)
        guard let serverTest else { return }
        Task { await serverTest.run() }
    }

    func applicationWillTerminate(_ note: Notification) {
        calls?.stop()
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
            edit: { [weak self] in self?.session?.take.pressed(.menu(.edit)) },
            copyEditOriginal: { [weak self] in self?.copyEditOriginal() },
            assistant: { [weak self] in self?.session?.take.pressed(.menu(.assistant)) },
            lastAnswer: { [weak self] in _ = self?.session?.take.showLastAnswer() },
            cancel: { [weak self] in _ = self?.session?.take.cancel() },
            tryAgain: { [weak self] in self?.testConnection() },
            copyLast: { [weak self] in self?.copy(self?.model?.lastText ?? "") },
            addToNotes: { [weak self] in self?.addLastToNotes() },
            openNotes: { [weak self] in self?.openNote(nil) },
            retryLast: { [weak self] in if let take = self?.session?.take { self?.retry(take) } },
            pasteAsSpoken: { [weak self] in _ = self?.session?.take.pasteAsSpoken() },
            setMode: { [weak self] m in self?.shortcuts?.setMode(m) },
            restart: { [weak self] in self?.restart() },
            openConsole: { [weak self] in self?.openConsole() },
            openConsoleWindow: { [weak self] in self?.consoleWindow?.show() },
            openSettings: { [weak self] in self?.settingsWindow?.show() },
            alert: { [weak self] a in
                switch a {
                case .tryAgain: self?.testConnection()
                case .openServerSettings: self?.settingsWindow?.show(.server)
                case .reviewCertificate: self?.reviewCertificate()
                }
            },
            recent: { [weak self] a in self?.recentAction(a) },
            recordCall: { [weak self] in self?.model?.actions.recordCall() },
            askToRecord: { [weak self] on in self?.model?.settings.setMeetingDetect(on) },
            addMark: { [weak self] in self?.addCallMark() },
            stopCall: { [weak self] in self?.model?.actions.stopCall() },
            pendingCall: { [weak self] a, id in self?.pendingCall(a, id) })
        let recent = RecentDictationsLoader(client: { [weak self] in
            guard let self else { return nil }
            return self.session.map { AppClient(config: $0.take.config, configPath: $0.paths.config, secrets: self.secrets) }
        })
        recent.onChange = { [weak self] m in self?.statusMenu.updateRecent(m) }
        self.recent = recent
        statusMenu.onOpen = { [weak self] in self?.refreshChrome() }
        statusMenu.onWillOpen = { [weak self] in
            self?.menuOpened(true)
            self?.recent?.menuWillOpen()
            self?.refreshAssistant()
        }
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
        i.credential = model.credential
        i.lastText = model.lastText
        i.shortcutMode = session.hotkeys.shortcuts.mode
        i.needsRestart = session.permissions.needsRestart
        i.canRetry = take.canRetry
        i.cleanupRetry = take.cleanupRetrying
        let r = session.hotkeys.shortcuts.resolvedShortcuts()
        i.dictateSingle = r.dictate.single
        i.translateSingle = r.translate?.single
        i.editSingle = r.edit?.single
        i.accessibility = session.permissions.snapshot.canPaste
        i.hasEditOriginal = take.lastEditOriginal != nil
        i.assistantEnabled = model.assistantEnabled
        i.assistantSingle = r.assistant?.single
        i.hasLastAnswer = take.lastAnswer != nil
        i.call = model.call
        i.now = Date().timeIntervalSince1970
        i.meetingDetect = model.config.meetingDetect
        i.pendingCalls = model.pendingCalls
        i.callsBlocked = model.callsBlockedByKey
        let c = MenuContent.make(i)
        if c != statusMenu.content { statusMenu.update(c) }
    }

    private func takeChanged(_ take: TakeCoordinator) {
        guard let model else { return }
        logger("take: \(take.phase.name)")
        model.phase = take.phase
        model.noteTakePhase(take.phase)
        calls?.dictating(take.phase.isLive)
        model.mode = take.mode
        if case .pasted = take.phase, let t = take.last?.text { model.lastText = t }
        if case .copied = take.phase, let t = take.last?.text { model.lastText = t }
        switch take.phase {
        case .pastedRaw, .copiedRaw, .cleanedCopied: if let t = take.last?.text { model.lastText = t }
        // Review S2: nothing was pasted, but the words are kept for Copy Last Transcript.
        case .failed(.dictionaryEcho): if let t = take.last?.transcript, !t.isEmpty { model.lastText = t }
        // P8.1 item 3: the edited text is the last text (pasted or copied).
        case .edited, .editCopied: if let t = take.last?.text, !t.isEmpty { model.lastText = t }
        default: break
        }
        if take.phase.isTerminal { recent?.invalidate() }       // #72-4: the new take shows on the next opening
        // #77-9 B: a take met a certificate matter — the window opens on its own (Settings may be closed).
        // Review C1: opened on its own — it never takes focus and Trust waits a moment (a stray Return can't pin a key).
        if case let .failed(e) = take.phase, let issue = Self.certificateIssue(e) {
            server?.certificateSeen(issue, openedBy: .automatic)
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
        let r = session.hotkeys.shortcuts.resolvedShortcuts()
        statusMenu.setChords(dictate: r.dictate.chord, translate: r.translate?.chord, edit: r.edit?.chord, assistant: r.assistant?.chord)
        refreshChrome()
    }

    private func configReloaded(_ result: Result<DictateConfig, ConfigError>) {
        guard let model else { return }
        switch result {
        case let .success(c):
            let before = model.config
            model.config = c
            model.configError = nil
            session?.permissions.calendarsWanted = !c.appleCalendar.isEmpty
            if CleanupInfoRefresh.onConfig(from: before, to: c) { refreshCleanup() }
            // A change made outside Settings (the console, an editor, the other app): `saved` follows the file and the
            // fields you are not editing take it, so Settings never writes an old value back (review W2).
            model.settings.external(c)
            if c.appURL != before.appURL || c.password != before.password || c.auth != before.auth
                || c.tlsPin != before.tlsPin || c.allowPlainPassword != before.allowPlainPassword {
                connection?.configChanged()
                recent?.invalidate()
            }
            refreshCredential()
            pill?.configChanged()
        case let .failure(e):
            model.configError = e.description
        }
        refreshChrome()
    }

    /// P8.1 item 5: the console's master Live preview switch (`GET /v1/dictations/preview/status`) for Settings →
    /// Recording; unknown (no answer, an older app) keeps the last value.
    private func refreshPreviewMaster() {
        guard let session else { return }
        let client = AppClient(config: session.take.config, configPath: session.paths.config, secrets: secrets)
        Task { [weak self] in
            guard let m = await client.previewStatus() else { return }
            self?.model?.previewMaster = m.enabled
        }
    }

    /// P8.1 item 4: the console's Assistant switch (`GET /api/dictation/assistant`); unknown keeps the last value.
    private func refreshAssistant() {
        guard let session else { return }
        let client = AppClient(config: session.take.config, configPath: session.paths.config, secrets: secrets)
        Task { [weak self] in
            guard let on = await client.assistantEnabled() else { return }
            self?.setAssistantEnabled(on)
        }
    }

    private func setAssistantEnabled(_ on: Bool) {
        guard let model, let session, model.assistantEnabled != on else { return }
        logger("assistant: \(on ? "on" : "off") in the console\(on ? "" : " — the key is not registered")")
        model.assistantEnabled = on
        session.hotkeys.assistantEnabled = on
        refreshChrome()
    }

    /// Settings saved dictate.conf: apply it to the next take now (the watcher would within a second).
    private func settingsSaved(_ saved: DictateConfig, _ connectionChanged: Bool) {
        guard let session else { return }
        logger("settings: dictate.conf saved")
        // Plan §2.6: the Launch at login switch → Login Items when the helper's LaunchAgent is absent (never both).
        if saved.launchAtLogin != session.take.config.launchAtLogin, let loginItem {
            loginItem.apply(want: saved.launchAtLogin)
            model?.loginItemNeedsApproval = loginItem.needsApproval
        }
        // The reload reaches configReloaded, which re-checks the connection when APP_URL / PASSWORD changed.
        session.reload(session.paths.config)
        // Plan §5.3: a server change drops the old server's saved copies now (not only at the next Open Console…).
        if connectionChanged { ConsoleCache(origin: ServerURL.origin(of: saved.appURL) ?? saved.appURL).removeOthers() }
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
        a.startEdit = { [weak self] in self?.session?.take.pressed(.menu(.edit)) }
        a.startAssistant = { [weak self] in self?.session?.take.pressed(.menu(.assistant)) }
        a.cancel = { [weak self] in _ = self?.session?.take.cancel() }
        a.testConnection = { [weak self] in self?.testConnection() }
        a.testServer = { [weak self] in self?.testServer() }
        a.reviewCertificate = { [weak self] in self?.reviewCertificate() }
        a.openSettings = { [weak self] page in self?.settingsWindow?.show(page) }
        a.openConsole = { [weak self] in self?.openConsole() }
        a.showSettingsFile = { [weak self] in self?.showSettingsFile() }
        a.requestMicrophone = { [weak self] in self?.requestMicrophone() }
        a.openPrivacy = { anchor in PermissionPrompts.openPrivacyPane(anchor) }
        a.openAccessibility = { [weak self] in self?.openAccessibility() }
        a.restart = { [weak self] in self?.restart() }
        a.setShortcut = { [weak self] name, storage in self?.setShortcut(name, storage) }
        a.resetShortcuts = { [weak self] in self?.model?.shortcutNotes = [:]; self?.shortcuts?.reset() }
        a.setMode = { [weak self] m in self?.model?.shortcutNotes = [:]; self?.shortcuts?.setMode(m) }
        a.pauseHotKeys = { [weak self] pause in self?.shortcuts?.pause(pause) }
        a.closePermissions = { [weak self] in self?.permissionsWindow?.close() }
        a.openWording = { [weak self] in self?.openWording() }
        a.openTonePerApp = { [weak self] in self?.openTonePerApp() }
        a.refreshCleanup = { [weak self] in self?.refreshCleanup() }
        a.setGpuPolicy = { [weak self] p in self?.setGpuPolicy(p) }
        a.requestInputMonitoring = { [weak self] in self?.requestInputMonitoring(automatic: false) }
        a.openKeyboardSettings = { FnKeySetting.openKeyboardSettings() }
        a.refreshFnUsage = { [weak self] in self?.refreshFnUsage() }
        a.cleanupPageVisible = { [weak self] v in
            self?.cleanupLoader?.page(visible: v)
            self?.cleanupPoller?.page(visible: v)
        }
        // #61a: the Text model pop-up (lists asked when it opens; a pick saves at once, app-wide).
        a.textModelMenuOpened = { [weak self] in self?.cleanupLoader?.menuOpened() }
        a.textModelMenuClosed = { [weak self] in self?.cleanupLoader?.menuClosed() }
        a.refreshTextModels = { [weak self] in self?.cleanupLoader?.refreshList() }
        a.setTextModel = { [weak self] c in self?.cleanupLoader?.setTextModel(c) }
        a.revealCall = { id in
            if CallStore.isValid(id) { NSWorkspace.shared.activateFileViewerSelecting([URL(fileURLWithPath: CallStore.dir(id))]) }
        }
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
        case .openServerSettings:
            settingsWindow?.show(.server)
        case .reviewCertificate:
            reviewCertificate()
        case .openMicrophone:
            if session?.permissions.snapshot.microphone == .notDetermined { permissionsWindow?.show() }
            else { PermissionPrompts.openPrivacyPane("Privacy_Microphone") }
        case .pasteAsSpoken:
            _ = take.pasteAsSpoken()
        case .retryCleanup:
            _ = take.retryCleanup()
        case .openWording:
            openWording()
        case .copyOriginal:
            // #74-3: copies, never pastes (⌘Z in the app is the undo); the pill says so for 2 s.
            if let t = take.last?.editOriginal { copy(t); pill?.notice(Self.copiedNotice("original")) }
        case .copyResult:
            // The edited text, or (Not changed) the refused rewrite the app sent — copied, never pasted.
            if let t = take.editResultText ?? take.editRejectedText, !t.isEmpty { copy(t); pill?.notice(Self.copiedNotice("result")) }
        case .retryEdit:
            retry(take)
        // P8.1 item 4 (#75-4): the card. Copy and Open close it (the pill then says what happened); nothing is pasted.
        case .copyAnswer:
            if take.copyAnswer() {
                take.dismissAssistant()
                pill?.notice(PillContent(title: "Copied", subtitle: "the answer", glyph: .symbol(.ask), dwell: 2,
                                         tooltip: "The answer is on the clipboard — press ⌘V to paste it."))
            }
        case .openAnswer:
            if take.openAnswer() { take.dismissAssistant() }
        case let .openLink(path):
            if take.openAnswer(path: path) { take.dismissAssistant() }
        case .speakAnswer:
            _ = take.speakAnswer()
        case .stopSpeaking:
            _ = take.stopSpeaking()
        case .retryAssistant:
            retry(take)
        case .confirmGo:
            _ = take.answerConfirm(true)
        case .confirmCancel:
            if !take.answerConfirm(false) { take.dismissAssistant() }      // a choose card: Cancel declines it
        case let .choose(n):
            _ = take.choose(n)
        // #79-15: the card's Undo / Open Note act on the card's own entry; the pill's on the menu's last append.
        case .undoNote:
            let card = take.assistantShown == .done ? take.assistantReply?.note : nil
            if take.assistantShown != nil { take.dismissAssistant() }     // the card closes, the pill says what happened
            if let n = card ?? lastNote { undoNote(n) }
        case .openNote:
            let card = take.assistantShown == .done ? take.assistantReply?.note : nil
            if take.assistantShown != nil { take.dismissAssistant() }
            openNote((card ?? lastNote)?.noteID)
        case .dismissCard:
            take.dismissAssistant()
        case .openAssistantSettings:
            // Review S5: through the same rule as every assistant link (a console path under APP_URL only).
            if let url = AssistantRules.openURL(appURL: take.config.appURL, path: "/#/system") { NSWorkspace.shared.open(url) }
        // P5 S4 (#80-3 A): the call pill's buttons.
        case .stopCall: model?.actions.stopCall()
        case .keepCall: model?.actions.keepCall()
        case .addMark: addCallMark()
        case .fixSystemAudio: PermissionPrompts.openPrivacyPane("Privacy_ScreenCapture")
        case .retryCallUpload:
            if case let .failed(id, _) = model?.call { model?.actions.retryCall(id) }
        case .openCall:
            // Only a job page on this Mac's own server (the URL comes from the upload's answer).
            if case let .done(url) = model?.call, url.hasPrefix(take.config.appURL + "/"), let u = URL(string: url) {
                NSWorkspace.shared.open(u)
            }
        }
    }

    // MARK: P5 S4 calls

    /// The call machine stepped (state, levels, kept calls, a 1 s tick while recording): the prompt panel, the call's
    /// pill and the menu follow the model.
    func callChanged() {
        guard let model else { return }
        let now = Date().timeIntervalSince1970
        var size: Int64? = nil
        if case let .uploading(id) = model.call { size = model.pendingCalls.first { $0.id == id }?.size }
        pill?.call(CallPill.make(model.call, you: model.youLevel, others: model.othersLevel, now: now,
                                 marks: model.callMarks, size: size))
        callPrompt.update(CallPromptContent.make(model.call, event: model.callEvent, cloudName: model.jobsCloudName,
                                                 blockedByKey: model.callsBlockedByKey, consentNeeded: model.callConsentNeeded))
        refreshChrome()
    }

    /// ⚑ from the pill or the menu: remembered for `Mark n added`, then handed to the recorder.
    private func addCallMark() {
        guard let model else { return }
        model.callMarks.append(Date().timeIntervalSince1970)
        model.actions.addMark()
        callChanged()
    }

    private func pendingCall(_ a: StatusMenu.PendingAction, _ id: String) {
        guard let model else { return }
        switch a {
        case .retry: model.actions.retryCall(id)
        case .reveal: model.actions.revealCall(id)
        case .delete:
            let alert = NSAlert()
            alert.messageText = "Delete this call recording?"
            alert.informativeText = "It was not uploaded. The recording is removed from this Mac and can't be recovered."
            alert.addButton(withTitle: "Delete")
            alert.addButton(withTitle: "Cancel")
            alert.buttons[0].hasDestructiveAction = true
            alert.buttons[0].keyEquivalent = ""                // Return cancels: a deleted call is gone for good
            alert.buttons[1].keyEquivalent = "\r"
            NSApp.activate()
            if alert.runModal() == .alertFirstButtonReturn { model.actions.deleteCall(id) }
        }
    }

    /// `Copied · original` (2 s) after the pill's Original / Result or the menu's Copy Last Edit Original.
    static func copiedNotice(_ what: String) -> PillContent {
        PillContent(title: "Copied", subtitle: what, glyph: .symbol(.edit), dwell: 2)
    }

    /// The menu's Copy Last Edit Original (memory only; copies, never pastes).
    private func copyEditOriginal() {
        guard let t = session?.take.lastEditOriginal else { return }
        copy(t)
        pill?.notice(Self.copiedNotice("original"))
    }

    // MARK: clean-up (GS-5)

    /// The console's System → Text model (where the text model is chosen).
    private func openWording() {
        let base = session?.take.config.appURL ?? DictateConfig.defaultAppURL
        guard let url = URL(string: base + "/#/system?tab=text") else { return }
        NSWorkspace.shared.open(url)
    }

    /// #73-5: the console's Tone per app rules (System → Text & documents → Tone per app).
    private func openTonePerApp() {
        let base = session?.take.config.appURL ?? DictateConfig.defaultAppURL
        guard let url = URL(string: base + SettingsModel.tonePerAppRoute) else { return }
        NSWorkspace.shared.open(url)
    }

    /// Read the app's text model and GPU sharing policy (never calls a model). Nothing about a take is sent.
    /// GS-5 / #59 round: the text model and GPU sharing policy, read and written through one ordered loader
    /// (CleanupInfoLoader: a read never undoes a pending write; only the latest write's reply is applied; a failed or
    /// out-of-order reply re-reads the app instead of restoring a stale value).
    private func refreshCleanup() { cleanupLoader?.refresh() }

    private func setGpuPolicy(_ p: GpuPolicy) { cleanupLoader?.setGpuPolicy(p) }

    // MARK: #59 single key

    /// Settings / the ▾ menu: save the shortcut; a single key just chosen asks for Input Monitoring the first time
    /// (owner: "request only when a single key is chosen").
    private func setShortcut(_ name: TakeMode, _ storage: String) -> String? {
        let why = shortcuts?.set(name, storage)
        model?.shortcutNotes = shortcuts?.note.map { [$0.name: $0.text] } ?? [:]
        if why == nil, SingleKey(storage: storage) != nil {
            requestInputMonitoring(automatic: true)
            if SingleKey(storage: storage) == .fn { refreshFnUsage() }
        }
        return why
    }

    private func requestInputMonitoring(automatic: Bool) {
        guard let inputMonitoring else { return }
        _ = inputMonitoring.request(automatic: automatic)
        session?.permissions.refresh()                  // polls until it is allowed (the tap then installs)
    }

    private func refreshFnUsage() {
        guard let model else { return }
        let now = FnKeySetting.read()
        if model.fnUsage != now { model.fnUsage = now }
    }

    /// Retry (55b, owner option B): re-send the kept audio / re-translate / re-paste with the CURRENT APP_URL and
    /// PASSWORD; when nothing was kept (nothing heard, the microphone failed), start a new take in the same mode.
    private func retry(_ take: TakeCoordinator) {
        guard !take.phase.isLive else { return }          // a second click while the retry is already sending
        if take.canRetryCleanup, take.retryCleanup() { return }   // GS-5: copies the cleaned text, never pastes twice
        if take.canRetryEdit, take.retryEdit() { return }         // P8.1 item 3: the kept selection + instruction
        if take.canRetryAssistant, take.retryAssistant() { return }  // P8.1 item 4: the same question again
        if case .failed(.translateFailed) = take.phase, take.retryTranslate() { return }
        if take.retry() { return }
        let mode = take.last?.mode ?? take.mode
        take.settle()
        take.pressed(.menu(mode))
    }

    // MARK: P9 #79-13 A Add Last Dictation to Notes

    private func notesClient() -> AppClient? {
        session.map { AppClient(config: $0.take.config, configPath: $0.paths.config, secrets: secrets) }
    }

    /// Appends the last text to the Inbox note; the take's id (when the app knows it) makes a second click a no-op.
    private func addLastToNotes() {
        guard let take = session?.take, let client = notesClient(), let text = model?.lastText, !text.isEmpty else { return }
        // shortcut: without the take's id (an older take, history off) a second click appends twice; upgrade if the
        // dictation history ever returns ids for older takes.
        let id = take.last?.text == text ? take.serverID : nil
        Task { [weak self] in
            let r = await client.appendToNotes(text, dictationID: id)
            guard let self else { return }
            switch r {
            case let .success(n):
                lastNote = n
                logger("notes: appended \(text.count) characters")
                if let take = session?.take, take.assistantShown != nil { take.dismissAssistant() }   // the pill's Undo is this entry's
                pill?.notice(NotesPill.added(n))
            case let .failure(f):
                logger("notes: append failed (\(f.kind))")
                pill?.notice(NotesPill.failed(f, appURL: client.appURL))
            }
        }
    }

    private func undoNote(_ n: NoteAppend) {
        guard let client = notesClient() else { return }
        lastNote = nil
        Task { [weak self] in
            let f = await client.undoNoteAppend(n.entryID)
            guard let self else { return }
            logger("notes: undo \(f?.kind ?? "done")")
            // Only done / gone / an older server end it; otherwise the pill's Undo (or Open after an edit) is this entry's.
            if let f, f != .entryGone, f != .olderServer { lastNote = n }
            pill?.notice(f.map { NotesPill.failed($0, appURL: client.appURL, undo: true) } ?? NotesPill.undone(n))
        }
    }

    private func openNote(_ id: String?) {
        if let url = NotesPill.url(appURL: session?.take.config.appURL ?? DictateConfig.defaultAppURL, noteID: id) {
            NSWorkspace.shared.open(url)
        }
    }

    // MARK: #72-4 Recent Dictations ›

    private func recentAction(_ a: RecentDictationsAction) {
        let base = session?.take.config.appURL ?? DictateConfig.defaultAppURL
        switch a {
        case let .copy(id):
            // Copies, never pastes (owner answer 5); the pill says what was copied for 2 s.
            guard let (row, text) = recent?.item(id) else { return }
            copy(text)
            pill?.notice(RecentDictationsMenu.copiedPill(row))
        case .openHistory:
            if let url = URL(string: base + "/#/dictation") { NSWorkspace.shared.open(url) }
        case .turnOn:
            if let url = URL(string: base + "/#/system?tab=dictation") { NSWorkspace.shared.open(url) }
        case .tryAgain:
            recent?.fetch()
            testConnection()
        }
    }

    /// The app in front when a take starts (bundle id + localized name). Our own windows (Settings) don't count.
    /// The app in front when a take starts (bundle id, localized name, pid for the site hint). Our own windows
    /// (Settings) don't count. Cheap: no Accessibility call here (review W1).
    static func frontmostApp() -> DictationApp? {
        guard let app = NSWorkspace.shared.frontmostApplication,
              app.processIdentifier != ProcessInfo.processInfo.processIdentifier else { return nil }
        var a = DictationApp(id: app.bundleIdentifier, name: app.localizedName)
        a.pid = app.processIdentifier
        // Category auto-detect (10 Nov): the category the app declares in its Info.plist. No permission; never logged.
        a.category = app.bundleURL.flatMap { Bundle(url: $0)?.infoDictionary }.flatMap(DictationApp.category(fromInfo:))
        return a.id == nil && a.name == nil ? nil : a
    }

    /// P8.1 item 2: for a known browser, the site key matched from the focused window's title (`SiteHint`). Runs off
    /// the main actor after recording started (TakeCoordinator.siteHint). The title is read through Accessibility
    /// (already granted for ⌘V; skipped without it), each element answers within 0.25 s, and it is dropped right
    /// here — never logged, kept or sent.
    nonisolated static func siteHint(_ app: DictationApp) -> String? {
        guard SiteHint.isBrowser(app.id), let pid = app.pid else { return nil }
        return SiteHint.site(bundleID: app.id, title: focusedWindowTitle(pid))
    }

    /// The focused window's title of `pid` (nil without Accessibility, or when the app doesn't answer in time).
    nonisolated private static func focusedWindowTitle(_ pid: pid_t) -> String? {
        guard AXIsProcessTrusted() else { return nil }
        let element = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(element, 0.25)
        var window: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, kAXFocusedWindowAttribute as CFString, &window) == .success,
              let window, CFGetTypeID(window) == AXUIElementGetTypeID() else { return nil }
        let win = window as! AXUIElement
        AXUIElementSetMessagingTimeout(win, 0.25)
        var title: CFTypeRef?
        guard AXUIElementCopyAttributeValue(win, kAXTitleAttribute as CFString, &title) == .success else { return nil }
        return title as? String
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
