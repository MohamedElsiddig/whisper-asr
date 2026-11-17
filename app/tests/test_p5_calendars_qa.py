"""P5 S3 QA: SSRF edge cases, streamed size cap, timeout, secret leakage in errors, auth gate, poll loop,
parse corners (RECURRENCE-ID cancel, DURATION, declined, TZID) and matching corners. Synthetic data, no network."""
import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from whisper_app import calendars, imports
from whisper_app.calendars import Calendars, iso, match_recording, parse_ics
from whisper_app.imports import LinkError, address_allowed
from fake_ics_server import FakeIcs, calendar, vevent, _utc
from test_p5_calendars import NOW, H, TOKEN, URL, add, db, put, T  # noqa: F401 (db is a fixture)


@pytest.fixture
def ics(monkeypatch):
    fake = FakeIcs()
    fake.serve(f"/private/{TOKEN}/basic.ics", calendar(NOW, vevent("e1", NOW, NOW + H, "Call")), etag='"v1"')
    monkeypatch.setattr(imports, "resolved_addresses", lambda host, port: ["93.184.216.34"])
    return fake


@pytest.fixture
async def cal(h, ics):
    h.svc.calendars.transport = ics.transport
    return h


# ------------------------------------------------------------------ SSRF
@pytest.mark.parametrize("ip,home,ok", [
    ("::ffff:169.254.169.254", True, False), ("::ffff:169.254.169.254", False, False),
    ("::ffff:10.0.0.1", False, False), ("::ffff:10.0.0.1", True, True), ("::ffff:93.184.216.34", False, True),
    ("fe80::1%eth0", True, False), ("::", True, False), ("255.255.255.255", True, False), ("240.0.0.1", True, False),
    ("ff02::1", True, False), ("169.254.1.1", True, False), ("127.1.2.3", True, False), ("not-an-ip", True, False),
    ("172.32.0.1", True, True),  # 172.32 is public, not private
])
def test_address_guard_corners(ip, home, ok):
    assert address_allowed(ip, home) is ok


@pytest.mark.parametrize("host", ["2130706433", "0x7f000001", "017700000001", "127.1", "0x7f.0.0.1"])
async def test_numeric_loopback_spellings_are_refused_at_home(host):
    """Real resolver (numeric hosts need no DNS): every spelling of 127.0.0.1 must end up refused."""
    with pytest.raises(LinkError) as e:
        await calendars.check_hop(f"http://{host}/x.ics", home=True)
    assert e.value.code in ("private_address", "unreachable")


async def test_userinfo_is_refused(cal):
    r = await add(cal, url="https://alex:pw@cal.example.com/x.ics")
    assert r.status_code == 422 and "pw" not in r.text
    r = await add(cal, url="webcal://alex:pw@cal.example.com/x.ics")
    assert r.status_code == 422 and "pw" not in r.text


async def test_other_schemes_refused(cal):
    for u in ("file:///etc/passwd", "ftp://cal.example.com/x.ics", "gopher://cal.example.com/"):
        assert (await add(cal, url=u)).status_code == 422


async def test_redirect_to_loopback_and_metadata_on_a_home_account(cal, ics, monkeypatch):
    monkeypatch.setattr(imports, "resolved_addresses",             # literals resolve to themselves, as in life
                        lambda host, port: [host] if host[0].isdigit() or ":" in host else ["93.184.216.34"])
    for target in ("http://127.0.0.1/x.ics", "http://169.254.169.254/latest", "http://[::ffff:127.0.0.1]/x.ics"):
        ics.serve(f"/private/{TOKEN}/basic.ics", location=target)
        r = await add(cal, network="home")
        assert r.status_code == 422, target
        assert len(ics.requests) == 1, target                     # the hop was refused before it was requested
        ics.requests.clear()


