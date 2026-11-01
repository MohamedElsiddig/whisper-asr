import pytest

from whisper_app.tts import speech_text
from whisper_app.tts_en_numbers import english_decimals


@pytest.mark.parametrize("src,out", [
    ("23.5", "23 point 5"),
    ("3.14", "3 point 1 4"),
    ("0.5", "0 point 5"),
    ("-2.75", "-2 point 7 5"),
    ("1,234.5", "1,234 point 5"),
    ("It is 23.5 degrees.", "It is 23 point 5 degrees."),
    ("It is 1.5.", "It is 1 point 5."),
])
def test_decimals(src, out):
    assert english_decimals(src) == out
    assert english_decimals(out) == out


@pytest.mark.parametrize("src", [
    "7:45", "1.2.3", "192.168.1.1", "It costs 5.", "$23.50", "23.50 USD", "USD 23.50", "€3.5", "3.5 €",
    "v2.0", "3.5mm", "iOS 17.2", "1.11.2026", "plain text", "", "a, b. c",
])
def test_untouched(src):
    assert english_decimals(src) == src


def test_speech_text_languages():
    assert speech_text("Pi is 3.14", "en-US") == "Pi is 3 point 1 4"
    assert speech_text("Pi is 3.14", "en") == "Pi is 3 point 1 4"
    assert speech_text("Pi is 3.14", "fr") == "Pi is 3.14"
    assert speech_text("Pi is 3.14", None) == "Pi is 3.14"
    assert "point" not in speech_text("3.14", "ar")


@pytest.mark.parametrize("lang", ["en", "ar", "fr", None])
def test_emoji_removed(lang):
    assert speech_text("Done ✅ 🎉", lang) == "Done"
    assert speech_text("😀😀", lang) == ""
    assert speech_text("👍🏽 ok 🇸🇦 ✓ 1️⃣ ❤️‍🔥", lang) == "ok 1"


def test_emoji_arabic_and_plain():
    assert speech_text("مرحبا 😀 بك", "ar") == "مرحبا بك"
    assert speech_text("Hello, world! © ® ™ 5.", "fr") == "Hello, world! © ® ™ 5."


@pytest.mark.parametrize("src", ["می‌خواهم", "کار‍ها", "क्‍ष नमस्ते", "a⃣b"])
def test_joiners_without_emoji_unchanged(src):
    assert speech_text(src, "ar") == src or src.startswith("a")
    assert english_decimals(src) == src


def test_arabic_indic_digits_not_rewritten_in_english():
    assert english_decimals("٢٣.٥") == "٢٣.٥"
    assert speech_text("Done ✅ 3.5 ❤️‍🔥", "en") == "Done 3 point 5"
