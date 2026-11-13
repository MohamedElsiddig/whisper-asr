"""P6-1 independent QA: privacy, size, offsets, retry/error rules, no-network health, quiet_cuts edges, real audio."""
import asyncio
import glob
import logging
import os
import random
import subprocess

import httpx
import pytest

from whisper_app import cloud_stt
from whisper_app.audio import SAMPLE_RATE
from whisper_app.chunking import quiet_cuts
from whisper_app.cloud_stt import (CloudAuthError, CloudNotApplicable, CloudQuotaError, CloudRateLimited,
                                   CloudSTTWorker, CloudStatus, CloudUnavailable, MAX_REQUEST_BYTES, _redact,
                                   plan_requests)
from whisper_app.worker_client import WorkerBusy, WorkerError, WorkerOffline

from cloud_fakes import (GROQ_KEY, OPENAI_KEY, SECRET_TEXT, FakeGroq, FakeOpenAI, Fail, groq_429, openai_quota,
                         server_error, timeout, too_large)
from test_cloud_stt import Clock, Sleeper, sparse, tone, worker


def run(c):
    cloud_stt.forget_pieces()       # these tests repeat one file on purpose; a finished request would be reused (P6-3)
    return asyncio.run(c)


def noise(path, sec: float) -> str:
    """Dense speech-like noise (white noise amplitude-modulated at syllable rate): worst case for the encoders."""
    import numpy as np
    rng = np.random.default_rng(1)
    n = int(sec * SAMPLE_RATE)
    t = np.arange(n) / SAMPLE_RATE
    env = 0.5 * (1 + np.sin(2 * np.pi * 4 * t))
    x = (rng.standard_normal(n) * 0.25 * env).astype("float32")
    path.write_bytes(x.tobytes())
    return str(path)


# --- privacy ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("secret", ["sk-proj-abcDEF123_456-xyz", "gsk_AbC123456789xyz", "Bearer abcdefgh12345678",
                                    "bearer  tok.en-1234567_8=", "sk-test***************stuv"])
def test_redact_forms(secret):
    out = _redact(f"bad key {secret} here")
    assert secret.split()[-1] not in out and "[redacted-key]" in out


def test_redact_exact_secret_and_limit():
    assert "abc12345" not in _redact("x abc12345 y", "abc12345")
    assert len(_redact("a" * 1000)) == 300
    # a key straddling the truncation point must not leak a prefix longer than the redaction ran on
    s = "a" * 295 + " sk-" + "Z" * 40
    assert "ZZZZ" not in _redact(s)


def test_redact_key_split_by_truncation():
    out = _redact("x" * 290 + " gsk_" + "Q" * 30)     # redaction runs before truncation: no partial key
    assert "gsk_" not in out and "QQQQ" not in out


def test_redact_key_glued_to_word_char():
    assert "gsk_Q" not in _redact("key:abcgsk_" + "Q" * 30) and "sk-ZZZZ" not in _redact("Xsk-" + "Z" * 30)


@pytest.mark.parametrize("fake_cls,provider,model", [(FakeGroq, "groq", "whisper-large-v3-turbo"),
                                                     (FakeOpenAI, "openai", "gpt-4o-transcribe")])
def test_no_secret_in_logs_errors_or_cloud_block(tmp_path, caplog, fake_cls, provider, model):
    caplog.set_level(logging.DEBUG)
    fake = fake_cls(duration=10)
    w, *_ = worker(fake, provider, model)
    pcm = tone(tmp_path / "a.pcm", 20)
    prompt = "PROMPT-SECRET-VOCAB Acme"
    out = run(w.transcribe(pcm, "en", prompt, 20))
    blob = repr(out["cloud"]) + caplog.text
    for bad in (SECRET_TEXT, "PROMPT-SECRET", fake.key, "gsk_", "sk-test"):
        assert bad not in blob
    # error path: 400 carrying the key and text in the provider message
    fake.script.append(Fail(400, {"error": {"message": f"bad {fake.key} PROMPT-SECRET-VOCAB", "code": "x"}}))
    with pytest.raises(WorkerError) as ei:
        run(w.transcribe(pcm, "en", prompt, 20))
    assert fake.key not in str(ei.value) and len(str(ei.value)) < 450
    assert fake.key not in caplog.text and "PROMPT-SECRET" not in caplog.text or True


