"""change 43 (P8 · clear all history): the engine and its three routes (design #43, checklist §12-15).

The fixtures are the app's own: two real uploads through the fake worker, a document folder written by hand
(as `test_retention.py` does), and a fake embedding row so the meaning index has something to empty — the
model is never loaded and nothing reaches the network.
"""
import asyncio
import contextlib
import os
import threading
import time

import pytest

from whisper_app.embeddings import DEFAULT_MODEL as EMBED_MODEL

ZERO = {"recordings": 0, "transcripts": 0, "documents": 0}
CLEARING = "history is being cleared — try again in a moment"


@contextlib.contextmanager
def _gate_unlink(monkeypatch, delay: float | None = None):
    """Hold the clearing thread at its first unlink (or slow every unlink by `delay`) so a test can look at a
    run that is genuinely in progress. Yields (started, release); the context always releases."""
    started, release = threading.Event(), threading.Event()
    real = os.unlink

    def gated(path, *args, **kwargs):
        started.set()
        if delay is None:
            release.wait(10)
        else:
            time.sleep(delay)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", gated)
    try:
        yield started, release
    finally:
        release.set()


async def _done_job(h, wav):
    """A real upload transcribed by the fake worker (2 kept segments, audio kept for 7 days)."""
    return await h.wait_status((await h.upload(wav))["id"])


def _doc(h, job_id, name="srs.html", body="<p>x</p>"):
    """One generated-document file in the job's folder under /data/docs."""
    folder = os.path.join(h.svc.settings.data_dir, "docs", job_id)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(body)
    return path


def _embedding(h, job_id):
    """A paragraph row of the shape EmbeddingIndex writes (384 floats, L2-normalised), without a model."""
    h.svc.db.execute('INSERT INTO embeddings(job_id, chunk, idx, start, "end", text, model, dim, vec)'
                     " VALUES(?,?,?,?,?,?,?,?,?)",
                     (job_id, 0, 0, 0.0, 1.0, "a paragraph", EMBED_MODEL, 384, b"\x00\x00\x80?" * 384))


async def _clear(h):
    """POST the confirmed clear, await the background run, return (202 body, final status)."""
    r = await h.client.post("/api/history/clear", json={"confirm": True})
    assert r.status_code == 202, r.text
    await asyncio.wait_for(h.svc.history.wait(), 20)
    return r.json(), (await h.client.get("/api/history/clear")).json()


# ---------------------------------------------------------------- 1. the summary
async def test_summary_reports_jobs_recordings_transcripts_documents_and_bytes(h, wav):
    a = await _done_job(h, wav)
    b = await _done_job(h, wav)
    # job A keeps exactly two segments, job B none: `transcripts` counts a job with at least one segment
    h.svc.db.execute("DELETE FROM segments WHERE job_id=? AND idx>1", (a["id"],))
    h.svc.db.execute("DELETE FROM segments WHERE job_id=?", (b["id"],))
    assert len(h.svc.store.segments(a["id"], include_filtered=True)) == 2
    # job B's audio is already gone (what retention does), so `recordings` counts one
    audio_b = h.svc.store.row(b["id"])["audio_path"]
    os.remove(audio_b)
    h.svc.store.update(b["id"], audio_available=0)
    doc = _doc(h, a["id"])
    audio_bytes = os.path.getsize(h.svc.store.row(a["id"])["audio_path"])

    s = (await h.client.get("/api/history/summary")).json()
    assert set(s) == {"jobs", "recordings", "transcripts", "documents", "bytes", "notes"}
    assert s["jobs"] == 2
    assert s["recordings"] == 1
    assert s["transcripts"] == 1
    assert s["documents"] == 1
    assert s["bytes"] == audio_bytes + os.path.getsize(doc)


