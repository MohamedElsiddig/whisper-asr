"""Filler filter: known Whisper credit/subtitle hallucinations (the only place the list lives).

A segment is dropped only when ALL hold:
  1. its text matches the blocklist below,
  2. it is short (<= MAX_WORDS words),
  3. it sits within the last CHUNK_END_SEC seconds of a chunk, or over a low-RMS stretch (near-silence),
     or it lasts LONG_SPAN_SEC or more (a few words stretched over a whole decode window; decision 20).
So real speech that happens to contain e.g. "thanks for watching" mid-sentence is never removed.
Toggle: setting `filler_filter` (default on).

Call rule (decision 21, two-channel jobs, setting `filler_call_rule`, default on): ANY segment of <= MAX_WORDS
words spanning >= CALL_SPAN_SEC is dropped, blocklist or not (one channel is often silent for long stretches and
Whisper fills the window with "Thank you." and the like).

Filtering is non-destructive: `apply_filters` only flags segments (`filtered`, `filter_reason`); the originals stay
in the DB and POST /api/jobs/{id}/refilter re-applies the current rules without re-transcribing.
"""
import re

MAX_WORDS = 6
CHUNK_END_SEC = 3.0
LONG_SPAN_SEC = 20.0    # a blocklisted <= 6-word segment this long is dropped wherever it sits (decision 20)
CALL_SPAN_SEC = 20.0    # two-channel jobs: any <= 6-word segment this long is dropped (decision 21)

# Whole-segment English fillers (normalised exact match: case/punctuation-insensitive). Generic words like
# "okay", "yes", "no" are deliberately NOT here: they are real answers in calls.
# GENERIC: things people really say in calls -> dropped only when stretched (>= 20 s) or at a chunk end.
GENERIC = {
    "", "you", "thank you", "thank you guys", "thank you all", "thank you everyone", "thank you so much",
    "thank you very much", "thanks", "thanks guys", "thanks everyone", "bye", "bye bye", "goodbye",
}
# CREDIT-like outros (video/subtitle boilerplate) -> the full rule (also over quiet audio).
CREDIT_EXACT = {
    "thanks for watching", "thank you for watching", "thanks for listening", "thank you for listening",
    "please subscribe", "like and subscribe", "see you next time", "see you in the next video",
}
EXACT = GENERIC | CREDIT_EXACT
LOW_RMS = 0.01          # absolute floor for a low-energy stretch (1-s RMS)
LOW_RMS_REL = 0.35      # ... or below 35 % of the channel's median RMS (background between speech)

_PATTERNS = [
    # Arabic subtitle credits / channel boilerplate Whisper learned from subtitled video
    r"ترجمة\s+نانسي\s+قنقر",
    r"نانسي\s+قنقر",
    r"اشتركوا?\s+(في|فى)\s+(ال)?قناة",
    r"لا\s+تنسوا?\s+الاشتراك",
    r"شكرا\s+(لكم\s+)?(على|ل)\s*المشاهدة",
    r"ترجمة\s+(و\s*)?(تدقيق|سبتايتل)",
    r"(المترجم|ترجمة)\s*:\s*\S+",
    # English
    r"subtitles?\s+(by|created\s+by|made\s+by)",
    r"captions?\s+by",
    r"transcri(bed|ption)\s+by",
    r"translated\s+by",
    r"amara\s*\.?\s*org",
    r"thanks?\s+(you\s+)?(so\s+much\s+)?for\s+watching",
    r"please\s+(like\s+and\s+)?subscribe",
    r"subscribe\s+to\s+(my|the|our)\s+channel",
    r"see\s+you\s+in\s+the\s+next\s+(video|one)",
    # French / Spanish / German credits seen in Whisper output
    r"sous[\s-]*titr(es|age)\s+(réalisés?\s+)?par",
    r"merci\s+d'avoir\s+regardé",
    r"subtítulos\s+(realizados\s+)?por",
    r"untertitel\s+(im\s+auftrag|von)",
]
BLOCKLIST = [re.compile(p, re.I) for p in _PATTERNS]
_DIACRITICS = re.compile(r"[ً-ْـ]")   # Arabic harakat + tatweel


_PUNCT = re.compile(r"[.!?،,؛…\"'«»()\[\]\-–—]+")


def normalise(text: str) -> str:
    """Lower-case, no Arabic diacritics/tatweel, unified alef, punctuation (except ':') as spaces."""
    t = _DIACRITICS.sub("", text or "").lower()
    t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    return re.sub(r"\s+", " ", _PUNCT.sub(" ", t)).strip()


def is_filler_text(text: str) -> bool:
    t = normalise(text)
    if t in EXACT:                        # "Thank you." / "Bye." / "you" / "." ...
        return True
    return len(t.split()) <= MAX_WORDS and any(p.search(t) for p in BLOCKLIST)


def word_count(text: str) -> int:
    return len(normalise(text).split())


def _low_rms(rms, start: float, end: float) -> bool:
    """Median 1-s RMS over the segment below max(LOW_RMS, LOW_RMS_REL x channel median): a quiet stretch."""
    if rms is None or len(rms) == 0:
        return False
    import numpy as np
    lo, hi = int(start), max(int(start) + 1, int(-(-end // 1)))
    window = rms[lo:hi]
    threshold = max(LOW_RMS, LOW_RMS_REL * float(np.median(rms)))
    return window.size > 0 and float(np.median(window)) < threshold


def filler_reason(s: dict, chunk_end: float | None, rms) -> str | None:
    """'filler' if the blocklist rule drops this segment (blocklisted, short, and at a chunk end / long / quiet)."""
    if not is_filler_text(s["text"]):
        return None
    near_end = chunk_end is not None and s["end"] >= chunk_end - CHUNK_END_SEC
    long_span = s["end"] - s["start"] >= LONG_SPAN_SEC
    if normalise(s["text"]) in GENERIC:
        # generic words people really say ("Thank you.", "Bye.") are only dropped when stretched over a whole
        # window or sitting at a chunk end, never just for being quiet
        return "filler" if (near_end or long_span) else None
    return "filler" if (near_end or long_span or _low_rms(rms, s["start"], s["end"])) else None


def apply_filters(segs: list[dict], *, chunk_end: float | None, rms=None, stereo: bool = False,
                  filler_on: bool = True, call_rule_on: bool = True) -> list[dict]:
    """Copies of `segs` with `filtered` / `filter_reason` set (nothing is removed). Rules, first match wins:
    silent (two channels: the span is below the RMS gate), filler (blocklist rule), call_long_span (decision 21)."""
    from .channels import span_silent
    out = []
    for s in segs:
        reason = None
        if stereo and rms is not None and span_silent(rms, s["start"], s["end"]):
            reason = "silent"
        elif filler_on:
            reason = filler_reason(s, chunk_end, rms)
        if reason is None and stereo and call_rule_on and word_count(s["text"]) <= MAX_WORDS \
                and s["end"] - s["start"] >= CALL_SPAN_SEC:
            reason = "call_long_span"
        out.append({**s, "filtered": reason is not None, "filter_reason": reason, "chunk_end": chunk_end})
    return out


def filter_fillers(segs: list[dict], chunk_end: float, rms=None) -> tuple[list[dict], list[dict]]:
    """(kept, removed) for one chunk's segments (times are absolute; chunk_end in seconds)."""
    kept, removed = [], []
    for s in segs:
        (removed if filler_reason(s, chunk_end, rms) else kept).append(s)
    return kept, removed
