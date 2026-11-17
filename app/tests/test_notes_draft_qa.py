"""#84 QA (independent): bugs found against p84-int. fixed in p84-qafix."""
import asyncio

import pytest

from test_notes_draft import GOOD_DRAFT, draft, h, model, new_note, note  # noqa: F401  (h is the fixture)


async def test_an_owner_edit_right_after_a_draft_keeps_the_draft_in_versions(h, wav):
    model(h, GOOD_DRAFT)
    nid, _ = await new_note(h, wav)
    await draft(h, nid)
    n = await note(h, nid)
    await h.client.patch(f"/api/notes/{nid}", json={"body": n["body"] + "\nmine", "base_updated_at": n["updated_at"]})
    vs = h.svc.notes.versions(nid)
    assert len(vs) == 2                       # the draft, then the owner's edit; today: 1 row, labelled ai_draft, holding the edit


async def test_an_empty_answer_in_an_arabic_note_is_nothing_said(h, wav):
    ar = [{"start": 0.0, "end": 4.0, "text": "سأرسل تقرير الميزانية إلى سامي قبل يوم الجمعة وسأراجع مسودة العقد الليلة قبل الاجتماع القادم مع جميع أعضاء فريق العمل والإدارة"},
          {"start": 20.0, "end": 24.0, "text": "ثم سأتصل بالمكان غدا صباحا لتأكيد الحجز لجميع أعضاء الفريق وأرسل لهم التفاصيل"}]
    model(h, {"notes": [], "todos": []})
    nid, jid = await new_note(h, wav, ar, {0: "s1", 1: "s1"})
    h.svc.db.execute("UPDATE jobs SET language_detected='ar' WHERE id=?", (jid,))
    await draft(h, nid)
    assert (await note(h, nid))["draft"]["error"]["code"] == "nothing_said"


async def test_the_drafts_finish_event_carries_no_origin(h, wav):
    from test_change_feed import Sse
    model(h, GOOD_DRAFT)
    nid, _ = await new_note(h, wav)
    await asyncio.sleep(1)                      # let the note's own change events flush first
    async with Sse(h.app) as sse:
        r = await h.client.post(f"/api/notes/{nid}/draft", headers={"X-Client-Id": "tab-1"})
        assert r.status_code == 202
        from test_notes_summary import settle
        await settle(h)
        assert (await note(h, nid))["draft"]["status"] == "done"
        await sse.until(lambda: sse.changes("notes"))
        await asyncio.sleep(0.5)
        assert sse.changes("notes")[-1]["origin"] is None


async def _origin_of_finish(h, post):
    from test_change_feed import Sse
    from test_notes_summary import settle
    await asyncio.sleep(1)
    async with Sse(h.app) as sse:
        r = await post()
        assert r.status_code == 202, r.text
        await settle(h)
        await sse.until(lambda: sse.changes("notes"))
        await asyncio.sleep(0.5)
        return sse.changes("notes")[-1]["origin"]


async def test_the_summary_and_email_finish_events_carry_no_origin(h, wav):
    from test_notes_email import DRAFT
    from test_notes_summary import GOOD, note_for
    model(h, [GOOD, DRAFT])
    nid, _ = await note_for(h, wav)
    tab = {"X-Client-Id": "tab-1"}
    assert await _origin_of_finish(h, lambda: h.client.post(f"/api/notes/{nid}/summary", json={}, headers=tab)) is None
    assert await _origin_of_finish(h, lambda: h.client.post(f"/api/notes/{nid}/email", json={}, headers=tab)) is None


async def test_the_chat_finish_event_carries_no_origin(h, wav):
    from test_notes_chat import ans, make_chat
    from test_notes_summary import note_for
    model(h, ans(found=False, answer="", cites=[]))
    nid, _ = await note_for(h, wav)
    cid = (await make_chat(h, note_id=nid))["id"]
    post = lambda: h.client.post(f"/api/notes/chats/{cid}/messages", json={"text": "who?"}, headers={"X-Client-Id": "tab-1"})  # noqa: E731
    assert await _origin_of_finish(h, post) is None
