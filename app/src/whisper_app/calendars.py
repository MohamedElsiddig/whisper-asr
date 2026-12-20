"""P5 S3: ICS calendars (docs/plans/P5-MEETINGS-PLAN.md §4, §6.1, §7.5).

An ICS link is a secret address: stored in `calendar_accounts.secret`, never returned (only a masked `account_hint`),
never logged and never put in an error. Events are cached for now - 1 day .. now + 2 days, expanded (recurrence,
time zones, overridden instances) and replaced per account in one transaction on every sync. `match_recording`
(§4.3) is the module-level API the upload path will call; this module does not touch uploads.
"""
import asyncio
import json
import logging
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlsplit

import httpx

from . import imports
from .db import Database
from .ids import now_iso, parse_iso, ulid
from .imports import LinkError

log = logging.getLogger(__name__)
# httpx logs every request URL at INFO, and an ICS URL is a secret: fetch_ics runs with the proxy's scoped quiet flag
# (a context variable read by a filter on the httpx/httpcore loggers), so only these requests are silenced.
from .lm_proxy import _IN_PROXY as _QUIET_HTTP  # noqa: E402

POLL_SEC = 15 * 60                       # §4.2: no setting, no webhooks
MAX_BYTES = 5 << 20
MAX_EVENTS = 2000
TIMEOUT_SEC = 20.0
WINDOW_BACK, WINDOW_FWD = timedelta(days=1), timedelta(days=2)
FMT = "%Y-%m-%dT%H:%M:%SZ"              # fixed width, so string comparison is time comparison
PLATFORM_HOSTS = (("meet.google.com", "meet"), ("teams.microsoft.com", "teams"), ("teams.live.com", "teams"),
                  ("zoom.us", "zoom"), ("webex.com", "webex"), ("facetime.apple.com", "facetime"))
FAST_RULE = re.compile(rb"FREQ=(SECONDLY|MINUTELY)", re.I)
URL_RE = re.compile(r"https?://[^\s<>\"\\]+")
RESPONSES = {"ACCEPTED": "accepted", "TENTATIVE": "tentative", "DECLINED": "declined"}

# Matching weights (§4.3): the overlap share counts 0..1 (>= 50 % required); each other signal adds a fixed bonus
# and a winner needs MARGIN over the runner-up, otherwise the owner picks.
W_PLATFORM, W_START, W_ATTENDEES, MARGIN = 0.5, 0.5, 0.25, 0.25
MIN_OVERLAP = 0.5
START_BEFORE, START_AFTER = timedelta(minutes=10), timedelta(minutes=30)
APP_PLATFORMS = (("teams", {"teams"}), ("zoom", {"zoom"}), ("webex", {"webex"}), ("spark", {"webex"}),
                 ("facetime", {"facetime"}),
                 *((b, {"meet", "teams"}) for b in ("chrome", "edge", "safari", "webkit", "firefox", "brave",
                                                    "thebrowser", "chromium")))

SCHEMA = (
    """CREATE TABLE IF NOT EXISTS calendar_accounts (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, label TEXT NOT NULL, secret TEXT, access_token TEXT, expires_at TEXT,
    calendar_id TEXT, account_hint TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ok', last_sync TEXT, last_error TEXT,
    created_at TEXT NOT NULL, network TEXT NOT NULL DEFAULT 'internet', etag TEXT)""",
    """CREATE TABLE IF NOT EXISTS calendar_events (
    account_id TEXT NOT NULL REFERENCES calendar_accounts(id) ON DELETE CASCADE,
    uid TEXT NOT NULL, starts_at TEXT NOT NULL, ends_at TEXT NOT NULL, title TEXT NOT NULL DEFAULT '',
    organizer TEXT, attendees TEXT NOT NULL DEFAULT '[]', conference_url TEXT, platform TEXT, online_meeting_id TEXT,
    status TEXT NOT NULL DEFAULT 'confirmed', all_day INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (account_id, uid, starts_at))""",
    "CREATE INDEX IF NOT EXISTS calendar_events_time ON calendar_events(starts_at, ends_at)",
)
# P12: additive columns. held = who syncs (server | device); device = the desktop's name; scopes = from the token
# response; fails / retry_at = the back-off of a server row (15 -> 30 -> 60 min).
COLUMNS = (("held", "TEXT NOT NULL DEFAULT 'server'"), ("device", "TEXT"), ("scopes", "TEXT"),
           ("fails", "INTEGER NOT NULL DEFAULT 0"), ("retry_at", "TEXT"))