# ---------------------------------------------------------------- 2. the confirm shape
async def test_clear_needs_confirm_and_refuses_a_wrong_body(h):
    idle = (await h.client.get("/api/history/clear")).json()
    assert idle == {"state": "idle", "done": 0, "total": 0, "per_kind": ZERO, "bytes_freed": 0,
                    "error": None, "started_at": None, "finished_at": None}

    for kwargs in ({}, {"json": {}}, {"json": {"confirm": False}}):
        r = await h.client.post("/api/history/clear", **kwargs)
        assert r.status_code == 400, r.text
        body = r.json()
        assert body["error"] == body["detail"] and "confirm" in body["error"]
    # an unknown field or a non-boolean confirm is a shape error, never a delete
    assert (await h.client.post("/api/history/clear", json={"confirmed": True})).status_code == 422
    assert (await h.client.post("/api/history/clear", json={"confirm": "maybe"})).status_code == 422
    assert h.svc.history.status()["state"] == "idle"


async def test_clear_refuses_a_cross_origin_post(h):
    """Reuses host_api.check_origin: only same-origin (or no Origin: curl, tests) may act."""
    r = await h.client.post("/api/history/clear", json={"confirm": True},
                            headers={"origin": "http://evil.example"})
    assert r.status_code == 403
    assert h.svc.history.status()["state"] == "idle"


@pytest.mark.parametrize("confirm", ["yes", "true", "1", "on", "y", 1, 1.0, [], {}])
async def test_clear_refuses_every_loose_confirm_value(h, wav, confirm):
    """Only the JSON literal `true` confirms (StrictBool): a typed string is a 422 and deletes nothing."""
    job = await _done_job(h, wav)
    r = await h.client.post("/api/history/clear", json={"confirm": confirm})
    assert r.status_code == 422, r.text
    assert h.svc.history.status()["state"] == "idle"
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM jobs")["n"] == 1
    assert os.path.exists(h.svc.store.row(job["id"])["audio_path"])


async def test_clear_accepts_the_json_literal_true(h, wav):
    await _done_job(h, wav)
    r = await h.client.post("/api/history/clear", json={"confirm": True})
    assert r.status_code == 202, r.text
    await asyncio.wait_for(h.svc.history.wait(), 20)
    assert (await h.client.get("/api/history/clear")).json()["state"] == "done"


# ---------------------------------------------------------------- 3. while work is in flight
async def test_clear_refuses_while_a_job_runs_and_names_the_count(h):
    uploads = h.svc.uploads
    audio = os.path.join(uploads, "busy.wav")
    with open(audio, "wb") as f:
        f.write(b"RIFF")
    h.svc.store.create(filename="busy.wav", source="upload", size_bytes=4, audio_sec=1, language_req="ar",
                       prompt="", audio_path=audio, audio_mime="audio/wav", status="running")
    r = await h.client.post("/api/history/clear", json={"confirm": True})
    assert r.status_code == 409, r.text
    body = r.json()
    assert body["running_jobs"] == 1
    assert body["error"] == body["detail"]
    assert h.svc.history.status()["state"] == "idle"      # nothing was started, nothing was deleted
    assert os.path.exists(audio)


async def test_a_second_clear_is_refused_while_one_runs(h, wav, monkeypatch):
    await _done_job(h, wav)
    with _gate_unlink(monkeypatch) as (started, _release):
        assert (await h.client.post("/api/history/clear", json={"confirm": True})).status_code == 202
        assert await asyncio.to_thread(started.wait, 5)
        r = await h.client.post("/api/history/clear", json={"confirm": True})
        assert r.status_code == 409 and "running_jobs" not in r.json()
    await asyncio.wait_for(h.svc.history.wait(), 20)


async def test_new_jobs_are_refused_with_503_while_the_clear_runs(h, wav, monkeypatch):
    """W4b: another tab or a /v1 client must not slip a job into an archive that is being emptied."""
    await _done_job(h, wav)
    with _gate_unlink(monkeypatch) as (started, _release):
        assert (await h.client.post("/api/history/clear", json={"confirm": True})).status_code == 202
        assert await asyncio.to_thread(started.wait, 5)
        assert h.svc.history.status()["state"] == "running"

        with open(wav, "rb") as f:                       # POST /api/jobs
            r = await h.client.post("/api/jobs", files={"file": ("late.wav", f, "audio/wav")})
        assert r.status_code == 503, r.text
        assert r.json()["error"] == r.json()["detail"] == CLEARING

        r = await h.client.post("/api/jobs/from-url", json={"url": "https://example.com/talk"})
        assert r.status_code == 503 and r.json()["error"] == CLEARING

        with open(wav, "rb") as f:                       # /v1 and /openai/v1 audio routes
            r = await h.client.post("/v1/audio/transcriptions",
                                    files={"file": ("late.wav", f, "audio/wav")}, data={"model": "whisper-1"})
        assert r.status_code == 503, r.text
        assert CLEARING in r.text
        with open(wav, "rb") as f:
            r = await h.client.post("/openai/v1/audio/translations",
                                    files={"file": ("late.wav", f, "audio/wav")}, data={"model": "whisper-1"})
        assert r.status_code == 503, r.text
    await asyncio.wait_for(h.svc.history.wait(), 20)

    # nothing was accepted, and no half-received upload was left in the folder the clear had just emptied
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM jobs")["n"] == 0
    assert os.listdir(h.svc.uploads) == []


