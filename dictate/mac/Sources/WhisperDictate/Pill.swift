// Whisper Dictate (macOS) — #55b (approved 29 Oct): the recording pill (300 × 56) and the idle mic bubble
// (56 × 56, hold to dictate) in one non-activating NSPanel that never takes focus from the app you dictate into,
// joins every Space and floats over full-screen apps, bottom-centre of the screen with the pointer, 24 pt above
// the visible frame (clears the Dock on any side). The words come from DictateUI.PillContent; this file lays them
// out, keeps the timings (done/pasted/copied/errors dwell, hover pins), and wires Stop / × / Copy / Retry / Open.
import AppKit
import DictateCore
import DictateDevices
import DictateUI
import Observation
import SwiftUI

// MARK: views

/// The pill itself: [level slot] title / line 2 [action], the drain line under a result.
struct PillView: View {
    @Bindable var model: PillModel

    var body: some View {
        if let card = model.content.card {
            // #75-4 A: the pill grown into the 360 pt card (the panel is sized to it by the controller).
            AnswerCardView(card: card, drain: model.drain, onAction: { model.onAction($0) }, onDismiss: { model.onDismiss() })
                .padding(Theme.shadowRoom)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
        } else {
            pill
        }
    }

    @ViewBuilder var pill: some View {
        let c = model.content
        let height = CGFloat(c.height)
        // #76-1 A: one shape for both heights — at 56 pt it is today's capsule; at 94 pt it keeps the same 28 pt ends
        // and grows upward (the panel's bottom edge stays put, so the row, bars and stop button don't move).
        let shape = RoundedRectangle(cornerRadius: Theme.pillSize.height / 2, style: .circular)
        ZStack(alignment: .bottomLeading) {
            shape
                .fill(Theme.hud.color)
                .shadow(color: .black.opacity(0.18), radius: 8, x: 0, y: 3)
            shape.strokeBorder(Theme.hudRim.color, lineWidth: 1)
            VStack(spacing: 0) {
                if let p = c.preview { PreviewWords(preview: p) }
                row(c)
            }
            .frame(width: Theme.pillSize.width, height: height, alignment: .bottom)
            if let p = c.progress {
                // #58b: the clean-up's time budget (CLEANUP_TIMEOUT_SEC), purple, growing.
                Capsule(style: .circular)
                    .fill(c.assistant ? Theme.assistantInk.color : Theme.cleanupInk.color)
                    .frame(width: max(2, Theme.drainWidth * p), height: 2)
                    .padding(.leading, 20)
                    .padding(.bottom, 3)
                    .accessibilityHidden(true)
            } else if c.dwell != nil {
                Capsule(style: .circular)
                    .fill(Theme.drain.color)
                    .frame(width: max(0, Theme.drainWidth * model.drain), height: 2)
                    .padding(.leading, 20)
                    .padding(.bottom, 3)
                    .accessibilityHidden(true)
            }
        }
        .frame(width: Theme.pillSize.width, height: height)
        .help(c.tooltip ?? "")
        .padding(Theme.shadowRoom)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottom)
        .accessibilityElement(children: .contain)
    }

    /// Today's row: [level slot] title / line 2 [action]. Unchanged by the preview (the stop button and bars stay put).
    @ViewBuilder func row(_ c: PillContent) -> some View {
        HStack(spacing: 12) {
            if c.glyph != .none { slot(c) }
            VStack(alignment: .leading, spacing: 1) {
                Text(c.title)
                    .font(.system(size: 14, weight: .semibold).monospacedDigit())
                    .foregroundStyle(titleColor(c.tone))
                    .lineLimit(1)
                    .minimumScaleFactor(c.secondAction == .stopCall ? 0.85 : 1)   // #80-3: `24:13 · Mark 3 added` fits
                if !c.subtitle.isEmpty {
                    Text(c.subtitle)
                        .font(.system(size: 11.5))
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                        // QA B4: a device name shrinks a little before it is ever cut; GS-5 fix round: so does
                        // the clean-up line ("00:02 · gemma-4-26b", a server reason) next to its button.
                        .minimumScaleFactor(c.action == .stop ? 0.72 : 0.8)
                        .truncationMode(.tail)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .layoutPriority(-1)
            .accessibilityElement(children: .combine)
            Spacer(minLength: 4)
            if let a = c.action { action(a, compact: c.secondAction != nil, filled: a == c.filled) }
            if let a = c.secondAction { action(a, compact: true, filled: a == c.filled) }
            if c.dismissible {
                Button(action: { model.onDismiss() }) {
                    Image(systemName: "xmark").font(.system(size: 10, weight: .bold)).foregroundStyle(.secondary)
                        .frame(width: 22, height: 22).contentShape(Circle())
                }
                .buttonStyle(.plain)
                .help("Dismiss")
                .accessibilityLabel("Dismiss")
            }
        }
        .padding(.leading, c.glyph == .none ? 18 : 12)
        .padding(.trailing, c.action == .stop || c.secondAction != nil ? 10 : 14)
        .frame(width: Theme.pillSize.width, height: Theme.pillSize.height)
    }

    func titleColor(_ t: PillTone) -> Color {
        t == .error ? Theme.error.color : .primary
    }

    @ViewBuilder func slot(_ c: PillContent) -> some View {
        Group {
            if c.cancellable && model.hovering {
                Button(action: { model.onCancel() }) {
                    Image(systemName: "xmark")
                        .font(.system(size: 11, weight: .bold))
                        .foregroundStyle(.secondary)
                        .frame(width: Theme.cancelButton, height: Theme.cancelButton)
                        .background(Circle().fill(Theme.chip.color))
                        .overlay(Circle().strokeBorder(Theme.chipBorder.color, lineWidth: 1))
                }
                .buttonStyle(.plain)
                .help(PillContent.cancelTooltip)
                .accessibilityLabel("Cancel")
                .accessibilityHint("Discards the recording; nothing is typed. Shortcut: esc")
            } else {
                switch c.glyph {
                // #74: an edit take's bars are the text model's purple; translate stays blue, dictate neutral.
                case .bars: LevelBars(levels: model.levels, tint: c.translating ? Theme.translateBlue.color
                                                                     : c.cleaning ? Theme.cleanupInk.color
                                                                     : c.assistant ? Theme.assistantInk.color : .primary)
                case .quiet: QuietDots()
                case .spinner: Spinner(size: 18, tint: c.cleaning ? Theme.cleanupInk.color
                                                        : c.assistant ? Theme.assistantInk.color : .primary)
                case let .symbol(s):
                    Image(systemName: s.systemName)
                        .font(.system(size: 16, weight: .medium))
                        .foregroundStyle(s == .sparkle || s == .edit ? Theme.cleanupInk.color
                                         : s == .ask || s == .speaker ? Theme.assistantInk.color
                                         : s == .document ? Theme.ok.color : s == .warning ? Theme.warn.color : Color.primary)   // neutral: the words say what happened
                        .accessibilityLabel(Self.symbolLabel(s))
                case .none: EmptyView()
                case let .callLevels(you, others): CallLevels(you: you, others: others)
                }
            }
        }
        .frame(width: Theme.cancelButton, height: Theme.cancelButton)
    }

    /// `compact`: two buttons share the 300 pt pill (#74-3 `Replaced · [Original] [Result]`): 10 pt padding each.
    /// `filled`: P5 S4's one blue button (Fix, Call ended's Stop).
    @ViewBuilder func action(_ a: PillAction, compact: Bool = false, filled: Bool = false) -> some View {
        switch a {
        case _ where a == .stop || (a == .stopCall && !filled):
            let help = a == .stop ? "Stop and transcribe" : a.help
            Button(action: { model.onAction(a) }) {
                ZStack {
                    Circle().fill(Theme.stopRed.color)
                    RoundedRectangle(cornerRadius: 2.5).fill(.white).frame(width: 12, height: 12)
                }
                .frame(width: Theme.stopButton, height: Theme.stopButton)
            }
            .buttonStyle(.plain)
            .help(help)
            .accessibilityLabel(help)
        case .addMark:
            // #80-3 A: the 30 pt ⚑ Mark button.
            Button(action: { model.onAction(a) }) {
                Image(systemName: "flag").font(.system(size: 12, weight: .semibold)).foregroundStyle(.primary)
                    .frame(width: 30, height: 30)
                    .background(Circle().fill(Theme.pillButton.color))
                    .overlay(Circle().strokeBorder(Theme.hudRim.color, lineWidth: 1))
                    .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .help(a.help)
            .accessibilityLabel(a.help)
        default:
            Button(action: { model.onAction(a) }) {
                Text(a.label)
                    .font(.system(size: 13, weight: .medium))
                    .foregroundStyle(filled ? Color.white : Color.primary)
                    .fixedSize()
                    .padding(.horizontal, compact ? 10 : 14)
                    .frame(height: 30)
                    .background(Capsule(style: .circular).fill(filled ? Theme.defaultButton.color : Theme.pillButton.color))
                    .overlay(Capsule(style: .circular).strokeBorder(filled ? Color.clear : Theme.hudRim.color, lineWidth: 1))
                    .shadow(color: .black.opacity(0.06), radius: 1, y: 1)
                    .contentShape(Capsule(style: .circular))
            }
            .buttonStyle(.plain)
            .fixedSize()                      // QA B5: the whole bordered capsule, never squeezed by the text
            .help(Self.help(a))
            .accessibilityLabel(Self.help(a))
        }
    }

    static func help(_ a: PillAction) -> String { a.help }

    static func symbolLabel(_ s: PillSymbol) -> String {
        switch s {
        case .sparkle: return "Cleaned up"
        case .asSpoken: return "As spoken"
        case .info: return "Information"
        case .dictionary: return "Dictionary"
        case .edit: return "Edited"
        case .lock: return "Password field"
        case .ask: return "Assistant"
        case .speaker: return "Reading aloud"
        case .pause: return "Call ended"
        case .document: return "Transcript"
        case .warning: return "Problem"
        }
    }
}

/// #76-1 A: the preview's words above today's row — two 13 pt lines (17 pt line height), the tail kept with a leading
/// "…", settled words in the label colour, still-changing words in the secondary colour (≥ 4.5:1 on the pill), all in
/// the tertiary colour while paused or released. Arabic sets the paragraph right-to-left (the tail on the left edge).
/// VoiceOver reads the settled words only.
struct PreviewWords: View {
    let preview: PillPreview

    var body: some View {
        let p = preview
        let settled: HierarchicalShapeStyle = p.dimmed ? .tertiary : .primary
        let changing: HierarchicalShapeStyle = p.dimmed ? .tertiary : .secondary
        let gap = p.stable.isEmpty || p.tentative.isEmpty ? "" : " "
        return Text("\(Text(p.stable).foregroundStyle(settled))\(gap)\(Text(p.tentative).foregroundStyle(changing))")
            .font(.system(size: 13))
            .lineSpacing(1)
            .lineLimit(2)                               // the tail (PreviewRules) already fits two lines
            .multilineTextAlignment(.leading)
            .frame(maxWidth: .infinity, alignment: .leading)
            .environment(\.layoutDirection, p.direction == .rtl ? .rightToLeft : .leftToRight)
            .frame(height: 36, alignment: .bottomLeading)  // two 13 pt lines; the row's own top inset is the gap
            .padding(.horizontal, 18)
            .padding(.top, 2)
            .frame(width: Theme.pillSize.width, height: CGFloat(PillContent.previewHeight - PillContent.rowHeight),
                   alignment: .bottom)
            .accessibilityElement()
            .accessibilityLabel(p.spoken.isEmpty ? "Listening" : p.spoken)
            .accessibilityAddTraits(.updatesFrequently)
    }
}

/// The mockup's ring spinner: a faint full ring and a 1/4 arc in the label colour, turning (high contrast in
/// light and dark, unlike the system's small ProgressView on the HUD). TimelineView, so no @State is needed.
struct Spinner: View {
    var size: CGFloat = 18
    var tint: Color = .primary
    var body: some View {
        TimelineView(.animation) { t in
            let turn = t.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy: 0.9) / 0.9
            ZStack {
                Circle().stroke(tint.opacity(0.18), lineWidth: max(1.5, size * 0.11))
                Circle().trim(from: 0, to: 0.28)
                    .stroke(tint, style: StrokeStyle(lineWidth: max(1.5, size * 0.11), lineCap: .round))
                    .rotationEffect(.degrees(turn * 360))
            }
            .frame(width: size, height: size)
        }
        .accessibilityLabel("Working")
    }
}

/// Five Voice bars following the level (#55a mark, moving).
struct LevelBars: View {
    let levels: [Double]
    let tint: Color
    private static let shape: [CGFloat] = [0.38, 0.7, 1, 0.7, 0.38]

    var body: some View {
        HStack(alignment: .center, spacing: 3) {
            ForEach(0..<5, id: \.self) { i in
                let lvl = CGFloat(min(1, sqrt(max(0, levels[i])) * 3.2))
                Capsule(style: .circular)
                    .fill(tint)
                    .frame(width: 3, height: max(5, 22 * Self.shape[i] * (0.45 + 0.55 * lvl)))
            }
        }
        .frame(width: 30, height: 26)
        .accessibilityLabel("Microphone level")
    }
}

/// P5 S4 (#80-3 A): a call's two level meters — three dark bars for You (the mic), three blue for Others (the app).
struct CallLevels: View {
    let you: Double
    let others: Double
    private static let shape: [CGFloat] = [0.5, 1, 0.7]

    var body: some View {
        HStack(alignment: .center, spacing: 2.5) {
            ForEach(0..<6, id: \.self) { i in
                let lvl = CGFloat(min(1, sqrt(max(0, i < 3 ? you : others)) * 1.6))
                Capsule(style: .circular)
                    .fill(i < 3 ? Color.primary : Theme.translateBlue.color)
                    .frame(width: 2.5, height: max(4, 22 * Self.shape[i % 3] * (0.35 + 0.65 * lvl)))
            }
        }
        .frame(width: 30, height: 26)
        .accessibilityElement()
        .accessibilityLabel("You \(Int(you * 100)) percent, Others \(Int(others * 100)) percent")
    }
}

/// #45d: while the auto-stop counts, the bars become dots.
struct QuietDots: View {
    var body: some View {
        HStack(spacing: 3) {
            ForEach(0..<5, id: \.self) { _ in Circle().fill(.primary).frame(width: 3.5, height: 3.5) }
        }
        .frame(width: 30, height: 26)
        .accessibilityLabel("Quiet — stopping soon")
    }
}

/// The resting bubble: a 56 pt disc with the Voice bars mark. Press and hold to dictate, release to stop. AppKit,
/// so the press reaches it on the first click of a non-activating panel.
final class BubbleView: NSView {
    var onPress: () -> Void = {}
    var onRelease: () -> Void = {}
    private var down = false

    override var isFlipped: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    override init(frame: NSRect) {
        super.init(frame: frame)
        toolTip = PillContent.bubbleTooltip
        setAccessibilityElement(true)
        setAccessibilityRole(.button)
        setAccessibilityLabel("Hold to dictate")
    }

    required init?(coder: NSCoder) { fatalError("not used") }

    var disc: NSRect {
        NSRect(x: (bounds.width - Theme.bubbleSize) / 2, y: (bounds.height - Theme.bubbleSize) / 2,
               width: Theme.bubbleSize, height: Theme.bubbleSize)
    }

    override func draw(_ dirtyRect: NSRect) {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            let d = disc.insetBy(dx: 0.5, dy: 0.5)
            NSGraphicsContext.saveGraphicsState()
            let shadow = NSShadow()
            shadow.shadowColor = NSColor.black.withAlphaComponent(0.2)
            shadow.shadowBlurRadius = 8
            shadow.shadowOffset = NSSize(width: 0, height: -3)
            shadow.set()
            Theme.hud.setFill()
            NSBezierPath(ovalIn: d).fill()
            NSGraphicsContext.restoreGraphicsState()
            Theme.hudRim.setStroke()
            let rim = NSBezierPath(ovalIn: d)
            rim.lineWidth = 1
            rim.stroke()
            if down {
                Theme.chip.setFill()
                NSBezierPath(ovalIn: d).fill()
            }
            // The 18 pt Voice bars, centred, in the label colour.
            let glyph = NSRect(x: d.midX - 10, y: d.midY - 10, width: 20, height: 20)
            NSGraphicsContext.saveGraphicsState()
            let t = NSAffineTransform()
            t.translateX(by: glyph.minX, yBy: glyph.minY)
            t.scale(by: 20 / 18)
            t.concat()
            let p = NSBezierPath()
            for (x, y0, y1) in [(2.0, 7.5, 10.5), (5.5, 5, 13), (9, 2.5, 15.5), (12.5, 5, 13), (16, 7.5, 10.5)] {
                p.move(to: NSPoint(x: x, y: y0)); p.line(to: NSPoint(x: x, y: y1))
            }
            p.lineWidth = 1.75
            p.lineCapStyle = .round
            NSColor.labelColor.setStroke()
            p.stroke()
            NSGraphicsContext.restoreGraphicsState()
        }
    }

    override func hitTest(_ point: NSPoint) -> NSView? {
        let local = convert(point, from: superview)
        let dx = local.x - disc.midX, dy = local.y - disc.midY
        return dx * dx + dy * dy <= (Theme.bubbleSize / 2) * (Theme.bubbleSize / 2) ? self : nil
    }

    override func mouseDown(with event: NSEvent) {
        down = true
        needsDisplay = true
        onPress()
    }

    override func mouseUp(with event: NSEvent) {
        guard down else { return }
        down = false
        needsDisplay = true
        onRelease()
    }
}

