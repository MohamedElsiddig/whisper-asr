// Paste: put the text on the pasteboard, post ⌘V with CGEvent (needs Accessibility / post-event access),
// then restore the owner's previous pasteboard items after ~400 ms — only if nobody changed it since.
import AppKit
import ApplicationServices

enum Paster {
    enum Outcome: String { case pasted, copiedOnly = "copied-only" }

    static func snapshot(_ pb: NSPasteboard) -> [NSPasteboardItem] {
        (pb.pasteboardItems ?? []).map { item in
            let copy = NSPasteboardItem()
            for type in item.types { if let d = item.data(forType: type) { copy.setData(d, forType: type) } }
            return copy
        }
    }

    @discardableResult
    static func paste(_ text: String, restore: Bool, pasteboard pb: NSPasteboard = .general) -> Outcome {
        let saved = restore ? snapshot(pb) : []
        pb.clearContents()
        pb.setString(text, forType: .string)
        let ours = pb.changeCount
        let access = Permissions.pasteAccess()
        let canPost = access.ax && access.postEvent
        DictateLog.write("paste: decision ax_trusted=\(access.ax) post_event=\(access.postEvent) → \(canPost ? "post ⌘V" : "copy-only")")
        guard canPost else {
            DictateLog.write("paste: no Accessibility/post-event access — left on the clipboard (press ⌘V)")
            return .copiedOnly      // keep the text on the clipboard; nothing to restore
        }
        let src = CGEventSource(stateID: .combinedSessionState)
        let vKey = CGKeyCode(KeyCodes.code(for: "V")!)
        let down = CGEvent(keyboardEventSource: src, virtualKey: vKey, keyDown: true)
        let up = CGEvent(keyboardEventSource: src, virtualKey: vKey, keyDown: false)
        down?.flags = .maskCommand
        up?.flags = .maskCommand
        down?.post(tap: .cghidEventTap)
        up?.post(tap: .cghidEventTap)
        if restore {
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.4) {
                guard pb.changeCount == ours else {
                    DictateLog.write("paste: clipboard changed meanwhile — not restoring")
                    return
                }
                pb.clearContents()
                if !saved.isEmpty { pb.writeObjects(saved) }
                DictateLog.write("paste: clipboard restored (\(saved.count) item(s))")
            }
        }
        return .pasted
    }
}
