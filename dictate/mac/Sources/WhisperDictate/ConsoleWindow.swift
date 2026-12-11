// Whisper Dictate (macOS) — P12: the console window. One window, opened from the menu bar (Open Console…): the Dock icon
// shows while it is open (`.regular`, back to `.accessory` on close, plan §3.1); closing it never stops dictation.
// ConsoleShell is the native console (N3 cutover, plan §4): approved p12d-01 shell, p12d-02 connecting states, p12d-03
// History, p12d-04 job page (ConsoleJob.swift), p12w-5 "Starting the server…" and its endings (ConsoleNotice), and the
// saved copies (plan §5.3: p12d-02c banner, p12w-3 words, read-only). The state and the words live in DictateConsole (ConsoleModel, ConsoleSections);
// this file only draws them with the Theme tokens and house components. The native window's unified toolbar carries the
// title + subtitle, the search (`.searchable`, ⌘F), Export CSV and the status capsule; `--render-p12d` captures it.
import AppKit
import DictateConsole
import DictateCore
import SwiftUI
import UniformTypeIdentifiers

/// View state (no @State with the CLT's swiftc).
@MainActor @Observable final class ConsoleViewState {
    var section: ConsoleSection = .history
    var filters = HistoryFilters()
    var selected: String?
    var typed = ""
    /// Cancel on the password sheet: the window stays, with Sign In… to ask again.
    var signInCancelled = false
    var confirmDelete: ConsoleJob?
    var confirmRetry: ConsoleJob?
    var failure: String?
    var loadingMore = false
    /// The job page (p12d-04): the id being opened (the page shows a spinner until `model.openJob` arrives), its tab and view.
    var opening: String?
    /// Bumped per open, so only the latest open clears `opening`.
    var openSeq = 0
    var jobTab = "transcript"
    var fullText = false
    let player = JobPlayer()
    @ObservationIgnored var searchTask: Task<Void, Never>?
}

/// What the window does outside itself.
struct ConsoleActions {
    var open: (URL) -> Void = { NSWorkspace.shared.open($0) }
    var reviewCertificate: (CertificateIssue) -> Void = { _ in }
    var tryAgain: () -> Void = {}
}

/// The full-window notices: p12w-5 "Starting the server…" and its endings (Can't reach and Server is older are banners
/// over the list).
struct ConsoleNotice: View {
    @Bindable var model: ConsoleModel
    var actions: ConsoleActions

