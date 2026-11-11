// `--render-p76 <dir>`: #76 (built) — the pill's streaming preview in every state of the approved sheet
// (design/whisper-ui/mockups/p76-streaming.md §3.3, states 1–12) and Settings → Recording with "Show words while
// speaking" on and turned off in the console (76-2), light + dark, 2×. The app's own PillView and Settings page, drawn
// offscreen from [sample] words: no status item, no hot key, no TCC prompt, no request.
import AppKit
import DictateCore
import DictateUI
import SwiftUI

extension RenderUI {
    struct P76Case {
        var key: String
        var input: PillInput
    }

    static var p76Cases: [P76Case] {
        func i(_ p: TakePhase, _ snap: PreviewSnapshot, _ f: (inout PillInput) -> Void = { _ in }) -> PillInput {
            var x = PillInput(phase: p)
            x.elapsed = 12
            x.language = "en"
            x.preview = snap
            f(&x)
            return x
        }
        func live(_ s: String, _ t: String, _ state: PreviewState = .live) -> PreviewSnapshot {
            PreviewSnapshot(state: state, stable: s, tentative: t, seq: 4)
        }
        let report = live("the report is ready and I've shared it with the team, so", "you can review it before")
        return [
            P76Case(key: "01-before-words", input: i(.listening, PreviewSnapshot(state: .waiting)) { $0.elapsed = 1 }),
            P76Case(key: "02-first-words", input: i(.listening, live("Hi Sam,", "the report")) { $0.elapsed = 2 }),
            P76Case(key: "03-settled-vs-changing", input: i(.listening, report)),
            P76Case(key: "04-arabic", input: i(.listening, live("التقرير جاهز وأرسلته للفريق، ويمكنك", "مراجعته قبل الاجتماع")) {
                $0.language = "ar"; $0.elapsed = 9
            }),
            P76Case(key: "05-arabic-english-terms", input: i(.listening, live("أرسل ملف SABIC إلى", "Nawaf Al-Harbi اليوم")) {
                $0.language = "ar"; $0.elapsed = 6
            }),
            P76Case(key: "06-long-take-tail", input: i(.listening, live(
                "So the plan for next week is to finish the draft on Monday, review it with the team on Tuesday and send it out by",
                "Thursday afternoon")) { $0.elapsed = 48 }),
            P76Case(key: "07-translate", input: i(.listening, live("ذكّرني أتصل بالبنك بخصوص", "التحويل يوم")) {
                $0.mode = .translate; $0.target = "en"; $0.elapsed = 5
            }),
            P76Case(key: "08-edit", input: i(.listening, live("make it more formal and", "a bit shorter")) {
                $0.mode = .edit; $0.selectionPreview = "“hey can u send me the file…”"; $0.elapsed = 3
            }),
            P76Case(key: "09-paused", input: i(.listening, live("the report is ready and I've shared it with the team, so",
                                                             "you can review it before", .paused)) { $0.elapsed = 14 }),
            P76Case(key: "10-unavailable", input: i(.listening, PreviewSnapshot(state: .failed(reason: "cloud")))),
            P76Case(key: "11-released-transcribing", input: i(.transcribing, report) { $0.elapsed = 14.2 }),
            P76Case(key: "12-result", input: i(.pasted, report) {
                $0.text = "The report is ready and I've shared it with the team, so you can review it before the meeting."
            }),
        ]
    }

    @MainActor static func runP76(dir: String) throws -> [String] {
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let tmp = NSTemporaryDirectory() + "whisper-dictate-render76-\(getpid())"
        try FileManager.default.createDirectory(atPath: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: tmp) }
        var cfg = DictateConfig()
        cfg.password = "sample-password"
        try cfg.save(path: tmp + "/dictate.conf")
        var written: [String] = []
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            func out(_ base: String) -> String { "\(dir)/\(base)-\(name).png" }
            for c in p76Cases {
                let m = PillModel()
                m.content = PillContent.make(c.input)
                m.levels = [0.02, 0.05, 0.09, 0.05, 0.03]
                m.drain = 0.62
                let base = "76b-pill-\(c.key)"
                try write(PillView(model: m).frame(width: Theme.pillSize.width + 2 * Theme.shadowRoom,
                                                    height: CGFloat(m.content.height) + 2 * Theme.shadowRoom),
                          appearance, out(base))
                written.append(out(base))
            }
            for (key, master) in [("on", true), ("off-in-console", false)] {
                let m = model(tmp: tmp, path: tmp + "/dictate.conf")
                m.page = .recording
                m.previewMaster = master
                let view = SettingsRoot(app: m, s: m.settings, editor: ShortcutEditor())
                    .frame(width: Theme.settingsSize.width, height: Theme.settingsSize.height)
                let base = "76b-settings-recording-\(key)"
                try writeScrolledToEnd(view, appearance, out(base))
                written.append(out(base))
            }
        }
        return written
    }
}
