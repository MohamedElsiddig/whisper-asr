// Whisper Dictate (macOS) — #77-9 B (approved 11 Nov): the certificate prompt as its own alert-style window, centred and
// floating, so it works with Settings closed (a take, the menu or the pill can open it). First contact: app icon ·
// "First connection to <host>" · where to compare · the fingerprint in 2 × 4 groups · Issued to / Valid until · Cancel ·
// **Trust This Server** (default). Changed: the icon with a red badge · Pinned vs Now (red) · Trust the New Certificate…
// (red text) · **Keep Blocked** (default) → a second confirm whose default is Cancel. The words are
// DictateUI.CertificatePrompt's; the window follows `ServerSettings.certificatePrompt`. Review C1: opened on its own (a
// take, the monitor) it follows `CertificateWindowPolicy` — no key focus, no Return default for Trust, and Trust disabled
// for the first second; opened by the owner it is the approved window as drawn.
import AppKit
import DictateCore
import DictateUI
import SwiftUI

/// The changed window's second step (`Trust the New Certificate…` → confirm).
@MainActor @Observable final class CertificateConfirm {
    var asking = false
    /// False while an automatically opened window keeps its Trust button disabled (C1).
    var trustArmed = true
}

struct CertificatePromptView: View {
    var prompt: CertificatePrompt
    var policy: CertificateWindowPolicy = .make(kind: .firstContact, opener: .user)
    @Bindable var confirm: CertificateConfirm
    var cancel: () -> Void
    var trust: () -> Void

    var body: some View {
        Group {
            if confirm.asking, let title = prompt.confirmTitle {
                confirmStep(title)
            } else {
                mainStep
            }
        }
        .padding(16)
        .frame(width: 360, alignment: .leading)
        .background(Theme.windowBackground.color)
    }

    var mainStep: some View {
        VStack(alignment: .leading, spacing: 10) {
            ZStack(alignment: .bottomTrailing) {
                BrandTile(size: 44)
                if prompt.kind == .changed {
                    Text("!").font(.system(size: 12, weight: .heavy)).foregroundStyle(.white)
                        .frame(width: 18, height: 18).background(Circle().fill(Theme.stopRed.color))
                        .overlay(Circle().strokeBorder(Color.white, lineWidth: 1.5))
                        .offset(x: 5, y: 5)
                        .accessibilityHidden(true)
                }
            }
            .padding(.bottom, 4)
            Text(prompt.title).font(.system(size: 13, weight: .bold)).accessibilityAddTraits(.isHeader)
                .fixedSize(horizontal: false, vertical: true)
            Text(prompt.message).font(.system(size: 11)).fixedSize(horizontal: false, vertical: true)
            if prompt.kind == .firstContact {
                VStack(alignment: .leading, spacing: 2) {
                    ForEach(prompt.fingerprint, id: \.self) { Text($0) }
                }
                .font(.system(size: 12, design: .monospaced))
                .textSelection(.enabled)
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(RoundedRectangle(cornerRadius: 6).fill(Theme.card.color))
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Fingerprint: " + Self.spelled(prompt.fingerprint))
                facts
            } else {
                Grid(alignment: .leading, horizontalSpacing: 10, verticalSpacing: 3) {
                    GridRow {
                        Text("Pinned").foregroundStyle(.secondary)
                        Text(prompt.pinned.joined(separator: " ")).foregroundStyle(.secondary)
                    }
                    GridRow {
                        Text("Now").foregroundStyle(Theme.error.color)
                        Text(prompt.fingerprint.joined(separator: " ")).foregroundStyle(Theme.error.color)
                    }
                }
                .font(.system(size: 10.5, design: .monospaced))
                .textSelection(.enabled)
                .accessibilityElement(children: .ignore)
                .accessibilityLabel("Pinned: \(Self.spelled(prompt.pinned)). Now: \(Self.spelled(prompt.fingerprint)).")
            }
            HStack(spacing: 8) {
                Spacer()
                if prompt.kind == .firstContact {
                    Button(prompt.cancelTitle, action: cancel).keyboardShortcut(.cancelAction)
                    // C1: Return presses Trust only when the owner opened the window; the look stays the approved one.
                    Button(prompt.trustTitle, action: trust)
                        .keyboardShortcut(policy.trustIsDefault ? .defaultAction : nil)
                        .buttonStyle(PrimaryButtonStyle())
                        .disabled(!confirm.trustArmed)
                } else {
                    // The safe button is the default (spec §5): Return keeps it blocked.
                    Button { confirm.asking = true } label: {
                        Text(prompt.trustTitle).foregroundStyle(Theme.error.color)
                    }
                    .disabled(!confirm.trustArmed)
                    Button(prompt.cancelTitle, action: cancel).keyboardShortcut(.defaultAction).buttonStyle(PrimaryButtonStyle())
                }
            }
            .padding(.top, 2)
        }
    }

