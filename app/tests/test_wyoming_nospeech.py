"""#70: Whisper's own no-speech check on audio the far-field step boosted (fake CUDA worker, no network).

A boosted clip loses the segments Whisper itself says are probably not speech (high no_speech_prob AND low
avg_logprob); real text is kept; an unboosted clip, a Parakeet answer and a worker that sends no scores are unchanged."""
import json

import httpx
import numpy as np
import pytest

from test_parakeet_routing import PK, PkSTT
from test_wyoming_listeners import WORKERS  # noqa: F401
from test_wyoming_server import one_request, text_of
from test_workers import add_remote
from test_farfield import speech_like
from whisper_app import utterance
from whisper_app.utterance import EngineRequest, ParakeetEngine, WhisperEngine, hallucinated, is_interjection
from whisper_app.worker_client import _scores
from whisper_app.wyoming_server import ListenerConfig, ListenerServer

SR = 16000
PCM = (0.1 * np.sin(2 * np.pi * 1000 * np.arange(SR) / SR)).astype(np.float32)
HALLU = {"id": 0, "start": 0.0, "end": 1.0, "text": " Thank you.", "no_speech_prob": 0.77, "avg_logprob": -0.99}   # QA tv35
REAL = {"id": 1, "start": 1.0, "end": 2.0, "text": " turn on the light", "no_speech_prob": 0.02, "avg_logprob": -0.2}


class ScoredSTT(PkSTT):
    """The worker answers the segments in `segs` (with Whisper's scores) for every Whisper request."""

    def __init__(self, segs, pk_segs=None, **kw):
        super().__init__(**kw)
        self.segs = segs
        self.pk_segs = pk_segs           # what Parakeet answers (default: PkSTT's own); scores ride along

    def __call__(self, request):
        resp = super().__call__(request)
        if not request.url.path.endswith("/audio/transcriptions") or resp.status_code != 200:
            return resp
        segs = self.pk_segs if self.requests[-1].get("model") == PK else self.segs
        if segs is None:
            return resp
        body = json.loads(resp.content)
        body["segments"] = segs
        body["text"] = " ".join(s["text"] for s in segs)
        return httpx.Response(200, json=body)


async def rig(make_harness, segs, pk_segs=None, pk_mode=None):
    stt = ScoredSTT(segs, pk_segs=pk_segs)
    stt.pk_mode = pk_mode
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    return h, stt, w, WhisperEngine(h.svc.pool, h.svc.runtime_settings, h.svc.vocabulary, h.svc.tmp)


def req(w, **kw) -> EngineRequest:
    return EngineRequest(pcm=PCM, language="en", model="large-v3", worker_id=w["id"], **kw)


def test_the_check_needs_the_worker_scores_and_a_reason_to_drop():
    assert hallucinated(HALLU) is True                                              # "Thank you." at 0.77
    assert hallucinated({"text": " موسيقى", "no_speech_prob": 0.7}) is True
    assert hallucinated({"text": "turn on the light", "no_speech_prob": 0.85}) is True       # sure it is not speech
    assert hallucinated({"text": "turn on the light", "no_speech_prob": 0.75}) is False      # unsure: real text stays
    assert hallucinated({"text": "Thank you.", "no_speech_prob": 0.5}) is False
    assert hallucinated({"text": "Thank you."}) is False                                     # no scores: nothing to judge by
    assert hallucinated(REAL) is False


def test_the_worker_scores_are_passed_through_when_numbers():
    assert _scores({"no_speech_prob": 0.5, "avg_logprob": -0.4, "x": 1}) == {"no_speech_prob": 0.5, "avg_logprob": -0.4}
    assert _scores({"no_speech_prob": "high", "avg_logprob": True}) == {}


async def test_a_boosted_clip_drops_the_hallucinated_segment_and_keeps_real_text(make_harness):
    h, stt, w, eng = await rig(make_harness, [HALLU, REAL])
    r = await eng.transcribe(req(w, boost_db=14.0))
    assert r.text == "turn on the light" and r.dropped == "no_speech" and r.silent is False


