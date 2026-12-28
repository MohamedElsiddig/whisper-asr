"""SQLite (WAL) via stdlib. One connection, serialised by a lock; all statements are short.

The DB file holds provider API keys, so it is chmod 600 inside the `whisper-data` volume
(see docs/ARCHITECTURE.md, "Secrets").
"""
import contextlib
import json
import logging
import os
import re
import sqlite3
import threading
from typing import Any, Callable, Iterable

from .models import COHERE, LANGUAGES

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id TEXT PRIMARY KEY,
  filename TEXT NOT NULL,
  source TEXT NOT NULL,
  size_bytes INTEGER NOT NULL,
  audio_sec REAL,
  language_req TEXT NOT NULL,
  language_detected TEXT,
  prompt TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL,
  progress REAL NOT NULL DEFAULT 0,
  eta_sec REAL,
  error TEXT,
  created_at TEXT NOT NULL,
  started_at TEXT,
  finished_at TEXT,
  recorded_at TEXT,
  processing_sec REAL,
  speed_x REAL,
  segment_count INTEGER NOT NULL DEFAULT 0,
  audio_path TEXT,
  audio_mime TEXT,
  audio_available INTEGER NOT NULL DEFAULT 1,
  docs_status TEXT NOT NULL DEFAULT 'none',
  docs_error TEXT,
  docs_files TEXT NOT NULL DEFAULT '[]',
  docs_provider_label TEXT,
  docs_model TEXT,
  chunks_total INTEGER,
  chunks_done INTEGER NOT NULL DEFAULT 0,
  chunk_bounds TEXT,
  docs_at TEXT,
  transcribed_by TEXT,
  docs_type TEXT,
  worker_req TEXT,
  worker_id TEXT,
  worker_label TEXT,
  language_source TEXT,
  channels INTEGER NOT NULL DEFAULT 1,
  filtered_count INTEGER NOT NULL DEFAULT 0,
  marks TEXT NOT NULL DEFAULT '[]',
  model_req TEXT,
  model TEXT,
  parent_id TEXT,
  mic_note TEXT,
  hidden_you INTEGER NOT NULL DEFAULT 0,
  hidden_others INTEGER NOT NULL DEFAULT 0,
  quiet TEXT,
  source_url TEXT,
  fetch_status TEXT,
  fetch_progress REAL,
  fetch_bytes INTEGER,
  fetch_total INTEGER,
  task TEXT NOT NULL DEFAULT 'transcribe',
  model_note TEXT,
  source_text TEXT
);
CREATE INDEX IF NOT EXISTS jobs_created ON jobs(created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS jobs_status ON jobs(status, created_at);
CREATE INDEX IF NOT EXISTS jobs_finished ON jobs(status, finished_at);

CREATE TABLE IF NOT EXISTS segments (
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL,
  start REAL NOT NULL,
  "end" REAL NOT NULL,
  text TEXT NOT NULL,
  speaker TEXT,
  filtered INTEGER NOT NULL DEFAULT 0,
  filter_reason TEXT,
  chunk_end REAL,
  PRIMARY KEY (job_id, idx)
) WITHOUT ROWID;

-- P3.8 S3: word search over every stored segment. A standalone FTS5 table because `segments` is WITHOUT
-- ROWID, so it cannot be the external-content table. `text` is the line with combining marks removed
-- (search._normalise: unicode61 splits Arabic words at harakat); the other columns are filters/copy, stored
-- but not indexed. Prefix indexes 2-3 serve "bud*" queries; tokens under 2 characters are dropped.
CREATE VIRTUAL TABLE IF NOT EXISTS segments_fts USING fts5(
  text,
  job_id UNINDEXED,
  idx UNINDEXED,
  start UNINDEXED,
  speaker UNINDEXED,
  filtered UNINDEXED,
  tokenize = 'unicode61 remove_diacritics 2',
  prefix = '2 3'
);

CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS metrics (
  ts TEXT NOT NULL,
  active_mem_bytes INTEGER,
  peak_mem_bytes INTEGER,
  model_loaded INTEGER
);
CREATE INDEX IF NOT EXISTS metrics_ts ON metrics(ts);

CREATE TABLE IF NOT EXISTS providers (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  label TEXT NOT NULL,
  base_url TEXT,
  model TEXT NOT NULL DEFAULT '',
  api_key TEXT,
  is_default INTEGER NOT NULL DEFAULT 0,
  enabled INTEGER NOT NULL DEFAULT 1,
  last_test_ok INTEGER,
  last_test_at TEXT,
  last_test_error TEXT,
  created_at TEXT NOT NULL
);

-- P3.8 S1: the owner's vocabulary (names and terms sent as the Whisper prompt). One list for both languages;
-- `weight` orders the prompt (stage 6 may raise a term), `source` is manual | learned (S6).
-- `term_key` = Python casefold(term), unique among live rows (SQLite's lower() folds ASCII only);
-- `deleted_at` is the soft delete the card's Undo clears (DELETE is the permanent one).
-- The two unique indexes are created in Database._migrate: on an older DB the columns are added there
-- first, and an index in SCHEMA would run before the column exists.
CREATE TABLE IF NOT EXISTS vocabulary (
  id TEXT PRIMARY KEY,
  term TEXT NOT NULL,
  term_key TEXT,
  kind TEXT DEFAULT 'term',
  lang TEXT,
  note TEXT,
  enabled INTEGER DEFAULT 1,
  source TEXT DEFAULT 'manual',
  weight INTEGER DEFAULT 0,
  created_at TEXT,
  last_used_at TEXT,
  deleted_at TEXT
);

-- P3.8 S6: one row per saved line edit (design change 39). `before` is what the line said, `after` what the
-- owner saved; the console's one-step Undo is another saved edit, so the history also answers "what did this
-- line say before the edit I just made?" and "how many lines changed since the last clean-up" (cleanup.py).
CREATE TABLE IF NOT EXISTS segment_edits (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL,
  before TEXT NOT NULL,
  after TEXT NOT NULL,
  at TEXT NOT NULL,
  undo INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS segment_edits_job ON segment_edits(job_id, at);

-- P3.8 S6: vocabulary suggestions learned from saved line edits (design change 40) — candidates only, never
-- added automatically. `term_key`/`from_key` are casefolded (vocabulary._term_key); the unique pair index means
-- the same correction twice is one row with `edits` counting the saves. Rows are kept after accept/dismiss so a
-- dismissed suggestion does not resurface immediately (vocabulary.py, reopen after 7 days).
CREATE TABLE IF NOT EXISTS vocab_candidates (
  id TEXT PRIMARY KEY,
  term TEXT NOT NULL,
  term_key TEXT NOT NULL,
  from_term TEXT NOT NULL,
  from_key TEXT NOT NULL,
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  idx INTEGER NOT NULL,
  start REAL,
  context TEXT,
  score REAL NOT NULL DEFAULT 0,
  edits INTEGER NOT NULL DEFAULT 1,
  status TEXT NOT NULL DEFAULT 'pending',
  term_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS vocab_candidates_pair ON vocab_candidates(term_key, from_key);
CREATE INDEX IF NOT EXISTS vocab_candidates_status ON vocab_candidates(status, updated_at);

-- P3.8 S7: local meaning search. One row per paragraph window (embeddings.paragraphs(): kept segments
-- grouped until a >= 2 s pause, a speaker change or the 90 s cap), never per line. `vec` is the
-- L2-normalised float32 vector as a BLOB, so cosine similarity is a dot product; `dim` and `model` are
-- stored per row so a model change (or an image with another model) never mixes vector spaces. `idx` is
-- the window's first stored segment index (a stable key within the recording). The primary key covers
-- every read and delete by job.
CREATE TABLE IF NOT EXISTS embeddings (
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  chunk INTEGER NOT NULL,
  idx INTEGER NOT NULL DEFAULT 0,
  start REAL NOT NULL,
  "end" REAL NOT NULL,
  text TEXT NOT NULL,
  model TEXT NOT NULL,
  dim INTEGER NOT NULL,
  vec BLOB NOT NULL,
  PRIMARY KEY (job_id, chunk)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS embeddings_model ON embeddings(model);

-- P10 MW2: Wyoming listeners for Home Assistant (docs/plans/WYOMING-PLAN.md §3.3, wyoming_listeners.ListenerStore).
-- One table for speech-to-text (`stt`) and text-to-speech (`tts`, served from MT on). `name_key` = casefolded
-- name (unique, like vocabulary.term_key); `port` is unique across all rows, disabled ones included, so turning a
-- listener back on can never collide. `allow` = JSON list of normalised IPs/CIDRs. No seed rows.
CREATE TABLE IF NOT EXISTS wyoming_listeners (
  id TEXT PRIMARY KEY,
  type TEXT NOT NULL DEFAULT 'stt',
  name TEXT NOT NULL,
  name_key TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  port INTEGER NOT NULL,
  language TEXT NOT NULL DEFAULT 'en',
  engine TEXT NOT NULL,
  model TEXT,
  worker_id TEXT,
  fallback_model TEXT,
  voice TEXT,
  allow TEXT NOT NULL DEFAULT '[]',
  allow_any INTEGER NOT NULL DEFAULT 0,
  keep_in_history INTEGER NOT NULL DEFAULT 0,
  vocabulary INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS wyoming_listeners_port ON wyoming_listeners(port);

-- API keys per client (api_keys.py). Only the sha256 of a key is stored (`key_hash`), plus its lookup `prefix`
-- (`wak_<id>`; a legacy row has a synthetic one). `scopes` = CSV of v1 | mcp | lm_proxy. `api_key_usage` = one
-- counter row per key and UTC day. Reverse: DROP TABLE api_key_usage; DROP TABLE api_keys.
CREATE TABLE IF NOT EXISTS api_keys (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  prefix TEXT NOT NULL UNIQUE,
  key_hash TEXT NOT NULL,
  scopes TEXT NOT NULL,
  created_at TEXT NOT NULL,
  last_used_at TEXT,
  revoked_at TEXT,
  legacy INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS api_key_usage (
  key_id TEXT NOT NULL,
  day TEXT NOT NULL,
  count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (key_id, day)
) WITHOUT ROWID;
CREATE UNIQUE INDEX IF NOT EXISTS wyoming_listeners_name ON wyoming_listeners(name_key);

-- P4 Speakers S1 (docs/plans/P4-SPEAKERS-PLAN.md 4.3). Additive and reversible: an older build ignores these tables and
-- columns (DROP TABLE voiceprints, job_speakers, speaker_turns, people to undo; the added columns are inert).
-- `people`: the owner's named people (P5 attendees link here later). `recognise` = auto-match this person in new
-- recordings; `consent_at` = the owner ticked "this person agreed" (or is me). `name_key` = casefolded name.
CREATE TABLE IF NOT EXISTS people (
  id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  name_key TEXT NOT NULL,
  is_me INTEGER NOT NULL DEFAULT 0,
  recognise INTEGER NOT NULL DEFAULT 0,
  recognise_ha INTEGER NOT NULL DEFAULT 0,
  consent_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS people_name ON people(name_key);
CREATE UNIQUE INDEX IF NOT EXISTS people_me ON people(is_me) WHERE is_me=1;

-- Enrolled voiceprints (biometric, local only, never returned by any API). `model` + `dim` on every vector, so
-- vector spaces never mix (the embeddings rule). `job_id` is provenance only: no FK, deleting a recording keeps
-- the print; "Forget all voices" and deleting the person remove it.
CREATE TABLE IF NOT EXISTS voiceprints (
  id TEXT PRIMARY KEY,
  person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  model TEXT NOT NULL, dim INTEGER NOT NULL, vec BLOB NOT NULL,
  source TEXT NOT NULL,
  job_id TEXT,
  seconds REAL NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS voiceprints_person ON voiceprints(person_id);

-- Raw diarization turns, kept so a new transcript can be re-aligned without the audio.
CREATE TABLE IF NOT EXISTS speaker_turns (
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  lane TEXT NOT NULL,
  start REAL NOT NULL,
  "end" REAL NOT NULL,
  key TEXT NOT NULL,
  PRIMARY KEY (job_id, lane, start)
) WITHOUT ROWID;

-- One row per speaker in a recording. `label` = a rename for this recording only; `centroid` (+ model, dim) is
-- biometric and is deleted with the recording and by "Forget all voices". `suggested_*` = A87 (a name heard in a
-- self-introduction, never applied by itself): suggest_state pending | dismissed | accepted.
CREATE TABLE IF NOT EXISTS job_speakers (
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  key TEXT NOT NULL,
  lane TEXT NOT NULL,
  label TEXT,
  person_id TEXT REFERENCES people(id) ON DELETE SET NULL,
  match TEXT,
  match_score REAL,
  ordinal INTEGER NOT NULL,
  talk_sec REAL NOT NULL DEFAULT 0,
  model TEXT, dim INTEGER, centroid BLOB,
  suggested_name TEXT, suggested_quote TEXT, suggest_state TEXT,
  PRIMARY KEY (job_id, key)
) WITHOUT ROWID;
"""

# Additive migrations for DBs created by an earlier schema: (table, column, definition).
COLUMNS = [
    ("api_keys", "paired", "TEXT"),      # item 6: JSON {device, client} for a key made by a dictation pairing code
    ("jobs", "chunks_total", "INTEGER"),
    ("jobs", "chunks_done", "INTEGER NOT NULL DEFAULT 0"),
    ("jobs", "chunk_bounds", "TEXT"),
    ("jobs", "docs_at", "TEXT"),
    ("jobs", "transcribed_by", "TEXT"),
    ("jobs", "docs_type", "TEXT"),
    ("jobs", "worker_req", "TEXT"),
    ("jobs", "worker_id", "TEXT"),
    ("jobs", "worker_label", "TEXT"),
    ("jobs", "language_source", "TEXT"),
    ("jobs", "language_confidence", "TEXT"),      # "unsure" when the Auto vote fell back; else NULL
    ("jobs", "channels", "INTEGER NOT NULL DEFAULT 1"),
    ("segments", "speaker", "TEXT"),
    ("jobs", "filtered_count", "INTEGER NOT NULL DEFAULT 0"),
    ("segments", "filtered", "INTEGER NOT NULL DEFAULT 0"),
    ("segments", "filter_reason", "TEXT"),
    ("segments", "chunk_end", "REAL"),
    ("jobs", "marks", "TEXT NOT NULL DEFAULT '[]'"),
    ("jobs", "model_req", "TEXT"),
    ("jobs", "model", "TEXT"),
    ("jobs", "parent_id", "TEXT"),
    ("jobs", "mic_note", "TEXT"),
    ("jobs", "hidden_you", "INTEGER NOT NULL DEFAULT 0"),
    ("jobs", "hidden_others", "INTEGER NOT NULL DEFAULT 0"),
    # P4 S5: mic lines the echo detector found (hidden only while `echo_filter` is on; 0 = none / not run)
    ("jobs", "echo_found", "INTEGER NOT NULL DEFAULT 0"),
    # P3.8 S1: 1 = the owner's vocabulary is sent with this job's prompt (0 = an external API call, D5),
    # vocab_used = JSON list of the terms actually sent (empty when none fitted the budget).
    ("jobs", "vocabulary", "INTEGER NOT NULL DEFAULT 1"),
    ("jobs", "vocab_used", "TEXT"),
    # P3.8 S1 soft delete + casefold dedupe key (see the vocabulary table above).
    ("vocabulary", "term_key", "TEXT"),
    ("vocabulary", "deleted_at", "TEXT"),
    # P3.8 S2: what the quiet-speech boost did to this job's PCM (JSON; NULL = not measured / boost off)
    ("jobs", "quiet", "TEXT"),
    # P3.8 S3: when this job's segments were last written to segments_fts (NULL = never; a boot backfill
    # picks up NULL, and rows older than finished_at after a refilter/variant swap)
    ("jobs", "search_indexed_at", "TEXT"),
    # P3.8 S4 link import: the requested URL, the fetch phase (pending/downloading/done/failed/cancelled) and
    # its progress. status='fetching' is a real job state that the queue never picks (it has no audio yet).
    ("jobs", "source_url", "TEXT"),
    ("jobs", "fetch_status", "TEXT"),
    ("jobs", "fetch_progress", "REAL"),
    ("jobs", "fetch_bytes", "INTEGER"),
    ("jobs", "fetch_total", "INTEGER"),
    # P3.8 S5 clean up: the run's state (NULL = never run; running | done | failed) and the view switch
    # (original | cleaned). The cleaned segments live in `cleanups` (created by cleanup.CleanupService).
    ("jobs", "cleanup_status", "TEXT"),
    ("jobs", "cleanup_mode", "TEXT"),
    # P3.8 S7: when this job's paragraphs were last embedded (NULL = never; the boot backfill picks up NULL,
    # a row older than finished_at after a refilter/variant/edit, and rows built with another model).
    ("jobs", "embed_indexed_at", "TEXT"),
    # P8 dictation: 'transcribe' (default, the spoken language) or 'translate' (Whisper's translate task: any
    # input language -> English). Rows from before this column are transcriptions, hence the NOT NULL default.
    ("jobs", "task", "TEXT NOT NULL DEFAULT 'transcribe'"),
    # why `model` differs from `model_req` (a model_note sentence). NULL = no substitution.
    ("jobs", "model_note", "TEXT"),
    # the request named the model (1), not the Final default (0): a default Cohere clip under 4 s runs on Turbo
    ("jobs", "model_explicit", "INTEGER NOT NULL DEFAULT 0"),
    # a dictation translation (/v1/audio/translations): the transcript as spoken; the segments hold the English
    ("jobs", "source_text", "TEXT"),
    # "Translate with" = Text model (13 Dec): a console translate job transcribes first; 1 = translate its lines
    # with the text model when it finishes (audio_translate.translate_job). Cleared when that starts.
    ("jobs", "translate_after", "INTEGER NOT NULL DEFAULT 0"),
    # Old rows only (retired Parakeet routing) for fallback_reason / model_parts: why audio ran on the fallback model
    # and what ran how much. vocab_skipped is still written: the model took no prompt.
    ("jobs", "fallback_reason", "TEXT"),
    ("jobs", "vocab_skipped", "TEXT"),
    ("jobs", "model_parts", "TEXT"),
    # P6 cloud transcription (docs/plans/CLOUD-PLAN.md 3.8): which provider/model ran the job, the audio seconds and
    # requests it was billed for, the cost estimate (USD, NULL = no known price) and 1 = the model gave chunk-level
    # (approximate) timestamps. All NULL / 0 for a job that ran locally. Reversible: an older build ignores them.
    ("jobs", "cloud_provider", "TEXT"),
    ("jobs", "cloud_model", "TEXT"),
    ("jobs", "cloud_sent_sec", "REAL"),
    ("jobs", "cloud_requests", "INTEGER"),
    ("jobs", "cost_usd_est", "REAL"),
    ("jobs", "timestamps_approx", "INTEGER NOT NULL DEFAULT 0"),
    # P6: seconds per language the provider reported so far (JSON {lang: sec}), so an Auto job that was requeued
    # (rate limit) settles its language over ALL its chunks, not only the ones after the resume.
    ("jobs", "cloud_langs", "TEXT"),
    # P6: why a cloud job failed (cloud_auth | cloud_quota | cloud_unavailable | cloud_no_key | cloud_refused; NULL
    # otherwise) and, while it is queued behind a rate limit, the epoch second it may resume (NULL otherwise).
    ("jobs", "error_code", "TEXT"),
    ("jobs", "cloud_wait_until", "REAL"),
    # P4 S1: the speakers post-step (none | queued | running | done | failed | skipped), its error code, the engine
    # that ran, when, how many speakers it found and the run hint (JSON {num,min,max,mic_multi,force}).
    ("jobs", "speakers_status", "TEXT"),
    ("jobs", "speakers_error", "TEXT"),
    ("jobs", "speakers_model", "TEXT"),
    ("jobs", "speakers_at", "TEXT"),
    ("jobs", "speakers_count", "INTEGER"),
    ("jobs", "speakers_hint", "TEXT"),
    # P4 S1: the diarized speaker of a line (NULL = not diarized); `speaker` stays the channel (you/others).
    ("segments", "speaker_key", "TEXT"),
    ("segments", "speaker_manual", "INTEGER NOT NULL DEFAULT 0"),
    # P4 overlap split: NULL = a whole line, 1..n = piece n of a line cut where the speaker changed (not in the API).
    ("segments", "split_part", "INTEGER"),
    # P4 S2: word times of a line, compact JSON [[start, end], ...] absolute seconds (NULL = none); times only, never in the API.
    ("segments", "words", "TEXT"),
]

# P4: a speaker's display name, one rule for the API, exports, documents, MCP and search (joins: job_speakers js,
# people p): this recording's rename, else the person's name, else "You", else "Speaker N".
SPEAKER_NAME_SQL = "COALESCE(js.label, p.name, CASE WHEN js.key='you' THEN 'You' ELSE 'Speaker ' || js.ordinal END)"

# Decision 30: under this much kept speech on the You channel (with some You segments filtered) = "no speech on
# your mic". Kept / filtered counts are recomputed with every chunk, refilter and variant swap (JobStore._COUNTS).
MIC_MIN_SPEECH_SEC = 2.0
# Second rule (decision 30, the owner's call <job-id>): most You segments hidden and only a few kept words left
# (Whisper's "thank you"-style lines over a near-silent mic).
MIC_HIDDEN_SHARE_PCT = 80
MIC_MAX_KEPT_WORDS = 12
_YOU = "FROM segments WHERE job_id=jobs.id AND speaker='you'"
_ONE_SPACE = "replace(replace(replace(trim(text), char(9), ' '), '  ', ' '), '  ', ' ')"
_WORDS = (f"(SELECT COALESCE(SUM(CASE WHEN trim(text)='' THEN 0 ELSE length({_ONE_SPACE})"
          f" - length(replace({_ONE_SPACE}, ' ', '')) + 1 END), 0) {_YOU} AND filtered=0)")
JOB_COUNTS_SQL = f"""UPDATE jobs SET
  segment_count=(SELECT COUNT(*) FROM segments WHERE job_id=jobs.id AND filtered=0),
  filtered_count=(SELECT COUNT(*) FROM segments WHERE job_id=jobs.id AND filtered=1),
  hidden_you=(SELECT COUNT(*) FROM segments WHERE job_id=jobs.id AND filtered=1 AND speaker='you'),
  hidden_others=(SELECT COUNT(*) FROM segments WHERE job_id=jobs.id AND filtered=1 AND speaker='others'),
  mic_note=CASE WHEN channels=2 AND (
      (SELECT COUNT(*) FROM segments WHERE job_id=jobs.id AND filtered=0 AND speaker='you')=0
      OR ((SELECT COALESCE(SUM("end"-start), 0) FROM segments WHERE job_id=jobs.id AND filtered=0 AND speaker='you')
            < {MIC_MIN_SPEECH_SEC}
          AND (SELECT COUNT(*) FROM segments WHERE job_id=jobs.id AND filtered=1 AND speaker='you')>0)
      OR ((SELECT COUNT(*) {_YOU} AND filtered=1) * 100 >= {MIC_HIDDEN_SHARE_PCT} * (SELECT COUNT(*) {_YOU})
          AND {_WORDS} <= {MIC_MAX_KEPT_WORDS}))
    THEN 'no_speech' END"""


# #69: the table a write statement changes (None for anything else: SELECT, DDL, PRAGMA).
_WRITE_TABLE = re.compile(r"^\s*(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE(?:\s+OR\s+\w+)?|DELETE\s+FROM)"
                          r"\s+[\"`\[]?(\w+)", re.I)


def write_table(sql: str) -> str | None:
    m = _WRITE_TABLE.match(sql)
    return m.group(1).lower() if m else None


class Database:
    def __init__(self, path: str):
        self.path = path
        # #69 live screen updates: `on_write(table, key)` runs after a write COMMITS (never on a rollback, and
        # never raises into the writer). `key` is the settings key for set_setting, else None.
        self.on_write: Callable[[str, str | None], None] | None = None
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("PRAGMA secure_delete=ON")      # P4: a deleted voiceprint/fingerprint is overwritten, not left in free pages
        self.conn.execute("PRAGMA busy_timeout=5000")
        self.conn.executescript(SCHEMA)
        self._migrate()
        # The file holds provider API keys: keep it private on every boot.
        for p in (path, path + "-wal", path + "-shm"):
            if os.path.exists(p):
                os.chmod(p, 0o600)

    def _migrate(self) -> None:
        added = set()
        for table, col, ddl in COLUMNS:
            have = {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            if col not in have:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl}")
                added.add(col)
        if "mic_note" in added:
            # decision 30: fill mic_note / hidden counts for existing 2-channel jobs once (reads segments only)
            self.conn.execute(JOB_COUNTS_SQL + " WHERE channels=2")
        if "vocabulary" in added:
            # P3.8 S1: an old /v1 or /openai/v1 job keeps the client's own prompt (decision D5), so retrying
            # it must not start injecting the owner's terms. Mirrors the mic_note backfill above.
            self.conn.execute("UPDATE jobs SET vocabulary=0 WHERE source='api'")
        if "model_explicit" in added:
            # Cohere was per-job only before the default existed, so every old cohere row was an explicit pick
            self.conn.execute("UPDATE jobs SET model_explicit=1 WHERE model_req='cohere'")
        # P3.8 S1: the vocabulary's unique indexes, live rows only. An earlier build shipped a full
        # `vocabulary_term` (deleted rows included, ASCII-only lower()) — replace it in place.
        idx = {r["name"]: (r["sql"] or "") for r in self.conn.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name='vocabulary'")}
        if "deleted_at" not in idx.get("vocabulary_term", ""):
            self.conn.execute("DROP INDEX IF EXISTS vocabulary_term")
        self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS vocabulary_term_key"
                          " ON vocabulary(term_key) WHERE deleted_at IS NULL")
        self.conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS vocabulary_term"
                          " ON vocabulary(lower(term)) WHERE deleted_at IS NULL")
        if "term_key" in added:
            for r in self.conn.execute("SELECT id, term FROM vocabulary WHERE term_key IS NULL"
                                       " ORDER BY rowid").fetchall():
                try:
                    self.conn.execute("UPDATE vocabulary SET term_key=? WHERE id=?",
                                      (" ".join(r["term"].split()).casefold(), r["id"]))
                except sqlite3.IntegrityError:
                    # Two saved rows differ only by Unicode case (the old ASCII-only index let them in):
                    # the first keeps the key; this one stays live but out of the casefold check.
                    log.warning("vocabulary: %r duplicates an earlier term ignoring case; it keeps no term_key",
                                r["term"])
        self._retire_models()

    def _retire_models(self) -> None:
        """Owner 28 Dec: Whisper Large-v3 and Parakeet are retired. Idempotent, every boot. Finished jobs keep the
        model that really ran."""
        self.conn.execute("UPDATE settings SET value='\"cohere\"' WHERE key IN ('final_model','live_model')"
                          " AND value IN ('\"large-v3\"','\"parakeet-v2\"')")
        self.conn.execute("DELETE FROM settings WHERE key='parakeet_fallback_model'")
        langs = LANGUAGES[COHERE]
        self.conn.execute("UPDATE wyoming_listeners SET engine='whisper', fallback_model=NULL,"
                          # pre-#68 auto Large-v3: keep it for Arabic (_migrate_stt_auto would set turbo rows to en)
                          " language=CASE WHEN language='auto' AND model='large-v3' THEN 'ar' ELSE language END,"
                          f" model=CASE WHEN language IN ({','.join('?' * len(langs))}) THEN 'cohere' ELSE 'turbo' END"
                          " WHERE type='stt' AND (engine='parakeet' OR model IN ('large-v3','parakeet-v2'))", langs)
        self.conn.execute("UPDATE jobs SET model_req='cohere', model_explicit=0"
                          " WHERE status IN ('queued','running') AND model_req IN ('large-v3','parakeet-v2')")
        # no engine translates speech any more: a waiting console translation transcribes, the text model translates
        # ... and starts over: English chunks already done must not stay in the transcript
        translating = "status IN ('queued','running') AND task='translate' AND parent_id IS NULL"
        self.conn.execute(f"DELETE FROM segments WHERE job_id IN (SELECT id FROM jobs WHERE {translating})")
        self.conn.execute("UPDATE jobs SET task='transcribe', translate_after=1, chunks_done=0, progress=0,"
                          f" segment_count=0, filtered_count=0, processing_sec=NULL WHERE {translating}")

    def close(self):
        with self._lock:
            self.conn.close()

    @contextlib.contextmanager
    def locked(self):
        """Hold the connection lock across several calls, e.g. a read whose result a transaction then writes
        (another thread must not change the rows in between). The lock is reentrant, so nested helpers work."""
        with self._lock:
            yield

    def _notify(self, tables, key: str | None = None) -> None:
        hook = self.on_write
        if hook is None:
            return
        for table in tables:
            try:
                hook(table, key)
            except Exception:                              # noqa: BLE001 - a feed problem never fails a write
                log.exception("change feed hook failed for %s", table)

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, tuple(params))      # autocommit: the statement is committed here
        table = write_table(sql)
        if table and cur.rowcount != 0:
            # P9: deleting a recording cascades to note_sources (a trigger then edits the note), which no statement names;
            # P5: and to meetings / action_items
            self._notify((table, "note_sources", "meetings", "action_items")
                         if table == "jobs" and sql.lstrip()[:6].upper() == "DELETE" else (table,))
        return cur

    def one(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(sql, tuple(params)).fetchone()

    def all(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, tuple(params)).fetchall()

    def transaction(self, statements: list[tuple[str, Iterable[Any]]]) -> None:
        touched: set[str] = set()
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                self._run(statements, touched)
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
        self._notify(sorted(touched))

    def _run(self, statements, touched: set[str]) -> None:
        for sql, params in statements:
            cur = self.conn.execute(sql, tuple(params))
            table = write_table(sql)
            if table and cur.rowcount != 0:
                touched.add(table)

    def transaction_if(self, guard: str, guard_params: Iterable[Any],
                       statements: list[tuple[str, Iterable[Any]]]) -> bool:
        """Run `statements` in one transaction only when `guard` changes at least one row.

        The guard is the write's own precondition (e.g. `UPDATE segments … WHERE … AND text=?`), checked inside
        the same transaction as the rest: two callers cannot both pass a check they read before the other wrote.
        Returns False (and commits nothing) when the guard matched no row."""
        touched: set[str] = set()
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                cur = self.conn.execute(guard, tuple(guard_params))
                if cur.rowcount == 0:
                    self.conn.execute("ROLLBACK")
                    return False
                table = write_table(guard)
                if table:
                    touched.add(table)
                self._run(statements, touched)
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
        self._notify(sorted(touched))
        return True

    def executemany(self, sql: str, rows: list[tuple]) -> None:
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                cur = self.conn.executemany(sql, rows)
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
        table = write_table(sql)
        if table and cur.rowcount != 0:
            self._notify((table,))

    # --- settings (JSON values) ---
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(row["value"]) if row else default

    def has_setting(self, key: str) -> bool:
        return self.one("SELECT 1 FROM settings WHERE key=?", (key,)) is not None

    def set_setting(self, key: str, value: Any) -> None:
        """Store a value. Writing what is already stored changes nothing and tells nobody (#69)."""
        text = json.dumps(value)
        with self._lock:
            old = self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            if old is not None and old["value"] == text:
                return
            self.conn.execute("INSERT INTO settings(key, value) VALUES(?, ?) "
                              "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, text))
        self._notify(("settings",), key)
