"""P6-1: the cloud STT module (whisper_app.cloud_stt) against fake Groq/OpenAI servers. No network, fake keys."""
import logging
import math
import struct
from array import array

import httpx
import pytest

from whisper_app import cloud_stt
from whisper_app.audio import SAMPLE_RATE
from whisper_app.chunking import quiet_cuts
from whisper_app.cloud_stt import (CATALOGUE, CloudAuthError, CloudNotApplicable, CloudQuotaError, CloudRateLimited,
                                   CloudSTTWorker, CloudStatus, CloudUnavailable, _redact, encode, estimate_usd,
                                   is_cloud, plan_requests, sanitise_prompt)
from whisper_app.worker_client import WorkerError, WorkerOffline

from cloud_fakes import (GROQ_KEY, OPENAI_KEY, SECRET_TEXT, FakeGroq, FakeOpenAI, Fail, groq_429, openai_quota,
                         parse_multipart, server_error, timeout, too_large)


def tone(path, sec: float, hz: float = 220.0, amp: float = 0.3) -> str:
    a = array("f", (amp * math.sin(2 * math.pi * hz * i / SAMPLE_RATE) for i in range(int(sec * SAMPLE_RATE))))
    path.write_bytes(a.tobytes())
    return str(path)


def sparse(path, sec: float) -> str:
    """A silent float32 PCM file of `sec` seconds without writing it (a sparse file)."""
    with open(path, "wb") as f:
        f.truncate(int(sec * SAMPLE_RATE) * 4)
    return str(path)


