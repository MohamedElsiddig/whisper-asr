"""#70: far-field enhancement (farfield.py) - numpy only, synthetic audio, no worker, no network."""
import time
import wave
from pathlib import Path

import numpy as np
import pytest

from whisper_app import boost, farfield
from whisper_app.channels import GATE_RMS

SR = 16000


def dbfs(x: np.ndarray) -> float:
    return 20 * np.log10(max(float(np.sqrt(np.mean(x.astype(np.float64) ** 2))), 1e-9))


def amp(db: float) -> float:
    return 10 ** (db / 20)


def speech_like(sec: float, speech_db: float, noise_db: float | None = None, seed: int = 1,
                lead: float = 0.3) -> np.ndarray:
    """Band-limited noise with a syllable rhythm (0.5 s on / 0.2 s off after `lead` s of background), whose speech
    frames sit at `speech_db`, over a background hiss at `noise_db` (None = digital silence between words)."""
    rng = np.random.default_rng(seed)
    n = int(sec * SR)
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    spec[(f < 300) | (f > 3000)] = 0
    s = np.fft.irfft(spec, n)
    env = np.zeros(n)
    t = lead
    while t < sec:
        env[int(t * SR):int(min(sec, t + 0.5) * SR)] = 1.0
        t += 0.7
    voiced = env > 0
    s = s * env
    s = s / np.sqrt(np.mean(s[voiced] ** 2)) * amp(speech_db)
    if noise_db is not None:
        s = s + rng.standard_normal(n) * amp(noise_db)
    return s.astype(np.float32)


def test_gain_reaches_the_target_speech_level():
    x = speech_like(3.0, -40.0, -70.0)
    y, rec = farfield.enhance(x)
    assert rec["reason"] == "boost" and rec["speech"] is True
    assert rec["gain_db"] == pytest.approx(17.0, abs=1.0)
    assert rec["in_dbfs"] == pytest.approx(-40.0, abs=1.0) and rec["snr_db"] > 20
    voiced = np.abs(x) > 0.5 * amp(-40)
    assert dbfs(y[voiced]) == pytest.approx(-23.0 + 2.0, abs=3.0)          # the target, on the speech samples
    assert y.dtype == np.float32 and len(y) == len(x)


def test_gain_is_capped_at_24_db():
    x = speech_like(3.0, -55.0, -80.0)
    _, rec = farfield.enhance(x)
    assert rec["reason"] == "boost" and rec["gain_db"] == pytest.approx(24.0, abs=0.11)


def test_gain_respects_the_peak_ceiling_and_never_clips():
    x = speech_like(3.0, -45.0, -80.0)
    x[int(0.6 * SR)] = 0.2                                  # one loud click: the speech needs 22 dB, the peak allows ~13
    y, rec = farfield.enhance(x)
    assert rec["limited"] is True and 0 < rec["gain_db"] < 22
    assert float(np.abs(y).max()) <= boost.PEAK_CEIL + 1e-3


def test_loud_speech_is_left_alone():
    x = speech_like(3.0, -20.0, -60.0)
    y, rec = farfield.enhance(x)
    assert rec["reason"] == "ok" and rec["gain_db"] == 0.0
    assert dbfs(y) == pytest.approx(dbfs(x), abs=0.5)


def test_small_correction_is_skipped():
    _, rec = farfield.enhance(speech_like(3.0, -23.5, -60.0))
    assert rec["gain_db"] == 0.0 and rec["reason"] == "ok"


def test_guard_refuses_hiss_a_tone_and_digital_silence():
    rng = np.random.default_rng(3)
    hiss = (rng.standard_normal(3 * SR) * amp(-52)).astype(np.float32)
    tone = (amp(-50) * np.sin(2 * np.pi * 1000 * np.arange(3 * SR) / SR)).astype(np.float32)
    for x in (hiss, tone, np.zeros(3 * SR, dtype=np.float32)):
        y, rec = farfield.enhance(x)
        assert rec["reason"] in ("steady", "too_quiet") and rec["gain_db"] == 0.0 and rec["speech"] is False
        assert dbfs(y) < -45                                 # nothing was boosted
    assert farfield.enhance(hiss)[1]["reason"] == "steady" and farfield.enhance(tone)[1]["reason"] == "steady"
    assert farfield.enhance(np.zeros(3 * SR, dtype=np.float32))[1]["reason"] == "too_quiet"


