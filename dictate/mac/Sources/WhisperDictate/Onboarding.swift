// Whisper Dictate (macOS) — #55d (approved 29 Oct): the first-run permissions window. One row per permission
// with why, the live status (the PermissionMonitor polls every second while one is missing, so it updates when you
// come back from System Settings) and one button: Allow Microphone… asks from here (PermissionPrompts — the only
// place besides Settings → Permissions that prompts), Accessibility opens System Settings, Input Monitoring is not
// needed. "Restart Whisper Dictate" appears only when macOS needs it (AccessWatch) and waits for an idle take.
// The window icon is the Voice bars tile (owner: not the mic).
import AppKit
import DictateCore
import DictateUI
import SwiftUI

struct PermissionsWindowView: View {
    @Bindable var app: DictateModel

    var body: some View {
        let c = app.permissionsContent
        VStack(alignment: .leading, spacing: 16) {
            HStack(alignment: .top, spacing: 14) {
                BrandTile(size: 56)
                VStack(alignment: .leading, spacing: 4) {
                    Text(c.title).font(.system(size: 16, weight: .bold)).accessibilityAddTraits(.isHeader)
                    Text(c.subtitle).font(.system(size: 12)).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            PermissionRowsCard(content: c, press: { perform($0, app.actions) })
            HStack(spacing: 8) {
                let f = app.connectionFooter
                Circle().fill(f.ok ? Theme.ok.color : Theme.warn.color).frame(width: 7, height: 7).accessibilityHidden(true)
                Text(f.text).font(.system(size: 11.5)).foregroundStyle(f.ok ? Theme.ok.color : Theme.warn.color)
                Spacer()
                if c.showLater {
                    Button("Later") { app.actions.closePermissions() }.keyboardShortcut(.cancelAction)
                }
                Button("Done") { app.actions.closePermissions() }
                    .keyboardShortcut(.defaultAction)
                    .disabled(!c.doneEnabled)
            }
        }
        .padding(20)
        .frame(width: Theme.permissionsWidth)
        .background(Theme.windowBackground.color)
    }
}

@MainActor final class PermissionsWindowController: NSObject, NSWindowDelegate {
    let app: DictateModel
    private(set) var window: NSWindow? = nil
    var onClose: () -> Void = {}

    init(app: DictateModel) {
        self.app = app
        super.init()
    }

    var isVisible: Bool { window?.isVisible ?? false }

    func show() {
        let w: NSWindow
        if let window { w = window } else {
            w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: Theme.permissionsWidth, height: 420),
                         styleMask: [.titled, .closable], backing: .buffered, defer: false)
            w.title = "Set up Whisper Dictate"
            w.isReleasedWhenClosed = false
            let host = NSHostingView(rootView: PermissionsWindowView(app: app))
            w.contentView = host
            w.setContentSize(host.fittingSize)
            w.center()
            w.delegate = self
            window = w
        }
        NSApp.activate()
        w.makeKeyAndOrderFront(nil)
    }

    func close() { window?.close() }

    func windowWillClose(_ notification: Notification) { onClose() }
}

// MARK: #77-11 the Connect step (Step 1 of 2)

