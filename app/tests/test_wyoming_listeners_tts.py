"""Stage MT: text-to-speech rows in the MW2 store/manager and /api/wyoming — validation, engines, the TTS Test,
engine_state and engines.tts. Fake engines / a fake companion; no worker, no network."""
import asyncio
import io
import json
import logging
import wave

import pytest
from wyoming.client import AsyncTcpClient
from wyoming.tts import Synthesize

from test_wyoming_listeners import TEST_FROM, db, manager_for, store, store_for  # noqa: F401 - fixtures
from test_wyoming_server import FakeEngine, describe, quiet_disconnect
from tts_fakes import SENTINEL, Companion, FakeTts, fake_lfm3, fake_supertonic, tts_app
from whisper_app.tts import SAMPLE
from whisper_app.wyoming_listeners import PRESETS, TTS_CATALOG, ListenerInvalid
from whisper_app.wyoming_tts import TtsListenerServer

FROM = 47400


def tts_body(**kw) -> dict:
    return {"type": "tts", "name": "Speak EN", "port": TEST_FROM + 4, "engine": "paradee", **kw}


# ---------------------------------------------------------------- store
def test_tts_defaults_from_the_engine(store):
    en = store.create(tts_body())
    assert (en["language"], en["model"], en["voice"]) == ("en", "paradee-8m-v1.2", "af_heart")
    ar = store.create(tts_body(name="Speak AR", port=TEST_FROM + 6, engine="supertonic"))
    assert (ar["language"], ar["model"], ar["voice"]) == ("ar", "supertonic-3", "ar_female")
    lf = store.create(tts_body(name="Speak EN LFM3", port=TEST_FROM + 7, engine="lfm3"))      # English only now
    assert (lf["language"], lf["model"], lf["voice"]) == ("en", "lfm3-audio-2b-q8", "en_female")


@pytest.mark.parametrize("change,code,field", [
    ({"voice": "ar_female"}, "bad_voice", "voice"),                  # an LFM3 voice on Paradee
    ({"voice": "alloy"}, "bad_voice", "voice"),
    ({"model": "lfm3-audio-2b-q8"}, "bad_model", "model"),
    ({"engine": "lfm3", "language": "fr"}, "bad_language", "language"),
    ({"engine": "lfm3", "language": "en", "voice": "ar_male"}, "bad_voice", "voice"),   # LFM3 has no Arabic voice
    ({"engine": "lfm3", "language": "ar"}, "bad_language", "language"),                 # Supertonic S3
    ({"engine": "supertonic", "language": "en"}, "bad_language", "language"),
    ({"engine": "supertonic", "language": "ar", "voice": "ar_male"}, "bad_voice", "voice"),  # female only
    ({"engine": "supertonic", "language": "ar", "model": "lfm3-audio-2b-q8"}, "bad_model", "model"),
    ({"language": "ar"}, "bad_language", "language")])
def test_tts_validation(store, change, code, field):
    with pytest.raises(ListenerInvalid) as e:
        store.create(tts_body(**change))
    assert (e.value.code, e.value.field) == (code, field)


def test_every_engine_voice_is_accepted(store):
    port = TEST_FROM
    for engine, cat in TTS_CATALOG.items():
        for voice in cat["voices"]:
            language = "ar" if voice.startswith("ar_") else "en"
            row = store.create(tts_body(name=f"{engine} {voice}", port=port, engine=engine, voice=voice,
                                        language=language))
            assert (row["voice"], row["language"]) == (voice, language)
            port += 1


def test_switching_engine_resets_model_and_voice(store):
    row = store.create(tts_body(voice="bm_fable"))
    out = store.update(row["id"], {"engine": "supertonic", "language": "ar"})
    assert (out["model"], out["voice"]) == ("supertonic-3", "ar_female")
    out = store.update(row["id"], {"engine": "lfm3", "language": "en"})
    assert (out["model"], out["voice"]) == ("lfm3-audio-2b-q8", "en_female")
    out = store.update(row["id"], {"engine": "paradee", "language": "en", "voice": "am_puck"})
    assert (out["model"], out["voice"]) == ("paradee-8m-v1.2", "am_puck")
    assert store.update(row["id"], {"name": "Speak Kitchen"})["model"] == "paradee-8m-v1.2"


def test_a_mw2_row_without_a_model_gets_one_on_edit(store, db):
    row = store.create(tts_body())
    db.execute("UPDATE wyoming_listeners SET model=NULL WHERE id=?", (row["id"],))
    assert store.update(row["id"], {"name": "Speak EN 2"})["model"] == "paradee-8m-v1.2"


def test_presets_carry_the_models():
    by = {p["key"]: p for p in PRESETS}
    assert by["speak_en"]["model"] == "paradee-8m-v1.2" and by["speak_ar"]["model"] == "supertonic-3"
    assert by["speak_en"]["port"] == 10314


# ---------------------------------------------------------------- manager
def engines(paradee=None, lfm3=None, supertonic=None):
    stt = FakeEngine()
    return {("stt", "whisper"): lambda _c: stt, ("tts", "paradee"): lambda _c: paradee or FakeTts(),
            ("tts", "supertonic"): lambda _c: supertonic or fake_supertonic(),
            ("tts", "lfm3"): lambda _c: lfm3 or fake_lfm3()}


