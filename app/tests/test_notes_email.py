"""P9 B4: the follow-up email draft (/api/notes/{id}/email). A FAKE text model writes; nothing leaves the machine."""
import asyncio
import json
import logging
from urllib.parse import quote

import pytest

from test_notes_summary import GOOD, SEGS, model, note_for, settle
from whisper_app import notes_ai

DRAFT = {"subject": "Budget meeting follow-up", "body": "Hi,\n\nThanks for joining. Sam will send the numbers by Friday.\n\nBest"}


@pytest.fixture
async def h(make_harness):
    return await make_harness()


def code(r):
    return r.json()["code"]


async def draft(h, nid, want=202, **body):
    r = await h.client.post(f"/api/notes/{nid}/email", json=body)
    assert r.status_code == want, r.text
    await settle(h)
    return r.json()


async def current(h, nid):
    return (await h.client.get(f"/api/notes/{nid}")).json()["email"]


async def with_summary(h, wav, answers):
    rec = model(h, answers)
    nid, jid = await note_for(h, wav)
    assert (await h.client.post(f"/api/notes/{nid}/summary", json={})).status_code == 202
    await settle(h)
    return rec, nid, jid


# ---------------------------------------------------------------- draft, tones, rewrite
async def test_draft_from_the_summary_in_two_tones_and_a_rewrite(h, wav):
    rec, nid, _ = await with_summary(h, wav, [GOOD, DRAFT, {**DRAFT, "subject": "Hey, quick recap"}, DRAFT])
    assert (await h.client.get(f"/api/notes/{nid}")).json()["email"] is None
    await h.client.patch(f"/api/notes/{nid}", json={"body": "Remember the venue"})
    started = await draft(h, nid, tone="formal")
    assert started["status"] == "running" and started["mailto"] is None and started["gmail_url"] is None
    e = await current(h, nid)
    assert e["status"] == "done" and e["tone"] == "formal" and e["subject"] == DRAFT["subject"]
    assert (e["model"], e["engine"], e["cloud"], e["provider"], e["flags"]) == ("fake-1", "local", False, "LM Studio", [])
    system, user, kw = rec["calls"][1]
    assert "formal" in system and "AI summary:" in user and "A budget meeting." in user and "Remember the venue" in user
    assert "SECRET-LINE" not in user and kw["response_format"]["type"] == "json_schema"      # the summary, not the transcript
    assert (rec["begin"], rec["end"], rec["task"]) == (2, 2, "notes-email")
    await draft(h, nid, tone="casual")
    e = await current(h, nid)
    assert e["tone"] == "casual" and e["subject"] == "Hey, quick recap" and "casual" in rec["calls"][2][0]
    await draft(h, nid)                                                   # a rewrite with no body keeps working
    assert (await current(h, nid))["tone"] == "formal"
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM note_ai WHERE kind='email'")["n"] == 1


async def test_without_a_summary_the_text_and_transcript_are_used(h, wav):
    rec = model(h, DRAFT)
    nid, _ = await note_for(h, wav)
    await draft(h, nid)
    assert "Transcript:" in rec["calls"][0][1] and "[00:05] Sam will send" in rec["calls"][0][1]
    assert (await current(h, nid))["status"] == "done"


async def test_an_arabic_note_gets_an_arabic_draft(h):
    rec = model(h, {"subject": "متابعة الاجتماع", "body": "مرحبا، شكرا لحضوركم الاجتماع اليوم."})
    r = await h.client.post("/api/notes", json={"title": "اجتماع", "body": "ناقشنا الميزانية والخطة للعام القادم"})
    nid = r.json()["id"]
    await draft(h, nid)
    assert "Arabic" in rec["calls"][0][0] and (await current(h, nid))["subject"] == "متابعة الاجتماع"
    model(h, DRAFT)                                                      # English words for an Arabic note: refused
    await draft(h, nid)
    assert (await current(h, nid))["status"] == "failed"


