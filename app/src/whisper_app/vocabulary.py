"""P3.8 S1: the owner's vocabulary — names and terms sent as the Whisper prompt.

The prompt is the user's own text, then `Names and terms: a, b, c`. The user's text is sent **exactly as
`/v1` sends it** (the Arabic lead-in, never truncated); the budget (`vocabulary_budget_chars`, 550 by
default; Whisper truncates `initial_prompt` at ~223 tokens) applies to the **term list only** — a prompt
that already fills the budget leaves no room, so the terms are reported as not sent. Whole terms are
appended while they fit: the first term that does not fit **and every term after it** are dropped (a
later short term never jumps the queue), a term is never cut mid-word, and the drop is reported, never
silent.

The Arabic lead-in (`rules.prepare_prompt`) is decided on the language and the **user's** prompt alone,
so Arabic vocabulary terms cannot suppress it for a Latin prompt (docs/plans/P38-PLAN.md, "Key risks").

Final console/MCP jobs and Live sessions get the vocabulary; `/v1` and `/openai/v1` keep their own
prompt (owner decision D5, `jobs.vocabulary = 0`).

S6 adds **learning from the owner's line edits** (design change 40). A saved edit is compared with what the
line said; only a **substitution** of 1–4 words can become a candidate, the two runs must be similar
(≥ 0.5), and the corrected term must look like a name or a term (a Latin capital, or an Arabic word of 3+
letters without harakat). Rewrites, insertions, plain lowercase spelling fixes, plurals, punctuation and the
sentence's first capital are ignored, A/B compare runs and `/v1` jobs never teach anything, and nothing is
ever added to the vocabulary automatically: a candidate waits until the owner presses Add. A dismissal
blocks the same pair for 7 days.

Deleting a term is a soft delete (`deleted_at`), so the card's Undo restores the same id, order, note
and weight; `DELETE /api/vocabulary/{id}` is the permanent one. `term_key` is the Python `casefold()`
of the term (SQLite's `lower()` folds ASCII only), unique among the live rows.
"""
import difflib
import json
import re
import sqlite3
from datetime import datetime, timedelta, timezone

from .db import Database
from .fillers import is_filler_text
from .ids import now_iso, parse_iso, ulid
from .rules import prepare_prompt

BUDGET_CHARS = 550          # ~223 Whisper tokens; see docs/plans/P38-PLAN.md, "Key risks"
MAX_TERM = 80
MAX_NOTE = 500
MAX_IMPORT_CHARS = 20000    # a paste of a few hundred lines
PREFIX = "Names and terms: "
KINDS = ("term", "person", "org", "product", "place")
LANGS = ("ar", "en")
_PUBLIC = ("id", "term", "kind", "lang", "note", "enabled", "source", "weight", "created_at", "last_used_at")
_ORDER = " ORDER BY enabled DESC, weight DESC, last_used_at DESC, rowid"   # rowid: order added


class VocabularyError(ValueError):
    """A user-facing error with an HTTP status (422 validation, 409 duplicate), as services.IngestError.
    `code` is an optional machine reason for the console (e.g. `duplicate` on an accept of a term that is
    already saved); it is never used to decide the status."""

    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code


# ---------------------------------------------------------------- prompt composition
def _term_text(item) -> str:
    return " ".join(((item.get("term") if isinstance(item, dict) else item) or "").split())


def _term_id(item):
    return item.get("id") if isinstance(item, dict) else None


def _term_key(term: str) -> str:
    """Case-insensitive dedupe key: Python `casefold()` (SQLite's `lower()` folds ASCII only, so it
    would let "Café" and "café" both in)."""
    return " ".join((term or "").split()).casefold()


def plan(user_prompt, terms, language, budget_chars: int = BUDGET_CHARS, task: str = "transcribe") -> dict:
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
    base = prepare_prompt(language, (user_prompt or "").strip(), task)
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


# ---------------------------------------------------------------- learning from edits (S6)
CANDIDATES_CAP = 20              # the panel keeps the newest 20 (design 40b); older pending rows are dropped
CANDIDATE_REOPEN_DAYS = 7        # a dismissed pair only comes back after this long (a new edit re-opens it)
CANDIDATE_KEEP_DAYS = 90         # accepted/dismissed rows are history; drop them after this long
MAX_CANDIDATE_WORDS = 4          # a substitution of up to this many words can be a name/term
MIN_SIMILARITY = 0.5             # of the changed run: below this the wording changed (a rewrite, not a fix)
MAX_CANDIDATES_PER_EDIT = 5
_WORD = re.compile(r"\S+")
_EDGE = ".,!?;:،؛؟…\"'«»()[]{}-–—*"
_ARABIC = re.compile(r"[\u0600-\u06FF]")
_HARAKAT = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED\u0640]")

