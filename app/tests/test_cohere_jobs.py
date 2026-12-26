"""Cohere Transcribe 2 (`cohere`): a per-job pick for file / meeting jobs only. It takes no prompt, does not translate,
outputs no language (Turbo detects it), and is weak on clips under ~4 s. Fakes only: no worker, no network, no keys."""
import asyncio
import subprocess

import httpx
import pytest

from test_parakeet_routing import LARGE_ID, TURBO_ID, PkSTT
from test_workers import add_remote
from test_wyoming_listeners import body, db, net, store, store_for  # noqa: F401 - fixtures
from test_wyoming_server import SR  # noqa: F401
from test_parakeet_routing import _use_remote, _v1
from whisper_app.wyoming_listeners import ListenerInvalid
from whisper_app.models import (COHERE, COHERE_VOCAB_SKIPPED, ModelInvalid, check_model, job_default, supports,
                                worker_id_for)
from whisper_app.utterance import EngineError, EngineRequest, WhisperEngine

CO = "cohere-transcribe-2"
CO_ROW = {"id": CO, "name": "Cohere Transcribe 2", "present": True, "loaded": False, "size_bytes": 4_000_000_000,
          "default": False, "downloadable": True, "engine": "cohere", "languages": ["ar", "en"], "promptable": False}


class CoSTT(PkSTT):
    def __init__(self, co_present=True, **kw):
        super().__init__(**kw)
        self.models.append({**CO_ROW, "present": co_present})


@pytest.fixture(scope="session")
def long_wav(tmp_path_factory):
    p = tmp_path_factory.mktemp("co") / "six.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-ac", "1",
                    "-ar", "16000", str(p)], check=True)
    return p


@pytest.fixture(scope="session")
def gapped_call(tmp_path_factory):
    """10 s stereo: the left (You) lane speaks 0-3 s and 7-10 s, the right (Others) lane the whole time."""
    p = tmp_path_factory.mktemp("co") / "call.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=10", "-f", "lavfi",
                    "-i", "sine=frequency=660:duration=10", "-filter_complex",
                    "[0]volume=0:enable='between(t,3,7)'[l];[l][1]amerge=inputs=2", "-ar", "16000", str(p)], check=True)
    return p


async def rig(make_harness, **kw):
    stt = CoSTT(**kw)
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    return h, stt, await add_remote(h)


async def post(h, wav, **form):
    with open(wav, "rb") as f:
        return await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data=form)


def co_calls(stt):
    return [f for m, f in stt.seq if m == CO]


def detects(stt):
    return [(m, f) for m, f in stt.seq if not f.get("language")]


# ---------------------------------------------------------------- the registry
def test_only_an_allow_cohere_caller_may_name_it():
    for v in (COHERE, CO, "cstr/cohere-transcribe-2.0-GGUF", "Cohere Transcribe 2"):
        assert check_model(v, allow_cohere=True) == COHERE, v
        with pytest.raises(ModelInvalid):
            check_model(v)
        with pytest.raises(ModelInvalid):
            check_model(v, allow_ar=True)                       # listeners / Compare: never
    assert check_model("turbo", allow_cohere=True) == "turbo"


def test_supports_and_worker_id_only_when_listed():
    row = {"id": "w", "kind": "openai_compatible", "models_capable": True, "models": [{"id": CO}]}
    assert supports(row, COHERE) and worker_id_for(row, COHERE) == CO
    assert not supports({**row, "models": [{"id": "large-v3"}]}, COHERE)
    assert worker_id_for({**row, "kind": "native", "models": []}, COHERE) is None


# ---------------------------------------------------------------- jobs
async def test_auto_detects_on_turbo_and_cohere_gets_an_explicit_language_and_no_prompt(make_harness, long_wav):
    h, stt, w = await rig(make_harness, probs={"ar": 0.98, "en": 0.02})
    assert (await h.client.post("/api/vocabulary", json={"term": "GoDaddy"})).status_code == 201
    r = await post(h, long_wav, worker_id=w["id"], language="auto", model="cohere", prompt="my words")
    assert r.status_code == 201, r.text
    done = await h.wait_status(r.json()["id"])
    assert done["status"] == "done", done
    assert done["model"] == COHERE and done["model_requested"] == COHERE and done["language"] == "ar"
    assert done["vocab_used"] == [] and done["vocab_skipped"] == COHERE_VOCAB_SKIPPED
    det = detects(stt)
    assert det and all(m == TURBO_ID for m, _ in det)           # detection on the default Whisper, never on Cohere
    calls = co_calls(stt)
    assert calls and all(f.get("language") == "ar" and not f.get("prompt") for f in calls)


