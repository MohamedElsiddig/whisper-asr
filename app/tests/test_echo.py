"""P4 S5: call echo (A59). F4 fixture, built synthetically: L = mic, R = system audio; the call plays on the speakers so
L carries R through a small room impulse (-20 dB, 120 ms lag). Double talk and a genuine repeat must stay visible."""
import wave

import numpy as np

from whisper_app.audio import SAMPLE_RATE
from whisper_app.echo import echo_idx

SR = SAMPLE_RATE


def speechlike(rng, seconds):
    """Noise with a ~4 Hz syllable envelope: broadband, bursty, uncorrelated between two seeds."""
    n = int(seconds * SR)
    env = np.abs(np.sin(2 * np.pi * 4 * np.arange(n) / SR + rng.uniform(0, 6))) ** 2
    return (rng.standard_normal(n) * env * 0.3).astype(np.float32)


def f4(seconds=60):
    """(L, R, segments). 0-10 s echo of a remote line; 20-30 s double talk (own speech over the echo);
    40-50 s the owner genuinely repeats the words (independent audio, same text)."""
    rng = np.random.default_rng(4)
    r = np.zeros(seconds * SR, dtype=np.float32)
    for a in (0, 20, 40):
        r[a * SR:(a + 10) * SR] = speechlike(rng, 10)
    room = np.zeros(int(0.2 * SR), dtype=np.float32)
    room[int(0.12 * SR)] = 0.1                       # 120 ms lag, -20 dB
    room[int(0.13 * SR)] = 0.04
    l = np.convolve(r, room)[:len(r)].astype(np.float32)
    l[20 * SR:30 * SR] += speechlike(rng, 10)        # the owner talks over the call
    l[40 * SR:50 * SR] = speechlike(rng, 10)         # owner says the same words, but it is their own voice
    text = "we will ship the release on friday morning"
    segs = [
        {"idx": 0, "start": 0.5, "end": 9.5, "text": text, "speaker": "others"},
        {"idx": 1, "start": 0.8, "end": 9.8, "text": text, "speaker": "you"},                     # echo
        {"idx": 2, "start": 20.5, "end": 29.5, "text": "no I disagree we need another week", "speaker": "you"},
        {"idx": 3, "start": 20.2, "end": 29.2, "text": "we need to ship the release", "speaker": "others"},
        {"idx": 4, "start": 40.5, "end": 49.5, "text": text, "speaker": "you"},                    # real repeat
        {"idx": 6, "start": 40.2, "end": 49.2, "text": text, "speaker": "others"},
        {"idx": 5, "start": 12.0, "end": 13.0, "text": "okay", "speaker": "you"},                  # too short
    ]
    return l, r, segs


def write_pcm(path, x):
    x.astype("<f4").tofile(path)
    return str(path)


def test_f4_echo_hidden_double_talk_and_real_repeat_kept(tmp_path):
    l, r, segs = f4()
    assert echo_idx(segs, write_pcm(tmp_path / "l.f32", l), write_pcm(tmp_path / "r.f32", r)) == {1}


def test_text_alone_is_not_enough_and_audio_alone_is_not_enough(tmp_path):
    l, r, segs = f4()
    lp, rp = write_pcm(tmp_path / "l.f32", l), write_pcm(tmp_path / "r.f32", r)
    # same audio echo but the words differ (double talk transcribed differently): kept
    other = [dict(s, text="completely different words about lunch plans") if s["idx"] == 1 else s for s in segs]
    assert echo_idx(other, lp, rp) == set()
    # filtered Others lines (e.g. a hallucinated filler) never explain a You line
    gone = [dict(s, filtered=True) if s["speaker"] == "others" and s["idx"] == 0 else s for s in segs]
    assert echo_idx(gone, lp, rp) == set()


def test_silent_lanes_do_not_crash(tmp_path):
    z = np.zeros(20 * SR, dtype=np.float32)
    segs = [{"idx": 0, "start": 1, "end": 5, "text": "one two three four", "speaker": "others"},
            {"idx": 1, "start": 1, "end": 5, "text": "one two three four", "speaker": "you"}]
    assert echo_idx(segs, write_pcm(tmp_path / "l.f32", z), write_pcm(tmp_path / "r.f32", z)) == set()


