"""Arabic numbers to words for text-to-speech (Supertonic stage S1, docs/plans/ARABIC-TTS-EVAL.md section 7).

`normalize(text)` rewrites the digits in an Arabic text into formal MSA words before the text is split and spoken:
cardinals with gender agreement, 24-hour times as 12-hour plus the period word, dates, money (the noun follows the
count), %, degrees, negatives and decimals. Pure Python, table-driven, no dependency (num2words' Arabic is wrong: no
feminine forms, one noun for every currency).

Decisions (the ambiguous bits of Arabic grammar):
- the counted noun's gender picks the cardinal form (3-10 take the opposite-looking form: ثلاثة رجال, ثلاث نساء); the
  noun comes from a small lexicon, else a trailing ة means feminine, else masculine;
- 1 and 2 before a known noun reorder to noun + number (ساعة واحدة, ساعتان); unknown nouns keep the plain word;
- a year or other number after عام/سنة takes that noun's gender;
- no marker: 12:xx reads ظهرًا, 13-15 ظهرًا, 16-23 مساءً, 0:xx (and "الساعة 0/24") بعد منتصف الليل; an H:MM time
  with hour 1-11 reads صباحًا; a bare "الساعة N" gets no period word for 1-12; an explicit marker always wins;
- decimals other than .5 are read digit by digit after فاصلة; in a percentage every decimal (even .5) uses فاصلة;
- space-grouped thousands in exact 3-digit groups ("10 000", "12 345 678") read as one number;
- a number next to a Latin word (iPhone 15, 5 minutes) or inside a Latin token (A4, 3D, 192.168.1.1) is left alone.

Never raises (returns the input unchanged on any internal error) and never logs text.
"""
import calendar
import re

# ---------------------------------------------------------------- tables
_UNITS_M = ["", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة", "عشرة"]
_UNITS_F = ["", "واحدة", "اثنتان", "ثلاث", "أربع", "خمس", "ست", "سبع", "ثماني", "تسع", "عشر"]
_TENS = {2: "عشرون", 3: "ثلاثون", 4: "أربعون", 5: "خمسون", 6: "ستون", 7: "سبعون", 8: "ثمانون", 9: "تسعون"}
_HUNDREDS = {1: "مئة", 2: "مئتان", 3: "ثلاثمئة", 4: "أربعمئة", 5: "خمسمئة", 6: "ستمئة", 7: "سبعمئة",
             8: "ثمانمئة", 9: "تسعمئة"}
_DIGIT_WORDS = ["صفر", "واحد", "اثنان", "ثلاثة", "أربعة", "خمسة", "ستة", "سبعة", "ثمانية", "تسعة"]
# scale -> (singular, dual, plural 3-10, accusative 11-99)
_SCALES = [(10 ** 9, ("مليار", "ملياران", "مليارات", "مليارًا")),
           (10 ** 6, ("مليون", "مليونان", "ملايين", "مليونًا")),
           (10 ** 3, ("ألف", "ألفان", "آلاف", "ألفًا"))]
MAX_VALUE = 10 ** 12 - 1

_ORD_M = ["", "الأول", "الثاني", "الثالث", "الرابع", "الخامس", "السادس", "السابع", "الثامن", "التاسع", "العاشر"]
_ORD_F = ["", "الأولى", "الثانية", "الثالثة", "الرابعة", "الخامسة", "السادسة", "السابعة", "الثامنة", "التاسعة",
          "العاشرة"]
_ORD_TENS = {2: "العشرون", 3: "الثلاثون", 4: "الأربعون", 5: "الخمسون", 6: "الستون", 7: "السبعون",
             8: "الثمانون", 9: "التسعون"}

_MONTHS = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر",
           "ديسمبر"]
_MONTH_NAMES = _MONTHS + ["ابريل", "اغسطس", "اكتوبر", "كانون الثاني", "كانون الأول", "تشرين الأول",
                          "تشرين الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب", "أيلول",
                          "محرم", "رمضان", "شعبان", "رجب", "شوال"]

