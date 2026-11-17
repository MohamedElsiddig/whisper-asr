// P5 S4 call UI (#80-1..6): the prompt's words (event, browser, manual, cloud, first time, notice, a `wak_` key), the
// call pill per state, the menu's call items, the Permissions `For calls` rows and Settings → Calls writing its keys.
import DictateCore
import DictateDevices
@testable import DictateUI
import Foundation
import Testing

@MainActor @Suite("P5 S4: call UI words")
struct CallUITests {
    let teams = MeetingApps.app(id: "teams")!
    let chrome = MeetingApps.app(id: "chrome")!

    func prompt(_ p: PromptInfo, notice: Bool = false, key: Bool = false, consent: Bool = false, cloud: String? = nil) -> CallPromptContent {
        CallPromptContent.make(notice ? .notice(p) : .prompt(p), cloudName: cloud, blockedByKey: key, consentNeeded: consent)!
    }

    @Test func thePromptSaysWhatItKnows() {
        let t = prompt(PromptInfo(app: teams, title: "Q4 launch sync"))
        #expect(t.title == "Record this call?" && t.line == "Teams · Q4 launch sync")
        #expect(t.recordTitle == "Record" && t.cancelTitle == "Not now" && t.never == "Never for Teams")
        #expect(t.cloud == nil && t.blocked == nil && !t.notice)
        #expect(prompt(PromptInfo(app: chrome, title: nil)).line == "Chrome is using the microphone")
        let manual = prompt(PromptInfo(app: nil, title: nil))
        #expect(manual.title == "Record a call" && manual.cancelTitle == "Cancel" && manual.never == nil)
        #expect(prompt(PromptInfo(app: teams, title: nil), cloud: "Groq").cloud == "Groq (cloud) transcribes it — the call audio leaves this Mac.")
        #expect(prompt(PromptInfo(app: teams, title: nil), consent: true).recordTitle == "Record…")
        let n = prompt(PromptInfo(app: teams, title: nil), notice: true)
        #expect(n.notice && n.recordTitle == "I understand · Record" && n.cancelTitle == "Cancel" && n.never == nil)
        #expect(CallPromptContent.make(.idle, cloudName: nil, blockedByKey: false, consentNeeded: false) == nil)
    }

    @Test func aKeyDisablesRecord() {
        #expect(prompt(PromptInfo(app: teams, title: nil), key: true).blocked == "Calls need the console password (Server)")
        let m = DictateModel(settings: SettingsModel(path: NSTemporaryDirectory() + "call-key-\(UUID().uuidString)/dictate.conf"))
        m.credential = .key
        #expect(m.callsBlockedByKey)
        var i = MenuContent.Input()
        i.callsBlocked = true
        #expect(MenuContent.make(i).recordCall?.enabled == false)
    }

    @Test func theCallPillPerState() throws {
        let now = 10_000.0
        let rec = RecInfo(callID: "c1", app: teams, title: "Q4 launch sync", startedAt: now - 724, warning: nil)
        let r = try #require(CallPill.make(.recording(rec), you: 0.2, others: 0.3, now: now))
        #expect(r.title == "12:04 · Call" && r.subtitle == "Q4 launch sync · Teams")
        #expect(r.glyph == .callLevels(you: Double(Float(0.2)), others: Double(Float(0.3))))
        #expect(r.action == .addMark && r.secondAction == .stopCall && r.filled == nil)
        let m = try #require(CallPill.make(.recording(rec), you: 0, others: 0, now: now, marks: [now - 2000, now - 100, now - 1]))
        #expect(m.title == "12:04 · Mark 2 added" && m.subtitle == "⚑ at 12:03 · Q4 launch sync", "marks before the call don't count")
        var q = rec; q.warning = .micQuiet
        #expect(CallPill.make(.recording(q), you: 0, others: 0, now: now)?.title == "12:04 · Mic quiet")
        var s = rec; s.warning = .othersSilent
        let silent = try #require(CallPill.make(.recording(s), you: 0, others: 0, now: now))
        #expect(silent.title == "Others are silent" && silent.action == .fixSystemAudio && silent.filled == .fixSystemAudio)
        let ended = try #require(CallPill.make(.callEnded(rec, since: now - 30), you: 0, others: 0, now: now))
        #expect(ended.title == "Call ended?" && ended.subtitle == "Teams left · stops in 01:30")
        #expect(ended.action == .keepCall && ended.secondAction == .stopCall && ended.filled == .stopCall)
        let up = try #require(CallPill.make(.uploading(callID: "c1"), you: 0, others: 0, now: now, size: 71_000_000))
        #expect(up.title == "Uploading the call…" && up.subtitle.hasPrefix("71 MB") && up.glyph == .spinner && up.action == nil)
        #expect(CallPill.make(.done(jobURL: "x"), you: 0, others: 0, now: now)?.action == .openCall)
        let f = try #require(CallPill.make(.failed(callID: "c1", reason: "x"), you: 0, others: 0, now: now))
        #expect(f.title == "Upload failed" && f.tone == .error && f.action == .retryCallUpload && f.dismissible)
        #expect(CallPill.make(.idle, you: 0, others: 0, now: now) == nil)
        #expect(CallPill.make(.prompt(PromptInfo(app: teams, title: nil)), you: 0, others: 0, now: now) == nil)
    }

