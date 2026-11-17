// Whisper Dictate (macOS) — Settings, direction D1 (#55c, approved 29 Oct): a System-Settings-style sidebar
// (General · Server · Shortcuts · Language & Model · Clean up · Recording · Paste · Permissions; Server #77-6 A) and the status header on
// every page. Changes apply at once (no Save): every field writes ~/.config/whisper-asr/dictate.conf through
// SettingsModel (0600, the Linux format); shortcuts and the mode write shortcuts.json. The Clean up page (#58a) is
// wired since GS-5: three dictate.conf keys, the app's text model (read-only) and its GPU sharing policy.
import AppKit
import DictateCore
import DictateDevices
import DictateUI
import Observation
import SwiftUI

/// Settings → Shortcuts' recorder state (which field listens, the last message per field).
@MainActor @Observable final class ShortcutEditor {
    var recording: TakeMode? = nil
    var messages: [TakeMode: String] = [:]
    @ObservationIgnored var monitor: Any? = nil
    @ObservationIgnored var actions: () -> DictateActions = { DictateActions() }

    func start(_ name: TakeMode) {
        stop()
        messages[name] = nil
        recording = name
        actions().pauseHotKeys(true)
        monitor = NSEvent.addLocalMonitorForEvents(matching: [.keyDown]) { [weak self] event in
            let code = UInt32(event.keyCode)
            let flags = event.modifierFlags.intersection(.deviceIndependentFlagsMask).rawValue
            let consumed = MainActor.assumeIsolated { self?.key(code: code, flags: NSEvent.ModifierFlags(rawValue: flags)) ?? false }
            return consumed ? nil : event
        }
    }

    func stop() {
        if let monitor { NSEvent.removeMonitor(monitor) }
        monitor = nil
        if recording != nil {
            recording = nil
            actions().pauseHotKeys(false)
        }
    }

    /// One key press while a field listens: esc cancels; anything else is checked and saved.
    /// True = the press was for the field (swallowed).
    private func key(code: UInt32, flags: NSEvent.ModifierFlags) -> Bool {
        guard let name = recording else { return false }
        if code == ShortcutCapture.escapeKeyCode && flags.intersection([.control, .option, .command, .shift]).isEmpty {
            stop()
            return true
        }
        guard let storage = ShortcutCapture.storage(keyCode: code, control: flags.contains(.control),
                                                    option: flags.contains(.option), shift: flags.contains(.shift),
                                                    command: flags.contains(.command)) else {
            messages[name] = "That key can't be a shortcut on a Mac — try another."
            return true
        }
        stop()
        messages[name] = actions().setShortcut(name, storage)
        return true
    }
}

struct SettingsRoot: View {
    @Bindable var app: DictateModel
    @Bindable var s: SettingsModel
    @Bindable var editor: ShortcutEditor
    /// #77-7: what is being typed on the Server page (a code, a key, a password).
    var fields = ServerFields()

    var body: some View {
        HStack(spacing: 0) {
            sidebar
            Divider()
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    Text(app.page.title).font(.system(size: 17, weight: .bold)).accessibilityAddTraits(.isHeader)
                    StatusHeaderView(header: app.header, open: { app.page = $0 }, test: { app.actions.testServer() })
                    if let e = s.fileError {
                        Label(e, systemImage: "exclamationmark.triangle.fill")
                            .font(.system(size: 12)).foregroundStyle(Theme.error.color)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                    page
                    Footnote(symbol: "doc.text", text: "Settings file ~/.config/whisper-asr/dictate.conf — the same file and keys as the Linux app.") {
                        Button("Show in Finder") { app.actions.showSettingsFile() }.controlSize(.small)
                    }
                }
                .padding(.horizontal, 22)
                .padding(.top, 22)
                .padding(.bottom, 24)
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .background(Theme.windowBackground.color)
        }
        .frame(minWidth: Theme.settingsSize.width, minHeight: 480)
        .background(Theme.windowBackground.color)
    }