WAIT = timedelta(minutes=45)                # a device row with no push for this long shows "waiting"
BACKOFF_MIN = (15, 30, 60)
CAPS = {"title": 200, "name": 120, "email": 254}
MAX_ATTENDEES = 300


class ProviderError(Exception):
    """A provider failure with a safe message; `reauth` = the refresh token is dead (invalid_grant)."""

    def __init__(self, message: str, reauth: bool = False):
        super().__init__(message)
        self.reauth = reauth


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(FMT)


def to_utc(value: str) -> datetime:
    dt = parse_iso(value)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


# ------------------------------------------------------------------------------------------------ fetch
def mask_url(url: str) -> str:
    """`https://host/…/basic.ics`: the token part of the path and the whole query are dropped."""
    parts = urlsplit(url)
    last = parts.path.rstrip("/").rsplit("/", 1)[-1]
    return f"{parts.scheme}://{parts.netloc}/…" + (f"/{last}" if last.lower().endswith(".ics") else "")


async def check_hop(url: str, home: bool) -> None:
    """The URL guard for one hop (the first request and every redirect, on every poll)."""
    imports.validate_url_syntax(url)
    try:
        await imports._check_addresses(url, allow_private=home)
    except LinkError as e:
        code = {"network": "unreachable", "invalid_url": "private_address"}[e.code]
        raise LinkError(422, code, str(e), retryable=e.retryable) from None


async def fetch_ics(url: str, home: bool, etag: str | None = None, transport=None) -> tuple[bytes | None, str | None]:
    """Quiet wrapper: the httpx request lines of this fetch are dropped (the URL is a secret), and only of this fetch."""
    tok = _QUIET_HTTP.set(True)
    try:
        return await _fetch_ics(url, home, etag, transport)
    finally:
        _QUIET_HTTP.reset(tok)


async def _fetch_ics(url: str, home: bool, etag: str | None = None, transport=None) -> tuple[bytes | None, str | None]:
    """(body, etag); body None = 304 Not Modified. Redirects are walked by hand so each hop is guarded."""
    # shortcut: check_hop resolves the host and httpx resolves it again to connect, so a DNS-rebinding server can
    # answer a public address to the guard and a private one to the connection; upgrade = connect to the validated IP.
    headers = {"User-Agent": imports.UA, **({"If-None-Match": etag} if etag else {})}
    try:
        async with asyncio.timeout(TIMEOUT_SEC), httpx.AsyncClient(follow_redirects=False, timeout=TIMEOUT_SEC,
                                                                   transport=transport, headers=headers) as client:
            for _ in range(imports.MAX_REDIRECTS + 1):
                await check_hop(url, home)
                async with client.stream("GET", url) as res:
                    if res.status_code in (301, 302, 303, 307, 308) and res.headers.get("location"):
                        url = urljoin(url, res.headers["location"])
                        continue
                    if res.status_code == 304:
                        return None, etag
                    if res.status_code != 200:
                        raise LinkError(422, "unreachable", f"The calendar link answered {res.status_code}.")
                    body = bytearray()
                    async for chunk in res.aiter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise LinkError(422, "not_ics", "That calendar file is larger than 5 MB.")
                    return bytes(body), res.headers.get("etag")
            raise LinkError(422, "unreachable", "The calendar link redirects too many times.")
    except (httpx.HTTPError, TimeoutError) as e:      # str(e) can carry the URL: only the class name is kept
        raise LinkError(422, "unreachable", f"Couldn't reach the calendar ({type(e).__name__}).",
                        retryable=True) from None


# ------------------------------------------------------------------------------------------------ parse
def _platform(*texts) -> tuple[str | None, str | None]:
    for text in texts:
        for url in URL_RE.findall(str(text or "").replace("\\n", " ")):
            url = url.rstrip(".,;)")
            try:
                host = (urlsplit(url).hostname or "").lower()
            except ValueError:                                  # e.g. `http://[x`
                continue
            for suffix, platform in PLATFORM_HOSTS:
                if host == suffix or host.endswith("." + suffix):
                    return url, platform
    return None, None


