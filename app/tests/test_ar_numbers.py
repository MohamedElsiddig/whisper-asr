"""Supertonic S1: the Arabic number-to-words normaliser (whisper_app.ar_numbers). Pure Python, no fixtures."""
import json
import random
import re
from pathlib import Path

import pytest

from whisper_app.ar_numbers import cardinal, normalize, ordinal

SENTENCES = {s["id"]: s for s in json.loads(
    (Path(__file__).resolve().parents[2] / "qa" / "spikes" / "arabic-tts" / "sentences.json").read_text())["msa"]} \
    if (Path(__file__).resolve().parents[2] / "qa" / "spikes" / "arabic-tts" / "sentences.json").exists() else {}

# The approved plain texts (docs/plans/ARABIC-TTS-EVAL.md 3a), inlined so the golden tests also run inside the app image.
S01 = "الطقس اليوم مشمس، ودرجة الحرارة الآن ثلاث وعشرون درجة مئوية."
S04 = "تم ضبط مؤقت لمدة خمس عشرة دقيقة."
S05W = "الساعة الآن السابعة وخمس وأربعون دقيقة مساءً، ولديك موعد عند الساعة التاسعة."
S06 = "تذكير: فاتورة الكهرباء مئتان وخمسة وأربعون ريالًا، وموعد السداد يوم الخامس عشر من نوفمبر."
S10 = ("صباح الخير، اليوم الأحد، الجو غائم جزئيًا مع احتمال هطول أمطار خفيفة بعد الظهر، لذلك أغلقت نوافذ غرفة النوم "
       "وأجلت تشغيل الرشاشات في الحديقة إلى يوم الثلاثاء، وتذكر أن لديك اجتماعًا في العاشرة والنصف صباحًا.")
S10_DIGITS = S10.replace("في العاشرة والنصف صباحًا", "في 10:30 صباحًا")
NO_DIGITS = ["تم تشغيل ضوء غرفة المعيشة.", "أطفأت جميع الأضواء في الطابق العلوي.",
             "اتصل أحمد من دبي، وتركت فاطمة رسالة صوتية لخالد في الخرطوم.",
             "الباب الأمامي مقفل، ونظام الإنذار مفعّل.", "تم تشغيل قائمة Spotify على مكبر الصوت في المطبخ."]


# ---------------------------------------------------------------- the eval sentences
def test_digit_twins_equal_the_approved_plain_text_exactly():
    assert normalize("الطقس اليوم مشمس، ودرجة الحرارة الآن 23 درجة مئوية.") == S01
    assert normalize("تم ضبط مؤقت لمدة 15 دقيقة.") == S04
    assert normalize("الساعة الآن 7:45 مساءً، ولديك موعد عند الساعة 9.") == S05W
    assert normalize("تذكير: فاتورة الكهرباء 245 ريالًا، وموعد السداد يوم 15 من نوفمبر.") == S06
    assert normalize(S10_DIGITS) == S10


def test_sentences_without_digits_are_unchanged_and_idempotent():
    for text in NO_DIGITS + [S01, S04, S05W, S06, S10]:
        assert normalize(text) == text
        assert normalize(normalize(text)) == text


def test_repo_sentences_file_matches_the_inlined_plain_texts():
    if not SENTENCES:
        pytest.skip("qa/spikes is not in the app image")
    assert SENTENCES["s01"]["plain"] == S01 and SENTENCES["s04"]["plain"] == S04
    assert SENTENCES["s05w"]["plain"] == S05W and SENTENCES["s06"]["plain"] == S06
    assert SENTENCES["s10"]["plain"] == S10
    assert normalize(SENTENCES["s05"]["plain"]) == SENTENCES["s05"]["ref"]


# ---------------------------------------------------------------- cardinals
MASC = ["صفر", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة", "عشرة", "أحد عشر",
        "اثنا عشر", "ثلاثة عشر", "أربعة عشر", "خمسة عشر", "ستة عشر", "سبعة عشر", "ثمانية عشر", "تسعة عشر", "عشرون"]
