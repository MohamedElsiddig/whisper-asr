// Whisper Dictate (macOS) — SwiftUI building blocks shared by Settings (55c D1) and the first-run window (55d):
// grouped rounded cards with inset hairlines, label + hint rows, chips, the brand tile, the permission rows.
// No @State anywhere (a macro the Command Line Tools cannot expand): view state lives in @Observable models.
import AppKit
import DictateCore
import DictateDevices
import DictateUI
import SwiftUI

/// A bold group heading over a rounded card (System Settings grouping).
struct SettingsGroup<Content: View>: View {
    var title: String?
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let title {
                Text(title).font(.system(size: 13, weight: .semibold)).padding(.leading, 4)
                    .accessibilityAddTraits(.isHeader)
            }
            VStack(spacing: 0) { content }
                .background(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).fill(Theme.card.color))
                .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous)
                    .strokeBorder(Theme.cardBorder.color, lineWidth: 1))
        }
    }
}

/// The inset hairline between two rows.
struct RowDivider: View {
    var body: some View { Rectangle().fill(Theme.separator.color).frame(height: 1).padding(.leading, 12) }
}

/// Title + hint on the left, the control on the right; an error line under it when there is one.
struct Row<Control: View>: View {
    var title: String
    var hint: String? = nil
    var error: String? = nil
    /// A neutral one-line note under the row (e.g. `Single keys work best as Hold to talk — mode changed.`).
    var note: String? = nil
    var dimmed = false
    @ViewBuilder var control: Control

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .center, spacing: 16) {
                VStack(alignment: .leading, spacing: 2) {
                    Text(title).font(.system(size: 13))
                    if let hint {
                        Text(hint).font(.system(size: 11)).foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
                .frame(minWidth: 180, alignment: .leading)
                .layoutPriority(1)
                Spacer(minLength: 8)
                control
            }
            if let error {
                Label(error, systemImage: "exclamationmark.triangle.fill")
                    .font(.system(size: 11)).foregroundStyle(Theme.error.color)
                    .accessibilityLabel("Not saved: \(error)")
            }
            if let note, error == nil {
                Label(note, systemImage: "info.circle")
                    .font(.system(size: 11)).foregroundStyle(.secondary)
            }
        }
        .opacity(dimmed ? 0.55 : 1)
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .frame(minHeight: Theme.rowMinHeight)
    }
}

/// A one-line note under a card (icon + text, optional button).
struct Footnote<Trailing: View>: View {
    var symbol: String
    var text: String
    @ViewBuilder var trailing: Trailing

    var body: some View {
        HStack(alignment: .center, spacing: 8) {
            Image(systemName: symbol).font(.system(size: 11)).foregroundStyle(.secondary).accessibilityHidden(true)
            Text(text).font(.system(size: 11)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            trailing
        }
        .padding(.horizontal, 6)
    }
}

/// The Voice bars mark on the brand tile (the app icon's art, any size).
struct BrandTile: View {
    var size: CGFloat = 56

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: size * 0.24, style: .continuous)
                .fill(LinearGradient(colors: [Theme.brandStart.color, Theme.brandEnd.color],
                                     startPoint: .topLeading, endPoint: .bottomTrailing))
            VoiceBars().stroke(.white, style: StrokeStyle(lineWidth: max(1.5, size * 0.055), lineCap: .round))
                .frame(width: size * 0.5, height: size * 0.5)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

/// The five bars of the brand glyph (Shell.tsx: M2 7v2 M5 5v6 M8 3v10 M11 5v6 M14 7v2 on a 16-unit box).
struct VoiceBars: Shape {
    func path(in r: CGRect) -> Path {
        var p = Path()
        let u = min(r.width, r.height) / 16
        for (x, y0, y1) in [(2.0, 7.0, 9.0), (5, 5, 11), (8, 3, 13), (11, 5, 11), (14, 7, 9)] {
            p.move(to: CGPoint(x: r.minX + x * u, y: r.minY + y0 * u))
            p.addLine(to: CGPoint(x: r.minX + x * u, y: r.minY + y1 * u))
        }
        return p
    }
}

/// A small coloured tile with a white SF Symbol (sidebar pages, permission rows).
struct SymbolTile: View {
    var symbol: String
    var color: NSColor
    var size: CGFloat = 20
    /// Set = a white tile with a hairline rim and the glyph in this colour (#80-5 Calendars, like Apple's icon).
    var ink: NSColor? = nil

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: size * 0.26, style: .continuous).fill(ink == nil ? color.color : .white)
                .overlay(RoundedRectangle(cornerRadius: size * 0.26, style: .continuous)
                    .strokeBorder(ink == nil ? Color.clear : Color.black.opacity(0.12), lineWidth: 1))
            Image(systemName: symbol).font(.system(size: size * 0.55, weight: .semibold)).foregroundStyle((ink ?? .white).color)
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }
}

