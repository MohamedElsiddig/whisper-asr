// Whisper Dictate (macOS) — P8.1 item 4, #75-4 A (approved 10 Nov): the pill grown into the 360 pt answer card. Header
// (teal ? bubble · the understood line · meta · ×), the answer (13 pt, at most 8 lines, then it scrolls), the sources,
// the amber cloud note, and the buttons (Read aloud — disabled with its reason when no voice exists — · Open · Copy ↩).
// The confirm card (⚠ · the question · Cancel esc · Go ↩) and the choose card (rows with keys 1–3) are the same shape.
// The words come from DictateUI (AssistantCard); this file only lays them out. VoiceOver: a dialog labelled by its title.
import AppKit
import DictateCore
import DictateUI
import SwiftUI

struct AnswerCardView: View {
    let card: AssistantCard
    /// The drain line under the card (1 → 0 while its dwell runs).
    var drain: Double = 1
    var showDrain = true
    var onAction: (PillAction) -> Void = { _ in }
    var onDismiss: () -> Void = {}

    static let inset: CGFloat = 14
    static var textWidth: CGFloat { Theme.cardWidth - 2 * inset }
    static let bodyFont = NSFont.systemFont(ofSize: 13)

    /// The answer's height at the card's width (pt); past 8 lines it scrolls.
    static func bodyHeight(_ text: String) -> CGFloat {
        let s = NSAttributedString(string: text, attributes: [.font: bodyFont])
        let r = s.boundingRect(with: NSSize(width: textWidth, height: 10_000), options: [.usesLineFragmentOrigin, .usesFontLeading])
        return ceil(r.height)
    }

