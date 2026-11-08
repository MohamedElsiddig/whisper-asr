"""P10 S1 (MW1): Wyoming listeners — the real `wyoming` client against ListenerServer + WhisperEngine (fake worker).

Listeners bind 127.0.0.1:0; nothing reaches a real service. Peers other than loopback are simulated with `peer_of`.
"""
import asyncio
import json
import logging
import os
import socket
import time

import httpx
import numpy as np
import pytest
from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.client import AsyncTcpClient
from wyoming.event import Event as LibEvent
from wyoming.info import Describe, Info
from wyoming.ping import Ping, Pong

from conftest import FakeWorker
from test_gpu_share import LM_URL
from test_gpu_share_speech import CHAT, ChatAwareWorker, lm_with_chat
from whisper_app.rules import ARABIC_LEAD_IN
from whisper_app import gpu_share as gs
from whisper_app import utterance
from whisper_app import wyoming as wy
from whisper_app.utterance import AudioFormat, EngineError, EngineResult, WhisperEngine, is_prompt_echo, to_mono16k
from whisper_app.wyoming_server import (ConnBudget, ListenerConfig, ListenerServer, RecentRing, hint_language,
                                        peer_allowed)

SR = 16000
SAY = [{"start": 0.0, "end": 1.0, "text": "turn on the kitchen light"}]


# ---------------------------------------------------------------- audio + client helpers
def tone(sec: float, *, rate: int = SR, channels: int = 1, amp: float = 0.1) -> bytes:
    """1 kHz sine as s16le, `channels` interleaved."""
    t = np.arange(int(round(sec * rate))) / rate
    a = (amp * np.sin(2 * np.pi * 1000 * t) * 32767).astype("<i2")
    return np.repeat(a, channels).astype("<i2").tobytes() if channels > 1 else a.tobytes()


def silence(sec: float) -> bytes:
    return b"\x00\x00" * int(sec * SR)


async def send_request(c: AsyncTcpClient, pcm: bytes, *, rate=SR, width=2, channels=1, language="en",
                       step=32000) -> LibEvent:
    await c.write_event(Transcribe(language=language).event())
    await c.write_event(AudioStart(rate=rate, width=width, channels=channels, timestamp=0).event())
    for i in range(0, len(pcm), step):
        await c.write_event(AudioChunk(rate=rate, width=width, channels=channels, audio=pcm[i:i + step],
                                       timestamp=0).event())
    await c.write_event(AudioStop().event())
    return await asyncio.wait_for(c.read_event(), 10)


async def one_request(port: int, pcm: bytes, **kw) -> LibEvent:
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    try:
        return await send_request(c, pcm, **kw)
    finally:
        await quiet_disconnect(c)


async def quiet_disconnect(c: AsyncTcpClient) -> None:
    try:
        await c.disconnect()
    except (ConnectionError, OSError):
        pass


async def describe(port: int) -> Info:
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    try:
        await c.write_event(Describe().event())
        return Info.from_event(await asyncio.wait_for(c.read_event(), 5))
    finally:
        await quiet_disconnect(c)


def text_of(ev: LibEvent) -> str:
    assert ev is not None and ev.type == "transcript", ev
    return Transcript.from_event(ev).text


def error_code(ev: LibEvent) -> str:
    assert ev is not None and ev.type == "error", ev
    return ev.data["code"]


