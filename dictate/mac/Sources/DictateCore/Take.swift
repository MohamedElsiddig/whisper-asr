// Whisper Dictate (macOS) — one take, start to paste: the dictate_core.py `TakeEngine` state machine plus
// the app's press/release rules (#48 C1/C2: toggle vs hold; a finished result settles to idle on the next
// press; only a LIVE take blocks a press). Recorder, paster, clock and HTTP transport are injected, so the
// whole flow runs headless in tests (no microphone, no Accessibility, no display, no TCC prompt).
//
//   idle → listening ─┬→ (limit-reached) → transcribing ─┬→ typing → done-pasted | done-copied
//                     │                                  ├→ translating → typing → …   (target ≠ English)
//                     └→ cancelled → idle                └→ <error outcome> (nothing-heard, app-unreachable, …)
import Foundation

/// Monotonic seconds (the coordinator never reads the wall clock).
public protocol TakeClock: Sendable {
    func now() -> Double
}

public struct SystemClock: TakeClock {
    public init() {}
    public func now() -> Double { ProcessInfo.processInfo.systemUptime }
}

public struct RecordedAudio: Equatable, Sendable {
    public var wav: Data
    public var seconds: Double
    public init(wav: Data, seconds: Double) {
        self.wav = wav
        self.seconds = seconds
    }
}

/// The microphone. The real one (S2) wraps AVAudioEngine and calls `TakeCoordinator.level` on the main actor.
@MainActor public protocol TakeRecorder: AnyObject {
    /// `deviceUID` empty = system default. Throws `.microphoneDenied` or `.recorderFailed`.
    func start(deviceUID: String) throws(DictateError)
    /// Stop and return the take as a 16 kHz mono WAV.
    func stop() -> RecordedAudio
    /// Stop and discard.
    func cancel()
}

public enum PasteOutcome: String, Sendable {
    case pasted                 // ⌘V was posted
    case copied                 // no Accessibility: the text is on the clipboard ("Copied — press ⌘V")
}

/// Puts the text at the cursor (S2: NSPasteboard + CGEvent ⌘V + restore).
@MainActor public protocol TextPaster: AnyObject {
    func deliver(_ text: String, restoreClipboard: Bool) async throws(DictateError) -> PasteOutcome
}

public enum TakeMode: String, Sendable { case dictate, translate }
public enum ShortcutMode: String, Sendable { case toggle, hold }

/// What pressed or released.
public enum Trigger: Equatable, Hashable, Sendable {
    case key(TakeMode)          // the ⌃⌥D / ⌃⌥T hot keys (toggle or hold, per shortcuts.json)
    case bubble(TakeMode)       // the idle mic bubble: always hold
    case menu(TakeMode)         // menu item / socket verb: always start-or-stop
}

public enum StopReason: String, Sendable {
    case user, holdRelease = "hold-release", silence, limit
    /// The input device changed or vanished mid-take (S3: the take ends with what was recorded).
    case interrupted
}

/// A registration in the coordinator's observer list (`TakeCoordinator.observe`).
public struct TakeObserverToken: Hashable, Sendable {
    let id: Int
}

public enum TakePhase: Equatable, Sendable {
    case idle, listening, limitReached, transcribing, translating, typing
    case pasted, copied
    case failed(DictateError)

    /// The Linux state name.
    public var name: String {
        switch self {
        case .idle: return "idle"
        case .listening: return "listening"
        case .limitReached: return "limit-reached"
        case .transcribing: return "transcribing"
        case .translating: return "translating"
        case .typing: return "typing"
        case .pasted: return "done-pasted"
        case .copied: return "done-copied"
        case let .failed(e): return e.outcome
        }
    }

    /// A press is refused only while a take is live.
    public var isLive: Bool {
        switch self {
        case .listening, .limitReached, .transcribing, .translating, .typing: return true
        default: return false
        }
    }

    public var isTerminal: Bool {
        switch self {
        case .pasted, .copied, .failed: return true
        default: return false
        }
    }
}

