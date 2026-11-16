"""P9 B5: what the Mac (and later Linux) dictation app does with notes (docs/API-CONTRACT.md "P9 ... -> Mac").

`append` adds one `**HH:MM** text` line to the one Inbox note in Personal; `undo` takes it away again while the note
still ends with that line. The Inbox is whichever note the `notes_inbox_id` setting points at; when it is missing
(first use, deleted for good) or in Trash a new one is made. All writes go through `Notes.create` / `Notes.patch`, so
versions, the search index and the 200 000-character cap behave as for any edit. `search` serves the assistant's
`ask` scope `notes`. Note text is never logged.
"""
import re
from datetime import datetime

from .ids import now_iso, ulid
from .notes import MAX_BODY, NoteError
from .search import escape_query

INBOX_SETTING = "notes_inbox_id"
INBOX_TITLE = "Inbox"
_ENTRY = re.compile(r"^\*\*\d\d:\d\d\*\* ", re.M)

SCHEMA = """
CREATE TABLE IF NOT EXISTS note_appends (        -- one row per Mac / assistant append: Undo and idempotency
  entry_id TEXT PRIMARY KEY, note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  api_key_id TEXT, dictation_id TEXT, text TEXT NOT NULL, line TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS note_appends_take ON note_appends(dictation_id, api_key_id);
"""


class NotesMac:
    def __init__(self, db, notes, now=None):
        self.db, self.notes = db, notes
        self.now = now or (lambda: datetime.now().astimezone())     # shortcut: the server's clock zone, not the Mac's
        with db.locked():
            db.conn.executescript(SCHEMA)

    def _inbox(self):
        """The live Inbox note row, or None (never set, deleted for good, or in Trash)."""
        nid = self.db.get_setting(INBOX_SETTING)
        return self.db.one("SELECT * FROM notes WHERE id=? AND deleted_at IS NULL", (nid,)) if nid else None

    def _answer(self, entry_id: str, note_id: str) -> dict:
        n = self.notes.get(note_id)
        folder = next(f["name"] for f in self.notes.folders() if f["id"] == n["folder_id"])
        return {"note_id": note_id, "entry_id": entry_id, "title": n["title"], "folder": folder,
                "entries": len(_ENTRY.findall(n["body"]))}

    def append(self, text: str, *, key_id: str | None, dictation_id: str | None = None) -> dict:
        text = (text or "").strip()
        if not text:
            raise NoteError(422, "invalid", "text is required")
        if len(text) > MAX_BODY:
            raise NoteError(413, "too_long", f"a note is at most {MAX_BODY} characters")
        line = f"**{self.now():%H:%M}** {text}"
        with self.db.locked():
            if dictation_id:        # the same take from the same key appends once (another text is a new entry)
                seen = self.db.one("SELECT entry_id, note_id FROM note_appends"
                                   " WHERE dictation_id=? AND api_key_id IS ? AND text=?", (dictation_id, key_id, text))
                if seen:
                    return self._answer(seen["entry_id"], seen["note_id"])
            inbox = self._inbox()
            if inbox is None:
                note_id = self.notes.create(title=INBOX_TITLE, body=line, folder_id="personal")["id"]
                self.db.set_setting(INBOX_SETTING, note_id)
            else:
                note_id = inbox["id"]
                self.notes.patch(note_id, {"body": f"{inbox['body']}\n{line}" if inbox["body"] else line})
            entry_id = ulid()
            self.db.execute("INSERT INTO note_appends(entry_id, note_id, api_key_id, dictation_id, text, line,"
                            " created_at) VALUES(?,?,?,?,?,?,?)",
                            (entry_id, note_id, key_id, dictation_id, text, line, now_iso()))
            return self._answer(entry_id, note_id)

    def undo(self, entry_id: str, *, key_id: str | None) -> None:
        with self.db.locked():
            e = self.db.one("SELECT * FROM note_appends WHERE entry_id=?", (entry_id,))
            if e is None or e["api_key_id"] != key_id:
                raise NoteError(404, "entry_not_found", "entry not found")
            n = self.db.one("SELECT body, deleted_at FROM notes WHERE id=?", (e["note_id"],))
            if n["deleted_at"] or not n["body"].endswith(e["line"]):      # trashed or edited since: leave it alone
                raise NoteError(409, "edited", "the note was edited after the entry was added")
            body = n["body"][:-len(e["line"])]
            self.notes.patch(e["note_id"], {"body": body[:-1] if body.endswith("\n") else body})
            self.db.execute("DELETE FROM note_appends WHERE entry_id=?", (entry_id,))

    def search(self, words: list[str], limit: int) -> list[dict]:
        """Live notes whose title, body or summary hold any of the words (the most matches first), as assistant hits."""
        rows = self.db.all(
            "SELECT n.id, n.title, n.updated_at, snippet(notes_fts, -1, '', '', '…', 24) AS snip FROM notes_fts"
            " JOIN notes n ON n.id=notes_fts.note_id WHERE notes_fts MATCH ? AND n.deleted_at IS NULL"
            " ORDER BY bm25(notes_fts) LIMIT ?", (" OR ".join(escape_query(w) for w in words), limit))
        return [{"note_id": r["id"], "title": r["title"], "snippet": r["snip"], "when": r["updated_at"][:10]}
                for r in rows]
