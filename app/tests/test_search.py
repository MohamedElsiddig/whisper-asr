"""P3.8 S3: word search — the FTS5 index, the mutation hooks, /api/search, status and reindex.

`segments` is WITHOUT ROWID, so the index is a standalone FTS5 table (`segments_fts`); these tests cover
what makes it trustworthy: every mutation point re-indexes, filtered lines are hidden unless asked for,
Arabic (with harakat) and prefixes match, and snippets can never carry transcript HTML.
"""
import asyncio
import json

import pytest

from whisper_app import retention
from whisper_app.search import SearchError, escape_query

SEGS = [{"start": 1.0, "end": 2.0, "text": "We start with the budget."},
        {"start": 2.0, "end": 3.0, "text": "Sami will send the numbers by Friday."}]


def seg(start, text, speaker=None, filtered=False, reason=None, end=None):
    return {"start": start, "end": end if end is not None else start + 1.0, "text": text, "speaker": speaker,
            "filtered": filtered, "filter_reason": reason}


def seed(h, filename="Call 1.webm", segs=SEGS, language="en", channels=1, index=True, created_at=None):
    """A finished job with stored segments (the runner is not involved, so the test picks the segments)."""
    jid = h.svc.store.create(filename=filename, source="record", size_bytes=1, audio_sec=100,
                             language_req=language, prompt="", audio_path="/nonexistent",
                             audio_mime="audio/webm", channels=channels)
    plan = {"you": [0, 16000 * 100], "others": [0, 16000 * 100]} if channels == 2 else [0, 16000 * 100]
    h.svc.store.reset_chunks(jid, plan, chunks_total=2 if channels == 2 else 1)
    rows = [dict(s, idx=i) for i, s in enumerate(segs)]
    if channels == 2:
        h.svc.store.merge_chunk(jid, rows, 2, 1.0, language, 0.99)
    else:
        h.svc.store.append_chunk(jid, rows, 1, 1.0, language, 0.99)
    h.svc.store.finish(jid)
    if created_at:
        h.svc.store.update(jid, created_at=created_at)
    if index:
        h.svc.search.index_job(jid)
    return jid


def fts_rows(h, job_id=None):
    if job_id:
        return h.svc.db.one("SELECT COUNT(*) AS n FROM segments_fts WHERE job_id=?", (job_id,))["n"]
    return h.svc.db.one("SELECT COUNT(*) AS n FROM segments_fts")["n"]


async def post(h, **body):
    return await h.client.post("/api/search", json=body)


# ---------------------------------------------------------------- the index itself
async def test_index_is_idempotent_and_follows_the_segments(h):
    jid = seed(h)
    assert fts_rows(h, jid) == 2
    h.svc.search.index_job(jid)                     # re-indexing replaces, never duplicates
    assert fts_rows(h, jid) == 2
    # the stored line changes (a re-run, a merge): the old text must leave the index
    h.svc.db.execute("UPDATE segments SET text=? WHERE job_id=? AND idx=0", ("Pricing is settled.", jid))
    h.svc.search.index_job(jid)
    assert (await post(h, q="budget")).json()["total"] == 0
    assert (await post(h, q="pricing")).json()["total"] == 1
    assert fts_rows(h, jid) == 2


async def test_delete_job_drops_its_rows(h):
    jid = seed(h)
    h.svc.search.delete_job(jid)
    assert fts_rows(h, jid) == 0
    h.svc.search.delete_job(jid)                    # idempotent
    assert fts_rows(h) == 0


async def test_arabic_with_diacritics(h):
    """unicode61 splits on combining marks, so harakat are stripped at index time: مُحَمَّد matches محمد."""
    jid = seed(h, filename="Arabic.m4a", language="ar",
               segs=[seg(1.0, "ناقشنا الـ مُحَمَّد في المُوَازَنَة مع الفريق")])
    for q in ("محمد", "مُحَمَّد", "الموازنة"):
        body = (await post(h, q=q)).json()
        assert body["total"] == 1, q
        assert "<mark>" in body["hits"][0]["snippet"], q
    # and the original text is untouched in `segments` (only the index copy is normalised)
    stored = h.svc.store.segments(jid)[0]["text"]
    assert "مُحَمَّد" in stored