public struct TakeResult: Equatable, Sendable {
    public var mode: TakeMode
    public var target: String
    public var phase: TakePhase
    /// The text that was delivered (translated text for a translation). Empty on failure.
    public var text: String
    /// The original transcript when the take was translated (kept on a failed translation for Retry).
    public var transcript: String
    public var duration: Double
    public var stopReason: StopReason?
    public var error: DictateError? { if case let .failed(e) = phase { return e }; return nil }
}

@MainActor public final class TakeCoordinator {
    public private(set) var phase: TakePhase = .idle
    /// The state names of the current take, in order (what the tests assert; Linux `TakeEngine.history`).
    public private(set) var history: [String] = []
    public private(set) var mode: TakeMode = .dictate
    /// Frozen when the take starts, like the mode.
    public private(set) var target = TranslateTargets.defaultCode
    public private(set) var stopReason: StopReason? = nil
    public private(set) var last: TakeResult? = nil
    public private(set) var lastTranscript = ""
    /// A failed take's audio, kept for the pill's Retry (memory only).
    public private(set) var keptAudio: RecordedAudio? = nil
    /// Text that was ready but could not be pasted (a text-model translation), kept so Retry re-pastes it
    /// without recording, transcribing or translating again.
    public private(set) var keptText: String? = nil
    public private(set) var holdOwner: Trigger? = nil

    /// Applies to the next take (a running take keeps the config it started with).
    public var config: DictateConfig
    public var shortcutMode: ShortcutMode = .toggle
    /// One extra listener, called before the observers (kept for the tests and the self-test). Code that needs
    /// the phase (hot keys, pill, menu, icon) registers with `observe(_:)` instead: every observer is called on
    /// every transition in registration order, so nobody depends on who set `onChange` last.
    public var onChange: (@MainActor (TakeCoordinator) -> Void)? = nil
    private var observers: [(TakeObserverToken, @MainActor (TakeCoordinator) -> Void)] = []
    private var nextObserver = 0

    private let recorder: any TakeRecorder
    private let paster: any TextPaster
    private let clock: any TakeClock
    private let transport: any HTTPTransport
    private let configPath: String
    public let vocabulary: VocabularyCache
    private let sink: @Sendable (String) -> Void

    private var takeConfig = DictateConfig()
    private var startedAt = 0.0
    private var frozen = 0.0
    private var silence = SilenceTracker()
    /// Hot keys seen down, with the time of their last press event (repeat filter).
    private var keysDown: [TakeMode: Double] = [:]
    /// A press of a key already down within this window is the key's auto-repeat, not a new press. A lost
    /// release can therefore never wedge a shortcut: the next press after a pause counts again. The app passes
    /// `max(1.0, NSEvent.keyRepeatDelay + 0.3)` so the first repeat of a slow repeat setting is still a repeat.
    public static let defaultRepeatWindow = 1.0
    public let repeatWindow: Double
    private var work: Task<Void, Never>? = nil
    private var generation = 0

    public init(config: DictateConfig, recorder: any TakeRecorder, paster: any TextPaster,
                clock: any TakeClock = SystemClock(), transport: any HTTPTransport = URLSessionTransport.shared,
                vocabulary: VocabularyCache? = nil, configPath: String = DictatePaths.config,
                repeatWindow: Double = TakeCoordinator.defaultRepeatWindow,
                log: @escaping @Sendable (String) -> Void = { _ in }) {
        self.config = config
        self.recorder = recorder
        self.paster = paster
        self.clock = clock
        self.transport = transport
        self.configPath = configPath
        self.vocabulary = vocabulary ?? VocabularyCache(clock: clock)
        self.sink = log
        self.repeatWindow = repeatWindow
    }

    // MARK: observers

    /// Call `f` on every transition (after `onChange`), in registration order. Keep the token to remove it.
    /// Observers read the take; they must not press, release, cancel, retry or settle it from inside the callback
    /// (a transition would re-enter the list mid-walk and later observers would see the phase out of order) — hop to
    /// the next main-queue turn for that. Adding or removing observers from a callback is safe (the walk uses a copy).
    @discardableResult
    public func observe(_ f: @escaping @MainActor (TakeCoordinator) -> Void) -> TakeObserverToken {
        nextObserver += 1
        let token = TakeObserverToken(id: nextObserver)
        observers.append((token, f))
        return token
    }

