"""P5 S3: ICS calendars — the URL guard (public vs home network), parsing and expansion, the window and the prune,
the secret never in a response or a log, /api/calendar/now, and the recording-to-event matching (§4.3).
No network: the fake host is an httpx transport and the DNS lookup is replaced."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from whisper_app import calendars, imports
from whisper_app.calendars import Calendars, iso, match_recording
from whisper_app.db import Database
from fake_ics_server import NOT_ICS, FakeIcs, calendar, oversized, standard, vevent

TOKEN = "SECRETTOKEN123"
URL = f"https://cal.example.com/private/{TOKEN}/basic.ics"
PUBLIC = ["93.184.216.34"]
NOW = datetime.now(timezone.utc).replace(microsecond=0)
H = timedelta(hours=1)


@pytest.fixture
def ics(monkeypatch):
    fake = FakeIcs()
    fake.serve(f"/private/{TOKEN}/basic.ics", standard(NOW), etag='"v1"')
    dns = {"default": PUBLIC}
    monkeypatch.setattr(imports, "resolved_addresses", lambda host, port: dns.get(host, dns["default"]))
    fake.dns = dns
    return fake


@pytest.fixture
async def cal(h, ics):
    h.svc.calendars.transport = ics.transport
    return h


async def add(h, **body):
    return await h.client.post("/api/calendars", json={"kind": "ics", "url": URL, **body})


# ---------------------------------------------------------------------------------------------- guard
@pytest.mark.parametrize("ip,home,ok", [
    ("93.184.216.34", False, True), ("93.184.216.34", True, True),
    ("10.0.0.5", False, False), ("10.0.0.5", True, True), ("192.168.1.9", True, True),
    ("172.16.4.4", True, True), ("100.64.1.1", True, True), ("fd00::5", True, True),
    ("fd00::5", False, False), ("100.64.1.1", False, False),
    ("127.0.0.1", True, False), ("::1", True, False), ("169.254.169.254", True, False),
    ("fe80::1", True, False), ("224.0.0.1", True, False), ("0.0.0.0", True, False), ("::ffff:127.0.0.1", True, False),
])
def test_address_guard(ip, home, ok):
    assert imports.address_allowed(ip, allow_private=home) is ok


async def test_private_host_needs_the_home_network(cal, ics):
    ics.dns["default"] = ["192.168.1.20"]
    r = await add(cal)
    assert r.status_code == 422 and r.json()["code"] == "private_address"
    r = await add(cal, network="home")
    assert r.status_code == 201 and r.json()["network"] == "home"


async def test_loopback_and_metadata_are_refused_even_at_home(cal, ics):
    for ip in ("127.0.0.1", "169.254.169.254"):
        ics.dns["default"] = [ip]
        r = await add(cal, network="home")
        assert r.status_code == 422 and r.json()["code"] == "private_address"


async def test_redirect_to_a_private_host(cal, ics):
    ics.serve(f"/private/{TOKEN}/basic.ics", location="http://nas.example.com/home.ics")
    ics.serve("/home.ics", standard(NOW))
    ics.dns["nas.example.com"] = ["192.168.1.5"]
    assert (await add(cal)).json()["code"] == "private_address"          # internet: refused at the hop
    r = await add(cal, network="home")                                   # home: followed
    assert r.status_code == 201
    cal.svc.calendars.delete(r.json()["id"])                             # the same link twice is a 422 duplicate
    ics.dns["nas.example.com"] = ["127.0.0.1"]
    assert (await add(cal, network="home")).json()["code"] == "private_address"


async def test_addresses_are_rechecked_on_every_poll(cal, ics):
    account = (await add(cal)).json()
    ics.dns["default"] = ["10.0.0.9"]                                    # DNS now points inside
    await cal.svc.calendars.sync(account["id"])
    got = (await cal.client.get("/api/calendars")).json()["accounts"][0]
    assert got["status"] == "error" and "private" in got["last_error"] and TOKEN not in got["last_error"]


# ---------------------------------------------------------------------------------------------- add / errors
async def test_not_a_calendar_unreachable_and_oversized(cal, ics):
    ics.serve(f"/private/{TOKEN}/basic.ics", NOT_ICS)
    r = await add(cal)
    assert r.status_code == 422 and r.json()["code"] == "not_ics"
    ics.serve(f"/private/{TOKEN}/basic.ics", oversized())
    assert (await add(cal)).json()["code"] == "not_ics"
    r = await cal.client.post("/api/calendars", json={"kind": "ics", "url": "https://cal.example.com/gone.ics"})
    assert r.status_code == 422 and r.json()["code"] == "unreachable"
    assert (await cal.client.get("/api/calendars")).json() == {"accounts": []}
    ics.dns["default"] = PUBLIC

    def boom(request):
        raise httpx.ConnectError(f"cannot connect to {request.url}")

    cal.svc.calendars.transport = httpx.MockTransport(boom)
    r = await add(cal)
    assert r.json()["code"] == "unreachable" and TOKEN not in r.text


async def test_webcal_is_fetched_as_https(cal, ics):
    r = await add(cal, url=URL.replace("https://", "webcal://"))
    assert r.status_code == 201 and ics.requests[0].url.scheme == "https"


async def test_cross_site_writes_are_refused(cal):
    r = await cal.client.post("/api/calendars", json={"kind": "ics", "url": URL}, headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    assert (await cal.client.delete("/api/calendars/x", headers={"origin": "https://evil.example"})).status_code == 403


async def test_secret_is_never_returned_or_logged(cal, ics, caplog):
    caplog.set_level("DEBUG")
    r = await add(cal, label="Work")
    account = r.json()
    assert account["account_hint"] == "https://cal.example.com/…/basic.ics" and "secret" not in account
    ics.serve(f"/private/{TOKEN}/basic.ics", status=500)
    ics.routes[f"/private/{TOKEN}/basic.ics"]["etag"] = None
    await cal.svc.calendars.sync(account["id"])
    bodies = [r.text, (await cal.client.get("/api/calendars")).text, (await cal.client.get("/api/calendar/events")).text,
              (await cal.client.get("/api/calendar/now")).text, caplog.text]
    assert all(TOKEN not in b for b in bodies)
    assert (await cal.client.get("/api/calendars")).json()["accounts"][0]["status"] == "error"


# ---------------------------------------------------------------------------------------------- parse / window
async def test_expansion_window_and_filters(cal):
    await add(cal)
    items = (await cal.client.get("/api/calendar/events")).json()["items"]
    titles = sorted(i["title"] for i in items)
    # standup k=4 only (k=5 EXDATE, k=6 moved); cancelled and out-of-window absent; all-day is listed
    assert titles == ["Moved standup", "Offsite", "Planning call", "Standup", "Zone check"]
    by = {i["title"]: i for i in items}
    assert by["Zone check"]["starts_at"] == iso(NOW + H)                 # TZID converted to UTC with Z
    assert by["Offsite"]["all_day"] is True
    meet = by["Planning call"]
    assert meet["platform"] == "meet" and meet["has_conference"] is True
    assert meet["attendees"] == [{"name": "Alex Example", "email": "alex@example.com"},
                                 {"name": "Sam Sample", "email": "sam@example.com"}]
    row = cal.svc.db.one("SELECT status FROM calendar_events WHERE uid='cancelled-1'")
    assert row["status"] == "cancelled"                                  # kept, never listed
    full = calendars.get_event(cal.svc.db, meet["account_id"], "meet-1", meet["starts_at"])
    assert full["organizer"]["email"] == "alex@example.com" and full["conference_url"].startswith("https://meet.google")
    assert [(a["response"], a["is_organizer"]) for a in full["attendees"]] == [("accepted", True), ("tentative", False)]
    assert (await cal.client.get("/api/calendar/events", params={"from": "nope"})).status_code == 422


async def test_304_keeps_the_cache_and_a_changed_feed_replaces_it(cal, ics):
    account = (await add(cal)).json()
    db = cal.svc.db
    db.execute("INSERT INTO calendar_events (account_id, uid, starts_at, ends_at) VALUES (?, 'old', ?, ?)",
               (account["id"], iso(NOW - timedelta(days=3)), iso(NOW - timedelta(days=3) + H)))
    before = db.one("SELECT COUNT(*) n FROM calendar_events")["n"]
    await cal.svc.calendars.sync(account["id"])
    assert ics.requests[-1].headers["if-none-match"] == '"v1"'
    assert db.one("SELECT COUNT(*) n FROM calendar_events")["n"] == before - 1     # 304: kept, the stale row pruned
    assert db.one("SELECT status FROM calendar_accounts")["status"] == "ok"
    ics.serve(f"/private/{TOKEN}/basic.ics", calendar(NOW, vevent("only", NOW, NOW + H, "Only one")), etag='"v2"')
    await cal.svc.calendars.sync(account["id"])
    assert [r["uid"] for r in db.all("SELECT uid FROM calendar_events")] == ["only"]


async def test_failed_sync_keeps_events_and_names_the_error(cal, ics):
    account = (await add(cal)).json()
    ics.routes[f"/private/{TOKEN}/basic.ics"].update(status=503, etag=None)
    await cal.svc.calendars.sync(account["id"])
    got = (await cal.client.get("/api/calendars")).json()["accounts"][0]
    assert got["status"] == "error" and "503" in got["last_error"]
    assert cal.svc.db.one("SELECT COUNT(*) n FROM calendar_events")["n"] > 0


async def test_sync_now_and_delete(cal):
    account = (await add(cal)).json()
    r = await cal.client.post(f"/api/calendars/{account['id']}/sync")
    assert r.status_code == 202
    await asyncio.gather(*cal.svc.calendars._tasks.values())
    assert (await cal.client.post("/api/calendars/nope/sync")).status_code == 404
    assert (await cal.client.delete(f"/api/calendars/{account['id']}")).status_code == 204
    assert cal.svc.db.one("SELECT COUNT(*) n FROM calendar_events")["n"] == 0
    assert (await cal.client.delete(f"/api/calendars/{account['id']}")).status_code == 404


# ---------------------------------------------------------------------------------------------- now
async def test_now_margin(cal):
    await add(cal)
    titles = lambda r: sorted(i["title"] for i in r.json()["items"])
    assert titles(await cal.client.get("/api/calendar/now")) == []        # nothing in 5 min; all-day is not a call
    assert titles(await cal.client.get("/api/calendar/now", params={"margin_min": 15})) == ["Planning call"]
    assert (await cal.client.get("/api/calendar/now", params={"margin_min": 999})).status_code == 422


# ---------------------------------------------------------------------------------------------- matching
@pytest.fixture
def db(tmp_path):
    d = Database(str(tmp_path / "m.db"))
    Calendars(d)
    d.execute("INSERT INTO calendar_accounts (id, kind, label, account_hint, created_at) VALUES ('a1','ics','x','h','t')")
    d.execute("INSERT INTO calendar_accounts (id, kind, label, account_hint, created_at) VALUES ('a2','ics','y','h','t')")
    return d


def put(db, uid, start, minutes=60, platform=None, people=2, status="confirmed", all_day=0, account="a1"):
    attendees = [{"name": f"P{i}", "email": f"p{i}@example.com", "response": "none", "is_organizer": i == 0}
                 for i in range(people)]
    db.execute("INSERT INTO calendar_events (account_id, uid, starts_at, ends_at, title, attendees, platform, status,"
               " all_day) VALUES (?,?,?,?,?,?,?,?,?)", (account, uid, iso(start), iso(start + timedelta(minutes=minutes)),
                                                        uid, json.dumps(attendees), platform, status, all_day))


T = NOW.replace(second=0)


def test_match_single_overlap_is_auto(db):
    put(db, "a", T)
    m = match_recording(db, iso(T + timedelta(minutes=2)), 1800, None)
    assert m["match"] == "auto" and m["event"]["uid"] == "a" and m["event"]["attendees"][0]["email"] == "p0@example.com"


def test_match_needs_half_the_recording_inside(db):
    put(db, "a", T, minutes=10)
    assert match_recording(db, iso(T), 3600, None) == {"match": None, "event": None, "candidates": []}


def test_match_platform_breaks_a_tie(db):
    put(db, "teams", T, platform="teams")
    put(db, "zoom", T, platform="zoom")
    m = match_recording(db, iso(T), 1800, "com.microsoft.teams2")
    assert m["match"] == "auto" and m["event"]["uid"] == "teams"
    assert match_recording(db, iso(T), 1800, "com.google.Chrome")["event"]["uid"] == "teams"   # a browser: meet/teams
    assert match_recording(db, iso(T), 1800, "us.zoom.xos")["event"]["uid"] == "zoom"


def test_match_tie_is_suggested_with_candidates(db):
    put(db, "a", T)
    put(db, "b", T, account="a2")
    m = match_recording(db, iso(T), 1800, None)
    assert m["match"] == "suggested" and m["event"] is None
    assert sorted(c["uid"] for c in m["candidates"]) == ["a", "b"] and "organizer" not in m["candidates"][0]


def test_match_start_window_and_attendees(db):
    put(db, "late", T - timedelta(minutes=40), minutes=120, people=1)       # started 40 min before: no start bonus
    put(db, "ontime", T - timedelta(minutes=5), minutes=120)
    assert match_recording(db, iso(T), 1800, None)["event"]["uid"] == "ontime"


def test_match_excludes_all_day_cancelled_declined(db):
    put(db, "allday", T - H, minutes=1440, all_day=1)
    put(db, "cancelled", T, status="cancelled")
    put(db, "declined", T, status="declined")
    assert match_recording(db, iso(T), 1800, None)["match"] is None


def test_match_point_in_time_without_duration(db):
    put(db, "a", T)
    assert match_recording(db, iso(T + timedelta(minutes=5)), None, None)["match"] == "auto"
    assert match_recording(db, iso(T + 2 * H), None, None)["match"] is None


def test_match_ical_uid_links_the_nearest_start(db):
    put(db, "series", T - timedelta(days=1))
    put(db, "series", T + timedelta(minutes=1))
    put(db, "other", T)
    m = match_recording(db, iso(T), 600, None, ical_uid="series")
    assert m["match"] == "client" and m["event"]["starts_at"] == iso(T + timedelta(minutes=1))
    assert match_recording(db, iso(T), 600, None, ical_uid="missing")["match"] in ("auto", "suggested")
