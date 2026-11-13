// Whisper Dictate (macOS) — #61a (approved 30 Oct): Settings → Clean up → Text model is a pop-up. Same card and
// place as #58a; the row's hint says it is app-wide; one status line under it with `Open Text model ↗` on the right.
// A pick saves at once (`PUT /api/textmodel`, through CleanupInfoLoader). The menu is grouped by source (variant A):
// LM Studio, Ollama (only when it answers), Built-in, Cloud (greyed, D3), Refresh List, More Options in Text model….
// Words and states come from DictateUI.TextModelPicker; this file only draws them.
import AppKit
import DictateCore
import DictateUI
import SwiftUI

struct TextModelRow: View {
    @Bindable var app: DictateModel
    static let popupWidth: CGFloat = 236

    var body: some View {
        let popup = app.textModelPopup
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .center, spacing: 16) {
                VStack(alignment: .leading, spacing: 2) {
                    Text("Text model").font(.system(size: 13))
                    Text("App-wide: console clean-up and translate use it too.")
                        .font(.system(size: 11)).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                .frame(minWidth: 180, alignment: .leading)
                .layoutPriority(1)
                Spacer(minLength: 8)
                TextModelPopUp(content: popup, entries: app.textModelMenu,
                               onOpen: { app.actions.textModelMenuOpened() },
                               onClose: { app.actions.textModelMenuClosed() },
                               onPick: { app.actions.setTextModel($0) },
                               onRefresh: { app.actions.refreshTextModels() },
                               onMore: { app.actions.openWording() })
                    .frame(width: Self.popupWidth)       // the tooltip is the NSPopUpButton's own (S6)
                    .accessibilityLabel(popup.accessibilityLabel)
            }
            TextModelStatusLine(line: app.textModelLine) { app.actions.openWording() }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .frame(minHeight: Theme.rowMinHeight)
    }
}

/// `● Loaded in LM Studio · 128K context                      Open Text model ↗`
struct TextModelStatusLine: View {
    var line: TextModelLine
    var openWording: () -> Void

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            icon.frame(width: 12).alignmentGuide(.firstTextBaseline) { $0[VerticalAlignment.center] + 4 }
            words
                .font(.system(size: 11))
                .foregroundStyle(tone)
                .lineLimit(2)
                .fixedSize(horizontal: false, vertical: true)
                .layoutPriority(1)
            Spacer(minLength: 8)
            Button("Open Text model ↗") { openWording() }.buttonStyle(.link).font(.system(size: 12)).fixedSize()
                .accessibilityLabel("Open Text model in Whisper ASR")
        }
        .accessibilityElement(children: .contain)
        .onChange(of: line.plain) { _, now in
            if line.live { AccessibilityNotification.Announcement(now).post() }
        }
    }

    @ViewBuilder var words: some View {
        if let since = line.loadingSince {
            TimelineView(.periodic(from: since, by: 1)) { ctx in
                let s = max(0, Int(ctx.date.timeIntervalSince(since)))
                Text("\(line.text) \(s) s\(line.after)").accessibilityLabel(line.plain)
            }
        } else if let bold = line.bold {
            Text("\(line.text)\(Text(bold).bold())\(line.after)")
        } else {
            Text(line.text)
        }
    }

    var tone: Color {
        switch line.tone {
        case .plain, .ok: return .secondary
        case .warn: return Theme.warn.color
        case .error: return Theme.error.color
        }
    }

    @ViewBuilder var icon: some View {
        switch line.icon {
        case .okDot: Circle().fill(Theme.ok.color).frame(width: 7, height: 7).accessibilityHidden(true)
        case .ring: Circle().strokeBorder(Color.secondary, lineWidth: 1.2).frame(width: 8, height: 8).accessibilityHidden(true)
        case .spinner: ProgressView().controlSize(.mini).scaleEffect(0.8).accessibilityHidden(true)
        case .tick: Image(systemName: "checkmark").font(.system(size: 10, weight: .bold)).foregroundStyle(Theme.ok.color)
            .accessibilityHidden(true)
        case .warn: Image(systemName: "exclamationmark.triangle").font(.system(size: 10))
            .foregroundStyle(line.tone == .warn ? Theme.warn.color : Color.secondary).accessibilityLabel("Warning")
        case .cross: Image(systemName: "xmark.circle").font(.system(size: 11)).foregroundStyle(Theme.error.color)
            .accessibilityLabel("Not saved")
        }
    }
}

