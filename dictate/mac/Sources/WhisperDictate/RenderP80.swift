// `--render-p80 <dir>`: P5 S4 calls (#80-1..6) for the post-build design check against review-out/p80 — the `Record this
// call?` panel states and the one-time notice, the call pill states, the menu (facsimile: NSMenu can't be drawn
// offscreen), Settings → Permissions with `For calls` and its row states, and Settings → Calls; light + dark, 2×.
// [sample] meetings, calendars and apps only: no status item, no capture, no EventKit, no request, no prompt.
import AppKit
import DictateCore
import DictateDevices
import DictateUI
import SwiftUI

extension RenderUI {
    @MainActor static func runP80(dir: String) throws -> [String] {
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let tmp = NSTemporaryDirectory() + "whisper-dictate-render80-\(getpid())"
        try FileManager.default.createDirectory(atPath: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: tmp) }
        var conf = DictateConfig()
        conf.password = "sample-password"
        conf.meetingApps = MeetingApps.allIDs.filter { $0 != "whatsapp" }
        conf.appleCalendar = "cal-work"
        try conf.save(path: tmp + "/dictate.conf")

        let teams = MeetingApps.app(id: "teams"), chrome = MeetingApps.app(id: "chrome")
        let title = "Q4 launch sync"
        let now = Date().timeIntervalSince1970
        // [sample] event 10:00–10:45 today in this Mac's time zone (the prompt line shows it after the title).
        let iso = ISO8601DateFormatter()
        iso.timeZone = .current
        let day = Calendar.current.startOfDay(for: Date())
        let event = MeetingEvent(startsAt: iso.string(from: day.addingTimeInterval(36_000)),
                                 endsAt: iso.string(from: day.addingTimeInterval(38_700)), title: title)
        func prompt(_ p: PromptInfo, notice: Bool = false, cloud: String? = nil, key: Bool = false, consent: Bool = false) -> CallPromptContent {
            CallPromptContent.make(notice ? .notice(p) : .prompt(p), event: event, cloudName: cloud, blockedByKey: key, consentNeeded: consent)!
        }
        let prompts: [(String, CallPromptContent)] = [
            ("teams-event", prompt(PromptInfo(app: teams, title: title))),
            ("browser-event", prompt(PromptInfo(app: chrome, title: "Design review"))),
            ("browser-no-event", prompt(PromptInfo(app: chrome, title: nil))),
            ("cloud", prompt(PromptInfo(app: teams, title: title), cloud: "Groq")),
            ("first-time", prompt(PromptInfo(app: teams, title: title), consent: true)),
            ("manual", prompt(PromptInfo(app: nil, title: nil))),
            ("blocked-by-key", prompt(PromptInfo(app: teams, title: title), key: true)),
            ("notice", prompt(PromptInfo(app: teams, title: title), notice: true)),
        ]
        let rec = RecInfo(callID: "c-sample", app: teams, title: title, startedAt: now - 724, warning: nil)
        var quiet = rec; quiet.warning = .micQuiet; quiet.startedAt = now - 580
        var silent = rec; silent.warning = .othersSilent
        var marked = rec; marked.startedAt = now - 1453
        let pills: [(String, PillContent?)] = [
            ("recording", CallPill.make(.recording(rec), you: 0.08, others: 0.12, now: now)),
            ("mark-added", CallPill.make(.recording(marked), you: 0.08, others: 0.1, now: now, marks: [now - 900, now - 400, now])),
            ("mic-quiet", CallPill.make(.recording(quiet), you: 0, others: 0.15, now: now)),
            ("others-silent", CallPill.make(.recording(silent), you: 0.1, others: 0, now: now)),
            ("call-ended", CallPill.make(.callEnded(rec, since: now - 18), you: 0, others: 0, now: now)),
            ("uploading", CallPill.make(.uploading(callID: "c-sample"), you: 0, others: 0, now: now, size: 71_000_000)),
            ("transcribing", CallPill.make(.done(jobURL: "http://127.0.0.1:9000/#/jobs/sample"), you: 0, others: 0, now: now)),
            ("upload-failed", CallPill.make(.failed(callID: "c-sample", reason: "sample"), you: 0, others: 0, now: now)),
        ]
        func settings(_ page: SettingsPage, _ setup: (DictateModel) -> Void = { _ in }) -> DictateModel {
            let m = model(tmp: tmp)
            m.page = page
            m.calendars = [CalendarChoice(id: "cal-work", title: "Work"), CalendarChoice(id: "cal-home", title: "Home")]
            setup(m)
            return m
        }
        let permStates: [(String, SystemAudioAccess, CalendarsPermission)] = [
            ("not-asked-off", .unknown, .off), ("allowed", .ok, .granted), ("silent-denied", .silent, .denied),
        ]
        var written: [String] = []
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            func out(_ base: String) -> String { "\(dir)/p80-\(base)-\(name).png" }
            for (key, c) in prompts {
                try write(CallPromptView(content: c, shownAt: Date().addingTimeInterval(-9)), appearance, out("1-prompt-\(key)"))
                written.append(out("1-prompt-\(key)"))
            }
            for (key, c) in pills {
                let m = PillModel()
                m.content = c!
                let size = NSSize(width: Theme.pillSize.width + 2 * Theme.shadowRoom, height: CGFloat(c!.height) + 2 * Theme.shadowRoom)
                try write(PillView(model: m).frame(width: size.width, height: size.height), appearance, out("3-pill-\(key)"))
                written.append(out("3-pill-\(key)"))
            }
            try write(P80MenuSheet(rec: rec, now: now), appearance, out("4-menu")); written.append(out("4-menu"))
            let perms = settings(.permissions) { $0.permissions.systemAudio = .ok; $0.permissions.calendars = .granted }
            try write(SettingsRoot(app: perms, s: perms.settings, editor: ShortcutEditor())
                .frame(width: Theme.settingsSize.width, height: 900), appearance, out("5-permissions"))
            written.append(out("5-permissions"))
            for (key, audio, cal) in permStates {
                let m = settings(.permissions) { $0.permissions.systemAudio = audio; $0.permissions.calendars = cal }
                try write(PermissionRowsCard(content: m.permissionsContent, press: { _ in }, title: "For calls", calls: true)
                    .frame(width: 600).padding(16).background(Theme.windowBackground.color), appearance, out("5S-permissions-\(key)"))
                written.append(out("5S-permissions-\(key)"))
            }
            let calls = settings(.calls)
            try write(SettingsRoot(app: calls, s: calls.settings, editor: ShortcutEditor())
                .frame(width: Theme.settingsSize.width, height: 1240), appearance, out("6-settings-calls"))
            written.append(out("6-settings-calls"))
            let noAccess = settings(.calls) { $0.calendars = [] }
            try write(SettingsRoot(app: noAccess, s: noAccess.settings, editor: ShortcutEditor())
                .frame(width: Theme.settingsSize.width, height: 1240), appearance, out("6-settings-calls-no-calendar-access"))
            written.append(out("6-settings-calls-no-calendar-access"))
        }
        return written
    }
}