async def test_translate_runs_on_large_v3_with_the_note(make_harness, long_wav):
    h, stt, w = await rig(make_harness)
    h.whisper_engine()
    r = await post(h, long_wav, worker_id=w["id"], language="en", model="cohere", task="translate")
    assert r.status_code == 201, r.text
    done = await h.wait_status(r.json()["id"])
    assert done["status"] == "done" and "can't translate" in done["model_note"]
    assert co_calls(stt) == [] and all(m == LARGE_ID for m, _ in stt.seq)


async def test_an_explicit_pick_under_four_seconds_still_runs_on_cohere(make_harness, wav):
    h, stt, w = await rig(make_harness)                          # the 3 s fixture
    r = await post(h, wav, worker_id=w["id"], language="en", model="cohere")
    done = await h.wait_status(r.json()["id"])
    assert done["status"] == "done" and done["model"] == COHERE and not done["model_note"]
    assert co_calls(stt)


async def final_cohere(h):
    assert (await h.client.put("/api/settings", json={"final_model": "cohere"})).status_code == 200


async def test_final_cohere_runs_a_default_job_on_cohere(make_harness, long_wav):
    h, stt, w = await rig(make_harness)
    await final_cohere(h)
    r = await post(h, long_wav, worker_id=w["id"], language="en")
    done = await h.wait_status(r.json()["id"])
    assert done["status"] == "done" and done["model"] == COHERE and co_calls(stt)
    r = await post(h, long_wav, worker_id=w["id"], language="en", source="meeting")
    assert (await h.wait_status(r.json()["id"]))["model"] == COHERE


async def test_final_cohere_default_under_four_seconds_runs_on_turbo_with_a_note(make_harness, wav):
    h, stt, w = await rig(make_harness)
    await final_cohere(h)
    r = await post(h, wav, worker_id=w["id"], language="en")
    done = await h.wait_status(r.json()["id"])
    assert done["model_note"].startswith("Too short for Cohere Transcribe 2")
    assert co_calls(stt) == [] and all(m == TURBO_ID for m, _ in stt.seq)


async def test_final_cohere_with_an_unknown_length_runs_on_cohere(make_harness, long_wav, monkeypatch):
    # a webm/opus upload has no duration until decoded: unknown is not "under 4 s" (owner's 48-min webm, 11 Dec)
    from whisper_app import services

    async def no_duration(_path):
        return 0.0
    monkeypatch.setattr(services, "probe_duration", no_duration)
    h, stt, w = await rig(make_harness)
    await final_cohere(h)
    r = await post(h, long_wav, worker_id=w["id"], language="en")
    done = await h.wait_status(r.json()["id"])
    assert done["status"] == "done" and done["model"] == COHERE and not done["model_note"] and co_calls(stt)


async def test_final_cohere_translate_runs_on_large_v3(make_harness, long_wav):
    h, stt, w = await rig(make_harness)
    h.whisper_engine()
    await final_cohere(h)
    r = await post(h, long_wav, worker_id=w["id"], language="en", task="translate")
    done = await h.wait_status(r.json()["id"])
    assert done["status"] == "done" and done["model_note"] and co_calls(stt) == []
    assert all(m == LARGE_ID for m, _ in stt.seq)


async def test_final_cohere_on_a_worker_without_it_runs_large_v3_with_a_note(make_harness, long_wav):
    stt = PkSTT()
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    await final_cohere(h)
    r = await post(h, long_wav, worker_id=w["id"], language="en")
    assert r.status_code == 201, r.text
    done = await h.wait_status(r.json()["id"])
    assert done["status"] == "done" and "isn't available" in done["model_note"]
    assert stt.seq and all(m == LARGE_ID for m, _ in stt.seq)
    r = await post(h, long_wav, worker_id=w["id"], language="en", model="cohere")     # an explicit pick still refuses
    assert r.status_code == 422 and r.json()["code"] == "model_unsupported"