async def wait_until(cond, timeout=2.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not cond():
        assert asyncio.get_running_loop().time() < deadline, "condition not reached"
        await asyncio.sleep(0.01)


# ---------------------------------------------------------------- fixtures
@pytest.fixture
async def listen():
    """Factory: start a listener on 127.0.0.1:0; all are stopped at teardown."""
    started = []

    async def make(engine, *, cfg=None, **kw) -> ListenerServer:
        base = {"id": "l-en", "name": "Assist EN", "port": 0, "language": "en"}
        srv = ListenerServer(ListenerConfig(**{**base, **(cfg or {})}), engine, host="127.0.0.1", **kw)
        await srv.start()
        assert srv.state == "listening" and srv.port
        started.append(srv)
        return srv

    yield make
    for srv in started:
        await srv.stop()


@pytest.fixture
async def wh(make_harness):
    h = await make_harness()
    h.worker.segments = list(SAY)
    return h


def whisper(h, **kw) -> WhisperEngine:
    return WhisperEngine(h.svc.pool, h.svc.runtime_settings, h.svc.vocabulary, h.svc.tmp, **kw)


class FakeEngine:
    def __init__(self, text="hello there"):
        self.text, self.calls = text, []

    async def transcribe(self, req):
        self.calls.append(req)
        return EngineResult(text=f"{self.text} {len(self.calls)}", language=req.language or "en", model=req.model,
                            worker_name="fake", audio_sec=len(req.pcm) / SR)


# ---------------------------------------------------------------- info
@pytest.mark.parametrize("language,expected", [("en", ["en"]), ("ar", ["ar"]), ("auto", ["ar", "en"])])
async def test_info_languages_per_listener(wh, listen, language, expected):
    srv = await listen(whisper(wh), cfg={"language": language, "name": f"Assist {language}", "model": "large-v3"})
    info = await describe(srv.port)
    asr = info.asr[0]
    assert asr.name == f"Assist {language}" and asr.installed is True
    assert asr.models[0].languages == expected and asr.models[0].name == "large-v3"


async def test_info_installed_while_worker_offline(wh, listen):
    wh.worker.online = False
    srv = await listen(whisper(wh))
    info = await describe(srv.port)
    assert info.asr[0].installed is True and info.asr[0].models[0].installed is True
    assert error_code(await one_request(srv.port, tone(1.5))) == "offline"


# ---------------------------------------------------------------- transcribing
async def test_full_request_gives_transcript(wh, listen):
    srv = await listen(whisper(wh))
    ev = await one_request(srv.port, tone(2.0))
    assert text_of(ev) == "turn on the kitchen light" and ev.data["language"] == "en"
    call = wh.worker.calls[-1]
    assert call["language"] == "en" and call["bytes"] == 2 * SR * 4 and call["audio_sec"] == pytest.approx(2.0)
    assert call["model"] == "mlx-community/whisper-large-v3-turbo"           # turbo on the native worker
    assert not [f for f in os.listdir(wh.svc.tmp) if f.startswith("wy-")]
    entry = srv.recent.list()[0]
    assert entry["outcome"] == "ok" and entry["heard"] == "turn on the kitchen light" and entry["allowed"] is True
    assert entry["chars"] == 25
    assert entry["audio_sec"] == pytest.approx(2.0) and entry["worker"] and entry["fallback_from"] is None


async def test_two_requests_ping_and_unknown_event_on_one_connection(wh, listen):
    srv = await listen(whisper(wh))
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(LibEvent(type="select-program", data={"name": "x"}))    # ignored
        await c.write_event(Ping(text="p1").event())
        pong = await asyncio.wait_for(c.read_event(), 5)
        assert pong.type == "pong" and Pong.from_event(pong).text == "p1"
        assert text_of(await send_request(c, tone(1.5))) == "turn on the kitchen light"
        wh.worker.segments = [{"start": 0.0, "end": 1.0, "text": "and the hallway"}]
        assert text_of(await send_request(c, tone(1.0))) == "and the hallway"
        await c.write_event(Describe().event())
        assert (await asyncio.wait_for(c.read_event(), 5)).type == "info"
    finally:
        await quiet_disconnect(c)
    assert len(wh.worker.calls) == 2


async def test_silence_is_empty_without_a_worker_call(wh, listen):
    srv = await listen(whisper(wh))
    assert text_of(await one_request(srv.port, silence(2.0))) == ""
    assert text_of(await one_request(srv.port, tone(0.2))) == ""                 # under 0.3 s
    assert text_of(await one_request(srv.port, b"")) == ""                       # no audio at all
    assert wh.worker.calls == []
    assert srv.recent.list()[0]["outcome"] == "silent"


async def test_filler_only_result_is_empty(wh, listen):
    srv = await listen(whisper(wh))
    # a subtitle credit over quiet audio (above the silence gate, below the filler LOW_RMS): fillers.py drops it
    wh.worker.segments = [{"start": 0.0, "end": 2.0, "text": "ترجمة نانسي قنقر"}]
    assert text_of(await one_request(srv.port, tone(2.0, amp=0.011))) == ""
    assert len(wh.worker.calls) == 1
    # a hallucination loop collapses to one line, real speech kept
    wh.worker.segments = [{"start": 0.0, "end": 0.5, "text": "lights on"}] * 4
    assert text_of(await one_request(srv.port, tone(2.0))) == "lights on"


async def test_31_second_stream_is_cut_at_30(wh, listen):
    srv = await listen(whisper(wh))
    ev = await one_request(srv.port, tone(31.0))
    assert text_of(ev) == "turn on the kitchen light"
    assert wh.worker.calls[-1]["bytes"] == 30 * SR * 4 and wh.worker.calls[-1]["audio_sec"] == pytest.approx(30.0)


async def test_8khz_stereo_is_converted_to_16k_mono(wh, listen):
    srv = await listen(whisper(wh))
    ev = await one_request(srv.port, tone(2.0, rate=8000, channels=2), rate=8000, channels=2)
    assert text_of(ev) == "turn on the kitchen light"
    assert wh.worker.calls[-1]["bytes"] == 2 * SR * 4


async def test_width_4_is_bad_format(wh, listen):
    srv = await listen(whisper(wh))
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(AudioStart(rate=SR, width=4, channels=1).event())
        assert error_code(await asyncio.wait_for(c.read_event(), 5)) == "bad_format"
        assert await asyncio.wait_for(c.read_event(), 5) is None                    # closed
    finally:
        await quiet_disconnect(c)
    assert wh.worker.calls == []


async def test_chunk_format_mismatch_is_bad_format(wh, listen):
    srv = await listen(whisper(wh))
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(AudioStart(rate=SR, width=2, channels=1).event())
        await c.write_event(AudioChunk(rate=SR, width=2, channels=2, audio=tone(0.5)).event())
        assert error_code(await asyncio.wait_for(c.read_event(), 5)) == "bad_format"
    finally:
        await quiet_disconnect(c)


async def test_vocabulary_on_and_off(wh, listen):
    wh.svc.vocabulary.store.create("GoDaddy")
    on = await listen(whisper(wh), cfg={"vocabulary": True})
    await one_request(on.port, tone(1.0))
    assert "GoDaddy" in wh.worker.calls[-1]["prompt"]
    off = await listen(whisper(wh), cfg={"id": "l-off", "vocabulary": False})
    await one_request(off.port, tone(1.0))
    assert wh.worker.calls[-1]["prompt"] == ""


async def test_arabic_listener_prompt_matches_live_no_lead_in_for_terms_only(wh, listen):
    """As Live/jobs (vocabulary.plan): the lead-in is decided on the user's prompt alone; a listener has none, so
    Latin-only terms go without it."""
    wh.svc.vocabulary.store.create("GoDaddy")
    srv = await listen(whisper(wh), cfg={"language": "ar", "model": "large-v3"})
    ev = await one_request(srv.port, tone(1.0), language="ar")
    assert ev.data["language"] == "ar"
    call = wh.worker.calls[-1]
    assert call["language"] == "ar" and call["prompt"] == "Names and terms: GoDaddy"
    assert ARABIC_LEAD_IN not in call["prompt"]
    assert call["model"] == "mlx-community/whisper-large-v3-mlx"


async def test_auto_listener_uses_the_hint_else_no_language_and_no_prompt(wh, listen):
    wh.svc.vocabulary.store.create("GoDaddy")
    srv = await listen(whisper(wh), cfg={"language": "auto"})
    await one_request(srv.port, tone(1.0), language="en-US")
    assert wh.worker.calls[-1]["language"] == "en" and "GoDaddy" in wh.worker.calls[-1]["prompt"]
    ev = await one_request(srv.port, tone(1.0), language="fr")
    assert wh.worker.calls[-1]["language"] is None and wh.worker.calls[-1]["prompt"] == ""
    assert ev.data["language"] == "ar"                       # what the worker reported
    assert wh.worker.detect_calls == []
    # an en listener ignores the hint
    en = await listen(whisper(wh), cfg={"id": "l-en2"})
    await one_request(en.port, tone(1.0), language="ar")
    assert wh.worker.calls[-1]["language"] == "en"


def test_hint_language():
    assert hint_language("en-US") == "en" and hint_language("ar_SA") == "ar" and hint_language("AR") == "ar"
    assert hint_language("fr") is None and hint_language(None) is None and hint_language(5) is None


# ---------------------------------------------------------------- failures
async def test_live_busy_with_manual_routing_is_busy(wh, listen):
    wh.svc.workers.set_routing("wait")
    gate = wh.svc.pool.gate(wh.svc.workers.default()["id"])
    await gate.acquire_batch()                                       # a batch chunk is in flight
    try:
        srv = await listen(whisper(wh))
        assert error_code(await one_request(srv.port, tone(1.0))) == "busy"
        assert wh.worker.calls == []
    finally:
        gate.release()
    assert text_of(await one_request(srv.port, tone(1.0))) == "turn on the kitchen light"


async def test_live_busy_falls_back_to_the_next_ready_worker(wh, listen, monkeypatch):
    pool = wh.svc.pool
    assert wh.svc.workers.routing()["fallback"] == "next_ready"
    default_id = wh.svc.workers.default()["id"]
    second_row = wh.svc.workers.create(name="GPU box", kind="openai_compatible", url="http://192.168.1.50:9000/v1")
    second = FakeWorker()
    second.segments = [{"start": 0.0, "end": 1.0, "text": "from the second worker"}]
    orig_client, orig_probe = pool.client, pool.probe

    def client(row):
        return second if row is not None and row["id"] == second_row["id"] else orig_client(row)

    async def probe(row, force=False):
        if row["id"] == second_row["id"]:
            return {"status": "ready"}
        return await orig_probe(row, force)

    monkeypatch.setattr(pool, "client", client)
    monkeypatch.setattr(pool, "probe", probe)
    gate = pool.gate(default_id)
    await gate.acquire_batch()
    try:
        srv = await listen(whisper(wh))
        assert text_of(await one_request(srv.port, tone(1.0))) == "from the second worker"
    finally:
        gate.release()
    assert wh.worker.calls == [] and len(second.calls) == 1
    entry = srv.recent.list()[0]
    assert entry["worker"] == "GPU box" and entry["fallback_from"] == default_id


async def test_worker_busy_and_error_codes(wh, listen):
    srv = await listen(whisper(wh))
    wh.worker.busy_times = 1
    assert error_code(await one_request(srv.port, tone(1.0))) == "busy"
    wh.worker.fail = "boom"
    assert error_code(await one_request(srv.port, tone(1.0))) == "error"


async def test_model_not_installed(wh, listen):
    wh.worker.installed = set()
    srv = await listen(whisper(wh))
    ev = await one_request(srv.port, tone(1.0))
    assert error_code(ev) == "model_missing"
    assert srv.recent.list()[0]["outcome"] == "model_missing" and srv.recent.list()[0]["heard"] is None
    assert srv.recent.list()[0]["chars"] == 0


async def test_timeout_then_gate_released(wh, listen):
    wh.worker.gate = asyncio.Event()                                 # never answers
    srv = await listen(whisper(wh, timeout_sec=0.1))
    assert error_code(await one_request(srv.port, tone(1.0))) == "timeout"
    wh.worker.gate.set()
    assert text_of(await one_request(srv.port, tone(1.0))) == "turn on the kitchen light"
    assert not wh.svc.pool.gate(wh.svc.workers.default()["id"])._lock.locked()


async def test_engine_error_codes_and_messages_are_fixed():
    assert EngineError("busy").message and EngineError("nonsense").code == "error"


# ---------------------------------------------------------------- BUG-7: the speech-side GPU decision
# The third transcription path (owner's failing case, 30 Oct 18:26: HA "speech-to-text failed" while its chat model
# held 5,442 MiB). The listener's utterance makes the same decision the job and Live paths make, before the worker
# loads its model.
async def test_an_utterance_frees_the_chat_model_before_the_worker_loads(make_harness, listen):
    """With HA's chat model resident the listener's utterance unloads it by instance id (only because it is on
    `gpu_share_may_unload`), then transcribes — the service's own engine carries the decision."""
    lm = lm_with_chat()
    h = await make_harness(worker=ChatAwareWorker(lm), text_transport=httpx.MockTransport(lm.handler))
    h.worker.segments = list(SAY)
    h.svc.db.set_setting("gpu_share_may_unload", [CHAT])
    srv = await listen(h.svc.whisper_engine)
    assert text_of(await one_request(srv.port, tone(1.0))) == "turn on the kitchen light"
    assert lm.unloads() == ["chat-1"]
    assert h.worker.transcribes == 1
    ev = h.svc.gpu_share.events()[0]
    assert (ev["task"], ev["kind"], ev["outcome"]) == ("wyoming", "speech", "freed")
    assert ev["actions"][0]["model"] == CHAT


async def test_an_utterance_without_an_allowlist_follows_the_idle_rule(make_harness, listen):
    """Bug batch (owner chose the idle rule): with no allow-list the default rule is `idle`, so an utterance frees an
    idle foreign model like any other speech task and transcribes."""
    lm = lm_with_chat()
    h = await make_harness(worker=ChatAwareWorker(lm), text_transport=httpx.MockTransport(lm.handler))
    h.worker.segments = list(SAY)
    srv = await listen(h.svc.whisper_engine)
    assert text_of(await one_request(srv.port, tone(1.0))) == "turn on the kitchen light"
    assert lm.unloads() == ["chat-1"]


async def test_a_protected_model_is_kept_and_the_utterance_fails_like_before(make_harness, listen):
    """`protected` always wins: nothing is unloaded and the worker's own refusal surfaces (the listener's fixed
    `error`, HA says "speech-to-text failed")."""
    lm = lm_with_chat()
    h = await make_harness(worker=ChatAwareWorker(lm), text_transport=httpx.MockTransport(lm.handler))
    h.worker.segments = list(SAY)
    h.svc.db.set_setting("gpu_share_protected", [CHAT])
    srv = await listen(h.svc.whisper_engine)
    assert error_code(await one_request(srv.port, tone(1.0))) == "error"
    assert lm.unloads() == []


async def test_a_failing_decision_never_fails_the_utterance(wh, listen, caplog):
    """A GPU-sharing decision is an improvement: even if `prepare_speech` itself blew up, the voice command still
    transcribes."""
    async def boom(**kw):
        raise RuntimeError("the decision exploded")

    wh.svc.gpu_share.prepare_speech = boom
    caplog.set_level(logging.WARNING, logger="whisper_app.utterance")
    srv = await listen(wh.svc.whisper_engine)
    assert text_of(await one_request(srv.port, tone(1.0))) == "turn on the kitchen light"
    assert any("speech-side decision failed" in r.getMessage() for r in caplog.records)


async def test_a_held_domain_lock_never_delays_the_utterance(wh, listen, monkeypatch):
    """W1 on this path too: a clean-up holding the domain lock (its LM Studio load, up to 180 s) must not delay a
    voice command — the decision gives up and the utterance runs."""
    monkeypatch.setattr(gs, "SPEECH_LOCK_TIMEOUT_SEC", 0.05)
    wh.svc.db.set_setting("gpu_share_may_unload", ["qwen-4b"])
    share = wh.svc.gpu_share
    lock = share._lock(share.domain_for(None, LM_URL).key)           # noqa: SLF001 - what a clean-up holds
    async with lock:
        srv = await listen(wh.svc.whisper_engine)
        t = time.monotonic()
        assert text_of(await one_request(srv.port, tone(1.0))) == "turn on the kitchen light"
        assert time.monotonic() - t < 2.0


# ---------------------------------------------------------------- access and limits (fake engine)
async def test_denied_peer_gets_zero_bytes(listen):
    eng = FakeEngine()
    srv = await listen(eng, peer_of=lambda w: "192.168.1.99")
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        assert await asyncio.wait_for(r.read(), 5) == b""
    finally:
        w.close()
    await wait_until(lambda: srv.denied == 1)
    assert srv.recent.list() == []                                  # denies are counted, not put in the ring
    assert srv.last_denied["peer"] == "192.168.1.99" and srv.last_denied["at"]
    assert eng.calls == [] and srv.connections == 0


async def test_loopback_allowed_with_empty_allowlist_and_cidr_allow(listen):
    eng = FakeEngine()
    srv = await listen(eng, cfg={"allow": []})
    assert (await describe(srv.port)).asr[0].installed is True
    lan = await listen(eng, cfg={"id": "l-lan", "allow": ["192.168.1.0/24"]}, peer_of=lambda w: "192.168.1.60")
    assert text_of(await one_request(lan.port, tone(1.0))).startswith("hello there")
    other = await listen(eng, cfg={"id": "l-any", "allow_any": True}, peer_of=lambda w: "192.168.1.99")
    assert (await describe(other.port)).asr[0].installed is True


def test_peer_allowed():
    assert peer_allowed("127.0.0.1", [], False) and peer_allowed("::1", [], False)
    assert peer_allowed("::ffff:127.0.0.1", [], False)
    assert not peer_allowed("192.168.1.99", [], False)
    assert peer_allowed("192.168.1.99", [], True)
    assert peer_allowed("192.168.1.60", ["192.168.1.0/24"], False)
    assert peer_allowed("::ffff:192.168.1.60", ["192.168.1.0/24"], False)          # IPv4-mapped IPv6
    assert peer_allowed("192.168.1.60", ["192.168.1.60"], False)
    assert peer_allowed("192.168.1.60", ["192.168.1.1/24"], False)                 # host bits ignored
    assert not peer_allowed("192.168.2.60", ["192.168.1.0/24", "not-an-ip"], False)
    assert peer_allowed("fd00::5", ["fd00::/64"], False) and not peer_allowed("fd01::5", ["fd00::/64"], False)
    assert not peer_allowed("garbage", ["0.0.0.0/0"], False) and not peer_allowed(None, [], False)


async def test_connection_cap(listen):
    srv = await listen(FakeEngine())
    clients = []
    try:
        for _ in range(4):
            c = AsyncTcpClient("127.0.0.1", srv.port)
            await c.connect()
            await c.write_event(Describe().event())
            assert (await asyncio.wait_for(c.read_event(), 5)).type == "info"
            clients.append(c)
        assert srv.connections == 4
        r, w = await asyncio.open_connection("127.0.0.1", srv.port)
        assert await asyncio.wait_for(r.read(), 5) == b""                         # the 5th: closed, nothing read
        w.close()
        await quiet_disconnect(clients.pop())
        await wait_until(lambda: srv.connections == 3)
        assert (await describe(srv.port)).asr[0].installed is True
    finally:
        for c in clients:
            await quiet_disconnect(c)


async def test_shared_budget_caps_across_listeners(listen):
    budget = ConnBudget(total=1)
    a = await listen(FakeEngine(), budget=budget)
    b = await listen(FakeEngine(), cfg={"id": "l-b"}, budget=budget)
    c = AsyncTcpClient("127.0.0.1", a.port)
    await c.connect()
    try:
        await c.write_event(Describe().event())
        assert (await asyncio.wait_for(c.read_event(), 5)).type == "info"
        r, w = await asyncio.open_connection("127.0.0.1", b.port)
        assert await asyncio.wait_for(r.read(), 5) == b""
        w.close()
    finally:
        await quiet_disconnect(c)
    await wait_until(lambda: budget.in_use == 0)


async def test_idle_connection_is_closed(listen):
    srv = await listen(FakeEngine(), idle_sec=0.2)
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        assert await asyncio.wait_for(r.read(), 3) == b""
    finally:
        w.close()
    await wait_until(lambda: srv.connections == 0)


async def test_frame_error_is_reported_then_closed(listen):
    srv = await listen(FakeEngine())
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        w.write(b'{"type": "audio-chunk", "payload_length": 99999999}\n')
        await w.drain()
        data = await asyncio.wait_for(r.read(), 5)
    finally:
        w.close()
    assert b'"code": "payload_too_large"' in data


async def test_deeply_nested_header_is_bad_event_without_an_error_log(listen, caplog):
    caplog.set_level(logging.INFO, logger="whisper_app.wyoming")
    srv = await listen(FakeEngine())
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        w.write(b"[" * 60_000 + b"\n")
        await w.drain()
        data = await asyncio.wait_for(r.read(), 5)
    finally:
        w.close()
    assert b'"code": "bad_event"' in data
    assert not [rec for rec in caplog.records if rec.levelno >= logging.ERROR]


async def test_port_in_use_is_reported(listen):
    srv = await listen(FakeEngine())
    clash = ListenerServer(ListenerConfig(id="l-x", name="x", port=srv.port), FakeEngine(), host="127.0.0.1")
    await clash.start()
    assert clash.state == "error" and clash.reason == "port_in_use"
    await clash.stop()
    assert clash.state == "off"


async def test_ring_keeps_the_newest_20_with_text(listen):
    srv = await listen(FakeEngine())
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        for _ in range(22):
            await send_request(c, tone(0.5))
    finally:
        await quiet_disconnect(c)
    items = srv.recent.list()
    assert len(items) == 20 and items[0]["heard"] == "hello there 22" and items[-1]["heard"] == "hello there 3"
    assert set(items[0]) == {"at", "peer", "allowed", "audio_sec", "language", "engine", "model", "worker",
                             "fallback_from", "latency_ms", "outcome", "chars", "heard", "gpu", "model_requested",
                             "fallback_reason", "language_probability", "language_hint",
                                 "language_mismatch", "level"}
    ring = RecentRing(maxlen=2)
    for i in range(3):
        ring.add({"n": i})
    assert ring.list() == [{"n": 2}, {"n": 1}]


async def test_on_result_called_once_per_request_and_failures_do_not_block(listen):
    seen = []

    async def hook(cfg, rec):
        seen.append((cfg.id, rec.result.text, rec.peer, len(rec.pcm), rec.language_req))
        if len(seen) == 2:
            raise RuntimeError("history down: hello there 2")

    srv = await listen(FakeEngine(), on_result=hook)
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        for i in (1, 2, 3):
            assert text_of(await send_request(c, tone(0.5))) == f"hello there {i}"
    finally:
        await quiet_disconnect(c)
    assert seen == [("l-en", f"hello there {i}", "127.0.0.1", SR // 2, "en") for i in (1, 2, 3)]


async def test_on_result_not_called_for_empty_or_errors(listen):
    class Empty(FakeEngine):
        async def transcribe(self, req):
            self.calls.append(req)
            if len(self.calls) == 1:
                return EngineResult(text="", language="en", silent=True)
            raise EngineError("offline")

    seen = []

    async def hook(cfg, rec):
        seen.append(rec)

    srv = await listen(Empty(), on_result=hook)
    assert text_of(await one_request(srv.port, tone(0.5))) == ""
    assert error_code(await one_request(srv.port, tone(0.5))) == "offline"
    assert seen == []


# ---------------------------------------------------------------- logs never carry text
async def test_no_transcript_or_worker_text_in_logs(wh, listen, caplog):
    phrase = "zq-kitchen-lights-7731"
    secret = "zq-worker-secret-5519"
    caplog.set_level(logging.DEBUG)
    wh.worker.segments = [{"start": 0.0, "end": 1.0, "text": phrase}]

    async def hook(cfg, rec):
        raise RuntimeError(f"failed on {rec.result.text}")

    srv = await listen(whisper(wh), on_result=hook)
    ev = await one_request(srv.port, tone(1.0))
    assert text_of(ev) == phrase and srv.recent.list()[0]["heard"] == phrase
    wh.worker.fail = secret
    assert error_code(await one_request(srv.port, tone(1.0))) == "error"
    wh.worker.fail = None
    wh.worker.online = False
    assert error_code(await one_request(srv.port, tone(1.0))) == "offline"

    def leaks(s):
        return phrase in s or secret in s

    assert not leaks(caplog.text)
    for rec in caplog.records:
        assert not leaks(rec.getMessage())
        assert not any(leaks(str(a)) for a in (rec.args or ()))
    done = [r.getMessage() for r in caplog.records if r.getMessage().startswith("wyoming done")]
    assert len(done) == 3 and "outcome=ok chars=22" in done[0] and "outcome=error" in done[1]
    assert any(r.getMessage().startswith("wyoming conn listener=l-en") for r in caplog.records)


# ---------------------------------------------------------------- MW1 review/QA fixes
async def test_probe_busy_with_free_gate_still_transcribes(wh, listen, monkeypatch):
    """The native worker's /health says busy while any call runs: a stale `busy` probe is not a refusal."""
    async def probe(row, force=False):
        return {"status": "busy"}

    monkeypatch.setattr(wh.svc.pool, "probe", probe)
    srv = await listen(whisper(wh))
    assert text_of(await one_request(srv.port, tone(1.0))) == "turn on the kitchen light"


@pytest.mark.parametrize("status", ["offline", "auth_failed", "model_missing"])
async def test_probe_unusable_statuses_are_skipped(wh, listen, monkeypatch, status):
    async def probe(row, force=False):
        return {"status": status}

    monkeypatch.setattr(wh.svc.pool, "probe", probe)
    srv = await listen(whisper(wh))
    assert error_code(await one_request(srv.port, tone(1.0))) == "offline"
    assert wh.worker.calls == []


async def test_one_deadline_covers_waiting_for_a_live_holder(wh, listen):
    gate = wh.svc.pool.gate(wh.svc.workers.default()["id"])
    await gate.acquire_live()                                        # another live call holds the worker
    try:
        srv = await listen(whisper(wh, timeout_sec=0.3))
        assert error_code(await one_request(srv.port, tone(1.0))) == "timeout"
        assert wh.worker.calls == [] and gate.live_waiting == 0
        assert not [f for f in os.listdir(wh.svc.tmp) if f.startswith("wy-")]
    finally:
        gate.release()
    assert text_of(await one_request(srv.port, tone(1.0))) == "turn on the kitchen light"
    assert not gate._lock.locked()


async def test_client_that_never_reads_is_dropped_and_its_slot_freed(listen):
    srv = await listen(FakeEngine(), idle_sec=0.5)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    sock.setblocking(False)
    await asyncio.get_running_loop().sock_connect(sock, ("127.0.0.1", srv.port))
    r, w = await asyncio.open_connection(sock=sock)
    blob = wy.encode_event("describe") * 500

    async def spam():
        try:
            while True:
                w.write(blob)
                await w.drain()
        except (ConnectionError, OSError):
            return

    task = asyncio.create_task(spam())
    try:
        await wait_until(lambda: srv.connections == 1)
        await wait_until(lambda: srv.connections == 0 and srv.budget.in_use == 0, timeout=8)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        w.transport.abort()
    assert (await describe(srv.port)).asr[0].installed is True       # the slot is usable again


def test_prompt_echo_guard_rules():
    p = "Names and terms: GoDaddy, Home Assistant"
    assert is_prompt_echo("Names and terms: GoDaddy, Home Assistant.", p)
    assert is_prompt_echo("  names AND terms ", p) and is_prompt_echo("GoDaddy, Home Assistant", p)
    assert not is_prompt_echo("turn on the kitchen light", p)
    assert not is_prompt_echo("Go", p)                               # whole words only
    assert not is_prompt_echo("GoDaddy", "") and not is_prompt_echo("", p)


async def test_prompt_echo_is_returned_as_silent(wh, listen):
    wh.svc.vocabulary.store.create("GoDaddy")
    wh.worker.segments = [{"start": 0.0, "end": 1.0, "text": "Names and terms: GoDaddy."}]
    srv = await listen(whisper(wh))
    assert text_of(await one_request(srv.port, tone(1.0))) == ""
    assert len(wh.worker.calls) == 1 and srv.recent.list()[0]["outcome"] == "silent"
    wh.worker.segments = [{"start": 0.0, "end": 1.0, "text": "call GoDaddy support"}]
    assert text_of(await one_request(srv.port, tone(1.0))) == "call GoDaddy support"


async def test_denies_are_counted_and_their_log_rate_limited(listen, caplog):
    caplog.set_level(logging.INFO, logger="whisper_app.wyoming")
    srv = await listen(FakeEngine(), peer_of=lambda w: "192.168.1.99")
    for _ in range(3):
        r, w = await asyncio.open_connection("127.0.0.1", srv.port)
        assert await asyncio.wait_for(r.read(), 5) == b""
        w.close()
    await wait_until(lambda: srv.denied == 3)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("wyoming deny")]
    assert lines == [f"wyoming deny listener=l-en port={srv.port} peer=192.168.1.99 suppressed=0"]
    assert srv.recent.list() == [] and srv.last_denied["peer"] == "192.168.1.99"


async def test_cap_refusals_are_counted_and_logged(listen, caplog):
    caplog.set_level(logging.INFO, logger="whisper_app.wyoming")
    budget = ConnBudget(total=1)
    a = await listen(FakeEngine(), budget=budget, max_conn=1)
    b = await listen(FakeEngine(), cfg={"id": "l-b"}, budget=budget)
    c = AsyncTcpClient("127.0.0.1", a.port)
    await c.connect()
    try:
        await c.write_event(Describe().event())
        assert (await asyncio.wait_for(c.read_event(), 5)).type == "info"
        for port in (a.port, a.port, b.port):
            r, w = await asyncio.open_connection("127.0.0.1", port)
            assert await asyncio.wait_for(r.read(), 5) == b""
            w.close()
    finally:
        await quiet_disconnect(c)
    assert a.refused_cap == 2 and b.refused_cap == 1
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("wyoming cap")]
    assert lines == [f"wyoming cap listener=l-en port={a.port} peer=127.0.0.1 scope=listener suppressed=0",
                     f"wyoming cap listener=l-b port={b.port} peer=127.0.0.1 scope=global suppressed=0"]


async def test_to_mono16k_kills_ffmpeg_when_cancelled(monkeypatch):
    class Proc:
        returncode = None
        killed = waited = False

        async def communicate(self, raw):
            await asyncio.Event().wait()

        def kill(self):
            self.killed = True

        async def wait(self):
            self.waited = True
            self.returncode = -9
            return -9

    proc = Proc()

    async def fake_exec(*a, **kw):
        return proc

    monkeypatch.setattr(utterance.asyncio, "create_subprocess_exec", fake_exec)
    task = asyncio.create_task(to_mono16k(tone(0.5, rate=8000), AudioFormat(8000, 2, 1)))
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert proc.killed and proc.waited


async def test_connection_accepted_while_stopping_is_closed(listen):
    eng = FakeEngine()
    srv = await listen(eng)
    srv._stopping = True                                             # stop() has begun; the socket still accepts
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        assert await asyncio.wait_for(r.read(), 5) == b""            # closed before a byte is read or written
    finally:
        w.close()
    assert srv.connections == 0 and srv.budget.in_use == 0 and eng.calls == []


def test_peer_allowed_ipv4_mapped_entries():
    assert peer_allowed("192.168.1.60", ["::ffff:192.168.1.0/120"], False)
    assert peer_allowed("::ffff:192.168.1.60", ["::ffff:192.168.1.60"], False)
    assert peer_allowed("192.168.1.60", ["::ffff:192.168.1.60/128"], False)
    assert not peer_allowed("192.168.2.60", ["::ffff:192.168.1.0/120"], False)
    assert peer_allowed("192.168.1.60", ["::/0"], False)             # an IPv6 any covers mapped IPv4
    assert not peer_allowed("fd00::5", ["::ffff:192.168.1.0/120"], False)


@pytest.mark.parametrize("allow,expected", [
    (["192.168.1.0/24"], ["192.168.1.0/24"]),
    ('["192.168.1.0/24", "fd00::/64"]', ["192.168.1.0/24", "fd00::/64"]),
    ("", []), (None, []), ("not json", []), ('"192.168.1.0/24"', []), ('{"a": 1}', []),
    ("[1, 2]", []), (["192.168.1.0/24", 5], []), (5, []),
])
def test_from_row_allow_fails_closed(allow, expected):
    cfg = ListenerConfig.from_row({"id": "l", "name": "n", "port": 10300, "allow": allow})
    assert cfg.allow == expected


async def test_stream_without_audio_stop_is_finished_after_the_extra_bound(listen):
    eng = FakeEngine()
    srv = await listen(eng)
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        w.write(wy.encode_event("audio-start", {"rate": SR, "width": 2, "channels": 1}))
        chunk = wy.encode_event("audio-chunk", {"rate": SR, "width": 2, "channels": 1}, silence(4.0))
        for _ in range(23):                                          # 92 s: past 30 s + 2 x 30 s
            w.write(chunk)
            await w.drain()
        raw = await asyncio.wait_for(r.read(), 10)                   # the transcript, then closed (no audio-stop)
    finally:
        w.close()
    r2 = asyncio.StreamReader()
    r2.feed_data(raw)
    r2.feed_eof()
    ev = await wy.read_event(r2)
    assert ev.type == "transcript" and await wy.read_event(r2) is None
    assert len(eng.calls) == 1 and len(eng.calls[0].pcm) == 30 * SR
    await wait_until(lambda: srv.connections == 0)


async def test_stream_without_audio_stop_is_finished_after_the_wall_clock_bound(listen):
    eng = FakeEngine()
    srv = await listen(eng, max_stream_sec=0.3)
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        chunk = wy.encode_event("audio-chunk", {"rate": SR, "width": 2, "channels": 1}, tone(0.5))
        w.write(chunk)
        await w.drain()
        await asyncio.sleep(0.4)
        w.write(chunk)
        await w.drain()
        ev = await asyncio.wait_for(wy.read_event(r), 5)
        assert ev.type == "transcript" and await asyncio.wait_for(wy.read_event(r), 5) is None
    finally:
        w.close()
    assert len(eng.calls) == 1 and len(eng.calls[0].pcm) == SR


async def test_stop_with_a_request_in_flight_releases_everything(wh, listen):
    wh.worker.gate = asyncio.Event()                                 # the worker never answers
    budget = ConnBudget()
    srv = await listen(whisper(wh), budget=budget)
    gate = wh.svc.pool.gate(wh.svc.workers.default()["id"])
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(Transcribe(language="en").event())
        await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=tone(1.0)).event())
        await c.write_event(AudioStop().event())
        await wait_until(lambda: len(wh.worker.calls) == 1)
        assert gate._lock.locked() and srv.connections == 1 and budget.in_use == 1
        await asyncio.wait_for(srv.stop(), 5)
        assert srv.state == "off" and srv.connections == 0 and budget.in_use == 0
        assert not gate._lock.locked() and gate.live_waiting == 0
        assert not [f for f in os.listdir(wh.svc.tmp) if f.startswith("wy-")]
    finally:
        await quiet_disconnect(c)
        wh.worker.gate.set()


