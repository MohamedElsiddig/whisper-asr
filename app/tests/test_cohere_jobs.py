"""Cohere Transcribe 2 (`cohere`): a per-job pick for file / meeting jobs only. It takes no prompt, does not translate,
outputs no language (Turbo detects it), and is weak on clips under ~4 s. Fakes only: no worker, no network, no keys."""
import subprocess

import httpx
import pytest

from test_parakeet_routing import LARGE_ID, TURBO_ID, PkSTT
from test_workers import add_remote
from whisper_app.models import COHERE, COHERE_VOCAB_SKIPPED, ModelInvalid, check_model, supports, worker_id_for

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
    r = await post(h, long_wav, worker_id=w["id"], language="en", model="cohere", task="translate")
    assert r.status_code == 201, r.text
    done = await h.wait_status(r.json()["id"])
    assert done["status"] == "done" and "can't translate" in done["model_note"]
    assert co_calls(stt) == [] and all(m == LARGE_ID for m, _ in stt.seq)


async def test_a_clip_under_four_seconds_runs_on_the_default_model_with_a_note(make_harness, wav):
    h, stt, w = await rig(make_harness)                          # the 3 s fixture
    r = await post(h, wav, worker_id=w["id"], language="en", model="cohere")
    done = await h.wait_status(r.json()["id"])
    assert done["status"] == "done" and done["model_note"].startswith("Too short for Cohere Transcribe 2")
    assert co_calls(stt) == [] and stt.seq and all(m == TURBO_ID for m, _ in stt.seq)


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
    assert (await h.client.put("/api/settings", json={"final_model": "cohere"})).status_code == 422
    assert (await h.client.put("/api/settings", json={"live_model": "cohere"})).status_code == 422
    r = await h.client.post("/api/live/sessions", json={"language": "en", "model": "cohere", "worker_id": w["id"]})
    assert r.status_code == 422
    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    with open(long_wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                data={"model": "cohere", "language": "en"})
    assert r.status_code == 200 and co_calls(stt) == []          # lenient: the default model answered
    assert h.svc.check_model("cohere", "upload") == COHERE and h.svc.check_model("cohere", "meeting") == COHERE
    for source in ("mcp", "dictation", "homeassistant"):
        with pytest.raises(Exception):
            h.svc.check_model("cohere", source)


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
