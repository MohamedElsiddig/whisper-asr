"""P3.8 S1: the owner's vocabulary — names and terms sent as the Whisper prompt.

The prompt is the user's own text, then `Names and terms: a, b, c`. The user's text is sent **exactly as
`/v1` sends it** (the Arabic lead-in, never truncated); the budget (`vocabulary_budget_chars`, 550 by
default; Whisper truncates `initial_prompt` at ~223 tokens) applies to the **term list only** — a prompt
that already fills the budget leaves no room, so the terms are reported as not sent. Whole terms are
appended while they fit: the first term that does not fit **and every term after it** are dropped (a
later short term never jumps the queue), a term is never cut mid-word, and the drop is reported, never
silent.

The Arabic lead-in (`rules.prepare_prompt`) is decided on the language and the **user's** prompt alone,
so Arabic vocabulary terms cannot suppress it for a Latin prompt (docs/P38-PLAN.md, "Key risks").

Final console/MCP jobs and Live sessions get the vocabulary; `/v1` and `/openai/v1` keep their own
prompt (owner decision D5, `jobs.vocabulary = 0`). Learning terms from transcript edits is stage 6.

Deleting a term is a soft delete (`deleted_at`), so the card's Undo restores the same id, order, note
and weight; `DELETE /api/vocabulary/{id}` is the permanent one. `term_key` is the Python `casefold()`
of the term (SQLite's `lower()` folds ASCII only), unique among the live rows.
"""
import json
import sqlite3

from .db import Database
from .ids import now_iso, ulid
from .rules import prepare_prompt

BUDGET_CHARS = 550          # ~223 Whisper tokens; see docs/P38-PLAN.md, "Key risks"
MAX_TERM = 80
MAX_NOTE = 500
MAX_IMPORT_CHARS = 20000    # a paste of a few hundred lines
PREFIX = "Names and terms: "
KINDS = ("term", "person", "org", "product", "place")
LANGS = ("ar", "en")
_PUBLIC = ("id", "term", "kind", "lang", "note", "enabled", "source", "weight", "created_at", "last_used_at")
_ORDER = " ORDER BY enabled DESC, weight DESC, last_used_at DESC, rowid"   # rowid: order added