FEM = ["صفر", "واحدة", "اثنتان", "ثلاث", "أربع", "خمس", "ست", "سبع", "ثماني", "تسع", "عشر", "إحدى عشرة",
       "اثنتا عشرة", "ثلاث عشرة", "أربع عشرة", "خمس عشرة", "ست عشرة", "سبع عشرة", "ثماني عشرة", "تسع عشرة", "عشرون"]


def test_cardinals_0_to_20_in_both_genders():
    assert [cardinal(i) for i in range(21)] == MASC
    assert [cardinal(i, True) for i in range(21)] == FEM


@pytest.mark.parametrize("n,masc,fem", [
    (21, "واحد وعشرون", "واحدة وعشرون"), (22, "اثنان وعشرون", "اثنتان وعشرون"),
    (23, "ثلاثة وعشرون", "ثلاث وعشرون"), (45, "خمسة وأربعون", "خمس وأربعون"),
    (99, "تسعة وتسعون", "تسع وتسعون"), (30, "ثلاثون", "ثلاثون"),
    (100, "مئة", "مئة"), (200, "مئتان", "مئتان"), (245, "مئتان وخمسة وأربعون", "مئتان وخمس وأربعون"),
    (311, "ثلاثمئة وأحد عشر", "ثلاثمئة وإحدى عشرة"), (900, "تسعمئة", "تسعمئة"),
    (1000, "ألف", "ألف"), (2000, "ألفان", "ألفان"), (3000, "ثلاثة آلاف", "ثلاثة آلاف"),
    (11000, "أحد عشر ألفًا", "أحد عشر ألفًا"), (100000, "مئة ألف", "مئة ألف"),
    (200000, "مئتا ألف", "مئتا ألف"), (2025, "ألفان وخمسة وعشرون", "ألفان وخمس وعشرون"),
    (1234, "ألف ومئتان وأربعة وثلاثون", "ألف ومئتان وأربع وثلاثون"),
    (1000000, "مليون", "مليون"), (2500000, "مليونان وخمسمئة ألف", "مليونان وخمسمئة ألف"),
    (3000000000, "ثلاثة مليارات", "ثلاثة مليارات")])
def test_cardinal_table(n, masc, fem):
    assert cardinal(n) == masc and cardinal(n, True) == fem


def test_cardinal_range_is_enforced():
    with pytest.raises(ValueError):
        cardinal(-1)
    with pytest.raises(ValueError):
        cardinal(10 ** 12)


# ---------------------------------------------------------------- ordinals
ORD_M = ["الأول", "الثاني", "الثالث", "الرابع", "الخامس", "السادس", "السابع", "الثامن", "التاسع", "العاشر",
         "الحادي عشر", "الثاني عشر", "الثالث عشر", "الرابع عشر", "الخامس عشر", "السادس عشر", "السابع عشر",
         "الثامن عشر", "التاسع عشر", "العشرون", "الحادي والعشرون", "الثاني والعشرون", "الثالث والعشرون",
         "الرابع والعشرون", "الخامس والعشرون", "السادس والعشرون", "السابع والعشرون", "الثامن والعشرون",
         "التاسع والعشرون", "الثلاثون", "الحادي والثلاثون"]
ORD_F = ["الأولى", "الثانية", "الثالثة", "الرابعة", "الخامسة", "السادسة", "السابعة", "الثامنة", "التاسعة", "العاشرة",
         "الحادية عشرة", "الثانية عشرة", "الثالثة عشرة", "الرابعة عشرة", "الخامسة عشرة", "السادسة عشرة",
         "السابعة عشرة", "الثامنة عشرة", "التاسعة عشرة", "العشرون", "الحادية والعشرون", "الثانية والعشرون",
         "الثالثة والعشرون", "الرابعة والعشرون", "الخامسة والعشرون", "السادسة والعشرون", "السابعة والعشرون",
         "الثامنة والعشرون", "التاسعة والعشرون", "الثلاثون", "الحادية والثلاثون"]