# Gender lexicon for the noun after a number (diacritics and a tanween alef are ignored when looking up).
_FEM = set("""ساعة ساعات دقيقة دقائق ثانية ثوان سنة سنوات مرة مرات درجة درجات رسالة رسائل غرفة غرف نافذة نوافذ
صفحة صفحات بطاقة بطاقات أغنية أغاني أغنيات سيارة سيارات محاولة محاولات خطوة خطوات قطعة قطع عملية عمليات
مهمة مهام كاميرا كاميرات شاشة شاشات لمبة لمبات طاولة كرسي صورة صور مكالمة مكالمات رحلة رحلات وجبة وجبات
كأس كؤوس عين عيون يد أيدي فاتورة فواتير هللة هللات""".split())
_MASC = set("""ريال ريالات دينار دنانير درهم دراهم دولار دولارات جنيه جنيهات يورو يوم أيام أسبوع أسابيع شهر أشهر
شهور عام أعوام كيلو كيلومتر متر لتر غرام كيلوغرام جهاز أجهزة ضوء أضواء باب أبواب مصباح مصابيح شخص أشخاص رجل
رجال طالب طلاب كتاب كتب ملف ملفات تنبيه تنبيهات تذكير تذكيرات موعد مواعيد اجتماع اجتماعات قرش قروش فلس فلوس
سنت سنتات تطبيق تطبيقات مستخدم مستخدمين""".split())
# Nouns that get "noun + واحد" for 1 and the dual for 2 (regular dual: ة -> تان, else + ان).
_DUALABLE = set("""ساعة دقيقة ثانية يوم أسبوع شهر سنة عام درجة مرة ريال دينار درهم دولار جنيه كيلو متر لتر غرام
غرفة نافذة رسالة صفحة بطاقة أغنية محاولة خطوة قطعة كيلومتر كيلوغرام جهاز ضوء باب مصباح شخص رجل طالب كتاب ملف
تنبيه موعد اجتماع سيارة صورة مكالمة رحلة وجبة فاتورة شاشة""".split())

_HARAKAT = re.compile(r"[ً-ٰٟـ]")


def _key(word: str) -> str:
    return _HARAKAT.sub("", word)


# ---------------------------------------------------------------- cardinals
def _below_hundred(r: int, fem: bool) -> str:
    units = _UNITS_F if fem else _UNITS_M
    if r == 0:
        return ""
    if r <= 10:
        return units[r]
    if r == 11:
        return "إحدى عشرة" if fem else "أحد عشر"
    if r == 12:
        return "اثنتا عشرة" if fem else "اثنا عشر"
    if r <= 19:
        return f"{units[r - 10]} عشرة" if fem else f"{units[r - 10]} عشر"
    tens, unit = divmod(r, 10)
    return _TENS[tens] if unit == 0 else f"{units[unit]} و{_TENS[tens]}"


def _below_thousand(n: int, fem: bool) -> str:
    hundreds, rest = divmod(n, 100)
    parts = []
    if hundreds:
        parts.append(_HUNDREDS[hundreds])
    if rest:
        parts.append(_below_hundred(rest, fem))
    return " و".join(parts)


def _scale_form(count: int, names) -> str:
    """`count` (1..999) of a scale word: ألف, ألفان, ثلاثة آلاف, أحد عشر ألفًا, مئة ألف, مئتا ألف."""
    if count == 1:
        return names[0]
    if count == 2:
        return names[1]
    r = count % 100
    words = _below_thousand(count, False)
    if count == 200:
        words = "مئتا"
    if 3 <= r <= 10:
        return f"{words} {names[2]}"
    if 11 <= r <= 99:
        return f"{words} {names[3]}"
    return f"{words} {names[0]}"