async def test_a_stereo_call_is_not_split_into_islands(make_harness, gapped_call):
    h, stt, w = await rig(make_harness)
    r = await post(h, gapped_call, worker_id=w["id"], language="en", model="large-v3", channels="2")
    assert (await h.wait_status(r.json()["id"]))["status"] == "done"
    islanded = len(stt.seq)
    if islanded <= 2:
        pytest.fail(str([(m, f.get("start_byte"), f.get("length"), f.get("language")) for m, f in stt.seq]))  # control: Whisper sends the You lane islands
    stt.seq.clear()
    r = await post(h, gapped_call, worker_id=w["id"], language="en", model="cohere", channels="2")
    assert (await h.wait_status(r.json()["id"]))["status"] == "done"
    assert len(co_calls(stt)) == 2                               # one whole chunk per lane


# ---------------------------------------------------------------- refusals
async def test_final_model_live_v1_and_other_sources_refuse_it(make_harness, long_wav):
    h, stt, w = await rig(make_harness)
    assert (await h.client.put("/api/settings", json={"final_model": "cohere"})).status_code == 200
    assert (await h.client.put("/api/settings", json={"live_model": "cohere"})).status_code == 200   # Live takes it now
    r = await h.client.post("/api/live/sessions", json={"language": "en", "model": "cohere", "worker_id": w["id"]})
    assert r.status_code == 201
    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    with open(long_wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                data={"model": "cohere", "language": "en"})
    assert r.status_code == 200 and co_calls(stt)                # /v1 takes Cohere by explicit name
    assert h.svc.check_model("cohere", "upload") == COHERE and h.svc.check_model("cohere", "meeting") == COHERE
    assert h.svc.check_model("cohere", "api") == COHERE and h.svc.check_model(None, "api") == "turbo"
    for source in ("mcp", "dictation", "homeassistant"):
        with pytest.raises(Exception):
            h.svc.check_model("cohere", source)
        assert h.svc.check_model(None, source) == "turbo"                # Final=cohere never reaches them
    assert job_default("cohere") == "turbo" and job_default("large-v3") == "large-v3"
    stt.seq.clear()
    with open(long_wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                data={"language": "en"})
    assert r.status_code == 200 and co_calls(stt) == [] and stt.seq


async def test_a_cloud_worker_is_refused(make_harness, long_wav):
    from cloud_fakes import FakeGroq, FakeOpenAI
    from test_cloud_jobs import GROQ_URL, GROQ_KEY, router
    h = await make_harness(worker_transport=router(FakeGroq(duration=5.0), FakeOpenAI(duration=5.0)))
    wid = h.svc.workers.create(name="Groq", kind="openai_compatible", url=GROQ_URL, token=GROQ_KEY,
                               model="whisper-large-v3-turbo")["id"]
    r = await post(h, long_wav, worker_id=wid, language="en", model="cohere")
    assert r.status_code == 422 and r.json()["code"] == "cloud_not_allowed"
    await h.client.put("/api/settings", json={"job_default_worker": wid})
    assert h.svc.check_worker(None, source="upload", model="cohere") is None


async def test_a_worker_without_the_model_is_422_model_unsupported(make_harness, long_wav):
    h = await make_harness(worker_transport=httpx.MockTransport(PkSTT()))
    w = await add_remote(h)
    r = await post(h, long_wav, worker_id=w["id"], language="en", model="cohere")
    assert r.status_code == 422 and r.json()["code"] == "model_unsupported"


async def test_not_downloaded_is_409(make_harness, long_wav):
    h, stt, w = await rig(make_harness, co_present=False)
    r = await post(h, long_wav, worker_id=w["id"], language="en", model="cohere")
    assert r.status_code == 409 and r.json()["code"] == "model_not_installed" and "Cohere" in r.json()["error"]


async def test_auto_without_turbo_is_409_but_a_chosen_language_is_fine(make_harness, long_wav):
    stt = CoSTT()
    for m in stt.models:
        if m["id"] == TURBO_ID:
            m["present"] = False
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    r = await post(h, long_wav, worker_id=w["id"], language="auto", model="cohere")
    assert r.status_code == 409 and r.json()["code"] == "model_not_installed" and "set the language" in r.json()["error"]
    r = await post(h, long_wav, worker_id=w["id"], language="en", model="cohere")
    assert r.status_code == 201, r.text