async def test_data_too_large_over_a_socket(listen):
    srv = await listen(FakeEngine())
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        w.write(json.dumps({"type": "transcribe", "data_length": wy.MAX_DATA_BYTES + 1}).encode() + b"\n")
        await w.drain()
        ev = await asyncio.wait_for(wy.read_event(r), 5)
        assert ev.type == "error" and ev.data["code"] == "data_too_large"
        assert await asyncio.wait_for(r.read(), 5) == b""                # closed after the error
    finally:
        w.close()
    await wait_until(lambda: srv.connections == 0)


# ---------------------------------------------------------------- MW2: connection lifetime, extra allowed peers
async def _ping_until_closed(port: int, every: float, limit: float) -> tuple[int, float]:
    """Ping every `every` s until the server closes the connection; (pongs received, seconds it stayed open)."""
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    t0, pongs = asyncio.get_running_loop().time(), 0
    try:
        while asyncio.get_running_loop().time() - t0 < limit:
            try:
                await c.write_event(Ping(text="p").event())
                ev = await asyncio.wait_for(c.read_event(), 2)
            except (ConnectionError, OSError):
                break
            if ev is None:
                break
            pongs += 1
            await asyncio.sleep(every)
    finally:
        await quiet_disconnect(c)
    return pongs, asyncio.get_running_loop().time() - t0