def cardinal(n: int, fem: bool = False) -> str:
    """Formal MSA cardinal of 0..999 999 999 999; `fem` for a feminine counted noun."""
    if n < 0 or n > MAX_VALUE:
        raise ValueError("out of range")
    if n == 0:
        return "صفر"
    parts = []
    for size, names in _SCALES:
        count, n = divmod(n, size)
        if count:
            parts.append(_scale_form(count, names))
    if n:
        parts.append(_below_thousand(n, fem))
    return " و".join(parts)


_TAMYIZ = ("ألفًا", "مليونًا", "مليارًا")


def _construct(words: str) -> str:
    """A number ending in a scale word, before a counted noun: the scale takes the construct, no tanween
    (اثنا عشر ألف خطوة); standalone it keeps the accusative (اثنا عشر ألفًا)."""
    for t in _TAMYIZ:
        if words.endswith(" " + t):
            return words[:-2]
    return words


def ordinal(n: int, fem: bool = False) -> str:
    """Ordinal 1..99 (dates use 1-31, hours 1-12): الخامس عشر / الخامسة عشرة, الحادي والعشرون."""
    if not 1 <= n <= 99:
        raise ValueError("out of range")
    base = _ORD_F if fem else _ORD_M
    if n <= 10:
        return base[n]
    if n == 11:
        return "الحادية عشرة" if fem else "الحادي عشر"
    if n == 12:
        return "الثانية عشرة" if fem else "الثاني عشر"
    if n <= 19:
        return f"{base[n - 10]} عشرة" if fem else f"{base[n - 10]} عشر"
    tens, unit = divmod(n, 10)
    if unit == 0:
        return _ORD_TENS[tens]
    first = "الحادية" if (fem and unit == 1) else "الحادي" if unit == 1 else base[unit]
    return f"{first} و{_ORD_TENS[tens]}"


def _digits_words(s: str) -> str:
    return " ".join(_DIGIT_WORDS[int(c)] for c in s)


# ---------------------------------------------------------------- counted nouns (money, degrees, minutes)
class _Unit:
    """A counted noun: forms for 1/100s (one), 2, 3-10, 11-99, optional adjective forms, and its gender."""

    def __init__(self, forms, fem=False, adj=None):
        self.one, self.two, self.few, self.many = forms
        self.fem = fem
        self.adj = adj or ("", "", "", "")


def _nisba(stem: str):
    return (stem, stem + "ان", stem + "ة", stem + "ًا")


def _render(n: int, u: _Unit) -> str:
    """`n` of `u` with the noun form the count asks for (ريال واحد, ريالان, ثلاثة ريالات, أحد عشر ريالًا, مئة ريال)."""
    def noun(form, adj):
        return f"{form} {adj}" if adj else form

    if n == 1:
        return f"{noun(u.one, u.adj[0])} {'واحدة' if u.fem else 'واحد'}"
    if n == 2 and u.two != u.one:
        return noun(u.two, u.adj[1])
    r = n % 100
    if 3 <= r <= 10:
        tail = noun(u.few, u.adj[2])
    elif 11 <= r <= 99:
        tail = noun(u.many, u.adj[3])
    else:
        tail = noun(u.one, u.adj[0])
    return f"{_construct(cardinal(n, u.fem))} {tail}"


_MINUTE = _Unit(("دقيقة", "دقيقتان", "دقائق", "دقيقة"), fem=True)
_SECOND = _Unit(("ثانية", "ثانيتان", "ثوانٍ", "ثانية"), fem=True)
_DEG_C = _Unit(("درجة", "درجتان", "درجات", "درجة"), fem=True, adj=("مئوية", "مئويتان", "مئوية", "مئوية"))
_DEG_F = _Unit(("درجة", "درجتان", "درجات", "درجة"), fem=True,
               adj=("فهرنهايت", "فهرنهايت", "فهرنهايت", "فهرنهايت"))
_DEG = _Unit(("درجة", "درجتان", "درجات", "درجة"), fem=True)

