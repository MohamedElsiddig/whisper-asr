"""P3.8 S6: edit a transcript line (#39) + vocabulary suggestions learned from edits (#40).

Covers the edit round trip (validation, undo, recount, SSE, the word index), the guards (unfinished jobs,
A/B compare runs, `/v1` jobs), every learning junk case (rewrites, insertions, sentence-case, fillers,
existing terms, duplicates), the candidates API (accept, duplicate, dismiss, accept-all, cap) and the
clean-up's stale mark (including Undo and a fresh run). No network, no paid call.
"""
import asyncio
import json
import re

from whisper_app.vocabulary import analyse_edit

SEGS = [{"start": 1.0, "end": 2.0, "text": "the request from nawaf al harbi about the budget"},
        {"start": 2.0, "end": 3.0, "text": "Sami will send the numbers by Friday."}]
FIXED = "the request from Nawaf Al-Harbi about the budget"


def seed(h, segs=None, *, status_done=True, parent_id=None, source="record", index=True):
    """A job with stored segments (the runner is not involved, so the test picks the segments)."""
    segs = [dict(s) for s in (segs if segs is not None else SEGS)]
    jid = h.svc.store.create(filename="recording-2.m4a", source=source, size_bytes=1, audio_sec=100,
                             language_req="en", prompt="", audio_path="/nonexistent", audio_mime="audio/m4a",
                             parent_id=parent_id)
    h.svc.store.reset_chunks(jid, [0, 16000 * 100], chunks_total=1)
    rows = [dict(s, idx=i) for i, s in enumerate(segs)]
    h.svc.store.append_chunk(jid, rows, 1, 1.0, "en", 0.5 if not status_done else 0.99)
    if status_done:
        h.svc.store.finish(jid)
    if index:
        h.svc.search.index_job(jid)
    return jid


async def edit(h, job_id, idx, text):
    return await h.client.patch(f"/api/jobs/{job_id}/segments/{idx}", json={"text": text})


async def candidates(h):
    return (await h.client.get("/api/vocabulary/candidates")).json()


# ---------------------------------------------------------------- the line
async def test_edit_saves_the_line_and_returns_the_undo_text(h):
    jid = seed(h)
    r = await edit(h, jid, 0, FIXED)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["idx"] == 0 and body["text"] == FIXED and body["previous"] == SEGS[0]["text"]
    assert body["edited_at"] and body["candidates"]
    detail = (await h.client.get(f"/api/jobs/{jid}")).json()
    first = detail["segments"][0]
    assert first["text"] == FIXED
    assert (first["start"], first["end"]) == (1.0, 2.0)          # times and speaker never move
    assert detail["segment_count"] == 2                          # recounted, not changed by the text
    # the history endpoint (oldest first) is what the console's state line reads
    hist = (await h.client.get(f"/api/jobs/{jid}/edits")).json()
    assert hist == [{"idx": 0, "from": SEGS[0]["text"], "to": FIXED, "at": body["edited_at"]}]
    assert (await h.client.get("/api/jobs/does-not-exist/edits")).status_code == 404


async def test_edit_normalises_the_line_to_one(h):
    jid = seed(h)
    r = await edit(h, jid, 1, "  Sami   will\nsend it  ")
    assert r.status_code == 200 and r.json()["text"] == "Sami will send it"
    # saving the same text again is a no-op: no edit row, no edited_at
    body = (await edit(h, jid, 1, " Sami will send it ")).json()
    assert body["edited_at"] is None and body["candidates"] == []
    assert len((await h.client.get(f"/api/jobs/{jid}/edits")).json()) == 1


