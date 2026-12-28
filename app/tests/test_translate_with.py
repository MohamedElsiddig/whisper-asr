"""'Translate with' (owner, 13 Dec): the text model (+ `translate_source`/`translate_model`); Whisper's translate task
is retired (28 Dec). Fakes only: a fake worker and a fake `generate()`; no live worker, no LLM, no provider keys."""
import asyncio

from test_translate_model import ENGLISH, SPOKEN, _post, _seq, text_model


async def engine(h, value="text", **more):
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
async def test_whisper_is_no_longer_an_engine(h):
    assert (await h.client.put("/api/textmodel", json={"translate_engine": "whisper"})).status_code == 422
    for bad in ({"translate_source": "builtin"}, {"translate_model": 5}):
        assert (await h.client.put("/api/textmodel", json=bad)).status_code == 422, bad


async def test_a_stored_whisper_engine_reads_as_text(h):
    h.svc.db.set_setting("translate_engine", "whisper")
    assert (await h.client.get("/api/textmodel")).json()["translate_engine"] == "text"
    assert (await h.client.get("/api/settings")).json()["translate_engine"] == "text"


# ------------------------------------------------------------------ /v1/audio/translations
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


async def test_retry_with_an_explicit_transcribe_task_is_not_translated(h, wav, monkeypatch):
    await text_model(h, monkeypatch, "sorry, I can't")
    job = await h.upload(wav, task="translate")
    await h.wait_status(job["id"])
    await _job_note(h, job["id"])
    calls = await text_model(h, monkeypatch, _numbered)
    retry = await h.svc.retry(job["id"], task="transcribe")       # the HTTP body has no task; dictation reruns do
    await h.wait_status(retry["id"])
    assert h.svc.store.row(retry["id"])["translate_after"] == 0 and calls == []