async def test_lifetime_closes_a_pinging_peer_and_releases_the_budget(listen, caplog):
    caplog.set_level(logging.INFO, logger="whisper_app.wyoming")
    budget = ConnBudget(4)
    srv = await listen(FakeEngine(), max_conn_sec=0.6, idle_sec=5, budget=budget)
    pongs, open_sec = await _ping_until_closed(srv.port, 0.1, limit=5)
    assert pongs >= 2 and open_sec < 2.5                      # pings never extend it
    await wait_until(lambda: srv.connections == 0)
    assert srv.closed_lifetime == 1 and budget.in_use == 0
    lines = [r.getMessage() for r in caplog.records if "reason=lifetime" in r.getMessage()]
    assert len(lines) == 1 and f"listener={srv.cfg.id}" in lines[0] and "peer=127.0.0.1" in lines[0]
    # rate-limited per peer: a second lifetime close from the same peer is counted, not logged again
    await _ping_until_closed(srv.port, 0.1, limit=5)
    await wait_until(lambda: srv.closed_lifetime == 2)
    assert len([r for r in caplog.records if "reason=lifetime" in r.getMessage()]) == 1


async def test_lifetime_does_not_cut_normal_multi_request_connections(listen):
    srv = await listen(FakeEngine(), max_conn_sec=30)
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        for i in (1, 2, 3):
            assert text_of(await send_request(c, tone(0.5))) == f"hello there {i}"
    finally:
        await quiet_disconnect(c)
    assert srv.closed_lifetime == 0