_RIYAL = _Unit(("ريال", "ريالان", "ريالات", "ريالًا"))
_DIRHAM = _Unit(("درهم", "درهمان", "دراهم", "درهمًا"))
_DOLLAR = _Unit(("دولار", "دولاران", "دولارات", "دولارًا"))
_EURO = _Unit(("يورو", "يورو", "يورو", "يورو"))
_DINAR = _Unit(("دينار", "ديناران", "دنانير", "دينارًا"))
_POUND = _Unit(("جنيه", "جنيهان", "جنيهات", "جنيهًا"))


def _with(u: _Unit, stem: str) -> _Unit:
    v = _Unit((u.one, u.two, u.few, u.many), u.fem, _nisba(stem))
    return v


_HALALA = _Unit(("هللة", "هللتان", "هللات", "هللة"), fem=True)
_FILS = _Unit(("فلس", "فلسان", "فلوس", "فلسًا"))
_CENT = _Unit(("سنت", "سنتان", "سنتات", "سنتًا"))
_PENNY = _Unit(("بنس", "بنسان", "بنسات", "بنسًا"))
_QIRSH = _Unit(("قرش", "قرشان", "قروش", "قرشًا"))
_BAISA = _Unit(("بيسة", "بيستان", "بيسات", "بيسة"), fem=True)

# code -> (unit, subunit, subunits per unit)
_CURRENCY = {
    "SAR": (_RIYAL, _HALALA, 100), "QAR": (_with(_RIYAL, "قطري"), _DIRHAM, 100),
    "OMR": (_with(_RIYAL, "عماني"), _BAISA, 1000), "AED": (_DIRHAM, _FILS, 100),
    "USD": (_DOLLAR, _CENT, 100), "EUR": (_EURO, _CENT, 100), "GBP": (_with(_POUND, "إسترليني"), _PENNY, 100),
    "EGP": (_with(_POUND, "مصري"), _QIRSH, 100), "SDG": (_with(_POUND, "سوداني"), _QIRSH, 100),
    "KWD": (_with(_DINAR, "كويتي"), _FILS, 1000), "BHD": (_with(_DINAR, "بحريني"), _FILS, 1000),
    "JOD": (_with(_DINAR, "أردني"), _FILS, 1000),
}
_SYMBOLS = {"ر.س": "SAR", "ر.ق": "QAR", "ر.ع": "OMR", "د.إ": "AED", "د.ك": "KWD", "د.ب": "BHD", "د.أ": "JOD",
            "ج.م": "EGP", "ج.س": "SDG", "$": "USD", "€": "EUR", "£": "GBP", "﷼": "SAR"}


# ---------------------------------------------------------------- numeric strings
def _dual(word: str) -> str:
    return word[:-1] + "تان" if word.endswith("ة") else word + "ان"


_PLURAL_OF = dict(x.split(":") for x in """ساعات:ساعة دقائق:دقيقة ثوان:ثانية سنوات:سنة مرات:مرة درجات:درجة
رسائل:رسالة غرف:غرفة نوافذ:نافذة صفحات:صفحة بطاقات:بطاقة أغاني:أغنية سيارات:سيارة محاولات:محاولة خطوات:خطوة
قطع:قطعة أيام:يوم أسابيع:أسبوع أشهر:شهر شهور:شهر أعوام:عام ريالات:ريال دنانير:دينار دراهم:درهم دولارات:دولار
جنيهات:جنيه أجهزة:جهاز أضواء:ضوء أبواب:باب مصابيح:مصباح أشخاص:شخص رجال:رجل طلاب:طالب كتب:كتاب ملفات:ملف
تنبيهات:تنبيه مواعيد:موعد اجتماعات:اجتماع صور:صورة مكالمات:مكالمة رحلات:رحلة وجبات:وجبة فواتير:فاتورة
شاشات:شاشة""".split())
_SCALE_NOUNS = {"ألف", "مليون", "مليار"}


class _Noun:
    """What the lexicon knows about the word after a number."""

    def __init__(self, key, fem, known, singular, plural, exact):
        self.key, self.fem, self.known, self.singular, self.plural, self.exact = key, fem, known, singular, plural, exact