/// #80-4 (facsimile from MenuContent): idle with Record a Call + ✓ Ask to Record Calls, recording, a call not uploaded.
private struct P80MenuSheet: View {
    let rec: RecInfo
    let now: Double

    var body: some View {
        HStack(alignment: .top, spacing: 18) {
            column("Idle", { _ in })
            column("Recording a call", { $0.call = .recording(rec) })
            column("A call that didn't upload", {
                $0.pendingCalls = [PendingCall(id: "c-sample", title: "Q4 launch sync", appName: "Teams",
                                               startedAt: Date(timeIntervalSince1970: now - 3000), size: 71_000_000)]
            })
        }
        .padding(20)
        .background(Color(nsColor: .windowBackgroundColor))
    }

    func column(_ title: String, _ f: (inout MenuContent.Input) -> Void) -> some View {
        var i = MenuContent.Input()
        i.connection = .connected(model: "large-v3-turbo", milliseconds: 96)
        i.lastText = "[sample] text"
        i.now = now
        f(&i)
        let c = MenuContent.make(i)
        var rows: [(String, String, Bool)] = []
        if c.callRecording { rows += [(MenuContent.addMarkTitle, "", true), (MenuContent.stopCallTitle, "", true), ("—", "", false)] }
        rows.append((c.dictate.title, "⌃⌥D", c.dictate.enabled))
        rows.append((c.translate.title, "⌃⌥T", c.translate.enabled))
        rows.append((c.edit.title, "⌃⌥E", c.edit.enabled))
        if c.showAssistant { rows.append((c.assistant.title, "⌃⌥A", c.assistant.enabled)) }
        if let r = c.recordCall {
            rows += [("—", "", false), (r.title, "", r.enabled), ((c.askToRecord == true ? "✓ " : "") + MenuContent.askToRecordTitle, "", true)]
        }
        if !c.pendingCalls.isEmpty { rows.append((MenuContent.pendingTitle(c.pendingCalls.count) + " ›", "", true)) }
        rows.append(("—", "", false))
        if c.lastQuote != nil { rows.append(("Copy Last Transcript", "", true)) }
        rows.append(("Recent Dictations ›", "", true))
        return VStack(alignment: .leading, spacing: 6) {
            Text(title).font(.system(size: 11, weight: .semibold)).foregroundStyle(.secondary)
            HStack(alignment: .top, spacing: 4) {
                box {
                    HStack(spacing: 4) {
                        if c.callRecording { Text("●").foregroundStyle(Color.red) }
                        Text(c.header ?? "").foregroundStyle(.secondary)
                    }
                    .font(.system(size: 13)).padding(.horizontal, 14).frame(height: 24)
                    if c.callRecording, let l = c.serverLine {
                        Text(l).font(.system(size: 11)).foregroundStyle(.secondary).padding(.horizontal, 14).padding(.bottom, 3)
                    }
                    ForEach(Array(rows.enumerated()), id: \.offset) { _, r in item(r) }
                }
                if let p = c.pendingCalls.first {
                    box {
                        Text(p.line).font(.system(size: 13)).foregroundStyle(.secondary).padding(.horizontal, 14).frame(height: 22)
                        item(("Retry Upload", "", true))
                        item(("Show in Finder", "", true))
                        item(("—", "", false))
                        Text("Delete Recording…").font(.system(size: 13)).foregroundStyle(Color.red).padding(.horizontal, 14).frame(height: 22)
                    }
                    .padding(.top, 150)
                }
            }
        }
    }

    @ViewBuilder func item(_ r: (String, String, Bool)) -> some View {
        if r.0 == "—" {
            Divider().padding(.vertical, 4)
        } else {
            HStack {
                Text(r.0).font(.system(size: 13)).foregroundStyle(r.2 ? .primary : .tertiary)
                Spacer()
                Text(r.1).font(.system(size: 13)).foregroundStyle(.secondary)
            }
            .padding(.horizontal, 14).frame(height: 22)
        }
    }

    func box<C: View>(@ViewBuilder _ content: () -> C) -> some View {
        VStack(alignment: .leading, spacing: 0) { content() }
            .padding(.vertical, 5)
            .frame(width: 260)
            .background(RoundedRectangle(cornerRadius: 8).fill(Color(nsColor: .controlBackgroundColor)))
            .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Color.primary.opacity(0.12)))
    }
}
