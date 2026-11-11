"""P8.1 item 1: dictation history (docs/API-CONTRACT.md "P8.1 — Dictation history").

A dictation take is **a job plus a side row**. The job (`source: "dictation"`) holds the audio and the spoken
transcript like any job; the `dictations` row holds the take's id, client, mode, target, frontmost app, the translated
and cleaned texts and each step's outcome. The spoken text is never duplicated: it is read from the job.

This module is the data side: the client headers, the table, the `Dictation` shape (status is derived on read),
the capture of one upload (`Capture`), what `/v1/text/translate` and `/v1/text/cleanup` store, the report, the list
and the deletes. The console and client routes are in `dictations_api.py`; re-transcribe and re-clean in
`dictations_rerun.py`.

Texts are never logged (lengths only) and header values are never logged (only the header's name).
"""
import json
import logging
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from urllib.parse import unquote

from .dictation_tones import BUILTIN_SITES, normalize_category
from .ids import now_iso, parse_iso, ulid
from .jobs import TASK_TRANSLATE, decode_cursor, encode_cursor
from .translate import NAMES, _CREDS

log = logging.getLogger(__name__)

SOURCE = "dictation"
MAX_TEXT = 20_000                 # a stored text is cut here (`truncated`)
MAX_ERROR = 300
MAX_APP_ID, MAX_APP_NAME = 200, 120
ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
CLIENT_RE = re.compile(r"^([a-z]{1,16})/([A-Za-z0-9._+-]{1,32})$")
CLIENTS = ("mac", "linux")
MODES = ("dictate", "translate", "edit", "assistant")
STATUSES = ("running", "ok", "partial", "failed")
DELIVERED = ("cleaned", "translated", "spoken", "edited", "answered", "none")
PASTE_STATUSES = ("pasted", "copied", "denied", "failed")
PASTE_VIA = ("cmd-v", "typed", "ctrl-v", "portal", "clipboard")
REPORT_CLEANUP = ("client-timeout", "as-spoken")
REPORT_EDIT = ("client-timeout", "kept-original")
REPORT_ASSISTANT = ("copied", "opened", "spoken", "confirmed", "declined", "dismissed", "client-timeout")
ASSISTANT_WAITING = ("running", "confirm", "choose")
ASSISTANT_STALE_SEC = 900                      # a step still waiting after this long (a restart) reads as not answered
REJECTED_MAX = 4000                            # a stored refused rewrite is cut here
PASTE_REASONS = ("terminal", "moved", "readonly", "access")   # why a result was copied, not pasted
EDIT_VIA = ("ax", "copy", "primary")                           # how the selection was read
LIVE_JOB = ("queued", "running", "fetching")
BATCH = 200                       # rows read per pass while the derived `status` filter is applied

SCHEMA = """CREATE TABLE IF NOT EXISTS dictations (
    id TEXT PRIMARY KEY,
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    client TEXT NOT NULL, client_version TEXT, mode TEXT NOT NULL, target TEXT,
    app_id TEXT, app_name TEXT, api_key_id TEXT,
    translated_text TEXT, cleaned_text TEXT, truncated INTEGER NOT NULL DEFAULT 0,
    delivered TEXT NOT NULL DEFAULT 'none', steps TEXT NOT NULL DEFAULT '{}',
    attempts INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL, updated_at TEXT NOT NULL)"""
INDEX = "CREATE INDEX IF NOT EXISTS dictations_created ON dictations(created_at DESC, id DESC)"


