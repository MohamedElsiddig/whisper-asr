"""P3.8 S2 quiet / whispered speech boost (design change 34): measure, plan, apply, Live lock, job JSON.

Everything here is synthetic audio: a quiet tone with a low noise floor between phrases, so the expected
gain, the SNR gate and the clipping guard are all arithmetic, not guesswork.
"""
import json
import math
import struct
import wave

import numpy as np
import pytest

from conftest import FakeWorker
from whisper_app import boost
from whisper_app.channels import GATE_RMS
from whisper_app.db import Database
from whisper_app.jobs import JobStore
from whisper_app.runner import JobRunner

SR = 16000


# ---------------------------------------------------------------- synthetic audio
def pcm_file(path, level=0.02, noise=0.0005, seconds=6.0, period=2.0, speech=1.0):
    """A `period`-second pattern: `speech` seconds of 220 Hz at `level`, the rest 3000 Hz at `noise`.

    The 1-s windows are then whole: some carry only speech (above the gate) and some only the noise
    floor (below it), so `measure()` has a real speech level, a real background and a real SNR.
    """
    n = int(seconds * SR)
    t = np.arange(n) / SR
    voice = (t % period) < speech
    a = np.zeros(n, dtype="<f4")
    a[voice] = level * np.sin(2 * np.pi * 220 * t[voice])
    a[~voice] = noise * np.sin(2 * np.pi * 3000 * t[~voice])
    a.tofile(str(path))
    return a


def write_wav(path, level=0.02, noise=0.0005, seconds=6.0, sr=SR, period=2.0, speech=1.0):
    """The same pattern as a 16-bit WAV, for the upload path (ffmpeg decodes it)."""
    n = int(seconds * sr)
    frames = bytearray()
    for i in range(n):
        t = i / sr
        v = level * math.sin(2 * math.pi * 220 * t) if (t % period) < speech \
            else noise * math.sin(2 * math.pi * 3000 * t)
        frames += struct.pack("<h", int(max(-1.0, min(1.0, v)) * 32767))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes(bytes(frames))
    return path


def peak_of(path):
    return float(np.abs(np.fromfile(str(path), dtype="<f4")).max())


CEIL = float(np.float32(boost.CLIP))      # the ceiling as it reads back from float32 PCM


def make_runner(tmp_path, opts=None):
    """A JobRunner with only what `_quiet` / `_prepare_pcm` need (no pool, broker or health)."""
    db = Database(str(tmp_path / "boost.db"))
    store = JobStore(db, 25.0)
    runner = JobRunner(store, None, None, None, str(tmp_path), 0.01, lambda: None,
                       quiet_opts=lambda: opts or {"mode": "auto", "target": 0.06, "max_gain_db": 18.0,
                                                   "min_snr_db": 12.0})
    return runner, store, db


def make_job(store, **kw):
    fields = dict(filename="quiet.wav", source="upload", size_bytes=1, audio_sec=6.0, language_req="en",
                  prompt="", audio_path="/nonexistent", audio_mime="audio/wav")
    fields.update(kw)
    return store.create(**fields)


# ---------------------------------------------------------------- measure
def test_measure_speech_background_and_peak(tmp_path):
    p = tmp_path / "a.f32"
    pcm_file(p, level=0.02, noise=0.0005)
    m = boost.measure(str(p))
    # alternating whole seconds: 220 Hz at 0.02 (speech) and 3000 Hz at 0.0005 (background)
    assert m["speech_rms"] == pytest.approx(0.02 / math.sqrt(2), rel=0.01)
    assert m["noise_rms"] == pytest.approx(0.0005 / math.sqrt(2), rel=0.01)
    assert m["peak"] == pytest.approx(0.02, rel=0.01)
    assert m["speech_sec"] == pytest.approx(3.0)          # half of the 6 s is speech


def test_measure_of_a_short_and_a_silent_file(tmp_path):
    p = tmp_path / "short.f32"
    np.zeros(100, dtype="<f4").tofile(str(p))
    m = boost.measure(str(p))
    assert m == {"speech_rms": 0.0, "noise_rms": 0.0, "peak": 0.0, "speech_sec": 0.0}
    assert boost.plan(m, {"quiet_boost": "auto"}) == {"gain_db": 0.0, "reason": "none"}


