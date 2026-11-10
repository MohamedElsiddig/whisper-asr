// Whisper Dictate (macOS) — one take, start to paste: the dictate_core.py `TakeEngine` state machine plus
// the app's press/release rules (#48 C1/C2: toggle vs hold; a finished result settles to idle on the next
// press; only a LIVE take blocks a press). Recorder, paster, clock and HTTP transport are injected, so the
// whole flow runs headless in tests (no microphone, no Accessibility, no display, no TCC prompt).
//
//   idle → listening ─┬→ (limit-reached) → transcribing ─┬→ typing → done-pasted | done-copied
//                     │                                  ├→ translating → typing → …   (target ≠ English)
//                     └→ cancelled → idle                ├→ cleaning-up → typing → done-pasted | done-copied   (GS-5)
//                                                        │       └→ (failed / too slow) typing → done-pasted-raw | done-copied-raw
//                                                        └→ <error outcome> (nothing-heard, app-unreachable, dictionary-echo, …)
// Clean-up (plan §4.4): the dictate key with CLEANUP=on, the translate key with CLEANUP=on|translate-only (English:
// a /v1/text/cleanup call; other targets: the style rides on /v1/text/translate, no extra state). Every clean-up
// failure pastes the transcript AS SPOKEN (owner decision 2) and keeps it for Retry clean-up, which only copies.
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
    /// Put the text on the clipboard only, no ⌘V (GS-5 Retry clean-up: never paste a second time).
    func copy(_ text: String) throws(DictateError)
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
    /// GS-5: the text model is cleaning the transcript (also a Retry clean-up).
    case cleaningUp
    case pasted, copied
    /// The clean-up failed or was too slow: the transcript was pasted / copied as spoken.
    case pastedRaw(CleanupFallback), copiedRaw(CleanupFallback)
    /// Retry clean-up worked: the cleaned text is on the clipboard (never pasted over the text already typed).
    case cleanedCopied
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
        case .cleaningUp: return "cleaning-up"
        case .pasted: return "done-pasted"
        case .copied: return "done-copied"
        case .pastedRaw: return "done-pasted-raw"
        case .copiedRaw: return "done-copied-raw"
        case .cleanedCopied: return "done-cleaned-copied"
        case let .failed(e): return e.outcome
        }
    }

    /// A press is refused only while a take is live.
    public var isLive: Bool {
        switch self {
        case .listening, .limitReached, .transcribing, .translating, .typing, .cleaningUp: return true
        default: return false
        }
    }

    public var isTerminal: Bool {
        switch self {
        case .pasted, .copied, .pastedRaw, .copiedRaw, .cleanedCopied, .failed: return true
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
    /// GS-5: the delivered text is the text model's clean-up.
    public var cleaned = false
    /// The text model that cleaned it (from the reply), when known.
    public var cleanupModel: String? = nil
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
    /// GS-5: the transcript pasted as spoken after a failed clean-up, kept for Retry clean-up (memory only).
    public private(set) var keptRaw: String? = nil
    /// A Retry clean-up is running (the pill has no "As spoken" then: the text is already typed).
    public private(set) var cleanupRetrying = false
    /// Tests: how long the client waits for a clean-up (nil = CLEANUP_TIMEOUT_SEC + 2 s).
    public var cleanupDeadline: Double? = nil
    /// The text the running clean-up is cleaning ("As spoken" pastes it).
    private var cleanupSource = ""
    /// The language the take's clean-up was sent with (Retry clean-up sends the same one).
    private var cleanupLanguage: String? = nil
    /// The as-spoken phase a Retry clean-up started from (a new press puts it back, then starts the new take).
    private var retryFrom: TakePhase? = nil

    // MARK: P8.1 dictation history (API-CONTRACT "Mac task (S5)")

    /// The take's id: a UUID v4 made at `listening`, replaced by the app's `X-Dictation-Id` once an upload is
    /// answered with one, reused by Retry / Retry clean-up (and after a quit, from failed.json).
    public private(set) var takeID: String? = nil
    /// The last upload was answered with `X-Dictation-Id` (the app keeps an entry): only then is a report sent.
    public private(set) var entryKnown = false
    /// The id the outcome is reported under (nil = no entry: history off, an older app, no answer).
    public var serverID: String? { entryKnown ? takeID : nil }
    /// `X-Dictation-Client: mac/<version>` (the app sets the bundle's version).
    public var clientVersion = "dev"
    /// The frontmost app when a take starts (the app reads NSWorkspace; nil = unknown, no app headers).
    public var frontmostApp: (@MainActor () -> DictationApp?)? = nil
    public private(set) var takeApp: DictationApp? = nil
    /// P8.1 item 2 (review W1): the browser site hint, looked up OFF the main actor and only after the recorder has
    /// started, so a slow Accessibility answer never delays recording. It only has to be ready before the audio
    /// upload (awaited there); the app reads the window title, keeps only the `SiteHint` key and drops the title.
    public var siteHint: (@Sendable (DictationApp) async -> String?)? = nil
    private var siteTask: Task<String?, Never>? = nil
    /// The failed take on disk (owner answer 6). nil = memory only (tests, self-test).
    public var failedStore: FailedTakeStore? = nil
    /// The kept audio was read from disk at launch: Retry Last Take re-sends it with its id.
    public private(set) var restored = false
    /// Reports in flight (tests wait for them; the take never does).
    private var reports: [Task<Void, Never>] = []
    /// When the work being reported started (the recording stopped, or a Retry was pressed).
    private var workStartedAt = 0.0
    /// What the text being delivered is (`delivered` in the report).
    private var deliveredKind: DeliveredText = .spoken
    /// What the text being cleaned up is (spoken, or Whisper's English translation).
    private var cleanupKind: DeliveredText = .spoken
    /// The client gave up on the clean-up without an answer from the app (seconds waited).
    private var cleanupGaveUp: Double? = nil
    /// The user chose As spoken while the clean-up ran.
    private var chosenAsSpoken = false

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
        if restored, phase == .idle, keptAudio != nil { return true }
        guard case let .failed(e) = phase else { return false }
        if keptAudio != nil { return true }
        if case .translateFailed = e { return !lastTranscript.isEmpty }
        if case .pasteFailed = e { return keptText != nil }
        return false
    }

    /// GS-5: the pill's Retry on `Pasted as spoken`: clean the kept transcript again and copy it.
    public var canRetryCleanup: Bool {
        switch phase {
        case .pastedRaw, .copiedRaw: return keptRaw != nil
        default: return false
        }
    }

    /// Does the running (or last) take get a clean-up (its frozen CLEANUP and mode)?
    public var cleanupApplies: Bool { takeConfig.cleanup.applies(to: mode) }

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
            workStartedAt = clock.now()
            // Live at once (review round 2, as the audio branch goes to .transcribing): a second Retry before the
            // task runs finds a live take and is refused, so the text is never pasted twice.
            transition(.typing)
            let gen = nextGeneration()
            let transcript = lastTranscript
            let kind = deliveredKind
            work = Task { await self.deliver(text, transcript: transcript, audio: nil, gen, alreadyTyping: true, kind: kind) }
            return true
        }
        let retryable: Bool = { if case .failed = phase { return true }; return restored && phase == .idle }()
        guard retryable, let audio = keptAudio else { return false }
        history = []
        keptRaw = nil
        frozen = audio.seconds
        workStartedAt = clock.now()
        resetReportFacts()
        if restored { log("retry: re-sending the failed take kept on disk (same id)") }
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
        workStartedAt = clock.now()
        resetReportFacts()
        _ = refreshConnection()
        transition(.translating)
        let gen = nextGeneration()
        work = Task { await self.translatePending(gen) }
        return true
    }

    /// GS-5 "As spoken" (pill, menu): while cleaning up, paste the transcript at once and drop the clean-up.
    @discardableResult
    public func pasteAsSpoken() -> Bool {
        guard phase == .cleaningUp, !cleanupRetrying else { return false }
        work?.cancel()
        let gen = nextGeneration()
        let text = cleanupSource
        log("clean-up: paste as spoken (chosen) — the clean-up was dropped")
        chosenAsSpoken = true
        cleanupGaveUp = nil
        transition(.typing)
        let kind = cleanupKind
        work = Task { await self.deliver(text, transcript: text, audio: nil, gen, alreadyTyping: true, kind: kind) }
        return true
    }

    /// GS-5 Retry clean-up (owner decision 2): clean the transcript that was pasted as spoken and COPY the result —
    /// never paste a second time over text already typed. Current APP_URL / PASSWORD (option B); the take's style and
    /// language stay frozen. A failure leaves the take as it was (pasted as spoken), with the new reason.
    @discardableResult
    public func retryCleanup() -> Bool {
        guard canRetryCleanup, let text = keptRaw else { return false }
        let copiedBefore: Bool
        if case .copiedRaw = phase { copiedBefore = true } else { copiedBefore = false }
        retryFrom = phase
        history = []
        workStartedAt = clock.now()
        cleanupGaveUp = nil
        chosenAsSpoken = false
        _ = refreshConnection()
        cleanupRetrying = true
        cleanupSource = text
        transition(.cleaningUp)
        let gen = nextGeneration()
        work = Task { await self.retryCleanupPending(text, copiedBefore: copiedBefore, gen) }
        return true
    }

    private func retryCleanupPending(_ text: String, copiedBefore: Bool, _ gen: Int) async {
        let (r, gaveUp, style) = await cleanupCall(text, language: cleanupLanguage)
        guard gen == generation else { return }
        cleanupGaveUp = gaveUp
        cleanupRetrying = false
        retryFrom = nil
        func asSpoken(_ f: CleanupFallback) {
            log("clean-up retry: \(f.key) — the text stays as spoken")
            finish(copiedBefore ? .copiedRaw(f) : .pastedRaw(f), text: text, transcript: text)
        }
        switch r {
        case let .cleaned(cleaned, model):
            do {
                try paster.copy(cleaned)
            } catch {
                return asSpoken(.failed("the clipboard refused the cleaned text"))
            }
            keptRaw = nil
            log("clean-up retry: cleaned (\(style), \(text.count) → \(cleaned.count) characters) — copied")
            finish(.cleanedCopied, text: cleaned, transcript: text, cleaned: true, model: model)
        case let .guarded(_, reason) where reason == Self.toneOff:
            log("clean-up retry: \(reason) (\(style))")
            asSpoken(.failed("clean-up is off for this app"))
        case let .guarded(input, reason) where reason == Self.plainUnchanged:
            // Review S2 (contract: `cleaned: false`): Plain found nothing to remove — the input is copied as it is,
            // never marked cleaned (Done · copied, not "Cleaned text copied").
            do { try paster.copy(input) } catch { return asSpoken(.failed("the clipboard refused the text")) }
            keptRaw = nil
            log("clean-up retry: \(reason) (\(style)) — copied as it is")
            finish(.copied, text: input, transcript: text)
        case let .guarded(_, reason):
            log("clean-up retry: \(reason)")
            asSpoken(.failed("the text model's answer didn't look like a clean-up"))
        case .dictionaryEcho:
            asSpoken(.failed("heard only your dictionary words"))
        case let .fallback(f):
            asSpoken(f)
        }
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

    /// Fix round (QA medium / review W2): a Retry clean-up only copies, so it must never hold dictation up. Drop it
    /// (its answer is ignored), put the take back to "as spoken" and say so. Also the pill's × while it runs.
    @discardableResult
    public func cancelRetryCleanup() -> Bool {
        guard phase == .cleaningUp, cleanupRetrying, let back = retryFrom else { return false }
        work?.cancel()
        _ = nextGeneration()
        cleanupRetrying = false
        retryFrom = nil
        log("clean-up retry: dropped (a new take or dismissed) — the text stays as spoken")
        transition(back)
        return true
    }

    private func startOrStop(_ m: TakeMode) {
        if cleanupRetrying { cancelRetryCleanup() }
        if phase == .listening { stop(.user); return }
        if phase.isLive { log("a take is still being transcribed; ignoring the press"); return }
        settle()
        start(m)
    }

    private func beginHold(_ trigger: Trigger, _ m: TakeMode) {
        if cleanupRetrying { cancelRetryCleanup() }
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
        keptRaw = nil
        cleanupRetrying = false
        retryFrom = nil
        frozen = 0
        // P8.1: a new take, a new id; the frontmost app now (before our pill can show).
        takeID = DictationID.make()
        entryKnown = false
        restored = false
        takeApp = frontmostApp?()
        siteTask?.cancel()
        siteTask = nil
        resetReportFacts()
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
        // W1: after the recorder started and the pill shows; never on the main actor.
        if let app = takeApp, let hint = siteHint, SiteHint.isBrowser(app.id) {
            siteTask = Task.detached(priority: .userInitiated) { await hint(app) }
        }
    }

    /// The site hint, once ready (before the audio upload). A key outside the fixed list is dropped.
    private func settleSite() async {
        guard let task = siteTask else { return }
        let id = takeID
        let site = await task.value
        guard id == takeID, siteTask == task else { return }        // a newer take started meanwhile
        siteTask = nil
        if let site, SiteHint.keys.contains(site) { takeApp?.site = site }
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
        workStartedAt = clock.now()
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
        await settleSite()
        guard gen == generation else { return }
        if takeID == nil { takeID = DictationID.make() }
        let tag = takeID.map { DictationTag(id: $0, clientVersion: clientVersion, mode: mode,
                                            target: mode == .translate ? target : nil, app: takeApp) }
        let answer = await client.transcribeTake(audio.wav, task: task, prompt: prompt, dictation: tag)
        guard gen == generation else { return }
        // The app's id wins (it replaces an id it found invalid); no header = no entry, no report.
        if let id = answer.dictationID {
            if id != takeID { log("dictation: the app answered with its own id — using it") }
            takeID = id
        }
        entryKnown = answer.dictationID != nil
        do {
            let text = try answer.text.get()
            log("POST \(task.path) -> HTTP 200 (\(String(format: "%.1f", audio.seconds))s, \(audio.wav.count) bytes, mode \(mode.rawValue))")
            keptAudio = nil
            restored = false
            dropFailedTake()
            // GS-5, always on (owner decision 12): a transcript that is only the dictionary list is never pasted.
            if VocabularyEcho.isEcho(text, prompt: prompt) {
                log("echo guard: the transcript is only the dictionary list — nothing pasted")
                lastTranscript = text                    // kept for Copy (the pill, Copy Last Transcript)
                return fail(.dictionaryEcho, audio: nil, gen)
            }
            let kind: DeliveredText = mode == .translate ? .translated : .spoken
            if viaText {
                lastTranscript = text
                transition(.translating)
                await translatePending(gen)
            } else if cleanupApplies {
                lastTranscript = text
                await cleanUp(text, language: mode == .translate ? "en" : takeLanguage, gen, kind: kind)
            } else {
                await deliver(text, transcript: "", audio: audio, gen, kind: kind)
            }
        } catch {
            guard gen == generation else { return }
            log("POST \(task.path) failed: \(error.outcome)")
            fail(error, audio: audio, gen)
        }
    }

    private func translatePending(_ gen: Int) async {
        let source = takeConfig.language == "auto" ? nil : takeConfig.language
        let style = cleanupApplies ? takeConfig.cleanupStyle : nil
        do {
            let reply = try await client.translate(lastTranscript, target: target, source: source, style: style,
                                                   dictationID: takeID, app: takeApp)
            guard gen == generation else { return }
            if reply.autoFellBack, let style { log("POST \(AppClient.textTranslatePath): this app build has no \(style.title) style — used light") }
            let applied = style == .auto && !reply.autoFellBack ? " → \(reply.resolvedStyle ?? "none")" : ""
            log("POST \(AppClient.textTranslatePath) -> HTTP 200 (\(lastTranscript.count) chars, target \(target), source \(source ?? "auto")\(style.map { ", style \($0.rawValue)\(applied)" } ?? ""))")
            if style != nil && reply.skipped {
                // Source == target: nothing was translated, so nothing was cleaned either (API contract).
                // QA (fix round): the text is in the target language, so say that one, not "en".
                return await cleanUp(reply.text, language: target, gen, kind: .spoken)
            }
            // The one-call translate + clean-up is stored as the translation (the contract): `translated`.
            await deliver(reply.text, transcript: lastTranscript, audio: nil, gen, cleaned: style != nil,
                          kind: reply.skipped ? .spoken : .translated)
        } catch {
            guard gen == generation else { return }
            fail(error, audio: nil, gen)
        }
    }

    /// P8.1 item 2 answers (`200 cleaned: false`): a rule turned clean-up off for the app · Plain removed nothing.
    public static let toneOff = "tone:off"
    public static let plainUnchanged = "tone:plain-unchanged"

    /// The take's spoken language for the clean-up (auto = none sent).
    private var takeLanguage: String? { takeConfig.language == "auto" ? nil : takeConfig.language }

    /// The clean-up call with the take's frozen style and timeout. `language`: English for Whisper's translation,
    /// the target after a skipped text translation, else the take's own.
    /// `gaveUp`: P8.1 — the client gave up with no answer from the app (seconds waited) → the report says
    /// `client-timeout`. Callers store it only after their generation check (a dropped call never marks a newer take).
    /// P8.1 item 2: with Per app (`auto`) the take's app (frontmost at take start, + site) rides along; Retry
    /// clean-up reuses it. `style`: the log's words for the style used (`auto → formal (category email)`).
    private func cleanupCall(_ text: String, language: String?) async
        -> (result: CleanupResult, gaveUp: Double?, style: String) {
        let t0 = clock.now()
        let chosen = takeConfig.cleanupStyle
        let a = await client.cleanupAnswer(text, style: chosen, language: language,
                                           timeoutSec: takeConfig.cleanupTimeoutSec, deadline: cleanupDeadline,
                                           dictationID: takeID, app: takeApp)
        if a.autoFellBack { log("POST \(AppClient.cleanupPath): this app build has no \(chosen.title) style — used light") }
        var style = chosen.rawValue
        if a.autoFellBack { style = "\(chosen.rawValue) → light" }
        else if chosen == .auto { style = "auto → \(a.toneWords ?? "?")" }
        return (a.result, (a.result == .fallback(.tooSlow) && !a.answered) ? max(0, clock.now() - t0) : nil, style)
    }

    /// Clean `text` up, then paste: the cleaned text, the guard's input (silently), or the text as spoken.
    private func cleanUp(_ text: String, language: String?, _ gen: Int, kind: DeliveredText) async {
        cleanupSource = text
        cleanupLanguage = language
        cleanupKind = kind
        transition(.cleaningUp)
        let (r, gaveUp, style) = await cleanupCall(text, language: language)
        guard gen == generation else { return }
        cleanupGaveUp = gaveUp
        switch r {
        case let .cleaned(cleaned, model):
            log("POST \(AppClient.cleanupPath) -> cleaned (\(style), \(text.count) → \(cleaned.count) characters)")
            await deliver(cleaned, transcript: text, audio: nil, gen, cleaned: true, model: model, kind: .cleaned)
        case let .guarded(input, reason) where reason == Self.toneOff || reason == Self.plainUnchanged:
            // P8.1 item 2: a rule turned clean-up off for this app, or Plain had nothing to remove — paste the
            // input silently, like any guard (no fallback reason on the pill).
            log("POST \(AppClient.cleanupPath) -> \(reason) (\(style)) — pasting the text as it is")
            await deliver(input, transcript: text, audio: nil, gen, kind: kind)
        case let .guarded(input, reason):
            log("POST \(AppClient.cleanupPath) -> \(reason) — pasting the text as spoken")
            await deliver(input, transcript: text, audio: nil, gen, kind: kind)
        case .dictionaryEcho:
            log("POST \(AppClient.cleanupPath) -> dictionary_echo — nothing pasted")
            fail(.dictionaryEcho, audio: nil, gen)
        case let .fallback(f):
            log("clean-up: \(f.message) — pasting the text as spoken")
            await deliver(text, transcript: text, audio: nil, gen, fallback: f, kind: kind)
        }
    }

    private func deliver(_ text: String, transcript: String, audio: RecordedAudio?, _ gen: Int,
                         alreadyTyping: Bool = false, cleaned: Bool = false, model: String? = nil,
                         fallback: CleanupFallback? = nil, kind: DeliveredText) async {
        deliveredKind = kind
        if !alreadyTyping { transition(.typing) }
        do {
            let how = try await paster.deliver(text, restoreClipboard: takeConfig.restoreClipboard)
            guard gen == generation else { return }
            keptText = nil
            log("\(how == .pasted ? "pasted" : "copied") \(text.count) characters\(fallback == nil ? "" : " (as spoken)")")
            if let fallback {
                keptRaw = text
                return finish(how == .pasted ? .pastedRaw(fallback) : .copiedRaw(fallback), text: text, transcript: transcript)
            }
            finish(how == .pasted ? .pasted : .copied, text: text, transcript: transcript, cleaned: cleaned, model: model)
        } catch {
            guard gen == generation else { return }
            if audio == nil { keptText = text }          // nothing to re-send: keep what was ready to paste
            fail(error, audio: audio, gen)
        }
    }

    private func fail(_ error: DictateError, audio: RecordedAudio?, _ gen: Int) {
        guard gen == generation else { return }
        if error.keepsAudio, let audio {
            keptAudio = audio
            keepFailedTake(audio)
        }
        log("error: \(error.message)")
        finish(.failed(error), text: "", transcript: lastTranscript)
    }

    private func finish(_ end: TakePhase, text: String, transcript: String = "", cleaned: Bool = false,
                        model: String? = nil) {
        last = TakeResult(mode: mode, target: target, phase: end, text: text, transcript: transcript,
                          duration: frozen, stopReason: stopReason, cleaned: cleaned, cleanupModel: model)
        transition(end)
        sendReport(end)
    }

    // MARK: P8.1 report + failed take on disk

    private func resetReportFacts() {
        cleanupGaveUp = nil
        chosenAsSpoken = false
        deliveredKind = .spoken
    }

    /// One report per terminal phase, fire and forget (2 s), only when the app keeps an entry for the take. It never
    /// changes the phase and never holds the paste up (the paste is already done).
    private func sendReport(_ end: TakePhase) {
        guard let id = serverID else { return }
        var o = DictationReport.Outcome(phase: end, delivered: deliveredKind)
        o.cleanupClientTimeout = cleanupGaveUp != nil
        o.cleanupSec = cleanupGaveUp
        o.asSpoken = chosenAsSpoken
        o.totalSec = max(0, clock.now() - workStartedAt)
        guard let r = DictationReport.make(o) else { return }
        let client = self.client
        reports.removeAll { $0.isCancelled }
        reports.append(Task { [weak self] in
            let ok = await client.report(id: id, r)
            self?.log("report: \(r.paste.rawValue)\(r.delivered.map { ", delivered \($0.rawValue)" } ?? "") — \(ok ? "stored" : "not stored")")
        })
    }

    /// Tests: wait for the reports sent so far.
    public func waitForReports() async {
        let rs = reports
        reports = []
        for r in rs { await r.value }
    }

    /// Keep the failed take on disk with its id (replaces the previous one).
    private func keepFailedTake(_ audio: RecordedAudio) {
        guard let store = failedStore, let id = takeID else { return }
        do {
            try store.save(FailedTake(id: id, audio: audio, mode: mode, target: mode == .translate ? target : nil))
            log("failed take kept on disk for Retry (\(String(format: "%.1f", audio.seconds)) s)")
        } catch {
            log("failed take not kept on disk: \(error.description)")
        }
    }

    /// An upload went through: the failed take on disk is done with.
    private func dropFailedTake() {
        guard let store = failedStore, store.exists else { return }
        store.clear()
        log("failed take on disk removed (the upload went through)")
    }

    /// Launch: a failed take kept by an earlier run becomes Retry Last Take (same audio, same id). The phase stays idle.
    @discardableResult
    public func restoreFailedTake() -> Bool {
        guard phase == .idle, keptAudio == nil, let store = failedStore, let f = store.load() else { return false }
        takeConfig = config
        mode = f.mode
        target = TranslateTargets.normalise(f.target ?? config.translateTarget)
        keptAudio = f.audio
        takeID = f.id
        entryKnown = false
        restored = true
        frozen = f.audio.seconds
        log("a failed take from an earlier run is kept (\(String(format: "%.1f", f.audio.seconds)) s) — Retry Last Take re-sends it")
        changed()
        return true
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
