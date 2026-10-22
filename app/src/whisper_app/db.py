"""SQLite (WAL) via stdlib. One connection, serialised by a lock; all statements are short.

The DB file holds provider API keys, so it is chmod 600 inside the `whisper-data` volume
(see docs/ARCHITECTURE.md, "Secrets").
"""
import json
import os
import sqlite3
import threading
from typing import Any, Iterable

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
  hidden_others INTEGER NOT NULL DEFAULT 0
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
"""

# Additive migrations for DBs created by an earlier schema: (table, column, definition).
COLUMNS = [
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
]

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


class Database:
    def __init__(self, path: str):
        self.path = path
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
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

    def close(self):
        with self._lock:
            self.conn.close()

    def execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, tuple(params))

    def one(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(sql, tuple(params)).fetchone()

    def all(self, sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, tuple(params)).fetchall()

    def transaction(self, statements: list[tuple[str, Iterable[Any]]]) -> None:
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                for sql, params in statements:
                    self.conn.execute(sql, tuple(params))
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise

    def executemany(self, sql: str, rows: list[tuple]) -> None:
        with self._lock:
            self.conn.execute("BEGIN")
            try:
                self.conn.executemany(sql, rows)
                self.conn.execute("COMMIT")
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise

    # --- settings (JSON values) ---
    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self.one("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(row["value"]) if row else default

    def has_setting(self, key: str) -> bool:
        return self.one("SELECT 1 FROM settings WHERE key=?", (key,)) is not None

    def set_setting(self, key: str, value: Any) -> None:
        self.execute("INSERT INTO settings(key, value) VALUES(?, ?) "
                     "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))
