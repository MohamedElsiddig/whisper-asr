"""P5: calendar matching wired into the upload (§4.3) and the PUT link. Synthetic events seeded in the cache."""
import asyncio
import json
import os
from datetime import datetime, timedelta, timezone

import pytest

from whisper_app import calendars
from whisper_app.calendars import iso, parse_ics
from fake_ics_server import calendar, vevent

H = timedelta(hours=1)
T = datetime.now(timezone.utc).replace(microsecond=0, second=0)
REC = iso(T).replace("Z", "+00:00")


def seed(h, uid, start=T, people=2, account="a1"):
    h.svc.db.execute("INSERT OR IGNORE INTO calendar_accounts (id, kind, label, account_hint, created_at)"
                     " VALUES (?,'ics','x','h','t')", (account,))
    att = [{"name": f"P{i}", "email": f"p{i}@example.com", "response": "none", "is_organizer": i == 0}
           for i in range(people)]
    h.svc.db.execute("INSERT INTO calendar_events (account_id, uid, starts_at, ends_at, title, organizer, attendees)"
                     " VALUES (?,?,?,?,?,?,?)", (account, uid, iso(start), iso(start + timedelta(minutes=30)), uid,
                                                 json.dumps({"name": "P0", "email": "p0@example.com"}), json.dumps(att)))


async def upload(h, wav, meeting=None, recorded_at=REC):
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("c.wav", f, "audio/wav")},
                                data={"source": "meeting", "recorded_at": recorded_at,
                                      "meeting": json.dumps({"detected_app": "Teams", **(meeting or {})})})
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def meeting(h, job_id):
    return (await h.client.get(f"/api/jobs/{job_id}/meeting")).json()


async def test_one_overlapping_event_links_auto(h, wav):
    seed(h, "e1")
    m = await meeting(h, await upload(h, wav))
    assert m["match"] == "auto" and m["event"] == {"account_id": "a1", "uid": "e1"} and "candidates" not in m
    assert [(a["email"], a["is_organizer"]) for a in m["attendees"]] == [("p0@example.com", True), ("p1@example.com", False)]


async def test_two_equal_events_are_suggested(h, wav):
    seed(h, "e1")
    seed(h, "e2")
    m = await meeting(h, await upload(h, wav))
    assert m["match"] == "suggested" and m["event"] is None and m["attendees"] == []
    assert sorted(c["uid"] for c in m["candidates"]) == ["e1", "e2"]
    # picking one clears the candidates
    job_id = m["job_id"]
    r = await h.client.put(f"/api/jobs/{job_id}/meeting", json={"event": {
        "account_id": "a1", "uid": "e2", "starts_at": iso(T)}})
    assert r.status_code == 200 and r.json()["match"] == "manual" and "candidates" not in r.json()


async def test_client_ical_uid_matches_the_cache(h, wav):
    seed(h, "e1")
    seed(h, "e2")
    m = await meeting(h, await upload(h, wav, {"event": {"ical_uid": "e2", "starts_at": REC}}))
    assert m["match"] == "client" and m["event"] == {"account_id": "a1", "uid": "e2"} and len(m["attendees"]) == 2


async def test_client_event_without_a_cached_match_stays(h, wav):
    seed(h, "e1")
    ev = {"ical_uid": "other", "title": "Mine", "starts_at": REC, "attendees": [{"name": "Zed Test"}]}
    m = await meeting(h, await upload(h, wav, {"event": ev}))
    assert m["match"] == "client" and m["title"] == "Mine" and [a["name"] for a in m["attendees"]] == ["Zed Test"]


async def test_no_calendars_leaves_the_meeting_alone(h, wav):
    m = await meeting(h, await upload(h, wav))
    assert m["match"] is None and m["event"] is None and "candidates" not in m