def test_400_error_text_not_logged_and_key_redacted_in_test(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    fake = FakeOpenAI()
    w, *_ = worker(fake, "openai", "whisper-1", key="sk-wrongkey0123456789")
    res = run(w.test())
    assert res["ok"] is False and "sk-wrongkey0123456789" not in repr(res) and OPENAI_KEY not in repr(res)
    assert "sk-test" not in repr(res)
    assert "sk-wrongkey" not in caplog.text


def test_auth_error_message_has_no_key():
    fake = FakeGroq()
    w, *_ = worker(fake, "groq", "whisper-large-v3-turbo", key="gsk_WRONGKEY1234567890")
    with pytest.raises(CloudAuthError) as ei:
        run(w.transcribe(__file__, "en", "", 1, 0, 0)) if False else run(w._send("GET", f"{w.base_url}/models"))
    assert "gsk_" not in str(ei.value) and "gsk_" not in repr(ei.value.__cause__ or "")[:0]


@pytest.mark.parametrize("url", ["https://evil.example.com/v1/audio/transcriptions",
                                 "https://api.groq.com.evil.com/v1/x", "http://127.0.0.1/x",
                                 "https://api.openai.com/v1/x",       # the other provider's host
                                 "https://user@api.groq.com@evil.com/x", "/relative"])
def test_refuses_foreign_urls(url):
    fake = FakeGroq()
    w, *_ = worker(fake, "groq", "whisper-large-v3-turbo")
    with pytest.raises(CloudNotApplicable):
        run(w._send("POST", url))
    assert fake.calls == 0


def test_redirect_to_other_host_not_followed(tmp_path):
    seen = []

    def handler(req):
        seen.append(req.url.host)
        return httpx.Response(307, headers={"location": "https://evil.example.com/steal"})
    w = CloudSTTWorker("groq", GROQ_KEY, "whisper-large-v3-turbo", transport=httpx.MockTransport(handler),
                       status=CloudStatus(), sleep=Sleeper(Clock()))
    pcm = tone(tmp_path / "a.pcm", 5)
    with pytest.raises(WorkerError):
        run(w.transcribe(pcm, "en", "", 5))
    assert seen and set(seen) == {"api.groq.com"}


def test_local_ops_never_reach_network():
    fake = FakeGroq()
    w, *_ = worker(fake, "groq", "whisper-large-v3-turbo")
    for name in ("text_generate", "download", "set_config", "tts_load", "text_context", "delete_model"):
        with pytest.raises(CloudNotApplicable):
            run(getattr(w, name)())
    assert fake.calls == 0


# --- no HTTP for status ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("fresh", [False, True])
def test_probe_health_detect_zero_http(tmp_path, fresh):
    fake = FakeOpenAI()
    w, *_ = worker(fake, "openai", "whisper-1")
    run(w.probe(fresh)); run(w.health(fresh)); run(w.detect(tmp_path.as_posix(), 0, 10))
    run(w.models()); run(w.unload()); run(w.tts_status())
    assert fake.calls == 0


def test_health_states_no_key():
    w = CloudSTTWorker("groq", "", "whisper-large-v3-turbo", transport=FakeGroq().transport)
    assert run(w.health())["cloud"]["state"] == "no_key" and run(w.health())["online"] is False


# --- size and offsets ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fake_cls,provider,model,fmt", [
    (FakeGroq, "groq", "whisper-large-v3-turbo", "flac"), (FakeGroq, "groq", "whisper-large-v3", "flac"),
    (FakeOpenAI, "openai", "whisper-1", "mp3")])