/// Clicks reach the pill's buttons on the first click (the panel is never key).
final class FirstMouseHostingView<Content: View>: NSHostingView<Content> {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// Hover = mouse inside the pill itself (the shadow room does not count). The tracking area is rebuilt whenever
/// the panel is reshaped, and the pointer is re-read then (review C1): a panel that shrinks or hides under the
/// pointer never delivers mouseExited, so hover must not depend on it.
final class HoverView: NSView {
    var onHover: (Bool) -> Void = { _ in }
    var inner: NSRect { bounds.insetBy(dx: Theme.shadowRoom, dy: Theme.shadowRoom) }

    override func updateTrackingAreas() {
        super.updateTrackingAreas()
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: inner, options: [.mouseEnteredAndExited, .activeAlways],
                                       owner: self, userInfo: nil))
        recheck()
    }

    /// Hover from where the pointer is now.
    func recheck() {
        guard let window, window.isVisible else { onHover(false); return }
        let p = convert(window.mouseLocationOutsideOfEventStream, from: nil)
        onHover(inner.contains(p))
    }

    override func mouseEntered(with event: NSEvent) { onHover(true) }
    override func mouseExited(with event: NSEvent) { onHover(false) }
    override func hitTest(_ point: NSPoint) -> NSView? {
        let hit = super.hitTest(point)
        return hit === self ? nil : hit         // the transparent shadow room lets clicks through
    }
}

