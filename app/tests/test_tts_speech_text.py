"""Supertonic S1: `tts.speech_text` and its wiring — Wyoming synthesize, /v1/audio/speech (WAV and PCM) and the
console sample read Arabic digits as words, before the text is split; English and other languages are untouched."""
import pytest
from wyoming.client import AsyncTcpClient  # noqa: F401 - keeps the wyoming import error early

from test_tts_dr1_lfm3_english import TtsWorkerFake, worker_with
from test_wyoming_tts_server import speak, synth  # noqa: F401 - the `speak` fixture
from tts_fakes import Companion, FakeTts, StCompanion, fake_supertonic, tts_app
from whisper_app.tts import TtsVoice, speech_language, speech_text, split_parts

FROM = 47900
WORDS = "الساعة السابعة وخمس وأربعون دقيقة مساءً"
DIGITS = "الساعة 19:45"
EXPECT = "الساعة السابعة وخمس وأربعون دقيقة"


@pytest.fixture
def tts_settings(settings):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = f"{FROM}-{FROM + 99}"
    return settings


# ---------------------------------------------------------------- the function
def test_speech_text_only_changes_arabic():
    assert speech_text("الساعة 9", "ar") == "الساعة التاسعة"
    assert speech_text("الساعة 9", "ar-SA") == "الساعة التاسعة"
    assert speech_text("الساعة 9", "AR") == "الساعة التاسعة"
    for lang in ("en", "en-US", "", None, "fr", 5):
        assert speech_text("الساعة 9", lang) == "الساعة 9"


def test_speech_text_without_digits_is_identical():
    text = "مرحبًا، أنا صوت مساعدك المنزلي. ضوء المطبخ مُضاء."
    assert speech_text(text, "ar") == text


def test_digits_are_words_before_splitting_so_no_part_holds_a_digit():
    parts = split_parts(speech_text("الساعة 7:45 مساءً. درجة الحرارة 23 درجة. المبلغ 245 ريالًا.", "ar"), 40)
    assert parts and not any(ch.isdigit() for p in parts for ch in p)


def test_speech_language_prefers_the_voice():
    v = TtsVoice("ar_female", "x", ("ar",), "1")
    assert speech_language(v, ("en",)) == "ar"
    assert speech_language(None, ("ar", "en")) == "ar" and speech_language(None) is None
    assert speech_language(TtsVoice("x", "x", (), "1"), ("en",)) == "en"


# ---------------------------------------------------------------- Wyoming
async def test_wyoming_arabic_listener_speaks_words(speak):
    eng = fake_supertonic()
    srv = await speak(eng)
    evs = await synth(srv.port, DIGITS)
    assert evs[-1].type == "audio-stop"
    assert [p for p, _v in eng.calls] == [EXPECT + " مساءً"]


async def test_wyoming_english_listener_is_untouched(speak):
    eng = FakeTts()
    srv = await speak(eng)
    await synth(srv.port, "The light is at 19:45 and 23 degrees.")
    assert [p for p, _v in eng.calls] == ["The light is at 19:45 and 23 degrees."]


async def test_wyoming_listener_without_language_uses_the_voice(speak):
    eng = fake_supertonic()
    srv = await speak(eng, cfg={"language": None})
    await synth(srv.port, DIGITS, "ar_female")
    assert [p for p, _v in eng.calls] == [EXPECT + " مساءً"]


# ---------------------------------------------------------------- REST
class SpyWorker(TtsWorkerFake):
    def __init__(self):
        super().__init__()
        self.texts: list[tuple[str, str]] = []

    async def tts_speak(self, text, voice, lang, seed=424242, **kw):
        self.texts.append((text, lang))
        yield b"\x01\x00" * 2400


@pytest.mark.parametrize("fmt", ["wav", "pcm"])
async def test_speech_endpoint_reads_arabic_digits_as_words(tts_settings, fmt):
    spy, comp = SpyWorker(), StCompanion()
    async with tts_app(tts_settings, companion=comp, worker=worker_with(spy)) as h:
        r = await h.client.post("/v1/audio/speech", json={"model": "supertonic", "input": DIGITS,
                                                          "response_format": fmt})
        assert r.status_code == 200
        r = await h.client.post("/openai/v1/audio/speech", json={"model": "lfm3", "input": "5 minutes 3 apples",
                                                                 "voice": "en_female", "response_format": fmt})
        assert r.status_code == 200
    assert [b["text"] for b in comp.st_bodies] == [EXPECT + " مساءً"]
    assert spy.texts == [("5 minutes 3 apples", "en")]


async def test_speech_endpoint_digits_only_input_is_not_empty(tts_settings):
    comp = StCompanion()
    async with tts_app(tts_settings, companion=comp) as h:
        r = await h.client.post("/v1/audio/speech", json={"model": "supertonic-3", "input": "٣"})
    assert r.status_code == 200 and [b["text"] for b in comp.st_bodies] == ["ثلاثة"]


async def test_sample_is_passed_through_the_arabic_normaliser(tts_settings, monkeypatch):
    import whisper_app.tts_api as api
    seen = []
    real = api.speech_text
    monkeypatch.setattr(api, "speech_text", lambda t, lang: (seen.append(lang), real(t, lang))[1])
    comp = StCompanion()
    async with tts_app(tts_settings, companion=comp) as h:
        r = await h.client.post("/api/tts/sample", json={"model": "supertonic-3"})
    assert r.status_code == 200 and seen == ["ar"]
    from whisper_app.tts import SAMPLE
    assert [b["text"] for b in comp.st_bodies] == [SAMPLE["ar"]]   # the fixed sentence has no digits: unchanged