def test_measure_hears_a_whisper_below_the_silence_gate(tmp_path):
    """-50 dBFS: every 1-s window is under the silence gate, and it must still count as speech."""
    p = tmp_path / "whisper.f32"
    pcm_file(p, level=10 ** (-50 / 20), noise=0.0005)
    m = boost.measure(str(p))
    assert m["speech_rms"] < GATE_RMS                                  # the old floor called this silence
    assert m["speech_rms"] == pytest.approx(10 ** (-50 / 20) / math.sqrt(2), rel=0.02)
    assert m["speech_sec"] == pytest.approx(3.0)
    p2 = boost.plan(m, {"quiet_boost": "auto"})
    assert p2["reason"] == "boost" and p2["gain_db"] == boost.MAX_GAIN_DB   # -53 dBFS, capped at 18 dB


def test_measure_of_a_steady_tone_is_left_alone(tmp_path):
    """No contrast at all (a steady tone, a hiss): at 1-s resolution a whisper cannot be told from noise, so
    nothing is boosted — the conservative answer the old absolute gate gave for uniform audio."""
    p = tmp_path / "steady.f32"
    a = (10 ** (-50 / 20) * np.sin(2 * np.pi * 220 * np.arange(6 * SR) / SR)).astype("<f4")
    a.tofile(str(p))
    m = boost.measure(str(p))
    assert m["speech_sec"] == 0.0
    assert m["noise_rms"] == pytest.approx(10 ** (-50 / 20) / math.sqrt(2), rel=0.02)
    assert boost.plan(m, {"quiet_boost": "auto"}) == {"gain_db": 0.0, "reason": "none"}


# ---------------------------------------------------------------- plan
def measure_of(speech, noise=0.0005, peak=0.02, speech_sec=6.0):
    return {"speech_rms": speech, "noise_rms": noise, "peak": peak, "speech_sec": speech_sec}


def test_plan_quiet_and_clean_boosts_to_the_target():
    p = boost.plan(measure_of(0.02), {"quiet_boost": "auto"})
    assert p["reason"] == "boost"
    assert p["gain_db"] == pytest.approx(20 * math.log10(0.06 / 0.02), abs=0.1)     # +9.5 dB


def test_plan_loud_is_left_alone():
    # speech at/above target * 0.5 (0.03 = -30.5 dBFS) needs nothing
    assert boost.plan(measure_of(0.03), {"quiet_boost": "auto"}) == {"gain_db": 0.0, "reason": "loud"}
    assert boost.plan(measure_of(0.09), {"quiet_boost": "auto"}) == {"gain_db": 0.0, "reason": "loud"}
    # ... also in `always` mode: only the SNR gate is bypassed, never the loud check
    assert boost.plan(measure_of(0.09), {"quiet_boost": "always"})["reason"] == "loud"


def test_plan_noisy_background_is_refused():
    m = measure_of(0.02, noise=0.01)                       # 6 dB SNR: boosting would raise the hiss
    assert boost.plan(m, {"quiet_boost": "auto"}) == {"gain_db": 0.0, "reason": "noisy"}
    # the owner asked for it: `always` boosts anyway (the clipping guard still applies)
    p = boost.plan(m, {"quiet_boost": "always"})
    assert p["reason"] == "boost" and p["gain_db"] > 1


def test_plan_always_does_not_bypass_the_clipping_guard():
    m = measure_of(0.02, peak=0.5)                         # a loud transient: at most 20*log10(0.89/0.5)
    p = boost.plan(m, {"quiet_boost": "always"})
    assert p["reason"] == "boost"
    assert p["gain_db"] == pytest.approx(20 * math.log10(0.89 / 0.5), abs=0.1)      # +5.0 dB, not +9.5
    assert 0.5 * 10 ** (p["gain_db"] / 20) <= 0.89


