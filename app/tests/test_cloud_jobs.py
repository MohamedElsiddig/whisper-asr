"""P6-3: the job path and the routing rules for a cloud worker (docs/plans/CLOUD-PLAN.md sections 3.5, 3.8, 4, 7).
Fakes only: FakeGroq / FakeOpenAI over one httpx.MockTransport router, the conftest FakeWorker as "This Mac". No
network, fake keys. The cloud row is an `openai_compatible` row on a known cloud host (`is_cloud` treats it as cloud),
so these tests do not depend on how the worker store spells kind `cloud`."""
import asyncio
import logging
import subprocess
import time
from functools import partial

import httpx
import pytest

from whisper_app import cloud_stt
from whisper_app import runner as runner_mod
from whisper_app.chunking import plan_chunks
from whisper_app.cloud_stt import forget_status, status_for
from whisper_app.mcp_tools import LocalBackend
from whisper_app.services import IngestError
from whisper_app.worker_client import WorkerVramInsufficient

from cloud_fakes import (GROQ_KEY, OPENAI_KEY, SECRET_TEXT, FakeGroq, FakeOpenAI, Fail, groq_429, openai_quota,
                         server_error)

GROQ_URL = "https://api.groq.com/openai/v1"
OPENAI_URL = "https://api.openai.com/v1"


def router(groq: FakeGroq, openai: FakeOpenAI, on_post=None):
    def handle(request: httpx.Request) -> httpx.Response:
        if on_post and request.method == "POST":
            on_post(request)
        fake = {"api.groq.com": groq, "api.openai.com": openai}.get(request.url.host)
        if fake is None:
            return httpx.Response(404, text="not a cloud host")
        return fake._handle(request)
    return httpx.MockTransport(handle)


@pytest.fixture(autouse=True)
def fast_backoff(monkeypatch):
    monkeypatch.setattr(cloud_stt, "BACKOFF", (0.0, 0.0, 0.0))
    cloud_stt.forget_pieces()
    yield
    cloud_stt._STATUS.clear()
    cloud_stt.forget_pieces()


@pytest.fixture
def groq():
    return FakeGroq(duration=5.0)


@pytest.fixture
def openai():
    return FakeOpenAI(duration=5.0)


@pytest.fixture
async def ch(make_harness, groq, openai):
    return await make_harness(worker_transport=router(groq, openai))


def add_cloud(h, provider="groq", model=None, token=None, name=None) -> str:
    url, key, m = ((GROQ_URL, GROQ_KEY, "whisper-large-v3-turbo") if provider == "groq"
                   else (OPENAI_URL, OPENAI_KEY, "whisper-1"))
    row = h.svc.workers.create(name=name or provider.title(), kind="openai_compatible", url=url,
                               token=GROQ_KEY if token is None and provider == "groq" else
                               OPENAI_KEY if token is None else token, model=model or m)
    return row["id"]


def local_id(h) -> str:
    return h.svc.workers.default()["id"]


def sine(path, secs: int, stereo: bool) -> str:
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency=300:duration={secs}"]
    if stereo:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=500:duration={secs}", "-filter_complex",
                "[0:a][1:a]amerge=inputs=2", "-ac", "2"]
    else:
        cmd += ["-ac", "1"]
    subprocess.run(cmd + ["-ar", "16000", str(path)], check=True)
    return str(path)


async def wait_for(pred, timeout=10.0):
    end = time.monotonic() + timeout
    while not pred():
        assert time.monotonic() < end, "timeout"
        await asyncio.sleep(0.02)


def job_row(h, jid):
    return h.svc.store.row(jid)


# ------------------------------------------------------------------ end to end
async def test_groq_arabic_chosen_end_to_end(ch, groq, wav, caplog):
    caplog.set_level(logging.DEBUG)
    wid = add_cloud(ch)
    job = await ch.upload(wav, language="ar", worker_id=wid)
    assert job["worker_requested"] == wid
    done = await ch.wait_status(job["id"])
    assert done["status"] == "done", done["error"]
    assert done["language"] == "ar" and done["language_source"] == "chosen"
    assert len(groq.requests) == 1 and groq.violations == []
    req = groq.requests[0]
    assert req.fields["language"] == "ar" and req.fields["model"] == "whisper-large-v3-turbo"
    assert req.filename.endswith(".flac")
    assert ch.worker.calls == [] and ch.worker.detect_calls == []          # nothing ran on This Mac, no detection
    # cost / usage columns (plan 3.8): 3 s sent, Groq bills at least 10 s per request
    assert done["cloud_provider"] == "groq" and done["cloud_model"] == "whisper-large-v3-turbo"
    assert done["cloud_requests"] == 1 and done["cloud_sent_sec"] == pytest.approx(3.0, abs=0.1)
    assert done["cost_usd_est"] == pytest.approx(0.04 * 10 / 3600, rel=1e-2)
    assert done["timestamps_approx"] is False
    assert "Groq" in done["transcribed_by"] and done["model"] == "whisper-large-v3-turbo"
    segs = (await ch.client.get(f"/api/jobs/{job['id']}")).json()["segments"]
    assert segs and all(SECRET_TEXT in s["text"] for s in segs)
    # privacy: no transcript text and no key in any log line
    assert SECRET_TEXT not in caplog.text and GROQ_KEY not in caplog.text


async def test_auto_language_is_the_providers_majority_not_an_app_detection(make_harness, openai, wav):
    groq = FakeGroq(duration=5.0, language="arabic")
    h = await make_harness(worker_transport=router(groq, openai))
    wid = add_cloud(h)
    job = await h.upload(wav, language="auto", worker_id=wid)
    done = await h.wait_status(job["id"])
    assert done["status"] == "done", done["error"]
    assert "language" not in groq.requests[0].fields          # Auto = no language sent
    assert h.worker.detect_calls == [] and len(groq.requests) == 1     # no app-side detection calls at all
    assert done["language"] == "ar" and done["language_source"] == "detected"