final class PillPanel: NSPanel {
    /// P8.1 item 4 (#75-4): the answer card takes the keys (↩ Copy / Go, esc, 1–3) while it shows — a non-activating
    /// key panel: the app you were in stays active and nothing is ever typed into it. Never key otherwise.
    var keyable = false
    override var canBecomeKey: Bool { keyable }
    override var canBecomeMain: Bool { false }

    init() {
        super.init(contentRect: NSRect(x: 0, y: 0, width: 100, height: 100), styleMask: [.borderless, .nonactivatingPanel],
                   backing: .buffered, defer: true)
        isFloatingPanel = true
        level = .statusBar
        collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .stationary, .ignoresCycle]
        hidesOnDeactivate = false
        isOpaque = false
        backgroundColor = .clear
        hasShadow = false
        isMovable = false
        isReleasedWhenClosed = false
        becomesKeyOnlyIfNeeded = true
        animationBehavior = .utilityWindow
        title = "Whisper Dictate"
    }
}

// MARK: controller

/// Follows the take: applies DictateUI.PillModel's shape to the one panel (pill while a take runs and for the
/// result's dwell, then the bubble when SHOW_MIC_BUBBLE is on, or nothing) and feeds it ticks and mouse events.
@MainActor final class PillController {
    let model = PillModel()
    private let take: TakeCoordinator
    private let app: DictateModel
    /// The microphone notice for the running take (from AudioRecorder.lastChoice / lastFallback).
    var micNotice: () -> (line: String, detail: String)? = { nil }
    private var panel: PillPanel? = nil
    private var host: FirstMouseHostingView<PillView>? = nil
    private var bubble: BubbleView? = nil
    private var hoverView: HoverView? = nil
    private var ticker: Timer? = nil
    private var dwellTimer: Timer? = nil
    private var phaseStarted = ProcessInfo.processInfo.systemUptime
    private var lastPhase: TakePhase = .idle
    /// #59a: the delay before a new take's pill shows (0.25 s for a single-key Hold take, else 0).
    var revealDelay: () -> Double = { 0 }
    private var revealTimer: Timer? = nil

