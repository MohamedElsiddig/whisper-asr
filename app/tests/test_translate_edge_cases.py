"""Final-review edge cases of `/v1/audio/translations` (transcribe -> text model -> Whisper Large-v3 backup).

1. The hourly retention sweep (audio retention 0) skips a take the translation still holds — no 409 audio_gone.
2. Auto clean-up never runs on a held take, and a cleaned copy is dropped when the English replaces the segments.
3. A restart mid-flow: the orphan Large-v3 child is removed at boot (it never runs) and the audio hold is released.
4. Code = contract: every failed or abandoned translation removes the take's row, the transcription's failure and
   a request cancelled during the text-model step included.

Fakes only: the conftest worker and a fake text-model generate(). No LLM calls, no provider keys.
"""
import asyncio
import os
import shutil

import httpx

from whisper_app import audio_translate, retention
from whisper_app.main import create_app

from conftest import Lifespan, no_local_text_server
from test_translate_model import ENGLISH, LABEL_NOTE, text_model

FALLBACK = "translated by Whisper large-v3 (text model unavailable)"


async def _post(h, wav, **data):
    with open(wav, "rb") as f:
        return await h.client.post("/v1/audio/translations", files={"file": ("a.wav", f, "audio/wav")},
                                   data={"model": "whisper-1", **data})


async def _jobs(h):
    return (await h.client.get("/api/jobs")).json()["items"]


def _keep_zero_days(svc):
    """Audio retention 0 without the settings route's immediate sweep (the test sweeps when it wants to)."""
    svc.db.set_setting("audio_retention_days", 0)


# ------------------------------------------------------------------ 1. retention sweep vs a held take
async def test_sweep_skips_held_audio_until_released(h, wav):
    job = await h.wait_status((await h.upload(wav))["id"])
    path = h.svc.store.row(job["id"])["audio_path"]
    windows = {"audio_retention_days": 0, "transcript_retention_days": None, "document_retention_days": None}
    h.svc.runner.hold_audio(job["id"])
    assert job["id"] in h.svc.runner.held_ids()
    p = retention.sweep(h.svc.store, windows, data_dir=h.svc.settings.data_dir, delete_job=h.svc.delete,
                        publish=h.svc.runner.publish, skip=h.svc.runner.held_ids())
    assert p["audio"] == [] and os.path.exists(path)                 # held: left for the next sweep
    h.svc.runner.release_audio(job["id"])
    assert job["id"] not in h.svc.runner.held_ids()
    p = retention.sweep(h.svc.store, windows, data_dir=h.svc.settings.data_dir, delete_job=h.svc.delete,
                        publish=h.svc.runner.publish, skip=h.svc.runner.held_ids())
    assert not os.path.exists(path)


async def test_plan_skip_covers_every_window(h, wav):
    job = await h.wait_status((await h.upload(wav))["id"])
    windows = {"audio_retention_days": 0, "transcript_retention_days": 0, "document_retention_days": 0}
    assert job["id"] in retention.plan(h.svc.store, windows)["transcripts"]
    assert all(job["id"] not in ids for ids in retention.plan(h.svc.store, windows, skip={job["id"]}).values())


async def test_hourly_sweep_during_the_flow_does_not_take_the_backups_audio(h, wav):
    """The sweep fires between the transcription and the Large-v3 backup: the take is held, so no 409 audio_gone."""
    _keep_zero_days(h.svc)
    real, swept = h.svc.whisper_translate, []

    async def sweep_first(job_id, language=None):
        swept.append(h.svc.sweep_now())                       # what retention.run_forever calls every hour
        return await real(job_id, language=language)
    h.svc.whisper_translate = sweep_first
    r = await _post(h, wav)
    assert r.status_code == 200, r.text
    assert r.json()["served_by_note"] == FALLBACK
    assert swept and swept[0]["audio"] == []
    [row] = await _jobs(h)
    assert row["audio_available"] is False                    # released at the end: retention 0 as usual


# ------------------------------------------------------------------ 2. auto clean-up vs a translate take
async def test_auto_cleanup_skips_a_take_held_by_a_translation(h, wav, monkeypatch):
    calls = await text_model(h, monkeypatch)
    assert (await h.client.put("/api/textmodel", json={"cleanup_auto": True})).status_code == 200
    started = []
    monkeypatch.setattr(h.svc.cleanup, "start_auto", started.append)
    r = await _post(h, wav)
    assert r.status_code == 200 and r.json() == {"text": ENGLISH, "served_by_note": LABEL_NOTE}
    [take] = await _jobs(h)
    assert started == [] and len(calls) == 1                  # the text model translated once, never cleaned up
    # control: an ordinary finished job is still cleaned up automatically
    job = await h.wait_status((await h.upload(wav))["id"])
    assert started == [job["id"]] and take["id"] != job["id"]


