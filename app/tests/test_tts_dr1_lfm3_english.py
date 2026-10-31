"""DR-1 (owner-approved 30 Oct): LFM3-Audio speaks English too — `en_female`/`en_male` on the LFM3 row, the
"Speak EN (LFM3)" preset on 10315, per-language voices in the listener store and in Wyoming `info`, and the console
sample in the voice's own language. The CUDA worker already takes `voice: male|female` with `lang: en|ar`
(worker/cuda/ttsmodels.py VOICES/LANGS); the app maps `en_*` to `lang: en`. Fake engines and a fake TTS worker;
no network, no GPU."""
import pytest
from wyoming.client import AsyncTcpClient
from wyoming.tts import Synthesize, SynthesizeVoice

from test_wyoming_listeners import TEST_FROM, db, manager_for, store, store_for  # noqa: F401 - fixtures
from test_wyoming_listeners_tts import engines, tts_body
from test_wyoming_server import describe, quiet_disconnect
from tts_fakes import Companion, fake_lfm3, tts_app
from whisper_app.tts import SAMPLE, language_default, voices_for
from whisper_app.tts_lfm3 import VOICE_MAP, VOICES as LFM3_VOICES
from whisper_app.tts_paradee import VOICES as PARADEE_VOICES
from whisper_app.voice_models import REGISTRY, sample_text
from whisper_app.worker_client import WorkerTtsError
from whisper_app import wyoming_listeners as wl
from whisper_app.wyoming_listeners import PRESETS, ListenerInvalid

FROM = 47600
LFM3 = "lfm3-audio-2b-q8"


@pytest.fixture
def tts_settings(settings):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = f"{FROM}-{FROM + 99}"
    return settings


# ---------------------------------------------------------------- catalogue
def test_lfm3_english_voices_map_to_the_worker_contract():
    assert [(v.name, v.description, v.languages, v.default) for v in LFM3_VOICES] == [
        ("ar_female", "Arabic — female", ("ar",), True), ("ar_male", "Arabic — male", ("ar",), False),
        ("en_female", "English — female", ("en",), False), ("en_male", "English — male", ("en",), False)]
    # worker/cuda/ttsmodels.py: VOICES = ("male", "female"), LANGS = ("en", "ar")
    assert VOICE_MAP == {"ar_female": ("female", "ar"), "ar_male": ("male", "ar"),
                         "en_female": ("female", "en"), "en_male": ("male", "en")}
    assert REGISTRY[LFM3].languages == ("ar", "en")


def test_language_defaults_keep_paradee_for_english_and_ar_female_for_arabic():
    assert language_default(LFM3_VOICES, "ar") == "ar_female"
    assert language_default(LFM3_VOICES, "en") == "en_female"
    assert language_default(PARADEE_VOICES, "en") == "af_heart"
    assert [v.name for v in voices_for(LFM3_VOICES, "en")] == ["en_female", "en_male"]
    assert [v.name for v in voices_for(LFM3_VOICES, None)] == [v.name for v in LFM3_VOICES]
    assert [v.name for v in voices_for(PARADEE_VOICES, "ar")] == [v.name for v in PARADEE_VOICES]   # never empty


def test_sample_text_follows_the_voice_language():
    m = REGISTRY[LFM3]
    by = {v.name: v for v in LFM3_VOICES}
    assert sample_text(m) == SAMPLE["ar"]                      # no voice: the model's first language, as before
    assert sample_text(m, by["en_male"]) == SAMPLE["en"]
    assert sample_text(m, by["ar_male"]) == SAMPLE["ar"]


# ---------------------------------------------------------------- preset
def test_speak_en_lfm3_preset():
    by = {p["key"]: p for p in PRESETS}
    p = by["speak_en_lfm3"]
    assert (p["type"], p["name"], p["port"], p["language"], p["engine"], p["model"], p["voice"]) == \
        ("tts", "Speak EN (LFM3)", 10315, "en", "lfm3", LFM3, "en_female")
    # a preset only fills the form: it carries no enabled/allow of its own (the store's rules apply on save)
    assert "enabled" not in p and "allow" not in p and "allow_any" not in p
    # Paradee stays the English preset on 10314, LFM3 AR on 10316; ports are distinct and in order
    assert (by["speak_en"]["engine"], by["speak_en"]["port"]) == ("paradee", 10314)
    assert (by["speak_ar"]["voice"], by["speak_ar"]["port"]) == ("ar_female", 10316)
    ports = [q["port"] for q in PRESETS]
    assert len(set(ports)) == len(ports) and [q["key"] for q in PRESETS if q["type"] == "tts"] == \
        ["speak_en", "speak_en_lfm3", "speak_ar"]