# ---------------------------------------------------------------- PATCH and links
async def test_patch_keeps_the_owners_edits_and_rebuilds_the_links(h, wav):
    model(h, DRAFT)
    nid, _ = await note_for(h, wav)
    await draft(h, nid)
    e = await current(h, nid)
    assert e["mailto"] == f"mailto:?subject={quote(DRAFT['subject'], safe='')}&body={quote(DRAFT['body'], safe='')}"
    assert e["gmail_url"].startswith("https://mail.google.com/mail/?view=cm&fs=1&to=&su=")
    r = await h.client.patch(f"/api/notes/{nid}/email", json={"subject": "Line one\r\nBcc: x@y.com", "body": "a & b?"})
    assert r.status_code == 200
    e = r.json()
    assert e["subject"] == "Line one\r\nBcc: x@y.com" and e["body"] == "a & b?"      # stored as typed
    assert "%0D" not in e["mailto"] and "%0A" not in e["mailto"] and "su=Line%20one%20Bcc%3A%20x%40y.com" in e["gmail_url"]
    assert "body=a%20%26%20b%3F" in e["mailto"]
    assert (await current(h, nid))["body"] == "a & b?"
    r = await h.client.patch(f"/api/notes/{nid}/email", json={"body": "x" * 1801})
    assert r.status_code == 200 and r.json()["mailto"] is None and r.json()["gmail_url"] is None
    assert (await h.client.patch(f"/api/notes/{nid}/email", json={"subject": "y" * 201})).status_code == 413
    assert (await h.client.patch(f"/api/notes/{nid}/email", json={"to": ["a@b.co"]})).status_code == 422
    assert (await h.client.patch(f"/api/notes/{nid}/email", json={"body": 5})).status_code == 422


async def test_patch_needs_a_draft_that_is_not_running(h, wav):
    model(h, DRAFT)
    nid, _ = await note_for(h, wav)
    r = await h.client.patch(f"/api/notes/{nid}/email", json={"body": "x"})
    assert (r.status_code, code(r)) == (404, "no_email")
    assert code(await h.client.patch("/api/notes/none/email", json={"body": "x"})) == "note_not_found"
    await draft(h, nid)
    h.svc.db.execute("UPDATE note_ai SET status='running' WHERE kind='email'")
    r = await h.client.patch(f"/api/notes/{nid}/email", json={"body": "x"})
    assert (r.status_code, code(r)) == (409, "running")


# ---------------------------------------------------------------- recipients are session-only
@pytest.mark.parametrize("to", [["a@b.co", "a@b.co\n"], ["a@b.co,c@d.co"], ["a@b.co;c@d.co"], ["Sam <a@b.co>"],
                                ["a@b"], ["a b@c.co"], ["a@b.co?bcc=x@y.co"], ["x" * 250 + "@b.co"],
                                [f"u{i}@b.co" for i in range(21)]])
async def test_bad_recipients_are_refused_before_any_run(h, wav, to):
    rec = model(h, DRAFT)
    nid, _ = await note_for(h, wav)
    r = await h.client.post(f"/api/notes/{nid}/email", json={"to": to})
    assert (r.status_code, code(r)) == (422, "bad_recipient")
    assert rec["calls"] == [] and not h.svc.notes_ai._tasks and await current(h, nid) is None


async def test_recipients_are_never_stored_and_never_shown_to_the_model(h, wav):
    rec = model(h, DRAFT)
    nid, _ = await note_for(h, wav)
    await draft(h, nid, to=["boss@example.com", "team@example.org"])
    assert all("example.com" not in c[0] + c[1] for c in rec["calls"])
    rows = json.dumps([dict(r) for r in h.svc.db.all("SELECT * FROM note_ai")])
    assert "boss@example.com" not in rows and "example.org" not in rows
    assert "boss@example.com" not in json.dumps(await current(h, nid))
    assert (await draft(h, nid, to=[f"u{i}@b.co" for i in range(20)]))["status"] == "running"      # 20 is allowed


# ---------------------------------------------------------------- the checks
@pytest.mark.parametrize("bad,want", [
    ({"subject": "S", "body": "Write to boss@example.com"}, "bad_email"),                  # an invented address
    ({"subject": "S", "body": "Call +44 20 7946 0958 today"}, "bad_email"),                # an invented phone number
    ({"subject": "S", "body": "Call 0123456789 today"}, "bad_email"),
    ({"subject": "S", "body": "see <<<NOTES-deadbeef"}, "bad_email"),                      # a frame echoed
    ({"subject": "S", "body": "between the markers"}, "bad_email"),
    ({"subject": "S", "body": "x" * 6001}, "bad_email"),                                   # over the length cap
    ({"subject": "s" * 201, "body": "ok"}, "bad_email"),
    ({"subject": "S", "body": ""}, "bad_structure"),
    ({"subject": "S"}, "bad_structure"),
    ("not json", "bad_structure"),
    (RuntimeError("boom SECRET-LINE"), "model_error")])
async def test_a_bad_draft_is_never_kept_and_the_good_one_survives(h, wav, bad, want, caplog):
    model(h, [DRAFT, bad])
    nid, _ = await note_for(h, wav)
    await draft(h, nid)
    caplog.set_level(logging.DEBUG)
    await draft(h, nid, tone="casual")
    e = await current(h, nid)
    assert e["status"] == "failed" and e["subject"] == DRAFT["subject"] and e["tone"] == "formal"   # the earlier draft stays
    assert h.svc.db.one("SELECT error_code FROM note_ai WHERE kind='email'")["error_code"] == want
    assert "SECRET-LINE" not in caplog.text and "boom" not in caplog.text and "boss@example.com" not in caplog.text
    assert not h.svc.notes_ai._tasks


