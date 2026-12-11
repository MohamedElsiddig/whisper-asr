"""#68 S3: the Arabic-dialect Whisper Turbo (`turbo-ar`) in the app: the registry, Home Assistant listeners (Arabic only,
no `auto`, the one-time Assist AR switch), the language hint log and the no-vocabulary rule.

Fake CUDA worker only (test_parakeet_routing.PkSTT over httpx.MockTransport): no real worker, no network."""
import asyncio
import logging

import httpx
import numpy as np
import pytest

from test_parakeet_routing import LARGE_ID, TURBO_ID, PkSTT
from test_wyoming_listeners import WORKERS, body, db, net, store, store_for  # noqa: F401 - fixtures
from test_wyoming_server import SR, describe, listen, one_request, tone, wh, whisper  # noqa: F401 - fixtures
from test_workers import add_remote
from whisper_app import models as M
from whisper_app.gpu_share import speech_need, whisper_mb
from whisper_app.models import (DISPLAY, ENGINE, LANGUAGES, PROMPTABLE, SIZES, TRANSLATES, TURBO_AR, WORKER_IDS,
                                ModelInvalid, check_model, for_task, lenient, supports, worker_id_for)
from whisper_app.utterance import EngineError, EngineRequest, WhisperEngine
from whisper_app.wyoming_listeners import AR_SWITCH_KEY, PRESETS, ListenerInvalid
from whisper_app.wyoming_server import MODEL_DESCRIPTION

AR = "large-v3-turbo-ar"
AR_ROW = {"id": AR, "name": "Whisper Turbo · Arabic dialects", "present": True, "loaded": False,
          "size_bytes": 1_617_884_929, "default": False, "downloadable": True, "engine": "whisper",
          "languages": ["ar"], "licence": "apache-2.0", "promptable": False, "converted": True, "need_mb": 2400}
PCM = (0.1 * np.sin(2 * np.pi * 1000 * np.arange(SR) / SR)).astype(np.float32)


class ArSTT(PkSTT):
    """A CUDA worker whose model list carries the dialect Turbo row (`ar_present`: downloaded or not)."""

    def __init__(self, ar_present=True, **kw):
        super().__init__(**kw)
        self.models.append({**AR_ROW, "present": ar_present})
        self.converts: list[str] = []

    def __call__(self, request):
        if request.url.path.endswith("/download/convert"):               # the worker's "Retry conversion"
            import json
            model_id = json.loads(request.content or b"{}").get("model_id")
            self.converts.append(model_id)
            self.download_state = {"status": "running", "model_id": model_id, "bytes": 1, "total": 1,
                                   "error": None, "phase": "verifying", "code": None, "elapsed_s": None}
            return httpx.Response(202, json={"download": self.download_state})
        return super().__call__(request)


async def rig(make_harness, **kw):
    stt = ArSTT(**kw)
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    return h, stt, w


def cuda_row(*listed, capable=True, kind="openai_compatible"):
    return {"id": "w-1", "kind": kind, "models_capable": capable,
            "models": [{"id": i, "present": True} for i in listed] if listed or capable else None}


# ---------------------------------------------------------------- the registry
def test_registry_maps():
    assert WORKER_IDS[TURBO_AR] == AR and ENGINE[TURBO_AR] == "whisper"
    assert LANGUAGES[TURBO_AR] == ("ar",) and PROMPTABLE[TURBO_AR] is False and TRANSLATES[TURBO_AR] is False
    assert DISPLAY[TURBO_AR] == "Whisper Turbo · Arabic dialects" and SIZES[TURBO_AR] == 1_617_884_929
    assert TURBO_AR not in M.MODELS and TURBO_AR not in M.NAMES      # outside MODELS, like Parakeet