    init(take: TakeCoordinator, app: DictateModel) {
        self.take = take
        self.app = app
        model.bubbleEnabled = app.config.showMicBubble
        model.onCancel = { [weak self] in _ = self?.take.cancel() }
        model.onDismiss = { [weak self] in
            guard let self else { return }
            // P5 S4: × on the call's `Upload failed` (the call stays in Calls Not Uploaded).
            if let c = self.model.call, self.model.content == c, !self.take.phase.isLive { self.callDismiss(); return }
            // GS-5: × on a running Retry clean-up drops it (the text stays as spoken).
            if self.take.cleanupRetrying { _ = self.take.cancelRetryCleanup() }
            // P8.1 item 3: × while editing drops the edit (the text stays as it is).
            if self.take.phase == .editing || self.take.phase == .reading { _ = self.take.cancelEdit(); return }
            // P8.1 item 4: × while the assistant works cancels the task; × on the card closes it (a waiting confirm is
            // declined, an unused answer reported dismissed).
            if self.take.phase == .asking { _ = self.take.cancelAssistant(); return }
            if case .answered = self.take.phase { self.stopDwell(); self.take.dismissAssistant(); return }
            self.stopDwell()
            self.apply(self.model.dismiss())
        }
    }

    // MARK: take

    func takeChanged() {
        let phase = take.phase
        if phase != lastPhase { phaseStarted = ProcessInfo.processInfo.systemUptime }
        let was = lastPhase
        lastPhase = phase
        apply(model.update(phase: phase, previous: was, content: PillContent.make(input()),
                           revealDelay: phase.isLive && !was.isLive ? revealDelay() : 0))
        if phase.isLive || assistantTicks { startTicker() } else { stopTicker() }
        if model.dwellLeft != nil { startDwell() } else { stopDwell() }
    }

