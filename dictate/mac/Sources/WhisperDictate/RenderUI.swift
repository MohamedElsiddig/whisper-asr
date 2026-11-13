// `--render-ui <dir>`: the G1-S3 windows drawn offscreen from sample data, light and dark, 2×, for the design
// review against the approved #55/#58 mockups. Views are rendered with NSView.cacheDisplay in windows that are never
// ordered on screen: no screen recording, no status item, no hot key, no TCC prompt, nothing written outside
// <dir> (the sample dictate.conf lives in a temp directory). All transcripts and devices here are [sample] data.
// The real NSMenu cannot be drawn offscreen, so the menu sheet is a facsimile laid out from DictateUI.MenuContent
// (the same words and states the real menu shows).
import AppKit
import DictateCore
import DictateDevices
import DictateUI
import SwiftUI

@MainActor enum RenderUI {
    static let sampleText = "[sample] Moving the review to Thursday at ten, and Sara will send the agenda."

    static func run(dir: String) throws -> [String] {
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let tmp = NSTemporaryDirectory() + "whisper-dictate-render-\(getpid())"
        try FileManager.default.createDirectory(atPath: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: tmp) }
        var sample = DictateConfig()
        sample.password = "sample-password"
        try sample.save(path: tmp + "/dictate.conf")

