"""Two-channel call recordings (change 14/14a): split L/R, pick the channel for language detection, RMS gate.

L = mic ("you"), R = system audio ("others"). Each channel is transcribed on its own and merged by start time.
The RMS gate keeps Whisper away from near-silent stretches of a channel (it hallucinates on silence).
"""
import asyncio

import numpy as np

from .audio import SAMPLE_RATE, DecodeError

SPEAKERS = ("you", "others")          # L, R
LABEL = {"you": "You", "others": "Others"}
GATE_RMS = 0.006                      # ~ -44 dBFS: below this a 1-s window counts as silent


async def split_stereo(src: str, left: str, right: str) -> float:
    """Decode a stereo file into two float32 16 kHz mono PCM files (L, R). Returns seconds per channel."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", src, "-vn",
        "-filter_complex", "[0:a]channelsplit=channel_layout=stereo[L][R]",
        "-map", "[L]", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", left,
        "-map", "[R]", "-ac", "1", "-ar", str(SAMPLE_RATE), "-f", "f32le", right,
        stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await asyncio.wait_for(proc.communicate(), 4 * 3600)
    if proc.returncode != 0:
        raise DecodeError("could not split the stereo recording: " + err.decode(errors="replace").strip()[-300:])
    import os
    size = min(os.path.getsize(left), os.path.getsize(right))
    if size < 4:
        raise DecodeError("audio is empty")
    return size / 4 / SAMPLE_RATE


async def merge_mono(left: str, right: str, dst: str, seconds: float) -> None:
    """Two mono files -> one stereo FLAC at `dst` (L = `left` = You, R = `right` = Others), 16 kHz, `seconds` long: the
    shorter side is padded with silence (P5 `file_others`)."""
    mono = "aresample=16000,aformat=channel_layouts=mono,apad"
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", left, "-i", right, "-filter_complex",
        f"[0:a]{mono}[l];[1:a]{mono}[r];[l][r]join=inputs=2:channel_layout=stereo", "-t", f"{seconds:.3f}",
        "-f", "flac", dst, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE)
    _, err = await asyncio.wait_for(proc.communicate(), 4 * 3600)
    if proc.returncode != 0:
        raise DecodeError("could not merge the two recordings: " + err.decode(errors="replace").strip()[-300:])


def rms_and_peak(pcm_path: str) -> tuple[np.ndarray, float]:
    """Per-1-s RMS and the loudest absolute sample, in one memory-mapped pass (hours of audio are fine)."""
    a = np.memmap(pcm_path, dtype="<f4", mode="r")
    n = len(a) // SAMPLE_RATE
    out = np.empty(n + (1 if len(a) % SAMPLE_RATE else 0), dtype=np.float32)
    peak = 0.0
    step = 600  # seconds per block
    try:
        for b in range(0, n, step):
            blk = np.asarray(a[b * SAMPLE_RATE:min(n, b + step) * SAMPLE_RATE], dtype=np.float32)
            if blk.size:
                out[b:b + len(blk) // SAMPLE_RATE] = np.sqrt((blk.reshape(-1, SAMPLE_RATE) ** 2).mean(axis=1))
                peak = max(peak, float(np.abs(blk).max()))
        if len(a) % SAMPLE_RATE:
            tail = np.asarray(a[n * SAMPLE_RATE:], dtype=np.float32)
            out[-1] = float(np.sqrt((tail ** 2).mean()))
            peak = max(peak, float(np.abs(tail).max()))
    finally:
        del a
    return out, peak


def rms_per_second(pcm_path: str) -> np.ndarray:
    """RMS of each 1-s window (memory-mapped, so hours of audio are fine)."""
    return rms_and_peak(pcm_path)[0]


def speech_energy(rms: np.ndarray) -> float:
    """Energy of the windows above the gate: more speech -> larger."""
    voiced = rms[rms >= GATE_RMS]
    return float((voiced ** 2).sum())


def span_silent(rms: np.ndarray, start: float, end: float) -> bool:
    """True if every 1-s window overlapping [start, end) is below the gate."""
    lo, hi = int(start), max(int(start) + 1, int(np.ceil(end)))
    window = rms[lo:hi]
    return window.size == 0 or float(window.max()) < GATE_RMS


def gate_segments(segs: list[dict], rms: np.ndarray) -> list[dict]:
    """Drop segments that lie over a near-silent stretch of their channel (hallucinations on silence)."""
    return [s for s in segs if not span_silent(rms, s["start"], s["end"])]


# Mic (L / "you") gate, decision 21: with headphones the mic channel is near-silent most of the time and Whisper
# fills long silent windows with "Thank you." So only voiced islands of the mic channel are sent.
MIC_FLOOR_MIN = 0.001        # absolute floor for the adaptive threshold
MIC_FLOOR_X = 5.0            # threshold = max(MIC_FLOOR_MIN, 5 x the channel's 10th-percentile 1-s RMS)
MIC_GAP_SEC = 3              # a quiet run this long (or longer) is not sent
MIC_PAD_SEC = 0.5


def mic_threshold(rms: np.ndarray) -> float:
    """Adaptive noise floor: max(0.001, 5 x p10), capped at the normal silence gate (a channel that is loud all
    the time must not end up with a threshold above its own level)."""
    if not rms.size:
        return MIC_FLOOR_MIN
    return min(GATE_RMS, max(MIC_FLOOR_MIN, MIC_FLOOR_X * float(np.percentile(rms, 10))))


def voiced_islands(rms: np.ndarray, start: float, end: float, threshold: float) -> list[tuple[float, float]]:
    """(start, end) seconds of the stretches in [start, end) to send: quiet runs of >= MIC_GAP_SEC seconds below
    `threshold` are left out; islands are padded by MIC_PAD_SEC and clipped to the chunk."""
    lo, hi = int(start), int(np.ceil(end))
    quiet = rms[lo:hi] < threshold
    islands, i, n = [], 0, len(quiet)
    while i < n:
        j = i
        while j < n and quiet[j] == quiet[i]:
            j += 1
        if not (quiet[i] and j - i >= MIC_GAP_SEC):
            a, b = lo + i, lo + j
            if islands and a - islands[-1][1] < MIC_GAP_SEC:
                islands[-1] = (islands[-1][0], b)
            else:
                islands.append((a, b))
        i = j
    return [(max(start, a - MIC_PAD_SEC), min(end, b + MIC_PAD_SEC)) for a, b in islands]