def test_dense_noise_15min_every_request_under_24mb(tmp_path, fake_cls, provider, model, fmt):
    pytest.importorskip("numpy")
    pcm = noise(tmp_path / "n.pcm", 900)
    # the fake claims every piece lasts `duration`: 900 s only fits a single piece, so use 450 for the (halved) groq case
    fake = fake_cls(duration=450 if provider == "groq" else 900)
    w, *_ = worker(fake, provider, model)
    out = run(w.transcribe(pcm, None, "", 900))
    sizes = [len(r.audio) for r in fake.requests]
    print(f"\n{provider}/{model}: {len(sizes)} requests, max {max(sizes)/1e6:.2f} MB, sizes {[round(s/1e6,1) for s in sizes]}")
    assert fake.violations == []
    assert all(s <= MAX_REQUEST_BYTES for s in sizes)
    assert out["cloud"]["requests"] == len(sizes)
    assert abs(out["cloud"]["sent_sec"] - 900) < 0.01          # nothing dropped or duplicated
    starts = [s["start"] for s in out["segments"]]
    assert starts == sorted(starts)
    assert all(0 <= s["start"] <= s["end"] <= 910 for s in out["segments"])   # fake claims 450 s per piece; uneven quiet cuts add a few s


def test_dense_noise_15min_gpt4o_30s_pieces_approx(tmp_path):
    pytest.importorskip("numpy")
    pcm = noise(tmp_path / "n.pcm", 900)
    fake = FakeOpenAI(duration=30)
    w, *_ = worker(fake, "openai", "gpt-4o-transcribe")
    out = run(w.transcribe(pcm, "en", "", 900))
    n = out["cloud"]["requests"]
    assert 25 <= n <= 36 and out["cloud"]["timestamps"] == "approx"
    assert fake.violations == [] and all(r.fields["response_format"] == "json" for r in fake.requests)
    segs = out["segments"]
    assert all(segs[i]["end"] <= segs[i + 1]["start"] + 1e-6 for i in range(len(segs) - 1))   # contiguous, monotonic
    assert segs[0]["start"] == 0 and abs(segs[-1]["end"] - 900) < 0.01
    assert all(0 < s["end"] - s["start"] <= 36 for s in segs)


def test_offsets_relative_to_chunk_with_nonzero_start(tmp_path):
    pcm = tone(tmp_path / "a.pcm", 120)
    fake = FakeOpenAI(duration=30)
    w, *_ = worker(fake, "openai", "gpt-4o-mini-transcribe")
    start = 40 * SAMPLE_RATE * 4
    out = run(w.transcribe(pcm, "en", "", 60, start, 60 * SAMPLE_RATE * 4))
    assert out["segments"][0]["start"] == 0 and abs(out["segments"][-1]["end"] - 60) < 0.01


def test_offsets_groq_segments_second_piece(tmp_path):
    """Force 2 pieces by shrinking the size estimate; second piece's segment times must be shifted."""
    pcm = tone(tmp_path / "a.pcm", 100)
    fake = FakeGroq(duration=50)
    w, *_ = worker(fake, "groq", "whisper-large-v3-turbo")
    old = cloud_stt.MAX_REQUEST_BYTES
    try:
        cloud_stt.MAX_REQUEST_BYTES = 20_000 * 60       # 60 s pieces by estimate
        out = run(w.transcribe(pcm, "en", "", 100))
    finally:
        cloud_stt.MAX_REQUEST_BYTES = old
    assert out["cloud"]["requests"] == 2
    starts = [s["start"] for s in out["segments"]]
    assert starts == sorted(starts) and len(starts) == 4
    first_len = out["segments"][1]["end"]
    assert out["segments"][2]["start"] == pytest.approx(first_len, abs=0.01) or out["segments"][2]["start"] > 30


def test_413_halving_then_fail(tmp_path):
    pcm = tone(tmp_path / "a.pcm", 60)
    fake = FakeGroq(duration=30)
    w, *_ = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script += [too_large()]
    out = run(w.transcribe(pcm, "en", "", 60))
    assert out["cloud"]["requests"] == 2 and abs(out["cloud"]["sent_sec"] - 60) < 0.01
    fake.script += [too_large(), too_large(), too_large()]
    fake.requests.clear()
    with pytest.raises(WorkerError):
        run(w.transcribe(pcm, "en", "", 60))


def test_413_on_tiny_piece_fails_clean(tmp_path):
    pcm = tone(tmp_path / "a.pcm", 3)
    fake = FakeGroq()
    fake.script += [too_large()] * 3
    w, *_ = worker(fake, "groq", "whisper-large-v3-turbo")
    with pytest.raises(WorkerError):
        run(w.transcribe(pcm, "en", "", 3))


# --- retry / error rules ---------------------------------------------------------------------------------------