@MainActor func toneColor(_ t: ChipTone) -> Color {
    switch t {
    case .ok: return Theme.ok.color
    case .warn: return Theme.warn.color
    case .error: return Theme.error.color
    case .neutral: return .primary
    case .accent: return Theme.cleanupInk.color
    }
}

/// One status chip; a click opens its page.
struct ChipView: View {
    var chip: StatusChip
    var open: (SettingsPage) -> Void

    var body: some View {
        Button(action: { open(chip.page) }) {
            HStack(spacing: 5) {
                switch chip.symbol {
                case .dot: Circle().fill(toneColor(chip.tone)).frame(width: 7, height: 7)
                case .check: Image(systemName: "checkmark").font(.system(size: 10, weight: .bold))
                case .warning: Image(systemName: "exclamationmark.triangle").font(.system(size: 10, weight: .semibold))
                case .sparkle: Image(systemName: "sparkles").font(.system(size: 10, weight: .semibold))
                case .none, .pencil, .ask: EmptyView()
                }
                if !chip.lead.isEmpty { Text(chip.lead).font(.system(size: 11.5, weight: .bold)).padding(.trailing, 2) }
                // #74-4: `⌃⌥E ✎ Edit selection` — the pencil sits between the key and the words.
                if chip.symbol == .pencil {
                    Image(systemName: "pencil.line").font(.system(size: 10, weight: .semibold)).accessibilityHidden(true)
                }
                // #75-5: `⌃⌥A ? Ask assistant` — the teal ? bubble between the key and the words.
                if chip.symbol == .ask {
                    Image(systemName: "questionmark.bubble").font(.system(size: 10, weight: .semibold))
                        .foregroundStyle(Theme.assistantInk.color).accessibilityHidden(true)
                }
                Text(chip.text).font(.system(size: 11.5, weight: chip.tone == .neutral ? .regular : .medium))
                    .lineLimit(1).fixedSize()
            }
            .fixedSize()
            .foregroundStyle(toneColor(chip.tone))
            .padding(.horizontal, 9)
            .frame(height: 22)
            .background(Capsule(style: .circular).fill(Theme.chip.color))
            .overlay(Capsule(style: .circular).strokeBorder(Theme.chipBorder.color, lineWidth: 1))
            .contentShape(Capsule(style: .circular))
        }
        .buttonStyle(.plain)
        .help("Open \(chip.page.title)")
        .accessibilityLabel("\(chip.lead) \(chip.text). Opens \(chip.page.title).")
    }
}

/// 55c D1: the status header on every Settings page.
struct StatusHeaderView: View {
    var header: StatusHeader
    var open: (SettingsPage) -> Void
    var test: () -> Void

    var body: some View {
        HStack(alignment: .center, spacing: 16) {
            BrandTile(size: 52)
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 10) {
                    Text("Whisper Dictate").font(.system(size: 16, weight: .bold)).fixedSize()
                    HStack(spacing: 5) {
                        Circle().fill(toneColor(header.stateTone)).frame(width: 7, height: 7)
                        Text(header.state).font(.system(size: 12, weight: .semibold)).lineLimit(1).fixedSize()
                    }
                    .foregroundStyle(toneColor(header.stateTone))
                    .accessibilityElement(children: .combine)
                }
                ForEach(Array(header.rows.enumerated()), id: \.offset) { _, row in
                    HStack(spacing: 6) { ForEach(row) { ChipView(chip: $0, open: open) } }
                }
            }
            Spacer(minLength: 8)
            // #77-6: `Test…` opens Settings → Server and runs its Test.
            Button("Test…", action: test).controlSize(.regular)
                .accessibilityLabel("Test the connection")
                .accessibilityHint("Opens Settings → Server and runs Test")
        }
        .padding(14)
        .background(RoundedRectangle(cornerRadius: Theme.headerRadius, style: .continuous).fill(Theme.card.color))
        .overlay(RoundedRectangle(cornerRadius: Theme.headerRadius, style: .continuous)
            .strokeBorder(Theme.cardBorder.color, lineWidth: 1))
    }
}

