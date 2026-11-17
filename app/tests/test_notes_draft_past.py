"""#84 for OLD recordings (owner 16 Nov): the draft on "Add to notes", the backfill POST/GET /api/notes/draft-past, and the
re-match when the owner's voice is saved. A FAKE text model, synthetic fingerprints; no audio is needed (one test deletes it)."""
import asyncio
import copy
import os

import numpy as np
import pytest

from test_notes_draft import GOOD_DRAFT, ME, SEGS, note
from test_notes_summary import model, settle
from test_speakers import seed

ME_VEC = np.array([1, 0, 0, 0], dtype="<f4")
OTHER = np.array([0, 1, 0, 0], dtype="<f4")


@pytest.fixture
async def h(make_harness):
    h = await make_harness()
    h.svc.speaker_names.start = lambda job_id: None
    return h


def voiceprint(h, pid, vec=ME_VEC):
    h.svc.db.execute("UPDATE people SET recognise=1 WHERE id=?", (pid,))
    h.svc.db.execute("INSERT INTO voiceprints(id, person_id, model, dim, vec, source, seconds, created_at)"
                     " VALUES('v1',?,'fake',4,?,'sample',10,'2026-01-01')", (pid, vec.tobytes()))


def me_voice(h):
    pid = h.svc.people.create("Mo", is_me=True)["id"]
    voiceprint(h, pid)
    return pid


def past(h, wav, *, segs=SEGS, me=ME_VEC, model_="fake", match=None, person=None, **kw):
    """A finished job with speakers s1 (the owner's voice = `me`) and s2, no note, nobody linked."""
    jid = seed(h, wav, copy.deepcopy(segs), **kw)
    for i, k in ME.items():
        h.svc.db.execute("UPDATE segments SET speaker_key=? WHERE job_id=? AND idx=?", (k, jid, i))
    for n, (k, v) in enumerate((("s1", me), ("s2", OTHER)), 1):
        h.svc.db.execute("INSERT INTO job_speakers(job_id, key, lane, ordinal, model, dim, centroid, match, person_id)"
                         " VALUES(?,?,?,?,?,?,?,?,?)", (jid, k, "mono", n, model_, 4, v.tobytes(),
                                                      match if k == "s1" else None, person if k == "s1" else None))
    return jid


def link_me(h, jid):
    h.svc.db.execute("UPDATE job_speakers SET person_id=(SELECT id FROM people WHERE is_me=1), match='auto'"
                     " WHERE job_id=? AND key='s1'", (jid,))


def nid_of(h, jid):
    r = h.svc.db.one("SELECT note_id FROM note_sources WHERE job_id=?", (jid,))
    return r and r["note_id"]


async def drain(h):
    ai = h.svc.notes_ai
    if ai._drainer:
        await ai._drainer
    await settle(h)


async def post(h):
    r = await h.client.post("/api/notes/draft-past")
    assert r.status_code == 202, r.text
    await drain(h)
    return r.json()


async def until(cond):
    for _ in range(100):                                         # the voice hook runs in the background
        if cond():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("timed out")


async def test_backfill_creates_notes_matches_drafts_and_is_idempotent(h, wav):
    rec = model(h, [GOOD_DRAFT, GOOD_DRAFT])
    me_voice(h)
    a, b = past(h, wav), past(h, wav, me=OTHER)                  # b: the owner's voice is not in it
    os.remove(h.svc.store.row(a)["audio_path"])                  # a's audio is gone: only fingerprints are read
    pre = (await h.client.get("/api/notes/draft-past")).json()
    assert pre["matched"] == 1 and pre["queued"] == 1 and nid_of(h, a) is None      # the preview writes nothing
    r = await post(h)
    assert (r["notes_created"], r["matched"], r["queued"]) == (2, 1, 1)
    assert r["skipped_by_reason"] == {"no_owner_voice_not_matched": 1}
    n = await note(h, nid_of(h, a))
    assert n["ai_draft"] is True and n["owner_voice"] == "found" and len(rec["calls"]) == 1
    sp = h.svc.db.one("SELECT match, match_score, person_id FROM job_speakers WHERE job_id=? AND key='s1'", (a,))
    assert sp["match"] == "auto" and sp["match_score"] == 1.0 and sp["person_id"]
    assert (await note(h, nid_of(h, b)))["body"] == ""
    again = await post(h)                                        # nothing new
    assert again["notes_created"] == again["matched"] == again["queued"] == 0
    assert again["skipped_by_reason"]["already_drafted"] == 1 and len(rec["calls"]) == 1