async def test_edit_validation_and_guards(h):
    jid = seed(h)
    for bad in ("", "   \n "):
        r = await edit(h, jid, 0, bad)
        assert r.status_code == 422 and "empty" in r.json()["error"], bad
    r = await edit(h, jid, 0, "x" * 2001)
    assert r.status_code == 422 and "at most" in r.json()["error"]
    assert (await edit(h, jid, 0, "x" * 2000)).status_code == 200
    r = await h.client.patch(f"/api/jobs/{jid}/segments/0", json={"text": 42})
    assert r.status_code == 422                                   # not a string
    assert (await edit(h, jid, 99, "hello")).status_code == 404    # unknown line
    assert (await edit(h, "nope", 0, "hello")).status_code == 404  # unknown job
    # a queued/running job still has streaming text
    live = seed(h, status_done=False)
    r = await edit(h, live, 0, "hello")
    assert r.status_code == 409 and "not finished" in r.json()["error"]
    # an A/B compare run is evidence, not the owner's transcript: no pencils, no edits (404 like the console)
    run = seed(h, parent_id=jid)
    assert (await edit(h, run, 0, "hello")).status_code == 404


async def test_a_stale_read_cannot_overwrite_a_newer_save(h, monkeypatch):
    """Finding 4: the write is guarded on the text it read; the second client gets 409 and nothing is written."""
    jid = seed(h)
    real = h.svc.edits._segment

    def stale(job_id, idx):
        row = real(job_id, idx)
        h.svc.db.execute('UPDATE segments SET text=? WHERE job_id=? AND idx=?', ("first writer won", job_id, idx))
        return row

    monkeypatch.setattr(h.svc.edits, "_segment", stale)
    r = await edit(h, jid, 0, FIXED)
    assert r.status_code == 409 and "reload" in r.json()["error"]
    assert (await h.client.get(f"/api/jobs/{jid}")).json()["segments"][0]["text"] == "first writer won"
    assert (await h.client.get(f"/api/jobs/{jid}/edits")).json() == []       # no half-written edit


async def test_a_failed_reindex_does_not_lose_the_saved_line(h, monkeypatch):
    """Finding 3: the line is committed before the index is touched; an FTS failure is logged, not a 500."""
    jid = seed(h)

    def boom(_job_id):
        raise RuntimeError("fts is gone")

    monkeypatch.setattr(h.svc.search, "index_job", boom)
    r = await edit(h, jid, 0, FIXED)
    assert r.status_code == 200, r.text
    assert (await h.client.get(f"/api/jobs/{jid}")).json()["segments"][0]["text"] == FIXED
    assert len((await h.client.get(f"/api/jobs/{jid}/edits")).json()) == 1


async def test_edit_publishes_the_job_and_the_segments(h):
    jid = seed(h)
    q = h.svc.broker.subscribe()
    try:
        assert (await edit(h, jid, 0, FIXED)).status_code == 200
        events = {}
        while not {"job", "segments"} <= events.keys():  # #69 `change` events (e.g. a vocabulary candidate) may interleave
            msg = await asyncio.wait_for(q.get(), 1.0)
            name, data = msg.split("\n", 1)
            name = name.replace("event: ", "")
            if name != "change":
                events[name] = json.loads(data.replace("data: ", "").strip())
        assert events["job"]["id"] == jid and events["job"]["segment_count"] == 2
        assert events["segments"]["job_id"] == jid
        assert events["segments"]["segments"][0]["text"] == FIXED
    finally:
        h.svc.broker.unsubscribe(q)


async def test_edit_reindexes_the_word_index(h):
    jid = seed(h)
    assert (await h.client.post("/api/search", json={"q": "nawaf"})).json()["total"] == 1
    await edit(h, jid, 0, FIXED)
    assert (await h.client.post("/api/search", json={"q": "nawaf"})).json()["total"] == 1     # case only
    await edit(h, jid, 0, "the request from SABIC about the budget")
    assert (await h.client.post("/api/search", json={"q": "sabic"})).json()["total"] == 1
    assert (await h.client.post("/api/search", json={"q": "harbi"})).json()["total"] == 0     # gone from the index