// MARK: 55d permission rows (first-run window and Settings → Permissions)

struct PermissionRowView: View {
    var row: PermissionRow
    var press: (PermissionButton) -> Void

    var body: some View {
        HStack(alignment: .center, spacing: 12) {
            SymbolTile(symbol: symbol, color: tile, size: 30, ink: row.kind == .calendars ? Theme.callsTile : nil)
            VStack(alignment: .leading, spacing: 2) {
                Text(row.title).font(.system(size: 13, weight: .medium))
                Text(LocalizedStringKey(row.why)).font(.system(size: 11)).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            Spacer(minLength: 8)
            status
            if let b = row.button {
                if row.prominent {
                    Button(b.title) { press(b) }.buttonStyle(.borderedProminent).disabled(!row.buttonEnabled)
                } else {
                    Button(b.title) { press(b) }.disabled(!row.buttonEnabled)
                }
            }
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
        .frame(minHeight: 58)
        .accessibilityElement(children: .contain)
    }

    var symbol: String {
        switch row.kind {
        case .microphone: return "mic.fill"
        case .accessibility: return "accessibility"
        case .inputMonitoring: return "keyboard"
        case .systemAudio: return "speaker.wave.2.fill"
        case .calendars: return "calendar"
        }
    }

    var tile: NSColor {
        switch row.kind {
        case .microphone: return Theme.micTile
        case .accessibility: return Theme.axTile
        case .inputMonitoring: return Theme.imTile
        case .systemAudio, .calendars: return Theme.callsTile
        }
    }

    @ViewBuilder var status: some View {
        HStack(spacing: 4) {
            switch row.status {
            case .allowed: Image(systemName: "checkmark").font(.system(size: 10, weight: .bold))
            case .notAllowed, .restart: Image(systemName: "exclamationmark.triangle").font(.system(size: 10, weight: .semibold))
            case .notAsked: Image(systemName: "circle").font(.system(size: 9, weight: .semibold))
            case .waiting: Spinner(size: 11)
            case .notNeeded, .askedAtFirstCall, .off: Image(systemName: "minus").font(.system(size: 10, weight: .semibold))
            case .othersSilent: Image(systemName: "exclamationmark.triangle").font(.system(size: 10, weight: .semibold))
            }
            Text(row.status.word).font(.system(size: 12, weight: .medium))
        }
        .foregroundStyle(statusColor)
        .fixedSize()
        .accessibilityElement(children: .combine)
        .accessibilityLabel("\(row.title): \(row.status.word)")
    }

    var statusColor: Color {
        switch row.status {
        case .allowed: return Theme.ok.color
        case .notAllowed: return row.kind == .microphone ? Theme.error.color : Theme.warn.color
        case .restart, .othersSilent: return Theme.warn.color
        case .notAsked, .waiting, .notNeeded, .askedAtFirstCall, .off: return .secondary
        }
    }
}

struct PermissionRowsCard: View {
    var content: PermissionsContent
    var press: (PermissionButton) -> Void
    /// #80-5: `For calls` draws `content.callRows` under its own heading.
    var title: String? = nil
    var calls = false

    var body: some View {
        SettingsGroup(title: title) {
            ForEach(Array((calls ? content.callRows : content.rows).enumerated()), id: \.element.id) { i, row in
                if i > 0 { RowDivider() }
                PermissionRowView(row: row, press: press)
            }
        }
    }
}

/// What a permission button does (shared by both windows).
@MainActor func perform(_ b: PermissionButton, _ actions: DictateActions) {
    switch b {
    case .allowMicrophone: actions.requestMicrophone()
    case .openMicrophoneSettings: actions.openPrivacy("Privacy_Microphone")
    case .openAccessibilitySettings: actions.openAccessibility()
    case .restart: actions.restart()
    case .allowInputMonitoring: actions.requestInputMonitoring()
    case .openSystemAudioSettings: actions.openPrivacy("Privacy_ScreenCapture")
    case .openCalendarsSettings: actions.openPrivacy("Privacy_Calendars")
    }
}

/// The on/off switch of every Settings row (review round 2): blue track with the knob right when on, a plain grey
/// track with the knob left when off — unambiguous in any window state (the system switch draws "on" grey and
/// knob-right in a window that is not key, which reads as off).
struct SettingsSwitch: ToggleStyle {
    func makeBody(configuration: Configuration) -> some View { SettingsSwitchBody(configuration: configuration) }
}

/// #76-2: a disabled switch keeps its knob where it is on a grey track (the row's sub line says why).
struct SettingsSwitchBody: View {
    let configuration: ToggleStyleConfiguration
    @Environment(\.isEnabled) private var enabled

    var body: some View {
        let on = configuration.isOn
        return Button(action: { configuration.isOn.toggle() }) {
            ZStack(alignment: on ? .trailing : .leading) {
                Capsule(style: .circular)
                    .fill(on && enabled ? Theme.selection.color : Theme.switchOff.color)
                    .overlay(Capsule(style: .circular).strokeBorder(on ? Color.clear : Theme.chipBorder.color, lineWidth: 1))
                    .frame(width: 38, height: 22)
                Circle()
                    .fill(Color.white)
                    .shadow(color: .black.opacity(0.25), radius: 1, y: 0.5)
                    .frame(width: 18, height: 18)
                    .padding(2)
            }
            .frame(width: 38, height: 22)
            .contentShape(Capsule(style: .circular))
        }
        .buttonStyle(.plain)
        .accessibilityAddTraits(.isToggle)
        .accessibilityValue(on ? "on" : "off")
    }
}

/// #58a's segmented choice: segments sized to their own words (macOS's segmented Picker gives every segment the
/// widest label's width, so "Only the translate key" pushed the control over the row's hint and out of the card —
/// owner, GS-5). One rounded track; the chosen segment is a raised white pill.
/// Keyboard (#59 round, review of GS-5): the CONTROL is the one focus stop — Tab lands on it once (Full Keyboard
/// Access on), ← / → change the choice (`SegmentedKeys`). The segments are plain views with a click gesture, not
/// buttons, so Tab never stops on each segment as well. VoiceOver sees one pop-up with a value (the representation).
struct SegmentedChoice<Value: Hashable>: View {
    var label: String
    var options: [(value: Value, title: String)]
    var selection: Value?
    var enabled = true
    /// Segments shown dimmed that can't be chosen, with `unavailableHelp` as their tooltip.
    var unavailable: Set<Value> = []
    var unavailableHelp = ""
    var choose: (Value) -> Void
    /// A parent's `.disabled` dims the control too (it already stops the clicks).
    @Environment(\.isEnabled) private var parentEnabled

    var body: some View {
        HStack(spacing: 2) {
            ForEach(Array(options.enumerated()), id: \.offset) { _, o in
                let on = o.value == selection
                let off = unavailable.contains(o.value)
                Text(o.title)
                    .font(.system(size: 12, weight: on ? .semibold : .regular))
                    .lineLimit(1)
                    .fixedSize()
                    .padding(.horizontal, 9)
                    .frame(height: 20)
                    .background(RoundedRectangle(cornerRadius: 5, style: .continuous)
                        .fill(on ? Theme.segmentOn.color : Color.clear)
                        .shadow(color: .black.opacity(on ? 0.12 : 0), radius: 1, y: 0.5))
                    .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous)
                        .strokeBorder(on ? Theme.chipBorder.color : Color.clear, lineWidth: 1))
                    .contentShape(Rectangle())
                    .opacity(off ? 0.4 : 1)
                    .help(off ? unavailableHelp : "")
                    .onTapGesture { if enabled, !on, !off { choose(o.value) } }
            }
        }
        .padding(2)
        .background(RoundedRectangle(cornerRadius: 7, style: .continuous).fill(Theme.segmentTrack.color))
        .overlay(RoundedRectangle(cornerRadius: 7, style: .continuous).strokeBorder(Theme.chipBorder.color, lineWidth: 1))
        .fixedSize()
        .focusable(enabled)
        .onMoveCommand { dir in
            guard enabled, dir == .left || dir == .right else { return }
            let at = options.firstIndex(where: { $0.value == selection })
            if let next = SegmentedKeys.next(from: at, count: options.count, forward: dir == .right), !unavailable.contains(options[next].value) {
                choose(options[next].value)
            }
        }
        .disabled(!enabled)
        .opacity(enabled && parentEnabled ? 1 : 0.5)
        .accessibilityRepresentation {
            Picker(label, selection: Binding<Int>(
                get: { options.firstIndex(where: { $0.value == selection }) ?? -1 },
                set: { i in if options.indices.contains(i), !unavailable.contains(options[i].value) { choose(options[i].value) } })) {
                ForEach(options.indices, id: \.self) { Text(options[$0].title).tag($0).disabled(unavailable.contains(options[$0].value))
                    .accessibilityHint(unavailable.contains(options[$0].value) ? unavailableHelp : "") }
            }
            .disabled(!enabled)
        }
    }
}

