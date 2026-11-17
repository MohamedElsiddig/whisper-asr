// Whisper Dictate (macOS) — P5 S4, #80-1 A + #80-2 A (approved 11 Nov): `Record this call?`, a 340 pt panel under the
// menu-bar icon in the pill's style (18 pt corners, the HUD fill and rim): app glyph, title, `app · event` line, the
// reminder, the amber cloud line, ⋯ (Not This Call · Never for <app> · Calls Settings…), Not now, ● Record, and a 2 pt
// drain for the 30 s before it closes (= Not now). The first Record grows the same panel into the one-time notice.
// Return = Record on the prompt only (never on the notice: a stray Return can't acknowledge consent), esc = Not now. The words come from DictateUI.CallPromptContent.
import AppKit
import DictateCore
import DictateUI
import SwiftUI

struct CallPromptView: View {
    let content: CallPromptContent
    /// When the panel appeared (the drain counts 30 s from it).
    var shownAt = Date()
    var act: (CallAnswer) -> Void = { _ in }
    var acknowledge: () -> Void = {}
    var openSettings: () -> Void = {}

    static let width: CGFloat = 340

    var body: some View {
        let c = content
        VStack(alignment: .leading, spacing: 10) {
            HStack(alignment: .center, spacing: 10) {
                glyph
                VStack(alignment: .leading, spacing: 1) {
                    Text(c.title).font(.system(size: 14, weight: .semibold)).accessibilityAddTraits(.isHeader)
                    Text(c.line).font(.system(size: 11.5)).foregroundStyle(.secondary).lineLimit(1).truncationMode(.tail)
                }
                Spacer(minLength: 0)
            }
            if c.notice {
                Text(CallPromptContent.noticeTitle).font(.system(size: 12, weight: .semibold))
                Text(CallPromptContent.noticeBody).font(.system(size: 11.5)).fixedSize(horizontal: false, vertical: true)
                Text(CallPromptContent.noticeSmall).font(.system(size: 10.5)).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            } else {
                if let cloud = c.cloud {
                    HStack(alignment: .top, spacing: 6) {
                        Image(systemName: "cloud").font(.system(size: 10.5)).foregroundStyle(Theme.warn.color).padding(.top, 1)
                        Text(cloud).font(.system(size: 11)).fixedSize(horizontal: false, vertical: true)
                        Spacer(minLength: 0)
                    }
                    .padding(.horizontal, 9).padding(.vertical, 7)
                    .background(RoundedRectangle(cornerRadius: 8).fill(Theme.warnTint.color))
                    .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.warnBorder.color, lineWidth: 1))
                    .accessibilityElement(children: .combine)
                }
                Label(CallPromptContent.reminder, systemImage: "info.circle").font(.system(size: 11)).foregroundStyle(.secondary)
            }
            if let b = c.blocked {
                Label(b, systemImage: "exclamationmark.triangle").font(.system(size: 11)).foregroundStyle(Theme.warn.color)
            }
            buttons
        }
        .padding(14)
        .frame(width: Self.width, alignment: .leading)
        .background(RoundedRectangle(cornerRadius: Theme.cardRadius18, style: .continuous).fill(Theme.hud.color)
            .shadow(color: .black.opacity(0.18), radius: 8, x: 0, y: 3))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius18, style: .continuous).strokeBorder(Theme.hudRim.color, lineWidth: 1))
        .overlay(alignment: .bottomLeading) {
            if !c.notice {
                TimelineView(.periodic(from: shownAt, by: 0.25)) { t in
                    let left = max(0, 1 - t.date.timeIntervalSince(shownAt) / CallPromptContent.drainSeconds)
                    Capsule(style: .circular).fill(Theme.drain.color)
                        .frame(width: max(0, (Self.width - 40) * left), height: 2)
                }
                .padding(.leading, 20).padding(.bottom, 3)
                .accessibilityHidden(true)
            }
        }
        .padding(Theme.shadowRoom)
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isModal)
        .accessibilityLabel(c.title)
    }

    @ViewBuilder var glyph: some View {
        if let app = content.app {
            SymbolTile(symbol: app.isBrowser ? "globe" : "video", color: Theme.appTile(app.isBrowser ? "browsers" : app.id), size: 34)
        } else {
            BrandTile(size: 34)
        }
    }

    var buttons: some View {
        let c = content
        return HStack(spacing: 8) {
            Spacer(minLength: 0)
            if let never = c.never {
                Menu {
                    Button("Not This Call") { act(.notThisCall) }
                    Button(never) { act(.never) }
                    Divider()
                    Button("Calls Settings…") { openSettings() }
                } label: {
                    Text("⋯").font(.system(size: 13, weight: .semibold))
                }
                .menuStyle(.borderlessButton)
                .menuIndicator(.hidden)
                .fixedSize()
                .frame(width: 30, height: 30)
                .background(Circle().fill(Theme.pillButton.color))
                .overlay(Circle().strokeBorder(Theme.hudRim.color, lineWidth: 1))
                .accessibilityLabel("More options")
            }
            capsule(c.cancelTitle, filled: false) { act(.notNow) }
                .keyboardShortcut(.cancelAction)
            capsule("● " + c.recordTitle, filled: true) { c.notice ? acknowledge() : act(.record) }
                // The panel is key while you may be typing in the call app: no Return on the consent notice (review W3).
                .keyboardShortcut(c.notice ? nil : .defaultAction)
                .disabled(c.blocked != nil)
                .opacity(c.blocked != nil ? 0.55 : 1)
                .accessibilityLabel(c.recordTitle)
        }
    }

    func capsule(_ title: String, filled: Bool, _ press: @escaping () -> Void) -> some View {
        Button(action: press) {
            Text(title).font(.system(size: 13, weight: .medium))
                .foregroundStyle(filled ? Color.white : Color.primary)
                .fixedSize()
                .padding(.horizontal, 12)
                .frame(height: 30)
                .background(Capsule(style: .circular).fill(filled ? Theme.defaultButton.color : Theme.pillButton.color))
                .overlay(Capsule(style: .circular).strokeBorder(filled ? Color.clear : Theme.hudRim.color, lineWidth: 1))
                .contentShape(Capsule(style: .circular))
        }
        .buttonStyle(.plain)
        .fixedSize()
    }
}