async def test_matching_error_never_fails_the_upload(h, wav, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("calendar broke")
    monkeypatch.setattr("whisper_app.meetings.match_recording", boom)
    m = await meeting(h, await upload(h, wav))
    assert m["match"] is None


async def test_put_event_links_and_unknown_is_404(h, wav):
    seed(h, "e1")
    job_id = await upload(h, wav, recorded_at="2020-01-01T00:00:00+00:00")     # far from any event: unmatched
    assert (await meeting(h, job_id))["match"] is None
    body = {"event": {"account_id": "a1", "uid": "e1", "starts_at": iso(T)}}
    r = await h.client.put(f"/api/jobs/{job_id}/meeting", json=body)
    assert r.status_code == 200 and r.json()["match"] == "manual" and len(r.json()["attendees"]) == 2
    assert next(a for a in r.json()["attendees"] if a["is_organizer"])["email"] == "p0@example.com"
    body["event"]["uid"] = "nope"
    r = await h.client.put(f"/api/jobs/{job_id}/meeting", json=body)
    assert r.status_code == 404 and r.json()["code"] == "event_not_found"


@pytest.mark.parametrize("rule", ["FREQ=SECONDLY", "freq=minutely;INTERVAL=2", "FREQ=MINU\r\n TELY"])
def test_sub_hourly_recurrence_is_refused_before_expanding(rule):
    data = calendar(T, vevent("s", T, T + timedelta(seconds=1), "Spam", f"RRULE:{rule}"))
    with pytest.raises(calendars.LinkError) as e:
        parse_ics(data, T)
    assert e.value.code == "not_ics"


def test_expansion_is_capped_and_a_bad_event_is_skipped(monkeypatch):
    monkeypatch.setattr(calendars, "MAX_EVENTS", 5)
    no_start = "BEGIN:VEVENT\r\nUID:x\r\nSUMMARY:No start\r\nEND:VEVENT"
    data = calendar(T, vevent("h", T, T + timedelta(minutes=1), "Hourly", "RRULE:FREQ=HOURLY"), no_start)
    assert len(parse_ics(data, T)) == 5
    assert [e["uid"] for e in parse_ics(calendar(T, no_start, vevent("ok", T, T + H, "Fine")), T)] == ["ok"]


def test_ics_attendee_name_that_is_an_email_is_cut_to_the_local_part():
    ev = vevent("n", T, T + H, "Call", "ATTENDEE;CN=alex@example.com:mailto:alex@example.com")
    assert parse_ics(calendar(T, ev), T)[0]["attendees"][0] == {
        "name": "alex", "email": "alex@example.com", "response": "none", "is_organizer": False}


def test_same_meeting_in_two_calendars_counts_once(h):
    seed(h, "dup", account="a1")
    seed(h, "dup", account="a2")
    res = calendars.match_recording(h.svc.db, iso(T), 600, None)
    assert res["match"] == "auto" and res["event"]["uid"] == "dup"


async def test_meeting_upload_without_the_field_still_gets_a_row(h, wav):
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("c.wav", f, "audio/wav")},
                                data={"source": "meeting", "recorded_at": REC})
    assert r.status_code == 201
    assert (await h.client.get(f"/api/jobs/{r.json()['id']}/meeting")).status_code == 200


async def test_meeting_row_error_after_queueing_is_not_a_500(h, wav, monkeypatch):
    def boom(*a):
        raise RuntimeError("db")
    monkeypatch.setattr(h.svc.meetings, "create_for_upload", boom)
    assert (await upload_status(h, wav)) == 201


async def upload_status(h, wav):
    with open(wav, "rb") as f:
        return (await h.client.post("/api/jobs", files={"file": ("c.wav", f, "audio/wav")},
                                    data={"source": "meeting", "meeting": "{}"})).status_code


async def test_failed_merge_leaves_no_file_behind(h, wav, monkeypatch):
    async def boom(*a):
        raise OSError("disk")
    monkeypatch.setattr(h.svc, "merge_others", boom)
    before = set(os.listdir(h.svc.uploads))
    with open(wav, "rb") as f:
        with pytest.raises(OSError):
            await h.client.post("/api/jobs", files={"file": ("c.wav", f, "audio/wav"),
                                                    "file_others": ("o.wav", open(wav, "rb"), "audio/wav")},
                                data={"channels": "2"})
    assert set(os.listdir(h.svc.uploads)) == before


def test_calendar_accounts_table_has_its_own_topic():
    from whisper_app.events import TABLE_TOPIC, TOPICS
    assert TABLE_TOPIC["calendar_accounts"] == "calendars" in TOPICS and "calendar_events" not in TABLE_TOPIC


async def test_duplicate_url_and_double_sync(h, monkeypatch):
    cals = h.svc.calendars
    h.svc.db.execute("INSERT INTO calendar_accounts (id, kind, label, secret, account_hint, created_at)"
                     " VALUES ('a1','ics','x','https://cal.example.com/a.ics','h','t')")
    with pytest.raises(calendars.LinkError) as e:
        await cals.add_ics("https://cal.example.com/a.ics", None, "internet")
    assert e.value.code == "duplicate"
    t = cals.start_sync("a1")
    assert cals.start_sync("a1") is t
    await t


async def test_poll_survives_a_crashing_sync(h, monkeypatch):
    h.svc.db.execute("INSERT INTO calendar_accounts (id, kind, label, account_hint, created_at)"
                     " VALUES ('a1','ics','x','h','t')")
    calls = []

    async def boom(account_id):
        calls.append(account_id)
        raise RuntimeError("db")
    monkeypatch.setattr(calendars, "POLL_SEC", 0.01)
    monkeypatch.setattr(h.svc.calendars, "sync", boom)
    task = asyncio.create_task(h.svc.calendars.run_forever())
    await asyncio.sleep(0.1)
    task.cancel()
    assert len(calls) >= 2 and not task.done() or task.cancelled()
