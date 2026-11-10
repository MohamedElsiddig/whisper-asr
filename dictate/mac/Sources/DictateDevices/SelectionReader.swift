// Whisper Dictate (macOS) — P8.1 item 3 (plan §2.2): read the selected text of the app in front, at the edit key's
// press, before the pill shows (the pill panel is non-activating, so focus stays in that app).
//   1. Secure first: secure event input on, or the focused element is a password field → nothing is read.
//   2. Accessibility: the system-wide focused element's selected text (0.25 s per element), whether it can be set
//      (read-only text is copied, never pasted), and the element itself for the "same selection?" check before the paste.
//      AXEnhancedUserInterface / AXManualAccessibility are never set on Chrome or Electron apps.
//   3. ⌘C fallback (EDIT_COPY_FALLBACK, default on): wait until no modifier is held (≤ 1.5 s; a ⌘C posted while ⌃⌥
//      are down arrives as ⌃⌥⌘C), snapshot the pasteboard, post ⌘C, wait ≤ 300 ms for it to change, take the string,
//      and put the owner's items back at once (only while the pasteboard is still the copy's).
// The selection is never logged (length and how it was read only) and never kept here beyond the element reference.
import AppKit
import ApplicationServices
import Carbon.HIToolbox
import DictateCore
import Foundation

/// An Accessibility element (or a test stand-in), carried across actors. Only ever read, never changed.
public final class ElementBox: @unchecked Sendable {
    public let value: AnyObject
    public init(_ value: AnyObject) { self.value = value }
}

/// What the focused element says.
public struct AXFocusRead: Sendable {
    public var secure: Bool
    public var text: String?
    /// `AXUIElementIsAttributeSettable(kAXSelectedTextAttribute)`; nil = the app didn't say.
    public var editable: Bool?
    public var element: ElementBox?

    public init(secure: Bool = false, text: String? = nil, editable: Bool? = nil, element: ElementBox? = nil) {
        self.secure = secure
        self.text = text
        self.editable = editable
        self.element = element
    }
}

/// The Accessibility side (blocking calls, run off the main actor). Tests inject a fake.
public protocol AccessibilitySelection: Sendable {
    func isTrusted() -> Bool
    /// Some app has secure event input on (a password field is focused somewhere).
    func secureEventInput() -> Bool
    func readFocused() -> AXFocusRead
    /// The element's selected text now (nil = no answer).
    func selectedText(of element: ElementBox) -> String?
}

public struct SystemAccessibilitySelection: AccessibilitySelection {
    public static let messagingTimeout: Float = 0.25

    public init() {}

    public func isTrusted() -> Bool { AXIsProcessTrusted() }

    public func secureEventInput() -> Bool { IsSecureEventInputEnabled() }

    public func readFocused() -> AXFocusRead {
        let system = AXUIElementCreateSystemWide()
        AXUIElementSetMessagingTimeout(system, Self.messagingTimeout)
        var focused: CFTypeRef?
        guard AXUIElementCopyAttributeValue(system, kAXFocusedUIElementAttribute as CFString, &focused) == .success,
              let focused, CFGetTypeID(focused) == AXUIElementGetTypeID() else { return AXFocusRead() }
        let element = focused as! AXUIElement
        AXUIElementSetMessagingTimeout(element, Self.messagingTimeout)
        var subrole: CFTypeRef?
        if AXUIElementCopyAttributeValue(element, kAXSubroleAttribute as CFString, &subrole) == .success,
           (subrole as? String) == (kAXSecureTextFieldSubrole as String) {
            return AXFocusRead(secure: true)
        }
        var settable = DarwinBoolean(false)
        let editable: Bool? = AXUIElementIsAttributeSettable(element, kAXSelectedTextAttribute as CFString, &settable) == .success
            ? settable.boolValue : nil
        return AXFocusRead(text: Self.selectedText(element), editable: editable, element: ElementBox(element))
    }

    public func selectedText(of element: ElementBox) -> String? {
        guard CFGetTypeID(element.value as CFTypeRef) == AXUIElementGetTypeID() else { return nil }
        return Self.selectedText(element.value as! AXUIElement)
    }

    static func selectedText(_ element: AXUIElement) -> String? {
        var text: CFTypeRef?
        guard AXUIElementCopyAttributeValue(element, kAXSelectedTextAttribute as CFString, &text) == .success else { return nil }
        return text as? String
    }
}

@MainActor public final class SelectionReader: SelectionSource {
    /// Poll step, the wait for the keys to be let go, and the wait for the ⌘C to land (plan §2.2).
    public static let step = 0.02
    public static let keysWait = 1.5
    public static let copyWait = 0.3
    /// ⌘ ⌃ ⌥ ⇧ (CGEventFlags).
    public static let modifierMask: UInt64 = CGEventFlags.maskCommand.rawValue | CGEventFlags.maskControl.rawValue
        | CGEventFlags.maskAlternate.rawValue | CGEventFlags.maskShift.rawValue

