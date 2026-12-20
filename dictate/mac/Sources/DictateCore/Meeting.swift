// Whisper Dictate (macOS) — P5 S4: the call prompt/recording state machine (docs/plans/P5-MEETINGS-PLAN.md §2.3, §3.1).
// Pure: no clock, no audio, no network. The app feeds it events (a 1 s tick, the 2 s mic-user poll, levels, the
// owner's answers, upload results) with `now` in epoch seconds, and performs the effects it returns.
// Vectors: dictate/testdata/meeting.json (the Linux app will run the same ones).
import Foundation

/// One row of the allowlist. `id` is the key written in MEETING_APPS; `prefixes` match a bundle id by prefix so
/// browser helper processes ("com.google.Chrome.helper…") map to their parent app.
public struct MeetingApp: Equatable, Sendable {
    public let id: String
    public let name: String
    public let prefixes: [String]
    /// The contract's `platform` (meet|teams|zoom|webex|facetime|other); nil for a browser (the app cannot tell).
    public let platform: String?
    public let isBrowser: Bool
}

public enum MeetingApps {
    public static let all: [MeetingApp] = [
        .init(id: "zoom", name: "Zoom", prefixes: ["us.zoom.xos"], platform: "zoom", isBrowser: false),
        .init(id: "teams", name: "Teams", prefixes: ["com.microsoft.teams", "com.microsoft.teams2"], platform: "teams", isBrowser: false),
        .init(id: "webex", name: "Webex", prefixes: ["com.cisco.webexmeetingsapp", "Cisco-Systems.Spark"], platform: "webex", isBrowser: false),
        .init(id: "facetime", name: "FaceTime", prefixes: ["com.apple.FaceTime"], platform: "facetime", isBrowser: false),
        .init(id: "slack", name: "Slack", prefixes: ["com.tinyspeck.slackmacgap"], platform: "other", isBrowser: false),
        .init(id: "discord", name: "Discord", prefixes: ["com.hnc.Discord"], platform: "other", isBrowser: false),
        .init(id: "whatsapp", name: "WhatsApp", prefixes: ["net.whatsapp.WhatsApp"], platform: "other", isBrowser: false),
        .init(id: "chrome", name: "Chrome", prefixes: ["com.google.Chrome"], platform: nil, isBrowser: true),
        .init(id: "edge", name: "Edge", prefixes: ["com.microsoft.edgemac"], platform: nil, isBrowser: true),
        .init(id: "safari", name: "Safari", prefixes: ["com.apple.Safari", "com.apple.WebKit"], platform: nil, isBrowser: true),
        .init(id: "firefox", name: "Firefox", prefixes: ["org.mozilla.firefox"], platform: nil, isBrowser: true),
        .init(id: "arc", name: "Arc", prefixes: ["company.thebrowser.Browser"], platform: nil, isBrowser: true),
        .init(id: "brave", name: "Brave", prefixes: ["com.brave.Browser"], platform: nil, isBrowser: true),
    ]
    public static var allIDs: [String] { all.map(\.id) }
    public static func match(bundleID: String) -> MeetingApp? {
        all.first { $0.prefixes.contains { hasPrefix(bundleID, $0) } }
    }
    /// A prefix matches the bundle id itself or a child ("com.apple.WebKit.GPU"), never a sibling ("com.apple.WebKitX").
    public static func hasPrefix(_ bundleID: String, _ prefix: String) -> Bool { bundleID == prefix || bundleID.hasPrefix(prefix + ".") }
    public static func app(id: String) -> MeetingApp? { all.first { $0.id == id } }
}

/// A process using the microphone (and/or the speakers) right now, from `MicUseSource`.
public struct MicUser: Equatable, Sendable {
    public var bundleID: String
    public var pid: Int32
    public var input: Bool
    public var output: Bool
    public init(bundleID: String, pid: Int32, input: Bool, output: Bool) {
        self.bundleID = bundleID; self.pid = pid; self.input = input; self.output = output
    }
}

