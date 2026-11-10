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

/// What `Pasteboard.write` did. `cleared` says whether the owner's contents were already gone when it failed,
/// so the paster puts them back only then (a write refused before clearing changed nothing).
public enum PasteboardWrite: Equatable, Sendable {
    case written
    case refused(cleared: Bool)
}

@MainActor public protocol Pasteboard: AnyObject {
    var changeCount: Int { get }
    func snapshot() -> [PasteboardItem]
    /// Replace the contents with `text`; `transient` marks it for clipboard managers to skip.
    func write(_ text: String, transient: Bool) -> PasteboardWrite
    func restore(_ items: [PasteboardItem]) -> Bool
    /// The plain-text string on it now (P8.1 item 3: the ⌘C selection read).
    var string: String? { get }
    /// Review W4: the snapshot, or nil when some type gave no data (a lazy / promised type that can't be copied):
    /// such a clipboard can't be put back faithfully, so it is left alone rather than restored half.
    func completeSnapshot() -> [PasteboardItem]?
}

extension Pasteboard {
    public func completeSnapshot() -> [PasteboardItem]? { snapshot() }
}

@MainActor public protocol KeyPoster: AnyObject {
    /// Post ⌘V to the focused app. False when the events could not be created.
    func postCommandV() -> Bool
    /// P8.1 item 3: post ⌘C (the selection read's fallback). False when the events could not be created.
    func postCommandC() -> Bool
}

/// NSPasteboard.general.
@MainActor public final class SystemPasteboard: Pasteboard {
    /// nspasteboard.org: clipboard managers don't record a value marked transient (our ⌘V carrier).
    public static let transientType = NSPasteboard.PasteboardType("org.nspasteboard.TransientType")
    private let pb: NSPasteboard

    public init(_ pb: NSPasteboard = .general) { self.pb = pb }

    public var changeCount: Int { pb.changeCount }

    public var string: String? { pb.string(forType: .string) }

    public func snapshot() -> [PasteboardItem] {
        (pb.pasteboardItems ?? []).map { item in
            item.types.compactMap { t in item.data(forType: t).map { (type: t.rawValue, data: $0) } }
        }
    }

    public func write(_ text: String, transient: Bool) -> PasteboardWrite {
        // Build the item first: a text that cannot be stored must not clear the owner's clipboard.
        let item = NSPasteboardItem()
        guard item.setString(text, forType: .string) else { return .refused(cleared: false) }
        if transient { item.setData(Data(), forType: Self.transientType) }
        pb.clearContents()
        return pb.writeObjects([item]) ? .written : .refused(cleared: true)
    }

    public func completeSnapshot() -> [PasteboardItem]? {
        var out: [PasteboardItem] = []
        for item in pb.pasteboardItems ?? [] {
            var entries: PasteboardItem = []
            for t in item.types {
                guard let d = item.data(forType: t) else { return nil }
                entries.append((type: t.rawValue, data: d))
            }
            out.append(entries)
        }
        return out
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

    public func postCommandV() -> Bool { post("V") }

    public func postCommandC() -> Bool { post("C") }

    /// ⌘ + `key`, down and up, at the HID tap.
    private func post(_ key: String) -> Bool {
        let src = CGEventSource(stateID: .combinedSessionState)
        let v = CGKeyCode(KeyCodes.code(for: key)!)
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
        var original: [PasteboardItem]? = kept
        if restore && kept == nil {
            original = pasteboard.completeSnapshot()
            if original == nil { log("paste: the clipboard holds data that can't be copied — it won't be put back after the paste") }
        }
        if case let .refused(cleared) = pasteboard.write(text, transient: restore) {
            log("paste: the clipboard refused the text\(cleared ? "" : " (nothing was changed)")")
            if cleared {
                if let original {                         // never lose the owner's clipboard to a refused write
                    log(pasteboard.restore(original) ? "paste: the previous clipboard was put back"
                                                     : "paste: could not put the previous clipboard back")
                }
                cancelRestore()
            }
            // Refused before clearing: nothing changed, so a pending restore of the owner's items still stands.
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
            if restore, pasteboard.write(text, transient: false) == .written { ours = pasteboard.changeCount }   // a normal entry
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

    /// GS-5 Retry clean-up: the text as a normal clipboard entry (clipboard managers keep it), no ⌘V and no restore.
    public func copy(_ text: String) throws(DictateError) {
        defer { afterDecision?() }
        // Review S1: what to put back if the write fails after clearing — the owner's items a pending restore still
        // holds (only while the pasteboard is still ours), else what is on it right now.
        let kept: [PasteboardItem]? = saved != nil && pasteboard.changeCount == ours ? saved : nil
        let original = kept ?? pasteboard.snapshot()
        if case let .refused(cleared) = pasteboard.write(text, transient: false) {
            log("copy: the clipboard refused the text\(cleared ? "" : " (nothing was changed)")")
            if cleared {
                log(pasteboard.restore(original) ? "copy: the previous clipboard was put back"
                                                 : "copy: could not put the previous clipboard back")
                cancelRestore()
            }
            throw .pasteFailed(detail: "the clipboard refused the text")
        }
        cancelRestore()                                   // a pending restore must not overwrite the cleaned text
        ours = pasteboard.changeCount
        log("copy: left on the clipboard (press ⌘V)")
    }

    /// Review W4: a restore still waiting (the last paste's 0.4 s) is done NOW — before somebody else (the edit's ⌘C
    /// read) snapshots the pasteboard, so the snapshot holds the owner's items, never our transient carrier.
    public func flushPendingRestore() {
        guard let task = pendingRestore else { return }
        task.cancel()
        pendingRestore = nil
        finishRestore(ours)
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
