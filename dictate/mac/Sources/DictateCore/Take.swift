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
// P8.1 item 3, edit by voice (the edit key):
//   idle → reading (the selection: AX, else ⌘C) → listening (the instruction) → transcribing → editing (/v1/text/edit)
//        → typing → done-edited (pasted over the selection) | done-edit-copied (terminal, read-only, moved, no access)
//        | edit-unchanged (a guard) | <error> (edit-no-selection, edit-secure-field, edit-timeout, edit-not-an-edit, …)
//   A Hold take whose selection Accessibility can't see reads it with ⌘C at the release (the keys are down until then).
// P8.1 item 4, the assistant key (⌃⌥A):
//   idle → listening (the command) → transcribing → asking (/v1/assistant; a 202 task is polled every second; × / esc
//        cancels it) → assistant-done (the answer card: Copy / Open / Read aloud) | assistant-confirm (Go / Cancel)
//        | assistant-choose (1–3) | assistant-refused | assistant-failed | assistant-cancelled
//   Go / a choice → asking → … again. Nothing is ever pasted; Copy puts the answer on the clipboard on press only.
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
    /// P8.1 item 5: the running take's samples for the streaming preview, read as a copy off the main actor (nil = this
    /// recorder can't share them: no preview). Asked right after `start`.
    func previewSource() -> (any PreviewSampleSource)?
}

extension TakeRecorder {
    public func previewSource() -> (any PreviewSampleSource)? { nil }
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

public enum TakeMode: String, CaseIterable, Sendable {
    case dictate, translate
    /// P8.1 item 3: edit the selected text by voice (⌃⌥E).
    case edit
    /// P8.1 item 4: ask the assistant about your recordings (⌃⌥A). The answer is shown, never pasted.
    case assistant

    /// The action's name in Settings, the header and the clash messages.
    public var title: String {
        switch self {
        case .dictate: return "Dictate"
        case .translate: return "Translate"
        case .edit: return "Edit selection"
        case .assistant: return "Ask assistant"
        }
    }

    /// The action's default chord on the Mac.
    public var defaultChord: String {
        switch self {
        case .dictate: return Chord.defaultDictate
        case .translate: return Chord.defaultTranslate
        case .edit: return Chord.defaultEdit
        case .assistant: return Chord.defaultAssistant
        }
    }
}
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
    /// P8.1 item 3: reading the selection (at the press; a Hold take's ⌘C fallback at the release).
    case reading
    /// P8.1 item 3: the text model is editing the selection.
    case editing
    /// The edit was pasted over the selection (⌘Z in the app undoes it).
    case edited
    /// The edit was copied, not pasted (the document is unchanged).
    case editCopied(EditCopyReason)
    /// A guard refused the rewrite (`edited: false`): the document is unchanged.
    case editUnchanged(reason: String, op: String?)
    /// P8.1 item 4: the assistant is working on the command (the first call, a poll of a running task, a confirm).
    case asking
    /// P8.1 item 4: the assistant's reply is shown (the card or a short pill). Nothing was pasted.
    case answered(AssistantShown)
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
        case .reading: return "reading"
        case .editing: return "editing"
        case .edited: return "done-edited"
        case .editCopied: return "done-edit-copied"
        case .editUnchanged: return "edit-unchanged"
        case .asking: return "asking"
        case let .answered(k): return "assistant-\(k.rawValue)"
        case let .failed(e): return e.outcome
        }
    }

    /// A press is refused only while a take is live.
    public var isLive: Bool {
        switch self {
        case .listening, .limitReached, .transcribing, .translating, .typing, .cleaningUp, .reading, .editing, .asking: return true
        default: return false
        }
    }

    public var isTerminal: Bool {
        switch self {
        case .pasted, .copied, .pastedRaw, .copiedRaw, .cleanedCopied, .failed, .edited, .editCopied, .editUnchanged, .answered:
            return true
        default: return false
        }
    }
}

/// P8.1 item 4: what the shown reply is (the terminal phase's kind).
public enum AssistantShown: String, Equatable, Sendable {
    /// `done`: the answer card (Copy / Open / Read aloud).
    case done
    /// Go / Cancel (documents, a long summary, a cloud question, a model-picked side effect).
    case confirm
    /// Which recording? (1–3).
    case choose
    /// Not something the assistant does, not understood, no match, no provider.
    case refused
    /// The task failed (`model_failed`, `timeout`, …) or was refused before it started (`no_text_model`, …).
    case failed
    /// Cancelled (a document run that already started keeps running; the answer says so).
    case cancelled
}

/// A refusal before a task started, or no answer at all (the pill's words come from `code`).
public struct AssistantFailure: Equatable, Sendable {
    public var code: String
    public var detail: String
    public init(code: String, detail: String) {
        self.code = code
        self.detail = detail
    }
}

