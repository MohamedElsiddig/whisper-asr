"""QA (independent) for the laptop translate fixes BUG-1 / BUG-2 (30 Oct). Fakes only: the conftest worker, a
MockTransport LM Studio, the gpu-share unit fakes. No LLM calls, no keys.

QA-1 .. QA-3 were `xfail(strict=True)` repros; fixed in translate fix round 2 (30 Oct), now plain tests.
"""
import asyncio

import httpx
import pytest

from whisper_app import audio_translate
from whisper_app.audio_translate import Unavailable, by_text_model, looks_english
from whisper_app.models import MODELS
from whisper_app.worker_client import WorkerBusy

from test_gpu_share import LM_URL, FakeCuda
from test_translate_laptop_bugs import (CFG, ENGLISH, KV_ERROR, LAPTOP_LM, TRANSLIT, _post, _seq, _share,
                                        fake_generate, use_laptop_lm)

TURBO, LARGE = MODELS["turbo"], MODELS["large-v3"]


# ------------------------------------------------------------------ BUG-1: looks_english on realistic takes
@pytest.mark.parametrize("text", [
    "turn off the kitchen light", "Set a timer for five minutes", "Remind me to call mom", "Restart the server",
    "Kitchen lights on", "Thanks", "Yes",
])
def test_short_english_commands_with_a_function_word_pass(text):
    assert looks_english(text) is True


@pytest.mark.parametrize("text", [
    "GoDaddy DNS settings update",
    "Turn off kitchen lights",
    "Lights off",
    "Open Spotify",
    "Good morning",
    "Check AWS billing",
])
def test_short_english_commands_without_a_function_word(text):
    assert looks_english(text) is True


@pytest.mark.parametrize("text", [
    "Ana bidi aruh al souq bukra inshallah", "ana fi al bait", "la la ana mish fahim", "shukran ya akhi",
    "min fadlak sakker al bab", "Assalamu alaikum wa rahmatullah",
    "bidi an aruh",
    "hal tastati an tusaedni",
    "in sha allah bukra",
])
def test_arabic_transliteration_is_not_english(text):
    assert looks_english(text) is False


def test_mixed_script_and_punctuation_only():
    assert looks_english("...") is True                      # no words: nothing to translate
    assert looks_english("مرحبا بالجميع هنا اليوم") is False
    assert looks_english("I'm") is True and looks_english("don't") is True


# ------------------------------------------------------------------ BUG-1 end to end: what a false negative costs
async def test_a_terse_english_take_with_no_text_model_is_returned_as_it_is(h, wav):
    """QA-1 fixed (round 2): "Turn off kitchen lights" detected en is English — no Large-v3 run, no forced ar.
    (Round 1 documented the opposite: a Large-v3 translate with ar.)"""
    h.worker.detected = "en"
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": "Turn off kitchen lights"}]
    r = await _post(h, wav)
    assert r.status_code == 200, r.text
    assert r.json() == {"text": "Turn off kitchen lights", "served_by_note": "already English"}
    assert {(m, t) for m, t, _ in _seq(h)} == {(TURBO, "transcribe")}


async def test_a_terse_english_take_without_large_v3_is_still_answered(h, wav):
    h.worker.detected = "en"
    h.worker.installed.discard("mlx-community/whisper-large-v3-mlx")
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": "Turn off kitchen lights"}]
    r = await _post(h, wav)
    assert r.status_code == 200, r.text
    assert r.json()["text"] == "Turn off kitchen lights"


async def test_a_terse_english_take_the_text_model_echoes_stays_english_without_large_v3(h, wav, monkeypatch):
    await fake_generate(h, monkeypatch, lambda user: user)
    h.worker.detected = "en"
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": "Turn off kitchen lights"}]
    r = await _post(h, wav)
    assert r.status_code == 200
    assert {(m, t) for m, t, _ in _seq(h)} == {(TURBO, "transcribe")}


async def test_a_non_english_non_arabic_detection_is_not_forced_to_arabic(h, wav):
    """Only a suspect `en` is forced to ar; any other detection keeps auto (services maps non ar|en to auto)."""
    h.whisper_engine()
    h.worker.detected = "fr"
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": "Je voudrais aller au marché demain"}]
    r = await _post(h, wav)
    assert r.status_code == 200, r.text
    assert _seq(h)[-1][:2] == (LARGE, "translate") and _seq(h)[-1][2] != "ar"


async def test_a_client_that_forces_en_still_gets_transliteration_translated(h, wav, monkeypatch):
    calls = await fake_generate(h, monkeypatch, ENGLISH)
    h.worker.detected = "en"
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": TRANSLIT}]
    r = await _post(h, wav, language="en")
    assert r.status_code == 200 and r.json()["text"] == ENGLISH and calls == [TRANSLIT]


# ------------------------------------------------------------------ laptop item 5: the filler filter on short takes
async def test_a_forced_arabic_take_whose_only_segment_is_a_credit_hallucination_returns_empty(h, wav):
    """Laptop item 5 (`language=ar` forced): the one segment is a blocklisted credit at the chunk end -> dropped by
    the filler filter, and the empty take is answered 200 "" before any translation (unchanged by the fix)."""
    h.worker.segments = [{"start": 0.0, "end": 2.9, "text": "ترجمة نانسي قنقر"}]
    r = await _post(h, wav, language="ar")
    assert r.status_code == 200, r.text
    assert r.json()["text"] == "" and _seq(h) == [(TURBO, "transcribe", "ar")]


