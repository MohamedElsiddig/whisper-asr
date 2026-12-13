"""P11 MR (S2): the app's Parakeet routing core. English audio goes to Parakeet, everything else to the fallback
Whisper; a 507 is never a reason to switch; Live and compare refuse what Parakeet cannot read. Fakes only: a CUDA-style
STT server over httpx.MockTransport (no real worker, no network, no provider keys)."""
import json

import httpx
import pytest

from whisper_app import gpu_share as gs
from whisper_app.gpu_share import speech_need
from whisper_app.models import (MODELS, ModelInvalid, check_fallback, check_model, fallback_note, for_task, lenient,
                                supports, worker_id_for)
from whisper_app.runner import JobRunner, Route
from whisper_app.workers import machine_label

from test_workers import CUDA_MODELS, FakeSTT, add_remote

PK = "parakeet-tdt-0.6b-v2"
LARGE_ID, TURBO_ID = "large-v3", "large-v3-turbo"
PK_ROW = {"id": PK, "name": PK, "present": True, "loaded": False, "size_bytes": 2_700_000_000, "default": False,
          "downloadable": True, "engine": "parakeet", "languages": ["en"], "need_mb": 3800, "need_mb_long": 5450,
          "long_audio_s": 120}


class PkSTT(FakeSTT):
    """A CUDA worker with Whisper and Parakeet rows. A request without `language` and for a Whisper model is a
    detection: it answers `language_probs` from `probs` (a dict, or a list consumed one per detection). Parakeet
    refuses a language other than en (the worker's own 400)."""

    def __init__(self, probs=None, pk_present=True, **kw):
        rows = [{**m, "present": True} for m in CUDA_MODELS] + [{**PK_ROW, "present": pk_present}]
        super().__init__(models=rows, **kw)
        self.probs = probs
        self.pk_mode: str | None = None          # "507": Parakeet answers 507
        self.busy_once = False                   # the first Whisper transcription (not a detection) answers 503
        self.seq: list[tuple[str, dict]] = []    # (model, fields) of every audio request, in order

    def _next_probs(self):
        if isinstance(self.probs, list):
            return self.probs.pop(0) if len(self.probs) > 1 else self.probs[0]
        return self.probs

    def __call__(self, request):
        path = request.url.path
        if not (path.endswith("/audio/transcriptions") or path.endswith("/audio/translations")):
            return super().__call__(request)
        resp = super().__call__(request)             # records the request fields
        f = self.requests[-1]
        model = f.get("model")
        self.seq.append((model, f))
        if model == PK:
            lang = f.get("language")
            if lang and lang.lower() != "en":
                return httpx.Response(400, json={"error": {"message": "language_unsupported",
                                                           "code": "language_unsupported"},
                                                 "code": "language_unsupported", "model": PK})
            if self.pk_mode == "507":
                return httpx.Response(507, json={"error": "vram_insufficient", "need_mb": 3800, "free_mb": 1200,
                                                 "holders": []})
            return httpx.Response(200, json={"task": "transcribe", "language": "en", "duration": 3.0,
                                             "text": "parakeet words", "segments": [
                                                 {"id": 0, "start": 0.0, "end": 2.0, "text": " parakeet words"}]})
        if self.busy_once and f.get("language"):
            self.busy_once = False
            return httpx.Response(503, json={"error": "busy"})
        probs = self._next_probs()
        explicit = f.get("language")
        body = {"task": "transcribe", "language": explicit or (max(probs, key=probs.get) if probs else "ar"),
                "duration": 3.0, "text": "whisper words",
                "segments": [{"id": 0, "start": 0.0, "end": 2.0, "text": " whisper words"}]}
        if probs and not explicit:
            body["language_probs"] = dict(probs)
            body["language_probability"] = max(probs.values())
        return httpx.Response(200, json=body) if resp.status_code == 200 else resp


async def harness(make_harness, **kw):
    stt = PkSTT(**kw)
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    return h, stt, w


def _models(stt):
    return [m for m, _ in stt.seq]


def _detects(stt):
    return [(m, f) for m, f in stt.seq if not f.get("language") and m != PK]


# ---------------------------------------------------------------- the registry
def test_parakeet_key_and_aliases():
    for v in ("parakeet-v2", "parakeet", PK, "istupakov/parakeet-tdt-0.6b-v2-onnx", "Parakeet"):
        assert check_model(v) == "parakeet-v2"
    assert check_model("turbo") == "turbo" and check_model("large-v3") == "large-v3"
    with pytest.raises(ModelInvalid):
        check_model("parakeet-v3")
    assert lenient("parakeet", "turbo") == "parakeet-v2" and lenient("whisper-1", "turbo") == "turbo"


def test_fallback_choices():
    assert check_fallback(None) == "large-v3" and check_fallback("turbo") == "turbo"
    assert check_fallback("large-v3-turbo") == "turbo"
    for bad in ("parakeet-v2", "base"):
        with pytest.raises(ModelInvalid):
            check_fallback(bad)
    assert check_fallback("cohere", allow_cohere=True) == "cohere"
    assert check_fallback("Cohere Transcribe 2", allow_cohere=True) == "cohere"
    assert check_fallback("turbo", allow_cohere=True) == "turbo"
    with pytest.raises(ModelInvalid):
        check_fallback("cohere")                                # a listener's own fallback never takes it
    assert "English only" in fallback_note("not_english", "large-v3") and "large-v3" in fallback_note("x", "large-v3")


