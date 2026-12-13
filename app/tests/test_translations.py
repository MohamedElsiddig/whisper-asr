"""P8: `/v1/audio/translations` (+ `/openai/v1/…`) — Whisper's translate task, speech in any language -> English.

Covers the endpoint (both prefixes, every response format, the error shapes) and that the task reaches the job
row and both worker clients. The transcription path must be untouched: its requests and responses stay identical.
Owner 29 Oct: /v1 translations transcribe first, then a text model, then Whisper Large-v3. This harness has no
text model, so these endpoint tests run through the Large-v3 backup; test_translate_model.py covers the order.
"""
import json

import httpx
import pytest

from whisper_app.jobs import TASK_TRANSCRIBE, TASK_TRANSLATE
from whisper_app.rules import ARABIC_LEAD_IN, prepare_prompt
from whisper_app.worker_client import OpenAICompatWorker, WorkerClient

from test_workers import FakeSTT, add_remote


@pytest.fixture
def stt():
    return FakeSTT()


@pytest.fixture
async def hw(make_harness, stt):
    """A harness whose worker client is the fake OpenAI-compatible server (for the remote-worker paths)."""
    return await make_harness(worker_transport=httpx.MockTransport(stt))


async def _translate(h, wav, prefix="/v1", **data):
    with open(wav, "rb") as f:
        return await h.client.post(f"{prefix}/audio/translations", files={"file": ("a.wav", f, "audio/wav")},
                                   data={"model": "whisper-1", **data})


# ------------------------------------------------------------------ the endpoint
@pytest.mark.parametrize("prefix", ["/v1", "/openai/v1"])
async def test_translations_json_on_both_prefixes(h, wav, prefix):
    h.whisper_engine()
    r = await _translate(h, wav, prefix)
    # Owner 29 Oct: no text model is set up in this harness, so Whisper Large-v3 translated (the backup) and says so
    assert r.status_code == 200 and r.json() == {
        "text": "مرحبا access to GoDaddy", "served_by_note": "translated by Whisper large-v3"}
    job = (await h.client.get("/api/jobs")).json()["items"][0]
    assert job["task"] == "translate" and job["source"] == "api" and job["model"] == "large-v3"
    assert h.worker.calls[-1]["task"] == "translate"          # the native client was asked to translate


async def test_translations_formats_and_verbose_shape(h, wav):
    h.whisper_engine()
    r = await _translate(h, wav, response_format="text")
    assert r.text == "مرحبا access to GoDaddy" and r.headers["content-type"].startswith("text/plain")
    assert (await _translate(h, wav, response_format="srt")).text.startswith("1\n00:00:00,000 --> ")
    assert (await _translate(h, wav, response_format="vtt")).text.startswith("WEBVTT")
    v = (await _translate(h, wav, response_format="verbose_json", language="ar")).json()
    assert v["task"] == "translate" and v["language"] == "ar" and v["duration"] == 3.0
    assert {k: v["segments"][1][k] for k in ("id", "start", "end", "text")} == {
        "id": 1, "start": 1.5, "end": 2.9, "text": "access to GoDaddy"}


async def test_translation_ignores_a_foreign_language_code_like_transcription(h, wav):
    """OpenAI semantics: an unsupported source code is auto-detected, never a 400."""
    h.whisper_engine()
    assert (await _translate(h, wav, language="fr")).status_code == 200
    [take] = (await h.client.get("/api/jobs")).json()["items"]          # one take, one row
    assert take["language_req"] == "auto" and take["task"] == "translate"   # transcribed on auto, then translated
    assert h.worker.calls[-1]["language"] == "ar"            # the Large-v3 backup ran with the detected language


async def test_translation_errors_match_transcription(h, wav):
    r = await _translate(h, wav, response_format="docx")
    assert r.status_code == 400 and r.json()["error"]["param"] == "response_format"
    r = await h.client.post("/v1/audio/translations", data={"model": "x"})        # no file
    assert r.status_code in (400, 422) and "error" in r.json() and "message" in r.json()["error"]
    h.worker.online = False
    r = await _translate(h, wav)
    assert r.status_code == 503 and r.json()["error"]["code"] == "worker_offline"
    h.worker.online = True
    h.worker.fail = "worker 500: kaput"
    r = await _translate(h, wav)
    assert r.status_code == 500 and "kaput" in r.json()["error"]["message"]


async def test_translations_route_is_served_under_its_own_openapi(h):
    paths = (await h.client.get("/openapi.json")).json()["paths"]
    for prefix in ("/v1", "/openai/v1"):
        assert f"{prefix}/audio/translations" in paths and f"{prefix}/audio/transcriptions" in paths


# ------------------------------------------------------------------ ingestion (`/api/jobs`)
async def test_api_job_records_the_task(h, wav):
    h.whisper_engine()
    job = await h.upload(wav, task="translate", language="ar")
    assert job["task"] == "translate"
    assert (await h.client.get(f"/api/jobs/{job['id']}")).json()["task"] == "translate"
    done = await h.wait_status(job["id"])
    assert h.worker.calls[-1]["task"] == "translate"
    # the worker answer is stored like any transcript; the job says how it was produced
    assert done["task"] == "translate" and done["segment_count"] == 2


async def test_api_job_defaults_to_transcribe(h, wav):
    job = await h.upload(wav)
    assert job["task"] == TASK_TRANSCRIBE
    await h.wait_status(job["id"])
    assert h.worker.calls[-1]["task"] == TASK_TRANSCRIBE      # unchanged default for every old caller