    var body: some View {
        Group {
            switch model.state {
            case let .starting(seconds):
                notice(nil, "Starting the server…", "Whisper ASR on this Mac was stopped. This usually takes under a minute.", retry: false) {
                    Text("waiting for it to answer · \(seconds) s").font(.system(size: 12)).monospacedDigit().foregroundStyle(.secondary)
                }
            case .notSetUp:
                notice("shippingbox", "The server isn't set up on this Mac", "Run make up in the Whisper ASR folder, then try again.")
            case .cannotStart:
                notice("exclamationmark.triangle", "Can't start the server", "Start Kiri, then try again.", saved: true)
            case let .startFailed(why):
                notice("exclamationmark.triangle", "Can't start the server", why.isEmpty ? "Docker could not start it." : "Docker said: \(why)", saved: true)
            case .noAnswer:
                notice("clock.badge.exclamationmark", "The server didn't answer",
                       "It was started but hasn't answered after 2 minutes. Kiri may be short on memory.", saved: true)
            default: EmptyView()
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    /// p12w-5: icon (or a spinner) · title · words · [extra] · Show Saved Copies (only when this Mac has a copy) · Try Again.
    func notice(_ symbol: String?, _ title: String, _ text: String, saved: Bool = false, retry: Bool = true,
                @ViewBuilder extra: () -> some View = { EmptyView() }) -> some View {
        VStack(spacing: 12) {
            if let symbol {
                Image(systemName: symbol).font(.system(size: 34)).foregroundStyle(.secondary).accessibilityHidden(true)
            } else {
                ProgressView().controlSize(.large)
            }
            Text(title).font(.system(size: 17, weight: .bold)).accessibilityAddTraits(.isHeader)
            Text(text).font(.system(size: 13)).foregroundStyle(.secondary).multilineTextAlignment(.center)
            extra()
            HStack(spacing: 10) {
                if saved && model.hasSavedCopy { Button("Show Saved Copies", action: model.showSavedCopies) }
                if retry { Button("Try Again", action: actions.tryAgain).buttonStyle(PrimaryButtonStyle()) }
            }
        }
        .padding(20)
    }
}

struct ConsoleShell: View {
    @Bindable var model: ConsoleModel
    @Bindable var ui: ConsoleViewState
    var actions = ConsoleActions()
    /// The render draws the password sheet in place (a real sheet is its own window).
    var inlineSheet = false

    var body: some View {
        NavigationSplitView {
            ConsoleSidebar(model: model, ui: ui)
                .toolbar(removing: .sidebarToggle)                  // the approved shell has no sidebar button
                .navigationSplitViewColumnWidth(Theme.consoleSidebarWidth)
        } detail: {
            ConsoleDetail(model: model, ui: ui, actions: actions)
                .overlay { if inlineSheet && passwordShown { inlinePassword } }
        }
        .sheet(isPresented: Binding(get: { !inlineSheet && passwordShown }, set: { if !$0 { ui.signInCancelled = true } })) {
            ConsolePasswordSheet(model: model, ui: ui)
        }
        .alert(ui.confirmDelete.map { "Delete \($0.filename)?" } ?? "", isPresented: Binding(get: { ui.confirmDelete != nil },
                                                                                            set: { if !$0 { ui.confirmDelete = nil } }),
               presenting: ui.confirmDelete) { j in
            Button("Delete", role: .destructive) { run(ui) { try await model.delete(j.id) } }
            Button("Cancel", role: .cancel) {}
        } message: { _ in Text("This removes its audio, transcript and documents.") }
        .alert(ui.confirmRetry.map { "Retry \($0.filename)?" } ?? "", isPresented: Binding(get: { ui.confirmRetry != nil },
                                                                                          set: { if !$0 { ui.confirmRetry = nil } }),
               presenting: ui.confirmRetry) { j in
            Button("Retry") { run(ui) { try await model.retry(j.id) } }
            Button("Cancel", role: .cancel) {}
        } message: { _ in Text("It is transcribed again from its audio.") }
        .alert(ui.failure ?? "", isPresented: Binding(get: { ui.failure != nil }, set: { if !$0 { ui.failure = nil } })) {
            Button("OK", role: .cancel) {}
        }
        .frame(minWidth: 900, minHeight: 520)
    }

    var passwordShown: Bool {
        if case .needsPassword = model.state { return !ui.signInCancelled }
        return false
    }

    var inlinePassword: some View {
        ZStack(alignment: .top) {
            Color.black.opacity(0.3)
            ConsolePasswordSheet(model: model, ui: ui)
                .background(RoundedRectangle(cornerRadius: Theme.headerRadius).fill(Theme.card.color).shadow(radius: 12, y: 4))
                .padding(.top, 52)
        }
    }
}

/// Download .txt (History) and Download ▾ (job page): into ~/Downloads under a free name, then shown in Finder.
@MainActor func saveDownload(_ data: Data, name: String, ext: String) throws {
    let dir = try FileManager.default.url(for: .downloadsDirectory, in: .userDomainMask, appropriateFor: nil, create: true)
    let url = HistoryFiles.freeURL(in: dir, name: name, ext: ext)
    try data.write(to: url, options: .atomic)
    NSWorkspace.shared.activateFileViewerSelecting([url])
}

/// Runs a client call; a failure becomes the alert.
@MainActor func run(_ ui: ConsoleViewState, _ work: @escaping @MainActor () async throws -> Void) {
    Task { @MainActor in
        do { try await work() } catch { ui.failure = consoleWords(error) }
    }
}

func consoleWords(_ e: any Error) -> String {
    switch e as? ConsoleError {
    case let .http(status, _)?: return "The server answered \(status)."
    case .certificate?: return "The server's certificate changed. Nothing was sent."
    case let .blocked(origin)?: return "The console password is not sent over plain http (\(origin))."
    case let .unreachable(d)?: return d
    case .badReply?: return "The server's answer was not understood."
    case nil: return e.localizedDescription
    }
}

@MainActor func toneColor(_ t: ConsoleTone) -> Color {
    switch t {
    case .ok: return Theme.ok.color
    case .warn: return Theme.warn.color
    case .error: return Theme.error.color
    case .neutral: return Theme.imTile.color      // the grey of a dot that says nothing yet
    }
}

// MARK: sidebar (p12d-01)

struct ConsoleSidebar: View {
    @Bindable var model: ConsoleModel
    @Bindable var ui: ConsoleViewState

    static func symbol(_ s: ConsoleSection) -> String {
        ["mic.fill", "clock", "doc.text", "character.cursor.ibeam", "person.2.fill", "server.rack"][s.rawValue]
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            ForEach(ConsoleSection.allCases) { s in
                let on = ui.section == s
                Button { leaveJob(model, ui); ui.section = s } label: {
                    HStack(spacing: 8) {
                        SymbolTile(symbol: Self.symbol(s), color: Theme.consoleTile(s))
                        Text(s.title).font(.system(size: 13))
                        Spacer(minLength: 4)
                    }
                    .foregroundStyle(on ? Color.white : Color.primary)
                    .padding(.horizontal, 8)
                    .frame(height: 32)
                    .background(RoundedRectangle(cornerRadius: 7, style: .continuous).fill(on ? Theme.selection.color : Color.clear))
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .keyboardShortcut(KeyEquivalent(Character(String(s.rawValue + 1))), modifiers: .command)
                .accessibilityAddTraits(on ? [.isSelected] : [])
            }
            Spacer()
            Divider().padding(.bottom, 8)
            HStack(alignment: .firstTextBaseline, spacing: 6) {
                Circle().fill(toneColor(footerTone)).frame(width: 7, height: 7).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 2) {
                    Text(model.host).font(.system(size: 12, weight: .semibold)).lineLimit(1).truncationMode(.middle)
                    Text(model.footer).font(.system(size: 11)).foregroundStyle(.secondary).lineLimit(1)
                }
            }
            .padding(.horizontal, 8)
            .accessibilityElement(children: .combine)
        }
        .padding(.horizontal, 10)
        .padding(.top, 8)
        .padding(.bottom, 12)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Theme.sidebarBackground.color)
    }

    var footerTone: ConsoleTone {
        switch model.state {
        case .connected, .serverNewer: return model.savedMode ? .warn : .ok
        case .unreachable: return .warn
        case .certificate: return .error
        default: return .neutral
        }
    }
}

// MARK: detail

struct ConsoleDetail: View {
    @Bindable var model: ConsoleModel
    @Bindable var ui: ConsoleViewState
    var actions: ConsoleActions