# ---------------------------------------------------------------- learning (pure)
def test_analyse_edit_learns_latin_and_arabic_names():
    assert [c["term"] for c in analyse_edit(SEGS[0]["text"], FIXED)] == ["Nawaf Al-Harbi"]
    assert analyse_edit(SEGS[0]["text"], FIXED)[0]["from_term"] == "nawaf al harbi"
    # Arabic: harakat are never part of the term; a 4-letter name is name-like
    cands = analyse_edit("قابلت محمد في المكتب", "قابلت محمّد في المكتب")
    assert [c["term"] for c in cands] == ["محمّد"]
    # ... but a 2-letter Arabic function word is not a term
    assert analyse_edit("قال لي ما رايك في الأمر", "قال لي من رايك في الأمر") == []


def test_analyse_edit_ignores_every_kind_of_junk():
    # a rewritten line (similarity < 0.5)
    assert analyse_edit("the request from nawaf al harbi about the budget", "send the invoice tomorrow morning") == []
    # an insertion or a deletion is not a substitution
    assert analyse_edit("send it to omar", "send it to omar now") == []
    assert analyse_edit("send it to omar now", "send it to omar") == []
    # sentence case at the start of a line
    assert analyse_edit("hello GoDaddy", "Hello GoDaddy") == []
    # a filler/stopword fix
    assert analyse_edit("yes I think it is fine", "yeah I think it is fine") == []
    # a hallucinated credit line is not the owner's correction
    assert analyse_edit("thanks for watching", "thanks for Watching") == []
    # no change at all
    assert analyse_edit(SEGS[0]["text"], SEGS[0]["text"]) == []


def test_analyse_edit_is_a_name_test_not_a_spell_checker():
    """Finding 2: a lowercase spelling fix and a plural are not names; capitals/all-caps/mixed case still are."""
    assert analyse_edit("i will recieve the report", "i will receive the report") == []
    assert analyse_edit("the budget is clear", "the budgets are clear") == []
    assert analyse_edit("send the report to omar", "send the report to omars") == []
    assert [c["term"] for c in analyse_edit("we met at godaddy", "we met at GoDaddy")] == ["GoDaddy"]
    assert [c["term"] for c in analyse_edit("we signed with sabic", "we signed with SABIC")] == ["SABIC"]
    assert [c["term"] for c in analyse_edit("please call nawaf today", "please call Nawaf today")] == ["Nawaf"]
    # "GoDaddy" -> "GoDaddys" is a plural, not a correction
    assert analyse_edit("we met at GoDaddy", "we met at GoDaddys") == []


def test_analyse_edit_learns_a_mid_line_case_fix_and_a_brand():
    assert [c["term"] for c in analyse_edit("please call nawaf today", "please call Nawaf today")] == ["Nawaf"]
    assert [c["term"] for c in analyse_edit("we signed with sabic", "we signed with SABIC")] == ["SABIC"]
    assert [c["term"] for c in analyse_edit("we met at godaddy", "we met at GoDaddy")] == ["GoDaddy"]


# ---------------------------------------------------------------- learning through the API
async def test_edit_records_a_candidate_never_a_term(h):
    jid = seed(h)
    body = (await edit(h, jid, 0, FIXED)).json()
    assert [c["term"] for c in body["candidates"]] == ["Nawaf Al-Harbi"]
    cand = body["candidates"][0]
    assert cand["from_term"] == "nawaf al harbi" and cand["job_id"] == jid and cand["idx"] == 0
    assert cand["filename"] == "recording-2.m4a" and cand["t"] == 1.0 and cand["edits"] == 1
    assert cand["status"] == "pending" and cand["score"] >= 0.5 and cand["context"] == FIXED
    # nothing was added to the vocabulary (never automatic) and the prompt is unchanged
    assert (await h.client.get("/api/vocabulary")).json()["terms"] == []
    listed = await candidates(h)
    assert listed["count"] == 1 and listed["items"][0]["id"] == cand["id"]


