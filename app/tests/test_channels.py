"""Two-channel call recordings (change 14/14a): L = You (mic), R = Others (call audio)."""
import subprocess

import pytest

from whisper_app.exports import to_srt, to_text, to_timestamped, to_vtt


def stereo(path, left: str, right: str, dur: int = 40):
    """ffmpeg stereo file from two mono lavfi expressions (volume-gated tones)."""
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=300:duration={dur}:sample_rate=16000",
                    "-f", "lavfi", "-i", f"sine=frequency=500:duration={dur}:sample_rate=16000", "-filter_complex",
                    f"[0]volume='{left}':eval=frame[l];[1]volume='{right}':eval=frame[r];[l][r]join=inputs=2:channel_layout=stereo",
                    "-c:a", "libopus", "-b:a", "48k", str(path)], check=True)
    return path


@pytest.fixture
def call_file(tmp_path):
    # You talk 0-4.5 s and 20-23.5 s; Others talk 10-14.5 s; silence elsewhere on each side (edges kept off the
    # 5-s fake-segment boundaries so codec ringing can't leak into the neighbouring window)
    return stereo(tmp_path / "call.webm", "if(between(t,0,4.5)+between(t,20,23.5),1,0)", "if(between(t,10,14.5),1,0)")


def windows(dur):
    """Fake Whisper: one 'segment' every 5 s over the whole chunk, including the silent parts."""
    return [{"start": float(t), "end": float(min(t + 5, dur)), "text": f"text at {t}"} for t in range(0, int(dur), 5)]


async def upload_call(h, path, **form):
    with open(path, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("call.webm", f, "audio/webm")},
                                data={"channels": "2", "source": "record", **form})
    assert r.status_code == 201, r.text
    return r.json()


async def test_two_channels_speaker_tags_merge_and_gate(h, call_file):
    h.worker.segments_fn = windows
    job = await upload_call(h, call_file)
    assert job["channels"] == 2
    done = await h.wait_status(job["id"], timeout=60)
    assert done["status"] == "done" and done["chunks_total"] == 2 and done["chunks_done"] == 2
    got = [(s["start"], s["speaker"]) for s in done["segments"]]
    # mic (You) channel: only its voiced islands are sent (0-5 s and 19.5-24 s, 0.5 s padding); the Others side
    # goes whole and the silence gate keeps only windows over its own speech; merged by start time
    assert got == [(0.0, "you"), (10.0, "others"), (19.5, "you")]
    assert [s["idx"] for s in done["segments"]] == sorted(s["idx"] for s in done["segments"])
    pcms = sorted(c["pcm"].rsplit(".", 2)[-2] for c in h.worker.calls)
    assert pcms == ["L", "L", "R"]                                     # each channel transcribed separately
    lcalls = [c for c in h.worker.calls if c["pcm"].endswith(".L.f32")]
    assert [round(c["start_byte"] / 4 / 16000, 1) for c in lcalls] == [0.0, 19.5]
    assert done["progress"] == 1


async def test_silent_side_is_not_sent_to_whisper(h, tmp_path):
    h.worker.segments_fn = windows
    path = stereo(tmp_path / "solo.webm", "1", "0", dur=12)            # Others side completely silent
    done = await h.wait_status((await upload_call(h, path))["id"], timeout=60)
    assert [c["pcm"].rsplit(".", 2)[-2] for c in h.worker.calls] == ["L"]
    assert {s["speaker"] for s in done["segments"]} == {"you"}


async def test_language_is_detected_on_both_sides(h, tmp_path):
    """BUG-10: a call's two channels are both listened to (a quiet lane alone proved nothing)."""
    path = stereo(tmp_path / "loud.webm", "if(between(t,0,3),1,0)", "1", dur=20)
    await h.wait_status((await upload_call(h, path, language="auto"))["id"], timeout=60)
    assert {c["pcm"].rsplit(".", 2)[-2] for c in h.worker.detect_calls} == {"L", "R"}
    assert all(c["language"] == "ar" for c in h.worker.calls)          # one detected language for both sides


async def test_mono_file_rejected_for_two_channels(h, wav):
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data={"channels": "2"})
    assert r.status_code == 422 and "stereo" in r.json()["error"]
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data={"channels": "3"})
    assert r.status_code == 422


async def test_mono_jobs_unchanged(h, wav):
    done = await h.wait_status((await h.upload(wav))["id"])
    assert done["channels"] == 1 and all(s["speaker"] is None for s in done["segments"])
    txt = (await h.client.get(f"/api/jobs/{done['id']}/export.txt", params={"timestamps": 1})).text
    assert "You:" not in txt and "[00:00] مرحبا" in txt


SEGS = [{"idx": 0, "start": 0.0, "end": 2.0, "text": "hello", "speaker": "you"},
        {"idx": 1, "start": 2.5, "end": 4.0, "text": "and more", "speaker": "you"},
        {"idx": 2, "start": 5.0, "end": 7.0, "text": "hi there", "speaker": "others"},
        {"idx": 3, "start": 65.0, "end": 66.0, "text": "bye", "speaker": "you"}]