def _person(prop) -> dict:
    email = str(prop).removeprefix("mailto:").removeprefix("MAILTO:").strip().lower()
    name = str(prop.params.get("CN") or email.split("@")[0])
    return {"name": name.split("@")[0] if "@" in name else name, "email": email or None}   # names only, never emails


def _when(value) -> datetime:
    """A date (all-day) is UTC midnight; shortcut: a floating time is read as UTC, upgrade with a per-account zone."""
    if not isinstance(value, datetime):
        return datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def parse_ics(data: bytes, now: datetime) -> list[dict]:
    """Events in [now - 1 day, now + 2 days], recurrence expanded. Raises LinkError(not_ics)."""
    import icalendar
    import recurring_ical_events
    try:
        if b"BEGIN:VCALENDAR" not in data[:4096].upper():
            raise ValueError("no VCALENDAR")
        # expansion is eager and unbounded: refuse the rules that explode it (unfolded, so a split line cannot hide one)
        # shortcut: BYSECOND/BYMINUTE lists on slower rules still expand (MAX_EVENTS caps the rows), check each parsed RRULE if a feed ever does it
        if FAST_RULE.search(re.sub(rb"\r?\n[ \t]", b"", data)):
            raise ValueError("sub-hourly recurrence")
        cal = icalendar.Calendar.from_ical(data)
        cal.subcomponents = [c for c in cal.subcomponents if c.name != "VEVENT" or c.get("DTSTART") is not None]
        found = recurring_ical_events.of(cal).between(now - WINDOW_BACK, now + WINDOW_FWD)
        self_email = str(cal.get("X-WR-CALNAME", "")).lower()          # Google names the feed after its owner
        self_email = self_email if "@" in self_email else None
        out = []
        for c in found[:MAX_EVENTS]:
            if c.name != "VEVENT":
                continue
            try:
                out.append(_event(c, self_email))
            except Exception:                                          # noqa: BLE001 - one bad event is skipped
                log.warning("calendar event skipped")
        return out
    except Exception as e:                                             # noqa: BLE001 - the parser raises anything
        raise LinkError(422, "not_ics", "That link isn't a calendar (.ics) file.") from e


def _event(c, self_email: str | None) -> dict:
    start = c.get("DTSTART").dt
    all_day = not isinstance(start, datetime)
    starts = _when(start)
    end = c.get("DTEND")
    ends = _when(end.dt) if end else starts + (c.get("DURATION").dt if c.get("DURATION") else
                                               timedelta(days=1) if all_day else timedelta())
    organizer = _person(c["ORGANIZER"]) if c.get("ORGANIZER") else None
    raw = c.get("ATTENDEE") or []
    attendees = [{**_person(a), "response": RESPONSES.get(str(a.params.get("PARTSTAT", "")).upper(), "none"),
                  "is_organizer": bool(organizer and _person(a)["email"] == organizer["email"])}
                 for a in (raw if isinstance(raw, list) else [raw])]
    url, platform = _platform(c.get("X-GOOGLE-CONFERENCE"), c.get("X-MICROSOFT-SKYPETEAMSMEETINGURL"), c.get("URL"),
                              c.get("LOCATION"), c.get("DESCRIPTION"))
    status = str(c.get("STATUS", "confirmed")).lower()
    if self_email and any(a["email"] == self_email and a["response"] == "declined" for a in attendees):
        status = "declined"
    return {"uid": str(c.get("UID") or ""), "starts_at": iso(starts), "ends_at": iso(max(ends, starts)),
            "title": str(c.get("SUMMARY") or ""), "organizer": organizer, "attendees": attendees,
            "conference_url": url, "platform": platform, "status": status, "all_day": all_day}


# ------------------------------------------------------------------------------------------------ shapes
def public_event(row: dict) -> dict:
    """The CalendarEvent of docs/plans/P5-MEETINGS-PLAN.md §7.1 (+ `all_day`)."""
    return {"account_id": row["account_id"], "uid": row["uid"], "starts_at": row["starts_at"],
            "ends_at": row["ends_at"], "title": row["title"], "platform": row["platform"],
            "has_conference": bool(row["conference_url"]), "all_day": bool(row["all_day"]),
            "attendees": [{"name": a["name"], "email": a["email"]} for a in row["attendees"]]}


