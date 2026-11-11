// Whisper Dictate (macOS) — Settings → Server (#77-6 A, approved 11 Nov): group Server (Server URL with the commit-time
// plain-http line #77-10 · Sign-in #77-7 B · Certificate #77-9, https only), group Test (the Test button top-right of
// its group, `Last test 14:02`, the five lines appearing as they finish #77-8) and the settings-file footer. Every word
// and decision comes from DictateUI (ServerSettings, SignInRow, CertificateRow, ServerTestRunner, ServerPageText);
// these views only lay them out and call back. No @State: typed values live in `ServerFields` (@Observable).
import AppKit
import DictateCore
import DictateUI
import SwiftUI

/// The values being typed on the Server page (the code, a key, a password) — never written anywhere until saved.
@MainActor @Observable final class ServerFields {
    var code = ""
    var key = ""
    var password = ""

    func clear() {
        code = ""
        key = ""
        password = ""
    }
}

struct ServerPage: View {
    @Bindable var app: DictateModel
    @Bindable var server: ServerSettings
    @Bindable var test: ServerTestRunner
    @Bindable var fields: ServerFields
    /// `--render-p77` draws the Server group alone for the sign-in / plain-http states.
    var showTest = true

    var body: some View {
        SettingsGroup(title: "Server") {
            urlRow
            RowDivider()
            SignInRowView(server: server, fields: fields)
            if server.certificateRow != .hidden {
                RowDivider()
                CertificateRowView(row: server.certificateRow, review: { server.reviewCertificate() },
                                   forget: { server.forgetCertificate() })
            }
        }
        if showTest {
            TestGroupView(test: test, server: server, fields: fields, run: { app.actions.testServer() },
                          review: { server.reviewCertificate() })
        }
    }

    var urlRow: some View {
        ServerRow(title: ServerPageText.urlTitle, hint: ServerPageText.urlHint) {
            if let n = server.urlNote {
                NoteLine(text: n.text, tone: n.refused ? .error : .warn)
            }
        } control: {
            TextField("https://", text: Binding(get: { server.urlText }, set: { server.urlEdited($0) }))
                .textFieldStyle(.roundedBorder).frame(width: 240)
                .onSubmit { commitURL() }
                .accessibilityLabel(ServerPageText.urlTitle)
                .accessibilityHint(ServerPageText.urlHint)
        }
    }

    func commitURL() {
        if server.commitURL(server.urlText) { fields.clear() }
    }
}

/// Title + hint (+ extra lines) on the left, the control on the right (Row with room for the amber / red lines and
/// the links of #77-7 / #77-10).
struct ServerRow<Extra: View, Control: View>: View {
    var title: String
    var hint: String?
    var hintColor: Color? = nil
    @ViewBuilder var extra: Extra
    @ViewBuilder var control: Control