    var body: some View {
        VStack(spacing: 0) {
            content.frame(maxWidth: .infinity, minHeight: 0, maxHeight: .infinity, alignment: .top)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .top)
        .background(Theme.windowBackground.color)
        .navigationTitle(jobShown ? model.openJob?.job.title ?? model.jobs.first { $0.id == model.notSavedID }?.title ?? "" : ui.section.title)
        .navigationSubtitle(jobShown ? ConsoleSection.history.title : ui.section.subtitle)
        .onChange(of: model.audio, initial: true) { ui.player.load(model.audio) }
        .toolbar {
            // On screen: Export CSV · the status capsule (its own chip, no shared toolbar background) · search (macOS keeps it trailing).
            // The job page (p12d-04): back · Copy ▾ · Download ▾ · ⋯ · the capsule.
            if jobShown {
                ToolbarItem(placement: .navigation) {
                    Button { leaveJob(model, ui) } label: { Label("History", systemImage: "chevron.left") }
                        .labelStyle(.iconOnly).help("Back to History").keyboardShortcut("[", modifiers: .command)
                }
                ToolbarItem(placement: .primaryAction) { jobMenus }
            } else {
                DefaultToolbarItem(kind: .search, placement: .primaryAction)
            }
            if ui.section == .history && showsList && !jobShown {
                ToolbarItem(placement: .primaryAction) {
                    Button(action: exportCSV) { Label("Export CSV", systemImage: "square.and.arrow.down") }
                        .labelStyle(.titleAndIcon)
                        .disabled(rows.isEmpty || model.savedMode || isUnreachable)   // a stale list isn't exported
                }
            }
            ToolbarItem(placement: .primaryAction) { capsule }.sharedBackgroundVisibility(.hidden)
        }
        .background {
            // ⌘F (search) and ⌘⌫ (delete the selected row) without a visible control.
            Group {
                Button("Search") { focusSearch() }.keyboardShortcut("f", modifiers: .command).disabled(model.savedMode)   // no search field offline
                Button("Delete") { ui.confirmDelete = rows.first { $0.id == ui.selected } }.keyboardShortcut(.delete, modifiers: .command)
                    .disabled(!writable || ui.selected == nil || ui.section != .history || jobShown)
            }
            .opacity(0).frame(width: 0, height: 0).accessibilityHidden(true)
        }
    }

    var capsule: some View {
        let c = model.capsule
        return HStack(spacing: 6) {
            Circle().fill(toneColor(c.tone)).frame(width: 7, height: 7)
            Text(c.text).font(.system(size: 12)).lineLimit(1)
        }
        .padding(.horizontal, 10)
        .frame(height: 24)
        .background(Capsule(style: .circular).fill(Theme.chip.color))
        .overlay(Capsule(style: .circular).strokeBorder(Theme.chipBorder.color, lineWidth: 1))
        .fixedSize()
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Server: \(c.text)")
    }

    /// ⌘F: the toolbar's search field (`.searchable` is an NSSearchToolbarItem in the window toolbar).
    func focusSearch() {
        NSApp.keyWindow?.toolbar?.items.lazy.compactMap { $0 as? NSSearchToolbarItem }.first?.beginSearchInteraction()
    }

    /// The search box's text; a change (typing, or its clear button) reloads after the web's 250 ms debounce.
    var search: Binding<String> {
        Binding(get: { ui.filters.q }, set: { q in
            guard q != ui.filters.q else { return }
            ui.filters.q = q
            ui.searchTask?.cancel()
            ui.searchTask = Task { @MainActor in
                try? await Task.sleep(nanoseconds: 250_000_000)
                if !Task.isCancelled { apply() }
            }
        })
    }

    /// The list (or its banner) is shown; the pin stop, the password and the p12w-5 notices replace it.
    var showsList: Bool {
        switch model.state {
        case .certificate, .needsPassword, .starting, .notSetUp, .cannotStart, .startFailed, .noAnswer: return false
        default: return true
        }
    }

    /// Writes (Retry, Delete) and exports only while connected; *Can't reach* and the saved copies keep the list read-only.
    var writable: Bool { (model.state == .connected || model.state == .serverNewer) && !model.savedMode }

    var rows: [ConsoleJob] { model.jobs.filter(ui.filters.passes) }