    var sidebar: some View {
        VStack(alignment: .leading, spacing: 2) {
            ForEach(SettingsPage.allCases) { p in
                Button(action: { editor.stop(); app.serverSettings?.commitPendingURL(); s.commit(); app.page = p }) {
                    HStack(spacing: 8) {
                        SymbolTile(symbol: Self.symbol(p), color: Theme.tile(p))
                        Text(p.title).font(.system(size: 13))
                        Spacer(minLength: 4)
                        if p == .permissions && app.permissionsNeedAttention {
                            Text("!").font(.system(size: 11, weight: .heavy)).foregroundStyle(.white)
                                .frame(width: 16, height: 16).background(Circle().fill(Theme.warn.color))
                                .accessibilityLabel("needs attention")
                        }
                    }
                    .foregroundStyle(app.page == p ? Color.white : Color.primary)
                    .padding(.horizontal, 8)
                    .frame(height: 30)
                    .background(RoundedRectangle(cornerRadius: 7, style: .continuous)
                        .fill(app.page == p ? Theme.selection.color : Color.clear))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(app.page == p ? [.isSelected] : [])
            }
            Spacer()
            Text("Whisper Dictate \(app.version)").font(.system(size: 10)).foregroundStyle(.secondary).padding(.leading, 8)
        }
        .padding(.horizontal, 10)
        .padding(.top, 40)          // under the traffic lights (full-size content view)
        .padding(.bottom, 12)
        .frame(width: Theme.sidebarWidth)
        .background(Theme.sidebarBackground.color)
    }

    static func symbol(_ p: SettingsPage) -> String {
        switch p {
        case .general: return "gearshape.fill"
        case .server: return "server.rack"
        case .shortcuts: return "keyboard"
        case .languageModel: return "globe"
        case .cleanup: return "sparkles"
        case .recording: return "mic.fill"
        case .calls: return "video.fill"
        case .paste: return "doc.on.clipboard"
        case .permissions: return "checkmark.shield.fill"
        }
    }

    @ViewBuilder var page: some View {
        switch app.page {
        case .general: GeneralPage(app: app, s: s)
        case .server:
            if let server = app.serverSettings, let test = app.serverTest {
                ServerPage(app: app, server: server, test: test, fields: fields)
            }
        case .shortcuts: ShortcutsPage(app: app, editor: editor)
        case .languageModel: LanguagePage(s: s)
        case .cleanup: CleanupPage(app: app, s: s)
        case .recording: RecordingPage(app: app, s: s)
        case .calls: CallsPage(app: app, s: s)
        case .paste: PastePage(app: app, s: s)
        case .permissions: PermissionsPage(app: app)
        }
    }
}

// MARK: pages

struct GeneralPage: View {
    @Bindable var app: DictateModel
    @Bindable var s: SettingsModel

    // #77-6 A: the Connection group moved to Settings → Server; General keeps the status header and Startup.
    var body: some View {
        SettingsGroup(title: "Startup") {
            Row(title: "Launch at login", hint: LoginItemPlan.hint,
                note: app.loginItemNeedsApproval && s.launchAtLogin ? LoginItemPlan.approvalHint : nil) {
                SwiftUI.Toggle("", isOn: $s.launchAtLogin).toggleStyle(SettingsSwitch()).labelsHidden()
                    .onChange(of: s.launchAtLogin) { s.commit([.launchAtLogin]) }
                    .accessibilityLabel("Launch at login")
            }
        }
    }
}

struct ShortcutField: View {
    var name: TakeMode
    var shortcut: Shortcut?
    @Bindable var editor: ShortcutEditor
    var isDefault: Bool
    var reset: () -> Void

    var body: some View {
        let listening = editor.recording == name
        let spoken = shortcut.map { $0.single?.voiceOver ?? $0.display } ?? "not set"
        HStack(spacing: 4) {
            Button(action: { listening ? editor.stop() : editor.start(name) }) {
                Text(listening ? "Type a shortcut…" : (shortcut?.display ?? "Not set"))
                    .font(.system(size: 13, weight: listening ? .regular : .medium))
                    .foregroundStyle(listening ? Color.secondary : Color.primary)
                    .lineLimit(1)
                    .frame(maxWidth: .infinity)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .help(listening ? "Press the new keys · esc cancels" : "Click, then press the new keys")
            .accessibilityLabel("\(name.title) shortcut, \(spoken)")
            .accessibilityHint("Press to record a new shortcut")
            // The mockup's clear button, inside the field: back to the default (⌃⌥D / ⌃⌥T / ⌃⌥E).
            Button(action: reset) {
                Image(systemName: "xmark.circle.fill").font(.system(size: 12)).foregroundStyle(.tertiary)
            }
            .buttonStyle(.plain)
            .disabled(isDefault || listening)
            .opacity(isDefault ? 0.45 : 1)
            .help(isDefault ? "This is the default" : "Use the default")
            .accessibilityLabel("Use the default shortcut")
        }
        .padding(.leading, 10)
        .padding(.trailing, 6)
        .frame(width: 128, height: 26)
        .background(RoundedRectangle(cornerRadius: 6).fill(Theme.card.color))
        .overlay(RoundedRectangle(cornerRadius: 6)
            .strokeBorder(listening ? Theme.selection.color : Theme.chipBorder.color, lineWidth: listening ? 2 : 1))
    }
}

struct ShortcutsPage: View {
    @Bindable var app: DictateModel
    @Bindable var editor: ShortcutEditor

