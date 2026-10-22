"""Long audio: chunk planning at the quietest point, offsets, resume, progress, SSE per chunk."""
import asyncio
import json
import os
import subprocess

import pytest

from whisper_app.audio import SAMPLE_RATE
from whisper_app.chunking import plan_chunks


@pytest.fixture(scope="session")
def long_audio(tmp_path_factory):
    """40-minute tone with short silences at 903.0 s and 1795.5 s (inside the +-10 s search windows)
    and a decoy silence at 880 s (outside the window). Small Opus file; 153 MB of PCM once decoded."""
    p = tmp_path_factory.mktemp("long") / "meeting.ogg"
    vol = "volume='if(between(t,902.9,903.1)+between(t,1795.4,1795.6)+between(t,879.9,880.1),0,1)':eval=frame"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:duration=2400:sample_rate=16000",
                    "-af", vol, "-ac", "1", "-c:a", "libopus", "-b:a", "16k", str(p)], check=True)
    return p


def test_plan_cuts_at_quietest_point(long_audio, tmp_path):
    pcm = tmp_path / "x.f32"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(long_audio), "-ac", "1", "-ar", "16000", "-f", "f32le",
                    str(pcm)], check=True)
    b = plan_chunks(str(pcm))
    assert len(b) == 4 and b[0] == 0 and b[-1] == pytest.approx(2400 * SAMPLE_RATE, abs=SAMPLE_RATE)
    assert abs(b[1] / SAMPLE_RATE - 903.0) < 0.15          # not 880 (outside +-10 s), not 900 (tone)
    assert abs(b[2] / SAMPLE_RATE - 1795.5) < 0.15          # next boundary is relative to the first cut


def test_short_tail_is_merged(tmp_path):
    pcm = tmp_path / "t.f32"
    pcm.write_bytes(b"\0" * 4 * SAMPLE_RATE * 930)            # 15.5 min: 30 s tail < 60 s -> one chunk
    assert plan_chunks(str(pcm)) == [0, SAMPLE_RATE * 930]


async def test_long_job_chunks_offsets_and_events(h, long_audio):
    h.worker.segments_fn = lambda dur: [{"start": 0.0, "end": dur / 2, "text": "first half"},
                                        {"start": dur / 2, "end": dur, "text": "second half"}]
    events = h.svc.broker.subscribe()
    job = await h.upload(long_audio, language="auto")
    done = await h.wait_status(job["id"], timeout=120)
    assert done["status"] == "done" and done["chunks_total"] == 3 and done["chunks_done"] == 3
    calls = h.worker.calls
    assert [c["start_byte"] // 4 for c in calls][1:] and len(calls) == 3
    bounds = [c["start_byte"] // 4 for c in calls] + [calls[-1]["start_byte"] // 4 + calls[-1]["bytes"] // 4]
    assert sum(c["bytes"] for c in calls) == bounds[-1] * 4   # every sample sent exactly once
    assert all(c["audio_sec"] < 920 for c in calls)            # bounded worker requests
    # auto: detected once before chunking, then fixed for every chunk (decision 2a)
    assert [c["language"] for c in calls] == ["ar", "ar", "ar"] and len(h.worker.detect_calls) == 1
    segs = done["segments"]
    assert len(segs) == 6 and [s["idx"] for s in segs] == list(range(6))
    starts = [s["start"] for s in segs]
    assert starts == sorted(starts)
    for i in range(3):                                        # offsets = chunk start
        assert segs[2 * i]["start"] == pytest.approx(bounds[i] / SAMPLE_RATE, abs=0.002)
        assert segs[2 * i + 1]["end"] == pytest.approx(bounds[i + 1] / SAMPLE_RATE, abs=0.002)
    for a, b in zip(segs, segs[1:]):                           # continuous timestamps across chunk joins
        assert b["start"] == pytest.approx(a["end"], abs=0.002)
    seg_events = []
    while not events.empty():
        head, data = events.get_nowait().split("\n", 1)
        if head == "event: segments":
            seg_events.append(json.loads(data[len("data: "):]))
    assert [(e["chunks_done"], len(e["segments"])) for e in seg_events] == [(1, 2), (2, 4), (3, 6)]
    assert os.listdir(h.svc.tmp) == []                        # PCM temp file deleted after the job


async def test_cancel_between_chunks_and_progress(h, long_audio):
    gate = asyncio.Event()
    h.worker.gate = gate
    job = await h.upload(long_audio)
    await h.wait_status(job["id"], ("running",), timeout=60)
    while not h.worker.calls:
        await asyncio.sleep(0.02)
    gate.set()                      # finish chunk 1
    while (await h.client.get(f"/api/jobs/{job['id']}")).json()["chunks_done"] < 1:
        await asyncio.sleep(0.02)
    gate.clear()
    j = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert 0.3 < j["progress"] < 0.5                          # ~903 / 2400 of the audio
    await h.client.post(f"/api/jobs/{job['id']}/cancel")
    gate.set()                      # chunk 2 returns, is discarded; chunk 3 never starts
    j = await h.wait_status(job["id"])
    assert j["status"] == "cancelled" and len(h.worker.calls) == 2 and j["segment_count"] == 2


async def test_restart_resumes_from_last_chunk(make_harness, settings, fake_worker, long_audio):
    from whisper_app.main import create_app
    from conftest import Lifespan
    import httpx
    fake_worker.gate = asyncio.Event()
    h = await make_harness()
    job = await h.upload(long_audio)
    while not h.worker.calls:
        await asyncio.sleep(0.02)
    fake_worker.gate.set()
    while h.svc.store.row(job["id"])["chunks_done"] < 1:
        await asyncio.sleep(0.02)
    fake_worker.gate.clear()
    while len(h.worker.calls) < 2:
        await asyncio.sleep(0.02)
    # stop the first app's queue during chunk 2 (as on shutdown), then boot a new app instance
    for t in h.svc._tasks:
        t.cancel()
    await h.svc.runner.stop()          # job slots run as their own tasks
    await asyncio.sleep(0.05)
    calls_before = len(fake_worker.calls)
    fake_worker.gate.set()
    app2 = create_app(settings, worker=fake_worker)
    async with Lifespan(app2):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app2), base_url="http://t") as c:
            for _ in range(3000):
                j = (await c.get(f"/api/jobs/{job['id']}")).json()
                if j["status"] == "done":
                    break
                await asyncio.sleep(0.02)
    assert j["status"] == "done" and j["chunks_done"] == 3 and j["segment_count"] == 6
    resumed = fake_worker.calls[calls_before:]
    assert [c["start_byte"] > 0 for c in resumed] == [True, True]   # chunk 1 was not redone


