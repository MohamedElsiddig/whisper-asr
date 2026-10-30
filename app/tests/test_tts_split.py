"""Stage MT: tts.py — part splitting (English + Arabic punctuation), voice resolution, the WAV wrapper."""
import io
import struct
import wave

import pytest

from whisper_app import tts
from whisper_app.tts import SAMPLE, TtsVoice, max_chars, resolve_voice, split_parts, wav_bytes

V = [TtsVoice("af_heart", "American English — female", ("en",), "1.2", default=True),
     TtsVoice("am_puck", "American English — male", ("en",), "1.2")]


def test_short_text_is_one_part():
    assert split_parts("Hello there. The kitchen light is on.", 350) == ["Hello there. The kitchen light is on."]


def test_sentences_are_packed_up_to_the_cap():
    text = "One two three. Four five six! Seven eight nine? Ten eleven."
    parts = split_parts(text, 30)
    assert parts == ["One two three. Four five six!", "Seven eight nine? Ten eleven."]
    assert " ".join(parts).split() == text.split()


@pytest.mark.parametrize("end", [".", "!", "?", "…", "؟", "\n"])
def test_every_sentence_end_splits(end):
    a, b = "a" * 20, "b" * 20
    assert split_parts(f"{a}{end}{b}", 25) == [f"{a}{end}".strip(), b]


def test_arabic_sentences_and_commas():
    text = "مرحبًا، أنا صوت مساعدك المنزلي. ضوء المطبخ مُضاء؟ " + "كلمة، " * 20
    parts = split_parts(text, 40)
    assert parts and all(0 < len(p) <= 40 for p in parts)
    assert parts[0].startswith("مرحبًا")
    assert " ".join(parts).split() == text.split()


def test_long_sentence_splits_at_commas_then_spaces():
    clause = "word " * 10                                    # 50 chars
    text = f"{clause.strip()}, {clause.strip()}, {clause.strip()}."
    parts = split_parts(text, 60)
    assert all(len(p) <= 60 for p in parts) and len(parts) >= 3
    no_comma = ("x" * 9 + " ") * 30                          # 300 chars, no punctuation
    parts = split_parts(no_comma, 50)
    assert all(len(p) <= 50 for p in parts) and " ".join(parts).split() == no_comma.split()


def test_a_word_longer_than_the_cap_is_cut():
    parts = split_parts("y" * 120, 50)
    assert parts == ["y" * 50, "y" * 50, "y" * 20]


@pytest.mark.parametrize("text", ["", "   ", "\n\n", "...", " . ! ? "])
def test_never_empty_parts(text):
    parts = split_parts(text, 50)
    assert all(p.strip() for p in parts)
    assert parts == [] or all(len(p) <= 50 for p in parts)


def test_part_cap():
    text = "Short sentence here. " * 40                     # exactly 40 parts of 25: allowed
    assert len(split_parts(text, 25)) == 40
    with pytest.raises(tts.EngineError):                    # more than the cap: refused, never cut (N3)
        split_parts(text, 25, max_parts=5)


def test_bad_cap():
    with pytest.raises(ValueError):
        split_parts("x", 0)


def test_resolve_voice():
    assert resolve_voice("am_puck", V, "af_heart") == ("am_puck", "ha")
    assert resolve_voice(None, V, "am_puck") == ("am_puck", "default")
    assert resolve_voice("", V, "am_puck") == ("am_puck", "default")
    assert resolve_voice("alloy", V, "am_puck") == ("am_puck", "unknown")
    assert resolve_voice(None, V, None) == ("af_heart", "default")           # the engine's default
    assert resolve_voice(None, V, "gone") == ("af_heart", "default")
    assert resolve_voice(7, V, "am_puck") == ("am_puck", "default")


def test_wav_bytes_header():
    pcm = b"\x01\x00\x02\x00" * 1000 + b"\x09"              # a trailing half sample is dropped
    data = wav_bytes(pcm)
    assert data[:4] == b"RIFF" and data[8:16] == b"WAVEfmt " and len(data) == 44 + 4000
    assert struct.unpack("<I", data[4:8])[0] == 36 + 4000
    with wave.open(io.BytesIO(data)) as w:
        assert (w.getframerate(), w.getsampwidth(), w.getnchannels(), w.getnframes()) == (24000, 2, 1, 2000)


def test_sample_sentences_are_the_owner_defaults():
    assert SAMPLE["en"] == "Hello, I'm your Home Assistant voice. The kitchen light is on."
    assert SAMPLE["ar"] == "مرحبًا، أنا صوت مساعدك المنزلي. ضوء المطبخ مُضاء."


@pytest.mark.parametrize("value,expected", [(None, 5000), ("1200", 1200), ("0", 5000), ("x", 5000), ("-3", 5000)])
def test_max_chars_env(monkeypatch, value, expected):
    if value is None:
        monkeypatch.delenv("TTS_MAX_CHARS", raising=False)
    else:
        monkeypatch.setenv("TTS_MAX_CHARS", value)
    assert max_chars() == expected
    assert tts.DEFAULT_MAX_CHARS == 5000