    var body: some View {
        let d = app.dictateShortcut, t = app.translateShortcut, e = app.editShortcut, a = app.assistantShortcut
        SettingsGroup(title: "Shortcuts") {
            Row(title: "Dictate", hint: UIText.dictateHint(d),
                error: editor.messages[.dictate] ?? app.shortcutProblem(.dictate), note: app.shortcutNotes[.dictate]) {
                control(.dictate, d)
            }
            singleKeyRows(.dictate, d.single)
            RowDivider()
            Row(title: "Translate",
                hint: UIText.translateHint(t, target: TranslateTargets.name(app.config.translateTarget)),
                error: editor.messages[.translate] ?? app.shortcutProblem(.translate), note: app.shortcutNotes[.translate]) {
                control(.translate, t)
            }
            singleKeyRows(.translate, t?.single)
            RowDivider()
            // #74-4: the third shortcut, same recorder, ▾ menu and clash rules as the other two.
            Row(title: "Edit selection", hint: UIText.editHint(e, accessibility: app.permissions.canPaste),
                error: editor.messages[.edit] ?? app.shortcutProblem(.edit), note: app.shortcutNotes[.edit]) {
                control(.edit, e)
            }
            singleKeyRows(.edit, e?.single)
            RowDivider()
            // #75-5: the fourth shortcut, same recorder, ▾ menu and four-key clash rules; hidden while the console has
            // the assistant off.
            if app.showsAssistant {
                Row(title: "Ask assistant", hint: UIText.assistantHint(a),
                    error: editor.messages[.assistant] ?? app.shortcutProblem(.assistant), note: app.shortcutNotes[.assistant]) {
                    control(.assistant, a)
                }
                singleKeyRows(.assistant, a?.single)
                RowDivider()
            }
            Row(title: "Shortcut mode", hint: UIText.modeHint(app.shortcuts.mode, shortcut: d)) {
                Picker("", selection: Binding(get: { app.shortcuts.mode }, set: { app.actions.setMode($0) })) {
                    Text(UIText.modeSentence(.toggle)).tag(ShortcutMode.toggle)
                    Text(UIText.modeSentence(.hold)).tag(ShortcutMode.hold)
                }
                .labelsHidden().frame(width: 210)
                .accessibilityLabel("Shortcut mode")
            }
        }
        VStack(alignment: .trailing, spacing: 10) {
            Text(LocalizedStringKey(UIText.shortcutsFooter(d)))
                .font(.system(size: 11)).foregroundStyle(.secondary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .fixedSize(horizontal: false, vertical: true)
            Button("Restore Defaults") { editor.messages = [:]; app.actions.resetShortcuts() }
        }
        .padding(.horizontal, 6)
    }

    /// The 128 pt field + the 26 pt ▾ (59a variant A).
    func control(_ name: TakeMode, _ s: Shortcut?) -> some View {
        let def = name.defaultChord
        let others = app.shortcuts.others(name)
        return HStack(spacing: 4) {
            ShortcutField(name: name, shortcut: s, editor: editor, isDefault: s?.storage == def,
                          reset: { editor.messages[name] = app.actions.setShortcut(name, def) })
            ShortcutOptionsButton(name: name, items: ShortcutMenu.items(for: name, current: s ?? .chord(try! Chord.parse(def)), others: others)) { a in
                if let storage = ShortcutMenu.storage(a, for: name) {
                    editor.stop()
                    editor.messages[name] = app.actions.setShortcut(name, storage)
                } else {
                    editor.start(name)
                }
            }
        }
    }

    /// The first action (in row order) that uses a single key: the Input Monitoring row shows under it once.
    static func firstSingle(_ app: DictateModel) -> TakeMode? {
        if app.dictateShortcut.single != nil { return .dictate }
        if app.translateShortcut?.single != nil { return .translate }
        if app.editShortcut?.single != nil { return .edit }
        if app.showsAssistant, app.assistantShortcut?.single != nil { return .assistant }
        return nil
    }

    /// 59d Input Monitoring (once, under the first single key) and 59c the 🌐 setting (when this key is Fn).
    @ViewBuilder func singleKeyRows(_ name: TakeMode, _ k: SingleKey?) -> some View {
        if let k {
            if app.inputMonitoringMissing && app.singleKey == k && Self.firstSingle(app) == name {
                WarningSubRow(title: PermissionsContent.imOffTitle, detail: PermissionsContent.imOffDetail(k),
                              button: PermissionButton.allowInputMonitoring.title) { app.actions.requestInputMonitoring() }
            }
            if k == .fn {
                if let w = app.fnUsage.warning {
                    WarningSubRow(title: w, detail: FnUsage.warningDetail, button: "Open Keyboard Settings") {
                        app.actions.openKeyboardSettings()
                    }
                } else {
                    OkLine(text: FnUsage.okLine)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 12).padding(.top, -6).padding(.bottom, 9)
                }
            }
        }
    }
}

struct LanguagePage: View {
    @Bindable var s: SettingsModel
    /// The three pickers share one width, right-aligned (the mockup).
    static let pickerWidth: CGFloat = 200