def test_plan_marks_only_the_peak_guard_as_limited():
    assert boost.plan(measure_of(0.02, peak=0.5), {"quiet_boost": "auto"})["limited"] is True
    # the target and the max-gain cap are not a peak limit
    assert "limited" not in boost.plan(measure_of(0.02), {"quiet_boost": "auto"})
    assert "limited" not in boost.plan(measure_of(0.002, noise=0.00001), {"quiet_boost": "auto"})


def test_plan_max_gain_cap():
    p = boost.plan(measure_of(0.002, noise=0.00001), {"quiet_boost": "auto"})
    assert p["gain_db"] == 18.0 and p["reason"] == "boost"
    p = boost.plan(measure_of(0.002, noise=0.00001), {"quiet_boost": "auto", "quiet_max_gain_db": 6})
    assert p["gain_db"] == 6.0


def test_plan_below_one_db_and_off_do_nothing():
    # the clipping guard would allow under 1 dB: not worth changing the audio
    assert boost.plan(measure_of(0.02, peak=0.8), {"quiet_boost": "auto"}) == {"gain_db": 0.0, "reason": "none"}
    assert boost.plan(measure_of(0.02), {"quiet_boost": "auto", "quiet_max_gain_db": 0.5}) == \
        {"gain_db": 0.0, "reason": "none"}
    assert boost.plan(measure_of(0.02), {"quiet_boost": "off"}) == {"gain_db": 0.0, "reason": "off"}


def test_plan_without_background_counts_as_clean():
    assert boost.snr_db(measure_of(0.02, noise=0.0)) is None
    assert boost.plan(measure_of(0.02, noise=0.0), {"quiet_boost": "auto"})["reason"] == "boost"


def test_plan_settings_are_coerced(tmp_path):
    o = boost.options({"quiet_boost": "loud", "quiet_target_rms": "x", "quiet_max_gain_db": None,
                       "quiet_min_snr_db": -3})
    assert o == {"mode": "auto", "target": boost.TARGET_RMS, "max_gain_db": boost.MAX_GAIN_DB, "min_snr_db": 0.0}
    assert boost.options({})["mode"] == "auto"
    assert boost.options(o) is o                            # an already resolved dict passes through


def test_record_shape_and_levels():
    m = measure_of(0.02, noise=0.0005, peak=0.02)
    rec = boost.record(m, boost.plan(m, {"quiet_boost": "auto"}), "auto")
    assert set(rec) == {"gain_db", "rms_before", "rms_after", "snr_db", "peak", "reason", "mode", "applied"}
    assert rec["reason"] == "boost" and rec["mode"] == "auto" and rec["applied"] is True
    assert "limited" not in rec
    assert rec["rms_before"] == pytest.approx(20 * math.log10(0.02), abs=0.1)       # -34.0 dBFS
    assert rec["rms_after"] == pytest.approx(rec["rms_before"] + rec["gain_db"], abs=0.2)
    assert rec["snr_db"] == pytest.approx(20 * math.log10(0.02 / 0.0005), abs=0.1)  # 32.0 dB
    assert rec["peak"] == pytest.approx(20 * math.log10(0.02), abs=0.1)
    limited = boost.record(measure_of(0.02, peak=0.5), boost.plan(measure_of(0.02, peak=0.5), {"quiet_boost": "auto"}),
                           "auto")
    assert limited["limited"] is True
    assert boost.record(m, {"gain_db": 0.0, "reason": "none"}, "auto", applied=False)["applied"] is False
    silent = boost.record(measure_of(0.0, 0.0, 0.0), {"gain_db": 0.0, "reason": "none"}, "auto")
    assert silent["rms_before"] == boost.FLOOR_DB and silent["snr_db"] is None
    assert boost.off_record() == {"gain_db": 0.0, "reason": "off", "mode": "off", "applied": True}


