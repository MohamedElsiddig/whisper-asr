"""P8.1 item 1 S2: re-transcribe and re-clean a dictation entry from the console, and `model` on job retry.

Fakes only (a fake worker, a fake `generate()` text model, a fake cloud provider for the refusal): no real keys,
no LM Studio, no paid call.
"""
import asyncio
import os

import pytest

from test_dictation_cleanup import configure
from test_dictations import ID, ID2, get_entry, jobs, say, tag
from test_translate_model import TURBO, text_model
from test_workers_cloud import add_cloud, fakes, hw  # noqa: F401  (fixtures)
from whisper_app.dictations import Dictations
from whisper_app.text_models import TextModelError

NEW = [{"start": 0.0, "end": 2.0, "text": "A better transcript of the take"}]


OTHER = "large-v3-turbo-ar"             # the second model a Mac can run


def second_model(h):
    h.worker.ar_listed = True
    h.worker.installed = {TURBO, OTHER}
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])


async def rerun(h, i=ID, **body):
    return await h.client.post(f"/api/dictations/{i}/retranscribe", json=body)


async def settled(h, i=ID, timeout=10.0):
    """The entry once its re-transcribe is no longer running."""
    for _ in range(int(timeout / 0.02)):
        e = await get_entry(h, i)
        if (e["steps"].get("retranscribe") or {}).get("status") != "running":
            return e
        await asyncio.sleep(0.02)
    raise AssertionError("the re-transcribe did not finish")


async def take(h, wav, i=ID, route="transcriptions", **more):
    r = await say(h, wav, route=route, headers=tag(i, **more))
    assert r.status_code == 200, r.text
    return await get_entry(h, i)


# ------------------------------------------------------------------ re-transcribe: the dictate entry
async def test_retranscribe_swaps_the_job_and_replaces_the_text(h, wav):
    second_model(h)
    first = await take(h, wav, **{"X-Dictation-Client": "mac/0.1.0"})
    old = h.svc.store.row(first["job_id"])
    h.svc.dictations.set_steps(ID, paste={"status": "pasted", "at": "x", "via": "cmd-v"},
                               cleanup={"status": "ok", "at": "x", "style": "formal"})
    h.svc.dictations._write(ID, cleaned_text="old cleaned", delivered="cleaned")
    h.worker.segments = NEW
    r = await rerun(h, model="turbo-ar")
    assert r.status_code == 202 and r.headers["cache-control"] == "no-store"
    running = r.json()
    assert running["status"] == "running" and running["steps"]["retranscribe"]["status"] == "running"
    assert running["steps"]["retranscribe"]["model"] == "turbo-ar" and running["steps"]["retranscribe"]["job_id"]
    e = await settled(h)
    assert e["steps"]["retranscribe"]["status"] == "ok" and e["status"] == "ok"
    assert e["job_id"] != first["job_id"] and e["text"]["spoken"] == "A better transcript of the take"
    assert e["text"]["cleaned"] is None and e["attempts"] == 1 and e["model"] == "turbo-ar"
    assert e["steps"]["transcribe"]["status"] == "ok" and "cleanup" not in e["steps"]
    # nothing is pasted: the original paste outcome and what was delivered stay as they were
    assert e["steps"]["paste"]["via"] == "cmd-v" and e["text"]["delivered"] == "cleaned"
    assert h.worker.calls[-1]["model"] == OTHER
    assert h.svc.store.row(first["job_id"]) is None and not os.path.exists(old["audio_path"])   # the old job and audio
    assert [j["id"] for j in await jobs(h)] == [e["job_id"]] and (await jobs(h))[0]["source"] == "dictation"


async def test_retranscribe_defaults_to_turbo_where_cohere_is_missing(h, wav):
    await take(h, wav)
    assert (await rerun(h)).status_code == 202
    e = await settled(h)
    assert e["steps"]["retranscribe"]["model"] == "turbo" and h.worker.calls[-1]["model"] == TURBO
    assert (await rerun(h, model="large-v3")).status_code == 202          # a retired name: the same default
    assert (await settled(h))["steps"]["retranscribe"]["model"] == "turbo"


