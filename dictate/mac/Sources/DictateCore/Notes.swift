// Whisper Dictate (macOS) — P9 M1 (design #79-13 A, Q7): Add Last Dictation to Notes. `POST /v1/notes/append
// {text, dictation_id?}` appends to the one Inbox note in Personal; `DELETE /v1/notes/append/{entry_id}` is the 8 s Undo
// (API-CONTRACT "P9 — Notes & Collaboration" → Mac). Same auth as every other call (the paired `wak_` key on a remote).
// The text is never logged or put into an error message.
import Foundation

/// The append's answer `{note_id, entry_id, title, folder, entries}`.
public struct NoteAppend: Equatable, Sendable {
    public var noteID: String
    public var entryID: String
    public var title: String
    public var folder: String
    public var entries: Int

    public init(noteID: String, entryID: String, title: String = "Inbox", folder: String = "Personal", entries: Int = 1) {
        self.noteID = noteID
        self.entryID = entryID
        self.title = title
        self.folder = folder
        self.entries = entries
    }
}

/// Why an append or an Undo did not happen (`kind` = the shared vectors' word).
public enum NotesFailure: Error, Equatable, Sendable {
    /// 404 / 405 on either route without a code: the server has no Notes yet (Q7: the menu item stays enabled).
    case olderServer
    /// Undo's 404 `entry_not_found`: the entry is gone already (or another key's).
    case entryGone
    /// 409 `edited`: the note changed after the append, so Undo is refused.
    case edited
    /// 413 `too_long`: the Inbox note is at its 200 000 character cap.
    case tooLong
    case signInRefused
    case unreachable
    case failed(String)

    public var kind: String {
        switch self {
        case .olderServer: return "older_server"
        case .entryGone: return "entry_gone"
        case .edited: return "edited"
        case .tooLong: return "too_long"
        case .signInRefused: return "sign_in"
        case .unreachable: return "unreachable"
        case .failed: return "failed"
        }
    }
}

extension AppClient {
    public static let notesAppendPath = "/v1/notes/append"

    /// The append request (exposed for tests). `dictation_id` makes it idempotent (the same take appends once).
    public func noteAppendRequest(_ text: String, dictationID: String?) throws(DictateError) -> HTTPRequest {
        var o: [String: Any] = ["text": text]
        if let dictationID, DictationID.isValid(dictationID) { o["dictation_id"] = dictationID }
        let body = (try? JSONSerialization.data(withJSONObject: o, options: [.sortedKeys])) ?? Data()
        return HTTPRequest(method: "POST", url: try url(Self.notesAppendPath),
                           headers: authorised(["Content-Type": "application/json", "Accept": "application/json"]),
                           body: body, timeout: Self.healthTimeout * 2)
    }

    /// POST /v1/notes/append. Never throws.
    public func appendToNotes(_ text: String, dictationID: String?) async -> Result<NoteAppend, NotesFailure> {
        guard let req = try? noteAppendRequest(text, dictationID: dictationID) else { return .failure(.unreachable) }
        let resp: HTTPResponse
        do { resp = try await transport.send(req) } catch { return .failure(.unreachable) }
        return Self.classifyNoteAppend(resp)
    }

    /// DELETE /v1/notes/append/{entry_id} (Undo). nil = undone.
    public func undoNoteAppend(_ entryID: String) async -> NotesFailure? {
        guard let safe = Self.taskID(entryID) else { return .failed("not a valid entry id") }
        guard let u = try? url("\(Self.notesAppendPath)/\(safe)") else { return .unreachable }
        let req = HTTPRequest(method: "DELETE", url: u, headers: authorised(["Accept": "application/json"]),
                              timeout: Self.healthTimeout * 2)
        let resp: HTTPResponse
        do { resp = try await transport.send(req) } catch { return .unreachable }
        return (200..<300).contains(resp.status) ? nil : Self.notesFailure(resp)
    }