def test_repair_zeroes_a_gain_that_was_never_written():
    rec = {"gain_db": 12.0, "rms_before": -34.0, "rms_after": -22.0, "snr_db": 30.0, "peak": -34.0,
           "reason": "boost", "mode": "auto", "applied": False}
    fixed, changed = boost.repair(rec)
    assert changed and fixed["gain_db"] == 0.0 and fixed["rms_after"] == fixed["rms_before"] == -34.0
    assert fixed["reason"] == "none" and fixed["applied"] is True
    assert boost.repair(fixed) == (fixed, False)                      # idempotent
    two = {"gain_db": 12.0, "applied": False,
           "lanes": {"you": {"gain_db": 12.0, "rms_before": -34.0, "reason": "boost", "applied": False},
                     "others": {"gain_db": 0.0, "reason": "loud", "applied": True}}}
    fixed2, changed2 = boost.repair(two)
    assert changed2 and fixed2["lanes"]["you"]["gain_db"] == 0.0 and fixed2["lanes"]["you"]["reason"] == "none"
    assert fixed2["lanes"]["others"]["reason"] == "loud"              # a written lane is untouched
    assert fixed2["gain_db"] == 0.0


# ---------------------------------------------------------------- apply
def test_apply_in_place_scales_and_clips(tmp_path):
    p = tmp_path / "a.f32"
    np.array([0.9, -0.9, 0.01, 0.0], dtype="<f4").tofile(str(p))
    boost.apply_in_place(str(p), 6.0)
    out = np.fromfile(str(p), dtype="<f4")
    assert out[0] == pytest.approx(CEIL) and out[1] == pytest.approx(-CEIL)
    assert out[2] == pytest.approx(0.01 * 10 ** (6 / 20), rel=1e-4)
    assert out[3] == 0.0
    boost.apply_in_place(str(p), 0.0)                        # no gain: nothing is touched
    assert np.array_equal(np.fromfile(str(p), dtype="<f4"), out)


def test_apply_never_exceeds_the_ceiling(tmp_path):
    p = tmp_path / "a.f32"
    np.full(3 * SR, 0.95, dtype="<f4").tofile(str(p))
    boost.apply_in_place(str(p), 18.0)
    assert peak_of(p) <= CEIL


def test_gain_samples_matches_apply(tmp_path):
    p = tmp_path / "a.f32"
    a = pcm_file(p, level=0.02)
    boost.apply_in_place(str(p), 12.0)
    assert np.allclose(boost.gain_samples(a, 12.0), np.fromfile(str(p), dtype="<f4"))
    assert np.array_equal(boost.gain_samples(a, 0.0), a)
    assert float(np.abs(boost.gain_samples(np.full(10, 0.9, dtype="<f4"), 18.0)).max()) <= CEIL


def test_lane_gains():
    assert boost.lane_gains(None) == {}
    assert boost.lane_gains({"gain_db": 12.0}) == {"mono": 12.0}
    # the job's lanes are named, so a lane the record does not cover reads 0 dB (never the mono gain)
    assert boost.lane_gains({"gain_db": 12.0}, ["you", "others"]) == {"mono": 12.0, "you": 0.0, "others": 0.0}
    two = {"gain_db": 12.0, "lanes": {"you": {"gain_db": 12.0}, "others": {"gain_db": 0.0}}}
    assert boost.lane_gains(two) == {"you": 12.0, "others": 0.0}
    assert boost.lane_gains(two, ["you", "others"]) == {"you": 12.0, "others": 0.0}
    one = {"gain_db": 12.0, "lanes": {"you": {"gain_db": 12.0}}}
    assert boost.lane_gains(one, ["you", "others"]) == {"you": 12.0, "others": 0.0}


# ---------------------------------------------------------------- runner: once, resume-safe
async def test_runner_boosts_once_and_never_twice(tmp_path):
    runner, store, db = make_runner(tmp_path)
    pcm = tmp_path / "q.f32"
    pcm_file(pcm, level=0.02)
    job_id = make_job(store)
    try:
        first, rms = await runner._quiet(store.row(job_id), [(None, str(pcm))])
        assert first["reason"] == "boost" and first["applied"] is True
        assert first["gain_db"] == pytest.approx(20 * math.log10(0.06 / (0.02 / math.sqrt(2))), abs=0.2)
        assert first["rms_after"] > first["rms_before"] and "lanes" not in first
        # the pre-boost 1-s RMS comes back with the record: the gates never read the boosted file again
        assert rms[0] is not None and float(rms[0].max()) == pytest.approx(0.02 / math.sqrt(2), rel=0.01)
        assert peak_of(pcm) == pytest.approx(0.02 * 10 ** (first["gain_db"] / 20), rel=0.01)
        assert json.loads(store.row(job_id)["quiet"]) == first
        boosted = peak_of(pcm)
        # a resume (or a retry on the same PCM): the record is there, so nothing is measured or applied again
        second, rms2 = await runner._quiet(store.row(job_id), [(None, str(pcm))])
        assert second == first and rms2 == [None] and peak_of(pcm) == pytest.approx(boosted, rel=1e-6)
    finally:
        db.close()