async def test_backfill_leaves_manual_other_model_weak_and_dictation_alone(h, wav):
    model(h, GOOD_DRAFT)
    me_voice(h)
    sam = h.svc.people.create("Sam")["id"]
    manual = past(h, wav, match="manual", person=sam)            # chosen by hand: never overridden
    no_one = past(h, wav, match="manual")                        # "nobody" chosen by hand
    other_model = past(h, wav, model_="other-model")
    weak = past(h, wav, me=np.array([0.5, 0.86, 0, 0], dtype="<f4"))       # cosine 0.5 < 0.65
    dictation = past(h, wav, source="dictation")
    r = await post(h)
    assert r["matched"] == 0 and r["queued"] == 0
    got = {x["job_id"]: x["person_id"] for x in h.svc.db.all("SELECT job_id, person_id FROM job_speakers WHERE key='s1'")}
    assert got[manual] == sam and got[no_one] is None and got[other_model] is None and got[weak] is None
    assert nid_of(h, dictation) is None                          # dictation never gets a note
    assert all(nid_of(h, j) for j in (manual, no_one, other_model, weak))


async def test_backfill_respects_trash_and_the_model_gate(h, wav):
    rec = model(h, GOOD_DRAFT, ready=False)
    me_voice(h)
    a, t = past(h, wav), past(h, wav)
    nid = (await h.client.post("/api/notes", json={"job_id": t})).json()["id"]
    assert (await h.client.delete(f"/api/notes/{nid}")).status_code == 204
    r = await post(h)
    assert r["queued"] == 0 and r["skipped_by_reason"] == {"no_text_model": 1, "note_in_trash": 1}
    assert nid_of(h, a) and rec["calls"] == []                   # the note and the match still happened
    model(h, GOOD_DRAFT, source="cloud", ready=False)            # cloud chosen but not allowed: never woken
    h.svc.db.execute("DELETE FROM note_ai")
    assert (await post(h))["skipped_by_reason"].get("cloud_off") == 1 and rec["calls"] == []


async def test_add_to_notes_on_an_old_recording_drafts_once(h, wav):
    rec = model(h, [GOOD_DRAFT, GOOD_DRAFT, GOOD_DRAFT])
    me_voice(h)
    jid = past(h, wav)
    link_me(h, jid)
    r = await h.client.post("/api/notes", json={"job_id": jid})
    assert r.status_code == 201 and r.json()["draft"]["status"] == "running"
    await settle(h)
    assert (await note(h, r.json()["id"]))["ai_draft"] is True and len(rec["calls"]) == 1
    h.svc.db.set_setting("notes_auto_draft", False)              # off: the note is made, nobody drafts
    j2 = past(h, wav)
    link_me(h, j2)
    r2 = await h.client.post("/api/notes", json={"job_id": j2})
    await settle(h)
    assert r2.status_code == 201 and r2.json()["draft"] is None and len(rec["calls"]) == 1
    h.svc.db.set_setting("notes_auto_draft", True)               # a written note only gets to-dos
    j3 = past(h, wav)
    link_me(h, j3)
    r3 = await h.client.post("/api/notes", json={"job_id": j3, "body": "my words"})
    await settle(h)
    n = await note(h, r3.json()["id"])
    assert n["ai_draft"] is False and n["draft"]["mode"] == "todos" and n["body"].startswith("my words\n\n## My to-dos")


async def test_marking_me_rematches_past_recordings_and_drafts_when_on(h, wav):
    rec = model(h, GOOD_DRAFT)
    pid = h.svc.people.create("Mo")["id"]
    voiceprint(h, pid)
    a = past(h, wav)
    assert (await h.client.patch(f"/api/people/{pid}", json={"is_me": True})).status_code == 200
    await until(lambda: h.svc.notes_ai._drainer is not None)
    await drain(h)
    assert (await note(h, nid_of(h, a)))["ai_draft"] is True and len(rec["calls"]) == 1


async def test_marking_me_with_auto_draft_off_matches_but_makes_no_draft(h, wav):
    rec = model(h, GOOD_DRAFT)
    h.svc.db.set_setting("notes_auto_draft", False)
    pid = h.svc.people.create("Mo")["id"]
    voiceprint(h, pid)
    a = past(h, wav)
    await h.client.patch(f"/api/people/{pid}", json={"is_me": True})
    await until(lambda: h.svc.db.one("SELECT 1 FROM job_speakers WHERE job_id=? AND person_id=?", (a, pid)))
    await drain(h)
    assert nid_of(h, a) is None and rec["calls"] == []


async def test_an_unlink_through_the_route_is_never_re_matched(h, wav):
    model(h, GOOD_DRAFT)
    me_voice(h)
    jid = past(h, wav)
    link_me(h, jid)
    r = await h.client.patch(f"/api/jobs/{jid}/speakers/s1", json={"person_id": None})
    assert r.status_code == 200
    row = h.svc.db.one("SELECT person_id, match FROM job_speakers WHERE job_id=? AND key='s1'", (jid,))
    assert row["person_id"] is None and row["match"] == "manual"
    assert (await post(h))["matched"] == 0
    assert h.svc.db.one("SELECT person_id FROM job_speakers WHERE job_id=? AND key='s1'", (jid,))["person_id"] is None