# Words a correction must not be made of. The English list is the frequent-word core (a "rare ≥4" token is one
# that is not here); the Arabic one is the function-word core. Filler credit lines are refused too.
EN_COMMON = frozenset("""
a about above after again against all almost also always am an and another any anyone anything are aren't around
as ask asked at back be because been before being below best better between both but by call called came can
can't cannot could couldn't day did didn't do does doesn't doing don't done down during each early even ever
every everyone everything few find first for from get gets getting go goes going gone good got great had hadn't
has hasn't have haven't having he he's head hear heard hello her here here's hers herself him himself his how
how's however i i'd i'll i'm i've if in into is isn't it it's its itself just keep kind know known last later
least less let let's like little long look lot made make makes making many may maybe me mean meet might mine more
most much must my myself near need needs never new next no nobody none nor not nothing now of off often oh ok
okay on once one only or other others our ours ourselves out over own part people per please put quite rather
really right said same saw say says see seem seen send sent she she's should shouldn't since so some someone
something sometimes soon still such sure take talk talked tell than thank thanks that that's the their theirs
them themselves then there there's these they they're thing things think this those though thought three through
time to today together too took toward two under until up us use used very via want wanted was wasn't way we
we're well were weren't what what's when where whether which while who whole whom why will with within without
won't word work would wouldn't yeah year yes yet you you're your yours yourself
""".split())
AR_STOP = frozenset("""
في من على إلى الى عن مع هذا هذه ذلك تلك التي الذي الذين أن ان إن كان كانت يكون تكون هو هي هم هن أنا انا أنت انت
نحن لكن لا ما لم لن قد كل بعض غير بين حتى إذا اذا أو او ثم كما عند عليه عليها له لها به بها كانوا يقول قالت
أنه انه أنها انها منه منها إليه اليه فيه فيها عليه عليها
""".split())


def _words(text: str) -> list[str]:
    return _WORD.findall(" ".join((text or "").split()))


def _core(word: str) -> str:
    """A token without its edge punctuation (the sentence's comma/full stop is not part of a term)."""
    return word.strip(_EDGE)


def _fold(text: str) -> str:
    return " ".join((text or "").split()).casefold()


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, _fold(a), _fold(b), autojunk=False).ratio()


def _run_text(words: list[str]) -> str:
    return " ".join(w for w in (_core(x) for x in words) if w)


def _name_like(word: str) -> bool:
    """Is one token of the corrected run name-like (design 40b rule 6)?
    Arabic: 3+ letters once harakat are removed, and not a function word. Latin: a capital (`Nawaf`,
    `GoDaddy`, `SABIC`, `iPhone`) — the original must actually change the spelling, so a plain lowercase word
    (`recieve` -> `receive`, `budget` -> `budgets`) never counts: this rule is a **name** test, not a
    spell-checker (review finding 2). A lowercase transliteration is therefore not learned; use Add by hand."""
    core = _core(word)
    if not core:
        return False
    if _ARABIC.search(core):
        letters = _HARAKAT.sub("", core)
        return len(letters) >= 3 and letters not in AR_STOP
    if not any(c.isalpha() for c in core):
        return False
    if core.casefold() in EN_COMMON:
        return False
    return len(core) >= 2 and core[0].isupper()      # a Latin name is capitalised (also ALL-CAPS / mixed case)


def _inflection_only(a: str, b: str) -> bool:
    """A plural/suffix-only change ("GoDaddy" -> "GoDaddys", "budget" -> "budgets") is not a name fix."""
    fa, fb = _fold(a), _fold(b)
    if fa == fb:
        return False                                 # only the case changed: that is the owner's spelling
    return fb in (fa + "s", fa + "es") or fa in (fb + "s", fb + "es")


def _name_like_term(term: str, from_term: str) -> bool:
    words = _words(term)
    if not words or len(words) > MAX_CANDIDATE_WORDS:
        return False
    if all(_fold(_core(w)) in EN_COMMON | AR_STOP for w in words):
        return False
    if _inflection_only(from_term, term):
        return False
    return any(_name_like(w) for w in words)


