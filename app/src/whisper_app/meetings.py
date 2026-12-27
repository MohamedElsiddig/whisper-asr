"""P5: meetings, attendees and action items (docs/API-CONTRACT.md "P5 — Meetings, calendars, action items").

A meeting is a side row of a job (`source: "meeting"` or any recording the owner links to an event). Rows live and
die with the job (ON DELETE CASCADE; `PRAGMA foreign_keys=ON`). Calendar matching (calendars.py) calls
`Meetings.link_event`; the routes are in `meetings_api.py`. Emails stay in this table: documents and exports show
names only.
"""
import asyncio
import json
import logging
import re
import unicodedata
from datetime import timezone
from html.parser import HTMLParser

from .calendars import match_recording
from .ids import now_iso, parse_iso, ulid
from .jobs import decode_cursor, encode_cursor

log = logging.getLogger(__name__)
PLATFORMS = ("meet", "teams", "zoom", "webex", "facetime", "other")
RESPONSES = ("accepted", "tentative", "declined", "none")
STATUSES = ("open", "done")
MAX_META_BYTES = 64 * 1024
MAX_ATTENDEES = 300
MAX_TITLE, MAX_NAME, MAX_EMAIL, MAX_APP, MAX_ITEM, MAX_DUE = 200, 120, 254, 120, 1000, 60
MAX_T_SEC = 7 * 24 * 3600
MAX_DOC_BYTES = 2 * 1024 * 1024

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS meetings (
    id TEXT PRIMARY KEY, job_id TEXT NOT NULL UNIQUE REFERENCES jobs(id) ON DELETE CASCADE,
    title TEXT, starts_at TEXT, ends_at TEXT, platform TEXT, detected_app TEXT,
    event_account_id TEXT, event_uid TEXT, match TEXT, remote_id TEXT, imported TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS meeting_attendees (
    id TEXT PRIMARY KEY, meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
    name TEXT NOT NULL, email TEXT, is_self INTEGER NOT NULL DEFAULT 0, is_organizer INTEGER NOT NULL DEFAULT 0,
    invited INTEGER NOT NULL DEFAULT 1, response TEXT, attended INTEGER, joined_sec REAL, attended_sec REAL,
    source TEXT NOT NULL, speaker_key TEXT, person_id TEXT, talk_sec REAL, position INTEGER NOT NULL DEFAULT 0)""",
    "CREATE INDEX IF NOT EXISTS meeting_attendees_meeting ON meeting_attendees(meeting_id, position)",
    """CREATE TABLE IF NOT EXISTS action_items (
    id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    meeting_id TEXT REFERENCES meetings(id) ON DELETE SET NULL, text TEXT NOT NULL,
    assignee_id TEXT REFERENCES meeting_attendees(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'open', due TEXT, t_sec REAL, origin TEXT NOT NULL,
    position INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, done_at TEXT,
    src TEXT)""",     # src: the document's own wording (normalised), so an edited item is not extracted again
    """CREATE TABLE IF NOT EXISTS meeting_transcript_entries (
    meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE, idx INTEGER NOT NULL, name TEXT NOT NULL,
    start_sec REAL NOT NULL, end_sec REAL NOT NULL, text TEXT NOT NULL, PRIMARY KEY(meeting_id, idx))""",
    "CREATE INDEX IF NOT EXISTS action_items_job ON action_items(job_id, position)",
    "CREATE INDEX IF NOT EXISTS action_items_status ON action_items(status, created_at DESC, id DESC)",
)


_NO_ANGLE = str.maketrans("", "", "<>")


class MeetingError(Exception):
    def __init__(self, status: int, message: str, code: str):
        super().__init__(message)
        self.status, self.code = status, code


def _bad(message: str) -> MeetingError:
    return MeetingError(422, message, "invalid")


def clean(v, field: str, limit: int, required: bool = False) -> str | None:
    """A trimmed string without control characters; a non-string or too long value is a 422."""
    if v is None:
        v = ""
    if not isinstance(v, str):
        raise _bad(f"{field} must be a string")
    v = "".join(c for c in v if unicodedata.category(c) != "Cc").strip()
    if len(v) > limit:
        raise _bad(f"{field} is at most {limit} characters")
    if required and not v:
        raise _bad(f"{field} is required")
    return v or None


def clean_iso(v, field: str) -> str | None:
    """An ISO 8601 time with an offset (as sent); anything else is a 422."""
    v = clean(v, field, 40)
    if v is None:
        return None
    try:
        ok = parse_iso(v).tzinfo is not None
    except ValueError:
        ok = False
    if not ok:
        raise _bad(f"{field} must be an ISO 8601 time with an offset")
    return v


def parse_recorded_at(raw: str | None) -> str | None:
    """The `recorded_at` form field, stored as UTC (`2026-11-10T10:00:00Z`)."""
    v = clean_iso(raw, "recorded_at")
    if v is None:
        return None
    return parse_iso(v).astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _attendee(a, i: int) -> dict:
    if not isinstance(a, dict):
        raise _bad(f"attendees[{i}] must be an object")
    resp = a.get("response")
    if resp is not None and resp not in RESPONSES:
        raise _bad(f"attendees[{i}].response must be one of {', '.join(RESPONSES)}")
    name = clean(a.get("name"), f"attendees[{i}].name", MAX_NAME, True)
    return {"name": name.split("@")[0].strip() or "Unknown",      # names only, never emails (the email field keeps it)
            "email": clean(a.get("email"), f"attendees[{i}].email", MAX_EMAIL),
            "response": resp, "is_self": a.get("is_self") is True, "is_organizer": a.get("is_organizer") is True}


def _event(ev) -> dict:
    if not isinstance(ev, dict):
        raise _bad("meeting.event must be an object")
    atts = ev.get("attendees") or []
    if not isinstance(atts, list) or len(atts) > MAX_ATTENDEES:
        raise _bad(f"event.attendees must be a list of at most {MAX_ATTENDEES}")
    org = ev.get("organizer")
    org = org if isinstance(org, dict) else {"email": org} if isinstance(org, str) else {}
    return {"account_id": clean(ev.get("account_id"), "event.account_id", 80),
            "uid": clean(ev.get("uid") or ev.get("ical_uid"), "event.uid", 500),
            "starts_at": clean_iso(ev.get("starts_at"), "event.starts_at"),
            "ends_at": clean_iso(ev.get("ends_at"), "event.ends_at"),
            "title": clean(ev.get("title"), "event.title", MAX_TITLE),
            "platform": ev.get("platform") if ev.get("platform") in PLATFORMS else None,
            "organizer_email": clean(org.get("email"), "event.organizer.email", MAX_EMAIL),
            "attendees": [_attendee(a, i) for i, a in enumerate(atts)]}


def parse_meeting(raw: str) -> dict:
    """The upload's `meeting` JSON field -> a validated dict (422 `invalid` on anything off)."""
    if len(raw.encode()) > MAX_META_BYTES:
        raise _bad("meeting is larger than 64 KB")
    try:
        d = json.loads(raw)
    except ValueError as e:
        raise _bad("meeting must be a JSON object") from e
    if not isinstance(d, dict):
        raise _bad("meeting must be a JSON object")
    if d.get("platform") is not None and d["platform"] not in PLATFORMS:
        raise _bad(f"platform must be one of {', '.join(PLATFORMS)}")
    return {"title": clean(d.get("title"), "title", MAX_TITLE), "platform": d.get("platform"),
            "detected_app": clean(d.get("detected_app"), "detected_app", MAX_APP),
            "event": _event(d["event"]) if d.get("event") is not None else None}


# ---------------------------------------------------------------- the Meeting Notes document's action table
class _Tables(HTMLParser):
    """Every <table> of the document with the text of the <h2> before it and its body rows (cells as text)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: list[tuple[str, list[list[str]]]] = []
        self.h2, self._in_h2, self._row, self._cell, self._th = "", False, None, None, False

    def handle_starttag(self, tag, attrs):
        if tag == "h2":
            self._in_h2, self.h2 = True, ""
        elif tag == "table":
            self.tables.append((self.h2, []))
        elif tag == "tr" and self.tables:
            self._close_row()                       # LLM-written HTML: a <tr> without </tr> is closed by the next one
            self._row, self._th = [], False
        elif tag in ("td", "th") and self._row is not None:
            self._close_cell()
            self._cell, self._th = [], self._th or tag == "th"

    def handle_data(self, data):
        if self._in_h2:
            self.h2 += data
        if self._cell is not None:
            self._cell.append(data)

    def _close_cell(self):
        if self._cell is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None

    def _close_row(self):
        if self._row is not None:
            self._close_cell()
            if self._row and not self._th:
                self.tables[-1][1].append(self._row)
            self._row = None

    def handle_endtag(self, tag):
        if tag == "h2":
            self._in_h2 = False
        elif tag in ("td", "th"):
            self._close_cell()
        elif tag in ("tr", "table"):
            self._close_row()


_NONE = {"", "—", "–", "-", "n/a"}
_CLOCK = re.compile(r"(?:(\d{1,4}):)?(\d{1,2}):(\d{2})")


def _cell(cells: list[str], i: int) -> str | None:
    v = "".join(c for c in cells[i] if unicodedata.category(c) != "Cc").strip() if len(cells) > i else ""
    return None if v.casefold() in _NONE else v


def table_items(doc_html: str) -> list[dict]:
    """[{text, owner, due, t_sec}] from the first table under an "Action items" heading (columns: #, action, owner,
    due, time ref). The Arabic heading is the one `prompts.in_arabic` asks for."""
    p = _Tables()
    p.feed(doc_html)
    p.close()
    rows = next((rows for h2, rows in p.tables if "action item" in h2.casefold() or "بنود العمل" in h2), [])
    out = []
    for cells in rows:
        text = _cell(cells, 1)
        if not text:
            continue
        m = _CLOCK.search(cells[4]) if len(cells) > 4 else None
        t = None
        if m and int(m.group(3)) < 60 and (m.group(1) is None or int(m.group(2)) < 60):   # 9:75 is no clock
            t = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            t = t if t < MAX_T_SEC else None
        out.append({"text": text, "owner": _cell(cells, 2), "due": (_cell(cells, 3) or "")[:MAX_DUE] or None,
                    "t_sec": t})
    return out


def norm(text: str) -> str:
    return re.sub(r"\W+", " ", text.casefold()).strip()


def pick_assignee(owner: str | None, attendees: list) -> str | None:
    """The attendee id for the owner named in the document: exact name, then first name (only when it is unique)."""
    if not owner:
        return None
    exact = [a["id"] for a in attendees if a["name"].casefold() == owner.casefold()]
    if exact:
        return exact[0]
    first = owner.split()[0].casefold()
    hits = [a["id"] for a in attendees if (a["name"].split() or [""])[0].casefold() == first]
    return hits[0] if len(hits) == 1 else None


# ---------------------------------------------------------------- the service
class Meetings:
    def __init__(self, svc):
        self.svc = svc
        self.db = svc.db
        for stmt in SCHEMA:
            self.db.execute(stmt)
        if "candidates" not in {c["name"] for c in self.db.all("PRAGMA table_info(meetings)")}:
            self.db.execute("ALTER TABLE meetings ADD COLUMN candidates TEXT")    # JSON, only while match='suggested'
        # S3 wiring sets this to `calendars.get_event(account_id, uid, starts_at) -> event dict | None`;
        # until then `PUT …/meeting {event}` answers 409 calendar_unavailable.
        self.event_lookup = None

    # --- reading
    def _meeting_row(self, job_id: str):
        return self.db.one("SELECT * FROM meetings WHERE job_id=?", (job_id,))

    def _attendees(self, meeting_id: str) -> list[dict]:
        rows = self.db.all("SELECT * FROM meeting_attendees WHERE meeting_id=? ORDER BY position, id", (meeting_id,))
        return [{"id": r["id"], "name": r["name"], "email": r["email"], "is_self": bool(r["is_self"]),
                 "is_organizer": bool(r["is_organizer"]), "invited": bool(r["invited"]), "response": r["response"],
                 "attended": None if r["attended"] is None else bool(r["attended"]),
                 "attended_sec": r["attended_sec"], "source": r["source"], "speaker_key": r["speaker_key"],
                 "talk_sec": r["talk_sec"]} for r in rows]

    def get(self, job_id: str) -> dict:
        r = self._meeting_row(job_id)
        if r is None:
            raise MeetingError(404, "this recording has no meeting", "meeting_not_found")
        extra = {"candidates": json.loads(r["candidates"] or "[]")} if r["match"] == "suggested" else {}
        return {"id": r["id"], "job_id": job_id, "title": r["title"], "starts_at": r["starts_at"],
                "ends_at": r["ends_at"], "platform": r["platform"], "detected_app": r["detected_app"],
                "match": r["match"],
                "event": {"account_id": r["event_account_id"], "uid": r["event_uid"]} if r["event_uid"] else None,
                "attendees": self._attendees(r["id"]), "imported": json.loads(r["imported"] or "{}"), **extra}

    def attach(self, jobs: list[dict]) -> None:
        """`meeting` summary on public Job dicts (list and detail answers): one query for the page."""
        if not jobs:
            return
        ids = [j["id"] for j in jobs]
        rows = self.db.all(
            "SELECT m.job_id, m.id, m.title, m.platform,"
            " (SELECT COUNT(*) FROM meeting_attendees WHERE meeting_id=m.id) AS attendees,"
            " (SELECT COUNT(*) FROM action_items WHERE job_id=m.job_id AND status='open') AS open_items"
            f" FROM meetings m WHERE m.job_id IN ({','.join('?' * len(ids))})", ids)
        found = {r["job_id"]: {"id": r["id"], "title": r["title"], "platform": r["platform"],
                               "attendees": r["attendees"], "open_action_items": r["open_items"]} for r in rows}
        for j in jobs:
            j["meeting"] = found.get(j["id"])

    # --- writing the meeting
    def _require_job(self, job_id: str) -> None:
        if self.svc.store.row(job_id) is None:
            raise MeetingError(404, "job not found", "job_not_found")

    def create_for_upload(self, job_id: str, meeting: dict) -> None:
        """The upload's validated `meeting` field. With an event the client matched, its title, times and attendees
        are stored (`match: "client"`); without one `match` stays null for the server-side matching."""
        at = now_iso()
        self.db.execute("INSERT INTO meetings(id, job_id, title, platform, detected_app, created_at, updated_at)"
                        " VALUES(?,?,?,?,?,?,?)",
                        (ulid(), job_id, meeting["title"], meeting["platform"], meeting["detected_app"], at, at))
        if meeting["event"]:
            self.link_event(job_id, meeting["event"], "client")

    def auto_match(self, job_id: str, meeting: dict, recorded_at: str, duration: float | None) -> None:
        """Server-side matching (plan 4.3) after an upload. A client event is only upgraded to the cached copy
        (same ical_uid); one without a cached match stays as the client sent it. Never raises: it must not fail an upload."""
        ev = meeting["event"]
        if ev and not ev.get("uid"):
            return
        try:
            res = match_recording(self.db, recorded_at, duration, meeting["detected_app"], ev and ev["uid"])
            if ev and res["match"] != "client":
                return
            if res["event"]:
                self.link_event(job_id, res["event"], res["match"])
            elif res["match"] == "suggested":
                self.db.execute("UPDATE meetings SET match='suggested', candidates=? WHERE job_id=?",
                                (json.dumps(res["candidates"]), job_id))
        except Exception as e:                                  # noqa: BLE001 - a calendar problem never fails the upload
            log.warning("meeting match failed: %s", type(e).__name__)

    def link_event(self, job_id: str, event: dict, match: str) -> dict:
        """Link a job to a calendar event, creating the meeting if it has none. `event` is a calendar-event dict
        ({account_id?, uid?, starts_at, ends_at, title, platform?, attendees: [{name, email?, response?,
        is_organizer?, is_self?}], organizer_email?}), `match` is client | auto | manual | suggested. Copies the
        title, times and attendees; an attendee already known (same email, else name) is updated in place so its
        action items stay assigned; manual attendees stay; calendar attendees that left the event are removed."""
        at = now_iso()
        r = self._meeting_row(job_id)
        stmts = []
        if r is None:
            mid = ulid()
            stmts.append(("INSERT INTO meetings(id, job_id, created_at, updated_at) VALUES(?,?,?,?)",
                          (mid, job_id, at, at)))
        else:
            mid = r["id"]
        stmts.append(("UPDATE meetings SET title=COALESCE(?, title), starts_at=?, ends_at=?,"
                      " platform=COALESCE(?, platform), event_account_id=?, event_uid=?, match=?, candidates=NULL,"
                      " updated_at=?"
                      " WHERE id=?", (event.get("title"), event.get("starts_at"), event.get("ends_at"),
                                      event.get("platform"), event.get("account_id"), event.get("uid"), match, at, mid)))
        old = {(a["email"] or a["name"]).casefold(): a for a in
               self.db.all("SELECT * FROM meeting_attendees WHERE meeting_id=?", (mid,))}
        keep, org = set(), (event.get("organizer_email") or "").casefold()
        for pos, a in enumerate(event.get("attendees") or []):
            key = (a.get("email") or a["name"]).casefold()
            is_org = int(bool(a.get("is_organizer")) or (bool(org) and key == org))
            if key in old:
                keep.add(old[key]["id"])
                stmts.append(("UPDATE meeting_attendees SET name=?, is_organizer=?, response=?, position=?, is_self=?"
                              " WHERE id=?", (a["name"], is_org, a.get("response"), pos,
                                              int(bool(a.get("is_self")) or bool(old[key]["is_self"])), old[key]["id"])))
            else:
                stmts.append(("INSERT INTO meeting_attendees(id, meeting_id, name, email, is_self, is_organizer,"
                              " response, source, position) VALUES(?,?,?,?,?,?,?,?,?)",
                              (ulid(), mid, a["name"], a.get("email"), int(bool(a.get("is_self"))), is_org,
                               a.get("response"), "calendar", pos)))
        for a in old.values():
            if a["source"] != "manual" and a["id"] not in keep:
                stmts.append(("DELETE FROM meeting_attendees WHERE id=?", (a["id"],)))
        stmts.append(("UPDATE action_items SET meeting_id=? WHERE job_id=? AND meeting_id IS NULL", (mid, job_id)))
        self.db.transaction(stmts)
        return self.get(job_id)

    def update(self, job_id: str, fields: dict) -> dict:
        """PUT: title / platform (manual edit) and `event` (link a cached calendar event)."""
        self._require_job(job_id)
        sets = {}                                               # validate everything before any row is written
        if "title" in fields:
            sets["title"] = clean(fields["title"], "title", MAX_TITLE)
        if "platform" in fields:
            if fields["platform"] is not None and fields["platform"] not in PLATFORMS:
                raise _bad(f"platform must be one of {', '.join(PLATFORMS)}")
            sets["platform"] = fields["platform"]
        if "event" in fields and fields["event"] is not None:
            ev = fields["event"]
            if self.event_lookup is None:
                raise MeetingError(409, "calendars are not available", "calendar_unavailable")
            found = self.event_lookup(ev["account_id"], ev["uid"], ev["starts_at"])
            if found is None:
                raise MeetingError(404, "that calendar event is not in the cache", "event_not_found")
            self.link_event(job_id, found, "manual")
        if self._meeting_row(job_id) is None:
            at = now_iso()
            self.db.execute("INSERT INTO meetings(id, job_id, match, created_at, updated_at) VALUES(?,?,?,?,?)",
                            (ulid(), job_id, "manual", at, at))
        if sets:
            self.db.execute("UPDATE meetings SET " + ", ".join(f"{k}=?" for k in sets) + ", match='manual',"
                            " updated_at=? WHERE job_id=?", (*sets.values(), now_iso(), job_id))
        return self.get(job_id)

    def unlink(self, job_id: str) -> None:
        self.get(job_id)                                        # 404 when there is none
        self.db.execute("DELETE FROM meetings WHERE job_id=?", (job_id,))   # attendees cascade, items keep their text

    # --- attendees
    def _att_row(self, job_id: str, aid: str):
        m = self.get(job_id)
        r = self.db.one("SELECT * FROM meeting_attendees WHERE id=? AND meeting_id=?", (aid, m["id"]))
        if r is None:
            raise MeetingError(404, "attendee not found", "attendee_not_found")
        return r

    def _attendee_json(self, job_id: str, aid: str) -> dict:
        return next(a for a in self.get(job_id)["attendees"] if a["id"] == aid)

    def add_attendee(self, job_id: str, name: str, email: str | None) -> dict:
        m = self.get(job_id)
        if len(m["attendees"]) >= MAX_ATTENDEES:
            raise _bad(f"at most {MAX_ATTENDEES} attendees")
        aid = ulid()
        self.db.execute("INSERT INTO meeting_attendees(id, meeting_id, name, email, source, position)"
                        " VALUES(?,?,?,?,?,(SELECT COALESCE(MAX(position), -1) + 1 FROM meeting_attendees"
                        " WHERE meeting_id=?))",
                        (aid, m["id"], clean(name, "name", MAX_NAME, True), clean(email, "email", MAX_EMAIL),
                         "manual", m["id"]))
        return self._attendee_json(job_id, aid)

    def update_attendee(self, job_id: str, aid: str, fields: dict) -> dict:
        self._att_row(job_id, aid)
        sets = {}
        if "name" in fields:
            sets["name"] = clean(fields["name"], "name", MAX_NAME, True)
        if "email" in fields:
            sets["email"] = clean(fields["email"], "email", MAX_EMAIL)
        if "is_self" in fields:
            sets["is_self"] = int(bool(fields["is_self"]))
        if sets:
            self.db.execute("UPDATE meeting_attendees SET " + ", ".join(f"{k}=?" for k in sets) + " WHERE id=?",
                            (*sets.values(), aid))
        return self._attendee_json(job_id, aid)

    def delete_attendee(self, job_id: str, aid: str) -> None:
        self._att_row(job_id, aid)
        self.db.execute("DELETE FROM meeting_attendees WHERE id=?", (aid,))       # its items: assignee SET NULL

    # --- action items
    _ITEM_SQL = ("SELECT i.*, a.name AS assignee_name FROM action_items i"
                 " LEFT JOIN meeting_attendees a ON a.id=i.assignee_id")

    @staticmethod
    def _item_json(r) -> dict:
        return {"id": r["id"], "job_id": r["job_id"], "meeting_id": r["meeting_id"], "text": r["text"],
                "assignee_id": r["assignee_id"], "assignee_name": r["assignee_name"], "status": r["status"],
                "due": r["due"], "t_sec": r["t_sec"], "origin": r["origin"], "position": r["position"],
                "created_at": r["created_at"], "updated_at": r["updated_at"], "done_at": r["done_at"]}

    def items(self, job_id: str) -> list[dict]:
        self._require_job(job_id)
        return [self._item_json(r) for r in
                self.db.all(self._ITEM_SQL + " WHERE i.job_id=? ORDER BY i.position, i.id", (job_id,))]

    def _item(self, item_id: str) -> dict:
        r = self.db.one(self._ITEM_SQL + " WHERE i.id=?", (item_id,))
        if r is None:
            raise MeetingError(404, "action item not found", "item_not_found")
        return self._item_json(r)

    def _check_assignee(self, meeting_id: str | None, aid: str | None) -> None:
        if aid is not None and (meeting_id is None or self.db.one(
                "SELECT 1 FROM meeting_attendees WHERE id=? AND meeting_id=?", (aid, meeting_id)) is None):
            raise _bad("assignee_id must be an attendee of this meeting")

    @staticmethod
    def _t_sec(v):
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v < MAX_T_SEC):
            raise _bad("t_sec must be seconds >= 0")
        return v

    def add_item(self, job_id: str, text: str, assignee_id=None, due=None, t_sec=None, origin: str = "manual",
                 src: str | None = None) -> dict:
        self._require_job(job_id)
        m = self._meeting_row(job_id)
        mid = m["id"] if m else None
        self._check_assignee(mid, assignee_id)
        iid, at = ulid(), now_iso()
        self.db.execute("INSERT INTO action_items(id, job_id, meeting_id, text, assignee_id, due, t_sec, origin,"
                        " position, created_at, updated_at, src) VALUES(?,?,?,?,?,?,?,?,"
                        "(SELECT COALESCE(MAX(position), -1) + 1 FROM action_items WHERE job_id=?),?,?,?)",
                        (iid, job_id, mid, clean(text, "text", MAX_ITEM, True), assignee_id,
                         clean(due, "due", MAX_DUE), self._t_sec(t_sec), origin, job_id, at, at, src))
        return self._item(iid)

    def update_item(self, item_id: str, fields: dict) -> dict:
        cur = self._item(item_id)
        sets = {}
        if "text" in fields:
            sets["text"] = clean(fields["text"], "text", MAX_ITEM, True)
        if "assignee_id" in fields:
            self._check_assignee(cur["meeting_id"], fields["assignee_id"])
            sets["assignee_id"] = fields["assignee_id"]
        if "status" in fields:
            if fields["status"] not in STATUSES:
                raise _bad("status must be open or done")
            sets["status"] = fields["status"]
            sets["done_at"] = now_iso() if fields["status"] == "done" else None
        if "due" in fields:
            sets["due"] = clean(fields["due"], "due", MAX_DUE)
        if "t_sec" in fields:
            sets["t_sec"] = self._t_sec(fields["t_sec"])
        if "position" in fields:
            sets["position"] = fields["position"]
        if sets:
            self.db.execute("UPDATE action_items SET " + ", ".join(f"{k}=?" for k in sets) + ", updated_at=?"
                            " WHERE id=?", (*sets.values(), now_iso(), item_id))
        return self._item(item_id)

    def delete_item(self, item_id: str) -> None:
        self._item(item_id)
        self.db.execute("DELETE FROM action_items WHERE id=?", (item_id,))

    def list_all(self, status: str | None, assignee: str | None, limit: int, cursor: str | None) -> dict:
        where, params = [], []
        if status:
            where.append("i.status=?")
            params.append(status)
        if assignee:
            where.append("a.name=? COLLATE NOCASE")
            params.append(assignee)
        if cursor:
            c_at, c_id = decode_cursor(cursor)
            where.append("(i.created_at<? OR (i.created_at=? AND i.id<?))")
            params += [c_at, c_at, c_id]
        rows = self.db.all(
            "SELECT i.*, a.name AS assignee_name, COALESCE(m.title, j.filename) AS meeting_title,"
            " COALESCE(m.starts_at, j.recorded_at, j.created_at) AS meeting_date FROM action_items i"
            " LEFT JOIN meeting_attendees a ON a.id=i.assignee_id LEFT JOIN meetings m ON m.id=i.meeting_id"
            " JOIN jobs j ON j.id=i.job_id" + (" WHERE " + " AND ".join(where) if where else "")
            + " ORDER BY i.created_at DESC, i.id DESC LIMIT ?", (*params, limit + 1))
        items = [{**self._item_json(r), "meeting_title": r["meeting_title"], "meeting_date": r["meeting_date"]}
                 for r in rows[:limit]]
        nxt = encode_cursor(rows[limit - 1]["created_at"], rows[limit - 1]["id"]) if len(rows) > limit else None
        return {"items": items, "next_cursor": nxt}

    async def extract(self, job_id: str, source: str) -> dict:
        """Action items from the job's Meeting Notes document. Re-running never duplicates (normalised text) and
        never touches an existing item, so an edited one is kept as it is."""
        if source != "document":
            raise MeetingError(422, "only from: document is built", "not_built")
        r = self.svc.store.row(job_id)
        if r is None:
            raise MeetingError(404, "job not found", "job_not_found")
        files = json.loads(r["docs_files"] or "[]")
        notes = sorted((f for f in files if f["kind"] == "srs" and f["format"] == "html"),
                       key=lambda f: f.get("lang", "en") != "en")          # the English one when there is one
        name = notes[0]["name"] if notes else None
        path = self.svc.docs.file_path(job_id, name) if name and r["docs_type"] in ("notes", "mixed") else None
        if path is None:
            raise MeetingError(409, "this recording has no Meeting Notes document", "no_document")
        doc = await asyncio.to_thread(_read_text, path)
        m = self._meeting_row(job_id)
        atts = self._attendees(m["id"]) if m else []
        have = {norm(i["text"]) for i in self.items(job_id)}
        have |= {r["src"] for r in self.db.all("SELECT src FROM action_items WHERE job_id=? AND src IS NOT NULL", (job_id,))}
        added = kept = 0
        for it in table_items(doc):
            who = pick_assignee(it["owner"], atts)
            text = it["text"] if who or not it["owner"] else f"{it['text']} ({it['owner']})"
            if {norm(it["text"]), norm(text)} & have:
                kept += 1
                continue
            # shortcut: an item the owner deleted comes back on the next extract, upgrade with a tombstone if it annoys
            self.add_item(job_id, text[:MAX_ITEM], who, it["due"], it["t_sec"], origin="document", src=norm(it["text"]))
            have.add(norm(it["text"]))
            added += 1
        return {"added": added, "kept": kept, "items": self.items(job_id)}

    # --- exports (names only, never emails)
    def export_view(self, job_id: str) -> dict | None:
        m = self._meeting_row(job_id)
        items = self.items(job_id)
        if m is None and not items:
            return None
        att = self._attendees(m["id"]) if m else []
        return {"title": m["title"] if m else None, "starts_at": m["starts_at"] if m else None,
                "platform": m["platform"] if m else None, "attendees": [a["name"] for a in att],
                "action_items": [{"text": i["text"], "assignee": i["assignee_name"], "status": i["status"],
                                  "due": i["due"]} for i in items]}

    def export_header(self, job_id: str) -> str:
        v = self.export_view(job_id)
        if v is None:
            return ""
        date = v["starts_at"] or (self.svc.store.row(job_id)["recorded_at"])
        lines = [f"Meeting: {v['title']}" if v["title"] else None,
                 f"Date: {date[:16].replace('T', ' ')}" if date else None,
                 f"Attendees: {', '.join(v['attendees'])}" if v["attendees"] else None]
        if v["action_items"]:
            lines.append("Action items:")
            for i in v["action_items"]:
                extra = ", ".join(x for x in (i["assignee"], f"due {i['due']}" if i["due"] else None) if x)
                lines.append(f"- [{'x' if i['status'] == 'done' else ' '}] {i['text']}" + (f" ({extra})" if extra else ""))
        lines = [x for x in lines if x]
        return "\n".join(lines) + "\n\n" if lines else ""

    def doc_context(self, job_id: str, kind: str) -> str:
        """Header lines for the document user message (P5 S6): names only, never emails; "" without a meeting.
        Silent = attendees whose mapped talk time is 0; unknown (None) is not called silent. Document A also
        gets the stored action items so the document and the list agree."""
        m = self._meeting_row(job_id)
        if m is None:
            return ""
        # Titles and names come from external ICS feeds: drop angle brackets so they cannot fake a tag.
        # shortcut: past 50 attendees / 100 items the rest is dropped silently, raise the caps if a real meeting needs more.
        clean = lambda t: str(t).translate(_NO_ANGLE)
        att = self._attendees(m["id"])[:50]
        silent = [clean(a["name"]) for a in att if a["talk_sec"] == 0]
        date = m["starts_at"] or self.svc.store.row(job_id)["recorded_at"]
        bits = [clean(m["title"]) if m["title"] else None, date.replace("T", " ") if date else None,  # keeps the UTC offset
                f"Attendees: {', '.join(clean(a['name']) for a in att)}" + (f" (silent: {', '.join(silent)})" if silent else "")
                if att else None]
        out = "<meeting>\nMeeting: " + " · ".join(b for b in bits if b) + "\n"
        items = self.items(job_id)[:100] if kind == "srs" else []
        if items:
            out += "<action_items>\n"
            for i in items:
                due = f"due {i['due']}" if i["due"] else None
                out += f"- {clean(i['text'])} ({', '.join(clean(x) for x in (i['assignee_name'], due, i['status']) if x)})\n"
            out += "</action_items>\n"
        return out + "</meeting>\n"


def _read_text(path: str) -> str:
    with open(path, "rb") as f:
        return f.read(MAX_DOC_BYTES).decode("utf-8", "replace")