async def test_idle_close_is_not_counted_as_lifetime(listen):
    srv = await listen(FakeEngine(), max_conn_sec=30, idle_sec=0.2)
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        assert await asyncio.wait_for(c.read_event(), 3) is None      # closed by the server after idle_sec
    finally:
        await quiet_disconnect(c)
    await wait_until(lambda: srv.connections == 0)
    assert srv.closed_lifetime == 0


@pytest.mark.parametrize("extra,allowed", [(["172.18.0.1"], True), ([], False), (["172.18.0.0/16"], True)])
async def test_extra_allowed_is_checked_with_the_allowlist(listen, extra, allowed):
    srv = await listen(FakeEngine(), peer_of=lambda _w: "172.18.0.1", extra_allowed=extra)
    if allowed:
        assert (await describe(srv.port)).asr[0].name == "Assist EN"
        assert srv.denied == 0
    else:
        r, w = await asyncio.open_connection("127.0.0.1", srv.port)
        try:
            assert await asyncio.wait_for(r.read(), 5) == b""
        finally:
            w.close()
        await wait_until(lambda: srv.denied == 1)


def test_listener_config_from_row_reads_type_and_voice():
    cfg = ListenerConfig.from_row({"id": "x", "name": "Speak EN", "port": 10314, "type": "tts", "engine": "paradee",
                                   "voice": "af_heart", "allow": '["192.168.1.60"]', "enabled": 0})
    assert (cfg.type, cfg.voice, cfg.enabled, cfg.allow) == ("tts", "af_heart", False, ["192.168.1.60"])
    assert ListenerConfig.from_row({"id": "y", "name": "n", "port": 1}).type == "stt"


