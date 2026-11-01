"""Supertonic stage S3 (backend): the Supertonic 3 engine over the Paradee companion, its registry row and pins, the
generic download / load / delete path, `engines.tts.supertonic`, and /api/tts + /v1/audio/speech with it. Fakes only:
a fake companion (StCompanion), a fake Hugging Face, no network, no GPU."""
import json
import re

import httpx
import pytest

from test_tts_dr1_lfm3_english import worker_with, TtsWorkerFake
from test_tts_api import wait_row
from test_voice_models import A, Hub, fake_model
from tts_fakes import SENTINEL, Companion, StCompanion, tts_app
from whisper_app import voice_models as vm
from whisper_app.tts import SAMPLE, TtsVoice
from whisper_app.tts_paradee import ParadeeEngine
from whisper_app.tts_supertonic import (ATTRIBUTION, COMPANION_MODEL, MODEL_ID, UPDATE_COMPANION, VOICES,
                                        SupertonicEngine)
from whisper_app.utterance import EngineError

FROM = 47500
ST = "supertonic-3"
SPEC = {"dir": "/tts-models/supertonic-3", "files": [{"name": "config.json", "sha256": "ab" * 32}]}


@pytest.fixture
def tts_settings(settings):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = f"{FROM}-{FROM + 99}"
    return settings


def engine(comp: StCompanion, spec=SPEC) -> SupertonicEngine:
    return SupertonicEngine("http://companion", transport=httpx.MockTransport(comp), load_spec=lambda: spec)


async def speak(eng, part="مرحبا", voice="ar_female") -> bytes:
    return b"".join([c async for c in eng.synthesize(part, voice)])


# ---------------------------------------------------------------- registry
def test_registry_row_and_pins():
    m = vm.REGISTRY[ST]
    assert (m.engine, m.label, m.languages, m.runs_on, m.location, m.licence, m.vram_mb) == (
        "supertonic", "Supertonic 3", ("ar",), "cpu", "app", "OpenRAIL-M", 0)
    assert (m.repo, m.revision) == ("Supertone/supertonic-3", "724fb5abbf5502583fb520898d45929e62f02c0b")
    assert len(m.files) == 18 and m.total == 401_291_925
    by = {f.name: f for f in m.files}
    assert by["onnx/vector_estimator.onnx"].size == 256_534_781
    assert by["voice_styles/F1.json"].sha256 == "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2"
    assert all(re.fullmatch(r"[0-9a-f]{64}", f.sha256) for f in m.files)
    assert vm.ENGINE_MODEL["supertonic"] == ST and vm.SUPERTONIC_ID == ST


def test_lfm3_is_english_only_in_the_registry():
    assert vm.REGISTRY[vm.LFM3_ID].languages == ("en",)


# ---------------------------------------------------------------- the engine
def test_constants_voices_and_attribution():
    e = SupertonicEngine("http://companion")
    assert (e.engine, e.model_id, e.max_part_chars, e.rate, e.width, e.channels) == ("supertonic", ST, 150, 24000, 2, 1)
    assert e.voices() == [TtsVoice("ar_female", "Arabic — female", ("ar",), "3", default=True)] == list(VOICES)
    assert e.program("Speak AR")["attribution"] == ATTRIBUTION == {
        "name": "Supertone", "url": "https://huggingface.co/Supertone/supertonic-3"}
    assert not hasattr(e, "gpu_share")                               # CPU: no GPU handover, ever
    assert isinstance(e, ParadeeEngine)


async def test_synthesize_body_names_the_model_and_the_companion_voice():
    comp = StCompanion()
    eng = engine(comp)
    assert await speak(eng) == comp.pcm
    assert comp.st_bodies == [{"text": "مرحبا", "voice": "F1", "model": COMPANION_MODEL}]


@pytest.mark.parametrize("voice", ["ar_male", "F1", "af_heart", "", "AR_FEMALE"])
async def test_unknown_voice_is_never_sent(voice):
    comp = StCompanion()
    with pytest.raises(EngineError) as e:
        await speak(engine(comp), voice=voice)
    assert e.value.code == "error" and comp.st_bodies == []


async def test_blank_part_is_never_sent():
    comp = StCompanion()
    with pytest.raises(EngineError):
        await speak(engine(comp), "  ")
    assert comp.st_bodies == []


async def test_not_loaded_loads_once_with_the_model_field_then_retries():
    comp = StCompanion(st_loaded=False)
    assert await speak(engine(comp)) == comp.pcm
    assert comp.st_loads == [{**SPEC, "model": "supertonic"}] and len(comp.st_bodies) == 1
    assert comp.paths.count("/load") == 1


