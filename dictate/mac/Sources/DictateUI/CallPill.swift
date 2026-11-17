// Whisper Dictate (macOS) — P5 S4 calls (#80-1 A, #80-2 A, #80-3 A, approved 11 Nov): the words of the `Record this
// call?` panel and its one-time notice, and the call's pill per CallMachine state. Pure: the app lays them out
// (CallPrompt.swift, PillView) and the tests read every string. Live words are out of scope (no live-words states).
import DictateCore
import Foundation

/// What the prompt panel shows (nil from `make` = no panel).
public struct CallPromptContent: Equatable, Sendable {
    public var title: String
    /// `Teams · Q4 launch sync` / `Chrome is using the microphone` / `Records your mic and everything this Mac plays`.
    public var line: String
    /// nil = a manual call (the Voice bars glyph); a browser gets the globe, an app the video camera.
    public var app: MeetingApp?
    /// The panel has grown into the one-time notice (80-2 A).
    public var notice: Bool
    /// `Groq (cloud) transcribes it — the call audio leaves this Mac.`
    public var cloud: String?
    /// Why Record is disabled (a `wak_` key), shown under the reminder.
    public var blocked: String?
    public var recordTitle: String
    public var cancelTitle: String
    /// The ⋯ menu's `Never for <app>` (nil = no ⋯ menu: manual call or the notice).
    public var never: String?

    public static let reminder = "Let everyone know you're recording."
    public static let noticeTitle = "Before you record other people"
    /// P9 #79's notice text (its wording wins once approved there).
    public static let noticeBody = "Tell everyone on the call that you're recording and check they're OK with it. Rules differ by country and state — following them is up to you."
    public static let noticeSmall = "Whisper Dictate never joins the call or announces anything in it. Asked once: it counts on this Mac, the Linux app and the console."
    /// shortcut: `/api/*` refuses `wak_` keys, so a paired Mac can't upload a call; lift once the API takes keys.
    public static let blockedByKey = "Calls need the console password (Server)"
    /// The panel closes by itself after this long (= Not now; CallMachine.promptTimeout).
    public static let drainSeconds = 30.0

    /// `10:00–10:45` in this Mac's time zone from the event's ISO 8601 start and end; nil when either is missing.
    public static func timeRange(_ e: MeetingEvent?) -> String? {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withInternetDateTime]
        let h = DateFormatter()
        h.dateFormat = "HH:mm"
        guard let a = e?.startsAt.flatMap(f.date), let b = e?.endsAt.flatMap(f.date) else { return nil }
        return "\(h.string(from: a))–\(h.string(from: b))"
    }

    public static func make(_ state: CallMachine.State, event: MeetingEvent? = nil, cloudName: String?, blockedByKey: Bool,
                            consentNeeded: Bool) -> CallPromptContent? {
        let p: PromptInfo, notice: Bool
        switch state {
        case let .prompt(x): p = x; notice = false
        case let .notice(x): p = x; notice = true
        default: return nil
        }
        let line: String
        if let app = p.app {
            line = app.isBrowser && p.title == nil ? "\(app.name) is using the microphone"
                                                   : ([app.name] + [p.title, p.title == nil ? nil : timeRange(event)].compactMap { $0 }).joined(separator: " · ")
        } else {
            line = p.title ?? "Records your mic and everything this Mac plays"
        }
        return CallPromptContent(
            title: p.app == nil ? "Record a call" : "Record this call?", line: line, app: p.app, notice: notice,
            cloud: cloudName.map { "\($0) (cloud) transcribes it — the call audio leaves this Mac." },
            blocked: blockedByKey ? Self.blockedByKey : nil,
            recordTitle: notice ? "I understand · Record" : consentNeeded ? "Record…" : "Record",
            cancelTitle: notice || p.app == nil ? "Cancel" : "Not now",
            never: notice ? nil : p.app.map { "Never for \($0.name)" })
    }
}