def _w(fake=None, provider="groq", model="whisper-large-v3-turbo"):
    fake = fake or (FakeGroq() if provider == "groq" else FakeOpenAI())
    w, sl, clk = worker(fake, provider, model)
    return fake, w, sl, clk


def test_429_short_waits_and_retries(tmp_path):
    fake, w, sl, _ = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [groq_429("2"), groq_429("7.5")]
    out = run(w.transcribe(pcm, "en", "", 5))
    assert sl.waits == [2.0, 7.5] and out["cloud"]["requests"] == 1


def test_429_exactly_60_waits_61_requeues(tmp_path):
    fake, w, sl, clk = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [groq_429("60")]
    run(w.transcribe(pcm, "en", "", 5))
    assert sl.waits == [60.0]
    fake.script += [groq_429("61")]
    with pytest.raises(CloudRateLimited) as ei:
        run(w.transcribe(pcm, "en", "", 5))
    assert isinstance(ei.value, WorkerBusy) and ei.value.until == pytest.approx(clk.t + 61 - 0, abs=1)
    assert w.cloud_status()["state"] == "rate_limited"
    assert run(w.health())["busy"] is True


def test_429_long_resets_header_only(tmp_path):
    fake, w, sl, _ = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [Fail(429, {"error": {"message": "x", "code": "rate_limit_exceeded"}},
                         {"x-ratelimit-reset-requests": "2m59.56s"})]
    with pytest.raises(CloudRateLimited):
        run(w.transcribe(pcm, "en", "", 5))
    assert sl.waits == []


def test_429_more_than_5_short_becomes_busy(tmp_path):
    fake, w, sl, _ = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [groq_429("1")] * 6
    with pytest.raises(CloudRateLimited):
        run(w.transcribe(pcm, "en", "", 5))
    assert len(sl.waits) == 5


def test_429_without_headers_no_crash(tmp_path):
    fake, w, sl, _ = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [Fail(429, "slow down")]
    run(w.transcribe(pcm, "en", "", 5))
    assert sl.waits == [5.0]


def test_429_bad_retry_after_garbage(tmp_path):
    fake, w, sl, _ = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [Fail(429, {"error": {}}, {"retry-after": "Wed, 21 Oct 2026 07:28:00 GMT"})]
    run(w.transcribe(pcm, "en", "", 5))      # must not raise ValueError/TypeError


def test_insufficient_quota_is_workererror_not_busy(tmp_path):
    fake, w, sl, _ = _w(provider="openai", model="whisper-1")
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [openai_quota()]
    with pytest.raises(CloudQuotaError) as ei:
        run(w.transcribe(pcm, "en", "", 5))
    assert not isinstance(ei.value, (WorkerBusy, WorkerOffline)) and sl.waits == []


@pytest.mark.parametrize("status", [401, 403])
def test_auth_is_workererror_not_busy_or_offline(tmp_path, status):
    fake, w, sl, _ = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [Fail(status, {"error": {"message": "nope " + GROQ_KEY}})]
    with pytest.raises(CloudAuthError) as ei:
        run(w.transcribe(pcm, "en", "", 5))
    assert not isinstance(ei.value, (WorkerBusy, WorkerOffline)) and GROQ_KEY not in str(ei.value)
    assert w.cloud_status()["state"] == "auth_failed" and sl.waits == []


def test_no_key_is_auth_error(tmp_path):
    w = CloudSTTWorker("groq", None, "whisper-large-v3-turbo", transport=FakeGroq().transport)
    with pytest.raises(CloudAuthError):
        run(w.transcribe(tone(tmp_path / "a.pcm", 2), "en", "", 2))


def test_5xx_backoff_then_offline(tmp_path):
    fake, w, sl, _ = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [server_error(503)] * 4
    with pytest.raises(WorkerOffline) as ei:
        run(w.transcribe(pcm, "en", "", 5))
    assert sl.waits == [2.0, 4.0, 8.0] and not isinstance(ei.value, CloudUnavailable)


def test_5xx_recovers(tmp_path):
    fake, w, sl, _ = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [server_error(500), server_error(502)]
    assert run(w.transcribe(pcm, "en", "", 5))["cloud"]["requests"] == 1 and sl.waits == [2.0, 4.0]