class Clock:
    def __init__(self, t: float = 1_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class Sleeper:
    """Records the waits and advances the clock instead of sleeping."""

    def __init__(self, clock: Clock):
        self.clock, self.waits = clock, []

    async def __call__(self, sec: float):
        self.waits.append(sec)
        self.clock.t += sec


def worker(fake, provider: str, model: str, key: str | None = None, clock: Clock | None = None):
    clock = clock or Clock()
    sleeper = Sleeper(clock)
    w = CloudSTTWorker(provider, fake.key if key is None else key, model, transport=fake.transport,
                       status=CloudStatus(clock), sleep=sleeper)
    return w, sleeper, clock


@pytest.fixture(autouse=True)
def _clean_piece_cache():
    cloud_stt.forget_pieces()
    yield
    cloud_stt.forget_pieces()


# --- pure helpers ----------------------------------------------------------------------------------------------

def test_catalogue_is_the_decision_9a_models_only():
    assert set(CATALOGUE) == {("groq", "whisper-large-v3-turbo"), ("groq", "whisper-large-v3"),
                              ("openai", "whisper-1"), ("openai", "gpt-4o-transcribe"),
                              ("openai", "gpt-4o-mini-transcribe")}
    assert CATALOGUE[("openai", "whisper-1")]["deprecated"] is True
    assert not CATALOGUE[("openai", "gpt-4o-transcribe")]["segments"]
    assert CATALOGUE[("groq", "whisper-large-v3-turbo")]["segments"]


def test_is_cloud():
    assert is_cloud({"kind": "cloud", "url": "https://api.groq.com/openai/v1"})
    assert is_cloud({"kind": "openai_compatible", "url": "https://api.groq.com/openai/v1"})
    assert is_cloud({"kind": "openai_compatible", "url": "https://API.OpenAI.com/v1/"})
    assert not is_cloud({"kind": "openai_compatible", "url": "http://192.168.1.50:9000/v1"})
    assert not is_cloud({"kind": "openai_compatible", "url": "http://api.groq.com.evil.test/v1"})
    assert not is_cloud({"kind": "native", "url": "http://127.0.0.1:9001"})
    assert not is_cloud(None)


def test_estimate_usd():
    assert estimate_usd("groq", "whisper-large-v3-turbo", 3600) == pytest.approx(0.04)
    assert estimate_usd("groq", "whisper-large-v3", 3600) == pytest.approx(0.111)
    assert estimate_usd("openai", "gpt-4o-mini-transcribe", 60) == pytest.approx(0.003)
    assert estimate_usd("groq", "whisper-large-v3-turbo", 2) == estimate_usd("groq", "whisper-large-v3-turbo", 10)
    assert estimate_usd("openai", "some-new-model", 60) is None


def test_sanitise_prompt():
    out = sanitise_prompt("groq", "whisper-large-v3-turbo", "Ali <b>Hassan</b>\r\nAcme\n\nCorp  ")
    assert out == "Ali b Hassan /b Acme Corp"
    long = " ".join(["word"] * 400)
    cut = sanitise_prompt("openai", "whisper-1", long)
    assert len(cut) <= cloud_stt.PROMPT_MAX_CHARS and not cut.endswith(" ") and cut.split()[-1] == "word"
    assert sanitise_prompt("openai", "whisper-1", "") == ""


def test_redact_strips_keys_and_truncates():
    text = f"bad key {GROQ_KEY} and {OPENAI_KEY} and sk-proj-abcDEF123_456 Bearer abcdefgh12345 sk-test***stuv"
    out = _redact(text)
    for secret in (GROQ_KEY, OPENAI_KEY, "sk-proj", "abcdefgh12345", "sk-test"):
        assert secret not in out
    assert out.count("[redacted-key]") == 5
    assert _redact("hello MYSECRETVALUE", "MYSECRETVALUE") == "hello [redacted-key]"
    assert len(_redact("x" * 1000)) == 300


def test_retry_after_parsing():
    assert cloud_stt._parse_duration("7") == 7.0
    assert cloud_stt._parse_duration("2m59.56s") == pytest.approx(179.56)
    assert cloud_stt._parse_duration("120ms") == pytest.approx(0.12)
    assert cloud_stt._parse_duration("soon") is None
    r = httpx.Response(429, headers={"x-ratelimit-reset-requests": "1s", "x-ratelimit-reset-tokens": "6m0s"})
    assert cloud_stt._retry_after(r) == 360.0


# --- chunking.quiet_cuts + plan_requests -----------------------------------------------------------------------

def test_quiet_cuts_choose_the_quiet_frame_near_the_nominal_boundary(tmp_path):
    # loud noise everywhere except a 200 ms gap 2 s after the nominal 30 s boundary
    n = 70 * SAMPLE_RATE
    a = array("f", ((0.3 if i % 2 else -0.3) for i in range(n)))
    gap = 32 * SAMPLE_RATE
    for i in range(gap, gap + SAMPLE_RATE // 5):
        a[i] = 0.0
    p = tmp_path / "n.f32"
    p.write_bytes(a.tobytes())
    cuts = quiet_cuts(str(p), 0, n, 30)
    assert cuts[0] == 0 and cuts[-1] == n and len(cuts) == 4
    assert gap <= cuts[1] <= gap + SAMPLE_RATE // 5
    assert all(b > a_ for a_, b in zip(cuts, cuts[1:]))


def test_quiet_cuts_short_range_is_one_piece(tmp_path):
    p = sparse(tmp_path / "s.f32", 20)
    assert quiet_cuts(p, 0, 20 * SAMPLE_RATE, 30) == [0, 20 * SAMPLE_RATE]


def test_plan_30_min_chunk_for_groq_splits_under_the_size_limit(tmp_path):
    p = sparse(tmp_path / "a.f32", 1800)
    pieces = plan_requests("groq", "whisper-large-v3-turbo", p, 0, 1800 * SAMPLE_RATE * 4)
    assert len(pieces) == 2
    assert pieces[0][0] == 0 and pieces[-1][1] == 1800 * SAMPLE_RATE
    assert all(a[1] == b[0] for a, b in zip(pieces, pieces[1:]))
    worst = cloud_stt.EST_BYTES_PER_SEC["flac"]
    assert all((b - a) / SAMPLE_RATE * worst <= cloud_stt.MAX_REQUEST_BYTES for a, b in pieces)


def test_plan_normal_chunk_is_one_request(tmp_path):
    p = sparse(tmp_path / "a.f32", 900)
    assert plan_requests("groq", "whisper-large-v3-turbo", p, 0, 900 * SAMPLE_RATE * 4) == [(0, 900 * SAMPLE_RATE)]
    assert plan_requests("openai", "whisper-1", p, 0, 900 * SAMPLE_RATE * 4) == [(0, 900 * SAMPLE_RATE)]


def test_plan_models_without_segments_use_30s_pieces_and_respect_start_byte(tmp_path):
    p = sparse(tmp_path / "a.f32", 400)
    start = 100 * SAMPLE_RATE * 4
    pieces = plan_requests("openai", "gpt-4o-transcribe", p, start, 300 * SAMPLE_RATE * 4)
    assert pieces[0][0] == 100 * SAMPLE_RATE and pieces[-1][1] == 400 * SAMPLE_RATE
    assert 9 <= len(pieces) <= 11
    assert all(24 <= (b - a) / SAMPLE_RATE <= 36 for a, b in pieces[:-1])


# --- encode (real ffmpeg) --------------------------------------------------------------------------------------

async def test_encode_flac_and_mp3(tmp_path):
    p = tone(tmp_path / "t.f32", 3.0)
    flac = await encode(p, 0, 3 * SAMPLE_RATE, "flac")
    mp3 = await encode(p, 0, 3 * SAMPLE_RATE, "mp3")
    assert flac[:4] == b"fLaC"
    assert mp3[:3] == b"ID3" or (mp3[0] == 0xFF and mp3[1] & 0xE0 == 0xE0)
    wav_size = 3 * SAMPLE_RATE * 2
    assert len(flac) < wav_size            # smaller than the 16-bit WAV a plain worker gets
    assert 3 * 6000 * 0.6 < len(mp3) < 3 * 6000 * 1.6   # ~48 kbps
    with pytest.raises(ValueError):
        await encode(p, 0, SAMPLE_RATE, "wav")


# --- the client against the fakes ------------------------------------------------------------------------------

async def test_groq_turbo_contract(tmp_path):
    fake = FakeGroq(duration=8.0, language="arabic")
    w, _, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    p = tone(tmp_path / "c.f32", 8.0)
    res = await w.transcribe(p, None, "Acme Corp", 8.0)
    assert fake.violations == []
    (req,) = fake.requests
    assert req.fields["model"] == "whisper-large-v3-turbo"
    assert req.fields["response_format"] == "verbose_json"
    assert req.fields["timestamp_granularities[]"] == "segment"
    assert req.fields["prompt"] == "Acme Corp"
    assert "language" not in req.fields                      # Auto: the provider detects
    assert req.filename == "chunk.flac" and req.content_type == "audio/flac" and req.audio[:4] == b"fLaC"
    assert req.headers["authorization"] == f"Bearer {GROQ_KEY}"
    assert res["language"] == "ar"
    assert [s["start"] for s in res["segments"]] == [0.0, 4.0] and res["segments"][1]["end"] == 8.0
    assert res["segments"][0]["no_speech_prob"] == 0.01
    assert res["cloud"] == {"provider": "groq", "model": "whisper-large-v3-turbo", "sent_sec": 8.0, "requests": 1,
                            "usd_est": pytest.approx(0.04 * 10 / 3600, abs=2e-6), "timestamps": "segment"}
    assert res["audio_sec"] == 8.0 and res["processing_sec"] >= 0


async def test_openai_whisper1_contract_sends_mp3_and_language(tmp_path):
    fake = FakeOpenAI(duration=6.0)
    w, _, _ = worker(fake, "openai", "whisper-1")
    res = await w.transcribe(tone(tmp_path / "c.f32", 6.0), "ar", "", 6.0)
    assert fake.violations == []
    req = fake.requests[0]
    assert req.fields["language"] == "ar" and "prompt" not in req.fields
    assert req.fields["response_format"] == "verbose_json"
    assert req.filename == "chunk.mp3" and req.content_type == "audio/mpeg"
    assert res["cloud"]["timestamps"] == "segment" and res["language"] == "en"   # the provider's answer wins


async def test_gpt4o_has_approximate_timestamps_per_30s_piece(tmp_path):
    fake = FakeOpenAI(duration=30.0)
    w, _, _ = worker(fake, "openai", "gpt-4o-transcribe")
    p = tone(tmp_path / "c.f32", 95.0)
    res = await w.transcribe(p, "en", "", 95.0)
    assert fake.violations == []
    assert all(r.fields["response_format"] == "json" and "timestamp_granularities[]" not in r.fields
               for r in fake.requests)
    assert len(fake.requests) == res["cloud"]["requests"] == 3 or len(fake.requests) == 4
    segs = res["segments"]
    assert len(segs) == len(fake.requests) and segs[0]["start"] == 0.0
    assert all(a["end"] == pytest.approx(b["start"], abs=0.01) for a, b in zip(segs, segs[1:]))
    assert segs[-1]["end"] == pytest.approx(95.0, abs=0.01)
    assert res["cloud"]["timestamps"] == "approx" and res["language"] == "en"   # the chosen language
    assert res["cloud"]["sent_sec"] == pytest.approx(95.0, abs=0.01)
    assert res["cloud"]["usd_est"] == pytest.approx(0.36 * 95 / 3600, abs=2e-6)


async def test_offsets_are_relative_to_the_chunk_start(tmp_path):
    fake = FakeGroq(duration=5.0)
    w, _, _ = worker(fake, "groq", "whisper-large-v3")
    p = tone(tmp_path / "c.f32", 20.0)
    res = await w.transcribe(p, "en", "", 5.0, start_byte=10 * SAMPLE_RATE * 4, length=5 * SAMPLE_RATE * 4)
    assert res["segments"][0]["start"] == 0.0 and res["segments"][-1]["end"] == 5.0


async def test_long_chunk_is_split_and_segments_are_offset(tmp_path):
    fake = FakeGroq(duration=600.0)
    w, _, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    p = sparse(tmp_path / "c.f32", 1800)
    res = await w.transcribe(p, "en", "", 1800.0)
    assert len(fake.requests) == res["cloud"]["requests"] == 2
    starts = [s["start"] for s in res["segments"]]
    assert starts == sorted(starts) and starts[2] > 500            # the 2nd piece's segments come later


async def test_oversize_encoding_is_halved(tmp_path, monkeypatch):
    fake = FakeGroq(duration=5.0)
    w, _, _ = worker(fake, "groq", "whisper-large-v3")
    p = tone(tmp_path / "c.f32", 20.0)
    full = len(await encode(p, 0, 20 * SAMPLE_RATE, "flac"))
    monkeypatch.setattr(cloud_stt, "MAX_REQUEST_BYTES", int(full * 0.7))
    monkeypatch.setattr(cloud_stt, "plan_requests", lambda *a: [(0, 20 * SAMPLE_RATE)])   # as if the estimate was low
    res = await w.transcribe(p, "en", "", 20.0)
    assert res["cloud"]["requests"] == 2 and all(len(r.audio) <= int(full * 0.7) for r in fake.requests)
    assert res["cloud"]["sent_sec"] == pytest.approx(20.0, abs=0.01)


async def test_413_halves_once_then_fails(tmp_path):
    fake = FakeGroq(duration=5.0)
    w, _, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    p = tone(tmp_path / "c.f32", 20.0)
    fake.script = [too_large()]
    res = await w.transcribe(p, "en", "", 20.0)
    assert res["cloud"]["requests"] == 2
    cloud_stt.forget_pieces()                          # a finished request would be reused, not sent again
    fake.script = [too_large(), too_large()]          # the first half is also refused: no more halving
    with pytest.raises(WorkerError, match="413"):
        await w.transcribe(p, "en", "", 20.0)


async def test_the_prompt_is_sanitised_on_the_wire(tmp_path):
    fake = FakeOpenAI()
    w, _, _ = worker(fake, "openai", "whisper-1")
    await w.transcribe(tone(tmp_path / "c.f32", 3.0), None, "<Ali>\r\nHassan", 3.0)
    assert fake.violations == [] and fake.requests[0].fields["prompt"] == "Ali Hassan"


async def test_billing_minimum_applies_to_small_groq_requests(tmp_path):
    fake = FakeGroq(duration=3.0)
    w, _, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    res = await w.transcribe(tone(tmp_path / "c.f32", 3.0), "en", "", 3.0)
    assert res["cloud"]["usd_est"] == pytest.approx(0.04 * 10 / 3600, abs=2e-6)
    assert res["cloud"]["sent_sec"] == pytest.approx(3.0, abs=0.01)


async def test_translate_and_detect_never_touch_the_network(tmp_path):
    fake = FakeGroq()
    w, _, _ = worker(fake, "groq", "whisper-large-v3")
    p = tone(tmp_path / "c.f32", 2.0)
    with pytest.raises(WorkerError, match="translate runs locally"):
        await w.transcribe(p, None, "", 2.0, task="translate")
    assert await w.detect(p, 0, 8000) == {"language": None, "probability": None, "probs": {}}
    assert fake.calls == 0


async def test_no_key_fails_before_any_request(tmp_path):
    fake = FakeGroq()
    w, _, _ = worker(fake, "groq", "whisper-large-v3", key="")
    with pytest.raises(CloudAuthError):
        await w.transcribe(tone(tmp_path / "c.f32", 2.0), None, "", 2.0)
    assert fake.calls == 0 and w.cloud_status()["state"] == "no_key"


# --- 429 / quota / auth / 5xx / timeouts -----------------------------------------------------------------------

async def test_short_429_waits_and_retries_the_same_request(tmp_path):
    fake = FakeGroq(duration=4.0)
    w, sleeper, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [groq_429("2"), groq_429("1.5")]
    res = await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)
    assert sleeper.waits == [2.0, 1.5] and res["cloud"]["requests"] == 1 and len(fake.requests) == 1
    assert w.cloud_status()["state"] == "ready"


async def test_long_429_requeues_with_the_resume_time(tmp_path):
    fake = FakeGroq()
    w, sleeper, clock = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [groq_429("1800")]
    with pytest.raises(CloudRateLimited) as ei:
        await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)
    assert ei.value.until == clock.t + 1800 and sleeper.waits == []
    assert w.cloud_status()["state"] == "rate_limited"
    assert w.cloud_status()["rate_limited_until"] == clock.t + 1800
    clock.t += 1801
    assert w.cloud_status()["state"] == "untested"            # the wait is over


