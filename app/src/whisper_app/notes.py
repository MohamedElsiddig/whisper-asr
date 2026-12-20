"""P9 B1: notes (docs/API-CONTRACT.md "P9 — Notes & Collaboration").

A note is the owner's own text, optionally attached to recordings (parts, `note_sources`). This module is the data
side: the schema (run at start, additive: new tables only), folders, notes, Trash, versions, the consent store, the
auto note per finished recording and the `Job.note` lookup. The routes are in `notes_api.py`.

What happens to a note when a recording is deleted is a SQLite trigger on `note_sources` (below), not app code: every
delete path (History delete, the retention sweep, Clear all) ends in `DELETE FROM jobs`, whose `ON DELETE CASCADE`
removes the `note_sources` row. Note text, titles and transcripts are never logged (ids and lengths only).
"""
import json
import logging
import os
import sqlite3
from datetime import timedelta

from .ids import now_iso, parse_iso, ulid
from .jobs import decode_cursor, encode_cursor
from .embeddings import MEANING_MIN_SCORE, EmbedError
from .search import (MARK_CLOSE, MARK_OPEN, MAX_QUERY_CHARS, SearchError, _escape_html, _meaning_snippet,
                     _normalise, escape_query)

log = logging.getLogger(__name__)

MAX_TITLE, MAX_BODY, MAX_FOLDER = 200, 200_000, 60
MAX_NOTE_HITS = 3                          # hits shown per note in a search
VERSIONS_KEPT, COALESCE_SEC, TRASH_DAYS = 20, 120, 30
AUTO_SOURCES = ("record", "upload", "link")
CONSENT_VERSION = 1
CONSENT_TEXT = {
    "en": ("Recording other people? Tell everyone on the call or in the room that you're recording, and get their OK "
           "before you start. Recording laws differ by country and state — in some places everyone has to agree. A "
           "reminder, not legal advice. Shown once; dictation never asks."),
    "ar": ("هل تسجّل أشخاصًا آخرين؟ أخبر كل من في المكالمة أو في الغرفة أنك تسجّل، واحصل على موافقتهم قبل البدء. "
           "تختلف قوانين التسجيل من بلد لآخر، وفي بعض الأماكن يجب أن يوافق الجميع. هذا تذكير وليس استشارة قانونية. "
           "يظهر مرة واحدة، ولا يظهر عند الإملاء."),
}

# P9.2: the seeded `note_templates` setting (editable in Settings; picking one is a normal PATCH body, never automatic).
# shortcut: English headings only; the frontend can translate the built-ins by id for an Arabic note, upgrade here if it must be stored
BUILTIN_TEMPLATES = [
    {"id": "one-on-one", "name": "1:1", "body": "## Updates\n\n## Blockers\n\n## My to-dos\n- [ ] "},
    {"id": "standup", "name": "Standup", "body": "## Yesterday\n\n## Today\n\n## Blockers\n"},
    {"id": "interview", "name": "Interview", "body": "## Candidate\n\n## Strengths\n\n## Concerns\n\n## Decision\n"},
    {"id": "meeting", "name": "Meeting", "body": "## Agenda\n\n## Decisions\n\n## My to-dos\n- [ ] "},
]

