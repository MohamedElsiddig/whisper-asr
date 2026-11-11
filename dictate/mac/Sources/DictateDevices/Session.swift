// Whisper Dictate (macOS) — the device layer wired to one TakeCoordinator: microphone, paste, hot keys,
// permissions and the dictate.conf / shortcuts.json watcher. S3 (UI) builds one of these, registers its
// observers on the take (`take.observe`, any order) and calls `start()`.
// Every dependency is injectable, so `--self-test` and the tests run it with fakes (no mic, keys, TCC).
import AppKit
import DictateCore
import Foundation

@MainActor public final class DeviceSession {
    public struct Paths: Sendable {
        public var config: String
        public var shortcuts: String
        /// nil = don't write permissions.json.
        public var permissions: String?

        public init(config: String = DictatePaths.config, shortcuts: String = DictatePaths.shortcuts,
                    permissions: String? = DictatePaths.permissions) {
            self.config = config
            self.shortcuts = shortcuts
            self.permissions = permissions
        }
    }

    public let paths: Paths
    public let logger: DeviceLogger
    public let take: TakeCoordinator
    public let recorder: AudioRecorder
    public let paster: Paster
    /// P8.1 item 3: reads the selection for the edit key.
    public let selection: SelectionReader
    public let hotkeys: HotKeyCenter
    public let permissions: PermissionMonitor
    public let watcher: FileChangeWatcher
    public let deviceWatcher = AudioDeviceWatcher()
    /// #59 fix round W2: sleep / session switch / screen lock reset the single-key rules (a lost key-up).
    public let interruptions: SystemInterruptions
    /// The input list the recorder picks from (S3's microphone picker reads the same source).
    public let devices: any AudioDeviceSource
    /// The microphone changed or vanished mid-take; the take has already been ended (`TakeCoordinator.interrupt`).
    public var onInterrupted: (@MainActor (String) -> Void)? = nil
    /// dictate.conf was reloaded (S3 refreshes Settings) / could not be (S3 shows why).
    public var onConfigReload: (@MainActor (Result<DictateConfig, ConfigError>) -> Void)? = nil
    public private(set) var started = false
    /// P8.1 item 6: the pins of the transport this session sends through (nil for a test transport).
    private let trustStore: TrustStore?