async def test_retranscribe_language(h, wav):
    await take(h, wav)
    assert (await rerun(h, language="en")).status_code == 202
    e = await settled(h)
    assert h.svc.store.row(e["job_id"])["language_req"] == "en" and e["language"] == "en"


async def test_retranscribe_on_an_explicit_local_worker(h, wav):
    await take(h, wav)
    wid = h.svc.workers.default()["id"]
    assert (await rerun(h, worker_id=wid)).status_code == 202
    assert (await settled(h))["steps"]["retranscribe"]["status"] == "ok"


async def test_retranscribe_with_cleanup_runs_the_clean_up_again(h, wav, monkeypatch):
    await take(h, wav)
    h.svc.dictations.set_steps(ID, cleanup={"status": "ok", "at": "x", "style": "formal"})
    h.svc.dictations._write(ID, cleaned_text="stale")
    calls = await configure(h, monkeypatch, "Fresh cleaned text.")
    h.worker.segments = NEW
    assert (await rerun(h, cleanup=True)).status_code == 202
    e = await settled(h)
    for _ in range(100):                                          # the clean-up runs right after the swap
        e = await get_entry(h)
        if e["text"]["cleaned"]:
            break
        await asyncio.sleep(0.02)
    assert e["text"]["cleaned"] == "Fresh cleaned text." and e["text"]["copy"] == "Fresh cleaned text."
    assert e["steps"]["cleanup"]["status"] == "ok" and e["steps"]["cleanup"]["style"] == "formal"   # the last style
    assert calls[0]["user"] == "A better transcript of the take"
    assert (await rerun(h, cleanup=True, style="light")).status_code == 202
    await settled(h)
    for _ in range(100):
        if (await get_entry(h))["steps"].get("cleanup", {}).get("style") == "light":
            break
        await asyncio.sleep(0.02)
    assert (await get_entry(h))["steps"]["cleanup"]["style"] == "light"


async def test_a_failed_clean_up_never_undoes_the_retranscribe(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, TextModelError("boom", 500))
    h.worker.segments = NEW
    assert (await rerun(h, cleanup=True)).status_code == 202
    for _ in range(200):
        e = await get_entry(h)
        if (e["steps"].get("cleanup") or {}).get("status") == "failed":
            break
        await asyncio.sleep(0.02)
    assert e["steps"]["retranscribe"]["status"] == "ok" and e["steps"]["cleanup"]["code"] == "model_failed"
    assert e["text"]["spoken"] == "A better transcript of the take" and e["status"] == "partial"


async def test_cleanup_true_without_a_local_text_model_is_409_before_anything_runs(h, wav):
    first = await take(h, wav)
    r = await rerun(h, cleanup=True)
    assert r.status_code == 409 and r.json()["code"] == "no_text_model"
    assert [j["id"] for j in await jobs(h)] == [first["job_id"]]
    assert "retranscribe" not in (await get_entry(h))["steps"]


async def test_cleanup_true_with_a_cloud_text_model_is_refused(h, wav, monkeypatch):
    await take(h, wav)
    h.svc.db.set_setting("text_model_cloud_allowed", True)
    monkeypatch.setattr(h.svc.text_models, "ready", lambda source=None: (True, None))
    monkeypatch.setattr(h.svc.text_models, "config", lambda source=None: {"source": "cloud", "model": "x"})
    r = await rerun(h, cleanup=True)
    assert r.status_code == 409 and r.json()["code"] == "no_text_model"


# ------------------------------------------------------------------ re-transcribe: failures and refusals
async def test_a_failed_retranscribe_keeps_the_old_job_and_text(h, wav):
    first = await take(h, wav)
    h.worker.fail = "worker 500: kaput"
    assert (await rerun(h)).status_code == 202
    e = await settled(h)
    assert e["steps"]["retranscribe"]["status"] == "failed" and "kaput" in e["steps"]["retranscribe"]["error"]
    assert e["steps"]["retranscribe"]["code"] and e["job_id"] == first["job_id"] and e["status"] == "ok"
    assert e["text"]["spoken"] == first["text"]["spoken"] and e["steps"]["transcribe"]["status"] == "ok"
    assert [j["id"] for j in await jobs(h)] == [first["job_id"]]                  # the new job is gone
    h.worker.fail = None
    assert (await rerun(h)).status_code == 202                                     # and it can be tried again
    assert (await settled(h))["steps"]["retranscribe"]["status"] == "ok"