# ---------------------------------------------------------------- store
def test_english_lfm3_listener_defaults_to_en_female(store):
    row = store.create(tts_body(name="Speak EN (LFM3)", engine="lfm3", language="en"))
    assert (row["language"], row["model"], row["voice"]) == ("en", LFM3, "en_female")
    row = store.create(tts_body(name="LFM3 EN male", port=TEST_FROM + 5, engine="lfm3", language="en",
                                voice="en_male"))
    assert row["voice"] == "en_male"


@pytest.mark.parametrize("voice,language", [("en_female", "en"), ("en_male", "en"), ("ar_male", "ar")])
def test_without_a_language_the_voice_decides(store, voice, language):
    row = store.create(tts_body(name=f"LFM3 {voice}", engine="lfm3", voice=voice))
    assert (row["language"], row["voice"]) == (language, voice)


def test_an_explicit_language_still_wins_over_the_voice(store):
    with pytest.raises(ListenerInvalid) as e:
        store.create(tts_body(engine="lfm3", language="ar", voice="en_female"))
    assert e.value.code == "bad_voice"


def test_an_unknown_voice_does_not_pick_a_language(store):
    with pytest.raises(ListenerInvalid) as e:
        store.create(tts_body(engine="lfm3", voice="robot"))
    assert (e.value.code, e.value.field) == ("bad_voice", "voice")


async def test_the_preset_gate_is_one_flag(manager_for, db, monkeypatch):
    m = await manager_for(engines=engines())
    by = {p["key"]: p for p in m.presets()}
    # #65 shipped the console form: the gate is open by default
    assert wl.LFM3_EN_PRESET_READY is True
    assert all(p["available"] and p["reason"] is None for p in by.values())
    monkeypatch.setattr(wl, "LFM3_EN_PRESET_READY", False)
    by = {p["key"]: p for p in m.presets()}
    assert (by["speak_en_lfm3"]["available"], by["speak_en_lfm3"]["reason"]) == (False, "console_update_pending")
    assert all(p["available"] and p["reason"] is None for k, p in by.items() if k != "speak_en_lfm3")


def test_the_gate_does_not_touch_stored_listeners(store):
    row = store.create(tts_body(name="Speak EN (LFM3)", engine="lfm3", language="en"))
    assert store.update(row["id"], {"enabled": True})["voice"] == "en_female"


def test_a_new_lfm3_listener_without_a_language_stays_arabic(store):
    row = store.create(tts_body(name="Speak AR", engine="lfm3"))
    assert (row["language"], row["voice"]) == ("ar", "ar_female")


@pytest.mark.parametrize("language,voice", [("en", "ar_female"), ("en", "ar_male"), ("ar", "en_female"),
                                            ("ar", "en_male")])
def test_a_voice_of_the_other_language_is_refused(store, language, voice):
    with pytest.raises(ListenerInvalid) as e:
        store.create(tts_body(engine="lfm3", language=language, voice=voice))
    assert (e.value.code, e.value.field) == ("bad_voice", "voice")
    assert language in e.value.message


def test_changing_language_moves_to_the_new_language_default(store):
    row = store.create(tts_body(name="LFM3", engine="lfm3", language="ar", voice="ar_male"))
    out = store.update(row["id"], {"language": "en"})
    assert (out["language"], out["voice"]) == ("en", "en_female")
    out = store.update(row["id"], {"language": "ar", "voice": "ar_male"})
    assert out["voice"] == "ar_male"
    with pytest.raises(ListenerInvalid):
        store.update(row["id"], {"language": "en", "voice": "ar_male"})     # an explicit mismatch is still refused


def test_paradee_to_lfm3_keeping_english(store):
    row = store.create(tts_body(voice="bm_fable"))
    out = store.update(row["id"], {"engine": "lfm3"})
    assert (out["engine"], out["language"], out["model"], out["voice"]) == ("lfm3", "en", LFM3, "en_female")


def test_preset_listener_follows_the_allowlist_rules(db):
    lan = store_for(db, bind="192.168.1.50")
    p = next(q for q in PRESETS if q["key"] == "speak_en_lfm3")
    body = {k: p[k] for k in ("type", "name", "language", "engine", "model", "voice")}
    bare = lan.create({**body, "port": TEST_FROM + 5})
    assert bare["allow"] == [] and bare["allow_any"] is False
    with pytest.raises(ListenerInvalid) as e:                        # a preset's port must be in the range
        lan.create({**body, "name": "Out of range", "port": p["port"]})
    assert e.value.code == "port_out_of_range"


