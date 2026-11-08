"""#70: far-field enhancement for Home Assistant speech-to-text (numpy only).

A voice satellite hears the owner from across the room: the speech arrives quiet, with room noise and hum under
it, and the engines (and the silence gate) were calibrated on a phone. `enhance()` runs ONCE per utterance, right
after the audio is decoded to 16 kHz mono float32 and before any engine:

  1. DC removal and a high-pass (rfft cosine taper, 0 below 60 Hz, 1 above 100 Hz): mains hum and rumble.
  2. Measure on 50 ms frames. Noise floor = the 10th-percentile frame; speech = frames at least 6 dB above it
     (and above boost.MIN_SPEECH_RMS). Speech RMS, peak, noise (RMS of the non-speech frames), SNR, speech seconds.
  3. Guard: no gain, and a reason that says why (`level.reason`):
       `too_quiet` the speech is below -56.5 dBFS;  `short` under 0.25 s of speech (or a shorter clip);
       `low_snr` the SNR is under 6 dB;  `not_speech` the speech frames do not look like speech:
         - under 100 ms of contiguous speech frames (one-frame gaps are bridged): a click or a blip;
         - under 20% of their energy in 300-8000 Hz (everything above the high-pass counts, so fricatives and a
           reverberant, bass-heavy voice stay in): a knock, a thump, a door slam;
         - a flat spectrum (flatness 0.40 or more): a hiss burst, static, a click train, a slam's broadband crack;
       `steady` a flat level with no speech/background contrast that is below the old silence gate and does
       not look like speech (no 1 dB of level movement, or the two spectral checks above) - a tone or a hiss.
     A flat recording at or above the old gate (-44 dBFS, channels.GATE_RMS) is `ok`, untouched. A flat
     recording below it that does look like speech (a short command with no pause around it, at least -56.5 dBFS
     and 0.25 s) is boosted like any other. Thresholds come from the QA corpus (TTS and real speech in every
     condition against knocks, clicks, slams, hiss, hum, fan, TV): see the constants. Music in the speech band
     cannot be told from speech by these checks; a refused clip that is loud still reaches the worker through
     the old -44 dBFS gate, exactly as with enhancement off.
  4. Optional spectral noise gate (`denoise`, default off): STFT 512/256 Hann, noise profile = the quietest 20%
     of the frames (skipped with fewer than 8), threshold = mean + 1.5 sigma per bin, attenuation floor -10 dB, a
     3x3 smoothed mask; only when the SNR is between 3 and 25 dB.
  5. One uniform gain to a -23 dBFS speech target, capped at +24 dB, skipped below 1 dB, held under
     boost.PEAK_CEIL on the loudest sample, clipped at boost.CLIP. A noisy room is never refused: more gain on
     noise is not worse than the same noise quiet.

`speech` in the record is what the engine's pre-gate uses instead of the -44 dBFS 1-s rule: the guard passed, or
the raw audio has a 1-s window above the old gate (so enhancement is never stricter than before). Only numbers
leave this module: no audio, no text.
"""
import math

import numpy as np

from . import boost
from .audio import SAMPLE_RATE
from .channels import GATE_RMS

FRAME = SAMPLE_RATE // 20          # 50 ms
HP_LO_HZ, HP_HI_HZ = 60.0, 100.0
SPEECH_ABOVE_DB = boost.SPEECH_ABOVE_NOISE_DB
MIN_SPEECH_SEC = 0.25
MIN_SNR_DB = 6.0
MIN_RUN_FRAMES = 2                 # 100 ms of contiguous speech frames (a one-frame gap is bridged)
BAND_HZ = (300.0, 8000.0)          # TTS and real speech >= 0.31 (reverb, far field), knock 0.09, slam 0.26
BAND_MIN = 0.20                    # share of the speech frames' energy in BAND_HZ
FLATNESS_MAX = 0.40                # spectral flatness: speech <= 0.36, slam 0.45-0.55, clicks/hiss/fan >= 0.52
FLAT_BIN_FROM = 4                  # flatness is measured above ~125 Hz (512-point bins)
MIN_MODULATION_DB = 1.0            # a flat recording needs this much frame-to-frame level movement to be speech
MIN_DENOISE_QUIET_SEC = 0.5        # background (non-speech) audio needed for a noise profile
TARGET_DBFS = -23.0
MAX_GAIN_DB = 24.0
MIN_GAIN_DB = boost.MIN_GAIN_DB
DENOISE_SNR = (3.0, 25.0)
STFT_N, STFT_HOP = 512, 256
NOISE_FRACTION = 0.2
MIN_NOISE_FRAMES = 8
SIGMA_K = 1.5
ATTEN_FLOOR = 10 ** (-10.0 / 20.0)