# ---------------------------------------------------------------- Home Assistant listeners
def test_a_listener_may_use_cohere_by_key_or_id(store):
    row = store.create(body(engine="whisper", model="cohere-transcribe-2", language="en"))
    assert (row["engine"], row["model"]) == ("whisper", COHERE)


def test_a_cohere_listener_with_auto_language_is_refused(store):
    with pytest.raises(ListenerInvalid) as e:
        store.create(body(engine="whisper", model="cohere", language="auto"))
    assert (e.value.code, e.value.field) == ("bad_language", "language")


def test_old_cohere_jobs_become_explicit_when_the_column_is_added(tmp_path):
    from whisper_app.db import Database
    from whisper_app.jobs import JobStore
    path = str(tmp_path / "old.db")
    d = Database(path)
    st = JobStore(d, 1.0)
    ids = [st.create(filename="a.wav", source="file", size_bytes=1, audio_sec=5, language_req="en", prompt="",
                     audio_path="/x", audio_mime="audio/wav", model_req=m) for m in (COHERE, "turbo")]
    d.close()
    import sqlite3
    c = sqlite3.connect(path)
    c.execute("ALTER TABLE jobs DROP COLUMN model_explicit")      # the pre-default schema
    c.commit()
    c.close()
    d = Database(path)
    got = [d.one("SELECT model_explicit FROM jobs WHERE id=?", (i,))["model_explicit"] for i in ids]
    d.close()
    assert got == [1, 0]


async def test_a_short_utterance_is_sent_to_cohere_and_a_worker_without_it_refuses(make_harness):
    import numpy as np
    pcm = (0.1 * np.sin(2 * np.pi * 1000 * np.arange(2 * SR) / SR)).astype(np.float32)      # 2 s: no 4 s rule here
    h, stt, w = await rig(make_harness)
    whisper = WhisperEngine(h.svc.pool, h.svc.runtime_settings, h.svc.vocabulary, h.svc.tmp)
    r = await whisper.transcribe(EngineRequest(pcm=pcm, language="en", model=COHERE, worker_id=w["id"]))
    assert r.model == COHERE and [m for m, _ in stt.seq] == [CO]
    bare = PkSTT()
    h2 = await make_harness(worker_transport=httpx.MockTransport(bare))
    w2 = await add_remote(h2)
    whisper = WhisperEngine(h2.svc.pool, h2.svc.runtime_settings, h2.svc.vocabulary, h2.svc.tmp)
    with pytest.raises(EngineError) as e:
        await whisper.transcribe(EngineRequest(pcm=pcm, language="en", model=COHERE, worker_id=w2["id"]))
    assert e.value.code == "engine_unavailable" and bare.seq == []


# ---------------------------------------------------------------- Parakeet job with the Cohere fallback
@pytest.fixture(scope="session")
def short_wav(tmp_path_factory):
    p = tmp_path_factory.mktemp("co") / "two.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-ac", "1",
                    "-ar", "16000", str(p)], check=True)
    return p


async def pk_cohere(make_harness, **kw):
    h, stt, w = await rig(make_harness, **kw)
    assert (await h.client.put("/api/settings", json={"parakeet_fallback_model": "cohere"})).status_code == 200
    return h, stt, w


async def pk_job(h, w, wav, **form):
    r = await post(h, wav, worker_id=w["id"], model="parakeet-v2", **form)
    assert r.status_code == 201, r.text
    return await h.wait_status(r.json()["id"])


async def test_parakeet_with_cohere_fallback_sends_arabic_to_cohere_without_a_prompt(make_harness, long_wav):
    h, stt, w = await pk_cohere(make_harness)
    assert (await h.client.post("/api/vocabulary", json={"term": "GoDaddy"})).status_code == 201
    done = await pk_job(h, w, long_wav, language="ar", prompt="my words")
    assert done["status"] == "done" and done["model"] == COHERE and done["fallback_reason"] == "not_english"
    assert len(stt.seq) == 1 and len(co_calls(stt)) == 1 and not co_calls(stt)[0].get("prompt")
    assert co_calls(stt)[0].get("language") == "ar"
    assert done["model_parts"] == [{"model": COHERE, "audio_sec": 6.0, "chunks": 1}]
    assert done["vocab_used"] == [] and done["vocab_skipped"] == COHERE_VOCAB_SKIPPED
    assert "Cohere Transcribe 2" in done["model_note"]