def test_only_an_allow_ar_caller_may_name_it():
    for v in (TURBO_AR, AR, "large-v3-turbo-ar", M.TURBO_AR_REPO, "Turbo-AR"):
        assert check_model(v, allow_ar=True) == TURBO_AR, v
    for v in (TURBO_AR, AR, M.TURBO_AR_REPO):                     # final_model, Live, /v1: never
        with pytest.raises(ModelInvalid):
            check_model(v)
    assert lenient("turbo-ar", "turbo") == "turbo"
    assert check_model("turbo", allow_ar=True) == "turbo" and check_model("large-v3", allow_ar=True) == "large-v3"


def test_supports_only_when_the_worker_lists_the_row():
    assert supports(cuda_row(AR), TURBO_AR) is True
    assert supports(cuda_row("large-v3"), TURBO_AR) is False                 # a CUDA worker from before S2
    assert supports(cuda_row(), TURBO_AR) is False
    assert supports({"id": "w", "kind": "openai_compatible", "models_capable": True}, TURBO_AR) is False   # no list
    assert supports(cuda_row(AR, capable=False), TURBO_AR) is False          # a plain server
    assert supports(None, TURBO_AR) is False
    mac = cuda_row("mlx-community/whisper-large-v3-mlx", kind="native")
    assert supports(mac, TURBO_AR) is False                                  # a Mac worker from before the conversion
    mac_ar = cuda_row("mlx-community/whisper-large-v3-mlx", AR, kind="native")
    assert supports(mac_ar, TURBO_AR) is True and worker_id_for(mac_ar, TURBO_AR) == AR     # one that lists it does
    assert supports(mac, "turbo") and supports(mac, "large-v3")


def test_worker_id_for():
    assert worker_id_for(cuda_row(AR), TURBO_AR) == AR
    assert worker_id_for(cuda_row("large-v3"), TURBO_AR) is None
    assert worker_id_for(cuda_row(kind="native"), TURBO_AR) is None
    assert worker_id_for(cuda_row(AR), "turbo") == "large-v3-turbo"           # the others are unchanged


def test_turbo_ar_does_not_translate_so_a_translation_runs_on_large_v3():
    key, note = for_task(TURBO_AR, "translate")
    assert key == "large-v3" and "can't translate" in note


def test_gpu_share_plans_from_sizes_when_the_worker_has_no_need():
    assert whisper_mb({"id": AR}, "vram") == 1_617_884_929 // 2**20 + 900          # SIZES, plus the card's overhead
    assert whisper_mb({"id": AR, "need_mb": 2400}, "vram") == 2400                 # the worker's own figure wins
    assert whisper_mb({"id": "unknown"}, "vram") is None
    need = speech_need({"models": [{"id": AR, "present": True}], "mem_kind": "vram"}, AR)
    assert need is not None and need.mb == 1_617_884_929 // 2**20 + 900


# ---------------------------------------------------------------- listeners: Arabic only, no auto
def test_a_turbo_ar_listener_is_arabic_only(store):
    row = store.create(body(engine="whisper", model=TURBO_AR, language="ar"))
    assert (row["engine"], row["model"], row["language"]) == ("whisper", TURBO_AR, "ar")
    for language in ("en", "auto"):
        with pytest.raises(ListenerInvalid) as e:
            store.create(body(name="Other", port=body()["port"] + 1, engine="whisper", model=TURBO_AR,
                              language=language))
        assert (e.value.code, e.value.field) == ("bad_language", "language")
    with pytest.raises(ListenerInvalid) as e:                    # an edit to English is refused the same way
        store.update(row["id"], {"language": "en"})
    assert e.value.code == "bad_language"
    other = store.create(body(name="English", port=body()["port"] + 2))        # English on Turbo
    with pytest.raises(ListenerInvalid) as e:                    # the model switch alone cannot make it Arabic-only
        store.update(other["id"], {"model": TURBO_AR})
    assert e.value.code == "bad_language"
    assert store.update(other["id"], {"model": TURBO_AR, "language": "ar"})["model"] == TURBO_AR


def test_stt_listeners_reject_auto(store):
    for model in ("turbo", "large-v3", None):
        with pytest.raises(ListenerInvalid) as e:
            store.create(body(language="auto", **({"model": model} if model else {})))
        assert (e.value.code, e.value.field) == ("bad_language", "language")
    assert store.create(body(language="ar"))["language"] == "ar"
    tts = store.create({"name": "Say", "port": body()["port"] + 3, "type": "tts", "engine": "paradee"})
    assert tts["language"] == "en"