/// Read aloud: the speech is being made (`duration` nil) or plays.
public struct AnswerSpeech: Equatable, Sendable {
    public var model: String?
    public var voice: String?
    public var duration: Double?
    public init(model: String?, voice: String?, duration: Double? = nil) {
        self.model = model
        self.voice = voice
        self.duration = duration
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
    /// P8.1 item 3: the selection the edit started from (memory only; the pill's Original, the menu's Copy Last Edit
    /// Original) and the operation the app picked.
    public var editOriginal: String? = nil
    public var editOp: String? = nil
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

    // MARK: P8.1 item 3 edit by voice (memory only; the selection is never logged — its length and `via` only)

    /// Reads the selection (nil = no Accessibility wiring: the edit key is refused with "Needs Accessibility").
    public var selection: (any SelectionSource)? = nil
    /// The selection of the current (or last) edit take, the spoken instruction and the edited text.
    public private(set) var editSelection: EditSelection? = nil
    public private(set) var editInstruction: String? = nil
    public private(set) var editResultText: String? = nil
    public private(set) var editOp: String? = nil
    public private(set) var editModel: String? = nil
    /// The original of the last edit that produced a result this session (the menu's Copy Last Edit Original).
    public private(set) var lastEditOriginal: String? = nil
    /// Tests: how long the client waits for the edit (nil = EDIT_TIMEOUT_SEC + 2 s).
    public var editDeadline: Double? = nil
    /// The pill's `“first words…”` while listening for the instruction.
    public var selectionPreview: String? { editSelection.map { EditRules.preview($0.text) } }
    /// The edit take is a Hold take (its keys are down while it reads and records).
    private var editHeld = false
    /// The Hold key was released while the selection was still being read: nothing is recorded.
    private var editReleasedEarly = false
    /// A Hold take with no Accessibility selection: ⌘C runs at the release, before the upload.
    private var pendingCopy = false
    /// The client gave up on the edit with no answer from the app (the report's `client-timeout`).
    private var editGaveUp = false
    /// Review W2: when the recording stopped (or Retry edit was pressed) — any key or click after it means the ⌘C
    /// selection may have moved.
    private var editQuietSince = 0.0
    /// The text model's refused rewrite (`rejected_text` with `edited: false`): the pill's Result copies it.
    public private(set) var editRejectedText: String? = nil
    /// S8: the spoken instruction was longer than the server takes and was cut at a word boundary.
    public private(set) var instructionShortened = false

    // MARK: P8.1 item 4 assistant (memory only; the command and the answer are never logged — lengths, intent, status)

    /// The command as sent (the transcript, shortened to 500 characters).
    public private(set) var assistantCommand: String? = nil
    /// The latest reply of the running (or shown) task.
    public private(set) var assistantReply: AssistantReply? = nil
    /// A refusal before a task, or no answer (`assistant-failed` without a reply).
    public private(set) var assistantFailure: AssistantFailure? = nil
    /// The last answer this session (the menu's Last Answer…), with its take id.
    public private(set) var lastAnswer: AssistantReply? = nil
    private var lastAnswerTake: (id: String?, known: Bool) = (nil, false)
    /// Read aloud (nil = not speaking).
    public private(set) var speaking: AnswerSpeech? = nil
    /// Plays the spoken answer (nil = no Read aloud on this Mac).
    public var answerPlayer: (any AnswerPlayer)? = nil
    /// Opens a URL in the default browser (the app: NSWorkspace). nil = Open does nothing.
    public var openURL: (@MainActor (URL) -> Void)? = nil
    /// The app answered `409 assistant_off`: the menu and Settings hide the key.
    public var onAssistantOff: (@MainActor () -> Void)? = nil
    /// Tests: the poll cadence (s) and the client deadline (nil = timeout_sec + 5 s).
    public var assistantPollInterval = AssistantRules.pollInterval
    public var assistantDeadline: Double? = nil
    /// Seconds played of the answer being read aloud.
    public var speakingPosition: Double { speaking?.duration == nil ? 0 : (answerPlayer?.position ?? 0) }
    /// When the confirm / choose card was shown (its token expires `expires_sec` later).
    public private(set) var assistantShownAt = 0.0
    private var assistantActed: Set<AssistantOutcome> = []
    private var speechToken = 0

    // MARK: P8.1 item 5 streaming preview (pill only; never pasted, logged or stored)

    /// The words so far for the pill (`.off` when this take has no preview). Kept, dimmed by the pill, while the final
    /// pass transcribes; reset by the next take or a cancel.
    public private(set) var preview = PreviewSnapshot()
    /// Builds the take's preview channel (nil = the app's `/v1/dictations/{id}/preview`). Tests inject a fake.
    public var previewChannel: (@Sendable (AppClient, DictationTag) -> any PreviewChannel)? = nil
    /// The streamer's cadence and deadlines (tests make them fast).
    public var previewTiming = PreviewStreamer.Timing()
    /// What the take's open said about the console's master switch: true = a preview opened (the switch is on);
    /// nil = off, or an app without the preview (the app asks `GET /v1/dictations/preview/status` to tell them apart).
    public var onPreviewMaster: (@MainActor (Bool?) -> Void)? = nil
    private var previewStreamer: PreviewStreamer? = nil
    /// Bumped whenever the preview stops or a new one starts: a late snapshot of an older streamer is dropped.
    private var previewToken = 0
    /// Tests: the running (or last) take's streamer.
    public var previewStreamerForTests: PreviewStreamer? { previewStreamer ?? lastStreamer }
    private var lastStreamer: PreviewStreamer? = nil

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
    /// P8.1 item 6: where a remote server's secret is read. The app passes its ONE store (review C2) so a pairing or an
    /// Unpair in Settings is what the next request carries; the store caches, so a request is not a Keychain read.
    public var secrets: any SecretStore = KeychainStore.login
    /// Review W2: asked before a take starts (any trigger). A non-nil error means nothing may be recorded — a changed
    /// certificate or a blocked password; the take ends at once as that failure with `notRecorded` set (the pill says
    /// "nothing recorded"). nil = record as usual (a certificate to approve or an offline server still records).
    public var startGate: (@MainActor () -> DictateError?)? = nil
    /// The last take was refused by `startGate`: no microphone, no request, no audio kept.
    public private(set) var notRecorded = false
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

    /// P8.1 item 3: the pill's Retry on `Edit took too long` / a failed edit: the kept selection and instruction are
    /// sent again (memory only, same take id); nothing is recorded or transcribed again.
    public var canRetryEdit: Bool {
        guard mode == .edit, editSelection != nil, editInstruction != nil, case let .failed(e) = phase else { return false }
        switch e {
        case .editTimeout, .editFailed: return true
        default: return false
        }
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
        else if phase == .reading { editReleasedEarly = true }     // P8.1 item 3: let go before the selection was read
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
        stopPreview(keepWords: false)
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
        if case .answered = phase { leaveAssistant() }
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

    /// P8.1 item 3 Retry edit: re-send `/v1/text/edit` with the kept selection + instruction (current APP_URL /
    /// PASSWORD, as every Retry), then apply the paste rules again.
    @discardableResult
    public func retryEdit() -> Bool {
        guard canRetryEdit else { return false }
        history = []
        workStartedAt = clock.now()
        editQuietSince = clock.now()
        editRejectedText = nil
        resetReportFacts()
        _ = refreshConnection()
        transition(.editing)
        let gen = nextGeneration()
        work = Task { await self.runEdit(gen) }
        return true
    }

    /// P8.1 item 3: × / esc while the text model edits — the answer is ignored and the text stays as it is.
    @discardableResult
    public func cancelEdit() -> Bool {
        // Review W6: also while the selection is being read (a Hold take's ⌘C read after the recording).
        guard phase == .editing || phase == .reading else { return false }
        work?.cancel()
        _ = nextGeneration()
        selection?.forget()
        history.append("cancelled")
        phase = .idle
        log("edit: cancelled — the text is unchanged")
        changed()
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
        holdOwner = phase == .listening || phase == .reading ? trigger : nil
        if phase == .reading { editHeld = holdOwner != nil }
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
        stopPreview(keepWords: false)
        // P8.1: a new take, a new id; the frontmost app now (before our pill can show).
        takeID = DictationID.make()
        entryKnown = false
        restored = false
        takeApp = frontmostApp?()
        siteTask?.cancel()
        siteTask = nil
        resetReportFacts()
        resetEdit()
        resetAssistant()
        notRecorded = false
        if let stop = startGate?() {
            // Review W2: nothing is recorded, read or sent (no vocabulary prefetch either).
            notRecorded = true
            log("not recording: \(stop.outcome) — nothing recorded")
            finish(.failed(stop), text: "")
            return
        }
        Task { [vocabulary, client] in await vocabulary.prefetch(client) }
        if m == .edit { return startEdit() }
        beginRecording()
    }

    /// The microphone starts and the take listens (a dictate / translate take at once; an edit take once its
    /// selection is read).
    private func beginRecording() {
        let m = mode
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
        startPreview()
        // W1: after the recorder started and the pill shows; never on the main actor.
        if let app = takeApp, let hint = siteHint, SiteHint.isBrowser(app.id) {
            siteTask = Task.detached(priority: .userInitiated) { await hint(app) }
        }
    }

    // MARK: P8.1 item 3 — reading the selection

    private func resetEdit() {
        selection?.forget()
        editSelection = nil
        editInstruction = nil
        editResultText = nil
        editOp = nil
        editModel = nil
        editHeld = false
        editReleasedEarly = false
        pendingCopy = false
        editGaveUp = false
        editRejectedText = nil
        instructionShortened = false
    }

    /// The edit key: read the selection first (before the pill can take anything), then record the instruction.
    private func startEdit() {
        guard let source = selection else {
            log("edit: no selection reader (Accessibility wiring missing)")
            return finish(.failed(.editNeedsAccessibility), text: "")
        }
        transition(.reading)
        let gen = generation
        work = Task { await self.readSelection(source, gen) }
    }

    private func readSelection(_ source: any SelectionSource, _ gen: Int) async {
        let r = await source.read()
        guard gen == generation, phase == .reading else { return }
        switch r {
        case let .found(s):
            if accept(s) { beginEditRecording() }
            return
        case .secure: return editRefused(.secureField)
        case .secureInput: return editRefused(.secureInput)
        case .noAccess: return editRefused(.editNeedsAccessibility)
        case .empty, .keysHeld: break
        }
        guard takeConfig.editCopyFallback else {
            log("edit: Accessibility found no selection (the ⌘C fallback is off)")
            return editRefused(.noSelection)
        }
        if editHeld && !editReleasedEarly {
            // Hold: the shortcut's keys are down while the instruction is spoken; ⌘C would arrive as ⌃⌥⌘C now.
            pendingCopy = true
            log("edit: Accessibility found no selection — reading it with ⌘C at the release")
            return beginEditRecording()
        }
        let c = await source.readByCopy()
        guard gen == generation, phase == .reading else { return }
        if copyResult(c) { beginEditRecording() }
    }

    /// The ⌘C read's outcome: true = a usable selection is kept.
    private func copyResult(_ c: SelectionRead) -> Bool {
        switch c {
        case let .found(s): return accept(s)
        case .secure: editRefused(.secureField)
        case .secureInput: editRefused(.secureInput)
        case .noAccess: editRefused(.editNeedsAccessibility)
        case .keysHeld: editRefused(.keysHeld)
        case .empty: editRefused(.noSelection)
        }
        return false
    }

    /// Keep the selection when it can be edited; else end the take (nothing recorded, nothing sent).
    private func accept(_ s: EditSelection) -> Bool {
        if EditRules.isEmptySelection(s.text) { editRefused(.noSelection); return false }
        if EditRules.isTooLong(s.text) { editRefused(.selectionTooLong); return false }
        editSelection = s
        log("edit: selection read (\(s.text.count) characters, via \(s.via.rawValue)\(s.editable == false ? ", read-only" : ""))")
        return true
    }

    private func beginEditRecording() {
        if editReleasedEarly {
            // A Hold take let go before the selection was read: like a too-short hold, nothing happens.
            log("edit: released before the selection was read — nothing recorded")
            selection?.forget()
            history.append("cancelled")
            phase = .idle
            changed()
            return
        }
        beginRecording()
    }

    /// A refused edit take: nothing was recorded or sent; the pill says why.
    private func editRefused(_ e: DictateError) {
        log("edit: \(e.outcome) — nothing recorded")
        selection?.forget()
        finish(.failed(e), text: "")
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
        editQuietSince = clock.now()
        stopPreview(keepWords: true)                  // before the recorder drains; the DELETE goes before the upload
        let audio = recorder.stop()
        transition(pendingCopy ? .reading : .transcribing)
        log(String(format: "recording stopped after %.1fs (%@, mode %@)", frozen, reason.rawValue, mode.rawValue))
        let gen = generation
        work = Task { await self.process(audio, gen) }
    }

    private var client: AppClient {
        AppClient(config: takeConfig, transport: transport, configPath: configPath, secrets: secrets)
    }

    private func process(_ audio: RecordedAudio, _ gen: Int) async {
        if audio.wav.count <= 44 { return fail(.noAudio, audio: nil, gen) }
        if audio.wav.count < WAV.minBytes { return fail(.tooShort, audio: nil, gen) }
        if mode == .edit && pendingCopy {
            // P8.1 item 3, Hold: the keys are up now — read the selection with ⌘C before anything is uploaded.
            pendingCopy = false
            let c = await selection?.readByCopy() ?? .noAccess
            guard gen == generation else { return }
            guard copyResult(c) else { return }
            transition(.transcribing)
        }
        await send(audio, gen)
    }

    private func send(_ audio: RecordedAudio, _ gen: Int) async {
        var client = self.client
        // P8.1 item 3: the instruction may be Arabic while the text is English — always auto-detected.
        if mode == .edit || mode == .assistant { client.language = "auto" }   // P8.1 item 4: language auto as well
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
            if mode == .assistant {
                lastTranscript = text
                let cmd = AssistantRules.command(text)
                assistantCommand = cmd
                log("assistant: command heard (\(text.count) characters\(cmd.count < text.count ? ", shortened to \(cmd.count)" : ""))")
                return await runAssistant(gen)
            }
            if mode == .edit {
                lastTranscript = text
                let cut = EditRules.shortenInstruction(text)
                instructionShortened = cut != text
                editInstruction = cut
                log("edit: instruction heard (\(text.count) characters\(instructionShortened ? ", shortened to \(cut.count)" : ""))")
                return await runEdit(gen)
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

    // MARK: P8.1 item 3 — the edit and the paste rules

    private func runEdit(_ gen: Int) async {
        guard let sel = editSelection, let instruction = editInstruction else { return fail(.noSelection, audio: nil, gen) }
        if phase != .editing { transition(.editing) }
        let a = await client.edit(sel.text, instruction: instruction, timeoutSec: takeConfig.editTimeoutSec,
                                  deadline: editDeadline, dictationID: takeID, app: takeApp)
        guard gen == generation else { return }
        switch a.result {
        case let .edited(text, op, model):
            editOp = op
            editModel = model
            editResultText = text
            lastEditOriginal = sel.text
            log("POST \(AppClient.editPath) -> edited (op \(op ?? "?"), \(sel.text.count) → \(text.count) characters)")
            await applyEdit(text, sel, instruction, gen)
        case let .unchanged(reason, op, rejected):
            editOp = op
            editRejectedText = rejected
            log("POST \(AppClient.editPath) -> not changed (\(reason), op \(op ?? "?")) — the text is unchanged")
            selection?.forget()
            finish(.editUnchanged(reason: reason, op: op), text: "", transcript: instruction)
        case .notAnEdit:
            log("POST \(AppClient.editPath) -> not_an_edit — the text is unchanged")
            fail(.notAnEdit, audio: nil, gen)
        case .tooSlow:
            editGaveUp = !a.answered
            log("POST \(AppClient.editPath) -> too slow (\(a.answered ? "the app's 504" : "no answer")) — the text is unchanged")
            fail(.editTimeout(seconds: takeConfig.editTimeoutSec), audio: nil, gen)
        case let .failed(code, detail):
            log("POST \(AppClient.editPath) failed (\(code.isEmpty ? "no code" : code)) — the text is unchanged")
            fail(.editFailed(code: code, detail: detail), audio: nil, gen)
        }
    }

    /// Plan §2.5: paste over the selection only when it is safe; otherwise copy (the document stays as it is).
    private func applyEdit(_ text: String, _ sel: EditSelection, _ instruction: String, _ gen: Int) async {
        var why: EditCopyReason? = nil
        if EditRules.isCopyOnly(takeApp?.id) {
            why = .terminal
        } else if sel.editable == false {
            why = .readOnly
        } else if !sameAppInFront() {
            why = .moved
        } else if let selection {
            let still = await selection.stillSelected(sel, quietFor: max(0, clock.now() - editQuietSince))
            // Review C1: a cancel (or a newer take) while the selection was re-read must never paste, whatever the
            // answer; and the app in front is checked again after the wait.
            guard gen == generation, phase == .editing else { return }
            if !still || !sameAppInFront() { why = .moved }
        }
        deliveredKind = .edited
        transition(.typing)
        if let why {
            do { try paster.copy(text) } catch {
                return fail(error, audio: nil, gen)
            }
            log("edit: copied, not pasted (\(why.rawValue)) — \(text.count) characters")
            selection?.forget()
            return finish(.editCopied(why), text: text, transcript: instruction)
        }
        do {
            let how = try await paster.deliver(text, restoreClipboard: takeConfig.restoreClipboard)
            guard gen == generation else { return }
            log("edit: \(how == .pasted ? "pasted over the selection" : "copied (no Accessibility)") — \(text.count) characters")
            selection?.forget()
            finish(how == .pasted ? .edited : .editCopied(.noAccess), text: text, transcript: instruction)
        } catch {
            guard gen == generation else { return }
            fail(error, audio: nil, gen)
        }
    }

    /// The app at the press is still in front. Review W5: an unknown app at the press (nil) is never pasted into.
    private func sameAppInFront() -> Bool {
        guard let at = takeApp?.pid else { return false }
        guard let frontmostApp else { return true }          // no lookup wired (tests that don't care)
        return frontmostApp()?.pid == at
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
        // P8.1 item 5: the take is over — its preview words go (a Retry's `Transcribing…` must never show them).
        stopPreview(keepWords: false)
        last = TakeResult(mode: mode, target: target, phase: end, text: text, transcript: transcript,
                          duration: frozen, stopReason: stopReason, cleaned: cleaned, cleanupModel: model)
        if mode == .edit {
            last?.editOriginal = editSelection?.text
            last?.editOp = editOp
            if model == nil { last?.cleanupModel = editModel }
        }
        transition(end)
        sendReport(end)
    }

    // MARK: P8.1 item 4 — the assistant

    private func resetAssistant() {
        assistantCommand = nil
        assistantReply = nil
        assistantFailure = nil
        assistantActed = []
        stopSpeaking(report: false)
    }

    /// The shown reply's kind (nil = no assistant card or pill).
    public var assistantShown: AssistantShown? { if case let .answered(k) = phase { return k }; return nil }

    /// The client deadline for one task: timeout_sec + 5 s from the first call.
    private var assistantBudget: Double { assistantDeadline ?? (AssistantRules.timeoutSec + AssistantRules.clientSlack) }

    /// `POST /v1/assistant` with the command, then follow the task (poll while `running`).
    private func runAssistant(_ gen: Int) async {
        guard let cmd = assistantCommand else { return fail(.noSpeech, audio: nil, gen) }
        assistantReply = nil
        assistantFailure = nil
        if phase != .asking { transition(.asking) }
        let started = clock.now()
        let r = await client.assistant(cmd, dictationID: takeID, app: takeApp)
        guard gen == generation else { return }
        await follow(r, started: started, gen)
    }

    /// Show a reply (or poll a running one until it ends, the client deadline passes or the take moves on).
    private func follow(_ first: AssistantResult, started: Double, _ gen: Int) async {
        var result = first
        while true {
            switch result {
            case let .failed(code, detail, answered):
                if code == "assistant_off" { onAssistantOff?() }
                log("assistant: \(answered ? "refused" : "no answer") (\(code))")
                assistantFailure = AssistantFailure(code: code, detail: detail)
                if !answered, code == "timeout" { reportAssistant(.clientTimeout) }
                return finishAssistant(.failed)
            case let .reply(r):
                assistantReply = r
                if r.status == .refused, AssistantRules.isNoteAdd(assistantCommand ?? ""), await client.notesSupported() == false {
                    // P9 #79-15: an older server doesn't know note_add — say so (Try Again · Copy), not "I can't do that".
                    guard gen == generation else { return }
                    log("assistant: refused (the server has no Notes)")
                    assistantFailure = AssistantFailure(code: "no_notes", detail: "")
                    return finishAssistant(.failed)
                }
                guard r.status == .running else { return showReply(r) }
                changed()                                     // the pill shows the progress step
                if clock.now() - started > assistantBudget {
                    log("assistant: no answer within \(Int(assistantBudget)) s — gave up (task cancelled)")
                    cancelTask(r.id)
                    assistantFailure = AssistantFailure(code: "client_timeout", detail: "the answer took too long")
                    reportAssistant(.clientTimeout)
                    return finishAssistant(.failed)
                }
                try? await Task.sleep(nanoseconds: UInt64(max(0.01, assistantPollInterval) * 1_000_000_000))
                guard gen == generation, phase == .asking else { return }
                let next = await client.assistantTask(r.id, dictationID: takeID)
                guard gen == generation, phase == .asking else { return }
                // A dropped poll (the network blinked) is asked again until the deadline; an answer that isn't a reply ends it.
                if case let .failed(code, _, answered) = next, !answered, code != "bad_url" { continue }
                result = next
            }
        }
    }

    private func showReply(_ r: AssistantReply) {
        log("assistant: \(r.status.rawValue) (intent \(r.intent ?? "-"), source \(r.source ?? "-")\(r.answer.map { ", answer \($0.text.count) characters" } ?? "")\(r.cloud ? ", cloud" : ""))")
        let kind: AssistantShown
        switch r.status {
        case .done: kind = .done
        case .confirm: kind = .confirm
        case .choose: kind = r.choices.isEmpty ? .refused : .choose
        case .refused: kind = .refused
        case .failed, .running: kind = .failed
        case .cancelled: kind = .cancelled
        }
        if kind == .done, r.answer != nil {
            lastAnswer = r
            lastAnswerTake = (takeID, entryKnown)
        }
        finishAssistant(kind)
        if kind == .done, r.speak, r.speech.available { speakAnswer() }
    }

    private func finishAssistant(_ kind: AssistantShown) {
        assistantShownAt = clock.now()
        finish(.answered(kind), text: assistantReply?.copyText ?? "", transcript: assistantCommand ?? "")
    }

    private func cancelTask(_ id: String) {
        let client = self.client, take = takeID
        Task { _ = await client.assistantCancel(id, dictationID: take) }
    }

    /// × / esc while the assistant works: the task is cancelled (a document run that already started keeps running).
    @discardableResult
    public func cancelAssistant() -> Bool {
        guard phase == .asking else { return false }
        work?.cancel()
        _ = nextGeneration()
        if let id = assistantReply?.id { cancelTask(id) }
        history.append("cancelled")
        phase = .idle
        log("assistant: cancelled")
        changed()
        return true
    }

    /// The pill's Retry on a failed answer: the same command again (same take id; current APP_URL / PASSWORD).
    public var canRetryAssistant: Bool {
        guard mode == .assistant, assistantCommand != nil, case .answered(.failed) = phase else { return false }
        if let f = assistantFailure {
            return !["assistant_off", "no_text_model", "unauthorized", "no_assistant_endpoint", "text_too_long", "bad_url"].contains(f.code)
        }
        return ["model_failed", "timeout", "bad_summary"].contains(assistantReply?.errorCode ?? "")
    }

    @discardableResult
    public func retryAssistant() -> Bool {
        guard canRetryAssistant else { return false }
        history = []
        assistantActed = []
        _ = refreshConnection()
        transition(.asking)
        let gen = nextGeneration()
        work = Task { await self.runAssistant(gen) }
        return true
    }

    /// Copy (↩ on the answer card): the answer on the clipboard, never pasted. True = copied.
    @discardableResult
    public func copyAnswer() -> Bool {
        // P9: an older server's note_add card copies the words that were not added.
        let words = assistantFailure?.code == "no_notes" ? assistantCommand.map(AssistantRules.noteContent) : nil
        guard let text = words ?? assistantReply?.copyText, !text.isEmpty else { return false }
        do { try paster.copy(text) } catch {
            log("assistant: the clipboard refused the answer")
            return false
        }
        log("assistant: answer copied (\(text.count) characters)")
        reportAssistant(.copied)
        return true
    }

    /// Open (the card's Open button or a source link): only a server-built `/#/…` path under APP_URL.
    @discardableResult
    public func openAnswer(path: String? = nil) -> Bool {
        guard let p = path ?? assistantReply?.openAction?.path,
              let url = AssistantRules.openURL(appURL: takeConfig.appURL, path: p) else {
            log("assistant: open refused (not a console path)")
            return false
        }
        openURL?(url)
        log("assistant: opened a console page")
        reportAssistant(.opened)
        return true
    }

    /// Read aloud is offered: a voice exists for the answer's language and this Mac can play it.
    public var canSpeakAnswer: Bool {
        guard let r = assistantReply, r.status == .done, r.speech.available, r.speech.model != nil,
              !(r.answer?.text ?? "").isEmpty else { return false }
        return answerPlayer != nil
    }

    /// Read aloud: `/v1/audio/speech` with the reply's model / voice, played here. Esc / Stop ends it.
    @discardableResult
    public func speakAnswer() -> Bool {
        guard canSpeakAnswer, speaking == nil, let r = assistantReply, let model = r.speech.model,
              let text = r.answer?.text else { return false }
        speechToken += 1
        let token = speechToken
        speaking = AnswerSpeech(model: model, voice: r.speech.voice)
        changed()
        let client = self.client
        Task { [weak self] in
            let wav = await client.speech(text, model: model, voice: r.speech.voice)
            guard let self, token == self.speechToken, self.speaking != nil else { return }
            switch wav {
            case let .failure(e):
                self.log("assistant: read aloud failed (\(e.outcome))")
                self.speaking = nil
                self.changed()
            case let .success(data):
                guard let player = self.answerPlayer else { return }
                do {
                    let length = try player.play(data) { [weak self] in
                        guard let self, token == self.speechToken else { return }
                        self.speaking = nil
                        self.changed()
                    }
                    self.speaking?.duration = length
                    self.reportAssistant(.spoken)
                    self.log("assistant: reading the answer aloud (\(String(format: "%.1f", length)) s)")
                } catch {
                    self.log("assistant: read aloud failed (\((error as? DictateError)?.outcome ?? "player"))")
                    self.speaking = nil
                }
                self.changed()
            }
        }
        return true
    }

    /// Stop reading aloud (Stop, esc, the card closing).
    @discardableResult
    public func stopSpeaking() -> Bool { stopSpeaking(report: true) }

    @discardableResult
    private func stopSpeaking(report: Bool) -> Bool {
        guard speaking != nil else { return false }
        speechToken += 1
        answerPlayer?.stop()
        speaking = nil
        if report { changed() }
        return true
    }

    /// Go / Cancel on a confirm card. Go runs the task (`asking` again); Cancel ends it (`declined`).
    @discardableResult
    public func answerConfirm(_ accept: Bool) -> Bool {
        guard assistantShown == .confirm, let token = assistantReply?.confirm?.token else { return false }
        return sendToken(token, accept: accept)
    }

    /// A picked choice (1–3) on a `Which one?` card.
    @discardableResult
    public func choose(_ index: Int) -> Bool {
        guard assistantShown == .choose, let r = assistantReply, r.choices.indices.contains(index) else { return false }
        return sendToken(r.choices[index].token, accept: true)
    }

    private func sendToken(_ token: String, accept: Bool) -> Bool {
        reportAssistant(accept ? .confirmed : .declined)
        let client = self.client, take = takeID
        guard accept else {
            Task { _ = await client.assistantConfirm(token: token, accept: false, dictationID: take) }
            log("assistant: declined")
            assistantActed.insert(.dismissed)                 // nothing more to report for this card
            settle()
            return true
        }
        history = []
        transition(.asking)
        let gen = nextGeneration()
        let started = clock.now()
        work = Task {
            let r = await client.assistantConfirm(token: token, accept: true, dictationID: take)
            guard gen == self.generation else { return }
            await self.follow(r, started: started, gen)
        }
        return true
    }

    /// The card closed (esc, a click away, its 30 s, a new key press): a waiting confirm / choose is declined, an
    /// answer nobody used is reported `dismissed`, Read aloud stops. The take is at rest afterwards.
    public func dismissAssistant() {
        guard case .answered = phase else { return }
        settle()
    }

    private func leaveAssistant() {
        stopSpeaking(report: false)
        switch assistantShown {
        case .confirm?, .choose?:
            if !assistantActed.contains(.declined), !assistantActed.contains(.confirmed),
               let token = assistantReply?.confirm?.token ?? assistantReply?.choices.first?.token {
                reportAssistant(.declined)
                let client = self.client, take = takeID
                Task { _ = await client.assistantConfirm(token: token, accept: false, dictationID: take) }
            }
        case .done?:
            if assistantActed.isEmpty { reportAssistant(.dismissed) }
        default: break
        }
    }

    /// The menu's Last Answer…: the last answer this session, shown again (memory only). Not while a take is live.
    @discardableResult
    public func showLastAnswer() -> Bool {
        guard let r = lastAnswer, !phase.isLive else { return false }
        if case .answered = phase { leaveAssistant() }
        _ = nextGeneration()
        mode = .assistant
        history = []
        assistantReply = r
        assistantFailure = nil
        assistantActed = []
        takeID = lastAnswerTake.id
        entryKnown = lastAnswerTake.known
        assistantShownAt = clock.now()
        transition(.answered(.done))
        return true
    }

    /// One report per outcome kind for the shown answer (fire and forget, only when the app keeps an entry).
    private func reportAssistant(_ outcome: AssistantOutcome) {
        guard !assistantActed.contains(outcome) else { return }
        assistantActed.insert(outcome)
        guard let id = serverID else { return }
        var r = DictationReport(paste: nil, via: nil,
                                delivered: assistantReply?.status == .done && assistantReply?.answer != nil ? .answered : nil)
        r.assistant = outcome
        let client = self.client
        reports.removeAll { $0.isCancelled }
        reports.append(Task { [weak self] in
            let ok = await client.report(id: id, r)
            self?.log("report: assistant \(outcome.rawValue) — \(ok ? "stored" : "not stored")")
        })
    }

    // MARK: P8.1 item 5 — the streaming preview

    /// Start the take's preview (PREVIEW on, the recorder shares its samples, an id). Never awaited: the open, the
    /// pushes and the close run off the main actor, and nothing the take does waits for them.
    private func startPreview() {
        // P8.1 item 4: no preview for an assistant command (the preview's modes are dictate / translate / edit).
        guard takeConfig.preview, mode != .assistant, let source = recorder.previewSource(), let id = takeID else { return }
        previewToken += 1
        let token = previewToken
        preview = PreviewSnapshot(state: .waiting)
        var client = self.client
        // P8.1 item 3: the instruction is always auto-detected (as its upload).
        if mode == .edit { client.language = "auto" }
        let tag = DictationTag(id: id, clientVersion: clientVersion, mode: mode,
                               target: mode == .translate ? target : nil, app: takeApp)
        let channel = previewChannel?(client, tag) ?? AppPreviewChannel(client: client, tag: tag)
        let m = mode, model = client.model, language = client.language
        let vocabulary = self.vocabulary
        let sink = self.sink, secret = takeConfig.password
        let log: @Sendable (String) -> Void = { sink(DictateLog.scrub($0, secret: secret)) }
        let timing = previewTiming, clock = self.clock
        // The cached vocabulary prompt (the one the upload will send, when already fetched); never waits for a fetch.
        Task { [weak self] in
            let prompt = await vocabulary.prompt ?? ""
            guard let self, self.previewToken == token, self.phase == .listening else { return }
            let s = PreviewStreamer(channel: channel, source: source,
                                    request: PreviewOpenRequest(model: model, language: language, prompt: prompt, mode: m),
                                    timing: timing, clock: clock, log: log) { [weak self] snap in
                MainActor.assumeIsolated { self?.applyPreview(snap, token: token) }
            }
            self.previewStreamer = s
            self.lastStreamer = s
            s.start()
        }
    }

    private func applyPreview(_ snap: PreviewSnapshot, token: Int) {
        guard token == previewToken else { return }            // stopped, or a newer take
        switch snap.state {
        case .off: onPreviewMaster?(nil)
        case .waiting where preview.state == .waiting && snap.seq == 0: onPreviewMaster?(true)
        default: break
        }
        if snap != preview { preview = snap }
    }

    /// Stop the preview: at release (the words stay for the pill, dimmed), at cancel or a new take (dropped). Any late
    /// answer is ignored; the close goes out by itself.
    private func stopPreview(keepWords: Bool) {
        previewToken += 1
        previewStreamer?.stop()
        previewStreamer = nil
        if !keepWords { preview = PreviewSnapshot() }
    }

    // MARK: P8.1 report + failed take on disk

    private func resetReportFacts() {
        cleanupGaveUp = nil
        chosenAsSpoken = false
        deliveredKind = .spoken
        editGaveUp = false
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
        o.editClientTimeout = editGaveUp
        if mode == .edit { o.editVia = editSelection?.via }
        guard let r = DictationReport.make(o) else { return }
        let client = self.client
        reports.removeAll { $0.isCancelled }
        reports.append(Task { [weak self] in
            let ok = await client.report(id: id, r)
            self?.log("report: \(r.paste?.rawValue ?? "no paste")\(r.reason.map { " (\($0.rawValue))" } ?? "")\(r.edit.map { ", edit \($0.rawValue)" } ?? "")\(r.editVia.map { ", via \($0.rawValue)" } ?? "")\(r.delivered.map { ", delivered \($0.rawValue)" } ?? "") — \(ok ? "stored" : "not stored")")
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
        // P8.1 item 3: an edit take's selection is memory only, so its audio is not kept on disk either.
        guard mode != .edit, let store = failedStore, let id = takeID else { return }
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
        if case .failed = next {} else { notRecorded = false }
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