class VocabularyError(ValueError):
    """A user-facing error with an HTTP status (422 validation, 409 duplicate), as services.IngestError."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


# ---------------------------------------------------------------- prompt composition
def _term_text(item) -> str:
    return " ".join(((item.get("term") if isinstance(item, dict) else item) or "").split())


def _term_id(item):
    return item.get("id") if isinstance(item, dict) else None


def _term_key(term: str) -> str:
    """Case-insensitive dedupe key: Python `casefold()` (SQLite's `lower()` folds ASCII only, so it
    would let "Café" and "café" both in)."""
    return " ".join((term or "").split()).casefold()


def plan(user_prompt, terms, language, budget_chars: int = BUDGET_CHARS) -> dict:
    """The prompt to send and which terms fit.

    `terms` are strings, or rows ({id, term}) — `sent` / `omitted` then carry the ids. Returns
    `{prompt, chars_used, budget, sent, omitted}`. The user prompt comes first with the Arabic lead-in
    decided on it alone, and is **never cut** (it is exactly what `/v1` sends). The vocabulary follows
    in the order given, as whole terms while the **term block** fits `budget_chars` — the owner's own
    text is not part of the count, so the meter (which plans with an empty prompt) agrees with the job.
    A prompt that already fills the budget leaves no room for terms (Whisper would ignore them), so they
    are all reported as omitted. `chars_used` is the block's length (0 when no term fits).
    """
    budget = budget_chars if isinstance(budget_chars, int) and not isinstance(budget_chars, bool) \
        and budget_chars > 0 else BUDGET_CHARS
    base = prepare_prompt(language, (user_prompt or "").strip())
    room = 0 if len(base) >= budget else budget
    block = ""
    sent, omitted, full = [], [], False
    for item in terms:
        text = _term_text(item)
        if not text:
            continue
        sep = ", " if block else PREFIX
        if full or len(block) + len(sep) + len(text) > room:
            full = True                    # this term and every later one are not sent
            omitted.append(_term_id(item) or text)
            continue
        block += sep + text
        sent.append(_term_id(item) or text)
    prompt = base + ((" " if base else "") + block if block else "")
    return {"prompt": prompt, "chars_used": len(block), "budget": budget,
            "sent": sent, "omitted": omitted}


def build_prompt(user_prompt, terms, language, budget_chars: int = BUDGET_CHARS) -> tuple[str, int, int]:
    """(prompt, chars_used, omitted_count) — see plan()."""
    p = plan(user_prompt, terms, language, budget_chars)
    return p["prompt"], p["chars_used"], len(p["omitted"])


# ---------------------------------------------------------------- validation
def _clean_term(term) -> str:
    if not isinstance(term, str):
        raise VocabularyError(422, "term must be a string")
    t = " ".join(term.split())                      # a term is one line; the prompt is comma separated
    if not t:
        raise VocabularyError(422, "term must not be empty")
    if "," in t:
        # The prompt list and the txt export/import are comma separated, so a comma in a term would
        # break both (and a pasted "a,b" line already reads as term,kind).
        raise VocabularyError(422, "term must not contain a comma")
    if len(t) > MAX_TERM:
        raise VocabularyError(422, f"term must be at most {MAX_TERM} characters")
    return t


def _clean_kind(kind) -> str:
    if kind is not None and not isinstance(kind, str):
        raise VocabularyError(422, f"kind must be one of {', '.join(KINDS)}")
    k = (kind or "term").strip().lower()
    if k not in KINDS:
        raise VocabularyError(422, f"kind must be one of {', '.join(KINDS)}")
    return k


def _clean_lang(lang) -> str | None:
    if lang is not None and not isinstance(lang, str):
        raise VocabularyError(422, f"lang must be one of {', '.join(LANGS)}")
    v = (lang or "").strip().lower()
    if not v:
        return None
    if v not in LANGS:
        raise VocabularyError(422, f"lang must be one of {', '.join(LANGS)}")
    return v


def _clean_note(note) -> str | None:
    if note is None:
        return None
    if not isinstance(note, str):
        raise VocabularyError(422, "note must be a string")
    n = note.strip()
    if len(n) > MAX_NOTE:
        raise VocabularyError(422, f"note must be at most {MAX_NOTE} characters")
    return n or None


def _clean_enabled(enabled) -> int:
    if not isinstance(enabled, bool):
        raise VocabularyError(422, "enabled must be true or false")
    return int(enabled)


# ---------------------------------------------------------------- store
class VocabularyStore:
    """The `vocabulary` table. List order is the prompt order: enabled first, then weight, then most
    recently used, then oldest first — so with the S1 defaults (weight 0, never used) it is order added.

    A deleted row is kept (`deleted_at`) so the card's Undo restores the same id, order, note and weight;
    every read and every uniqueness check ignores those rows. `DELETE` is the permanent one."""

    def __init__(self, db: Database):
        self.db = db

    @staticmethod
    def _public(r) -> dict:
        return {k: (bool(r[k]) if k == "enabled" else r[k]) for k in _PUBLIC}

    def rows(self) -> list[dict]:
        return [self._public(r) for r in self.db.all("SELECT * FROM vocabulary WHERE deleted_at IS NULL"
                                                     + _ORDER)]

    def row(self, vid: str) -> dict | None:
        r = self.db.one("SELECT * FROM vocabulary WHERE id=? AND deleted_at IS NULL", (vid,))
        return self._public(r) if r else None

    def prompt_rows(self) -> list[dict]:
        """Enabled terms only, in prompt order."""
        return [self._public(r) for r in self.db.all("SELECT * FROM vocabulary WHERE enabled=1"
                                                     " AND deleted_at IS NULL"
                                                     " ORDER BY weight DESC, last_used_at DESC, rowid")]

    def _check_duplicate(self, term: str, skip_id: str | None = None) -> None:
        r = self.db.one("SELECT id FROM vocabulary WHERE term_key=? AND deleted_at IS NULL", (_term_key(term),))
        if r is not None and r["id"] != skip_id:
            raise VocabularyError(409, f'"{term}" is already in the vocabulary')

    def create(self, term, *, kind=None, lang=None, note=None, enabled=True, source="manual") -> dict:
        term = _clean_term(term)
        kind, lang, note, enabled = _clean_kind(kind), _clean_lang(lang), _clean_note(note), _clean_enabled(enabled)
        self._check_duplicate(term)
        vid = ulid()
        try:
            self.db.execute("INSERT INTO vocabulary(id, term, term_key, kind, lang, note, enabled, source, weight,"
                            " created_at) VALUES(?,?,?,?,?,?,?,?,0,?)",
                            (vid, term, _term_key(term), kind, lang, note, enabled, source, now_iso()))
        except sqlite3.IntegrityError as e:          # the unique term_key index: the same term twice
            raise VocabularyError(409, f'"{term}" is already in the vocabulary') from e
        return self.row(vid)

    def update(self, vid: str, fields: dict) -> dict | None:
        """PATCH: term, kind, lang, note, enabled, weight. None when the id is unknown or soft-deleted."""
        if self.row(vid) is None:
            return None
        new = {}
        if "term" in fields:
            new["term"] = _clean_term(fields["term"])
            new["term_key"] = _term_key(new["term"])
            self._check_duplicate(new["term"], skip_id=vid)
        if "kind" in fields:
            new["kind"] = _clean_kind(fields["kind"])
        if "lang" in fields:
            new["lang"] = _clean_lang(fields["lang"])
        if "note" in fields:
            new["note"] = _clean_note(fields["note"])
        if "enabled" in fields:
            new["enabled"] = _clean_enabled(fields["enabled"])
        if "weight" in fields:
            w = fields["weight"]
            if isinstance(w, bool) or not isinstance(w, int) or not -1000 <= w <= 1000:
                raise VocabularyError(422, "weight must be an integer between -1000 and 1000")
            new["weight"] = w
        if new:
            cols = ", ".join(f"{k}=?" for k in new)
            try:
                self.db.execute(f"UPDATE vocabulary SET {cols} WHERE id=?", (*new.values(), vid))
            except sqlite3.IntegrityError as e:      # renamed onto another live term (race with create)
                raise VocabularyError(409, f'"{new.get("term")}" is already in the vocabulary') from e
        return self.row(vid)

    def soft_delete(self, vid: str) -> bool:
        """Hide the term but keep the row (the card's Undo). False only when the id does not exist at all;
        deleting an already-deleted term is a no-op that still succeeds."""
        cur = self.db.execute("UPDATE vocabulary SET deleted_at=COALESCE(deleted_at, ?) WHERE id=?",
                              (now_iso(), vid))
        if cur.rowcount:
            return True
        return self.db.one("SELECT 1 FROM vocabulary WHERE id=?", (vid,)) is not None

    def restore(self, vid: str) -> dict | None:
        """Undo of `soft_delete`: the same id, order, note and weight come back. None when the id is unknown;
        a 409 when the term was added again in the meantime (the live row keeps the name)."""
        r = self.db.one("SELECT * FROM vocabulary WHERE id=?", (vid,))
        if r is None:
            return None
        if r["deleted_at"] is not None:
            try:
                self.db.execute("UPDATE vocabulary SET deleted_at=NULL WHERE id=?", (vid,))
            except sqlite3.IntegrityError as e:
                raise VocabularyError(409, f'"{r["term"]}" is in the vocabulary again; delete it first') from e
        return self.row(vid)

    def delete(self, vid: str) -> bool:
        """Hard delete (permanent): also removes a soft-deleted row."""
        return self.db.execute("DELETE FROM vocabulary WHERE id=?", (vid,)).rowcount > 0

    def import_text(self, text) -> dict:
        """One term per line (`term` or `term,kind,lang`); blank lines ignored; a duplicate (already saved,
        or repeated in the paste) is skipped, never written twice. Bad lines are reported, not fatal."""
        if not isinstance(text, str):
            raise VocabularyError(422, "text must be a string")
        if len(text) > MAX_IMPORT_CHARS:
            raise VocabularyError(422, f"text must be at most {MAX_IMPORT_CHARS} characters")
        seen = {_term_key(r["term"]) for r in self.db.all("SELECT term FROM vocabulary WHERE deleted_at IS NULL")}
        rows, skipped = [], []
        for line in text.splitlines():
            raw = line.strip()
            if not raw:
                continue
            parts = [p.strip() for p in raw.split(",")]
            try:
                term = _clean_term(parts[0])
                kind = _clean_kind(parts[1] if len(parts) > 1 and parts[1] else None)
                lang = _clean_lang(parts[2] if len(parts) > 2 and parts[2] else None)
            except VocabularyError as e:
                skipped.append({"term": raw[:MAX_TERM], "why": str(e)})
                continue
            key = _term_key(term)
            if key in seen:
                skipped.append({"term": term, "why": "duplicate"})
                continue
            seen.add(key)
            rows.append({"id": ulid(), "term": term, "term_key": key, "kind": kind, "lang": lang,
                         "created_at": now_iso()})
        added = []
        if rows:
            sql = ("INSERT INTO vocabulary(id, term, term_key, kind, lang, enabled, source, weight, created_at)"
                   " VALUES(?,?,?,?,?,1,'manual',0,?)")
            params = [(r["id"], r["term"], r["term_key"], r["kind"], r["lang"], r["created_at"]) for r in rows]
            try:
                self.db.executemany(sql, params)
                added = rows
            except sqlite3.IntegrityError:
                # A term was saved between the read above and this write (one connection, but another
                # request can land in between): insert row by row so the rest of the paste still lands.
                for r, p in zip(rows, params):
                    try:
                        self.db.execute(sql, p)
                    except sqlite3.IntegrityError:
                        skipped.append({"term": r["term"], "why": "duplicate"})
                    else:
                        added.append(r)
        return {"added": len(added), "skipped": skipped, "skipped_count": len(skipped),
                "terms": [self.row(r["id"]) for r in added]}

    def export(self, fmt: str) -> tuple[str, str, str]:
        """(body, media type, file name) for GET /api/vocabulary/export. Every live term (soft-deleted ones
        are left out — importing a file must round-trip the list the UI shows), in list order."""
        rows = self.rows()
        if fmt == "json":
            return json.dumps(rows, ensure_ascii=False, indent=2), "application/json", "vocabulary.json"
        return "".join(f"{r['term']}\n" for r in rows), "text/plain; charset=utf-8", "vocabulary.txt"


class Vocabulary:
    """Store + settings: the one place that decides whether terms are sent, and with which budget."""

    def __init__(self, store: VocabularyStore, settings_fn):
        self.store = store
        self.settings_fn = settings_fn      # -> runtime settings (vocabulary_on, vocabulary_budget_chars)

    def enabled(self) -> bool:
        return bool(self.settings_fn().get("vocabulary_on", True))

    def budget(self) -> int:
        v = self.settings_fn().get("vocabulary_budget_chars")
        return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else BUDGET_CHARS

    def terms(self) -> list[str]:
        """Enabled terms in prompt order ([] while the setting is off)."""
        return [r["term"] for r in self.store.prompt_rows()] if self.enabled() else []

    def compose(self, language, user_prompt) -> tuple[str, list[str]]:
        """(prompt, the terms actually sent) for a console/MCP job or a Live session."""
        p = plan(user_prompt, self.terms(), language, self.budget())
        return p["prompt"], p["sent"]

    def compose_for_job(self, language, user_prompt, job) -> tuple[str, list[str]]:
        """Runner hook: a job ingested through /v1 or /openai/v1 keeps its own prompt (decision D5)."""
        if job is not None and not job["vocabulary"]:
            return prepare_prompt(language, user_prompt), []
        return self.compose(language, user_prompt)

    def summary(self) -> dict:
        """GET /api/vocabulary: the rows, the meter and which terms the prompt would drop.
        `chars_used` is the term block's length (the same number the prompt builder appends), so the
        meter never depends on the job's own prompt; 0 while the setting is off.
        `chars_max` is the design spec's name for `budget` (design/whisper-ui/mockups/p38-vocabulary.md §7)."""
        on = self.enabled()
        p = plan("", self.store.prompt_rows() if on else [], None, self.budget())
        return {"terms": self.store.rows(), "chars_used": p["chars_used"], "budget": p["budget"],
                "chars_max": p["budget"], "omitted": len(p["omitted"]), "not_sent_ids": p["omitted"],
                "on": on}

