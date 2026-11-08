"""P11 S3: the Home Assistant speech-to-text engine with Parakeet routing (ParakeetEngine) and its listener row.

Fake CUDA worker only (test_parakeet_routing.PkSTT over httpx.MockTransport): no real worker, no network."""
import asyncio

import httpx
import numpy as np
import pytest
from wyoming.client import AsyncTcpClient
from wyoming.info import Describe, Info

from test_parakeet_routing import PK, PkSTT
from test_wyoming_listeners import WORKERS, body, db, net, store, store_for  # noqa: F401 - fixtures
from test_wyoming_server import SR, one_request, quiet_disconnect, text_of, tone
from test_workers import add_remote
from whisper_app.utterance import (EngineError, EngineRequest, ParakeetEngine, WhisperEngine)
from whisper_app.wyoming_listeners import PRESETS, ListenerInvalid
from whisper_app.wyoming_server import ListenerConfig, ListenerServer

EN = {"en": 0.97, "ar": 0.01}
PCM = (0.1 * np.sin(2 * np.pi * 1000 * np.arange(SR) / SR)).astype(np.float32)


class Gate:
    """Wraps the fake worker: Parakeet can be slow (`delay`) or 404 (`gone`) — what the app sees from a real one."""

    def __init__(self, stt: PkSTT, delay: float = 0.0, gone: bool = False):
        self.stt, self.delay, self.gone = stt, delay, gone

    async def __call__(self, request):
        resp = self.stt(request)
        if self.stt.seq and self.stt.requests and self.stt.seq[-1][0] == PK and request.url.path.endswith(
                "/audio/transcriptions"):
            if self.delay:
                await asyncio.sleep(self.delay)
            if self.gone:
                return httpx.Response(404, json={"error": "model_not_installed", "model_not_installed": True})
        return resp


async def rig(make_harness, *, delay=0.0, gone=False, probs=EN, **kw):
    stt = PkSTT(probs=probs, **kw)
    h = await make_harness(worker_transport=httpx.MockTransport(Gate(stt, delay, gone)))
    w = await add_remote(h)
    whisper = WhisperEngine(h.svc.pool, h.svc.runtime_settings, h.svc.vocabulary, h.svc.tmp)
    return h, stt, w, whisper


def req(w, **kw) -> EngineRequest:
    return EngineRequest(pcm=PCM, language="en", model="parakeet-v2", worker_id=w["id"], fallback_model="turbo", **kw)


# ---------------------------------------------------------------- routing (no language check)
def seq(stt):
    return [m for m, _ in stt.seq]


async def test_english_goes_straight_to_parakeet(make_harness):
    h, stt, w, whisper = await rig(make_harness)
    r = await ParakeetEngine(whisper).transcribe(req(w))
    assert (r.text, r.model, r.model_requested, r.fallback_reason) == ("parakeet words", "parakeet-v2",
                                                                      "parakeet-v2", None)
    assert seq(stt) == [PK]                                          # no Turbo check call
    pk = stt.seq[0][1]
    assert pk.get("language") == "en" and not pk.get("prompt")


async def test_parakeet_removed_falls_back_unavailable(make_harness):
    h, stt, w, whisper = await rig(make_harness, gone=True)
    r = await ParakeetEngine(whisper).transcribe(req(w))
    assert (r.text, r.model, r.fallback_reason) == ("whisper words", "turbo", "unavailable")
    assert seq(stt) == [PK, "large-v3-turbo"] and stt.seq[1][1].get("language") == "en"


async def test_parakeet_507_falls_back_unavailable(make_harness):
    h, stt, w, whisper = await rig(make_harness)
    stt.pk_mode = "507"
    r = await ParakeetEngine(whisper).transcribe(req(w))
    assert (r.model, r.fallback_reason) == ("turbo", "unavailable")


async def test_forced_deadline_falls_back_timeout(make_harness):
    h, stt, w, whisper = await rig(make_harness, delay=0.5)
    r = await ParakeetEngine(whisper, parakeet_sec=0.05, cold_sec=0.05).transcribe(req(w))
    assert (r.text, r.model, r.fallback_reason) == ("whisper words", "turbo", "timeout")


async def test_fallback_runs_with_english_and_the_dictionary_prompt(make_harness):
    h, stt, w, whisper = await rig(make_harness, gone=True)
    h.svc.vocabulary.store.create("GoDaddy")
    r = await ParakeetEngine(whisper).transcribe(req(w, vocabulary=True))
    assert r.fallback_reason == "unavailable" and r.model == "turbo"
    f = stt.seq[-1][1]
    assert f.get("language") == "en" and "GoDaddy" in f.get("prompt", "")
    assert not stt.seq[0][1].get("prompt")                                   # Parakeet never gets it