def _lookup(word: str) -> _Noun:
    """Gender, and (for the reorder/dual rules) the singular of a lexicon noun; heuristic gender otherwise."""
    k = _key(word)
    for c in ([k, k[:-1]] if k.endswith("ا") else [k]):
        if c in _FEM or c in _MASC:
            plural = c in _PLURAL_OF
            singular = _PLURAL_OF[c] if plural else (c if c in _DUALABLE else None)
            return _Noun(c, c in _FEM, True, singular, plural, c == word)
    if k.startswith("و") and len(k) > 3:                    # "2025 وسنة": the word may carry the conjunction
        inner = _lookup(k[1:])
        return _Noun(k, inner.fem, False, None, False, False)
    return _Noun(k, k.endswith("ة"), False, None, False, False)


def _number_words(num: str, fem: bool = False, cardinal_long: bool = False, half_word: bool = False) -> str | None:
    """Words for a digit string (grouping commas, optional decimals); None when it is left alone."""
    grouped = "," in num
    whole, _, frac = num.replace(",", "").partition(".")
    if len(whole) > 12:
        return _digits_words(whole) + (" فاصلة " + _digits_words(frac) if frac else "")
    long_string = len(whole) >= 5 and not cardinal_long
    if not grouped and (long_string or (len(whole) > 1 and whole[0] == "0")):
        head = _digits_words(whole)
    else:
        head = cardinal(int(whole), fem and not frac)
    if not frac:
        return head
    if frac == "5" and not half_word:
        return "نصف" if int(whole) == 0 and len(whole) == 1 else f"{head} ونصف"
    return f"{head} فاصلة {_digits_words(frac)}"


# ---------------------------------------------------------------- patterns
_NUM = r"\d+(?:,\d{3})*(?:\.\d+)?"
_AR = "ء-ي"
_LW = r"(?<![0-9A-Za-z_])"
_PERIODS = {"صباح": "صباحًا", "مساء": "مساءً", "ظهر": "ظهرًا", "عصر": "عصرًا", "ليل": "ليلًا"}
_MARK = (r"(?:(?P<pw>صباح|مساء|ظهر|عصر|ليل)[اً-ٟ]*|(?P<pa>ص|م)|(?P<pe>[AaPp])\.?[Mm]\.?)"
         rf"(?![{_AR}A-Za-z])")

_ISO = re.compile(rf"(?<![\d\-/.:,\w])(\d{{4}})-(\d{{1,2}})-(\d{{1,2}})(?![\d\-/:]|[.,]\d)")
_DMY = re.compile(rf"(?<![\d\-/.:,\w])(\d{{1,2}})([/\-.])(\d{{1,2}})\2(\d{{4}})(?![\d\-/:]|[.,]\d)")
_DAYMONTH = re.compile(
    rf"(?<![\d\-/.:,\w])(\d{{1,2}})(?![\d\-/.:,])(\s+(?:من\s+)?)"
    rf"((?:{'|'.join(sorted(map(re.escape, _MONTH_NAMES), key=len, reverse=True))})(?![{_AR}]))")
_TIME = re.compile(rf"(?<![0-9A-Za-z_:.,])(\d{{1,2}}):(\d{{2}})(?::(\d{{2}}))?(?![\d:])(?:\s*{_MARK})?")
_HOUR_AMPM = re.compile(rf"(?<![0-9A-Za-z_:.,])(\d{{1,2}})\s*(?P<pe>[AaPp])\.?[Mm]\.?(?![A-Za-z{_AR}])")
_SAA = re.compile(rf"(?<![{_AR}])(الساعة\s+)(\d{{1,2}})(?!\d|[:.,]\d|[A-Za-z%°])")
_NEG = re.compile(r"(?<![\w.,:/\-−+])[-−](?=[\d$€£])")
_CUR = "|".join(sorted(map(re.escape, [*_CURRENCY, *_SYMBOLS]), key=len, reverse=True))
_MONEY = re.compile(
    rf"(?:(?<![A-Za-z0-9_{_AR}])(?P<c1>{_CUR})(?![A-Za-z{_AR}])\s?(?P<a1>{_NUM})(?![A-Za-z_]|[.,]\d)"
    rf"|(?<![A-Za-z0-9_.,])(?P<a2>{_NUM})\s?(?P<c2>{_CUR})(?![A-Za-z{_AR}]))")