    public init(config: DictateConfig, paths: Paths = Paths(), logger: DeviceLogger = DeviceLogger(),
                capture: (any AudioCapture)? = nil, devices: any AudioDeviceSource = SystemAudioDevices(),
                probe: any PermissionProbe = SystemPermissionProbe(), pasteboard: (any Pasteboard)? = nil,
                poster: (any KeyPoster)? = nil, hotKeyBackend: (any HotKeyBackend)? = nil,
                singleKeyBackend: (any SingleKeyBackend)? = nil, singleKeyTimer: HotKeyCenter.After? = nil,
                interruptions: SystemInterruptions? = nil, accessibility: (any AccessibilitySelection)? = nil,
                modifierFlags: (@MainActor () -> UInt64)? = nil, selectionSleep: (@Sendable (Double) async -> Void)? = nil,
                inputIdle: (@MainActor () -> Double)? = nil,
                transport: any HTTPTransport = URLSessionTransport.shared, clock: any TakeClock = SystemClock(),
                keyRepeatDelay: Double? = nil, pollInterval: Double = 1.0, restoreDelay: Double = Paster.defaultRestoreDelay,
                tickInterval: Double = 0.1) {
        self.paths = paths
        self.logger = logger
        self.trustStore = (transport as? URLSessionTransport)?.trust
        trustStore?.apply(config: config)                 // P8.1 item 6: TLS_PIN of the APP_URL origin
        self.devices = devices
        logger.secret = config.password
        let log = logger.closure
        recorder = AudioRecorder(capture: capture, devices: devices, permissions: probe, tickInterval: tickInterval, log: log)
        paster = Paster(pasteboard: pasteboard, poster: poster, canPost: { PermissionSnapshot(probe).canPaste },
                        restoreDelay: restoreDelay, log: log)
        selection = SelectionReader(ax: accessibility ?? SystemAccessibilitySelection(), pasteboard: pasteboard,
                                    poster: poster,
                                    flags: modifierFlags ?? { CGEventSource.flagsState(.combinedSessionState).rawValue },
                                    sleep: selectionSleep ?? { try? await Task.sleep(nanoseconds: UInt64($0 * 1e9)) },
                                    inputIdle: inputIdle ?? SelectionReader.systemInputIdle, log: log)
        hotkeys = HotKeyCenter(backend: hotKeyBackend, singleKeyBackend: singleKeyBackend, after: singleKeyTimer, log: log)
        self.interruptions = interruptions ?? SystemInterruptions()
        self.interruptions.onInterrupt = { [weak hotkeys] why in hotkeys?.resetSingleKeys(why) }
        self.interruptions.onResume = { [weak hotkeys] why in hotkeys?.reseedSingleKeys(why) }
        permissions = PermissionMonitor(probe: probe, path: paths.permissions, interval: pollInterval, log: log)
        // #59d + fix round W1: while a single key is set the monitor keeps polling (fast while Input Monitoring is
        // missing, slowly once allowed) and every poll re-checks the tap: installed when allowed, removed when
        // revoked, retried when macOS refused to create it.
        permissions.wantsInputMonitoring = { [weak hotkeys] in hotkeys?.detectors.isEmpty == false }
        permissions.onRefresh = { [weak hotkeys] _ in hotkeys?.refreshSingleKeys() }
        let window = HotKeyCenter.repeatWindow(keyRepeatDelay: keyRepeatDelay ?? NSEvent.keyRepeatDelay)
        take = TakeCoordinator(config: config, recorder: recorder, paster: paster, clock: clock, transport: transport,
                               configPath: paths.config, repeatWindow: window, log: log)
        var reload: ((String) -> Void)? = nil
        watcher = FileChangeWatcher(paths: [paths.shortcuts, paths.config], interval: pollInterval) { reload?($0) }
        reload = { [weak self] path in self?.reload(path) }
        recorder.take = take
        take.selection = selection
        selection.beforeCopy = { [weak paster] in paster?.flushPendingRestore() }
        paster.afterDecision = { [weak self] in self?.permissions.refresh() }
        recorder.onMicrophoneUndetermined = { [weak self] in self?.permissions.refresh() }
        // S2 review S5: a device that changes or vanishes mid-take ends the take with what it has (transcribed),
        // instead of waiting on a dead input until the limit.
        recorder.onInterrupted = { [weak self] why in
            guard let self else { return }
            self.take.interrupt(why)
            self.onInterrupted?(why)
        }
        log("devices: repeat window \(String(format: "%.2f", window)) s")
    }

    /// Register the shortcuts, start the permission monitor and the watchers. Observers may be added before or after.
    public func start() {
        guard !started else { return }
        started = true
        hotkeys.attach(take)
        hotkeys.apply(ShortcutsState.load(path: paths.shortcuts))
        permissions.start()
        interruptions.start()
        watcher.start()
        deviceWatcher.start()
    }

    public func stop() {
        guard started else { return }
        started = false
        watcher.stop()
        deviceWatcher.stop()
        permissions.stop()
        interruptions.stop()
        if take.phase == .listening { take.cancel() }
        hotkeys.unregisterAll()
    }

    /// One changed file (the watcher; tests call it directly).
    public func reload(_ path: String) {
        if path == paths.shortcuts {
            switch ShortcutsState.read(path: path) {
            case .missing:
                logger("shortcuts.json is gone — default shortcuts")
                hotkeys.apply(ShortcutsState())
            case let .invalid(why):
                logger("shortcuts.json not applied: \(why) — keeping the current shortcuts")
            case let .state(s):
                logger("shortcuts.json changed: mode \(s.mode.rawValue)")
                hotkeys.apply(s)
            }
            if started { permissions.refresh() }       // #59d: start/stop waiting for Input Monitoring
        } else if path == paths.config {
            do {
                let c = try DictateConfig.load(path: path)
                guard c.exists else {
                    logger("dictate.conf is gone — keeping the settings already loaded")
                    return
                }
                logger.secret = c.password
                take.config = c                      // applies to the next take; a running take keeps its own
                trustStore?.apply(config: c)         // P8.1 item 6: the pin of the (possibly new) APP_URL origin
                logger("dictate.conf reloaded")
                onConfigReload?(.success(c))
            } catch {
                logger("dictate.conf not reloaded: \(error.description)")
                onConfigReload?(.failure(error))
            }
        }
    }
}