async def test_a_boosted_clip_with_only_a_hallucination_is_nothing_heard(make_harness):
    h, stt, w, eng = await rig(make_harness, [HALLU])
    r = await eng.transcribe(req(w, boost_db=14.0))
    assert r.text == "" and r.dropped == "no_speech" and r.silent is True


async def test_an_unboosted_or_barely_boosted_clip_is_unchanged(make_harness):
    h, stt, w, eng = await rig(make_harness, [HALLU, REAL])
    for gain in (0.0, 5.9):
        r = await eng.transcribe(req(w, boost_db=gain))
        assert r.text == "Thank you. turn on the light" and r.dropped is None


async def test_real_text_is_kept_when_boosted(make_harness):
    h, stt, w, eng = await rig(make_harness, [REAL])
    r = await eng.transcribe(req(w, boost_db=20.0))
    assert r.text == "turn on the light" and r.dropped is None


async def test_a_worker_without_scores_changes_nothing(make_harness):
    plain = [{"id": 0, "start": 0.0, "end": 1.0, "text": " Thank you."}]
    h, stt, w, eng = await rig(make_harness, plain)
    r = await eng.transcribe(req(w, boost_db=20.0))
    assert r.text == "Thank you." and r.dropped is None


async def test_parakeet_answers_keep_todays_behaviour(make_harness):
    """Parakeet has no such score: even a stock phrase carrying no_speech_prob 0.9 survives on a boosted clip."""
    pk = [{"id": 0, "start": 0.0, "end": 1.0, "text": " Thank you.", "no_speech_prob": 0.9, "avg_logprob": -1.2}]
    h, stt, w, eng = await rig(make_harness, [HALLU], pk_segs=pk)
    r = await ParakeetEngine(eng).transcribe(
        EngineRequest(pcm=PCM, language="en", model="parakeet-v2", worker_id=w["id"], fallback_model="turbo",
                      boost_db=20.0))
    assert [m for m, _ in stt.seq] == [PK]                       # Parakeet itself answered
    assert r.model == "parakeet-v2" and r.text == "Thank you." and r.dropped is None


async def test_a_boosted_clip_on_the_whisper_fallback_is_checked(make_harness):
    """Parakeet cannot answer (507), the Whisper fallback does and returns the hallucination: it is dropped."""
    h, stt, w, eng = await rig(make_harness, [HALLU], pk_mode="507")
    r = await ParakeetEngine(eng).transcribe(
        EngineRequest(pcm=PCM, language="en", model="parakeet-v2", worker_id=w["id"], fallback_model="turbo",
                      boost_db=20.0))
    assert [m for m, _ in stt.seq][0] == PK and r.fallback_reason == "unavailable" and r.model == "turbo"
    assert r.text == "" and r.dropped == "no_speech" and r.silent is True
    stt.seq.clear()
    r = await ParakeetEngine(eng).transcribe(                    # the same fallback on an unboosted clip: unchanged
        EngineRequest(pcm=PCM, language="en", model="parakeet-v2", worker_id=w["id"], fallback_model="turbo"))
    assert r.text == "Thank you." and r.dropped is None


async def test_the_listener_records_dropped_in_the_level_and_the_log(make_harness, caplog):
    import logging
    caplog.set_level(logging.INFO)
    h, stt, w, eng = await rig(make_harness, [HALLU])
    cfg = ListenerConfig(id="l1", name="Assist EN", port=0, language="en", model="large-v3", worker_id=w["id"])
    srv = ListenerServer(cfg, eng, host="127.0.0.1")
    await srv.start()
    try:
        quiet = (speech_like(2.0, -50.0, -75.0) * 32767).astype("<i2").tobytes()
        assert text_of(await one_request(srv.port, quiet)) == ""
    finally:
        await srv.stop()
    e = srv.recent.list()[0]
    assert e["outcome"] == "silent" and e["level"]["reason"] == "boost" and e["level"]["dropped"] == "no_speech"
    assert "dropped=no_speech" in caplog.text and "Thank you" not in caplog.text