async def test_auto_arabic_detects_on_turbo_and_transcribes_on_cohere(make_harness, long_wav):
    h, stt, w = await pk_cohere(make_harness, probs={"ar": 0.98, "en": 0.02})
    done = await pk_job(h, w, long_wav, language="auto")
    assert done["status"] == "done" and done["model"] == COHERE and done["language"] == "ar"
    det = detects(stt)
    assert det and all(m == TURBO_ID for m, _ in det)           # never Cohere, never Large-v3
    assert co_calls(stt) and all(f.get("language") == "ar" for f in co_calls(stt))


async def test_auto_english_with_cohere_fallback_stays_on_parakeet(make_harness, long_wav):
    h, stt, w = await pk_cohere(make_harness, probs={"en": 0.97, "ar": 0.01})
    done = await pk_job(h, w, long_wav, language="auto")
    assert done["model"] == "parakeet-v2" and co_calls(stt) == [] and done["fallback_reason"] is None


async def test_a_two_second_arabic_chunk_runs_on_turbo_not_cohere(make_harness, short_wav):
    h, stt, w = await pk_cohere(make_harness)
    done = await pk_job(h, w, short_wav, language="ar")
    assert done["model"] == "turbo" and co_calls(stt) == [] and "large-v3-turbo" in done["model_note"]


async def test_cohere_fallback_on_a_worker_without_cohere_uses_large_v3(make_harness, long_wav):
    stt = PkSTT()
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    assert (await h.client.put("/api/settings", json={"parakeet_fallback_model": "cohere"})).status_code == 200
    done = await pk_job(h, w, long_wav, language="ar")          # 201 at ingest, no 409
    assert done["model"] == "large-v3" and stt.seq and all(m == LARGE_ID for m, _ in stt.seq)
    assert "isn't available on" in done["model_note"] and "large-v3" in done["model_note"]


async def test_a_translation_with_the_cohere_fallback_runs_on_large_v3(make_harness, long_wav):
    h, stt, w = await pk_cohere(make_harness)
    h.whisper_engine()
    done = await pk_job(h, w, long_wav, language="ar", task="translate")
    assert done["status"] == "done" and co_calls(stt) == [] and all(m == LARGE_ID for m, _ in stt.seq)


async def test_v1_parakeet_with_the_cohere_fallback_uses_turbo(make_harness, long_wav):
    h, stt, w = await pk_cohere(make_harness)
    await _use_remote(h, w)
    r = await _v1(h, long_wav, model="parakeet-v2", language="ar")
    assert r.status_code == 200, r.text
    assert co_calls(stt) == [] and stt.seq and all(m == TURBO_ID for m, _ in stt.seq)


async def test_v1_parakeet_cohere_fallback_not_downloaded_is_not_a_409(make_harness, long_wav):
    h, stt, w = await pk_cohere(make_harness, co_present=False)      # a /v1 job runs the Turbo fallback, not Cohere
    await _use_remote(h, w)
    r = await _v1(h, long_wav, model="parakeet-v2", language="ar")
    assert r.status_code == 200, r.text


async def test_a_mostly_arabic_chunk_that_opens_in_english_is_not_sent_to_cohere_as_english(make_harness):
    from whisper_app.runner import Route
    h, stt, w = await rig(make_harness)
    wrow = h.svc.workers.row(w["id"])
    route = Route("parakeet-tdt-0.6b-v2", COHERE, CO, False, "turbo", TURBO_ID)

    async def check(*a):
        return 0.71, {"en": 0.71, "ar": 0.25}
    h.svc.runner._check_chunk = check
    c = await h.svc.runner._route_chunk(route, None, "p", 0, 900 * 16000, wrow, 900.0, "auto", "en", "ar", False)
    assert (c.key, c.language, c.reason) == (COHERE, "ar", "not_english")
    c = await h.svc.runner._route_chunk(route, None, "p", 0, 900 * 16000, wrow, 900.0, "auto", None, "ar", False)
    assert (c.key, c.language) == (COHERE, "ar")