async def test_lan_bind_needs_an_allowlist_for_the_lfm3_english_listener(manager_for, db):
    st = store_for(db, bind="192.168.1.50")
    bare = st.create(tts_body(name="Speak EN (LFM3)", port=TEST_FROM + 5, engine="lfm3", language="en"))
    listed = st.create(tts_body(name="Listed", port=TEST_FROM + 6, engine="lfm3", language="en",
                                allow=["192.168.1.60"]))
    m = await manager_for(net_kw={"bind": "192.168.1.50"}, engines=engines())
    assert m.state(bare["id"]) == ("error", "needs_allowlist")
    assert m.state(listed["id"]) == ("listening", None)


# ---------------------------------------------------------------- Wyoming
async def test_describe_lists_only_the_listener_language(manager_for, db):
    st = store_for(db)
    st.create(tts_body(name="Speak EN (LFM3)", port=TEST_FROM + 5, engine="lfm3", language="en"))
    st.create(tts_body(name="Speak AR", port=TEST_FROM + 6, engine="lfm3"))
    await manager_for(engines=engines())
    en = (await describe(TEST_FROM + 5)).tts[0]
    assert en.name == "Speak EN (LFM3)"
    assert [(v.name, v.description, v.languages) for v in en.voices] == [
        ("en_female", "English — female", ["en"]), ("en_male", "English — male", ["en"])]
    ar = (await describe(TEST_FROM + 6)).tts[0]
    assert [(v.name, v.languages) for v in ar.voices] == [("ar_female", ["ar"]), ("ar_male", ["ar"])]


async def speak(port: int, voice: str | None):
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    try:
        await c.write_event(Synthesize(text="The kitchen light is on.",
                                       voice=SynthesizeVoice(name=voice) if voice else None).event())
        while True:
            ev = await c.read_event()
            if ev is None or ev.type in ("audio-stop", "error"):
                return ev
    finally:
        await quiet_disconnect(c)


async def test_ha_picks_an_english_voice_and_an_arabic_name_falls_back(manager_for, db):
    st = store_for(db)
    row = st.create(tts_body(name="Speak EN (LFM3)", port=TEST_FROM + 5, engine="lfm3", language="en"))
    lfm3 = fake_lfm3()
    m = await manager_for(engines=engines(lfm3=lfm3))
    assert (await speak(TEST_FROM + 5, "en_male")).type == "audio-stop"
    assert (await speak(TEST_FROM + 5, None)).type == "audio-stop"
    assert (await speak(TEST_FROM + 5, "ar_male")).type == "audio-stop"     # another language's voice -> default
    assert [v for _p, v in lfm3.calls] == ["en_male", "en_female", "en_female"]
    ring = m._slots[row["id"]].ring.list()                                  # newest first
    assert [(e["voice"], e["voice_source"], e.get("requested_voice")) for e in ring] == [
        ("en_female", "unknown", "ar_male"), ("en_female", "default", None), ("en_male", "ha", None)]


# ---------------------------------------------------------------- through the real app + the real Lfm3Engine
class TtsWorkerFake:
    """The CUDA worker's `/tts/*` as seen by the app: LFM3 installed; `speak_calls` records (voice, lang, chars)."""

    def __init__(self, installed=True):
        self.installed = installed
        self.speak_calls: list[tuple[str, str, int]] = []
        self.download_calls: list[str] = []

    def bind(self, worker):
        """Give conftest's FakeWorker (the built-in row's client) these TTS methods."""
        worker.tts_status = self.tts_status
        worker.tts_models = self.tts_models
        worker.tts_download = self.tts_download
        worker.tts_speak = self.tts_speak
        return worker

    async def tts_status(self):
        return {"supported": True, "installed": self.installed, "loaded": False, "state": "stopped",
                "vram_mb": 3300}

    async def tts_models(self):
        return {"supported": True, "reason": None,
                "models": [{"id": LFM3, "size_bytes": 2_417_083_104, "installed": self.installed, "vram_mb": 3300,
                            "loaded": False}],
                "download": {"status": "idle", "model_id": None}}

    async def tts_download(self, model_id):
        self.download_calls.append(model_id)
        return {"download": {"status": "running", "model_id": model_id}}

    async def tts_speak(self, text, voice, lang, seed=424242, model_id=None, timeout=None, first_byte_timeout=None):
        if not self.installed:                       # the worker's own answer (server.py /tts/speak): never fetches
            raise WorkerTtsError("model_missing", 409, {"error": "model_missing"})
        self.speak_calls.append((voice, lang, len(text)))
        yield b"\x01\x00" * 2400