def test_parakeet_never_translates_and_whisper_ids_are_unchanged():
    assert for_task("parakeet-v2", "translate")[0] == "large-v3"
    assert for_task("parakeet-v2", "transcribe") == ("parakeet-v2", None)
    assert MODELS["turbo"].endswith("turbo") and "parakeet-v2" not in MODELS


def test_only_a_model_managing_worker_that_lists_parakeet_runs_it():
    cuda = {"kind": "openai_compatible", "models_capable": True}
    native = {"kind": "native", "models_capable": True}
    plain = {"kind": "openai_compatible", "models_capable": False}
    assert worker_id_for(cuda, "parakeet-v2") == PK
    assert worker_id_for(native, "parakeet-v2") is None          # W4: a native worker with no list fails closed
    assert worker_id_for(plain, "parakeet-v2") is None
    assert worker_id_for(native, "turbo") == MODELS["turbo"] and worker_id_for(cuda, "turbo") == TURBO_ID
    assert supports(cuda, "parakeet-v2") and supports(plain, "turbo")
    assert not supports(plain, "parakeet-v2") and not supports(None, "parakeet-v2")
    # W4: a native worker with no (or a non-list) model list fails closed; a model-managing CUDA one stays open
    assert not supports(native, "parakeet-v2") and not supports({**native, "models": None}, "parakeet-v2")
    assert supports({"kind": "openai_compatible", "models_capable": True, "models": None}, "parakeet-v2")
    # a native worker whose model list is known and lacks the row does not support it; one that lists it does
    without = {**native, "models": [{"id": MODELS["turbo"], "present": True}]}
    with_row = {**native, "models": [{"id": MODELS["turbo"], "present": True}, {"id": PK, "present": True}]}
    assert not supports(without, "parakeet-v2") and supports(with_row, "parakeet-v2")
    assert supports(without, "turbo") and worker_id_for(without, "parakeet-v2") is None
    assert worker_id_for(with_row, "parakeet-v2") == PK


def test_machine_label_names_the_engine():
    row = {"kind": "openai_compatible", "name": "RTX", "model": None}
    assert machine_label(row, {"device": "cuda"}, PK) == "Parakeet TDT 0.6B v2 · cuda (OpenAI-compatible)"
    assert machine_label(row, {"device": "cuda"}, "large-v3") == "Whisper large-v3 · cuda (OpenAI-compatible)"
    native = {"kind": "native", "name": "Mac"}
    assert machine_label(native, {"device": "M5", "backend": "mlx"}, PK).startswith("Parakeet TDT 0.6B v2 · M5")
    assert machine_label(native, {"device": "M5"}, "large-v3-turbo") == "Whisper large-v3-turbo · M5 (MLX)"


# ---------------------------------------------------------------- the check windows
def _pcm(tmp_path, spans, secs, sr=16000):
    """A float32 16 kHz file, `secs` long, with a loud tone in each (start, end) of `spans` and near-silence elsewhere."""
    import numpy as np
    a = np.full(secs * sr, 0.0005, dtype="<f4")
    for x, y in spans:
        a[x * sr:y * sr] = 0.2 * np.sin(np.linspace(0, 400 * (y - x), (y - x) * sr, dtype="float32"))
    p = tmp_path / "w.f32"
    a.tofile(p)
    return str(p)


def test_chunk_windows_start_on_speech_not_on_silence(tmp_path):
    sr = 16000
    pcm = _pcm(tmp_path, [(40, 55)], 100)                          # 40 s of silence first
    [(start, n)] = JobRunner._chunk_windows(pcm, 0, 60 * sr)
    assert start <= 40 * sr < start + n and start + n <= 60 * sr       # the window holds the speech, inside the chunk


def test_chunk_windows_are_up_to_three_inside_the_chunk_and_never_overlap(tmp_path):
    sr = 16000
    pcm = _pcm(tmp_path, [(x, x + 4) for x in range(0, 1000, 5)], 1000)       # speech with a pause every 5th second
    wins = JobRunner._chunk_windows(pcm, 100 * sr, 1000 * sr)
    assert 1 < len(wins) <= 3
    assert all(100 * sr <= a and a + n <= 1000 * sr for a, n in wins)
    assert all(wins[i][0] + wins[i][1] <= wins[i + 1][0] for i in range(len(wins) - 1))


def test_chunk_windows_silent_tail_and_empty_chunks(tmp_path):
    sr = 16000
    pcm = _pcm(tmp_path, [(x, x + 4) for x in range(0, 100, 5)], 1000)   # speech only in the first 100 s
    wins = JobRunner._chunk_windows(pcm, 0, 1000 * sr)
    assert wins and all(a < 105 * sr for a, _ in wins)             # no window sits on the silent tail
    quiet = _pcm(tmp_path, [], 50)
    assert JobRunner._chunk_windows(quiet, 0, 50 * sr) == [(0, 30 * sr)]
    assert JobRunner._chunk_windows(quiet, 5 * sr, 6 * sr) == [(5 * sr, 1 * sr)]