async def test_paradee_wire_is_unchanged():
    """Paradee requests carry no `model` field, so an old companion keeps working."""
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, json.loads(request.content) if request.content else None))
        return httpx.Response(200, json={"loaded": True}, content=None) if request.url.path != "/synthesize" \
            else httpx.Response(200, content=b"\x01\x00")
    p = ParadeeEngine("http://c", transport=httpx.MockTransport(handler), load_spec=lambda: SPEC)
    await p.load()
    await p.unload()
    assert [c async for c in p.synthesize("Hi.", "af_heart")] == [b"\x01\x00"]
    assert seen == [("/load", SPEC), ("/unload", None), ("/synthesize", {"text": "Hi.", "voice": "af_heart",
                                                                         "speed": 1.0})]


async def test_unload_names_the_model():
    comp = StCompanion()
    await engine(comp).unload()
    assert comp.st_unloads == [{"model": "supertonic"}] and comp.loaded is True      # Paradee untouched


# ---------------------------------------------------------------- state
@pytest.mark.parametrize("comp,spec,want", [
    (StCompanion(st=False), SPEC, (False, "not_supported")),           # an old companion image
    (StCompanion(st=False), None, (False, "not_supported")),
    (StCompanion(st_loaded=False), None, (False, "model_missing")),
    (StCompanion(st_loaded=False), SPEC, (True, None)),                # on disk: the first request loads it
    (StCompanion(st_loaded=True), SPEC, (True, None))])
async def test_state(comp, spec, want):
    assert await engine(comp, spec).state() == want


async def test_state_loading_and_offline():
    def loading(request):
        return httpx.Response(200, json={"models": ["supertonic"], "supertonic": {"loaded": False, "loading": True}})
    e = SupertonicEngine("http://c", transport=httpx.MockTransport(loading), load_spec=lambda: SPEC)
    assert await e.state() == (False, "loading")

    def down(request):
        raise httpx.ConnectError("nope")
    e = SupertonicEngine("http://c", transport=httpx.MockTransport(down), load_spec=lambda: SPEC)
    assert await e.state() == (False, "offline")


async def test_an_old_companion_is_never_asked_to_load_or_speak():
    comp = StCompanion(st=False, st_loaded=False)
    eng = engine(comp)
    with pytest.raises(EngineError) as e:
        await speak(eng)
    assert e.value.code == "engine_unavailable"
    assert "/load" not in comp.paths and comp.st_loads == [] and comp.st_bodies == []
    assert "make tts-up" in UPDATE_COMPANION


async def test_load_without_files_is_model_missing_and_offline_is_offline():
    with pytest.raises(EngineError) as e:
        await engine(StCompanion(), None).load()
    assert e.value.code == "model_missing"

    def down(request):
        raise httpx.ConnectError("nope")
    with pytest.raises(EngineError) as e:
        await SupertonicEngine("http://c", transport=httpx.MockTransport(down), load_spec=lambda: SPEC).load()
    assert e.value.code == "offline"


class OldCompanion:
    """An old companion image: no `supertonic` /health block, ignores `model`; its synth 422s the voice F1 and its
    /unload would unload PARADEE."""

    def __init__(self):
        self.paths: list[str] = []
        self.paradee_loaded = True

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.paths.append(request.url.path)
        if request.url.path == "/health":
            return httpx.Response(200, json={"loaded": self.paradee_loaded, "loading": False})
        if request.url.path == "/unload":
            self.paradee_loaded = False
            return httpx.Response(200, json={"loaded": False, "was_loaded": True})
        if request.url.path == "/synthesize":
            return httpx.Response(422, json={"error": "unknown_voice"})
        return httpx.Response(200, json={"loaded": True})


async def test_an_old_companion_is_never_asked_to_speak_or_unload():
    old = OldCompanion()
    eng = SupertonicEngine("http://c", transport=httpx.MockTransport(old), load_spec=lambda: SPEC)
    with pytest.raises(EngineError) as e:
        await speak(eng)
    assert e.value.code == "engine_unavailable"                  # -> 409 not_supported, not a generic 502
    await eng.unload()
    assert old.paradee_loaded is True                             # Paradee was not unloaded
    assert set(old.paths) == {"/health"}                          # no /synthesize, /unload or /load at all