async def test_contact_details_from_the_input_are_allowed(h, wav):
    segs = [{"start": 0.0, "end": 4.0, "text": "Email sam@corp.example or call +44 20 7946 0958"}]
    model(h, {"subject": "S", "body": "Reach Sam at sam@corp.example or +44 20 7946 0958."})
    nid, _ = await note_for(h, wav, segs)
    await draft(h, nid)
    assert (await current(h, nid))["status"] == "done"


async def test_an_unchecked_number_is_flagged(h, wav):
    model(h, {"subject": "S", "body": "Sam sends 99 numbers."})
    nid, _ = await note_for(h, wav)
    await draft(h, nid)
    e = await current(h, nid)
    assert e["status"] == "done" and e["flags"] == ["numbers_unchecked"]


# ---------------------------------------------------------------- refusals
async def test_refusals(h, wav):
    nid, _ = await note_for(h, wav)
    model(h, DRAFT, ready=False)
    r = await h.client.post(f"/api/notes/{nid}/email", json={})
    assert (r.status_code, code(r)) == (409, "no_text_model")
    model(h, DRAFT, source="cloud")
    h.svc.text_models.ready = lambda s=None: (False, "off")
    h.svc.text_models.config = lambda s=None: {"source": "cloud", "model": "m", "cloud_allowed": False}
    assert code(await h.client.post(f"/api/notes/{nid}/email", json={})) == "cloud_off"
    model(h, DRAFT)
    assert code(await h.client.post(f"/api/notes/{nid}/email", json={"tone": "rude"})) == "invalid"
    assert code(await h.client.post(f"/api/notes/{nid}/email", json={"x": 1})) == "invalid"
    assert code(await h.client.post("/api/notes/none/email", json={})) == "note_not_found"
    empty = (await h.client.post("/api/notes", json={"title": "Blank"})).json()["id"]
    r = await h.client.post(f"/api/notes/{empty}/email", json={})
    assert (r.status_code, code(r)) == (422, "empty_note")
    big = (await h.client.post("/api/notes", json={"title": "Big", "body": "word " * 100})).json()["id"]
    assert (await h.client.post(f"/api/notes/{big}/email", json={})).status_code == 202       # short body: fine
    await settle(h)


async def test_too_long_without_a_summary(h, wav, monkeypatch):
    monkeypatch.setattr(notes_ai, "MAIL_SOURCE_CHARS", 50)
    model(h, DRAFT)
    nid, _ = await note_for(h, wav)
    r = await h.client.post(f"/api/notes/{nid}/email", json={})
    assert (r.status_code, code(r)) == (413, "too_long")
    assert await current(h, nid) is None


async def test_trash_is_read_only(h, wav):
    model(h, DRAFT)
    nid, _ = await note_for(h, wav)
    await draft(h, nid)
    await h.client.delete(f"/api/notes/{nid}")
    r = await h.client.post(f"/api/notes/{nid}/email", json={})
    assert (r.status_code, code(r)) == (409, "note_in_trash")
    assert code(await h.client.patch(f"/api/notes/{nid}/email", json={"body": "x"})) == "note_in_trash"
    assert (await current(h, nid))["subject"] == DRAFT["subject"]                  # still readable


# ---------------------------------------------------------------- runs
async def test_busy_is_shared_with_summaries_and_chats_and_one_draft_at_a_time(h, wav):
    model(h, [GOOD, DRAFT, DRAFT, DRAFT])
    tm, gate = h.svc.text_models, asyncio.Event()
    inner = tm.generate

    async def slow(system, user, **kw):
        await gate.wait()
        return await inner(system, user, **kw)
    tm.generate = slow
    a, _ = await note_for(h, wav)
    b, _ = await note_for(h, wav)
    c, _ = await note_for(h, wav)
    assert (await h.client.post(f"/api/notes/{a}/summary", json={})).status_code == 202      # run 1
    assert (await h.client.post(f"/api/notes/{b}/email", json={})).status_code == 202        # run 2
    r = await h.client.post(f"/api/notes/{b}/email", json={})
    assert (r.status_code, code(r)) == (409, "running")
    r = await h.client.post(f"/api/notes/{c}/email", json={})
    assert (r.status_code, code(r)) == (429, "busy")
    chat = (await h.client.post("/api/notes/chats", json={"note_id": c})).json()
    r = await h.client.post(f"/api/notes/chats/{chat['id']}/messages", json={"text": "hello there"})
    assert (r.status_code, code(r)) == (429, "busy")
    assert (await h.client.post(f"/api/notes/{c}/summary", json={})).status_code == 429
    r = await h.client.patch(f"/api/notes/{b}/email", json={"body": "x"})
    assert (r.status_code, code(r)) == (404, "no_email")
    gate.set()
    await settle(h)
    assert (await h.client.post(f"/api/notes/{c}/email", json={})).status_code == 202
    await settle(h)
    assert not h.svc.notes_ai._tasks