def test_ordinals_1_to_31_in_both_genders():
    assert [ordinal(i) for i in range(1, 32)] == ORD_M
    assert [ordinal(i, True) for i in range(1, 32)] == ORD_F


def test_ordinal_range_is_enforced():
    for bad in (0, 100):
        with pytest.raises(ValueError):
            ordinal(bad)


# ---------------------------------------------------------------- digits
def test_arabic_indic_and_persian_digits_fold():
    assert normalize("٧:٤٥") == "السابعة وخمس وأربعون دقيقة صباحًا"
    assert normalize("۲۳ درجة") == "ثلاث وعشرون درجة"
    assert normalize("٣٫٥") == "ثلاثة ونصف"
    assert normalize("٢٬٥٠٠") == "ألفان وخمسمئة"
    assert normalize("٥٠٪") == "خمسون بالمئة"


@pytest.mark.parametrize("text,expected", [
    ("3 أيام", "ثلاثة أيام"), ("3 ساعات", "ثلاث ساعات"), ("12 ساعة", "اثنتا عشرة ساعة"),
    ("12 يومًا", "اثنا عشر يومًا"), ("5 رسائل", "خمس رسائل"), ("5 ملفات", "خمسة ملفات"),
    ("1 ساعة", "ساعة واحدة"), ("2 ساعة", "ساعتان"), ("1 يوم", "يوم واحد"), ("2 يوم", "يومان"),
    ("2 من الأطفال", "اثنان من الأطفال"), ("21 غرفة", "واحدة وعشرون غرفة"), ("0", "صفر")])
def test_gender_follows_the_next_noun(text, expected):
    assert normalize(text) == expected


def test_a_year_takes_the_gender_of_aam_or_sana():
    assert normalize("عام 2025") == "عام ألفان وخمسة وعشرون"
    assert normalize("سنة 2025") == "سنة ألفان وخمس وعشرون"
    assert normalize("في عام 1999 وسنة 2025") == "في عام ألف وتسعمئة وتسعة وتسعون وسنة ألفان وخمس وعشرون"


@pytest.mark.parametrize("text,expected", [
    ("3.5", "ثلاثة ونصف"), ("0.5", "نصف"), ("3.14", "ثلاثة فاصلة واحد أربعة"), ("0.25", "صفر فاصلة اثنان خمسة"),
    ("12345", "واحد اثنان ثلاثة أربعة خمسة"), ("007", "صفر صفر سبعة"), ("0501234567",
     "صفر خمسة صفر واحد اثنان ثلاثة أربعة خمسة ستة سبعة"),
    ("1,234,567", "مليون ومئتان وأربعة وثلاثون ألفًا وخمسمئة وسبعة وستون"), ("-5", "سالب خمسة"),
    ("درجة -3", "درجة سالب ثلاثة"), ("5-10", "خمسة-عشرة"), ("5 - 10", "خمسة - عشرة"), ("50%", "خمسون بالمئة"),
    ("2.5%", "اثنان فاصلة خمسة بالمئة"), ("12.5%", "اثنا عشر فاصلة خمسة بالمئة"),
    ("0.5%", "صفر فاصلة خمسة بالمئة"), ("2.5 ساعة", "ساعتان ونصف"),
    ("12.5 ريال", "اثنا عشر ريالًا ونصف"), ("12.5 ساعة", "اثنتا عشرة ساعة ونصف")])
def test_decimals_long_strings_negatives_percent(text, expected):
    assert normalize(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("23°C", "ثلاث وعشرون درجة مئوية"), ("23 °C", "ثلاث وعشرون درجة مئوية"), ("5°", "خمس درجات"),
    ("-5°C", "سالب خمس درجات مئوية"), ("1°C", "درجة مئوية واحدة"), ("2°C", "درجتان مئويتان"),
    ("75°F", "خمس وسبعون درجة فهرنهايت")])
