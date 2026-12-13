"""Owner 29 Oct: translation into English.

`/v1/audio/translations` (the dictation translate key): Whisper transcribes -> English is returned as is -> else the
Wording text model translates -> else Whisper Large-v3's translate task (Turbo was trained on transcription only and
returns the original language). `/api/jobs task=translate` (whole-file Whisper translation) runs on Large-v3 when
Turbo is asked for. Every substitution is a `model_note` (`served_by_note` on /v1); a missing Large-v3 is an honest
409. Fakes only: a fake worker and a fake text-model generate(); no live worker, no LLM calls, no provider keys.
"""
import httpx
import pytest

from whisper_app.models import MODELS, for_task

from test_workers import CUDA_MODELS, FakeSTT, add_remote

TURBO, LARGE = MODELS["turbo"], MODELS["large-v3"]
NOTE = "large-v3-turbo can't translate — translated with large-v3"


async def _post(h, wav, route="translations", prefix="/v1", **data):
    with open(wav, "rb") as f:
        return await h.client.post(f"{prefix}/audio/{route}", files={"file": ("a.wav", f, "audio/wav")}, data=data)


async def _last_job(h):
    return (await h.client.get("/api/jobs")).json()["items"][0]


def _forget(h):
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])


# ------------------------------------------------------------------ the rule
def test_for_task_maps_only_turbo_translations():
    assert for_task("turbo", "translate") == ("large-v3", NOTE)
    assert for_task("large-v3", "translate") == ("large-v3", None)
    assert for_task("turbo", "transcribe") == ("turbo", None)
    assert for_task("large-v3", "transcribe") == ("large-v3", None)


# ------------------------------------------------------------------ /v1/audio/translations (owner 29 Oct, final)
# Whisper transcribes -> English as is -> else the Wording text model -> else Whisper Large-v3 translates.
SPOKEN = "مرحبا access to GoDaddy"         # what the fake worker hears, cleaned (auto -> "ar")
ENGLISH = "Hello, access to GoDaddy"
LABEL_NOTE = "transcribed, then translated by qwen2.5-7b-instruct"


async def text_model(h, monkeypatch, reply=ENGLISH, *, delay=0.0):
    """A saved LM Studio text model whose generate() is a fake (`reply` text, callable or exception)."""
    import asyncio
    r = await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen2.5-7b-instruct"})
    assert r.status_code == 200, r.text
    calls = []

    async def generate(system, user, max_tokens=None, timeout=None):
        calls.append({"system": system, "user": user, "timeout": timeout})
        if delay:
            await asyncio.sleep(delay)
        if isinstance(reply, Exception):
            raise reply
        return reply(system, user) if callable(reply) else reply
    monkeypatch.setattr(h.svc.text_models, "generate", generate)
    return calls


def _seq(h):
    return [(c["model"], c["task"]) for c in h.worker.calls]


@pytest.mark.parametrize("prefix", ["/v1", "/openai/v1"])
async def test_arabic_take_is_translated_by_the_text_model(h, wav, monkeypatch, prefix):
    calls = await text_model(h, monkeypatch)
    r = await _post(h, wav, prefix=prefix, model="large-v3-turbo")
    assert r.status_code == 200 and r.json() == {"text": ENGLISH, "served_by_note": LABEL_NOTE}
    assert len(calls) == 1 and calls[0]["user"] == SPOKEN
    assert calls[0]["system"].startswith("Translate the user's text into English (en).")
    from whisper_app.audio_translate import budget
    assert calls[0]["timeout"] == budget(SPOKEN) == 30.0 + 0.05 * len(SPOKEN)    # base + per character
    assert set(_seq(h)) == {(TURBO, "transcribe")}               # Whisper only transcribed; no Large-v3
    job = await _last_job(h)
    assert job["model"] == "turbo" and job["model_note"] == LABEL_NOTE


async def test_text_model_answer_in_every_format(h, wav, monkeypatch):
    await text_model(h, monkeypatch)
    v = (await _post(h, wav, response_format="verbose_json")).json()
    assert v["task"] == "translate" and v["text"] == ENGLISH and v["served_by_note"] == LABEL_NOTE
    assert [s["text"] for s in v["segments"]] == [ENGLISH] and v["segments"][0]["end"] == 2.9
    assert (await _post(h, wav, response_format="text")).text == ENGLISH
    assert ENGLISH in (await _post(h, wav, response_format="srt")).text


