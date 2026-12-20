"""P3.8 S2: quiet / whispered speech boost (docs/plans/P38-PLAN.md, design change 34).

One **uniform** gain per lane — never per word or per chunk, so the level cannot pump. The decision is
made from 1-s RMS statistics of the decoded PCM (channels.rms_and_peak, memmapped):

  * `loud`  — speech is already at/above half the target: nothing to do (most recordings);
  * `noisy` — the background is closer than `quiet_min_snr_db` (12 dB) to the speech: boosting would
    only raise the hiss, so the recording is left alone (the transcript is better quiet than noisy);
  * `boost` — one gain that brings the speech level up to `quiet_target_rms` (0.06 ≈ -24.4 dBFS), capped
    at `quiet_max_gain_db` (18) and by the clipping guard: the loudest sample of the lane must stay
    below 0.89 (≈ -1 dBFS) after the gain;
  * `none`  — the correction would be under 1 dB, or there is no audible speech at all;
  * `off`   — `quiet_boost = off`: nothing is measured or touched.

Speech is measured against the recording's **own** background (its low decile + `SPEECH_ABOVE_NOISE_DB`),
not against the silence gate (`channels.GATE_RMS` ≈ -44 dBFS): a whispered take can have every 1-s
window under that gate, and it is exactly the recording this feature exists for. The absolute floor is
`MIN_SPEECH_RMS` (-56.5 dBFS), so a file that is only a low hiss is still left alone.

`quiet_boost = always` skips the SNR gate (a noisy recording is boosted on request) but keeps the loud
check and the clipping guard. `auto` (the default) applies the whole rule set.

What happened is stored on the job (`jobs.quiet`) and reported for Live sessions, so the UI can say what
the app did and why — a boost is never silent. Levels in the record are dBFS; `snr_db: null` means there
is no background to measure (every 1-s window carries speech, or the pauses are digital silence), which
counts as clean.

Live: the gain is measured once from the speech seen so far (>= `BOOST_MIN_SPEECH_SEC` = 5 s) and then
locked for the session (per lane), so overlapping windows get the same gain and the level never pumps.

The boost changes only what Whisper hears. The silence gate, the mic voiced-island gate and the filler
rules stay calibrated on the **original** levels (a uniform gain scales every 1-s RMS exactly, so the
runner divides the measured RMS back down instead of re-decoding), which is what keeps the decision-21
rules working on a boosted recording.

numpy only, no new dependencies; the PCM file is processed in 600-s blocks, so hours of audio are fine.
"""
import logging
import math

import numpy as np

from .audio import SAMPLE_RATE
from .channels import rms_and_peak

log = logging.getLogger(__name__)

MODES = ("auto", "off", "always")
TARGET_RMS = 0.06            # what speech is brought up to (-24.4 dBFS)
MAX_GAIN_DB = 18.0
MIN_SNR_DB = 12.0            # background closer than this to the speech: not boosted
LOUD_X = 0.5                 # speech >= target * LOUD_X (0.03, -30.5 dBFS) is loud enough
PEAK_CEIL = 0.89             # the loudest sample after the gain stays under this (-1 dBFS)
CLIP = 0.999                 # hard ceiling written into the samples (the last line of defence)
MIN_GAIN_DB = 1.0            # a smaller correction is not worth changing the audio for
MIN_SPEECH_RMS = 0.0015      # -56.5 dBFS: quieter than this is not worth boosting (and is usually hiss)
SPEECH_ABOVE_NOISE_DB = 6.0  # a window this far above the recording's low decile carries speech
FLOOR_DB = -120.0            # dBFS reported for digital silence
BLOCK_SEC = 600              # seconds per block when reading/writing the PCM file
BOOST_MIN_SPEECH_SEC = 5     # Live: measure once this much speech has been seen, then lock


def _to_db(amp: float) -> float:
    """Amplitude -> dBFS (floored, so silence is a number and not -inf in JSON)."""
    return 20.0 * math.log10(amp) if amp > 0 else FLOOR_DB