    /// Read aloud's clock and a confirm / choose card's "expires in" count while they show.
    private var assistantTicks: Bool {
        take.speaking != nil || take.assistantShown == .confirm || take.assistantShown == .choose
    }

    func input() -> PillInput {
        var i = PillInput(phase: take.phase)
        i.mode = take.mode
        i.target = take.target
        i.language = take.takeSettings.language
        i.model = take.takeSettings.model
        i.elapsed = take.elapsed()
        i.quiet = take.quietElapsed()
        i.stopReason = take.stopReason
        i.text = take.last?.text ?? ""
        i.appURL = take.takeSettings.appURL
        i.credential = app.credential                        // P8.1 item 6: a refused key says "pair again"
        i.notRecorded = take.notRecorded                     // review W2: refused before the microphone started
        // GS-5
        i.cleanupStyle = take.cleanupApplies ? take.takeSettings.cleanupStyle : nil
        i.cleanupTimeout = Double(take.takeSettings.cleanupTimeoutSec)
        i.textModel = take.last?.cleanupModel ?? app.textModelName
        i.cleanupRetry = take.cleanupRetrying
        i.cleaned = take.last?.cleaned ?? false
        // P8.1 item 3
        i.selectionPreview = take.selectionPreview
        i.instruction = take.editInstruction
        i.editKey = app.editShortcut?.display ?? "the edit key"
        i.editTimeout = Double(take.takeSettings.editTimeoutSec)
        i.hasRejectedText = take.editRejectedText != nil
        i.instructionShortened = take.instructionShortened
        i.preview = take.preview                     // P8.1 item 5: the words so far (pill only)
        if take.mode == .edit { i.textModel = take.editModel ?? app.textModelName }
        if take.mode == .assistant {
            var a = AssistantPillInput()
            a.command = take.assistantCommand
            a.reply = take.assistantReply
            a.failure = take.assistantFailure
            a.speaking = take.speaking
            a.speakingPosition = take.speakingPosition
            a.canSpeak = take.canSpeakAnswer
            a.shownFor = max(0, ProcessInfo.processInfo.systemUptime - take.assistantShownAt)
            a.canRetry = take.canRetryAssistant
            i.assistant = a
            i.assistantKey = app.assistantShortcut?.display ?? "the assistant key"
        }
        i.phaseSeconds = ProcessInfo.processInfo.systemUptime - phaseStarted
        if take.phase == .listening, let n = micNotice() {
            i.micNotice = n.line
            i.micNoticeDetail = n.detail
        }
        return i
    }