async def test_english_take_needs_no_text_model_and_no_large_v3(h, wav, monkeypatch):
    calls = await text_model(h, monkeypatch)
    h.worker.detected = "en"
    r = await _post(h, wav)
    assert r.json() == {"text": SPOKEN, "served_by_note": "already English"}
    assert calls == [] and set(_seq(h)) == {(TURBO, "transcribe")}


async def test_a_forced_english_source_is_still_detected_for_a_translation(h, wav, monkeypatch):
    """A client set to LANGUAGE=en must not get an Arabic take back as 'already English'."""
    calls = await text_model(h, monkeypatch)
    r = await _post(h, wav, language="en")
    assert r.json() == {"text": ENGLISH, "served_by_note": LABEL_NOTE} and len(calls) == 1
    assert h.worker.calls[0]["language"] is None or h.worker.calls[0]["language"] == "ar"   # auto-detected
    r = await _post(h, wav, route="transcriptions", language="en")             # transcription keeps it
    assert h.worker.calls[-1]["language"] == "en"


def test_text_model_budget_grows_with_the_take_and_is_capped():
    from whisper_app.audio_translate import MAX_TIMEOUT_SEC, TIMEOUT_SEC, budget
    assert budget("") == TIMEOUT_SEC == 30.0
    assert budget("x" * 600) == 60.0
    assert budget("x" * 100_000) == MAX_TIMEOUT_SEC == 90.0


async def test_a_long_take_gets_a_longer_text_model_deadline(h, wav, monkeypatch):
    calls = await text_model(h, monkeypatch, "Hello " * 200)
    names = ["محمد", "أحمد", "سارة", "ليلى", "عمر", "خالد", "نور", "هدى", "يوسف", "مريم"]
    h.worker.segments = [{"start": i * 0.25, "end": i * 0.25 + 0.25,
                          "text": " ".join(f"{a} قال لـ{b} في الاجتماع رقم {i}" for a in names for b in names[:3])}
                         for i in range(10)]
    await _post(h, wav)
    assert calls[0]["timeout"] > 60


@pytest.mark.parametrize("case", ["off", "error", "crash", "echo", "arabic", "preamble-only", "empty", "dictionary",
                                  "cloud"])
async def test_text_model_unusable_is_an_error_never_large_v3(h, wav, monkeypatch, case):
    """13 Dec (owner): Translate with = Text model never switches to Large-v3 silently; it says why."""
    from whisper_app.text_models import TextModelError
    if case == "dictionary":
        for t in ("GoDaddy", "Nvidia", "Hermes"):
            assert (await h.client.post("/api/vocabulary", json={"term": t})).status_code == 201
    replies = {"error": TextModelError(502, "LM Studio answered 500"), "crash": RuntimeError("boom"),
               "echo": SPOKEN, "arabic": "مرحبا بالجميع هنا اليوم", "preamble-only": "Here is the translation:",
               "empty": "  ", "dictionary": "GoDaddy, Nvidia, Hermes"}
    calls = []
    if case == "cloud":                                          # D3: never a saved cloud model for dictation
        h.svc.providers.create(kind="openai_compatible", base_url="http://p.local/v1", model="deepseek", api_key="k")
        await h.client.put("/api/textmodel", json={"source": "cloud", "model": "deepseek", "cloud_allowed": True})

        async def generate(system, user, max_tokens=None, timeout=None):
            calls.append(user)
            return ENGLISH
        monkeypatch.setattr(h.svc.text_models, "generate", generate)
    elif case != "off":
        await text_model(h, monkeypatch, replies[case])
    r = await _post(h, wav, model="whisper-1")
    err = r.json()["error"]
    assert r.status_code == (409 if case in ("off", "cloud") else 502), r.text
    assert err["code"] == ("no_text_model" if case in ("off", "cloud") else "text_model_failed")
    assert err["message"].startswith("Couldn't translate — ")
    assert "translate" not in {task for _, task in _seq(h)}      # Large-v3's translate task never ran
    assert calls == []
    assert (await h.client.get("/api/jobs")).json()["items"] == []     # a failed take leaves no row


async def test_whisper_backup_that_is_not_english_is_a_502_never_pasted(h, wav):
    h.whisper_engine()
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": "مرحبا بالجميع هنا اليوم"}]
    r = await _post(h, wav)
    assert r.status_code == 502 and r.json()["error"]["code"] == "not_english"
    assert (await h.client.get("/api/jobs")).json()["items"] == []          # a failed take leaves no row


