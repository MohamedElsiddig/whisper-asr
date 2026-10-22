"""Editable task instructions per document kind, with the last 5 versions kept.
The locked suffix (output format, parting protocol, template) is never stored or editable."""
from __future__ import annotations

import hashlib

from ..db import Database
from ..ids import now_iso
from .prompts import DEFAULT_TASK, KINDS, LOCKED_SUFFIX, system_prompt

MAX_CHARS = 50_000
KEEP_VERSIONS = 5


class PromptInvalid(ValueError):
    pass


def default_hash(kind: str) -> str:
    return hashlib.sha256(DEFAULT_TASK[kind].encode()).hexdigest()


class PromptStore:
    def __init__(self, db: Database):
        self.db = db
        db.execute("CREATE TABLE IF NOT EXISTS prompts (kind TEXT PRIMARY KEY, text TEXT NOT NULL,"
                   " updated_at TEXT NOT NULL)")
        db.execute("CREATE TABLE IF NOT EXISTS prompt_versions (kind TEXT NOT NULL, n INTEGER NOT NULL,"
                   " text TEXT NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY (kind, n))")
        # base_default: hash of the default the owner's edit was made against. When the shipped default later
        # changes (standing rule: prompts follow the features), GET /api/prompts says default_changed and the UI
        # offers the new default (diff + "Use new default" = reset) while the owner's text stays in use.
        have = {r["name"] for r in db.all("PRAGMA table_info(prompts)")}
        if "base_default" not in have:
            db.execute("ALTER TABLE prompts ADD COLUMN base_default TEXT")
        for kind in KINDS:
            # Edits saved before this column existed were made against today's default (none changed since).
            db.execute("UPDATE prompts SET base_default=? WHERE kind=? AND base_default IS NULL",
                       (default_hash(kind), kind))

    @staticmethod
    def _kind(kind: str) -> str:
        if kind not in KINDS:
            raise KeyError(kind)
        return kind

    def task(self, kind: str) -> str:
        r = self.db.one("SELECT text FROM prompts WHERE kind=?", (self._kind(kind),))
        return r["text"] if r else DEFAULT_TASK[kind]

    def system(self, kind: str) -> str:
        """What every provider and MCP client gets: current task text + locked suffix."""
        return system_prompt(kind, self.task(kind))

    def get(self, kind: str) -> dict:
        r = self.db.one("SELECT text, updated_at, base_default FROM prompts WHERE kind=?", (self._kind(kind),))
        text = r["text"] if r else DEFAULT_TASK[kind]
        is_default = text == DEFAULT_TASK[kind]
        changed = bool(r) and not is_default and r["base_default"] != default_hash(kind)
        return {"kind": kind, "text": text, "is_default": is_default,
                "updated_at": r["updated_at"] if r else None, "locked_suffix": LOCKED_SUFFIX[kind],
                "default_changed": changed, "default_text": DEFAULT_TASK[kind] if changed else None}

    def list(self) -> list[dict]:
        return [self.get(k) for k in KINDS]

    def put(self, kind: str, text) -> dict:
        self._kind(kind)
        if not isinstance(text, str) or not text.strip():
            raise PromptInvalid("text must be non-empty")
        if len(text) > MAX_CHARS:
            raise PromptInvalid(f"text must be at most {MAX_CHARS} characters")
        now = now_iso()
        top = self.db.one("SELECT MAX(n) AS n FROM prompt_versions WHERE kind=?", (kind,))["n"] or 0
        self.db.transaction([
            ("INSERT INTO prompts(kind, text, updated_at, base_default) VALUES(?,?,?,?) ON CONFLICT(kind) DO UPDATE"
             " SET text=excluded.text, updated_at=excluded.updated_at, base_default=excluded.base_default",
             (kind, text, now, default_hash(kind))),
            ("INSERT INTO prompt_versions(kind, n, text, created_at) VALUES(?,?,?,?)", (kind, top + 1, text, now)),
            ("DELETE FROM prompt_versions WHERE kind=? AND n<=?", (kind, top + 1 - KEEP_VERSIONS)),
        ])
        return self.get(kind)

    def reset(self, kind: str) -> dict:
        self.db.execute("DELETE FROM prompts WHERE kind=?", (self._kind(kind),))
        return self.get(kind)

    def versions(self, kind: str) -> list[dict]:
        rows = self.db.all("SELECT n, text, created_at FROM prompt_versions WHERE kind=? ORDER BY n DESC",
                           (self._kind(kind),))
        current = self.task(kind)
        return [{"n": r["n"], "text": r["text"], "created_at": r["created_at"],
                 "is_current": r["text"] == current} for r in rows]

    def restore(self, kind: str, n: int) -> dict | None:
        r = self.db.one("SELECT text FROM prompt_versions WHERE kind=? AND n=?", (self._kind(kind), n))
        return self.put(kind, r["text"]) if r else None