async def test_api_job_rejects_an_unknown_task(h, wav):
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data={"task": "summarise"})
    assert r.status_code == 422 and "task must be one of" in r.json()["error"]
    assert (await h.client.get("/api/jobs")).json()["items"] == []       # the upload was not kept


async def test_retry_keeps_the_task(h, wav):
    h.whisper_engine()
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    retry = (await h.client.post(f"/api/jobs/{job['id']}/retry")).json()
    assert retry["task"] == "translate"


# ------------------------------------------------------------------ OpenAI-compatible worker
async def test_openai_compat_worker_posts_translate_to_the_translations_route(tmp_path, stt):
    pcm = tmp_path / "a.f32"
    pcm.write_bytes(b"\0" * 4 * 16000 * 3)
    c = OpenAICompatWorker("http://srv/v1", "tok", "whisper-x", transport=httpx.MockTransport(stt))
    res = await c.transcribe(str(pcm), "ar", "Omar", 3.0, task="translate")
    assert res["segments"] and stt.requests[-1]["path"] == "/v1/audio/translations"
    assert stt.requests[-1]["task"] == "translate" and stt.requests[-1]["language"] == "ar"
    await c.transcribe(str(pcm), "ar", "Omar", 3.0)                       # a transcription is unchanged
    assert stt.requests[-1]["path"] == "/v1/audio/transcriptions" and "task" not in stt.requests[-1]
    await c.aclose()


async def test_openai_compat_worker_reports_a_missing_translation_route(tmp_path):
    def handler(request):
        return httpx.Response(404, json={"detail": "not found"})
    pcm = tmp_path / "a.f32"
    pcm.write_bytes(b"\0" * 4 * 1600)
    c = OpenAICompatWorker("http://srv/v1", None, None, transport=httpx.MockTransport(handler))
    from whisper_app.worker_client import WorkerError
    with pytest.raises(WorkerError):
        await c.transcribe(str(pcm), None, "", 0.1, task="translate")
    await c.aclose()


async def test_job_on_an_openai_compatible_worker_sends_the_task(hw, wav, stt):
    """End to end: the runner passes the job's task to a remote worker's client too."""
    hw.whisper_engine()
    w = await add_remote(hw)
    job = await hw.upload(wav, worker_id=w["id"], language="ar", task="translate")
    done = await hw.wait_status(job["id"])
    assert done["status"] == "done" and done["task"] == "translate"
    assert hw.svc.store.row(job["id"])["task"] == "translate"
    assert stt.requests[-1]["path"] == "/v1/audio/translations" and stt.requests[-1]["task"] == "translate"


# ------------------------------------------------------------------ native worker client
async def test_native_client_sends_the_task_header_only_for_translate(tmp_path):
    seen = []

    def handler(request):
        seen.append(json.loads(request.headers["X-Options"]))
        return httpx.Response(200, json={"language": "en", "segments": [], "processing_sec": 0.1})
    pcm = tmp_path / "a.f32"
    pcm.write_bytes(b"\0" * 4 * 1600)
    c = WorkerClient("http://mac:9001", "t" * 20, transport=httpx.MockTransport(handler))
    await c.transcribe(str(pcm), "ar", "Omar", 0.1)
    assert seen[-1] == {"language": "ar", "prompt": "Omar"}                # byte-identical to before P8
    await c.transcribe(str(pcm), "ar", "Omar", 0.1, model="mlx-community/whisper-large-v3-mlx", task="translate")
    assert seen[-1] == {"language": "ar", "prompt": "Omar", "model": "mlx-community/whisper-large-v3-mlx",
                        "task": "translate"}
    await c.aclose()


# ------------------------------------------------------------------ prompt: no Arabic lead-in when translating
def test_translate_jobs_do_not_get_the_arabic_lead_in():
    assert prepare_prompt("ar", "Omar, GoDaddy") == ARABIC_LEAD_IN + "Omar, GoDaddy"
    assert prepare_prompt("ar", "Omar, GoDaddy", TASK_TRANSLATE) == "Omar, GoDaddy"
    assert prepare_prompt("en", "Omar", TASK_TRANSLATE) == "Omar"


async def test_translate_job_prompt_has_no_arabic_lead_in(h, wav):
    h.whisper_engine()
    job = await h.upload(wav, task="translate", language="ar", prompt="Omar, GoDaddy")
    await h.wait_status(job["id"])
    assert h.worker.calls[-1]["prompt"] == "Omar, GoDaddy"


async def test_transcribe_job_still_gets_the_arabic_lead_in(h, wav):
    job = await h.upload(wav, language="ar", prompt="Omar, GoDaddy")
    await h.wait_status(job["id"])
    assert h.worker.calls[-1]["prompt"] == ARABIC_LEAD_IN + "Omar, GoDaddy"


# ------------------------------------------------------------------ migration
def test_old_db_rows_become_transcriptions(tmp_path):
    """The task column is additive: a row written before P8 reads back as 'transcribe'."""
    import sqlite3
    from whisper_app.db import Database
    from whisper_app.jobs import JobStore

    path = str(tmp_path / "old.db")
    db = Database(path)
    db.close()
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE jobs DROP COLUMN task")
    con.execute("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, created_at)"
                " VALUES('OLD', 'f', 'upload', 1, 'en', 'done', '2026-10-22T00:00:00Z')")
    con.commit()
    con.close()

    db = Database(path)                                  # boots the additive migration
    store = JobStore(db, 5.0)
    assert db.one("SELECT task FROM jobs WHERE id='OLD'")["task"] == TASK_TRANSCRIBE
    assert store.public("OLD")["task"] == TASK_TRANSCRIBE
    db.close()