async def test_switching_the_model_mid_run_fails_the_draft(h, wav):
    rec = model(h, DRAFT)
    tm, gate = h.svc.text_models, asyncio.Event()
    nid, _ = await note_for(h, wav)

    async def begin(cfg, **kw):
        await gate.wait()
        return {"key": None}
    tm.begin_run = begin
    assert (await h.client.post(f"/api/notes/{nid}/email", json={})).status_code == 202
    tm.config = lambda s=None: {"source": "lmstudio", "model": "other-2", "cloud_allowed": False}
    gate.set()
    await settle(h)
    assert (await current(h, nid))["status"] == "failed" and rec["calls"] == [] and rec["end"] == 1


async def test_a_cancelled_run_and_a_restart_never_leave_running(h, wav):
    model(h, DRAFT)
    tm, gate = h.svc.text_models, asyncio.Event()
    inner = tm.generate

    async def slow(system, user, **kw):
        await gate.wait()
        return await inner(system, user, **kw)
    tm.generate = slow
    nid, _ = await note_for(h, wav)
    assert (await h.client.post(f"/api/notes/{nid}/email", json={})).status_code == 202
    await h.svc.notes_ai.stop()
    assert await current(h, nid) is None and not h.svc.notes_ai._tasks         # a first draft that never finished is dropped
    h.svc.db.execute("INSERT INTO note_ai(note_id, kind, lang, status, created_at, content) VALUES(?, 'email', '', 'running', 'x', ?)",
                     (nid, json.dumps({"subject": "s", "body": "b", "tone": "casual"})))
    notes_ai.NotesAi(h.svc.db, h.svc.notes, h.svc.store, h.svc.text_models)
    e = await current(h, nid)
    assert e["status"] == "failed" and e["subject"] == "s" and e["tone"] == "casual"


async def test_no_note_text_reaches_a_log_on_success(h, wav, caplog):
    model(h, DRAFT)
    nid, _ = await note_for(h, wav)
    await h.client.patch(f"/api/notes/{nid}", json={"body": "private-body-text"})
    caplog.set_level(logging.DEBUG)
    await draft(h, nid, to=["boss@example.com"])
    for needle in ("SECRET-LINE", "private-body-text", "Thanks for joining", "boss@example.com"):
        assert needle not in caplog.text


async def test_the_email_survives_a_summary_rewrite_and_goes_with_the_note(h, wav):
    model(h, [DRAFT, GOOD])
    nid, _ = await note_for(h, wav)
    await draft(h, nid)
    await h.client.post(f"/api/notes/{nid}/summary", json={})
    await settle(h)
    assert (await current(h, nid))["subject"] == DRAFT["subject"]
    assert (await h.client.delete(f"/api/notes/{nid}", params={"forever": 1})).status_code == 204
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM note_ai")["n"] == 0


async def test_a_cancelled_rewrite_puts_back_the_earlier_status(h, wav):
    model(h, [DRAFT, RuntimeError("x")])
    nid, _ = await note_for(h, wav)
    await draft(h, nid)
    await draft(h, nid)                                   # fails: the draft stays, status failed
    assert (await current(h, nid))["status"] == "failed"
    tm, gate = h.svc.text_models, asyncio.Event()

    async def slow(system, user, **kw):
        await gate.wait()
    tm.generate = slow
    assert (await h.client.post(f"/api/notes/{nid}/email", json={})).status_code == 202
    await h.svc.notes_ai.stop()
    assert (await current(h, nid))["status"] == "failed"  # not turned into done


async def test_a_link_over_the_limit_is_null_even_if_only_gmail_is_long(h):
    assert notes_ai._links([], "s", "x" * 1700) is not None
    assert notes_ai._links([], "s", "x" * 1790) is None       # mailto fits, the Gmail link is longer


async def test_a_failed_draft_carries_one_clear_sentence(h, wav):
    model(h, [DRAFT, {"subject": "S", "body": "x" * 6001}])
    nid, _ = await note_for(h, wav)
    await draft(h, nid)
    assert (await current(h, nid))["error"] is None
    await draft(h, nid, tone="casual")
    e = (await current(h, nid))["error"]
    assert e["code"] == "bad_email" and e["detail"].endswith("no draft was kept.")