async def test_the_same_pair_twice_is_one_candidate_with_two_edits(h):
    segs = [{"start": 1.0, "end": 2.0, "text": "the request from nawaf al harbi"},
            {"start": 2.0, "end": 3.0, "text": "nawaf al harbi confirmed it"}]
    jid = seed(h, segs)
    await edit(h, jid, 0, "the request from Nawaf Al-Harbi")
    await edit(h, jid, 1, "Nawaf Al-Harbi confirmed it")
    rows = (await candidates(h))["items"]
    assert len(rows) == 1 and rows[0]["edits"] == 2 and rows[0]["idx"] == 1


async def test_learning_skips_existing_terms_ab_runs_and_api_jobs(h):
    await h.client.post("/api/vocabulary", json={"term": "Nawaf Al-Harbi"})
    jid = seed(h)
    body = (await edit(h, jid, 0, FIXED)).json()
    assert body["candidates"] == []                               # already in the vocabulary
    assert (await candidates(h))["count"] == 0
    # an A/B compare run never teaches anything (and cannot be edited through the API at all)
    run = seed(h, parent_id=jid)
    assert h.svc.vocabulary.learn(run, 0, SEGS[0]["text"], FIXED) == []
    # a /v1 job's transcript is an external client's text, not the owner correcting Whisper
    api_job = seed(h, source="api")
    r = await edit(h, api_job, 0, FIXED)
    assert r.status_code == 200 and r.json()["candidates"] == []
    assert (await candidates(h))["count"] == 0


async def test_undo_withdraws_the_suggestion(h):
    jid = seed(h)
    await edit(h, jid, 0, FIXED)
    assert (await candidates(h))["count"] == 1
    r = await edit(h, jid, 0, SEGS[0]["text"])                    # the console's Undo: the previous text
    assert r.status_code == 200 and r.json()["candidates"] == []
    assert (await candidates(h))["count"] == 0                    # the mistake teaches nothing
    assert len((await h.client.get(f"/api/jobs/{jid}/edits")).json()) == 2   # both saves are history
    # a redo teaches again (it is not an undo of an undo)
    body = (await edit(h, jid, 0, FIXED)).json()
    assert [c["term"] for c in body["candidates"]] == ["Nawaf Al-Harbi"]


async def test_undo_withdraws_only_the_pair_that_edit_created(h):
    """Finding 1: the undo of A -> B removes B's suggestion, not every pending suggestion of the line."""
    segs = [{"start": 1.0, "end": 2.0, "text": "the request from nawaf al harbi"},
            {"start": 2.0, "end": 3.0, "text": "mail godady now"}]
    jid = seed(h, segs)
    await edit(h, jid, 0, "the request from Nawaf Al-Harbi")
    await edit(h, jid, 1, "mail GoDaddy now")
    assert {c["term"] for c in (await candidates(h))["items"]} == {"Nawaf Al-Harbi", "GoDaddy"}
    await edit(h, jid, 1, "mail godady now")                      # undo the GoDaddy edit only
    rows = (await candidates(h))["items"]
    assert [c["term"] for c in rows] == ["Nawaf Al-Harbi"]
    # a pair another save also produced only loses that save's evidence
    await edit(h, jid, 1, "mail GoDaddy now")
    h.svc.db.execute("UPDATE vocab_candidates SET edits=2 WHERE term=?", ("GoDaddy",))
    await edit(h, jid, 1, "mail godady now")
    rows = {c["term"]: c for c in (await candidates(h))["items"]}
    assert set(rows) == {"Nawaf Al-Harbi", "GoDaddy"} and rows["GoDaddy"]["edits"] == 1