    public func removeObserver(_ token: TakeObserverToken) {
        observers.removeAll { $0.0 == token }
    }

    public var observerCount: Int { observers.count }

    // MARK: introspection

    /// A failed take that Retry can still finish (owner B2, 29 Oct: the menu's Retry Last Take and the pill's
    /// "Settings changed" offer): its audio is kept (app unreachable, wrong password, worker offline, …), or its
    /// transcript can be translated again, or its text pasted again. False once retried, cancelled or replaced.
    public var canRetry: Bool {
        guard case let .failed(e) = phase else { return false }
        if keptAudio != nil { return true }
        if case .translateFailed = e { return !lastTranscript.isEmpty }
        if case .pasteFailed = e { return keptText != nil }
        return false
    }

    /// The settings the current (or last) take started with: model, language, APP_URL for the pill.
    public var takeSettings: DictateConfig { takeConfig }

    public func elapsed() -> Double { phase == .listening ? max(0, clock.now() - startedAt) : frozen }

    /// `quiet 1.2 s` while the auto-stop counts.
    public func quietElapsed() -> Double? { phase == .listening ? silence.quietElapsed(now: elapsed()) : nil }

    /// Wait for the transcription/paste of the current take (tests; the app never needs to).
    public func waitForWork() async {
        while let w = work {
            work = nil
            await w.value
        }
    }

    // MARK: input

    public func pressed(_ trigger: Trigger) {
        switch trigger {
        case let .key(m):
            let now = clock.now()
            if let seen = keysDown[m], now - seen < repeatWindow { keysDown[m] = now; return }
            keysDown[m] = now
            if shortcutMode == .hold { beginHold(trigger, m) } else { startOrStop(m) }
        case let .bubble(m):
            beginHold(trigger, m)
        case let .menu(m):
            startOrStop(m)
        }
    }

    public func released(_ trigger: Trigger) {
        if case let .key(m) = trigger { keysDown[m] = nil }
        guard holdOwner == trigger else { return }       // only the press that started the take may end it
        holdOwner = nil
        if phase == .listening { stop(.holdRelease) }
    }

    /// One microphone level (RMS 0…1). Drives the silence auto-stop and the max-seconds limit.
    public func level(_ rms: Double) {
        guard phase == .listening else { return }
        if silence.update(now: elapsed(), rms: rms) {
            log("auto-stop: \(ShellConf.formatG(silence.seconds)) s of quiet after speech")
            stop(.silence)
            return
        }
        checkLimit()
    }

    /// Timer tick while listening (the limit must fire even if the microphone stops delivering levels).
    public func tick() {
        guard phase == .listening else { return }
        checkLimit()
    }

    /// The microphone changed or vanished mid-take (S2 review S5): end the take with what was recorded, as a stop
    /// would, so it is transcribed instead of hanging on a dead device. Only while listening; false otherwise.
    @discardableResult
    public func interrupt(_ why: String) -> Bool {
        guard phase == .listening else { return false }
        log("input interrupted (\(why)) — transcribing what was recorded")
        holdOwner = nil
        stop(.interrupted)
        return true
    }

    /// Discard a recording. Only while listening (the POST is already in once transcribing, #42a).
    @discardableResult
    public func cancel() -> Bool {
        guard phase == .listening else { return false }
        recorder.cancel()
        holdOwner = nil
        frozen = elapsed()
        history.append("cancelled")
        phase = .idle
        log("cancelled")
        changed()
        return true
    }

    /// A finished result is a pill message, not a state: at rest the app is idle again. Live takes are untouched.
    public func settle() {
        guard phase.isTerminal else { return }
        phase = .idle
        changed()
    }

