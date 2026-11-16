// `--render-p79 <dir>`: P9 M1 (#79-13 A, #79-15 confirm, Q7) — the pills after Add Last Dictation to Notes (added with
// Undo · Open, removed, older server on a remote, Undo refused after an edit) and the assistant's `note_add` cards
// (model-picked confirm, added with Undo · Open Note · Done, older server with Try Again · Copy), light + dark, 2×, for the post-build design check against review-out/p79. The app's own
// PillView from [sample] data: no status item, no hot key, no request.
import AppKit
import DictateCore
import DictateUI
import SwiftUI

extension RenderUI {
    @MainActor static func runP79(dir: String) throws -> [String] {
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let n = NoteAppend(noteID: "note-sample", entryID: "entry-sample", entries: 7)
        let at = Calendar.current.date(bySettingHour: 13, minute: 2, second: 0, of: Date()) ?? Date()
        var confirm = PillInput(phase: .answered(.confirm))
        confirm.mode = .assistant
        var r = AssistantReply(id: "task-1", status: .confirm)
        r.intent = "note_add"
        r.understood = "“note that the deposit is due…”"
        r.confirm = AssistantReply.Confirm(token: "tok", prompt: "[sample] The venue deposit is due Friday — ask Omar.")
        confirm.assistant.reply = r
        var added = PillInput(phase: .answered(.done))
        added.mode = .assistant
        var d = AssistantReply(id: "task-2", status: .done)
        d.intent = "note_add"
        d.understood = "“add to my notes …”"
        d.answer = AssistantReply.Answer(text: "[sample] Ask Omar about the venue deposit before Friday.")
        d.note = n
        added.assistant.reply = d
        var arabic = added
        var ar = d
        ar.understood = "“أضف إلى ملاحظاتي …”"
        ar.answer = AssistantReply.Answer(text: "اتصل بالبنك يوم الأحد بخصوص البطاقة.", lang: "ar")
        ar.note = NoteAppend(noteID: "note-sample", entryID: "entry-sample-2", entries: 8)
        arabic.assistant.reply = ar
        var older = PillInput(phase: .answered(.failed))
        older.mode = .assistant
        older.appURL = "https://gpu-laptop.local:8443"
        older.assistant.command = "add to my notes [sample] ask Omar about the venue deposit"
        older.assistant.failure = AssistantFailure(code: "no_notes", detail: "")
        let cases: [(String, PillContent)] = [
            ("added", NotesPill.added(n, at: at)),
            ("removed", NotesPill.undone(n)),
            ("older-server", NotesPill.failed(.olderServer, appURL: "https://gpu-laptop.local:8443")),
            ("undo-edited", NotesPill.failed(.edited, appURL: DictateConfig.defaultAppURL, undo: true)),
            ("confirm", PillContent.make(confirm)),
            ("card-added", PillContent.make(added)),
            ("card-added-arabic", PillContent.make(arabic)),
            ("card-older-server", PillContent.make(older)),
        ]
        var written: [String] = []
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            for (key, content) in cases {
                let m = PillModel()
                m.content = content
                let size: NSSize = content.card.map {
                    NSSize(width: Theme.cardWidth + 2 * Theme.shadowRoom, height: PillController.cardHeight($0) + 2 * Theme.shadowRoom)
                } ?? NSSize(width: Theme.pillSize.width + 2 * Theme.shadowRoom, height: CGFloat(content.height) + 2 * Theme.shadowRoom)
                let out = "\(dir)/p79-pill-\(key)-\(name).png"
                try write(PillView(model: m).frame(width: size.width, height: size.height), appearance, out)
                written.append(out)
            }
        }
        return written
    }
}