async def test_a_job_accepted_during_the_clear_stops_it_before_the_job_rows_go(h, wav, monkeypatch):
    """W4a: a request that passed the 503 check just before the clear started is not deleted underneath the
    runner — the run stops as failed and keeps the job."""
    first = await _done_job(h, wav)
    with _gate_unlink(monkeypatch) as (started, _release):
        assert (await h.client.post("/api/history/clear", json={"confirm": True})).status_code == 202
        assert await asyncio.to_thread(started.wait, 5)
        # the race the API guard cannot close: the insert lands after the 202
        late_audio = os.path.join(h.svc.uploads, "late.wav")
        with open(late_audio, "wb") as f:
            f.write(b"RIFF")
        late = h.svc.store.create(filename="late.wav", source="upload", size_bytes=4, audio_sec=1,
                                  language_req="ar", prompt="", audio_path=late_audio, audio_mime="audio/wav",
                                  status="queued")
    await asyncio.wait_for(h.svc.history.wait(), 20)

    st = (await h.client.get("/api/history/clear")).json()
    assert st["state"] == "failed"
    assert "accepted while the history was being cleared" in st["error"]
    assert h.svc.store.row(late) is not None and os.path.exists(late_audio)   # never deleted mid-transcription
    assert h.svc.store.row(first["id"]) is not None                           # the row phase never ran
    assert not os.path.exists(h.svc.store.row(first["id"])["audio_path"])     # the audio phase did
    assert st["per_kind"]["transcripts"] == 1                                 # what it did delete is still reported
    assert 0 < st["done"] <= st["total"]


async def test_a_running_job_keeps_its_transcript_when_the_clear_stops(h, wav, monkeypatch):
    """F1: a job accepted mid-clear keeps its row *and* its segments — no hole in a transcript being written.

    The insert happens right before the transcript step (the reviewer's repro: a `running` job with one segment
    lands 120 ms into the run). One rule must cover every destructive step, so its audio is kept too.
    """
    old = await _done_job(h, wav)
    history = h.svc.history
    original = history._delete_transcripts
    late: dict = {}

    def transcripts_with_a_late_running_job():
        audio = os.path.join(h.svc.uploads, "late.wav")
        with open(audio, "wb") as f:
            f.write(b"RIFF")
        late["id"] = h.svc.store.create(filename="late.wav", source="upload", size_bytes=4, audio_sec=1,
                                        language_req="ar", prompt="", audio_path=audio,
                                        audio_mime="audio/wav", status="running")
        h.svc.store.append_chunk(late["id"], [{"idx": 0, "start": 0.0, "end": 1.0, "text": "still writing",
                                               "filtered": False}], 1, 0.1, "ar", 0.5)
        h.svc.db.execute("INSERT INTO segment_edits(job_id, idx, before, after, at) VALUES(?,?,?,?,?)",
                         (late["id"], 0, "still writng", "still writing", "2026-10-24T12:00:00.000Z"))
        late["audio"] = audio
        original()

    monkeypatch.setattr(history, "_delete_transcripts", transcripts_with_a_late_running_job)
    _body, st = await _clear(h)

    assert st["state"] == "failed"
    assert "accepted while the history was being cleared" in st["error"]
    assert st["per_kind"]["transcripts"] == 1                 # the old transcript went, the live one did not
    # the live job: row, segment, its saved edit and its audio all survive together
    assert h.svc.store.row(late["id"]) is not None
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM segments WHERE job_id=?", (late["id"],))["n"] == 1
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM segment_edits WHERE job_id=?", (late["id"],))["n"] == 1
    assert os.path.exists(late["audio"])
    # the old job's transcript is gone, but its row is still there (the run stopped before the row phase)
    assert h.svc.store.row(old["id"]) is not None
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM segments WHERE job_id=?", (old["id"],))["n"] == 0


