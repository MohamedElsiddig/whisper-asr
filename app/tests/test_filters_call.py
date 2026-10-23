"""Decision 21: English fillers, the two-channel call rule, the mic voiced-island gate, non-destructive filtering
and POST /api/jobs/{id}/refilter."""
import numpy as np
import pytest

from whisper_app.channels import mic_threshold, voiced_islands
from whisper_app.fillers import CALL_SPAN_SEC, apply_filters, is_filler_text


@pytest.mark.parametrize("text", ["Thank you.", "thank you", "Thank you guys.", "Thanks for watching!",
                                  "Thank you for watching.", "Bye.", "Please subscribe", "you", ".", " … "])
def test_english_fillers_exact(text):
    assert is_filler_text(text)


@pytest.mark.parametrize("text", ["Okay.", "Yes.", "No.", "So you're saying we need a second reviewer?",
                                  "Thank you for the update on the budget", "Oh my God."])
def test_real_short_answers_not_blocklisted(text):
    assert not is_filler_text(text)


def seg(start, end, text, speaker="you"):
    return {"idx": 0, "start": start, "end": end, "text": text, "speaker": speaker}


def test_call_rule_two_channels_only():
    loud = np.full(400, 0.05, dtype=np.float32)
    segs = [seg(0, 240, "Thank you."), seg(330, 334, "So you're saying we need a second reviewer?"),
            seg(334, 340, "No."), seg(348, 350, "Yes."), seg(300, 330, "Oh my God."),
            seg(250, 262.3, "Okay."), seg(100, 127, "We can move the review to nextthing to sleep in the morning")]
    out = {s["text"]: s for s in apply_filters(segs, chunk_end=400, rms=loud, stereo=True)}
    assert out["Thank you."]["filter_reason"] == "filler"                  # blocklisted + long span
    assert out["Oh my God."]["filter_reason"] == "call_long_span"           # not blocklisted, 30 s, 3 words
    for keep in ("So you're saying we need a second reviewer?", "No.", "Yes.", "Okay.",
                 "We can move the review to nextthing to sleep in the morning"):
        assert not out[keep]["filtered"], keep                              # short real answers / long real speech
    mono = apply_filters([seg(300, 330, "Oh my God.", None)], chunk_end=400, rms=loud, stereo=False)
    assert not mono[0]["filtered"]                                          # call rule is two-channel only
    off = apply_filters([seg(300, 330, "Oh my God.")], chunk_end=400, rms=loud, stereo=True, call_rule_on=False)
    assert not off[0]["filtered"]
    edge = apply_filters([seg(0, CALL_SPAN_SEC - 0.1, "Oh boy.")], chunk_end=400, rms=loud, stereo=True)
    assert not edge[0]["filtered"]                                          # 19.9 s: kept


def test_mic_voiced_islands():
    rms = np.full(120, 0.0002, dtype=np.float32)
    rms[2:4] = 0.01                      # speech 2-4 s
    rms[40:43] = 0.008                   # speech 40-43 s
    rms[44:46] = 0.009                   # 1-s gap: merged with the previous island
    thr = mic_threshold(rms)
    assert thr == pytest.approx(0.001)
    assert voiced_islands(rms, 0.0, 120.0, thr) == [(0.0, 4.5), (39.5, 46.5)]   # a 2-s lead-in (< 3 s) is sent
    loud = np.full(60, 0.3, dtype=np.float32)            # continuously loud channel: threshold capped, all sent
    assert voiced_islands(loud, 0.0, 60.0, mic_threshold(loud)) == [(0.0, 60.0)]