# ---------------------------------------------------------------- #70 far-field enhancement
from test_farfield import amp, dbfs, speech_like  # noqa: E402
from whisper_app import farfield  # noqa: E402

LEVEL_KEYS = {"in_dbfs", "peak_dbfs", "noise_dbfs", "snr_db", "gain_db", "denoise_db", "reason", "limited", "ms", "dropped"}


def s16(x: np.ndarray) -> bytes:
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


QUIET = speech_like(2.0, -50.0, -75.0)            # a far command: every 1-s window is under the old -44 dBFS gate


async def test_enhanced_audio_reaches_the_engine_once_and_raw_rms_rides_along(listen, monkeypatch):
    calls = []
    real = farfield.enhance
    monkeypatch.setattr(farfield, "enhance", lambda *a, **k: (calls.append(1), real(*a, **k))[1])
    eng = FakeEngine()
    srv = await listen(eng)
    await one_request(srv.port, s16(QUIET))
    assert len(calls) == 1 and len(eng.calls) == 1
    req = eng.calls[0]
    assert dbfs(req.pcm[np.abs(req.pcm) > 0.01]) > -35                 # boosted: the engine hears it louder
    assert req.speech is True and req.raw_rms is not None and float(req.raw_rms.max()) < 0.006   # raw level kept
    lv = srv.recent.list()[0]["level"]
    assert set(lv) == LEVEL_KEYS and lv["reason"] == "boost" and lv["gain_db"] > 15 and lv["in_dbfs"] < -45


