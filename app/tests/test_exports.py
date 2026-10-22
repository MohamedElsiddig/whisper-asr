import json

from whisper_app.exports import to_srt, to_timestamped, to_vtt, ts_short

SEGS = [{"idx": 0, "start": 5.2, "end": 7.25, "text": "مرحبا"},
        {"idx": 1, "start": 3725.0, "end": 3727.5, "text": "access to GoDaddy"}]


def test_timestamp_formats():
    assert ts_short(0) == "00:00" and ts_short(65.9) == "01:05" and ts_short(3725) == "1:02:05"
    assert to_timestamped(SEGS) == "[00:05] مرحبا\n[1:02:05] access to GoDaddy\n"
    assert to_timestamped(SEGS, "a.m4a", "ar").startswith("# Transcript: a.m4a\n# language: ar\n\n[00:05]")


def test_srt_vtt():
    assert to_srt(SEGS) == ("1\n00:00:05,200 --> 00:00:07,250\nمرحبا\n\n"
                            "2\n01:02:05,000 --> 01:02:07,500\naccess to GoDaddy\n")
    assert to_vtt(SEGS).startswith("WEBVTT\n\n00:00:05.200 --> 00:00:07.250\nمرحبا\n")


async def test_export_endpoints(h, wav):
    job = await h.wait_status((await h.upload(wav))["id"])
    base = f"/api/jobs/{job['id']}/export"
    r = await h.client.get(base + ".txt")
    assert r.text == "مرحبا\naccess to GoDaddy\n"
    assert "filename*=UTF-8''New_Recording_transcript.txt" in r.headers["content-disposition"]
    r = await h.client.get(base + ".txt", params={"timestamps": 1})
    assert "[00:00] مرحبا\n[00:01] access to GoDaddy\n" in r.text and r.text.startswith("# Transcript:")
    r = await h.client.get(base + ".srt")
    assert r.text.startswith("1\n00:00:00,000 --> 00:00:01,500\n")
    r = await h.client.get(base + ".vtt")
    assert r.text.startswith("WEBVTT") and r.headers["content-type"].startswith("text/vtt")
    d = json.loads((await h.client.get(base + ".json")).text)
    assert d["id"] == job["id"] and len(d["segments"]) == 2
    assert (await h.client.get(base + ".docx")).status_code == 404


async def test_audio_range(h, wav):
    job = await h.wait_status((await h.upload(wav))["id"])
    r = await h.client.get(f"/api/jobs/{job['id']}/audio", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100 and r.headers["content-type"] == "audio/wav"
    full = await h.client.get(f"/api/jobs/{job['id']}/audio")
    assert full.status_code == 200 and full.content[:4] == b"RIFF"
