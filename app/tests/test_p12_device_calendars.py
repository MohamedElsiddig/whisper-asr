"""P12 S3: device-held calendars: POST /api/calendars {held: device}, PUT /api/calendars/{id}/events (device only,
window replace, caps), the computed `waiting` status, `held_on_device`, the loop skipping device rows, and
`app.api` in /api/health. No network."""
import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from fake_ics_server import FakeIcs, calendar, standard
from whisper_app import API_LEVEL, calendars
from whisper_app.calendars import iso

NOW = datetime.now(timezone.utc).replace(microsecond=0)
H = timedelta(hours=1)
BODY = {"kind": "microsoft", "held": "device", "label": "Work", "account_hint": "owner@example.com", "device": "Studio Mac"}


def ev(uid="e1", start=NOW + H, **kw):
    return {"uid": uid, "starts_at": iso(start), "ends_at": iso(start + H), "title": "Call", "all_day": False,
            "status": "confirmed", "organizer": None, "attendees": [], "conference_url": None, "platform": None,
            "online_meeting_id": None, **kw}


async def device(h, **kw):
    r = await h.client.post("/api/calendars", json={**BODY, **kw})
    assert r.status_code in (200, 201), r.text
    return r.json()


async def put(h, account_id, events):
    return await h.client.put(f"/api/calendars/{account_id}/events", json={"events": events})


async def test_health_reports_api_level(h):
    assert (await h.client.get("/api/health")).json()["app"]["api"] == API_LEVEL == 1


async def test_create_device_row_and_reinstall(h):
    a = await device(h)
    assert a["held"] == "device" and a["device"] == "Studio Mac" and a["status"] == "syncing" and a["scopes"] == []
    assert a["network"] == "internet" and a["kind"] == "microsoft"
    row = h.svc.db.one("SELECT secret, access_token FROM calendar_accounts")
    assert row["secret"] is None and row["access_token"] is None
    again = await h.client.post("/api/calendars", json={**BODY, "device": "New Mac", "account_hint": "Owner@Example.com"})
    assert again.status_code == 200 and again.json()["id"] == a["id"] and again.json()["device"] == "New Mac"
    other = await h.client.post("/api/calendars", json={**BODY, "kind": "google"})
    assert other.status_code == 201 and other.json()["id"] != a["id"]


@pytest.mark.parametrize("patch", [{"held": "server"}, {"device": None}, {"account_hint": " "}, {"device": "x" * 65}])
async def test_create_invalid(h, patch):
    r = await h.client.post("/api/calendars", json={**BODY, **patch})
    assert r.status_code == 422
    if patch.get("held") == "server":
        assert r.json()["code"] == "invalid"


async def test_waiting_is_computed(h):
    a = await device(h)
    old = iso(NOW - timedelta(minutes=46))
    h.svc.db.execute("UPDATE calendar_accounts SET created_at=? WHERE id=?", (old, a["id"]))
    assert h.svc.calendars.account(a["id"])["status"] == "waiting"      # never pushed, older than 45 min
    assert (await put(h, a["id"], [ev()])).status_code == 204
    assert h.svc.calendars.account(a["id"])["status"] == "ok"
    h.svc.db.execute("UPDATE calendar_accounts SET last_sync=? WHERE id=?", (old, a["id"]))
    acc = (await h.client.get("/api/calendars")).json()["accounts"][0]
    assert acc["status"] == "waiting" and acc["device"] == "Studio Mac"


async def test_put_replaces_in_one_go_and_filters_the_window(h):
    a = await device(h)
    assert (await put(h, a["id"], [ev("in"), ev("old", NOW - timedelta(days=3)), ev("far", NOW + timedelta(days=5))])).status_code == 204
    found = lambda: [e["uid"] for e in calendars.events_between(h.svc.db, NOW - timedelta(days=9), NOW + timedelta(days=9))]  # noqa: E731
    assert found() == ["in"]
    await put(h, a["id"], [ev("next")])
    assert found() == ["next"]
    acc = h.svc.calendars.account(a["id"])
    assert acc["status"] == "ok" and acc["last_sync"] and acc["last_error"] is None


async def test_put_bumps_the_calendars_topic(h):
    a = await device(h)
    await asyncio.sleep(0.5)                                     # the create's own bump is coalesced
    before = h.svc.changes.hello()["versions"]["calendars"]
    assert (await put(h, a["id"], [ev()])).status_code == 204
    await asyncio.sleep(0.5)
    assert h.svc.changes.hello()["versions"]["calendars"] > before


async def test_put_trims_strips_and_caps(h):
    a = await device(h)
    att = {"name": "N\x00ame\n" + "n" * 200, "email": "e" * 300, "response": "none", "is_organizer": False}
    await put(h, a["id"], [ev(title="Hi\x07 there\n" + "t" * 300, attendees=[att], organizer={"name": "Org", "email": None})])
    e = calendars.events_between(h.svc.db, NOW, NOW + timedelta(days=1))[0]
    assert "\x07" not in e["title"] and "\n" not in e["title"] and len(e["title"]) == 200
    assert e["attendees"][0]["name"].startswith("Name ") and len(e["attendees"][0]["name"]) == 120
    assert len(e["attendees"][0]["email"]) == 254 and e["organizer"] == {"name": "Org", "email": None}