    @Test func theCallPillWinsAtRest() {
        let pm = PillModel()
        pm.bubbleEnabled = true
        let c = PillContent(title: "12:04 · Call", subtitle: "Teams")
        #expect(pm.setCall(c, busy: true) == .none, "a live take keeps the panel")
        #expect(pm.rest() == .show(reposition: true) && pm.shape == .pill && pm.content == c)
        #expect(pm.setCall(nil, busy: false) == .show(reposition: true) && pm.shape == .bubble)
    }

    @Test func theMenuPerCallState() {
        var i = MenuContent.Input()
        i.connection = .connected(model: "large-v3-turbo", milliseconds: 9)
        let idle = MenuContent.make(i)
        #expect(idle.recordCall == MenuItemState("Record a Call", enabled: true) && idle.askToRecord == true && !idle.callRecording)
        i.meetingDetect = false
        #expect(MenuContent.make(i).askToRecord == false)
        i.now = 1_000
        i.call = .recording(RecInfo(callID: "c1", app: teams, title: "Q4 launch sync", startedAt: 1_000 - 724, warning: nil))
        let rec = MenuContent.make(i)
        #expect(rec.callRecording && rec.header == "Recording call · 12:04" && rec.serverLine == "Teams · Q4 launch sync")
        #expect(rec.recordCall == nil && rec.askToRecord == nil)
        #expect(!rec.dictate.enabled && !rec.translate.enabled && !rec.edit.enabled && !rec.assistant.enabled)
        i.call = .uploading(callID: "c1")
        #expect(MenuContent.make(i).recordCall?.enabled == false)
        i.call = .idle
        i.pendingCalls = [PendingCall(id: "c1", title: "Q4 launch sync", startedAt: Date(), size: 64_000 * 60 * 38)]
        let p = MenuContent.make(i)
        #expect(p.pendingCalls.first?.line == "Q4 launch sync · 38 min · \(CallPill.size(64_000 * 60 * 38))" && p.pendingCalls.first?.id == "c1")
        #expect(MenuContent.pendingTitle(1) == "Calls Not Uploaded (1)")
    }

    @Test func permissionsForCalls() {
        var p = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true)
        func words() -> [String] { PermissionsContent.callRows(p).map(\.status.word) }
        #expect(words() == ["Asked at your first call", "Off"])
        #expect(!StatusHeader.permissionsNeedAttention(p, needsRestart: false))
        p.systemAudio = .ok; p.calendars = .granted
        #expect(words() == ["Allowed", "Allowed"] && PermissionsContent.callRows(p).allSatisfy { $0.button == nil })
        p.systemAudio = .silent; p.calendars = .denied
        #expect(words() == ["Others were silent", "Not allowed"])
        #expect(PermissionsContent.callRows(p).map(\.button) == [.openSystemAudioSettings, .openCalendarsSettings])
        #expect(StatusHeader.permissionsNeedAttention(p, needsRestart: false), "the sidebar ! for the ⚠ rows")
        var i = PermissionsContent.Input()
        i.permissions = p
        #expect(PermissionsContent.make(i).rows.count == 3, "the first-run window never shows the call rows")
    }

    @Test func theCallsPageWritesItsKeys() throws {
        let dir = NSTemporaryDirectory() + "dictate-calls-\(UUID().uuidString)"
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        let path = dir + "/dictate.conf"
        let s = SettingsModel(path: path)
        func conf() -> String { (try? String(contentsOfFile: path, encoding: .utf8)) ?? "" }
        s.setMeetingDetect(false)
        #expect(conf().contains("MEETING_DETECT=off"))
        s.setMeetingTap("all")
        #expect(conf().contains("MEETING_TAP=all"))
        s.setMeetingApps(["whatsapp"], on: false)
        s.setMeetingApps(MeetingApps.all.filter(\.isBrowser).map(\.id), on: false)
        #expect(try DictateConfig.load(path: path).meetingApps == ["zoom", "teams", "webex", "facetime", "slack", "discord"])
        s.setAppleCalendar("cal-work")
        #expect(conf().contains("APPLE_CALENDAR=cal-work"))
        s.setMeetingDetect(true); s.setMeetingTap("app"); s.setAppleCalendar("")
        s.setMeetingApps(MeetingApps.allIDs, on: true)
        let back = try DictateConfig.load(path: path)
        #expect(back.meetingDetect && back.meetingTap == "app" && back.appleCalendar.isEmpty && back.meetingApps == MeetingApps.allIDs)
    }
}