async def test_a_dismissed_pair_waits_seven_days(h):
    jid = seed(h)
    cand = (await edit(h, jid, 0, FIXED)).json()["candidates"][0]
    assert (await h.client.post(f"/api/vocabulary/candidates/{cand['id']}/dismiss")).status_code == 204
    assert (await candidates(h))["count"] == 0
    await edit(h, jid, 0, SEGS[0]["text"])                        # undo (the dismissed row is history)
    assert (await edit(h, jid, 0, FIXED)).json()["candidates"] == []       # too soon
    assert (await candidates(h))["count"] == 0
    h.svc.db.execute("UPDATE vocab_candidates SET updated_at='2000-01-01T00:00:00.000Z' WHERE id=?",
                     (cand["id"],))
    await edit(h, jid, 0, SEGS[0]["text"])
    assert (await edit(h, jid, 0, FIXED)).json()["candidates"], "a week later the same fix is news again"
    rows = (await candidates(h))["items"]
    assert len(rows) == 1 and rows[0]["edits"] == 1


async def test_the_panel_keeps_the_newest_twenty(h):
    jid = seed(h)
    for i in range(25):
        h.svc.vocabulary.learn(jid, 0, f"call nawaf{i} today", f"call Nawaf{i} today", start=1.0)
    rows = (await candidates(h))["items"]
    assert len(rows) == 20
    terms = {r["term"] for r in rows}
    assert "Nawaf24" in terms and "Nawaf0" not in terms           # newest first, the oldest dropped


async def test_deleting_the_job_removes_its_edits_and_suggestions(h):
    jid = seed(h)
    await edit(h, jid, 0, FIXED)
    assert (await candidates(h))["count"] == 1
    assert (await h.client.delete(f"/api/jobs/{jid}")).status_code == 204
    for table in ("segment_edits", "vocab_candidates"):
        assert h.svc.db.one(f"SELECT COUNT(*) AS n FROM {table} WHERE job_id=?", (jid,))["n"] == 0


# ---------------------------------------------------------------- the candidates API
async def test_accept_adds_the_term_and_resolves_the_suggestion(h):
    jid = seed(h)
    cand = (await edit(h, jid, 0, FIXED)).json()["candidates"][0]
    r = await h.client.post(f"/api/vocabulary/candidates/{cand['id']}/accept")
    assert r.status_code == 200, r.text
    term = r.json()["term"]
    assert term["term"] == "Nawaf Al-Harbi" and term["source"] == "learned"
    assert (await h.client.get("/api/vocabulary/candidates")).json()["count"] == 0
    # idempotent: the same id returns the same term
    again = await h.client.post(f"/api/vocabulary/candidates/{cand['id']}/accept")
    assert again.status_code == 200 and again.json()["term"]["id"] == term["id"]
    # the term is now sent with the prompt
    assert (await h.client.get("/api/vocabulary")).json()["terms"][0]["id"] == term["id"]
    assert (await h.client.post("/api/vocabulary/candidates/nope/accept")).status_code == 404
    assert (await h.client.post("/api/vocabulary/candidates/nope/dismiss")).status_code == 404


async def test_accepting_a_term_that_is_already_saved_is_a_duplicate(h):
    jid = seed(h)
    cand = (await edit(h, jid, 0, FIXED)).json()["candidates"][0]
    await h.client.post("/api/vocabulary", json={"term": "nawaf al-harbi"})   # saved meantime, other case
    r = await h.client.post(f"/api/vocabulary/candidates/{cand['id']}/accept")
    assert r.status_code == 409 and r.json()["code"] == "duplicate"
    assert (await h.client.get("/api/vocabulary/candidates")).json()["count"] == 0   # resolved either way
    assert len((await h.client.get("/api/vocabulary")).json()["terms"]) == 1          # never added twice


