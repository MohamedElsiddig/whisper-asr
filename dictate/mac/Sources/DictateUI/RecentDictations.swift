// Whisper Dictate (macOS) — #72-4 (approved 9 Nov): the menu's `Recent Dictations ›` submenu. `Click to copy`, the
// last 5 takes (`13:21  Hi Sara, thanks for the notes…   Mail`), a failed take as a disabled row with a red `Failed`,
// `Open Dictation History…`; the states Loading… · No dictations yet · Dictation history is off + `Turn On in Whisper
// ASR…` · `● Can't reach Whisper ASR` + Try Again. A click COPIES `text.copy` (never pastes); the pill then says
// `Copied · Mail 13:21` for 2 s. Pure words + one loader; StatusMenu draws them.
import DictateCore
import Foundation

/// What the submenu shows.
public enum RecentDictationsState: Equatable, Sendable {
    case loading
    case loaded(items: [RecentDictation], keepHistory: Bool)
    case unreachable
    case failed(String)
}

public enum RecentDictationsAction: Equatable, Sendable {
    case copy(id: String)
    /// `<APP_URL>/#/dictation`
    case openHistory
    /// `<APP_URL>/#/system?tab=dictation` (the Keep dictation history switch)
    case turnOn
    case tryAgain
}

public struct RecentDictationRow: Equatable, Sendable {
    public var id: String
    /// `13:21` (local time, 24 h).
    public var time: String
    /// One line, ≤ 48 characters (`…` when cut); for a failed take `No text — worker offline`.
    public var line: String
    /// The app column: the app's name, `Linux`, or nil.
    public var app: String?
    /// Disabled, with a red `Failed` in the app column.
    public var failed: Bool
    /// Disabled while the take is still being transcribed.
    public var running: Bool
    /// The line reads right to left (Arabic, Hebrew): drawn inside a bidi isolate.
    public var rtl: Bool
    /// VoiceOver: `13:21, Mail, Hi Sara…, copy`.
    public var accessibilityLabel: String
    public var enabled: Bool { !failed && !running }
}

public struct RecentDictationsMenu: Equatable, Sendable {
    public enum Entry: Equatable, Sendable {
        /// The small `Click to copy` header.
        case header(String)
        case row(RecentDictationRow)
        /// A disabled line; `error` = the red dot (`● Can't reach Whisper ASR`).
        case note(String, error: Bool)
        case action(RecentDictationsAction, String)
        case separator
    }

    public var entries: [Entry]

    public static let title = "Recent Dictations"
    public static let lineLimit = 48
    public static let openHistory = "Open Dictation History…"
    public static let copiedSeconds = 2.0

    public static func make(_ state: RecentDictationsState, timeZone: TimeZone = .current) -> RecentDictationsMenu {
        let open = Entry.action(.openHistory, openHistory)
        switch state {
        case .loading:
            return RecentDictationsMenu(entries: [.note("Loading…", error: false), .separator, open])
        case .unreachable:
            return RecentDictationsMenu(entries: [.note("Can't reach Whisper ASR", error: true), .action(.tryAgain, "Try Again")])
        case .failed:
            return RecentDictationsMenu(entries: [.note("Couldn't load dictations", error: true), .action(.tryAgain, "Try Again")])
        case let .loaded(_, keep) where !keep:
            return RecentDictationsMenu(entries: [.note("Dictation history is off", error: false),
                                                  .action(.turnOn, "Turn On in Whisper ASR…")])
        case let .loaded(items, _) where items.isEmpty:
            return RecentDictationsMenu(entries: [.note("No dictations yet", error: false), .separator, open])
        case let .loaded(items, _):
            let rows = items.prefix(AppClient.recentLimit).map { Entry.row(row($0, timeZone: timeZone)) }
            return RecentDictationsMenu(entries: [.header("Click to copy")] + rows + [.separator, open])
        }
    }

    public static func row(_ d: RecentDictation, timeZone: TimeZone = .current) -> RecentDictationRow {
        let time = d.createdAt.map { clock($0, timeZone: timeZone) } ?? "--:--"
        let app = d.appName.map(stripBidi).flatMap { $0.isEmpty ? nil : $0 } ?? (d.client == "linux" ? "Linux" : nil)
        let running = d.status == .running && d.copy == nil
        let failed = !running && d.copy == nil
        let line: String
        if running { line = "Transcribing…" }
        else if failed { line = "No text — \(reason(d.failureCode))" }
        // P8.1 item 4 (#75-5): an assistant entry shows the question; a click copies the answer (`text.copy`).
        else if d.mode == "assistant", let q = d.command { line = "? " + oneLine("“\(q)”", limit: lineLimit - 2) }
        else { line = oneLine(d.copy ?? "", limit: lineLimit) }
        let label: String
        if failed { label = "\(time), failed, \(reason(d.failureCode))" }
        else if running { label = "\(time)\(app.map { ", \($0)" } ?? ""), transcribing" }
        else { label = "\(time)\(app.map { ", \($0)" } ?? ""), \(line), copy" }
        return RecentDictationRow(id: d.id, time: time, line: line, app: app, failed: failed, running: running,
                                  rtl: !failed && !running && isRightToLeft(line), accessibilityLabel: label)
    }

