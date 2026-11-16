"""P9 B2b: POST /api/notes/search and the notes_fts index (title / body / summary / transcript hits)."""
import json

import pytest

from test_search import seed, seg


@pytest.fixture
async def h(make_harness):
    return await make_harness()


async def note(h, **body):
    r = await h.client.post("/api/notes", json=body)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def find(h, q, **kw):
    r = await h.client.post("/api/notes/search", json={"q": q, **kw})
    assert r.status_code == 200, r.text
    return r.json()


def kinds(res):
    return {it["note"]["id"]: [x["kind"] for x in it["hits"]] for it in res["items"]}


def summary(h, n, text):
    h.svc.db.execute("INSERT INTO note_ai(note_id, kind, lang, status, content, created_at) VALUES(?,?,?,?,?,?)",
                     (n, "summary", "auto", "done", json.dumps({"purpose": text}), "2026-01-01T00:00:00Z"))   # the stored shape
    h.svc.notes.index_note(n)


async def test_title_body_and_summary_hits(h):
    n = await note(h, title="Budget plan", body="we discuss the budget today")
    m = await note(h, title="Other", body="nothing here")
    summary(h, m, "## Overview\nthe budget was cut")
    res = await find(h, "budget")
    assert kinds(res) == {n: ["title", "body"], m: ["summary"]}
    hit = next(x for it in res["items"] for x in it["hits"] if x["kind"] == "summary")
    assert "<mark>budget</mark>" in hit["snippet"] and hit["job_id"] is None and hit["t"] is None


async def test_edit_keeps_summary_in_the_index_and_trash_restore_delete(h):
    n = await note(h, title="A", body="alpha")
    summary(h, n, "gamma notes")
    await h.client.patch(f"/api/notes/{n}", json={"body": "beta"})
    assert kinds(await find(h, "gamma")) == {n: ["summary"]}          # an edit did not wipe the summary
    assert kinds(await find(h, "beta")) == {n: ["body"]} and (await find(h, "alpha"))["items"] == []
    await h.client.delete(f"/api/notes/{n}")
    assert (await find(h, "beta"))["items"] == []                      # Trash is excluded
    await h.client.post(f"/api/notes/{n}/restore")
    assert kinds(await find(h, "beta")) == {n: ["body"]}
    await h.client.delete(f"/api/notes/{n}?forever=1")
    assert (await find(h, "beta"))["items"] == []
    assert h.svc.db.all("SELECT 1 FROM notes_fts WHERE note_id=?", (n,)) == []
    h.svc.notes.index_note(n)                                           # a missing note is a no-op


async def test_transcript_hits_carry_job_and_time_and_filtered_lines_hide(h):
    jid = seed(h, segs=[seg(1.0, "We start with the budget."), seg(15.0, "budget again", filtered=True, reason="x"),
                        seg(30.0, "The budget is final.")])
    await note(h, title="Call", job_id=jid)
    hs = (await find(h, "budget"))["items"][0]["hits"]
    assert sorted((x["kind"], x["job_id"], x["t"]) for x in hs) == [("transcript", jid, 1.0), ("transcript", jid, 30.0)]


async def test_at_most_three_hits_and_folder_filter(h):
    jid = seed(h, segs=[seg(float(i), "budget line %d" % i) for i in range(6)])
    n = await note(h, title="budget", body="budget", job_id=jid, folder_id="meetings")
    it = (await find(h, "budget"))["items"][0]
    assert len(it["hits"]) == 3 and [x["kind"] for x in it["hits"]][:2] == ["title", "body"]
    assert (await find(h, "budget", folder="meetings"))["items"][0]["note"]["id"] == n
    assert (await find(h, "budget", folder="personal"))["items"] == []


async def test_escaping(h):
    await note(h, title="x", body='see <img src=x onerror=alert(1)> payload')
    jid = seed(h, segs=[seg(1.0, 'payload <script>alert(1)</script> here')])
    await note(h, title="y", job_id=jid)
    res = await find(h, "payload")
    assert len(res["items"]) == 2
    for it in res["items"]:
        for x in it["hits"]:
            assert "<img" not in x["snippet"] and "<script" not in x["snippet"]
            assert x["snippet"].count("<mark>") == 1 and "&lt;" in x["snippet"]