    @ViewBuilder var content: some View {
        switch model.state {
        case let .certificate(issue): CertificateStop(issue: issue, review: actions.reviewCertificate)
        case .needsPassword:
            if ui.signInCancelled {
                VStack(spacing: 12) {
                    Image(systemName: "lock").font(.system(size: 34)).foregroundStyle(.secondary).accessibilityHidden(true)
                    Button("Sign In…") { ui.signInCancelled = false }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        case .starting, .notSetUp, .cannotStart, .startFailed, .noAnswer:
            ConsoleNotice(model: model, actions: actions)
        default:
            if jobShown {
                VStack(spacing: 0) {
                    if model.state != .connected || model.savedMode { banner.padding(.horizontal, 20).padding(.top, 12) }
                    JobPage(model: model, ui: ui, actions: actions)
                }
            } else {
                VStack(alignment: .leading, spacing: 12) {
                    banner
                    if ui.section.isNative && model.state != .serverOlder {
                        let list = HistoryList(model: model, ui: ui, actions: actions, rows: rows, writable: writable, apply: apply)
                            .opacity(isUnreachable ? 0.55 : 1)
                        // p12w-3: no search over the saved copies (they are the first page, unfiltered).
                        if model.savedMode { list } else { list.searchable(text: search, placement: .toolbar, prompt: "Search file names and what was said") }
                    } else if !ui.section.isNative {
                        WebFallback(section: ui.section) { if let u = ui.section.webURL(appURL: model.appURL) { actions.open(u) } }
                    }
                }
                .padding(.horizontal, 20)
                .padding(.vertical, 16)
                .frame(maxHeight: .infinity, alignment: .top)
            }
        }
    }

    /// The job page is up (or opening, or *Not saved*) over History.
    var jobShown: Bool { ui.section == .history && (model.openJob != nil || ui.opening != nil || model.notSavedID != nil) }

    /// Copy ▾ · Download ▾ · ⋯ (the web's ExportBar words); only a finished job with lines has anything to copy or save.
    var jobMenus: some View {
        let d = model.openJob
        let ready = d?.job.status == "done" && !(d?.segments.isEmpty ?? true)
        let calls = d.map { $0.job.channels == 2 || $0.segments.contains { $0.speakerKey != nil } } ?? false
        return HStack(spacing: 8) {
            Menu {
                Button("Copy text") { copy(Transcript.text(d?.segments ?? [])) }
                Button(calls ? "Copy with timestamps and speakers" : "Copy with timestamps") { copy(Transcript.withTimestamps(d?.segments ?? [])) }
            } label: { Label("Copy", systemImage: "doc.on.doc") }
            .disabled(!ready)
            Menu {
                Button(".txt") { download("txt") }
                Button(".txt with timestamps") { download("txt", timestamps: true) }
                Button(".srt subtitles") { download("srt") }
                Button(".vtt subtitles") { download("vtt") }
                Button(".json") { download("json") }
            } label: { Label("Download", systemImage: "square.and.arrow.down") }
            .disabled(!ready || model.savedMode)
            Menu {
                Button("Open in the Web Console") {
                    if let j = d?.job, let u = ConsoleSection.webURL(appURL: model.appURL, route: ConsoleSection.jobRoute(j.id)) { actions.open(u) }
                }
            } label: { Label("More", systemImage: "ellipsis") }
            .menuIndicator(.hidden)
            .disabled(model.savedMode)
            .help(model.savedMode ? "Not available offline" : "Line edits, hidden lines, Export…, Email and Add to notes are in the web console")
        }
        .labelStyle(.titleAndIcon)
    }

    func copy(_ text: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(text, forType: .string)
    }

    /// The server's export, saved in Downloads under its own name (never overwrites) and shown in Finder.
    func download(_ fmt: String, timestamps: Bool = false) {
        guard let j = model.openJob?.job else { return }
        run(ui) {
            let e = try await model.api.export(j.id, fmt, timestamps: timestamps)
            try saveDownload(e.data, name: e.fileName ?? j.filename, ext: fmt)
        }
    }

    var isUnreachable: Bool { if case .unreachable = model.state { return true }; return false }

    @ViewBuilder var banner: some View {
        if model.savedMode {
            // p12d-02c with the p12w-3 words.
            Banner(symbol: "wifi.slash", ink: Theme.warn, tint: Theme.warnTint, border: Theme.warnBorder,
                   text: Text("\(Text("Offline — showing saved copies").bold()) · Changes can't be saved until the server is back.")) {
                Button("Try Again", action: actions.tryAgain)
            }
        } else {
            liveBanner
        }
    }

    @ViewBuilder var liveBanner: some View {
        switch model.state {
        case .unreachable:
            Banner(symbol: "wifi.slash", ink: Theme.warn, tint: Theme.warnTint, border: Theme.warnBorder,
                   text: Text("\(Text("Can't reach \(model.host)").bold()) · Is it awake and on this network?")) {
                if model.hasSavedCopy { Button("Show Saved Copies", action: model.showSavedCopies) }
                Button("Try Again", action: actions.tryAgain)
            }
        case .serverNewer, .serverOlder:
            Banner(symbol: model.state == .serverNewer ? "arrow.up" : "arrow.down", ink: Theme.link, tint: Theme.infoTint, border: Theme.infoBorder,
                   text: Text(model.state == .serverNewer ? "Server is newer — update the app" : "Server is older — update the server").bold()) {
                Button { if let u = ui.section.webURL(appURL: model.appURL) { actions.open(u) } } label: {
                    Text("Open in the web console \(Image(systemName: "arrow.up.right"))")
                }
            }
        default: EmptyView()
        }
    }

    func apply() {
        model.query = ui.filters.query()
        Task { await model.reload() }
    }

    func exportCSV() {
        let csv = HistoryCSV.make(rows)
        let panel = NSSavePanel()
        panel.nameFieldStringValue = HistoryCSV.fileName()
        panel.allowedContentTypes = [.commaSeparatedText]
        panel.begin { r in
            guard r == .OK, let url = panel.url else { return }
            MainActor.assumeIsolated {
                do { try csv.write(to: url, atomically: true, encoding: .utf8) } catch { ui.failure = consoleWords(error) }
            }
        }
    }
}

/// p12d-02 c/d: the banner over the list (icon · words · one button).
struct Banner<Trailing: View>: View {
    var symbol: String
    var ink: NSColor
    var tint: NSColor
    var border: NSColor
    var text: Text
    @ViewBuilder var trailing: () -> Trailing

    var body: some View {
        HStack(spacing: 10) {
            Image(systemName: symbol).font(.system(size: 14, weight: .semibold)).foregroundStyle(ink.color).accessibilityHidden(true)
            text.font(.system(size: 13)).fixedSize(horizontal: false, vertical: true)
            Spacer(minLength: 8)
            trailing()
        }
        .padding(.horizontal, 14)
        .padding(.vertical, 9)
        .background(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).fill(tint.color))
        .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).strokeBorder(border.color, lineWidth: 1))
    }
}

/// p12d-01: a section that is not native yet.
struct WebFallback: View {
    var symbol: String
    var tile: NSColor
    var title: String
    var text: String
    var open: () -> Void