REASONS = ("boost", "ok", "too_quiet", "short", "low_snr", "steady", "not_speech", "off", "error")
LEVEL_KEYS = ("in_dbfs", "peak_dbfs", "noise_dbfs", "snr_db", "gain_db", "denoise_db", "reason", "limited", "ms")


def options(denoise: bool = False) -> dict:
    return {"denoise": bool(denoise)}


def _db(amp: float) -> float:
    return boost._to_db(float(amp))


def _rms(a: np.ndarray) -> float:
    return float(np.sqrt(np.mean(a.astype(np.float64) ** 2))) if a.size else 0.0


def highpass(x: np.ndarray) -> np.ndarray:
    """DC removal plus a zero-phase high-pass with a cosine taper from 60 to 100 Hz."""
    n = len(x)
    spec = np.fft.rfft(x - np.float32(x.mean()))
    f = np.fft.rfftfreq(n, 1.0 / SAMPLE_RATE)
    ramp = np.clip((f - HP_LO_HZ) / (HP_HI_HZ - HP_LO_HZ), 0.0, 1.0)
    spec *= (0.5 - 0.5 * np.cos(np.pi * ramp)).astype(np.float32)
    return np.fft.irfft(spec, n).astype(np.float32)


def _smooth3(m: np.ndarray) -> np.ndarray:
    """3x3 box mean over (frames, bins), edges replicated."""
    p = np.pad(m, 1, mode="edge")
    out = np.zeros_like(m)
    for dy in range(3):
        for dx in range(3):
            out += p[dy:dy + m.shape[0], dx:dx + m.shape[1]]
    return out / 9.0


def denoise(y: np.ndarray, voiced: np.ndarray | None = None) -> np.ndarray:
    """Spectral noise gate; returns `y` unchanged when there is too little background for a noise profile.

    `voiced` (the 50 ms speech-frame mask) keeps speech out of the noise profile: only STFT frames centred on
    background frames are candidates, and under MIN_DENOISE_QUIET_SEC of them the gate is skipped."""
    n, N, H = len(y), STFT_N, STFT_HOP
    L = ((n + H - 1) // H + 2) * H
    padded = np.zeros(L, dtype=np.float32)
    padded[H:H + n] = y
    win = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(N) / N)).astype(np.float32)   # periodic: 50% overlap sums to 1
    frames = np.lib.stride_tricks.sliding_window_view(padded, N)[::H] * win
    spec = np.fft.rfft(frames, axis=1)
    mag = np.abs(spec)
    energy = (mag ** 2).mean(axis=1)
    cand = np.arange(len(mag))
    if voiced is not None:
        centre = np.minimum(cand * H, max(n - 1, 0)) // FRAME           # frame i is centred on sample i*H
        quiet = (centre >= len(voiced)) | ~voiced[np.minimum(centre, len(voiced) - 1)]
        cand = cand[quiet]
        if len(cand) * H < MIN_DENOISE_QUIET_SEC * SAMPLE_RATE:
            return y
    count = max(1, int(len(cand) * NOISE_FRACTION))
    if count < MIN_NOISE_FRAMES:
        return y
    prof = mag[cand[np.argsort(energy[cand])[:count]]]
    thr = prof.mean(axis=0) + SIGMA_K * prof.std(axis=0)
    mask = _smooth3(np.where(mag > thr, 1.0, ATTEN_FLOOR).astype(np.float32))
    out_frames = np.fft.irfft(spec * mask, N, axis=1).astype(np.float32)
    out = np.zeros(L, dtype=np.float32)
    out[:len(out_frames) * H] += out_frames[:, :H].ravel()
    out[H:(len(out_frames) + 1) * H] += out_frames[:, H:].ravel()
    return out[H:H + n]


