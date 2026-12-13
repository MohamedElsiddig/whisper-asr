import asyncio
import os

import httpx

from whisper_app.main import create_app
from whisper_app.notes import BUILTIN_TEMPLATES
from whisper_app.rules import ARABIC_LEAD_IN, collapse_repeats, prepare_prompt


async def test_upload_transcribes_to_done(h, wav):
    job = await h.upload(wav, language="ar", prompt="Omar, Hassan")
    assert job["status"] in ("queued", "running")
    assert job["audio_sec"] == 3.0 and job["source"] == "upload"
    done = await h.wait_status(job["id"])
    assert done["status"] == "done", done
    assert done["progress"] == 1 and done["speed_x"] > 0 and done["processing_sec"] > 0
    # repeat-collapse post-filter applied, empty segment dropped, idx renumbered
    assert [s["text"] for s in done["segments"]] == ["مرحبا", "access to GoDaddy"]
    assert done["segment_count"] == 2 and [s["idx"] for s in done["segments"]] == [0, 1]
    call = h.worker.calls[0]
    assert call["language"] == "ar"
    assert call["prompt"] == ARABIC_LEAD_IN + "Omar, Hassan"   # Latin-only prompt with ar gets the lead-in
    assert call["bytes"] == 3 * 16000 * 4                          # float32 mono 16 kHz from ffmpeg


async def test_auto_language_detects_first(h, wav):
    job = await h.upload(wav, language="auto")
    done = await h.wait_status(job["id"])
    assert len(h.worker.detect_calls) == 1 and h.worker.calls[0]["language"] == "ar"
    assert done["language"] == "ar" and done["language_source"] == "detected"


def test_prompt_rules():
    assert prepare_prompt("ar", "") == ""
    assert prepare_prompt("ar", "خالد, GoDaddy") == "خالد, GoDaddy"  # already Arabic: unchanged
    assert prepare_prompt("en", "Omar") == "Omar"
    assert collapse_repeats("نعم نعم نعم نعم") == "نعم"
    assert collapse_repeats("one two") == "one two"