def worker_with(tts: TtsWorkerFake):
    from conftest import FakeWorker
    return tts.bind(FakeWorker())


async def test_models_row_lists_the_english_voices(tts_settings):
    tts = TtsWorkerFake()
    async with tts_app(tts_settings, companion=Companion(loaded=False), worker=worker_with(tts)) as h:
        rows = (await h.client.get("/api/tts/models")).json()["models"]
    lf = next(r for r in rows if r["id"] == LFM3)
    assert lf["state"] == "present" and lf["languages"] == ["ar", "en"]
    assert [(v["name"], v["languages"], v["default"]) for v in lf["voices"]] == [
        ("ar_female", ["ar"], True), ("ar_male", ["ar"], False), ("en_female", ["en"], False),
        ("en_male", ["en"], False)]
    p = next(r for r in rows if r["engine"] == "paradee")
    assert p["languages"] == ["en"] and next(v["name"] for v in p["voices"] if v["default"]) == "af_heart"


@pytest.mark.parametrize("voice,lang,sentence", [("en_female", "en", SAMPLE["en"]), ("en_male", "en", SAMPLE["en"]),
                                                 ("ar_male", "ar", SAMPLE["ar"])])
async def test_sample_speaks_the_voice_language_on_the_worker(tts_settings, voice, lang, sentence):
    tts = TtsWorkerFake()
    async with tts_app(tts_settings, companion=Companion(loaded=False), worker=worker_with(tts)) as h:
        r = await h.client.post("/api/tts/sample", json={"model": LFM3, "voice": voice})
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert tts.speak_calls == [(voice.split("_")[1], lang, len(sentence))]


async def test_openai_speech_with_an_english_lfm3_voice(tts_settings):
    tts = TtsWorkerFake()
    async with tts_app(tts_settings, companion=Companion(loaded=False), worker=worker_with(tts)) as h:
        r = await h.client.post("/v1/audio/speech", json={"model": "lfm3", "input": "Hello.", "voice": "en_male"})
        r2 = await h.client.post("/v1/audio/speech", json={"model": "lfm3", "input": "مرحبا."})
    assert r.status_code == 200 and r2.status_code == 200
    assert tts.speak_calls == [("male", "en", 6), ("female", "ar", 6)]     # no voice: still the Arabic default


async def test_preset_listener_through_the_api_speaks_english(tts_settings):
    tts = TtsWorkerFake()
    async with tts_app(tts_settings, companion=Companion(loaded=False), worker=worker_with(tts)) as h:
        ov = (await h.client.get("/api/wyoming")).json()
        p = next(q for q in ov["presets"] if q["key"] == "speak_en_lfm3")
        # #65: no longer gated. BUG-9: the port follows the range (FROM..FROM+99; FROM+3 after the three before it)
        assert (p["available"], p["reason"], p["port"]) == (True, None, FROM + 3)
        body = {k: p[k] for k in ("type", "name", "port", "language", "engine", "voice")}
        r = await h.client.post("/api/wyoming/listeners", json=body)       # the preset as is saves (no out-of-range)
        assert r.status_code == 201, r.text
        lst = r.json()
        assert (lst["engine"], lst["language"], lst["voice"], lst["model"], lst["state"]) == \
            ("lfm3", "en", "en_female", LFM3, "listening")
        t = (await h.client.post(f"/api/wyoming/listeners/{lst['id']}/test")).json()
        assert t["ok"] is True and t["voices"] == ["en_female", "en_male"] and t["voice"] == "en_female"
        r = await h.client.patch(f"/api/wyoming/listeners/{lst['id']}", json={"voice": "en_male"})
        assert r.status_code == 200 and r.json()["voice"] == "en_male"
        t = (await h.client.post(f"/api/wyoming/listeners/{lst['id']}/test")).json()
        assert t["ok"] is True
        r = await h.client.patch(f"/api/wyoming/listeners/{lst['id']}", json={"voice": "ar_female"})
        assert r.status_code == 422 and r.json()["code"] == "bad_voice"
    assert [(v, lang) for v, lang, _n in tts.speak_calls] == [("female", "en"), ("male", "en")]
    assert tts.download_calls == []