    static func noun(_ s: ConsoleSection) -> String {
        ["recordings", "recordings", "notes", "takes", "people", "settings"][s.rawValue]
    }

    var body: some View {
        VStack(spacing: 12) {
            SymbolTile(symbol: symbol, color: tile, size: 52)
            Text(title).font(.system(size: 17, weight: .bold)).accessibilityAddTraits(.isHeader)
            Text(text)
                .font(.system(size: 13)).foregroundStyle(.secondary).multilineTextAlignment(.center)
            Button(action: open) { Text("Open in the web console \(Image(systemName: "arrow.up.right"))").padding(.horizontal, 6).padding(.vertical, 5) }
                .buttonStyle(PrimaryButtonStyle())
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

extension WebFallback {
    init(section: ConsoleSection, open: @escaping () -> Void) {
        self.init(symbol: ConsoleSidebar.symbol(section), tile: Theme.consoleTile(section), title: "\(section.title) opens in the web console",
                  text: "This screen isn't in the app yet. Same server, same \(Self.noun(section)).", open: open)
    }
}

/// p12d-02 b: the pin stop. Review Certificate… opens the existing certificate window (CertificateWindow.swift).
struct CertificateStop: View {
    var issue: CertificateIssue
    var review: (CertificateIssue) -> Void

    var body: some View {
        VStack(spacing: 12) {
            Image(systemName: "lock").font(.system(size: 34, weight: .regular)).foregroundStyle(Theme.error.color).accessibilityHidden(true)
            switch issue {
            case let .changed(c):
                Text("Certificate changed").font(.system(size: 17, weight: .bold)).accessibilityAddTraits(.isHeader)
                Text("Was \(Text(Self.short(c.pinned)).monospaced()), now \(Text(Self.short(c.now)).monospaced()). Nothing is sent until you review it.")
                    .font(.system(size: 13)).foregroundStyle(.secondary).multilineTextAlignment(.center)
            case let .untrusted(a):
                Text("First connection to \(a.host)").font(.system(size: 17, weight: .bold)).accessibilityAddTraits(.isHeader)
                Text("Nothing is sent until you review it.").font(.system(size: 13)).foregroundStyle(.secondary)
            }
            Button("Review Certificate…") { review(issue) }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .padding(20)
    }

    /// `A1B2 C3D4`: the fingerprint's first two groups.
    static func short(_ f: TLSFingerprint) -> String { f.row.split(separator: " ").prefix(2).joined(separator: " ") }
}

/// p12d-02 a: asked once, then kept in this Mac's Keychain (ConsoleModel saves it once the server took it).
struct ConsolePasswordSheet: View {
    @Bindable var model: ConsoleModel
    @Bindable var ui: ConsoleViewState

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 10) {
                Image(systemName: "lock").font(.system(size: 16)).accessibilityHidden(true)
                Text("Console password for \(ServerURL.displayHost(of: model.appURL))").font(.system(size: 13, weight: .semibold)).accessibilityAddTraits(.isHeader)
            }
            Text("Asked once. It is kept in this Mac's Keychain.").font(.system(size: 11)).foregroundStyle(.secondary)
            if model.state == .needsPassword(wrong: true) {
                Text("That password was not accepted.").font(.system(size: 11)).foregroundStyle(Theme.error.color)
            }
            SecureField("Password", text: $ui.typed).textFieldStyle(.roundedBorder).onSubmit(signIn)
            HStack(spacing: 8) {
                Spacer()
                Button("Cancel") { ui.signInCancelled = true; ui.typed = "" }.keyboardShortcut(.cancelAction)
                Button("Sign In", action: signIn).keyboardShortcut(.defaultAction).buttonStyle(PrimaryButtonStyle()).disabled(ui.typed.isEmpty)
            }
        }
        .padding(20)
        .frame(width: 400)
    }

    func signIn() {
        guard !ui.typed.isEmpty else { return }
        let pw = ui.typed
        ui.typed = ""
        Task { await model.submitPassword(pw) }
    }
}

// MARK: History (p12d-03)

struct HistoryList: View {
    @Bindable var model: ConsoleModel
    @Bindable var ui: ConsoleViewState
    var actions: ConsoleActions
    var rows: [ConsoleJob]
    var writable: Bool
    var apply: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            ViewThatFits(in: .horizontal) {
                HStack(spacing: 10) { choices; Spacer().frame(width: 8); switches }
                VStack(alignment: .leading, spacing: 8) { HStack(spacing: 10) { choices }; HStack(spacing: 10) { switches } }
            }
            .disabled(model.savedMode)                                  // p12w-3: the saved list is the first page, unfiltered
            VStack(spacing: 0) {
                if model.jobs.isEmpty && model.state == .connecting {
                    skeleton
                } else if rows.isEmpty {
                    empty
                } else {
                    table.frame(minHeight: 120, maxHeight: .infinity)
                    Divider()
                    HStack {
                        Text("Showing \(rows.count) \(rows.count == 1 ? "recording" : "recordings") · double-click to open")
                            .font(.system(size: 12)).foregroundStyle(.secondary)
                        Spacer()
                        if model.nextCursor != nil {
                            Button(ui.loadingMore ? "Loading…" : "Load more") {
                                ui.loadingMore = true
                                run(ui) {
                                    defer { ui.loadingMore = false }
                                    try await model.loadMore()
                                }
                            }
                            .disabled(ui.loadingMore)
                        }
                    }
                    .padding(.horizontal, 14)
                    .frame(height: 36)
                }
            }
            .background(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).fill(Theme.card.color))
            .clipShape(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous))
            .overlay(RoundedRectangle(cornerRadius: Theme.cardRadius, style: .continuous).strokeBorder(Theme.cardBorder.color, lineWidth: 1))
        }
        .disabled(!(writable || model.state == .connecting || model.savedMode))
    }

    // MARK: filter bar

    @ViewBuilder var choices: some View {
        SegmentedChoice(label: "Language", options: HistoryFilters.langs.map { (value: $0.0, title: $0.1) }, selection: ui.filters.lang) {
            ui.filters.lang = $0
            apply()
        }
        pop("Time", HistoryFilters.ranges, \.range)
        pop("Model", HistoryFilters.models, \.model, server: false)        // page-side, as on the web
        pop("Source", HistoryFilters.sources, \.source)
        pop("Status", HistoryFilters.statuses, \.status)
    }

    @ViewBuilder var switches: some View {
        // Line search (meaning, filtered lines) is web-only in S4: turning one on opens these filters there.
        lineSwitch("Search by meaning") { $0.byMeaning = true }
        lineSwitch("Include filtered lines") { $0.filtered = true }
    }

    /// A pop-up sized to its current choice (a Picker is as wide as its longest option, which wrapped the bar).
    func pop(_ label: String, _ options: [(String, String)], _ key: WritableKeyPath<HistoryFilters, String>, server: Bool = true) -> some View {
        Menu {
            Picker(label, selection: Binding(get: { ui.filters[keyPath: key] }, set: { ui.filters[keyPath: key] = $0; if server { apply() } })) {
                ForEach(options, id: \.0) { Text($0.1).tag($0.0) }
            }
            .pickerStyle(.inline)
            .labelsHidden()
        } label: {
            Text(options.first { $0.0 == ui.filters[keyPath: key] }?.1 ?? label)
        }
        .fixedSize()
        .accessibilityLabel(label)
    }

    func lineSwitch(_ label: String, _ set: @escaping (inout HistoryFilters) -> Void) -> some View {
        HStack(spacing: 6) {
            SwiftUI.Toggle(label, isOn: Binding(get: { false }, set: { on in
                guard on else { return }
                var f = ui.filters
                set(&f)
                if let u = ConsoleSection.webURL(appURL: model.appURL, route: f.webRoute) { actions.open(u) }
            }))
            .toggleStyle(SettingsSwitch())
            .labelsHidden()
            .help("Opens this search in the web console")
            Text(label).font(.system(size: 13))
        }
        .fixedSize()
    }

    // MARK: table

    var table: some View {
        Table(rows, selection: $ui.selected) {
            TableColumn("Date") { j in Text(j.dateLabel()).font(.system(size: 12, design: .monospaced)) }.width(100)
            TableColumn("File") { j in
                VStack(alignment: .leading, spacing: 1) {
                    Text(j.title).lineLimit(1).truncationMode(.tail)
                    if let s = j.subLine { Text(s).font(.system(size: 11)).foregroundStyle(.secondary).lineLimit(2) }
                }
                .help(j.subLine.map { "\(j.title)\n\($0)" } ?? j.title)
                .padding(.vertical, 3)
            }
            .width(min: 120, ideal: 190)                     // File gives way first
            TableColumn("Duration") { j in
                Text(j.duration).font(.system(size: 12, design: .monospaced)).frame(maxWidth: .infinity, alignment: .trailing)
            }
            .width(72)
            TableColumn("Language") { j in Text(j.languageWord).lineLimit(1).help(j.languageWord) }.width(min: 70, ideal: 84, max: 200)
            TableColumn("Model") { j in Text(j.modelWord).lineLimit(1).help(j.modelWord) }.width(min: 70, ideal: 76, max: 130)
            TableColumn("Source") { j in Text(j.sourceWord) }.width(76)
            TableColumn("Speed") { j in
                Text(j.speed).fontWeight(j.speed == "—" ? .regular : .semibold).foregroundStyle(j.speed == "—" ? .secondary : .primary)
                    .frame(maxWidth: .infinity, alignment: .trailing)
            }
            .width(56)
            TableColumn("Status") { j in JobStatusLabel(job: j, notSaved: model.savedMode && !model.isSaved(j.id)) }.width(min: 130, ideal: 166, max: 220)   // fits "running · 42% · Not saved"; the ideals sum to fit a 1280 pt window (~823 pt)
        }
        .font(.system(size: 13))
        .contextMenu(forSelectionType: String.self) { ids in
            if let j = ids.first.flatMap({ id in rows.first { $0.id == id } }) { menu(j) }
        } primaryAction: { ids in
            if let id = ids.first, canOpen(id) { openJob(id) }
        }
    }

    @ViewBuilder func menu(_ j: ConsoleJob) -> some View {
        let done = j.status == "done"
        Button("Open") { openJob(j.id) }.keyboardShortcut(.return, modifiers: []).disabled(!canOpen(j.id))
        Button("Download .txt") { downloadText(j) }.disabled(!done || !writable)
        Button("Copy text") { copyText(j) }.disabled(!done || !(writable || model.savedMode && model.isSaved(j.id)))
        Divider()
        // The web's Retry: a failed or cancelled job whose audio is kept (or a link it can fetch again).
        Button("Retry…") { ui.confirmRetry = j }
            .disabled(!writable || !(j.status == "failed" || j.status == "cancelled") || !(j.audioAvailable == true || j.source == "link"))
        Button("Delete…", role: .destructive) { ui.confirmDelete = j }.disabled(!writable)
    }

    /// Saved copies open only the jobs saved on this Mac (p12w-3a).
    func canOpen(_ id: String) -> Bool { !model.savedMode || model.isSaved(id) }

    /// The job page (p12d-04). A 401 asks for the password (the sheet), anything else is the alert.
    func openJob(_ id: String) {
        ui.opening = id
        ui.openSeq += 1
        let seq = ui.openSeq
        ui.jobTab = "transcript"
        ui.fullText = false
        Task { @MainActor in
            do { try await model.open(id) } catch { if ui.openSeq == seq, (error as? ConsoleError)?.status != 401 { ui.failure = consoleWords(error) } }
            if ui.openSeq == seq { ui.opening = nil }
        }
    }

    func downloadText(_ j: ConsoleJob) {
        run(ui) { try saveDownload(try await model.api.export(j.id, "txt").data, name: j.filename, ext: "txt") }
    }

    func copyText(_ j: ConsoleJob) {
        run(ui) {
            // saved copies: the saved lines (the job page's Copy text), not the server's export
            let text = model.savedMode ? Transcript.text(model.savedJob(j.id)?.segments ?? [])
                : String(decoding: try await model.api.export(j.id, "txt").data, as: UTF8.self)
            NSPasteboard.general.clearContents()
            NSPasteboard.general.setString(text, forType: .string)
        }
    }

    // MARK: states

    var skeleton: some View {
        VStack(alignment: .leading, spacing: 14) {
            ForEach(0..<6, id: \.self) { i in
                HStack(spacing: 24) {
                    ForEach([90, 220, 50, 140, 80, 60], id: \.self) { w in
                        RoundedRectangle(cornerRadius: 4).fill(Theme.chip.color).frame(width: CGFloat(w) * (i % 2 == 0 ? 1 : 0.8), height: 10)
                    }
                }
            }
        }
        .padding(16)
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("Loading recordings")
    }

    var empty: some View {
        let filtered = ui.filters.isFiltered
        return VStack(spacing: 8) {
            Image(systemName: filtered ? "magnifyingglass" : "clock").font(.system(size: 24)).foregroundStyle(.secondary).accessibilityHidden(true)
            Text(filtered ? "No recordings match" : "No recordings yet").font(.system(size: 15, weight: .bold))
            Text(filtered ? "Try another word, or widen the date range." : "Record or upload one on the Transcribe page.")
                .font(.system(size: 13)).foregroundStyle(.secondary)
            if filtered {
                Button("Clear filters") { ui.filters = HistoryFilters(); apply() }
            } else {
                Button("Open Transcribe") { ui.section = .transcribe }
            }
        }
        .padding(32)
        .frame(maxWidth: .infinity)
    }
}