async def test_refilter_hides_echo_and_the_setting_restores_it(h, tmp_path):
    l, r, segs = f4()
    wavp = tmp_path / "call.wav"
    with wave.open(str(wavp), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.stack([l, r], 1) * 32767).astype("<i2").tobytes())
    n = len(l)
    jid = h.svc.store.create(filename="call.wav", source="record", size_bytes=1, audio_sec=len(l) / SR, language_req="en",
                             prompt="", audio_path=str(wavp), audio_mime="audio/wav", channels=2)
    h.svc.store.reset_chunks(jid, {"you": [0, n], "others": [0, n]}, chunks_total=2)
    h.svc.store.merge_chunk(jid, [dict(s, idx=i) for i, s in enumerate(segs)], 2, 1.0, "en", 0.99)
    h.svc.store.finish(jid)
    h.svc.store.update(jid, audio_available=1)
    res = (await h.client.post(f"/api/jobs/{jid}/refilter")).json()
    # the 1-s "okay" over silence (12 s) goes as "silent", the echo line as "echo"; nothing else
    assert sorted((x["speaker"], x["filter_reason"]) for x in res["removed"]) == [("you", "echo"), ("you", "silent")]
    assert res["after"]["by_reason"] == {"echo": 1, "silent": 1} and res["after"]["kept"] == len(segs) - 2
    job = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert job["hidden_count"] == {"you": 2, "others": 0} and job["echo_count"] == 1
    assert len(h.svc.store.segments(jid, include_filtered=True)) == len(segs)     # nothing was deleted
    assert h.svc.store.public(jid)["echo_count"] == 1              # in the job payload too (SSE), not only the detail
    # a bad lane (a truncated file makes the detector raise) never fails the refilter: the stored echo line stands
    bad = tmp_path / "bad.f32"
    bad.write_bytes(b"")
    import whisper_app.echo as echo_mod
    real = echo_mod.echo_idx
    echo_mod.echo_idx = lambda segs, a, b: real(segs, str(bad), str(bad))
    try:
        res = await h.client.post(f"/api/jobs/{jid}/refilter")
    finally:
        echo_mod.echo_idx = real
    assert res.status_code == 200 and res.json()["after"]["by_reason"] == {"echo": 1, "silent": 1}
    await h.client.put("/api/settings", json={"echo_filter": False})
    res =(await h.client.post(f"/api/jobs/{jid}/refilter")).json()
    assert len(res["restored"]) == 1 and res["after"]["kept"] == len(segs) - 1
    j = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert j["echo_count"] == 0 and j["echo_found"] == 1          # off: still found (the note), no longer hidden
    await h.client.put("/api/settings", json={"echo_filter": True})
    res = (await h.client.post(f"/api/jobs/{jid}/refilter")).json()
    assert [x["filter_reason"] for x in res["removed"]] == ["echo"]      # on again: hides exactly those lines
    assert (await h.client.get("/api/settings")).json()["echo_filter"] is True


async def test_mark_echo_counts_but_hides_only_when_on(h, tmp_path):
    l, r, segs = f4()
    lp, rp = write_pcm(tmp_path / "l.f32", l), write_pcm(tmp_path / "r.f32", r)
    for hide in (False, True):
        jid = h.svc.store.create(filename="c.wav", source="record", size_bytes=1, audio_sec=60, language_req="en",
                                 prompt="", audio_path="/nonexistent", audio_mime="audio/wav", channels=2)
        h.svc.store.merge_chunk(jid, [dict(s, idx=i) for i, s in enumerate(segs)], 2, 1.0, "en", 0.99)
        h.svc.store.finish(jid)
        await h.svc.runner._mark_echo(jid, [("you", lp), ("others", rp)], hide=hide)
        assert h.svc.store.row(jid)["echo_found"] == 1
        assert h.svc.store.public(jid)["echo_count"] == (1 if hide else 0)