def test_guard_refuses_a_whisper_under_the_floor_and_a_blip():
    _, rec = farfield.enhance(speech_like(3.0, -60.0, -90.0))
    assert rec["reason"] == "too_quiet" and rec["gain_db"] == 0.0
    blip = np.zeros(3 * SR, dtype=np.float32)
    blip[SR:SR + 2400] = (np.random.default_rng(4).standard_normal(2400) * amp(-40)).astype(np.float32)   # 0.15 s
    assert farfield.enhance(blip)[1]["reason"] == "short"


def test_a_hiss_buried_clip_is_refused_and_a_loud_one_untouched():
    _, quiet = farfield.enhance(speech_like(3.0, -50.0, -53.0))      # speech barely over the hiss, all under -44 dBFS
    assert quiet["reason"] == "steady" and quiet["speech"] is False  # speech buried in an equally loud hiss: flat spectrum
    _, loud = farfield.enhance(speech_like(3.0, -40.0, -43.0))       # as loud as the old gate accepted: untouched
    assert loud["reason"] == "ok" and loud["gain_db"] == 0.0 and loud["speech"] is True


def test_steady_loud_level_is_untouched_and_counts_as_speech():
    tone = (0.1 * np.sin(2 * np.pi * 1000 * np.arange(2 * SR) / SR)).astype(np.float32)
    y, rec = farfield.enhance(tone)
    assert rec["reason"] == "ok" and rec["speech"] is True and rec["gain_db"] == 0.0
    assert dbfs(y) == pytest.approx(dbfs(tone), abs=0.3)


def test_a_minus_50_dbfs_command_passes_where_the_old_gate_said_silent():
    x = speech_like(2.0, -50.0, -75.0)
    rms1s = np.array([np.sqrt(np.mean(x[i * SR:(i + 1) * SR] ** 2)) for i in range(2)])
    assert float(rms1s.max()) < GATE_RMS                     # the old 1-s -44 dBFS gate drops it
    y, rec = farfield.enhance(x)
    assert rec["speech"] is True and rec["reason"] == "boost" and rec["gain_db"] > 15
    assert dbfs(y) > -35


def test_highpass_removes_50_hz_and_keeps_speech_band():
    t = np.arange(3 * SR) / SR
    hum = (0.05 * np.sin(2 * np.pi * 50 * t)).astype(np.float32)
    assert dbfs(farfield.highpass(hum)) < dbfs(hum) - 30
    mid = (0.05 * np.sin(2 * np.pi * 1000 * t)).astype(np.float32)
    assert dbfs(farfield.highpass(mid)) == pytest.approx(dbfs(mid), abs=0.2)
    assert abs(float(farfield.highpass(np.full(SR, 0.2, dtype=np.float32)).mean())) < 1e-3     # DC


def test_hum_under_quiet_speech_is_removed_before_measuring():
    x = speech_like(3.0, -40.0, -75.0) + (0.02 * np.sin(2 * np.pi * 50 * np.arange(3 * SR) / SR)).astype(np.float32)
    _, rec = farfield.enhance(x)
    assert rec["reason"] == "boost" and rec["snr_db"] > 20


def test_enhance_is_fast_5s_and_30s():
    for sec, limit in ((5, 0.05), (30, 0.25)):
        x = speech_like(sec, -40.0, -65.0)
        farfield.enhance(x)                                  # warm the fft plans
        best = min(_timed(x) for _ in range(3))
        assert best < limit, f"{sec} s took {best * 1000:.0f} ms"


def _timed(x, opts=None) -> float:
    t0 = time.perf_counter()
    farfield.enhance(x, opts)
    return time.perf_counter() - t0