def test_stored_auto_listeners_take_their_models_language(db):
    store_for(db)                                                 # the schema
    now = "2026-11-07T00:00:00Z"
    for i, (model, engine) in enumerate([("large-v3", "whisper"), (TURBO_AR, "whisper"), ("turbo", "whisper"),
                                         ("parakeet-v2", "parakeet")]):
        db.execute("INSERT INTO wyoming_listeners(id, type, name, name_key, enabled, port, language, engine, model,"
                   " allow, allow_any, keep_in_history, vocabulary, created_at, updated_at)"
                   " VALUES(?,?,?,?,1,?,?,?,?,'[]',0,0,1,?,?)",
                   (f"l{i}", "stt", f"L{i}", f"l{i}", 10310 + i, "auto", engine, model, now, now))
    s = store_for(db)                                             # a boot: the migration runs
    assert {r["id"]: r["language"] for r in s.rows()} == {"l0": "ar", "l1": "ar", "l2": "en", "l3": "en"}
    assert s._migrate_stt_auto() == 0                             # idempotent


def test_assist_ar_preset_defaults_to_the_dialect_turbo():
    p = next(x for x in PRESETS if x["key"] == "assist_ar")
    assert (p["engine"], p["model"], p["language"]) == ("whisper", TURBO_AR, "ar")


# ---------------------------------------------------------------- the one-time Assist AR switch
def _assist_ar(store, **kw):
    return store.create(body(name="Assist AR", language="ar", engine="whisper", model="large-v3", **kw))


def test_switch_moves_arabic_large_v3_listeners_once(store, db):
    ar = _assist_ar(store, worker_id="w-1")
    en = store.create(body(name="Assist EN", port=body()["port"] + 1, model="large-v3"))   # English: untouched
    turbo = store.create(body(name="Turbo AR", port=body()["port"] + 2, language="ar", model="turbo"))
    assert store.ar_switch() is None
    assert store.switch_arabic_to_turbo_ar("w-1", None, now="t1") == [ar["id"]]
    assert store.row(ar["id"])["model"] == TURBO_AR
    assert store.row(en["id"])["model"] == "large-v3" and store.row(turbo["id"])["model"] == "turbo"
    assert store.ar_switch() == {"at": "t1", "listener_ids": [ar["id"]], "worker_id": "w-1", "seen": False}
    store.update(ar["id"], {"model": "large-v3"})                 # the owner puts it back ...
    assert store.switch_arabic_to_turbo_ar("w-1", None) == []     # ... and it never repeats
    assert store.row(ar["id"])["model"] == "large-v3"
    assert db.get_setting(AR_SWITCH_KEY)["at"] == "t1"


def test_switch_is_one_time_per_worker_and_a_revert_survives_a_later_probe_of_another_worker(store, db):
    mac = _assist_ar(store)                                       # no pin: the default worker
    cuda = store.create(body(name="Assist AR 2", port=body()["port"] + 1, language="ar", engine="whisper",
                             model="large-v3", worker_id="w-1"))
    assert store.switch_arabic_to_turbo_ar("w-1", "w-mac", now="t1") == [cuda["id"]]
    assert store.row(mac["id"])["model"] == "large-v3"            # its worker has not listed the model yet
    assert store.ar_switch() == {"at": "t1", "listener_ids": [cuda["id"]], "worker_id": "w-1", "seen": False}
    store.update(cuda["id"], {"model": "large-v3"})               # the owner reverts the first one ...
    assert store.switch_arabic_to_turbo_ar("w-mac", "w-mac", now="t2") == [mac["id"]]
    assert store.row(cuda["id"])["model"] == "large-v3"           # ... and the second worker's switch does not redo it
    assert store.switch_arabic_to_turbo_ar("w-1", "w-mac") == []  # nor does a re-probe of the first (memory) ...
    assert db.get_setting(AR_SWITCH_KEY)["workers"] == {"w-1": [cuda["id"]], "w-mac": [mac["id"]]}
    assert store.ar_switch()["listener_ids"] == [cuda["id"], mac["id"]] and store.ar_switch()["at"] == "t1"
    fresh = store_for(db)                                         # ... or after a restart (read from the database)
    assert fresh.switch_arabic_to_turbo_ar("w-1", "w-mac") == []
    assert fresh.row(cuda["id"])["model"] == "large-v3"


