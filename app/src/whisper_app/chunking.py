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


def quiet_cuts(pcm_path: str, sa: int, sb: int, piece_sec: float, search_sec: float = 3) -> list[int]:
    """Boundaries `[sa, cut1, ..., sb]` (samples) splitting [sa, sb) into ~`piece_sec` pieces, each cut at the
    quietest 100 ms frame within +-`search_sec` of the nominal boundary (cloud STT pieces, P6)."""
    step = max(FRAME * 2, int(piece_sec * SAMPLE_RATE))
    search = int(search_sec * SAMPLE_RATE)
    bounds = [sa]
    with open(pcm_path, "rb") as f:
        while sb - (bounds[-1] + step) > search:
            nominal = bounds[-1] + step
            lo = max(bounds[-1] + FRAME, nominal - search)
            hi = min(sb - FRAME, nominal + search)
            bounds.append(_quietest(f, lo, hi))
    if len(bounds) > 1 and sb - bounds[-1] < SAMPLE_RATE:    # never leave a ~1 s tail piece: merge it back
        bounds.pop()
    bounds.append(sb)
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


# Bug batch (BUG-10): Auto detection votes over several windows instead of trusting one.
DETECT_WINDOWS = 3
DETECT_REGION_SEC = 90     # look for speech this far from each later probe point
MULTI_WINDOW_MIN_SEC = 2 * DETECT_SEC + 30   # a recording shorter than this gets one window only


def _first_speech(f, lo: int, hi: int, threshold: float) -> int | None:
    """Sample index of the first 100 ms frame in [lo, hi) at or above `threshold`, or None."""
    f.seek(lo * 4)
    a = array("f")
    a.frombytes(f.read(max(0, hi - lo) * 4))
    for i in range(0, len(a) - FRAME + 1, FRAME):
        if math.sqrt(math.fsum(x * x for x in a[i:i + FRAME]) / FRAME) >= threshold:
            return lo + i
    return None


def speech_windows(pcm_path: str, count: int = DETECT_WINDOWS,
                   window_sec: int = DETECT_SEC) -> list[tuple[int, int]]:
    """Up to `count` `(start_sample, n_samples)` windows of speech, spread over the recording: the first one is
    `speech_window`'s (just before the first sound), the others start at the first speech found after ~1/3 and
    ~2/3 of the file. Probe points with no speech nearby are skipped, windows never overlap, and a recording
    shorter than ~90 s gets the single first window (what detection always did)."""
    start, n = speech_window(pcm_path, window_sec)
    total = os.path.getsize(pcm_path) // 4
    wins = [(start, n)]
    if count <= 1 or total < MULTI_WINDOW_MIN_SEC * SAMPLE_RATE:
        return wins
    with open(pcm_path, "rb") as f:
        head = array("f")
        head.frombytes(f.read(min(total, SCAN_SEC * SAMPLE_RATE) * 4))
        rms = [math.sqrt(math.fsum(x * x for x in head[i:i + FRAME]) / FRAME)
               for i in range(0, len(head) - FRAME + 1, FRAME)]
        threshold = max(SPEECH_RMS_MIN, (sorted(rms)[len(rms) // 10] if rms else 0.0) * 4)
        for k in range(1, count):
            probe = max(start + n, total * k // count)
            hit = _first_speech(f, probe, min(total, probe + DETECT_REGION_SEC * SAMPLE_RATE), threshold)
            if hit is None:
                continue
            s = min(max(0, hit - SAMPLE_RATE // 2), max(0, total - window_sec * SAMPLE_RATE))
            s = max(s, wins[-1][0] + wins[-1][1])        # never overlap the previous window
            if total - s < SAMPLE_RATE:
                continue
            wins.append((s, min(window_sec * SAMPLE_RATE, total - s)))
    return wins