        var written: [String] = []
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            func out(_ base: String) -> String { "\(dir)/\(base)-\(name).png" }
            try write(IconSheet(), appearance, out("55a-icons")); written.append(out("55a-icons"))
            try write(MenuSheet(), appearance, out("55a-menu")); written.append(out("55a-menu"))
            try write(PillSheet(), appearance, out("55b-pill")); written.append(out("55b-pill"))
            for page in SettingsPage.allCases {
                let m = model(tmp: tmp)
                m.page = page
                let editor = ShortcutEditor()
                let view = SettingsRoot(app: m, s: m.settings, editor: editor)
                    .frame(width: Theme.settingsSize.width, height: page == .cleanup ? 820 : 700)
                let base = "55c-settings-\(page.rawValue)"
                try write(view, appearance, out(base)); written.append(out(base))
            }
            // Round 3: a switch in its OFF state (Launch at login off), next to the on state of the General page.
            do {
                let m = model(tmp: tmp)
                m.page = .general
                m.settings.launchAtLogin = false
                let view = SettingsRoot(app: m, s: m.settings, editor: ShortcutEditor())
                    .frame(width: Theme.settingsSize.width, height: 700)
                try write(view, appearance, out("55c-settings-general-switch-off"))
                written.append(out("55c-settings-general-switch-off"))
            }
            for (state, setup) in permissionStates {
                let m = model(tmp: tmp)
                setup(m)
                try write(PermissionsWindowView(app: m), appearance, out("55d-permissions-\(state)"))
                written.append(out("55d-permissions-\(state)"))
            }
        }
        return written
    }

    /// GS-5 (#58 built): the clean-up pill states, the menu while cleaning up, and every Settings page at the
    /// window's minimum size (840 × 480, what the owner sees first) and in full (the scrolled content), light + dark.
    static func runP58(dir: String) throws -> [String] {
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let tmp = NSTemporaryDirectory() + "whisper-dictate-render58-\(getpid())"
        try FileManager.default.createDirectory(atPath: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: tmp) }
        var on = DictateConfig()
        on.password = "sample-password"
        on.cleanup = .on
        try on.save(path: tmp + "/dictate.conf")
        var off = on
        off.cleanup = .off
        try off.save(path: tmp + "/dictate-off.conf")

        func sample(_ path: String = tmp + "/dictate.conf", hold: Bool = false) -> DictateModel {
            let m = model(tmp: tmp, path: path)
            m.textModel = .ready(model: "gemma-4-26b-a4b-qat", source: "LM Studio")
            m.gpuPolicy = .smart
            if hold { m.shortcuts = ShortcutsState().with(mode: .hold) }
            return m
        }
        let minSize = NSSize(width: Theme.settingsSize.width, height: 480)
        var written: [String] = []
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            func out(_ base: String) -> String { "\(dir)/\(base)-\(name).png" }
            func settings(_ m: DictateModel, _ base: String, height: CGFloat) throws {
                let view = SettingsRoot(app: m, s: m.settings, editor: ShortcutEditor())
                    .frame(width: minSize.width, height: height)
                try write(view, appearance, out(base)); written.append(out(base))
            }
            try write(CleanupPillSheet(), appearance, out("58b-pill")); written.append(out("58b-pill"))
            try write(CleanupMenuSheet(), appearance, out("58b-menu")); written.append(out("58b-menu"))
            for page in SettingsPage.allCases {
                let m = sample()
                m.page = page
                try settings(m, "58a-min-\(page.rawValue)", height: minSize.height)
                let full = sample()
                full.page = page
                try settings(full, "58a-full-\(page.rawValue)", height: page == .cleanup ? 860 : 720)
            }
            let states: [(String, (DictateModel) -> Void)] = [
                ("off", { _ in }),
                ("no-model", { $0.textModel = .noModel(reason: "No model selected.") }),
                ("cloud", { $0.textModel = .cloud }),
                ("app-offline", { $0.textModel = .unknown("the app didn't answer"); $0.gpuPolicy = nil }),
            ]
            for (state, setup) in states {
                let m = sample(state == "off" ? tmp + "/dictate-off.conf" : tmp + "/dictate.conf")
                m.page = .cleanup
                setup(m)
                try settings(m, "58a-cleanup-\(state)", height: 860)
            }
            // Owner bug (GS-5): Settings follows the live shortcut mode — Hold to talk in the picker, hint and chip.
            let hold = sample(hold: true)
            hold.page = .shortcuts
            try settings(hold, "58-shortcuts-hold", height: minSize.height)
        }
        return written
    }

    /// The sample model: connected, ⌃⌥D / ⌃⌥T, Accessibility missing (as the mockup's header), two sample mics.
    static func model(tmp: String, path: String? = nil) -> DictateModel {
        let m = DictateModel(settings: SettingsModel(path: path ?? tmp + "/dictate.conf"))
        m.config = m.settings.saved
        m.connection = .connected(model: "large-v3-turbo", milliseconds: 96)
        m.permissions = PermissionSnapshot(microphone: .granted, accessibility: false, postEvent: false)
        m.chordStatuses = [
            ChordStatus(name: "dictate", chord: "Ctrl+Alt+D", display: "⌃⌥D", registered: true, status: 0, message: ""),
            ChordStatus(name: "translate", chord: "Ctrl+Alt+T", display: "⌃⌥T", registered: true, status: 0, message: ""),
        ]
        m.devices = [InputDevice(id: 1, uid: "BuiltInMicrophoneDevice", name: "MacBook Pro Microphone", isDefault: true, transport: 0x626C746E),
                     InputDevice(id: 2, uid: "usb-sample", name: "[sample] USB Microphone", isDefault: false, transport: 0x75736220)]
        m.version = "0.1.0"
        m.lastText = sampleText
        return m
    }

    static let permissionStates: [(String, (DictateModel) -> Void)] = [
        ("1-fresh", { $0.permissions = PermissionSnapshot(microphone: .notDetermined, accessibility: false, postEvent: false) }),
        ("2-waiting", { $0.permissions = PermissionSnapshot(microphone: .granted, accessibility: false, postEvent: false)
                        $0.waitingForAccessibility = true }),
        ("3-done", { $0.permissions = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: true) }),
        ("4-mic-denied", { $0.permissions = PermissionSnapshot(microphone: .denied, accessibility: true, postEvent: true) }),
        ("5-restart", { $0.permissions = PermissionSnapshot(microphone: .granted, accessibility: true, postEvent: false)
                        $0.needsRestart = true }),
    ]

    static func write<V: View>(_ view: V, _ appearance: NSAppearance.Name, _ path: String) throws {
        let host = NSHostingView(rootView: view)
        let size = host.fittingSize
        let w = KeyRenderWindow(contentRect: NSRect(origin: .zero, size: size), styleMask: [.borderless], backing: .buffered, defer: false)
        w.appearance = NSAppearance(named: appearance)
        w.colorSpace = .sRGB
        w.contentView = host
        host.frame = NSRect(origin: .zero, size: size)
        host.layoutSubtreeIfNeeded()
        RunLoop.main.run(until: Date().addingTimeInterval(0.15))
        host.layoutSubtreeIfNeeded()
        guard let rep = host.bitmapImageRepForCachingDisplay(in: host.bounds) else { throw AppIconError(description: "no bitmap for \(path)") }
        host.cacheDisplay(in: host.bounds, to: rep)
        guard let png = rep.representation(using: .png, properties: [:]) else { throw AppIconError(description: "no png for \(path)") }
        try png.write(to: URL(fileURLWithPath: path))
    }
}

/// Drawn as the key window (switches and the default button in their active colours, as on screen).
private final class KeyRenderWindow: NSWindow {
    override var isKeyWindow: Bool { true }
    override var isMainWindow: Bool { true }
    override var canBecomeKey: Bool { true }
}

// MARK: sheets