async def test_429_gives_up_after_five_retries(tmp_path):
    fake = FakeGroq()
    w, sleeper, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [groq_429("1")] * 6
    with pytest.raises(CloudRateLimited):
        await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)
    assert sleeper.waits == [1.0] * 5


async def test_insufficient_quota_fails_without_retry(tmp_path):
    fake = FakeOpenAI()
    w, sleeper, _ = worker(fake, "openai", "whisper-1")
    fake.script = [openai_quota()]
    with pytest.raises(CloudQuotaError, match="credit or quota"):
        await w.transcribe(tone(tmp_path / "c.f32", 3.0), None, "", 3.0)
    assert sleeper.waits == []


@pytest.mark.parametrize("fake_cls,provider,model", [(FakeGroq, "groq", "whisper-large-v3-turbo"),
                                                     (FakeOpenAI, "openai", "gpt-4o-transcribe")])
async def test_401_is_an_auth_error_and_never_echoes_the_key(tmp_path, fake_cls, provider, model):
    fake = fake_cls()
    w, sleeper, _ = worker(fake, provider, model, key="sk-test-WRONGKEY0123456789")
    with pytest.raises(CloudAuthError) as ei:
        await w.transcribe(tone(tmp_path / "c.f32", 3.0), None, "", 3.0)
    assert "WRONGKEY" not in str(ei.value) and "update it in System" in str(ei.value)
    assert sleeper.waits == [] and fake.requests == []
    assert w.cloud_status()["state"] == "auth_failed"


