"""QA (independent verification, 29 Oct): `/v1/audio/translations` = transcribe -> English as is -> text model ->
Whisper Large-v3 backup. Covers what test_translate_model.py does not: GPU sharing Off/Smart/Always on the text
step (fake LM Studio), the scope closing on a timeout, the cloud source (D3 / GS decision 5), audio retention 0,
an unsure language detection, the jobs a take leaves behind in History, and served_by_note per format.

Fakes only: the conftest worker, a MockTransport LM Studio and a fake generate(). No LLM calls, no provider keys.
The four BUG-1..4 repros were `xfail(strict=True)`; fixed in the translate fix round (29 Oct), now plain tests.
"""
import asyncio
import json
import logging

import httpx
import pytest

from whisper_app.models import MODELS

TURBO, LARGE = MODELS["turbo"], MODELS["large-v3"]
SPOKEN = "مرحبا access to GoDaddy"
ENGLISH = "Hello, access to GoDaddy"
FALLBACK = "translated by Whisper large-v3"   # the `whisper` engine's note


async def _post(h, wav, prefix="/v1", route="translations", **data):
    with open(wav, "rb") as f:
        return await h.client.post(f"{prefix}/audio/{route}", files={"file": ("a.wav", f, "audio/wav")}, data=data)


def lm_studio(models=("qwen-4b",), reply=ENGLISH, chat_delay=0.0):
    """A fake LM Studio 0.4 REST + chat API. `log` keeps the order of load / chat-start / chat-end / unload."""
    state = {"loaded": {}, "log": []}

    async def handler(request):
        path = request.url.path
        if path.endswith("/api/v1/models"):
            return httpx.Response(200, json={"models": [
                {"key": k, "display_name": k, "type": "llm", "size_bytes": 3_000_000_000,
                 "loaded_instances": [{"id": i, "config": {}} for i in state["loaded"].get(k, [])]} for k in models]})
        if path.endswith("/api/v1/models/load"):
            key = json.loads(request.content)["model"]
            state["loaded"].setdefault(key, []).append(f"new-{key}")
            state["log"].append(("load", key))
            return httpx.Response(200, json={"instance_id": f"new-{key}"})
        if path.endswith("/api/v1/models/unload"):
            iid = json.loads(request.content)["instance_id"]
            state["log"].append(("unload", iid))
            for ids in state["loaded"].values():
                if iid in ids:
                    ids.remove(iid)
            return httpx.Response(200, json={})
        if path.endswith("/chat/completions"):
            state["log"].append(("chat-start",))
            if chat_delay:
                await asyncio.sleep(chat_delay)
            state["log"].append(("chat-end",))
            return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": reply}}]})
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler), state