    var body: some View {
        SettingsGroup(title: "Language & Model") {
            Row(title: "Model", hint: "Used for every take.", error: s.errors[.model]) {
                HStack(spacing: 6) {
                    if s.modelChoice == SettingsModel.otherModel {
                        TextField("model name", text: $s.customModel).textFieldStyle(.roundedBorder).frame(width: 150)
                            .onSubmit { s.commit([.model]) }
                            .accessibilityLabel("Model name")
                    }
                    Picker("", selection: $s.modelChoice) {
                        ForEach(SettingsModel.modelPresets, id: \.self) { Text($0).tag($0) }
                        Text("Other…").tag(SettingsModel.otherModel)
                    }
                    .labelsHidden().frame(width: Self.pickerWidth)
                    .onChange(of: s.modelChoice) { if s.modelChoice != SettingsModel.otherModel { s.commit([.model]) } }
                    .accessibilityLabel("Model")
                }
            }
            RowDivider()
            Row(title: "Language", hint: "Auto detects each take.") {
                Picker("", selection: $s.language) {
                    ForEach(s.languageOptions, id: \.code) { Text($0.name).tag($0.code) }
                }
                .labelsHidden().frame(width: Self.pickerWidth)
                .onChange(of: s.language) { s.commit([.language]) }
                .accessibilityLabel("Language")
            }
            RowDivider()
            Row(title: "Translate target", hint: "Where the second shortcut translates into.") {
                Picker("", selection: $s.target) {
                    ForEach(TranslateTargets.ordered, id: \.code) { Text($0.name).tag($0.code) }
                }
                .labelsHidden().frame(width: Self.pickerWidth)
                .onChange(of: s.target) { s.commit([.target]) }
                .accessibilityLabel("Translate target")
            }
        }
        Text("Model: large-v3-turbo · large-v3 · Other… (type a name). Language: Auto · Arabic · English. Target: English, then the 25 others A–Z (English is Whisper's own translate; the others use the app's text model).")
            .font(.system(size: 11)).foregroundStyle(.secondary)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 6)
    }
}

/// #58a (approved 29 Oct), wired in GS-5: Clean up / Style / the slow-model seconds write dictate.conf (CLEANUP,
/// CLEANUP_STYLE, CLEANUP_TIMEOUT_SEC); the text model is a pop-up (#61a, `PUT /api/textmodel`, app-wide); GPU sharing is the app's
/// one policy (`/api/gpu-share`, the same setting as System → Text model). Clean up Off dims Style and the slow row.
/// #73-5 (approved 10 Nov): Style is a pop-up of six (Per app, then Light … Plain) with `Edit Tone per app ↗`.
struct CleanupPage: View {
    @Bindable var app: DictateModel
    @Bindable var s: SettingsModel

    var body: some View {
        let off = s.cleanup == .off
        SettingsGroup(title: "Clean up dictated text") {
            Row(title: "Clean up", hint: "After transcription the text model tidies the words, then they're pasted.") {
                SegmentedChoice(label: "Clean up", options: CleanupMode.allCases.map { ($0, SettingsModel.modeTitle($0)) },
                                selection: s.cleanup) { s.cleanup = $0; s.commit([.cleanup]) }
            }
            RowDivider()
            StyleRow(style: s.cleanupStyle, enabled: !off, openTonePerApp: { app.actions.openTonePerApp() }) {
                s.cleanupStyle = $0; s.commit([.cleanupStyle])
            }
            RowDivider()
            Row(title: "If the text model is slow", hint: "Paste the text as spoken after this many seconds.",
                error: s.errors[.cleanupTimeout], dimmed: off) {
                HStack(spacing: 6) {
                    // The approved row (#58a): the seconds field and "s" — no stepper.
                    TextField("", text: $s.cleanupTimeout).textFieldStyle(.roundedBorder).frame(width: 52)
                        .multilineTextAlignment(.trailing).disabled(off)
                        .onSubmit { s.commit([.cleanupTimeout]) }
                        .accessibilityLabel("Seconds before pasting as spoken, 3 to 120")
                    Text("s").foregroundStyle(.secondary).accessibilityHidden(true)
                }
            }
        }
        if !app.canChangeSettings {
            // #77-13: a key can read the text model and GPU sharing but never change them.
            CleanupReadOnlyGroup(app: app)
        } else {
            editableTextModel
        }
        Footnote(symbol: "book.closed", text: "Dictionary terms are kept, and a take that is only your dictionary list is never pasted.") {
            EmptyView()
        }
        .onAppear { app.actions.cleanupPageVisible(true); app.actions.refreshCleanup() }   // visible first: #61a asks the list
        .onDisappear { app.actions.cleanupPageVisible(false) }
    }