_DEGREE = re.compile(rf"(?<![A-Za-z0-9_.,])({_NUM})\s?°\s?([CcFf])?(?![A-Za-z])")
_PERCENT = re.compile(rf"(?<![A-Za-z0-9_.,])({_NUM})\s?%")
_GENERAL = re.compile(rf"(?<![A-Za-z0-9_])(?<!\d[.,:])(?<![A-Za-z][/:])({_NUM})(?![\dA-Za-z_]|[.,:]\d)"
                      rf"(?:(\s*)([{_AR}ً-ٰٟ]+))?")
_PHONE_PLUS = re.compile(r"(?<![\w.,:/+\-])\+(\d{1,4}(?:[ \-]?\d{2,4}){1,5})(?![\d]|[.,:/]\d)")
_PHONE_ZERO = re.compile(r"(?<![\w.,:/+\-])(?<!\d[ \u00a0\u202f])(0\d{1,3}(?:[ \-]\d{2,4}){1,4})(?![\d]|[.,:/]\d)")
_SPACED = re.compile(r"(?:(?<![\w.,:/+\-−])|(?<=(?<![\w.,:/+\-−])[-−]))(?<!\d[ \u00a0\u202f])([1-9]\d{0,2}(?:[ \u00a0\u202f]\d{3})+)(?![\d]|[ \u00a0\u202f]\d|[.,:/]\d)")
_WINDOW = 40
_LATIN_AFTER = re.compile(r"\s*[A-Za-z]")
_LATIN_BEFORE = re.compile(r"[A-Za-z][A-Za-z0-9'’\-]*\s*$")
_YEAR_NOUN = {"عام": False, "سنة": True}


# ---------------------------------------------------------------- passes
def _hour_ordinal(h: int) -> str:
    return ordinal(h, fem=True)


def _clock(h: int, m: int, s: int | None, period: str | None, timed: bool = False) -> str | None:
    if h > 24 or m > 59 or (s is not None and s > 59) or (h == 24 and (m or s)):
        return None
    h %= 24
    h12 = h - 12 if h > 12 else (12 if h == 0 else h)
    if period is None:
        period = ("ظهرًا" if 12 <= h <= 15 else "مساءً" if h > 15 else "بعد منتصف الليل" if h == 0
                  else "صباحًا" if timed else None)
    out = _hour_ordinal(h12)
    if m == 15:
        out += " والربع"
    elif m == 30:
        out += " والنصف"
    elif m:
        out += " و" + _render(m, _MINUTE)
    if s is not None and s:
        out += " و" + _render(s, _SECOND)
    return f"{out} {period}" if period else out


def _sub_time(m: re.Match) -> str:
    period = None
    if m.group("pw"):
        period = _PERIODS[m.group("pw")]
    elif m.group("pa"):
        period = "صباحًا" if m.group("pa") == "ص" else "مساءً"
    elif m.group("pe"):
        period = "صباحًا" if m.group("pe") in "Aa" else "مساءً"
    out = _clock(int(m.group(1)), int(m.group(2)), int(m.group(3)) if m.group(3) else None, period,
                 timed=True)
    return m.group(0) if out is None else out


def _sub_hour_ampm(m: re.Match) -> str:
    h = int(m.group(1))
    if not 1 <= h <= 12:
        return m.group(0)
    return f"{_hour_ordinal(h)} {'صباحًا' if m.group('pe') in 'Aa' else 'مساءً'}"