/// "Connect to Whisper ASR · Step 1 of 2", in #55d's 620 pt layout: Server · Pairing code + Pair (or a key / password
/// field) · the two links · the status line · Later / Continue (enabled once Test passes).
struct ConnectStepView: View {
    @Bindable var connect: FirstRunConnect
    @Bindable var server: ServerSettings
    @Bindable var test: ServerTestRunner
    var later: () -> Void
    var proceed: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack(alignment: .top, spacing: 14) {
                BrandTile(size: 56)
                VStack(alignment: .leading, spacing: 4) {
                    Text(FirstRunConnect.title).font(.system(size: 16, weight: .bold)).accessibilityAddTraits(.isHeader)
                    Text(FirstRunConnect.subtitle).font(.system(size: 12)).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            VStack(spacing: 0) {
                row(symbol: "server.rack", tile: Theme.serverTile, title: FirstRunConnect.serverTitle,
                    hint: FirstRunConnect.serverHint) {
                    TextField("https://", text: Binding(get: { connect.serverText }, set: { connect.serverEdited($0) }))
                        .textFieldStyle(.roundedBorder).frame(width: 205)
                        .onSubmit { connect.commitServer() }
                        .accessibilityLabel("Server address")
                }
                RowDivider()
                if connect.usingSecret {
                    row(symbol: "key.fill", tile: Theme.keyTile, title: FirstRunConnect.secretTitle, hint: FirstRunConnect.secretHint) {
                        HStack(spacing: 6) {
                            SecureField("wak_… or password", text: $connect.secretText)
                                .textFieldStyle(.roundedBorder).frame(width: 150)
                                .onSubmit { Task { await connect.saveSecret() } }
                                .accessibilityLabel("API key or console password")
                            Button("Save") { Task { await connect.saveSecret() } }
                                .buttonStyle(PrimaryButtonStyle()).disabled(connect.secretText.isEmpty || connect.busy)
                        }
                    }
                } else {
                    row(symbol: "key.fill", tile: Theme.keyTile, title: FirstRunConnect.codeTitle, hint: FirstRunConnect.codeHint) {
                        if let paired = connect.pairedLabel {
                            Label(paired, systemImage: "checkmark").font(.system(size: 12)).foregroundStyle(Theme.ok.color)
                        } else {
                            HStack(spacing: 6) {
                                TextField(SignInRow.codePlaceholder, text: Binding(get: { connect.codeText },
                                                                                 set: { connect.codeEdited($0) }))
                                    .textFieldStyle(.roundedBorder).font(.system(size: 12, design: .monospaced)).frame(width: 95)
                                    .onSubmit { Task { await connect.pair() } }
                                    .autocorrectionDisabled()   // BUG-MAC-1: autocorrect off; any dash is normalised by PairingCode (and the server)
                                    .accessibilityLabel("Pairing code, eight characters")
                                Button("Pair") { Task { await connect.pair() } }
                                    .buttonStyle(PrimaryButtonStyle())
                                    .disabled(PairingCode.normalise(connect.codeText) == nil || connect.busy || server.mode == .pairing)
                            }
                        }
                    }
                }
            }
            .background(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).fill(Theme.card.color))
            .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous)
                .strokeBorder(Theme.cardBorder.color, lineWidth: 1))
            HStack(spacing: 14) {
                Button(connect.usingSecret ? FirstRunConnect.codeLink : FirstRunConnect.keyLink) { connect.toggleSecret() }
                    .buttonStyle(.link).font(.system(size: 11.5))
                // A LINK, not a second big choice (owner, 11 Nov): fills http://127.0.0.1:9000 and tests it.
                Button(FirstRunConnect.thisMacLink) { Task { await connect.useThisMac() } }
                    .buttonStyle(.link).font(.system(size: 11.5))
                    .accessibilityHint("Uses http://127.0.0.1:9000")
            }
            .padding(.leading, 4)
            HStack(alignment: .center, spacing: 8) {
                status
                Spacer(minLength: 8)
                Button("Later", action: later).keyboardShortcut(.cancelAction)
                Button("Continue", action: proceed)
                    .buttonStyle(PrimaryButtonStyle())
                    .keyboardShortcut(.defaultAction)
                    .disabled(!connect.continueEnabled)
            }
        }
        .padding(20)
        .frame(width: Theme.permissionsWidth)
        .background(Theme.windowBackground.color)
    }

    @ViewBuilder var status: some View {
        let s = connect.status
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            switch s.tone {
            case .busy: ProgressView().controlSize(.mini)
            case .ok: Circle().fill(Theme.ok.color).frame(width: 7, height: 7)
            case .warn: Image(systemName: "exclamationmark.triangle").font(.system(size: 11)).foregroundStyle(Theme.warn.color)
            case .error: Image(systemName: "exclamationmark.triangle.fill").font(.system(size: 11)).foregroundStyle(Theme.error.color)
            case .neutral: Circle().strokeBorder(Color.secondary, lineWidth: 1).frame(width: 8, height: 8)
            }
            Text(s.text).font(.system(size: 11.5))
                .foregroundStyle(s.tone == .ok ? Theme.ok.color : s.tone == .warn ? Theme.warn.color
                                 : s.tone == .error ? Theme.error.color : Color.secondary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.updatesFrequently)
    }

    func row<C: View>(symbol: String, tile: NSColor, title: String, hint: String, @ViewBuilder control: () -> C) -> some View {
        HStack(alignment: .center, spacing: 12) {
            SymbolTile(symbol: symbol, color: tile, size: 28)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 13, weight: .medium))
                Text(hint).font(.system(size: 11)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            .layoutPriority(1)
            Spacer(minLength: 8)
            control().fixedSize()
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 10)
    }
}

/// The first-run window when there is no dictate.conf: the Connect step, then (Continue / Later) today's permissions
/// window with "Step 2 of 2".
@MainActor final class ConnectWindowController: NSObject, NSWindowDelegate {
    let connect: FirstRunConnect
    private(set) var window: NSWindow? = nil
    /// Continue (true) or Later / closed (false): the permissions window follows either way.
    var onDone: (_ connected: Bool) -> Void = { _ in }
    private var finished = false

    init(connect: FirstRunConnect) {
        self.connect = connect
        super.init()
    }

    var isVisible: Bool { window?.isVisible ?? false }

    func show() {
        let w: NSWindow
        if let window { w = window } else {
            w = NSWindow(contentRect: NSRect(x: 0, y: 0, width: Theme.permissionsWidth, height: 360),
                         styleMask: [.titled, .closable], backing: .buffered, defer: false)
            w.title = "Set up Whisper Dictate"
            w.isReleasedWhenClosed = false
            let host = NSHostingView(rootView: ConnectStepView(connect: connect, server: connect.server, test: connect.test,
                                                               later: { [weak self] in self?.finish(false) },
                                                               proceed: { [weak self] in self?.finish(true) }))
            w.contentView = host
            w.setContentSize(host.fittingSize)
            w.center()
            w.delegate = self
            window = w
        }
        NSApp.activate()
        w.makeKeyAndOrderFront(nil)
    }

    private func finish(_ connected: Bool) {
        guard !finished else { return }
        finished = true
        window?.close()
        onDone(connected)
    }

    func windowWillClose(_ notification: Notification) {
        if !finished {
            finished = true
            onDone(false)
        }
    }
}
