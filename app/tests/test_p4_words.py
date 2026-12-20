"""P4 S2 (docs/plans/P4-WORD-TIMES-PLAN.md): word times from the worker to the stored line to split_line. Fake workers only."""
import copy
import json

import httpx
import pytest

from speaker_fakes import FakeEngine
from test_speakers import run, seed, segs, sp, stereo  # noqa: F401 - fixtures
from whisper_app import ar_timing
from whisper_app.rules import attach_words, clean_segments
from whisper_app.speakers import split_line
from whisper_app.worker_client import OpenAICompatWorker, WorkerClient

LINE = "yes we should start with the budget, and then Sam explains the plan for next quarter today"
N = len(LINE.split())                                            # 17 words
# 11 words in 0-3.9 s, then a 0.3 s pause, then the rest: the speaker change (4.0 s) sits in that pause
WORDS = [[round(i * 0.36, 2), round(i * 0.36 + 0.3, 2)] for i in range(11)] + \
        [[round(4.2 + j * 0.55, 2), round(4.2 + j * 0.55 + 0.45, 2)] for j in range(N - 11)]
HEAD = " ".join(LINE.split()[:11])
TAIL = " ".join(LINE.split()[11:])


# ---------------------------------------------------------------- wire -> segments
def test_attach_words_hands_each_word_to_the_segment_holding_its_midpoint():
    segments = [{"start": 0.0, "end": 1.0, "text": "a b"}, {"start": 1.0, "end": 2.0, "text": "c"},
                {"start": 3.0, "end": 4.0, "text": "d"}]
    attach_words(segments, [{"word": "a", "start": 0.1, "end": 0.4}, {"word": "b", "start": 0.5, "end": 0.9},
                            {"word": "c", "start": 1.2, "end": 1.8}, {"word": "x", "start": 2.2, "end": 2.4},   # in a gap
                            {"word": "bad"}, {"word": "d", "start": 3.1, "end": 3.5}])
    assert [s.get("words") for s in segments] == [[[0.1, 0.4], [0.5, 0.9]], [[1.2, 1.8]], [[3.1, 3.5]]]
    attach_words([{"start": 0, "end": 1, "text": "a"}], None)       # no words: nothing happens


async def test_native_client_asks_for_words_and_buckets_them():
    seen = []

    def handler(request):
        seen.append(json.loads(request.headers["x-options"]))
        return httpx.Response(200, json={"language": "en", "segments": [{"start": 0, "end": 1, "text": "hi there"}],
                                         "words": [{"word": "hi", "start": 0.1, "end": 0.4},
                                                   {"word": "there", "start": 0.5, "end": 0.9}]})
    pcm = "/tmp/x.f32"
    open(pcm, "wb").write(b"\0" * 64)
    c = WorkerClient("http://mac:9001", "t" * 20, transport=httpx.MockTransport(handler))
    out = await c.transcribe(pcm, "en", "", 1.0, words=True)
    assert seen[0]["words"] is True and "words" not in out
    assert out["segments"][0]["words"] == [[0.1, 0.4], [0.5, 0.9]]
    await c.transcribe(pcm, "en", "", 1.0)
    assert "words" not in seen[1]                                    # the default request is unchanged
    await c.aclose()


async def test_openai_compat_client_sends_the_granularity_only_with_words():
    forms = []

    def handler(request):
        forms.append(request.content.decode("latin-1"))
        asked = "timestamp_granularities" in forms[-1]        # a real server answers words only when asked
        return httpx.Response(200, json={"language": "en", "text": "hi there",
                                         "segments": [{"start": 0, "end": 1, "text": "hi there"}],
                                         **({"words": [{"word": "hi", "start": 0.1, "end": 0.4},
                                                       {"word": "there", "start": 0.5, "end": 0.9}]} if asked else {})})
    pcm = "/tmp/y.f32"
    open(pcm, "wb").write(b"\0" * 64)
    c = OpenAICompatWorker("http://srv/v1", None, "m", transport=httpx.MockTransport(handler))
    out = await c.transcribe(pcm, "en", "", 1.0, words=True)
    assert forms[0].count("timestamp_granularities[]") == 2 and out["segments"][0]["words"] == [[0.1, 0.4], [0.5, 0.9]]
    out = await c.transcribe(pcm, "en", "", 1.0)
    assert "timestamp_granularities" not in forms[1] and "words" not in out["segments"][0]
    await c.aclose()


