"""Filler filter: blocklist AND short AND (chunk end or low RMS); setting filler_filter; Job.filtered_count."""
import numpy as np
import pytest

from whisper_app.fillers import filter_fillers, is_filler_text


@pytest.mark.parametrize("text", ["ترجمة نانسي قنقر", "اشتركوا في القناة", "Subtitles by the Amara.org community",
                                  "Thanks for watching!", "Amara.org", "شكراً على المشاهدة", "Sous-titres réalisés par X"])
def test_blocklist_matches(text):
    assert is_filler_text(text)


@pytest.mark.parametrize("text", ["يعني الريكوستر بيطلب شيء", "access to GoDaddy",
                                  "so I said thanks for watching the demo with us yesterday and then we moved on",  # long
                                  "ترجمة الوثيقة جاهزة"])                           # "translation" but not a credit
def test_real_speech_not_matched(text):
    assert not is_filler_text(text)


def seg(start, end, text):
    return {"idx": 0, "start": start, "end": end, "text": text}


def test_position_rules():
    loud = np.full(100, 0.1, dtype=np.float32)
    quiet = loud.copy()
    quiet[40:50] = 0.001
    segs = [seg(10, 12, "ترجمة نانسي قنقر"),        # credit text but mid-chunk over speech: kept
            seg(41, 44, "Thanks for watching"),     # low-RMS stretch: removed
            seg(88, 90, "ترجمة نانسي قنقر"),        # last 3 s of the chunk (ends at 90): removed
            seg(60, 62, "access to GoDaddy")]       # real speech: kept
    kept, removed = filter_fillers(segs, chunk_end=90.0, rms=quiet)
    assert [s["start"] for s in kept] == [10, 60] and [s["start"] for s in removed] == [41, 88]


async def test_job_counts_filtered_and_setting_toggles(h, wav):
    h.worker.segments = [{"start": 0.0, "end": 1.5, "text": "access to GoDaddy"},
                         {"start": 1.5, "end": 3.0, "text": "ترجمة نانسي قنقر"}]          # at the chunk end
    done = await h.wait_status((await h.upload(wav))["id"])
    assert [s["text"] for s in done["segments"]] == ["access to GoDaddy"] and done["filtered_count"] == 1
    assert (await h.client.get("/api/settings")).json()["filler_filter"] is True
    assert (await h.client.put("/api/settings", json={"filler_filter": None})).status_code == 422
    await h.client.put("/api/settings", json={"filler_filter": False})
    done = await h.wait_status((await h.upload(wav))["id"])
    assert len(done["segments"]) == 2 and done["filtered_count"] == 0


async def test_timestamped_download_name(h, wav):
    done = await h.wait_status((await h.upload(wav))["id"])
    base = f"/api/jobs/{done['id']}/export.txt"
    assert "New_Recording_transcript_timestamps.txt" in (await h.client.get(base, params={"timestamps": 1})).headers["content-disposition"]
    cd = (await h.client.get(base)).headers["content-disposition"]
    assert "New_Recording_transcript.txt" in cd and "timestamps" not in cd


def test_long_span_rule_decision_20():
    loud = np.full(200, 0.1, dtype=np.float32)                          # audible audio everywhere
    segs = [seg(40, 70, "ترجمة نانسي قنقر"),                            # blocklisted, 30 s mid-chunk: dropped
            seg(100, 105, "ترجمة نانسي قنقر"),                          # blocklisted, 5 s over loud audio: kept
            seg(120, 150, "يعني الريكوستر بيطلب شيء")]                   # 30 s but not blocklisted: kept
    kept, removed = filter_fillers(segs, chunk_end=190.0, rms=loud)
    assert [s["start"] for s in removed] == [40] and [s["start"] for s in kept] == [100, 120]