async def test_no_parakeet_and_an_unsure_v1_job_still_gives_cohere_a_language(make_harness):
    from whisper_app.runner import Route
    h, stt, w = await rig(make_harness)
    wrow = h.svc.workers.row(w["id"])
    route = Route(None, COHERE, CO, False, "turbo", TURBO_ID)        # worker without Parakeet

    async def lang(*a):
        return "ar"
    h.svc.runner._chunk_language = lang
    c = await h.svc.runner._route_chunk(route, None, "p", 0, 900 * 16000, wrow, 900.0, "auto", None, "en", False)
    assert (c.key, c.language) == (COHERE, "ar")


async def test_auto_without_turbo_runs_parakeet_unchecked_and_names_turbo(make_harness, long_wav):
    stt = CoSTT()
    for m in stt.models:
        if m["id"] == TURBO_ID:
            m["present"] = False
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    assert (await h.client.put("/api/settings", json={"parakeet_fallback_model": "cohere"})).status_code == 200
    done = await pk_job(h, w, long_wav, language="auto")
    assert done["model"] == "parakeet-v2" and "large-v3-turbo" in done["model_note"] and co_calls(stt) == []


async def test_a_stereo_arabic_call_sends_each_lane_whole_to_cohere(make_harness, gapped_call):
    h, stt, w = await pk_cohere(make_harness)
    done = await pk_job(h, w, gapped_call, language="ar", channels="2")
    assert done["status"] == "done" and len(co_calls(stt)) == 2 and len(stt.seq) == 2


async def test_the_cohere_fallback_setting_round_trips_and_a_listener_refuses_it(make_harness, store):
    h = await make_harness()
    assert (await h.client.put("/api/settings", json={"parakeet_fallback_model": "cohere"})).status_code == 200
    assert (await h.client.get("/api/settings")).json()["parakeet_fallback_model"] == "cohere"
    with pytest.raises(ListenerInvalid) as e:
        store.create(body(engine="parakeet", fallback_model="cohere"))
    assert e.value.code == "bad_fallback_model"


