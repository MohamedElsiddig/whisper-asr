"""Watchdog: a stalled worker call (timeout) or 3 failed /health checks during a job -> POST /shutdown to the
native worker (the supervisor restarts it), the job is requeued from its last chunk, the restart is logged."""
import asyncio

from whisper_app import runner as runner_mod


async def test_timeout_restarts_worker_and_job_completes(h, wav):
    h.worker.stall_once = True
    done = await h.wait_status((await h.upload(wav))["id"])
    assert done["status"] == "done" and len(done["segments"]) == 2
    assert h.worker.shutdowns == 1                                    # POST /shutdown sent once
    await h.svc.health.refresh()                                     # sees the new process (pid changed)
    w = (await h.client.get("/api/health")).json()["worker"]
    assert w["restarts_today"] == 1 and w["last_restart_at"]
    assert w["restart_note"].startswith("worker restarted ") and len(w["restart_note"]) == len("worker restarted 08:00")
    assert "timed out" in w["last_restart_reason"]


async def test_health_failing_three_times_during_job(h, wav, monkeypatch):
    monkeypatch.setattr(runner_mod, "HEALTH_EVERY_SEC", 0.05)
    h.worker.gate = asyncio.Event()
    job = await h.upload(wav)
    while not h.worker.calls:
        await asyncio.sleep(0.02)
    h.worker.health_down = True                                       # wedged: /health stops answering
    for _ in range(200):
        if h.worker.shutdowns:
            break
        await asyncio.sleep(0.02)
    assert h.worker.shutdowns == 1
    h.worker.gate.set()
    done = await h.wait_status(job["id"])
    assert done["status"] == "done"
    assert len(h.worker.calls) == 2                                   # the chunk was requeued and redone


async def test_resume_from_last_chunk_after_restart(h, monkeypatch, tmp_path):
    """Long job: stall on chunk 2 -> restart -> chunk 1 is not redone."""
    import subprocess
    p = tmp_path / "long.ogg"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=1500:sample_rate=16000",
                    "-c:a", "libopus", "-b:a", "16k", str(p)], check=True)
    h.worker.segments_fn = lambda dur: [{"start": 0.0, "end": dur, "text": f"chunk of {round(dur)}"}]
    orig = h.worker.transcribe
    state = {"n": 0}

    async def transcribe(*a, **kw):
        state["n"] += 1
        if state["n"] == 2:
            h.worker.stall_once = True
        return await orig(*a, **kw)
    h.worker.transcribe = transcribe
    done = await h.wait_status((await h.upload(p, language="ar"))["id"], timeout=120)
    assert done["status"] == "done" and done["chunks_done"] == done["chunks_total"] == 2
    starts = [c["start_byte"] for c in h.worker.calls]
    assert starts[0] == 0 and len(starts) == 2 and starts[1] > 0       # chunk 1 kept, chunk 2 retried once
    assert h.worker.shutdowns == 1


async def test_no_restart_for_openai_compatible_or_healthy_jobs(h, wav):
    done = await h.wait_status((await h.upload(wav))["id"])
    assert done["status"] == "done" and h.worker.shutdowns == 0
    w = (await h.client.get("/api/health")).json()["worker"]
    assert w["restarts_today"] == 0 and w["restart_note"] is None
