"""Long translations are written in parts (~60 min of audio each), cut at the largest gap between
segments near each boundary, then joined and rendered once."""
import re

PART_SEC = 3600          # ~60 min per part
THRESHOLD_SEC = 3900     # recordings up to ~65 min stay one call
WINDOW_SEC = 300         # look for the largest pause within +-5 min of each nominal boundary
MIN_TAIL_SEC = 900       # a remainder < 15 min is merged into the last part


def plan_parts(segments: list[dict], audio_sec: float | None = None) -> list[tuple[int, int]]:
    """Segment index ranges [start, end) per part. One part unless the audio is long."""
    n = len(segments)
    total = audio_sec or (segments[-1]["end"] if segments else 0)
    if n == 0 or total <= THRESHOLD_SEC:
        return [(0, n)]
    cuts = [0]                                   # index of the first segment of each part
    while True:
        start_t = segments[cuts[-1]]["start"]
        nominal = start_t + PART_SEC
        if total - nominal < MIN_TAIL_SEC:
            break
        best, best_gap = None, -1.0
        for i in range(cuts[-1] + 1, n):         # cut before segment i
            t = segments[i]["start"]
            if t < nominal - WINDOW_SEC:
                continue
            if t > nominal + WINDOW_SEC:
                break
            gap = t - segments[i - 1]["end"]
            if gap > best_gap:
                best, best_gap = i, gap
        if best is None:                          # no segment in the window: first one after it
            best = next((i for i in range(cuts[-1] + 1, n) if segments[i]["start"] >= nominal), None)
            if best is None:
                break
        cuts.append(best)
    cuts.append(n)
    return list(zip(cuts, cuts[1:]))


def fmt_ts(sec: float) -> str:
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    return f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def part_note(k: int, n: int, start: float, end: float, next_section: int, prev: tuple[int, str] | None) -> str:
    """The per-part instruction appended to the user message's first line."""
    note = (f"\n\nThis is part {k} of {n}, covering {fmt_ts(start)}–{fmt_ts(end)}; continue section numbering "
            f"from {next_section}; only the first part writes the header and callout; only the last part "
            f"writes the foot.")
    if prev:
        note += f' The previous part ended with section {prev[0]}. "{prev[1]}".'
    return note


_H2 = re.compile(r"<h2[^>]*>\s*(\d+)\.\s*(.*?)\s*(?:<span[^>]*class=\"range\"[^>]*>.*?</span>)?\s*</h2>", re.S | re.I)


def last_section(body: str) -> tuple[int, str] | None:
    """(number, title) of the last numbered <h2> in a part's HTML."""
    found = _H2.findall(body)
    if not found:
        return None
    num, title = found[-1]
    return int(num), re.sub(r"<[^>]+>", "", title).strip()