def _num(value, default: float, lo: float, hi: float) -> float:
    """A stored setting as a float in [lo, hi]; a missing/garbage value falls back to the default."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return min(hi, max(lo, float(value)))


def options(settings=None) -> dict:
    """The quiet-boost settings, coerced to safe values.

    Accepts the runtime settings dict (`quiet_boost`, `quiet_target_rms`, `quiet_max_gain_db`,
    `quiet_min_snr_db`) or an already resolved dict (a Live session snapshots one), so a corrupt stored
    value can never fail a job.
    """
    s = settings or {}
    if all(k in s for k in ("mode", "target", "max_gain_db", "min_snr_db")):
        return s
    mode = s.get("quiet_boost", "auto")
    return {"mode": mode if mode in MODES else "auto",
            "target": _num(s.get("quiet_target_rms"), TARGET_RMS, 0.001, 1.0),
            "max_gain_db": _num(s.get("quiet_max_gain_db"), MAX_GAIN_DB, 0.0, 60.0),
            "min_snr_db": _num(s.get("quiet_min_snr_db"), MIN_SNR_DB, 0.0, 120.0)}


# ---------------------------------------------------------------- measure
def measure_rms(rms, peak: float) -> dict:
    """`measure()` from 1-s RMS values: {speech_rms, noise_rms, peak, speech_sec}.

    Speech = the windows that stand `SPEECH_ABOVE_NOISE_DB` (6 dB) above the recording's low decile (a
    background estimate that still works when most of the file is speech); the background = the rest.
    Each level is the RMS of those windows, and `speech_sec` is how many speech windows there are (Live
    waits for BOOST_MIN_SPEECH_SEC of them).

    The floor is deliberately far below the silence gate (`channels.GATE_RMS` 0.006 ≈ -44 dBFS) with an
    absolute bottom at `MIN_SPEECH_RMS` (-56.5 dBFS): a whispered take where every 1-s window is under
    the gate must still be measured (and boosted) — the gate is about skipping silence, not about what
    counts as speech. A file whose 1-s level never varies (a steady tone or hiss) has no speech/background
    contrast at all: it is reported as no speech (`none`) rather than boosted, because at 1-s resolution
    there is no telling a whisper from a hiss and a boosted hiss is worse than a quiet one.
    """
    r = np.asarray(rms, dtype=np.float32).ravel()
    if not r.size:
        return {"speech_rms": 0.0, "noise_rms": 0.0, "peak": float(peak), "speech_sec": 0.0}
    base = float(np.percentile(r, 10))
    floor = max(base * 10 ** (SPEECH_ABOVE_NOISE_DB / 20.0), MIN_SPEECH_RMS)
    voiced, quiet = r[r >= floor], r[r < floor]
    if not voiced.size and base >= TARGET_RMS * LOUD_X:
        # A uniform level that is already loud (a test tone, a shout): nothing to boost, and it is not the
        # ambiguous quiet-whisper-or-hiss case — report it as speech, so the reason is `loud` and not `none`.
        voiced, quiet = r[r >= MIN_SPEECH_RMS], r[r < MIN_SPEECH_RMS]
    speech = float(np.sqrt(np.mean(voiced.astype(np.float64) ** 2))) if voiced.size else 0.0
    noise = float(np.sqrt(np.mean(quiet.astype(np.float64) ** 2))) if quiet.size else 0.0
    return {"speech_rms": speech, "noise_rms": noise, "peak": float(peak), "speech_sec": float(voiced.size)}


def measure_lane(pcm_path: str) -> tuple[dict, np.ndarray]:
    """(measure, per-1-s RMS) of a decoded PCM file, in one pass: the caller keeps the array, so the
    runner's gates and filters need no second read of the file."""
    rms, peak = rms_and_peak(pcm_path)
    return measure_rms(rms, peak), rms


def measure(pcm_path: str) -> dict:
    """{speech_rms, noise_rms, peak, speech_sec} of a decoded PCM file (one memmapped pass)."""
    return measure_lane(pcm_path)[0]


# ---------------------------------------------------------------- plan
def snr_db(m: dict) -> float | None:
    """Speech-to-background ratio; None when there is no background to measure (treated as clean)."""
    if m["speech_rms"] <= 0 or m["noise_rms"] <= 0:
        return None
    return 20.0 * math.log10(m["speech_rms"] / m["noise_rms"])


def plan(m: dict, settings=None) -> dict:
    """{gain_db, reason} for one lane: `loud` | `noisy` | `boost` | `none` | `off` (see the module docstring).

    `limited: true` rides along when the clipping guard — not the target or the max-gain cap — is what
    held the gain down, so the UI can say "peak limit".
    """
    o = options(settings)
    if o["mode"] == "off":
        return {"gain_db": 0.0, "reason": "off"}
    if m["speech_sec"] <= 0 or m["speech_rms"] <= 0:
        return {"gain_db": 0.0, "reason": "none"}          # nothing audible: nothing to boost
    if m["speech_rms"] >= o["target"] * LOUD_X:
        return {"gain_db": 0.0, "reason": "loud"}
    snr = snr_db(m)
    if o["mode"] != "always" and snr is not None and snr < o["min_snr_db"]:
        return {"gain_db": 0.0, "reason": "noisy"}
    gain = min(o["max_gain_db"], 20.0 * math.log10(o["target"] / m["speech_rms"]))
    limited = False
    if m["peak"] > 0:
        capped = 20.0 * math.log10(PEAK_CEIL / m["peak"])   # never clip
        if capped < gain:
            gain, limited = capped, True
    gain = math.floor(gain * 10) / 10.0                     # round down: the guard stays a guard
    if gain < MIN_GAIN_DB:
        return {"gain_db": 0.0, "reason": "none"}
    out = {"gain_db": gain, "reason": "boost"}
    if limited:
        out["limited"] = True
    return out


