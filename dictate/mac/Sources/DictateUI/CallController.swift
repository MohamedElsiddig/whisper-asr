// Whisper Dictate (macOS) — P5 S4: the glue between the call state machine (DictateCore/Meeting.swift) and the world:
// a 1 s tick, the 2 s mic-user poll, the capture, the consent notice, the calendar, the upload and the calls kept on
// disk. It mirrors the machine into `DictateModel` and calls `changed` after every step (the app redraws the prompt
// panel, the pill and the menu from the model). Every source is injected, so tests run it with fakes: no tap, no mic,
// no EventKit prompt, no network but the in-process fake app.
import DictateCore
import DictateDevices
import Foundation

@MainActor public final class CallController {
    private let model: DictateModel
    private let mics: any MicUseSource
    private let capture: any CallCapture
    private let calendar: any CalendarSource
    private let client: () -> AppClient?
    private let root: String
    private let now: () -> Double
    private let log: @Sendable (String) -> Void
    /// The app redraws (prompt panel, pill, menu) and re-reads the permissions (`systemAudio` follows the machine).
    public var changed: () -> Void = {}
    /// Tells the permissions monitor what the last call showed about System Audio Recording (`silent` / `ok`).
    public var onSystemAudio: (SystemAudioAccess) -> Void = { _ in }
    public private(set) var machine = CallMachine()
    private var systemAudio = SystemAudioAccess.unknown
    private var ticks = 0
    private var consentKnown = false           // acknowledged (this session): no second read of `GET /api/consent`
    private var uploading: Set<String> = []
    private var timer: Timer? = nil

    public init(model: DictateModel, mics: any MicUseSource, capture: any CallCapture, calendar: any CalendarSource,
                client: @escaping () -> AppClient?, root: String = CallStore.root, now: @escaping () -> Double = { Date().timeIntervalSince1970 },
                log: @escaping @Sendable (String) -> Void = { _ in }) {
        self.model = model; self.mics = mics; self.capture = capture; self.calendar = calendar
        self.client = client; self.root = root; self.now = now; self.log = log
        // Any thread (the capture's writer queue): hop to the main actor. shortcut: ~10 redraws a second while recording,
        // the pill/menu compare before they draw; throttle if it shows up in a profile.
        capture.onLevels = { [weak self] you, others in Task { @MainActor in self?.levels(you, others) } }
        capture.onFailure = { [weak self] in self?.captureFailed() }
    }

    /// The recovery list and the calendars, then the 1 s tick. Never asks macOS for anything.
    public func start() {
        refreshPending()
        refreshCalendars()
        let t = Timer(timeInterval: 1, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.tick() } }
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    /// Quit: the part being written is closed; the folder stays and is offered again at the next launch.
    public func stop() { timer?.invalidate(); timer = nil; capture.stop() }

    // MARK: events in

    /// One second: the config (detect, apps), the mic users every 2 s while detecting or on a call, the machine's tick.
    public func tick() {
        machine.detect = model.config.meetingDetect
        machine.enabled = Set(model.config.meetingApps)
        ticks += 1
        let onCall: Bool
        switch machine.state { case .recording, .callEnded: onCall = true; default: onCall = false }
        if ticks % 2 == 0, machine.detect || onCall { send(.micUsers(mics.users())) } else { send(.tick) }
    }

    /// A take starts or ends: no prompt while dictating (the machine closes one that is open).
    public func dictating(_ on: Bool) { send(.dictating(on)) }

    /// The writer could not write to disk: stop the call and upload what is already there (the machine does both).
    private func captureFailed() {
        switch machine.state { case .recording, .callEnded: break; default: return }
        log("call: the recording stopped writing (disk error); ending the call and uploading what exists")
        send(.stop)
    }

    private func levels(_ you: Float, _ others: Float) {
        guard case .recording = machine.state else { return }
        func bar(_ db: Float) -> Float { max(0, min(1, (db + 60) / 60)) }        // -60...0 dBFS -> 0...1
        model.youLevel = bar(you); model.othersLevel = bar(others)
        if others > -120 { setSystemAudio(.ok) }   // -120 dBFS = digital silence, as the machine reads it
        send(.levels(you: you, others: others))
    }