/// The Apple Calendar event shape; encodes to the contract's `meeting.event` (docs/API-CONTRACT.md, P5 §7.2).
/// `startsAt` / `endsAt` are ISO 8601 strings with an offset.
public struct MeetingEvent: Equatable, Sendable, Codable {
    public struct Attendee: Equatable, Sendable, Codable {
        public var name: String
        public var email: String?
        public var response: String?
        public var isSelf: Bool?
        public init(name: String, email: String? = nil, response: String? = nil, isSelf: Bool? = nil) {
            self.name = name; self.email = email; self.response = response; self.isSelf = isSelf
        }
    }
    public var icalUid: String?
    public var startsAt: String?
    public var endsAt: String?
    public var title: String?
    public var organizer: String?
    public var attendees: [Attendee]
    public init(icalUid: String? = nil, startsAt: String? = nil, endsAt: String? = nil, title: String? = nil,
                organizer: String? = nil, attendees: [Attendee] = []) {
        self.icalUid = icalUid; self.startsAt = startsAt; self.endsAt = endsAt; self.title = title
        self.organizer = organizer; self.attendees = attendees
    }
}

/// The `meeting` form field of `POST /api/jobs` (JSON string): `{title?, platform?, detected_app?, event?}`.
public func meetingJSON(app: MeetingApp?, event: MeetingEvent?) -> String {
    struct Body: Encodable { var title: String?; var platform: String?; var detectedApp: String?; var event: MeetingEvent? }
    let enc = JSONEncoder()
    enc.keyEncodingStrategy = .convertToSnakeCase
    enc.outputFormatting = .sortedKeys
    let body = Body(title: event?.title, platform: app?.platform, detectedApp: app?.id, event: event)
    return String(decoding: (try? enc.encode(body)) ?? Data("{}".utf8), as: UTF8.self)
}

public enum CallAnswer: Equatable, Sendable { case record, notNow, notThisCall, never }
public enum CallWarning: Equatable, Sendable { case othersSilent, micQuiet }

/// What the prompt (and the consent notice) is about. `app == nil` = a manual "Record a call".
public struct PromptInfo: Equatable, Sendable {
    public var app: MeetingApp?
    public var title: String?
    public init(app: MeetingApp?, title: String?) { self.app = app; self.title = title }
}

public struct RecInfo: Equatable, Sendable {
    public var callID: String
    public var app: MeetingApp?
    public var title: String?
    public var startedAt: Double
    public var warning: CallWarning?
    public init(callID: String, app: MeetingApp?, title: String?, startedAt: Double, warning: CallWarning?) {
        self.callID = callID; self.app = app; self.title = title; self.startedAt = startedAt; self.warning = warning
    }
}

public enum CallEvent: Sendable {
    case tick
    case micUsers([MicUser])
    case dictating(Bool)
    case answer(CallAnswer)
    /// P9's consent notice: not acknowledged yet / acknowledged (the app reads `GET /api/consent`, or the owner just agreed).
    case consentNeeded, consentAcknowledged
    case manualRecord
    /// dBFS of the You (mic) and Others (tap) channels; -infinity / <= -120 = digital silence.
    case levels(you: Float, others: Float)
    case stop, keep, retry, dismiss
    case uploaded(jobURL: String)
    case uploadFailed(reason: String)
    /// Calendar enrichment (the app asks after `showPrompt`); nil = none found.
    case event(MeetingEvent?)
}

public enum CallEffect: Equatable, Sendable {
    case showPrompt(PromptInfo)
    case hidePrompt
    /// Tap `info.app`'s processes (nil = all system audio) + the mic, into `calls/<callID>/`.
    case startRecording(RecInfo)
    case stopRecording
    case upload(callID: String)
    /// "Never for <app>": the app writes MEETING_APPS without it (the machine already dropped it).
    case disableApp(String)
}

public struct CallMachine: Sendable {
    public enum State: Equatable, Sendable {
        case idle
        case prompt(PromptInfo)
        /// Record was chosen but the consent notice is not acknowledged: the prompt panel grows into the notice.
        case notice(PromptInfo)
        case recording(RecInfo)
        /// "Call ended — stop?": the app released the mic; auto-stops 2 min after `since`.
        case callEnded(RecInfo, since: Double)
        case uploading(callID: String)
        case done(jobURL: String)
        case failed(callID: String, reason: String)
    }