async def test_a_quiet_command_reaches_the_worker_but_noise_alone_does_not(wh, listen):
    wh.worker.segments = [{"start": 0.0, "end": 1.0, "text": "turn on the light"}]
    srv = await listen(whisper(wh))
    assert text_of(await one_request(srv.port, s16(QUIET))) == "turn on the light"
    assert len(wh.worker.calls) == 1
    hiss = (np.random.default_rng(1).standard_normal(2 * SR) * amp(-52)).astype(np.float32)
    assert text_of(await one_request(srv.port, s16(hiss))) == ""
    assert text_of(await one_request(srv.port, silence(2.0))) == ""
    assert len(wh.worker.calls) == 1                                     # still no worker call for noise only
    assert srv.recent.list()[0]["outcome"] == "silent" and srv.recent.list()[0]["level"]["reason"] == "too_quiet"


async def test_filler_rules_keep_using_the_raw_level(wh, listen):
    """A subtitle credit over quiet audio is dropped because the RAW 1-s level is under the filler floor, even though
    the engine's copy was boosted well above it."""
    srv = await listen(whisper(wh))
    wh.worker.segments = [{"start": 0.0, "end": 2.0, "text": "ترجمة نانسي قنقر"}]
    assert text_of(await one_request(srv.port, s16(speech_like(2.0, -42.0, -70.0)))) == ""
    assert len(wh.worker.calls) == 1 and srv.recent.list()[0]["level"]["reason"] == "boost"