private struct Caption: View {
    var title: String
    var note: String = ""
    var body: some View {
        HStack(spacing: 4) {
            Text(title).font(.system(size: 11, weight: .semibold))
            if !note.isEmpty { Text("· " + note).font(.system(size: 11)).foregroundStyle(.secondary) }
        }
    }
}

private struct Backdrop: View {
    @Environment(\.colorScheme) var scheme
    var body: some View {
        LinearGradient(colors: scheme == .dark ? [Theme.rgb(0x1E2A4A).color, Theme.rgb(0x3A2638).color]
                                               : [Theme.rgb(0xBFD0F2).color, Theme.rgb(0xF0D6C6).color],
                       startPoint: .topLeading, endPoint: .bottomTrailing)
    }
}

private struct SheetTitle: View {
    var tag: String
    var title: String
    var note: String
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(spacing: 8) {
                Text(tag).font(.system(size: 12, weight: .bold)).padding(.horizontal, 6).padding(.vertical, 2)
                    .overlay(RoundedRectangle(cornerRadius: 5).strokeBorder(Theme.link.color, lineWidth: 1))
                    .foregroundStyle(Theme.link.color)
                Text(title).font(.system(size: 16, weight: .bold))
            }
            Text(note).font(.system(size: 11.5)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// #55a: the seven template icons, as the menu bar tints them (black on light, white on dark), 18 pt and 4×.
private struct IconSheet: View {
    @Environment(\.colorScheme) var scheme
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            SheetTitle(tag: "55a", title: "Menu-bar icons — BUILT (drawn by the app from the bars SVGs)",
                       note: "Template images: macOS tints them, so each state is a shape. Left: 18 pt as in the menu bar; right: 4×.")
            ForEach(StatusIcon.allCases, id: \.rawValue) { icon in
                HStack(spacing: 18) {
                    Text(icon.rawValue.capitalized).font(.system(size: 12, weight: .semibold)).frame(width: 110, alignment: .leading)
                    Text(icon.kind.accessibilityLabel).font(.system(size: 11)).foregroundStyle(.secondary).frame(width: 250, alignment: .leading)
                    HStack(spacing: 12) {
                        Image(systemName: "wifi").font(.system(size: 13))
                        Image(nsImage: icon.image).renderingMode(.template).foregroundStyle(scheme == .dark ? .white : .black)
                        Text("10:42").font(.system(size: 13, weight: .medium))
                    }
                    .padding(.horizontal, 10).frame(height: 26)
                    .background(RoundedRectangle(cornerRadius: 6).fill(scheme == .dark ? Theme.rgb(0x1C1C2E).color : Theme.rgb(0xE8ECF5).color))
                    Image(nsImage: icon.image).renderingMode(.template).resizable().interpolation(.high)
                        .foregroundStyle(scheme == .dark ? .white : .black).frame(width: 72, height: 72)
                        .padding(4).background(RoundedRectangle(cornerRadius: 8).strokeBorder(Theme.separator.color))
                }
            }
        }
        .padding(24)
        .frame(width: 720, alignment: .leading)
        .background(Theme.windowBackground.color)
    }
}

/// #55a menus (facsimile of the NSMenu, from MenuContent): idle, recording, no app connection, plus the mode submenu.
private struct MenuSheet: View {
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            SheetTitle(tag: "55a", title: "The menu — BUILT (facsimile from MenuContent)",
                       note: "macOS draws the real NSMenu (it cannot be captured offscreen); these boxes lay out the exact items, words, shortcuts and enabled states the app sets.")
            HStack(alignment: .top, spacing: 18) {
                menu("Idle", idle)
                menu("Recording", recording)
                menu("No app connection", offline)
            }
            HStack(alignment: .top, spacing: 18) {
                menu("Transcribing", transcribing)
                menu("After a failed take (audio kept)", failed)
                VStack(alignment: .leading, spacing: 6) {
                    Caption(title: "Shortcut Mode ›")
                    MenuBox(rows: [.item("Press to Start and Stop", "", true, true), .item("Hold to Talk", "", true, false)])
                }
            }
        }
        .padding(24)
        .frame(width: 1060, alignment: .leading)
        .background(Backdrop())
    }

    func menu(_ title: String, _ c: MenuContent) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Caption(title: title)
            MenuBox(rows: MenuBox.rows(c, dictate: "⌃⌥D", translate: "⌃⌥T"))
        }
    }

    static func input(_ phase: TakePhase) -> MenuContent.Input {
        var i = MenuContent.Input()
        i.phase = phase
        i.lastText = RenderUI.sampleText
        i.connection = .connected(model: "large-v3-turbo", milliseconds: 96)
        i.elapsed = 12
        return i
    }
    var idle: MenuContent { MenuContent.make(Self.input(.idle)) }
    var recording: MenuContent { MenuContent.make(Self.input(.listening)) }
    var transcribing: MenuContent { MenuContent.make(Self.input(.transcribing)) }
    var failed: MenuContent {
        var i = Self.input(.failed(.wrongPassword(configPath: "")))
        i.canRetry = true
        return MenuContent.make(i)
    }
    var offline: MenuContent {
        var i = Self.input(.idle)
        i.connection = .unreachable
        return MenuContent.make(i)
    }
}