async def test_an_old_companion_answers_409_not_supported_through_the_api(tts_settings):
    old = OldCompanion()
    async with tts_app(tts_settings, companion=old) as h:
        h.app.state.services.supertonic.load_spec = lambda: SPEC
        r = await h.client.post("/v1/audio/speech", json={"model": ST, "input": "مرحبا"})
        assert r.status_code == 409 and r.json()["error"]["code"] == "not_supported"
        assert "make tts-up" in r.json()["error"]["message"]
    assert "/synthesize" not in old.paths and old.paradee_loaded is True


# ---------------------------------------------------------------- download -> verified marker -> load -> delete
async def test_download_marker_load_and_delete_through_the_api(tts_settings, monkeypatch):
    monkeypatch.setitem(vm.REGISTRY, ST, fake_model(id=ST, engine="supertonic", label="Supertonic 3",
                                                    languages=("ar",), repo="Supertone/supertonic-3",
                                                    licence="OpenRAIL-M"))
    hub, comp = Hub(), StCompanion(st_loaded=False)
    async with tts_app(tts_settings, companion=comp, hub=hub.handler) as h:
        row = next(m for m in (await h.client.get("/api/tts/models")).json()["models"] if m["id"] == ST)
        assert row["state"] == "absent" and row["engine_state"] == {"ready": False, "reason": "model_missing"}
        assert [v["name"] for v in row["voices"]] == ["ar_female"] and row["languages"] == ["ar"]
        assert (row["runs_on"], row["host"], row["vram_mb"], row["licence"]) == ("cpu", "app", 0, "OpenRAIL-M")
        assert hub.urls == [] and comp.st_loads == []                      # nothing downloads on its own
        r = await h.client.post(f"/api/tts/models/{ST}/download")
        assert r.status_code == 202
        row = await wait_row(h.client, ST, "present")
        assert all("/Supertone/supertonic-3/resolve/" in u for u in hub.urls) and len(hub.urls) == 2
        # the companion's marker shape: {revision, files:[{name, sha256}]}
        folder = h.app.state.services.voice_models.downloader.folder(vm.REGISTRY[ST])
        with open(f"{folder}/.verified", encoding="utf-8") as f:
            marker = json.load(f)
        assert marker["revision"] == vm.REGISTRY[ST].revision
        assert all({"name", "sha256"} <= set(x) for x in marker["files"])
        # the post-verify /load carries the model field, the folder and every file
        assert len(comp.st_loads) == 1 and comp.st_loads[0]["model"] == "supertonic"
        assert comp.st_loads[0]["dir"].endswith(ST)
        assert [f["name"] for f in comp.st_loads[0]["files"]] == [f.name for f in vm.REGISTRY[ST].files]
        assert row["engine_state"]["ready"] is True
        assert (await h.client.post(f"/api/tts/models/{ST}/download")).status_code == 200      # already there
        # delete asks the companion to unload ONLY Supertonic
        r = await h.client.delete(f"/api/tts/models/{ST}")
        assert r.status_code == 200 and r.json()["removed"] is True
        assert comp.st_unloads == [{"model": "supertonic"}]
        assert (await wait_row(h.client, ST, "absent"))["engine_state"]["reason"] == "model_missing"


# ---------------------------------------------------------------- engines.tts
async def test_engines_state_has_a_supertonic_block(tts_settings):
    async with tts_app(tts_settings, companion=StCompanion(st_loaded=False)) as h:
        eng = (await h.client.get("/api/wyoming")).json()["engines"]["tts"]
    assert eng["supertonic"] == {"available": True, "model_present": False, "companion_up": True,
                                 "supported": True, "loaded": False}
    assert set(eng) == {"paradee", "supertonic", "lfm3"}


async def test_engines_state_old_companion_and_offline(tts_settings):
    async with tts_app(tts_settings, companion=StCompanion(st=False)) as h:
        eng = (await h.client.get("/api/wyoming")).json()["engines"]["tts"]
        row = next(m for m in (await h.client.get("/api/tts/models")).json()["models"] if m["id"] == ST)
    assert eng["supertonic"]["supported"] is False and eng["supertonic"]["companion_up"] is True
    assert row["engine_state"] == {"ready": False, "reason": "not_supported"}

    def down(request):
        raise httpx.ConnectError("nope")
    async with tts_app(tts_settings, companion=down) as h:
        eng = (await h.client.get("/api/wyoming")).json()["engines"]["tts"]
    assert eng["supertonic"]["companion_up"] is False and eng["supertonic"]["supported"] is False