# ---------------------------------------------------------------- console jobs (the routing table)
async def test_chosen_english_is_all_parakeet_with_no_check_and_no_prompt(make_harness, wav):
    h, stt, w = await harness(make_harness)
    assert (await h.client.post("/api/vocabulary", json={"term": "GoDaddy"})).status_code == 201
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="en", model="parakeet-v2"))["id"])
    assert done["status"] == "done" and done["model"] == "parakeet-v2" and done["model_requested"] == "parakeet-v2"
    assert _models(stt) == [PK] and not stt.seq[0][1].get("prompt") and stt.seq[0][1]["language"] == "en"
    assert done["fallback_reason"] is None and done["vocab_used"] == []
    assert done["vocab_skipped"] == "parakeet_no_prompt"
    assert done["model_parts"] == [{"model": "parakeet-v2", "audio_sec": 3.0, "chunks": 1}]
    assert done["transcribed_by"].startswith("Parakeet TDT 0.6B v2") and done["language_source"] == "chosen"


async def test_no_vocabulary_means_nothing_was_skipped(make_harness, wav):
    h, stt, w = await harness(make_harness)
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="en", model="parakeet-v2"))["id"])
    assert done["vocab_skipped"] is None and done["vocab_used"] == []


async def test_chosen_other_language_runs_on_the_fallback(make_harness, wav):
    h, stt, w = await harness(make_harness)
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="ar", model="parakeet-v2"))["id"])
    assert done["status"] == "done" and done["model"] == "large-v3" and done["fallback_reason"] == "not_english"
    assert _models(stt) == [LARGE_ID] and done["vocab_skipped"] is None
    assert "English only" in done["model_note"] and done["model_parts"] == [
        {"model": "large-v3", "audio_sec": 3.0, "chunks": 1}]


async def test_fallback_setting_picks_turbo(make_harness, wav):
    h, stt, w = await harness(make_harness)
    assert (await h.client.put("/api/settings", json={"parakeet_fallback_model": "turbo"})).status_code == 200
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="ar", model="parakeet-v2"))["id"])
    assert done["model"] == "turbo" and _models(stt) == [TURBO_ID] and done["fallback_reason"] == "not_english"


async def test_auto_english_confident_goes_to_parakeet(make_harness, wav):
    h, stt, w = await harness(make_harness, probs={"en": 0.95, "ar": 0.01})
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="auto", model="parakeet-v2"))["id"])
    assert done["status"] == "done" and done["model"] == "parakeet-v2" and done["language"] == "en"
    assert _models(stt)[-1] == PK and set(_models(stt)[:-1]) == {LARGE_ID}    # detection on the fallback, then Parakeet
    assert stt.seq[-1][1]["language"] == "en" and done["fallback_reason"] is None


async def test_auto_arabic_goes_to_the_fallback_without_a_parakeet_call(make_harness, wav):
    h, stt, w = await harness(make_harness, probs={"ar": 0.93, "en": 0.02})
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="auto", model="parakeet-v2"))["id"])
    assert done["language"] == "ar" and done["model"] == "large-v3" and done["fallback_reason"] == "not_english"
    assert PK not in _models(stt) and stt.seq[-1][1]["language"] == "ar"


async def test_auto_english_below_the_bar_goes_to_the_fallback(make_harness, wav):
    """en 0.7 wins the ar/en vote but is under 0.8: the chunk check keeps it off Parakeet (and Whisper decodes en)."""
    h, stt, w = await harness(make_harness, probs={"en": 0.7, "ar": 0.01})
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="auto", model="parakeet-v2"))["id"])
    assert done["model"] == "large-v3" and done["fallback_reason"] == "not_english" and done["language"] == "en"
    assert PK not in _models(stt) and stt.seq[-1][1]["language"] == "en"


async def test_the_bar_is_inclusive_at_point_eight(make_harness, wav):
    h, stt, w = await harness(make_harness, probs={"en": 0.8, "ar": 0.01})
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="auto", model="parakeet-v2"))["id"])
    assert done["model"] == "parakeet-v2"


async def test_no_probabilities_never_means_parakeet(make_harness, wav):
    h, stt, w = await harness(make_harness, probs=None)         # the worker sends no language_probs at all
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="auto", model="parakeet-v2"))["id"])
    assert done["status"] == "done" and PK not in _models(stt)
    assert done["model"] == "large-v3" and done["fallback_reason"] == "not_english"


async def test_translation_runs_on_large_v3_whatever_was_asked(make_harness, wav):
    h, stt, w = await harness(make_harness, probs={"en": 0.95})
    h.whisper_engine()
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], task="translate", model="parakeet-v2"))["id"])
    assert done["status"] == "done" and done["model"] == "large-v3" and done["fallback_reason"] is None
    assert "can't translate" in done["model_note"] and PK not in _models(stt) and done["model_parts"] is None
    assert stt.seq[-1][1]["path"].endswith("/audio/translations")