_NOW = "strftime('%Y-%m-%dT%H:%M:%fZ','now')"      # the same shape as ids.now_iso()
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS note_folders (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0,
  system TEXT,                                  -- personal | meetings | videos | NULL: auto-create targets survive a rename
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS note_folders_name ON note_folders(lower(name));

CREATE TABLE IF NOT EXISTS notes (
  id TEXT PRIMARY KEY, folder_id TEXT NOT NULL REFERENCES note_folders(id),
  title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
  origin TEXT NOT NULL,                         -- manual | job | mac | linux | calendar
  pinned INTEGER NOT NULL DEFAULT 0,
  ai_draft INTEGER NOT NULL DEFAULT 0,          -- 1 = the body is exactly the AI draft from the owner's own voice (stage B1)
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  recording_deleted_at TEXT, part_deleted_at TEXT, deleted_at TEXT);
CREATE INDEX IF NOT EXISTS notes_list ON notes(deleted_at, folder_id, updated_at DESC);

CREATE TABLE IF NOT EXISTS note_sources (       -- the parts: a recording belongs to one note
  note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  position INTEGER NOT NULL DEFAULT 0, added_at TEXT NOT NULL,
  PRIMARY KEY (note_id, job_id));
CREATE UNIQUE INDEX IF NOT EXISTS note_sources_job ON note_sources(job_id);
CREATE TABLE IF NOT EXISTS note_part_removed (  -- "Remove from this note": the auto-create hook must never give this job a note
  job_id TEXT PRIMARY KEY REFERENCES jobs(id) ON DELETE CASCADE);

CREATE TABLE IF NOT EXISTS note_versions (
  note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  n INTEGER NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL,
  label TEXT,                                   -- ai_draft | ai_todos: an AI write (stage B1), else NULL
  PRIMARY KEY (note_id, n));

CREATE TABLE IF NOT EXISTS note_ai (            -- summary (one row per lang) and the email draft (lang '')
  note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  kind TEXT NOT NULL, lang TEXT NOT NULL DEFAULT '', status TEXT NOT NULL,
  content TEXT, input_hash TEXT, model TEXT, engine TEXT, cloud INTEGER NOT NULL DEFAULT 0, provider TEXT,
  flags TEXT NOT NULL DEFAULT '[]', error_code TEXT, progress TEXT,
  created_at TEXT NOT NULL, finished_at TEXT,
  PRIMARY KEY (note_id, kind, lang));

CREATE TABLE IF NOT EXISTS note_chats (         -- note_id = one note; folder_id = a folder; both NULL = all notes
  id TEXT PRIMARY KEY,
  note_id TEXT REFERENCES notes(id) ON DELETE CASCADE,
  folder_id TEXT REFERENCES note_folders(id) ON DELETE CASCADE,
  title TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS note_chat_messages (
  id TEXT PRIMARY KEY, chat_id TEXT NOT NULL REFERENCES note_chats(id) ON DELETE CASCADE,
  role TEXT NOT NULL, text TEXT NOT NULL DEFAULT '', citations TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL,
  model TEXT, engine TEXT, cloud INTEGER NOT NULL DEFAULT 0, provider TEXT, flags TEXT NOT NULL DEFAULT '[]',
  error_code TEXT, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS note_chat_messages_chat ON note_chat_messages(chat_id, created_at);

CREATE TABLE IF NOT EXISTS note_sends (         -- P9.2: the "Sent" log + idempotency; never the sent text
  id TEXT PRIMARY KEY, note_id TEXT NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  connector_id TEXT NOT NULL, connector_label TEXT NOT NULL,      -- no FK: deleting a connector keeps the log
  connector_kind TEXT NOT NULL, kind TEXT NOT NULL, target TEXT NOT NULL, what TEXT, count INTEGER NOT NULL,
  urls TEXT NOT NULL DEFAULT '[]', failed TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL,                         -- sending | sent | partial (a failed send leaves no row)
  error_code TEXT, client_send_id TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS note_sends_note ON note_sends(note_id, created_at);

CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
  title, body, summary, note_id UNINDEXED, tokenize = 'unicode61 remove_diacritics 2', prefix = '2 3');

-- A part leaves its note (the recording was deleted: the cascade runs this for every delete path; or, later, "Remove
-- from this note"). The recording-gone branch is WHEN NOT EXISTS jobs; Remove-from-note never sets part_deleted_at.
-- Last part gone: an untouched auto note goes with it (origin job, and either an AI draft nobody touched (ai_draft=1 and
-- updated_at = the draft's finished_at: a pin, rename or move bumps updated_at, so those notes stay) or an empty
-- body never edited: updated_at=created_at, no versions; no summary/email or chats; a `draft` row alone does not count);
-- any other note, even a renamed, pinned or moved one, keeps itself.
DROP TRIGGER IF EXISTS note_sources_ad;
CREATE TRIGGER note_sources_ad AFTER DELETE ON note_sources BEGIN
  UPDATE notes SET part_deleted_at={_NOW} WHERE id=OLD.note_id
    AND NOT EXISTS (SELECT 1 FROM jobs WHERE id=OLD.job_id)
    AND EXISTS (SELECT 1 FROM note_sources WHERE note_id=OLD.note_id);
  DELETE FROM notes WHERE id=OLD.note_id AND origin='job'
    AND NOT EXISTS (SELECT 1 FROM note_sources WHERE note_id=OLD.note_id)
    AND NOT EXISTS (SELECT 1 FROM note_ai WHERE note_id=OLD.note_id AND kind!='draft')
    AND NOT EXISTS (SELECT 1 FROM note_chats WHERE note_id=OLD.note_id)
    AND ((ai_draft=1 AND updated_at=(SELECT finished_at FROM note_ai WHERE note_id=OLD.note_id AND kind='draft'))
         OR (body='' AND updated_at=created_at
                        AND NOT EXISTS (SELECT 1 FROM note_versions WHERE note_id=OLD.note_id)));
  UPDATE notes SET recording_deleted_at={_NOW} WHERE id=OLD.note_id
    AND NOT EXISTS (SELECT 1 FROM note_sources WHERE note_id=OLD.note_id);
END;
-- shortcut: this scans notes_fts (note_id is UNINDEXED), fine for thousands of notes; upgrade to a rowid map beyond that
CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON notes BEGIN
  DELETE FROM notes_fts WHERE note_id=OLD.id;
END;

INSERT OR IGNORE INTO note_folders(id, name, position, system, created_at, updated_at) VALUES
  ('personal', 'Personal', 0, 'personal', {_NOW}, {_NOW}),
  ('meetings', 'Meetings', 1, 'meetings', {_NOW}, {_NOW}),
  ('videos', 'Videos', 2, 'videos', {_NOW}, {_NOW});
"""

# One note per recording is made with the job's own title (its file name without the extension).
_NOTE_COLS = ("n.id, n.title, n.folder_id, n.pinned, n.origin, n.body, n.ai_draft, n.created_at, n.updated_at,"
              " n.recording_deleted_at, n.part_deleted_at, n.deleted_at")


class NoteError(Exception):
    """A refusal with its HTTP status and the contract's `code`; `extra` is merged into the error body."""

    def __init__(self, status: int, code: str, message: str, extra: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.extra = status, code, extra or {}


def owner_body(row) -> str:
    """The owner's own notes text: an unedited AI draft is not theirs (the summary and chat read it as empty)."""
    return "" if row["ai_draft"] else row["body"]


def _title_stem(filename: str) -> str:
    return (os.path.splitext(filename or "")[0].strip() or "Untitled note")[:MAX_TITLE]


def _marks(raw: str | None) -> list[dict]:
    try:
        return json.loads(raw or "[]")
    except ValueError:
        return []


def _clean(text: str) -> str:
    """Index text: diacritics out, and the private highlight markers out so a note cannot forge a <mark>."""
    return _normalise(text).replace(MARK_OPEN, "").replace(MARK_CLOSE, "")


def summary_text(content: str) -> str:
    """The words of a stored summary (purpose, subjects, outcomes, the text of next steps and discussion): what search
    indexes; never the JSON keys, refs or ids."""
    try:
        c = json.loads(content or "{}")
    except ValueError:
        return ""
    if not isinstance(c, dict):
        return ""
    return " ".join([c.get("purpose", ""), *c.get("subjects", []), *c.get("outcomes", []),
                     *(i["text"] for i in c.get("next_steps", []) + c.get("discussion", []))])


class Notes:
    def __init__(self, db):
        self.db = db
        self.search = None                      # the SearchIndex, attached by Services (transcript + meaning hits)
        self._voices: dict[str, tuple] = {}     # (signature, owner_voice) per note (see _voice)
        self.ai = None                          # set by NotesAi (B2a): the summary state and detail
        with db.locked():
            db.conn.executescript(SCHEMA)       # additive and idempotent (docs/plans/P9-BUILD-PLAN.md "Schema")
            for table, col, ddl in (("notes", "ai_draft", "INTEGER NOT NULL DEFAULT 0"), ("note_versions", "label", "TEXT")):
                if col not in {r["name"] for r in db.conn.execute(f"PRAGMA table_info({table})")}:   # a DB from before B1
                    db.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")

    # ------------------------------------------------------------------ folders
    @staticmethod
    def _folder_name(name: str) -> str:
        name = " ".join(name.split())
        if not 1 <= len(name) <= MAX_FOLDER:
            raise NoteError(422, "invalid_name", f"a folder name is 1 to {MAX_FOLDER} characters")
        return name

    def _folder(self, folder_id: str):
        r = self.db.one("SELECT * FROM note_folders WHERE id=?", (folder_id,))
        if r is None:
            raise NoteError(404, "folder_not_found", "folder not found")
        return r

    def folder_view(self, folder_id: str) -> dict:
        return next(f for f in self.folders() if f["id"] == folder_id)

    def folders(self) -> list[dict]:
        rows = self.db.all(
            "SELECT f.id, f.name, f.system, f.position, COUNT(n.id) AS count FROM note_folders f"
            " LEFT JOIN notes n ON n.folder_id=f.id AND n.deleted_at IS NULL GROUP BY f.id"
            " ORDER BY f.position, f.created_at, f.id")
        return [dict(r) for r in rows]

    def create_folder(self, name: str) -> dict:
        name, fid, at = self._folder_name(name), ulid(), now_iso()
        with self.db.locked():
            pos = self.db.one("SELECT COALESCE(MAX(position), -1) + 1 AS p FROM note_folders")["p"]
            self._write_folder("INSERT INTO note_folders(id, name, position, created_at, updated_at) VALUES(?,?,?,?,?)",
                               (fid, name, pos, at, at))
        return self.folder_view(fid)

    def update_folder(self, folder_id: str, changes: dict) -> dict:
        """`name`; `position` = the folder's new 0-based index in the whole folder order (system folders move too;
        the others shift, one transaction)."""
        self._folder(folder_id)
        at = now_iso()
        if "name" in changes:
            self._write_folder("UPDATE note_folders SET name=?, updated_at=? WHERE id=?",
                               (self._folder_name(changes["name"]), at, folder_id))
        if "position" in changes:
            with self.db.locked():
                ids = [r["id"] for r in self.db.all("SELECT id FROM note_folders WHERE id!=?"
                                                    " ORDER BY position, created_at, id", (folder_id,))]
                ids.insert(min(changes["position"], len(ids)), folder_id)
                self.db.transaction([("UPDATE note_folders SET position=?, updated_at=? WHERE id=?", (i, at, fid))
                                     for i, fid in enumerate(ids)])
        return self.folder_view(folder_id)

    def _write_folder(self, sql: str, params: tuple) -> None:
        try:
            self.db.execute(sql, params)
        except sqlite3.IntegrityError as e:        # the lower(name) unique index
            raise NoteError(409, "name_taken", "a folder with this name already exists") from e

    def delete_folder(self, folder_id: str, move_to: str | None) -> None:
        f = self._folder(folder_id)
        if f["system"]:
            raise NoteError(409, "system_folder", "Personal, Meetings and Videos can be renamed, not deleted")
        with self.db.locked():
            if move_to is not None:
                if move_to == folder_id:
                    raise NoteError(422, "invalid", "move_to must be another folder")
                self._folder(move_to)
                self.db.transaction([("UPDATE notes SET folder_id=? WHERE folder_id=?", (move_to, folder_id)),
                                     ("DELETE FROM note_folders WHERE id=?", (folder_id,))])
            elif self.db.one("SELECT 1 FROM notes WHERE folder_id=? LIMIT 1", (folder_id,)):   # Trash counts: the FK
                raise NoteError(409, "folder_not_empty", "the folder has notes: pass move_to")
            else:
                self.db.execute("DELETE FROM note_folders WHERE id=?", (folder_id,))

    # ------------------------------------------------------------------ reading notes
    def _row(self, note_id: str):
        r = self.db.one("SELECT * FROM notes WHERE id=?", (note_id,))
        if r is None:
            raise NoteError(404, "note_not_found", "note not found")
        return r

    def _live(self, note_id: str):
        """The note row, refused (409) while it is in Trash: a trashed note is read-only."""
        r = self._row(note_id)
        if r["deleted_at"]:
            raise NoteError(409, "note_in_trash", "the note is in Trash: restore it first")
        return r

    def _parts(self, note_ids: list[str]) -> dict[str, list[dict]]:
        """The parts of many notes in ONE query (no N+1); `n` = place in time order."""
        out: dict[str, list[dict]] = {i: [] for i in note_ids}
        if not note_ids:
            return out
        rows = self.db.all(
            "SELECT s.note_id, j.id, j.filename, j.created_at, j.audio_sec, j.status, j.progress, j.audio_available,"
            " j.speakers_count, j.language_detected, j.language_req, j.marks FROM note_sources s"
            " JOIN jobs j ON j.id=s.job_id WHERE s.note_id IN (%s) ORDER BY s.note_id, s.position, s.added_at, j.id"
            % ",".join("?" * len(note_ids)), note_ids)
        for r in rows:
            parts = out[r["note_id"]]
            parts.append({"id": r["id"], "n": len(parts) + 1, "filename": r["filename"], "created_at": r["created_at"],
                          "audio_sec": r["audio_sec"], "status": r["status"], "progress": round(r["progress"] or 0, 4),
                          "audio_available": bool(r["audio_available"]), "speakers": r["speakers_count"],
                          "_lang": r["language_detected"] or r["language_req"], "_marks": r["marks"]})
        return out

    def _items(self, rows) -> list[dict]:
        ids = [r["id"] for r in rows]
        parts = self._parts(ids)
        state = {r["note_id"]: r for r in self.db.all(
            "SELECT note_id, status, input_hash FROM note_ai WHERE kind='summary' AND lang='auto' AND note_id IN (%s)"
            % ",".join("?" * len(ids)), ids)} if ids else {}
        items = []
        for r in rows:
            ps = parts[r["id"]]
            secs = [p["audio_sec"] for p in ps if p["audio_sec"] is not None]
            lang = ps[0]["_lang"] if ps and ps[0]["_lang"] in ("ar", "en") else None   # shortcut: no body-language detection yet
            items.append({
                "id": r["id"], "title": r["title"], "folder_id": r["folder_id"], "pinned": bool(r["pinned"]),
                "origin": r["origin"], "preview": " ".join(r["body"].split())[:160],   # shortcut: body only, the summary purpose joins it with B2a
                "created_at": r["created_at"], "updated_at": r["updated_at"], "lang": lang,
                "jobs": [{k: v for k, v in p.items() if not k.startswith("_")} for p in ps],
                "total_sec": round(sum(secs), 3) if secs else None,
                "summary": self.ai.state(state.get(r["id"]), owner_body(r), ps) if self.ai else "none",
                "recording_deleted_at": r["recording_deleted_at"], "part_deleted_at": r["part_deleted_at"],
                "deleted_at": r["deleted_at"], "_parts": ps})
        return items

    def listing(self, *, folder=None, q="", pinned=False, trash=False, limit=50, cursor=None):
        where, params = ["n.deleted_at IS NOT NULL" if trash else "n.deleted_at IS NULL"], []
        if folder:
            where.append("n.folder_id=?")
            params.append(folder)
        if pinned:
            where.append("n.pinned=1")
        if q:
            like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(n.title LIKE ? ESCAPE '\\' OR n.body LIKE ? ESCAPE '\\')")
            params += [like, like]
        if cursor:
            c_at, c_id = decode_cursor(cursor)            # ValueError -> the route answers 422
            pin, at = int(c_at[:1]), c_at[1:]
            where.append("(n.pinned<? OR (n.pinned=? AND (n.updated_at<? OR (n.updated_at=? AND n.id<?))))")
            params += [pin, pin, at, at, c_id]
        rows = self.db.all(f"SELECT {_NOTE_COLS} FROM notes n WHERE {' AND '.join(where)}"
                           " ORDER BY n.pinned DESC, n.updated_at DESC, n.id DESC LIMIT ?", (*params, limit + 1))
        items = self._items(rows[:limit])
        nxt = None
        if len(rows) > limit:
            last = rows[limit - 1]
            nxt = encode_cursor(f"{int(last['pinned'])}{last['updated_at']}", last["id"])
        for i in items:
            del i["_parts"]
        return items, nxt

    def get(self, note_id: str, voice: bool = False) -> dict:
        """`voice=True` (the note page's GET) recomputes owner_voice; every other caller reuses the last value."""
        r = self.db.one(f"SELECT {_NOTE_COLS} FROM notes n WHERE n.id=?", (note_id,))
        if r is None:
            raise NoteError(404, "note_not_found", "note not found")
        item = self._items([r])[0]
        marks = []
        for p in item.pop("_parts"):
            marks += [{"job_id": p["id"], "t": m["t"], "note": m["note"]} for m in _marks(p["_marks"])]
        return {**item, "body": r["body"], "ai_draft": bool(r["ai_draft"]), "marks": marks,
                "draft": self.ai.draft(note_id) if self.ai else None,
                # shortcut: PATCH/append responses may show a stale owner_voice (segments aren't edited there); the next page GET fixes it
                "owner_voice": self._voice(note_id, voice),
                "summary_detail": self.ai.detail(note_id) if self.ai else None, "email": self.ai.email(note_id) if self.ai else None,
                "versions": self.db.one("SELECT COUNT(*) AS n FROM note_versions WHERE note_id=?", (note_id,))["n"],
                "sends": [{"connector_label": s["connector_label"], "connector_kind": s["connector_kind"], "target": s["target"],
                           "kind": s["kind"], "what": s["what"], "count": s["count"], "failed": len(json.loads(s["failed"])),
                           "status": s["status"], "urls": json.loads(s["urls"]), "at": s["created_at"]}
                          for s in self.db.all("SELECT * FROM note_sends WHERE note_id=? AND status!='sending'"
                                               " ORDER BY created_at DESC, rowid DESC LIMIT 10", (note_id,))]}

    def _voice(self, note_id: str, fresh: bool) -> str:
        if not self.ai:
            return "no_me"
        # cheap signature: parts, speaker runs, who is who, who is me -> the segment aggregate only reruns on a change
        sig = tuple(self.db.one(
            "SELECT COUNT(DISTINCT s.job_id) AS a, MAX(j.speakers_at) AS b,"
            " (SELECT group_concat(js.job_id || ':' || js.key || '=' || COALESCE(js.person_id, ''))"
            "  FROM job_speakers js JOIN note_sources s2 ON s2.job_id=js.job_id WHERE s2.note_id=?) AS c,"
            " (SELECT id FROM people WHERE is_me=1) AS d"
            " FROM note_sources s JOIN jobs j ON j.id=s.job_id WHERE s.note_id=?", (note_id, note_id)))
        hit = self._voices.get(note_id)
        if fresh or not hit or hit[0] != sig:
            self._voices[note_id] = (sig, self.ai.owner_voice(note_id))
        return self._voices[note_id][1]

    def for_jobs(self, job_ids: list[str]) -> dict[str, dict]:
        """`Job.note` for a page of jobs: ONE joined query (Trash keeps parts, so in_trash is shown)."""
        if not job_ids:
            return {}
        rows = self.db.all(
            "SELECT s.job_id, n.id, n.title, n.deleted_at,"
            " (SELECT COUNT(*) FROM note_sources x WHERE x.note_id=n.id AND (x.position, x.added_at, x.job_id)"
            "  <= (s.position, s.added_at, s.job_id)) AS part,"
            " (SELECT COUNT(*) FROM note_sources x WHERE x.note_id=n.id) AS parts"
            " FROM note_sources s JOIN notes n ON n.id=s.note_id WHERE s.job_id IN (%s)"
            % ",".join("?" * len(job_ids)), job_ids)
        return {r["job_id"]: {"id": r["id"], "title": r["title"], "part": r["part"], "parts": r["parts"],
                              "in_trash": r["deleted_at"] is not None} for r in rows}

    def attach(self, jobs: list[dict]) -> None:
        """Put `note` on public Job dicts (list and detail answers)."""
        found = self.for_jobs([j["id"] for j in jobs])
        for j in jobs:
            j["note"] = found.get(j["id"])

    # ------------------------------------------------------------------ writing notes
    @staticmethod
    def _check_text(title: str | None, body: str | None) -> None:
        if title is not None and len(title) > MAX_TITLE:
            raise NoteError(413, "too_long", f"a title is at most {MAX_TITLE} characters")
        if body is not None and len(body) > MAX_BODY:
            raise NoteError(413, "too_long", f"a note is at most {MAX_BODY} characters")

    def _touched(self, note_id: str) -> str:
        """An owner-side updated_at, strictly after the draft's finished_at: note_sources_ad reads equality as 'untouched'."""
        at, d = now_iso(), self.db.one("SELECT finished_at FROM note_ai WHERE note_id=? AND kind='draft'", (note_id,))
        if d and d["finished_at"] and at <= d["finished_at"]:
            at = (parse_iso(d["finished_at"]) + timedelta(milliseconds=1)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        return at

    def _version_stmts(self, note_id: str, title: str, body: str, *, force: bool = False,
                       label: str | None = None) -> list[tuple]:
        """Version rows for a saved body: typing within COALESCE_SEC of the newest version updates it; 20 are kept."""
        last = self.db.one("SELECT n, created_at, label FROM note_versions WHERE note_id=? ORDER BY n DESC LIMIT 1", (note_id,))
        now = now_iso()
        if last and not force and not last["label"] and (parse_iso(now) - parse_iso(last["created_at"])).total_seconds() < COALESCE_SEC:
            return [("UPDATE note_versions SET title=?, body=? WHERE note_id=? AND n=?", (title, body, note_id, last["n"]))]
        n = (last["n"] if last else 0) + 1
        return [("INSERT INTO note_versions(note_id, n, title, body, created_at, label) VALUES(?,?,?,?,?,?)",
                 (note_id, n, title, body, now, label)),
                ("DELETE FROM note_versions WHERE note_id=? AND n<=?", (note_id, n - VERSIONS_KEPT))]

    def _index_stmts(self, note_id: str, title: str, body: str) -> list[tuple]:
        """Replace the note's search row; the summary column is read from note_ai so an edit never wipes it."""
        summary = " ".join(summary_text(r["content"]) for r in self.db.all(
            "SELECT content FROM note_ai WHERE note_id=? AND kind='summary' AND content IS NOT NULL", (note_id,)))
        return [("DELETE FROM notes_fts WHERE note_id=?", (note_id,)),
                ("INSERT INTO notes_fts(title, body, summary, note_id) VALUES(?,?,?,?)",
                 (*(_clean(t) for t in (title, body, summary)), note_id))]

    def index_note(self, note_id: str) -> None:
        """Re-index one note (B2a calls this after it writes a summary). A missing note is a no-op."""
        with self.db.locked():
            r = self.db.one("SELECT title, body FROM notes WHERE id=?", (note_id,))
            if r:
                self.db.transaction(self._index_stmts(note_id, r["title"], r["body"]))

    def create(self, **kw) -> dict:
        with self.db.locked():                      # the held-check and the insert must not interleave with another create
            return self._create(**kw)

    def _create(self, *, title=None, body=None, folder_id=None, job_id=None) -> dict:
        self._check_text(title, body)
        title, body = (title or "").strip(), body or ""
        source = None
        if job_id is not None:
            job = self.db.one("SELECT id, filename, source FROM jobs WHERE id=?", (job_id,))
            if job is None:
                raise NoteError(404, "job_not_found", "job not found")
            held = self.db.one("SELECT n.id, n.deleted_at FROM note_sources s JOIN notes n ON n.id=s.note_id"
                               " WHERE s.job_id=?", (job_id,))
            if held:
                raise NoteError(409, "job_has_note", "this recording already has a note",
                                {"note_id": held["id"], "in_trash": held["deleted_at"] is not None})
            source, title = job["source"], title or _title_stem(job["filename"])
        folder_id = folder_id or ("videos" if source == "link" else "meetings" if job_id else "personal")
        self._folder(folder_id)
        try:
            note_id = self._insert(title or "Untitled note", body, folder_id, "job" if job_id else "manual", job_id)
        except sqlite3.IntegrityError as e:       # lost a race: the recording got its note meanwhile
            held = self.db.one("SELECT n.id, n.deleted_at FROM note_sources s JOIN notes n ON n.id=s.note_id"
                               " WHERE s.job_id=?", (job_id,))
            if job_id is None or held is None:
                raise
            raise NoteError(409, "job_has_note", "this recording already has a note",
                            {"note_id": held["id"], "in_trash": held["deleted_at"] is not None}) from e
        return self.get(note_id)

    def _insert(self, title: str, body: str, folder_id: str, origin: str, job_id: str | None) -> str:
        note_id, at = ulid(), now_iso()
        stmts = [("INSERT INTO notes(id, folder_id, title, body, origin, created_at, updated_at) VALUES(?,?,?,?,?,?,?)",
                  (note_id, folder_id, title, body, origin, at, at))]
        if job_id:
            stmts.append(("INSERT INTO note_sources(note_id, job_id, position, added_at) VALUES(?,?,0,?)",
                          (note_id, job_id, at)))
        if body:
            stmts += self._version_stmts(note_id, title, body, force=True)
        self.db.transaction(stmts + self._index_stmts(note_id, title, body))
        return note_id

    def patch(self, note_id: str, ch: dict) -> dict:
        with self.db.locked():
            r = self._live(note_id)
            base = ch.get("base_updated_at")
            if base is not None and base != r["updated_at"]:
                raise NoteError(409, "edited_elsewhere", "the note was changed elsewhere", {"note": self.get(note_id)})
            title = ch["title"].strip() if "title" in ch else None
            if title == "":
                raise NoteError(422, "invalid", "the title cannot be empty")
            self._check_text(title, ch.get("body"))
            if "folder_id" in ch:
                self._folder(ch["folder_id"])
            new = {"title": title, "body": ch.get("body"), "folder_id": ch.get("folder_id"),
                   "pinned": None if "pinned" not in ch else int(ch["pinned"])}
            sets = {k: v for k, v in new.items() if v is not None and v != r[k]}
            if not sets:
                return self.get(note_id)
            if "body" in sets:
                sets["ai_draft"] = 0                      # the owner's edit is their endorsement of the draft
            stmts = [(f"UPDATE notes SET {', '.join(f'{k}=?' for k in sets)}, updated_at=? WHERE id=?",
                      (*sets.values(), self._touched(note_id), note_id))]
            t, b = sets.get("title", r["title"]), sets.get("body", r["body"])
            if "body" in sets:
                stmts += self._version_stmts(note_id, t, b)
            if "body" in sets or "title" in sets:
                stmts += self._index_stmts(note_id, t, b)
            self.db.transaction(stmts)
        return self.get(note_id)

    # ------------------------------------------------------------------ Trash
    def delete(self, note_id: str, forever: bool) -> None:
        r = self._row(note_id)
        if forever:
            self.db.execute("DELETE FROM notes WHERE id=?", (note_id,))      # recordings are never touched
        elif r["deleted_at"]:
            raise NoteError(409, "note_in_trash", "the note is already in Trash")
        else:
            self.db.execute("UPDATE notes SET deleted_at=? WHERE id=?", (now_iso(), note_id))

    def restore(self, note_id: str) -> dict:
        if not self._row(note_id)["deleted_at"]:
            raise NoteError(409, "not_in_trash", "the note is not in Trash")
        self.db.execute("UPDATE notes SET deleted_at=NULL, updated_at=? WHERE id=?", (self._touched(note_id), note_id))   # a restore is an edit
        return self.get(note_id)

    def empty_trash(self) -> int:
        return self.db.execute("DELETE FROM notes WHERE deleted_at IS NOT NULL").rowcount

    def purge_trash(self) -> int:
        """Daily sweep: notes that sat in Trash for TRASH_DAYS go for good."""
        cutoff = (parse_iso(now_iso()) - timedelta(days=TRASH_DAYS)).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        n = self.db.execute("DELETE FROM notes WHERE deleted_at IS NOT NULL AND deleted_at<=?", (cutoff,)).rowcount
        if n:
            log.info("notes: purged %d note(s) from Trash", n)
        return n

    # ------------------------------------------------------------------ versions
    def versions(self, note_id: str) -> list[dict]:
        self._row(note_id)
        return [dict(r) for r in self.db.all(
            "SELECT n, title, length(body) AS chars, created_at, label FROM note_versions WHERE note_id=?"
            " ORDER BY n DESC LIMIT ?", (note_id, VERSIONS_KEPT))]

    def version(self, note_id: str, n: int) -> dict:
        """One stored version in full (the read-only preview); readable in Trash."""
        self._row(note_id)
        v = self.db.one("SELECT n, title, body, created_at FROM note_versions WHERE note_id=? AND n=?", (note_id, n))
        if v is None:
            raise NoteError(404, "version_not_found", "version not found")
        return dict(v)

    def restore_version(self, note_id: str, n: int, base_updated_at: str | None = None) -> dict:
        with self.db.locked():
            r = self._live(note_id)
            if base_updated_at is not None and base_updated_at != r["updated_at"]:
                raise NoteError(409, "edited_elsewhere", "the note was changed elsewhere", {"note": self.get(note_id)})
            v = self.db.one("SELECT title, body FROM note_versions WHERE note_id=? AND n=?", (note_id, n))
            if v is None:
                raise NoteError(404, "version_not_found", "version not found")
            self.db.transaction(
                [("UPDATE notes SET title=?, body=?, ai_draft=0, updated_at=? WHERE id=?",
                  (v["title"], v["body"], now_iso(), note_id))]
                + self._version_stmts(note_id, v["title"], v["body"], force=True)
                + self._index_stmts(note_id, v["title"], v["body"]))
        return self.get(note_id)

    # ------------------------------------------------------------------ search
    def search_notes(self, *, q: str = "", mode: str = "words", folder: str | None = None, limit: int = 20,
                     cursor: str | None = None) -> tuple[list[dict], str | None]:
        """Notes whose title, body, summary or recordings' transcript match; <= 3 hits each, newest edit first."""
        if mode not in ("words", "meaning"):
            raise NoteError(422, "invalid", "mode must be words or meaning")
        try:
            expr = escape_query((q or "")[:MAX_QUERY_CHARS])
        except SearchError as e:
            raise NoteError(422, "empty_query", "type at least one word of 2 or more characters") from e
        by_meaning = self._meaning_hits(q[:MAX_QUERY_CHARS]) if mode == "meaning" else {}
        extra = " OR n.id IN (%s)" % ",".join("?" * len(by_meaning)) if by_meaning else ""
        where = ["n.deleted_at IS NULL",
                 "(n.id IN (SELECT note_id FROM notes_fts WHERE notes_fts MATCH ?)"
                 " OR n.id IN (SELECT s.note_id FROM note_sources s JOIN segments_fts f ON f.job_id=s.job_id"
                 " WHERE segments_fts MATCH ? AND f.filtered=0)" + extra + ")"]
        params: list = [expr, expr, *by_meaning]
        if folder:
            where.append("n.folder_id=?")
            params.append(folder)
        if cursor:
            c_at, c_id = decode_cursor(cursor)            # ValueError -> the route answers 422
            where.append("(n.updated_at<? OR (n.updated_at=? AND n.id<?))")
            params += [c_at, c_at, c_id]
        rows = self.db.all(f"SELECT {_NOTE_COLS} FROM notes n WHERE {' AND '.join(where)}"
                           " ORDER BY n.updated_at DESC, n.id DESC LIMIT ?", (*params, limit + 1))
        page = rows[:limit]
        ids = [r["id"] for r in page]
        text, words = self._text_hits(expr, ids), self._transcript_hits(expr, ids)
        out = []
        for it in self._items(page):
            del it["_parts"]
            hs = text.get(it["id"], []) + words.get(it["id"], [])
            seen = {(h["job_id"], h["t"]) for h in hs}
            hs += [h for h in by_meaning.get(it["id"], []) if (h["job_id"], h["t"]) not in seen]
            out.append({"note": it, "hits": hs[:MAX_NOTE_HITS]})
        nxt = encode_cursor(page[-1]["updated_at"], page[-1]["id"]) if len(rows) > limit else None
        return out, nxt

    def _text_hits(self, expr: str, ids: list[str]) -> dict[str, list[dict]]:
        """title / body / summary hits of the page's notes in one query; a column hit has a marker in its snippet."""
        if not ids:
            return {}
        snips = ", ".join("snippet(notes_fts, %d, ?, ?, '…', 12)" % i for i in range(3))
        rows = self.db.all(f"SELECT note_id, {snips} FROM notes_fts WHERE notes_fts MATCH ?"
                           f" AND note_id IN ({','.join('?' * len(ids))})", [MARK_OPEN, MARK_CLOSE] * 3 + [expr, *ids])
        out: dict[str, list[dict]] = {}
        for r in rows:
            for kind, snip in zip(("title", "body", "summary"), tuple(r)[1:]):
                if MARK_OPEN in snip:
                    out.setdefault(r["note_id"], []).append(
                        {"kind": kind, "snippet": _escape_html(snip), "job_id": None, "t": None})
        return out

    def _transcript_hits(self, expr: str, ids: list[str]) -> dict[str, list[dict]]:
        """The page's notes' transcript hits, best first, in one query."""
        if not ids:
            return {}
        # shortcut: the best 1000 rows across the page are read, so a very broad query can leave a late note with fewer hits
        rows = self.db.all(
            "SELECT s.note_id, f.job_id, f.start, snippet(segments_fts, 0, ?, ?, '…', 12) AS snip"
            " FROM segments_fts f JOIN note_sources s ON s.job_id=f.job_id"
            f" WHERE segments_fts MATCH ? AND f.filtered=0 AND s.note_id IN ({','.join('?' * len(ids))})"
            " ORDER BY bm25(segments_fts), f.start LIMIT 1000", [MARK_OPEN, MARK_CLOSE, expr, *ids])
        out: dict[str, list[dict]] = {}
        for r in rows:
            out.setdefault(r["note_id"], []).append(
                {"kind": "transcript", "snippet": _escape_html(r["snip"]), "job_id": r["job_id"], "t": r["start"]})
        return out

    def _meaning_hits(self, q: str) -> dict[str, list[dict]]:
        """note_id -> transcript hits found by meaning (the existing paragraph embeddings; note text is not embedded)."""
        emb = getattr(self.search, "embeddings", None)
        if emb is None or not emb.enabled:
            raise NoteError(409, "index_off", "meaning search needs the search index")
        try:
            if emb.building or emb.status()["chunks"] == 0:
                return {}
            cands, _ = emb.candidates(q=q, per_job=MAX_NOTE_HITS, min_score=MEANING_MIN_SCORE)
        except EmbedError as e:                      # like POST /api/search: a failed model degrades to word matches
            log.warning("notes search: meaning half unavailable: %s", e)
            return {}
        jobs = {c["job_id"]: c["hits"] for c in cands}
        out: dict[str, list[dict]] = {}
        rows = self.db.all("SELECT note_id, job_id FROM note_sources WHERE job_id IN (%s)"
                           % ",".join("?" * len(jobs)), list(jobs)) if jobs else []
        for r in rows:
            out.setdefault(r["note_id"], []).extend(
                {"kind": "transcript", "snippet": _meaning_snippet(h["text"]), "job_id": r["job_id"], "t": h["start"]}
                for h in jobs[r["job_id"]])
        return out

    # ------------------------------------------------------------------ jobs <-> notes
    def check_target(self, note_id: str) -> None:
        """`note_id` on a new job: refused BEFORE any audio is stored (404 note_not_found, 409 note_in_trash)."""
        self._live(note_id)

    def remove_part(self, note_id: str, job_id: str) -> dict | None:
        """Remove from this note: the job stays in History, note-less, and is never auto-noted. The trigger handles the
        last part (an untouched auto note goes with it -> None = 204). Never sets part_deleted_at."""
        with self.db.locked():
            self._live(note_id)
            if not self.db.one("SELECT 1 FROM note_sources WHERE note_id=? AND job_id=?", (note_id, job_id)):
                raise NoteError(404, "part_not_found", "that recording is not a part of this note")
            self.db.transaction([("INSERT OR IGNORE INTO note_part_removed(job_id) VALUES(?)", (job_id,)),
                                 ("DELETE FROM note_sources WHERE note_id=? AND job_id=?", (note_id, job_id))])
            gone = self.db.one("SELECT 1 FROM notes WHERE id=?", (note_id,)) is None
        return None if gone else self.get(note_id)

    def auto_create(self, job_id: str) -> None:
        """A finished console recording gets its own note (Meetings; a link: Videos). Never dictation, API, MCP or
        Home Assistant; never a job that already has a part row (so a trashed note is not replaced)."""
        if not self.db.get_setting("notes_auto_create", True):
            return
        job = self.db.one("SELECT filename, source, parent_id FROM jobs WHERE id=?", (job_id,))
        if job is None or job["source"] not in AUTO_SOURCES or job["parent_id"]:
            return
        with self.db.locked():
            if (self.db.one("SELECT 1 FROM note_sources WHERE job_id=?", (job_id,))
                    or self.db.one("SELECT 1 FROM note_part_removed WHERE job_id=?", (job_id,))):
                return
            self._insert(_title_stem(job["filename"]), "", "videos" if job["source"] == "link" else "meetings",
                         "job", job_id)

    # ------------------------------------------------------------------ consent (stored only, never enforced)
    def consent(self) -> dict:
        got = self.db.get_setting("recording_consent") or {}
        return {"acknowledged_at": got.get("acknowledged_at"), "version": CONSENT_VERSION, "text": CONSENT_TEXT}

    def acknowledge(self) -> dict:
        if self.consent()["acknowledged_at"] is None:       # idempotent: the first time is kept
            self.db.set_setting("recording_consent", {"acknowledged_at": now_iso(), "version": CONSENT_VERSION})
        return self.consent()

    def reset_consent(self) -> dict:
        self.db.set_setting("recording_consent", {"acknowledged_at": None, "version": CONSENT_VERSION})
        return self.consent()