async def test_put_errors(h):
    a = await device(h)
    r = await put(h, "nope", [])
    assert r.status_code == 404 and r.json()["code"] == "account_not_found"
    over = await put(h, a["id"], [ev(attendees=[{"name": "a", "response": "none", "is_organizer": False}] * 301)])
    assert over.status_code == 422 and over.json()["code"] == "too_many"
    many = await put(h, a["id"], [ev(f"e{i}") for i in range(calendars.MAX_EVENTS + 1)])
    assert many.status_code == 422 and many.json()["code"] == "too_many"
    for bad in ([{"uid": "x"}], [ev(status="busy")], [ev(starts_at="yesterday")], "no", [ev(uid="")]):
        r = await put(h, a["id"], bad)
        assert r.status_code == 422 and r.json()["code"] == "invalid", bad
    raw = await h.client.put(f"/api/calendars/{a['id']}/events", content=b"{not json")
    assert raw.status_code == 422 and raw.json()["code"] == "invalid"
    big = await h.client.put(f"/api/calendars/{a['id']}/events", content=b" " * ((5 << 20) + 1))
    assert big.status_code == 413 and big.json()["code"] == "too_large"
    assert calendars.events_between(h.svc.db, NOW, NOW + timedelta(days=1)) == []      # nothing was stored


async def test_put_only_for_device_rows(h, monkeypatch):
    from whisper_app import imports
    monkeypatch.setattr(imports, "resolved_addresses", lambda host, port: ["93.184.216.34"])
    fake = FakeIcs()
    fake.serve("/a.ics", standard(NOW))
    h.svc.calendars.transport = fake.transport
    ics = (await h.client.post("/api/calendars", json={"kind": "ics", "url": "https://cal.example.com/a.ics"})).json()
    assert ics["held"] == "server" and ics["device"] is None
    r = await put(h, ics["id"], [ev()])
    assert r.status_code == 409 and r.json()["code"] == "not_device"


async def test_sync_on_a_device_row_is_held_on_device(h):
    a = await device(h)
    r = await h.client.post(f"/api/calendars/{a['id']}/sync")
    assert r.status_code == 409 and r.json()["code"] == "held_on_device"
    assert (await h.client.post("/api/calendars/missing/sync")).status_code == 404


async def test_the_loop_skips_device_rows(h):
    a = await device(h)
    await put(h, a["id"], [ev()])
    await h.svc.calendars.sync(a["id"])                          # would fail on `secret` None if it fetched
    acc = h.svc.calendars.account(a["id"])
    assert acc["status"] == "ok" and acc["last_error"] is None
    assert len(calendars.events_between(h.svc.db, NOW, NOW + timedelta(days=1))) == 1


async def test_delete_device_row_drops_its_cache(h):
    a = await device(h)
    await put(h, a["id"], [ev()])
    assert (await h.client.delete(f"/api/calendars/{a['id']}")).status_code == 204
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM calendar_events")["n"] == 0


async def test_put_streams_with_the_cap_and_survives_hostile_bodies(h):
    a = await device(h)
    url = f"/api/calendars/{a['id']}/events"

    async def chunks():                                           # no Content-Length: only the stream knows
        for _ in range(6):
            yield b" " * (1 << 20)
    big = await h.client.put(url, content=chunks())
    assert big.status_code == 413 and big.json()["code"] == "too_large"
    odd = await h.client.put(url, content=b'{"events": []}', headers={"content-length": "abc"})
    assert odd.status_code in (204, 400, 422)                      # never a 500
    deep = await h.client.put(url, content=b"[" * 100000)
    assert deep.status_code == 422 and deep.json()["code"] == "invalid"


async def test_put_to_an_account_deleted_meanwhile_is_404(h, monkeypatch):
    monkeypatch.setattr(h.svc.calendars, "held", lambda _id: "device")      # it passed the check, then was deleted
    r = await put(h, "gone", [ev()])
    assert r.status_code == 404 and r.json()["code"] == "account_not_found"


async def test_conference_url_must_be_http_and_labels_are_cleaned(h):
    a = await device(h, label="Wo\x00rk\n", account_hint="  me@example.com\x07", device="Mac\n1")
    assert a["label"] == "Work" and a["account_hint"] == "me@example.com" and a["device"] == "Mac 1"
    await put(h, a["id"], [ev("a", conference_url="javascript:alert(1)"),
                           ev("b", conference_url="https://meet.example.com/x")])
    got = {e["uid"]: e["conference_url"] for e in calendars.events_between(h.svc.db, NOW, NOW + timedelta(days=1))}
    assert got == {"a": None, "b": "https://meet.example.com/x"}