    /// Re-send the kept audio of a failed take. Owner decision 55b (29 Oct, option B): a retry talks to the app
    /// with the CURRENT `APP_URL` and `PASSWORD` (dictate.conf is re-read now), so "fix the password → Retry"
    /// works without re-recording; the take's language, model, mode and translate target stay frozen.
    @discardableResult
    public func retry() -> Bool {
        if case .failed(.pasteFailed) = phase, keptAudio == nil, let text = keptText {
            history = []
            // Live at once (review round 2, as the audio branch goes to .transcribing): a second Retry before the
            // task runs finds a live take and is refused, so the text is never pasted twice.
            transition(.typing)
            let gen = nextGeneration()
            let transcript = lastTranscript
            work = Task { await self.deliver(text, transcript: transcript, audio: nil, gen, alreadyTyping: true) }
            return true
        }
        guard case .failed = phase, let audio = keptAudio else { return false }
        history = []
        frozen = audio.seconds
        let changed = refreshConnection()
        transition(.transcribing)
        let gen = nextGeneration()
        work = Task {
            if changed { await self.vocabulary.invalidate() }
            await self.send(audio, gen)
        }
        return true
    }

    /// Re-run only the translation of the transcript we already have (never re-records). Uses the current
    /// `APP_URL` / `PASSWORD` like `retry()`; the target and source language stay the take's.
    @discardableResult
    public func retryTranslate() -> Bool {
        guard case .failed(.translateFailed) = phase, !lastTranscript.isEmpty else { return false }
        history = []
        _ = refreshConnection()
        transition(.translating)
        let gen = nextGeneration()
        work = Task { await self.translatePending(gen) }
        return true
    }

    /// Re-read dictate.conf (when it exists and loads; else keep `config`) and give the frozen take the current
    /// `APP_URL` and `PASSWORD`, nothing else. True when either changed.
    private func refreshConnection() -> Bool {
        do {
            let current = try DictateConfig.load(path: configPath)
            if current.exists { config = current }
        } catch {
            log("retry: \(error.description) — using the settings already loaded")
        }
        let changed = config.appURL != takeConfig.appURL || config.password != takeConfig.password
        if changed {
            log("retry: the app address or password changed since the take — using the current ones")
            takeConfig.appURL = config.appURL
            takeConfig.password = config.password
        }
        return changed
    }

    // MARK: press rules

    private func startOrStop(_ m: TakeMode) {
        if phase == .listening { stop(.user); return }
        if phase.isLive { log("a take is still being transcribed; ignoring the press"); return }
        settle()
        start(m)
    }

    private func beginHold(_ trigger: Trigger, _ m: TakeMode) {
        if phase == .listening, holdOwner == trigger {
            // A real press (not a repeat) of the key that owns the hold: its release was lost. Stop here.
            log("hold: \(m.rawValue) pressed again while held (release lost); stopping")
            stop(.holdRelease)
            return
        }
        if phase.isLive { log("hold: \(m.rawValue) arrived while \(phase.name); ignored"); return }
        settle()
        start(m)
        holdOwner = phase == .listening ? trigger : nil
    }

    // MARK: the take

    private func start(_ m: TakeMode) {
        _ = nextGeneration()
        takeConfig = config
        mode = m
        target = TranslateTargets.normalise(config.translateTarget)
        history = []
        stopReason = nil
        lastTranscript = ""
        keptAudio = nil
        keptText = nil
        frozen = 0
        Task { [vocabulary, client] in await vocabulary.prefetch(client) }
        do {
            try recorder.start(deviceUID: takeConfig.micDevice)
        } catch {
            log("error(2): \(error.message)")
            finish(.failed(error), text: "")
            return
        }
        startedAt = clock.now()
        silence = SilenceTracker(threshold: takeConfig.silenceRMS,
                                 seconds: takeConfig.autoStopSilence ? takeConfig.silenceSec : 0)
        transition(.listening)
        log("recording (mode \(m.rawValue)\(m == .translate ? ", target \(target)" : ""))")
    }

    private func checkLimit() {
        guard takeConfig.maxSeconds > 0, elapsed() >= Double(takeConfig.maxSeconds) else { return }
        transition(.limitReached)
        stop(.limit)
    }