def test_exports_with_speakers():
    assert to_timestamped(SEGS) == "[00:00] You: hello\n[00:02] You: and more\n[00:05] Others: hi there\n[01:05] You: bye\n"
    assert to_text(SEGS) == "You: hello\nand more\nOthers: hi there\nYou: bye\n"   # label at each speaker change
    assert "00:00:05,000 --> 00:00:07,000\nOthers: hi there" in to_srt(SEGS)
    assert "00:00:00.000 --> 00:00:02.000\nYou: hello" in to_vtt(SEGS)


async def test_export_endpoints_and_json_carry_speaker(h, call_file):
    h.worker.segments_fn = windows
    done = await h.wait_status((await upload_call(h, call_file))["id"], timeout=60)
    base = f"/api/jobs/{done['id']}/export"
    assert (await h.client.get(base + ".txt", params={"timestamps": 1})).text.splitlines()[3:5] == [
        "[00:00] You: text at 0", "[00:10] Others: text at 10"]
    assert [s["speaker"] for s in (await h.client.get(base + ".json")).json()["segments"]] == ["you", "others", "you"]
    assert "\nOthers: text at 10\n" in (await h.client.get(base + ".srt")).text


async def test_documents_user_message_has_speaker_lines(h, call_file):
    h.worker.segments_fn = windows
    done = await h.wait_status((await upload_call(h, call_file))["id"], timeout=60)
    msg = h.svc.docs.user_message(h.svc.store.row(done["id"]), "srs")
    assert "[00:00] You: text at 0\n[00:10] Others: text at 10\n[00:19] You: text at 0\n" in msg
    from whisper_app.docs_gen.prompts import INSTRUCTIONS
    rule = ("If lines carry `You:` / `Others:`, `You` is the recording's owner and `Others` the other participants "
            "(possibly several people): attribute statements, decisions and action-item owners accordingly; "
            "otherwise use no speaker labels.")
    for kind in ("srs", "translation"):
        assert rule in " ".join(INSTRUCTIONS[kind].split())
    assert "No speaker labels" not in INSTRUCTIONS["translation"]


async def test_two_channel_cancel(h, call_file):
    import asyncio
    h.worker.segments_fn = windows
    h.worker.gate = asyncio.Event()
    job = await upload_call(h, call_file)
    while not h.worker.calls:
        await asyncio.sleep(0.02)
    await h.client.post(f"/api/jobs/{job['id']}/cancel")
    h.worker.gate.set()
    j = await h.wait_status(job["id"], timeout=30)
    assert j["status"] == "cancelled" and len(h.worker.calls) == 1        # the R chunk never started


async def test_mic_island_segments_are_clamped_to_the_island(h, call_file):
    """QA 2026-10-22 (round 5): Whisper pads a short island to 30 s and may report an end inside the padding.
    Unclamped, a short real phrase on the mic side looked >= 20 s long and the call rule dropped it."""
    h.worker.segments_fn = lambda dur: [{"start": 0.0, "end": 25.0, "text": "okay send it"}]
    job = await upload_call(h, call_file)
    done = await h.wait_status(job["id"], timeout=60)
    you = [(s["start"], s["end"], s["text"]) for s in done["segments"] if s["speaker"] == "you"]
    islands = [(round(c["start_byte"] / 4 / 16000, 3), round((c["start_byte"] + c["bytes"]) / 4 / 16000, 3))
               for c in h.worker.calls if c["pcm"].endswith(".L.f32")]
    assert len(islands) == 2 and all(b - a < 20 for a, b in islands)
    assert you == [(a, b, "okay send it") for a, b in islands]        # both kept; each ends at its island's end
    allsegs = (await h.client.get(f"/api/jobs/{job['id']}", params={"include_filtered": 1})).json()["segments"]
    assert not [s for s in allsegs if s["speaker"] == "you" and s["filtered"]]


async def test_unsure_auto_detects_once_per_chunk_window_not_per_island(h, call_file):
    """W5: the mic lane has two voiced islands; the unsure + Auto path detects once for that chunk and reuses it."""
    h.worker.segments_fn = windows
    h.worker.detect_prob = 0.3
    h.worker.detect_probs = {"id": 0.31, "ar": 0.06, "en": 0.04}
    done = await h.wait_status((await upload_call(h, call_file, language="auto"))["id"], timeout=60)
    assert done["status"] == "done"
    lcalls = [c for c in h.worker.calls if c["pcm"].endswith(".L.f32")]
    assert len(lcalls) == 2                                                   # two islands sent
    job_votes = len(h.worker.detect_calls) - 2                                # 2 chunks (L, R) detect once each
    assert job_votes >= 1 and len(h.worker.detect_calls) == job_votes + 2
    assert {c["language"] for c in h.worker.calls} == {"ar"} and done["language"] == "ar"