async def test_a_507_on_parakeet_is_retried_and_requeued_never_switched(make_harness, wav, monkeypatch):
    monkeypatch.setattr("whisper_app.runner.VRAM_REQUEUE_MAX_SEC", 0.0)
    h, stt, w = await harness(make_harness)
    stt.pk_mode = "507"
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="en", model="parakeet-v2"))["id"])
    assert done["status"] == "failed" and "Not enough GPU memory" in done["error"] and PK in done["error"]
    assert set(_models(stt)) == {PK} and len(stt.seq) == 2          # one retry, never large-v3 instead


async def test_a_507_requeues_while_the_window_is_open(make_harness, wav):
    h, stt, w = await harness(make_harness)
    h.svc.runner.retry_sec = 0.01
    stt.pk_mode = "507"
    job = await h.upload(wav, worker_id=w["id"], language="en", model="parakeet-v2")
    import asyncio
    await asyncio.sleep(0.5)
    row = h.svc.store.row(job["id"])
    assert row["status"] in ("queued", "running") and set(_models(stt)) == {PK}
    stt.pk_mode = None                                              # memory came back: the same job finishes on Parakeet
    done = await h.wait_status(job["id"], timeout=15)
    assert done["status"] == "done" and done["model"] == "parakeet-v2"


async def test_the_pool_puts_the_probes_model_list_on_capable_rows_only(make_harness):
    h, stt, w = await harness(make_harness)
    store = h.svc.pool.store
    await h.svc.pool.probe(store.row(w["id"]), force=True)
    row = store.row(w["id"])
    assert PK in [m["id"] for m in row["models"]] and supports(row, "parakeet-v2")
    store.forget_capability(w["id"])
    assert "models" not in store.row(w["id"])
    store.set_models_capable(w["id"], False, [{"id": PK, "present": True}])     # not model-capable: no list either
    assert "models" not in store.row(w["id"])


def mac_lists_parakeet(h, monkeypatch):
    """The Mac worker after P11 S1b: /health lists the Parakeet row (id = the short name, like the CUDA worker) and the
    worker takes it as a request model."""
    row = {"id": PK, "name": PK, "present": True, "loaded": False, "size_bytes": 2_471_000_000, "engine": "parakeet",
           "languages": ["en"], "licence": "cc-by-4.0", "provider": "mlx", "need_mb": 1478, "need_mb_long": 3300,
           "long_audio_s": 120, "last_load_ms": None}
    orig = h.worker._health

    async def health():
        out = await orig()
        return {**out, "models": [*out["models"], row]}
    monkeypatch.setattr(h.worker, "_health", health)
    h.worker.installed.add(PK)
    h.svc.pool._probes.clear()                      # the pool re-reads /health (and so the row's list) on the next call


async def test_a_native_worker_that_lists_parakeet_runs_english_on_it(h, wav, monkeypatch):
    mac_lists_parakeet(h, monkeypatch)
    await h.svc.pool.probe(h.svc.pool.store.rows()[0], force=True)
    assert supports(h.svc.pool.store.rows()[0], "parakeet-v2")            # the probe's list carries the row
    done = await h.wait_status((await h.upload(wav, language="en", model="parakeet-v2"))["id"])
    assert done["status"] == "done" and done["model"] == "parakeet-v2" and done["fallback_reason"] is None
    assert [c["model"] for c in h.worker.calls] == [PK] and h.worker.calls[0]["language"] == "en"
    assert not h.worker.calls[0]["prompt"]                                     # Parakeet takes no word list


async def test_a_native_worker_that_lists_parakeet_sends_arabic_to_large_v3(h, wav, monkeypatch):
    mac_lists_parakeet(h, monkeypatch)
    done = await h.wait_status((await h.upload(wav, language="ar", model="parakeet-v2"))["id"])
    assert done["status"] == "done" and done["model"] == "large-v3" and done["fallback_reason"] == "not_english"
    assert [c["model"] for c in h.worker.calls] == [MODELS["large-v3"]]


async def test_native_without_the_row_english_stays_on_whisper_not_a_failed_job(h, wav):
    """A Mac whose /health has no Parakeet row (no add-on or no weights): `supports` is False once it has been probed,
    so an English job falls back to Whisper with a note (as the old exclusion did), never reaching Parakeet."""
    await h.svc.pool.probe(h.svc.pool.store.rows()[0], force=True)       # the pool's list is what `supports` reads
    row = h.svc.pool.store.rows()[0]
    assert row["models_capable"] and row["models"] and not supports(row, "parakeet-v2")
    done = await h.wait_status((await h.upload(wav, language="en", model="parakeet-v2"))["id"])
    assert done["status"] == "done" and done["model"] == "large-v3" and done["fallback_reason"] == "unavailable"
    assert [c["model"] for c in h.worker.calls] == [MODELS["large-v3"]]


async def test_native_without_the_row_sends_arabic_to_large_v3(h, wav):
    await h.svc.pool.probe(h.svc.pool.store.rows()[0], force=True)
    done = await h.wait_status((await h.upload(wav, language="ar", model="parakeet-v2"))["id"])
    assert done["status"] == "done" and done["model"] == "large-v3"
    assert [c["model"] for c in h.worker.calls] == [MODELS["large-v3"]]