async def test_manager_serves_tts_rows_with_the_tts_server(manager_for, db):
    st = store_for(db)
    en = st.create(tts_body())
    ar = st.create(tts_body(name="Speak AR", port=TEST_FROM + 6, engine="supertonic"))
    m = await manager_for(engines=engines())
    assert m.state(en["id"]) == ("listening", None) and m.state(ar["id"]) == ("listening", None)
    assert isinstance(m._slots[en["id"]].server, TtsListenerServer)
    info = await describe(TEST_FROM + 4)
    assert info.tts[0].name == "Speak EN" and len(info.tts[0].voices) == 4
    info = await describe(TEST_FROM + 6)
    assert info.tts[0].name == "Speak AR" and [v.name for v in info.tts[0].voices] == ["ar_female"]
    assert {p["key"]: p["available"] for p in m.presets()} == {"assist_en": True, "assist_ar": True,
                                                                "speak_en": True, "speak_en_lfm3": True,
                                                                "speak_ar": True}


async def test_absent_model_keeps_listening_and_says_why(manager_for, db):
    st = store_for(db)
    row = st.create(tts_body())
    m = await manager_for(engines=engines(paradee=FakeTts(fail="model_missing", ready=(False, "model_missing"))))
    assert m.state(row["id"]) == ("listening", None)
    assert len((await describe(TEST_FROM + 4)).tts[0].voices) == 4
    c = AsyncTcpClient("127.0.0.1", TEST_FROM + 4)
    await c.connect()
    try:
        await c.write_event(Synthesize(text="Hello.").event())
        ev = await asyncio.wait_for(c.read_event(), 5)
    finally:
        await quiet_disconnect(c)
    assert ev.type == "error" and ev.data["code"] == "model_missing"
    assert await m.engine_state(st.row(row["id"])) == {"ready": False, "reason": "model_missing"}
    pub = m.public(st.row(row["id"]))
    assert pub["recent"][0]["outcome"] == "model_missing" and "heard" not in pub["recent"][0]


async def test_tts_self_test(manager_for, db):
    st = store_for(db)
    row = st.create(tts_body(voice="bf_isabella"))
    eng = FakeTts(per_part=4800)
    m = await manager_for(engines=engines(paradee=eng))
    out = await m.self_test(row["id"])
    assert out["kind"] == "tts" and out["ok"] is True and out["error"] is None
    assert out["info_ok"] is True and out["program"] == "Speak EN" and len(out["voices"]) == 4
    assert out["voice"] == "bf_isabella" and out["parts"] == 1 and out["audio_sec"] == 0.1
    assert isinstance(out["gen_ms"], int) and isinstance(out["first_audio_ms"], int)
    assert out["audio_url"] == f"/api/wyoming/listeners/{row['id']}/test.wav"
    assert eng.calls == [(SAMPLE["en"], "bf_isabella")]
    with wave.open(io.BytesIO(m.test_wav(row["id"]))) as w:
        assert (w.getframerate(), w.getnchannels(), w.getnframes()) == (24000, 1, 2400)


async def test_tts_self_test_reports_the_engine_error(manager_for, db):
    st = store_for(db)
    row = st.create(tts_body(name="Speak AR", engine="lfm3"))
    m = await manager_for(engines=engines(lfm3=fake_lfm3(fail="no_vram")))
    out = await m.self_test(row["id"])
    assert out["ok"] is False and out["error"] == "no_vram" and out["audio_url"] is None
    assert m.test_wav(row["id"]) is None


# ---------------------------------------------------------------- through the app
@pytest.fixture
def wy_settings(settings):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = f"{FROM}-{FROM + 99}"
    return settings


async def test_api_test_engine_states_and_no_text_anywhere(wy_settings, caplog):
    caplog.set_level(logging.DEBUG)
    async with tts_app(wy_settings, companion=Companion()) as h:
        r = await h.client.post("/api/wyoming/listeners", json={"type": "tts", "name": "Speak EN", "port": FROM + 4,
                                                                 "engine": "paradee", "voice": "am_puck"})
        assert r.status_code == 201 and r.json()["engine_state"] == {"ready": True, "reason": None}
        lid = r.json()["id"]
        t = await h.client.post(f"/api/wyoming/listeners/{lid}/test")
        assert t.status_code == 200 and t.json()["ok"] is True and t.json()["kind"] == "tts"
        wav = await h.client.get(t.json()["audio_url"])
        assert wav.status_code == 200 and wav.headers["content-type"] == "audio/wav"
        assert (await h.client.get("/api/wyoming/listeners/nope/test.wav")).status_code == 404
        c = AsyncTcpClient("127.0.0.1", FROM + 4)
        await c.connect()
        try:
            await c.write_event(Synthesize(text=f"Please say {SENTINEL}.").event())
            while (await asyncio.wait_for(c.read_event(), 5)).type != "audio-stop":
                pass
        finally:
            await quiet_disconnect(c)
        ov = await h.client.get("/api/wyoming")
        one = await h.client.get(f"/api/wyoming/listeners/{lid}")
        models = await h.client.get("/api/tts/models")
    body = ov.json()
    lst = body["listeners"][0]
    assert lst["engine_state"] == {"ready": True, "reason": None}
    assert [e["voice"] for e in lst["recent"]] == ["am_puck", "am_puck"]
    assert set(lst["recent"][0]) >= {"at", "peer", "chars", "voice", "voice_source", "parts", "audio_sec", "gen_ms",
                                     "first_audio_ms", "engine", "outcome"}
    tts = body["engines"]["tts"]
    assert tts["paradee"] == {"available": True, "model_present": False, "companion_up": True, "loaded": True}
    assert tts["lfm3"]["available"] is False and tts["lfm3"]["reason"] == "not_supported"
    for text in (ov.text, one.text, models.text, json.dumps(lst["recent"]), caplog.text):
        assert SENTINEL not in text and "zebra" not in text