async def test_fallback_without_terms_or_with_dictionary_off_has_no_prompt(make_harness):
    h, stt, w, whisper = await rig(make_harness, gone=True)
    await ParakeetEngine(whisper).transcribe(req(w, vocabulary=True))        # no terms
    h.svc.vocabulary.store.create("GoDaddy")
    await ParakeetEngine(whisper).transcribe(req(w, vocabulary=False))       # listener's Dictionary off
    assert [not f.get("prompt") for m, f in stt.seq if m != PK] == [True, True]


async def test_deadline_is_6s_warm_10s_cold_and_never_more_than_the_budget(make_harness):
    h, stt, w, whisper = await rig(make_harness)
    waits = []
    orig = whisper.transcribe

    async def spy(r, *, timeout_sec=None):
        waits.append(timeout_sec)
        return await orig(r, timeout_sec=timeout_sec)

    whisper.transcribe = spy
    for m in stt.models:
        if m["id"] == PK:
            m["loaded"] = True
    h.svc.pool._probes.clear()
    await ParakeetEngine(whisper).transcribe(req(w))
    assert 5 < waits[-1] <= 6
    for m in stt.models:
        if m["id"] == PK:
            m["loaded"] = False
    h.svc.pool._probes.clear()
    await ParakeetEngine(whisper).transcribe(req(w))
    assert 9 < waits[-1] <= 10
    await ParakeetEngine(whisper, budget_sec=3).transcribe(req(w))
    assert waits[-1] <= 3


async def test_fallback_not_installed_runs_parakeet_with_the_rest_of_the_budget(make_harness):
    h, stt, w, whisper = await rig(make_harness)
    for m in stt.models:
        if m["id"] == "large-v3-turbo":
            m["present"] = False
    h.svc.pool._probes.clear()
    r = await ParakeetEngine(whisper).transcribe(req(w))
    assert (r.text, r.model, r.fallback_reason) == ("parakeet words", "parakeet-v2", None)
    assert seq(stt) == [PK]


async def test_silent_and_short_commands_answer_empty_without_a_worker_call(make_harness):
    h, stt, w, whisper = await rig(make_harness)
    eng = ParakeetEngine(whisper)
    for pcm in (np.zeros(SR, dtype=np.float32), PCM[:1000]):
        r = await eng.transcribe(EngineRequest(pcm=pcm, language="en", model="parakeet-v2", worker_id=w["id"]))
        assert r.text == "" and r.silent and r.fallback_reason is None
    assert stt.seq == []


async def test_vram_on_the_fallback_is_the_no_vram_code(make_harness):
    from whisper_app.worker_client import WorkerVramInsufficient
    h, stt, w, whisper = await rig(make_harness)

    async def boom(*a, **k):
        raise WorkerVramInsufficient("no room", need_mb=3000, free_mb=100)

    whisper.pool.client(whisper.pool.target(w["id"])).transcribe = boom
    with pytest.raises(EngineError) as e:                    # Parakeet 507 -> fallback 507 too: the command's error
        await ParakeetEngine(whisper).transcribe(req(w))
    assert e.value.code == "no_vram"


async def test_a_native_worker_without_the_row_falls_back_to_turbo(make_harness):
    h, stt, w, whisper = await rig(make_harness)
    native = h.svc.pool.store.rows()[0]
    assert native["kind"] == "native"
    h.worker.segments = [{"start": 0.0, "end": 1.0, "text": "native words"}]
    r = await ParakeetEngine(whisper).transcribe(EngineRequest(pcm=PCM, language="en", model="parakeet-v2",
                                                               worker_id=native["id"], fallback_model="turbo"))
    assert (r.model, r.fallback_reason) == ("turbo", "unavailable")


async def test_a_native_worker_that_lists_the_row_answers_on_parakeet(make_harness, monkeypatch):
    from test_parakeet_routing import mac_lists_parakeet
    h, stt, w, whisper = await rig(make_harness)
    mac_lists_parakeet(h, monkeypatch)
    native = h.svc.pool.store.rows()[0]
    h.worker.segments = [{"start": 0.0, "end": 1.0, "text": "mac parakeet words"}]
    r = await ParakeetEngine(whisper).transcribe(EngineRequest(pcm=PCM, language="en", model="parakeet-v2",
                                                               worker_id=native["id"], fallback_model="turbo"))
    assert (r.text, r.model, r.fallback_reason) == ("mac parakeet words", "parakeet-v2", None)
    assert h.worker.calls[-1]["model"] == PK and h.worker.calls[-1]["language"] == "en"


def test_segments_join_without_a_stray_period():
    from whisper_app.utterance import join_segments
    assert join_segments(["Set the living room thermostat.", "to 21 degrees."]) == \
        "Set the living room thermostat to 21 degrees."
    assert join_segments(["Turn it on.", "Then the fan."]) == "Turn it on. Then the fan."     # a real sentence stop
    assert join_segments(["Wait...", "and see."]) == "Wait... and see."
    assert join_segments(["a", "b"]) == "a b" and join_segments([]) == ""


