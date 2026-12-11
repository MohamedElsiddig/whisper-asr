"""P12 S3 QA gaps: end to end sign-in -> sync -> /events + /now, device push -> /now, migration of a P5 DB,
URL queries / codes in logs on a wrong finish, and the not-from-device status codes."""
import logging
from datetime import datetime, timedelta, timezone

from test_p12_calendar_oauth import REDIRECT, g_event, prov, sign_in  # noqa: F401 (prov is a fixture)
from test_p12_device_calendars import BODY, device, ev, put
from whisper_app.calendars import Calendars, iso
from whisper_app.db import Database

NOW = datetime.now(timezone.utc).replace(microsecond=0)


async def test_e2e_sign_in_sync_events_and_now(prov):
    start = datetime.now(timezone.utc) + timedelta(minutes=2)
    prov.fake.google_items = [{**g_event("e2e", start), "summary": "Standup",
                               "hangoutLink": "https://meet.google.com/abc-defg-hij"}]
    _, _, r = await sign_in(prov)
    assert r.status_code == 201
    await prov.svc.calendars._tasks[r.json()["id"]]
    items = (await prov.client.get("/api/calendar/events", params={
        "from": iso(start - timedelta(hours=1)), "to": iso(start + timedelta(hours=2))})).json()["items"]
    assert [i["title"] for i in items] == ["Standup"] and items[0]["platform"] == "meet"
    now = (await prov.client.get("/api/calendar/now")).json()["items"]
    assert [i["title"] for i in now] == ["Standup"]
    assert (await prov.client.get("/api/calendars")).json()["accounts"][0]["status"] == "ok"


async def test_device_push_matches_now(h):
    a = await device(h)
    r = await put(h, a["id"], [ev("d1", datetime.now(timezone.utc) + timedelta(minutes=1), title="Device call")])
    assert r.status_code == 204
    assert [i["title"] for i in (await h.client.get("/api/calendar/now")).json()["items"]] == ["Device call"]
    assert (await h.client.get("/api/calendars")).json()["accounts"][0]["status"] == "ok"


async def test_wrong_finish_logs_no_query(prov, caplog):
    caplog.set_level(logging.DEBUG)
    r = await prov.client.post("/api/calendars/oauth/start", json={"provider": "google", "redirect_uri": REDIRECT})
    bad = await prov.client.post("/api/calendars/oauth/finish", json={
        "flow_id": r.json()["flow_id"], "url": f"{REDIRECT}?code=SECRETCODE&state=SECRETSTATE"})
    assert bad.status_code == 400
    assert "SECRETCODE" not in bad.text + caplog.text and "SECRETSTATE" not in bad.text + caplog.text


async def test_error_body_shape_and_codes(prov):
    r = await prov.client.post("/api/calendars/oauth/finish", json={"flow_id": "nope", "url": REDIRECT})
    assert r.status_code == 410 and set(r.json()) == {"error", "detail", "message", "code", "retryable"}
    _, _, ok = await sign_in(prov)
    await prov.svc.calendars._tasks[ok.json()["id"]]
    assert (await put(prov, ok.json()["id"], [])).status_code == 409           # server row: not_device
    assert (await put(prov, "nope", [])).json()["code"] == "account_not_found"
    assert (await prov.client.post("/api/calendars", json={**BODY, "held": "server"})).json()["code"] == "invalid"


async def test_oauth_routes_refuse_a_foreign_origin(prov):
    for path, body in (("/oauth/start", {"provider": "google", "redirect_uri": REDIRECT}),
                       ("/oauth/finish", {"flow_id": "x", "url": REDIRECT})):
        r = await prov.client.post(f"/api/calendars{path}", json=body, headers={"Origin": "https://evil.example"})
        assert r.status_code == 403


def test_migration_of_a_p5_db(tmp_path):
    d = Database(str(tmp_path / "old.db"))
    d.execute("""CREATE TABLE calendar_accounts (
        id TEXT PRIMARY KEY, kind TEXT NOT NULL, label TEXT NOT NULL, secret TEXT, access_token TEXT, expires_at TEXT,
        calendar_id TEXT, account_hint TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'ok', last_sync TEXT,
        last_error TEXT, created_at TEXT NOT NULL, network TEXT NOT NULL DEFAULT 'internet', etag TEXT)""")
    d.execute("INSERT INTO calendar_accounts (id, kind, label, account_hint, created_at, status) "
              "VALUES ('o1','ics','Old','h','2026-01-01T00:00:00Z','syncing')")
    cal = Calendars(d)
    cal2 = Calendars(d)                                   # a second boot is a no-op
    a = cal2.accounts()[0]
    assert a["held"] == "server" and a["device"] is None and a["scopes"] == [] and a["status"] == "ok"
    assert {c["name"] for c in d.all("PRAGMA table_info(calendar_accounts)")} >= {"held", "device", "scopes", "fails", "retry_at"}
    assert cal.oauth is not None