# ---------------------------------------------------------------- /v1/audio/speech and the sample
async def test_speech_accepts_both_names_and_reads_digits(tts_settings):
    comp = StCompanion()
    async with tts_app(tts_settings, companion=comp) as h:
        for name in ("supertonic", ST):
            r = await h.client.post("/v1/audio/speech", json={"model": name, "input": "الساعة 9"})
            assert r.status_code == 200, r.text
        r = await h.client.post("/openai/v1/audio/speech", json={"model": ST, "input": "مرحبا", "voice": "ar_female",
                                                                 "response_format": "pcm"})
        assert r.status_code == 200 and r.content == comp.pcm
    assert [b["text"] for b in comp.st_bodies] == ["الساعة التاسعة"] * 2 + ["مرحبا"]
    assert all(b["voice"] == "F1" and b["model"] == "supertonic" for b in comp.st_bodies)


async def test_speech_refuses_a_male_voice_and_says_which_models_exist(tts_settings):
    async with tts_app(tts_settings, companion=StCompanion()) as h:
        r = await h.client.post("/v1/audio/speech", json={"model": ST, "input": "مرحبا", "voice": "ar_male"})
        assert r.status_code == 422 and r.json()["error"]["code"] == "unknown_voice"
        r = await h.client.post("/v1/audio/speech", json={"model": "nope", "input": "x"})
        assert r.status_code == 404 and "supertonic" in r.json()["error"]["message"]


async def test_long_text_is_split_into_parts_of_at_most_150_chars(tts_settings):
    comp = StCompanion()
    text = " ".join(["كلمة"] * 120)                                        # one 599-char sentence, no punctuation
    async with tts_app(tts_settings, companion=comp) as h:
        r = await h.client.post("/v1/audio/speech", json={"model": ST, "input": text})
    assert r.status_code == 200 and len(comp.st_bodies) >= 4
    assert all(len(b["text"]) <= 150 for b in comp.st_bodies)


async def test_the_sample_speaks_the_arabic_sentence_and_is_cached(tts_settings):
    comp = StCompanion()
    async with tts_app(tts_settings, companion=comp) as h:
        for _ in range(2):
            r = await h.client.post("/api/tts/sample", json={"model": ST})
            assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
        r = await h.client.post("/api/tts/sample", json={"model": ST, "voice": "ar_male"})
        assert r.status_code == 422 and r.json()["code"] == "unknown_voice"
    assert [b["text"] for b in comp.st_bodies] == [SAMPLE["ar"]]


async def test_missing_model_and_old_companion_have_their_own_answers(tts_settings):
    async with tts_app(tts_settings, companion=StCompanion(st_loaded=False)) as h:
        r = await h.client.post("/v1/audio/speech", json={"model": ST, "input": "مرحبا"})
        assert r.status_code == 409 and r.json()["error"]["code"] == "model_missing"
    async with tts_app(tts_settings, companion=StCompanion(st=False, st_loaded=False)) as h:
        h.app.state.services.supertonic.load_spec = lambda: SPEC        # pretend the files are on disk
        r = await h.client.post("/v1/audio/speech", json={"model": ST, "input": "مرحبا"})
        assert r.status_code == 409 and r.json()["error"]["code"] == "not_supported"
        assert "make tts-up" in r.json()["error"]["message"] and "worker" not in r.json()["error"]["message"]
        r = await h.client.post("/api/tts/sample", json={"model": ST})
        assert r.status_code == 409 and "make tts-up" in r.json()["error"]


async def test_the_spoken_text_never_reaches_a_log(tts_settings, caplog):
    comp = StCompanion()
    caplog.set_level("DEBUG")
    async with tts_app(tts_settings, companion=comp) as h:
        await h.client.post("/v1/audio/speech", json={"model": ST, "input": f"قل {SENTINEL}."})
    assert SENTINEL not in caplog.text


# ---------------------------------------------------------------- LFM3 lost Arabic through the API too
async def test_lfm3_refuses_arabic_voices_and_listener_language(tts_settings):
    tts = TtsWorkerFake()
    async with tts_app(tts_settings, companion=Companion(loaded=False), worker=worker_with(tts)) as h:
        r = await h.client.post("/v1/audio/speech", json={"model": "lfm3", "input": "x", "voice": "ar_female"})
        assert r.status_code == 422
        r = await h.client.post("/api/wyoming/listeners", json={"type": "tts", "name": "Old", "port": FROM,
                                                                "engine": "lfm3", "language": "ar"})
        assert r.status_code == 422 and r.json()["code"] == "bad_language"
    assert tts.speak_calls == []