/// Status = dot and word (the web's colours: ok green, failed red, running/fetching blue, queued amber, cancelled grey).
struct JobStatusLabel: View {
    var job: ConsoleJob
    /// Saved copies: this row has no saved copy (p12w-3a).
    var notSaved = false
    @Environment(\.backgroundProminence) private var prominence

    var body: some View {
        let ink: Color = prominence == .increased ? .white : {
            switch job.status {
            case "done": return Theme.ok.color
            case "failed": return Theme.error.color
            case "running", "fetching": return Theme.link.color
            case "queued": return Theme.warn.color
            default: return .secondary
            }
        }()
        HStack(spacing: 5) {
            Circle().fill(ink).frame(width: 7, height: 7)
            Text("\(job.statusWord)\(notSaved ? Text(" · Not saved").foregroundStyle(.secondary) : Text(""))").lineLimit(1)
        }
        .foregroundStyle(ink)
        .help(notSaved ? "Not saved on this Mac — open it once while online" : job.error ?? "")
        .accessibilityElement(children: .combine)
    }
}

// MARK: window

/// Opens the console window (the Dock icon shows while it is open) and connects.
@MainActor final class ConsoleWindowController: NSObject, NSWindowDelegate {
    private var window: NSWindow?
    private var model: ConsoleModel?
    /// The connect() of show()/reconnect(): cancelled on close, so a server start polls no more once the window is gone.
    private var connecting: Task<Void, Never>?
    private let ui = ConsoleViewState()
    private let config: () -> DictateConfig
    private let reviewCertificate: (CertificateIssue) -> Void
    private let log: (String) -> Void