async def test_accept_all_and_the_cap(h):
    jid = seed(h)
    h.svc.vocabulary.learn(jid, 0, "call sax today", "call SABIC today", start=1.0)
    h.svc.vocabulary.learn(jid, 1, "mail godady now", "mail GoDaddy now", start=2.0)
    rows = (await candidates(h))["items"]
    assert len(rows) == 2 and rows[0]["term"] == "GoDaddy"        # newest first
    r = await h.client.post("/api/vocabulary/candidates/accept-all", json={"ids": [rows[0]["id"]]})
    assert r.status_code == 200, r.text
    assert r.json()["added"] == 1 and [t["term"] for t in r.json()["terms"]] == ["GoDaddy"]
    r = await h.client.post("/api/vocabulary/candidates/accept-all")
    assert r.json()["added"] == 1 and [t["term"] for t in r.json()["terms"]] == ["SABIC"]
    assert r.json()["skipped"] == []
    assert (await candidates(h))["count"] == 0
    assert {t["term"] for t in (await h.client.get("/api/vocabulary")).json()["terms"]} == {"GoDaddy", "SABIC"}
    # an explicit list is validated; an unknown id is skipped, never fatal
    body = (await h.client.post("/api/vocabulary/candidates/accept-all", json={"ids": ["x"]})).json()
    assert body["added"] == 0 and body["skipped"] == [{"id": "x", "why": "not found"}]
    assert (await h.client.post("/api/vocabulary/candidates/accept-all",
                                json={"ids": ["x"] * 21})).status_code == 422


async def test_accept_all_skips_rows_that_are_already_resolved(h):
    """Finding 7: an accepted/dismissed id is reported, not silently added again."""
    jid = seed(h)
    cand = (await edit(h, jid, 0, FIXED)).json()["candidates"][0]
    assert (await h.client.post(f"/api/vocabulary/candidates/{cand['id']}/accept")).status_code == 200
    body = (await h.client.post("/api/vocabulary/candidates/accept-all", json={"ids": [cand["id"]]})).json()
    assert body["added"] == 0 and body["terms"] == []
    assert body["skipped"] == [{"id": cand["id"], "why": "already resolved"}]
    assert len((await h.client.get("/api/vocabulary")).json()["terms"]) == 1
    # the same id twice in one request is one row, not an error
    jid2 = seed(h, [{"start": 1.0, "end": 2.0, "text": "mail godady now"}])
    other = (await edit(h, jid2, 0, "mail GoDaddy now")).json()["candidates"][0]
    body = (await h.client.post("/api/vocabulary/candidates/accept-all",
                                json={"ids": [other["id"], other["id"]]})).json()
    assert body["added"] == 1 and [t["term"] for t in body["terms"]] == ["GoDaddy"] and body["skipped"] == []


# ---------------------------------------------------------------- the clean-up goes stale
def renumber(transform=str.upper, fail_batches=()):
    state = {"calls": 0}

    async def generate(system, user, max_tokens=None, timeout=None):
        state["calls"] += 1
        if state["calls"] in fail_batches:
            from whisper_app.text_models import TextModelError
            raise TextModelError(502, "the text model stopped answering")
        out = []
        for line in user.splitlines():
            m = re.match(r"^\[(\d+)\] (.*)$", line)
            if m:
                out.append(f"[{m.group(1)}] {transform(m.group(2))}")
        return "\n".join(out)

    return generate, state


async def setup_model(h, monkeypatch, generate=None):
    r = await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen2.5-7b-instruct"})
    assert r.status_code == 200, r.text
    monkeypatch.setattr(h.svc.text_models, "generate", generate or renumber()[0])


async def run_cleanup(h, jid):
    assert (await h.client.post(f"/api/jobs/{jid}/cleanup")).status_code == 202
    return await h.svc.cleanup.wait(jid)


