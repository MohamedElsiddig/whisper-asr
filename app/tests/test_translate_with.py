"""'Translate with' (owner, 13 Dec): `translate_engine` text|whisper (+ `translate_source`/`translate_model`).

Text = the text model translates and never falls back to Large-v3; Whisper = Large-v3's translate task, no
text-model call. Fakes only: a fake worker and a fake `generate()`; no live worker, no LLM, no provider keys."""
import asyncio

import pytest

from whisper_app.models import MODELS

from test_cohere_jobs import rig
from test_parakeet_routing import _use_remote, _v1
from test_translate_model import ENGLISH, SPOKEN, _post, _seq, text_model

TURBO = MODELS["turbo"]


async def engine(h, value="whisper", **more):
    r = await h.client.put("/api/textmodel", json={"translate_engine": value, **more})
    assert r.status_code == 200, r.text
    return r.json()


async def _job_note(h, job_id, timeout=5.0):
    """The console job once the background translation has written its `model_note`."""
    for _ in range(int(timeout / 0.05)):
        job = (await h.client.get(f"/api/jobs/{job_id}")).json()
        if job.get("model_note"):
            return job
        await asyncio.sleep(0.05)
    raise AssertionError("no model_note")


# ------------------------------------------------------------------ the settings
async def test_defaults_roundtrip_and_validation(h):
    s = (await h.client.get("/api/textmodel")).json()
    assert (s["translate_engine"], s["translate_source"], s["translate_model"]) == ("text", "same", "")
    s = await engine(h, "whisper", translate_source="ollama", translate_model="  qwen  ")
    assert (s["translate_engine"], s["translate_source"], s["translate_model"]) == ("whisper", "ollama", "qwen")
    for bad in ({"translate_engine": "gpt"}, {"translate_source": "builtin"}, {"translate_source": "x"},
                {"translate_model": 5}):
        r = await h.client.put("/api/textmodel", json=bad)
        assert r.status_code == 422, bad
    assert (await h.client.get("/api/settings")).json()["translate_engine"] == "whisper"


# ------------------------------------------------------------------ /v1/audio/translations
@pytest.mark.parametrize("prefix", ["/v1", "/openai/v1"])
async def test_whisper_engine_translates_on_large_v3_with_no_text_model_call(h, wav, monkeypatch, prefix):
    calls = await text_model(h, monkeypatch)
    await engine(h)
    r = await _post(h, wav, prefix=prefix, model="large-v3-turbo")           # a dictation-style request
    assert r.status_code == 200 and r.json()["served_by_note"] == "translated by Whisper large-v3"
    assert calls == [] and "translate" in {task for _, task in _seq(h)}


async def test_whisper_engine_without_large_v3_is_a_409_naming_the_setting(h, wav, monkeypatch):
    calls = await text_model(h, monkeypatch)
    await engine(h)
    h.worker.installed = {TURBO}
    r = await _post(h, wav, model="large-v3-turbo")
    err = r.json()["error"]
    assert r.status_code == 409 and err["code"] == "model_not_installed"
    assert "System → Models" in err["message"] and "Translate with" in err["message"] and "Text & documents" in err["message"]
    assert calls == [] and h.worker.calls == []     # refused before any transcription, no worker call


async def test_text_engine_translates_a_dictation_request(h, wav, monkeypatch):
    calls = await text_model(h, monkeypatch)
    r = await _post(h, wav, model="large-v3-turbo")
    assert r.status_code == 200 and r.json()["text"] == ENGLISH and len(calls) == 1
    assert all(task == "transcribe" for _, task in _seq(h))


async def test_text_engine_without_a_text_model_is_an_error_not_large_v3(h, wav):
    r = await _post(h, wav, model="large-v3-turbo")                          # nothing configured
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_text_model"
    assert r.json()["error"]["message"].startswith("Couldn't translate — ")
    assert all(task == "transcribe" for _, task in _seq(h))                  # no Large-v3 translate call
    assert (await h.client.get("/api/jobs")).json()["items"] == []           # the failed take leaves no row


async def test_text_engine_failure_is_a_502_with_the_reason(h, wav, monkeypatch):
    from whisper_app.text_models import TextModelError
    await text_model(h, monkeypatch, TextModelError(502, "LM Studio fell over"))
    r = await _post(h, wav)
    err = r.json()["error"]
    assert r.status_code == 502 and err["code"] == "text_model_failed" and "LM Studio fell over" in err["message"]
    assert all(task == "transcribe" for _, task in _seq(h))