async def test_public_to_private_redirect_by_dns_on_internet_account(cal, ics, monkeypatch):
    ics.serve(f"/private/{TOKEN}/basic.ics", location="https://lan.example.com/x.ics")
    monkeypatch.setattr(imports, "resolved_addresses",
                        lambda host, port: ["192.168.1.5"] if host == "lan.example.com" else ["93.184.216.34"])
    r = await add(cal)
    assert r.status_code == 422, r.text
    assert all(q.url.host != "lan.example.com" for q in ics.requests)       # never requested


async def test_mixed_dns_answer_is_refused(cal, monkeypatch):
    monkeypatch.setattr(imports, "resolved_addresses", lambda host, port: ["93.184.216.34", "127.0.0.1"])
    assert (await add(cal, network="home")).status_code == 422


async def test_redirect_loop_gives_up(cal, ics):
    ics.serve(f"/private/{TOKEN}/basic.ics", location=f"https://cal.example.com/private/{TOKEN}/basic.ics")
    r = await add(cal)
    assert r.status_code == 422 and TOKEN not in r.text


# ------------------------------------------------------------------ size and time
async def test_size_cap_is_streamed_not_buffered():
    pulled = 0

    async def body():
        nonlocal pulled
        yield b"BEGIN:VCALENDAR\r\n"
        while True:                                    # endless: only a streamed cap can stop this
            pulled += 1 << 16
            yield b"X" * (1 << 16)
            assert pulled < 20 << 20, "cap did not stop the download"

    transport = httpx.MockTransport(lambda r: httpx.Response(200, content=body()))
    import socket  # noqa
    orig = imports.resolved_addresses
    imports.resolved_addresses = lambda h, p: ["93.184.216.34"]
    try:
        with pytest.raises(LinkError) as e:
            await calendars.fetch_ics("https://cal.example.com/x.ics", False, transport=transport)
    finally:
        imports.resolved_addresses = orig
    assert e.value.code == "not_ics" and pulled <= (5 << 20) + (2 << 16)


async def test_slow_host_times_out_without_leaking_the_url(monkeypatch):
    monkeypatch.setattr(imports, "resolved_addresses", lambda h, p: ["93.184.216.34"])
    monkeypatch.setattr(calendars, "TIMEOUT_SEC", 0.2)

    async def slow(request):
        await asyncio.sleep(5)
        return httpx.Response(200, content=b"BEGIN:VCALENDAR")

    with pytest.raises(LinkError) as e:
        await calendars.fetch_ics(f"https://cal.example.com/{TOKEN}/x.ics", False, transport=httpx.MockTransport(slow))
    assert e.value.code == "unreachable" and TOKEN not in str(e.value) and e.value.retryable


async def test_transport_error_message_has_no_url(monkeypatch):
    monkeypatch.setattr(imports, "resolved_addresses", lambda h, p: ["93.184.216.34"])

    def boom(request):
        raise httpx.ConnectError(f"cannot reach {request.url}", request=request)

    with pytest.raises(LinkError) as e:
        await calendars.fetch_ics(f"https://cal.example.com/{TOKEN}/x.ics", False, transport=httpx.MockTransport(boom))
    assert TOKEN not in str(e.value) and TOKEN not in repr(e.value.__cause__)


# ------------------------------------------------------------------ auth gate
async def test_calendar_routes_need_the_password_off_loopback(settings, make_harness):
    settings.auth_trust_loopback = False
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password("let-me-in-42")
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=h.app, client=("192.168.1.50", 40000)),
                                 base_url="http://192.168.1.50:9000") as c:
        for method, path in [("GET", "/api/calendars"), ("GET", "/api/calendar/now"), ("GET", "/api/calendar/events"),
                             ("POST", "/api/calendars"), ("DELETE", "/api/calendars/x"),
                             ("POST", "/api/calendars/x/sync")]:
            r = await c.request(method, path, json={"kind": "ics", "url": URL} if method == "POST" else None)
            assert r.status_code == 401, (method, path, r.status_code)