# ---------------------------------------------------------------- /v1 and /openai/v1 (explicit name only)
@pytest.mark.parametrize("prefix", ["/v1", "/openai/v1"])
@pytest.mark.parametrize("name", ["cohere-transcribe-2", "cohere"])
async def test_v1_explicit_cohere_runs_on_cohere(make_harness, wav, prefix, name):
    h, stt, w = await rig(make_harness)
    await _use_remote(h, w)
    with open(wav, "rb") as f:                                   # 3 s: an explicit pick is never swapped
        r = await h.client.post(f"{prefix}/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                data={"model": name, "language": "en"})
    assert r.status_code == 200, r.text
    assert co_calls(stt) and "served_by_note" not in r.json()


async def test_v1_cohere_auto_detects_on_turbo_and_sends_no_prompt(make_harness, long_wav):
    h, stt, w = await rig(make_harness, probs={"ar": 0.98, "en": 0.02})
    await _use_remote(h, w)
    r = await _v1(h, long_wav, model="cohere-transcribe-2", prompt="my words", response_format="verbose_json")
    assert r.status_code == 200, r.text
    assert r.json()["language"] == "ar"
    assert detects(stt) and all(m == TURBO_ID for m, _ in detects(stt))
    assert co_calls(stt) and all(f.get("language") == "ar" and not f.get("prompt") for f in co_calls(stt))


async def test_v1_cohere_unsure_detection_still_sends_a_language(make_harness, long_wav):
    # Hermes, 11 Dec: a short clip the job-level check is unsure of went to Cohere with no language -> worker 400
    h, stt, w = await rig(make_harness, probs={"ar": 0.3, "en": 0.2})
    await _use_remote(h, w)
    r = await _v1(h, long_wav, model="cohere")
    assert r.status_code == 200, r.text
    assert co_calls(stt) and all(f.get("language") == "ar" for f in co_calls(stt))


async def test_v1_cohere_detected_outside_its_languages_fails_clearly(make_harness, long_wav):
    h, stt, w = await rig(make_harness, probs={"tr": 0.97, "en": 0.03})
    await _use_remote(h, w)
    r = await _v1(h, long_wav, model="cohere")
    assert r.status_code >= 400 and "doesn't read tr" in r.text and co_calls(stt) == []


async def test_v1_cohere_worker_without_it_is_422_and_makes_no_job(make_harness, wav):
    h = await make_harness(worker_transport=httpx.MockTransport(PkSTT()))
    await _use_remote(h, await add_remote(h))
    r = await _v1(h, wav, model="cohere", language="en")
    assert r.status_code == 422 and r.json()["error"]["code"] == "model_unsupported"
    assert r.json()["error"]["param"] == "model"
    assert h.svc.db.all("SELECT id FROM jobs") == []


async def test_v1_cohere_not_downloaded_is_409(make_harness, wav):
    h, stt, w = await rig(make_harness, co_present=False)
    await _use_remote(h, w)
    r = await _v1(h, wav, model="cohere", language="en")
    assert r.status_code == 409 and r.json()["error"]["code"] == "model_not_installed"
    assert r.json()["error"]["param"] == "model" and stt.seq == []


async def test_v1_cohere_translations_is_400_and_makes_no_job(make_harness, wav):
    h, stt, w = await rig(make_harness)
    h.whisper_engine()
    await _use_remote(h, w)
    r = await _v1(h, wav, "translations", model="cohere")
    assert r.status_code == 400 and r.json()["error"]["code"] == "task_unsupported"
    assert h.svc.db.all("SELECT id FROM jobs") == [] and stt.seq == []


async def test_a_dictation_take_naming_cohere_stays_on_turbo(make_harness, wav):
    from test_dictations import tag
    h, stt, w = await rig(make_harness)
    await _use_remote(h, w)
    with open(wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", headers=tag(), files={"file": ("a.wav", f, "audio/wav")},
                                data={"model": "cohere", "language": "en"})
    assert r.status_code == 200 and co_calls(stt) == [] and stt.seq


def test_cohere_languages_are_the_workers_fourteen():
    from whisper_app.models import LANGUAGES
    assert len(LANGUAGES[COHERE]) == 14 and {"ar", "en"} <= set(LANGUAGES[COHERE])


async def test_a_cohere_fallback_chunk_in_a_language_it_cannot_read_goes_to_large_v3(make_harness):
    from whisper_app.runner import Route
    h, stt, w = await rig(make_harness)
    wrow = h.svc.workers.row(w["id"])
    route = Route(None, COHERE, CO, False, "turbo", TURBO_ID)
    sr, n = 16000, 10 * 16000
    tr = await h.svc.runner._route_chunk(route, None, "p", 0, n, wrow, 10.0, "tr", "tr", "en", False)
    assert (tr.key, tr.model, tr.language) == ("large-v3", LARGE_ID, "tr")
    de = await h.svc.runner._route_chunk(route, None, "p", 0, n, wrow, 10.0, "de", "de", "en", False)
    assert (de.key, de.model) == (COHERE, CO)


# ---------------------------------------------------------------- owner, 13 Dec: English listeners start on Cohere
async def test_assist_en_preset_is_cohere_on_a_worker_that_lists_it(make_harness):
    h, stt, w = await rig(make_harness)
    assert (await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})).status_code == 200
    ov = (await h.client.get("/api/wyoming")).json()
    assert next(p for p in ov["presets"] if p["key"] == "assist_en")["model"] == COHERE


async def test_assist_en_preset_is_large_v3_without_cohere(make_harness):
    h = await make_harness()                                      # the native Mac fake: no Cohere
    ov = (await h.client.get("/api/wyoming")).json()
    assert next(p for p in ov["presets"] if p["key"] == "assist_en")["model"] == "large-v3"


# ---------------------------------------------------------------- a worker 4xx reaches the client as a 4xx
class RejectingSTT(CoSTT):
    def __init__(self, status, **kw):
        super().__init__(**kw)
        self.status = status

    def __call__(self, request):
        resp = super().__call__(request)
        if request.url.path.endswith("/audio/transcriptions") and self.seq and self.seq[-1][0] == CO:
            msg = "Cohere Transcribe 2 needs the language (ar, en, …)"
            return httpx.Response(self.status, json={"error": {"message": msg}})
        return resp


@pytest.mark.parametrize("status,want", [(400, 400), (422, 422), (413, 413)])
async def test_v1_worker_4xx_is_the_same_4xx_with_the_workers_message(make_harness, wav, status, want):
    stt = RejectingSTT(status)
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    await _use_remote(h, await add_remote(h))
    r = await _v1(h, wav, model="cohere", language="en")
    assert r.status_code == want, r.text
    e = r.json()["error"]
    assert e["code"] == "worker_rejected" and e["message"] == "Cohere Transcribe 2 needs the language (ar, en, …)"
    job = h.svc.db.all("SELECT status, error_code FROM jobs")[0]
    assert (job["status"], job["error_code"]) == ("failed", f"worker_{want}")