    init(config: @escaping () -> DictateConfig, reviewCertificate: @escaping (CertificateIssue) -> Void, log: @escaping (String) -> Void) {
        self.config = config
        self.reviewCertificate = reviewCertificate
        self.log = log
    }

    /// S8, at app launch: this Mac's own server is down → `docker start` it (no window, no wait). The window's own start
    /// (Open Console…, Try Again) is ConsoleModel's.
    func startServerAtLaunch() {
        let c = config()
        guard let server = LocalServer.forThisMac(appURL: c.appURL) else { return }
        let api = ConsoleAPI(appURL: c.appURL, clientID: "mac-launch")
        Task {
            do { _ = try await api.health() } catch {
                guard let e = error as? ConsoleError, LocalServer.isDown(e) else { return }    // it answered (a 401 or a pin stop is an answer)
                log("server: down at launch — docker start \(server.container): \(await server.start())")
            }
        }
    }

    func show() {
        NSApp.setActivationPolicy(.regular)
        if let window {
            NSApp.activate()
            window.makeKeyAndOrderFront(nil)
            switch model?.state {                                       // Open Console… also asks again (not while a start is waiting)
            case .starting?, nil: break
            case .connected?, .serverNewer?: if model?.savedMode == true { reconnect() }
            default: reconnect()
            }
            return
        }
        let c = config()
        // This Mac's own server: the conf's password; another machine's: the Keychain (ConsoleModel reads it).
        let pw = !ServerURL.isRemote(c.appURL) && CredentialKind.of(secret: c.password) == .password ? c.password : ""
        let m = ConsoleModel(appURL: c.appURL, password: pw, allowPlainPassword: c.allowPlainPassword, server: LocalServer.forThisMac(appURL: c.appURL),
                             cacheRoot: ConsoleCache.defaultRoot)
        m.query = ui.filters.query()
        ConsoleModel.sweepAudio()
        ui.signInCancelled = false
        model = m
        let actions = ConsoleActions(reviewCertificate: reviewCertificate, tryAgain: { [weak self] in self?.reconnect() })
        let w = NSWindow(contentRect: NSRect(origin: .zero, size: Theme.consoleSize), styleMask: Self.style, backing: .buffered, defer: false)
        Self.dress(w, ConsoleShell(model: m, ui: ui, actions: actions))
        w.center()
        w.setFrameAutosaveName("WhisperDictateConsole")
        w.delegate = self
        window = w
        NSApp.activate()
        w.makeKeyAndOrderFront(nil)
        connecting = Task { await m.connect() }
    }

