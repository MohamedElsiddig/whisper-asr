"""Transcript renderers shared by /api exports, /v1 and MCP."""
import json
from urllib.parse import quote


def ts_short(sec: float) -> str:
    """[MM:SS] or [H:MM:SS], as the skill writes them."""
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _ts(sec: float, sep: str) -> str:
    ms = int(round(max(sec, 0) * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


SPEAKER_LABEL = {"you": "You", "others": "Others"}


def _who(s: dict) -> str:
    """"You: " / "Others: " for call recordings (change 14); "" for single-channel jobs. A diarized line (P4)
    carries its resolved display name ("Speaker 2", a rename or a person's name) instead."""
    label = s.get("speaker_name") or SPEAKER_LABEL.get(s.get("speaker") or "")
    return f"{label}: " if label else ""


def to_text(segments: list[dict]) -> str:
    """Plain text; call recordings and diarized recordings get the speaker's name at each speaker change."""
    lines, prev = [], None
    for s in segments:
        sp = s.get("speaker_key") or s.get("speaker")
        lines.append((_who(s) if sp != prev else "") + s["text"])
        prev = sp
    return "\n".join(lines) + ("\n" if segments else "")


def to_flat_text(segments: list[dict]) -> str:
    return " ".join(s["text"] for s in segments)


MARK_FLAG = "\u2691"          # ⚑ (P3.5 owner marks)
MARK_CUE_SEC = 2.0


def mark_text(m: dict) -> str:
    """"⚑ note" (or just "⚑" for a mark without a note)."""
    return f"{MARK_FLAG} {m['note']}" if m.get("note") else MARK_FLAG


def interleave(segments: list[dict], marks: list[dict] | None) -> list[tuple[str, dict]]:
    """("seg", s) and ("mark", m) items in time order; a mark goes after the segments that start at or before it."""
    items = [(s["start"], 0, k, ("seg", s)) for k, s in enumerate(segments)]
    items += [(float(m["t"]), 1, k, ("mark", m)) for k, m in enumerate(marks or [])]
    return [it[3] for it in sorted(items, key=lambda x: (x[0], x[1], x[2]))]


def to_timestamped(segments: list[dict], filename: str | None = None, language: str | None = None,
                   marks: list[dict] | None = None) -> str:
    head = f"# Transcript: {filename}\n# language: {language}\n\n" if filename else ""
    return head + "".join(f"[{ts_short(s['start'])}] {_who(s)}{s['text']}\n" if kind == "seg"
                          else f"[{ts_short(s['t'])}] {mark_text(s)}\n" for kind, s in interleave(segments, marks))


def to_doc_transcript(segments: list[dict], marks: list[dict] | None = None) -> str:
    """The documents user message: `[MM:SS] text` lines with `[MARK MM:SS] note` lines interleaved in time order."""
    return "".join(f"[{ts_short(s['start'])}] {_who(s)}{s['text']}\n" if kind == "seg"
                   else f"[MARK {ts_short(s['t'])}] {s['note']}".rstrip() + "\n"
                   for kind, s in interleave(segments, marks))


def _cues(segments: list[dict], marks: list[dict] | None) -> list[tuple[float, float, str]]:
    return [(s["start"], s["end"], f"{_who(s)}{s['text']}") if kind == "seg"
            else (float(s["t"]), float(s["t"]) + MARK_CUE_SEC, mark_text(s))
            for kind, s in interleave(segments, marks)]


def to_srt(segments: list[dict], marks: list[dict] | None = None) -> str:
    return "\n".join(f"{i}\n{_ts(a, ',')} --> {_ts(b, ',')}\n{text}\n"
                     for i, (a, b, text) in enumerate(_cues(segments, marks), 1))


def to_vtt(segments: list[dict], marks: list[dict] | None = None) -> str:
    return "WEBVTT\n\n" + "\n".join(f"{_ts(a, '.')} --> {_ts(b, '.')}\n{text}\n"
                                    for a, b, text in _cues(segments, marks))


def to_json(detail: dict) -> str:
    return json.dumps(detail, ensure_ascii=False, indent=2)


def content_disposition(filename: str) -> str:
    ascii_name = "".join(c if c.isascii() and c not in '"\\' and c.isprintable() else "_" for c in filename)
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