async def test_5xx_retries_with_backoff_then_goes_offline(tmp_path):
    fake = FakeGroq(duration=4.0)
    w, sleeper, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    p = tone(tmp_path / "c.f32", 4.0)
    fake.script = [server_error(503), server_error(500)]
    res = await w.transcribe(p, "en", "", 4.0)                  # recovers on the 3rd try
    assert sleeper.waits == [2.0, 4.0] and res["cloud"]["requests"] == 1
    sleeper.waits.clear()
    cloud_stt.forget_pieces()
    fake.script = [server_error(502)] * 4
    with pytest.raises(WorkerOffline, match="unavailable"):
        await w.transcribe(p, "en", "", 4.0)
    assert sleeper.waits == [2.0, 4.0, 8.0]
    assert w.cloud_status()["state"] == "offline"


async def test_timeouts_are_retried_like_5xx(tmp_path):
    fake = FakeOpenAI(duration=4.0)
    w, sleeper, _ = worker(fake, "openai", "whisper-1")
    fake.script = [timeout(), timeout(), timeout(), timeout()]
    with pytest.raises(WorkerOffline):
        await w.transcribe(tone(tmp_path / "c.f32", 4.0), None, "", 4.0)
    assert sleeper.waits == [2.0, 4.0, 8.0]


async def test_an_outage_longer_than_ten_minutes_fails_the_job(tmp_path):
    fake = FakeGroq(duration=4.0)
    w, sleeper, clock = worker(fake, "groq", "whisper-large-v3-turbo")
    p = tone(tmp_path / "c.f32", 4.0)
    fake.script = [server_error()] * 4
    with pytest.raises(WorkerOffline):                          # the first failed attempt: still only "offline"
        await w.transcribe(p, "en", "", 4.0)
    clock.t += 601                                              # ... and still failing 10 minutes later
    fake.script = [server_error()]
    with pytest.raises(CloudUnavailable):
        await w.transcribe(p, "en", "", 4.0)


async def test_400_is_a_redacted_truncated_failure(tmp_path):
    fake = FakeOpenAI()
    w, _, _ = worker(fake, "openai", "whisper-1")
    msg = f"audio rejected with {OPENAI_KEY} " + "x" * 500
    fake.script = [Fail(400, {"error": {"message": msg, "type": "invalid_request_error"}})]
    with pytest.raises(WorkerError) as ei:
        await w.transcribe(tone(tmp_path / "c.f32", 3.0), None, "", 3.0)
    assert OPENAI_KEY not in str(ei.value) and "400" in str(ei.value) and len(str(ei.value)) < 400