async def test_a_cancelled_new_job_is_a_failed_retranscribe(h, wav):
    first = await take(h, wav)
    h.worker.gate = asyncio.Event()
    r = await rerun(h)
    new = r.json()["steps"]["retranscribe"]["job_id"]
    for _ in range(100):
        await asyncio.sleep(0.02)
        if h.svc.store.row(new)["status"] == "running":
            break
    await h.client.post(f"/api/jobs/{new}/cancel")
    h.worker.gate.set()
    e = await settled(h)
    assert e["steps"]["retranscribe"]["status"] == "failed" and e["job_id"] == first["job_id"]


async def test_with_the_worker_offline_the_new_job_queues_like_any_retry(h, wav):
    first = await take(h, wav)
    h.worker.online = False
    r = await rerun(h)
    assert r.status_code == 202 and r.json()["status"] == "running"
    assert h.svc.store.row(r.json()["steps"]["retranscribe"]["job_id"])["status"] == "queued"
    await asyncio.sleep(0.2)
    assert (await get_entry(h))["job_id"] == first["job_id"]
    h.worker.online = True
    h.worker.segments = NEW
    e = await settled(h, timeout=20)
    assert e["steps"]["retranscribe"]["status"] == "ok" and e["text"]["spoken"] == "A better transcript of the take"


async def test_unknown_entry_and_running_entry(h, wav):
    r = await rerun(h, "nothing-here-1")
    assert r.status_code == 404 and r.json()["code"] == "not_found" and set(r.json()) == {"error", "detail", "code"}
    h.worker.gate = asyncio.Event()
    task = asyncio.create_task(say(h, wav, headers=tag()))
    for _ in range(100):
        await asyncio.sleep(0.02)
        if h.svc.dictations.row(ID):
            break
    r = await rerun(h)
    assert r.status_code == 409 and r.json()["code"] == "running"
    h.worker.gate.set()
    await task
    assert (await rerun(h)).status_code == 202
    assert (await rerun(h)).json()["code"] == "running"                             # a re-transcribe is running
    await settled(h)


async def test_audio_gone_is_409(h, wav):
    h.svc.db.set_setting("audio_retention_days", 0)
    first = await take(h, wav)
    assert first["audio_available"] is False
    r = await rerun(h)
    assert r.status_code == 409 and r.json()["code"] == "audio_gone"
    assert "retranscribe" not in (await get_entry(h))["steps"]


@pytest.mark.parametrize("body,status,code", [
    ({"model": "gpt-9"}, 422, "bad_model"), ({"language": "fr"}, 422, "bad_language"),
    ({"nope": 1}, 422, "bad_request"), ({"cleanup": "yes"}, 422, "bad_request"), ({"style": "wild"}, 422, "bad_request"),
    ({"model": 5}, 422, "bad_request"), ({"worker_id": "missing-worker"}, 422, "unknown_worker"),
    ({"model": "turbo-ar", "language": "en"}, 409, "language_unsupported"),
])
async def test_retranscribe_refusals(h, wav, body, status, code):
    first = await take(h, wav)
    r = await rerun(h, **body)
    assert (r.status_code, r.json()["code"]) == (status, code), r.text
    assert [j["id"] for j in await jobs(h)] == [first["job_id"]]                    # nothing was started


async def test_retranscribe_model_not_installed(h, wav):
    second_model(h)
    await take(h, wav)
    h.worker.installed = {TURBO}           # listed, not downloaded
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])
    r = await rerun(h, model="turbo-ar")
    assert r.status_code == 409 and r.json()["code"] == "model_not_installed"


async def test_a_disabled_worker_is_unknown(h, wav):
    await take(h, wav)
    wid = h.svc.workers.default()["id"]
    h.svc.db.execute("UPDATE workers SET enabled=0 WHERE id=?", (wid,))
    r = await rerun(h, worker_id=wid)
    assert r.status_code == 422 and r.json()["code"] == "unknown_worker"