    /// `GET /api/health` → `features.notes` (P9; absent or false = an older server). nil = no answer (unknown).
    public func notesSupported() async -> Bool? {
        guard let u = try? url("/api/health") else { return nil }
        let req = HTTPRequest(method: "GET", url: u, headers: authorised(["Accept": "application/json"]), timeout: Self.healthTimeout)
        guard let resp = try? await transport.send(req), resp.status == 200,
              let o = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any] else { return nil }
        return Self.notesFeature(o)
    }

    public static func notesFeature(_ health: [String: Any]) -> Bool {
        ((health["features"] as? [String: Any])?["notes"] as? Bool) ?? false
    }

    /// The append answer's fields (also a `done` `note_add` assistant reply's `note`).
    public static func noteAppend(_ o: [String: Any]) -> NoteAppend? {
        guard let note = o["note_id"] as? String, !note.isEmpty, let entry = o["entry_id"] as? String, !entry.isEmpty else { return nil }
        return NoteAppend(noteID: note, entryID: entry, title: (o["title"] as? String) ?? "Inbox",
                          folder: (o["folder"] as? String) ?? "Personal", entries: (o["entries"] as? Int) ?? 1)
    }

    public static func classifyNoteAppend(_ resp: HTTPResponse) -> Result<NoteAppend, NotesFailure> {
        guard resp.status == 200 || resp.status == 201 else { return .failure(notesFailure(resp)) }
        guard let o = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any], let n = noteAppend(o) else {
            return .failure(.failed("the app's answer was not a note entry"))
        }
        return .success(n)
    }

    /// The OpenAI-style error `{"error": {"message", "type", "code"}}`, as a failure.
    public static func notesFailure(_ resp: HTTPResponse) -> NotesFailure {
        let json = try? JSONSerialization.jsonObject(with: resp.body) as? [String: Any]
        let code = ((json?["error"] as? [String: Any])?["code"] as? String) ?? ""
        switch resp.status {
        case 401: return .signInRefused
        case 404 where code == "entry_not_found": return .entryGone
        case 404, 405: return .olderServer
        case 409 where code == "edited": return .edited
        case 413: return .tooLong
        default:
            let d = errorDetail(json)
            return .failed(d.isEmpty ? "the app answered HTTP \(resp.status)" : d)
        }
    }
}

extension AssistantRules {
    /// The command asks to add to notes (the server's `note_add` words, EN + AR). Only used to word an older server's
    /// refusal (the server decides the intent).
    /// shortcut: a few fixed phrases, not the server's pattern list; upgrade when B5's note_add vectors reach dictate/testdata.
    public static func isNoteAdd(_ command: String) -> Bool { notePhraseRest(flat(command)) != nil }

    /// The words to keep: what follows a LEADING add-to-notes phrase (`add to my notes: ask Omar` → `ask Omar`); the whole
    /// command when it doesn't start with one or nothing follows it.
    public static func noteContent(_ command: String) -> String {
        let f = flat(command)
        guard let rest = notePhraseRest(f) else { return f }
        let words = rest.trimmingCharacters(in: CharacterSet(charactersIn: " :,،.-—"))
        return words.isEmpty ? f : words
    }

    static let notePhrases = ["add this to my notes", "add to my notes", "add to notes", "note that", "take a note",
                              "أضف إلى ملاحظاتي", "اضف الى ملاحظاتي", "أضف الى ملاحظاتي"]

    static func flat(_ s: String) -> String { s.split(whereSeparator: \.isWhitespace).joined(separator: " ") }

    /// What follows the phrase the command starts with (optionally after "please"); nil = it doesn't start with one.
    static func notePhraseRest(_ f: String) -> Substring? {
        var c = Substring(f)
        if let r = c.range(of: "please", options: [.caseInsensitive, .anchored]) {
            c = c[r.upperBound...].drop { $0 == " " || $0 == "," }
        }
        for p in notePhrases {
            if let r = c.range(of: p, options: [.caseInsensitive, .anchored]) { return c[r.upperBound...] }
        }
        return nil
    }
}
