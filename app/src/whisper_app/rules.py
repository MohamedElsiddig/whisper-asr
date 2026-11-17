"""Transcription behaviour carried over from the record-transcripting skill."""
import json
import re

ARABIC_RE = re.compile(r"[؀-ۿ]")
ARABIC_LEAD_IN = "اجتماع عمل باللهجة العربية مع مصطلحات إنجليزية: "
_REPEAT_RE = re.compile(r"(\b.{2,40}?\b)(\s*\1){2,}")


def prepare_prompt(language: str, prompt: str, task: str = "transcribe") -> str:
    """An English-only prompt nudges Whisper into translating the opening lines.
    For Arabic, lead with a short Arabic sentence so it keeps transcribing. A `translate` job (P8) has the
    opposite target (any language -> English), so it never gets the Arabic lead-in: that would nudge Whisper
    back into writing Arabic."""
    prompt = (prompt or "").strip()
    if language == "ar" and prompt and not ARABIC_RE.search(prompt) and task != "translate":
        return ARABIC_LEAD_IN + prompt
    return prompt


def collapse_repeats(text: str) -> str:
    """Collapse hallucination loops like "X X X X" -> "X"."""
    return _REPEAT_RE.sub(r"\1", text).strip()


LOOP_MIN_RUN = 3  # this many identical consecutive segments = a hallucination loop


def _collapse_segment_loops(segs: list[dict]) -> list[dict]:
    """Whisper often emits a loop as many short identical segments ("X", "X", "X", ...), which the
    per-segment filter can't see. A run of >= LOOP_MIN_RUN identical texts becomes one segment spanning
    the run; two in a row (e.g. "نعم" "نعم") are kept."""
    out, i = [], 0
    while i < len(segs):
        j = i
        while j + 1 < len(segs) and segs[j + 1]["text"] == segs[i]["text"]:
            j += 1
        if j - i + 1 >= LOOP_MIN_RUN:
            out.append({**segs[i], "end": max(s["end"] for s in segs[i:j + 1])})
        else:
            out.extend(segs[i:j + 1])
        i = j + 1
    return out


def attach_words(segments: list[dict], words: list | None) -> None:
    """P4 S2: hand each worker word {word, start, end} (OpenAI shape, chunk-relative) to the segment whose [start, end]
    holds its midpoint, as `words` [[start, end], ...] (times only: the tokens stay `text.split()`). A word in no
    segment is dropped (the count then differs from the text, and split_line falls back to the proportional cut)."""
    i = 0
    for w in words or []:
        try:
            a, b = float(w["start"]), float(w["end"])
        except (KeyError, TypeError, ValueError):
            continue
        mid = (a + b) / 2
        while i < len(segments) and mid > segments[i]["end"]:
            i += 1
        if i < len(segments) and mid >= segments[i]["start"]:
            segments[i].setdefault("words", []).append([a, b])


def words_json(words: list | None) -> str | None:
    """The `segments.words` value: compact JSON of [[start, end], ...] absolute seconds at 10 ms, NULL for none."""
    return json.dumps([[round(a, 2), round(b, 2)] for a, b in words], separators=(",", ":")) if words else None


def clean_segments(raw: list[dict], offset: float = 0.0, start_idx: int = 0,
                   max_end: float | None = None) -> list[dict]:
    """Apply the repeat-collapse filter (inside a segment and across identical consecutive segments), drop
    empty segments, shift chunk-relative times by `offset`, keep starts monotonic (the UI binary-searches
    them) and clamp to the chunk end (Whisper can report an end past the audio, which would overlap the
    next chunk)."""
    segs, prev_start = [], None
    for s in raw:
        text = collapse_repeats(str(s.get("text", "")))
        if not text:
            continue
        start, end = float(s["start"]) + offset, float(s["end"]) + offset
        if prev_start is not None:
            start = max(start, prev_start)
        if max_end is not None:
            start, end = min(start, max_end), min(end, max_end)
        prev_start = start
        seg = {"start": round(start, 3), "end": round(max(end, start), 3), "text": text}
        if s.get("words"):     # same shift and clamp as the line; the count guard in split_line catches edits
            hi = max_end if max_end is not None else float("inf")
            seg["words"] = [[min(a + offset, hi), min(b + offset, hi)] for a, b in s["words"]]
        segs.append(seg)
    return [{"idx": start_idx + k, **s} for k, s in enumerate(_collapse_segment_loops(segs))]