    func level(_ rms: Double) { model.push(level: rms) }

    /// P5 S4: the call's pill (CallPill.make), nil = none; it shows at rest and waits under a live take.
    func call(_ c: PillContent?) { apply(model.setCall(c, busy: take.phase.isLive)) }
    var callDismiss: () -> Void = {}

    /// Owner B2 (A): "Settings changed · Retry the last take?" over the failed take's result.
    func offerRetry() {
        guard !take.phase.isLive else { return }
        apply(model.offer(.retryOffer))
        startDwell()
    }

    /// #72-4: a short message that is not a take state (`Copied · Mail 13:21`, 2 s). Never over a live take.
    func notice(_ c: PillContent) {
        guard !take.phase.isLive else { return }
        stopDwell()
        apply(model.offer(c))
        startDwell()
    }

    /// SHOW_MIC_BUBBLE changed: show or hide the bubble at rest (a running take or dwell is left alone).
    func configChanged() {
        model.bubbleEnabled = app.config.showMicBubble
        if !take.phase.isLive && model.dwellLeft == nil { apply(model.rest()) }
    }

    // MARK: panel

    private func ensurePanel() -> PillPanel {
        if let panel { return panel }
        let p = PillPanel()
        let container = HoverView(frame: .zero)
        container.onHover = { [weak self] inside in self?.model.hover(inside) }
        let h = FirstMouseHostingView(rootView: PillView(model: model))
        h.autoresizingMask = [.width, .height]
        let b = BubbleView(frame: .zero)
        b.autoresizingMask = [.width, .height]
        b.onPress = { [weak self] in self?.bubblePressed() }
        b.onRelease = { [weak self] in self?.bubbleReleased(buttonDown: false) }
        container.addSubview(h)
        container.addSubview(b)
        p.contentView = container
        panel = p
        host = h
        bubble = b
        hoverView = container
        return p
    }