struct MenuBox: View {
    enum R: Hashable {
        case header(String)
        case offline(String, String)
        /// #77-12: the remote block (● red / amber or ⊘) and the line under the header.
        case alert(String, Bool, String, String)
        case serverLine(String)
        case item(String, String, Bool, Bool)     // title, key, enabled, checked
        case small(String)
        case sep
        case sub(String)
        case subValue(String, String)             // #59f: `Shortcut Mode   Hold to Talk ›`
    }
    var rows: [R]

    static func rows(_ c: MenuContent, dictate: String, translate: String) -> [R] {
        var r: [R] = []
        let block = StatusMenu.block(c)
        if let h = c.header, block == nil {
            r.append(.header(h))
            if let l = c.serverLine { r.append(.serverLine(l)) }
        }
        if let b = block { r += [.alert(b.glyph, b.red, b.title, b.detail), .item(b.action, "", true, false)] }
        r.append(.sep)
        r.append(.item(c.dictate.title, dictate, c.dictate.enabled, false))
        if c.showCancel { r.append(.item("Cancel", "esc", true, false)) }
        r.append(.item(c.translate.title, translate, c.translate.enabled, false))
        r.append(.sep)
        if c.showRetry { r.append(.item("Retry Last Take", "", true, false)) }
        if c.lastQuote != nil { r.append(.item("Copy Last Transcript", "", true, false)) }
        r.append(.sub(RecentDictationsMenu.title))         // #72-4 (replaces the "Last transcript" quote)
        if c.showShortcutMode { r += [.sep, .sub("Shortcut Mode")] }
        if let rs = c.restart { r += [.sep, .item(rs.title, "", rs.enabled, false)] }
        r += [.sep, .item(c.consoleTitle, "", true, false), .item("Settings…", "⌘,", true, false), .sep,
              .item("Quit Whisper Dictate", "⌘Q", true, false)]
        return r
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(rows.enumerated()), id: \.offset) { _, row in
                switch row {
                case let .header(t): Text(t).font(.system(size: 13)).foregroundStyle(.secondary).padding(.horizontal, 14).frame(height: 24)
                case let .alert(g, red, t, d):
                    VStack(alignment: .leading, spacing: 1) {
                        HStack(spacing: 5) {
                            if g == "⊘" { Text("⊘").font(.system(size: 12, weight: .bold)).foregroundStyle(Color.red) }
                            else { Circle().fill(red ? Color.red : Color.orange).frame(width: 7, height: 7) }
                            Text(t).font(.system(size: 13))
                        }
                        Text(d).font(.system(size: 11)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                    }.padding(.horizontal, 14).padding(.vertical, 3)
                case let .serverLine(t):
                    Text(t).font(.system(size: 11)).foregroundStyle(.secondary).padding(.horizontal, 14).padding(.bottom, 3)
                case let .offline(t, d):
                    VStack(alignment: .leading, spacing: 1) {
                        HStack(spacing: 5) { Circle().fill(Color.red).frame(width: 7, height: 7); Text(t).font(.system(size: 13)) }
                        Text(d).font(.system(size: 11)).foregroundStyle(.secondary)
                    }.padding(.horizontal, 14).padding(.vertical, 3)
                case let .item(t, k, en, check):
                    HStack {
                        Text(check ? "✓" : "").font(.system(size: 12)).frame(width: 10)
                        Text(t).font(.system(size: 13)).lineLimit(1)
                        Spacer(minLength: 24)
                        Text(k).font(.system(size: 13)).foregroundStyle(.secondary)
                    }
                    .foregroundStyle(en ? Color.primary : Color.secondary.opacity(0.7))
                    .padding(.leading, 4).padding(.trailing, 14).frame(height: 24)
                case let .small(t): Text(t).font(.system(size: 11, weight: .semibold)).foregroundStyle(.secondary).padding(.horizontal, 14).frame(height: 20)
                case .sep: Rectangle().fill(Theme.separator.color).frame(height: 1).padding(.horizontal, 10).padding(.vertical, 5)
                case let .sub(t):
                    HStack { Text(t).font(.system(size: 13)); Spacer(); Text("›").foregroundStyle(.secondary) }
                        .padding(.horizontal, 14).frame(height: 24)
                case let .subValue(t, v):
                    HStack { Text(t).font(.system(size: 13)); Spacer(); Text("\(v) ›").font(.system(size: 13)).foregroundStyle(.secondary) }
                        .padding(.horizontal, 14).frame(height: 24)
                }
            }
        }
        .padding(.vertical, 6)
        .frame(width: 320)
        .background(RoundedRectangle(cornerRadius: 10).fill(Theme.card.color.opacity(0.96)))
        .overlay(RoundedRectangle(cornerRadius: 10).strokeBorder(Theme.cardBorder.color))
        .shadow(color: .black.opacity(0.2), radius: 10, y: 4)
    }
}