async def test_parakeet_not_installed_is_a_409_with_a_code(make_harness, wav):
    h, stt, w = await harness(make_harness, pk_present=False)
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")},
                                data={"worker_id": w["id"], "language": "en", "model": "parakeet-v2"})
    assert r.status_code == 409 and r.json()["code"] == "model_not_installed" and PK in r.json()["error"]
    assert not stt.seq


async def test_a_mixed_job_stores_one_model_per_chunk_and_the_dominant_one(make_harness, wav, monkeypatch):
    """Two chunks (a third and two thirds of the audio): the first checks English, the second Arabic. `model` is the
    one that transcribed the most audio; model_parts tells the whole story; the vocabulary is only skipped in part."""
    sr = 16000
    monkeypatch.setattr("whisper_app.runner.plan_chunks", lambda pcm, *a, **k: [0, sr, 3 * sr])
    # detections in order: the job vote (1 window), chunk 1 (en), chunk 2 (ar)
    h, stt, w = await harness(make_harness, probs=[{"en": 0.95}, {"en": 0.95}, {"ar": 0.9, "en": 0.05}])
    assert (await h.client.post("/api/vocabulary", json={"term": "GoDaddy"})).status_code == 201
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="auto", model="parakeet-v2"))["id"],
                               timeout=15)
    assert done["status"] == "done" and done["chunks_total"] == 2
    seq = _models(stt)
    assert PK in seq and LARGE_ID in seq
    assert done["fallback_reason"] == "not_english" and done["vocab_skipped"] == "parakeet_no_prompt"
    parts = {p["model"]: p for p in done["model_parts"]}
    assert set(parts) == {"parakeet-v2", "large-v3"} and parts["parakeet-v2"]["chunks"] == 1
    assert round(sum(p["audio_sec"] for p in parts.values()), 1) == 3.0
    assert done["model"] == "large-v3"                               # 2 s on Large-v3 beat ~1 s on Parakeet
    # QA W1: the Arabic chunk was decoded as Arabic (its own check said ar 0.9), not forced to the job's English,
    # and the job's language follows what most audio was transcribed in
    assert stt.seq[-1][0] == LARGE_ID and stt.seq[-1][1]["language"] == "ar" and done["language"] == "ar"
    assert done["vocab_used"] == ["GoDaddy"]                         # the Whisper chunk did carry the term
    assert done["transcribed_by"].startswith("Whisper large-v3")


async def test_a_mixed_job_with_the_larger_share_on_parakeet_is_parakeet(make_harness, wav, monkeypatch):
    sr = 16000
    monkeypatch.setattr("whisper_app.runner.plan_chunks", lambda pcm, *a, **k: [0, 2 * sr, 3 * sr])
    h, stt, w = await harness(make_harness, probs=[{"en": 0.95}, {"en": 0.95}, {"ar": 0.9, "en": 0.05}])
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="auto", model="parakeet-v2"))["id"],
                               timeout=15)
    assert done["model"] == "parakeet-v2" and done["transcribed_by"].startswith("Parakeet")
    assert [p["model"] for p in done["model_parts"]] == ["parakeet-v2", "large-v3"]
    assert done["language"] == "en"                                  # 2 s English beat 1 s Arabic


async def test_a_retry_starts_with_the_routing_fields_cleared(make_harness, wav):
    h, stt, w = await harness(make_harness)
    first = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="ar", model="parakeet-v2"))["id"])
    assert first["fallback_reason"] == "not_english"
    r = await h.client.post(f"/api/jobs/{first['id']}/retry", json={"language": "en"})
    assert r.status_code in (200, 201, 202), r.text
    done = await h.wait_status(r.json()["id"])
    assert done["model"] == "parakeet-v2" and done["fallback_reason"] is None and done["model_note"] is None


async def test_a_whisper_job_has_none_of_the_new_fields(h, wav):
    done = await h.wait_status((await h.upload(wav, language="ar"))["id"])
    assert done["fallback_reason"] is None and done["vocab_skipped"] is None and done["model_parts"] is None
    assert done["model"] == "turbo"


# ---------------------------------------------------------------- /v1
async def _v1(h, wav, route="transcriptions", **data):
    with open(wav, "rb") as f:
        return await h.client.post(f"/v1/audio/{route}", files={"file": ("a.wav", f, "audio/wav")}, data=data)


async def _use_remote(h, w):
    r = await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    assert r.status_code == 200, r.text


async def test_v1_models_lists_parakeet(h):
    ids = [m["id"] for m in (await h.client.get("/v1/models")).json()["data"]]
    assert ids == [TURBO_ID, "large-v3", PK, "cohere-transcribe-2", "large-v3-turbo-ar"]


async def test_v1_english_goes_to_parakeet(make_harness, wav):
    h, stt, w = await harness(make_harness)
    await _use_remote(h, w)
    r = await _v1(h, wav, model="parakeet", language="en", response_format="verbose_json")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["text"] == "parakeet words" and "served_by_note" not in body and "fallback_reason" not in body
    assert _models(stt) == [PK]