@pytest.mark.parametrize("model,approx", [("whisper-1", False), ("gpt-4o-transcribe", True),
                                          ("gpt-4o-mini-transcribe", True)])
async def test_openai_models_end_to_end(ch, openai, wav, model, approx):
    wid = add_cloud(ch, "openai", model=model)
    job = await ch.upload(wav, language="en", worker_id=wid)
    done = await ch.wait_status(job["id"])
    assert done["status"] == "done", done["error"]
    assert openai.violations == [] and openai.requests[0].filename.endswith(".mp3")
    assert done["cloud_provider"] == "openai" and done["cloud_model"] == model
    assert done["timestamps_approx"] is approx
    price = cloud_stt.CATALOGUE[("openai", model)]["usd_per_hour"]
    assert done["cost_usd_est"] == pytest.approx(price * 3.0 / 3600, rel=0.05)


async def test_long_stereo_file_is_split_in_chunks_and_each_lane_chunk_is_whole(ch, groq, tmp_path, monkeypatch):
    monkeypatch.setattr(runner_mod, "plan_chunks", partial(plan_chunks, chunk_sec=12, search_sec=1, min_tail_sec=1))
    path = sine(tmp_path / "call.wav", 36, stereo=True)
    wid = add_cloud(ch)
    with open(path, "rb") as f:
        r = await ch.client.post("/api/jobs", files={"file": ("call.wav", f, "audio/wav")},
                                 data={"channels": "2", "language": "ar", "worker_id": wid})
    assert r.status_code == 201, r.text
    done = await ch.wait_status(r.json()["id"], timeout=30)
    assert done["status"] == "done", done["error"]
    n = done["chunks_total"]
    assert n >= 6 and done["chunks_done"] == n
    assert len(groq.requests) == n == done["cloud_requests"]           # one whole-lane request per lane chunk
    assert done["cloud_sent_sec"] == pytest.approx(72, abs=3)          # 2 lanes x 36 s: no voiced-island trimming
    detail = (await ch.client.get(f"/api/jobs/{done['id']}")).json()
    assert {s["speaker"] for s in detail["segments"]} == {"you", "others"}
    assert groq.violations == []


# ------------------------------------------------------------------ resume / failures
async def test_rate_limit_429_requeues_and_resumes_without_resending_chunks(make_harness, openai, tmp_path,
                                                                            monkeypatch):
    groq = FakeGroq(duration=5.0)
    armed = []

    def on_post(request):
        if len(groq.requests) == 1 and not armed:        # the 2nd request meets the long rate limit
            armed.append(1)
            groq.script.append(groq_429("120"))

    h = await make_harness(worker_transport=router(groq, openai, on_post))
    monkeypatch.setattr(runner_mod, "plan_chunks", partial(plan_chunks, chunk_sec=12, search_sec=1, min_tail_sec=1))
    path = sine(tmp_path / "talk.wav", 36, stereo=False)
    wid = add_cloud(h)
    with open(path, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("talk.wav", f, "audio/wav")},
                                data={"language": "en", "worker_id": wid})
    jid = r.json()["id"]
    await wait_for(lambda: (job_row(h, jid)["chunks_done"] or 0) == 1 and job_row(h, jid)["status"] == "queued")
    await asyncio.sleep(0.3)                              # stays queued: not retried, not moved to This Mac
    row = job_row(h, jid)
    assert row["status"] == "queued" and row["chunks_done"] == 1 and row["error"] is None
    assert len(groq.requests) == 1 and h.worker.calls == []
    assert status_for(wid).state(True) == "rate_limited"
    # the provider's time passes: the job continues with chunk 2, chunk 1 is not sent again
    status_for(wid).rate_limited_until = None
    h.svc.runner._not_before.clear()
    h.svc.runner.notify()
    done = await h.wait_status(jid, timeout=20)
    assert done["status"] == "done", done["error"]
    assert done["chunks_total"] >= 3 and len(groq.requests) == done["chunks_total"] == done["cloud_requests"]
    assert done["chunks_done"] == done["chunks_total"]


async def test_bad_key_fails_once_with_a_clean_message_and_does_not_loop(make_harness, groq, openai, wav, caplog):
    caplog.set_level(logging.DEBUG)
    h = await make_harness(worker_transport=router(groq, openai))
    wid = add_cloud(h, token="gsk_WRONGKEY0123456789")
    job = await h.upload(wav, language="en", worker_id=wid)
    done = await h.wait_status(job["id"])
    assert done["status"] == "failed" and "rejected the API key" in done["error"]
    assert "gsk_WRONGKEY" not in done["error"] and "gsk_WRONGKEY" not in caplog.text
    calls = groq.calls
    await asyncio.sleep(0.4)
    assert groq.calls == calls and job_row(h, job["id"])["status"] == "failed"      # no requeue loop
    assert h.worker.calls == []                                                      # never moved to This Mac
    # "Run on This Mac": the same audio, on the local worker
    r = await h.client.post(f"/api/jobs/{job['id']}/retry", json={"worker_id": local_id(h)})
    assert r.status_code == 201, r.text
    assert r.json()["worker_requested"] == local_id(h)
    again = await h.wait_status(r.json()["id"])
    assert again["status"] == "done" and h.worker.calls and again["cloud_provider"] is None


async def test_quota_exhausted_fails_the_job(make_harness, groq, wav):
    openai = FakeOpenAI(duration=5.0)
    openai.script.append(openai_quota())
    h = await make_harness(worker_transport=router(groq, openai))
    wid = add_cloud(h, "openai")
    job = await h.upload(wav, language="en", worker_id=wid)
    done = await h.wait_status(job["id"])
    assert done["status"] == "failed" and "quota" in done["error"].lower()
    calls = openai.calls
    await asyncio.sleep(0.3)
    assert openai.calls == calls


