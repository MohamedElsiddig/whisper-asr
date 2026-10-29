// Whisper Dictate (macOS) — the menu-bar host process (G1-S4, minimal): one DeviceSession + its TakeCoordinator,
// an NSStatusItem with the Voice-bars template icon, and three menu items (Start Dictation, Translate, Quit).
// G1-S3 replaces the menu with the full #55a menu and adds the pill, Settings and the first-run permissions
// window; the hooks for that are marked `S3:` below. Launch it through LaunchServices (`open -b
// local.whisper-asr.dictate`) or launchd, never from a shell: TCC would attribute the prompts to the terminal.
import AppKit
import DictateCore
import DictateDevices
import Foundation

@MainActor final class AppDelegate: NSObject, NSApplicationDelegate, NSMenuDelegate {
    /// The single-instance lock, held for the whole run once acquired.
    let lock: InstanceLock
    /// `--relaunched-from <pid>`: the instance that started this one and is about to quit.
    let relaunchedFrom: pid_t?
    private var lockWait: Timer? = nil
    let logger = DeviceLogger()
    private(set) var session: DeviceSession? = nil
    private var item: NSStatusItem? = nil
    private let dictateItem = NSMenuItem(title: "Start Dictation", action: #selector(startDictation), keyEquivalent: "")
    private let translateItem = NSMenuItem(title: "Translate", action: #selector(startTranslation), keyEquivalent: "")
    /// Shown only while macOS needs a restart to hand over post-event access (AccessWatch, `restart_needed`).
    private let restartItem = NSMenuItem(title: AccessWatch.restartTitle, action: #selector(restart), keyEquivalent: "")
    private var askedMicrophone = false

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
        let config: DictateConfig
        do {
            config = try DictateConfig.load()
        } catch {
            // S3: show why in Settings. The watcher applies the file once it is readable again.
            logger("dictate.conf not loaded: \(error.description) — using the defaults")
            config = DictateConfig()
        }
        let session = DeviceSession(config: config, logger: logger)
        self.session = session
        // S3: the pill attaches here (set take.onChange BEFORE start(); HotKeyCenter chains onto it).
        session.take.onChange = { [weak self] take in self?.takeChanged(take) }
        session.permissions.onRestartOffer = { [weak self] in self?.refreshMenu() }   // S3: the restart sheet
        let undetermined = session.recorder.onMicrophoneUndetermined
        session.recorder.onMicrophoneUndetermined = { [weak self] in
            undetermined?()
            self?.askMicrophoneOnce()                        // S3: the first-run permissions window asks instead
        }
        installStatusItem()
        session.start()
    }

    func applicationWillTerminate(_ note: Notification) {
        session?.stop()
        logger("quit pid=\(getpid())")
    }

    // MARK: status item + menu

    private func installStatusItem() {
        let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        item.button?.image = StatusIcon.idle.image
        let menu = NSMenu()
        menu.delegate = self
        menu.autoenablesItems = false
        for i in [dictateItem, translateItem, restartItem] { i.target = self }
        menu.addItem(dictateItem)
        menu.addItem(translateItem)
        menu.addItem(restartItem)
        menu.addItem(.separator())
        menu.addItem(NSMenuItem(title: "Quit Whisper Dictate", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q"))
        item.menu = menu
        self.item = item
        refreshMenu()
    }

    func menuNeedsUpdate(_ menu: NSMenu) { refreshMenu() }

    /// Titles follow the take: a live take is stopped by the item that started it.
    private func refreshMenu() {
        guard let take = session?.take else { return }
        let listening = take.phase == .listening          // a menu press stops only while listening
        let busy = take.phase.isLive && !listening
        dictateItem.title = listening && take.mode == .dictate ? "Stop Dictation" : "Start Dictation"
        translateItem.title = listening && take.mode == .translate ? "Stop Translation" : "Translate"
        dictateItem.isEnabled = !busy && !(listening && take.mode != .dictate)
        translateItem.isEnabled = !busy && !(listening && take.mode != .translate)
        restartItem.isHidden = !(session?.permissions.needsRestart ?? false)
        restartItem.isEnabled = !take.phase.isLive
    }

    private func takeChanged(_ take: TakeCoordinator) {
        item?.button?.image = (take.phase == .listening || take.phase == .limitReached ? StatusIcon.recording : .idle).image
        logger("take: \(take.phase.name)")
        refreshMenu()
    }

    @objc private func startDictation() { session?.take.pressed(.menu(.dictate)) }
    @objc private func startTranslation() { session?.take.pressed(.menu(.translate)) }

    /// "Restart Whisper Dictate to finish" (review S9): Relauncher passes `--relaunched-from <pid>`, so the new
    /// instance's single-instance guard waits for this one to quit instead of exiting.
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

    /// The recorder never prompts. Until S3's first-run window exists, a take that finds the Microphone permission
    /// not yet asked asks once (the user just pressed dictate, from the launched .app, so TCC names this app).
    private func askMicrophoneOnce() {
        guard !askedMicrophone else { return }
        askedMicrophone = true
        logger("permissions: microphone not asked yet — asking")
        PermissionPrompts.requestMicrophone { [weak self] ok in
            self?.logger("permissions: microphone \(ok ? "granted" : "denied")")
            self?.session?.permissions.refresh()
        }
    }
}