async def test_prefix_matching_needs_two_characters(h):
    seed(h, segs=[seg(1.0, "The budget for Q4 is approved.")])
    for q in ("bu", "bud", "budget"):
        assert (await post(h, q=q)).json()["total"] == 1, q
    assert (await post(h, q="b")).status_code == 400
    assert (await post(h, q="a")).status_code == 400
    # a short word is dropped, the rest of the query still runs
    assert (await post(h, q="a budget")).json()["total"] == 1


def test_escape_query_quotes_every_operator():
    assert escape_query("budget OR -x NEAR(1)") == '"budget"* "OR"* "NEAR"*'
    assert escape_query('say "hello"') == '"say"* "hello"*'
    assert escape_query("café") == '"café"*'
    for bad in ("", "   ", "a b", "!!!"):
        with pytest.raises(SearchError) as e:
            escape_query(bad)
        assert e.value.status == 400


# ---------------------------------------------------------------- filtering
async def test_filtered_lines_are_hidden_unless_asked(h):
    jid = seed(h, segs=[seg(1.0, "We start with the budget."),
                        seg(2.0, "Thank you.", filtered=True, reason="filler")])
    body = (await post(h, q="thank")).json()
    assert body["total"] == 0 and body["hits"] == []
    body = (await post(h, q="thank", include_filtered=True)).json()
    assert body["total"] == 1 and body["hits"][0]["matched"] == 1
    # the hidden line is in the index all along (status counts every stored segment)
    assert (await h.client.get("/api/search/status")).json()["words"]["segments"] == 2


async def test_language_and_since_filters(h):
    en = seed(h, filename="en.m4a", language="en", segs=[seg(1.0, "the budget")],
              created_at="2026-10-20T10:00:00.000Z")
    ar = seed(h, filename="ar.m4a", language="ar", segs=[seg(1.0, "the budget")],
              created_at="2026-10-22T10:00:00.000Z")
    assert {x["job_id"] for x in (await post(h, q="budget")).json()["hits"]} == {en, ar}
    assert [x["job_id"] for x in (await post(h, q="budget", language="ar")).json()["hits"]] == [ar]
    assert [x["job_id"] for x in (await post(h, q="budget", since="2026-10-21T00:00:00.000Z")).json()["hits"]] == [ar]
    assert (await post(h, q="budget", since="nope")).status_code == 422
    assert (await post(h, q="budget", language="fr")).status_code == 422


# ---------------------------------------------------------------- results shape
async def test_best_three_snippets_and_matched_count(h):
    segs = [seg(1.0, "budget one"), seg(2.0, "budget two"), seg(3.0, "budget three"),
            seg(4.0, "budget four"), seg(5.0, "budget five")]
    jid = seed(h, segs=segs)
    hits = (await post(h, q="budget")).json()["hits"]
    assert len(hits) == 3 and {x["job_id"] for x in hits} == {jid}     # best 3, flat (the console groups them)
    assert {x["matched"] for x in hits} == {5}                         # ... while the count is the job's total
    assert len({x["start"] for x in hits}) == 3
    assert len({x["idx"] for x in hits}) == 3 and {x["idx"] for x in hits} <= set(range(5))   # stable dedupe key
    assert [x["score"] for x in hits] == sorted(x["score"] for x in hits)   # best first


async def test_recordings_are_newest_first_best_match_within(h):
    """Approved spec #35: recordings newest first; bm25 only orders the snippets inside a recording."""
    old = seed(h, filename="old.m4a", segs=[seg(i, "budget budget budget") for i in range(4)],
               created_at="2026-10-01T10:00:00.000Z")
    seed(h, filename="new.m4a", segs=[seg(1.0, "budget")], created_at="2026-10-22T10:00:00.000Z")
    hits = (await post(h, q="budget")).json()["hits"]
    assert [x["filename"] for x in hits] == ["new.m4a", "old.m4a", "old.m4a", "old.m4a"]
    old_hits = [x for x in hits if x["job_id"] == old]
    assert [x["score"] for x in old_hits] == sorted(x["score"] for x in old_hits)   # best first inside it