async def test_recognise_off_you_lane_and_a_bad_blob(h, wav):
    pid = me_voice(h)
    a = past(h, wav)
    bad = past(h, wav)
    h.svc.db.execute("UPDATE job_speakers SET centroid=? WHERE job_id=? AND key='s1'", (b"abc", bad))
    call = past(h, wav, channels=2)
    h.svc.db.execute("INSERT INTO job_speakers(job_id, key, lane, ordinal) VALUES(?,'you','you',0)", (call,))
    assert h.svc.speakers.match_me() == {a: ("s1", pytest.approx(1.0))} or set(h.svc.speakers.match_me()) == {a}
    h.svc.db.execute("UPDATE people SET recognise=0 WHERE id=?", (pid,))
    assert h.svc.speakers.match_me() == {}                       # same rule as the live run


async def test_the_voice_hook_caps_drafts_and_clears_the_origin(h, wav, monkeypatch):
    from whisper_app import notes_ai
    from whisper_app.events import current_origin
    monkeypatch.setattr(notes_ai, "VOICE_HOOK_DRAFTS", 2)
    model(h, GOOD_DRAFT)
    pid = h.svc.people.create("Mo")["id"]
    voiceprint(h, pid)
    jobs = [past(h, wav) for _ in range(3)]
    current_origin.set("tab-1")
    await h.svc.people.update(pid, {"is_me": True})
    await until(lambda: h.svc.notes_ai._drainer is not None)
    await drain(h)
    assert sum(1 for j in jobs if h.svc.db.one("SELECT 1 FROM note_ai WHERE kind='draft' AND note_id=?", (nid_of(h, j),))) == 2
    assert h.svc.db.one("SELECT 1 FROM job_speakers WHERE job_id=? AND person_id=?", (jobs[0], pid))   # all matched
    r = await post(h)                                            # the explicit backfill is uncapped: takes the rest
    assert r["queued"] == 1


async def test_a_queued_note_is_not_queued_twice(h, wav):
    model(h, GOOD_DRAFT)
    me_voice(h)
    a = past(h, wav)
    await h.svc.speakers.apply_me(h.svc.speakers.match_me())
    nid = h.svc.notes.create(job_id=a)["id"]
    h.svc.notes_ai._inflight.add(nid)
    r = await post(h)
    assert r["queued"] == 0 and r["skipped_by_reason"] == {"already_queued": 1}


async def test_preview_carries_count_blocked_running_and_last(h, wav):
    model(h, [GOOD_DRAFT])
    me_voice(h)
    past(h, wav), past(h, wav, me=OTHER)
    get = lambda: h.client.get("/api/notes/draft-past")      # noqa: E731
    pre = (await get()).json()
    assert pre["count"] == 1 and pre["blocked"] is None and pre["running"] is None and pre["last"] is None
    model(h, GOOD_DRAFT, ready=False)
    blocked = (await get()).json()
    assert blocked["blocked"] == "no_text_model" and blocked["count"] == 1      # still counted while blocked
    model(h, [GOOD_DRAFT])
    seen, old = [], h.svc.db.on_write
    h.svc.db.on_write = lambda t, k=None: (seen.append(t), old and old(t, k))
    await h.client.post("/api/notes/draft-past")
    assert (await get()).json()["running"] == {"done": 0, "total": 1}
    await drain(h)
    end = (await get()).json()
    assert end["running"] is None and end["count"] == 0
    assert end["last"] == {"drafted": 1, "todos_only": 0, "skipped_by_reason": {"not_matched": 1}}
    assert "note_ai" in seen
    c = past(h, wav)                                         # a written note only gets to-dos: counted as todos_only
    link_me(h, c)
    nid = (await h.client.post("/api/notes", json={"job_id": c, "body": "mine"})).json()["id"]
    await settle(h)
    h.svc.db.execute("DELETE FROM note_ai WHERE note_id=?", (nid,))
    model(h, [GOOD_DRAFT])
    await post(h)
    assert (await get()).json()["last"]["todos_only"] == 1


async def test_count_equals_what_the_run_queues_too_little_is_not_counted(h, wav):
    model(h, [GOOD_DRAFT])
    me_voice(h)
    short = [dict(x, text="ok sure") if i in (0, 2) else x for i, x in enumerate(SEGS)]      # the owner says < 200 chars
    past(h, wav, segs=short), past(h, wav, segs=short), past(h, wav)
    pre = (await h.client.get("/api/notes/draft-past")).json()
    assert pre["count"] == pre["queued"] == 1 and pre["skipped_by_reason"] == {"no_owner_voice_too_little": 2}
    r = await post(h)
    assert r["queued"] == 1 and r["skipped_by_reason"] == {"no_owner_voice_too_little": 2}
    end = (await h.client.get("/api/notes/draft-past")).json()
    assert end["count"] == 0 and end["last"]["drafted"] == 1 and end["last"]["skipped_by_reason"] == {"too_little": 2}