    private let ax: any AccessibilitySelection
    private let pasteboard: any Pasteboard
    private let poster: any KeyPoster
    private let flags: @MainActor () -> UInt64
    private let sleep: @Sendable (Double) async -> Void
    private let log: @Sendable (String) -> Void
    /// Seconds since the last key press or mouse click in the login session (CGEventSource; injectable).
    private let inputIdle: @MainActor () -> Double
    /// Monotonic seconds (when the ⌘C read finished).
    private let uptime: @MainActor () -> Double
    /// Called before the ⌘C read snapshots the clipboard (the session: the paster's pending restore is done first).
    public var beforeCopy: (@MainActor () -> Void)? = nil
    /// The element the AX read found the selection in (dropped when the take ends).
    public private(set) var kept: ElementBox? = nil
    /// When the ⌘C read finished (nil = no ⌘C read kept).
    public private(set) var copyReadAt: Double? = nil
    /// The ⌘C path's "no input since" check tolerates input this recent before the reference (the stop key itself).
    public static let quietGrace = 0.1
    /// The clipboard must stay unchanged this long after ⌘C before it is read (review W3: some apps write twice).
    public static let settle = 0.04

    public static let systemInputIdle: @MainActor () -> Double = {
        let types: [CGEventType] = [.keyDown, .leftMouseDown, .rightMouseDown, .otherMouseDown]
        return types.map { CGEventSource.secondsSinceLastEventType(.combinedSessionState, eventType: $0) }.min() ?? .infinity
    }

    public init(ax: any AccessibilitySelection = SystemAccessibilitySelection(), pasteboard: (any Pasteboard)? = nil,
                poster: (any KeyPoster)? = nil,
                flags: @escaping @MainActor () -> UInt64 = { CGEventSource.flagsState(.combinedSessionState).rawValue },
                sleep: @escaping @Sendable (Double) async -> Void = { try? await Task.sleep(nanoseconds: UInt64($0 * 1e9)) },
                inputIdle: @escaping @MainActor () -> Double = SelectionReader.systemInputIdle,
                uptime: @escaping @MainActor () -> Double = { ProcessInfo.processInfo.systemUptime },
                log: @escaping @Sendable (String) -> Void = { _ in }) {
        self.inputIdle = inputIdle
        self.uptime = uptime
        self.ax = ax
        self.pasteboard = pasteboard ?? SystemPasteboard()
        self.poster = poster ?? CGEventKeyPoster()
        self.flags = flags
        self.sleep = sleep
        self.log = log
    }

    public func read() async -> SelectionRead {
        let ax = self.ax
        guard ax.isTrusted() else { return .noAccess }
        if ax.secureEventInput() { return .secureInput }
        let f = await Task.detached(priority: .userInitiated) { ax.readFocused() }.value
        if f.secure { return .secure }
        guard let text = f.text, !EditRules.isEmptySelection(text) else {
            kept = nil
            return .empty
        }
        kept = f.element
        return .found(EditSelection(text: text, via: .ax, editable: f.editable))
    }

    public func readByCopy() async -> SelectionRead {
        guard ax.isTrusted() else { return .noAccess }
        if ax.secureEventInput() { return .secureInput }
        copyReadAt = nil
        var waited = 0.0
        while flags() & Self.modifierMask != 0 {
            if waited >= Self.keysWait {
                log("edit: the keys were still held after \(Self.keysWait) s — no ⌘C")
                return .keysHeld
            }
            await sleep(Self.step)
            waited += Self.step
        }
        beforeCopy?()
        let before = pasteboard.completeSnapshot()
        if before == nil { log("edit: the clipboard holds data that can't be copied — it won't be put back after ⌘C") }
        let start = pasteboard.changeCount
        guard poster.postCommandC() else {
            log("edit: could not create the ⌘C events")
            return .empty
        }
        waited = 0
        while pasteboard.changeCount == start && waited < Self.copyWait {
            await sleep(Self.step)
            waited += Self.step
        }
        guard pasteboard.changeCount != start else { return .empty }
        // Review W3: wait until the clipboard has been still for `settle` (bounded by what is left of copyWait).
        var last = pasteboard.changeCount
        var still = 0.0
        while still < Self.settle - 1e-9 && waited < Self.copyWait {
            await sleep(Self.step)
            waited += Self.step
            if pasteboard.changeCount != last { last = pasteboard.changeCount; still = 0 } else { still += Self.step }
        }
        let mine = pasteboard.changeCount
        let text = pasteboard.string
        // The owner's clipboard comes back at once — unless something else wrote to it meanwhile.
        if let before, pasteboard.changeCount == mine {
            log(pasteboard.restore(before) ? "edit: selection copied with ⌘C — the clipboard was put back"
                                           : "edit: selection copied with ⌘C — could not put the clipboard back")
        } else if before == nil {
            log("edit: selection copied with ⌘C — the earlier clipboard could not be kept, so it was not put back")
        } else {
            log("edit: the clipboard changed again after ⌘C — not putting it back")
        }
        kept = nil
        guard let text, !EditRules.isEmptySelection(text) else { return .empty }
        copyReadAt = uptime()
        return .found(EditSelection(text: text, via: .copy, editable: nil))
    }

    public func stillSelected(_ s: EditSelection, quietFor: Double) async -> Bool {
        if s.via == .copy {
            // Review W2: a ⌘C selection can't be re-read. Paste only when nothing was typed or clicked since the
            // later of the read and the stop (the stop key itself may be up to `quietGrace` older).
            let sinceRead = copyReadAt.map { max(0, uptime() - $0) } ?? quietFor
            let window = min(quietFor, sinceRead)
            let quiet = inputIdle() + Self.quietGrace >= window
            if !quiet { log("edit: a key or click since the ⌘C read — copying instead of pasting") }
            return quiet
        }
        guard let box = kept else { return false }
        let ax = self.ax
        let now = await Task.detached(priority: .userInitiated) { ax.selectedText(of: box) }.value
        return now == s.text
    }

    public func forget() {
        kept = nil
        copyReadAt = nil
    }
}