    static var maxBodyHeight: CGFloat {
        let line = bodyFont.ascender - bodyFont.descender + bodyFont.leading
        return ceil(line * CGFloat(AssistantRules.answerLines)) + 2
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            header
            if !card.body.isEmpty && card.quote { quoted } else if !card.body.isEmpty { answer }
            if !card.choices.isEmpty { choices }
            if !card.sources.isEmpty { sources }
            if let note = card.cloudNote { cloud(note) }
            if let n = card.note {
                Text(n).font(.system(size: 11)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            buttons
        }
        .padding(.horizontal, Self.inset)
        .padding(.top, 12)
        .padding(.bottom, 12)
        .frame(width: Theme.cardWidth, alignment: .leading)
        .background(
            RoundedRectangle(cornerRadius: Theme.cardRadius18, style: .continuous)
                .fill(Theme.hud.color)
                .shadow(color: .black.opacity(0.18), radius: 8, x: 0, y: 3))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius18, style: .continuous)
            .strokeBorder(Theme.hudRim.color, lineWidth: 1))
        .overlay(alignment: .bottomLeading) {
            if showDrain {
                Capsule(style: .circular).fill(Theme.drain.color)
                    .frame(width: max(0, (Theme.cardWidth - 40) * drain), height: 2)
                    .padding(.leading, 20).padding(.bottom, 3)
                    .accessibilityHidden(true)
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityAddTraits(.isModal)
        .accessibilityLabel(card.title)
    }

    var direction: LayoutDirection { card.rtl ? .rightToLeft : .leftToRight }
    /// P9 #79-15 (approved mockup): a note card keeps its header and note line left to right; only the quote follows the text.
    var chromeRTL: Bool { card.rtl && !card.quote }
    var chromeDirection: LayoutDirection { chromeRTL ? .rightToLeft : .leftToRight }

    var header: some View {
        HStack(alignment: .top, spacing: 10) {
            glyph.frame(width: 22, height: 22).padding(.top, 1)
            VStack(alignment: .leading, spacing: 2) {
                Text(card.title)
                    .font(.system(size: 13.5, weight: .semibold))
                    .foregroundStyle(.primary)
                    .lineLimit(2)
                    .multilineTextAlignment(chromeRTL ? .trailing : .leading)
                    .frame(maxWidth: .infinity, alignment: chromeRTL ? .trailing : .leading)
                    .fixedSize(horizontal: false, vertical: true)
                    .accessibilityAddTraits(.isHeader)
                if !card.meta.isEmpty {
                    Text(card.meta)
                        .font(.system(size: 11))
                        .foregroundStyle(.secondary)
                        .lineLimit(card.metaLines)
                        .truncationMode(card.metaLines > 1 ? .tail : .middle)
                        .fixedSize(horizontal: false, vertical: card.metaLines > 1)
                        .frame(maxWidth: .infinity, alignment: chromeRTL ? .trailing : .leading)
                }
            }
            Button(action: onDismiss) {
                Image(systemName: "xmark").font(.system(size: 10, weight: .bold)).foregroundStyle(.secondary)
                    .frame(width: 22, height: 22).contentShape(Circle())
            }
            .buttonStyle(.plain)
            .help("Close · esc")
            .accessibilityLabel("Close")
        }
    }

    @ViewBuilder var glyph: some View {
        switch card.glyph {
        case .ask:
            Image(systemName: "questionmark.bubble").font(.system(size: 16, weight: .medium))
                .foregroundStyle(Theme.assistantInk.color).accessibilityLabel("Assistant")
        case .warning:
            Image(systemName: "exclamationmark.triangle").font(.system(size: 15, weight: .medium))
                .foregroundStyle(Theme.warn.color).accessibilityLabel("Asks first")
        case .list:
            Image(systemName: "list.bullet").font(.system(size: 15, weight: .medium))
                .foregroundStyle(Theme.assistantInk.color).accessibilityLabel("Choose one")
        case .added:
            Image(systemName: "checkmark.bubble").font(.system(size: 16, weight: .medium))
                .foregroundStyle(Theme.assistantInk.color).accessibilityLabel("Added")
        case .problem:
            Image(systemName: "questionmark.bubble").font(.system(size: 16, weight: .medium))
                .foregroundStyle(Theme.stopRed.color).accessibilityLabel("Couldn't add")
        }
    }

    @ViewBuilder var answer: some View {
        let text = Text(card.body)
            .font(.system(size: 13))
            .foregroundStyle(.primary)
            .multilineTextAlignment(card.rtl ? .trailing : .leading)
            .frame(maxWidth: .infinity, alignment: card.rtl ? .trailing : .leading)
            .fixedSize(horizontal: false, vertical: true)
            .textSelection(.enabled)
            .environment(\.layoutDirection, direction)
        let h = Self.bodyHeight(card.body)
        if h > Self.maxBodyHeight {
            ScrollView(.vertical) { text.padding(.trailing, 4) }
                .frame(height: Self.maxBodyHeight)
                .accessibilityLabel(card.body)
        } else {
            text
        }
    }

    /// P9 #79-15: the body as a quote — a teal bar on the leading edge (the right one in Arabic).
    var quoted: some View {
        answer.padding(.leading, 10)
            .overlay(alignment: .leading) { Capsule(style: .circular).fill(Theme.assistantInk.color).frame(width: 3) }
            .environment(\.layoutDirection, direction)
    }

    var sources: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(card.sourcesLabel).font(.system(size: 11)).foregroundStyle(.secondary)
            VStack(alignment: chromeRTL ? .trailing : .leading, spacing: 3) {
                ForEach(Array(card.sources.enumerated()), id: \.offset) { _, s in
                    Button(action: { onAction(.openLink(s.path)) }) {
                        Text("\(s.label) ↗").font(.system(size: 11.5, weight: .medium)).foregroundStyle(Theme.link.color)
                            .lineLimit(1).truncationMode(.tail)
                    }
                    .buttonStyle(.plain)
                    .help("Open in the browser")
                    .accessibilityLabel("Source: \(s.label), opens in the browser")
                }
            }
            Spacer(minLength: 0)
        }
        .environment(\.layoutDirection, chromeDirection)
    }

    func cloud(_ note: String) -> some View {
        HStack(alignment: .top, spacing: 6) {
            Image(systemName: "cloud").font(.system(size: 10.5)).foregroundStyle(Theme.warn.color).padding(.top, 1)
            Text(note).font(.system(size: 11)).foregroundStyle(.primary)
                .fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 0)
        }
        .padding(.horizontal, 9).padding(.vertical, 7)
        .background(RoundedRectangle(cornerRadius: 8).fill(Theme.warnTint.color))
        .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.warnBorder.color, lineWidth: 1))
        .accessibilityElement(children: .combine)
    }

    var choices: some View {
        VStack(spacing: 2) {
            ForEach(card.choices, id: \.key) { c in
                Button(action: { onAction(.choose(c.key - 1)) }) {
                    HStack(spacing: 10) {
                        Text("\(c.key)").font(.system(size: 10.5, weight: .semibold).monospacedDigit())
                            .foregroundStyle(.secondary)
                            .frame(width: 18, height: 18)
                            .background(RoundedRectangle(cornerRadius: 4).strokeBorder(Theme.chipBorder.color, lineWidth: 1))
                        Text(c.title).font(.system(size: 12.5)).foregroundStyle(.primary).lineLimit(1)
                        Spacer(minLength: 6)
                        Text(c.meta).font(.system(size: 11)).foregroundStyle(.secondary).lineLimit(1)
                    }
                    .padding(.horizontal, 8).frame(height: 30)
                    .background(RoundedRectangle(cornerRadius: 8).fill(c.key == 1 ? Theme.chip.color : .clear))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .help("Pick \(c.title) (key \(c.key))")
                .accessibilityLabel("\(c.title), \(c.meta), key \(c.key)")
            }
        }
    }

    var buttons: some View {
        HStack(spacing: 8) {
            if let f = card.footer { Text(f).font(.system(size: 11)).foregroundStyle(.secondary) }
            Spacer(minLength: 0)
            ForEach(Array(card.buttons.enumerated()), id: \.offset) { _, b in button(b) }
        }
    }

    func button(_ b: AssistantCardButton) -> some View {
        // A disabled button keeps its tooltip (Read aloud says why), so it is not `.disabled` — its press does nothing.
        Button(action: { if b.enabled { onAction(b.action) } }) {
            HStack(spacing: 4) {
                Text(b.label).font(.system(size: 13, weight: .medium))
                if b.isDefault { Text("↩").font(.system(size: 11)).opacity(0.8) }
                if b.commandReturn { Text("⌘↩").font(.system(size: 10)).foregroundStyle(b.filled ? Color.white.opacity(0.8) : Color.secondary) }
                if b.escHint { Text("esc").font(.system(size: 10)).foregroundStyle(.secondary) }
            }
            .foregroundStyle(b.isDefault || b.filled ? Color.white : (b.enabled ? Color.primary : Color.secondary))
            .fixedSize()
            .padding(.horizontal, 12)
            .frame(height: 30)
            .background(Capsule(style: .circular).fill(b.isDefault || b.filled ? Theme.defaultButton.color : Theme.pillButton.color))
            .overlay(Capsule(style: .circular).strokeBorder(b.isDefault || b.filled ? .clear : Theme.hudRim.color, lineWidth: 1))
            .opacity(b.enabled ? 1 : 0.55)
            .contentShape(Capsule(style: .circular))
        }
        .buttonStyle(.plain)
        .fixedSize()
        .help(b.help)
        .accessibilityLabel(b.label)
        .accessibilityValue(b.enabled ? "" : "unavailable")
        .accessibilityHint(b.help)
    }
}