def test_a_second_worker_that_moves_listeners_shows_the_note_again(store):
    store.switch_arabic_to_turbo_ar("w-x", None, now="t1")        # nothing moved on the first worker
    assert store.ar_switch()["listener_ids"] == []
    store.mark_ar_switch_seen()
    cuda = _assist_ar(store, worker_id="w-1")
    assert store.switch_arabic_to_turbo_ar("w-1", None, now="t2") == [cuda["id"]]
    assert store.ar_switch() == {"at": "t2", "listener_ids": [cuda["id"]], "worker_id": "w-1", "seen": False}


def test_the_trap_an_early_probe_records_an_empty_switch_and_a_later_large_v3_listener_stays(store):
    """QA's trap note: the default worker lists the row at start-up before any Arabic listener exists. The switch records an
    empty entry for it, so an Arabic Large-v3 listener created afterwards is never switched. Accepted: a new Arabic
    listener defaults to turbo-ar anyway (the form and the assist_ar preset)."""
    assert store.switch_arabic_to_turbo_ar("w-1", "w-1") == []
    late = _assist_ar(store)                                      # the default worker (w-1)
    assert store.switch_arabic_to_turbo_ar("w-1", "w-1") == []
    assert store.row(late["id"])["model"] == "large-v3"


def test_switch_with_no_listener_records_an_empty_switch_so_a_later_one_stays(store):
    assert store.switch_arabic_to_turbo_ar("w-1", None) == []
    assert store.ar_switch()["listener_ids"] == [] and store.ar_switch()["worker_id"] == "w-1"
    late = _assist_ar(store, worker_id="w-1")
    assert store.switch_arabic_to_turbo_ar("w-1", None) == []
    assert store.row(late["id"])["model"] == "large-v3"


async def test_switch_happens_as_soon_as_a_probe_lists_the_row_even_before_the_download(make_harness):
    """68b4 A: the listener moves to the dialect Turbo now; Large-v3 answers until the model is downloaded."""
    h, stt, w = await rig(make_harness, ar_present=False)
    svc = h.svc
    lst = svc.wyoming_listeners.create(body(name="Assist AR", language="ar", engine="whisper", model="large-v3",
                                            worker_id=w["id"], port=10312, enabled=False))
    await svc.pool.probe(svc.workers.row(w["id"]), force=True)
    for _ in range(50):
        if svc.wyoming_listeners.ar_switch() is not None:
            break
        await asyncio.sleep(0.02)
    assert svc.wyoming_listeners.row(lst["id"])["model"] == TURBO_AR          # switched, not downloaded
    ov = (await h.client.get("/api/wyoming")).json()
    note = ov["ar_switch"]
    assert note["listener_ids"] == [lst["id"]] and note["worker_id"] == w["id"] and note["seen"] is False
    state = next(x for x in ov["listeners"] if x["id"] == lst["id"])["engine_state"]
    assert state == {"ready": False, "reason": "not_downloaded", "fallback_ready": True}

    next(m for m in stt.models if m["id"] == AR)["present"] = True            # the download finishes later
    svc.pool.forget_probe(w["id"])
    state = next(x for x in (await h.client.get("/api/wyoming")).json()["listeners"]
                 if x["id"] == lst["id"])["engine_state"]
    assert state == {"ready": True, "reason": None, "fallback_ready": True}
    assert svc.wyoming_listeners.row(lst["id"])["model"] == TURBO_AR           # and never repeats