def _full(r) -> dict:
    org = json.loads(r["organizer"] or "null")             # `organizer_email` is the shape Meetings.link_event reads
    return {"account_id": r["account_id"], "uid": r["uid"], "starts_at": r["starts_at"], "ends_at": r["ends_at"],
            "title": r["title"], "platform": r["platform"], "conference_url": r["conference_url"],
            "status": r["status"], "all_day": bool(r["all_day"]), "organizer": org,
            "organizer_email": (org or {}).get("email"), "attendees": json.loads(r["attendees"])}


def account_row(r) -> dict:
    """The CalendarAccount of §7.1 + P12: the secret and tokens never leave the table."""
    device, status = r["held"] == "device", r["status"]
    if device and datetime.now(timezone.utc) - to_utc(r["last_sync"] or r["created_at"]) > WAIT:
        status = "waiting"                                          # computed on read: the app is closed or asleep
    return {"id": r["id"], "kind": r["kind"], "label": r["label"], "account_hint": r["account_hint"],
            "network": r["network"], "status": status, "last_sync": r["last_sync"],
            "last_error": r["last_error"], "held": r["held"], "device": r["device"],
            "scopes": [] if device else (r["scopes"] or "").split()}


def _txt(value, limit: int) -> str:
    """Trimmed, control characters out (a newline becomes a space), cut to `limit`."""
    value = re.sub(r"[\t\r\n]+", " ", str(value or ""))
    return "".join(c for c in value if unicodedata.category(c) != "Cc").strip()[:limit]


def clean_device_events(events: list[dict], now: datetime) -> list[dict]:
    """Pushed DeviceEvents -> calendar_events rows: lengths capped, times as UTC `FMT`, only the server's window.
    Raises LinkError(422 invalid)."""
    lo, hi = iso(now - WINDOW_BACK), iso(now + WINDOW_FWD)
    person = lambda p: {"name": _txt(p["name"], CAPS["name"]), "email": _txt(p.get("email"), CAPS["email"]) or None}  # noqa: E731
    out = []
    for e in events:
        try:
            starts, ends = to_utc(e["starts_at"]), to_utc(e["ends_at"])
        except ValueError:
            raise LinkError(422, "invalid", "An event time isn't an ISO 8601 time.") from None
        starts_at, ends_at = iso(starts), iso(max(ends, starts))
        if ends_at < lo or starts_at > hi:
            continue
        url = _txt(e.get("conference_url"), 1000)
        try:
            url = url if urlsplit(url).scheme.lower() in ("http", "https") else None     # it is opened by a click
        except ValueError:                                                                # e.g. `http://[x`
            url = None
        out.append({"uid": _txt(e["uid"], 500), "starts_at": starts_at, "ends_at": ends_at,
                    "title": _txt(e["title"], CAPS["title"]), "all_day": e["all_day"], "status": e["status"],
                    "organizer": person(e["organizer"]) if e.get("organizer") else None,
                    "attendees": [{**person(a), "response": a["response"], "is_organizer": a["is_organizer"],
                                   **({"is_self": True} if a.get("is_self") else {})} for a in e["attendees"][:MAX_ATTENDEES]],
                    "conference_url": url, "platform": e.get("platform"),
                    "online_meeting_id": _txt(e.get("online_meeting_id"), 200) or None})
    return out


# ------------------------------------------------------------------------------------------------ queries
def events_between(db: Database, start: datetime, end: datetime) -> list[dict]:
    rows = db.all("SELECT * FROM calendar_events WHERE status != 'cancelled' AND ends_at > ? AND starts_at < ?"
                  " ORDER BY starts_at, title", (iso(start), iso(end)))
    return [_full(r) for r in rows]


def now_events(db: Database, margin_min: int, now: datetime | None = None) -> list[dict]:
    """In progress or starting within the margin; all-day events are background, not a call."""
    now = now or datetime.now(timezone.utc)
    return [e for e in events_between(db, now, now + timedelta(minutes=margin_min)) if not e["all_day"]]