def _sub_saa(m: re.Match) -> str:
    h = int(m.group(2))
    if 1 <= h <= 12:
        return m.group(1) + _hour_ordinal(h)
    out = _clock(h, 0, None, None)                          # 0, 13-24: 12-hour form plus the period word
    return m.group(0) if out is None else m.group(1) + out


def _sub_spaced(m: re.Match) -> str:
    # Next to a Latin word the grouped number is still joined (5,000 minutes): the general pass then leaves it
    # alone, whereas the separate groups would be read one by one.
    return re.sub(r"\D", ",", m.group(1))


def _sub_phone(m: re.Match, plus: bool) -> str:
    digits = re.sub(r"\D", "", m.group(1))
    if len(digits) < (8 if plus else 9):
        return m.group(0)
    return ("زائد " if plus else "") + _digits_words(digits)


def _date_words(day: int, month: int, year: int | None) -> str | None:
    if not 1 <= month <= 12 or not 1 <= day <= 31:
        return None
    if year is not None and day > calendar.monthrange(year, month)[1]:
        return None
    out = f"{ordinal(day)} من {_MONTHS[month - 1]}"
    return out if year is None else f"{out} {cardinal(year)}"


def _sub_iso(m: re.Match) -> str:
    return _date_words(int(m.group(3)), int(m.group(2)), int(m.group(1))) or m.group(0)


def _sub_dmy(m: re.Match) -> str:
    return _date_words(int(m.group(1)), int(m.group(3)), int(m.group(4))) or m.group(0)


def _sub_daymonth(m: re.Match) -> str:
    day = int(m.group(1))
    if not 1 <= day <= 31:
        return m.group(0)
    return f"{ordinal(day)} من {m.group(3)}"


def _sub_money(m: re.Match) -> str:
    cur, amount = (m.group("c1"), m.group("a1")) if m.group("c1") else (m.group("c2"), m.group("a2"))
    unit, sub, scale = _CURRENCY[_SYMBOLS.get(cur, cur)]
    whole, _, frac = amount.replace(",", "").partition(".")
    digits = len(str(scale)) - 1
    if len(whole) > 12 or len(frac) > digits:
        return m.group(0)
    n, subn = int(whole), int(frac.ljust(digits, "0")) if frac else 0
    parts = []
    if n or not subn:
        parts.append(_render(n, unit))
    if subn:
        parts.append(_render(subn, sub))
    return " و".join(parts)


def _sub_degree(m: re.Match) -> str:
    unit = {"C": _DEG_C, "F": _DEG_F}.get((m.group(2) or "").upper(), _DEG)
    num = m.group(1)
    if re.fullmatch(r"\d{1,12}", num):
        return _render(int(num), unit)
    words = _number_words(num)
    return m.group(0) if words is None else f"{words} {unit.many} {unit.adj[3]}".strip()


def _sub_percent(m: re.Match) -> str:
    words = _number_words(m.group(1), half_word=True)
    return m.group(0) if words is None else f"{words} بالمئة"


def _year_gender(text: str, start: int) -> bool | None:
    """True/False when the word before the number is عام/سنة (a year), else None."""
    prev = re.search(rf"([{_AR}]+)\s+$", text[max(0, start - _WINDOW):start])
    if not prev:
        return None
    word = prev.group(1)
    return _YEAR_NOUN.get(word, _YEAR_NOUN.get(word[1:]) if word.startswith("و") else None)