/// A call kept on this Mac, as the menu's `Calls Not Uploaded ›` names it: `Q4 launch sync · 38 min · 71 MB`.
public struct PendingCallRow: Equatable, Sendable {
    public var id: String
    public var line: String

    /// One stereo 16 kHz s16 WAV (CallParts): 64 000 bytes a second.
    static let bytesPerSecond: Int64 = 64_000

    public init(_ c: PendingCall) {
        id = c.id
        let minutes = max(1, Int((Double(c.size) / Double(Self.bytesPerSecond) / 60).rounded()))
        line = [c.title ?? c.appName ?? "Call", "\(minutes) min", CallPill.size(c.size)].joined(separator: " · ")
    }
}

public enum CallPill {
    public static func size(_ bytes: Int64) -> String {
        ByteCountFormatter.string(fromByteCount: bytes, countStyle: .file)
    }

    /// The call's pill for a state (nil = no call pill: idle, or the prompt panel is up). `now` in epoch seconds;
    /// `marks` = when each ⚑ was added (epoch s); `size` = the call's bytes while it uploads (from pendingCalls).
    public static func make(_ state: CallMachine.State, you: Float, others: Float, now: Double,
                            marks: [Double] = [], size: Int64? = nil) -> PillContent? {
        let levels = PillGlyph.callLevels(you: Double(you), others: Double(others))
        switch state {
        case .idle, .prompt, .notice:
            return nil
        case let .recording(r):
            let t = UIText.mmss(now - r.startedAt)
            let mine = marks.filter { $0 >= r.startedAt }
            var c: PillContent
            switch r.warning {
            case .othersSilent:
                c = PillContent(title: "Others are silent", subtitle: "Allow System Audio Recording", glyph: levels,
                                action: .fixSystemAudio,
                                tooltip: "Nothing is heard from the meeting app — allow Whisper Dictate in System Audio Recording")
                c.filled = .fixSystemAudio
                return c
            case .micQuiet:
                c = PillContent(title: "\(t) · Mic quiet", subtitle: "Others talk · you're quiet", glyph: levels,
                                action: .addMark, tooltip: "Your microphone is quiet — check it is the one you speak into")
            case nil:
                if let last = mine.last, now - last < 3 {
                    // shortcut: a fixed 3 s for `Mark n added`; follow the pill dwell if the designer wants it longer.
                    c = PillContent(title: "\(t) · Mark \(mine.count) added",
                                    subtitle: (["⚑ at \(UIText.mmss(last - r.startedAt))"] + [r.title].compactMap { $0 }).joined(separator: " · "),
                                    glyph: levels, action: .addMark)
                } else {
                    c = PillContent(title: "\(t) · Call", subtitle: line(r), glyph: levels, action: .addMark)
                }
            }
            c.secondAction = .stopCall
            return c
        case let .callEnded(r, since):
            let left = max(0, 120 - (now - since))
            var c = PillContent(title: "Call ended?",
                                subtitle: "\(r.app?.name ?? "The call") left · stops in \(UIText.mmss(left))",
                                glyph: .symbol(.pause), action: .keepCall,
                                tooltip: "Stops by itself after 2 minutes")
            c.secondAction = .stopCall
            c.filled = .stopCall
            return c
        case .uploading:
            return PillContent(title: "Uploading the call…", subtitle: size.map { "\(Self.size($0)) · kept until it's in" } ?? "Kept until it's in",
                               glyph: .spinner)
        case .done:
            return PillContent(title: "Transcribing…", subtitle: "In Whisper ASR", glyph: .symbol(.document), action: .openCall)
        case .failed:
            var c = PillContent(title: "Upload failed", subtitle: "Kept on this Mac", glyph: .symbol(.warning), tone: .error,
                                action: .retryCallUpload)
            c.dismissible = true
            return c
        }
    }

    /// `Q4 launch sync · Teams`; a manual call says what it records.
    static func line(_ r: RecInfo) -> String {
        let parts = [r.title, r.app?.name].compactMap { $0 }
        return parts.isEmpty ? "Your mic and this Mac's sound" : parts.joined(separator: " · ")
    }
}