// MARK: #59 single key

/// #59 sub-row inside a Shortcuts card row: amber (Input Monitoring off, 🌐 setting) with a button that never
/// shrinks, text that wraps. Spec: margin 0 12 10, padding 8 10, radius 8, warn tint 7 % (dark 10 %), border 22 % (30 %).
struct WarningSubRow: View {
    var title: String
    var detail: String
    var button: String
    var action: () -> Void

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 12)).foregroundStyle(Theme.warn.color)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 1) {
                Text(title).font(.system(size: 12, weight: .semibold)).foregroundStyle(Theme.warn.color)
                Text(detail).font(.system(size: 11)).foregroundStyle(.secondary)
            }
            .fixedSize(horizontal: false, vertical: true)
            .layoutPriority(1)
            Spacer(minLength: 8)
            Button(button, action: action).fixedSize()
        }
        .padding(.vertical, 8)
        .padding(.horizontal, 10)
        .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Theme.warnTint.color))
        .overlay(RoundedRectangle(cornerRadius: 8, style: .continuous).strokeBorder(Theme.warnBorder.color, lineWidth: 1))
        .padding(.horizontal, 12)
        .padding(.bottom, 10)
        .accessibilityElement(children: .contain)
        .accessibilityLabel("Warning: \(title). \(detail)")
    }
}