async def test_cohere_by_engine(make_harness, wav, monkeypatch):
    h, stt, w = await rig(make_harness)
    await _use_remote(h, w)
    await text_model(h, monkeypatch)
    r = await _v1(h, wav, "translations", model="cohere")                    # text: allowed (it only transcribes)
    assert r.status_code == 200, r.text
    await engine(h)
    r = await _v1(h, wav, "translations", model="cohere")                    # whisper: Cohere can't translate
    assert r.status_code == 400 and r.json()["error"]["code"] == "task_unsupported"


# ------------------------------------------------------------------ translate_source / translate_model
async def test_translate_source_override_is_used(h, wav, monkeypatch):
    await text_model(h, monkeypatch)                                         # saved: lmstudio / qwen2.5-7b-instruct
    seen = []

    async def generate(system, user, max_tokens=None, timeout=None, config=None):
        seen.append(config)
        return ENGLISH
    monkeypatch.setattr(h.svc.text_models, "generate", generate)

    async def probe(source, refresh=False):
        return {"running": True, "models": [{"id": "gemma"}]}
    monkeypatch.setattr(h.svc.text_models, "probe", probe)
    await engine(h, "text", translate_source="lmstudio", translate_model="gemma")
    assert (await _post(h, wav)).status_code == 200
    assert seen[0]["model"] == "gemma" and seen[0]["override"] is True
    # /v1/text/translate honours it too
    r = await h.client.post("/v1/text/translate", json={"text": "مرحبا", "target": "fr"})
    assert r.status_code == 200 and seen[1]["model"] == "gemma"
    await engine(h, "text", translate_model="")                              # the saved model of the same source
    assert (await _post(h, wav)).status_code == 200 and seen[2]["model"] == "qwen2.5-7b-instruct"


async def test_cloud_translate_source_is_refused_unless_allowed(h, wav, monkeypatch):
    calls = await text_model(h, monkeypatch)
    await engine(h, "text", translate_source="cloud")
    r = await _post(h, wav)
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_text_model" and calls == []
    r = await h.client.post("/v1/text/translate", json={"text": "مرحبا", "target": "fr"})
    assert r.status_code == 409 and calls == []
    # allowed: the run uses the cloud config (the provider itself is faked)
    await h.client.put("/api/textmodel", json={"cloud_allowed": True})
    seen = []

    async def run_config(source=None, model=None, provider_id=None):
        return {"source": "cloud", "model": "fake", "model_label": "fake", "override": True, "cloud_allowed": True}

    async def generate(system, user, max_tokens=None, timeout=None, config=None):
        seen.append(config)
        return ENGLISH
    monkeypatch.setattr(h.svc.text_models, "run_config", run_config)
    monkeypatch.setattr(h.svc.text_models, "generate", generate)
    assert (await _post(h, wav)).status_code == 200 and seen[0]["source"] == "cloud"


async def test_a_saved_cloud_model_is_still_refused_for_dictation(h, wav, monkeypatch):
    await h.client.put("/api/textmodel", json={"source": "cloud", "cloud_allowed": True})
    monkeypatch.setattr(h.svc.text_models, "ready", lambda source=None: (True, None))
    r = await _post(h, wav)
    assert r.status_code == 409 and "D3" in r.json()["error"]["message"]


# ------------------------------------------------------------------ the console job (/api/jobs task=translate)
def _numbered(system, user):
    return "\n".join(f"[{i}] EN{i}" for i in range(1, user.count("\n[") + 2))


async def test_console_translate_keeps_each_segments_times(h, wav, monkeypatch):
    calls = await text_model(h, monkeypatch, _numbered)
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    done = await _job_note(h, job["id"])
    assert done["task"] == "translate" and done["model_note"].startswith("transcribed by ")
    assert done["model_note"].endswith("translated by qwen2.5-7b-instruct")
    segs = (await h.client.get(f"/api/jobs/{job['id']}")).json()["segments"]
    assert [(s["start"], s["end"], s["text"]) for s in segs] == [(0.0, 1.5, "EN1"), (1.5, 2.9, "EN2")]
    assert len(calls) == 1 and all(task == "transcribe" for _, task in _seq(h))
    assert (await h.client.get(f"/api/jobs/{job['id']}")).json()["source_text"] == SPOKEN


async def test_console_translate_parse_failure_keeps_the_transcript(h, wav, monkeypatch):
    await text_model(h, monkeypatch, "sorry, I can't")
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    done = await _job_note(h, job["id"])
    assert done["model_note"].startswith("Couldn't translate — ")
    segs = (await h.client.get(f"/api/jobs/{job['id']}")).json()["segments"]
    assert [s["text"] for s in segs] == ["مرحبا", "access to GoDaddy"]