    @ViewBuilder var facts: some View {
        if prompt.issuedTo != nil || prompt.validUntil != nil {
            Grid(alignment: .leading, horizontalSpacing: 10, verticalSpacing: 2) {
                if let i = prompt.issuedTo { GridRow { Text("Issued to"); Text(i) } }
                if let v = prompt.validUntil { GridRow { Text("Valid until"); Text(v) } }
            }
            .font(.system(size: 10.5)).foregroundStyle(.secondary)
        }
    }

    func confirmStep(_ title: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title).font(.system(size: 13, weight: .bold)).accessibilityAddTraits(.isHeader)
                .fixedSize(horizontal: false, vertical: true)
            Text(prompt.confirmMessage ?? "").font(.system(size: 11)).fixedSize(horizontal: false, vertical: true)
            HStack(spacing: 8) {
                Spacer()
                Button(CertificatePrompt.confirmCancel, action: cancel).keyboardShortcut(.defaultAction).buttonStyle(PrimaryButtonStyle())
                Button(action: trust) { Text(CertificatePrompt.confirmTrust).foregroundStyle(Theme.error.color) }
            }
            .padding(.top, 4)
        }
    }

    /// `AB12 CD34` → "A B 1 2, C D 3 4" (VoiceOver reads the characters, not a number).
    static func spelled(_ lines: [String]) -> String {
        lines.joined(separator: " ").split(separator: " ").map { $0.map(String.init).joined(separator: " ") }
            .joined(separator: ", ")
    }
}

/// Shows the window whenever `ServerSettings.certificatePrompt` is set (from Settings, the first run, a take, the menu
/// or the pill) and closes it when it is answered.
@MainActor final class CertificateWindowController: NSObject, NSWindowDelegate {
    let server: ServerSettings
    let confirm = CertificateConfirm()
    private var panel: NSPanel? = nil
    private var shown: CertificatePrompt? = nil
    private var shownPolicy: CertificateWindowPolicy? = nil
    /// Bumped per showing: a late arm timer of an earlier showing does nothing.
    private var showing = 0
    /// After Trust / Cancel / Keep Blocked (the first run goes on, the monitor asks again).
    var onAnswered: (_ trusted: Bool) -> Void = { _ in }

    init(server: ServerSettings) {
        self.server = server
        super.init()
        observe()
    }

    private func observe() {
        withObservationTracking { _ = server.certificatePrompt; _ = server.certificateOpener } onChange: { [weak self] in
            DispatchQueue.main.async { MainActor.assumeIsolated { self?.sync(); self?.observe() } }
        }
        sync()
    }

    func sync() {
        guard let p = server.certificatePrompt, let policy = server.certificateWindowPolicy else {
            close()
            return
        }
        guard p != shown || policy != shownPolicy || !(panel?.isVisible ?? false) else { return }
        shown = p
        shownPolicy = policy
        confirm.asking = false
        show(p, policy)
    }

    private func show(_ p: CertificatePrompt, _ policy: CertificateWindowPolicy) {
        showing += 1
        let token = showing
        confirm.trustArmed = policy.trustDelay <= 0
        if policy.trustDelay > 0 {
            DispatchQueue.main.asyncAfter(deadline: .now() + policy.trustDelay) { [weak self] in
                MainActor.assumeIsolated {
                    guard let self, self.showing == token else { return }
                    self.confirm.trustArmed = true
                }
            }
        }
        let view = CertificatePromptView(prompt: p, policy: policy, confirm: confirm,
                                         cancel: { [weak self] in self?.answer(trust: false) },
                                         trust: { [weak self] in self?.answer(trust: true) })
        let w: NSPanel
        if let panel { w = panel } else {
            w = NSPanel(contentRect: NSRect(x: 0, y: 0, width: 360, height: 300),
                        styleMask: [.titled, .fullSizeContentView], backing: .buffered, defer: false)
            w.titleVisibility = .hidden
            w.titlebarAppearsTransparent = true
            w.isReleasedWhenClosed = false
            w.level = .floating
            w.hidesOnDeactivate = false
            w.becomesKeyOnlyIfNeeded = true
            w.standardWindowButton(.closeButton)?.isHidden = true
            w.standardWindowButton(.miniaturizeButton)?.isHidden = true
            w.standardWindowButton(.zoomButton)?.isHidden = true
            w.delegate = self
            panel = w
        }
        w.title = p.title
        let host = NSHostingView(rootView: view)
        w.contentView = host
        w.setContentSize(host.fittingSize)
        w.center()
        if policy.takesFocus {
            NSApp.activate()
            w.makeKeyAndOrderFront(nil)
        } else {
            // C1: on its own — shown above everything, but the app is not activated and the window is not key, so the
            // Return the owner types in another app never reaches it.
            w.orderFrontRegardless()
        }
    }

    private func answer(trust: Bool) {
        guard !trust || confirm.trustArmed else { return }
        shown = nil
        shownPolicy = nil
        if trust {
            Task { @MainActor in
                await server.trustCertificate()
                onAnswered(true)
            }
        } else {
            server.dismissCertificate()
            onAnswered(false)
        }
        close()
    }

    func close() {
        panel?.orderOut(nil)
    }
}