def test_segment_end_clamped_to_chunk_end():
    from whisper_app.rules import clean_segments
    segs = clean_segments([{"start": 10.0, "end": 40.0, "text": "credits"}], offset=890.0, max_end=897.5)
    assert segs[0]["start"] == 897.5 and segs[0]["end"] == 897.5


def test_loop_across_segments_is_collapsed():
    """QA 2026-10-21: Whisper emits hallucination loops as many short identical segments
    (26 x "أجريد" in recording-2 at 16:07); collapse_repeats only saw one segment at a time."""
    from whisper_app.rules import clean_segments
    raw = [{"start": 0.0, "end": 2.0, "text": "بدي عابر"}]
    raw += [{"start": 2.0 + i * 0.4, "end": 2.4 + i * 0.4, "text": " أجريد"} for i in range(26)]
    raw += [{"start": 12.5, "end": 14.0, "text": "مثلا زي اليوم"}]
    segs = clean_segments(raw, offset=900.0)
    assert [s["text"] for s in segs] == ["بدي عابر", "أجريد", "مثلا زي اليوم"]
    assert segs[1]["start"] == 902.0 and segs[1]["end"] == 912.4          # one segment spans the whole loop
    assert [s["idx"] for s in segs] == [0, 1, 2]


def test_two_identical_segments_are_kept():
    from whisper_app.rules import clean_segments
    segs = clean_segments([{"start": 0, "end": 1, "text": "نعم"}, {"start": 1, "end": 2, "text": "نعم"}])
    assert len(segs) == 2


def test_segment_starts_stay_monotonic():
    """Seek highlighting binary-searches by start; Whisper sometimes reports a start slightly before the previous one."""
    from whisper_app.rules import clean_segments
    segs = clean_segments([{"start": 77.89, "end": 77.89, "text": "a"}, {"start": 77.85, "end": 78.19, "text": "b"}])
    assert segs[1]["start"] >= segs[0]["start"] and segs[1]["end"] == 78.19


async def test_restart_recovery_keeps_progress_of_finished_chunks(h, wav):
    """QA 2026-10-21: after `make restart` a resumed 4-chunk job showed 0 % until the next tick."""
    store = h.svc.store
    jid = store.create(filename="x.wav", source="upload", size_bytes=1, audio_sec=3600, language_req="auto",
                       prompt="", audio_path=str(wav), audio_mime="audio/wav")
    store.update(jid, status="running", chunks_done=1, chunks_total=4, progress=0.3)
    store.recover_running()
    r = store.row(jid)
    assert r["status"] == "queued" and r["progress"] == 0.25 and r["chunks_done"] == 1