/// 59c: `✓ macOS 🌐 key is set to Do Nothing · works on Apple keyboards` (11 pt secondary, ok tick).
struct OkLine: View {
    var text: String
    var body: some View {
        HStack(spacing: 5) {
            Image(systemName: "checkmark").font(.system(size: 10, weight: .bold)).foregroundStyle(Theme.ok.color)
                .accessibilityHidden(true)
            Text(text).font(.system(size: 11)).foregroundStyle(.secondary)
        }
    }
}

/// The NSView the ▾ menu pops up under.
final class MenuAnchorHolder {
    weak var view: NSView? = nil
    var targets: [MenuActionTarget] = []
}

struct MenuAnchor: NSViewRepresentable {
    let holder: MenuAnchorHolder
    func makeNSView(context: Context) -> NSView {
        let v = NSView(frame: .zero)
        holder.view = v
        return v
    }
    func updateNSView(_ nsView: NSView, context: Context) { holder.view = nsView }
}

@MainActor final class MenuActionTarget: NSObject {
    let run: () -> Void
    init(_ run: @escaping () -> Void) { self.run = run }
    @objc func fire() { run() }
}

/// 59a variant A: the 26 × 26 ▾ button right of a shortcut field; opens an NSMenu built from `ShortcutMenu`
/// (Record a Shortcut… · Single key: Right Command ⌘ · Fn / Globe 🌐 · Right Option ⌥ · Use Default ⌃⌥D). The key
/// column is drawn with a right tab stop, as the menu bar's items are. Reachable by Tab + Space; VoiceOver: "Shortcut
/// options", a menu button.
struct ShortcutOptionsButton: View {
    var name: TakeMode
    var items: [ShortcutMenu.Item]
    var perform: (ShortcutMenu.Action) -> Void
    let holder = MenuAnchorHolder()