def test_degrees(text, expected):
    assert normalize(text) == expected


# ---------------------------------------------------------------- times
@pytest.mark.parametrize("text,expected", [
    ("19:45", "السابعة وخمس وأربعون دقيقة مساءً"), ("7:45 مساءً", "السابعة وخمس وأربعون دقيقة مساءً"),
    ("7:45 م", "السابعة وخمس وأربعون دقيقة مساءً"), ("7:45 PM", "السابعة وخمس وأربعون دقيقة مساءً"),
    ("7:45 p.m.", "السابعة وخمس وأربعون دقيقة مساءً"), ("9:00 ص", "التاسعة صباحًا"),
    ("9:00 AM", "التاسعة صباحًا"), ("9:00 صباحا", "التاسعة صباحًا"), ("9:00", "التاسعة صباحًا"),
    ("10:15", "العاشرة والربع صباحًا"), ("10:30", "العاشرة والنصف صباحًا"), ("19:15", "السابعة والربع مساءً"),
    ("12:00", "الثانية عشرة ظهرًا"), ("0:30", "الثانية عشرة والنصف بعد منتصف الليل"), ("00:00", "الثانية عشرة بعد منتصف الليل"),
    ("23:59", "الحادية عشرة وتسع وخمسون دقيقة مساءً"), ("8:01", "الثامنة ودقيقة واحدة صباحًا"),
    ("8:02", "الثامنة ودقيقتان صباحًا"), ("8:05", "الثامنة وخمس دقائق صباحًا"),
    ("8:11", "الثامنة وإحدى عشرة دقيقة صباحًا"), ("07:05", "السابعة وخمس دقائق صباحًا"),
    ("0:15", "الثانية عشرة والربع بعد منتصف الليل"), ("00:00 ص", "الثانية عشرة صباحًا"),
    ("0:05", "الثانية عشرة وخمس دقائق بعد منتصف الليل"),
    ("8:05:30", "الثامنة وخمس دقائق وثلاثون ثانية صباحًا"), ("8:05:03 م", "الثامنة وخمس دقائق وثلاث ثوانٍ مساءً"),
    ("9 PM", "التاسعة مساءً"), ("الساعة 9", "الساعة التاسعة"), ("الساعة 12", "الساعة الثانية عشرة"),
    ("الساعة 19", "الساعة السابعة مساءً"), ("الساعة 7:45", "الساعة السابعة وخمس وأربعون دقيقة صباحًا")])
def test_times(text, expected):
    assert normalize(text) == expected


def test_a_period_word_is_never_duplicated():
    out = normalize("الساعة 19:45 مساءً.")
    assert out.count("مساءً") == 1 and out == "الساعة السابعة وخمس وأربعون دقيقة مساءً."
    assert normalize("19:45") .count("مساءً") == 1


def test_invalid_times_are_not_rewritten_as_times():
    assert "ودقيقة" not in normalize("25:61")
    assert normalize("الساعة 0") == "الساعة الثانية عشرة بعد منتصف الليل"


# ---------------------------------------------------------------- dates
@pytest.mark.parametrize("text,expected", [
    ("15 نوفمبر", "الخامس عشر من نوفمبر"), ("يوم 15 من نوفمبر", "يوم الخامس عشر من نوفمبر"),
    ("1 يناير", "الأول من يناير"), ("21 مارس", "الحادي والعشرون من مارس"),
    ("2025-11-15", "الخامس عشر من نوفمبر ألفان وخمسة وعشرون"),
    ("15/11/2025", "الخامس عشر من نوفمبر ألفان وخمسة وعشرون"),
    ("15-11-2025", "الخامس عشر من نوفمبر ألفان وخمسة وعشرون"),
    ("1.2.2024", "الأول من فبراير ألفان وأربعة وعشرون"),
    ("٢٠٢٥-١١-١٥", "الخامس عشر من نوفمبر ألفان وخمسة وعشرون"),
    ("15 نوفمبر 2025", "الخامس عشر من نوفمبر ألفان وخمسة وعشرون"),
    ("5 كانون الثاني", "الخامس من كانون الثاني")])