async def test_runner_off_records_off_and_measures_nothing(tmp_path):
    runner, store, db = make_runner(tmp_path, opts={"mode": "off", "target": 0.06, "max_gain_db": 18.0,
                                                    "min_snr_db": 12.0})
    pcm = tmp_path / "q.f32"
    pcm_file(pcm, level=0.02)
    job_id = make_job(store)
    try:
        rec, rms = await runner._quiet(store.row(job_id), [(None, str(pcm))])
        assert rec == {"gain_db": 0.0, "reason": "off", "mode": "off", "applied": True}
        assert rms == [None]                                           # nothing measured
        assert json.loads(store.row(job_id)["quiet"]) == rec           # the "boost off" chip has a record
        assert peak_of(pcm) == pytest.approx(0.02, rel=0.01)           # untouched
    finally:
        db.close()


async def test_runner_off_record_is_measured_again_when_the_setting_is_on(tmp_path):
    """An `off` record is not a measurement: the PCM is untouched, so a later run with the boost on boosts it."""
    pcm = tmp_path / "q.f32"
    pcm_file(pcm, level=0.02)
    off_runner, store, db = make_runner(tmp_path, opts={"mode": "off", "target": 0.06, "max_gain_db": 18.0,
                                                        "min_snr_db": 12.0})
    auto_runner, auto_store, auto_db = make_runner(tmp_path)
    job_id = make_job(store)
    try:
        await off_runner._quiet(store.row(job_id), [(None, str(pcm))])
        rec, _ = await auto_runner._quiet(auto_store.row(job_id), [(None, str(pcm))])
        assert rec["reason"] == "boost" and rec["gain_db"] > 9
    finally:
        auto_db.close()
        db.close()


async def test_runner_two_channels_keeps_a_record_per_lane(tmp_path):
    runner, store, db = make_runner(tmp_path)
    quiet_pcm, loud_pcm = tmp_path / "q.L.f32", tmp_path / "q.R.f32"
    pcm_file(quiet_pcm, level=0.02)
    pcm_file(loud_pcm, level=0.2)
    job_id = make_job(store, channels=2)
    try:
        rec, _ = await runner._quiet(store.row(job_id), [("you", str(quiet_pcm)), ("others", str(loud_pcm))])
        assert rec["reason"] == "boost" and rec["gain_db"] > 9      # the headline is the boosted lane
        assert set(rec["lanes"]) == {"you", "others"}               # keyed by speaker, both lanes
        assert rec["lanes"]["others"]["reason"] == "loud"
        assert boost.lane_gains(rec, ["you", "others"]) == {"you": rec["gain_db"], "others": 0.0}
        assert peak_of(loud_pcm) == pytest.approx(0.2, rel=0.01)    # the loud channel is not touched
    finally:
        db.close()


async def test_runner_two_channels_with_one_lane_measured_still_names_both(tmp_path):
    """A lane with no PCM must not make the boosted lane look like the mono gain."""
    runner, store, db = make_runner(tmp_path)
    quiet_pcm = tmp_path / "q.L.f32"
    pcm_file(quiet_pcm, level=0.02)
    job_id = make_job(store, channels=2)
    missing = str(tmp_path / "q.R.f32")
    try:
        rec, rms = await runner._quiet(store.row(job_id), [("you", str(quiet_pcm)), ("others", missing)])
        assert set(rec["lanes"]) == {"you"} and rec["gain_db"] > 9
        assert boost.lane_gains(rec, ["you", "others"]) == {"you": rec["gain_db"], "others": 0.0}
        assert rms[1] is None and rms[0] is not None
    finally:
        db.close()