/// An NSPopUpButton (pop-up semantics: the checked item opens over the button) whose closed face is drawn from
/// `content` (model id in mono, `Built-in` / `Ollama` / `Cloud` tag, amber ⚠), and whose menu is rebuilt from
/// `entries` — also while it is open, so `Looking for models…` turns into the list in place.
struct TextModelPopUp: NSViewRepresentable {
    var content: TextModelPopupContent
    var entries: [TextModelMenuEntry]
    var onOpen: () -> Void
    var onClose: () -> Void = {}
    var onPick: (TextModelChoice) -> Void
    var onRefresh: () -> Void
    var onMore: () -> Void

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> NSPopUpButton {
        let b = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: TextModelRow.popupWidth, height: 24), pullsDown: false)
        b.autoenablesItems = false
        b.menu?.delegate = context.coordinator
        if let cell = b.cell as? NSPopUpButtonCell {
            cell.usesItemFromMenu = false
            cell.lineBreakMode = .byTruncatingMiddle
        }
        b.setContentHuggingPriority(.defaultLow, for: .horizontal)
        b.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        return b
    }

    func updateNSView(_ b: NSPopUpButton, context: Context) {
        let c = context.coordinator
        c.parent = self
        if c.entries != entries {
            c.entries = entries
            c.rebuild(b)
        }
        b.isEnabled = content.enabled
        (b.cell as? NSPopUpButtonCell)?.menuItem = Self.face(content)
        b.toolTip = content.help
        b.setAccessibilityLabel(content.accessibilityLabel)
        b.needsDisplay = true
    }

    /// The closed button's face (never one of the menu's items: those carry the right-aligned sizes).
    static func face(_ c: TextModelPopupContent) -> NSMenuItem {
        let item = NSMenuItem(title: c.title, action: nil, keyEquivalent: "")
        let s = NSMutableAttributedString()
        let p = NSMutableParagraphStyle()
        p.lineBreakMode = .byTruncatingMiddle
        if c.placeholder {
            s.append(NSAttributedString(string: c.title, attributes: [.font: NSFont.systemFont(ofSize: 12),
                                                                     .foregroundColor: NSColor.secondaryLabelColor]))
        } else {
            // NSPopUpButtonCell ignores the paragraph's middle truncation: cut the id in the middle ourselves (the
            // full id is the tooltip and the menu row). ~27 mono characters fit the 236 pt button.
            let room = 27 - (c.tag.map { $0.count + 2 } ?? 0) - (c.warn ? 2 : 0)
            s.append(NSAttributedString(string: middleTruncated(c.title, room), attributes: [
                .font: NSFont.monospacedSystemFont(ofSize: 12, weight: .regular),
                .foregroundColor: c.warn ? Theme.warn : NSColor.labelColor]))
            if let tag = c.tag {
                s.append(NSAttributedString(string: "  \(tag)", attributes: [.font: NSFont.systemFont(ofSize: 11),
                                                                             .foregroundColor: NSColor.secondaryLabelColor]))
            }
        }
        s.addAttribute(.paragraphStyle, value: p, range: NSRange(location: 0, length: s.length))
        item.attributedTitle = s
        if c.warn {
            let img = NSImage(systemSymbolName: "exclamationmark.triangle", accessibilityDescription: "Warning")?
                .withSymbolConfiguration(.init(pointSize: 11, weight: .regular).applying(.init(paletteColors: [Theme.warn])))
            item.image = img
        }
        return item
    }

    /// `mlx-community/Qwen3.5-14B-Instruct-4bit-DWQ` → `mlx-communit…ct-4bit-DWQ`.
    static func middleTruncated(_ s: String, _ max: Int) -> String {
        guard s.count > max, max > 4 else { return s }
        let head = (max - 1) / 2, tail = max - 1 - head
        return String(s.prefix(head)) + "…" + String(s.suffix(tail))
    }

    @MainActor final class Coordinator: NSObject, NSMenuDelegate {
        var parent: TextModelPopUp? = nil
        var entries: [TextModelMenuEntry] = []
        static let metaTab: CGFloat = 330

        func menuWillOpen(_ menu: NSMenu) { parent?.onOpen() }
        func menuDidClose(_ menu: NSMenu) { parent?.onClose() }

        func rebuild(_ b: NSPopUpButton) {
            guard let menu = b.menu else { return }
            menu.removeAllItems()
            var checkedIndex: Int? = nil
            for e in entries {
                switch e {
                case let .header(title, detail, spinner):
                    let i = NSMenuItem(title: title, action: nil, keyEquivalent: "")
                    let s = NSMutableAttributedString(string: title, attributes: [
                        .font: NSFont.systemFont(ofSize: 11, weight: .semibold), .foregroundColor: NSColor.secondaryLabelColor])
                    let tail = detail + (spinner ? "  ⟳" : "")
                    if !tail.isEmpty {
                        s.append(NSAttributedString(string: " " + tail, attributes: [
                            .font: NSFont.systemFont(ofSize: 11), .foregroundColor: NSColor.secondaryLabelColor]))
                    }
                    i.attributedTitle = s
                    i.isEnabled = false
                    menu.addItem(i)
                case let .item(m):
                    let i = NSMenuItem(title: m.title, action: m.choice == nil ? nil : #selector(pick(_:)), keyEquivalent: "")
                    i.target = self
                    i.attributedTitle = Self.title(m)
                    i.isEnabled = m.enabled && m.choice != nil
                    i.state = m.checked ? .on : .off
                    i.representedObject = m.id
                    i.toolTip = m.title.count > 40 ? m.title : nil
                    i.setAccessibilityHelp(m.accessibilityHint)
                    if m.checked { checkedIndex = menu.numberOfItems }
                    menu.addItem(i)
                case .separator:
                    menu.addItem(.separator())
                case .refresh:
                    let i = NSMenuItem(title: "Refresh List", action: #selector(refresh(_:)), keyEquivalent: "")
                    i.target = self
                    menu.addItem(i)
                case .moreOptions:
                    let i = NSMenuItem(title: "More Options in Text model…", action: #selector(more(_:)), keyEquivalent: "")
                    i.target = self
                    menu.addItem(i)
                }
            }
            // Pop-up semantics: the checked model opens over the button; none checked (cloud, no model) → the top.
            if let checkedIndex { b.selectItem(at: checkedIndex) } else { b.select(nil) }
        }

        static func title(_ m: TextModelMenuItem) -> NSAttributedString {
            let p = NSMutableParagraphStyle()
            p.tabStops = [NSTextTab(textAlignment: .right, location: metaTab)]
            let dim = !m.enabled
            let s = NSMutableAttributedString(string: m.title, attributes: [
                .font: m.mono ? NSFont.monospacedSystemFont(ofSize: 13, weight: .regular) : NSFont.menuFont(ofSize: 13),
                .foregroundColor: dim ? NSColor.disabledControlTextColor : NSColor.labelColor])
            if m.loaded || !m.meta.isEmpty {
                s.append(NSAttributedString(string: "\t"))
                let meta: [NSAttributedString.Key: Any] = [.font: NSFont.systemFont(ofSize: 11),
                                                           .foregroundColor: NSColor.secondaryLabelColor]
                if m.loaded {
                    s.append(NSAttributedString(string: "● loaded", attributes: [.font: NSFont.systemFont(ofSize: 11),
                                                                               .foregroundColor: Theme.ok]))
                    if !m.meta.isEmpty { s.append(NSAttributedString(string: " · ", attributes: meta)) }
                }
                s.append(NSAttributedString(string: m.meta, attributes: meta))
            }
            s.addAttribute(.paragraphStyle, value: p, range: NSRange(location: 0, length: s.length))
            return s
        }

        @objc func pick(_ sender: NSMenuItem) {
            guard let id = sender.representedObject as? String,
                  let choice = entries.lazy.compactMap({ e -> TextModelMenuItem? in
                      if case let .item(m) = e { return m } else { return nil }
                  }).first(where: { $0.id == id })?.choice else { return }
            parent?.onPick(choice)
        }

        @objc func refresh(_ sender: NSMenuItem) { parent?.onRefresh() }
        @objc func more(_ sender: NSMenuItem) { parent?.onMore() }
    }
}