    var editableTextModel: some View {
        SettingsGroup(title: "Text model") {
            TextModelRow(app: app)
            RowDivider()
            Row(title: "GPU sharing", hint: nil, error: app.gpuPolicyError) {
                SegmentedChoice(label: app.gpuPolicy == nil ? "GPU sharing, not available until the app answers" : "GPU sharing",
                                options: GpuPolicy.allCases.map { ($0, SettingsModel.gpuTitle($0)) },
                                selection: app.gpuPolicy, enabled: app.gpuPolicy != nil) { app.actions.setGpuPolicy($0) }
            }
            GpuHint(policy: app.gpuPolicy, known: app.gpuPolicy != nil)
        }
    }
}

/// The GPU sharing hint under its row (#58a: the chosen policy in bold, then the other two).
struct GpuHint: View {
    var policy: GpuPolicy?
    var known: Bool

    var body: some View {
        let h = SettingsModel.gpuHint(policy)
        VStack(alignment: .leading, spacing: 2) {
            if known {
                Text("\(Text(h.lead).bold())\(h.rest)").font(.system(size: 11)).foregroundStyle(.secondary)
                Text("Always swap: before every clean-up · Off: never · same setting as System → Text model.")
                    .font(.system(size: 11)).foregroundStyle(.secondary)
            } else {
                Text("Can't read it from Whisper ASR right now — it is the same setting as System → Text model.")
                    .font(.system(size: 11)).foregroundStyle(.secondary)
            }
        }
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 12)
        .padding(.top, -6)
        .padding(.bottom, 9)
    }
}

// #61a: TextModelRow (the Text model pop-up + status line) lives in TextModelRow.swift.

struct RecordingPage: View {
    @Bindable var app: DictateModel
    @Bindable var s: SettingsModel

    var body: some View {
        SettingsGroup(title: "Recording") {
            Row(title: "Microphone", hint: "Unplugged? The take uses the system default and the pill says so.") {
                HStack(spacing: 6) {
                    Image(systemName: "mic").foregroundStyle(.secondary).accessibilityHidden(true)
                    Picker("", selection: $s.micDevice) {
                        ForEach(SettingsModel.micOptions(app.devices, selected: s.micDevice)) { Text($0.label).tag($0.id) }
                    }
                    .labelsHidden().frame(maxWidth: 300)          // a long device name truncates, never covers the hint
                    .onChange(of: s.micDevice) { s.commit([.micDevice]) }
                    .accessibilityLabel("Microphone")
                }
            }
            RowDivider()
            Row(title: "Stop after silence", hint: "Stops by itself after you stop speaking. 0 = never.", error: s.errors[.silenceSec]) {
                HStack(spacing: 8) {
                    SwiftUI.Toggle("", isOn: $s.autoStop).toggleStyle(SettingsSwitch()).labelsHidden()
                        .onChange(of: s.autoStop) { s.commit([.autoStop]) }
                        .accessibilityLabel("Stop after silence")
                    TextField("", text: $s.silenceSec).textFieldStyle(.roundedBorder).frame(width: 56)
                        .multilineTextAlignment(.trailing).disabled(!s.autoStop)
                        .onSubmit { s.commit([.silenceSec]) }
                        .accessibilityLabel("Seconds of silence")
                    Stepper("", value: Binding(get: { Double(s.silenceSec.replacingOccurrences(of: ",", with: ".")) ?? 2.5 },
                                               set: { s.silenceSec = ShellConf.formatG(($0 * 10).rounded() / 10); s.commit([.silenceSec]) }),
                            in: 0...600, step: 0.5)
                        .labelsHidden().disabled(!s.autoStop)
                        .accessibilityLabel("Seconds of silence, step 0.5")
                    Text("seconds").foregroundStyle(.secondary)
                }
            }
            RowDivider()
            Row(title: "Max seconds", hint: "Stops and transcribes at the limit. 0 = no limit.", error: s.errors[.maxSeconds]) {
                HStack(spacing: 4) {
                    TextField("", text: $s.maxSeconds).textFieldStyle(.roundedBorder).frame(width: 64)
                        .multilineTextAlignment(.trailing)
                        .onSubmit { s.commit([.maxSeconds]) }
                        .accessibilityLabel("Max seconds")
                    Stepper("", value: Binding(get: { Int(s.maxSeconds) ?? 300 },
                                               set: { s.maxSeconds = String(max(0, $0)); s.commit([.maxSeconds]) }),
                            in: 0...86_400, step: 30)
                        .labelsHidden()
                        .accessibilityLabel("Max seconds, step 30")
                }
            }
            RowDivider()
            Row(title: "Mic bubble", hint: "Hold it to dictate; release to stop.") {
                SwiftUI.Toggle("", isOn: $s.showBubble).toggleStyle(SettingsSwitch()).labelsHidden()
                    .onChange(of: s.showBubble) { s.commit([.showBubble]) }
                    .accessibilityLabel("Mic bubble")
            }
            RowDivider()
            // #76-2: the streaming preview (PREVIEW); greyed with the reason when the console's master switch is off.
            let preview = SettingsModel.previewRow(master: app.previewMaster)
            Row(title: SettingsModel.previewTitle, hint: preview.hint) {
                SwiftUI.Toggle("", isOn: $s.preview).toggleStyle(SettingsSwitch()).labelsHidden()
                    .disabled(!preview.enabled)
                    .onChange(of: s.preview) { s.commit([.preview]) }
                    .accessibilityLabel(SettingsModel.previewTitle)
                    .accessibilityHint(preview.hint)
            }
        }
    }
}