async def test_runner_failed_apply_is_repaired_and_never_fails_the_job(tmp_path, monkeypatch):
    runner, store, db = make_runner(tmp_path)
    pcm = tmp_path / "q.f32"
    pcm_file(pcm, level=0.02)
    job_id = make_job(store)
    before = peak_of(pcm)

    def boom(path, gain):
        raise OSError("disk full")

    monkeypatch.setattr(boost, "apply_in_place", boom)
    try:
        rec, rms = await runner._quiet(store.row(job_id), [(None, str(pcm))])
        assert rec["reason"] == "none" and rec["gain_db"] == 0.0 and rec["applied"] is True
        assert rec["rms_after"] == rec["rms_before"]
        assert json.loads(store.row(job_id)["quiet"]) == rec
        assert peak_of(pcm) == pytest.approx(before, rel=1e-6)      # the samples were not touched
        assert rms[0] is not None                                   # the gates still get the original levels
    finally:
        db.close()


async def test_runner_repairs_a_record_left_unapplied(tmp_path):
    """A crash between the record and the samples reads back as no gain: never divided, never boosted twice."""
    runner, store, db = make_runner(tmp_path)
    pcm = tmp_path / "q.f32"
    pcm_file(pcm, level=0.02)
    job_id = make_job(store)
    crashed = {"gain_db": 9.5, "rms_before": -37.0, "rms_after": -27.5, "snr_db": 32.0, "peak": -34.0,
               "reason": "boost", "mode": "auto", "applied": False}
    store.update(job_id, quiet=json.dumps(crashed))
    try:
        rec, _ = await runner._quiet(store.row(job_id), [(None, str(pcm))])
        assert rec["gain_db"] == 0.0 and rec["reason"] == "none" and rec["applied"] is True
        assert peak_of(pcm) == pytest.approx(0.02, rel=0.01)        # never boosted again
        assert json.loads(store.row(job_id)["quiet"]) == rec        # the repair is persisted
    finally:
        db.close()


async def test_prepare_pcm_says_whether_it_decoded(tmp_path, wav):
    runner, store, db = make_runner(tmp_path)
    job_id = make_job(store, audio_path=str(wav), audio_sec=3.0)
    lanes = runner.lanes(job_id, 1)
    try:
        bounds, done, decoded = await runner._prepare_pcm(store.row(job_id), lanes)
        assert decoded is True and done == 0 and bounds[0] == [0, 3 * SR]
        # the PCM files and the plan are intact: a resume decodes nothing (so the boost is not re-applied)
        bounds2, done2, decoded2 = await runner._prepare_pcm(store.row(job_id), lanes)
        assert decoded2 is False and bounds2 == bounds and done2 == 0
    finally:
        db.close()