async def test_pagination_pages_recordings(h):
    for name in ("a.m4a", "b.m4a", "c.m4a"):
        seed(h, filename=name, segs=[seg(1.0, "budget")])
    first = (await post(h, q="budget", limit=2)).json()
    assert first["total"] == 3 and first["recordings"] == 3
    assert len(first["hits"]) == 2 and len({x["job_id"] for x in first["hits"]}) == 2
    assert first["next_cursor"]
    second = (await post(h, q="budget", limit=2, cursor=first["next_cursor"])).json()
    assert len(second["hits"]) == 1 and second["next_cursor"] is None
    assert (await post(h, q="budget", cursor="not-a-cursor")).status_code == 422
    assert (await post(h, q="budget", limit=51)).status_code == 422


async def test_job_id_restricts_the_search_to_one_recording(h):
    first = seed(h, filename="a.m4a", segs=[seg(1.0, "the budget line")])
    second = seed(h, filename="b.m4a", segs=[seg(1.0, "the budget line")])
    body = (await post(h, q="budget", job_id=first)).json()
    assert {x["job_id"] for x in body["hits"]} == {first}
    assert body["recordings"] == 1 and body["total"] == 1 and body["next_cursor"] is None
    assert second not in {x["job_id"] for x in body["hits"]}
    # the query and the filters still apply inside that recording
    assert (await post(h, q="budget", job_id=first, language="ar")).json()["hits"] == []
    # an unknown or deleted recording is an empty result, not an error (the UI may ask after a delete)
    empty = (await post(h, q="budget", job_id="nope")).json()
    assert empty["hits"] == [] and empty["total"] == 0 and empty["recordings"] == 0


async def test_per_recording_caps_snippets_and_keeps_the_counts(h):
    jid = seed(h, segs=[seg(float(i), f"budget {i}") for i in range(5)])
    body = (await post(h, q="budget")).json()
    assert len(body["hits"]) == 3 and body["total"] == 5        # default 3, count is the recording's total
    assert body["hits"][0]["matched"] == 5
    one = (await post(h, q="budget", per_recording=1)).json()
    assert len(one["hits"]) == 1 and one["total"] == 5 and one["hits"][0]["matched"] == 5
    # the "Show N more" call: one recording, every snippet, best first, counts unchanged
    full = (await post(h, q="budget", job_id=jid, per_recording=5)).json()
    assert len(full["hits"]) == 5 and full["total"] == 5 and full["recordings"] == 1
    assert {x["matched"] for x in full["hits"]} == {5}
    assert {x["idx"] for x in full["hits"]} == set(range(5))       # every segment once, dedupe-safe
    assert [x["score"] for x in full["hits"]] == sorted(x["score"] for x in full["hits"])
    # the cap applies to every recording of a page, not just the first
    seed(h, filename="other.m4a", segs=[seg(float(i), f"budget {i}") for i in range(4)])
    multi = (await post(h, q="budget", per_recording=4)).json()
    assert len(multi["hits"]) == 8 and multi["total"] == 9 and multi["recordings"] == 2
    # one response never builds more than MAX_HITS snippets (with job_id there is only one recording)
    assert (await post(h, q="budget", limit=50, per_recording=11)).status_code == 422
    assert (await post(h, q="budget", job_id=jid, per_recording=50)).status_code == 200
    for bad in ({"per_recording": 0}, {"per_recording": 51}, {"per_recording": "many"}, {"job_id": "x" * 65}):
        assert (await post(h, q="budget", **bad)).status_code == 422, bad