def test_denoise_is_off_by_default_and_reduces_noise_when_on():
    x = speech_like(4.0, -35.0, -55.0, seed=7)
    _, off = farfield.enhance(x)
    _, off2 = farfield.enhance(x, farfield.options())
    assert off["denoise_db"] == 0.0 and off2["denoise_db"] == 0.0
    assert farfield.options() == {"denoise": False}
    y, on = farfield.enhance(x, farfield.options(denoise=True))
    assert 3 <= on["snr_db"] <= 25                                # inside the window the gate runs in
    assert on["denoise_db"] > 2.0 and on["reason"] == "boost" and len(y) == len(x)


def test_denoise_gate_attenuates_the_background_only():
    x = speech_like(4.0, -35.0, -55.0, seed=8)
    z = farfield.denoise(x)
    quiet_part = slice(0, int(0.25 * SR))                         # the lead-in is background only
    assert dbfs(z[quiet_part]) < dbfs(x[quiet_part]) - 3
    loud = slice(int(0.5 * SR), int(0.7 * SR))
    assert dbfs(z[loud]) > dbfs(x[loud]) - 3                      # speech is kept


def test_denoise_skips_a_clip_too_short_for_a_noise_profile():
    x = speech_like(0.5, -35.0, -55.0)
    assert farfield.denoise(x) is x


def test_denoise_only_inside_the_snr_window():
    clean = speech_like(3.0, -35.0, -90.0, seed=2)               # SNR far above 25 dB
    _, rec = farfield.enhance(clean, farfield.options(denoise=True))
    assert rec["denoise_db"] == 0.0


def test_denoise_with_a_flat_mask_reconstructs_the_signal():
    """A clip that is all noise profile (every bin under mean + 1.5 sigma is not guaranteed), so check the
    overlap-add itself: a gate that attenuates nothing must hand the signal back."""
    x = speech_like(2.0, -30.0, -90.0, seed=5)
    z = farfield.denoise(x)
    voiced = np.abs(x) > amp(-45)
    assert dbfs(z[voiced]) == pytest.approx(dbfs(x[voiced]), abs=1.0)


def test_level_dict_has_numbers_only():
    _, rec = farfield.enhance(speech_like(2.0, -40.0, -70.0))
    lv = farfield.level_of(rec)
    assert set(lv) == {"in_dbfs", "peak_dbfs", "noise_dbfs", "snr_db", "gain_db", "denoise_db", "reason", "limited", "ms"}
    assert all(isinstance(v, (int, float, bool, str, type(None))) for v in lv.values())
    assert farfield.level_of(farfield.off_record())["reason"] == "off"


def test_short_and_empty_input_never_raise():
    for n in (0, 10, 500):
        y, rec = farfield.enhance(np.zeros(n, dtype=np.float32))
        assert len(y) == n and rec["reason"] == "short"


# ---------------------------------------------------------------- reasons, short commands, non-speech sounds
def continuous_speech(sec: float, db: float, seed: int = 11, lo: float = 300.0, hi: float = 3000.0,
                      depth: float = 0.3) -> np.ndarray:
    """Speech-band noise with a 4 Hz syllable wobble and NO pauses: a command that fills the clip."""
    rng = np.random.default_rng(seed)
    n = int(sec * SR)
    spec = np.fft.rfft(rng.standard_normal(n))
    f = np.fft.rfftfreq(n, 1 / SR)
    spec[(f < lo) | (f > hi)] = 0
    s = np.fft.irfft(spec, n) * (1 + depth * np.sin(2 * np.pi * 4 * np.arange(n) / SR))
    return (s / np.sqrt(np.mean(s ** 2)) * amp(db)).astype(np.float32)


def test_reasons_are_separate_for_each_cause():
    assert farfield.enhance(speech_like(3.0, -60.0, -90.0))[1]["reason"] == "too_quiet"
    blip = np.zeros(3 * SR, dtype=np.float32)
    blip[SR:SR + 2400] = (np.random.default_rng(4).standard_normal(2400) * amp(-40)).astype(np.float32)
    assert farfield.enhance(blip)[1]["reason"] == "short"
    assert farfield.enhance(np.zeros(100, dtype=np.float32))[1]["reason"] == "short"
    # the SNR guard: speech frames only just above a noisy bed, measured against the non-speech frames
    assert set(farfield.REASONS) >= {"boost", "ok", "too_quiet", "short", "low_snr", "steady", "not_speech", "off",
                                     "error"}
    assert farfield.off_record("error")["reason"] == "error" and farfield.level_of(farfield.off_record())["reason"] == "off"