async def use_lm_studio(h, monkeypatch, policy, **kw):
    transport, state = lm_studio(**kw)
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    assert (await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen-4b"})).status_code == 200
    assert (await h.client.put("/api/gpu-share", json={"policy": policy})).status_code == 200
    return state


# ------------------------------------------------------------------ (7) GPU sharing on the text step
@pytest.mark.parametrize("policy,unloads", [("off", 0), ("always", 1), ("smart", 0)])
async def test_text_step_obeys_the_gpu_policy_like_clean_up(h, wav, monkeypatch, policy, unloads):
    """Off never releases Whisper; Always releases it before LM Studio's load; Smart on a 36 GB Mac with a 3 GB
    model has room, so it keeps Whisper. Our LM Studio instance is unloaded only after the chat answered."""
    state = await use_lm_studio(h, monkeypatch, policy)
    r = await _post(h, wav)
    assert r.status_code == 200, r.text
    assert r.json() == {"text": ENGLISH, "served_by_note": "transcribed, then translated by qwen-4b"}
    assert h.worker.unloads == unloads
    log = state["log"]
    assert log[0] == ("load", "qwen-4b") and log[-1] == ("unload", "new-qwen-4b")
    assert log.index(("chat-end",)) < log.index(("unload", "new-qwen-4b"))       # never unloaded while generating
    assert not h.svc.text_models._scoped
    if policy != "off":
        ev = h.svc.gpu_share.events()[0]
        assert ev["task"] == "translate" and ev["policy"] == policy
    assert all(c["task"] == "transcribe" for c in h.worker.calls)               # no Large-v3 run


async def test_a_slow_text_model_times_out_closes_its_scope_and_is_an_error(h, wav, monkeypatch):
    from whisper_app import audio_translate
    monkeypatch.setattr(audio_translate, "TIMEOUT_SEC", 0.2)
    state = await use_lm_studio(h, monkeypatch, "always", chat_delay=30)
    r = await _post(h, wav)
    assert r.status_code == 502 and "timed out" in r.json()["error"]["message"]
    for _ in range(300):
        if ("unload", "new-qwen-4b") in state["log"] and not h.svc.text_models._scoped:
            break
        await asyncio.sleep(0.01)
    assert ("unload", "new-qwen-4b") in state["log"] and not h.svc.text_models._scoped
    assert "translate" not in {c["task"] for c in h.worker.calls}               # no silent Large-v3


# ------------------------------------------------------------------ (4) served_by_note per format
@pytest.mark.parametrize("prefix", ["/v1", "/openai/v1"])
async def test_note_only_on_json_and_verbose_json_on_both_prefixes(h, wav, prefix):
    """No text model in the harness -> Large-v3 backup. json/verbose_json carry the note; text/srt/vtt don't."""
    h.whisper_engine()
    j = (await _post(h, wav, prefix=prefix)).json()
    assert j["served_by_note"] == FALLBACK
    v = (await _post(h, wav, prefix=prefix, response_format="verbose_json")).json()
    assert v["served_by_note"] == FALLBACK and v["task"] == "translate"
    for fmt in ("text", "srt", "vtt"):
        r = await _post(h, wav, prefix=prefix, response_format=fmt)
        assert r.status_code == 200 and "served_by_note" not in r.text and "large-v3" not in r.text


async def test_transcriptions_never_carry_a_note(h, wav):
    for fmt in ("json", "verbose_json"):
        body = (await _post(h, wav, route="transcriptions", response_format=fmt)).json()
        assert "served_by_note" not in body


# ------------------------------------------------------------------ English detection
async def test_an_unsure_detection_that_turns_out_english_is_not_sent_anywhere(h, wav, monkeypatch):
    """Detection below 0.5 -> per-chunk auto; the chunks report English -> returned as is."""
    calls = []

    async def generate(system, user, max_tokens=None, timeout=None):
        calls.append(user)
        return user
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen-4b"})
    monkeypatch.setattr(h.svc.text_models, "generate", generate)
    h.worker.detect_prob, h.worker.detected = 0.3, "en"
    r = await _post(h, wav)
    assert r.json()["served_by_note"] == "already English" and calls == []


# ------------------------------------------------------------------ (8) what a take leaves in History
async def test_what_history_shows_for_each_path(h, wav, monkeypatch):
    """Review W4 / QA (8), fixed: one take = one row, showing what was pasted. Text-model path: the row is a
    'translate' job whose segments are the English, the Arabic kept in `source_text`. Backup path: still one row
    (the Large-v3 child is hidden and removed once its result is copied)."""
    async def generate(system, user, max_tokens=None, timeout=None):
        return ENGLISH
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen-4b"})
    monkeypatch.setattr(h.svc.text_models, "generate", generate)
    await _post(h, wav)
    items = (await h.client.get("/api/jobs")).json()["items"]
    assert len(items) == 1
    row = items[0]
    assert (row["source"], row["task"], row["model_note"]) == ("api", "translate",
                                                               "transcribed, then translated by qwen-4b")
    detail = (await h.client.get(f"/api/jobs/{row['id']}")).json()
    assert [s["text"] for s in detail["segments"]] == [ENGLISH] and detail["source_text"] == SPOKEN

    async def broken(system, user, max_tokens=None, timeout=None):
        return user                                                              # echo -> an error, no row
    monkeypatch.setattr(h.svc.text_models, "generate", broken)
    assert (await _post(h, wav)).status_code == 502
    assert len((await h.client.get("/api/jobs")).json()["items"]) == 1
    h.whisper_engine()                                                           # the Large-v3 engine
    await _post(h, wav)
    items = (await h.client.get("/api/jobs")).json()["items"]
    assert len(items) == 2                                                       # one row per take
    backup = items[0]
    assert (backup["task"], backup["model"], backup["model_note"]) == ("translate", "large-v3", FALLBACK)
    assert backup["source"] == "api" and backup["parent_id"] is None
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM jobs WHERE parent_id IS NOT NULL")["n"] == 0   # child removed


# ------------------------------------------------------------------ (5) logs
async def test_no_text_in_logs_on_the_timeout_path(h, wav, monkeypatch, caplog):
    from whisper_app import audio_translate
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(audio_translate, "TIMEOUT_SEC", 0.1)
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen-4b"})

    async def slow(system, user, max_tokens=None, timeout=None):
        await asyncio.sleep(5)
    monkeypatch.setattr(h.svc.text_models, "generate", slow)
    r = await _post(h, wav)
    assert r.status_code == 502
    for secret in ("مرحبا", "GoDaddy"):
        assert secret not in caplog.text and secret not in r.text


async def test_no_text_in_logs_when_the_crash_message_quotes_the_input(h, wav, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen-4b"})

    async def crash(system, user, max_tokens=None, timeout=None):
        raise RuntimeError(f"bad input {user}")
    monkeypatch.setattr(h.svc.text_models, "generate", crash)
    r = await _post(h, wav)
    assert r.status_code == 502 and "مرحبا" not in caplog.text and "مرحبا" not in r.text


# ------------------------------------------------------------------ bugs found by QA (fixed, kept as regressions)
async def test_cloud_text_model_is_never_used_for_dictation_translation(h, wav, monkeypatch):
    h.svc.providers.create(kind="openai_compatible", base_url="http://p.local/v1", model="deepseek", api_key="k")
    await h.client.put("/api/textmodel", json={"source": "cloud", "model": "deepseek", "cloud_allowed": True})
    calls = []

    async def generate(system, user, max_tokens=None, timeout=None):
        calls.append(user)
        return ENGLISH
    monkeypatch.setattr(h.svc.text_models, "generate", generate)
    r = await _post(h, wav)
    assert r.status_code == 409 and r.json()["error"]["code"] == "no_text_model"
    assert calls == []                                    # the transcript must not leave the machine


async def test_backup_still_works_when_audio_is_kept_zero_days(h, wav):
    h.whisper_engine()
    r = await h.client.put("/api/settings", json={"audio_retention_days": 0})
    assert r.status_code == 200, r.text
    r = await _post(h, wav)                               # no text model -> backup needed
    assert r.status_code == 200, r.text
    assert r.json()["served_by_note"] == FALLBACK


async def test_retention_zero_audio_goes_after_the_translation(h, wav):
    """BUG-2 fixed: the take's audio is held through the backup, then retention 0 removes it as usual."""
    h.whisper_engine()
    await h.client.put("/api/settings", json={"audio_retention_days": 0})
    r = await _post(h, wav)
    assert r.status_code == 200 and r.json()["served_by_note"] == FALLBACK
    [row] = (await h.client.get("/api/jobs")).json()["items"]
    assert row["audio_available"] is False


def test_guard_accepts_english_with_an_arabic_name():
    from whisper_app.audio_translate import english_guard
    out, why = english_guard("اتصل بمحمد غدا", "Call محمد tomorrow", [])
    assert why is None and out == "Call محمد tomorrow"