    private func apply(_ change: PillModel.Change) {
        if case let .revealAfter(delay) = change {
            revealTimer?.invalidate()
            let t = Timer(timeInterval: delay, repeats: false) { [weak self] _ in
                MainActor.assumeIsolated {
                    guard let self else { return }
                    self.revealTimer = nil
                    self.apply(self.model.reveal(live: self.take.phase.isLive))
                }
            }
            RunLoop.main.add(t, forMode: .common)
            revealTimer = t
            return
        }
        guard case let .show(reposition) = change else { return }
        let shape = model.shape
        if shape == .hidden {
            panel?.orderOut(nil)
            return
        }
        let p = ensurePanel()
        // #76-1 A: the pill is 56 or 94 pt tall (the preview's words); the frame's bottom edge never moves.
        let size: NSSize
        switch shape {
        case .pill:
            size = NSSize(width: Theme.pillSize.width + 2 * Theme.shadowRoom, height: CGFloat(model.content.height) + 2 * Theme.shadowRoom)
        case .card:
            size = NSSize(width: Theme.cardWidth + 2 * Theme.shadowRoom, height: Self.cardHeight(model.content.card) + 2 * Theme.shadowRoom)
        default:
            size = NSSize(width: Theme.bubbleSize + 2 * Theme.shadowRoom, height: Theme.bubbleSize + 2 * Theme.shadowRoom)
        }
        host?.isHidden = shape != .pill && shape != .card
        bubble?.isHidden = shape != .bubble
        cardKeys(shape == .card || (shape == .pill && take.speaking != nil), panel: p)
        let frame = reposition || !p.isVisible ? Self.frame(size: size, on: Self.pointerScreen())
                                               : Self.frame(size: size, on: p.screen ?? Self.pointerScreen())
        if p.frame != frame {
            // Growing for the preview's words (or back) in place: 0.15 s, none with Reduce Motion (#76 spec §7).
            let grow = p.isVisible && !reposition && (shape == .pill || shape == .card) && p.frame.minY == frame.minY
                && p.frame.width == frame.width
            if grow && !NSWorkspace.shared.accessibilityDisplayShouldReduceMotion {
                NSAnimationContext.runAnimationGroup { ctx in
                    ctx.duration = 0.15
                    p.animator().setFrame(frame, display: true)
                }
            } else {
                p.setFrame(frame, display: true)
            }
            p.contentView?.subviews.forEach { $0.frame = p.contentView!.bounds }
        }
        if !p.isVisible { p.orderFrontRegardless() }
        focus.show(shape == .card ? model.content.card : nil)
        if focus.wantsKey(keyable: p.keyable), !p.isKeyWindow { p.makeKey() }
        hoverView?.updateTrackingAreas()                 // re-reads the pointer for the new shape
    }

    /// The card's height at 360 pt (measured from the view itself, so the panel always fits it).
    static func cardHeight(_ card: AssistantCard?) -> CGFloat {
        guard let card else { return Theme.pillSize.height }
        let h = NSHostingView(rootView: AnswerCardView(card: card)).fittingSize.height
        return max(Theme.pillSize.height, ceil(h))
    }

    // MARK: the card's keys (#75-4: ↩ = the default button, esc = close / cancel, 1–3 = choose) and click-away

    private var keyMonitor: Any? = nil
    private var clickMonitor: Any? = nil
    private var cardClickMonitor: Any? = nil
    /// Review W2: a click in another app gives the keyboard back (the card and Read aloud stay); a click on the card
    /// takes it again.
    private var focus = CardFocus()