    var body: some View {
        Button(action: popUp) {
            Image(systemName: "chevron.down").font(.system(size: 10, weight: .semibold))
                .frame(width: 26, height: 26)
                .background(RoundedRectangle(cornerRadius: 6).fill(Theme.card.color))
                .overlay(RoundedRectangle(cornerRadius: 6).strokeBorder(Theme.chipBorder.color, lineWidth: 1))
                .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .background(MenuAnchor(holder: holder))
        .help("Shortcut options")
        .accessibilityLabel("Shortcut options")
        .accessibilityHint("Opens a menu: record a shortcut, pick a single key, or use the default")
    }

    func popUp() {
        guard let anchor = holder.view else { return }
        let menu = NSMenu()
        menu.autoenablesItems = false
        holder.targets = []
        for item in items {
            switch item {
            case .separator:
                menu.addItem(.separator())
            case let .header(t):
                if #available(macOS 14.0, *) { menu.addItem(.sectionHeader(title: t)) }
                else { let h = NSMenuItem(title: t, action: nil, keyEquivalent: ""); h.isEnabled = false; menu.addItem(h) }
            case let .action(title, key, checked, enabled, action, voiceOver):
                let target = MenuActionTarget { perform(action) }
                holder.targets.append(target)
                let mi = NSMenuItem(title: title, action: #selector(MenuActionTarget.fire), keyEquivalent: "")
                mi.target = target
                mi.isEnabled = enabled
                mi.state = checked ? .on : .off
                if !key.isEmpty { mi.attributedTitle = MenuKeyColumn.title(title, key: key, enabled: enabled) }
                mi.setAccessibilityLabel(voiceOver)
                menu.addItem(mi)
            }
        }
        let y = anchor.isFlipped ? anchor.bounds.height + 4 : -4
        menu.popUp(positioning: nil, at: NSPoint(x: 0, y: y), in: anchor)
    }
}

/// A menu item title with text in the key-equivalent column (right tab stop; the system's secondary colour).
@MainActor enum MenuKeyColumn {
    static func title(_ text: String, key: String, enabled: Bool = true, width: CGFloat = 230) -> NSAttributedString {
        let tab = NSMutableParagraphStyle()
        tab.tabStops = [NSTextTab(textAlignment: .right, location: width)]
        let font = NSFont.menuFont(ofSize: 0)
        let t = NSMutableAttributedString(string: text, attributes: [
            .font: font, .paragraphStyle: tab,
            .foregroundColor: enabled ? NSColor.labelColor : NSColor.disabledControlTextColor])
        t.append(NSAttributedString(string: "\t" + key, attributes: [.font: font, .paragraphStyle: tab,
                                                                      .foregroundColor: NSColor.secondaryLabelColor]))
        return t
    }
}

/// #77: the one primary (blue, filled) button of a row or window — `Pair with a Code…`, `Pair`, `Review…`, `Trust This
/// Server`, `Keep Blocked`, `Pair Instead`. Drawn the same on screen and offscreen (the system's prominent style turns
/// grey in a window that is not key); white on the selection blue is ≥ 4.5:1 in both appearances.
struct PrimaryButtonStyle: ButtonStyle {
    @Environment(\.isEnabled) var enabled

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: 13))
            .foregroundStyle(enabled ? Color.white : Color.secondary.opacity(0.7))
            .padding(.horizontal, 9)
            .frame(minHeight: 22)
            // Disabled = the plain grey button, as the mockups draw `Continue` before Test passes.
            .background(RoundedRectangle(cornerRadius: 6, style: .continuous)
                .fill(enabled ? Theme.defaultButton.color.opacity(configuration.isPressed ? 0.8 : 1) : Theme.chip.color))
            .contentShape(Rectangle())
    }
}