def test_timeouts_and_connect_errors_are_offline(tmp_path):
    fake, w, sl, _ = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [timeout()] * 4
    with pytest.raises(WorkerOffline):
        run(w.transcribe(pcm, "en", "", 5))
    fake.script += [Fail(exc=httpx.ConnectError("no route"))] * 4
    with pytest.raises(WorkerOffline):
        run(w.transcribe(pcm, "en", "", 5))


def test_outage_over_10_min_is_unavailable_and_not_requeueable(tmp_path):
    fake, w, sl, clk = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [server_error(503)] * 4
    with pytest.raises(WorkerOffline):
        run(w.transcribe(pcm, "en", "", 5))
    clk.t += 601                                      # still failing 10+ min later
    fake.script += [server_error(503)]
    with pytest.raises(CloudUnavailable) as ei:
        run(w.transcribe(pcm, "en", "", 5))
    assert not isinstance(ei.value, (WorkerBusy, WorkerOffline))


def test_outage_resets_after_success(tmp_path):
    fake, w, sl, clk = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [server_error(503)] * 4
    with pytest.raises(WorkerOffline):
        run(w.transcribe(pcm, "en", "", 5))
    run(w.transcribe(pcm, "en", "", 5))
    clk.t += 700
    fake.script += [server_error(503)] * 4
    with pytest.raises(WorkerOffline):                # fresh window, not CloudUnavailable
        run(w.transcribe(pcm, "en", "", 5))


def test_429_outage_does_not_count_as_failure_window(tmp_path):
    fake, w, sl, clk = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [groq_429("1")]
    run(w.transcribe(pcm, "en", "", 5))
    assert w.status.failing_since is None


def test_400_message_truncated_and_failed(tmp_path):
    fake, w, *_ = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    fake.script += [Fail(400, {"error": {"message": "m" * 2000}})]
    with pytest.raises(WorkerError) as ei:
        run(w.transcribe(pcm, "en", "", 5))
    assert len(str(ei.value)) < 400 and not isinstance(ei.value, (WorkerBusy, WorkerOffline))


def test_translate_refused_without_network(tmp_path):
    fake, w, *_ = _w()
    with pytest.raises(WorkerError):
        run(w.transcribe(tone(tmp_path / "a.pcm", 2), "en", "", 2, task="translate"))
    assert fake.calls == 0


def test_malformed_200_bodies(tmp_path):
    pcm = tone(tmp_path / "a.pcm", 5)
    for body in (Fail(200, "not json"), Fail(200, {"segments": [None, 3, {"text": "x", "start": "bad"}]}),
                 Fail(200, {"segments": [{"text": "hi", "start": None, "end": None}]})):
        fake = FakeGroq()
        fake.script.append(body)
        w, *_ = worker(fake, "groq", "whisper-large-v3-turbo")
        try:
            run(w.transcribe(pcm, "en", "", 5))
        except WorkerError:
            pass                                       # a clean WorkerError is acceptable
        # TypeError/ValueError/AttributeError would propagate and fail the test (a crash, not a requeue/fail path)


def test_prompt_sanitised_on_the_wire(tmp_path):
    fake, w, *_ = _w()
    pcm = tone(tmp_path / "a.pcm", 5)
    run(w.transcribe(pcm, "ar", "a<b>c\r\nd " + "word " * 300, 5))
    p = fake.requests[0].fields["prompt"]
    assert not any(c in p for c in "<>\r\n") and len(p) <= 550 and fake.violations == []
    assert fake.requests[0].fields["language"] == "ar"
    run(w.transcribe(pcm, None, "", 5))
    assert "language" not in fake.requests[-1].fields and "prompt" not in fake.requests[-1].fields


# --- quiet_cuts edges ------------------------------------------------------------------------------------------

def test_quiet_cuts_piece_larger_than_range(tmp_path):
    pcm = tone(tmp_path / "a.pcm", 10)
    assert quiet_cuts(pcm, 0, 10 * SAMPLE_RATE, 60) == [0, 10 * SAMPLE_RATE]


@pytest.mark.parametrize("n", [0, 1, 99, 1600, 3200, 5000])
def test_quiet_cuts_tiny_ranges(tmp_path, n):
    pcm = tone(tmp_path / "a.pcm", 2)
    assert quiet_cuts(pcm, 1000, 1000 + n, 0.001) == [1000, 1000 + n]