async def test_a_worker_from_before_s2_does_not_list_the_row_and_does_not_switch(make_harness):
    stt = PkSTT()                                                             # no turbo-ar row at all
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    lst = h.svc.wyoming_listeners.create(body(name="Assist AR", language="ar", engine="whisper", model="large-v3",
                                              worker_id=w["id"], port=10312, enabled=False))
    await h.svc.pool.probe(h.svc.workers.row(w["id"]), force=True)
    await asyncio.sleep(0.05)
    assert h.svc.wyoming_listeners.row(lst["id"])["model"] == "large-v3" and h.svc.wyoming_listeners.ar_switch() is None


async def test_dismissing_the_note_is_remembered_for_every_device(make_harness):
    h, stt, w = await rig(make_harness)
    r = await h.client.post("/api/wyoming/ar-switch/seen")
    assert r.status_code == 404 and r.json()["code"] == "not_found"            # nothing switched yet
    h.svc.wyoming_listeners.create(body(name="Assist AR", language="ar", engine="whisper", model="large-v3",
                                        worker_id=w["id"], port=10312, enabled=False))
    await h.svc.pool.probe(h.svc.workers.row(w["id"]), force=True)
    for _ in range(50):
        if h.svc.wyoming_listeners.ar_switch() is not None:
            break
        await asyncio.sleep(0.02)
    assert (await h.client.get("/api/wyoming")).json()["ar_switch"]["seen"] is False
    r = await h.client.post("/api/wyoming/ar-switch/seen")
    assert r.status_code == 200 and r.json()["seen"] is True
    assert (await h.client.post("/api/wyoming/ar-switch/seen")).status_code == 200      # idempotent
    assert (await h.client.get("/api/wyoming")).json()["ar_switch"]["seen"] is True    # any other device


async def test_a_mac_worker_never_triggers_the_switch(make_harness, fake_worker):
    h = await make_harness()                                                  # the native fake lists no turbo-ar
    lst = h.svc.wyoming_listeners.create(body(name="Assist AR", language="ar", engine="whisper", model="large-v3",
                                              port=10312, enabled=False))
    await h.svc.pool.probe(h.svc.workers.default(), force=True)
    await asyncio.sleep(0.05)
    assert h.svc.wyoming_listeners.row(lst["id"])["model"] == "large-v3" and h.svc.wyoming_listeners.ar_switch() is None


# ---------------------------------------------------------------- the engine: no prompt, CUDA only
async def test_no_vocabulary_prompt_goes_to_the_dialect_turbo(make_harness):
    h, stt, w = await rig(make_harness)
    h.svc.vocabulary.store.create("GoDaddy")
    whisper = WhisperEngine(h.svc.pool, h.svc.runtime_settings, h.svc.vocabulary, h.svc.tmp)
    r = await whisper.transcribe(EngineRequest(pcm=PCM, language="ar", model=TURBO_AR, worker_id=w["id"],
                                               vocabulary=True))
    assert r.text and r.model == TURBO_AR
    model, fields = stt.seq[-1]
    assert model == AR and fields.get("language") == "ar" and not fields.get("prompt")
    await whisper.transcribe(EngineRequest(pcm=PCM, language="ar", model="large-v3", worker_id=w["id"],
                                           vocabulary=True))
    assert "GoDaddy" in stt.seq[-1][1].get("prompt", "")                      # Large-v3 keeps the Dictionary


async def test_a_worker_without_the_row_refuses_instead_of_running_another_model(make_harness):
    stt = PkSTT()                                                             # no turbo-ar row
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    whisper = WhisperEngine(h.svc.pool, h.svc.runtime_settings, h.svc.vocabulary, h.svc.tmp)
    with pytest.raises(EngineError) as e:
        await whisper.transcribe(EngineRequest(pcm=PCM, language="ar", model=TURBO_AR, worker_id=w["id"]))
    assert e.value.code == "engine_unavailable"
    assert stt.seq == []