async def test_openai_compat_client_retries_without_the_field_a_server_rejects():
    forms = []

    def handler(request):
        forms.append(request.content.decode("latin-1"))
        if "timestamp_granularities" in forms[-1]:
            return httpx.Response(400, json={"error": {"message": "unknown field timestamp_granularities[]"}})
        return httpx.Response(200, json={"language": "en", "text": "hi", "segments": [{"start": 0, "end": 1, "text": "hi"}]})
    pcm = "/tmp/z.f32"
    open(pcm, "wb").write(b"\0" * 64)
    c = OpenAICompatWorker("http://srv/v1", None, "m", transport=httpx.MockTransport(handler))
    out = await c.transcribe(pcm, "en", "", 1.0, words=True)
    assert len(forms) == 2 and "response_format\"\r\n\r\nverbose_json" in forms[1] and c.verbose_ok
    assert out["segments"][0]["text"] == "hi"
    await c.aclose()


# ---------------------------------------------------------------- offsets, clamps, Arabic splitter
def test_clean_segments_shifts_and_clamps_words_with_the_line():
    out = clean_segments([{"start": 1.0, "end": 9.0, "text": "a b", "words": [[1.0, 2.0], [8.0, 9.0]]}],
                         offset=100.0, max_end=105.0)
    assert out[0]["words"] == [[101.0, 102.0], [105.0, 105.0]]


def test_the_arabic_splitter_slices_words_by_piece_and_drops_them_on_a_mismatch():
    text = "مرحبا بكم جميعا. نبدأ الاجتماع الآن وبسرعة"
    words = [[i * 1.0, i * 1.0 + 0.9] for i in range(len(text.split()))]
    out = ar_timing.split_segment({"start": 0.0, "end": float(len(words)), "text": text, "words": words})
    assert [len(p["words"]) for p in out] == [3, 4]
    assert [p["words"] for p in out] == [words[:3], words[3:]]
    out = ar_timing.split_segment({"start": 0.0, "end": 7.0, "text": text, "words": words[:-1]})
    assert all("words" not in p for p in out)


# ---------------------------------------------------------------- split_line
def seg(words=WORDS, text=LINE):
    return {"start": 0.0, "end": 8.0, "text": text, **({"words": words} if words is not None else {})}


def test_the_cut_follows_the_word_gap_not_the_text_fraction():
    turns = [(0.0, 4.0, "A"), (4.0, 8.0, "B")]
    s1 = split_line(seg(None), turns)
    assert s1[0][2].endswith("budget,")                              # S1: proportional, snapped to the comma
    out = split_line(seg(), turns)
    assert [(p[2], p[3]) for p in out] == [(HEAD, "A"), (TAIL, "B")]
    assert (out[0][0], out[0][1], out[1][0], out[1][1]) == (0.0, 4.05, 4.05, 8.0)   # the gap is the boundary


def test_a_word_gap_cut_that_leaves_a_piece_under_a_second_is_no_split():
    words = [[0.0, 0.3], [0.35, 0.6], [0.8, 2.4]] + [[2.5 + j * 0.4, 2.5 + j * 0.4 + 0.3] for j in range(N - 3)]
    s = {"start": 0.0, "end": 8.0, "text": LINE, "words": words}
    # the turn change (1.5 s) is nearest the 0.7 s gap: A would shrink to 0.7 s
    assert split_line(s, [(0.0, 1.5, "A"), (1.5, 8.0, "B")]) == []


def test_a_count_mismatch_falls_back_to_the_proportional_cut():
    turns = [(0.0, 4.0, "A"), (4.0, 8.0, "B")]
    assert split_line(seg(WORDS[:-1]), turns) == split_line(seg(None), turns)


def test_zero_length_repeat_words_give_no_gap_so_the_text_cut_is_used():
    words = [list(w) for w in WORDS]
    words[10:12] = [[3.9, 3.9], [4.0, 4.0]]                          # a repeat: zero-length, and the true gap is gone
    turns = [(0.0, 4.0, "A"), (4.0, 8.0, "B")]
    out = split_line(seg(words), turns)
    assert out and (out[0][1], out[1][0]) != (3.95, 3.95)           # not the bogus gap between the two zero-length words
    words = [list(w) for w in WORDS]
    words[11][0] = 1.0                                               # non-monotonic: the real gap is skipped too
    assert split_line(seg(words), turns) == split_line(seg(None), turns) or \
        split_line(seg(words), turns)[0][1] != 4.05


