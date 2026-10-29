// Whisper Dictate (macOS) — #55d (approved 29 Oct): the first-run permissions window. One row per permission
// with why, the live status (the PermissionMonitor polls every second while one is missing, so it updates when you
// come back from System Settings) and one button: Allow Microphone… asks from here (PermissionPrompts — the only
// place besides Settings → Permissions that prompts), Accessibility opens System Settings, Input Monitoring is not
// needed. "Restart Whisper Dictate" appears only when macOS needs it (AccessWatch) and waits for an idle take.
// The window icon is the Voice bars tile (owner: not the mic).
import AppKit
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
