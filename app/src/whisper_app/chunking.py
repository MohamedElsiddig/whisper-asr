"""Split a decoded PCM file (float32 mono 16 kHz) into ~15-minute chunks, cutting each at the quietest
100 ms frame within +-10 s of the nominal boundary, so long recordings go to the worker one bounded
request at a time. Pure stdlib (reads only the 20 s search windows from disk)."""
import math
import os
from array import array

from .audio import SAMPLE_RATE

CHUNK_SEC = 900
SEARCH_SEC = 10
MIN_TAIL_SEC = 60          # a shorter remainder is merged into the previous chunk
FRAME = SAMPLE_RATE // 10  # 100 ms


def _quietest(f, lo: int, hi: int) -> int:
    """Sample index (centre of the lowest-RMS 100 ms frame) in [lo, hi)."""
    f.seek(lo * 4)
    a = array("f")
    a.frombytes(f.read((hi - lo) * 4))
    best, best_e = lo + FRAME // 2, math.inf
    for i in range(0, len(a) - FRAME + 1, FRAME):
        e = math.fsum(x * x for x in a[i:i + FRAME])
        if e < best_e:
            best, best_e = lo + i + FRAME // 2, e
    return best


def plan_chunks(pcm_path: str, chunk_sec: int = CHUNK_SEC, search_sec: int = SEARCH_SEC,
                min_tail_sec: int = MIN_TAIL_SEC) -> list[int]:
    """Chunk boundaries in samples: [0, cut1, ..., total]."""
    total = os.path.getsize(pcm_path) // 4
    bounds = [0]
    with open(pcm_path, "rb") as f:
        while total - (bounds[-1] + chunk_sec * SAMPLE_RATE) >= min_tail_sec * SAMPLE_RATE:
            nominal = bounds[-1] + chunk_sec * SAMPLE_RATE
            lo = max(bounds[-1] + FRAME, nominal - search_sec * SAMPLE_RATE)
            hi = min(total - FRAME, nominal + search_sec * SAMPLE_RATE)
            bounds.append(_quietest(f, lo, hi))
    bounds.append(total)
    return bounds


DETECT_SEC = 30
SCAN_SEC = 600            # look for the first speech within the first 10 minutes
SPEECH_RMS_MIN = 0.01     # absolute floor; also >= 4x the quiet level of the recording


def speech_window(pcm_path: str, window_sec: int = DETECT_SEC) -> tuple[int, int]:
    """(start_sample, n_samples) of ~30 s starting just before the first speech (leading silence skipped),
    for language detection. Falls back to the start of the file."""
    total = os.path.getsize(pcm_path) // 4
    n = min(total, SCAN_SEC * SAMPLE_RATE)
    with open(pcm_path, "rb") as f:
        a = array("f")
        a.frombytes(f.read(n * 4))
    rms = [math.sqrt(math.fsum(x * x for x in a[i:i + FRAME]) / FRAME) for i in range(0, len(a) - FRAME + 1, FRAME)]
    if not rms:
        return 0, min(total, window_sec * SAMPLE_RATE)
    quiet = sorted(rms)[len(rms) // 10]
    threshold = max(SPEECH_RMS_MIN, quiet * 4)
    first = next((i for i, v in enumerate(rms) if v >= threshold), 0)
    start = max(0, first * FRAME - SAMPLE_RATE // 2)          # keep 0.5 s before the onset
    start = min(start, max(0, total - window_sec * SAMPLE_RATE))
    return start, min(window_sec * SAMPLE_RATE, total - start)