async def test_backup_child_runs_next_in_the_queue(h, wav):
    """Review W2: the Large-v3 child inherits the take's created_at, so it is ahead of uploads queued later."""
    h.whisper_engine()
    seen = {}
    real = h.svc.whisper_translate

    async def spy(job_id, language=None):
        child = await real(job_id, language=language)
        seen["child"], seen["parent"] = h.svc.store.row(child["id"]), h.svc.store.row(job_id)
        return child
    h.svc.whisper_translate = spy
    await _post(h, wav)
    assert seen["child"]["created_at"] == seen["parent"]["created_at"]
    assert seen["child"]["parent_id"] == seen["parent"]["id"] and seen["child"]["source"] == "translate"


async def test_a_plain_server_is_never_used_for_the_backup(make_harness, wav):
    """Review W1: a plain OpenAI-compatible worker runs its own model; the app can't make it Large-v3."""
    stt = FakeSTT()
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    h.whisper_engine()
    w = await add_remote(h)
    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    r = await _post(h, wav)
    assert r.status_code == 409 and r.json()["error"]["code"] == "model_not_switchable"
    assert not any(q["path"].endswith("/audio/translations") for q in stt.requests)
    assert (await h.client.get("/api/jobs")).json()["items"] == []


async def test_text_model_timeout_is_an_error_not_large_v3(h, wav, monkeypatch):
    from whisper_app import audio_translate
    monkeypatch.setattr(audio_translate, "TIMEOUT_SEC", 0.1)
    await text_model(h, monkeypatch, delay=5)
    r = await _post(h, wav)
    assert r.status_code == 502 and "timed out" in r.json()["error"]["message"]
    assert "translate" not in {task for _, task in _seq(h)}


async def test_no_text_model_and_no_large_v3_is_a_clear_409(h, wav):
    h.whisper_engine()
    h.worker.installed = {TURBO}
    _forget(h)
    r = await _post(h, wav, model="large-v3-turbo")
    assert r.status_code == 409 and r.json()["error"]["code"] == "model_not_installed"
    msg = r.json()["error"]["message"]
    assert "needs large-v3" in msg and "System → Models" in msg
    assert (TURBO, "translate") not in _seq(h)                  # never the wrong language from Turbo
    assert (await h.client.get("/api/jobs")).json()["items"] == []          # no stray finished row


async def test_a_working_text_model_does_not_need_large_v3(h, wav, monkeypatch):
    h.worker.installed = {TURBO}
    _forget(h)
    await text_model(h, monkeypatch)
    assert (await _post(h, wav)).json()["text"] == ENGLISH


async def test_no_transcript_or_translation_in_the_logs(h, wav, monkeypatch, caplog):
    import logging
    caplog.set_level(logging.DEBUG)
    await text_model(h, monkeypatch)
    await _post(h, wav)
    await text_model(h, monkeypatch, "مرحبا بالجميع هنا اليوم")          # refused -> Large-v3
    await _post(h, wav)
    for secret in ("مرحبا", "GoDaddy", "Hello,", "بالجميع"):
        assert secret not in caplog.text


def test_english_guard_rules():
    from whisper_app.audio_translate import english_guard
    assert english_guard(SPOKEN, ENGLISH, []) == (ENGLISH, None)
    assert english_guard(SPOKEN, "Sure, here is the translation:\n" + ENGLISH, []) == (ENGLISH, None)
    assert english_guard(SPOKEN, SPOKEN, [])[1] == "guard:same"
    assert english_guard("Привет всем", "Привет всем!", [])[1] == "guard:same"
    assert english_guard("Привет всем", "Привет всем друзья", [])[1] == "guard:language"
    assert english_guard("hola", "x" * 200, [])[1] == "guard:length"
    assert english_guard(SPOKEN, None, [])[1] == "guard:empty"


# ------------------------------------------------------------------ transcription is untouched
async def test_turbo_transcription_stays_on_turbo(h, wav):
    r = await _post(h, wav, route="transcriptions", model="large-v3-turbo")
    assert r.status_code == 200 and r.json() == {"text": "مرحبا access to GoDaddy"}
    assert h.worker.calls[-1]["model"] == TURBO and h.worker.calls[-1]["task"] == "transcribe"
    job = await _last_job(h)
    assert (job["model"], job["model_note"]) == ("turbo", None)


async def test_model_swaps_to_large_v3_and_back(h, wav):
    """The worker is simply asked for another model per request, like any model change (no text model here)."""
    h.whisper_engine()
    await _post(h, wav, route="transcriptions", model="large-v3-turbo")
    await _post(h, wav, model="large-v3-turbo")
    await _post(h, wav, route="transcriptions", model="large-v3-turbo")
    seq = _seq(h)
    assert seq[0] == (TURBO, "transcribe") and seq[-1] == (TURBO, "transcribe")
    assert (LARGE, "translate") in seq and (TURBO, "translate") not in seq