/// P5 S4 (#80-6 A): Record calls (MEETING_DETECT, MEETING_TAP), Meeting apps (MEETING_APPS; off = never asked) and
/// Calendar (APPLE_CALENDAR, the console's calendars). Every control saves at once (SettingsModel.setMeeting…).
struct CallsPage: View {
    @Bindable var app: DictateModel
    @Bindable var s: SettingsModel

    static let browsers = MeetingApps.all.filter(\.isBrowser)

    var body: some View {
        let c = s.saved
        SettingsGroup(title: "Record calls") {
            Row(title: "Ask to record calls", hint: "When a meeting app uses the mic for 8 s. Nothing records until you press Record.") {
                SwiftUI.Toggle("", isOn: Binding(get: { c.meetingDetect }, set: { s.setMeetingDetect($0) }))
                    .toggleStyle(SettingsSwitch()).labelsHidden().accessibilityLabel("Ask to record calls")
            }
            RowDivider()
            Row(title: "Call audio", hint: "What the other side is recorded from.") {
                Picker("", selection: Binding(get: { c.meetingTap }, set: { s.setMeetingTap($0) })) {
                    Text("Only the meeting app").tag("app")
                    Text("Everything this Mac plays").tag("all")
                }
                .labelsHidden().fixedSize().accessibilityLabel("Call audio")
            }
            RowDivider()
            Row(title: "When the call ends", hint: "Asks after 30 s · stops by itself after 2 min.") { EmptyView() }
        }
        SettingsGroup(title: "Meeting apps") {
            ForEach(MeetingApps.all.filter { !$0.isBrowser }, id: \.id) { a in
                appRow(a.name, note: c.meetingApps.contains(a.id) ? nil : "never", ids: [a.id], tile: a.id)
                RowDivider()
            }
            appRow("Browsers", note: Self.browsers.map(\.name).joined(separator: ", ") + " · for Meet and Teams on the web",
                   ids: Self.browsers.map(\.id), tile: "browsers")
        }
        SettingsGroup(title: "Calendar") {
            Row(title: "Apple Calendar", hint: "Adds the event title and attendees to a recording. Only the matched event leaves this Mac.") {
                if !app.calendars.isEmpty {
                    Picker("", selection: Binding(get: { c.appleCalendar }, set: { s.setAppleCalendar($0) })) {
                        Text("Off").tag("")
                        ForEach(app.calendars) { Text($0.title).tag($0.id) }
                    }
                    .labelsHidden().fixedSize().accessibilityLabel("Apple Calendar")
                } else if app.permissions.calendars == .denied {
                    Button("Open System Settings") { app.actions.openPrivacy("Privacy_Calendars") }
                } else {
                    // The only place the Calendars prompt may appear (never from a render, a test or a call).
                    Button("Allow Access…") { app.actions.requestCalendars() }
                }
            }
            RowDivider()
            Row(title: "Console calendars", hint: "Microsoft 365, Google and calendar links are set up in the console.") {
                Button(action: {
                    if let url = URL(string: app.config.appURL + "/#/system?tab=connections") { NSWorkspace.shared.open(url) }
                }) {
                    Text("Open ↗").font(.system(size: 12, weight: .medium)).foregroundStyle(Theme.link.color)
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Open the console's calendars in the browser")
            }
        }
    }

    /// One app (or every browser) on / off; on = all of `ids` are in MEETING_APPS.
    func appRow(_ name: String, note: String?, ids: [String], tile: String) -> some View {
        HStack(spacing: 10) {
            Group {
                if tile == "browsers" { Image(systemName: "globe") } else { Text(String(name.prefix(1))) }
            }
            .font(.system(size: 11, weight: .bold)).foregroundStyle(.white)
            .frame(width: 20, height: 20)
            .background(RoundedRectangle(cornerRadius: 5, style: .continuous).fill(Theme.appTile(tile).color))
            .accessibilityHidden(true)
            Text(name).font(.system(size: 13))
            if let note { Text(note).font(.system(size: 11)).foregroundStyle(.secondary).lineLimit(1) }
            Spacer(minLength: 8)
            SwiftUI.Toggle("", isOn: Binding(get: { ids.allSatisfy(s.saved.meetingApps.contains) },
                                             set: { s.setMeetingApps(ids, on: $0) }))
                .toggleStyle(SettingsSwitch()).labelsHidden().accessibilityLabel(name)
        }
        .padding(.horizontal, 12)
        .frame(minHeight: 36)
    }
}

struct PastePage: View {
    @Bindable var app: DictateModel
    @Bindable var s: SettingsModel