    static let debounce = 8.0, promptTimeout = 30.0, sessionGap = 60.0, endedAsk = 30.0, autoStop = 120.0
    static let silentAfter = 20.0, quietAfter = 10.0, doneShown = 8.0
    static let silentDB: Float = -120, quietDB: Float = -50

    public private(set) var state = State.idle
    public private(set) var event: MeetingEvent?
    /// MEETING_DETECT and MEETING_APPS; the app sets them from the config.
    public var detect = true
    public var enabled = Set(MeetingApps.allIDs)

    private struct Session { var since: Double?; var lastSeen = -Double.infinity; var prompted = false }
    private var sessions: [String: Session] = [:]
    private var current: [String: MicUser] = [:]          // table apps using the mic now, by app id
    private var consentOK = false                         // safe default: nothing records before "I understand"
    private var dictating = false
    private var stateAt = 0.0
    private var lastAppMic = 0.0, endSuppressed = false, sawOthers = false, quietSince: Double?

    public init() {}

    public mutating func step(_ e: CallEvent, now: Double) -> [CallEffect] {
        var fx: [CallEffect] = []
        switch e {
        case .tick: break
        case let .micUsers(users): absorb(users, now)
        case let .dictating(d):
            dictating = d
            if d, case let .prompt(p) = state { if let id = p.app?.id { sessions[id]?.prompted = false }; close(&fx) }
        case .consentNeeded: consentOK = false
        case .consentAcknowledged:
            consentOK = true
            if case let .notice(p) = state { begin(p, now, &fx) }
        case let .answer(a): answer(a, now, &fx)
        case .manualRecord: manual(now, &fx)
        case let .levels(you, others):
            if others > Self.silentDB { sawOthers = true }
            quietSince = you < Self.quietDB && others > Self.quietDB ? (quietSince ?? now) : nil
        case .stop:
            switch state { case let .recording(r), let .callEnded(r, _): finish(r, &fx); default: break }
        case .keep:
            if case let .callEnded(r, _) = state { state = .recording(r); lastAppMic = now; endSuppressed = true }
        case .retry:
            if case let .failed(id, _) = state { state = .uploading(callID: id); fx.append(.upload(callID: id)) }
        case .dismiss:
            switch state { case .done, .failed: state = .idle; event = nil; default: break }
        case let .uploaded(url):
            if case .uploading = state { state = .done(jobURL: url); stateAt = now }
        case let .uploadFailed(reason):
            if case let .uploading(id) = state { state = .failed(callID: id, reason: reason) }
        case let .event(ev): enrich(ev)
        }
        switch e { case .tick, .micUsers, .levels: evaluate(now, &fx); default: break }
        return fx
    }

    private mutating func absorb(_ users: [MicUser], _ now: Double) {
        current = [:]
        for u in users where u.input { if let a = MeetingApps.match(bundleID: u.bundleID) { current[a.id] = u } }
        for id in sessions.keys where current[id] == nil { sessions[id]?.since = nil }
        for id in current.keys {
            var s = sessions[id] ?? Session()
            if s.since == nil {
                if now - s.lastSeen >= Self.sessionGap { s.prompted = false }   // a new mic session
                s.since = now
            }
            s.lastSeen = now
            sessions[id] = s
        }
    }