def test_dates(text, expected):
    assert normalize(text) == expected


def test_impossible_dates_are_not_turned_into_ordinals():
    assert "الخامس" not in normalize("31/02/2025")
    assert "من" not in normalize("45 نوفمبر")


# ---------------------------------------------------------------- money
@pytest.mark.parametrize("text,expected", [
    ("1 SAR", "ريال واحد"), ("2 SAR", "ريالان"), ("5 SAR", "خمسة ريالات"), ("15 SAR", "خمسة عشر ريالًا"),
    ("100 SAR", "مئة ريال"), ("245 ر.س", "مئتان وخمسة وأربعون ريالًا"), ("SAR 50", "خمسون ريالًا"),
    ("12.50 SAR", "اثنا عشر ريالًا وخمسون هللة"), ("0.75 SAR", "خمس وسبعون هللة"),
    ("3 AED", "ثلاثة دراهم"), ("20 د.إ", "عشرون درهمًا"), ("5.25 AED", "خمسة دراهم وخمسة وعشرون فلسًا"),
    ("$5", "خمسة دولارات"), ("5$", "خمسة دولارات"), ("10 USD", "عشرة دولارات"), ("1 USD", "دولار واحد"),
    ("2 USD", "دولاران"), ("11 USD", "أحد عشر دولارًا"), ("€10", "عشرة يورو"), ("2 EUR", "اثنان يورو"),
    ("50 SDG", "خمسون جنيهًا سودانيًا"), ("3 EGP", "ثلاثة جنيهات مصرية"), ("1 EGP", "جنيه مصري واحد"),
    ("2 EGP", "جنيهان مصريان"), ("2 KWD", "ديناران كويتيان"), ("3 KWD", "ثلاثة دنانير كويتية"),
    ("1.500 KWD", "دينار كويتي واحد وخمسمئة فلس"), ("1,250 SAR", "ألف ومئتان وخمسون ريالًا"),
    ("0 SAR", "صفر ريال"), ("5.5 SAR", "خمسة ريالات وخمسون هللة")])
def test_money(text, expected):
    assert normalize(text) == expected


def test_money_with_too_many_decimals_is_left_alone():
    assert normalize("1.234 SAR") == "1.234 SAR"


def test_existing_money_noun_is_kept_and_only_the_number_changes():
    assert normalize("245 ريالًا") == "مئتان وخمسة وأربعون ريالًا"
    assert normalize("5 دنانير") == "خمسة دنانير"
    assert normalize("3 جنيه") == "ثلاثة جنيه"


# ---------------------------------------------------------------- left alone
@pytest.mark.parametrize("text", [
    "تم تشغيل قائمة Spotify.", "iPhone 15 جديد", "A4", "3D", "4K", "Wi-Fi6", "192.168.1.1", "v1.2.3", "5 minutes",
    "Play track 3", "COVID19", "x2"])
def test_latin_tokens_and_english_are_left_alone(text):
    assert normalize(text) == text


def test_non_text_is_returned_as_is():
    for v in (None, 5, b"x", ""):
        assert normalize(v) == v


def test_english_via_speech_text_is_untouched():
    from whisper_app.tts import speech_text
    text = "The temperature is 23 degrees at 7:45 PM."
    assert speech_text(text, "en") == text and speech_text(text, None) == text