    var body: some View {
        HStack(alignment: .center, spacing: 16) {
            VStack(alignment: .leading, spacing: 2) {
                Text(title).font(.system(size: 13))
                if let hint {
                    Text(hint).font(.system(size: 11)).foregroundStyle(hintColor ?? Color.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                extra
            }
            .frame(minWidth: 180, alignment: .leading)
            .layoutPriority(1)
            Spacer(minLength: 8)
            control.fixedSize()           // buttons and fields keep their size; the left column wraps
        }
        .padding(.horizontal, 12)
        .padding(.vertical, 9)
        .frame(minHeight: Theme.rowMinHeight)
    }
}

/// A ⚠ line in amber / red (never colour alone: the triangle and the words).
struct NoteLine: View {
    enum Tone { case warn, error, neutral }
    var text: String
    var tone: Tone

    var body: some View {
        Label {
            Text(text).fixedSize(horizontal: false, vertical: true)
        } icon: {
            Image(systemName: tone == .neutral ? "info.circle" : "exclamationmark.triangle")
        }
        .font(.system(size: 11))
        .foregroundStyle(tone == .error ? Theme.error.color : tone == .warn ? Theme.warn.color : Color.secondary)
        .padding(.top, 2)
        .accessibilityLabel((tone == .error ? "Not saved: " : tone == .warn ? "Warning: " : "") + text)
    }
}

/// #77-7 B: the seven sign-in states.
struct SignInRowView: View {
    @Bindable var server: ServerSettings
    @Bindable var fields: ServerFields

    var body: some View {
        let r = server.signInRow
        ServerRow(title: ServerPageText.signInTitle, hint: r.hint) {
            if let e = r.error { NoteLine(text: e, tone: .error) }
            if let n = r.note { NoteLine(text: n, tone: .neutral) }
            if !r.links.isEmpty {
                HStack(spacing: 12) {
                    ForEach(r.links, id: \.title) { l in
                        Button(l.title) { fields.clear(); server.follow(l) }
                            .buttonStyle(.link).font(.system(size: 11))
                    }
                }
                .padding(.top, 2)
            }
        } control: {
            control(r.control)
        }
    }

    @ViewBuilder func control(_ c: SignInRow.Control) -> some View {
        switch c {
        case .pairButton:
            Button("Pair with a Code…") { fields.clear(); server.beginPairing() }
                .buttonStyle(PrimaryButtonStyle())
                .accessibilityHint("Type the code the console shows under API keys → Pair Whisper Dictate")
        case .codeField:
            HStack(spacing: 6) {
                TextField(SignInRow.codePlaceholder, text: Binding(get: { fields.code },
                                                                 set: { fields.code = server.codeEdited($0) }))
                    .textFieldStyle(.roundedBorder).font(.system(size: 12, design: .monospaced)).frame(width: 120)
                    .onSubmit { pair() }
                    .autocorrectionDisabled()   // BUG-MAC-1: autocorrect off; any dash is normalised by PairingCode (and the server)
                    .accessibilityLabel("Pairing code, eight characters")
                Button("Cancel") { fields.clear(); server.cancelEntry() }
                Button("Pair") { pair() }
                    .buttonStyle(PrimaryButtonStyle())
                    .disabled(PairingCode.normalise(fields.code) == nil)
            }
        case let .pairing(label):
            HStack(spacing: 6) {
                ProgressView().controlSize(.small)
                Text(label).font(.system(size: 11)).foregroundStyle(.secondary)
                Button("Cancel") { fields.clear(); server.cancelEntry() }
            }
            .accessibilityElement(children: .contain)
        case let .signedIn(device, prefix, button):
            HStack(spacing: 6) {
                if let device { Text(device).font(.system(size: 12)) }
                if let prefix {
                    Text(prefix).font(.system(size: 11, design: .monospaced)).foregroundStyle(.secondary)
                        .accessibilityLabel("key starting \(prefix.replacingOccurrences(of: "…", with: ""))")
                }
                Button(button) { Task { await server.unpair() } }
            }
        case .secureKey:
            SecureField("wak_…", text: $fields.key)
                .textFieldStyle(.roundedBorder).frame(width: 240)
                .onSubmit { if server.saveKey(fields.key) { fields.clear() } }
                .accessibilityLabel("API key")
        case .securePassword:
            SecureField("Console password", text: $fields.password)
                .textFieldStyle(.roundedBorder).frame(width: 240)
                .onSubmit { if server.savePassword(fields.password) { fields.clear() } }
                .accessibilityLabel("Console password")
        }
    }

    func pair() {
        let code = fields.code
        guard PairingCode.normalise(code) != nil else { Task { await server.pair(code: code) }; return }
        Task {
            await server.pair(code: code)
            if case .signedIn = server.mode { fields.clear() }
        }
    }
}

/// #77-9: not trusted yet (amber, Review…) · pinned (green, Forget) · changed (red, Review…) · trusted CA.
struct CertificateRowView: View {
    var row: CertificateRow
    var review: () -> Void
    var forget: () -> Void

    var body: some View {
        ServerRow(title: ServerPageText.certificateTitle, hint: row.hint,
                  hintColor: row.tone == .error ? Theme.error.color : nil) {
            EmptyView()
        } control: {
            HStack(spacing: 6) {
                Label {
                    Text(row.detail).font(.system(size: 11, design: row.tone == .ok && row != .trustedByCA ? .monospaced : .default))
                        .fixedSize()
                } icon: {
                    Image(systemName: row.tone == .ok ? "lock" : row.tone == .neutral ? "circle.dashed" : "exclamationmark.triangle")
                }
                .font(.system(size: 11))
                .foregroundStyle(color)
                .lineLimit(1)
                if let b = row.buttonTitle {
                    if row.buttonProminent {
                        Button(b, action: action(b)).buttonStyle(PrimaryButtonStyle())
                    } else {
                        Button(b, action: action(b))
                    }
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(row.spoken)
    }

    var color: Color {
        switch row.tone {
        case .ok: return Theme.ok.color
        case .warn: return Theme.warn.color
        case .error: return Theme.error.color
        case .neutral: return .secondary
        }
    }

    func action(_ title: String) -> () -> Void { title == "Forget" ? forget : review }
}

/// #77-8: group Test — the button top-right, `Last test 14:02`, one line per finished check.
struct TestGroupView: View {
    @Bindable var test: ServerTestRunner
    @Bindable var server: ServerSettings
    @Bindable var fields: ServerFields
    var run: () -> Void
    var review: () -> Void

    var body: some View {
        let shown = ServerPageText.visible(test.lines)
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                Text(ServerPageText.testTitle).font(.system(size: 13, weight: .semibold)).padding(.leading, 4)
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                if let t = ServerPageText.lastTest(running: test.running, lastRun: test.lastRun) {
                    Text(t).font(.system(size: 11)).foregroundStyle(.secondary)
                }
                Button("Test", action: run).disabled(test.running)
                    .accessibilityHint("Checks the address, the link, the sign-in and the server")
            }
            VStack(alignment: .leading, spacing: 6) {
                if shown.isEmpty {
                    Text(test.running ? ServerPageText.testing : ServerPageText.notTested)
                        .font(.system(size: 11.5)).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                ForEach(shown) { line in
                    TestLineView(line: line, server: server, fields: fields, review: review)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 12)
            .padding(.vertical, 10)
            .background(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).fill(Theme.card.color))
            .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous)
                .strokeBorder(Theme.cardBorder.color, lineWidth: 1))
        }
        // VoiceOver reads each line as it appears (77-8 / spec §5).
        .onChange(of: shown.count) { old, new in
            guard new > old, let last = shown.last else { return }
            TestLineView.announce(ServerPageText.spoken(last))
        }
    }
}

struct TestLineView: View {
    var line: TestLine
    @Bindable var server: ServerSettings
    @Bindable var fields: ServerFields
    var review: () -> Void

    var body: some View {
        let skipped = line.status == .skipped || line.status == .pending
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            // 77-10: the password stop is a warning to decide on (⚠), not a failure (✕).
            Text(line.offersSendAnyway ? "⚠" : line.glyph).font(.system(size: 11.5, weight: .semibold)).foregroundStyle(color).frame(width: 12)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                Text(skipped ? line.title : line.text)
                    .font(.system(size: 11.5))
                    .foregroundStyle(skipped ? Color.secondary.opacity(0.7) : line.offersSendAnyway ? Theme.warn.color : Color.primary)
                    .fixedSize(horizontal: false, vertical: true)
                if let fix = line.fix, fix != line.text, !line.text.contains(fix) {
                    Text(fix).font(.system(size: 11)).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                }
                if line.offersSendAnyway {
                    HStack(spacing: 6) {
                        Button("Pair Instead") { fields.clear(); server.pairInstead() }.buttonStyle(PrimaryButtonStyle())
                        Button("Send Anyway") { server.sendPasswordAnyway() }
                    }
                    .controlSize(.small)
                    .padding(.top, 2)
                } else if line.certificate != nil {
                    Button("Review…", action: review).controlSize(.small).padding(.top, 2)
                }
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityLabel(ServerPageText.spoken(line))
    }

    var color: Color {
        switch line.status {
        case .ok: return Theme.ok.color
        case .warn: return Theme.warn.color
        case .failed: return line.offersSendAnyway ? Theme.warn.color : Theme.error.color
        case .info: return .secondary
        case .pending, .running, .skipped: return Color.secondary.opacity(0.7)
        }
    }

    static func announce(_ text: String) {
        guard let target = NSApp.keyWindow ?? NSApp.mainWindow else { return }
        NSAccessibility.post(element: target, notification: .announcementRequested,
                             userInfo: [.announcement: text, .priority: NSAccessibilityPriorityLevel.high.rawValue])
    }
}

// MARK: #77-13 Clean up read-only with a key

struct CleanupReadOnlyGroup: View {
    @Bindable var app: DictateModel

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text("Text model").font(.system(size: 13, weight: .semibold)).padding(.leading, 4)
                    .accessibilityAddTraits(.isHeader)
                Spacer()
                Label(CleanupReadOnly.badge, systemImage: "lock").font(.system(size: 11)).foregroundStyle(.secondary)
            }
            VStack(spacing: 0) {
                Row(title: "Text model", hint: "App-wide: console clean-up and translate use it too.") {
                    Text(CleanupReadOnly.textModel(app.textModel)).font(.system(size: 12)).foregroundStyle(.secondary)
                        .lineLimit(1).truncationMode(.middle)
                        .accessibilityLabel("Text model, \(CleanupReadOnly.textModel(app.textModel)), set in the console")
                }
                RowDivider()
                Row(title: "GPU sharing", hint: CleanupReadOnly.gpuHint(app.gpuPolicy)) {
                    Text(CleanupReadOnly.gpu(app.gpuPolicy)).font(.system(size: 12)).foregroundStyle(.secondary)
                        .accessibilityLabel("GPU sharing, \(CleanupReadOnly.gpu(app.gpuPolicy)), set in the console")
                }
                RowDivider()
                HStack(spacing: 8) {
                    Image(systemName: "lock").font(.system(size: 11)).foregroundStyle(.secondary).accessibilityHidden(true)
                    Text(CleanupReadOnly.footer).font(.system(size: 11)).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 8)
                    Button(CleanupReadOnly.openConsole) { app.actions.openConsole() }
                        .buttonStyle(.link).font(.system(size: 12)).fixedSize()
                        .accessibilityLabel("Open the console in your browser")
                }
                .padding(.horizontal, 12).padding(.vertical, 9)
            }
            .background(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).fill(Theme.card.color))
            .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous)
                .strokeBorder(Theme.cardBorder.color, lineWidth: 1))
        }
    }
}