def analyse_edit(before: str, after: str) -> list[dict]:
    """Candidates from one saved line edit: `[{term, from_term, score}]`, best first, at most 5.

    Only a **replace** run of 1–4 words each side is considered — an insertion, a deletion or a whole rewrite
    (line similarity < 0.5) teaches nothing. The two runs must be similar (≥ 0.5), the corrected run must look
    name-like (a Latin capital or an Arabic word of 3+ letters), and neither run may be made only of frequent
    words/fillers. A plain lowercase spelling fix, a plural and a sentence-initial capital are all ignored.
    The term keeps the owner's spelling (case, hyphen); it must satisfy the vocabulary's own rules (no comma,
    ≤ 80 characters).
    """
    before, after = " ".join((before or "").split()), " ".join((after or "").split())
    if not before or not after or before == after:
        return []
    if _similarity(before, after) < MIN_SIMILARITY:      # rewritten, not corrected
        return []
    if is_filler_text(before) or is_filler_text(after):   # a credit line Whisper hallucinated, not the owner's
        return []
    a, b = before.split(), after.split()
    out = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "replace":
            continue
        old, new = a[i1:i2], b[j1:j2]
        if not 1 <= len(old) <= MAX_CANDIDATE_WORDS or not 1 <= len(new) <= MAX_CANDIDATE_WORDS:
            continue
        from_term, term = _run_text(old), _run_text(new)
        if not from_term or not term:
            continue
        if _fold(from_term) == _fold(term):
            # Only the case changed. A name fixed mid-line ("nawaf" -> "Nawaf") is a real correction; a capital
            # at the very start of a line is just sentence case, so it teaches nothing.
            if len(old) == 1 and i1 == 0:
                continue
        score = _similarity(from_term, term)
        if score < MIN_SIMILARITY or not _name_like_term(term, from_term) or is_filler_text(term):
            continue
        try:
            term = _clean_term(term)                     # 422 on a comma / an over-long term: not a candidate
        except VocabularyError:
            continue
        out.append({"term": term, "from_term": from_term, "score": round(score, 3)})
        if len(out) >= MAX_CANDIDATES_PER_EDIT:
            break
    return out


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

    def compose(self, language, user_prompt, task: str = "transcribe") -> tuple[str, list[str]]:
        """(prompt, the terms actually sent) for a console/MCP job or a Live session."""
        p = plan(user_prompt, self.terms(), language, self.budget(), task)
        return p["prompt"], p["sent"]

    def compose_for_job(self, language, user_prompt, job) -> tuple[str, list[str]]:
        """Runner hook: a job ingested through /v1 or /openai/v1 keeps its own prompt (decision D5)."""
        task = (job["task"] if job is not None and "task" in job.keys() else None) or "transcribe"
        if job is not None and not job["vocabulary"]:
            return prepare_prompt(language, user_prompt, task), []
        return self.compose(language, user_prompt, task)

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

    # ------------------------------------------------------------ candidates (P3.8 S6)
    # The `vocab_candidates` table, see db.SCHEMA. A row keeps its job/idx/context so the console can link back
    # to the line (`#/job/{id}?t=…`), its score, and how many saved edits produced the pair.

    @staticmethod
    def _candidate_public(r) -> dict:
        return {"id": r["id"], "term": r["term"], "from_term": r["from_term"], "job_id": r["job_id"],
                "filename": r["filename"] if "filename" in r.keys() else None, "idx": r["idx"],
                "t": r["start"], "context": r["context"], "edits": r["edits"],
                "score": r["score"], "status": r["status"], "created_at": r["created_at"],
                "updated_at": r["updated_at"]}

    def _candidate_row(self, cid: str):
        return self.store.db.one("SELECT c.*, j.filename FROM vocab_candidates c"
                                 " LEFT JOIN jobs j ON j.id=c.job_id WHERE c.id=?", (cid,))

    def candidates(self) -> list[dict]:
        """Pending suggestions, newest first, at most CANDIDATES_CAP (the panel's list)."""
        rows = self.store.db.all(
            "SELECT c.*, j.filename FROM vocab_candidates c LEFT JOIN jobs j ON j.id=c.job_id"
            " WHERE c.status='pending' ORDER BY c.updated_at DESC, c.rowid DESC LIMIT ?", (CANDIDATES_CAP,))
        return [self._candidate_public(r) for r in rows]

    def candidate(self, cid: str) -> dict | None:
        r = self._candidate_row(cid)
        return self._candidate_public(r) if r else None

    def learn(self, job_id: str, idx: int, before: str, after: str, start: float | None = None) -> list[dict]:
        """Record the candidates of one saved line edit (never writes a term).

        Skipped entirely for an A/B compare run (`parent_id`) and for a `/v1` job (`source="api"`): another
        model's wording and an external client's transcript are not the owner correcting Whisper. A pair that
        is already a live vocabulary term is skipped; the same pair twice is one row with `edits` counted.
        """
        job = self.store.db.one("SELECT parent_id, source FROM jobs WHERE id=?", (job_id,))
        if job is None or job["parent_id"] or job["source"] == "api":
            return []
        existing = {r["term_key"] for r in self.store.db.all(
            "SELECT term_key FROM vocabulary WHERE deleted_at IS NULL")}
        now = now_iso()
        saved = []
        for cand in analyse_edit(before, after):
            key = _term_key(cand["term"])
            if key in existing:
                continue
            row = self.store.db.one("SELECT * FROM vocab_candidates WHERE term_key=? AND from_key=?",
                                    (key, _term_key(cand["from_term"])))
            if row is None:
                cid = ulid()
                self.store.db.execute(
                    "INSERT INTO vocab_candidates(id, term, term_key, from_term, from_key, job_id, idx, start,"
                    " context, score, edits, status, created_at, updated_at)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?,1,'pending',?,?)",
                    (cid, cand["term"], key, cand["from_term"], _term_key(cand["from_term"]), job_id, idx,
                     start, after, cand["score"], now, now))
                saved.append(self.candidate(cid))
                continue
            if row["status"] == "pending":
                self.store.db.execute(
                    "UPDATE vocab_candidates SET term=?, term_key=?, job_id=?, idx=?, start=?, context=?, score=?,"
                    " edits=edits+1, updated_at=? WHERE id=?",
                    (cand["term"], key, job_id, idx, start, after, cand["score"], now, row["id"]))
            elif row["status"] == "accepted":
                # The term was accepted (or added by hand) and then deleted again: the correction is news again.
                if row["term_key"] in existing:
                    continue
                self.store.db.execute(
                    "UPDATE vocab_candidates SET status='pending', term_id=NULL, term=?, job_id=?, idx=?, start=?,"
                    " context=?, score=?, edits=1, updated_at=? WHERE id=?",
                    (cand["term"], job_id, idx, start, after, cand["score"], now, row["id"]))
            else:                                            # dismissed: only after the cool-off
                if _age_days(row["updated_at"]) < CANDIDATE_REOPEN_DAYS:
                    continue
                self.store.db.execute(
                    "UPDATE vocab_candidates SET status='pending', term_id=NULL, term=?, job_id=?, idx=?, start=?,"
                    " context=?, score=?, edits=1, updated_at=? WHERE id=?",
                    (cand["term"], job_id, idx, start, after, cand["score"], now, row["id"]))
            saved.append(self.candidate(row["id"]))
        if saved:
            self._prune_candidates()
        return saved

    def withdraw(self, before: str, after: str) -> int:
        """Undo of an edit: withdraw the suggestion(s) **that edit** produced (design 40b rule 4).

        `before`/`after` are the undone edit (A -> B, so an Undo is B -> A); the analysis is recomputed so only
        the pair(s) of that edit are touched — never every pending suggestion the same line happened to produce
        (review finding 1). A pair that other saves also produced keeps one fewer `edits`; at zero it is deleted.
        Accepted/dismissed rows are history and stay.
        """
        dropped = 0
        for cand in analyse_edit(before, after):
            row = self.store.db.one("SELECT id, edits FROM vocab_candidates WHERE term_key=? AND from_key=?"
                                    " AND status='pending'", (_term_key(cand["term"]),
                                                               _term_key(cand["from_term"])))
            if row is None:
                continue
            if (row["edits"] or 1) > 1:
                self.store.db.execute("UPDATE vocab_candidates SET edits=edits-1 WHERE id=?", (row["id"],))
            else:
                self.store.db.execute("DELETE FROM vocab_candidates WHERE id=?", (row["id"],))
                dropped += 1
        return dropped

    def _prune_candidates(self) -> None:
        """Keep the newest CAP pending rows; accepted/dismissed rows are dropped after KEEP_DAYS (bounded table)."""
        extra = self.store.db.all(
            "SELECT id FROM vocab_candidates WHERE status='pending' ORDER BY updated_at DESC, rowid DESC"
            " LIMIT -1 OFFSET ?", (CANDIDATES_CAP,))
        for r in extra:
            self.store.db.execute("DELETE FROM vocab_candidates WHERE id=?", (r["id"],))
        cutoff = (datetime.now(timezone.utc) - timedelta(days=CANDIDATE_KEEP_DAYS)).isoformat(
            timespec="milliseconds").replace("+00:00", "Z")
        self.store.db.execute("DELETE FROM vocab_candidates WHERE status!='pending' AND updated_at<?", (cutoff,))

    def _mark_candidate(self, cid: str, status: str, term_id: str | None = None) -> None:
        self.store.db.execute("UPDATE vocab_candidates SET status=?, term_id=?, updated_at=? WHERE id=?",
                              (status, term_id, now_iso(), cid))

    def accept(self, cid: str) -> dict:
        """Add a candidate's term to the vocabulary (`source="learned"`) and resolve the row.

        Idempotent: accepting an accepted row returns the same term. A term that is already saved is a
        `409 code="duplicate"` **and** the row is marked accepted — the suggestion is resolved either way.
        """
        row = self._candidate_row(cid)
        if row is None:
            raise VocabularyError(404, "suggestion not found")
        if row["status"] == "accepted" and row["term_id"]:
            term = self.store.row(row["term_id"])
            if term is not None:
                return {"term": term, "duplicate": False}
            self._mark_candidate(cid, "pending")             # the term was deleted since: it is news again
        live = self.store.db.one("SELECT * FROM vocabulary WHERE term_key=? AND deleted_at IS NULL",
                                 (row["term_key"],))
        if live is not None:
            self._mark_candidate(cid, "accepted", live["id"])
            raise VocabularyError(409, f'"{live["term"]}" is already in the vocabulary', code="duplicate")
        try:
            term = self.store.create(row["term"], source="learned", lang=_guess_lang(row["term"]))
        except VocabularyError as e:
            if e.status == 409:                              # raced with a manual add: the same resolution
                live = self.store.db.one("SELECT * FROM vocabulary WHERE term_key=? AND deleted_at IS NULL",
                                         (row["term_key"],))
                self._mark_candidate(cid, "accepted", live["id"] if live else None)
                raise VocabularyError(409, str(e), code="duplicate") from e
            raise
        self._mark_candidate(cid, "accepted", term["id"])
        return {"term": term, "duplicate": False}

    def dismiss(self, cid: str) -> bool:
        """Hide a suggestion; the pair can only come back after CANDIDATE_REOPEN_DAYS. Idempotent."""
        row = self._candidate_row(cid)
        if row is None:
            return False
        self.store.db.execute("UPDATE vocab_candidates SET status='dismissed', updated_at=? WHERE id=?",
                              (now_iso(), cid))
        return True

    def accept_all(self, ids: list | None = None) -> dict:
        """`POST /api/vocabulary/candidates/accept-all`: add every listed (or every pending) suggestion.

        At most CANDIDATES_CAP rows; an explicit list is validated (422 when it is not a list of ids or longer
        than the cap). Only **pending** rows are added: an accepted/dismissed id is reported in `skipped`
        (`why: "already resolved"`) instead of being silently re-added (review finding 7). Duplicates resolve
        like a single accept and are skipped too, never fatal.
        """
        if ids is not None:
            if not isinstance(ids, list) or any(not isinstance(i, str) or not i for i in ids):
                raise VocabularyError(422, "ids must be a list of suggestion ids")
            if len(ids) > CANDIDATES_CAP:
                raise VocabularyError(422, f"at most {CANDIDATES_CAP} suggestions at a time")
            rows, skipped = [], []
            seen = set()
            for cid in ids:
                if cid in seen:                       # the same id twice is one row, not an error
                    continue
                seen.add(cid)
                r = self._candidate_row(cid)
                if r is None:
                    skipped.append({"id": cid, "why": "not found"})
                elif r["status"] != "pending":
                    skipped.append({"id": cid, "why": "already resolved"})
                else:
                    rows.append(r)
        else:
            rows, skipped = self.store.db.all(
                "SELECT c.*, j.filename FROM vocab_candidates c LEFT JOIN jobs j ON j.id=c.job_id"
                " WHERE c.status='pending' ORDER BY c.updated_at DESC, c.rowid DESC LIMIT ?",
                (CANDIDATES_CAP,)), []
        terms = []
        for r in rows:
            try:
                terms.append(self.accept(r["id"])["term"])
            except VocabularyError as e:
                if e.status >= 500:
                    raise
                skipped.append({"id": r["id"], "why": "duplicate" if e.code == "duplicate" else str(e)})
        return {"added": len(terms), "terms": terms, "skipped": skipped}


def _age_days(stamp: str | None) -> float:
    if not stamp:
        return 1e9
    try:
        return (datetime.now(timezone.utc) - parse_iso(stamp)).total_seconds() / 86400
    except ValueError:
        return 1e9


def _guess_lang(term: str) -> str | None:
    """'ar' for a term with Arabic letters, else None (the language only steers the card's font)."""
    return "ar" if _ARABIC.search(term or "") else None