async def test_sync_route_refuses_cross_site_and_404s(cal):
    assert (await cal.client.post("/api/calendars/x/sync", headers={"origin": "https://evil.example"})).status_code == 403
    assert (await cal.client.post("/api/calendars/nope/sync")).status_code == 404
    assert (await cal.client.delete("/api/calendars/nope")).status_code == 404


async def test_validation_errors(cal):
    assert (await add(cal, network="lan")).status_code == 422
    assert (await cal.client.post("/api/calendars", json={"kind": "ics", "url": URL, "extra": 1})).status_code == 422
    assert (await cal.client.get("/api/calendar/events", params={"from": "garbage"})).status_code == 422
    assert (await cal.client.get("/api/calendar/now", params={"margin_min": -1})).status_code == 422


# ------------------------------------------------------------------ account lifecycle / poll
async def test_delete_removes_events_and_other_accounts_stay(cal, ics):
    a = (await add(cal)).json()
    ics.serve("/other.ics", calendar(NOW, vevent("o1", NOW, NOW + H, "Other")))
    b = (await add(cal, url="https://cal.example.com/other.ics")).json()
    assert (await cal.client.delete(f"/api/calendars/{a['id']}")).status_code == 204
    rows = cal.svc.db.all("SELECT DISTINCT account_id FROM calendar_events")
    assert [r["account_id"] for r in rows] == [b["id"]]


async def test_unexpected_error_in_sync_hides_the_url(cal, monkeypatch):
    a = (await add(cal)).json()

    async def boom(*args, **kw):
        raise RuntimeError(f"https://cal.example.com/private/{TOKEN}/basic.ics exploded")

    monkeypatch.setattr(calendars, "fetch_ics", boom)
    await cal.svc.calendars.sync(a["id"])
    acct = (await cal.client.get("/api/calendars")).json()["accounts"][0]
    assert acct["status"] == "error" and TOKEN not in str(acct)


async def test_poll_loop_survives_failing_accounts_and_does_not_storm(cal, ics, monkeypatch):
    await add(cal)
    ics.serve(f"/private/{TOKEN}/basic.ics", status=500)
    ics.routes[f"/private/{TOKEN}/basic.ics"]["etag"] = None
    calls = []
    real = cal.svc.calendars.sync

    async def counting(account_id):
        calls.append(account_id)
        await real(account_id)

    monkeypatch.setattr(cal.svc.calendars, "sync", counting)
    monkeypatch.setattr(calendars, "POLL_SEC", 0.05)
    task = asyncio.create_task(cal.svc.calendars.run_forever())
    await asyncio.sleep(0.4)
    assert not task.done()                          # a failing account does not end the loop
    task.cancel()
    assert 2 <= len(calls) <= 10                    # paced by POLL_SEC, not a hot retry loop


async def test_services_start_registers_the_poll_task(cal):
    assert any(t.get_name() == "calendars" for t in asyncio.all_tasks())


async def test_304_prunes_events_that_left_the_window(cal, ics):
    a = (await add(cal)).json()
    cal.svc.db.execute("INSERT INTO calendar_events (account_id, uid, starts_at, ends_at, title) VALUES (?,?,?,?,?)",
                       (a["id"], "old", iso(NOW - timedelta(days=3)), iso(NOW - timedelta(days=3) + H), "Old"))
    await cal.svc.calendars.sync(a["id"])           # same day + etag -> 304 -> prune
    assert cal.svc.db.one("SELECT 1 FROM calendar_events WHERE uid='old'") is None
    assert cal.svc.db.one("SELECT 1 FROM calendar_events WHERE uid='e1'") is not None


# ------------------------------------------------------------------ parse corners
def parse(*vevents, name="alex@example.com"):
    return parse_ics(calendar(NOW, *vevents, name=name), NOW)


