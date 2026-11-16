// Whisper Dictate (macOS) — P9 M1 (#79-13 A, #79-14, Q7): the pill after Add Last Dictation to Notes, and where Open /
// Open Notes go. `Added to Notes · Inbox · Personal · 13:02 [Undo] [Open]` (Undo 8 s, API-CONTRACT "P9" → Mac); a 404
// says the server has no Notes yet; a 409 `edited` says the note changed so Undo was refused.
import DictateCore
import Foundation

public enum NotesPill {
    /// The Undo window (the contract's 8 s).
    public static let undoSeconds = 8.0

    public static func added(_ n: NoteAppend, at d: Date = Date(), timeZone: TimeZone = .current) -> PillContent {
        var c = PillContent(title: "Added to Notes",
                            subtitle: "\(n.title) · \(n.folder) · \(RecentDictationsMenu.clock(d, timeZone: timeZone))",
                            action: .undoNote, dwell: undoSeconds,
                            tooltip: "Added to the \(n.title) note (\(n.entries) entries) — Undo takes it out again")
        c.secondAction = .openNote
        return c
    }

    public static func undone(_ n: NoteAppend) -> PillContent {
        PillContent(title: "Removed from Notes", subtitle: "\(n.title) · \(n.folder)", dwell: PillContent.noticeHide)
    }

    /// `undo`: the failure was the Undo's (else the append's).
    public static func failed(_ f: NotesFailure, appURL: String, undo: Bool = false) -> PillContent {
        let host = host(appURL)
        var action: PillAction? = nil
        let line: String
        switch f {
        case .olderServer: line = NotesPill.olderServer(host)
        case .entryGone: line = "Already removed from the note"
        case .edited:
            line = "The note was edited since"
            action = .openNote
        case .tooLong: line = "The Inbox note is full"
        case .signInRefused:
            line = "Sign-in refused — check Settings → Server"
            action = .openServerSettings
        case .unreachable: line = "Can't reach \(ServerURL.isRemote(appURL) ? host : UIText.hostPort(appURL))"
        case let .failed(d): line = UIText.oneLine(d)
        }
        if undo, f == .unreachable || { if case .failed = f { return true }; return false }() { action = .undoNote }  // try again
        return PillContent(title: undo ? "Couldn't undo" : "Couldn't add to notes", subtitle: line, tone: .error,
                           action: action, dwell: PillContent.errorHide, tooltip: line)
    }

    public static func olderServer(_ host: String) -> String { "\(host) has no Notes yet (older Whisper ASR)" }

    /// `Whisper ASR` on this Mac, else the remote's host name.
    public static func host(_ appURL: String) -> String {
        ServerURL.isRemote(appURL) ? ServerURL.displayHost(of: appURL) : "Whisper ASR"
    }

    /// `<APP_URL>/#/note/<note_id>` (Q2: the page of a note without a recording), else `/#/notes` (79-14) — through the
    /// assistant's console-path rule (an id that is not url-safe is never put into the path).
    public static func url(appURL: String, noteID: String? = nil) -> URL? {
        let path = noteID.flatMap { DictationID.isValid($0) ? "/#/note/\($0)" : nil } ?? "/#/notes"
        return AssistantRules.openURL(appURL: appURL, path: path)
    }
}