async def test_an_edit_marks_the_cleanup_stale_and_undo_clears_it(h, monkeypatch):
    jid = seed(h)
    await setup_model(h, monkeypatch)
    assert (await run_cleanup(h, jid))["cleanup"]["status"] == "done"
    assert "segments_cleaned" in (await h.client.get(f"/api/jobs/{jid}")).json()

    await edit(h, jid, 1, "Sami will send the invoice by Friday.")
    c = (await h.client.get(f"/api/jobs/{jid}/cleanup")).json()
    assert c["status"] == "stale" and c["stale"] is True and c["lines_edited"] == 1
    assert h.svc.store.row(jid)["cleanup_status"] == "stale"
    detail = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert detail["cleanup"]["stale"] is True and detail["cleanup"]["lines_edited"] == 1
    assert detail["cleanup"]["progress"] == 1.0                     # the copy is still there, just out of date
    items = (await h.client.get("/api/jobs")).json()["items"]       # the list carries it too (no N+1)
    assert items[0]["cleanup"]["status"] == "stale"

    await edit(h, jid, 1, SEGS[1]["text"])                          # Undo: back to what the copy was made from
    c = (await h.client.get(f"/api/jobs/{jid}/cleanup")).json()
    assert c["status"] == "done" and c["lines_edited"] == 0
    # the job's own column follows both ways too (finding 6)
    assert h.svc.store.row(jid)["cleanup_status"] == "done"

    await edit(h, jid, 1, "Sami will send the invoice by Friday.")  # stale again ...
    c = (await run_cleanup(h, jid))["cleanup"]                      # ... and a fresh clean-up resolves it
    assert c["status"] == "done" and c["lines_edited"] == 0
    cleaned = {s["idx"]: s["text"] for s in (await h.client.get(f"/api/jobs/{jid}")).json()["segments_cleaned"]}
    assert cleaned[1] == "SAMI WILL SEND THE INVOICE BY FRIDAY."


async def test_editing_two_lines_counts_two_and_one_undo_clears_one(h, monkeypatch):
    jid = seed(h)
    await setup_model(h, monkeypatch)
    assert (await run_cleanup(h, jid))["cleanup"]["status"] == "done"
    await edit(h, jid, 0, FIXED)
    await edit(h, jid, 1, "Sami will send the invoice by Friday.")
    c = (await h.client.get(f"/api/jobs/{jid}/cleanup")).json()
    assert c["lines_edited"] == 2
    await edit(h, jid, 1, SEGS[1]["text"])                          # one undo: the other line stays stale
    c = (await h.client.get(f"/api/jobs/{jid}/cleanup")).json()
    assert c["lines_edited"] == 1 and c["status"] == "stale"


async def test_an_edit_during_a_cleanup_leaves_it_stale(h, monkeypatch):
    jid = seed(h)
    await setup_model(h, monkeypatch)
    gate = asyncio.Event()
    calls = {"n": 0}

    async def slow(system, user, max_tokens=None, timeout=None):
        calls["n"] += 1
        await gate.wait()
        return "\n".join(f"[{m.group(1)}] {m.group(2)}" for m in
                         (re.match(r"^\[(\d+)\] (.*)$", line) for line in user.splitlines()) if m)

    monkeypatch.setattr(h.svc.text_models, "generate", slow)
    assert (await h.client.post(f"/api/jobs/{jid}/cleanup")).status_code == 202
    await asyncio.sleep(0.01)
    await edit(h, jid, 0, FIXED)                                     # lands while the copy is being made
    gate.set()
    job = await h.svc.cleanup.wait(jid)
    assert job["cleanup"]["status"] == "stale" and job["cleanup"]["lines_edited"] == 1
    assert calls["n"] == 1


async def test_a_failed_cleanup_keeps_the_previous_copy_and_its_stale_mark(h, monkeypatch):
    jid = seed(h)
    await setup_model(h, monkeypatch)
    assert (await run_cleanup(h, jid))["cleanup"]["status"] == "done"
    await edit(h, jid, 0, FIXED)

    async def broken(system, user, max_tokens=None, timeout=None):
        from whisper_app.text_models import TextModelError
        raise TextModelError(502, "down")

    monkeypatch.setattr(h.svc.text_models, "generate", broken)
    assert (await h.client.post(f"/api/jobs/{jid}/cleanup")).status_code == 202
    job = await h.svc.cleanup.wait(jid)
    assert job["cleanup"]["status"] == "failed" and job["cleanup"]["lines_edited"] == 1
    assert "segments_cleaned" in (await h.client.get(f"/api/jobs/{jid}")).json()   # the good copy stayed