async def test_outage_over_ten_minutes_fails_the_job(make_harness, openai, wav):
    groq = FakeGroq(duration=5.0)
    h = await make_harness(worker_transport=router(groq, openai))
    wid = add_cloud(h)
    groq.script.append(server_error(503))
    status_for(wid).failing_since = time.time() - 700        # the provider has been failing for 11+ minutes
    job = await h.upload(wav, language="en", worker_id=wid)
    done = await h.wait_status(job["id"])
    assert done["status"] == "failed" and "unreachable" in done["error"] and h.worker.calls == []


async def test_a_short_outage_requeues_instead_of_failing(make_harness, openai, wav, monkeypatch):
    groq = FakeGroq(duration=5.0)
    h = await make_harness(worker_transport=router(groq, openai))
    monkeypatch.setattr(cloud_stt, "OFFLINE_SHOW_SEC", 0.1)     # the "offline" status after a failure is shorter
    wid = add_cloud(h)
    groq.script.extend(server_error(503) for _ in range(4))     # first attempt + 3 retries
    job = await h.upload(wav, language="en", worker_id=wid)
    done = await h.wait_status(job["id"], timeout=15)           # requeued, then the provider is back
    assert done["status"] == "done", done["error"]


async def test_retry_keeps_a_cloud_worker_and_asks_for_the_requested_model(ch, groq, wav):
    wid = add_cloud(ch)
    done = await ch.wait_status((await ch.upload(wav, language="en", worker_id=wid))["id"])
    r = await ch.client.post(f"/api/jobs/{done['id']}/retry", json={"language": "ar"})
    assert r.status_code == 201
    new = r.json()
    assert new["worker_requested"] == wid and new["model_requested"] == "turbo"      # not the provider's model name
    assert (await ch.wait_status(new["id"]))["language"] == "ar"


# ------------------------------------------------------------------ routing: ingest
async def test_ingest_refusals(ch, wav):
    wid = add_cloud(ch)

    async def post(**form):
        with open(wav, "rb") as f:
            return await ch.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")},
                                        data={"worker_id": wid, **form})
    r = await post(model="parakeet-v2")
    assert r.status_code == 422 and r.json()["code"] == "cloud_not_allowed"
    r = await post(task="translate")
    assert r.status_code == 422 and r.json()["code"] == "cloud_not_allowed"
    for source in ("api", "mcp", "wyoming", "dictation", "live"):
        with pytest.raises(IngestError) as e:
            ch.svc.check_worker(wid, source=source)
        assert e.value.status == 422 and e.value.code == "cloud_not_allowed"
    # a cleared key: refused at ingest, and again on a retry / as the default
    ch.svc.workers.update(wid, {"token": ""})
    r = await post()
    assert r.status_code == 409 and r.json()["code"] == "cloud_no_key"
    await ch.client.put("/api/settings", json={"job_default_worker": wid})
    r = await ch.client.post("/api/jobs", files={"file": ("a.wav", open(wav, "rb"), "audio/wav")})
    assert r.status_code == 409 and r.json()["code"] == "cloud_no_key"


async def test_mcp_transcribe_refuses_a_cloud_worker(ch, host, wav):
    wid = add_cloud(ch)
    target = host / "Downloads" / "a.wav"
    target.write_bytes(wav.read_bytes())
    from mcp.server.mcpserver.exceptions import ToolError
    with pytest.raises(ToolError, match="cloud worker"):
        await LocalBackend(ch.svc).call("transcribe", {"path": str(target), "language": "en", "prompt": "",
                                                       "worker_id": wid}, None)


async def test_v1_always_runs_locally_and_ignores_a_worker_id(ch, groq, wav):
    wid = add_cloud(ch)
    await ch.client.put("/api/settings", json={"job_default_worker": wid})     # even with a cloud default
    with open(wav, "rb") as f:
        r = await ch.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                 data={"model": "whisper-1", "worker_id": wid})
    assert r.status_code == 200, r.text
    assert groq.calls == 0 and ch.worker.calls


async def test_live_session_with_a_cloud_worker_is_422(ch, groq):
    wid = add_cloud(ch)
    r = await ch.client.post("/api/live/sessions",
                             json={"channels": 1, "language": "en", "prompt": "", "worker_id": wid})
    assert r.status_code == 422 and r.json()["reason"] == "cloud_not_allowed"
    assert groq.calls == 0


async def test_wyoming_listener_with_a_cloud_worker_is_422(make_harness, settings, groq, openai):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = "47300-47310"
    h = await make_harness(worker_transport=router(groq, openai))
    wid = add_cloud(h)
    r = await h.client.post("/api/wyoming/listeners", json={"name": "Assist", "port": 47301, "worker_id": wid})
    assert r.status_code == 422 and r.json()["code"] == "cloud_not_allowed" and r.json()["field"] == "worker_id"
    r = await h.client.post("/api/wyoming/listeners", json={"name": "Assist", "port": 47301})
    assert r.status_code == 201
    r = await h.client.patch(f"/api/wyoming/listeners/{r.json()['id']}", json={"worker_id": wid})
    assert r.status_code == 422 and r.json()["code"] == "cloud_not_allowed"


# ------------------------------------------------------------------ routing: defaults, fallback, compare
async def test_job_default_worker_applies_to_console_jobs_only(ch, groq, wav):
    wid = add_cloud(ch)
    r = await ch.client.put("/api/settings", json={"job_default_worker": "nope"})
    assert r.status_code == 422
    r = await ch.client.put("/api/settings", json={"job_default_worker": wid})
    assert r.status_code == 200 and r.json()["job_default_worker"] == wid
    job = await ch.upload(wav, language="en")                              # no worker picked -> the setting
    assert job["worker_requested"] == wid
    assert (await ch.wait_status(job["id"]))["cloud_provider"] == "groq"
    job = await ch.upload(wav, language="en", source="record")
    assert job["worker_requested"] == wid
    assert ch.svc.check_worker(None, source="api") is None and ch.svc.check_worker(None, source="mcp") is None
    # Parakeet and translate are not the cloud's: the default is skipped, the job is local (not refused)
    assert ch.svc.check_worker(None, source="upload", model="parakeet-v2") is None
    assert ch.svc.check_worker(None, source="upload", task="translate") is None
    # a stale default (the worker was removed) is local
    assert (await ch.client.delete(f"/api/workers/{wid}")).status_code == 204
    assert ch.svc.check_worker(None, source="upload") is None
    assert (await ch.client.put("/api/settings", json={"job_default_worker": None})).json()[
        "job_default_worker"] is None