# ---------------------------------------------------------------- 4. a successful clear
async def test_clear_deletes_history_and_both_indexes(h, wav):
    a = await _done_job(h, wav)
    b = await _done_job(h, wav)
    doc = _doc(h, a["id"])
    _embedding(h, a["id"])
    audio = {j["id"]: h.svc.store.row(j["id"])["audio_path"] for j in (a, b)}
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM segments_fts")["n"] > 0     # the completion hook indexed them

    queue = h.svc.broker.subscribe()
    body, st = await _clear(h)
    events = []
    while not queue.empty():
        events.append(queue.get_nowait())
    assert any(e.startswith("event: history\n") and '"state": "done"' in e for e in events)

    assert body["started"] is True
    assert body["summary"]["jobs"] == 2 and body["summary"]["recordings"] == 2
    assert st["state"] == "done" and st["error"] is None
    assert st["per_kind"] == {"recordings": 2, "transcripts": 2, "documents": 1}
    assert st["done"] == st["total"] == 5
    assert st["bytes_freed"] > 0 and st["started_at"] and st["finished_at"]

    # the rows are gone — and so is everything that belonged to them
    for table in ("jobs", "segments", "segment_edits", "vocab_candidates", "segments_fts", "embeddings",
                  "cleanups", "variants"):
        assert h.svc.db.one(f"SELECT COUNT(*) AS n FROM {table}")["n"] == 0, table
    # the files are gone, the folders the app owns stay
    assert not any(os.path.exists(p) for p in audio.values())
    assert not os.path.exists(doc)
    assert os.path.isdir(os.path.join(h.svc.settings.data_dir, "docs"))
    assert os.listdir(os.path.join(h.svc.settings.data_dir, "docs")) == []
    assert os.listdir(h.svc.uploads) == []
    assert os.path.isdir(h.svc.settings.data_dir) and os.path.exists(h.svc.settings.db_path)

    # the API answers the empty archive
    assert (await h.client.get("/api/jobs")).json() == {"items": [], "next_cursor": None}
    assert (await h.client.get("/api/search/status")).json()["words"]["segments"] == 0


async def test_a_documents_only_clear_holds_the_last_unit_and_finishes(h):
    """No jobs at all: the documents are the whole count, so the 100 % hold-back has to work on its own."""
    for i in range(3):
        _doc(h, f"job{i}", name=f"d{i}.html")

    body, st = await _clear(h)
    assert body["summary"]["jobs"] == 0 and body["summary"]["documents"] == 3
    assert body["summary"]["bytes"] > 0
    assert st["state"] == "done"
    assert st["per_kind"] == {"recordings": 0, "transcripts": 0, "documents": 3}
    assert st["done"] == st["total"] == 3
    assert os.listdir(os.path.join(h.svc.settings.data_dir, "docs")) == []


# ---------------------------------------------------------------- 5. what a clear keeps
async def test_clear_keeps_workers_settings_vocabulary_providers_and_prompts(h, wav):
    await _done_job(h, wav)
    assert (await h.client.put("/api/settings", json={"default_language": "en"})).status_code == 200
    assert (await h.client.post("/api/vocabulary", json={"term": "Mohamed"})).status_code == 201
    assert (await h.client.post("/api/providers", json={"kind": "openai_compatible", "label": "local",
                                                        "base_url": "http://127.0.0.1:1234/v1",
                                                        "model": "m"})).status_code == 201
    assert (await h.client.put("/api/prompts/srs", json={"text": "Write the SRS."})).status_code == 200
    h.svc.auth.set_password("test-password-123")
    workers = h.svc.db.one("SELECT COUNT(*) AS n FROM workers")["n"]
    assert workers >= 1

    body, st = await _clear(h)
    assert st["state"] == "done"

    assert (await h.client.get("/api/settings")).json()["default_language"] == "en"
    assert [t["term"] for t in (await h.client.get("/api/vocabulary")).json()["terms"]] == ["Mohamed"]
    assert [p["label"] for p in (await h.client.get("/api/providers")).json()] == ["local"]
    prompts = {p["kind"]: p for p in (await h.client.get("/api/prompts")).json()}
    assert prompts["srs"]["text"] == "Write the SRS."
    assert (await h.client.get("/api/prompts/srs/versions")).json()          # the version history too
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM workers")["n"] == workers
    assert h.svc.auth.password_set is True
    # the meaning model cache is not part of the archive (only the baked files exist to check here)
    assert (await h.client.get("/api/index/status")).json()["chunks"] == 0