def get_event(db: Database, account_id: str, uid: str, starts_at: str) -> dict | None:
    """One cached event with its full attendees, organizer and conference URL (None when it left the window)."""
    r = db.one("SELECT * FROM calendar_events WHERE account_id=? AND uid=? AND starts_at=?",
               (account_id, uid, starts_at))
    return _full(r) if r else None


def _score(e: dict, start: datetime, end: datetime, detected_app: str | None) -> float | None:
    """Overlap share (None below MIN_OVERLAP) plus the bonus signals."""
    es, ee = to_utc(e["starts_at"]), to_utc(e["ends_at"])
    if end > start:
        share = (min(end, ee) - max(start, es)) / (end - start)
    else:                                                           # no duration: a point in time
        share = 1.0 if es <= start < ee else 0.0
    if share < MIN_OVERLAP:
        return None
    app = (detected_app or "").lower()
    wanted = set().union(*(p for key, p in APP_PLATFORMS if key in app))
    score = share + (W_PLATFORM if e["platform"] in wanted else 0)
    score += W_START if -START_AFTER <= es - start <= START_BEFORE else 0     # recording began -10..+30 min of start
    return score + (W_ATTENDEES if len(e["attendees"]) > 1 else 0)


def match_recording(db: Database, recorded_at: str, duration_sec: float | None, detected_app: str | None,
                    ical_uid: str | None = None) -> dict:
    """§4.3 -> {"match": "client"|"auto"|"suggested"|None, "event": full event | None, "candidates": [CalendarEvent]}."""
    start = to_utc(recorded_at)
    if ical_uid:                                                    # the client named the event: nearest start wins
        rows = db.all("SELECT * FROM calendar_events WHERE uid=? AND status != 'cancelled'", (ical_uid,))
        if rows:
            best = min(rows, key=lambda r: abs(to_utc(r["starts_at"]) - start))
            return {"match": "client", "event": _full(best), "candidates": []}
    end = start + timedelta(seconds=max(duration_sec or 0, 0))
    scored, seen = [], set()
    for e in events_between(db, start, end + timedelta(seconds=1)):
        if e["all_day"] or e["status"] == "declined" or (e["uid"], e["starts_at"]) in seen:
            continue                                                # the same meeting in two calendars counts once
        seen.add((e["uid"], e["starts_at"]))
        s = _score(e, start, end, detected_app)
        if s is not None:
            scored.append((s, e))
    scored.sort(key=lambda t: -t[0])
    if not scored:
        return {"match": None, "event": None, "candidates": []}
    if len(scored) == 1 or scored[0][0] - scored[1][0] >= MARGIN:
        return {"match": "auto", "event": scored[0][1], "candidates": []}
    return {"match": "suggested", "event": None, "candidates": [public_event(e) for _, e in scored]}