async def test_switch_off_reproduces_todays_behaviour(wh, listen, caplog):
    caplog.set_level(logging.INFO)
    wh.worker.segments = list(SAY)
    srv = await listen(whisper(wh), enhance_fn=lambda: {"enhance": False, "denoise": False})
    assert text_of(await one_request(srv.port, s16(QUIET))) == ""        # the -44 dBFS gate drops it again
    assert wh.worker.calls == []
    e = srv.recent.list()[0]
    assert e["outcome"] == "silent" and e["level"]["reason"] == "off" and e["level"]["gain_db"] == 0.0
    assert text_of(await one_request(srv.port, tone(1.0))) == "turn on the kitchen light"
    eng = FakeEngine()
    off = await listen(eng, enhance_fn=lambda: {"enhance": False})
    await one_request(off.port, s16(QUIET))
    assert eng.calls[0].speech is None and eng.calls[0].raw_rms is None
    assert np.allclose(eng.calls[0].pcm, np.frombuffer(s16(QUIET), "<i2") / 32768.0)   # the raw samples
    done = [r.getMessage() for r in caplog.records if r.getMessage().startswith("wyoming done")]
    assert done and all(" enh=off" in m and "in_dbfs" not in m for m in done)


async def test_recent_and_log_carry_numbers_and_no_text(wh, listen, caplog):
    caplog.set_level(logging.DEBUG)
    phrase = "zq-far-field-phrase-4417"
    wh.worker.segments = [{"start": 0.0, "end": 1.0, "text": phrase}]
    srv = await listen(whisper(wh))
    assert text_of(await one_request(srv.port, s16(QUIET))) == phrase
    lv = srv.recent.list()[0]["level"]
    assert all(isinstance(v, (int, float, str, bool, type(None))) for v in lv.values())
    done = [r.getMessage() for r in caplog.records if r.getMessage().startswith("wyoming done")][0]
    for k in ("in_dbfs=", "peak_dbfs=", "snr_db=", "gain_db=", "denoise_db=", "enh_ms=", "enh=boost"):
        assert k in done
    assert f"gain_db={lv['gain_db']}" in done and f"enh_ms={lv['ms']}" in done and 0 <= lv["ms"] < 1000 and phrase not in caplog.text


async def test_history_gets_the_raw_pcm(listen):
    seen = []

    async def hook(cfg, rec):
        seen.append(rec.pcm)

    srv = await listen(FakeEngine(), on_result=hook)
    raw = s16(QUIET)
    await one_request(srv.port, raw)
    assert len(seen) == 1 and np.allclose(seen[0], np.frombuffer(raw, "<i2") / 32768.0, atol=1e-6)


async def test_a_failing_enhancement_falls_back_to_the_raw_audio(listen, monkeypatch, caplog):
    caplog.set_level(logging.INFO)
    def boom(*a, **k):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(farfield, "enhance", boom)
    eng = FakeEngine()
    srv = await listen(eng)
    assert text_of(await one_request(srv.port, tone(1.0))) == "hello there 1"
    assert eng.calls[0].speech is None and srv.recent.list()[0]["level"]["reason"] == "error"
    assert "secret detail" not in caplog.text and " enh=error" in caplog.text


async def test_the_runtime_switch_flips_without_a_restart(make_harness, listen):
    h = await make_harness()
    h.worker.segments = list(SAY)
    assert h.svc.farfield_options() == {"enhance": True, "denoise": False}            # the env default
    assert "wyoming_enhance" not in (await h.client.get("/api/settings")).json()
    srv = await listen(whisper(h), enhance_fn=h.svc.farfield_options)
    assert text_of(await one_request(srv.port, s16(QUIET))) == "turn on the kitchen light"
    r = await h.client.put("/api/settings", json={"wyoming_enhance": False})
    assert r.status_code == 200 and r.json()["wyoming_enhance"] is False
    assert text_of(await one_request(srv.port, s16(QUIET))) == ""
    await h.client.put("/api/settings", json={"wyoming_enhance": True, "wyoming_denoise": True})
    assert h.svc.farfield_options() == {"enhance": True, "denoise": True}
    assert text_of(await one_request(srv.port, s16(QUIET))) == "turn on the kitchen light"
    assert (await h.client.put("/api/settings", json={"wyoming_enhance": None})).status_code == 422
    for bad in ("yes", 1, "true"):                                                    # StrictBool: only JSON booleans
        assert (await h.client.put("/api/settings", json={"wyoming_denoise": bad})).status_code == 422
    # the switch is read from a cache: no SQLite call on the event loop per utterance
    def no_db(*a, **k):
        raise AssertionError("db read per utterance")
    h.svc.db.get_setting = no_db
    assert h.svc.farfield_options() == {"enhance": True, "denoise": True}


async def test_env_default_switches_the_whole_thing_off(make_harness, settings):
    h = await make_harness(settings_override=settings.model_copy(update={"wyoming_enhance": False}))
    assert h.svc.farfield_options() == {"enhance": False, "denoise": False}
    await h.client.put("/api/settings", json={"wyoming_enhance": True})                # the stored value wins
    assert h.svc.farfield_options()["enhance"] is True