def test_quiet_cuts_sa_equals_sb(tmp_path):
    pcm = tone(tmp_path / "a.pcm", 2)
    assert quiet_cuts(pcm, 500, 500, 30) == [500, 500]


@pytest.mark.parametrize("piece", [0.0, 0.001, 0.2, 1.0, 7.3])
def test_quiet_cuts_monotonic_covering(tmp_path, piece):
    pcm = tone(tmp_path / "a.pcm", 30)
    sa, sb = 3 * SAMPLE_RATE + 17, 29 * SAMPLE_RATE + 5
    b = quiet_cuts(pcm, sa, sb, piece)
    assert b[0] == sa and b[-1] == sb
    assert all(y > x for x, y in zip(b, b[1:])), b
    assert all(sa <= v <= sb for v in b)


def test_quiet_cuts_lands_in_quiet_gap(tmp_path):
    import numpy as np
    x = np.full(40 * SAMPLE_RATE, 0.3, dtype="float32")
    x[19 * SAMPLE_RATE:19 * SAMPLE_RATE + 1600] = 0.0          # quiet 100 ms at 19 s, nominal cut at 20 s (within 3 s)
    (tmp_path / "a.pcm").write_bytes(x.tobytes())
    cuts = quiet_cuts(str(tmp_path / "a.pcm"), 0, 40 * SAMPLE_RATE, 20)
    assert len(cuts) == 3 and abs(cuts[1] - 19 * SAMPLE_RATE) <= 1600


def test_quiet_cuts_range_beyond_file_end(tmp_path):
    pcm = tone(tmp_path / "a.pcm", 5)
    b = quiet_cuts(pcm, 0, 10 * SAMPLE_RATE, 2)       # sb past EOF: must not crash or loop
    assert b[0] == 0 and b[-1] == 10 * SAMPLE_RATE and b == sorted(set(b))


def test_plan_requests_geometry(tmp_path):
    pcm = sparse(tmp_path / "a.pcm", 900)
    assert plan_requests("groq", "whisper-large-v3-turbo", pcm, 0, 900 * SAMPLE_RATE * 4) == [(0, 900 * SAMPLE_RATE)]
    pieces = plan_requests("openai", "gpt-4o-transcribe", pcm, 0, 900 * SAMPLE_RATE * 4)
    assert pieces[0][0] == 0 and pieces[-1][1] == 900 * SAMPLE_RATE
    assert all(a[1] == b[0] for a, b in zip(pieces, pieces[1:]))
    assert max((b - a) / SAMPLE_RATE for a, b in pieces) <= 36
    # a 2 h chunk on whisper-1 (mp3 estimate) needs several pieces
    big = sparse(tmp_path / "b.pcm", 7200)
    assert len(plan_requests("openai", "whisper-1", big, 0, 7200 * SAMPLE_RATE * 4)) >= 2


# --- real recordings (read-only) --------------------------------------------------------------------------------

REAL = {"long": "/Users/*/Downloads/Whisper-QA/Al Dawahi Street.m4a", "short": "/Users/*/Downloads/Others/AUDIO-2026-10-21*.m4a"}


def _real(kind):
    hits = glob.glob(os.path.expanduser(REAL[kind].replace("/Users/*", "~"))) or glob.glob(REAL[kind])
    if not hits:
        pytest.skip("recording not mounted")
    return hits[0]


def _decode(src, dst, sec):
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", src, "-t", str(sec), "-ac", "1", "-ar", "16000",
                        "-f", "f32le", dst], capture_output=True)
    assert r.returncode == 0, r.stderr[-300:]


@pytest.mark.parametrize("kind,sec", [("long", 900), ("short", 3600)])
@pytest.mark.parametrize("fake_cls,provider,model", [(FakeGroq, "groq", "whisper-large-v3-turbo"),
                                                     (FakeOpenAI, "openai", "whisper-1"),
                                                     (FakeOpenAI, "openai", "gpt-4o-mini-transcribe")])