async def test_console_translate_without_a_text_model_says_why(h, wav):
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    done = await _job_note(h, job["id"])
    assert done["model_note"].startswith("Couldn't translate — ") and done["segment_count"] == 2


async def test_console_translate_skips_english(h, wav, monkeypatch):
    calls = await text_model(h, monkeypatch, _numbered)
    h.worker.detected = "en"
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    assert (await _job_note(h, job["id"]))["model_note"] == "already English" and calls == []


async def test_console_translate_whisper_engine_is_unchanged(h, wav, monkeypatch):
    calls = await text_model(h, monkeypatch)
    await engine(h)
    job = await h.upload(wav, task="translate")
    done = await h.wait_status(job["id"])
    assert done["task"] == "translate" and h.worker.calls[-1]["task"] == "translate" and calls == []


async def test_retry_of_a_translated_console_job_translates_with_the_text_model_again(h, wav, monkeypatch):
    calls = await text_model(h, monkeypatch, _numbered)
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    await _job_note(h, job["id"])
    retry = (await h.client.post(f"/api/jobs/{job['id']}/retry")).json()
    await h.wait_status(retry["id"])
    again = await _job_note(h, retry["id"])
    assert again["task"] == "translate" and again["model_note"].endswith("translated by qwen2.5-7b-instruct")
    assert len(calls) == 2 and all(task == "transcribe" for _, task in _seq(h))


async def test_translate_after_is_set_at_creation_before_the_runner_sees_the_job(h, wav, monkeypatch):
    seen = []          # (translate_after of the newest job) at the moment the runner is notified
    monkeypatch.setattr(h.svc.runner, "notify", lambda: seen.append(
        h.svc.db.one("SELECT translate_after FROM jobs ORDER BY created_at DESC LIMIT 1")["translate_after"]))
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    await h.client.post(f"/api/jobs/{job['id']}/retry")                  # the retry path sets it at creation too
    assert seen[0] == 1 and seen[-1] == 1


async def test_a_failed_console_translation_is_translated_again_by_retry(h, wav, monkeypatch):
    await text_model(h, monkeypatch, "sorry, I can't")
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    assert (await _job_note(h, job["id"]))["model_note"].startswith("Couldn't translate — ")
    assert h.svc.store.row(job["id"])["translate_after"] == 1               # the intent survives the failure
    await text_model(h, monkeypatch, _numbered)
    retry = (await h.client.post(f"/api/jobs/{job['id']}/retry")).json()
    await h.wait_status(retry["id"])
    again = await _job_note(h, retry["id"])
    assert again["task"] == "translate" and again["model_note"].endswith("translated by qwen2.5-7b-instruct")
    assert h.svc.store.row(retry["id"])["translate_after"] == 0


async def test_hooks_still_run_when_settling_the_translation_raises(h, wav, monkeypatch):
    await text_model(h, monkeypatch, _numbered)
    ran = []
    monkeypatch.setattr(h.svc, "_complete_hooks", ran.append)
    def boom(*a, **k):
        raise RuntimeError("disk full")
    monkeypatch.setattr(h.svc.store, "replace_segments", boom)
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    for _ in range(100):
        if ran:
            break
        await asyncio.sleep(0.05)
    assert ran == [job["id"]]


async def test_retry_does_not_translate_after_the_engine_is_switched_to_whisper(h, wav, monkeypatch):
    await text_model(h, monkeypatch, "sorry, I can't")
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    await _job_note(h, job["id"])
    assert h.svc.store.row(job["id"])["translate_after"] == 1
    calls = await text_model(h, monkeypatch, _numbered)
    await engine(h, "whisper")
    retry = (await h.client.post(f"/api/jobs/{job['id']}/retry")).json()
    await h.wait_status(retry["id"])
    row = h.svc.store.row(retry["id"])
    assert row["translate_after"] == 0 and row["task"] == "translate" and calls == []   # Large-v3 translates now


async def test_retry_with_an_explicit_transcribe_task_is_not_translated(h, wav, monkeypatch):
    await text_model(h, monkeypatch, "sorry, I can't")
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    await _job_note(h, job["id"])
    calls = await text_model(h, monkeypatch, _numbered)
    retry = await h.svc.retry(job["id"], task="transcribe")       # the HTTP body has no task; dictation reruns do
    await h.wait_status(retry["id"])
    assert h.svc.store.row(retry["id"])["translate_after"] == 0 and calls == []