# ------------------------------------------------------------------ console jobs, retry, compare
async def test_api_job_translate_with_turbo_runs_on_large_v3(h, wav):
    h.whisper_engine()
    job = await h.upload(wav, task="translate", model="turbo")
    done = await h.wait_status(job["id"])
    assert (done["model"], done["model_requested"], done["model_note"]) == ("large-v3", "turbo", NOTE)
    assert h.worker.calls[-1]["model"] == LARGE


async def test_large_v3_removed_after_queueing_fails_the_job_honestly(h, wav):
    h.whisper_engine()
    _forget(h)
    job = await h.upload(wav, task="translate", model="turbo")
    h.worker.installed = {TURBO}                                 # deleted between the check and the run
    job = await h.wait_status(job["id"])
    assert job["status"] == "failed" and "System → Models" in job["error"]
    assert "can't translate" in job["error"] and job["segment_count"] == 0
    assert all(c["model"] != TURBO for c in h.worker.calls)


async def test_retry_of_a_translation_stays_on_large_v3(h, wav):
    h.whisper_engine()
    job = await h.upload(wav, task="translate", model="turbo")
    await h.wait_status(job["id"])
    retry = (await h.client.post(f"/api/jobs/{job['id']}/retry")).json()
    done = await h.wait_status(retry["id"])
    assert done["task"] == "translate" and done["model"] == "large-v3" and h.worker.calls[-1]["model"] == LARGE


async def test_compare_with_turbo_on_a_translation_is_refused(h, wav):
    h.whisper_engine()
    job = await h.upload(wav, task="translate", model="turbo")
    await h.wait_status(job["id"])
    r = await h.client.post(f"/api/jobs/{job['id']}/variants", json={"model": "turbo"})
    assert r.status_code == 409 and "can't translate" in r.json()["error"]


# ------------------------------------------------------------------ remote workers (console jobs)
async def test_cuda_worker_is_asked_for_large_v3(make_harness, wav):
    stt = FakeSTT(device="cuda", models=[{**m, "present": True} for m in CUDA_MODELS])
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    h.whisper_engine()
    w = await add_remote(h)
    job = await h.upload(wav, worker_id=w["id"], task="translate", model="turbo")
    done = await h.wait_status(job["id"])
    assert done["status"] == "done" and done["model_note"] == NOTE
    sent = [q for q in stt.requests if q["path"].endswith("/audio/translations")]
    assert sent and all(q["model"] == "large-v3" and q["task"] == "translate" for q in sent)


async def test_cuda_worker_without_large_v3_is_a_clear_error(make_harness, wav):
    stt = FakeSTT(device="cuda", models=[dict(m) for m in CUDA_MODELS])     # large-v3 not present
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    h.whisper_engine()
    w = await add_remote(h)
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")},
                                data={"worker_id": w["id"], "task": "translate", "model": "turbo"})
    assert r.status_code == 409 and "System → Models" in r.json()["error"]
    assert not any(q["path"].endswith("/audio/translations") for q in stt.requests)


async def test_plain_server_keeps_its_own_model_and_claims_no_switch(make_harness, wav):
    """A plain OpenAI-compatible server serves its configured model; the app can't switch it, so no note."""
    stt = FakeSTT()
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    h.whisper_engine()
    w = await add_remote(h)
    job = await h.upload(wav, worker_id=w["id"], task="translate", model="turbo")
    done = await h.wait_status(job["id"])
    assert done["status"] == "done" and done["model_note"] is None
    assert stt.requests[-1]["model"] == "Systran/faster-whisper-large-v3"


# ------------------------------------------------------------------ migration
def test_old_db_gets_the_model_note_column(tmp_path):
    import sqlite3
    from whisper_app.db import Database
    from whisper_app.jobs import JobStore

    path = str(tmp_path / "old.db")
    Database(path).close()
    con = sqlite3.connect(path)
    con.execute("ALTER TABLE jobs DROP COLUMN model_note")
    con.execute("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, created_at)"
                " VALUES('OLD', 'f', 'upload', 1, 'en', 'done', '2026-10-22T00:00:00Z')")
    con.commit()
    con.close()
    db = Database(path)
    assert JobStore(db, 5.0).public("OLD")["model_note"] is None
    db.close()