def _record(*, in_db, peak_db, noise_db, snr, gain=0.0, den=0.0, reason="ok", limited=False, speech=True) -> dict:
    def r(v):
        return None if v is None else round(float(v), 1)
    return {"in_dbfs": r(in_db), "peak_dbfs": r(peak_db), "noise_dbfs": r(noise_db), "snr_db": r(snr),
            "gain_db": r(gain), "denoise_db": r(den), "reason": reason, "limited": bool(limited),
            "speech": bool(speech)}


def off_record(reason: str = "off") -> dict:
    """The record when enhancement is off (`off`) or failed (`error`): nothing measured, the old gate applies."""
    return {**_record(in_db=None, peak_db=None, noise_db=None, snr=None, reason=reason), "speech": None}


def level_of(rec: dict) -> dict:
    """The numbers-only `level` dict for the Recent entry (drops the engine-facing `speech` flag)."""
    return {**{k: rec[k] for k in LEVEL_KEYS if k != "ms"}, "ms": rec.get("ms")}


def _measure(y: np.ndarray):
    """(frame rms, speech mask, floor) of 50 ms frames."""
    m = len(y) // FRAME
    r = np.sqrt(np.mean(y[:m * FRAME].reshape(m, FRAME).astype(np.float64) ** 2, axis=1))
    floor = max(float(np.percentile(r, 10)) * 10 ** (SPEECH_ABOVE_DB / 20.0), boost.MIN_SPEECH_RMS)
    return r, r >= floor


def _voiced_samples(y: np.ndarray, voiced: np.ndarray) -> np.ndarray:
    m = len(voiced)
    return y[:m * FRAME].reshape(m, FRAME)[voiced].ravel()


def _speech_band_ratio(y: np.ndarray, voiced: np.ndarray) -> float:
    """Share of the speech frames' energy that lies in BAND_HZ (300-8000 Hz, everything above the high-pass)."""
    v = _voiced_samples(y, voiced)
    if not v.size:
        return 0.0
    p = np.abs(np.fft.rfft(v)) ** 2
    f = np.fft.rfftfreq(len(v), 1.0 / SAMPLE_RATE)
    total = float(p.sum())
    return float(p[(f >= BAND_HZ[0]) & (f <= BAND_HZ[1])].sum()) / total if total > 0 else 0.0


def _flatness(y: np.ndarray, voiced: np.ndarray) -> float:
    """Spectral flatness (geometric / arithmetic mean of an averaged 512-point spectrum) of the speech frames:
    near 1 for hiss and impulses, small for voiced speech and for a bass-heavy thump."""
    v = _voiced_samples(y, voiced)
    n = len(v) // STFT_N
    if n < 1:
        return 0.0
    w = np.hanning(STFT_N).astype(np.float32)
    p = (np.abs(np.fft.rfft(v[:n * STFT_N].reshape(n, STFT_N) * w, axis=1)) ** 2).mean(axis=0)[FLAT_BIN_FROM:]
    mean = float(p.mean())
    return float(np.exp(np.mean(np.log(p + 1e-30)))) / mean if mean > 0 else 1.0


def _speech_like(y: np.ndarray, voiced: np.ndarray) -> bool:
    return _speech_band_ratio(y, voiced) >= BAND_MIN and _flatness(y, voiced) < FLATNESS_MAX


def _longest_run(mask: np.ndarray) -> int:
    """Longest run of True frames, a single False frame between two True ones counting as True."""
    m = np.asarray(mask, dtype=bool).copy()
    if len(m) > 2:
        m[1:-1] |= m[:-2] & m[2:]
    best = cur = 0
    for v in m.tolist():
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def _modulation_db(r: np.ndarray) -> float:
    """Frame-to-frame level movement (std of the frame levels in dB): speech moves, a tone or a hiss does not."""
    r = r[r > 0]
    return float(np.std(20.0 * np.log10(r))) if r.size > 1 else 0.0