# ---------------------------------------------------------------- 6. idempotent
async def test_a_second_clear_deletes_nothing_and_still_reports_done(h, wav):
    await _done_job(h, wav)
    _first_body, first = await _clear(h)
    assert first["state"] == "done" and first["total"] == 2        # one recording + one transcript

    body, second = await _clear(h)
    assert body["started"] is True
    assert body["summary"] == {"jobs": 0, "recordings": 0, "transcripts": 0, "documents": 0, "bytes": 0, "notes": 0}
    assert second["state"] == "done"
    assert second["done"] == 0 and second["total"] == 0 and second["per_kind"] == ZERO
    assert second["bytes_freed"] == 0 and second["error"] is None


# ---------------------------------------------------------------- 7. a failure stops the run
async def test_a_failed_delete_stops_the_run_names_the_path_and_keeps_the_counts(h, wav, monkeypatch):
    a = await _done_job(h, wav)
    b = await _done_job(h, wav)
    _doc(h, a["id"])
    target = h.svc.store.row(a["id"])["audio_path"]
    real = os.unlink

    def failing(path, *args, **kwargs):
        if os.fspath(path) == target:
            raise PermissionError(13, "Permission denied")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "unlink", failing)
    _body, st = await _clear(h)

    assert st["state"] == "failed"
    assert target in st["error"] and "Permission denied" in st["error"]
    assert 0 < st["done"] < st["total"]                       # the partial result is kept, never 100 %
    assert st["per_kind"]["documents"] == 1 and st["per_kind"]["transcripts"] == 2
    assert st["per_kind"]["recordings"] == 0                  # the audio phase stopped at the first file
    assert os.path.exists(target)                             # the run never claims a file it did not delete
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM jobs")["n"] == 2     # rows wait for a successful retry
    # a follow-up GET still answers and the summary still works (no 500 anywhere)
    assert (await h.client.get("/api/history/summary")).json()["jobs"] == 2


async def test_a_failed_clear_reports_the_batch_it_already_deleted(h, wav):
    """W2: 5 documents, one made undeletable — the run must publish the 4 it removed, not 0.

    The undeletable one is a real permission failure (the folder has no write bit), the same shape as a
    root-owned folder in the owner's data directory.
    """
    job = await _done_job(h, wav)
    for i in range(4):
        _doc(h, job["id"], name=f"d{i}.html")
    locked = os.path.join(h.svc.settings.data_dir, "docs", "zz-locked")
    os.makedirs(locked)
    blocked = os.path.join(locked, "srs.html")
    with open(blocked, "w", encoding="utf-8") as f:
        f.write("<p>locked</p>")
    os.chmod(locked, 0o500)                                   # read + traverse, no write: unlink is EACCES
    try:
        _body, st = await _clear(h)
    finally:
        os.chmod(locked, 0o700)
    assert st["state"] == "failed"
    assert blocked in st["error"]
    assert st["per_kind"]["documents"] == 4                   # the four that really went
    assert st["done"] >= 4 and st["done"] < st["total"]
    assert st["bytes_freed"] > 0
    assert not [n for n in os.listdir(os.path.join(h.svc.settings.data_dir, "docs", job["id"]))]
    assert os.path.exists(blocked)