def _with_noun(num: str, noun: str, info: _Noun) -> str | None:
    """Number + a lexicon noun: reorder/dual for 1 and 2, the 101/102 and 11-99 forms, "ونصف", مئتا ألف."""
    sing = info.singular if info.exact or info.plural else None
    if "." in num:
        whole, frac = num.replace(",", "").split(".")
        if frac != "5" or (len(whole) > 1 and whole[0] == "0") or len(whole) > 12 or not info.known:
            return None
        n = int(whole)
        if n == 0:
            return f"نصف {noun}"
        if sing and n == 1:
            return f"{sing if info.plural else noun} ونصف"
        if sing and n == 2:
            return f"{_dual(sing)} ونصف"
        if sing and 11 <= n % 100 <= 99 and not info.plural and info.exact and not sing.endswith("ة"):
            return f"{cardinal(n, info.fem)} {noun}ًا ونصف"      # tamyiz: accusative singular (12.5 ريالًا ونصف)
        return f"{cardinal(n, info.fem)} {noun} ونصف"
    if len(num.replace(",", "")) > 12 or (len(num) > 1 and num[0] == "0"):
        return None
    n = int(num.replace(",", ""))
    r = n % 100
    if n == 200 and info.key in _SCALE_NOUNS:
        return f"مئتا {noun}"
    if not sing:
        return None
    if n == 1 and not info.plural:
        return f"{noun} {'واحدة' if info.fem else 'واحد'}"
    if n == 2:
        return _dual(sing)
    if n > 100 and r in (1, 2):                             # 101 يوم: "مئة ويوم واحد" (the counted noun comes last)
        tail = f"{sing} {'واحدة' if info.fem else 'واحد'}" if r == 1 else _dual(sing)
        return f"{cardinal(n - r, info.fem)} و{tail}"
    if 11 <= r <= 99 and not info.plural and info.exact and not sing.endswith("ة"):
        return f"{cardinal(n, info.fem)} {noun}ًا"           # tamyiz: accusative singular (ة nouns stay as written)
    return None


def _sub_general(m: re.Match) -> str:
    text, num, gap, noun = m.string, m.group(1), m.group(2) or "", m.group(3)
    if _LATIN_AFTER.match(text, m.end(1)) or _LATIN_BEFORE.search(text[max(0, m.start() - _WINDOW):m.start()]):
        return m.group(0)                                   # next to a Latin word: left alone
    year_fem = _year_gender(text, m.start())
    info = _lookup(noun) if noun else None
    if info is not None and year_fem is None:
        special = _with_noun(num, noun, info)
        if special is not None:
            return special
    fem = year_fem if year_fem is not None else bool(info and info.fem)
    words = _number_words(num, fem, cardinal_long=bool(info and info.known))
    if words is None:
        return m.group(0)
    if info is not None and info.known and "." not in num:
        words = _construct(words)
    return words + ((gap or " ") + noun if noun else "")


def _fold(text: str) -> str:
    table = {c: str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
    table.update({c: str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")})
    text = text.translate(str.maketrans(table))
    text = re.sub(r"(?<=\d)٫(?=\d)", ".", text)
    text = re.sub(r"(?<=\d)٬(?=\d)", ",", text)
    text = re.sub(r"(?<=\d)\s?٪", "%", text)
    return re.sub(r"٪\s?(\d+(?:\.\d+)?)", r"\1%", text)


def normalize(text):
    """Digits in Arabic `text` as formal MSA words. Text without digits is returned as is; on any internal error
    the input comes back unchanged."""
    try:
        if not isinstance(text, str) or not re.search(r"[0-9٠-٩۰-۹]", text):
            return text
        out = _fold(text)
        out = _ISO.sub(_sub_iso, out)
        out = _DMY.sub(_sub_dmy, out)
        out = _DAYMONTH.sub(_sub_daymonth, out)
        out = _TIME.sub(_sub_time, out)
        out = _HOUR_AMPM.sub(_sub_hour_ampm, out)
        out = _SAA.sub(_sub_saa, out)
        out = _PHONE_PLUS.sub(lambda m: _sub_phone(m, True), out)
        out = _PHONE_ZERO.sub(lambda m: _sub_phone(m, False), out)
        out = _SPACED.sub(_sub_spaced, out)
        out = _NEG.sub("سالب ", out)
        out = _MONEY.sub(_sub_money, out)
        out = _DEGREE.sub(_sub_degree, out)
        out = _PERCENT.sub(_sub_percent, out)
        return _GENERAL.sub(_sub_general, out)
    except Exception:                                       # noqa: BLE001 - speaking must never fail on a number
        return text


__all__ = ["normalize", "cardinal", "ordinal"]