    /// `worker_offline` → `worker offline`; nothing → `failed`.
    static func reason(_ code: String?) -> String {
        guard let code, !code.isEmpty else { return "failed" }
        return code.replacingOccurrences(of: "_", with: " ")
    }

    /// Review S4: the bidi embeddings / overrides / isolates (U+202A–202E, U+2066–2069) a server text could carry are
    /// dropped, so a row's own isolate always closes and the time and app never move.
    public static func stripBidi(_ s: String) -> String {
        String(String.UnicodeScalarView(s.unicodeScalars.filter { !(0x202A...0x202E).contains($0.value) && !(0x2066...0x2069).contains($0.value) }))
    }

    /// Whitespace collapsed to one line (bidi controls dropped), cut at `limit` characters with `…`.
    public static func oneLine(_ s: String, limit: Int) -> String {
        let flat = stripBidi(s).split(whereSeparator: \.isWhitespace).joined(separator: " ")
        guard flat.count > limit else { return flat }
        return String(flat.prefix(limit - 1)).trimmingCharacters(in: .whitespaces) + "…"
    }

    static func clock(_ d: Date, timeZone: TimeZone) -> String {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = timeZone
        let c = cal.dateComponents([.hour, .minute], from: d)
        return String(format: "%02d:%02d", c.hour ?? 0, c.minute ?? 0)
    }

    /// The first strong letter is Hebrew / Arabic (Syriac, Thaana, N'Ko and the presentation forms included).
    public static func isRightToLeft(_ s: String) -> Bool {
        for u in s.unicodeScalars {
            switch u.value {
            case 0x0590...0x08FF, 0xFB1D...0xFDFF, 0xFE70...0xFEFF, 0x10800...0x10FFF, 0x1E800...0x1EFFF: return true
            default:
                if u.properties.isAlphabetic { return false }
            }
        }
        return false
    }

    /// The pill after a click: `Copied · Mail 13:21` (2 s).
    public static func copiedPill(_ row: RecentDictationRow) -> PillContent {
        let what = [row.app, row.time].compactMap { $0 }.joined(separator: " ")
        return PillContent(title: "Copied · \(what)", subtitle: "", dwell: copiedSeconds,
                           tooltip: "Copied to the clipboard — press ⌘V to paste")
    }
}

/// Loads the submenu: `GET /v1/dictations?limit=5` when the menu opens. The list is kept until the next take ends (or a
/// minute passes, or it failed), and stays on screen while a refresh runs, so `Loading…` only shows the first time.
@MainActor public final class RecentDictationsLoader {
    public static let maxAge = 60.0
    public private(set) var state: RecentDictationsState = .loading
    public private(set) var fetches = 0
    /// The submenu changed.
    public var onChange: (@MainActor (RecentDictationsMenu) -> Void)? = nil
    private let client: @MainActor () -> AppClient?
    private let now: @MainActor () -> Double
    private var fetchedAt: Double? = nil
    private var stale = true
    private var gen = 0
    private var running: Task<Void, Never>? = nil
    public let timeZone: TimeZone

    public init(client: @escaping @MainActor () -> AppClient?, timeZone: TimeZone = .current,
                now: @escaping @MainActor () -> Double = { ProcessInfo.processInfo.systemUptime }) {
        self.client = client
        self.timeZone = timeZone
        self.now = now
    }

    public var menu: RecentDictationsMenu { RecentDictationsMenu.make(state, timeZone: timeZone) }

    /// A take ended (or the app address changed): the next opening reads the list again.
    public func invalidate() { stale = true }

    var needsFetch: Bool {
        if stale { return true }
        guard case .loaded = state, let at = fetchedAt else { return true }
        return now() - at > Self.maxAge
    }

    /// The menu is opening. Returns the read's task (tests await it), nil when the cached list is fresh.
    @discardableResult
    public func menuWillOpen() -> Task<Void, Never>? {
        guard needsFetch else { return nil }
        return fetch()
    }

    /// Try Again (and the first opening).
    @discardableResult
    public func fetch() -> Task<Void, Never>? {
        guard let client = client() else { return nil }
        if case .loaded = state {} else { set(.loading) }
        gen += 1
        let g = gen
        fetches += 1
        stale = false
        running?.cancel()
        let task = Task { [weak self] in
            let answer = await client.recentDictations()
            guard let self, g == self.gen else { return }
            switch answer {
            case let .list(items, keep):
                self.fetchedAt = self.now()
                self.set(.loaded(items: items, keepHistory: keep))
            case .unreachable:
                self.fetchedAt = nil
                self.set(.unreachable)
            case let .failed(why):
                self.fetchedAt = nil
                self.set(.failed(why))
            }
        }
        running = task
        return task
    }

    /// The row behind a click (nil when the list changed under the menu or the take has no text).
    public func item(_ id: String) -> (row: RecentDictationRow, text: String)? {
        guard case let .loaded(items, keep) = state, keep, let d = items.first(where: { $0.id == id }),
              let text = d.copy else { return nil }
        return (RecentDictationsMenu.row(d, timeZone: timeZone), text)
    }

    private func set(_ s: RecentDictationsState) {
        guard s != state else { return }
        state = s
        onChange?(menu)
    }
}