/// #55b: every pill state with the approved copy, the hover cancel, the unplugged-mic notice, and the bubble.
private struct PillSheet: View {
    struct Case { var title: String; var note: String; var input: PillInput; var hover = false; var levels: [Double] = [0.02, 0.05, 0.09, 0.05, 0.03]
        var content: PillContent? = nil }

    static var cases: [Case] {
        func i(_ p: TakePhase, _ f: (inout PillInput) -> Void = { _ in }) -> PillInput {
            var x = PillInput(phase: p)
            x.elapsed = 12
            x.text = RenderUI.sampleText
            f(&x)
            return x
        }
        return [
            Case(title: "Listening", note: "Dictate · Arabic", input: i(.listening) { $0.language = "ar" }),
            Case(title: "Listening · translate", note: "", input: i(.listening) { $0.mode = .translate; $0.elapsed = 7 }),
            Case(title: "Quiet countdown", note: "#45d", input: i(.listening) { $0.elapsed = 15; $0.quiet = 1.2 }),
            Case(title: "Hover → cancel", note: "× · tooltip Cancel · esc", input: i(.listening), hover: true),
            Case(title: "Microphone unplugged", note: "first 4 s of the take", input: i(.listening) { $0.elapsed = 1; $0.micNotice = "Using MacBook Pro Microphone" }),
            Case(title: "Transcribing", note: "", input: i(.transcribing) { $0.elapsed = 7.8 }),
            Case(title: "Auto-stopped", note: "#45d", input: i(.transcribing) { $0.elapsed = 3.2; $0.stopReason = .silence }),
            Case(title: "Translating", note: "non-English target", input: i(.translating) { $0.mode = .translate; $0.target = "ar" }),
            Case(title: "Done · pasted", note: "8 s · tooltip", input: i(.pasted)),
            Case(title: "Copied", note: "no Accessibility · 8 s", input: i(.copied)),
            Case(title: "Nothing heard", note: "Retry = a new take", input: i(.failed(.noSpeech)) { $0.elapsed = 0.4 }),
            Case(title: "App unreachable", note: "Retry re-sends", input: i(.failed(.unreachable(appURL: "", detail: "")))),
            Case(title: "Wrong password", note: "Open → Settings", input: i(.failed(.wrongPassword(configPath: "")))),
            Case(title: "Microphone denied", note: "Open", input: i(.failed(.microphoneDenied))),
            Case(title: "Couldn't translate", note: "Retry re-translates", input: i(.failed(.translateFailed(detail: "no text model on the app")))),
            Case(title: "Limit reached", note: "", input: i(.transcribing) { $0.elapsed = 300; $0.stopReason = .limit }),
            Case(title: "Settings changed", note: "owner B2 · Retry + × after a new address/password", input: i(.idle),
                 content: .retryOffer),
        ]
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            SheetTitle(tag: "55b", title: "Recording pill and mic bubble — BUILT",
                       note: "The app's own PillView (300 × 56) and BubbleView (56 × 56), drawn offscreen; the line under a result is the dwell running out. [sample] text.")
            LazyVGrid(columns: Array(repeating: GridItem(.fixed(340), spacing: 8, alignment: .topLeading), count: 3), alignment: .leading, spacing: 4) {
                ForEach(Array(Self.cases.enumerated()), id: \.offset) { _, c in
                    VStack(alignment: .leading, spacing: -6) {
                        PillView(model: Self.model(c))
                        Caption(title: c.title, note: c.note).padding(.leading, Theme.shadowRoom + 4)
                    }
                }
                VStack(alignment: .leading, spacing: -6) {
                    HStack(spacing: 0) {
                        BubbleRep().frame(width: Theme.bubbleSize + 2 * Theme.shadowRoom, height: Theme.bubbleSize + 2 * Theme.shadowRoom)
                        Text(PillContent.bubbleTooltip).font(.system(size: 11)).padding(.horizontal, 6).padding(.vertical, 2)
                            .background(RoundedRectangle(cornerRadius: 4).fill(Theme.card.color))
                    }
                    Caption(title: "Mic bubble at rest", note: "56 × 56 · hold to dictate").padding(.leading, Theme.shadowRoom + 4)
                }
            }
        }
        .padding(24)
        .frame(width: 1100, alignment: .leading)
        .background(Backdrop())
    }

    static func model(_ c: Case) -> PillModel {
        let m = PillModel()
        m.content = c.content ?? PillContent.make(c.input)
        m.hovering = c.hover
        m.levels = c.levels
        m.drain = 0.62
        return m
    }
}