# ---------------------------------------------------------------- never raises
def test_fuzz_never_raises():
    rnd = random.Random(7)
    alphabet = list("0123456789٠١٢٣٤٥٦٧٨٩۰۱۲۳:./-,٫٬%°$€£ ABabc") + ["ر.س", "د.إ", "مساءً", "ص", "م", "SAR", "AM",
                                                                       "الساعة ", "نوفمبر", "عام ", "ريال", "\n"]
    for _ in range(3000):
        text = "".join(rnd.choice(alphabet) for _ in range(rnd.randint(0, 40)))
        out = normalize(text)
        assert isinstance(out, str)
    for text in ["9" * 40, "0" * 30, "1/1/9999", "99:99:99", "-" * 5 + "1", "$" * 50, "1" + ",000" * 6,
                 "٩" * 500 + " ريال", "5" * 13 + "." + "5" * 13]:
        assert isinstance(normalize(text), str)


def test_an_internal_error_returns_the_input(monkeypatch):
    import whisper_app.ar_numbers as ar

    def boom(*_a, **_k):
        raise RuntimeError("boom")
    monkeypatch.setattr(ar, "_fold", boom)
    assert normalize("الساعة 9") == "الساعة 9"


def test_normalize_never_logs_the_text(caplog):
    with caplog.at_level("DEBUG"):
        normalize("zebra-sentinel 245 ريالًا")
    assert "zebra-sentinel" not in caplog.text


# ---------------------------------------------------------------- review/QA fixes (1 Nov)
@pytest.mark.parametrize("text,expected", [
    ("الساعة 13", "الساعة الأولى ظهرًا"), ("الساعة 15", "الساعة الثالثة ظهرًا"),
    ("الساعة 16", "الساعة الرابعة مساءً"), ("الساعة 23", "الساعة الحادية عشرة مساءً"),
    ("الساعة 24", "الساعة الثانية عشرة بعد منتصف الليل"),
    ("الساعة 0", "الساعة الثانية عشرة بعد منتصف الليل"),
    ("الساعة 9", "الساعة التاسعة")])
def test_saa_hours_over_12_get_the_period_word(text, expected):
    assert normalize(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("2 ساعات", "ساعتان"), ("2 أيام", "يومان"), ("2 رسائل", "رسالتان"), ("2 كتب", "كتابان"),
    ("2 أشخاص", "شخصان"), ("2 من الأطفال", "اثنان من الأطفال"), ("2 بنات", "اثنان بنات"),
    ("200 ألف", "مئتا ألف"), ("200 مليون", "مئتا مليون"),
    ("21 يوم", "واحد وعشرون يومًا"), ("99 شهر", "تسعة وتسعون شهرًا"), ("21 يومًا", "واحد وعشرون يومًا"),
    ("15 دقيقة", "خمس عشرة دقيقة"),
    ("101 يوم", "مئة ويوم واحد"), ("102 يوم", "مئة ويومان"), ("101 ساعة", "مئة وساعة واحدة"),
    ("2001 يوم", "ألفان ويوم واحد"), ("103 أيام", "مئة وثلاثة أيام"),
    ("2.5 ساعة", "ساعتان ونصف"), ("1.5 ريال", "ريال ونصف"), ("0.5 ساعة", "نصف ساعة"),
    ("3.5 ساعات", "ثلاث ساعات ونصف"), ("1.5 ساعات", "ساعة ونصف"), ("3.5 من", "ثلاثة ونصف من")])
def test_counts_before_nouns(text, expected):
    assert normalize(text) == expected


def test_no_quadratic_slicing_on_long_text():
    import time
    text = ("كلمة " * 4000) + " ".join(str(i) for i in range(2000))
    t0 = time.monotonic()
    normalize(text)
    assert time.monotonic() - t0 < 2.0


def test_a_far_latin_word_does_not_block_a_number():
    assert normalize("Spotify " + "ا" * 60 + " 5") == "Spotify " + "ا" * 60 + " خمسة"
    assert normalize("عام 2025") == "عام ألفان وخمسة وعشرون"