async def test_settling_the_english_drops_a_cleaned_copy_of_the_spoken_text(h, wav):
    job = await h.wait_status((await h.upload(wav))["id"])
    h.svc.cleanup._write(job["id"], status="done", segments="[]", provider="lmstudio", model="m", batches=1,
                         batches_done=1, failed_batches=0, lines_changed=0, words_changed=0, error=None, sec=1.0)
    h.svc.store.update(job["id"], cleanup_status="done", cleanup_mode="cleaned")
    assert h.svc.cleanup.summary(job["id"]) is not None
    await audio_translate._settle(h.svc, job["id"], [{"start": 0.0, "end": 2.9, "text": ENGLISH}],
                                  source_text="x", model_note=LABEL_NOTE)
    row = h.svc.store.row(job["id"])
    assert h.svc.cleanup.summary(job["id"]) is None
    assert (row["cleanup_status"], row["cleanup_mode"]) == (None, "original")
    assert [s["text"] for s in h.svc.store.segments(job["id"])] == [ENGLISH]


# ------------------------------------------------------------------ 3. restart mid-flow
async def test_restart_mid_flow_removes_the_orphan_child_and_releases_the_hold(settings, fake_worker, wav):
    def app():
        return create_app(settings, worker=fake_worker, text_transport=httpx.MockTransport(no_local_text_server))

    # before the restart: a finished take whose audio was held for a backup
    app1 = app()
    async with Lifespan(app1):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app1), base_url="http://127.0.0.1:9000") as c:
            with open(wav, "rb") as f:
                take = (await c.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")})).json()
            for _ in range(500):
                if app1.state.services.store.row(take["id"])["status"] == "done":
                    break
                await asyncio.sleep(0.02)
    # the state the crash left: retention 0, the take's audio still on disk, its Large-v3 child mid-run
    app2 = app()
    svc = app2.state.services
    parent = svc.store.row(take["id"])
    assert parent["status"] == "done" and os.path.exists(parent["audio_path"])
    svc.db.set_setting("audio_retention_days", 0)
    child_audio = os.path.join(os.path.dirname(parent["audio_path"]), "child" + os.path.splitext(parent["audio_path"])[1])
    shutil.copyfile(parent["audio_path"], child_audio)
    child = svc.store.create(filename="a.wav", source="translate", size_bytes=1, audio_sec=parent["audio_sec"],
                             language_req="ar", prompt="", audio_path=child_audio, audio_mime=parent["audio_mime"],
                             model_req="large-v3", task="translate", parent_id=take["id"], status="running",
                             created_at=parent["created_at"])
    before = len(fake_worker.calls)
    async with Lifespan(app2):
        await asyncio.sleep(0.3)                                    # give the queue a chance to (wrongly) run it
        assert svc.store.row(child) is None and not os.path.exists(child_audio)
        assert all(call["task"] != "translate" for call in fake_worker.calls[before:])
        kept = svc.store.row(take["id"])
        assert kept is not None and kept["task"] == "transcribe"    # the take stays as its transcript
        assert kept["audio_available"] == 0 and not os.path.exists(parent["audio_path"])
        assert take["id"] not in svc.runner.held_ids()


async def test_recover_with_nothing_in_flight_is_a_no_op(h, wav):
    job = await h.wait_status((await h.upload(wav))["id"])
    assert audio_translate.recover(h.svc) == 0
    assert h.svc.store.row(job["id"]) is not None


# ------------------------------------------------------------------ 4. code = contract: a failed take leaves no row
async def test_a_failed_transcription_leaves_no_row(h, wav):
    h.worker.fail = "worker 500: kaput"
    r = await _post(h, wav)
    assert r.status_code == 500 and "kaput" in r.json()["error"]["message"]
    assert await _jobs(h) == []
    assert h.svc.runner.held_ids() == frozenset()


async def test_a_request_cancelled_during_the_text_model_leaves_no_row(h, wav, monkeypatch):
    calls = await text_model(h, monkeypatch, delay=30)
    request = asyncio.create_task(_post(h, wav))
    for _ in range(500):
        if calls:
            break
        await asyncio.sleep(0.02)
    assert calls, "the text model was never asked"
    request.cancel()
    try:
        await request
    except asyncio.CancelledError:
        pass
    assert await _jobs(h) == []
    assert h.svc.runner.held_ids() == frozenset()