async def test_cloud_worker_id_is_cloud_not_allowed(hw, wav):
    cloud = await add_cloud(hw)
    assert (await say(hw, wav, headers=tag())).status_code == 200
    r = await rerun(hw, worker_id=cloud["id"])
    assert r.status_code == 422 and r.json()["code"] == "cloud_not_allowed"


# ------------------------------------------------------------------ re-transcribe: translate entries
async def test_a_translate_entry_re_runs_the_english_order(h, wav, monkeypatch):
    await text_model(h, monkeypatch, "Hello, a better take")
    await say(h, wav, route="translations", headers=tag())
    first = await get_entry(h)
    assert first["steps"]["translate"]["path"] == "text_model"
    h.worker.segments = NEW
    await text_model(h, monkeypatch, "A new English reading")
    assert (await rerun(h)).status_code == 202
    e = await settled(h)
    assert e["steps"]["retranscribe"]["status"] == "ok" and e["job_id"] != first["job_id"]
    assert e["text"]["spoken"] == "A better transcript of the take" and e["text"]["translated"] == "A new English reading"
    assert e["steps"]["translate"]["status"] == "ok" and e["steps"]["translate"]["path"] == "text_model"
    assert h.svc.store.row(first["job_id"]) is None
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM jobs WHERE source='translate'")["n"] == 0
    assert len(await jobs(h)) == 1


async def test_a_translate_entry_to_another_target_re_runs_the_translate_prompt(h, wav, monkeypatch):
    await say(h, wav, headers=tag(**{"X-Dictation-Mode": "translate", "X-Dictation-Target": "fr"}))
    h.svc.dictations._write(ID, translated_text="vieux")
    calls = await text_model(h, monkeypatch, "Une meilleure transcription")
    h.worker.segments = NEW
    assert (await rerun(h)).status_code == 202
    e = await settled(h)
    assert e["text"]["translated"] == "Une meilleure transcription" and e["text"]["spoken"].startswith("A better")
    assert e["steps"]["translate"]["status"] == "ok" and e["target"] == "fr" and e["mode"] == "translate"
    assert calls[-1]["user"] == "A better transcript of the take" and "French" in calls[-1]["system"]


async def test_a_failed_translation_keeps_the_old_entry(h, wav, monkeypatch):
    await say(h, wav, headers=tag(**{"X-Dictation-Mode": "translate", "X-Dictation-Target": "fr"}))
    h.svc.dictations._write(ID, translated_text="vieux")
    first = await get_entry(h)
    h.worker.segments = NEW                                           # no text model: the translate prompt is a 409
    assert (await rerun(h)).status_code == 202
    e = await settled(h)
    assert e["steps"]["retranscribe"]["status"] == "failed" and e["steps"]["retranscribe"]["code"] == "no_text_model"
    assert e["job_id"] == first["job_id"] and e["text"]["translated"] == "vieux"
    assert [j["id"] for j in await jobs(h)] == [first["job_id"]]


async def test_a_translate_entry_refuses_a_model_that_cannot_translate(h, wav):
    await say(h, wav, route="translations", headers=tag())
    r = await rerun(h, model="turbo-ar", language="ar")
    assert r.status_code == 409 and r.json()["code"] == "task_unsupported"


# ------------------------------------------------------------------ a restart mid re-transcribe
async def test_boot_recovery_marks_a_running_retranscribe_failed(h, wav):
    first = await take(h, wav)
    h.worker.gate = asyncio.Event()
    r = await rerun(h)
    new = r.json()["steps"]["retranscribe"]["job_id"]
    for t in list(h.svc.dictations.tasks):                                         # the app "stops"
        t.cancel()
    await asyncio.gather(*h.svc.dictations.tasks, return_exceptions=True)
    assert (await get_entry(h))["steps"]["retranscribe"]["status"] == "running"
    assert Dictations(h.svc).recover() == 1
    e = await get_entry(h)
    assert e["steps"]["retranscribe"]["status"] == "failed" and e["steps"]["retranscribe"]["code"] == "interrupted"
    assert e["job_id"] == first["job_id"] and h.svc.store.row(new) is None
    h.worker.gate.set()