async def test_next_ready_and_parakeet_never_pick_the_cloud(ch, groq, wav):
    add_cloud(ch)                                          # enabled and ready (untested)
    assert ch.svc.workers.routing()["fallback"] == "next_ready"
    ch.worker.online = False                               # This Mac is down: the old fallback would move on
    for form in ({"language": "en"}, {"language": "en", "model": "parakeet-v2"}):
        job = await ch.upload(wav, **form)
        await asyncio.sleep(0.4)
        assert job_row(ch, job["id"])["status"] == "queued"
        assert job_row(ch, job["id"])["worker_id"] is None
    assert groq.calls == 0


async def test_compare_of_a_cloud_job_runs_on_the_local_default(ch, groq, wav):
    wid = add_cloud(ch)
    done = await ch.wait_status((await ch.upload(wav, language="en", worker_id=wid))["id"])
    assert done["status"] == "done"
    r = await ch.client.post(f"/api/jobs/{done['id']}/compare", json={"model": "large-v3"})
    assert r.status_code == 202, r.text
    run = [x for x in ch.svc.db.all("SELECT * FROM jobs WHERE parent_id=?", (done["id"],))][0]
    assert run["worker_req"] is None
    await wait_for(lambda: ch.worker.calls)                    # the run finishes and becomes a variant of the parent
    assert ch.worker.calls and len(groq.requests) == 1       # the compare ran on This Mac, the cloud was used once


# ------------------------------------------------------------------ guards
async def test_gpu_share_is_never_asked_to_make_room_for_a_cloud_worker(ch):
    wid = add_cloud(ch)
    calls = []

    async def spy(**kw):
        calls.append(kw)
    ch.svc.runner.gpu_share = type("G", (), {"prepare_speech": staticmethod(spy)})()
    attempts = []

    async def call():
        attempts.append(1)
        if len(attempts) == 1:
            raise WorkerVramInsufficient("no room", 1, 0)
        return "ok"
    assert await ch.svc.runner._guarded(ch.svc.workers.row(wid), "large-v3", 1.0, call) == "ok"
    assert calls == []
    # the same guard on a local worker does ask
    attempts.clear()
    assert await ch.svc.runner._guarded(ch.svc.workers.default(), "large-v3", 1.0, call) == "ok"
    assert len(calls) == 1


async def test_jobs_table_has_the_cloud_columns(ch):
    cols = {c["name"] for c in ch.svc.db.all("PRAGMA table_info(jobs)")}
    assert {"cloud_provider", "cloud_model", "cloud_sent_sec", "cloud_requests", "cost_usd_est",
            "timestamps_approx"} <= cols
    forget_status("nothing")


# ------------------------------------------------------------------ review items: GPU sharing, unusable keys
async def test_gpu_share_never_offers_or_resolves_a_cloud_worker(ch, groq, monkeypatch):
    import socket
    looked_up = []
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda host, *a, **k: looked_up.append(host) or real(host, *a, **k))
    wid = add_cloud(ch)
    await ch.client.put("/api/settings", json={"job_default_worker": wid})
    opts = await ch.svc.gpu_share.worker_options()
    assert opts and all(o["id"] != wid for o in opts)
    assert ch.svc.gpu_share._detected_same_machine(ch.svc.workers.row(wid), "http://localhost:1234") is False
    assert ch.svc.gpu_share._domain_worker(wid, wid)["id"] == local_id(ch)        # a cloud id on the card is ignored
    assert not [h for h in looked_up if "groq" in str(h)] and groq.calls == 0


async def test_queued_job_on_a_rejected_key_fails_clearly_instead_of_waiting(ch, groq):
    wid = add_cloud(ch)
    jid = ch.svc.store.create(filename="a.wav", source="upload", size_bytes=1, audio_sec=1.0, language_req="en",
                              prompt="", audio_path="/nonexistent.wav", audio_mime="audio/wav", worker_req=wid,
                              model_req="turbo")
    status_for(wid).mark_auth_failed("401")                 # what a failed job or Test left behind
    ch.svc.runner.notify()
    await wait_for(lambda: job_row(ch, jid)["status"] == "failed")
    row = job_row(ch, jid)
    assert "rejected the API key" in row["error"] and row["error_code"] == "cloud_auth"
    assert groq.calls == 0 and ch.worker.calls == []


async def test_queued_job_on_a_cleared_key_fails_clearly_instead_of_waiting(ch, groq):
    wid = add_cloud(ch)
    ch.svc.workers.update(wid, {"token": ""})
    jid = ch.svc.store.create(filename="a.wav", source="upload", size_bytes=1, audio_sec=1.0, language_req="en",
                              prompt="", audio_path="/nonexistent.wav", audio_mime="audio/wav", worker_req=wid,
                              model_req="turbo")
    ch.svc.runner.notify()
    await wait_for(lambda: job_row(ch, jid)["status"] == "failed")
    assert "no API key" in job_row(ch, jid)["error"] and groq.calls == 0
    assert job_row(ch, jid)["error_code"] == "cloud_no_key"


async def test_rate_limited_queued_job_keeps_waiting(ch, groq, wav):
    wid = add_cloud(ch)
    status_for(wid).mark_rate_limited(time.time() + 3600)
    job = await ch.upload(wav, language="en", worker_id=wid)
    await asyncio.sleep(0.4)
    assert job_row(ch, job["id"])["status"] == "queued" and groq.calls == 0