# --- test(), status, refusals ----------------------------------------------------------------------------------

async def test_test_lists_models_for_free_and_records_the_result():
    fake = FakeGroq()
    w, _, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    assert w.cloud_status()["state"] == "untested"
    out = await w.test()
    assert out["ok"] and out["models"] == ["whisper-large-v3", "whisper-large-v3-turbo"] and "error" not in out
    assert fake.gets == ["/openai/v1/models"] and fake.requests == []
    assert w.cloud_status()["state"] == "ready" and w.cloud_status()["last_test_at"] is not None


async def test_test_reports_a_missing_model_a_bad_key_and_an_outage():
    fake = FakeOpenAI()
    w, _, _ = worker(fake, "openai", "gpt-5-not-real")
    out = await w.test()
    assert not out["ok"] and "model_not_found" in out["error"]
    w, _, _ = worker(fake, "openai", "whisper-1", key="sk-test-WRONGKEY0123456789")
    out = await w.test()
    assert not out["ok"] and "rejected the API key" in out["error"] and "WRONGKEY" not in out["error"]
    assert w.cloud_status()["state"] == "auth_failed"
    w, _, _ = worker(fake, "openai", "whisper-1")
    fake.models_status = 500
    out = await w.test()
    assert not out["ok"] and "500" in out["error"]
    w, _, _ = worker(fake, "openai", "whisper-1", key="")
    assert (await w.test())["error"] == "no API key" and fake.calls == 3


async def test_a_successful_test_clears_auth_failed():
    fake = FakeGroq()
    clock = Clock()
    status = CloudStatus(clock)
    bad = CloudSTTWorker("groq", "gsk_TESTbadbadbadbad", "whisper-large-v3", transport=fake.transport, status=status)
    await bad.test()
    assert status.state() == "auth_failed"
    good = CloudSTTWorker("groq", GROQ_KEY, "whisper-large-v3", transport=fake.transport, status=status)
    assert (await good.test())["ok"] and status.state() == "ready"


async def test_probe_health_and_status_make_no_network_call():
    def boom(request):
        raise AssertionError("network call")
    w = CloudSTTWorker("groq", GROQ_KEY, "whisper-large-v3-turbo", transport=httpx.MockTransport(boom))
    p, h = await w.probe(fresh=True), await w.health(fresh=True)
    assert p["models_capable"] is False and p["cloud"]["state"] == "untested"
    assert h["online"] and h["backend"] == "cloud" and h["model_id"] == "whisper-large-v3-turbo"
    assert h["active_mem_bytes"] == 0 and h["models"] is None
    assert await w.unload() == {} and await w.tts_status() is None
    assert GROQ_KEY not in repr(h) and GROQ_KEY not in repr(p)


async def test_manage_text_and_tts_calls_are_refused_without_network():
    def boom(request):
        raise AssertionError("network call")
    w = CloudSTTWorker("openai", OPENAI_KEY, "whisper-1", transport=httpx.MockTransport(boom))
    for call in (w.text_generate("secret meeting", "text"), w.set_idle(whisper=5), w.download("x"),
                 w.delete_model("x"), w.set_config(5), w.tts_load()):
        with pytest.raises(CloudNotApplicable):
            await call
    with pytest.raises(CloudNotApplicable):
        async for _ in w.tts_speak("hi", "v", "en"):
            pass
    with pytest.raises(CloudNotApplicable):               # the client never sends the key anywhere but the provider
        await w._send("GET", "https://evil.example/v1/models")


def test_status_states_and_sharing():
    clock = Clock()
    s = CloudStatus(clock)
    assert s.state(False) == "no_key" and s.state() == "untested"
    s.mark_ok()
    assert s.state() == "ready"
    s.mark_failure()
    assert s.state() == "offline"
    clock.t += 61
    assert s.state() == "ready"                           # an old failure is no longer shown
    s.mark_rate_limited(clock.t + 10)
    assert s.state() == "rate_limited"
    s.reset()
    assert s.state() == "untested"
    assert cloud_stt.status_for("w1") is cloud_stt.status_for("w1")
    cloud_stt.forget_status("w1")


def test_unknown_provider_is_rejected():
    with pytest.raises(ValueError):
        CloudSTTWorker("deepgram", "k", "m")


# --- privacy: logs ---------------------------------------------------------------------------------------------