# ---------------------------------------------------------------- state
async def test_engine_state_reasons(make_harness, monkeypatch):
    h, stt, w, whisper = await rig(make_harness)
    eng = ParakeetEngine(whisper)
    assert await eng.state(w["id"], "turbo") == (True, None, True)
    for m in stt.models:
        if m["id"] == PK:
            m["present"] = False
    h.svc.pool._probes.clear()
    assert await eng.state(w["id"], "turbo") == (False, "model_missing", True)
    stt.models[:] = [m for m in stt.models if m["id"] != PK]
    h.svc.pool._probes.clear()
    assert await eng.state(w["id"], "turbo") == (False, "addon_missing", True)
    next(m for m in stt.models if m["id"] == "large-v3")["present"] = False
    h.svc.pool._probes.clear()
    assert (await eng.state(w["id"], "large-v3"))[2] is False                  # Large-v3 is not downloaded
    native = h.svc.pool.store.rows()[0]["id"]
    assert (await eng.state(native, "turbo"))[:2] == (False, "addon_missing")      # a Mac without the add-on: no row
    from test_parakeet_routing import mac_lists_parakeet
    mac_lists_parakeet(h, monkeypatch)
    h.svc.pool._probes.clear()
    assert (await eng.state(native, "turbo"))[:2] == (True, None)
    stt.mode = "offline"
    h.svc.pool._probes.clear()
    assert (await eng.state(w["id"], "turbo"))[:2] == (False, "offline")


# ---------------------------------------------------------------- listener validation + preset
def test_parakeet_listener_defaults_and_validation(store):
    row = store.create(body(engine="parakeet"))
    assert (row["engine"], row["model"], row["language"], row["fallback_model"]) == ("parakeet", "parakeet-v2",
                                                                                     "en", "turbo")
    assert store.create(body(name="B", port=47101, engine="parakeet", model="parakeet",
                             fallback_model="large-v3"))["fallback_model"] == "large-v3"
    for bad, code in ((dict(language="ar"), "bad_language"), (dict(language="auto"), "bad_language"),
                      (dict(model="turbo"), "bad_model"), (dict(fallback_model="none"), "bad_fallback_model"),
                      (dict(fallback_model="parakeet-v2"), "bad_fallback_model")):
        with pytest.raises(ListenerInvalid) as e:
            store.create(body(name="C", port=47102, engine="parakeet", **bad))
        assert e.value.code == code


def test_whisper_listener_rules_are_unchanged(store):
    assert store.create(body())["fallback_model"] is None
    with pytest.raises(ListenerInvalid) as e:
        store.create(body(name="D", port=47103, fallback_model="turbo"))
    assert e.value.code == "not_applicable"
    with pytest.raises(ListenerInvalid) as e:
        store.create(body(name="E", port=47104, model="parakeet-v2"))
    assert e.value.code == "bad_model"


def test_engine_switch_and_no_migration(store, db):
    old = store.create(body())                                           # a listener saved before Parakeet
    assert (old["engine"], old["model"]) == ("whisper", "turbo")
    store2 = store_for(db)                                               # a restart migrates nothing
    assert store2.row(old["id"])["engine"] == "whisper"
    p = store.update(old["id"], {"engine": "parakeet"})
    assert (p["engine"], p["model"], p["fallback_model"]) == ("parakeet", "parakeet-v2", "turbo")
    w = store.update(old["id"], {"engine": "whisper"})
    assert (w["engine"], w["model"], w["fallback_model"]) == ("whisper", "turbo", None)


def test_assist_en_preset_is_parakeet_with_turbo_and_assist_ar_is_the_dialect_turbo():
    by = {p["key"]: p for p in PRESETS}
    a = by["assist_en"]
    assert (a["engine"], a["model"], a["fallback_model"], a["language"]) == ("parakeet", "parakeet-v2", "turbo", "en")
    assert (by["assist_ar"]["engine"], by["assist_ar"]["model"]) == ("whisper", "turbo-ar")    # #68


# ---------------------------------------------------------------- server: Recent + info
class Fixed:
    def __init__(self, **kw):
        self.kw = kw

    async def transcribe(self, r):
        from whisper_app.utterance import EngineResult
        return EngineResult(text="turn on the light", language="en", worker_name="RTX", audio_sec=1.0, **self.kw)