    static let style: NSWindow.StyleMask = [.titled, .closable, .miniaturizable, .resizable]

    /// The native console window around its root view (the render dresses its own window the same way).
    static func dress(_ w: NSWindow, _ root: some View) {
        w.styleMask.insert(.fullSizeContentView)                       // the sidebar runs under the unified toolbar
        w.title = "Whisper ASR"
        w.toolbarStyle = .unified
        w.isReleasedWhenClosed = false
        w.contentMinSize = NSSize(width: 900, height: 520)
        let host = NSHostingController(rootView: root)
        host.sceneBridgingOptions = [.title, .toolbars]               // navigationTitle/Subtitle, .toolbar, .searchable → the window
        w.contentViewController = host
        w.setContentSize(Theme.consoleSize)
    }

    /// Try Again, and the certificate window was answered (a trusted key now passes; a kept block shows the stop again).
    func reconnect() {
        guard let model, window != nil else { return }
        connecting?.cancel()
        model.stopFeed()
        connecting = Task { await model.connect() }
    }

    func windowWillClose(_ notification: Notification) {
        connecting?.cancel()
        connecting = nil
        if let model { leaveJob(model, ui) }
        ui.player.load(.none)
        model?.stopFeed()
        model = nil
        window = nil
        // Back to a menu-bar-only app; dictation, calls and the menu keep running.
        NSApp.setActivationPolicy(.accessory)
    }
}