# ---------------------------------------------------------------- the job API
class PeakWorker(FakeWorker):
    """Records the peak of the PCM each transcription call was given (what the boost actually sent)."""

    def __init__(self):
        super().__init__()
        self.peaks = []

    async def transcribe(self, pcm_path, language, prompt, audio_sec, start_byte=0, length=None, model=None,
                         task="transcribe", words=False):
        a = np.fromfile(pcm_path, dtype="<f4")
        end = len(a) if length is None else (start_byte + length) // 4
        a = a[start_byte // 4:end]
        self.peaks.append(float(np.abs(a).max()) if a.size else 0.0)
        return await super().transcribe(pcm_path, language, prompt, audio_sec, start_byte, length, model, task)


async def test_quiet_job_reports_the_boost_and_sends_boosted_audio(make_harness, tmp_path):
    w = PeakWorker()
    h = await make_harness(worker=w)
    p = write_wav(tmp_path / "quiet.wav", level=0.02)
    job = await h.upload(p, language="en")
    done = await h.wait_status(job["id"])
    q = done["quiet"]
    assert q["reason"] == "boost" and q["mode"] == "auto" and q["applied"] is True
    assert q["gain_db"] == pytest.approx(20 * math.log10(0.06 / (0.02 / math.sqrt(2))), abs=0.2)
    assert q["rms_before"] < q["rms_after"] and q["snr_db"] > 12 and q["peak"] < -20
    assert "limited" not in q
    assert w.peaks and w.peaks[0] == pytest.approx(0.02 * 10 ** (q["gain_db"] / 20), rel=0.05)
    assert w.peaks[0] <= CEIL
    # the list carries the same field
    items = (await h.client.get("/api/jobs")).json()["items"]
    assert items[0]["quiet"] == q


async def test_whispered_job_is_boosted_even_under_the_silence_gate(make_harness, tmp_path):
    """-50 dBFS: every 1-s window is under GATE_RMS, and the boost must still hear it and raise the level."""
    w = PeakWorker()
    h = await make_harness(worker=w)
    level = 10 ** (-50 / 20)
    p = write_wav(tmp_path / "whisper.wav", level=level)
    job = await h.upload(p, language="en")
    done = await h.wait_status(job["id"])
    q = done["quiet"]
    assert q["reason"] == "boost" and q["gain_db"] == boost.MAX_GAIN_DB     # -53 dBFS, capped at 18 dB
    assert q["rms_before"] < 20 * math.log10(GATE_RMS)                      # quieter than the gate
    assert q["applied"] is True and "limited" not in q
    assert w.peaks and w.peaks[0] == pytest.approx(level * 10 ** (q["gain_db"] / 20), rel=0.05)
    assert w.peaks[0] <= CEIL


async def test_loud_job_is_left_alone(h, wav):
    job = await h.upload(wav, language="en")
    done = await h.wait_status(job["id"])
    assert done["quiet"]["reason"] == "loud" and done["quiet"]["gain_db"] == 0.0
    assert done["quiet"]["rms_before"] == done["quiet"]["rms_after"]


async def test_boost_off_job_records_off_without_measuring(make_harness, tmp_path):
    w = PeakWorker()
    h = await make_harness(worker=w)
    await h.client.put("/api/settings", json={"quiet_boost": "off"})
    p = write_wav(tmp_path / "quiet.wav", level=0.02)
    job = await h.upload(p, language="en")
    done = await h.wait_status(job["id"])
    assert done["quiet"] == {"gain_db": 0.0, "reason": "off", "mode": "off", "applied": True}
    assert w.peaks[0] == pytest.approx(0.02, rel=0.05)          # the audio was not touched


async def test_noisy_job_is_not_boosted(make_harness, tmp_path):
    w = PeakWorker()
    h = await make_harness(worker=w)
    # 0.007 in the pauses: under the silence gate but only ~9 dB below the speech, so the boost is refused
    p = write_wav(tmp_path / "noisy.wav", level=0.02, noise=0.007)
    job = await h.upload(p, language="en")
    done = await h.wait_status(job["id"])
    assert done["quiet"]["reason"] == "noisy" and done["quiet"]["gain_db"] == 0.0
    assert w.peaks[0] == pytest.approx(0.02, rel=0.05)


# ---------------------------------------------------------------- settings
async def test_quiet_settings_defaults_and_validation(h):
    s = (await h.client.get("/api/settings")).json()
    assert (s["quiet_boost"], s["quiet_target_rms"], s["quiet_max_gain_db"], s["quiet_min_snr_db"]) == \
        ("auto", 0.06, 18.0, 12.0)
    for bad in ({"quiet_boost": "loud"}, {"quiet_target_rms": 0}, {"quiet_target_rms": 2},
                {"quiet_max_gain_db": -1}, {"quiet_min_snr_db": 500}, {"quiet_boost": None}):
        r = await h.client.put("/api/settings", json=bad)
        assert r.status_code == 422, bad
    r = await h.client.put("/api/settings", json={"quiet_boost": "always", "quiet_max_gain_db": 12.5})
    assert r.status_code == 200
    assert r.json()["quiet_boost"] == "always" and r.json()["quiet_max_gain_db"] == 12.5


# ---------------------------------------------------------------- Live
def quiet_window(seconds, level=0.02, period=2.0, speech=1.0, noise=0.0005):
    """`seconds` in a `period`-second pattern: `speech` seconds of 220 Hz at `level`, the rest a quiet
    3000 Hz floor. A pure tone has no speech/background contrast, so the boost would measure no speech."""
    t = np.arange(int(round(seconds * SR))) / SR
    voice = (t % period) < speech
    a = np.zeros(len(t))
    a[voice] = level * np.sin(2 * np.pi * 220 * t[voice])
    a[~voice] = noise * np.sin(2 * np.pi * 3000 * t[~voice])
    return a.astype("<f4").tobytes()


async def live_create(h, **body):
    r = await h.client.post("/api/live/sessions", json={"channels": 1, "language": "en", "prompt": "", **body})
    assert r.status_code == 201, r.text
    return r.json()


async def live_send(h, sid, t0, body, channel="L"):
    return await h.client.post(f"/api/live/sessions/{sid}/audio?channel={channel}&t0={t0}", content=body,
                               headers={"Content-Type": "application/octet-stream"})


async def test_live_boost_locks_after_five_seconds_and_never_pumps(make_harness):
    w = PeakWorker()
    h = await make_harness(worker=w)
    body = await live_create(h)
    assert body["gain_db"] == 0.0 and body["quiet"] is None        # nothing measured yet
    sid = body["session_id"]
    # 4 s (2 s of speech): under the 5 s mark, sent as it is
    r = (await live_send(h, sid, 0, quiet_window(4))).json()
    assert r["gain_db"] == 0.0 and r["quiet"] is None
    assert w.peaks[-1] == pytest.approx(0.02, rel=0.02)
    # 10 s from t0=2 (4 s of new speech): measured once and locked
    r = (await live_send(h, sid, 2, quiet_window(10))).json()
    gain, quiet = r["gain_db"], r["quiet"]
    assert quiet["reason"] == "boost" and quiet["mode"] == "auto"
    assert gain == pytest.approx(20 * math.log10(0.06 / (0.02 / math.sqrt(2))), abs=0.2)
    assert w.peaks[-1] == pytest.approx(0.02 * 10 ** (gain / 20), rel=0.02)   # this window was boosted
    # a much louder window later: the gain is the session's, so the level cannot pump
    r = (await live_send(h, sid, 8, quiet_window(6, level=0.2))).json()
    assert r["gain_db"] == gain and r["quiet"] == quiet
    assert w.peaks[-1] == pytest.approx(0.2 * 10 ** (gain / 20), rel=0.02)
    # a loud first window would have needed no boost at all
    body = await live_create(h)
    sid = body["session_id"]
    r = (await live_send(h, sid, 0, quiet_window(12, level=0.2))).json()
    assert r["gain_db"] == 0.0 and r["quiet"]["reason"] == "loud"
    assert w.peaks[-1] == pytest.approx(0.2, rel=0.02)


async def test_live_boost_off_is_never_measured(make_harness):
    w = PeakWorker()
    h = await make_harness(worker=w)
    await h.client.put("/api/settings", json={"quiet_boost": "off"})
    sid = (await live_create(h))["session_id"]
    for t0 in (0, 2, 4):
        r = (await live_send(h, sid, t0, quiet_window(6))).json()
    assert r["gain_db"] == 0.0 and r["quiet"] is None
    assert w.peaks[-1] == pytest.approx(0.02, rel=0.02)


async def test_live_two_channel_lanes_are_keyed_by_speaker(make_harness):
    """A call session's per-lane records use the job's keys (you / others), never the channel letters."""
    w = PeakWorker()
    h = await make_harness(worker=w)
    sid = (await live_create(h, channels=2))["session_id"]
    body = quiet_window(10)                                         # 5 s of speech: enough to lock
    left = (await live_send(h, sid, 0, body, "L")).json()
    assert set(left["quiet"]["lanes"]) == {"you"}
    right = (await live_send(h, sid, 0, body, "R")).json()
    assert set(right["quiet"]["lanes"]) == {"you", "others"}
    assert right["quiet"]["lanes"]["others"]["reason"] == "boost"
    assert right["gain_db"] == pytest.approx(left["gain_db"])       # the same audio, the same gain