# ---------------------------------------------------------------- the language hint
async def test_the_hint_is_logged_and_recorded_but_the_listeners_language_wins(wh, listen, caplog):
    caplog.set_level(logging.INFO, logger="whisper_app.wyoming")
    srv = await listen(whisper(wh), cfg={"language": "ar", "model": "large-v3", "id": "l-ar", "name": "Assist AR"})
    await one_request(srv.port, tone(1.0), language="en-US")
    assert wh.worker.calls[-1]["language"] == "ar"                            # Home Assistant said English: ignored
    entry = srv.recent.list()[0]
    assert (entry["language_hint"], entry["language_mismatch"]) == ("en", True)
    line = next(r.getMessage() for r in caplog.records if "wyoming done" in r.getMessage())
    assert "language_hint=en" in line and "hint_mismatch" in line and "language=ar" in line

    await one_request(srv.port, tone(1.0), language="ar_SA")
    entry = srv.recent.list()[0]
    assert (entry["language_hint"], entry["language_mismatch"]) == ("ar", False)
    await one_request(srv.port, tone(1.0), language="fr")                     # a language the app does not serve
    entry = srv.recent.list()[0]
    assert (entry["language_hint"], entry["language_mismatch"]) == ("fr", True)
    await one_request(srv.port, tone(1.0), language=None)                  # no hint at all
    entry = srv.recent.list()[0]
    assert (entry["language_hint"], entry["language_mismatch"]) == (None, False)
    assert all(c["language"] == "ar" for c in wh.worker.calls)


async def test_info_describes_the_dialect_turbo(wh, listen):
    assert "Arabic" in MODEL_DESCRIPTION[TURBO_AR]
    srv = await listen(whisper(wh), cfg={"language": "ar", "model": TURBO_AR, "id": "l-ar2", "name": "Assist AR"})
    info = await describe(srv.port)
    model = info.asr[0].models[0]
    assert model.languages == ["ar"] and model.name == DISPLAY[TURBO_AR]
    assert model.description == MODEL_DESCRIPTION[TURBO_AR]


# ---------------------------------------------------------------- 68b4 A: Large-v3 answers until it is downloaded
async def test_not_downloaded_is_answered_by_large_v3_and_tagged(make_harness):
    h, stt, w = await rig(make_harness, ar_present=False)
    h.svc.vocabulary.store.create("GoDaddy")
    whisper = WhisperEngine(h.svc.pool, h.svc.runtime_settings, h.svc.vocabulary, h.svc.tmp)
    r = await whisper.transcribe(EngineRequest(pcm=PCM, language="ar", model=TURBO_AR, worker_id=w["id"],
                                               vocabulary=True))
    assert (r.text, r.model, r.model_requested, r.fallback_reason) == ("whisper words", "large-v3", TURBO_AR,
                                                                      "not_downloaded")
    model, fields = stt.seq[-1]
    assert model == "large-v3" and fields.get("language") == "ar"
    assert "GoDaddy" in fields.get("prompt", "")                   # Large-v3 is answering: the Dictionary applies
    next(m for m in stt.models if m["id"] == AR)["present"] = True
    h.svc.pool.forget_probe(w["id"])
    r = await whisper.transcribe(EngineRequest(pcm=PCM, language="ar", model=TURBO_AR, worker_id=w["id"],
                                               vocabulary=True))
    assert (r.model, r.model_requested, r.fallback_reason) == (TURBO_AR, None, None)
    assert stt.seq[-1][0] == AR and not stt.seq[-1][1].get("prompt")


async def test_recent_and_log_tag_the_fallback(make_harness, caplog):
    from whisper_app.wyoming_server import ListenerConfig, ListenerServer
    caplog.set_level(logging.INFO, logger="whisper_app.wyoming")
    h, stt, w = await rig(make_harness, ar_present=False)
    whisper = WhisperEngine(h.svc.pool, h.svc.runtime_settings, h.svc.vocabulary, h.svc.tmp)
    srv = ListenerServer(ListenerConfig(id="l-ar", name="Assist AR", port=0, language="ar", model=TURBO_AR,
                                        worker_id=w["id"]), whisper, host="127.0.0.1")
    await srv.start()
    try:
        await one_request(srv.port, tone(1.0), language="ar")
    finally:
        await srv.stop()
    entry = srv.recent.list()[0]
    assert (entry["model"], entry["model_requested"], entry["fallback_reason"]) == ("large-v3", TURBO_AR,
                                                                                     "not_downloaded")
    assert any("fallback=not_downloaded" in r.getMessage() for r in caplog.records)


