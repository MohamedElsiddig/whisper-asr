// P9 M1 (#79-13 A, #79-14, #79-15 confirm, Q7): Add Last Dictation to Notes. The shared vectors (dictate/testdata/
// notes.json): the append body and every append / undo answer → kind + pill; the pill's words, Undo and Open; the
// note links; the paired key on a remote server; and the round trip against the in-process fake app (never the live app).
import DictateCore
import DictateTestSupport
@testable import DictateUI
import Foundation
import Testing

enum NotesData {
    nonisolated(unsafe) static let v: [String: Any] = {
        let here = URL(fileURLWithPath: #filePath)     // …/dictate/mac/Tests/DictateUITests/NotesTests.swift
        let p = here.deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
            .deletingLastPathComponent().appendingPathComponent("testdata/notes.json")
        return try! JSONSerialization.jsonObject(with: Data(contentsOf: p)) as! [String: Any]
    }()
}

@Suite("P9 Add to Notes: shared vectors, pill, links, fake app")
struct NotesTests {
    static let local = "http://127.0.0.1:9000"

    @Test func theAppendBodyIsTheVectors() throws {
        let client = AppClient(config: DictateConfig(), secrets: MemorySecretStore())
        for c in NotesData.v["request"] as! [[String: Any]] {
            let req = try client.noteAppendRequest(c["text"] as! String, dictationID: c["dictation_id"] as? String)
            let body = try JSONSerialization.jsonObject(with: req.body) as! NSDictionary
            #expect(body == (c["body"] as! NSDictionary), "\(c["text"]!)")
            #expect(req.method == "POST" && req.url.path == "/v1/notes/append")
        }
    }

    @Test func everyAnswerIsClassifiedAndWorded() throws {
        let n = NoteAppend(noteID: "note-inbox-1", entryID: "entry-0001", entries: 7)
        for a in NotesData.v["answers"] as! [[String: Any]] {
            let name = a["name"] as! String
            let body = a["body"].flatMap { $0 is NSNull ? nil : try? JSONSerialization.data(withJSONObject: $0) } ?? Data()
            let resp = HTTPResponse(status: a["status"] as! Int, body: body)
            let want = (a["pill"] as! [String: Any])["title"] as! String
            let wantLine = (a["pill"] as! [String: Any])["subtitle"] as? String
            let pill: PillContent
            let kind: String
            if a["route"] as! String == "append" {
                switch AppClient.classifyNoteAppend(resp) {
                case let .success(got): kind = "added"; pill = NotesPill.added(got); #expect(got == n, "\(name)")
                case let .failure(f): kind = f.kind; pill = NotesPill.failed(f, appURL: Self.local)
                }
            } else {
                let f = (200..<300).contains(resp.status) ? nil : AppClient.notesFailure(resp)
                kind = f?.kind ?? "undone"
                pill = f.map { NotesPill.failed($0, appURL: Self.local, undo: true) } ?? NotesPill.undone(n)
            }
            #expect(kind == a["kind"] as? String, "\(name)")
            #expect(pill.title == want, "\(name): \(pill.title)")
            if let wantLine { #expect(pill.subtitle == wantLine, "\(name): \(pill.subtitle)") }
        }
    }

    @Test func thePillSaysWhereAndOffersUndoThenOpen() throws {
        let n = NoteAppend(noteID: "note-inbox-1", entryID: "entry-0001", entries: 7)
        let at = try #require(ISO8601DateFormatter().date(from: "2026-11-13T13:02:00Z"))
        let p = NotesPill.added(n, at: at, timeZone: TimeZone(identifier: "UTC")!)
        #expect(p.title == "Added to Notes" && p.subtitle == "Inbox · Personal · 13:02")
        #expect(p.action == .undoNote && p.secondAction == .openNote && p.dwell == 8 && p.tone == .normal)
        #expect(PillAction.undoNote.label == "Undo" && PillAction.openNote.label == "Open")
        #expect(NotesPill.undone(n).title == "Removed from Notes" && NotesPill.undone(n).action == nil)
        // Q7 / 79-15: an older server, by host on a remote; the edited Undo offers Open; a refused key → Settings → Server.
        #expect(NotesPill.failed(.olderServer, appURL: "https://gpu-laptop.local:8443").subtitle
                == "gpu-laptop.local has no Notes yet (older Whisper ASR)")
        #expect(NotesPill.failed(.olderServer, appURL: Self.local).subtitle == "Whisper ASR has no Notes yet (older Whisper ASR)")
        let edited = NotesPill.failed(.edited, appURL: Self.local, undo: true)
        #expect(edited.title == "Couldn't undo" && edited.action == .openNote && edited.tone == .error)
        #expect(NotesPill.failed(.signInRefused, appURL: Self.local).action == .openServerSettings)
        #expect(NotesPill.failed(.unreachable, appURL: Self.local).subtitle == "Can't reach 127.0.0.1:9000")
    }