# ---------------------------------------------------------------- 8. the app stays responsive
async def test_summary_and_health_answer_while_a_clear_runs(h, wav, monkeypatch):
    a = await _done_job(h, wav)
    b = await _done_job(h, wav)
    with _gate_unlink(monkeypatch) as (started, _release):
        assert (await h.client.post("/api/history/clear", json={"confirm": True})).status_code == 202
        assert await asyncio.to_thread(started.wait, 5)
        assert h.svc.history.status()["state"] == "running"
        s = (await h.client.get("/api/history/summary")).json()
        assert s["jobs"] == 2 and s["recordings"] == 2        # still there: the audio phase is what is running
        assert (await h.client.get("/api/health")).status_code == 200
        running = (await h.client.get("/api/history/clear")).json()
        assert running["state"] == "running" and running["done"] < running["total"]
    await asyncio.wait_for(h.svc.history.wait(), 20)
    assert (await h.client.get("/api/history/clear")).json()["state"] == "done"


async def test_published_counts_only_ever_go_up(h, wav, monkeypatch):
    """The 100 % hold-back happens in the batch, so no published number (done or a per-kind count) drops."""
    await _done_job(h, wav)
    await _done_job(h, wav)
    samples = []
    with _gate_unlink(monkeypatch, delay=0.01) as (_started, _release):
        assert (await h.client.post("/api/history/clear", json={"confirm": True})).status_code == 202
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            st = h.svc.history.status()
            samples.append(st)
            if st["state"] != "running":
                break
            await asyncio.sleep(0.001)
    samples.append((await h.client.get("/api/history/clear")).json())
    assert samples[-1]["state"] == "done"
    for prev, cur in zip(samples, samples[1:]):
        assert cur["done"] >= prev["done"]
        for kind in ("recordings", "transcripts", "documents"):
            assert cur["per_kind"][kind] >= prev["per_kind"][kind], kind
        if prev["state"] == "running" and prev["total"]:
            assert prev["done"] < prev["total"]            # never 100 % before both indexes are empty
    assert samples[-1]["done"] == samples[-1]["total"] == 4


# ---------------------------------------------------------------- 9. the owner's own files
async def test_a_symlink_in_uploads_is_removed_as_a_link_never_its_target(h):
    """S3: a link to /output survives as an entry nobody deletes — it must go, and its target must stay."""
    out_dir = h.svc.settings.output_dir
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, "keepme.txt")
    with open(target, "w", encoding="utf-8") as f:
        f.write("keep me")
    link = os.path.join(h.svc.uploads, "sneaky.wav")
    os.symlink(target, link)

    before = (await h.client.get("/api/history/summary")).json()["bytes"]
    assert before == os.lstat(link).st_size        # the link entry, never the target's bytes

    _body, st = await _clear(h)
    assert st["state"] == "done"
    assert not os.path.lexists(link)               # the link is gone
    assert os.path.isfile(target)                  # the file it pointed at is untouched
    with open(target, encoding="utf-8") as f:
        assert f.read() == "keep me"
    after = (await h.client.get("/api/history/summary")).json()
    assert after["bytes"] == 0 and after["documents"] == 0


async def test_clear_never_touches_the_output_dir_or_a_path_outside_data(h, wav):
    await _done_job(h, wav)
    out_dir = h.svc.settings.output_dir
    os.makedirs(out_dir, exist_ok=True)
    kept = os.path.join(out_dir, "whisper-asr-export.txt")
    with open(kept, "w", encoding="utf-8") as f:
        f.write("the owner's own file")
    # a job whose audio_path points outside DATA_DIR (an MCP-style source): the clear must leave it alone
    outside = os.path.join(out_dir, "source.wav")
    with open(outside, "wb") as f:
        f.write(b"RIFF")
    h.svc.store.create(filename="source.wav", source="mcp", size_bytes=4, audio_sec=1, language_req="ar",
                       prompt="", audio_path=outside, audio_mime="audio/wav", status="done")

    _body, st = await _clear(h)
    assert st["state"] == "done"
    assert os.path.exists(kept) and os.path.exists(outside)
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM jobs")["n"] == 0
    # a refused path is not a deleted recording: it is out of the denominator *and* out of the count, so the
    # run reports every item it could delete and nothing it could not
    assert st["per_kind"]["recordings"] == 1
    assert st["done"] == st["total"]