async def test_snippets_escape_html_and_only_add_marks(h):
    seed(h, segs=[seg(1.0, '<b>budget</b> & "quoted" <script>x</script>')])
    snippet = (await post(h, q="budget")).json()["hits"][0]["snippet"]
    assert "<mark>budget</mark>" in snippet
    assert "&lt;b&gt;" in snippet and "&lt;script&gt;" in snippet and "&amp;" in snippet
    assert "<b>" not in snippet and "<script>" not in snippet and '"' in snippet


async def test_empty_query_and_unknown_mode(h):
    assert (await post(h, q="")).status_code == 400
    assert (await post(h, q="   ")).status_code == 400
    r = await post(h, q="budget", mode="nonsense")
    assert r.status_code == 422 and "words or meaning" in r.json()["error"]
    # P3.8 S7: "meaning" is a real mode now, and answers word hits + the reason the index is unusable
    r = await post(h, q="budget", mode="meaning")
    assert r.status_code == 200 and r.json()["semantic"] == {"used": False, "reason": "off"}
    assert (await post(h, q="x" * 201)).status_code == 422


async def test_status_and_reindex(h):
    seed(h)
    body = (await h.client.get("/api/search/status")).json()
    assert body["words"]["jobs"] == 1 and body["words"]["segments"] == 2
    assert body["words"]["indexed_at"]
    meaning = body["meaning"]                      # P3.8 S7: off by default, and honest about it
    assert meaning["enabled"] is False and meaning["state"] == "none"
    assert meaning["jobs"] == 0 and meaning["chunks"] == 0 and meaning["building"] is None
    r = await h.client.post("/api/search/reindex")
    assert r.status_code == 202 and isinstance(r.json()["started"], bool)


# ---------------------------------------------------------------- hooks
async def test_runner_completion_indexes_the_job(h, wav):
    job = await h.wait_status((await h.upload(wav))["id"])
    if h.svc._index_tasks:                       # the index write runs off the loop (a tracked task)
        await asyncio.gather(*list(h.svc._index_tasks))
    body = (await post(h, q="GoDaddy")).json()
    assert body["total"] >= 1
    assert body["hits"][0]["job_id"] == job["id"]


async def test_completion_indexes_off_the_event_loop(h):
    jid = seed(h, index=False)
    h.svc._job_complete(jid)                     # variants first, then a thread: nothing written synchronously
    assert fts_rows(h, jid) == 0
    await asyncio.gather(*list(h.svc._index_tasks))
    assert fts_rows(h, jid) == 2


async def test_a_failed_completion_index_never_escapes(h, monkeypatch):
    jid = seed(h, index=False)

    def boom(_job_id):
        raise RuntimeError("disk full")

    monkeypatch.setattr(h.svc.search, "index_job", boom)
    h.svc._job_complete(jid)                     # returns normally, like a completion must
    await asyncio.gather(*list(h.svc._index_tasks), return_exceptions=True)
    assert h.svc._index_tasks == set()           # the done callback retrieved and logged the error


async def test_reindex_while_the_boot_backfill_runs_is_queued(h):
    boot = next(t for t in h.svc._tasks if t.get_name() == "search-backfill")
    await boot
    await asyncio.sleep(0)                       # let the boot task's done callback run
    h.svc.search._running = True                 # the boot backfill is indexing
    assert h.svc.start_search_reindex() is True
    assert h.svc._search_reindex_pending is True and h.svc.search_task is None
    h.svc.search._running = False
    h.svc._search_boot_done(None)                # the boot task finished: the queued rebuild starts
    assert h.svc._search_reindex_pending is False and h.svc.search_task is not None
    await h.svc.search_task


async def test_refilter_reindexes_the_flags(h):
    jid = seed(h, channels=2, segs=[seg(0.0, "Thank you.", "you", end=240.0),
                                    seg(10.0, "We will ship it.", "others")])
    assert (await post(h, q="thank")).json()["total"] == 1
    r = await h.client.post(f"/api/jobs/{jid}/refilter")
    assert r.status_code == 200 and r.json()["after"]["filtered"] == 1
    assert (await post(h, q="thank")).json()["total"] == 0                 # now hidden by the filler rule
    assert (await post(h, q="thank", include_filtered=True)).json()["total"] == 1
    assert (await post(h, q="ship")).json()["total"] == 1