private struct BubbleRep: NSViewRepresentable {
    func makeNSView(context: Context) -> BubbleView {
        BubbleView(frame: NSRect(x: 0, y: 0, width: Theme.bubbleSize + 2 * Theme.shadowRoom,
                                 height: Theme.bubbleSize + 2 * Theme.shadowRoom))
    }
    func updateNSView(_ nsView: BubbleView, context: Context) {}
}


// MARK: #58 sheets (GS-5)

/// #58b: every clean-up pill state, the app's own PillView with the approved copy. [sample] text.
private struct CleanupPillSheet: View {
    static var cases: [PillSheet.Case] {
        func i(_ p: TakePhase, _ f: (inout PillInput) -> Void = { _ in }) -> PillInput {
            var x = PillInput(phase: p)
            x.elapsed = 7.8
            x.text = "[sample] So we meet Wednesday at ten."
            x.cleanupStyle = .light
            x.textModel = "gemma-4-26b-a4b-qat"
            f(&x)
            return x
        }
        return [
            .init(title: "1 · Transcribing", note: "unchanged", input: i(.transcribing) { $0.cleanupStyle = nil }),
            .init(title: "2 · Cleaning up", note: "bar = the 15 s budget · As spoken", input: i(.cleaningUp) { $0.phaseSeconds = 2 }),
            .init(title: "3 · Done · cleaned up", note: "8 s · tooltip names the model", input: i(.pasted) { $0.cleaned = true }),
            .init(title: "4 · Too slow → as spoken", note: "Retry copies", input: i(.pastedRaw(.tooSlow))),
            .init(title: "5 · After Retry clean-up", note: "never pastes twice", input: i(.cleanedCopied)),
            .init(title: "6 · No text model", note: "Set Up → Text model", input: i(.pastedRaw(.noTextModel))),
            .init(title: "7 · Clean-up failed", note: "reason after the colon", input: i(.pastedRaw(.failed("LM Studio isn't answering")))),
            .init(title: "8 · Dictionary echo", note: "nothing typed", input: i(.failed(.dictionaryEcho))),
            .init(title: "Retry clean-up running", note: "no As spoken", input: i(.cleaningUp) { $0.phaseSeconds = 1; $0.cleanupRetry = true }),
            .init(title: "Copied as spoken", note: "no Accessibility", input: i(.copiedRaw(.tooSlow))),
            .init(title: "Copied · cleaned up", note: "no Accessibility", input: i(.copied) { $0.cleaned = true }),
        ]
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            SheetTitle(tag: "58b", title: "Recording pill — clean-up states BUILT (GS-5)",
                       note: "The app's own PillView (300 × 56) drawn offscreen from DictateUI.PillContent. Optional GPU sub-line (state 9) not built. [sample] text.")
            LazyVGrid(columns: Array(repeating: GridItem(.fixed(340), spacing: 8, alignment: .topLeading), count: 3), alignment: .leading, spacing: 4) {
                ForEach(Array(Self.cases.enumerated()), id: \.offset) { _, c in
                    VStack(alignment: .leading, spacing: -6) {
                        PillView(model: PillSheet.model(c))
                        Caption(title: c.title, note: c.note).padding(.leading, Theme.shadowRoom + 4)
                    }
                }
            }
            HStack(spacing: 18) {
                Text("Menu-bar icon while cleaning up").font(.system(size: 12, weight: .semibold))
                IconPair(icon: .transcribing)
                IconPair(icon: .cleaning)
            }
        }
        .padding(24)
        .frame(width: 1100, alignment: .leading)
        .background(Backdrop())
    }
}

private struct IconPair: View {
    @Environment(\.colorScheme) var scheme
    var icon: StatusIcon
    var body: some View {
        HStack(spacing: 8) {
            Image(nsImage: icon.image).renderingMode(.template).foregroundStyle(scheme == .dark ? .white : .black)
            Image(nsImage: icon.image).renderingMode(.template).resizable().interpolation(.high)
                .foregroundStyle(scheme == .dark ? .white : .black).frame(width: 54, height: 54)
            Text(icon.rawValue).font(.system(size: 11)).foregroundStyle(.secondary)
        }
    }
}