async def test_recent_carries_the_answering_model_and_the_routing_fields():
    cfg = ListenerConfig(id="l1", name="Assist EN", port=0, engine="parakeet", model="parakeet-v2",
                         fallback_model="turbo", language="en")
    srv = ListenerServer(cfg, Fixed(model="turbo", model_requested="parakeet-v2", fallback_reason="timeout",
                                    language_probability=0.97123), host="127.0.0.1")
    await srv.start()
    try:
        ev = await one_request(srv.port, tone(1.0))
        assert text_of(ev) == "turn on the light"
        [e] = srv.recent.list()
        assert (e["model"], e["model_requested"], e["fallback_reason"], e["language_probability"]) == (
            "turbo", "parakeet-v2", "timeout", 0.971)
    finally:
        await srv.stop()


async def test_info_advertises_parakeet_v2_english_with_attribution():
    cfg = ListenerConfig(id="l1", name="Assist EN", port=0, engine="parakeet", model="parakeet-v2",
                         fallback_model="turbo", language="en")
    srv = ListenerServer(cfg, Fixed(), host="127.0.0.1")
    await srv.start()
    try:
        c = AsyncTcpClient("127.0.0.1", srv.port)
        await c.connect()
        await c.write_event(Describe().event())
        info = Info.from_event(await asyncio.wait_for(c.read_event(), 5))
        await quiet_disconnect(c)
        [m] = info.asr[0].models
        assert m.name == "parakeet-tdt-0.6b-v2" and m.languages == ["en"]
        assert "NVIDIA" in m.attribution.name and "parakeet" in m.attribution.url
    finally:
        await srv.stop()


# ---------------------------------------------------------------- #70 far-field enhancement
from test_farfield import speech_like  # noqa: E402
from whisper_app import farfield  # noqa: E402


def _s16(x) -> bytes:
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


QUIET = speech_like(2.0, -50.0, -75.0)         # under the old -44 dBFS gate in every 1-s window


async def _listener(make_harness, **kw):
    h, stt, w, whisper = await rig(make_harness, gone=True)               # Parakeet answers 404: the fallback runs
    cfg = ListenerConfig(id="l1", name="Assist EN", port=0, engine="parakeet", model="parakeet-v2",
                         fallback_model="turbo", language="en", worker_id=w["id"])
    srv = ListenerServer(cfg, ParakeetEngine(whisper), host="127.0.0.1", **kw)
    await srv.start()
    return srv, stt


async def test_enhancement_runs_once_even_when_the_fallback_answers(make_harness, monkeypatch):
    calls = []
    real = farfield.enhance
    monkeypatch.setattr(farfield, "enhance", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    srv, stt = await _listener(make_harness)
    try:
        assert text_of(await one_request(srv.port, _s16(QUIET))) == "whisper words"
    finally:
        await srv.stop()
    assert seq(stt) == [PK, "large-v3-turbo"]                              # Parakeet tried, the fallback answered
    assert len(calls) == 1                                                 # one pass, not one per engine
    e = srv.recent.list()[0]
    assert e["fallback_reason"] == "unavailable" and e["level"]["reason"] == "boost"


async def test_a_quiet_command_reaches_parakeet_only_when_enhancement_is_on(make_harness):
    srv, stt = await _listener(make_harness)
    try:
        assert text_of(await one_request(srv.port, _s16(QUIET))) == "whisper words"
    finally:
        await srv.stop()
    assert stt.seq                                                         # a worker call happened
    srv, stt = await _listener(make_harness, enhance_fn=lambda: {"enhance": False})
    try:
        assert text_of(await one_request(srv.port, _s16(QUIET))) == ""
        assert srv.recent.list()[0]["level"]["reason"] == "off"
    finally:
        await srv.stop()
    assert not stt.seq                                                     # today's gate: silent, no worker call


async def test_noise_alone_is_silent_without_a_worker_call_on_parakeet(make_harness):
    srv, stt = await _listener(make_harness)
    try:
        hiss = (np.random.default_rng(2).standard_normal(2 * SR) * 0.0025).astype(np.float32)
        assert text_of(await one_request(srv.port, _s16(hiss))) == ""
    finally:
        await srv.stop()
    assert not stt.seq


async def test_parakeet_engine_uses_the_speech_verdict_and_keeps_it_for_the_fallback(make_harness):
    h, stt, w, whisper = await rig(make_harness, gone=True)
    r = await ParakeetEngine(whisper).transcribe(
        EngineRequest(pcm=PCM * 0.0, language="en", model="parakeet-v2", worker_id=w["id"], fallback_model="turbo",
                      speech=True, raw_rms=np.zeros(1, dtype=np.float32)))
    assert r.text and seq(stt) == [PK, "large-v3-turbo"]                   # the verdict says speech: it was sent
    stt.seq.clear()
    r = await ParakeetEngine(whisper).transcribe(
        EngineRequest(pcm=PCM, language="en", model="parakeet-v2", worker_id=w["id"], fallback_model="turbo",
                      speech=False))
    assert r.silent and not stt.seq                                        # the verdict says no speech: not sent