    var body: some View {
        SettingsGroup(title: "Paste") {
            Row(title: "Paste at the cursor", hint: "Presses ⌘V for you in the app you were in.") {
                if app.permissions.canPaste {
                    Label("On", systemImage: "checkmark").font(.system(size: 12, weight: .medium))
                        .foregroundStyle(Theme.ok.color)
                } else {
                    Label("Off", systemImage: "exclamationmark.triangle").font(.system(size: 12, weight: .medium))
                        .foregroundStyle(Theme.warn.color)
                }
            }
            if !app.permissions.canPaste {
                RowDivider()
                HStack(spacing: 8) {
                    Label(app.needsRestart ? "Accessibility is on — restart Whisper Dictate to finish"
                                           : "Accessibility is off — text is copied instead",
                          systemImage: "exclamationmark.triangle")
                        .font(.system(size: 12)).foregroundStyle(Theme.warn.color)
                    Spacer()
                    if app.needsRestart {
                        Button("Restart Whisper Dictate") { app.actions.restart() }.disabled(app.takeLive)
                    } else {
                        Button("Open System Settings") { app.actions.openAccessibility() }
                    }
                }
                .padding(.horizontal, 12).padding(.vertical, 9)
            }
            RowDivider()
            Row(title: "Restore clipboard", hint: "Puts back what you had copied, 0.4 s after pasting.") {
                SwiftUI.Toggle("", isOn: $s.restoreClipboard).toggleStyle(SettingsSwitch()).labelsHidden()
                    .onChange(of: s.restoreClipboard) { s.commit([.restoreClipboard]) }
                    .accessibilityLabel("Restore clipboard")
            }
        }
    }
}

struct PermissionsPage: View {
    @Bindable var app: DictateModel

    var body: some View {
        PermissionRowsCard(content: app.permissionsContent, press: { perform($0, app.actions) })
        PermissionRowsCard(content: app.permissionsContent, press: { perform($0, app.actions) }, title: "For calls", calls: true)
        Footnote(symbol: "info.circle", text: "Each one is asked once. Change them later in System Settings → Privacy & Security.") {
            EmptyView()
        }
    }
}

// MARK: window

@MainActor final class SettingsWindowController: NSObject, NSWindowDelegate {
    let app: DictateModel
    let editor = ShortcutEditor()
    private(set) var window: NSWindow? = nil

    init(app: DictateModel) {
        self.app = app
        super.init()
        editor.actions = { [weak app] in app?.actions ?? DictateActions() }
    }

    func makeWindow() -> NSWindow {
        if let window { return window }
        let w = NSWindow(contentRect: NSRect(origin: .zero, size: Theme.settingsSize),
                         styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
                         backing: .buffered, defer: false)
        w.title = "Whisper Dictate Settings"
        w.titleVisibility = .hidden
        w.titlebarAppearsTransparent = true
        w.isReleasedWhenClosed = false
        w.contentMinSize = NSSize(width: Theme.settingsSize.width, height: 480)
        w.contentView = NSHostingView(rootView: SettingsRoot(app: app, s: app.settings, editor: editor))
        w.setContentSize(Theme.settingsSize)
        w.center()
        w.setFrameAutosaveName("WhisperDictateSettings")
        w.delegate = self
        window = w
        return w
    }

    func show(_ page: SettingsPage? = nil) {
        if let page { app.page = page }
        // A window already open keeps what is being typed (outside edits merge in, W2); a closed one starts fresh.
        if !(window?.isVisible ?? false) { app.settings.reload() }
        app.actions.refreshFnUsage()                 // 59c: the 🌐 setting may have changed meanwhile
        let w = makeWindow()
        onVisible(true)
        NSApp.activate()
        w.makeKeyAndOrderFront(nil)
    }

    /// Owner bug (#59 round): the Clean up page follows console changes — re-read when the window comes to the front.
    var onBecameKey: () -> Void = {}
    var onVisible: (Bool) -> Void = { _ in }