def test_cancelled_instance_of_a_recurring_series():
    first = NOW - timedelta(days=1) + timedelta(minutes=30)
    ev = parse(vevent("s", first, first + H, "Series", "RRULE:FREQ=DAILY;COUNT=3"),
               vevent("s", first + timedelta(days=1), first + timedelta(days=1, hours=1), "Series",
                      f"RECURRENCE-ID:{_utc(first + timedelta(days=1))}", "STATUS:CANCELLED"))
    inst = [e for e in ev if e["uid"] == "s"]
    assert len(inst) == 3 and sum(e["status"] == "cancelled" for e in inst) == 1


def test_no_dtend_and_duration():
    a = NOW + H
    ev = parse(vevent("d", a, a, "Dur", "DURATION:PT45M").replace(f"DTEND:{_utc(a)}\r\n", ""))
    assert ev[0]["ends_at"] == iso(a + timedelta(minutes=45))
    ev = parse("\r\n".join(["BEGIN:VEVENT", "UID:n", f"DTSTART:{_utc(a)}", "SUMMARY:Point", "END:VEVENT"]))
    assert ev[0]["ends_at"] == ev[0]["starts_at"]


def test_declined_by_the_calendar_owner():
    a = NOW + H
    ev = parse(vevent("x", a, a + H, "No", "ATTENDEE;PARTSTAT=DECLINED:mailto:Alex@Example.com",
                      "ATTENDEE;PARTSTAT=ACCEPTED:mailto:sam@example.com"))
    assert ev[0]["status"] == "declined"
    assert parse(vevent("x", a, a + H, "No", "ATTENDEE;PARTSTAT=DECLINED:mailto:sam@example.com"))[0]["status"] == "confirmed"


def test_malformed_input_is_not_ics_and_never_raises_other():
    for bad in (b"", b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nDTSTART:garbage\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n",
                b"\xff\xfe\x00BEGIN:VCALENDAR", b"<html>x</html>"):
        try:
            parse_ics(bad, NOW)
        except LinkError as e:
            assert e.code == "not_ics"


def test_event_flood_is_refused():
    """MINUTELY and SECONDLY rules are refused before any expansion."""
    with pytest.raises(LinkError):
        parse(vevent("f", NOW - H, NOW, "Flood", "RRULE:FREQ=MINUTELY"))


# ------------------------------------------------------------------ matching corners
def test_unknown_ical_uid_falls_back_to_heuristics(db):
    put(db, "a", T)
    m = match_recording(db, iso(T), 1800, None, ical_uid="missing")
    assert m["match"] == "auto" and m["event"]["uid"] == "a"


def test_ical_uid_ignores_cancelled_and_picks_nearest_across_accounts(db):
    put(db, "u", T - timedelta(days=1), account="a1")
    put(db, "u", T + timedelta(minutes=5), account="a2")
    put(db, "u", T, status="cancelled")
    m = match_recording(db, iso(T), 600, None, ical_uid="u")
    assert m["match"] == "client" and m["event"]["account_id"] == "a2"


def test_zero_and_negative_duration_do_not_crash(db):
    put(db, "a", T)
    for d in (0, -5, None):
        assert match_recording(db, iso(T + timedelta(minutes=1)), d, "Zoom")["match"] == "auto"


def test_no_events_and_recording_outside(db):
    assert match_recording(db, iso(T), 600, None) == {"match": None, "event": None, "candidates": []}
    put(db, "a", T + timedelta(hours=5))
    assert match_recording(db, iso(T), 600, None)["match"] is None


def test_equal_scores_are_suggested_and_hide_details(db):
    put(db, "a", T)
    put(db, "b", T)
    m = match_recording(db, iso(T), 1800, None)
    assert m["match"] == "suggested" and m["event"] is None and {c["uid"] for c in m["candidates"]} == {"a", "b"}
    assert all("conference_url" not in c for c in m["candidates"])


def test_get_event_missing_and_naive_recorded_at(db):
    assert calendars.get_event(db, "a1", "nope", "x") is None
    put(db, "a", T)
    assert match_recording(db, T.replace(tzinfo=None).isoformat(), 600, None)["match"] == "auto"
