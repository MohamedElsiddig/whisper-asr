// Whisper Dictate (macOS) — TextPaster (ported from the spike): put the text on the pasteboard, post ⌘V with
// CGEvent (needs Accessibility + post-event access), then restore the owner's previous pasteboard items after
// ~400 ms — only if nobody changed the pasteboard since. Without access: the text stays on the clipboard and
// the take ends `done-copied` ("Copied — press ⌘V"). `.pasteFailed` only when even the clipboard refused it.
import AppKit
import ApplicationServices
import DictateCore
import Foundation

/// One pasteboard item: its types in order with their data.
public typealias PasteboardItem = [(type: String, data: Data)]

@MainActor public protocol Pasteboard: AnyObject {
    var changeCount: Int { get }
    func snapshot() -> [PasteboardItem]
    /// Replace the contents with `text`; `transient` marks it for clipboard managers to skip. False = refused.
    func write(_ text: String, transient: Bool) -> Bool
    func restore(_ items: [PasteboardItem]) -> Bool
}

@MainActor public protocol KeyPoster: AnyObject {
    /// Post ⌘V to the focused app. False when the events could not be created.
    func postCommandV() -> Bool
}

/// NSPasteboard.general.
@MainActor public final class SystemPasteboard: Pasteboard {
    /// nspasteboard.org: clipboard managers don't record a value marked transient (our ⌘V carrier).
    public static let transientType = NSPasteboard.PasteboardType("org.nspasteboard.TransientType")
    private let pb: NSPasteboard

    public init(_ pb: NSPasteboard = .general) { self.pb = pb }

    public var changeCount: Int { pb.changeCount }

    public func snapshot() -> [PasteboardItem] {
        (pb.pasteboardItems ?? []).map { item in
            item.types.compactMap { t in item.data(forType: t).map { (type: t.rawValue, data: $0) } }
        }
    }

    public func write(_ text: String, transient: Bool) -> Bool {
        // Build the item first: a text that cannot be stored must not clear the owner's clipboard.
        let item = NSPasteboardItem()
        guard item.setString(text, forType: .string) else { return false }
        if transient { item.setData(Data(), forType: Self.transientType) }
        pb.clearContents()
        return pb.writeObjects([item])
    }

    public func restore(_ items: [PasteboardItem]) -> Bool {
        pb.clearContents()
        guard !items.isEmpty else { return true }
        let objects = items.map { entries -> NSPasteboardItem in
            let item = NSPasteboardItem()
            for e in entries { item.setData(e.data, forType: NSPasteboard.PasteboardType(e.type)) }
            return item
        }
        return pb.writeObjects(objects)
    }
}

/// CGEvent ⌘V at the HID tap.
@MainActor public final class CGEventKeyPoster: KeyPoster {
    public init() {}

    public func postCommandV() -> Bool {
        let src = CGEventSource(stateID: .combinedSessionState)
        let v = CGKeyCode(KeyCodes.code(for: "V")!)
        guard let down = CGEvent(keyboardEventSource: src, virtualKey: v, keyDown: true),
              let up = CGEvent(keyboardEventSource: src, virtualKey: v, keyDown: false) else { return false }
        down.flags = .maskCommand
        up.flags = .maskCommand
        down.post(tap: .cghidEventTap)
        up.post(tap: .cghidEventTap)
        return true
    }
}

@MainActor public final class Paster: TextPaster {
    public static let defaultRestoreDelay = 0.4

    private let pasteboard: any Pasteboard
    private let poster: any KeyPoster
    private let canPost: @MainActor () -> Bool
    private let restoreDelay: Double
    private let sleep: @Sendable (Double) async -> Void
    private let log: @Sendable (String) -> Void
    /// Called after every paste decision (S2 wiring: PermissionMonitor.refresh, so a revoked grant shows).
    public var afterDecision: (@MainActor () -> Void)? = nil

    /// The restore that is waiting (tests await it).
    public private(set) var pendingRestore: Task<Void, Never>? = nil
    /// The owner's items kept for the pending restore, and the change count of our write.
    private var saved: [PasteboardItem]? = nil
    private var ours = -1

    public init(pasteboard: (any Pasteboard)? = nil, poster: (any KeyPoster)? = nil,
                canPost: @escaping @MainActor () -> Bool = { PermissionSnapshot(SystemPermissionProbe()).canPaste },
                restoreDelay: Double = Paster.defaultRestoreDelay,
                sleep: @escaping @Sendable (Double) async -> Void = { try? await Task.sleep(nanoseconds: UInt64($0 * 1e9)) },
                log: @escaping @Sendable (String) -> Void = { _ in }) {
        self.pasteboard = pasteboard ?? SystemPasteboard()
        self.poster = poster ?? CGEventKeyPoster()
        self.canPost = canPost
        self.restoreDelay = restoreDelay
        self.sleep = sleep
        self.log = log
    }

    public func deliver(_ text: String, restoreClipboard: Bool) async throws(DictateError) -> PasteOutcome {
        defer { afterDecision?() }
        // Decide first: only text we are about to ⌘V is a transient carrier worth restoring over. Text left for
        // the user's own ⌘V is a normal clipboard entry (clipboard managers keep it) and nothing is snapshotted.
        let posting = canPost()
        let restore = restoreClipboard && posting
        // A paste while the last restore is pending: the owner's items are still the ones we kept, unless
        // someone changed the pasteboard after our write.
        let kept: [PasteboardItem]? = saved != nil && pasteboard.changeCount == ours ? saved : nil
        let original: [PasteboardItem]? = restore ? (kept ?? pasteboard.snapshot()) : kept
        guard pasteboard.write(text, transient: restore) else {
            log("paste: the clipboard refused the text")
            if let original {                             // never lose the owner's clipboard to a refused write
                log(pasteboard.restore(original) ? "paste: the previous clipboard was put back"
                                                 : "paste: could not put the previous clipboard back")
            }
            cancelRestore()
            throw .pasteFailed(detail: "the clipboard refused the text")
        }
        cancelRestore()                                   // the write succeeded: our new text owns the clipboard
        ours = pasteboard.changeCount
        guard posting else {
            log("paste: no Accessibility/post-event access — left on the clipboard (press ⌘V)")
            return .copied
        }
        guard poster.postCommandV() else {
            log("paste: could not create the ⌘V events — left on the clipboard")
            if restore, pasteboard.write(text, transient: false) { ours = pasteboard.changeCount }   // a normal entry
            return .copied
        }
        if restore, let original {
            saved = original
            let mine = ours
            pendingRestore = Task { [weak self, restoreDelay, sleep] in
                await sleep(restoreDelay)
                guard !Task.isCancelled else { return }
                self?.finishRestore(mine)
            }
        }
        return .pasted
    }

    private func cancelRestore() {
        pendingRestore?.cancel()
        pendingRestore = nil
        saved = nil
    }

    private func finishRestore(_ mine: Int) {
        defer { saved = nil; pendingRestore = nil }
        guard let items = saved else { return }
        guard pasteboard.changeCount == mine else {
            log("paste: clipboard changed meanwhile — not restoring")
            return
        }
        if pasteboard.restore(items) {
            log("paste: clipboard restored (\(items.count) item(s))")
        } else {
            log("paste: could not restore the clipboard")
        }
    }
}