async def test_v1_worker_415_stays_a_500(make_harness, wav):
    h = await make_harness(worker_transport=httpx.MockTransport(RejectingSTT(415)))
    await _use_remote(h, await add_remote(h))
    r = await _v1(h, wav, model="cohere", language="en")
    assert r.status_code == 500 and r.json()["error"]["code"] == "failed"


async def test_v1_worker_5xx_stays_a_500(make_harness, wav):
    h = await make_harness(worker_transport=httpx.MockTransport(RejectingSTT(500)))
    await _use_remote(h, await add_remote(h))
    r = await _v1(h, wav, model="cohere", language="en")
    assert r.status_code == 500 and r.json()["error"]["code"] == "failed"


@pytest.mark.parametrize("status,body,exc", [
    (409, {"error": {"message": "busy"}}, "WorkerBusy"), (429, {"error": {"message": "slow"}}, "WorkerBusy"),
    (503, {"error": {"message": "down"}}, "WorkerBusy"),
    (404, {"error": {"message": "model_not_installed: x"}}, "WorkerModelNotInstalled"),
    (401, {"error": {"message": "bad token"}}, "WorkerAuthError"),
    (500, {"error": {"message": "boom"}}, "WorkerError"),
    (400, "<html>proxy</html>", "WorkerError"), (404, {"error": {"message": "no route"}}, "WorkerError"),
    (415, {"error": {"message": "nope"}}, "WorkerError"), (422, {"error": {"message": "bad"}}, "WorkerRejected")])
async def test_client_maps_statuses_to_exceptions(tmp_path, status, body, exc):
    from whisper_app import worker_client as wc
    pcm = tmp_path / "a.f32"
    pcm.write_bytes(b"\0" * 64000)
    resp = httpx.Response(status, text=body) if isinstance(body, str) else httpx.Response(status, json=body)
    w = wc.OpenAICompatWorker("http://w", "t", "m", tmp_dir=str(tmp_path),
                              transport=httpx.MockTransport(lambda r: resp))
    with pytest.raises(wc.WorkerError) as ei:
        await w.transcribe(str(pcm), "en", "", 1.0)
    assert type(ei.value).__name__ == exc


async def test_v1_openai_prefix_worker_4xx_is_the_same_4xx(make_harness, wav):
    h = await make_harness(worker_transport=httpx.MockTransport(RejectingSTT(400)))
    await _use_remote(h, await add_remote(h))
    with open(wav, "rb") as f:
        r = await h.client.post("/openai/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                data={"model": "cohere", "language": "en"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "worker_rejected"


async def test_compare_with_cohere_runs_and_not_downloaded_is_409(make_harness, long_wav):
    h, stt, w = await rig(make_harness, probs={"ar": 0.98, "en": 0.02})
    done = await h.wait_status((await post(h, long_wav, worker_id=w["id"], language="ar", model="turbo")).json()["id"])
    r = await h.client.post(f"/api/jobs/{done['id']}/variants", json={"model": "cohere"})
    assert r.status_code == 202, r.text
    for _ in range(100):
        v = [x for x in (await h.client.get(f"/api/jobs/{done['id']}/variants")).json()["variants"] if x["model"] == COHERE]
        if v and v[0]["status"] in ("done", "failed"):
            break
        await asyncio.sleep(0.05)
    assert v[0]["status"] == "done", v
    assert co_calls(stt) and all(f.get("language") == "ar" for f in co_calls(stt))
    r = await h.client.post(f"/api/jobs/{done['id']}/variants/cohere/use")
    assert r.status_code == 200, r.text
    assert r.json()["model"] == COHERE and r.json()["previous_model"] == "turbo"
    assert (await h.client.delete(f"/api/jobs/{done['id']}/variants/cohere")).status_code == 404   # main now, not a variant
    h2, _, w2 = await rig(make_harness, co_present=False)
    d2 = await h2.wait_status((await post(h2, long_wav, worker_id=w2["id"], language="ar", model="turbo")).json()["id"])
    r = await h2.client.post(f"/api/jobs/{d2['id']}/variants", json={"model": "cohere"})
    assert r.status_code == 409 and r.json()["code"] == "model_not_installed"