async def test_a_mac_listener_never_falls_back_silently_and_the_preset_says_large_v3(make_harness):
    h = await make_harness()                                      # the native Mac fake
    whisper = WhisperEngine(h.svc.pool, h.svc.runtime_settings, h.svc.vocabulary, h.svc.tmp)
    with pytest.raises(EngineError) as e:
        await whisper.transcribe(EngineRequest(pcm=PCM, language="ar", model=TURBO_AR))
    assert e.value.code == "engine_unavailable"
    ov = (await h.client.get("/api/wyoming")).json()
    assert next(p for p in ov["presets"] if p["key"] == "assist_ar")["model"] == "large-v3"


async def test_the_preset_defaults_to_the_dialect_turbo_on_a_gpu_default_worker(make_harness):
    h, stt, w = await rig(make_harness)
    assert (await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})).status_code == 200
    ov = (await h.client.get("/api/wyoming")).json()
    assert next(p for p in ov["presets"] if p["key"] == "assist_ar")["model"] == TURBO_AR


async def test_engine_state_reasons(make_harness):
    h, stt, w = await rig(make_harness, ar_present=False)
    whisper = WhisperEngine(h.svc.pool, h.svc.runtime_settings, h.svc.vocabulary, h.svc.tmp)
    assert await whisper.turbo_ar_state(w["id"]) == (False, "not_downloaded", True)
    stt2 = PkSTT()
    h2 = await make_harness(worker_transport=httpx.MockTransport(stt2))
    w2 = await add_remote(h2)
    whisper2 = WhisperEngine(h2.svc.pool, h2.svc.runtime_settings, h2.svc.vocabulary, h2.svc.tmp)
    assert (await whisper2.turbo_ar_state(w2["id"]))[:2] == (False, "addon_missing")
    h3 = await make_harness()
    whisper3 = WhisperEngine(h3.svc.pool, h3.svc.runtime_settings, h3.svc.vocabulary, h3.svc.tmp)
    assert (await whisper3.turbo_ar_state(None))[:2] == (False, "addon_missing")       # a Mac from before the conversion


# ---------------------------------------------------------------- the Models card: download, cancel, convert, phase
async def test_the_app_proxies_phase_convert_and_the_row_flags(make_harness):
    h, stt, w = await rig(make_harness, ar_present=False)
    stt.models[-1].update({"convertible": True, "converted": True, "promptable": False, "languages": ["ar"]})
    stt.download_state.update({"status": "failed", "model_id": AR, "phase": "converting", "code": "conversion_failed",
                               "elapsed_s": 41, "error": "conversion failed: out of memory"})
    h.svc.pool.forget_probe(w["id"])
    r = await h.client.get("/api/workers")
    row = next(x for x in r.json()["workers"] if x["id"] == w["id"])
    ar = next(m for m in row["models"] if m["id"] == AR)
    assert (ar["convertible"], ar["converted"], ar["promptable"], ar["languages"]) == (True, True, False, ["ar"])
    assert row["download"]["phase"] == "converting" and row["download"]["code"] == "conversion_failed"
    assert row["download"]["elapsed_s"] == 41
    r = await h.client.post(f"/api/workers/{w['id']}/download/convert", json={"model_id": AR})
    assert r.status_code == 202, r.text
    assert stt.converts == [AR]
    r = await h.client.post(f"/api/workers/{w['id']}/download/convert", json={})
    assert r.status_code == 422
    r = await h.client.post(f"/api/workers/{w['id']}/download/cancel")
    assert r.status_code == 200 and stt.cancels == 1