async def test_logs_never_carry_transcript_text_prompt_or_keys(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    p = tone(tmp_path / "c.f32", 4.0)
    for fake, provider, model in ((FakeGroq(duration=4.0), "groq", "whisper-large-v3-turbo"),
                                  (FakeOpenAI(duration=4.0), "openai", "gpt-4o-mini-transcribe")):
        w, _, _ = worker(fake, provider, model)
        fake.script = [groq_429("1"), server_error(503)]
        res = await w.transcribe(p, "en", "SECRET-PROMPT-WORDS", 4.0)
        assert SECRET_TEXT in str(res["segments"])           # the text is in the result, not in the logs
        await w.test()
        bad, _, _ = worker(fake, provider, model, key="sk-test-WRONGKEY0123456789")
        with pytest.raises(CloudAuthError):
            await bad.transcribe(p, None, "SECRET-PROMPT-WORDS", 4.0)
        fake.script = [Fail(400, {"error": {"message": f"bad {fake.key}"}})]
        with pytest.raises(WorkerError):
            await w.transcribe(p, None, "SECRET-PROMPT-WORDS", 4.0)
    logs = caplog.text
    assert "cloud stt" in logs                               # it does log sizes/timings/status codes
    for needle in (SECRET_TEXT, "SECRET-PROMPT-WORDS", GROQ_KEY, OPENAI_KEY, "WRONGKEY"):
        assert needle not in logs


def test_fakes_validate_what_they_receive():
    """The fake rejects a bad request (so the client tests prove the wire format, not just the happy path)."""
    fake = FakeOpenAI()
    c = httpx.Client(transport=fake.transport, base_url="https://api.openai.com/v1",
                     headers={"Authorization": f"Bearer {OPENAI_KEY}"})
    flac_ok = b"fLaC" + b"\0" * 10
    r = c.post("/audio/transcriptions", data={"model": "gpt-4o-transcribe", "response_format": "verbose_json"},
               files={"file": ("a.flac", flac_ok, "audio/flac")})
    assert r.status_code == 400 and "not supported" in r.json()["error"]["message"]
    r = c.post("/audio/transcriptions", data={"model": "whisper-1", "prompt": "a<b"},
               files={"file": ("a.flac", flac_ok, "audio/flac")})
    assert r.status_code == 400 and "prompt" in r.json()["error"]["message"]
    r = c.post("/audio/transcriptions", data={"model": "whisper-1"}, files={"file": ("a.flac", b"junk", "audio/flac")})
    assert r.status_code == 400 and "valid .flac" in r.json()["error"]["message"]
    assert len(fake.violations) == 3 and fake.requests == []
    req = httpx.Request("POST", "https://x/y", data={"a": ["1", "2"]}, files={"file": ("f.mp3", b"ID3", "audio/mpeg")})
    req.read()
    f, files = parse_multipart(req)
    assert f == {"a": ["1", "2"]} and files["file"][0] == "f.mp3"


# --- fix batch (review W1-W6, QA D1-D3) ------------------------------------------------------------------------

def test_quiet_cuts_merge_a_tiny_tail(tmp_path):
    # noise with quiet gaps at 32.5 s and 65.4 s; the range ends 0.85 s after the second cut
    sb = int(66.3 * SAMPLE_RATE)
    a = array("f", ((0.3 if i % 2 else -0.3) for i in range(sb)))
    for g in (int(32.5 * SAMPLE_RATE), int(65.4 * SAMPLE_RATE)):
        for i in range(g, g + SAMPLE_RATE // 5):
            a[i] = 0.0
    p = tmp_path / "n.f32"
    p.write_bytes(a.tobytes())
    cuts = quiet_cuts(str(p), 0, sb, 30)
    assert cuts[0] == 0 and cuts[-1] == sb and len(cuts) == 3          # the ~0.85 s tail was merged back
    assert all((y - x) >= SAMPLE_RATE for x, y in zip(cuts, cuts[1:]))


async def test_encode_cancel_kills_ffmpeg(tmp_path, monkeypatch):
    import asyncio
    started = {}
    real = asyncio.create_subprocess_exec

    async def slow(*a, **k):
        proc = await real("sleep", "30", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                          stderr=asyncio.subprocess.PIPE)
        started["p"] = proc
        return proc
    monkeypatch.setattr(asyncio, "create_subprocess_exec", slow)
    p = tone(tmp_path / "t.f32", 1.0)
    task = asyncio.create_task(encode(p, 0, SAMPLE_RATE, "flac"))
    for _ in range(100):
        await asyncio.sleep(0.01)
        if "p" in started:
            break
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert started["p"].returncode is not None            # reaped, not left running


@pytest.mark.parametrize("hdr,expect", [("nan", 5.0), ("inf", 5.0), ("-3", 1.0), ("0", 1.0), ("1e999", 5.0)])
async def test_retry_after_is_finite_and_clamped(tmp_path, hdr, expect):
    fake = FakeGroq(duration=4.0)
    w, sleeper, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [Fail(429, {"error": {"message": "slow down"}}, {"retry-after": hdr})]
    await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)
    assert sleeper.waits == [expect]


async def test_long_nan_free_until_is_finite(tmp_path):
    fake = FakeGroq()
    w, _, clock = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [Fail(429, {"error": {"message": "x"}}, {"retry-after": "inf", "x-ratelimit-reset-requests": "9m"})]
    with pytest.raises(CloudRateLimited) as ei:
        await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)
    assert ei.value.until == clock.t + 540


async def test_403_without_key_wording_is_generic_and_not_auth_failed(tmp_path):
    fake = FakeGroq()
    w, _, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [Fail(403, {"error": {"message": "Request blocked by region policy"}})]
    with pytest.raises(WorkerError, match=r"refused the request \(403\)") as ei:
        await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)
    assert not isinstance(ei.value, CloudAuthError) and w.cloud_status()["state"] != "auth_failed"
    fake.script = [Fail(403, {"error": {"message": "Invalid API key", "code": "invalid_api_key"}})]
    with pytest.raises(CloudAuthError):
        await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)
    assert w.cloud_status()["state"] == "auth_failed"


@pytest.mark.parametrize("status", [301, 302, 304])
async def test_any_3xx_is_an_error_not_an_empty_transcript(tmp_path, status):
    fake = FakeGroq()
    w, _, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [Fail(status, {})]
    with pytest.raises(WorkerError, match=str(status)):
        await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)


@pytest.mark.parametrize("body", [[1, 2], "just text", None, 5])
async def test_non_object_200_body_is_a_worker_error(tmp_path, body):
    fake = FakeGroq()
    w, _, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [Fail(200, body if isinstance(body, dict) else None)]
    fake.script[0].body = None
    import json as _json
    fake.script = [httpx_json(200, body)]
    with pytest.raises(WorkerError, match="unreadable"):
        await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)


def httpx_json(status, body):
    """A scripted 200 whose JSON body is any value (Fail only takes dicts/str)."""
    import json as _json
    return Fail(status, _json.dumps(body))


