"""Stage MT: the TTS `info` as Home Assistant reads it — parsed with the REAL `wyoming` library (Info.from_event).

wyoming >= 1.10 needs every TtsProgram/TtsVoice field, or Home Assistant finds zero voices while synthesis works."""
import dataclasses

import pytest
from wyoming.event import Event as LibEvent
from wyoming.info import Info, TtsProgram, TtsVoice

from tts_fakes import FakeTts, fake_lfm3, fake_supertonic
from whisper_app import wyoming as wy
from whisper_app.tts_lfm3 import Lfm3Engine
from whisper_app.tts_paradee import ParadeeEngine
from whisper_app.tts_supertonic import SupertonicEngine
from whisper_app.wyoming_server import ListenerConfig
from whisper_app.wyoming_tts import TtsListenerServer

PARADEE = [("af_heart", "American English — female"), ("am_puck", "American English — male"),
           ("bm_fable", "British English — male"), ("bf_isabella", "British English — female")]
LFM3 = [("en_female", "English — female"), ("en_male", "English — male")]
SUPERTONIC = [("ar_female", "Arabic — female")]


def info_of(engine, name, language) -> Info:
    srv = TtsListenerServer(ListenerConfig(id="l-t", name=name, port=0, type="tts", language=language,
                                           engine=engine.engine), engine)
    data = srv._info()
    return Info.from_event(LibEvent(type="info", data=data))


def all_fields_present(data: dict, cls) -> None:
    names = {f.name for f in dataclasses.fields(cls)} - {"speakers"}
    assert names <= set(data), names - set(data)


@pytest.mark.parametrize("engine", [ParadeeEngine("http://127.0.0.1:9"), FakeTts("paradee")])
def test_paradee_info_lists_the_four_voices(engine):
    info = info_of(engine, "Speak EN", "en")
    assert info.asr == [] and len(info.tts) == 1
    prog = info.tts[0]
    assert prog.name == "Speak EN" and prog.installed is True and prog.supports_synthesize_streaming is False
    assert prog.attribution.name == "Paradee" and prog.attribution.url.startswith("https://huggingface.co/")
    assert prog.version and prog.description
    assert [(v.name, v.description) for v in prog.voices] == PARADEE
    for v in prog.voices:
        assert v.languages == ["en"] and v.installed is True and v.version
        assert v.attribution.name == "Paradee" and v.attribution.url == prog.attribution.url


@pytest.mark.parametrize("engine", [Lfm3Engine(pool=None), fake_lfm3()])
def test_lfm3_info_lists_the_two_english_voices(engine):
    info = info_of(engine, "Speak EN", "en")
    prog = info.tts[0]
    assert prog.name == "Speak EN" and prog.installed and not prog.supports_synthesize_streaming
    assert [(v.name, v.description) for v in prog.voices] == LFM3
    assert all(v.languages == ["en"] and v.installed and v.version for v in prog.voices)


@pytest.mark.parametrize("engine", [SupertonicEngine("http://127.0.0.1:9"), fake_supertonic()])
def test_supertonic_info_lists_the_one_arabic_voice(engine):
    info = info_of(engine, "Speak AR", "ar")
    prog = info.tts[0]
    assert prog.name == "Speak AR" and prog.installed and not prog.supports_synthesize_streaming
    assert prog.attribution.name == "Supertone" and prog.attribution.url == "https://huggingface.co/Supertone/supertonic-3"
    assert [(v.name, v.description) for v in prog.voices] == SUPERTONIC
    assert all(v.languages == ["ar"] and v.installed and v.version for v in prog.voices)
    assert all(v.attribution.name == "Supertone" for v in prog.voices)


def test_every_tts_program_and_voice_field_is_present():
    data = TtsListenerServer(ListenerConfig(id="l", name="Speak EN", port=0, type="tts"), FakeTts())._info()
    for key in ("asr", "tts", "handle", "intent", "wake", "mic", "snd"):
        assert key in data
    all_fields_present(data["tts"][0], TtsProgram)
    for v in data["tts"][0]["voices"]:
        all_fields_present(v, TtsVoice)
        all_fields_present(v["attribution"], type(Info.from_event(LibEvent("info", data)).tts[0].attribution))


def test_tts_error_wording_and_new_codes():
    assert wy.error_data("offline", kind="tts") == {"text": "The speech engine is offline.", "code": "offline"}
    for code in ("text_too_long", "no_vram", "engine_unavailable", "model_missing", "timeout", "busy"):
        d = wy.error_data(code, kind="tts")
        assert d["code"] == code and "transcription" not in d["text"]
    assert wy.error_data("worker said: secret", kind="tts")["code"] == "error"
    assert wy.error_data("offline") == {"text": wy.ERROR_TEXT["offline"], "code": "offline"}     # STT unchanged