    func windowDidBecomeKey(_ notification: Notification) { onBecameKey() }
    func windowDidMiniaturize(_ notification: Notification) { onVisible(false) }
    func windowDidDeminiaturize(_ notification: Notification) { onVisible(true) }

    func windowWillClose(_ notification: Notification) {
        editor.stop()
        app.serverSettings?.commitPendingURL()
        app.settings.commit()          // a field still being typed in is saved (or keeps its message)
        onVisible(false)
    }

    func windowDidResignKey(_ notification: Notification) {
        editor.stop()
        // Not while the certificate window takes the focus from Settings (the address was already committed then).
        if app.serverSettings?.certificatePrompt == nil { app.serverSettings?.commitPendingURL() }
        app.settings.commit()
    }
}

/// #73-5: `Style` — the hint on the left (Per app: the built-in tones and where the rules live), the pop-up on the
/// right and, with Per app, `Edit Tone per app ↗` under it (the console's rules; the Mac never edits them).
struct StyleRow: View {
    var style: CleanupStyle
    var enabled: Bool
    var openTonePerApp: () -> Void
    var pick: (CleanupStyle) -> Void
    static let popupWidth: CGFloat = 176

    var body: some View {
        HStack(alignment: .top, spacing: 16) {
            VStack(alignment: .leading, spacing: 2) {
                Text("Style").font(.system(size: 13))
                hint.font(.system(size: 11)).foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .frame(minWidth: 180, alignment: .leading)
            .layoutPriority(1)
            Spacer(minLength: 8)
            VStack(alignment: .trailing, spacing: 6) {
                StylePopUp(style: style, enabled: enabled, pick: pick)
                    .frame(width: Self.popupWidth)
                    .accessibilityLabel("Style")
                    .accessibilityValue(style.title)
                if style == .auto {
                    Button("Edit Tone per app ↗") { openTonePerApp() }.buttonStyle(.link).font(.system(size: 12))
                        .fixedSize().disabled(!enabled)
                        .accessibilityLabel("Edit Tone per app in Whisper ASR")
                        .accessibilityHint("Opens the console's rules in your browser")
                }
            }
        }
        .opacity(enabled ? 1 : 0.55)
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .frame(minHeight: Theme.rowMinHeight)
    }

    var hint: Text {
        let h = SettingsModel.styleHint(style), ex = SettingsModel.styleExample(style)
        if style == .auto, h.hasPrefix("Per app") {
            return Text("\(Text("Per app").bold())\(String(h.dropFirst("Per app".count)))\n\(ex)")
        }
        return Text(h + "\n" + ex)
    }
}

/// The Style pop-up (an NSPopUpButton: the notes sit in the key column, a separator follows Per app, as #73-5 shows).
struct StylePopUp: NSViewRepresentable {
    var style: CleanupStyle
    var enabled: Bool
    var pick: (CleanupStyle) -> Void

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> NSPopUpButton {
        let b = NSPopUpButton(frame: NSRect(x: 0, y: 0, width: StyleRow.popupWidth, height: 24), pullsDown: false)
        b.autoenablesItems = false
        b.removeAllItems()
        for s in CleanupStyle.allCases {
            let item = NSMenuItem(title: s.title, action: #selector(Coordinator.chose(_:)), keyEquivalent: "")
            item.target = context.coordinator
            item.representedObject = s.rawValue
            let note = SettingsModel.styleMenuNote(s)
            if !note.isEmpty { item.attributedTitle = MenuKeyColumn.title(s.title, key: note, width: 210) }
            item.setAccessibilityLabel(note.isEmpty ? s.title : "\(s.title), \(note)")
            b.menu?.addItem(item)
            if s == .auto { b.menu?.addItem(.separator()) }
        }
        if let cell = b.cell as? NSPopUpButtonCell { cell.usesItemFromMenu = false }
        return b
    }

    func updateNSView(_ b: NSPopUpButton, context: Context) {
        context.coordinator.pick = pick
        b.isEnabled = enabled
        for item in b.menu?.items ?? [] where item.representedObject != nil {
            item.state = (item.representedObject as? String) == style.rawValue ? .on : .off
        }
        if let item = b.menu?.items.first(where: { ($0.representedObject as? String) == style.rawValue }) { b.select(item) }
        (b.cell as? NSPopUpButtonCell)?.menuItem = NSMenuItem(title: style.title, action: nil, keyEquivalent: "")
        b.needsDisplay = true
    }

    @MainActor final class Coordinator: NSObject {
        var pick: (CleanupStyle) -> Void = { _ in }
        @objc func chose(_ item: NSMenuItem) {
            guard let raw = item.representedObject as? String, let s = CleanupStyle(rawValue: raw) else { return }
            pick(s)
        }
    }
}