async def test_malformed_segments_are_skipped_not_raised(tmp_path):
    fake = FakeGroq()
    w, _, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [Fail(200, {"language": ["en"], "text": "t", "segments": [
        {"start": None, "end": 1, "text": "bad start"}, {"start": "x", "end": 2, "text": "bad"},
        "junk", {"start": 0, "end": 1, "text": None}, {"start": 1, "end": 2.5, "text": " ok ",
                                                        "no_speech_prob": "n/a"}]})]
    res = await w.transcribe(tone(tmp_path / "c.f32", 4.0), None, "", 4.0)
    assert res["segments"] == [{"start": 1.0, "end": 2.5, "text": "ok"}] and res["language"] is None


def test_redact_catches_a_key_glued_to_a_word_character():
    assert "sk-ZZZZ" not in _redact("Xsk-" + "Z" * 30) and "gsk_Q" not in _redact("abcgsk_" + "Q" * 30)


def test_is_cloud_accepts_sqlite_row_and_trailing_dot():
    import sqlite3
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    row = c.execute("select 'openai_compatible' as kind, 'https://api.groq.com./openai/v1' as url").fetchone()
    assert is_cloud(row) and is_cloud({"kind": "openai_compatible", "url": "https://api.openai.com./v1"})
    assert not is_cloud(c.execute("select 'native' as kind, 'http://x' as url").fetchone())


def test_gpt4o_pieces_leave_room_for_the_quiet_cut_search(tmp_path):
    assert cloud_stt.capability("openai", "gpt-4o-transcribe")["max_sec"] - cloud_stt.SEARCH_MARGIN_SEC >= 30
    assert cloud_stt.MAX_REQUEST_BYTES == 24_000_000


# --- second review ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("hdr", ["999999999", "86400"])
async def test_retry_after_is_capped_at_an_hour(tmp_path, hdr):
    fake = FakeGroq()
    w, sleeper, clock = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [Fail(429, {"error": {"message": "x"}}, {"retry-after": hdr})]
    with pytest.raises(CloudRateLimited) as ei:
        await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)
    assert ei.value.until == clock.t + cloud_stt.RETRY_AFTER_CAP == clock.t + 3600 and sleeper.waits == []
    assert cloud_stt._retry_after(httpx.Response(429, headers={"x-ratelimit-reset-tokens": "9999h"})) == 3600.0


async def test_a_successful_test_clears_the_rate_limit():
    fake = FakeGroq()
    w, _, clock = worker(fake, "groq", "whisper-large-v3-turbo")
    w.status.mark_rate_limited(clock.t + 1000)
    assert w.cloud_status()["state"] == "rate_limited"
    assert (await w.test())["ok"] and w.cloud_status()["state"] == "ready"
    assert w.status.rate_limited_until is None


@pytest.mark.parametrize("msg,code", [
    ("The project `proj_x` does not have access to model `whisper-large-v3`.", "model_permission_blocked_project"),
    ("Project `proj_x` does not have access to model `gpt-4o-transcribe`", "model_not_found"),
    ("You do not have permission to perform this action", "permission_denied")])
async def test_model_or_project_permission_403_is_generic(tmp_path, msg, code):
    fake = FakeGroq()
    w, _, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [Fail(403, {"error": {"message": msg, "code": code}})]
    with pytest.raises(WorkerError, match=r"refused the request \(403\)") as ei:
        await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)
    assert not isinstance(ei.value, CloudAuthError) and w.cloud_status()["state"] != "auth_failed"


@pytest.mark.parametrize("msg,code", [("Incorrect API key provided: abc", "invalid_api_key"),
                                      ("Invalid Authentication", ""), ("Invalid API Key", "invalid_api_key")])
async def test_key_wording_403_is_an_auth_error(tmp_path, msg, code):
    fake = FakeGroq()
    w, _, _ = worker(fake, "groq", "whisper-large-v3-turbo")
    fake.script = [Fail(403, {"error": {"message": msg, "code": code}})]
    with pytest.raises(CloudAuthError):
        await w.transcribe(tone(tmp_path / "c.f32", 4.0), "en", "", 4.0)


async def test_error_is_redacted_before_truncation(tmp_path):
    fake = FakeOpenAI()
    w, _, _ = worker(fake, "openai", "whisper-1")
    msg = "x" * 285 + " " + OPENAI_KEY             # the key straddles the 300-char cut
    fake.script = [Fail(400, {"error": {"message": msg}})]
    with pytest.raises(WorkerError) as ei:
        await w.transcribe(tone(tmp_path / "c.f32", 3.0), None, "", 3.0)
    assert "sk-" not in str(ei.value) and "sk" not in str(ei.value).split("x" * 285)[-1]


async def test_cancel_survives_a_kill_that_finds_no_process(tmp_path, monkeypatch):
    import asyncio
    import os
    import signal
    real = asyncio.create_subprocess_exec

    async def quick(*a, **k):
        proc = await real("sleep", "30", stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                          stderr=asyncio.subprocess.PIPE)

        def kill():                       # the process dies, but kill() reports it was already gone
            os.kill(proc.pid, signal.SIGKILL)
            raise ProcessLookupError()
        proc.kill = kill
        return proc
    monkeypatch.setattr(asyncio, "create_subprocess_exec", quick)
    task = asyncio.create_task(encode(tone(tmp_path / "t.f32", 1.0), 0, SAMPLE_RATE, "mp3"))
    await asyncio.sleep(0.3)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):                 # not ProcessLookupError
        await task