async def test_variant_swap_reindexes_the_main_transcript(h):
    jid = seed(h, segs=[seg(1.0, "old words only")])
    variant = [{"idx": 0, "start": 1.0, "end": 2.0, "text": "the new budget line", "speaker": None,
                "filtered": False}]
    h.svc.db.execute(
        "INSERT INTO variants(job_id, model, segments, language, audio_sec, processing_sec, speed_x, transcribed_by,"
        " worker_label, source, is_original, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,0,?)",
        (jid, "large-v3", json.dumps(variant), "en", 100, 1.0, 100.0, "large-v3", "This Mac", "compare",
         "2026-10-23T00:00:00.000Z"))
    r = await h.client.post(f"/api/jobs/{jid}/variants/large-v3/use")
    assert r.status_code == 200, r.text
    assert (await post(h, q="budget")).json()["total"] == 1
    assert (await post(h, q="old")).json()["total"] == 0


async def test_a_compare_run_leaves_no_rows_behind(h):
    parent = seed(h, filename="parent.m4a", segs=[seg(1.0, "the budget line")])
    run = h.svc.store.create(filename="parent.m4a", source="compare", size_bytes=1, audio_sec=100,
                             language_req="en", prompt="", audio_path="/nonexistent", audio_mime="audio/webm",
                             parent_id=parent, model_req="large-v3")
    h.svc.store.append_chunk(run, [{"idx": 0, "start": 1.0, "end": 2.0, "text": "the budget line"}], 1, 1.0, "en", 1)
    h.svc.store.finish(run)
    h.svc.search.index_job(run)
    assert fts_rows(h, run) == 1
    h.svc.variants.on_complete(run)                  # folds the run into a variant and removes the job
    assert h.svc.store.row(run) is None
    assert fts_rows(h, run) == 0 and fts_rows(h, parent) == 1


async def test_delete_and_retention_clear_the_index(h):
    jid = seed(h)
    assert h.svc.delete(jid) is True
    assert fts_rows(h) == 0

    old = seed(h, filename="old.m4a", created_at="2000-01-01T00:00:00.000Z")
    h.svc.store.update(old, finished_at="2000-01-01T00:00:00.000Z")
    assert fts_rows(h, old) == 2
    windows = {"audio_retention_days": None, "transcript_retention_days": 7, "document_retention_days": None}
    retention.sweep(h.svc.store, windows, data_dir=h.svc.settings.data_dir, delete_job=h.svc.delete,
                    publish=h.svc.runner.publish)
    assert h.svc.store.row(old) is None and fts_rows(h) == 0


async def test_boot_backfill_indexes_what_is_missing_or_stale(h):
    # the boot task exists (never awaited by startup) ...
    boot = next(t for t in h.svc._tasks if t.get_name() == "search-backfill")
    await boot                                   # let it finish before the explicit run
    # ... and picks up a finished job that was never indexed, or whose index is behind
    missing = seed(h, filename="missing.m4a", index=False)
    stale = seed(h, filename="stale.m4a", index=False)
    h.svc.store.update(stale, search_indexed_at="2000-01-01T00:00:00.000Z")
    assert (await post(h, q="budget")).json()["total"] == 0
    assert await h.svc.search.backfill() == 2
    assert (await post(h, q="budget")).json()["recordings"] == 2
    assert fts_rows(h, missing) == 2 and fts_rows(h, stale) == 2
    # a second run has nothing to do
    assert await h.svc.search.backfill() == 0
    # orphans (a delete that bypassed the hooks) are purged
    h.svc.db.execute("INSERT INTO segments_fts(text, job_id, idx, start, speaker, filtered)"
                     " VALUES('budget','gone',0,0,NULL,0)")
    assert await h.svc.search.backfill() == 0
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM segments_fts WHERE job_id='gone'")["n"] == 0