    private func send(_ e: CallEvent) {
        // A `wak_` key can't upload (`/api/*` refuses it): nothing starts recording (the prompt's Record is greyed too).
        if model.callsBlockedByKey { switch e { case .manualRecord, .answer(.record): return; default: break } }
        let before = machine.state
        let fx = machine.step(e, now: now())
        for f in fx { apply(f) }
        if machine.state != before || machine.state != .idle || model.call != .idle { mirror() }
    }

    private func mirror() {
        if model.call != machine.state { model.call = machine.state }
        if model.callEvent != machine.event { model.callEvent = machine.event }
        if case .idle = machine.state { model.youLevel = 0; model.othersLevel = 0 }
        if case let .recording(r) = machine.state, r.warning == .othersSilent { setSystemAudio(.silent) }
        changed()
    }

    private func setSystemAudio(_ s: SystemAudioAccess) {
        guard s != systemAudio else { return }
        systemAudio = s
        onSystemAudio(s)
    }

    // MARK: effects out

    private func apply(_ f: CallEffect) {
        switch f {
        case .showPrompt: Task { await prepare() }
        case .hidePrompt: break                               // the panel follows `model.call`
        case let .startRecording(r): start(r)
        case .stopRecording: capture.stop(); refreshPending()
        case let .upload(id): upload(id, viaMachine: true)
        case let .disableApp(id): model.settings.setMeetingApps([id], on: false)
        }
    }

    /// The consent notice's state and the calendar event for the prompt that just opened.
    private func prepare() async {
        if !consentKnown {
            // Unknown (no answer, an older app) = show the notice: nothing records before an answer we can stand by.
            let known = await client()?.consent() == true
            consentKnown = known
            model.callConsentNeeded = !known
            send(known ? .consentAcknowledged : .consentNeeded)
        }
        await attachEvent()
    }

    private func attachEvent() async {
        let ev = await currentEvent()
        guard isOpen else { return }                          // the prompt went away while we asked
        send(.event(ev))
        if case .recording = machine.state { storeEvent() }
    }

    private var isOpen: Bool {
        switch machine.state { case .prompt, .notice, .recording: return true; default: return false }
    }

    /// EventKit first (the Mac's own calendars), then the console's (`GET /api/calendar/now`).
    private func currentEvent() async -> MeetingEvent? {
        let id = model.config.appleCalendar
        if !id.isEmpty, calendar.access() == .granted, let e = calendar.current(id: id, now: Date(), margin: 300) { return e }
        return await client()?.calendarNow()
    }

    /// Chrome-style fallback (plan §3.3): the meeting app's process object may not exist yet, so a `.app` tap that
    /// fails is retried as all system audio (the call is still recorded; the log says so).
    static func tap(setting: String, app: MeetingApp?) -> CallTap {
        guard setting != "all", let app else { return .all }
        return .app(prefixes: app.prefixes)
    }

    private func start(_ r: RecInfo) {
        model.callMarks = []
        let dir = CallStore.dir(r.callID, root: root), mic = model.config.micDevice
        var tap = Self.tap(setting: model.config.meetingTap, app: r.app)
        do throws(DictateError) {
            do throws(DictateError) { try capture.start(dir: dir, micUID: mic, tap: tap) } catch {
                guard case .app = tap else { throw error }
                log("call: \(error.message) — recording all system audio instead")
                tap = .all
                try capture.start(dir: dir, micUID: mic, tap: tap)
            }
        } catch {
            // Nothing is recording: end the call as a failed upload so the pill says why (× dismisses it).
            // The empty folder goes; Retry on it just dismisses (see `retry`).
            // shortcut: the pill still reads "Upload failed · Kept on this Mac" for a start failure, give it its own text when the designer does.
            log("call: cannot start: \(error.message)")
            CallStore.delete(r.callID, root: root)
            _ = machine.step(.stop, now: now())
            send(.uploadFailed(reason: error.message))
            return
        }
        storeEvent(app: r.app?.id)
        // A manual call with consent already known never opened the prompt, so nothing looked the event up.
        if machine.event == nil { Task { await attachEvent() } }
    }