    private func cardKeys(_ on: Bool, panel p: PillPanel) {
        p.keyable = on
        if on, keyMonitor == nil {
            keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] e in
                guard let self, self.panel?.keyable == true, e.window === self.panel else { return e }
                return self.cardKey(e) ? nil : e
            }
            // Review W2: a click in another app gives the keyboard back to it — the card stays (its 30 s still run) and
            // Read aloud keeps playing (our own clicks never reach a global monitor).
            clickMonitor = NSEvent.addGlobalMonitorForEvents(matching: [.leftMouseDown, .rightMouseDown]) { [weak self] _ in
                MainActor.assumeIsolated {
                    guard let self, let p = self.panel, p.keyable else { return }
                    self.focus.clickedElsewhere()
                    if p.isKeyWindow { p.resignKey() }
                }
            }
            // A click on the card takes the keys again (↩ / esc / 1–3).
            cardClickMonitor = NSEvent.addLocalMonitorForEvents(matching: [.leftMouseDown]) { [weak self] e in
                guard let self, let p = self.panel, p.keyable, e.window === p else { return e }
                self.focus.clickedCard()
                if !p.isKeyWindow { p.makeKey() }
                return e
            }
        } else if !on {
            if let m = keyMonitor { NSEvent.removeMonitor(m) }
            if let m = clickMonitor { NSEvent.removeMonitor(m) }
            if let m = cardClickMonitor { NSEvent.removeMonitor(m) }
            keyMonitor = nil
            clickMonitor = nil
            cardClickMonitor = nil
            if p.isKeyWindow { p.resignKey() }
        }
    }

    /// One key on the card; true = handled (swallowed).
    private func cardKey(_ e: NSEvent) -> Bool {
        if e.keyCode == 53, take.speaking != nil { _ = take.stopSpeaking(); return true }      // esc stops Read aloud
        guard let card = model.content.card else { return false }
        switch e.keyCode {
        case 53:                                                        // esc
            if card.kind != .answer { model.onAction(.confirmCancel); return true }
            model.onDismiss()
            return true
        case 36, 76:                                                    // return / enter
            // Review W1: ignored for 600 ms after the card shows; a documents / cloud Go needs ⌘Return.
            let shownFor = ProcessInfo.processInfo.systemUptime - take.assistantShownAt
            if let a = card.returnAction(shownFor: shownFor, command: e.modifierFlags.contains(.command)) { model.onAction(a) }
            return true
        case 18, 19, 20, 83, 84, 85:                                    // 1–3 (row and keypad)
            let n = [18: 1, 19: 2, 20: 3, 83: 1, 84: 2, 85: 3][Int(e.keyCode)] ?? 0
            if card.kind == .choose, card.choices.contains(where: { $0.key == n }) { model.onAction(.choose(n - 1)) }
            return true
        case 8 where e.modifierFlags.contains(.command):               // ⌘C copies the answer too
            if card.buttons.contains(where: { $0.action == .copyAnswer }) { model.onAction(.copyAnswer) }
            return true
        default:
            return false
        }
    }

    static func pointerScreen() -> NSScreen? {
        let at = NSEvent.mouseLocation
        return NSScreen.screens.first { NSMouseInRect(at, $0.frame, false) } ?? NSScreen.main
    }

    /// Placement A: bottom-centre of `screen`'s visible frame, `pillGap` above it (the shadow room hangs below).
    static func frame(size: NSSize, on screen: NSScreen?) -> NSRect {
        let vis = screen?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        return NSRect(x: (vis.midX - size.width / 2).rounded(), y: (vis.minY + Theme.pillGap - Theme.shadowRoom).rounded(),
                      width: size.width, height: size.height)
    }

    // MARK: timers

    private func startTicker() {
        guard ticker == nil else { return }
        let t = Timer(timeInterval: 0.1, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                // A release the bubble missed (the panel was reshaped under the pointer): the button is up.
                self.bubbleReleased(buttonDown: NSEvent.pressedMouseButtons & 1 != 0)
                if !self.take.phase.isLive && !self.assistantTicks { self.stopTicker() }
                self.apply(self.model.update(phase: self.take.phase, previous: self.lastPhase, content: PillContent.make(self.input())))
            }
        }
        RunLoop.main.add(t, forMode: .common)
        ticker = t
    }

    private func stopTicker() {
        ticker?.invalidate()
        ticker = nil
    }

    private func startDwell() {
        guard dwellTimer == nil else { return }
        let step = 0.05
        var steps = 0
        let t = Timer(timeInterval: step, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self else { return }
                // Review round 2 (S5): re-read the pointer every 0.5 s, so a mouseExited lost to a screen lock or
                // display sleep cannot pin the dwell (and the pill) forever.
                steps += 1
                if steps % 10 == 0 { self.hoverView?.recheck() }
                if self.model.tick(step) {
                    self.stopDwell()
                    // P8.1 item 4: the card's 30 s (or a confirm's 2:00) ran out — it closes like esc.
                    if case .answered = self.take.phase { self.take.dismissAssistant() }
                    self.apply(.show(reposition: true))
                }
            }
        }
        RunLoop.main.add(t, forMode: .common)
        dwellTimer = t
    }

    private func stopDwell() {
        dwellTimer?.invalidate()
        dwellTimer = nil
    }

    // MARK: bubble

    private func bubblePressed() {
        if model.bubblePressed() { take.pressed(.bubble(.dictate)) }
    }

    private func bubbleReleased(buttonDown: Bool) {
        if model.bubbleReleased(buttonDown: buttonDown) { take.released(.bubble(.dictate)) }
    }
}