/// The menu while a take cleans up (facsimile from MenuContent): `Cleaning up…` + Paste as Spoken.
private struct CleanupMenuSheet: View {
    var body: some View {
        var i = MenuSheet.input(.cleaningUp)
        i.elapsed = 7.8
        let c = MenuContent.make(i)
        var rows = MenuBox.rows(c, dictate: "⌃⌥D", translate: "⌃⌥T")
        if c.showPasteAsSpoken, let at = rows.firstIndex(where: { if case let .item(t, _, _, _) = $0 { return t == "Cleaning up…" }; return false }) {
            rows.insert(.item("Paste as Spoken", "", true, false), at: at + 1)
        }
        return VStack(alignment: .leading, spacing: 10) {
            SheetTitle(tag: "58b", title: "The menu while cleaning up — BUILT (facsimile from MenuContent)",
                       note: "Header `Cleaning up…`, the dictate item disabled, Paste as Spoken (the pill's As spoken).")
            MenuBox(rows: rows)
        }
        .padding(24)
        .frame(width: 520, alignment: .leading)
        .background(Backdrop())
    }
}

// MARK: #59 single key (built)

extension RenderUI {
    /// #59 (built): the single-key states of Settings → Shortcuts / Permissions at 840 × 620 (default) and 840 × 480
    /// (minimum), the ▾ menus and the menu-bar menu (facsimiles from ShortcutMenu / MenuContent), light + dark.
    static func runP59(dir: String) throws -> [String] {
        try FileManager.default.createDirectory(atPath: dir, withIntermediateDirectories: true)
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.prohibited)
        let tmp = NSTemporaryDirectory() + "whisper-dictate-render59-\(getpid())"
        try FileManager.default.createDirectory(atPath: tmp, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(atPath: tmp) }
        var on = DictateConfig()
        on.password = "sample-password"
        on.cleanup = .on
        try on.save(path: tmp + "/dictate.conf")

        func sample(dictate: String = "RightMeta", translate: String = Chord.defaultTranslate, mode: ShortcutMode = .toggle,
                    im: Bool = true, fn: FnUsage = .doNothing, page: SettingsPage = .shortcuts) -> DictateModel {
            let m = model(tmp: tmp, path: tmp + "/dictate.conf")
            m.textModel = .ready(model: "gemma-4-26b-a4b-qat", source: "LM Studio")
            m.gpuPolicy = .smart
            m.shortcuts = ShortcutsState().with(.dictate, chord: dictate).with(.translate, chord: translate).with(mode: mode)
            m.permissions = PermissionSnapshot(microphone: .granted, accessibility: false, postEvent: false, inputMonitoring: im)
            m.fnUsage = fn
            m.chordStatuses = [status("dictate", m.shortcuts.resolvedShortcuts().dictate, im),
                               status("translate", m.shortcuts.resolvedShortcuts().translate, im)]
            m.page = page
            return m
        }
        let scenes: [(String, () -> DictateModel)] = [
            ("59a-default", { sample() }),
            ("59a-chords", { sample(dictate: Chord.defaultDictate) }),
            ("59b-hold", { sample(mode: .hold) }),
            ("59g-hold-note", { let m = sample(mode: .hold); m.shortcutNotes[.dictate] = ShortcutWriter.holdNote; return m }),
            ("59c-fn-emoji", { sample(dictate: "Fn", fn: .emoji) }),
            ("59c-fn-dictation", { sample(dictate: "Fn", fn: .dictation) }),
            ("59c-fn-ok", { sample(dictate: "Fn") }),
            ("59d-input-monitoring", { sample(im: false) }),
            ("59d-permissions-off", { sample(im: false, page: .permissions) }),
            ("59d-permissions-allowed", { sample(page: .permissions) }),
            ("59d-permissions-chords", { sample(dictate: Chord.defaultDictate, page: .permissions) }),
            ("59e-translate", { sample(translate: "RightAlt") }),
            ("59e-conflict", { sample(translate: "RightMeta") }),
        ]
        var written: [String] = []
        for (name, appearance) in [("light", NSAppearance.Name.aqua), ("dark", .darkAqua)] {
            func out(_ base: String) -> String { "\(dir)/\(base)-\(name).png" }
            for (scene, make) in scenes {
                for (suffix, height) in [("", Theme.settingsSize.height), ("-min", CGFloat(480))] {
                    let m = make()
                    let view = SettingsRoot(app: m, s: m.settings, editor: ShortcutEditor())
                        .frame(width: Theme.settingsSize.width, height: height)
                    try write(view, appearance, out(scene + suffix)); written.append(out(scene + suffix))
                }
            }
            try write(ShortcutMenuSheet(), appearance, out("59a-menus")); written.append(out("59a-menus"))
            try write(SingleKeyMenuSheet(), appearance, out("59f-menu")); written.append(out("59f-menu"))
        }
        return written
    }

    static func status(_ name: String, _ s: Shortcut?, _ im: Bool) -> ChordStatus {
        switch s {
        case let .chord(c)?:
            return ChordStatus(name: name, chord: c.storage, display: c.display, registered: true, status: 0, message: "")
        case let .single(k)?:
            return ChordStatus(name: name, chord: k.storage, display: k.display, registered: im, status: im ? 0 : -1,
                               message: im ? "" : HotKeyCenter.blockedMessage, single: true)
        case nil:
            return ChordStatus(name: name, chord: "", display: "", registered: false, status: 0, message: "same key")
        }
    }
}

