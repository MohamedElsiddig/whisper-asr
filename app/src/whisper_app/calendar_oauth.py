"""P12 S3: Microsoft / Google sign-in on the server and their calendar mappers (docs/API-CONTRACT.md "P12").

Authorization code + PKCE S256, public client, loopback redirect. The flow state and verifier live in memory (like
PairingStore), single use, 10 min. Tokens go into `calendar_accounts` (refresh token in `secret`) and never into a
response, a log line or an error message: a provider failure is named by class or status only.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import logging
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from .calendars import MAX_BYTES, MAX_EVENTS, ProviderError, TIMEOUT_SEC, WINDOW_BACK, WINDOW_FWD, _platform, _when, iso, to_utc
from .ids import now_iso, ulid
from .imports import LinkError

log = logging.getLogger(__name__)

FLOW_TTL = 600
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
SCOPES = {"microsoft": "User.Read Calendars.Read offline_access",
          "google": "https://www.googleapis.com/auth/calendar.events.readonly"}
NAMES = {"microsoft": "Microsoft", "google": "Google"}
GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
MAX_PAGES = 20
MAX_FLOWS = 50


def pkce_challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def check_redirect(uri: str):
    """http, localhost / 127.0.0.1 / [::1], an explicit port, path `/`, nothing else. Returns the parts."""
    try:
        p = urlsplit(uri)
        port = p.port
    except (ValueError, AttributeError):
        port = None
    if (not port or p.scheme != "http" or p.hostname not in LOOPBACK or p.path != "/" or p.query or p.fragment
            or p.username or p.password):
        raise LinkError(422, "bad_redirect", "The sign-in address must be http://localhost:<port>/ or "
                                             "http://127.0.0.1:<port>/ on this computer.")
    return p


class OAuth:
    def __init__(self, cal, settings, clock=time.time):
        self.cal, self.s, self.clock = cal, settings, clock
        self.flows: dict[str, dict] = {}

    # ------------------------------------------------------------------------------------------ config + start
    def config(self) -> dict:
        s = self.s
        return {"microsoft": {"client_id": s.ms_client_id, "tenant": s.ms_tenant or "common"}
                if s.ms_client_id else None,
                "google": {"client_id": s.google_client_id, "client_secret": s.google_client_secret}
                if s.google_client_id and s.google_client_secret else None}

    def start(self, provider: str, redirect_uri: str) -> dict:
        check_redirect(redirect_uri)
        conf = self.config()[provider]
        if conf is None:
            raise LinkError(409, "not_configured", f"{NAMES[provider]} sign-in isn't set up on this server.")
        now = self.clock()
        self.flows = {k: v for k, v in self.flows.items() if v["expires"] > now}
        while len(self.flows) >= MAX_FLOWS:                  # the oldest goes, so a real sign-in is never refused
            del self.flows[next(iter(self.flows))]
        flow_id, state, verifier = ulid(), secrets.token_urlsafe(24), secrets.token_urlsafe(64)
        self.flows[flow_id] = {"provider": provider, "redirect": redirect_uri, "state": state, "verifier": verifier,
                               "expires": now + FLOW_TTL}
        query = {"client_id": conf["client_id"], "response_type": "code", "redirect_uri": redirect_uri,
                 "scope": SCOPES[provider], "state": state, "code_challenge": pkce_challenge(verifier),
                 "code_challenge_method": "S256"}
        if provider == "microsoft":
            base = f"{self.s.oauth_ms_base}/{conf['tenant']}/oauth2/v2.0/authorize"
        else:
            base, query = GOOGLE_AUTH, {**query, "access_type": "offline", "prompt": "consent"}
        return {"flow_id": flow_id, "auth_url": f"{base}?{urlencode(query)}", "expires_in": FLOW_TTL}

    # ------------------------------------------------------------------------------------------ finish
    async def finish(self, flow_id: str, url: str) -> tuple[dict, bool]:
        """(account, created). The flow is spent on the first call, right or wrong."""
        flow = self.flows.pop(flow_id, None)
        if flow is None or flow["expires"] <= self.clock():
            raise LinkError(410, "flow_expired", "That sign-in took too long or was already used. Start again.")
        try:
            got, want = urlsplit(url), urlsplit(flow["redirect"])
            same = (got.scheme, got.hostname, got.port, got.path) == (want.scheme, want.hostname, want.port, want.path)
            query = parse_qs(got.query)
        except ValueError:
            same, query = False, {}
        state = (query.get("state") or [""])[0]
        if not same or not hmac.compare_digest(state.encode(), flow["state"].encode()):
            raise LinkError(400, "state_mismatch", "The sign-in answer didn't match. Start again.")
        if "error" in query:
            raise LinkError(400, "denied", "Sign-in was cancelled.")
        code = (query.get("code") or [""])[0]
        name = NAMES[flow["provider"]]
        if not code:
            raise LinkError(502, "provider_error", f"{name} didn't return a sign-in code.")
        try:
            tok = await self._token(flow["provider"], {"grant_type": "authorization_code", "code": code,
                                                       "redirect_uri": flow["redirect"],
                                                       "code_verifier": flow["verifier"]})
            if not tok.get("refresh_token"):
                raise ProviderError(f"{name} didn't allow offline access.")
            hint = await self._hint(flow["provider"], tok["access_token"])
        except ProviderError as e:
            raise LinkError(502, "provider_error", str(e), retryable=not e.reauth) from None
        return await self._upsert(flow["provider"], hint, tok)

    async def _upsert(self, kind: str, hint: str, tok: dict) -> tuple[dict, bool]:
        db = self.cal.db
        r = db.one("SELECT id FROM calendar_accounts WHERE kind=? AND held='server' AND lower(account_hint)=?",
                   (kind, hint.lower()))
        if r is None:
            return self._write(kind, hint, tok)
        async with self.cal._locks.setdefault(r["id"], asyncio.Lock()):    # a running sync can't overwrite these tokens
            return self._write(kind, hint, tok)

    def _write(self, kind: str, hint: str, tok: dict) -> tuple[dict, bool]:
        db = self.cal.db
        vals = (tok["refresh_token"], tok["access_token"], self._expiry(tok), tok.get("scope") or "")
        r = db.one("SELECT id FROM calendar_accounts WHERE kind=? AND held='server' AND lower(account_hint)=?",
                   (kind, hint.lower()))
        created = r is None
        if created:
            account_id = ulid()
            db.execute("INSERT INTO calendar_accounts (id, kind, label, account_hint, status, created_at, network,"
                       " held, secret, access_token, expires_at, scopes) VALUES (?,?,?,?, 'ok', ?, 'internet',"
                       " 'server', ?,?,?,?)", (account_id, kind, hint[:80], hint, now_iso(), *vals))
        else:
            account_id = r["id"]
            db.execute("UPDATE calendar_accounts SET secret=?, access_token=?, expires_at=?, scopes=?, status='ok',"
                       " last_error=NULL, fails=0, retry_at=NULL WHERE id=?", (*vals, account_id))
        self.cal.start_sync(account_id)
        return self.cal.account(account_id), created

    # ------------------------------------------------------------------------------------------ provider calls
    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self.cal.transport, timeout=TIMEOUT_SEC, follow_redirects=False,
                                 trust_env=False)

    @staticmethod
    def _expiry(tok: dict) -> str:
        return iso(datetime.now(timezone.utc) + timedelta(seconds=int(tok.get("expires_in") or 3600)))

    async def _token(self, kind: str, form: dict) -> dict:
        s, name = self.s, NAMES[kind]
        if kind == "microsoft":
            url = f"{s.oauth_ms_base}/{s.ms_tenant or 'common'}/oauth2/v2.0/token"
            form = {**form, "client_id": s.ms_client_id, "scope": SCOPES[kind]}
        else:
            url = f"{s.oauth_google_base}/token"
            form = {**form, "client_id": s.google_client_id, "client_secret": s.google_client_secret}
        try:
            async with self._client() as c:
                res = await c.post(url, data=form)
        except httpx.HTTPError as e:
            raise ProviderError(f"Couldn't reach {name} ({type(e).__name__}).") from None
        try:
            body = res.json() if res.content else {}
        except ValueError:
            body = {}
        if res.status_code != 200 or not isinstance(body, dict) or not body.get("access_token"):
            dead = isinstance(body, dict) and body.get("error") == "invalid_grant"
            raise ProviderError(f"{name} answered {res.status_code}" + (" (sign in again)." if dead else "."),
                                reauth=dead)
        return body

    async def _get(self, url: str, token: str, params=None, headers=None) -> dict:
        try:
            async with self._client() as c, c.stream("GET", url, params=params, headers={
                    "Authorization": f"Bearer {token}", **(headers or {})}) as res:
                if res.status_code != 200:
                    raise ProviderError(f"The calendar answered {res.status_code}.")
                raw = bytearray()
                async for chunk in res.aiter_bytes():
                    raw += chunk
                    if len(raw) > MAX_BYTES:
                        raise ProviderError("The calendar answer is larger than 5 MB.")
        except httpx.HTTPError as e:
            raise ProviderError(f"Couldn't reach the calendar ({type(e).__name__}).") from None
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise ProviderError("The calendar answered 200.")
        return body

    async def _hint(self, kind: str, token: str) -> str:
        """The account email. shortcut: Google has no userinfo fallback when `summary` is not an address, upgrade
        (add the `email` scope) if a real account answers otherwise (S8 check)."""
        if kind == "microsoft":
            me = await self._get(f"{self.s.graph_base}/me", token, {"$select": "mail,userPrincipalName"})
            hint = me.get("mail") or me.get("userPrincipalName")
        else:
            body = await self._get(f"{self.s.google_api_base}/calendar/v3/calendars/primary/events", token,
                                   {"maxResults": 1, "singleEvents": "true", "timeMin": iso(datetime.now(timezone.utc))})
            hint = body.get("summary")
        if not isinstance(hint, str) or not hint.strip():
            raise ProviderError(f"{NAMES[kind]} didn't say which account this is.")
        return hint.strip()[:254]

    async def _access(self, r) -> str:
        if r["access_token"] and r["expires_at"] and to_utc(r["expires_at"]) - timedelta(seconds=60) > \
                datetime.now(timezone.utc):
            return r["access_token"]
        tok = await self._token(r["kind"], {"grant_type": "refresh_token", "refresh_token": r["secret"]})
        self.cal.db.execute("UPDATE calendar_accounts SET access_token=?, expires_at=?, secret=?, scopes=? WHERE id=?",
                            (tok["access_token"], self._expiry(tok), tok.get("refresh_token") or r["secret"],
                             tok.get("scope") or r["scopes"] or "", r["id"]))
        return tok["access_token"]

    async def events(self, r, now: datetime) -> list[dict]:
        """The account's mapped events in the window (the server's own sync)."""
        token = await self._access(r)
        lo, hi = iso(now - WINDOW_BACK), iso(now + WINDOW_FWD)
        out: list[dict] = []
        if r["kind"] == "microsoft":
            base = self.s.graph_base
            url, params = f"{base}/me/calendarView", {"startDateTime": lo, "endDateTime": hi, "$top": 100}
            for _ in range(MAX_PAGES):
                page = await self._get(url, token, params, {"Prefer": 'outlook.timezone="UTC"'})
                out += _mapped(map_graph, page.get("value"))
                url, params = page.get("@odata.nextLink"), None
                if not url or not url.startswith(base + "/") or len(out) >= MAX_EVENTS:
                    break
        else:
            url = f"{self.s.google_api_base}/calendar/v3/calendars/primary/events"
            params = {"timeMin": lo, "timeMax": hi, "singleEvents": "true", "maxResults": 250}
            for _ in range(MAX_PAGES):
                page = await self._get(url, token, params)
                out += _mapped(map_google, page.get("items"))
                if not page.get("nextPageToken") or len(out) >= MAX_EVENTS:
                    break
                params = {**params, "pageToken": page["nextPageToken"]}
        return out[:MAX_EVENTS]


# ---------------------------------------------------------------------------------------------- mappers
def _mapped(fn, items) -> list[dict]:
    out = []
    for item in items or []:
        try:
            out.append(fn(item))
        except Exception:                                              # noqa: BLE001 - one bad event is skipped
            log.warning("calendar event skipped")
    return out


def _person(name, email) -> dict:
    email = (email or "").strip().lower()
    name = (name or "").strip() or email.split("@")[0]
    return {"name": name.split("@")[0] if "@" in name else name, "email": email or None}    # names only, never emails


def _event(uid, start, end, title, all_day, status, organizer, attendees, url, platform, meeting_id) -> dict:
    return {"uid": str(uid), "starts_at": iso(start), "ends_at": iso(max(end, start)), "title": title or "",
            "all_day": all_day, "status": status, "organizer": organizer, "attendees": attendees,
            "conference_url": url, "platform": platform, "online_meeting_id": meeting_id}


def map_graph(e: dict) -> dict:
    """Graph `calendarView` item (asked with `Prefer: outlook.timezone="UTC"`) -> DeviceEvent.
    shortcut: a non-UTC `timeZone` is read as UTC, upgrade when a response ignores the Prefer header."""
    def when(v):
        return _when(datetime.fromisoformat(v["dateTime"][:26]))      # Graph prints 7 fractional digits
    addr = lambda p: ((p or {}).get("emailAddress") or {})             # noqa: E731
    org = addr(e.get("organizer"))
    organizer = _person(org.get("name"), org.get("address")) if org.get("address") or org.get("name") else None
    attendees = [{**_person(addr(a).get("name"), addr(a).get("address")),
                  "response": {"accepted": "accepted", "organizer": "accepted", "tentativelyAccepted": "tentative",
                               "declined": "declined"}.get((a.get("status") or {}).get("response"), "none"),
                  "is_organizer": bool(organizer and (addr(a).get("address") or "").lower() == organizer["email"])}
                 for a in e.get("attendees") or []]
    mine = (e.get("responseStatus") or {}).get("response")
    status = ("cancelled" if e.get("isCancelled") else "declined" if mine == "declined" else
              "tentative" if mine == "tentativelyAccepted" or e.get("showAs") == "tentative" else "confirmed")
    join = (e.get("onlineMeeting") or {}).get("joinUrl")
    url, platform = _platform(join, (e.get("location") or {}).get("displayName"), e.get("bodyPreview"))
    return _event(e.get("iCalUId") or e["id"], when(e["start"]), when(e["end"]), e.get("subject"),
                  bool(e.get("isAllDay")), status, organizer, attendees, url or join, platform, None)


def map_google(e: dict) -> dict:
    """Google `events.list` item (singleEvents=true) -> DeviceEvent."""
    def when(v):
        return _when(date.fromisoformat(v["date"])) if v.get("date") else to_utc(v["dateTime"])
    o = e.get("organizer") or {}
    organizer = _person(o.get("displayName"), o.get("email")) if o.get("email") else None
    attendees = [{**_person(a.get("displayName"), a.get("email")),
                  "response": {"accepted": "accepted", "tentative": "tentative", "declined": "declined"}
                  .get(a.get("responseStatus"), "none"),
                  "is_organizer": bool(a.get("organizer")) or bool(organizer and organizer["email"] ==
                                                                   (a.get("email") or "").lower()),
                  **({"is_self": True} if a.get("self") else {})} for a in e.get("attendees") or []]
    me = next((a for a in e.get("attendees") or [] if a.get("self")), {})
    status = ("cancelled" if e.get("status") == "cancelled" else "declined" if me.get("responseStatus") == "declined"
              else "tentative" if e.get("status") == "tentative" else "confirmed")
    conf = e.get("conferenceData") or {}
    video = next((p.get("uri") for p in conf.get("entryPoints") or [] if p.get("entryPointType") == "video"), None)
    url, platform = _platform(e.get("hangoutLink"), video, e.get("location"), e.get("description"))
    return _event(e.get("iCalUID") or e["id"], when(e["start"]), when(e["end"]), e.get("summary"),
                  "date" in e["start"], status, organizer, attendees, url, platform, conf.get("conferenceId"))