async def test_validation_errors(h, wav):
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data={"language": "fr"})
    assert r.status_code == 422
    r = await h.client.post("/api/jobs", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert r.status_code == 415
    r = await h.client.post("/api/jobs", files={"file": ("fake.mp3", b"not audio at all", "audio/mpeg")})
    assert r.status_code == 415 and "decodable" in r.json()["error"]
    assert "/data" not in r.json()["error"]          # internal upload path is not leaked (QA 2026-10-21)
    assert (await h.client.get("/api/jobs/NOPE")).status_code == 404


async def test_upload_too_large(make_harness, settings, wav):
    settings.max_upload_mb = 1
    h = await make_harness()
    r = await h.client.post("/api/jobs", files={"file": ("big.wav", b"\0" * (1024 * 1024 + 10), "audio/wav")})
    assert r.status_code == 413
    assert os.listdir(h.svc.uploads) == []


async def test_worker_offline_keeps_queued_then_drains(h, wav):
    h.worker.online = False
    await h.svc.health.refresh()
    health = (await h.client.get("/api/health")).json()
    assert health["status"] == "worker_offline" and health["worker"]["online"] is False
    job = await h.upload(wav)
    await asyncio.sleep(0.3)
    j = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert j["status"] == "queued" and j["queue_position"] == 1
    h.worker.online = True
    done = await h.wait_status(job["id"])
    assert done["status"] == "done"
    assert (await h.client.get("/api/health")).json()["status"] == "healthy"


async def test_worker_busy_is_retried(h, wav):
    h.worker.busy_times = 2
    done = await h.wait_status((await h.upload(wav))["id"])
    assert done["status"] == "done"


async def test_worker_error_fails_job_and_retry(h, wav):
    h.worker.fail = "worker 500: boom"
    job = await h.upload(wav)
    failed = await h.wait_status(job["id"])
    assert failed["status"] == "failed" and "boom" in failed["error"]
    h.worker.fail = None
    r = await h.client.post(f"/api/jobs/{job['id']}/retry")
    assert r.status_code == 201
    new = await h.wait_status(r.json()["id"])
    assert new["status"] == "done" and new["id"] != job["id"]


async def test_cancel_queued_and_running(h, wav):
    h.worker.gate = asyncio.Event()
    first = await h.upload(wav)
    await h.wait_status(first["id"], ("running",))
    second = await h.upload(wav)
    j2 = (await h.client.get(f"/api/jobs/{second['id']}")).json()
    assert j2["status"] == "queued" and j2["queue_position"] == 1 and j2["eta_sec"] is not None
    r = await h.client.post(f"/api/jobs/{second['id']}/cancel")
    assert r.json()["status"] == "cancelled"
    r = await h.client.post(f"/api/jobs/{first['id']}/cancel")
    assert r.json()["status"] == "running"            # cancelled after the worker call returns
    h.worker.gate.set()
    j1 = await h.wait_status(first["id"])
    assert j1["status"] == "cancelled" and j1["segments"] == []
    assert len(h.worker.calls) == 1                    # the cancelled queued job never reached the worker


async def test_progress_is_estimated_and_capped(h, wav):
    h.svc.store.default_speed_x = 1.0                  # 3 s audio -> expect ~3 s
    h.worker.gate = asyncio.Event()
    events = h.svc.broker.subscribe()
    job = await h.upload(wav)
    await asyncio.sleep(2.3)
    j = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert j["status"] == "running" and 0.3 < j["progress"] <= 0.95 and j["eta_sec"] is not None
    await asyncio.sleep(2.0)
    j = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert j["progress"] == 0.95                       # capped until done
    h.worker.gate.set()
    await h.wait_status(job["id"])
    seen = []
    while not events.empty():
        seen.append(events.get_nowait().split("\n", 1)[0])
    assert "event: job" in seen and "event: segments" in seen


async def test_restart_recovery_requeues_running(settings, fake_worker, wav, tmp_path):
    app = create_app(settings, worker=fake_worker, start_background=False)
    svc = app.state.services
    job_id = svc.store.create(filename="x.wav", source="upload", size_bytes=1, audio_sec=3, language_req="ar",
                              prompt="", audio_path=str(wav), audio_mime="audio/wav")
    svc.store.update(job_id, status="running", progress=0.5)
    svc.db.close()
    app2 = create_app(settings, worker=fake_worker)
    from conftest import Lifespan
    async with Lifespan(app2):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://t") as c:
            for _ in range(500):
                j = (await c.get(f"/api/jobs/{job_id}")).json()
                if j["status"] == "done":
                    break
                await asyncio.sleep(0.02)
            assert j["status"] == "done"


async def test_list_filters_and_cursor(h, wav):
    ids = []
    for _ in range(3):
        ids.append((await h.upload(wav))["id"])
    for i in ids:
        await h.wait_status(i)
    page1 = (await h.client.get("/api/jobs", params={"limit": 2})).json()
    assert [j["id"] for j in page1["items"]] == ids[::-1][:2] and page1["next_cursor"]
    page2 = (await h.client.get("/api/jobs", params={"limit": 2, "cursor": page1["next_cursor"]})).json()
    assert [j["id"] for j in page2["items"]] == [ids[0]] and page2["next_cursor"] is None
    assert len((await h.client.get("/api/jobs", params={"q": "GoDaddy"})).json()["items"]) == 3
    assert (await h.client.get("/api/jobs", params={"q": "nothing-like-this"})).json()["items"] == []
    assert len((await h.client.get("/api/jobs", params={"status": "done"})).json()["items"]) == 3
    assert (await h.client.get("/api/jobs", params={"status": "bogus"})).status_code == 422
    assert (await h.client.get("/api/jobs", params={"cursor": "%%%"})).status_code == 422


async def test_delete_removes_audio(h, wav):
    job = await h.wait_status((await h.upload(wav))["id"])
    path = h.svc.store.row(job["id"])["audio_path"]
    assert os.path.exists(path)
    assert (await h.client.delete(f"/api/jobs/{job['id']}")).status_code == 204
    assert not os.path.exists(path)
    assert (await h.client.get(f"/api/jobs/{job['id']}")).status_code == 404


async def test_stats_and_settings(h, wav):
    await h.wait_status((await h.upload(wav))["id"])
    st = (await h.client.get("/api/stats")).json()
    assert st["today"]["jobs"] == 1 and st["today"]["audio_sec"] == 3.0
    assert st["throughput"]["window_jobs"] == 1 and len(st["speed_series"]) == 1
    assert (await h.client.get("/api/settings")).json() == {
        "audio_retention_days": 7, "transcript_retention_days": None, "document_retention_days": None,
        "model_idle_unload_min": 5, "notes_auto_create": True, "note_templates": BUILTIN_TEMPLATES, "notes_auto_draft": True, "default_language": "auto", "filler_filter": True, "filler_call_rule": True, "echo_filter": True,
            "live_default": False, "live_latency": "balanced",
            "final_model": "turbo", "live_model": "turbo", "access_password_set": False,
            "parakeet_fallback_model": "large-v3", "parakeet_min_en_prob": 0.8,    # P11 MR
            "vocabulary_on": True, "vocabulary_budget_chars": 550,   # P3.8 S1
            "quiet_boost": "auto", "quiet_target_rms": 0.06,         # P3.8 S2
            "quiet_max_gain_db": 18.0, "quiet_min_snr_db": 12.0,
            "import_enabled": True, "import_max_minutes": 180, "import_max_mb": 1024,   # P3.8 S4
            # P3.8 S5 (written by PUT /api/textmodel, readable here)
            "text_model_source": "lmstudio", "text_model_base_url": "", "text_model_name": "",
            "text_model_provider_id": None, "text_model_cloud_allowed": False, "cleanup_auto": False,
            "translate_engine": "text", "translate_source": "same", "translate_model": "",   # Translate with
            # #44: the built-in's saved choice (written by PUT /api/textmodel, readable here)
            "builtin_model": None, "unload_whisper": None, "builtin_n_ctx": None,
            # P3.8 S7: meaning search (off by default; the model is the one baked into the image)
            "search_semantic": False,
            "search_embed_model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
            "job_default_worker": None,
            "dictation_history": True,                               # P8.1
            "dictation_live_preview": True,                          # P8.1 item 5
            "speakers_auto": True, "speakers_min_sec": 60,           # P4 S1
            "voice_match_threshold": 0.65, "speakers_engine": True,
            "app_published": "local"}                                # A76
    r = await h.client.put("/api/settings", json={"model_idle_unload_min": 1})
    assert r.json()["model_idle_unload_min"] == 1 and h.worker.config_calls[-1] == 1   # pushed to the worker
    assert (await h.client.put("/api/settings", json={"audio_retention_days": -1})).status_code == 422
    assert (await h.client.put("/api/settings", json={"default_language": "fr"})).status_code == 422


async def test_health_shape(h):
    body = (await h.client.get("/api/health")).json()
    assert body["status"] == "healthy"
    assert set(body) >= {"status", "worker", "app", "queue", "limits", "decoding"}
    assert body["worker"]["device"] == "Apple M5 Max" and body["limits"]["max_upload_mb"] == 5120


async def test_spa_placeholder_and_api_404(h):
    r = await h.client.get("/")
    assert r.status_code == 200 and "Whisper ASR" in r.text
    assert (await h.client.get("/api/nope")).status_code == 404