def test_low_snr_is_its_own_reason(monkeypatch):
    """Speech frames sit 6 dB over the floor by definition, so the 6 dB SNR guard is rarely reachable with natural
    audio: raise the bar to pin the branch."""
    x = speech_like(3.0, -40.0, -70.0)
    assert farfield.enhance(x)[1]["reason"] == "boost"
    monkeypatch.setattr(farfield, "MIN_SNR_DB", 60.0)
    y, rec = farfield.enhance(x)
    assert rec["reason"] == "low_snr" and rec["gain_db"] == 0.0 and rec["snr_db"] < 60


def test_a_short_quiet_command_with_no_padding_passes():
    x = continuous_speech(1.2, -50.0)                      # 1.2 s, -50 dBFS, speech from the first to the last sample
    assert not (np.sqrt(np.mean(x[:SR] ** 2)) >= GATE_RMS)  # the old gate would have dropped it
    y, rec = farfield.enhance(x)
    assert rec["reason"] == "boost" and rec["speech"] is True and rec["gain_db"] > 15
    assert dbfs(y) > -35


def test_a_flat_hiss_or_tone_of_the_same_length_is_still_refused():
    rng = np.random.default_rng(9)
    assert farfield.enhance((rng.standard_normal(int(1.2 * SR)) * amp(-50)).astype(np.float32))[1]["reason"] == "steady"
    t = np.arange(int(1.2 * SR)) / SR
    assert farfield.enhance((amp(-50) * np.sin(2 * np.pi * 1000 * t)).astype(np.float32))[1]["reason"] == "steady"
    # a flat band-limited noise without any level movement is no speech either
    assert farfield.enhance(continuous_speech(1.2, -50.0, depth=0.0))[1]["reason"] == "steady"


def _bed(sec: float, db: float = -75.0, seed: int = 21) -> np.ndarray:
    return (np.random.default_rng(seed).standard_normal(int(sec * SR)) * amp(db)).astype(np.float32)


def _place(bed: np.ndarray, burst: np.ndarray, at: float = 1.0) -> np.ndarray:
    out = bed.copy()
    i = int(at * SR)
    out[i:i + len(burst)] += burst
    return out


def _check_not_sent(x):
    y, rec = farfield.enhance(x)
    assert rec["reason"] in ("not_speech", "short") and rec["gain_db"] == 0.0 and rec["speech"] is False
    assert dbfs(y) < -40


def test_a_knock_is_not_boosted_or_sent():
    t = np.arange(int(0.3 * SR)) / SR
    knock = np.sin(2 * np.pi * 140 * t) * np.exp(-t * 18)
    _check_not_sent(_place(_bed(3.0), (knock / np.sqrt(np.mean(knock ** 2)) * amp(-48)).astype(np.float32)))