async def test_v1_auto_detects_then_picks_the_engine(make_harness, wav):
    h, stt, w = await harness(make_harness, probs={"en": 0.95, "ar": 0.01})
    await _use_remote(h, w)
    body = (await _v1(h, wav, model="parakeet-tdt-0.6b-v2", response_format="verbose_json")).json()
    assert body["text"] == "parakeet words" and _models(stt)[-1] == PK
    stt.seq.clear()
    stt.probs = {"fr": 0.9, "en": 0.02}                                # French: Whisper, any language
    body = (await _v1(h, wav, model="parakeet", response_format="verbose_json")).json()
    assert body["text"] == "whisper words" and PK not in _models(stt)
    assert body["fallback_reason"] == "not_english" and "English only" in body["served_by_note"]
    assert body["language"] == "fr"


async def test_v1_other_chosen_language_never_reaches_parakeet(make_harness, wav):
    h, stt, w = await harness(make_harness, probs={"ar": 0.9})
    await _use_remote(h, w)
    body = (await _v1(h, wav, model="parakeet", language="ar", response_format="json")).json()
    assert body["text"] == "whisper words" and body["fallback_reason"] == "not_english" and PK not in _models(stt)


async def test_v1_text_format_has_no_extras_and_unknown_model_uses_the_setting(make_harness, wav):
    h, stt, w = await harness(make_harness)
    await _use_remote(h, w)
    assert (await h.client.put("/api/settings", json={"final_model": "parakeet-v2"})).status_code == 200
    r = await _v1(h, wav, model="whisper-1", language="en", response_format="text")
    assert r.text == "parakeet words" and _models(stt) == [PK]


async def test_v1_parakeet_not_installed_is_an_openai_409(make_harness, wav):
    h, stt, w = await harness(make_harness, pk_present=False)
    await _use_remote(h, w)
    r = await _v1(h, wav, model="parakeet", language="en")
    assert r.status_code == 409 and r.json()["error"]["code"] == "model_not_installed"


# ---------------------------------------------------------------- settings
async def test_settings_accept_parakeet_and_validate_the_fallback(h):
    r = await h.client.put("/api/settings", json={"final_model": "parakeet-v2", "live_model": "parakeet-v2",
                                                  "parakeet_fallback_model": "turbo"})
    s = r.json()
    assert r.status_code == 200 and s["final_model"] == "parakeet-v2" and s["live_model"] == "parakeet-v2"
    assert s["parakeet_fallback_model"] == "turbo" and s["parakeet_min_en_prob"] == 0.8
    for bad in ({"parakeet_fallback_model": "parakeet-v2"}, {"parakeet_fallback_model": "base"},
                {"final_model": "parakeet-v3"}):
        assert (await h.client.put("/api/settings", json=bad)).status_code == 422
    assert (await h.client.put("/api/settings", json={"parakeet_fallback_model": None})).status_code == 422
    assert (await h.client.get("/api/settings")).json()["parakeet_fallback_model"] == "turbo"


async def test_the_default_fallback_is_large_v3(h):
    assert (await h.client.get("/api/settings")).json()["parakeet_fallback_model"] == "large-v3"


# ---------------------------------------------------------------- compare
async def test_compare_with_parakeet_on_an_arabic_job_is_409_english_only(make_harness, wav):
    h, stt, w = await harness(make_harness)
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="ar", model="turbo"))["id"])
    r = await h.client.post(f"/api/jobs/{done['id']}/variants", json={"model": "parakeet-v2"})
    assert r.status_code == 409 and r.json()["code"] == "english_only" and "English" in r.json()["error"]
    assert PK not in _models(stt)


async def test_compare_with_parakeet_on_an_english_job_runs_on_parakeet(make_harness, wav):
    h, stt, w = await harness(make_harness)
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="en", model="turbo"))["id"])
    r = await h.client.post(f"/api/jobs/{done['id']}/variants", json={"model": "parakeet-v2"})
    assert r.status_code == 202, r.text
    import asyncio
    for _ in range(100):
        v = (await h.client.get(f"/api/jobs/{done['id']}/variants")).json()["variants"]
        if v and v[0]["status"] == "done":
            break
        await asyncio.sleep(0.05)
    assert v[0]["model"] == "parakeet-v2" and v[0]["status"] == "done" and PK in _models(stt)


async def test_compare_parakeet_not_installed_carries_the_code(make_harness, wav):
    h, stt, w = await harness(make_harness, pk_present=False)
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="en", model="turbo"))["id"])
    r = await h.client.post(f"/api/jobs/{done['id']}/variants", json={"model": "parakeet-v2"})
    assert r.status_code == 409 and r.json()["code"] == "model_not_installed"


# ---------------------------------------------------------------- Live
async def test_live_with_parakeet_needs_english(make_harness):
    h, stt, w = await harness(make_harness)
    for language in ("auto", "ar"):
        r = await h.client.post("/api/live/sessions", json={"language": language, "model": "parakeet-v2",
                                                            "worker_id": w["id"]})
        assert r.status_code == 422 and r.json()["reason"] == "english_only", r.text
    r = await h.client.post("/api/live/sessions", json={"language": "en", "model": "parakeet-v2",
                                                        "worker_id": w["id"]})
    assert r.status_code == 201 and r.json()["model"] == "parakeet-v2", r.text