/// 59a / 59e: the ▾ menus (facsimile of the NSMenu built from ShortcutMenu.items).
private struct ShortcutMenuSheet: View {
    var body: some View {
        let d = Shortcut.single(.rightMeta)
        let t = Shortcut.chord(try! Chord.parse(Chord.defaultTranslate))
        return VStack(alignment: .leading, spacing: 16) {
            SheetTitle(tag: "59a", title: "The ▾ shortcut menus — BUILT (facsimile from ShortcutMenu)",
                       note: "NSMenu can't be drawn offscreen; these are the items, key column, ✓ and enabled states the app builds.")
            HStack(alignment: .top, spacing: 18) {
                box("Dictate ▾ · Right ⌘ chosen", ShortcutMenu.items(for: .dictate, current: d, other: t))
                box("Translate ▾ · Dictate is Right ⌘ (59e)", ShortcutMenu.items(for: .translate, current: t, other: d))
            }
        }
        .padding(24)
        .frame(width: 760, alignment: .leading)
        .background(Backdrop())
    }

    func box(_ title: String, _ items: [ShortcutMenu.Item]) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            Caption(title: title)
            MenuBox(rows: items.map { i -> MenuBox.R in
                switch i {
                case .separator: return .sep
                case let .header(h): return .small(h)
                case let .action(title, key, checked, enabled, _, _): return .item(title, key, enabled, checked)
                }
            })
        }
    }
}

/// 59f: the menu-bar menu with a single key (facsimile from MenuContent).
private struct SingleKeyMenuSheet: View {
    func content(_ phase: TakePhase, mode: ShortcutMode) -> MenuContent {
        var i = MenuSheet.input(phase)
        i.shortcutMode = mode
        i.dictateSingle = .rightMeta
        return MenuContent.make(i)
    }

    func rows(_ c: MenuContent) -> [MenuBox.R] {
        MenuBox.rows(c, dictate: c.dictateKeyText ?? "⌃⌥D", translate: c.translateKeyText ?? "⌃⌥T").map { r in
            if case .sub("Shortcut Mode") = r { return .subValue("Shortcut Mode", c.modeValue) }
            return r
        }
    }

    var body: some View {
        let hold = content(.idle, mode: .hold)
        return VStack(alignment: .leading, spacing: 16) {
            SheetTitle(tag: "59f", title: "The menu with a single key — BUILT (facsimile from MenuContent)",
                       note: "Right ⌘ as text in the key column; Shortcut Mode shows the mode; its submenu names the key.")
            HStack(alignment: .top, spacing: 18) {
                VStack(alignment: .leading, spacing: 6) {
                    Caption(title: "Idle · Press to start and stop"); MenuBox(rows: rows(content(.idle, mode: .toggle)))
                }
                VStack(alignment: .leading, spacing: 6) {
                    Caption(title: "Recording (Right ⌘ tapped)"); MenuBox(rows: rows(content(.listening, mode: .toggle)))
                }
                VStack(alignment: .leading, spacing: 6) {
                    Caption(title: "Idle · Hold to talk · Shortcut Mode ›"); MenuBox(rows: rows(hold))
                    MenuBox(rows: [.item(UIText.modeTitle(.toggle), "", true, false), .item(UIText.modeTitle(.hold), "", true, true),
                                   .sep, .item(hold.dictationKeyFooter ?? "", "", false, false)])
                }
            }
        }
        .padding(24)
        .frame(width: 1080, alignment: .leading)
        .background(Backdrop())
    }
}