/// Shows / hides the panel under the status item. Key (Return / esc reach it) but non-activating: the meeting app
/// stays the active app.
@MainActor final class CallPromptController {
    private var panel: PillPanel? = nil
    private var shown: CallPromptContent? = nil
    private var shownAt = Date()
    /// The status item button's frame on screen (the panel hangs under it).
    var anchor: () -> NSRect? = { nil }
    var actions: () -> DictateActions = { DictateActions() }

    func update(_ c: CallPromptContent?) {
        guard c != shown else { return }
        guard let c else {
            shown = nil
            panel?.orderOut(nil)
            return
        }
        if shown == nil { shownAt = Date() }
        shown = c
        let p = panel ?? PillPanel()
        panel = p
        p.keyable = true
        p.setAccessibilityLabel(c.title)
        let a = actions
        let view = CallPromptView(content: c, shownAt: shownAt,
                                  act: { a().promptAnswer($0) },
                                  acknowledge: { a().acknowledgeAndRecord() },
                                  openSettings: { a().openSettings(.calls) })
        let host = FirstMouseHostingView(rootView: view)
        p.contentView = host
        let size = host.fittingSize
        let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let at = anchor() ?? NSRect(x: screen.maxX - 200, y: screen.maxY, width: 24, height: 0)
        // Top edge just under the menu bar icon; the shadow room hangs around it. Kept on screen.
        let x = min(max(at.midX - size.width / 2, screen.minX), screen.maxX - size.width)
        p.setFrame(NSRect(x: x.rounded(), y: (at.minY - size.height + Theme.shadowRoom - 4).rounded(),
                          width: size.width, height: size.height), display: true)
        if !p.isVisible { p.orderFrontRegardless() }
        p.makeKey()
    }
}
