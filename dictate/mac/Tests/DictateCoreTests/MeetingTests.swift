// P5 S4: the call state machine against dictate/testdata/meeting.json, plus what vectors cannot say.
@testable import DictateCore
import Foundation
import Testing

@Suite("meeting state machine")
struct MeetingTests {
    static func users(_ ids: [String]) -> [MicUser] {
        ids.enumerated().map { MicUser(bundleID: $1, pid: Int32(100 + $0), input: true, output: true) }
    }

    static func stateName(_ s: CallMachine.State) -> String {
        switch s {
        case .idle: "idle"
        case .prompt: "prompt"
        case .notice: "notice"
        case .recording: "recording"
        case .callEnded: "callEnded"
        case .uploading: "uploading"
        case .done: "done"
        case .failed: "failed"
        }
    }

    static func effectName(_ e: CallEffect) -> String {
        switch e {
        case let .showPrompt(p): "showPrompt:\(p.app?.id ?? "manual")"
        case .hidePrompt: "hidePrompt"
        case let .startRecording(r): "startRecording:\(r.app?.id ?? "all")"
        case .stopRecording: "stopRecording"
        case let .upload(id): "upload:\(id)"
        case let .disableApp(id): "disableApp:\(id)"
        }
    }

    static func event(_ s: [String: Any]) -> CallEvent {
        func f(_ k: String) -> Float { (s[k] as? NSNumber)?.floatValue ?? -.infinity }   // null = digital silence
        switch s["ev"] as! String {
        case "tick": return .tick
        case "mic": return .micUsers(users(s["users"] as! [String]))
        case "dictating": return .dictating(s["value"] as! Bool)
        case "answer":
            let a = ["record": CallAnswer.record, "notNow": .notNow, "notThisCall": .notThisCall, "never": .never]
            return .answer(a[s["answer"] as! String]!)
        case "consentNeeded": return .consentNeeded
        case "consentOK": return .consentAcknowledged
        case "manual": return .manualRecord
        case "levels": return .levels(you: f("you"), others: f("others"))
        case "stop": return .stop
        case "keep": return .keep
        case "retry": return .retry
        case "dismiss": return .dismiss
        case "uploaded": return .uploaded(jobURL: s["url"] as! String)
        case "failed": return .uploadFailed(reason: s["reason"] as! String)
        case "event": return .event(MeetingEvent(title: s["title"] as? String))
        default: fatalError("unknown ev \(s["ev"]!)")
        }
    }

    static func title(_ s: CallMachine.State) -> String? {
        switch s {
        case let .prompt(p), let .notice(p): p.title
        case let .recording(r), let .callEnded(r, _): r.title
        default: nil
        }
    }

    static func warning(_ s: CallMachine.State) -> CallWarning? {
        if case let .recording(r) = s { return r.warning }
        return nil
    }

    @Test func vectors() throws {
        let doc = try TestData.json("meeting.json")
        for c in doc["cases"] as! [[String: Any]] {
            let name = c["name"] as! String
            let setup = c["setup"] as? [String: Any] ?? [:]
            var m = CallMachine()
            m.detect = setup["detect"] as? Bool ?? true
            if let en = setup["enabled"] as? [String] { m.enabled = Set(en) }
            if setup["consent"] as? Bool == true { _ = m.step(.consentAcknowledged, now: -1) }
            for (i, s) in (c["steps"] as! [[String: Any]]).enumerated() {
                let fx = m.step(Self.event(s), now: (s["t"] as! NSNumber).doubleValue).map(Self.effectName)
                let at = "\(name) step \(i) (t=\(s["t"]!), \(s["ev"]!))"
                if let want = s["state"] as? String { #expect(Self.stateName(m.state) == want, "\(at): state") }
                if let want = s["effects"] as? [String] { #expect(fx == want, "\(at): effects") }
                if s.keys.contains("warning") {
                    #expect(Self.warning(m.state)?.rawName == s["warning"] as? String, "\(at): warning")
                }
                if s.keys.contains("title") { #expect(Self.title(m.state) == s["title"] as? String, "\(at): title") }
            }
        }
    }

    @Test func tableMatchesPrefixes() {
        #expect(MeetingApps.match(bundleID: "com.microsoft.teams2")?.id == "teams")
        #expect(MeetingApps.match(bundleID: "com.apple.WebKit.GPU")?.id == "safari")
        #expect(MeetingApps.match(bundleID: "com.apple.VoiceMemos") == nil)
        #expect(Set(MeetingApps.allIDs).count == MeetingApps.all.count)
    }

    @Test func meetingJSONFollowsTheContract() throws {
        let ev = MeetingEvent(icalUid: "u1", startsAt: "2026-11-16T10:00:00+01:00", title: "Sync", organizer: "Alex Example",
                              attendees: [.init(name: "Alex Example", email: "alex@example.com", response: "accepted", isSelf: true), .init(name: "Sam")])
        let json = try JSONSerialization.jsonObject(with: Data(meetingJSON(app: MeetingApps.app(id: "zoom"), event: ev).utf8)) as! [String: Any]
        #expect(json["title"] as? String == "Sync")
        #expect(json["platform"] as? String == "zoom")
        #expect(json["detected_app"] as? String == "zoom")
        let e = json["event"] as! [String: Any]
        #expect(e["ical_uid"] as? String == "u1" && e["starts_at"] as? String == "2026-11-16T10:00:00+01:00")
        #expect(e["ends_at"] == nil)
        let a = e["attendees"] as! [[String: Any]]
        #expect(a[0]["is_self"] as? Bool == true && a[0]["email"] as? String == "alex@example.com")
        #expect(a[1].keys.sorted() == ["name"])
        let bare = try JSONSerialization.jsonObject(with: Data(meetingJSON(app: MeetingApps.app(id: "chrome"), event: nil).utf8)) as! [String: Any]
        #expect(bare.keys.sorted() == ["detected_app"])                    // a browser has no platform; no event, no title
    }

    @Test func silentOthersNeedsTheAppToPlayAudio() {
        var m = CallMachine()
        _ = m.step(.consentAcknowledged, now: 0)
        _ = m.step(.micUsers([MicUser(bundleID: "us.zoom.xos", pid: 1, input: true, output: false)]), now: 1)
        _ = m.step(.tick, now: 9)
        _ = m.step(.answer(.record), now: 10)
        _ = m.step(.micUsers([MicUser(bundleID: "us.zoom.xos", pid: 1, input: true, output: false)]), now: 11)
        _ = m.step(.levels(you: -30, others: -.infinity), now: 40)
        #expect(Self.warning(m.state) == nil)
    }

    @Test func startRecordingCarriesTheTarget() {
        var m = CallMachine()
        _ = m.step(.consentAcknowledged, now: 0)
        _ = m.step(.manualRecord, now: 42)
        guard case let .recording(r) = m.state else { Issue.record("not recording"); return }
        #expect(r.callID == "c42" && r.app == nil && r.startedAt == 42)
    }
}

private extension CallWarning {
    var rawName: String { self == .othersSilent ? "othersSilent" : "micQuiet" }
}