async def test_live_setting_parakeet_applies_to_a_session_without_a_model(make_harness):
    h, stt, w = await harness(make_harness)
    assert (await h.client.put("/api/settings", json={"live_model": "parakeet-v2"})).status_code == 200
    r = await h.client.post("/api/live/sessions", json={"language": "auto", "worker_id": w["id"]})
    assert r.status_code == 422 and r.json()["reason"] == "english_only"


async def test_live_parakeet_not_downloaded_is_model_missing(make_harness):
    h, stt, w = await harness(make_harness, pk_present=False)
    r = await h.client.post("/api/live/sessions", json={"language": "en", "model": "parakeet-v2",
                                                        "worker_id": w["id"]})
    assert r.status_code == 409 and r.json()["reason"] == "model_missing"


# ---------------------------------------------------------------- the three columns
def test_the_columns_are_added_once_and_an_old_database_keeps_its_rows(tmp_path):
    from whisper_app.db import Database
    path = str(tmp_path / "old.db")
    db = Database(path)
    db.conn.execute("INSERT INTO jobs(id, filename, source, size_bytes, language_req, prompt, status, created_at)"
                    " VALUES('a', 'x.wav', 'upload', 1, 'auto', '', 'done', 't')")
    for col in ("fallback_reason", "vocab_skipped", "model_parts"):     # what a database from before P11 looks like
        db.conn.execute(f"ALTER TABLE jobs DROP COLUMN {col}")
    db.conn.close()
    for _ in range(2):                                                  # the second open is a no-op
        db = Database(path)
        cols = {r["name"] for r in db.conn.execute("PRAGMA table_info(jobs)")}
        assert {"fallback_reason", "vocab_skipped", "model_parts"} <= cols
        row = db.one("SELECT fallback_reason, vocab_skipped, model_parts, id FROM jobs")
        assert row["id"] == "a" and row["fallback_reason"] is None and row["model_parts"] is None
        db.conn.close()


# ---------------------------------------------------------------- GPU sharing: the long-clip figure
def _health(row_extra=None, **kw):
    row = {**PK_ROW, **(row_extra or {})}
    return {"mem_kind": "vram", "models": [row], "loaded_models": [], **kw}


def test_speech_need_uses_need_mb_long_for_a_long_clip():
    assert speech_need(_health(), PK).mb == 3800                      # no length: as before
    assert speech_need(_health(), PK, 30).mb == 3800
    assert speech_need(_health(), PK, 120).mb == 3800                 # the threshold is "longer than"
    assert speech_need(_health(), PK, 121).mb == 5450
    assert speech_need(_health({"need_mb_long": 6000, "long_audio_s": 60}), PK, 90).mb == 6000


def test_speech_need_falls_back_to_the_constants():
    row = {"need_mb_long": None, "long_audio_s": None}
    row = {k: v for k, v in PK_ROW.items() if k not in ("need_mb_long", "long_audio_s")}
    h = {"mem_kind": "vram", "models": [row], "loaded_models": []}
    assert speech_need(h, PK, 300).mb == gs.PARAKEET_LONG_MB == 5450
    assert speech_need(h, PK, 100).mb == 3800


def test_speech_need_never_changes_a_whisper_row():
    h = {"mem_kind": "vram", "loaded_models": [], "models": [
        {"id": LARGE_ID, "present": True, "need_mb": 5442, "engine": "whisper"}]}
    assert speech_need(h, LARGE_ID, 3600).mb == 5442 and speech_need(h, LARGE_ID).mb == 5442


def test_speech_need_on_a_cpu_provider_holds_no_vram_at_any_length():
    h = _health({"need_mb": 0, "need_mb_long": None, "provider": "cpu"})
    assert speech_need(h, PK, 600).mb == 0


def test_speech_need_with_the_auto_provider_plans_the_card_above_the_cpu_limit():
    row = {"need_mb": 3800, "provider": "auto", "cpu_max_audio_s": 30, "need_mb_long": 5450, "long_audio_s": 120}
    assert speech_need(_health(row), PK, 20).mb == 0                  # a command: the CPU, no VRAM (review W1)
    assert speech_need(_health(row), PK, 30).mb == 0
    assert speech_need(_health(row), PK, 31).mb == 3800               # a recording: the card
    assert speech_need(_health(row), PK, 200).mb == 5450
    assert speech_need(_health(row), PK).mb == 3800                   # unknown length: the plain figure
    row = {"need_mb": 0, "need_mb_long": 5450, "cpu_max_audio_s": 30}
    assert speech_need(_health(row), PK, 20).mb == 0 and speech_need(_health(row), PK, 31).mb == 5450


def test_a_resident_parakeet_is_still_resident_whatever_the_length():
    h = _health(loaded_models=[PK])
    need = speech_need(h, PK, 600)
    assert need.resident is True and need.mb == 5450


async def test_the_worker_row_keys_are_forwarded_verbatim(make_harness):
    h, stt, w = await harness(make_harness)
    probe = await h.svc.pool.probe(h.svc.workers.row(w["id"]))
    row = next(m for m in probe["models"] if m["id"] == PK)
    assert row["need_mb_long"] == 5450 and row["long_audio_s"] == 120 and row["engine"] == "parakeet"
    assert next(m for m in probe["models"] if m["id"] == LARGE_ID).get("need_mb_long") is None