# ------------------------------------------------------------------ P6-3 review round
async def post_file(h, path, **form):
    with open(path, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("talk.wav", f, "audio/wav")}, data=form)
    assert r.status_code == 201, r.text
    return r.json()["id"]


async def test_429_mid_chunk_resumes_with_the_missing_pieces_and_counts_each_piece_once(make_harness, groq, tmp_path):
    openai = FakeOpenAI(duration=30.0)
    armed = []

    def on_post(request):
        if request.url.host == "api.openai.com" and len(openai.requests) == 2 and not armed:
            armed.append(1)
            openai.script.append(groq_429("300"))
    h = await make_harness(worker_transport=router(groq, openai, on_post))
    wid = add_cloud(h, "openai", model="gpt-4o-transcribe")
    jid = await post_file(h, sine(tmp_path / "t.wav", 100, stereo=False), language="en", worker_id=wid)
    await wait_for(lambda: job_row(h, jid)["status"] == "queued" and job_row(h, jid)["cloud_requests"] == 2)
    row = job_row(h, jid)                                    # the 2 finished pieces were counted at the interruption
    assert row["cloud_sent_sec"] == pytest.approx(60, abs=8) and row["cost_usd_est"] == pytest.approx(
        0.36 * row["cloud_sent_sec"] / 3600, rel=0.05)
    status_for(wid).rate_limited_until = None
    h.svc.runner._not_before.clear()
    h.svc.runner.notify()
    done = await h.wait_status(jid, timeout=20)
    assert done["status"] == "done", done["error"]
    n = len(openai.requests)
    assert n >= 4 and done["cloud_requests"] == n            # each piece sent once, counted once
    assert done["cloud_sent_sec"] == pytest.approx(100, abs=1)
    assert done["cost_usd_est"] == pytest.approx(0.36 * 100 / 3600, rel=0.05)
    segs = (await h.client.get(f"/api/jobs/{jid}")).json()["segments"]      # (identical fake texts are de-duplicated)
    assert segs and segs[-1]["end"] == pytest.approx(100, abs=1)


async def test_a_failure_mid_chunk_still_records_the_usage_so_far(make_harness, groq, tmp_path):
    openai = FakeOpenAI(duration=30.0)
    armed = []

    def on_post(request):
        if request.url.host == "api.openai.com" and len(openai.requests) == 2 and not armed:
            armed.append(1)
            openai.script.append(Fail(400, {"error": {"message": "bad audio", "type": "invalid_request_error"}}))
    h = await make_harness(worker_transport=router(groq, openai, on_post))
    wid = add_cloud(h, "openai", model="gpt-4o-transcribe")
    jid = await post_file(h, sine(tmp_path / "t.wav", 100, stereo=False), language="en", worker_id=wid)
    done = await h.wait_status(jid, timeout=20)
    assert done["status"] == "failed"
    assert done["cloud_requests"] == 2 and done["cloud_sent_sec"] == pytest.approx(60, abs=8)
    assert done["cost_usd_est"] == pytest.approx(0.36 * done["cloud_sent_sec"] / 3600, rel=0.05)


async def test_auto_language_after_a_resume_is_settled_over_all_chunks(make_harness, openai, tmp_path, monkeypatch):
    groq = FakeGroq(duration=5.0, language="arabic")
    armed = []

    def on_post(request):
        if request.url.host == "api.groq.com" and len(groq.requests) == 3 and not armed:
            armed.append(1)
            groq.script.append(groq_429("120"))
            groq.language_name = "english"                 # the last two chunks are English (24 s) < 3 x Arabic (36 s)
    h = await make_harness(worker_transport=router(groq, openai, on_post))
    monkeypatch.setattr(runner_mod, "plan_chunks", partial(plan_chunks, chunk_sec=12, search_sec=1, min_tail_sec=1))
    wid = add_cloud(h)
    jid = await post_file(h, sine(tmp_path / "t.wav", 60, stereo=False), language="auto", worker_id=wid)
    await wait_for(lambda: (job_row(h, jid)["chunks_done"] or 0) == 3 and job_row(h, jid)["status"] == "queued")
    row = job_row(h, jid)
    assert row["language_detected"] == "ar" and '"ar"' in row["cloud_langs"]       # never empty while it waits
    status_for(wid).rate_limited_until = None
    h.svc.runner._not_before.clear()
    h.svc.runner.notify()
    done = await h.wait_status(jid, timeout=20)
    assert done["status"] == "done", done["error"]
    assert done["language"] == "ar"                       # not "en": the chunks before the resume still count


@pytest.mark.parametrize("provider,model,lang_name,default,expect,conf", [
    ("groq", "whisper-large-v3-turbo", "french", "auto", "en", "unsure"),       # not ar/en on a console source
    ("groq", "whisper-large-v3-turbo", "french", "ar", "ar", "unsure"),         # the owner's default language
    ("openai", "gpt-4o-transcribe", None, "ar", "ar", "unsure"),                # gpt-4o json: no language returned
    ("openai", "gpt-4o-mini-transcribe", None, "auto", "en", "unsure"),
    ("groq", "whisper-large-v3-turbo", "arabic", "en", "ar", None),             # a real answer wins over the default
])
async def test_auto_language_clamps_to_ar_en_and_is_never_null(make_harness, wav, provider, model, lang_name, default,
                                                               expect, conf):
    groq = FakeGroq(duration=5.0, language=lang_name or "english")
    openai = FakeOpenAI(duration=5.0)
    h = await make_harness(worker_transport=router(groq, openai))
    await h.client.put("/api/settings", json={"default_language": default})
    wid = add_cloud(h, provider, model=model)
    done = await h.wait_status((await h.upload(wav, language="auto", worker_id=wid))["id"])
    assert done["status"] == "done", done["error"]
    assert done["language"] == expect and done["language_confidence"] == conf


