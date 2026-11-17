// Whisper Dictate (macOS) — the pill panel's state, headless (#55b): which shape the one panel has (hidden, the
// 56 pt bubble, the 300 × 56 pill), the hover that turns the level slot into ×, the result's dwell (8 s, paused
// while hovered) and the bubble's hold. The app's PillController only applies `shape` to its NSPanel and feeds
// timer ticks and mouse events; every rule lives here and is tested (review C1: hover can never stick).
import DictateCore
import Foundation
import Observation

@MainActor @Observable public final class PillModel {
    /// `card`: P8.1 item 4 (#75-4 A) — the pill grown into the 360 pt answer / confirm / choose card.
    public enum Shape: Equatable, Sendable { case hidden, bubble, pill, card }

    public private(set) var shape: Shape = .hidden
    public var content = PillContent(title: "", subtitle: "")
    /// The last five levels (RMS 0…1), newest last, for the bars.
    public var levels: [Double] = Array(repeating: 0, count: 5)
    /// Mouse inside the pill. Only ever true while the shape is `.pill`; any reshape clears it.
    public var hovering = false
    /// 1 → 0 while the dwell runs (the thin line under a result).
    public var drain: Double = 1
    /// Seconds of dwell left (nil = none running).
    @ObservationIgnored public private(set) var dwellLeft: Double? = nil
    @ObservationIgnored private var dwellTotal: Double = 0
    /// SHOW_MIC_BUBBLE: the shape at rest.
    @ObservationIgnored public var bubbleEnabled = true
    /// The bubble is held down (a take it started stops on release).
    @ObservationIgnored public private(set) var bubbleHeld = false
    @ObservationIgnored public var onAction: (PillAction) -> Void = { _ in }
    @ObservationIgnored public var onCancel: () -> Void = {}
    @ObservationIgnored public var onDismiss: () -> Void = {}
    /// P5 S4 (#80-3 A): the call's pill (recording … upload failed). It wins at rest: shown whenever no take is live or
    /// dwelling, under a take while one runs. nil = no call.
    @ObservationIgnored public private(set) var call: PillContent? = nil

    public init() {}

    public func push(level rms: Double) {
        levels.removeFirst()
        levels.append(rms)
    }

    /// What the panel must do after a take change.
    public enum Change: Equatable, Sendable {
        /// Show `shape`; `reposition` = move to the screen with the pointer (a new take, or back to rest).
        case show(reposition: Bool)
        /// #59a: a single-key Hold take started — call `reveal()` after this many seconds (a combo or a too-short
        /// hold drops the take before that, and the pill never appears).
        case revealAfter(Double)
        case none
    }

    /// A single-key Hold take is listening and its pill is not shown yet.
    @ObservationIgnored public private(set) var revealPending = false

    /// The reveal delay ran out: show the pill if the take is still live.
    @discardableResult
    public func reveal(live: Bool) -> Change {
        guard revealPending else { return .none }
        revealPending = false
        guard live else { return .none }
        set(.pill)
        return .show(reposition: true)
    }

    /// The take changed (or ticked while live). `content` is `PillContent.make` of the take now.
    @discardableResult
    public func update(phase: TakePhase, previous: TakePhase, content c: PillContent, revealDelay: Double = 0) -> Change {
        // #76-1 A: the preview's words grow the pill upward (56 → 94 pt) and back: the panel must be resized in place.
        let resized = c.height != content.height || c.card != content.card
        if c != content { content = c }
        if phase.isLive {
            dwellLeft = nil
            if !previous.isLive && revealDelay > 0 && shape != .pill {
                revealPending = true
                return .revealAfter(revealDelay)
            }
            // Still waiting while listening; anything after listening (transcribing) shows it at once.
            if revealPending {
                if phase == .listening { return .none }
                revealPending = false
                set(.pill)
                return .show(reposition: true)
            }
            let start = !previous.isLive || shape != .pill
            set(.pill)
            return start ? .show(reposition: true) : resized ? .show(reposition: false) : .none
        }
        let wasPending = revealPending
        revealPending = false
        if let dwell = c.dwell, phase.isTerminal {
            if previous != phase || dwellLeft == nil {
                dwellTotal = dwell
                dwellLeft = dwell
                drain = 1
            }
            let target: Shape = c.card != nil ? .card : .pill
            let changed = shape != target || resized
            set(target)
            return changed ? .show(reposition: false) : .none
        }
        // Cancelled or settled: straight back to rest.
        if wasPending {
            // The single-key take was dropped before its pill showed: nothing to put back (no flash, no reposition).
            dwellLeft = nil
            return .none
        }
        dwellLeft = nil
        return rest()
    }

    /// Show a message that is not a take state (owner B2: the "Settings changed · Retry" offer), with its dwell.
    @discardableResult
    public func offer(_ c: PillContent) -> Change {
        content = c
        dwellTotal = c.dwell ?? PillContent.pasteHide
        dwellLeft = dwellTotal
        drain = 1
        let changed = shape != .pill
        set(.pill)
        return .show(reposition: changed)
    }

    /// The × on a dismissible pill.
    @discardableResult
    public func dismiss() -> Change { rest() }

    /// Back to the resting shape (the call's pill, else the bubble, or nothing).
    @discardableResult
    public func rest() -> Change {
        dwellLeft = nil
        if let call {
            let moved = shape != .pill
            if content != call { content = call }
            set(.pill)
            return .show(reposition: moved)
        }
        set(bubbleEnabled ? .bubble : .hidden)
        return .show(reposition: true)
    }

    /// The call's pill changed (`busy` = a take is live: it keeps the panel; the call shows when it ends).
    @discardableResult
    public func setCall(_ c: PillContent?, busy: Bool) -> Change {
        guard c != call else { return .none }
        let had = call != nil
        call = c
        guard !busy, dwellLeft == nil, !revealPending, c != nil || had else { return .none }
        return rest()
    }

    /// The mouse entered or left the pill (also: recomputed from the pointer when the panel is reshaped).
    public func hover(_ inside: Bool) {
        let h = inside && (shape == .pill || shape == .card)
        // #75-4: the answer card hides 30 s after the LAST hover — leaving it starts the count again.
        if hovering && !h && content.resetsDwellOnHover, dwellLeft != nil {
            dwellLeft = dwellTotal
            drain = 1
        }
        if h != hovering { hovering = h }
    }

    /// One dwell step; true when the dwell ran out (the shape is back at rest). Hover pins it (#45).
    public func tick(_ dt: Double) -> Bool {
        guard let left = dwellLeft else { return false }
        if hovering || content.pinned { return false }
        let next = left - dt
        drain = max(0, next / max(dwellTotal, 0.001))
        if next <= 0 {
            rest()
            return true
        }
        dwellLeft = next
        return false
    }

    /// The bubble was pressed: true = start a hold take (only from the bubble shape).
    public func bubblePressed() -> Bool {
        guard shape == .bubble, !bubbleHeld else { return false }
        bubbleHeld = true
        return true
    }

    /// The bubble's mouse-up (or a missed one, `buttonDown == false` on a tick): true = release the hold take.
    public func bubbleReleased(buttonDown: Bool = false) -> Bool {
        guard bubbleHeld, !buttonDown else { return false }
        bubbleHeld = false
        return true
    }

    private func set(_ s: Shape) {
        if s != shape {
            shape = s
            hovering = false          // a new shape starts un-hovered; the panel re-reads the pointer
        }
    }
}