def test_route_is_a_plain_value():
    r = Route(PK, "large-v3", LARGE_ID)
    assert r.parakeet == PK and r.fallback_key == "large-v3"
    assert json.dumps({"fallback": r.fallback})


# ---------------------------------------------------------------- review fixes
async def test_auto_without_the_fallback_runs_parakeet_unchecked_with_a_note(make_harness, wav):
    h, stt, w = await harness(make_harness)
    next(m for m in stt.models if m["id"] == LARGE_ID)["present"] = False
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="auto", model="parakeet-v2"))["id"])
    assert done["status"] == "done" and done["model"] == "parakeet-v2" and _models(stt) == [PK]
    assert "not checked" in done["model_note"] and done["fallback_reason"] is None
    assert done["language"] is None and done["language_source"] is None   # review W2: never labelled "detected"


async def test_a_chosen_other_language_needs_the_fallback_downloaded(make_harness, wav):
    h, stt, w = await harness(make_harness)
    next(m for m in stt.models if m["id"] == LARGE_ID)["present"] = False
    h.svc.pool.forget_probe(w["id"])
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")},
                                data={"worker_id": w["id"], "language": "ar", "model": "parakeet-v2"})
    assert r.status_code == 409 and r.json()["code"] == "model_not_installed" and "large-v3" in r.json()["error"]
    with open(wav, "rb") as f:                                       # English needs only Parakeet
        r = await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")},
                                data={"worker_id": w["id"], "language": "en", "model": "parakeet-v2"})
    assert r.status_code == 201


async def test_compare_with_parakeet_needs_a_known_english_parent(make_harness, wav):
    h, stt, w = await harness(make_harness)
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="auto", model="turbo"))["id"])
    h.svc.store.update(done["id"], language_detected=None)           # the language was never settled
    r = await h.client.post(f"/api/jobs/{done['id']}/variants", json={"model": "parakeet-v2"})
    assert r.status_code == 409 and r.json()["code"] == "english_only" and "isn't known" in r.json()["error"]


async def test_live_422_wording_does_not_repeat_itself(make_harness):
    h, stt, w = await harness(make_harness)
    r = await h.client.post("/api/live/sessions", json={"language": "auto", "model": "parakeet-v2",
                                                        "worker_id": w["id"]})
    msg = r.json()["error"]
    assert msg.count("English") == 2 and "not English" not in msg and "set the session's language" in msg


async def test_a_parakeet_job_shows_no_model_until_a_chunk_ran(make_harness, wav):
    h, stt, w = await harness(make_harness)
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="en", model="parakeet-v2"))["id"])
    assert done["model"] == "parakeet-v2" and done["transcribed_by"].startswith("Parakeet")


async def test_a_resumed_job_does_not_flip_language_on_its_last_short_chunk(make_harness, wav, monkeypatch):
    """Review W1: 2 s English finished, then the worker is busy on the 1 s Arabic chunk and the job resumes. The
    settle counts the earlier run's audio, so the job stays English (it used to become Arabic)."""
    sr = 16000
    monkeypatch.setattr("whisper_app.runner.plan_chunks", lambda pcm, *a, **k: [0, 2 * sr, 3 * sr])
    h, stt, w = await harness(make_harness, probs=[{"en": 0.95}, {"en": 0.95}, {"ar": 0.95}])
    stt.busy_once = True
    done = await h.wait_status((await h.upload(wav, worker_id=w["id"], language="auto", model="parakeet-v2"))["id"],
                               timeout=20)
    assert done["status"] == "done" and not stt.busy_once               # the resume really happened
    assert [p["model"] for p in done["model_parts"]] == ["parakeet-v2", "large-v3"]
    assert stt.seq[-1][1]["language"] == "ar" and done["language"] == "en"


async def test_a_failed_probe_or_an_offline_mark_drops_the_stale_model_list(h):
    store = h.svc.pool.store
    wid = store.rows()[0]["id"]
    await h.svc.pool.probe(store.row(wid), force=True)
    assert store.row(wid)["models"]
    h.svc.pool.mark(wid, "busy", "x")
    assert "models" not in store.row(wid)
    await h.svc.pool.probe(store.row(wid), force=True)
    assert store.row(wid)["models"]
    h.svc.pool.mark(wid, "offline", "x")
    assert "models" not in store.row(wid)


async def test_parakeet_gone_mid_job_runs_the_chunk_on_the_whisper_fallback(h, wav, monkeypatch):
    """The list said Parakeet was there, the worker answers 'not installed' for it: that chunk falls back to the job's
    Whisper model (reason `unavailable`); the job is never failed for it."""
    mac_lists_parakeet(h, monkeypatch)
    await h.svc.pool.probe(h.svc.pool.store.rows()[0], force=True)
    h.worker.installed.discard(PK)                  # the weights vanished after the probe listed them
    done = await h.wait_status((await h.upload(wav, language="en", model="parakeet-v2"))["id"])
    assert done["status"] == "done", done["error"]
    assert done["fallback_reason"] == "unavailable" and done["model"] != "parakeet-v2"
    assert h.worker.calls[-1]["model"] == MODELS["large-v3"] or h.worker.calls[-1]["model"] == MODELS["turbo"]