    private mutating func evaluate(_ now: Double, _ fx: inout [CallEffect]) {
        switch state {
        case .idle, .done, .failed:
            if case .done = state, now - stateAt >= Self.doneShown { state = .idle; event = nil }
            // shortcut: a prompt replaces a lingering done/failed pill (pendingCalls keeps the failed call), fine until the pill queues.
            guard detect, !dictating, let app = readyApp(now) else { return }
            sessions[app.id]?.prompted = true                  // one prompt per mic session
            event = nil
            let p = PromptInfo(app: app, title: nil)
            state = .prompt(p); stateAt = now; fx.append(.showPrompt(p))
        case .prompt: if now - stateAt >= Self.promptTimeout { close(&fx) }
        case .notice, .uploading: break
        case var .recording(r):
            let appOn = r.app.map { current[$0.id] != nil } ?? true
            if appOn { lastAppMic = now; endSuppressed = false }
            else if !endSuppressed, now - lastAppMic >= Self.endedAsk { state = .callEnded(r, since: now); return }
            let output = r.app.map { current[$0.id]?.output ?? false } ?? true
            var w: CallWarning? = nil
            if !sawOthers, output, now - r.startedAt >= Self.silentAfter { w = .othersSilent }
            else if let q = quietSince, now - q >= Self.quietAfter { w = .micQuiet }
            if w != r.warning { r.warning = w; state = .recording(r) }
        case let .callEnded(r, since):
            if r.app.map({ current[$0.id] != nil }) ?? true { state = .recording(r); lastAppMic = now }
            else if now - since >= Self.autoStop { finish(r, &fx) }
        }
    }

    private func readyApp(_ now: Double) -> MeetingApp? {
        MeetingApps.all.first { a in
            guard enabled.contains(a.id), let s = sessions[a.id], let since = s.since else { return false }
            return !s.prompted && now - since >= Self.debounce
        }
    }

    private mutating func answer(_ a: CallAnswer, _ now: Double, _ fx: inout [CallEffect]) {
        let p: PromptInfo
        switch state { case let .prompt(x), let .notice(x): p = x; default: return }
        switch a {
        case .record:
            guard case .prompt = state else { return }
            if consentOK { begin(p, now, &fx) } else { state = .notice(p) }
        // shortcut: "Not now" and "Not this call" both mute the app until it releases the mic 60 s; split if the designer wants "Not now" to end at any release.
        case .notNow, .notThisCall: close(&fx)
        case .never:
            if let id = p.app?.id { enabled.remove(id); fx.append(.disableApp(id)) }
            close(&fx)
        }
    }

    private mutating func manual(_ now: Double, _ fx: inout [CallEffect]) {
        switch state {
        case .prompt: answer(.record, now, &fx)
        case .idle, .done, .failed:
            event = nil
            let p = PromptInfo(app: nil, title: nil)
            if consentOK { begin(p, now, &fx) } else { state = .notice(p); stateAt = now; fx.append(.showPrompt(p)) }
        default: break
        }
    }

    private mutating func begin(_ p: PromptInfo, _ now: Double, _ fx: inout [CallEffect]) {
        let r = RecInfo(callID: "c\(Int(now))", app: p.app, title: p.title, startedAt: now, warning: nil)
        lastAppMic = now; endSuppressed = false; sawOthers = false; quietSince = nil
        state = .recording(r); stateAt = now
        fx += [.hidePrompt, .startRecording(r)]
    }

    private mutating func close(_ fx: inout [CallEffect]) { state = .idle; fx.append(.hidePrompt) }

    private mutating func finish(_ r: RecInfo, _ fx: inout [CallEffect]) {
        state = .uploading(callID: r.callID)
        fx += [.stopRecording, .upload(callID: r.callID)]
    }

    private mutating func enrich(_ ev: MeetingEvent?) {
        event = ev
        guard let t = ev?.title else { return }
        switch state {
        case var .prompt(p): p.title = t; state = .prompt(p)
        case var .notice(p): p.title = t; state = .notice(p)
        case var .recording(r): r.title = t; state = .recording(r)
        case .callEnded(var r, let s): r.title = t; state = .callEnded(r, since: s)
        default: break
        }
    }
}

/// A call kept on disk (upload failed or the app quit): one row of the menu's "Calls waiting" list.
public struct PendingCall: Equatable, Sendable, Identifiable {
    public var id: String
    public var title: String?
    public var appName: String?
    public var startedAt: Date
    public var size: Int64
    public var reason: String?
    public init(id: String, title: String? = nil, appName: String? = nil, startedAt: Date, size: Int64, reason: String? = nil) {
        self.id = id; self.title = title; self.appName = appName; self.startedAt = startedAt; self.size = size; self.reason = reason
    }
}