def test_plan_sizing_subtracts_the_search_margin(tmp_path):
    p = sparse(tmp_path / "a.f32", 4000)
    pieces = plan_requests("openai", "whisper-1", p, 0, 4000 * SAMPLE_RATE * 4)    # mp3: 4000 s by estimate
    assert len(pieces) == 2                                                           # 4000 s no longer fits one
    assert max((b - a) for a, b in pieces) / SAMPLE_RATE <= 24_000_000 / 6000 + 1


async def test_halving_a_short_piece_does_not_make_tiny_pieces(tmp_path, monkeypatch):
    fake = FakeGroq(duration=5.0)
    w, _, _ = worker(fake, "groq", "whisper-large-v3")
    p = tone(tmp_path / "c.f32", 12.0)
    full = len(await encode(p, 0, 12 * SAMPLE_RATE, "flac"))
    monkeypatch.setattr(cloud_stt, "MAX_REQUEST_BYTES", int(full * 0.7))
    monkeypatch.setattr(cloud_stt, "plan_requests", lambda *a: [(0, 12 * SAMPLE_RATE)])
    await w.transcribe(p, "en", "", 12.0)
    sizes = [len(r.audio) for r in fake.requests]
    assert len(sizes) == 2 and min(sizes) > full * 0.3        # two real halves (the cut stayed within 1.5 s of the middle)


async def test_interrupted_chunk_reports_partial_usage_and_resumes_without_resending(tmp_path):
    """P6-3 review 1: a 429 on piece N keeps pieces 1..N-1 (their usage rides on the exception, their results are
    reused by the resume), so nothing is sent or billed twice."""
    fake = FakeOpenAI(duration=30.0)
    p = tone(tmp_path / "c.f32", 95.0)
    real = fake._handle
    state = {"n": 0}

    def armed(request):
        if request.method == "POST" and len(fake.requests) == 2 and not state["n"]:
            state["n"] = 1
            fake.script.append(groq_429("300"))
        return real(request)
    w2 = CloudSTTWorker("openai", fake.key, "gpt-4o-transcribe", transport=httpx.MockTransport(armed),
                        status=CloudStatus(), sleep=Sleeper(Clock()))
    with pytest.raises(CloudRateLimited) as e:
        await w2.transcribe(p, "en", "", 95.0)
    assert e.value.cloud["requests"] == 2 and e.value.cloud["sent_sec"] == pytest.approx(60.0, abs=8.0)
    assert e.value.cloud["usd_est"] == pytest.approx(0.36 * e.value.cloud["sent_sec"] / 3600, rel=0.05)
    res = await w2.transcribe(p, "en", "", 95.0)
    assert len(fake.requests) == 4 and res["cloud"]["requests"] == 2             # only the missing pieces were sent
    assert len(res["segments"]) == 4 and res["segments"][-1]["end"] == pytest.approx(95.0, abs=0.01)
    cloud_stt.forget_pieces(p)
    res = await w2.transcribe(p, "en", "", 95.0)                                 # forgotten: sent in full again
    assert res["cloud"]["requests"] == 4


async def test_a_failing_piece_also_reports_what_was_sent_before_it(tmp_path):
    fake = FakeOpenAI(duration=30.0)
    real = fake._handle

    def armed(request):
        if request.method == "POST" and len(fake.requests) == 1 and not fake.script:
            fake.script.append(Fail(400, {"error": {"message": "bad", "type": "invalid_request_error"}}))
        return real(request)
    w = CloudSTTWorker("openai", fake.key, "gpt-4o-transcribe", transport=httpx.MockTransport(armed),
                       status=CloudStatus(), sleep=Sleeper(Clock()))
    p = tone(tmp_path / "c.f32", 95.0)
    with pytest.raises(WorkerError) as e:
        await w.transcribe(p, "en", "", 95.0)
    assert e.value.cloud["requests"] == 1


def test_piece_cache_expires_is_bounded_and_forgets_by_file(monkeypatch):
    from whisper_app.cloud_stt import _piece_get, _piece_put
    cloud_stt.forget_pieces()
    now = [1000.0]
    monkeypatch.setattr(cloud_stt.time, "monotonic", lambda: now[0])

    def key(i, path="/a.f32"):
        return ("openai:x", "{}", path, i, i + 1, 10)
    _piece_put(key(0), {"text": "t"})
    assert _piece_get(key(0)) == {"text": "t"}
    now[0] += cloud_stt.PIECE_TTL_SEC + 1                      # expired: not served, and pruned on the next put
    assert _piece_get(key(0)) is None
    _piece_put(key(1), {"text": "t"})
    _piece_put(key(2), {"text": "t"})
    now[0] += cloud_stt.PIECE_TTL_SEC + 1
    _piece_put(key(3), {"text": "t"})
    assert list(cloud_stt._PIECES) == [key(3)]
    # count cap: the oldest go first
    monkeypatch.setattr(cloud_stt, "PIECE_CACHE_MAX", 3)
    for i in range(10, 16):
        _piece_put(key(i), {"text": "t"})
    assert [k[3] for k in cloud_stt._PIECES] == [13, 14, 15]
    # text bound
    monkeypatch.setattr(cloud_stt, "PIECE_CACHE_MAX_BYTES", 200)
    for i in range(20, 24):
        _piece_put(key(i), {"text": "x" * 80})
    assert cloud_stt._PIECE_BYTES <= 200 and len(cloud_stt._PIECES) <= 2
    # per-file forget keeps the byte count honest
    _piece_put(key(30, "/b.f32"), {"text": "y"})
    cloud_stt.forget_pieces("/b.f32")
    assert all(k[2] != "/b.f32" for k in cloud_stt._PIECES)
    cloud_stt.forget_pieces()
    assert not cloud_stt._PIECES and cloud_stt._PIECE_BYTES == 0