async def test_retry_of_a_local_link_job_does_not_pick_up_the_cloud_default(ch, monkeypatch):
    wid = add_cloud(ch)
    await ch.client.put("/api/settings", json={"job_default_worker": wid})
    jid = ch.svc.store.create(filename="x", source="link", size_bytes=0, audio_sec=1.0, language_req="en",
                              prompt="", audio_path=None, audio_mime=None, worker_req=None, model_req="turbo",
                              source_url="https://example.com/a.mp3", status="failed")
    seen = {}

    async def fake_link(**kw):
        seen.update(kw)
        return {"id": "new"}
    monkeypatch.setattr(ch.svc, "create_link_job", fake_link)
    ch.svc.store.update(jid, audio_available=0)
    await ch.svc.retry(jid)
    assert seen["worker_id"] is None and seen["apply_default"] is False
    assert ch.svc.check_worker(None, source="link", apply_default=False) is None


async def test_a_new_link_job_uses_the_cloud_default(ch, monkeypatch):
    wid = add_cloud(ch)
    await ch.client.put("/api/settings", json={"job_default_worker": wid})
    seen = {}

    async def check_url(url):
        return url

    def start(**kw):
        seen.update(kw)
        return {"id": "link"}
    monkeypatch.setattr(ch.svc.fetch, "check_url", check_url)
    monkeypatch.setattr(ch.svc.fetch, "start", start)
    await ch.svc.create_link_job(url="https://example.com/a.mp3", language="en")
    assert seen["worker_id"] == wid


async def test_a_queued_cloud_job_runs_locally_if_its_worker_is_disabled_or_deleted(ch, groq, wav):
    wid = add_cloud(ch)
    status_for(wid).mark_rate_limited(time.time() + 3600)          # keeps the job queued
    job = await ch.upload(wav, language="en", worker_id=wid)
    await asyncio.sleep(0.3)
    assert job_row(ch, job["id"])["status"] == "queued"
    assert (await ch.client.patch(f"/api/workers/{wid}", json={"enabled": False})).status_code == 200
    ch.svc.runner.notify()
    done = await ch.wait_status(job["id"])
    assert done["status"] == "done" and ch.worker.calls and done["cloud_provider"] is None and groq.calls == 0
    # re-enabled: a job that asks for it goes to the cloud again
    status_for(wid).rate_limited_until = None
    assert (await ch.client.patch(f"/api/workers/{wid}", json={"enabled": True})).status_code == 200
    again = await ch.wait_status((await ch.upload(wav, language="en", worker_id=wid))["id"])
    assert again["cloud_provider"] == "groq" and groq.calls >= 1
    # deleted while a job waits: it runs locally
    status_for(wid).mark_rate_limited(time.time() + 3600)
    ch.worker.calls.clear()
    job = await ch.upload(wav, language="en", worker_id=wid)
    await asyncio.sleep(0.3)
    assert (await ch.client.delete(f"/api/workers/{wid}")).status_code == 204
    ch.svc.runner.notify()
    done = await ch.wait_status(job["id"])
    assert done["status"] == "done" and ch.worker.calls and done["cloud_provider"] is None


# ------------------------------------------------------------------ final review round
async def interrupted_openai_job(make_harness, groq, tmp_path):
    """A gpt-4o job (100 s, one chunk) whose 3rd request meets a long 429: queued with 2 finished pieces kept."""
    openai = FakeOpenAI(duration=30.0)
    armed = []

    def on_post(request):
        if request.url.host == "api.openai.com" and len(openai.requests) == 2 and not armed:
            armed.append(1)
            openai.script.append(groq_429("300"))
    h = await make_harness(worker_transport=router(groq, openai, on_post))
    wid = add_cloud(h, "openai", model="gpt-4o-transcribe")
    jid = await post_file(h, sine(tmp_path / "t.wav", 100, stereo=False), language="en", worker_id=wid)
    await wait_for(lambda: job_row(h, jid)["status"] == "queued" and job_row(h, jid)["cloud_requests"] == 2)
    assert cloud_stt._PIECES
    return h, jid, wid


async def test_a_cancel_right_after_a_billed_chunk_still_records_the_usage(make_harness, groq, tmp_path):
    openai = FakeOpenAI(duration=30.0)
    holder = []

    def on_post(request):
        if request.url.host == "api.openai.com" and holder:
            h = holder[0]
            for j in h.svc.runner.active.values():
                h.svc.runner._cancel.add(j)               # cancelled while the chunk is being sent
    h = await make_harness(worker_transport=router(groq, openai, on_post))
    holder.append(h)
    wid = add_cloud(h, "openai", model="gpt-4o-transcribe")
    jid = await post_file(h, sine(tmp_path / "t.wav", 100, stereo=False), language="en", worker_id=wid)
    done = await h.wait_status(jid, statuses=("cancelled", "done", "failed"), timeout=20)
    assert done["status"] == "cancelled"
    assert done["cloud_requests"] == len(openai.requests) >= 3 and done["cost_usd_est"] > 0
    assert not cloud_stt._PIECES                              # and the kept answers are dropped with the PCM