@pytest.mark.parametrize("q", ['"', "a OR b", "NEAR(", "*", "-x", "title:x", "(((", "x\x00y", "'; DROP TABLE notes;--"])
async def test_fts_syntax_never_errors(h, q):
    await note(h, title="x", body="plain words")
    r = await h.client.post("/api/notes/search", json={"q": q})
    assert r.status_code in (200, 422) and (r.status_code == 200 or r.json()["code"] == "empty_query")


async def test_empty_query_and_bad_input(h):
    for body in ({}, {"q": ""}, {"q": "   "}, {"q": "a"}):
        r = await h.client.post("/api/notes/search", json=body)
        assert r.status_code == 422 and r.json()["code"] == "empty_query"
    for body in ({"q": "ab", "limit": 0}, {"q": "ab", "limit": 51}, {"q": "ab", "mode": "x"}, {"q": "ab", "cursor": "!!"}):
        assert (await h.client.post("/api/notes/search", json=body)).status_code == 422


async def test_arabic_with_harakat(h):
    n = await note(h, title="اجتماع", body="ناقشنا الميزانية مُحَمَّد")
    assert kinds(await find(h, "الميزانية")) == {n: ["body"]}
    assert kinds(await find(h, "محمد")) == {n: ["body"]}
    assert kinds(await find(h, "الميزا")) == {n: ["body"]}                 # prefix


async def test_paging_is_newest_first_with_an_opaque_cursor(h):
    ids = [await note(h, title="t", body="common word %d" % i) for i in range(5)]
    # same-millisecond notes order by id, so the expectation is the (updated_at, id) order itself
    expected = [r["id"] for r in h.svc.db.all("SELECT id FROM notes ORDER BY updated_at DESC, id DESC")]
    seen, cursor = [], None
    for _ in range(5):
        res = await find(h, "common", limit=2, **({"cursor": cursor} if cursor else {}))
        seen += [it["note"]["id"] for it in res["items"]]
        cursor = res["next_cursor"]
        if not cursor:
            break
    assert seen == expected and set(seen) == set(ids) and cursor is None


async def test_meaning_mode_off_is_409_and_with_an_index_adds_transcript_hits(h, monkeypatch):
    jid = seed(h, segs=[seg(7.0, "we cut costs")])
    n = await note(h, title="Call", job_id=jid)
    r = await h.client.post("/api/notes/search", json={"q": "budget", "mode": "meaning"})
    assert r.status_code == 409 and r.json()["code"] == "index_off"
    emb = h.svc.embeddings
    monkeypatch.setattr(type(emb), "enabled", property(lambda s: True))
    monkeypatch.setattr(type(emb), "building", property(lambda s: False), raising=False)
    monkeypatch.setattr(emb, "status", lambda: {"chunks": 1, "error": None})
    monkeypatch.setattr(emb, "candidates",
                        lambda **kw: ([{"job_id": jid, "hits": [{"text": "we cut <b>costs</b>", "start": 7.0}]}], 1))
    res = await find(h, "budget", mode="meaning")
    assert res["items"][0]["note"]["id"] == n
    assert [(x["kind"], x["t"], x["snippet"]) for x in res["items"][0]["hits"]] == [
        ("transcript", 7.0, "we cut &lt;b&gt;costs&lt;/b&gt;")]


async def test_forged_markers_in_a_note_never_highlight(h):
    await note(h, title="x", body="plain \x01forged\x02 target")
    hit = (await find(h, "target"))["items"][0]["hits"][0]
    assert "\x01" not in hit["snippet"] and "<mark>forged" not in hit["snippet"]
    assert hit["snippet"].count("<mark>") == 1


async def test_tampered_cursor_is_422(h):
    await note(h, title="x", body="common")
    for c in ("!!", "Zm9v", "\u00e9"):
        r = await h.client.post("/api/notes/search", json={"q": "common", "cursor": c})
        assert r.status_code == 422
