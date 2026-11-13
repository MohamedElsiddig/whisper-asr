"""Call echo (P4 S5, A59): a "You" line that only repeats what "Others" said moments earlier (the call plays on the
speakers and leaks into the mic). Two tests must both hold, so double talk (the owner speaking over the echo) is kept:
  1. text: >= TEXT_MIN of the You line's words occur in Others' lines around it;
  2. audio: the mic span correlates with the system span at a 0-500 ms lag (peak normalised cross-correlation).
Non-destructive: a hit is flagged `filtered` / `filter_reason = "echo"` (the existing Hidden lines path); setting
`echo_filter` (default on) switches it off. Independent of any diarization model: it only needs the two lanes.
shortcut: plain normalised cross-correlation, not GCC-PHAT, and no echo-level estimate; the lag is capped at 500 ms
(a very delayed Bluetooth echo stays visible); a dual-mono file (L == R) can over-hide (non-destructive, Show brings the
lines back); only the first 30 s of a span are checked. Upgrade when a real F4 call shows misses. NLMS echo removal is not built
(plan 4.5: only if detection misses too much, behind an A/B on F4).
"""
import numpy as np

from .audio import SAMPLE_RATE
from .fillers import normalise

TEXT_MIN = 0.6        # share of the You line's words found in the nearby Others lines
MIN_WORDS = 3         # a one-word "okay" matching the other side is a real answer, not echo
LOOKBACK_SEC = 10.0   # Others lines that ended up to this long before the You line starts still count
MAX_LAG_SEC = 0.5
CORR_MIN = 0.3        # peak normalised cross-correlation of the two spans
MAX_SPAN_SEC = 30.0


def _text_hit(words: list[str], others: list[dict], s: dict) -> bool:
    pool = {w for o in others if o["end"] >= s["start"] - LOOKBACK_SEC and o["start"] <= s["end"] + 1.0
            for w in normalise(o["text"]).split()}
    return sum(w in pool for w in words) / len(words) >= TEXT_MIN


def _corr_peak(you: np.ndarray, oth: np.ndarray, start: float, end: float) -> float:
    a, b = int(start * SAMPLE_RATE), int(min(end, start + MAX_SPAN_SEC) * SAMPLE_RATE)
    x, y = np.asarray(you[a:b], dtype=np.float32), np.asarray(oth[a:b], dtype=np.float32)
    n = min(len(x), len(y))
    if n < SAMPLE_RATE // 4:
        return 0.0
    x, y = x[:n] - x[:n].mean(), y[:n] - y[:n].mean()
    norm = float(np.linalg.norm(x) * np.linalg.norm(y))
    if norm == 0.0:
        return 0.0
    size = 1 << (2 * n - 1).bit_length()
    cc = np.fft.irfft(np.fft.rfft(x, size) * np.conj(np.fft.rfft(y, size)), size)  # cc[k] = sum x[t+k] y[t]
    return float(cc[:int(MAX_LAG_SEC * SAMPLE_RATE) + 1].max() / norm)              # mic lags the system audio


def echo_idx(segs: list[dict], you_pcm: str, others_pcm: str) -> set[int]:
    """idx of the kept 'you' segments that are call echo. `segs` are the job's stored segments (both lanes);
    the PCM files are the float32 16 kHz lanes (L mic, R system)."""
    others = [s for s in segs if s.get("speaker") == "others" and not s.get("filtered")]
    cand = [s for s in segs if s.get("speaker") == "you" and not s.get("filtered")
            and len(normalise(s["text"]).split()) >= MIN_WORDS]
    cand = [s for s in cand if _text_hit(normalise(s["text"]).split(), others, s)]   # cheap test first
    if not cand:
        return set()
    you, oth = np.memmap(you_pcm, dtype="<f4", mode="r"), np.memmap(others_pcm, dtype="<f4", mode="r")
    try:
        return {s["idx"] for s in cand if _corr_peak(you, oth, s["start"], s["end"]) >= CORR_MIN}
    finally:
        del you, oth