def test_a_click_train_is_not_boosted_or_sent():
    clicks = np.zeros(int(1.5 * SR), dtype=np.float32)
    clicks[::SR // 10] = 0.1
    _check_not_sent(_place(_bed(3.0), clicks))


def test_a_door_slam_is_not_boosted_or_sent():
    rng = np.random.default_rng(5)
    n = int(0.6 * SR)
    spec = np.fft.rfft(rng.standard_normal(n))
    spec[np.fft.rfftfreq(n, 1 / SR) > 250] = 0                     # a thump: all of it under 250 Hz
    slam = np.fft.irfft(spec, n) * np.exp(-np.arange(n) / SR * 8)
    _check_not_sent(_place(_bed(3.0), (slam / np.sqrt(np.mean(slam ** 2)) * amp(-47)).astype(np.float32)))


def test_a_hiss_burst_is_not_boosted_or_sent():
    rng = np.random.default_rng(6)
    burst = (rng.standard_normal(int(1.0 * SR)) * amp(-48)).astype(np.float32)        # TV static / shushing
    _check_not_sent(_place(_bed(3.0), burst))


def test_real_quiet_speech_with_low_voice_energy_still_passes():
    low = continuous_speech(2.0, -50.0, seed=3, lo=100.0, hi=3400.0)       # a deep voice: a lot of energy under 300 Hz
    y, rec = farfield.enhance(_place(_bed(3.0), low, 0.5))
    assert rec["reason"] == "boost" and rec["speech"] is True and rec["gain_db"] > 15


DATA = Path(__file__).parent / "data" / "farfield"


def _clip(name: str) -> np.ndarray:
    with wave.open(str(DATA / name)) as w:
        assert (w.getframerate(), w.getsampwidth(), w.getnchannels()) == (SR, 2, 1)
        return np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0


@pytest.mark.parametrize("name", ["en15.wav", "en18.wav", "en00.wav", "ar02.wav", "ar08.wav", "far1_en18.wav",
                                  "far1_ar11.wav", "rev04_en17.wav"])
def test_the_qa_tts_commands_that_were_refused_now_pass(name):
    """QA's TTS commands whose 300-3400 Hz share was 0.27-0.39 (bass-heavy voices, reverb): the old band guard
    refused them; they are commands and must reach the worker, boosted."""
    y, rec = farfield.enhance(_clip(name))
    assert rec["reason"] in ("boost", "ok") and rec["speech"] is True, rec
    v = _clip(name)
    yy = farfield.highpass(v)
    _, voiced = farfield._measure(yy)
    assert farfield._speech_band_ratio(yy, voiced) >= farfield.BAND_MIN + 0.05     # margin over the threshold
    assert farfield._flatness(yy, voiced) <= farfield.FLATNESS_MAX - 0.1


@pytest.mark.parametrize("name", ["noise_slam35.wav", "noise_slam50.wav", "noise_knock35.wav", "noise_knock50.wav",
                                  "noise_click35.wav"])
def test_the_qa_knocks_clicks_and_slams_get_no_gain_and_no_worker_call(name):
    y, rec = farfield.enhance(_clip(name))
    assert rec["reason"] in ("not_speech", "short") and rec["gain_db"] == 0.0, rec
    if name.endswith("50.wav"):
        assert rec["speech"] is False                         # -50 dBFS: under the old gate too, so no worker call


def test_bass_heavy_synthetic_commands_pass_and_thumps_do_not():
    rng = np.random.default_rng(12)
    n = 2 * SR
    f = np.fft.rfftfreq(n, 1 / SR)
    spec = np.fft.rfft(rng.standard_normal(n)) * np.where(f < 100, 0, 1.0 / np.maximum(f, 100))
    s = np.fft.irfft(spec, n) * (1 + 0.5 * np.sin(2 * np.pi * 4 * np.arange(n) / SR))
    s = (s / np.sqrt(np.mean(s ** 2)) * amp(-50)).astype(np.float32)
    x = _place(_bed(3.0), s, 0.5)
    y = farfield.highpass(x)
    _, voiced = farfield._measure(y)
    assert 0.2 < farfield._speech_band_ratio(y, voiced) < 0.55          # the QA corpus' worst commands sit at 0.31
    assert farfield.enhance(x)[1]["reason"] == "boost"


def test_denoise_profile_ignores_speech_frames_and_needs_half_a_second_of_background():
    x = speech_like(4.0, -35.0, -55.0, seed=7)
    y = farfield.highpass(x)
    _, voiced = farfield._measure(y)
    z = farfield.denoise(y, voiced)
    assert z is not y
    allspeech = np.ones_like(voiced)
    assert farfield.denoise(y, allspeech) is y                     # no background at all: skipped
    short_bg = voiced.copy()
    short_bg[:] = True
    short_bg[:8] = False                                           # 0.4 s of background
    assert farfield.denoise(y, short_bg) is y


def test_in_dbfs_is_the_level_before_denoise():
    x = speech_like(4.0, -35.0, -55.0, seed=7)
    _, off = farfield.enhance(x)
    _, on = farfield.enhance(x, farfield.options(denoise=True))
    assert on["denoise_db"] > 0 and on["in_dbfs"] == off["in_dbfs"]