# ---------------------------------------------------------------- stored lines
INTERRUPT = [{"start": 0.0, "end": 8.0, "text": LINE, "words": WORDS},
             {"start": 10.0, "end": 14.0, "text": "I agree with the numbers",
              "words": [[10.0 + i * 0.8, 10.0 + i * 0.8 + 0.6] for i in range(5)]}]
CUT = {"mono": [(0.0, 4.0, "A"), (4.0, 8.0, "B"), (9.8, 14.2, "B")]}


def stored(sp, jid):
    return [(r["text"], json.loads(r["words"]) if r["words"] else None) for r in sp.svc.db.all(
        "SELECT text, words FROM segments WHERE job_id=? ORDER BY idx", (jid,))]


async def test_split_pieces_get_their_word_slice_and_a_rerun_joins_them_back(sp, wav):
    sp.svc.speakers.engine = FakeEngine(CUT)
    jid = seed(sp, wav, copy.deepcopy(INTERRUPT))
    assert stored(sp, jid)[0][1] == WORDS                           # times only, 2 decimals
    await run(sp, jid)
    rows = stored(sp, jid)
    assert [(t, len(w)) for t, w in rows] == [(HEAD, 11), (TAIL, N - 11), ("I agree with the numbers", 5)]
    assert rows[0][1] + rows[1][1] == WORDS
    sp.svc.speakers.engine = FakeEngine({"mono": [(0.0, 14.2, "A")]})
    await run(sp, jid, {"num": 1})
    assert stored(sp, jid)[0] == (LINE, WORDS)                       # joined back with all its words


async def test_the_api_never_returns_words(sp, wav):
    sp.svc.speakers.engine = FakeEngine(CUT)
    jid = seed(sp, wav, copy.deepcopy(INTERRUPT))
    await run(sp, jid)
    for q in ("", "?include_filtered=1"):
        body = (await sp.client.get(f"/api/jobs/{jid}{q}")).json()
        assert all("words" not in s for s in body["segments"])
    assert "words" not in json.dumps((await sp.client.get(f"/api/jobs/{jid}/speakers")).json())


# ---------------------------------------------------------------- runner
async def test_the_job_chunk_asks_for_words_and_stores_them_shifted(h, wav):
    h.worker.segments = [{"start": 0.0, "end": 2.0, "text": "hello brave world",
                          "words": [[0.1, 0.5], [0.6, 1.0], [1.1, 1.9]]}]
    job = await h.upload(wav, language="en", speakers="auto")
    done = await h.wait_status(job["id"])
    assert done["status"] == "done" and h.worker.calls[0]["words"] is True
    row = h.svc.db.one("SELECT words FROM segments WHERE job_id=?", (job["id"],))
    assert json.loads(row["words"]) == [[0.1, 0.5], [0.6, 1.0], [1.1, 1.9]]
    assert all("words" not in s for s in done["segments"])


async def test_a_job_with_no_speakers_step_does_not_ask_for_words(h, wav):
    job = await h.upload(wav, language="en", speakers="off")
    await h.wait_status(job["id"])
    assert h.worker.calls[0]["words"] is False


async def test_two_channel_merge_keeps_words(h):
    store = h.svc.store
    jid = store.create(filename="c.wav", source="upload", size_bytes=1, audio_sec=10, language_req="en", prompt="",
                       audio_path=None, audio_mime="audio/wav", channels=2)
    store.merge_chunk(jid, [{"idx": 0, "start": 5.0, "end": 6.0, "text": "b c", "speaker": "others",
                             "words": [[5.0, 5.4], [5.5, 6.0]]}], 1, 1.0, "en", 0.5)
    store.merge_chunk(jid, [{"idx": 0, "start": 1.0, "end": 2.0, "text": "a", "speaker": "you",
                             "words": [[1.0, 2.0]]}], 2, 1.0, "en", 1.0)
    got = store.segments(jid, include_filtered=True, words=True)
    assert [s["words"] for s in got] == [[[1.0, 2.0]], [[5.0, 5.4], [5.5, 6.0]]]
    assert all("words" not in s for s in store.segments(jid, include_filtered=True))


async def test_a_stereo_call_never_asks_for_words(h, tmp_path):
    from test_channels import stereo as make, upload_call
    path = make(tmp_path / "c.webm", "if(between(t,0,4),1,0)", "if(between(t,6,9),1,0)", dur=12)
    job = await upload_call(h, path, speakers="auto")
    await h.wait_status(job["id"], timeout=60)
    assert h.worker.calls and all(c["words"] is False for c in h.worker.calls)