# ------------------------------------------------------------------ POST /api/jobs/{id}/retry gets `model`
async def test_job_retry_takes_a_model(h, wav):
    second_model(h)
    job = await h.upload(wav)
    await h.wait_status(job["id"])
    r = await h.client.post(f"/api/jobs/{job['id']}/retry", json={"model": "turbo-ar"})
    assert r.status_code == 201 and r.json()["model_requested"] == "turbo-ar"
    new = await h.wait_status(r.json()["id"])
    assert new["model"] == "turbo-ar" and h.worker.calls[-1]["model"] == OTHER
    r = await h.client.post(f"/api/jobs/{job['id']}/retry", json={})
    assert r.status_code == 201 and r.json()["model_requested"] == "turbo"          # unchanged: the original's


@pytest.mark.parametrize("body,status,code", [
    ({"model": "gpt-9"}, 422, "bad_model"),
    ({"model": "turbo-ar", "language": "en"}, 409, "language_unsupported"),
])
async def test_job_retry_model_refusals(h, wav, body, status, code):
    job = await h.upload(wav)
    await h.wait_status(job["id"])
    r = await h.client.post(f"/api/jobs/{job['id']}/retry", json=body)
    assert (r.status_code, r.json()["code"]) == (status, code), r.text


async def test_job_retry_model_not_installed(h, wav):
    second_model(h)
    job = await h.upload(wav)
    await h.wait_status(job["id"])
    h.worker.installed = {TURBO}           # listed, not downloaded
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])
    r = await h.client.post(f"/api/jobs/{job['id']}/retry", json={"model": "turbo-ar"})
    assert r.status_code == 409 and r.json()["code"] == "model_not_installed"


# ------------------------------------------------------------------ re-clean
async def clean(h, i=ID, **body):
    return await h.client.post(f"/api/dictations/{i}/cleanup", json=body)


async def test_reclean_stores_the_new_text(h, wav, monkeypatch):
    await take(h, wav)
    calls = await configure(h, monkeypatch, "So the spoken words about GoDaddy are clean.")
    r = await clean(h, style="standard", timeout_sec=15)
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    e = r.json()
    assert e["text"]["cleaned"] == "So the spoken words about GoDaddy are clean." and e["text"]["copy"] == e["text"]["cleaned"]
    assert e["steps"]["cleanup"]["status"] == "ok" and e["steps"]["cleanup"]["style"] == "standard"
    assert calls[0]["user"] == "مرحبا access to GoDaddy" and calls[0]["timeout"] == 15.0
    # the default style is the last one used; default timeout 30
    await clean(h, style="formal")
    await clean(h)
    assert (await get_entry(h))["steps"]["cleanup"]["style"] == "formal" and calls[-1]["timeout"] == 30.0


async def test_reclean_a_refused_reply_clears_the_cleaned_text(h, wav, monkeypatch):
    await take(h, wav)
    await configure(h, monkeypatch, "Cleaned once here for GoDaddy")
    await clean(h)
    assert (await get_entry(h))["text"]["cleaned"]
    await configure(h, monkeypatch, "   ")
    r = await clean(h)
    assert r.status_code == 200 and r.json()["text"]["cleaned"] is None
    assert r.json()["steps"]["cleanup"]["status"] == "refused" and r.json()["steps"]["cleanup"]["reason"] == "guard:empty"


async def test_reclean_cleans_the_translation_when_there_is_one(h, wav, monkeypatch):
    await say(h, wav, headers=tag(**{"X-Dictation-Mode": "translate", "X-Dictation-Target": "fr"}))
    h.svc.dictations._write(ID, translated_text="Bonjour tout le monde")
    calls = await configure(h, monkeypatch, "Bonjour, tout le monde.")
    assert (await clean(h)).status_code == 200
    assert calls[0]["user"] == "Bonjour tout le monde"