# QA corpus regression: the measured Whisper scores (worker with large-v3) of the boosted TV/music clips and of the
# highest-scoring boosted speech segments. Speech must stay; the TV/music stock phrases must go.
TV_SEGMENTS = [("Thank you.", 0.774), ("Thank you.", 0.78), ("Thank you.", 0.83), ("Thank you.", 0.77), ("Bye.", 0.73),
               ("موسيقى", 0.81), ("موسيقى", 0.72), ("شكرا", 0.66), ("شكرا", 0.75), ("شكرا", 0.83)]
SPEECH_SEGMENTS = [("I will say to God, I will open", 0.75), ("By the way,", 0.74), ("you can...", 0.74),
                   ("We'll leave it at that. We'll", 0.74), ("But if there is a policy that", 0.73),
                   ("هل الباب الخلفي مقفل؟", 0.66), ("But if there is enough policy,", 0.66),
                   ("What is the temperature in the", 0.58), ("turn on the porch light", 0.2)]


@pytest.mark.parametrize("text,nsp", TV_SEGMENTS)
def test_the_qa_tv_and_music_segments_are_dropped(text, nsp):
    assert hallucinated({"text": f" {text}", "no_speech_prob": nsp}) is True


@pytest.mark.parametrize("text,nsp", SPEECH_SEGMENTS)
def test_the_qa_speech_segments_are_kept_with_margin(text, nsp):
    assert hallucinated({"text": f" {text}", "no_speech_prob": nsp}) is False
    assert utterance.HALLUC_NO_SPEECH_HARD - nsp >= 0.05                 # the hard threshold sits clear of speech


@pytest.mark.parametrize("name", ["noise_tv35.wav", "noise_tv50.wav"])
def test_the_qa_tv_clips_are_boosted_so_the_check_applies(name):
    import wave
    from test_farfield import DATA
    from whisper_app import farfield
    with wave.open(str(DATA / name)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768.0
    rec = farfield.enhance(x)[1]
    assert rec["reason"] == "boost" and rec["gain_db"] >= utterance.HALLUC_MIN_BOOST_DB


# turbo-ar's answers to the QA TV clips (its scores are under the 0.8 / stock-phrase bar): dropped on a boosted clip
@pytest.mark.parametrize("text", ["آآآآآآآآآآآ.", "آه.", " آه", "اااا", "هههه", "hmm", "Mmm.", "ahh", "oh oh", "aaaa"])
def test_a_pure_interjection_or_stretched_letter_is_dropped_whatever_its_score(text):
    for nsp in (0.1, 0.5, None):
        seg = {"text": text} if nsp is None else {"text": text, "no_speech_prob": nsp, "avg_logprob": -0.3}
        assert hallucinated(seg) is True


@pytest.mark.parametrize("text", ["اه شغل النور", "آه أطفئ الضوء", "oh turn on the light", "hmm set a timer",
                                  "شغل النور", "turn on the lights", "ok", "افتح الباب"])
def test_real_commands_with_an_interjection_next_to_words_are_kept(text):
    assert is_interjection(text) is False
    assert hallucinated({"text": text, "no_speech_prob": 0.1, "avg_logprob": -0.2}) is False


async def test_the_qa_turbo_ar_tv_answers_are_dropped_on_a_boosted_clip(make_harness):
    for text in ("آآآآآآآآآآآ.", "آه."):
        seg = [{"id": 0, "start": 0.0, "end": 1.0, "text": f" {text}", "no_speech_prob": 0.5, "avg_logprob": -0.4}]
        h, stt, w, eng = await rig(make_harness, seg)
        r = await eng.transcribe(req(w, boost_db=20.0))
        assert r.text == "" and r.dropped == "no_speech" and r.silent is True
        r = await eng.transcribe(req(w))                                   # not boosted: unchanged
        assert r.text == text.strip() and r.dropped is None
    seg = [{"id": 0, "start": 0.0, "end": 1.0, "text": " اه شغل النور", "no_speech_prob": 0.5, "avg_logprob": -0.4}]
    h, stt, w, eng = await rig(make_harness, seg)
    assert (await eng.transcribe(req(w, boost_db=20.0))).text == "اه شغل النور"