async def test_a_short_arabic_thanks_translated_by_large_v3_is_not_a_502(h, wav):
    h.whisper_engine()
    def segs(audio_sec, model):
        text = "Thank you." if model == LARGE else "شكرا جزيلا"
        return [{"start": 0.0, "end": 1.2, "text": text}]
    h.worker.segments_fn = segs
    r = await _post(h, wav)
    assert r.status_code == 200, r.text
    assert r.json()["text"].strip() == "Thank you."


# ------------------------------------------------------------------ BUG-2: guards and bounds
async def test_a_claimed_whisper_is_never_freed_after_a_failed_load():
    cuda = FakeCuda(free=(900,), loaded=("large-v3",))
    share = _share(cuda)
    domain = share.domain_for(None, LM_URL)
    token = share.claim(domain.key, "whisper", "large-v3")
    try:
        assert await share.free_whisper_after_failed_load(CFG, task="translate", reason="x") is None
    finally:
        share.release(token)
    assert cuda.unloads == []


async def test_smart_policy_frees_whisper_after_a_failed_load_even_if_it_was_just_loaded():
    cuda = FakeCuda(free=(900, 4800), loaded=("large-v3",))
    share = _share(cuda, policy="smart")
    ev = await share.free_whisper_after_failed_load(CFG, task="translate", reason="out of GPU memory")
    assert cuda.unloads == ["large-v3"] and ev["retry"] is True


async def test_worker_none_never_frees_whisper_on_the_app_path(h, wav, monkeypatch):
    state = await use_laptop_lm(h, monkeypatch)
    assert (await h.client.put("/api/gpu-share", json={"worker": "none"})).status_code == 200
    r = await _post(h, wav)
    assert r.status_code == 502, r.text
    assert "the text model couldn't load: model_load_failed" in r.json()["error"]["message"]
    assert h.worker.unloads == 0 and len([e for e in state["log"] if e[0] == "load"]) == 1


async def test_a_worker_busy_transcribing_keeps_whisper_and_does_not_retry(h, wav, monkeypatch):
    state = await use_laptop_lm(h, monkeypatch)
    h.worker.unload_fail = WorkerBusy("busy: transcribing")
    r = await _post(h, wav)
    assert r.status_code == 502, r.text
    assert "the text model couldn't load: model_load_failed" in r.json()["error"]["message"]
    assert len([e for e in state["log"] if e[0] == "load"]) == 1              # no retry when nothing was freed


async def test_the_retry_stays_inside_the_deadline_and_never_loops(h, wav, monkeypatch):
    """The second load hangs: the take's deadline still ends the text-model attempt (no third load)."""
    state = await use_laptop_lm(h, monkeypatch)
    real = h.svc.text_models.http_transport
    loads = []

    async def slow(request):
        if request.url.path.endswith("/api/v1/models/load"):
            loads.append(1)
            if len(loads) >= 2:
                await asyncio.sleep(5)
        return await real.handle_async_request(request)
    monkeypatch.setattr(h.svc.text_models, "http_transport", httpx.MockTransport(slow))
    loop = asyncio.get_running_loop()
    t0 = loop.time()
    with pytest.raises(Unavailable, match="timed out"):
        await by_text_model(h.svc, TRANSLIT, timeout=1.0)
    assert loop.time() - t0 < 1.0 + audio_translate.CANCEL_GRACE_SEC + 0.5
    assert len(loads) == 2 and h.worker.unloads == 1
    assert state is not None


async def test_a_load_error_that_is_not_memory_still_retries_only_once(h, wav, monkeypatch):
    """'could not load X: model not found' is not a memory refusal (review W2): no unload, no retry, the note."""
    from whisper_app.text_models import TextModelError
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen-4b", "base_url": LAPTOP_LM})
    seen = []

    async def generate(system, user, max_tokens=None, timeout=None):
        seen.append(1)
        raise TextModelError(502, "LM Studio at x could not load qwen-4b: model not found")
    monkeypatch.setattr(h.svc.text_models, "generate", generate)
    r = await _post(h, wav)
    assert r.status_code == 502
    assert len(seen) == 1 and h.worker.unloads == 0
    assert r.json()["error"]["message"] == "Couldn't translate — the text model couldn't load: model not found"


def test_kv_error_reason_survives_the_note():
    from whisper_app.gpu_share import load_reason
    assert load_reason(f"could not load lfm3-1.7b: {KV_ERROR}") == KV_ERROR


# ------------------------------------------------------------------ round 3 (W3): regression vectors, both directions
@pytest.mark.parametrize("text", [
    "Call Ana", "Play Habibi", "Play Yalla by Inna", "La la land", "Call Ali Al-Amin", "Book a table at Souq Waqif",
    "Open the mesh settings", "Send the b2b report", "Check the w3c validator", "Open w3schools",
    "Turn off kitchen lights", "Open Spotify",
])
def test_english_that_looks_a_little_arabic_passes(text):
    """A single ambiguous proper noun (Ana, Habibi) is taken as English: the cheap pass-through (API-CONTRACT)."""
    assert looks_english(text) is True


@pytest.mark.parametrize("text", [
    "shinu da ya zol", "shlonak zain", "abi agdar baachir", "wesh tabi", "keef halak", "lissa ma jaa",
    "Ana bidi aruh al souq bukra inshallah",
])
def test_arabizi_including_sudanese_and_gulf_is_caught(text):
    assert looks_english(text) is False