async def test_reclean_refusals(h, wav, monkeypatch):
    r = await clean(h, "nope")
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    await take(h, wav)
    r = await clean(h)
    assert r.status_code == 409 and r.json()["code"] == "no_text_model"
    for body in ({"style": "wild"}, {"timeout_sec": 2}, {"timeout_sec": 121}, {"timeout_sec": "9"},
                 {"timeout_sec": True}, {"nope": 1}):
        r = await clean(h, **body)
        assert (r.status_code, r.json()["code"]) == (422, "bad_request"), body
    await configure(h, monkeypatch, TextModelError("boom", 500))
    r = await clean(h)
    assert r.status_code == 502 and r.json()["code"] == "model_failed"
    assert "cleanup" not in (await get_entry(h))["steps"]                           # an error leaves the entry as it was


async def test_reclean_echo_and_no_text_and_running(h, wav, monkeypatch):
    for term in ("GoDaddy", "Nvidia", "Hermes"):
        await h.client.post("/api/vocabulary", json={"term": term, "kind": "org"})
    await configure(h, monkeypatch)
    h.worker.segments = [{"start": 0.0, "end": 2.0, "text": "GoDaddy, Nvidia, Hermes."}]
    await take(h, wav)
    r = await clean(h)
    assert r.status_code == 422 and r.json()["code"] == "dictionary_echo"
    # no text: a take whose transcription failed
    h.worker.fail = "worker 500: kaput"
    await say(h, wav, headers=tag(ID2))
    r = await clean(h, ID2)
    assert r.status_code == 409 and r.json()["code"] == "no_text"
    # running: a job still queued
    h.worker.fail = None
    h.worker.gate = asyncio.Event()
    task = asyncio.create_task(say(h, wav, headers=tag("running-take-1")))
    for _ in range(100):
        await asyncio.sleep(0.02)
        if h.svc.dictations.row("running-take-1"):
            break
    r = await clean(h, "running-take-1")
    assert r.status_code == 409 and r.json()["code"] == "running"
    h.worker.gate.set()
    await task


async def test_reclean_refuses_a_cloud_text_model(h, wav, monkeypatch):
    await take(h, wav)
    monkeypatch.setattr(h.svc.text_models, "ready", lambda source=None: (True, None))
    monkeypatch.setattr(h.svc.text_models, "config", lambda source=None: {"source": "cloud", "model": "x"})
    r = await clean(h)
    assert r.status_code == 409 and r.json()["code"] == "no_text_model"


async def test_reclean_uses_the_gpu_share_scope_and_never_logs_the_text(h, wav, monkeypatch, caplog):
    caplog.set_level("DEBUG")
    await take(h, wav)
    await configure(h, monkeypatch, "Private reply words.")
    seen = {}
    real = h.svc.gpu_share.for_text

    def spy(config, task=None, **kw):
        seen["task"] = task
        return real(config, task=task, **kw)

    monkeypatch.setattr(h.svc.gpu_share, "for_text", spy)
    assert (await clean(h)).status_code == 200
    assert seen["task"] == "dictation-cleanup" and "Private reply" not in caplog.text


async def test_two_concurrent_retranscribes_start_one_job(h, wav):
    first = await take(h, wav)
    h.worker.gate = asyncio.Event()
    a, b = await asyncio.gather(rerun(h), rerun(h))
    assert sorted([a.status_code, b.status_code]) == [202, 409]
    assert {a.json().get("code"), b.json().get("code")} >= {"running"}
    assert len(await jobs(h)) == 2                                         # the old job and exactly one new
    r = await h.client.post("/api/dictations/clear", json={"confirm": True})
    assert r.status_code == 409 and r.json()["code"] == "running"           # a clear sees it too
    h.worker.gate.set()
    e = await settled(h)
    assert e["steps"]["retranscribe"]["status"] == "ok" and e["job_id"] != first["job_id"]


async def test_a_refused_start_leaves_no_running_marker(h, wav):
    second_model(h)
    await take(h, wav)
    h.worker.installed = {TURBO}           # listed, not downloaded
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])
    assert (await rerun(h, model="turbo-ar")).status_code == 409
    assert "retranscribe" not in (await get_entry(h))["steps"]
    assert (await rerun(h)).status_code == 202                              # not stuck as running
    await settled(h)