class DictationError(Exception):
    """A refusal with its HTTP status and the contract's `code` (the route shapes it for /api or /v1)."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code


# ---------------------------------------------------------------- small helpers
def scrub(text) -> str:
    """One line, at most 300 characters, credentials in a URL removed (the error strings of a step)."""
    return _CREDS.sub("//", " ".join(str(text or "").split()))[:MAX_ERROR]


def cap_text(text: str | None) -> tuple[str | None, bool]:
    """(the text cut at 20 000 characters, whether it was cut)."""
    if text is None:
        return None, False
    return (text[:MAX_TEXT], True) if len(text) > MAX_TEXT else (text, False)


def _clean(text: str | None) -> str | None:
    t = (text or "").strip()
    return t or None


def _label(value: str | None, limit: int) -> str | None:
    """A percent-encoded UTF-8 label header: decoded, control characters stripped, at most `limit` characters.
    A value that does not decode, or is too long, or is empty is None (a label only, never fails a take)."""
    if value is None:
        return None
    try:
        raw = unquote(value, errors="strict")
    except UnicodeDecodeError:
        return None
    text = "".join(c for c in raw if unicodedata.category(c) not in ("Cc", "Cf")).strip()
    if not text or len(text) > limit:
        return None
    return text


class Take:
    """What the headers of one audio upload say (already validated; a bad header was ignored)."""

    def __init__(self, id_: str, client: str, version: str | None, mode: str, target: str | None,
                 app_id: str | None, app_name: str | None, site: str | None = None, category: str | None = None):
        self.id, self.client, self.version, self.mode, self.target = id_, client, version, mode, target
        self.app_id, self.app_name, self.site, self.category = app_id, app_name, site, category

    @property
    def display_name(self) -> str:
        who = {"mac": "Mac", "linux": "Linux"}.get(self.client, "Other")
        name = {"edit": "Edit", "assistant": "Assistant"}.get(self.mode, "Dictation")
        return f"{name} · {who} · {datetime.now().astimezone().strftime('%H:%M:%S')}"


def parse_take(headers, *, translations: bool) -> Take | None:
    """The take an audio upload belongs to, or None when it carries no `X-Dictation-Id` (today's behaviour).
    A bad id is replaced by a server ULID; every other bad header is ignored, never an error."""
    raw = headers.get("x-dictation-id")
    if raw is None or not raw.strip():
        return None
    given = raw.strip()
    if ID_RE.match(given):
        take_id = given
    else:
        log.info("dictation: header X-Dictation-Id is not valid; the server makes the id")
        take_id = ulid()
    client, version = "other", None
    if (c := headers.get("x-dictation-client")) is not None:
        m = CLIENT_RE.match(c.strip())
        if m:
            client, version = (m.group(1) if m.group(1) in CLIENTS else "other"), m.group(2)
        else:
            log.info("dictation: header X-Dictation-Client is not valid; ignored")
    mode = "translate" if translations else "dictate"      # /audio/translations is what ran: the route wins
    if (m_raw := headers.get("x-dictation-mode")) is not None:
        if m_raw.strip() not in MODES:
            log.info("dictation: header X-Dictation-Mode is not valid; ignored")
        elif not translations:
            mode = m_raw.strip()
    target = None
    if mode == "translate":
        if translations:
            target = "en"                                    # /audio/translations always answers English
        elif (t := headers.get("x-dictation-target")) is not None:
            if t.strip().lower() in NAMES:
                target = t.strip().lower()
            else:
                log.info("dictation: header X-Dictation-Target is not valid; ignored")
    app_id = _label(headers.get("x-dictation-app-id"), MAX_APP_ID)
    app_name = _label(headers.get("x-dictation-app-name"), MAX_APP_NAME)
    for name, value, got in (("X-Dictation-App-Id", app_id, headers.get("x-dictation-app-id")),
                             ("X-Dictation-App-Name", app_name, headers.get("x-dictation-app-name"))):
        if got is not None and value is None:
            log.info("dictation: header %s is not valid; ignored", name)
    return Take(take_id, client, version, mode, target, app_id, app_name, site_header(headers),
                category_header(headers))


def site_header(headers) -> str | None:
    """`X-Dictation-Site`: a key of the fixed site list only (a window title is never sent); anything else is
    ignored with a log line naming the header, never the value."""
    raw = headers.get("x-dictation-site")
    if raw is None:
        return None
    key = raw.strip()
    if key in BUILTIN_SITES:
        return key
    log.info("dictation: header X-Dictation-Site is not valid; ignored")
    return None


def category_header(headers) -> str | None:
    """`X-Dictation-App-Category`: the app's declared category, percent-decoded and normalised; a bad value is ignored (never an error,
    never logged)."""
    raw = headers.get("x-dictation-app-category")
    if raw is not None:
        try:
            raw = unquote(raw, errors="strict")         # percent-encoded like the id / name labels (Linux sends `A%3BB%3B`)
        except UnicodeDecodeError:
            return None
    return normalize_category(raw)


def app_from_headers(headers) -> tuple[str | None, str | None]:
    """(app id, site) a `/text/*` call carries. Bad values are ignored, never an error."""
    app_id = _label(headers.get("x-dictation-app-id"), MAX_APP_ID)
    if headers.get("x-dictation-app-id") is not None and app_id is None:
        log.info("dictation: header X-Dictation-App-Id is not valid; ignored")
    return app_id, site_header(headers)


def text_id(headers) -> str | None:
    """The id on a `/text/*` call: valid or treated as absent."""
    raw = headers.get("x-dictation-id")
    if raw is not None and ID_RE.match(raw.strip()):
        return raw.strip()
    if raw is not None and raw.strip():
        log.info("dictation: header X-Dictation-Id is not valid; treated as absent")
    return None


def _since(value: str) -> str:
    """An ISO date or datetime (inclusive) as the stored UTC millisecond form."""
    try:
        dt = parse_iso(value.strip())
    except ValueError as e:
        raise DictationError(422, "bad_request", "since must be an ISO date or datetime") from e
    dt = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _like(q: str) -> str:
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# ---------------------------------------------------------------- the service
class Dictations:
    def __init__(self, svc):
        self.svc = svc
        self.db = svc.db
        self.db.execute(SCHEMA)
        for col in ("app_site", "app_category", "selection_text", "edited_text", "answer_text", "device"):
            if col not in {c["name"] for c in self.db.all("PRAGMA table_info(dictations)")}:
                try:
                    self.db.execute(f"ALTER TABLE dictations ADD COLUMN {col} TEXT")   # P8.1 item 2 + item 6 `device` (additive)
                except sqlite3.OperationalError as e:
                    if "duplicate column" not in str(e).lower():                       # another boot added it first
                        raise
        self.db.execute(INDEX)
        self.tasks: set = set()          # console re-transcribe runs (dictations_rerun.py)

    # --- settings and rows ---
    def keep(self) -> bool:
        return bool(self.db.get_setting("dictation_history", True))

    def row(self, entry_id: str):
        return self.db.one("SELECT * FROM dictations WHERE id=?", (entry_id,))

    def visible(self, entry_id: str, key_id: str | None):
        """The entry when this caller may see it: the password, loopback and open mode see all, a `wak_` key only
        the entries it created."""
        r = self.row(entry_id)
        if r is None or (key_id is not None and r["api_key_id"] != key_id):
            return None
        return r

    def steps(self, r) -> dict:
        try:
            return json.loads(r["steps"] or "{}")
        except ValueError:
            return {}

    def _write(self, entry_id: str, steps: dict | None = None, **cols) -> None:
        if steps is not None:
            cols["steps"] = json.dumps(steps, ensure_ascii=False)
        cols["updated_at"] = now_iso()
        names = ", ".join(f"{k}=?" for k in cols)
        self.db.execute(f"UPDATE dictations SET {names} WHERE id=?", (*cols.values(), entry_id))

    def set_steps(self, entry_id: str, **new) -> None:
        """Replace the named steps (a step whose value is None is removed); the others are kept."""
        r = self.row(entry_id)
        if r is None:
            return
        steps = self.steps(r)
        for k, v in new.items():
            if v is None:
                steps.pop(k, None)
            else:
                steps[k] = v
        self._write(entry_id, steps)

    def delete_for_job(self, job_id: str) -> None:
        self.db.execute("DELETE FROM dictations WHERE job_id=?", (job_id,))

    # --- capture of one audio upload ---
    def capture(self, take: Take, key_id: str | None) -> "Capture":
        return Capture(self, take, key_id)

    def recover(self) -> int:
        """Boot: no console re-transcribe survives a restart. Its new job is removed (it would run for nobody),
        the entry keeps its old job and records the failure. Returns the entries fixed."""
        fixed = 0
        for r in self.db.all("SELECT * FROM dictations WHERE steps LIKE '%\"retranscribe\"%'"):
            step = self.steps(r).get("retranscribe") or {}
            if step.get("status") != "running":
                continue
            if step.get("job_id") and self.svc.store.row(step["job_id"]) is not None:
                self.svc.delete(step["job_id"])
            self.set_steps(r["id"], retranscribe={"status": "failed", "at": now_iso(), "model": step.get("model"),
                                                  "code": "interrupted", "error": "interrupted by a restart"})
            fixed += 1
        for r in self.db.all("SELECT * FROM dictations WHERE steps LIKE '%\"assistant\"%'"):
            step = self.steps(r).get("assistant") or {}
            if step.get("status") in ASSISTANT_WAITING:       # the in-memory task did not survive the restart
                self.set_steps(r["id"], assistant={**step, "status": "failed", "code": "interrupted",
                                                   "at": now_iso()})
                fixed += 1
        return fixed

    async def close(self) -> None:
        import asyncio
        tasks = [t for t in self.tasks if not t.done()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    # --- what /v1/text/translate and /v1/text/cleanup store ---
    def known(self, headers, key_id: str | None):
        """The entry a `/text/*` call belongs to (header valid, history on, entry visible), else None."""
        if not self.keep():
            return None
        entry_id = text_id(headers)
        return self.visible(entry_id, key_id) if entry_id else None

    def note_translate(self, entry_id: str, result: dict | None, error: dict | None, sec: float,
                       style: str | None) -> None:
        at = now_iso()
        if result is not None:
            step = {"status": "skipped" if result.get("skipped") else "ok", "at": at, "sec": round(sec, 2)}
            if result.get("model"):
                step["model"] = result["model"]
            if not result.get("skipped"):
                step["path"] = "text_model"
            if result.get("style") or style:
                step["style"] = result.get("style") or style
            if result.get("tone"):
                step["tone"] = result["tone"]
            text, cut = cap_text(result.get("text"))
            r = self.row(entry_id)
            if r is None:
                return
            self._write(entry_id, steps={**self.steps(r), "translate": step}, translated_text=text,
                        truncated=int(bool(r["truncated"]) or cut))
        else:
            self.set_steps(entry_id, translate={"status": "failed", "at": at, "sec": round(sec, 2),
                                                **_error_fields(error)})

    def note_cleanup(self, entry_id: str, result: dict | None, error: dict | None) -> None:
        at = now_iso()
        r = self.row(entry_id)
        if r is None:
            return
        if result is None:
            self.set_steps(entry_id, cleanup={"status": "failed", "at": at, **_error_fields(error)})
            return
        reason = result.get("reason")
        status = ("ok" if result.get("cleaned") or reason == "tone:plain-unchanged"
                  else "skipped" if reason == "tone:off" else "refused")
        step = {"status": status, "at": at}
        for k in ("style", "model", "sec", "tone"):
            if result.get(k) is not None:
                step[k] = result[k]
        if not result.get("cleaned") and reason:
            step["reason"] = reason
        if (result.get("tone") or {}).get("source") not in (None, "explicit"):
            step["auto"] = True                           # the call said `auto`: a re-clean re-resolves
        text, cut = (cap_text(result.get("text")) if result.get("cleaned") else (None, False))
        self._write(entry_id, steps={**self.steps(r), "cleanup": step}, cleaned_text=text,
                    truncated=int(bool(r["truncated"]) or cut))

    def note_edit(self, entry_id: str, selection: str | None, result: dict | None, error: dict | None,
                  instruction: str | None = None, replace: bool = False) -> None:
        """What `/v1/text/edit` answered. The selection is stored with every known call (so the console can re-run
        it); the result only when it was an edit. `instruction` is the one the call used (stored on the step).
        A late server answer never overwrites the client's `client-timeout` (it is kept under `server`) unless
        `replace` (the console's Re-run edit)."""
        r = self.row(entry_id)
        if r is None:
            return
        at = now_iso()
        sel, cut_sel = cap_text(selection)
        cols = {"selection_text": sel} if sel and sel.strip() else {}          # a call that sent no usable text keeps the old one
        step: dict = {"at": at}
        if (old_via := (self.steps(r).get("edit") or {}).get("via")):
            step["via"] = old_via                          # reported before the server's answer: kept
        edited = None
        cut = False
        if result is None:
            code = str((error or {}).get("code") or "error")[:60]
            step.update(status="timeout" if code == "timeout" else "refused" if code == "not_an_edit" else "failed",
                        code=code)
            if (error or {}).get("error"):
                step["error"] = scrub(error["error"])
        else:
            step["status"] = "ok" if result.get("edited") else "refused"
            for k in ("sec", "op", "target", "model", "engine", "tone"):
                if result.get(k) is not None:
                    step[k] = result[k]
            if not result.get("edited") and result.get("reason"):
                step["reason"] = result["reason"]
            if result.get("rejected_text"):                # kept short: steps are read on every list page
                step["rejected_text"] = result["rejected_text"][:REJECTED_MAX]
            if result.get("edited"):
                edited, cut = cap_text(result.get("text"))
        if instruction:
            step["instruction"] = instruction
        old = self.steps(r).get("edit") or {}
        if old.get("status") == "client-timeout" and not replace:
            late = {k: v for k, v in step.items() if k not in ("via", "instruction")}
            step = {**old, "server": late}                  # the client gave up first: that stays the status
        self._write(entry_id, steps={**self.steps(r), "edit": step}, edited_text=edited, **cols,
                    truncated=int(bool(r["truncated"]) or cut_sel or cut))

    def note_assistant(self, entry_id: str, step: dict, answer: str | None, command: str | None = None,
                       replace: bool = False) -> None:
        """What `/v1/assistant` is doing or answered for this take: `steps.assistant` (the server's state) and the
        answer text. The client's own report (`client`) is kept; a client `client-timeout` is never overwritten by a
        late server answer unless `replace` (the console's Ask again)."""
        r = self.row(entry_id)
        if r is None:
            return
        old = self.steps(r).get("assistant") or {}
        new = {"at": now_iso(), **{k: v for k, v in step.items() if v is not None}}
        if "understood" in new:
            new["understood"] = new["understood"][:200]
        if old.get("client") and not replace:
            new["client"] = old["client"]
        if old.get("status") == "client-timeout" and not replace and new["status"] not in ASSISTANT_WAITING:
            new = {**old, "server": {k: v for k, v in new.items() if k != "client"}}
        if command:
            new["command"] = command[:500]
        elif old.get("command") and not replace:
            new["command"] = old["command"]
        text, cut = cap_text(answer)
        self._write(entry_id, steps={**self.steps(r), "assistant": new}, answer_text=text,
                    truncated=int(bool(r["truncated"]) or cut))

    # --- the client's report ---
    def report(self, entry_id: str, key_id: str | None, body: dict) -> dict:
        r = self.visible(entry_id, key_id) if self.keep() else None
        if r is None:
            raise DictationError(404, "dictation_not_found", "dictation not found")
        steps, cols, at = self.steps(r), {}, now_iso()
        if (paste := body.get("paste")) is not None:
            step = {"status": paste["status"], "at": at}
            if paste.get("via"):
                step["via"] = paste["via"]
            if paste.get("reason"):
                step["reason"] = paste["reason"]
            if paste.get("error"):
                step["error"] = scrub(paste["error"])
            if body.get("total_sec") is not None:
                step["total_sec"] = round(float(body["total_sec"]), 2)
            elif (old := steps.get("paste")) and old.get("total_sec") is not None:
                step["total_sec"] = old["total_sec"]
            steps["paste"] = step
        elif body.get("total_sec") is not None and steps.get("paste"):
            steps["paste"] = {**steps["paste"], "total_sec": round(float(body["total_sec"]), 2)}
        if (cl := body.get("cleanup")) is not None:
            old = steps.get("cleanup") or {}
            # the server's answer won the race: a client timeout never overwrites a recorded ok / refused
            if not (cl["status"] == "client-timeout" and old.get("status") in ("ok", "refused", "skipped")):
                step = {"status": cl["status"], "at": at}
                if cl.get("sec") is not None:
                    step["sec"] = round(float(cl["sec"]), 2)
                if old.get("style"):
                    step["style"] = old["style"]
                if old.get("tone"):
                    step["tone"] = old["tone"]
                steps["cleanup"] = step
        if (ed := body.get("edit")) is not None:
            old = steps.get("edit") or {}
            if ed.get("via"):                               # how the selection was read (Accessibility / ⌘C)
                steps["edit"] = old = {**old, "via": ed["via"]}
                if "at" not in old:
                    old["at"] = at
            if ed.get("status") == "client-timeout":
                # the server's answer won the race: a client timeout never overwrites a recorded ok / refused
                if old.get("status") not in ("ok", "refused"):
                    steps["edit"] = {**old, "status": "client-timeout", "at": at}
            elif ed.get("status") == "kept-original":       # the client copied, it did not paste
                steps["edit"] = {**old, "at": old.get("at") or at, "kept_original": True}   # status only if it had one
        if (asst := body.get("assistant")) is not None:
            old = steps.get("assistant") or {}
            step = {**old, "at": old.get("at") or at}
            outcome = asst["outcome"]
            step["client"] = [*[c for c in old.get("client", []) if c != outcome], outcome][-6:]
            if outcome == "declined" and old.get("status") in ASSISTANT_WAITING:
                step["status"] = "declined"
            elif outcome == "client-timeout" and old.get("status") in ASSISTANT_WAITING:
                step["status"] = "client-timeout"
            steps["assistant"] = step
        if body.get("delivered") is not None:
            cols["delivered"] = body["delivered"]
        self._write(entry_id, steps=steps, **cols)
        return self.view_one(entry_id)

    # ---------------------------------------------------------------- the Dictation shape
    def _jobs(self, ids: list[str]) -> dict:
        if not ids:
            return {}
        marks = ",".join("?" * len(ids))
        return {r["id"]: r for r in self.db.all(f"SELECT * FROM jobs WHERE id IN ({marks})", ids)}

    def _segments(self, ids: list[str]) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {i: [] for i in ids}
        if ids:
            marks = ",".join("?" * len(ids))
            for r in self.db.all(f"SELECT job_id, text FROM segments WHERE job_id IN ({marks}) AND filtered=0"
                                 " ORDER BY job_id, idx", ids):
                out[r["job_id"]].append(r["text"])
        return out

    @staticmethod
    def _join(parts: list[str]) -> str | None:
        return _clean(" ".join(p.strip() for p in parts if p and p.strip()))

    def _build(self, r, job, segs: list[str]) -> dict:
        steps = self.steps(r)
        done = job["status"] == "done"
        seg_text = self._join(segs) if done else None
        translated_job = (job["task"] or "") == TASK_TRANSLATE
        tr_step = steps.get("translate") or {}
        if translated_job:                      # English target, Whisper/text-model path: segments are the English
            spoken, translated = _clean(job["source_text"]) if "source_text" in job.keys() else None, seg_text
        elif r["mode"] == "translate" and (r["target"] in (None, "en")):
            spoken = seg_text
            translated = seg_text if tr_step.get("status") == "ok" else None     # already English
        else:
            spoken, translated = seg_text, _clean(r["translated_text"])
        cleaned = _clean(r["cleaned_text"])
        transcribe = steps.get("transcribe")
        if transcribe and transcribe.get("status") == "running" and job["status"] in ("done", "failed", "cancelled"):
            transcribe = self._resolved_transcribe(job, transcribe)         # the request went away mid-flight
        out_steps = {**steps, **({"transcribe": transcribe} if transcribe else {})}
        retr = steps.get("retranscribe") or {}
        if job["status"] in LIVE_JOB or retr.get("status") == "running":
            status = "running"
        elif spoken is None and translated is None:
            status = "failed"
        elif r["mode"] == "edit" and (steps.get("edit") or {}).get("status") != "ok":
            status = "partial"                  # instruction heard, but no edit reached the document
        elif r["mode"] == "assistant":
            status = self._assistant_status(steps.get("assistant") or {})
        elif (tr_step.get("status") == "failed"
              or (steps.get("cleanup") or {}).get("status") in ("failed", "client-timeout")
              or (steps.get("paste") or {}).get("status") in ("denied", "failed")):
            status = "partial"
        else:
            status = "ok"
        language = job["language_detected"] or (job["language_req"] if job["language_req"] != "auto" else None)
        app = ({"id": r["app_id"], "name": r["app_name"], "site": r["app_site"],
                "category": r["app_category"]}
               if (r["app_id"] or r["app_name"] or r["app_site"]) else None)
        text = {"spoken": spoken, "translated": translated, "cleaned": cleaned,
                "copy": cleaned or translated or spoken, "delivered": r["delivered"],
                "truncated": bool(r["truncated"])}
        if r["mode"] == "edit":                 # item 3: instruction (spoken, or the console's replacement)
            original, edited = r["selection_text"] or None, r["edited_text"] or None
            text.update(instruction=(steps.get("edit") or {}).get("instruction") or spoken, original=original,
                        edited=edited, copy=edited or original, translated=None, cleaned=None)
        extra = {}
        if r["mode"] == "assistant":            # item 4: the spoken command, the answer, the links
            a = steps.get("assistant") or {}
            answer = r["answer_text"] or None
            text.update(command=a.get("command") or spoken, answer=answer, copy=answer or a.get("command") or spoken,
                        translated=None, cleaned=None)
            extra["links"] = a.get("links") or []
        return {
            **extra,
            "id": r["id"], "job_id": r["job_id"], "created_at": r["created_at"], "updated_at": r["updated_at"],
            "client": r["client"], "client_version": r["client_version"], "mode": r["mode"], "target": r["target"],
            "device": r["device"], "app": app, "status": status, "language": language, "audio_sec": job["audio_sec"],
            "audio_available": bool(job["audio_available"]), "model": job["model"],
            "worker_label": job["worker_label"],
            "text": text,
            "steps": out_steps, "attempts": r["attempts"],
        }

    @staticmethod
    def _assistant_status(step: dict) -> str:
        """ok = answered; running while it works or waits for a confirm (a stale wait is not answered); partial =
        heard, but refused, failed, timed out, cancelled or declined; failed = no step at all."""
        status = step.get("status")
        if status == "ok":
            return "ok"
        if status in ASSISTANT_WAITING:
            try:
                age = (datetime.now(timezone.utc) - parse_iso(step["at"])).total_seconds()
            except (KeyError, TypeError, ValueError):
                age = 0
            return "partial" if age > ASSISTANT_STALE_SEC else "running"
        return "partial"

    @staticmethod
    def _resolved_transcribe(job, step: dict) -> dict:
        if job["status"] == "done":
            return {"status": "ok", "at": job["finished_at"] or step["at"], "sec": job["processing_sec"],
                    "model": job["model"], "language": job["language_detected"], "worker": job["worker_label"]}
        return {"status": "failed", "at": job["finished_at"] or step["at"], "code": job["error_code"] or job["status"],
                "error": scrub(job["error"] or f"job {job['status']}")}

    def views(self, rows: list) -> list[dict]:
        """The Dictation shape of entry rows: two queries for all their jobs and segments, not one per row."""
        jobs = self._jobs([r["job_id"] for r in rows])
        segs = self._segments([r["job_id"] for r in rows if r["job_id"] in jobs])
        return [self._build(r, jobs[r["job_id"]], segs.get(r["job_id"], [])) for r in rows if r["job_id"] in jobs]

    def view_one(self, entry_id: str) -> dict | None:
        r = self.row(entry_id)
        out = self.views([r]) if r is not None else []
        return out[0] if out else None

    # --- lists ---
    def list_recent(self, key_id: str | None, limit: int, client: str | None) -> list[dict]:
        where, params = [], []
        if key_id is not None:
            where.append("api_key_id=?")
            params.append(key_id)
        if client:
            where.append("client=?")
            params.append(client)
        sql = "SELECT * FROM dictations" + (" WHERE " + " AND ".join(where) if where else "")
        rows = self.db.all(sql + " ORDER BY created_at DESC, id DESC LIMIT ?", (*params, limit))
        return self.views(rows)

    def total(self) -> int:
        """Every entry (the console is the password's: it sees all), whatever the filters."""
        return self.db.one("SELECT COUNT(*) AS n FROM dictations d JOIN jobs j ON j.id=d.job_id")["n"]

    def search(self, *, q: str = "", status: str | None = None, client: str | None = None, mode: str | None = None,
               since: str | None = None, limit: int = 50, cursor: str | None = None,
               key_id: str | None = None) -> tuple[list[dict], str | None]:
        """The console list, newest first. `status` is derived on read, so rows are read in batches and filtered
        until a page (plus one, to know whether there is a next) is full — never the whole table at once."""
        where, params = ["1=1"], []
        if q:
            like = _like(q)
            where.append("(d.app_name LIKE ? ESCAPE '\\' OR d.app_site LIKE ? ESCAPE '\\' OR d.translated_text LIKE ? ESCAPE '\\'"
                         " OR d.cleaned_text LIKE ? ESCAPE '\\'"
                         " OR d.selection_text LIKE ? ESCAPE '\\' OR d.edited_text LIKE ? ESCAPE '\\' OR j.source_text LIKE ? ESCAPE '\\'"
                         " OR d.answer_text LIKE ? ESCAPE '\\'"
                         " OR EXISTS (SELECT 1 FROM segments s WHERE s.job_id=d.job_id AND s.filtered=0"
                         " AND s.text LIKE ? ESCAPE '\\'))")
            params += [like] * 9
        if key_id is not None:                         # a `wak_` key sees only the entries it created
            where.append("d.api_key_id=?")
            params.append(key_id)
        if client:
            where.append("d.client=?")
            params.append(client)
        if mode:
            where.append("d.mode=?")
            params.append(mode)
        if since:
            where.append("d.created_at>=?")
            params.append(_since(since))
        if cursor:
            try:
                c_at, c_id = decode_cursor(cursor)
            except ValueError as e:
                raise DictationError(422, "bad_request", "invalid cursor") from e
            where.append("(d.created_at<? OR (d.created_at=? AND d.id<?))")
            params += [c_at, c_at, c_id]
        base = ("SELECT d.* FROM dictations d JOIN jobs j ON j.id=d.job_id WHERE " + " AND ".join(where))
        items: list[dict] = []
        last = None
        while len(items) <= limit:
            sql, p = base, list(params)
            if last is not None:
                sql += " AND (d.created_at<? OR (d.created_at=? AND d.id<?))"
                p += [last[0], last[0], last[1]]
            rows = self.db.all(sql + " ORDER BY d.created_at DESC, d.id DESC LIMIT ?", (*p, BATCH))
            if not rows:
                break
            last = (rows[-1]["created_at"], rows[-1]["id"])
            got = self.views(rows)
            items += [v for v in got if status is None or v["status"] == status]
            if len(rows) < BATCH:
                break
        more = len(items) > limit
        items = items[:limit]
        nxt = encode_cursor(items[-1]["created_at"], items[-1]["id"]) if more and items else None
        return items, nxt

    # --- deletes (console) ---
    def is_running(self, r) -> bool:
        job = self.svc.store.row(r["job_id"])
        retr = self.steps(r).get("retranscribe") or {}
        return (job is not None and job["status"] in LIVE_JOB) or retr.get("status") == "running"

    def delete(self, entry_id: str) -> None:
        r = self.row(entry_id)
        if r is None:
            raise DictationError(404, "not_found", "dictation not found")
        if self.is_running(r):
            raise DictationError(409, "running", "this dictation is still being transcribed")
        self.svc.delete(r["job_id"])

    async def clear(self) -> int:
        import asyncio
        rows = self.db.all("SELECT id, job_id, steps FROM dictations")
        live = self.db.one("SELECT 1 AS n FROM dictations d JOIN jobs j ON j.id=d.job_id"
                           f" WHERE j.status IN ({','.join('?' * len(LIVE_JOB))}) LIMIT 1", LIVE_JOB)
        if live or any((self.steps(r).get("retranscribe") or {}).get("status") == "running" for r in rows):
            raise DictationError(409, "running", "a dictation is still being transcribed")
        for n, r in enumerate(rows, 1):
            self.svc.delete(r["job_id"])
            if n % 50 == 0:
                await asyncio.sleep(0)                  # the loop keeps answering during a long clear
        return len(rows)


def _error_fields(error: dict | None) -> dict:
    error = error or {}
    out = {"code": str(error.get("code") or "error")[:60]}
    msg = error.get("error") if isinstance(error.get("error"), str) else error.get("message")
    if msg:
        out["error"] = scrub(msg)
    return out


# ---------------------------------------------------------------- one audio upload
class Capture:
    """The link between one `/v1/audio/*` upload and its entry (history on, id present).

    `attach` runs once the upload became a job: the first upload of an id creates the entry (pointing at its job,
    `primary`); a second upload with the same id is a client Retry — the entry keeps its old job until the new one
    SUCCEEDS (`commit` swaps and deletes the old job), and when the new one fails `fail` deletes the new job and
    records the error on the entry (atomic Retry)."""

    def __init__(self, d: Dictations, take: Take, key_id: str | None):
        self.d, self.take, self.key_id = d, take, key_id
        self.attached = False        # an entry exists for this answer: the response carries X-Dictation-Id
        self.primary = False
        self.finished = False        # commit() or fail() ran: the entry has its outcome
        self.job_id: str | None = None
        self.steps: dict = {}

    @property
    def id(self) -> str:
        return self.take.id

    def _insert(self, job_id: str, steps: dict) -> None:
        t, at = self.take, now_iso()
        self.d.db.execute(
            "INSERT INTO dictations(id, job_id, client, client_version, mode, target, app_id, app_name, app_site,"
            " app_category, api_key_id, device, delivered, steps, attempts, created_at, updated_at)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'none',?,1,?,?)",
            (t.id, job_id, t.client, t.version, t.mode, t.target, t.app_id, t.app_name, t.site, t.category, self.key_id,
             self._device(), json.dumps(steps, ensure_ascii=False), at, at))

    def _device(self) -> str | None:
        """Item 6: the name of the key this entry is made with, as it is now (a later rename doesn't change it);
        None for the password, open mode and loopback."""
        keys = getattr(self.d.svc, "api_keys", None)
        info = keys.info(self.key_id) if keys is not None and self.key_id else None
        return info["name"] if info else None

    def attach(self, job_id: str) -> None:
        self.job_id = job_id
        r = self.d.row(self.take.id)
        if r is not None and self.key_id is not None and r["api_key_id"] != self.key_id:
            self.take.id = ulid()                  # somebody else's id: never touch their entry
            r = None
        if r is None:
            steps = {"transcribe": {"status": "running", "at": now_iso()}}
            # P8.1 item 5: the take's streaming-preview record (no text), when one ran
            pv = getattr(self.d.svc, "dictation_preview", None)
            if pv is not None and (rec := pv.pop_stash(self.take.id, self.key_id)) is not None:
                steps["preview"] = rec
            self._insert(job_id, steps)
            self.primary = True
        else:
            self.d._write(r["id"], attempts=r["attempts"] + 1)
        self.attached = True

    def transcribed(self, job: dict) -> None:
        self.steps["transcribe"] = {k: v for k, v in {
            "status": "ok", "at": now_iso(), "sec": job.get("processing_sec"), "model": job.get("model"),
            "language": job.get("language"), "worker": job.get("worker_label")}.items() if v is not None}

    def translated(self, note: str | None) -> None:
        path = ("already_english" if note == "already English"
                else "whisper_large_v3" if (note or "").startswith(("translated by Whisper", "text model couldn't"))
                else "text_model")
        self.steps["translate"] = {"status": "ok", "at": now_iso(), "path": path}

    def commit(self) -> None:
        """The take succeeded. First upload: its steps are stored. Retry: the entry now points at the new job and
        the old job (and its audio) goes; the earlier take's texts and steps are replaced."""
        if not self.attached:
            return
        self.finished = True
        d = self.d
        if self.primary:
            r = d.row(self.take.id)
            if r is not None:
                d._write(self.take.id, steps={**d.steps(r), **self.steps})
            return
        r = d.row(self.take.id)
        if r is None:                                  # the entry was deleted meanwhile: a new one starts
            if d.svc.store.row(self.job_id) is not None:     # (not after a Clear: the job is gone too)
                self._insert(self.job_id, self.steps)
            return
        old = r["job_id"]
        d._write(self.take.id, steps=self.steps, job_id=self.job_id, translated_text=None, cleaned_text=None,
                 selection_text=None, edited_text=None, answer_text=None, truncated=0, delivered="none")
        if old != self.job_id:
            d.svc.delete(old)

    def fail(self, step: str, code: str, error: str | None) -> None:
        """The take failed at `step`. First upload: the job stays (a failed transcript, or the kept spoken text);
        Retry: the new job is deleted and the entry keeps the old one with this error."""
        if not self.attached:
            return
        self.finished = True
        d = self.d
        failed = {"status": "failed", "at": now_iso(), "code": str(code or "error")[:60]}
        if error:
            failed["error"] = scrub(error)
        r = d.row(self.take.id)
        if self.primary:
            if r is not None:
                d._write(self.take.id, steps={**d.steps(r), **self.steps, step: failed})
            return
        if self.job_id and d.svc.store.row(self.job_id) is not None and (r is None or r["job_id"] != self.job_id):
            d.svc.delete(self.job_id)
        if r is not None:
            d.set_steps(self.take.id, **{step: failed})