async def test_a_crash_after_billed_requests_still_records_the_usage(ch, groq, wav, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("disk exploded")
    monkeypatch.setattr(ch.svc.store, "append_chunk", boom)
    wid = add_cloud(ch)
    done = await ch.wait_status((await ch.upload(wav, language="en", worker_id=wid))["id"])
    assert done["status"] == "failed" and "internal error" in done["error"]
    assert done["cloud_requests"] == 1 and done["cloud_sent_sec"] == pytest.approx(3.0, abs=0.1)
    assert done["cost_usd_est"] and done["cost_usd_est"] > 0


async def test_chunk_usage_and_languages_are_written_in_the_chunks_own_step(make_harness, openai, wav, monkeypatch):
    groq = FakeGroq(duration=5.0, language="arabic")
    h = await make_harness(worker_transport=router(groq, openai))
    seen = []
    real = h.svc.store.append_chunk
    monkeypatch.setattr(h.svc.store, "append_chunk",
                        lambda *a, **k: (seen.append(a[-1] if a and isinstance(a[-1], dict) else k.get("extra")),
                                         real(*a, **k))[1])
    wid = add_cloud(h)
    done = await h.wait_status((await h.upload(wav, language="auto", worker_id=wid))["id"])
    assert done["status"] == "done" and done["cloud_requests"] == 1       # counted once
    assert seen and seen[0]["cloud_requests"] == 1 and '"ar"' in seen[0]["cloud_langs"]


async def test_cancel_delete_and_a_rejected_key_drop_the_kept_answers(make_harness, groq, tmp_path):
    h, jid, wid = await interrupted_openai_job(make_harness, groq, tmp_path)
    h.svc.cancel(jid)
    assert not cloud_stt._PIECES
    cloud_stt.forget_pieces()
    h2_tmp = tmp_path / "b"
    h2_tmp.mkdir()
    h, jid, wid = await interrupted_openai_job(make_harness, groq, h2_tmp)
    assert h.svc.delete(jid) and not cloud_stt._PIECES
    h3_tmp = tmp_path / "c"
    h3_tmp.mkdir()
    h, jid, wid = await interrupted_openai_job(make_harness, groq, h3_tmp)
    status_for(wid).rate_limited_until = None
    status_for(wid).mark_auth_failed("401")                   # the key was revoked while the job waited
    h.svc.runner._not_before.clear()
    h.svc.runner.notify()
    await wait_for(lambda: job_row(h, jid)["status"] == "failed")
    assert not cloud_stt._PIECES


async def test_retry_and_compare_of_a_local_job_ignore_a_cloud_default(ch, groq, wav):
    done = await ch.wait_status((await ch.upload(wav, language="en"))["id"])          # no worker, no default: local
    assert done["status"] == "done"
    wid = add_cloud(ch)
    await ch.client.put("/api/settings", json={"job_default_worker": wid})
    r = await ch.client.post(f"/api/jobs/{done['id']}/retry", json={})
    assert r.status_code == 201 and r.json()["worker_requested"] is None
    again = await ch.wait_status(r.json()["id"])
    assert again["status"] == "done" and again["cloud_provider"] is None and groq.calls == 0
    ch.worker.calls.clear()
    r = await ch.client.post(f"/api/jobs/{done['id']}/compare", json={"model": "large-v3"})
    assert r.status_code == 202, r.text
    await wait_for(lambda: ch.worker.calls)
    assert groq.calls == 0


# ------------------------------------------------------------------ screens round: codes, wait, last_ok_at, models
async def test_failure_codes(make_harness, wav):
    cases = []
    groq = FakeGroq(duration=5.0)
    openai = FakeOpenAI(duration=5.0)
    h = await make_harness(worker_transport=router(groq, openai))
    bad = add_cloud(h, token="gsk_WRONG0123456789")
    cases.append((bad, "cloud_auth"))
    quota = add_cloud(h, "openai", name="OpenAI quota")
    openai.script.append(openai_quota())
    cases.append((quota, "cloud_quota"))
    for wid, code in cases:
        done = await h.wait_status((await h.upload(wav, language="en", worker_id=wid))["id"])
        assert done["status"] == "failed" and done["error_code"] == code, (code, done["error"])
    # a provider refusing the request (generic 4xx) is cloud_refused
    ok = add_cloud(h, name="Groq ok")
    groq.script.append(Fail(400, {"error": {"message": "bad request", "type": "invalid_request_error"}}))
    done = await h.wait_status((await h.upload(wav, language="en", worker_id=ok))["id"])
    assert done["status"] == "failed" and done["error_code"] == "cloud_refused"
    # an outage over 10 minutes
    status_for(ok).failing_since = time.time() - 700
    groq.script.append(server_error(503))
    done = await h.wait_status((await h.upload(wav, language="en", worker_id=ok))["id"])
    assert done["status"] == "failed" and done["error_code"] == "cloud_unavailable"
    # success: null; and a retry starts clean
    status_for(ok).failing_since = None
    done = await h.wait_status((await h.upload(wav, language="en", worker_id=ok))["id"])
    assert done["status"] == "done" and done["error_code"] is None


async def test_cloud_wait_until_while_queued_behind_a_rate_limit(make_harness, groq, tmp_path):
    h, jid, wid = await interrupted_openai_job(make_harness, groq, tmp_path)
    job = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert job["status"] == "queued" and job["cloud_wait_until"] == pytest.approx(time.time() + 300, abs=15)
    # another job for the same worker waits behind the same limit and shows the same time
    oid = await post_file(h, sine(tmp_path / "b.wav", 3, stereo=False), language="en", worker_id=wid)
    await wait_for(lambda: job_row(h, oid)["cloud_wait_until"] is not None)
    assert job_row(h, oid)["cloud_wait_until"] == status_for(wid).rate_limited_until
    status_for(wid).rate_limited_until = None
    h.svc.runner._not_before.clear()
    h.svc.runner.notify()
    done = await h.wait_status(jid, timeout=20)
    assert done["status"] == "done" and done["cloud_wait_until"] is None and done["error_code"] is None


async def test_worker_block_has_last_ok_at(ch, groq, wav):
    wid = add_cloud(ch)

    ws = (await ch.client.get("/api/workers")).json()["workers"]
    assert next(w for w in ws if w["id"] == wid)["cloud"]["last_ok_at"] is None
    await ch.wait_status((await ch.upload(wav, language="en", worker_id=wid))["id"])
    ws = (await ch.client.get("/api/workers")).json()["workers"]
    assert next(w for w in ws if w["id"] == wid)["cloud"]["last_ok_at"] == pytest.approx(time.time(), abs=30)
    forget_status(wid)
    status_for(wid).mark_test(True)                              # a passing Test counts too
    ws = (await ch.client.get("/api/workers")).json()["workers"]
    assert next(w for w in ws if w["id"] == wid)["cloud"]["last_ok_at"] is not None


async def test_a_cloud_worker_without_a_model_asked_for_ignores_final_model_parakeet(ch, groq, wav):
    wid = add_cloud(ch)
    assert (await ch.client.put("/api/settings", json={"final_model": "parakeet-v2"})).status_code == 200
    job = await ch.upload(wav, language="en", worker_id=wid)                     # no model sent
    assert job["model_requested"] == "turbo"
    done = await ch.wait_status(job["id"])
    assert done["status"] == "done" and done["cloud_provider"] == "groq", done["error"]
    # the same through the job default
    await ch.client.put("/api/settings", json={"job_default_worker": wid})
    done = await ch.wait_status((await ch.upload(wav, language="en"))["id"])
    assert done["cloud_provider"] == "groq"
    # but asking for Parakeet explicitly is refused
    with open(wav, "rb") as f:
        r = await ch.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")},
                                 data={"worker_id": wid, "model": "parakeet-v2"})
    assert r.status_code == 422 and r.json()["code"] == "cloud_not_allowed"
    # an explicit Parakeet with only the default set: runs locally (not refused, not sent out)
    ch.worker.calls.clear()
    with open(wav, "rb") as f:
        r = await ch.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")},
                                 data={"model": "parakeet-v2", "language": "en"})
    assert r.status_code == 201 and r.json()["worker_requested"] is None