    private func stop(_ reason: StopReason) {
        guard phase == .listening || phase == .limitReached else { return }
        stopReason = reason
        holdOwner = nil
        frozen = max(0, clock.now() - startedAt)
        let audio = recorder.stop()
        transition(.transcribing)
        log(String(format: "recording stopped after %.1fs (%@, mode %@)", frozen, reason.rawValue, mode.rawValue))
        let gen = generation
        work = Task { await self.process(audio, gen) }
    }

    private var client: AppClient { AppClient(config: takeConfig, transport: transport, configPath: configPath) }

    private func process(_ audio: RecordedAudio, _ gen: Int) async {
        if audio.wav.count <= 44 { return fail(.noAudio, audio: nil, gen) }
        if audio.wav.count < WAV.minBytes { return fail(.tooShort, audio: nil, gen) }
        await send(audio, gen)
    }

    private func send(_ audio: RecordedAudio, _ gen: Int) async {
        let client = self.client
        let prompt = await vocabulary.current(client)
        guard gen == generation else { return }
        let viaText = mode == .translate && TranslateTargets.usesTextModel(target)
        let task: AudioTask = mode == .translate && !viaText ? .translate : .transcribe
        do {
            let text = try await client.transcribe(audio.wav, task: task, prompt: prompt)
            guard gen == generation else { return }
            log("POST \(task.path) -> HTTP 200 (\(String(format: "%.1f", audio.seconds))s, \(audio.wav.count) bytes, mode \(mode.rawValue))")
            keptAudio = nil
            if viaText {
                lastTranscript = text
                transition(.translating)
                await translatePending(gen)
            } else {
                await deliver(text, transcript: "", audio: audio, gen)
            }
        } catch {
            guard gen == generation else { return }
            log("POST \(task.path) failed: \(error.outcome)")
            fail(error, audio: audio, gen)
        }
    }

    private func translatePending(_ gen: Int) async {
        let source = takeConfig.language == "auto" ? nil : takeConfig.language
        do {
            let text = try await client.translateText(lastTranscript, target: target, source: source)
            guard gen == generation else { return }
            log("POST \(AppClient.textTranslatePath) -> HTTP 200 (\(lastTranscript.count) chars, target \(target), source \(source ?? "auto"))")
            await deliver(text, transcript: lastTranscript, audio: nil, gen)
        } catch {
            guard gen == generation else { return }
            fail(error, audio: nil, gen)
        }
    }

    private func deliver(_ text: String, transcript: String, audio: RecordedAudio?, _ gen: Int,
                         alreadyTyping: Bool = false) async {
        if !alreadyTyping { transition(.typing) }
        do {
            let how = try await paster.deliver(text, restoreClipboard: takeConfig.restoreClipboard)
            guard gen == generation else { return }
            keptText = nil
            log("\(how == .pasted ? "pasted" : "copied") \(text.count) characters")
            finish(how == .pasted ? .pasted : .copied, text: text, transcript: transcript)
        } catch {
            guard gen == generation else { return }
            if audio == nil { keptText = text }          // nothing to re-send: keep what was ready to paste
            fail(error, audio: audio, gen)
        }
    }

    private func fail(_ error: DictateError, audio: RecordedAudio?, _ gen: Int) {
        guard gen == generation else { return }
        if error.keepsAudio, let audio { keptAudio = audio }
        log("error: \(error.message)")
        finish(.failed(error), text: "", transcript: lastTranscript)
    }

    private func finish(_ end: TakePhase, text: String, transcript: String = "") {
        last = TakeResult(mode: mode, target: target, phase: end, text: text, transcript: transcript,
                          duration: frozen, stopReason: stopReason)
        transition(end)
    }

    /// Every log line goes through here: the password (current and of the running take) never reaches the sink.
    private func log(_ message: String) {
        var line = DictateLog.scrub(message, secret: takeConfig.password)
        line = DictateLog.scrub(line, secret: config.password)
        sink(line)
    }

    private func transition(_ next: TakePhase) {
        phase = next
        history.append(next.name)
        changed()
    }

    private func nextGeneration() -> Int {
        generation += 1
        return generation
    }

    private func changed() {
        onChange?(self)
        for (_, f) in observers { f(self) }
    }
}