def record(m: dict, p: dict, mode: str, applied: bool = True) -> dict:
    """The `jobs.quiet` record (and the Live `quiet`): one decimal, levels in dBFS.

    `applied` is written false before the samples are touched and true once they carry the gain, so a
    crash or a failed write is never mistaken for a boost that happened. `limited` is present (and true)
    only when the clipping guard cut the gain.
    """
    factor = 10 ** (p["gain_db"] / 20.0)
    snr = snr_db(m)
    out = {"gain_db": round(p["gain_db"], 1),
           "rms_before": round(_to_db(m["speech_rms"]), 1),
           "rms_after": round(_to_db(min(1.0, m["speech_rms"] * factor)), 1),
           "snr_db": None if snr is None else round(snr, 1),
           "peak": round(_to_db(m["peak"]), 1),
           "reason": p["reason"], "mode": mode, "applied": bool(applied)}
    if p.get("limited"):
        out["limited"] = True
    return out


def off_record(mode: str = "off") -> dict:
    """The record for `quiet_boost = off`: nothing measured, nothing written (design change 34 chip)."""
    return {"gain_db": 0.0, "reason": "off", "mode": mode, "applied": True}


def unapplied(rec: dict) -> dict:
    """A lane whose planned gain was never written: no gain, no change, nothing left pending."""
    return {**rec, "gain_db": 0.0, "rms_after": rec.get("rms_before"), "reason": "none", "applied": True}


def repair(rec: dict) -> tuple[dict, bool]:
    """Zero the gains a crash left unwritten (`applied: false`); returns (record, changed).

    The record is persisted before the samples, so a crash between the two leaves `applied: false`. Such
    a lane must not have its RMS divided back as if it were boosted, and it is never boosted again (a
    partial write may already be in the file): it reads as `gain_db: 0, reason: "none"`.
    """
    lanes = rec.get("lanes")
    changed = False
    if isinstance(lanes, dict) and lanes:
        for sp, ln in list(lanes.items()):
            if isinstance(ln, dict) and ln.get("applied") is False:
                lanes[sp] = unapplied(ln)
                changed = True
        if changed:
            best = max(lanes, key=lambda k: (lanes[k] or {}).get("gain_db") or 0.0)   # L/"you" on a tie
            rec = {**{k: v for k, v in lanes[best].items() if k != "lanes"}, "lanes": lanes}
    elif rec.get("applied") is False:
        rec, changed = unapplied(rec), True
    return rec, changed


def lane_gains(quiet, speakers=None) -> dict:
    """{speaker: gain_db} for the job's lanes ({} when there is no record).

    A two-channel job's record carries the per-lane records under `lanes`; the top level is the lane
    boosted most (the one the UI shows). `speakers` names every lane of the job, so a lane the record
    does not cover (no PCM, or a failed measurement) reads as 0 dB instead of falling back to "mono" —
    which would leave the boosted lane's RMS undivided.
    """
    if not quiet:
        return {}
    lanes = quiet.get("lanes")
    if isinstance(lanes, dict) and lanes:
        out = {sp: float((rec or {}).get("gain_db") or 0.0) for sp, rec in lanes.items()}
    else:
        out = {"mono": float(quiet.get("gain_db") or 0.0)}
    for sp in speakers or ():
        out.setdefault(sp, 0.0)
    return out


# ---------------------------------------------------------------- apply
def apply_in_place(pcm_path: str, gain_db: float) -> None:
    """Multiply the whole file by one gain in 600-s blocks, clipped to ±CLIP."""
    if not gain_db:
        return
    factor = 10 ** (gain_db / 20.0)
    a = np.memmap(pcm_path, dtype="<f4", mode="r+")
    step = BLOCK_SEC * SAMPLE_RATE
    try:
        for b in range(0, len(a), step):
            blk = np.asarray(a[b:b + step], dtype=np.float32)
            if blk.size:
                a[b:b + blk.size] = np.clip(blk * factor, -CLIP, CLIP)
        a.flush()
    finally:
        del a


def gain_samples(a: np.ndarray, gain_db: float) -> np.ndarray:
    """A Live window multiplied by the session's gain, clipped to ±CLIP (same ceiling as the job path)."""
    if not gain_db:
        return a
    return np.clip(a.astype(np.float32) * (10 ** (gain_db / 20.0)), -CLIP, CLIP)


__all__ = ["MODES", "TARGET_RMS", "MAX_GAIN_DB", "MIN_SNR_DB", "PEAK_CEIL", "CLIP", "MIN_SPEECH_RMS",
           "SPEECH_ABOVE_NOISE_DB", "BOOST_MIN_SPEECH_SEC", "options", "measure", "measure_lane", "measure_rms",
           "snr_db", "plan", "record", "off_record", "unapplied", "repair", "lane_gains", "apply_in_place",
           "gain_samples"]