async def test_a_cloud_default_with_a_rejected_key_refuses_new_jobs_with_cloud_auth(ch, groq, wav):
    wid = add_cloud(ch)
    status_for(wid).mark_auth_failed("401")
    await ch.client.put("/api/settings", json={"job_default_worker": wid})
    for data in ({}, {"worker_id": wid}):
        with open(wav, "rb") as f:
            r = await ch.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data=data)
        assert r.status_code == 409 and r.json()["code"] == "cloud_auth", r.text
    assert groq.calls == 0
    status_for(wid).mark_test(True)                                # a passing Test clears it
    with open(wav, "rb") as f:
        r = await ch.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")})
    assert r.status_code == 201


async def test_run_on_this_mac_moves_a_job_queued_behind_a_rate_limit(make_harness, groq, tmp_path):
    h, jid, wid = await interrupted_openai_job(make_harness, groq, tmp_path)         # queued, 2 pieces kept
    calls = h.svc.workers  # noqa: F841
    # a cloud id is never accepted there, and without a worker_id a queued job is still a 409
    r = await h.client.post(f"/api/jobs/{jid}/retry", json={"worker_id": wid})
    assert r.status_code == 422 and r.json()["code"] == "cloud_not_allowed"
    assert (await h.client.post(f"/api/jobs/{jid}/retry", json={})).status_code == 409
    r = await h.client.post(f"/api/jobs/{jid}/retry", json={"worker_id": local_id(h)})
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["worker_requested"] == local_id(h) and new["id"] != jid
    old = job_row(h, jid)
    assert old["status"] == "cancelled" and not cloud_stt._PIECES
    done = await h.wait_status(new["id"])
    assert done["status"] == "done" and h.worker.calls and done["cloud_provider"] is None


async def test_a_job_cancelled_between_the_dispatch_and_its_first_step_never_runs(make_harness, groq, tmp_path):
    h, jid, wid = await interrupted_openai_job(make_harness, groq, tmp_path)        # queued, 2 requests billed
    status_for(wid).rate_limited_until = None
    run = h.svc.runner
    row, wrow = run.store.row(jid), h.svc.workers.row(wid)
    client = h.svc.pool.client(wrow)
    # the dispatcher claimed it (active) and a cancel arrives before run_job's first step
    run.active[wid] = jid
    run._claimed.add(jid)
    run.cancel(jid)
    assert jid in run._cancel and job_row(h, jid)["status"] == "queued"            # run_job finishes it
    await run.run_job(row, wrow, client)
    assert job_row(h, jid)["status"] == "cancelled" and job_row(h, jid)["cloud_requests"] == 2
    assert jid not in run._cancel and not cloud_stt._PIECES
    run.active.pop(wid, None)


async def test_a_job_retried_to_local_between_the_dispatch_and_its_first_step_never_runs(make_harness, groq, tmp_path):
    h, jid, wid = await interrupted_openai_job(make_harness, groq, tmp_path)
    status_for(wid).rate_limited_until = None
    run = h.svc.runner
    row, wrow = run.store.row(jid), h.svc.workers.row(wid)
    client = h.svc.pool.client(wrow)
    r = await h.client.post(f"/api/jobs/{jid}/retry", json={"worker_id": local_id(h)})
    assert r.status_code == 201 and job_row(h, jid)["status"] == "cancelled"
    await run.run_job(row, wrow, client)                  # the stale claim: nothing is sent, nothing is written
    after = job_row(h, jid)
    assert after["status"] == "cancelled" and after["cloud_requests"] == 2 and after["error"] is None


async def test_run_on_this_mac_of_a_queued_link_job_without_audio_cancels_the_cloud_job(make_harness, groq, tmp_path,
                                                                                         monkeypatch):
    h, jid, wid = await interrupted_openai_job(make_harness, groq, tmp_path)
    h.svc.store.update(jid, source="link", source_url="https://example.test/a.mp3", audio_available=0)
    made = {}

    async def fake_link(**kw):
        made.update(kw)
        return {"id": "newlink"}
    monkeypatch.setattr(h.svc, "create_link_job", fake_link)
    out = await h.svc.retry(jid, worker_id=local_id(h))
    assert out == {"id": "newlink"} and made["worker_id"] == local_id(h)
    assert job_row(h, jid)["status"] == "cancelled" and not cloud_stt._PIECES