def enhance(pcm: np.ndarray, opts: dict | None = None) -> tuple[np.ndarray, dict]:
    """(enhanced 16 kHz float32, record). See the module docstring; never raises on odd input lengths."""
    x = np.asarray(pcm, dtype=np.float32)
    opts = opts or {}
    raw_loud = bool(len(x)) and float(rms_max_1s(x)) >= GATE_RMS
    if len(x) < max(FRAME, int(MIN_SPEECH_SEC * SAMPLE_RATE)):
        return x, _record(in_db=_db(_rms(x)), peak_db=_db(float(np.abs(x).max()) if len(x) else 0.0), noise_db=None,
                          snr=None, reason="short", speech=raw_loud)
    y = highpass(x)
    r, voiced = _measure(y)
    peak = float(np.abs(y).max())

    def refuse(reason, speech_rms, noise_rms=None, snr=None):
        return y, _record(in_db=_db(speech_rms), peak_db=_db(peak), noise_db=None if noise_rms is None else _db(noise_rms),
                          snr=snr, reason=reason, speech=raw_loud)

    if not voiced.any():                      # no contrast at all: a steady level (see the docstring)
        level = _rms(y)
        if float(r.min()) >= GATE_RMS:
            return y, _record(in_db=_db(level), peak_db=_db(peak), noise_db=None, snr=None, reason="ok", speech=True)
        if level < boost.MIN_SPEECH_RMS:
            return refuse("too_quiet", level)
        voiced = np.ones(len(r), dtype=bool)
        if _modulation_db(r) < MIN_MODULATION_DB or not _speech_like(y, voiced):
            return refuse("steady", level)
    speech_rms = _rms_frames(r, voiced)
    noise_rms = _rms_frames(r, ~voiced)
    snr = None if speech_rms <= 0 or noise_rms <= 0 else 20.0 * math.log10(speech_rms / noise_rms)
    speech_sec = float(voiced.sum()) * FRAME / SAMPLE_RATE
    if speech_rms < boost.MIN_SPEECH_RMS:
        return refuse("too_quiet", speech_rms, noise_rms, snr)
    if speech_sec < MIN_SPEECH_SEC:
        return refuse("short", speech_rms, noise_rms, snr)
    if snr is not None and snr < MIN_SNR_DB:
        return refuse("low_snr", speech_rms, noise_rms, snr)
    if _longest_run(voiced) < MIN_RUN_FRAMES or not _speech_like(y, voiced):
        return refuse("not_speech", speech_rms, noise_rms, snr)
    speech_in = speech_rms                    # `in_dbfs` is the level the audio arrived at, before any denoise
    den = 0.0
    if opts.get("denoise") and snr is not None and DENOISE_SNR[0] <= snr <= DENOISE_SNR[1]:
        z = denoise(y, voiced)
        if z is not y:
            r2, _ = _measure(z)
            n2 = _rms_frames(r2, ~voiced)
            den = max(0.0, _db(noise_rms) - _db(n2)) if n2 > 0 else 0.0
            y, r, peak = z, r2, float(np.abs(z).max())
            speech_rms = _rms_frames(r, voiced)
    gain, limited = _gain(speech_rms, peak)
    out = np.clip(y * np.float32(10 ** (gain / 20.0)), -boost.CLIP, boost.CLIP) if gain else y
    return out.astype(np.float32, copy=False), _record(
        in_db=_db(speech_in), peak_db=_db(peak), noise_db=_db(noise_rms), snr=snr, gain=gain, den=den,
        reason="boost" if gain else "ok", limited=limited)


def _gain(speech_rms: float, peak: float) -> tuple[float, bool]:
    gain = min(MAX_GAIN_DB, TARGET_DBFS - _db(speech_rms))
    limited = False
    if peak > 0:
        cap = 20.0 * math.log10(boost.PEAK_CEIL / peak)
        if cap < gain:
            gain, limited = cap, True
    gain = math.floor(gain * 10) / 10.0
    return (gain, limited) if gain >= MIN_GAIN_DB else (0.0, False)


def _rms_frames(r: np.ndarray, sel: np.ndarray) -> float:
    return float(np.sqrt(np.mean(r[sel] ** 2))) if sel.any() else 0.0


def rms_max_1s(x: np.ndarray) -> float:
    """The loudest 1-s RMS window of the raw audio (what the old gate looked at; the last partial second counts)."""
    best = 0.0
    for i in range(0, len(x), SAMPLE_RATE):
        best = max(best, _rms(x[i:i + SAMPLE_RATE]))
    return best


__all__ = ["REASONS", "enhance", "options", "level_of", "off_record", "denoise", "highpass", "LEVEL_KEYS"]