    /// The matched event and the detected app go into `call.json` (the capture made it; a fake capture did not).
    private func storeEvent(app: String? = nil) {
        guard case let .recording(r) = machine.state else { return }
        let ev = machine.event, id = app ?? r.app?.id
        do throws(DictateError) { try CallStore.update(CallStore.dir(r.callID, root: root)) { $0.event = ev; $0.app = id } }
        catch { log("call: \(error.message)") }
    }

    private func upload(_ id: String, viaMachine: Bool) {
        guard uploading.insert(id).inserted else { return }
        guard let client = client() else { uploaded(id, nil, "no server set up", viaMachine); return }
        Task {
            do throws(DictateError) {
                let job = try await client.uploadCall(dir: CallStore.dir(id, root: root))
                self.uploaded(id, client.jobURL(job), nil, viaMachine)
            } catch {
                self.uploaded(id, nil, error.message, viaMachine)
            }
        }
    }

    private func uploaded(_ id: String, _ url: String?, _ failure: String?, _ viaMachine: Bool) {
        uploading.remove(id)
        if url != nil {
            CallStore.delete(id, root: root)                  // only after the app answered 201
            log("call: uploaded \(id)")
        } else {
            log("call: upload of \(id) failed: \(failure ?? "")")       // the folder stays for a retry
        }
        refreshPending()
        if let i = model.pendingCalls.firstIndex(where: { $0.id == id }) { model.pendingCalls[i].reason = failure }
        if viaMachine { send(url.map { .uploaded(jobURL: $0) } ?? .uploadFailed(reason: failure ?? "")) }
    }

    /// Calls on disk that are done being written: the one being recorded is not offered for Retry/Delete.
    func refreshPending() {
        var live: String? = nil
        switch machine.state { case let .recording(r), let .callEnded(r, _): live = r.callID; default: break }
        model.pendingCalls = CallStore.pending(root: root).filter { $0.id != live }
    }

    func refreshCalendars() {
        model.calendars = calendar.access() == .granted ? calendar.calendars() : []
    }

    // MARK: the actions (DictateActions)

    public func wire(_ a: inout DictateActions) {
        a.recordCall = { [weak self] in self?.send(.manualRecord) }
        a.promptAnswer = { [weak self] in self?.send(.answer($0)) }
        a.acknowledgeAndRecord = { [weak self] in
            guard let self else { return }
            Task { await self.acknowledge() }
        }
        a.stopCall = { [weak self] in self?.send(.stop) }
        a.keepCall = { [weak self] in self?.send(.keep) }
        a.addMark = { [weak self] in self?.capture.addMark() }
        a.retryCall = { [weak self] id in self?.retry(id) }
        a.deleteCall = { [weak self] id in self?.delete(id) }
        a.dismissCall = { [weak self] in self?.send(.dismiss) }
        a.requestCalendars = { [weak self] in
            self?.calendar.request { _ in self?.refreshCalendars(); self?.changed() }      // the only prompt, from the owner's click
        }
    }

    /// `I understand · Record`: the server stores it first. If that fails the notice stays and nothing records.
    /// shortcut: the failure is only logged (the notice has no error line); add one when the notice is redesigned.
    func acknowledge() async {
        guard await client()?.acknowledgeConsent() == true else { log("call: the notice could not be saved — not recording"); return }
        consentKnown = true
        model.callConsentNeeded = false
        send(.consentAcknowledged)
        send(.answer(.record))
    }

    func retry(_ id: String) {
        if case let .failed(failed, _) = machine.state, failed == id {
            // A call that never started has no folder: nothing to upload, so Retry dismisses.
            send(CallStore.parts(CallStore.dir(id, root: root)).isEmpty ? .dismiss : .retry)
        } else { upload(id, viaMachine: false) }
    }

    func delete(_ id: String) {
        CallStore.delete(id, root: root)
        if case let .failed(failed, _) = machine.state, failed == id { send(.dismiss) }
        refreshPending()
        changed()
    }
}