async def _seed_call_job(h, wav, segments):
    """A finished two-channel job with stored, all-kept segments (as jobs looked before decision 21)."""
    jid = h.svc.store.create(filename="slack.webm", source="record", size_bytes=1, audio_sec=1000, language_req="en",
                             prompt="", audio_path="/nonexistent", audio_mime="audio/webm", channels=2)
    h.svc.store.reset_chunks(jid, {"you": [0, 16000 * 1000], "others": [0, 16000 * 1000]}, chunks_total=2)
    h.svc.store.merge_chunk(jid, [dict(s, idx=i) for i, s in enumerate(segments)], 2, 10.0, "en", 0.99)
    h.svc.store.finish(jid)
    h.svc.store.update(jid, audio_available=0)
    return jid


async def test_non_destructive_api_exports_and_refilter(h, wav):
    segs = [seg(0, 240, "Thank you."), seg(330, 334, "So you're saying we need a second reviewer?"),
            seg(334, 340, "No."), seg(584.8, 614.8, "Oh my God."), seg(821.8, 834.1, "Okay."),
            seg(10, 14, "We will ship the release on Friday.", "others"), seg(500, 530, "Thank you.", "others")]
    jid = await _seed_call_job(h, wav, segs)
    assert len((await h.client.get(f"/api/jobs/{jid}")).json()["segments"]) == 7      # before: all kept
    r = (await h.client.post(f"/api/jobs/{jid}/refilter")).json()
    assert r["before"] == {"kept": 7, "filtered": 0} and r["after"]["kept"] == 4 and r["after"]["filtered"] == 3
    assert sorted((x["speaker"], x["text"], x["filter_reason"]) for x in r["removed"]) == [
        ("others", "Thank you.", "filler"), ("you", "Oh my God.", "call_long_span"), ("you", "Thank you.", "filler")]
    j = (await h.client.get(f"/api/jobs/{jid}")).json()
    assert [s["text"] for s in j["segments"]] == ["We will ship the release on Friday.",
                                                  "So you're saying we need a second reviewer?", "No.", "Okay."]
    assert j["filtered_count"] == 3 and j["segment_count"] == 4
    full = (await h.client.get(f"/api/jobs/{jid}", params={"include_filtered": 1})).json()["segments"]
    assert len(full) == 7 and sum(s["filtered"] for s in full) == 3                 # originals kept in the DB
    assert {s["filter_reason"] for s in full if s["filtered"]} == {"filler", "call_long_span"}
    txt = (await h.client.get(f"/api/jobs/{jid}/export.txt", params={"timestamps": 1})).text
    assert "Thank you." not in txt and "Oh my God." not in txt and "second reviewer?" in txt       # exports: kept only
    # switching the call rule off and refiltering restores "Oh my God." (nothing was deleted)
    await h.client.put("/api/settings", json={"filler_call_rule": False})
    r = (await h.client.post(f"/api/jobs/{jid}/refilter")).json()
    assert [x["text"] for x in r["restored"]] == ["Oh my God."] and r["after"]["kept"] == 5
    assert (await h.client.post("/api/jobs/NOPE/refilter")).status_code == 404


async def test_refilter_uses_chunk_end_from_plan(h, wav):
    """Old segments have no stored chunk_end: it comes from the saved chunk plan (the blocklist chunk-end rule)."""
    jid = await _seed_call_job(h, wav, [seg(997.5, 999.5, "Thank you."), seg(500, 502, "Thank you.")])
    r = (await h.client.post(f"/api/jobs/{jid}/refilter")).json()
    assert [x["start"] for x in r["removed"]] == [997.5]                    # only the one at the chunk end


def test_generic_thank_you_over_quiet_audio_is_kept():
    quiet = np.full(900, 0.008, dtype=np.float32)        # quiet (below the low-RMS threshold), above the silence gate
    out = apply_filters([seg(833.6, 834.6, "Thank you.", "others")], chunk_end=1054, rms=quiet, stereo=True)
    assert not out[0]["filtered"]                         # 1 s, mid-chunk: a real "thank you" in a call
    out = apply_filters([seg(400, 403, "ترجمة نانسي قنقر", "others")], chunk_end=1054, rms=quiet, stereo=True)
    assert out[0]["filter_reason"] == "filler"            # a credit over quiet audio still goes