@pytest.mark.parametrize("text,expected", [
    ("2025م", "ألفان وخمسة وعشرون م"), ("3ساعات", "ثلاث ساعات"), ("2025 م", "ألفان وخمسة وعشرون م"),
    ("5كتب", "خمسة كتب"), ("3متر", "ثلاثة متر")])
def test_a_glued_suffix_keeps_a_space(text, expected):
    assert normalize(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("10000 ريال", "عشرة آلاف ريال"), ("12000 خطوة", "اثنا عشر ألف خطوة"),
    ("12345", "واحد اثنان ثلاثة أربعة خمسة"), ("12345 تقرير", "واحد اثنان ثلاثة أربعة خمسة تقرير"),
    ("007 ريال", "صفر صفر سبعة ريال")])
def test_long_numbers_before_counted_nouns_are_cardinals(text, expected):
    assert normalize(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("055 123 4567", "صفر خمسة خمسة واحد اثنان ثلاثة أربعة خمسة ستة سبعة"),
    ("+249 912 345 678", "زائد اثنان أربعة تسعة تسعة واحد اثنان ثلاثة أربعة خمسة ستة سبعة ثمانية"),
    ("+249912345678", "زائد اثنان أربعة تسعة تسعة واحد اثنان ثلاثة أربعة خمسة ستة سبعة ثمانية"),
    ("0501-234-567", "صفر خمسة صفر واحد اثنان ثلاثة أربعة خمسة ستة سبعة")])
def test_spaced_phone_numbers_are_read_digit_by_digit(text, expected):
    assert normalize(text) == expected


def test_a_phone_does_not_swallow_a_date_or_small_counts():
    assert normalize("05 من 10") == "صفر خمسة من عشرة"      # leading zero: digit by digit
    assert normalize("15/11/2025").startswith("الخامس عشر من نوفمبر")


@pytest.mark.parametrize("text", [
    "192.168.1.1:8080", "http://10.0.0.1:9000/x", "HTTP/2", "الخادم HTTP/2 يعمل", "25:00", "12:60", "7:99 م",
    "localhost:8010"])
def test_ports_slash_tokens_and_invalid_times_are_left_alone(text):
    assert normalize(text) == text


def test_percent_sign_before_the_digits():
    assert normalize("٪٥٠") == "خمسون بالمئة" and normalize("٪50") == "خمسون بالمئة"


@pytest.mark.parametrize("text,expected", [
    ("12000 خطوة", "اثنا عشر ألف خطوة"), ("11000 ريال", "أحد عشر ألف ريال"),
    ("25000 دولار", "خمسة وعشرون ألف دولار"), ("3000000 دولار", "ثلاثة ملايين دولار"),
    ("12000000 ريال", "اثنا عشر مليون ريال"), ("12000 SAR", "اثنا عشر ألف ريال"),
    ("12000", "واحد اثنان صفر صفر صفر"),
    ("12,000", "اثنا عشر ألفًا"), ("12,000 من الناس", "اثنا عشر ألفًا من الناس"),
    ("12,500 ريال", "اثنا عشر ألفًا وخمسمئة ريال")])
def test_scale_word_is_construct_before_a_counted_noun(text, expected):
    assert normalize(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("1 000 ريال", "ألف ريال"), ("10 000", "عشرة آلاف"),
    ("12 345 678", "اثنا عشر مليونًا وثلاثمئة وخمسة وأربعون ألفًا وستمئة وثمانية وسبعون"),
    ("055 123 4567", "صفر خمسة خمسة واحد اثنان ثلاثة أربعة خمسة ستة سبعة"),
    ("1 00 ريال", "واحد صفر صفر ريال"), ("1 000 000 000", "مليار"), ("5 000 000 000 ريال", "خمسة مليارات ريال"),
    ("-1 000", "سالب ألف"), ("5 000 minutes", "5,000 minutes")])
def test_space_grouped_thousands(text, expected):
    assert normalize(text) == expected