# ------------------------------------------------------------------------------------------------ service
class Calendars:
    def __init__(self, db: Database, transport=None, settings=None):
        from .calendar_oauth import OAuth                          # it imports this module
        from .config import Settings
        self.db, self.transport = db, transport                    # transport: tests only
        self.oauth = OAuth(self, settings or Settings())
        for stmt in SCHEMA:
            db.execute(stmt)
        have = {c["name"] for c in db.all("PRAGMA table_info(calendar_accounts)")}
        for col, ddl in COLUMNS:
            if col not in have:
                db.execute(f"ALTER TABLE calendar_accounts ADD COLUMN {col} {ddl}")
        # a sync died with the app (a device row is "syncing" until its first push, so only server rows)
        db.execute("UPDATE calendar_accounts SET status='ok' WHERE status='syncing' AND held='server'")
        self._locks: dict[str, asyncio.Lock] = {}
        self._tasks: dict[str, asyncio.Task] = {}

    def accounts(self) -> list[dict]:
        return [account_row(r) for r in self.db.all("SELECT * FROM calendar_accounts ORDER BY created_at, id")]

    def account(self, account_id: str) -> dict:
        return account_row(self.db.one("SELECT * FROM calendar_accounts WHERE id=?", (account_id,)))

    def add_device(self, kind: str, label: str | None, hint: str, device: str) -> tuple[dict, bool]:
        """(account, created): the same kind + email again is the same row (a reinstall or a renamed machine)."""
        label, hint, device = _txt(label, 80), _txt(hint, 254), _txt(device, 64)
        if not hint or not device:
            raise LinkError(422, "invalid", "A device calendar needs an account_hint and a device name.")
        r = self.db.one("SELECT id FROM calendar_accounts WHERE kind=? AND held='device' AND lower(account_hint)=?",
                        (kind, hint.lower()))
        if r:
            self.db.execute("UPDATE calendar_accounts SET device=? WHERE id=?", (device, r["id"]))
            return self.account(r["id"]), False
        account_id = ulid()
        self.db.execute("INSERT INTO calendar_accounts (id, kind, label, account_hint, status, created_at, network,"
                        " held, device) VALUES (?,?,?,?, 'syncing', ?, 'internet', 'device', ?)",
                        (account_id, kind, label or hint, hint, now_iso(), device))
        return self.account(account_id), True

    def put_events(self, account_id: str, events: list[dict]) -> None:
        """A device push: replaces the cache in one transaction, like a sync. Events are already shape-checked."""
        now = datetime.now(timezone.utc)
        self._store(account_id, clean_device_events(events, now), now, None)

    def held(self, account_id: str) -> str | None:
        r = self.db.one("SELECT held FROM calendar_accounts WHERE id=?", (account_id,))
        return r["held"] if r else None

    async def add_ics(self, url: str, label: str | None, network: str) -> dict:
        url = url.strip()
        if url.lower().startswith("webcal://"):
            url = "https://" + url[len("webcal://"):]
        url = imports.validate_url_syntax(url)
        if self.db.one("SELECT 1 FROM calendar_accounts WHERE secret=?", (url,)):
            raise LinkError(422, "duplicate", "That calendar is already added.")
        body, etag = await fetch_ics(url, network == "home", transport=self.transport)
        now = datetime.now(timezone.utc)
        events = await asyncio.to_thread(parse_ics, body, now)
        account_id = ulid()
        self.db.execute("INSERT INTO calendar_accounts (id, kind, label, secret, account_hint, status, last_sync,"
                        " created_at, network) VALUES (?, 'ics', ?, ?, ?, 'ok', ?, ?, ?)",
                        (account_id, (label or "").strip()[:80] or urlsplit(url).hostname, url, mask_url(url),
                         now_iso(), now_iso(), network))
        self._store(account_id, events, now, etag)
        return account_row(self.db.one("SELECT * FROM calendar_accounts WHERE id=?", (account_id,)))

    def delete(self, account_id: str) -> bool:
        self._locks.pop(account_id, None)
        return self.db.execute("DELETE FROM calendar_accounts WHERE id=?", (account_id,)).rowcount > 0

    def _store(self, account_id: str, events: list[dict], now: datetime, etag: str | None) -> None:
        """Replace the account's cached events in one transaction; `etag` carries the day it was fetched, so an
        unchanged feed is still re-read once a day (its recurring events enter the window)."""
        rows = [("INSERT OR REPLACE INTO calendar_events (account_id, uid, starts_at, ends_at, title, organizer,"
                 " attendees, conference_url, platform, status, all_day, online_meeting_id) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (account_id, e["uid"], e["starts_at"], e["ends_at"], e["title"], json.dumps(e["organizer"]),
                  json.dumps(e["attendees"]), e["conference_url"], e["platform"], e["status"], int(e["all_day"]),
                  e.get("online_meeting_id")))
                for e in events]
        self.db.transaction([
            ("DELETE FROM calendar_events WHERE account_id=?", (account_id,)), *rows,
            ("UPDATE calendar_accounts SET status='ok', last_sync=?, last_error=NULL, etag=? WHERE id=?",
             (now_iso(), f"{now:%Y-%m-%d}|{etag}" if etag else None, account_id))])

    def _prune(self, account_id: str, now: datetime) -> None:
        self.db.execute("DELETE FROM calendar_events WHERE account_id=? AND (ends_at < ? OR starts_at > ?)",
                        (account_id, iso(now - WINDOW_BACK), iso(now + WINDOW_FWD)))

    def start_sync(self, account_id: str) -> asyncio.Task | None:
        """'Sync now': marks the account syncing and runs in the background."""
        if self.db.one("SELECT 1 FROM calendar_accounts WHERE id=?", (account_id,)) is None:
            return None
        if account_id in self._tasks:                               # already running: no second one
            return self._tasks[account_id]
        self.db.execute("UPDATE calendar_accounts SET status='syncing' WHERE id=? AND status != 'reauth'",
                        (account_id,))
        task = asyncio.create_task(self.sync(account_id, force=True), name="calendar-sync")
        self._tasks[account_id] = task
        task.add_done_callback(lambda _: self._tasks.pop(account_id, None))
        return task

    async def sync(self, account_id: str, force: bool = False) -> None:
        async with self._locks.setdefault(account_id, asyncio.Lock()):
            r = self.db.one("SELECT * FROM calendar_accounts WHERE id=?", (account_id,))
            if r is None or r["held"] == "device":                  # a device row is pushed to, never pulled
                return
            now = datetime.now(timezone.utc)
            if r["kind"] != "ics":
                return await self._sync_oauth(r, now, force)
            etag = (r["etag"] or "").partition("|")
            fresh = etag[0] == f"{now:%Y-%m-%d}"
            try:
                body, new_etag = await fetch_ics(r["secret"], r["network"] == "home",
                                                 etag[2] if fresh and etag[2] else None, self.transport)
                if body is None:                                    # 304: the cache stays, the window moves
                    self._prune(account_id, now)
                    self.db.execute("UPDATE calendar_accounts SET status='ok', last_sync=?, last_error=NULL"
                                    " WHERE id=?", (now_iso(), account_id))
                    return
                self._store(account_id, await asyncio.to_thread(parse_ics, body, now), now, new_etag)
            except LinkError as e:
                self._fail(account_id, str(e))
            except Exception as e:                                  # noqa: BLE001 - one account never stops the loop
                log.warning("calendar sync failed: %s", type(e).__name__)
                self._fail(account_id, f"Sync failed ({type(e).__name__}).")

    async def _sync_oauth(self, r, now: datetime, force: bool) -> None:
        """Graph / Google. reauth stops all attempts until sign-in again; any other failure backs off 15 -> 30 -> 60 min
        (the poll skips the row until then; Sync now does not wait)."""
        account_id = r["id"]
        if r["status"] == "reauth" or (not force and r["retry_at"] and r["retry_at"] > iso(now)):
            return
        reauth, message = False, None
        try:
            self._store(account_id, clean_device_events(await self.oauth.events(r, now), now), now, None)
            self.db.execute("UPDATE calendar_accounts SET fails=0, retry_at=NULL WHERE id=?", (account_id,))
            return
        except ProviderError as e:
            reauth, message = e.reauth, str(e)
        except Exception as e:                                      # noqa: BLE001 - one account never stops the loop
            log.warning("calendar sync failed: %s", type(e).__name__)
            message = f"Sync failed ({type(e).__name__})."
        if reauth:
            self.db.execute("UPDATE calendar_accounts SET status='reauth', last_error=? WHERE id=?",
                            (message[:300], account_id))
            return
        fails = r["fails"] + 1
        wait = BACKOFF_MIN[min(fails, len(BACKOFF_MIN)) - 1]
        self.db.execute("UPDATE calendar_accounts SET status='error', last_error=?, fails=?, retry_at=? WHERE id=?",
                        (message[:300], fails, iso(now + timedelta(minutes=wait)), account_id))

    def _fail(self, account_id: str, message: str) -> None:
        self.db.execute("UPDATE calendar_accounts SET status='error', last_error=? WHERE id=?",
                        (message[:300], account_id))

    async def run_forever(self) -> None:
        """Poll every account each POLL_SEC; a failing account waits for the next round (no retry storm)."""
        while True:
            try:
                ids = [r["id"] for r in self.db.all("SELECT id FROM calendar_accounts")]
            except Exception as e:                                  # noqa: BLE001 - retried at the next poll
                log.warning("calendar poll failed: %s", type(e).__name__)
                ids = []
            for account_id in ids:
                try:
                    await self.sync(account_id)
                except Exception as e:                              # noqa: BLE001 - one account never kills the poll
                    log.warning("calendar sync crashed: %s", type(e).__name__)
            await asyncio.sleep(POLL_SEC)