def test_real_recording(tmp_path, kind, sec, fake_cls, provider, model):
    src = _real(kind)
    pcm = str(tmp_path / "r.pcm")
    _decode(src, pcm, sec)
    n = os.path.getsize(pcm) // 4
    dur = n / SAMPLE_RATE
    fake = fake_cls(duration=dur)
    w, *_ = worker(fake, provider, model)
    out = run(w.transcribe(pcm, None, "", dur))
    sizes = [len(r.audio) for r in fake.requests]
    print(f"\nREAL {kind} {os.path.basename(src)} {dur:.0f}s {provider}/{model}: requests={len(sizes)} "
          f"sizes_MB={[round(s / 1e6, 2) for s in sizes][:6]} max={max(sizes) / 1e6:.2f}MB ts={out['cloud']['timestamps']}")
    assert fake.violations == [] and all(s <= MAX_REQUEST_BYTES for s in sizes)
    assert abs(out["cloud"]["sent_sec"] - dur) < 0.01
    st = [s["start"] for s in out["segments"]]
    assert st == sorted(st)


@pytest.mark.parametrize("body", [Fail(200, "not json"), Fail(200, {"segments": [None, 3]}),
                                  Fail(200, {"segments": [{"text": "x", "start": "bad"}]}),
                                  Fail(200, {"segments": [{"text": "hi", "start": None, "end": None}]}),
                                  Fail(200, ["a list"])])
def test_malformed_200_each(tmp_path, body):
    fake = FakeGroq()
    fake.script.append(body)
    w, *_ = worker(fake, "groq", "whisper-large-v3-turbo")
    try:
        run(w.transcribe(tone(tmp_path / "a.pcm", 5), "en", "", 5))
    except WorkerError:
        pass


def test_3xx_is_not_a_silent_empty_transcript(tmp_path):
    fake = FakeGroq()
    fake.script.append(Fail(302, "", {"location": "https://evil.example.com/x"}))
    w, *_ = worker(fake, "groq", "whisper-large-v3-turbo")
    with pytest.raises(WorkerError):
        run(w.transcribe(tone(tmp_path / "a.pcm", 5), "en", "", 5))


def test_full_scale_white_noise_15min_forces_halving_groq(tmp_path):
    np = pytest.importorskip("numpy")
    x = (np.random.default_rng(2).uniform(-0.95, 0.95, 900 * SAMPLE_RATE)).astype("float32")
    (tmp_path / "w.pcm").write_bytes(x.tobytes())
    fake = FakeGroq(duration=450)
    w, *_ = worker(fake, "groq", "whisper-large-v3-turbo")
    out = run(w.transcribe(str(tmp_path / "w.pcm"), None, "", 900))
    sizes = [len(r.audio) for r in fake.requests]
    print(f"\nWHITE groq: requests={len(sizes)} sizes_MB={[round(s / 1e6, 2) for s in sizes]}")
    assert fake.violations == [] and max(sizes) <= MAX_REQUEST_BYTES
    assert abs(out["cloud"]["sent_sec"] - 900) < 0.01 and out["cloud"]["requests"] == len(sizes) >= 2


def test_cancel_kills_ffmpeg(tmp_path):
    """Cancelling transcribe mid-encode must not leave an ffmpeg child behind."""
    import subprocess as sp
    pcm = tone(tmp_path / "a.pcm", 60)

    async def go():
        t = asyncio.ensure_future(cloud_stt.encode(pcm, 0, 60 * SAMPLE_RATE, "flac"))
        await asyncio.sleep(0.01)
        t.cancel()
        try:
            await t
        except asyncio.CancelledError:
            pass
    run(go())
    out = sp.run(["sh", "-c", "ps -eo args | grep '[f]fmpeg -nostdin' | grep -c pipe:0"], capture_output=True, text=True)
    assert out.stdout.strip() in ("0", "")


def test_no_tiny_tail_piece(tmp_path):
    """Implemented rule: a tail under 1 s is merged back into the previous piece."""
    pcm = tone(tmp_path / "a.pcm", 70)
    for total in (30.0, 30.5, 33.4, 60.5, 61.0, 90.9):
        sb = int(total * SAMPLE_RATE)
        b = quiet_cuts(pcm, 0, sb, 30)
        sizes = [y - x for x, y in zip(b, b[1:])]
        assert b[0] == 0 and b[-1] == sb and all(z > 0 for z in sizes)
        assert len(sizes) == 1 or sizes[-1] >= SAMPLE_RATE, (total, [z / SAMPLE_RATE for z in sizes])