    @Test func linksGoToTheNoteOrTheNotesPage() {
        #expect(NotesPill.url(appURL: Self.local)?.absoluteString == "http://127.0.0.1:9000/#/notes")
        #expect(NotesPill.url(appURL: Self.local + "/", noteID: "note-inbox-1")?.absoluteString
                == "http://127.0.0.1:9000/#/note/note-inbox-1")
        #expect(NotesPill.url(appURL: Self.local, noteID: "../x?y")?.absoluteString == "http://127.0.0.1:9000/#/notes",
                "an id that is not url-safe is never put into the path")
    }

    @Test func theConfirmCardAsksToAdd() {
        var r = AssistantReply(id: "task-1", status: .confirm)
        r.intent = "note_add"
        r.confirm = AssistantReply.Confirm(token: "tok", prompt: "The venue deposit is due Friday — ask Omar.")
        let card = PillContent.confirmCard(r, AssistantPillInput())
        #expect(card.title == "Add this to your notes?" && card.buttons.map(\.label) == ["Cancel", "Add"])
        #expect(card.glyph == .ask && card.quote && card.note == "Goes to Inbox · Personal"
                && card.meta == "the model picked “add to notes” · expires in 2:00")
        #expect(card.returnAction(shownFor: 1, command: false) == nil && card.returnAction(shownFor: 1, command: true) == .confirmGo,
                "Add ⌘↩, never a plain Return")
        #expect(card.buttons.last?.filled == true)
        r.intent = "summarise"
        let other = PillContent.confirmCard(r, AssistantPillInput())
        #expect(other.glyph == .warning && other.note == nil && !other.quote && other.title == "Summarise this recording?",
                "other confirm cards unchanged")
    }

    @Test func healthSaysWhetherTheServerHasNotes() {
        for h in NotesData.v["health"] as! [[String: Any]] {
            #expect(AppClient.notesFeature(h["body"] as! [String: Any]) == h["notes"] as! Bool, "\(h["name"]!)")
        }
        for c in NotesData.v["note_commands"] as! [[String: Any]] {
            #expect(AssistantRules.isNoteAdd(c["say"] as! String) == c["note_add"] as! Bool, "\(c["say"]!)")
            if let want = c["content"] as? String { #expect(AssistantRules.noteContent(c["say"] as! String) == want, "\(c["say"]!)") }
        }
    }

    @Test func theNoteAddCardIsTheVector() throws {
        let v = NotesData.v["assistant_reply"] as! [String: Any]
        let want = v["card"] as! [String: Any]
        let r = try #require(AssistantReply.parse(v["body"] as! [String: Any]))
        var i = PillInput(phase: .answered(.done))
        i.mode = .assistant
        i.assistant.reply = r
        let card = try #require(PillContent.make(i).card)
        var ar = r
        ar.answer = AssistantReply.Answer(text: "اتصل بالبنك يوم الأحد", lang: "ar")
        i.assistant.reply = ar
        let arCard = try #require(PillContent.make(i).card)
        #expect(arCard.rtl && arCard.quote, "an Arabic quote reads right to left; the view keeps a quote card's header and note line LTR")
        i.assistant.reply = r
        #expect(card.glyph == .added && card.title == want["title"] as? String && card.body == "Ask Omar about the venue deposit before Friday.")
        #expect(card.sourcesLabel == want["line"] as? String && card.quote)
        #expect(card.sources == [AssistantCard.Link(label: want["link"] as! String, path: want["path"] as! String)])
        #expect(card.meta.hasPrefix("“add to my notes …” · ") && card.meta.range(of: #" · \d\d:\d\d$"#, options: .regularExpression) != nil,
                "understood · HH:MM: \(card.meta)")
        #expect(card.buttons.map(\.label) == want["buttons"] as! [String])
        #expect(card.returnAction(shownFor: 1, command: false) == .dismissCard, "Done ↩")
        i.assistant.shownFor = 8
        #expect(PillContent.make(i).card?.buttons.map(\.label) == want["buttons_after_8s"] as? [String], "Undo for 8 s")
    }

    @Test func anOlderServerCardOffersTryAgainAndCopy() throws {
        var i = PillInput(phase: .answered(.failed))
        i.mode = .assistant
        i.appURL = "https://gpu-laptop.local:8443"
        i.assistant.command = "add to my notes ask Omar"
        i.assistant.failure = AssistantFailure(code: "no_notes", detail: "")
        let card = try #require(PillContent.make(i).card)
        #expect(card.title == "Couldn't add to notes" && card.meta == "gpu-laptop.local has no Notes yet (older Whisper ASR)"
                && card.metaLines == 2 && card.glyph == .problem)
        #expect(card.note == "Your words are kept — copy them or try again after the update.")
        #expect(card.body == "ask Omar" && card.quote && card.buttons.map(\.label) == ["Try Again", "Copy"], "only the content")
        #expect(card.returnAction(shownFor: 1, command: false) == .copyAnswer)
    }

    @Test func aPairedRemoteSendsItsKey() async throws {
        let app = FakeApp()
        let url = try await app.start()
        defer { app.stop() }
        app.update { $0.notes = true; $0.password = "console-password"; $0.acceptedKeys = ["wak_k3x9test0123456789abcdef"] }
        var cfg = DictateConfig()
        cfg.appURL = "http://gpu-laptop.local:9000"
        cfg.password = "the-conf-password-is-never-sent"
        let t = HostMapTransport(map: ["http://gpu-laptop.local:9000": url])
        let mem = MemorySecretStore(secrets: ["http://gpu-laptop.local:9000": StoredSecret(value: "wak_k3x9test0123456789abcdef")])
        let client = AppClient(config: cfg, transport: t, secrets: mem)
        let added = try await client.appendToNotes("[sample] a note", dictationID: "3f1c2a9e-0b7d-4c55-9e21-7d4a1f0c8b26").get()
        #expect(added.entryID == "entry-0001" && added.title == "Inbox" && added.entries == 7)
        #expect(t.seen.last?.headers["Authorization"] == "Bearer wak_k3x9test0123456789abcdef")
        let sent = app.requests(path: "/v1/notes/append").last?.json
        #expect(sent?["text"] as? String == "[sample] a note" && sent?["dictation_id"] as? String == "3f1c2a9e-0b7d-4c55-9e21-7d4a1f0c8b26")
        #expect(await client.undoNoteAppend(added.entryID) == nil)
        #expect(app.requests(path: "/v1/notes/append/entry-0001").last?.method == "DELETE")
        app.update { $0.undoStatus = 409 }
        #expect(await client.undoNoteAppend(added.entryID) == .edited)
        app.update { $0.undoStatus = 404; $0.undoCode = "entry_not_found" }
        #expect(await client.undoNoteAppend(added.entryID) == .entryGone)
        #expect(await client.notesSupported() == false, "the fake's default health has no features.notes")
        app.update { $0.healthBody = #"{"status": "ok", "features": {"notes": true}}"# }
        #expect(await client.notesSupported() == true)
        app.update { $0.notesStatus = 413 }
        #expect(await client.appendToNotes("x", dictationID: nil) == .failure(.tooLong))
        app.update { $0.notes = false }
        #expect(await client.appendToNotes("x", dictationID: nil) == .failure(.olderServer), "Q7: a 404 is an older server")
        let unpaired = AppClient(config: cfg, transport: t, secrets: MemorySecretStore())
        app.update { $0.notes = true; $0.notesStatus = 200 }
        #expect(await unpaired.appendToNotes("x", dictationID: nil) == .failure(.signInRefused), "LAN needs the paired key")
    }

    @Test func noServerIsUnreachable() async {
        var cfg = DictateConfig()
        cfg.appURL = "http://127.0.0.1:9"
        let client = AppClient(config: cfg, transport: HostMapTransport(map: [:]), secrets: MemorySecretStore())
        #expect(await client.appendToNotes("x", dictationID: nil) == .failure(.unreachable))
        #expect(await client.undoNoteAppend("entry-0001") == .unreachable)
        #expect(await client.undoNoteAppend("../x") == .failed("not a valid entry id"), "never put into a path; not an older server")
        #expect(NotesPill.failed(.unreachable, appURL: Self.local, undo: true).action == .undoNote, "Undo again after a network blip")
        #expect(NotesPill.failed(.entryGone, appURL: Self.local, undo: true).action == nil)
    }
}
