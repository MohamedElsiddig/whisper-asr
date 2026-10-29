"""P10 S1 (MW1) independent QA: Wyoming listener edge cases beyond the implementer's tests.

Everything binds 127.0.0.1:0 with fake engines / the conftest FakeWorker; nothing reaches a real service.
Peers other than loopback are simulated with `peer_of` (placeholder 192.168.1.99).
"""
import asyncio
import json
import os
import time

import numpy as np
import pytest
from wyoming.asr import Transcribe, Transcript
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.client import AsyncTcpClient
from wyoming.event import Event as LibEvent
from wyoming.info import Describe, Info

from whisper_app import wyoming as wy
from whisper_app.utterance import EngineResult, WhisperEngine
from whisper_app.wyoming_server import ListenerConfig, ListenerServer

SR = 16000
SAY = [{"start": 0.0, "end": 1.0, "text": "turn on the kitchen light"}]


# ---------------------------------------------------------------- helpers
def tone(sec: float, *, rate: int = SR, amp: float = 0.1) -> bytes:
    t = np.arange(int(round(sec * rate))) / rate
    return (amp * np.sin(2 * np.pi * 440 * t) * 32767).astype("<i2").tobytes()


def lib_bytes(ev: LibEvent) -> bytes:
    """The exact bytes the `wyoming` library writes for one event."""
    import io

    from wyoming.event import write_event
    buf = io.BytesIO()
    write_event(ev, buf)
    return buf.getvalue()


async def read_all(r: asyncio.StreamReader, timeout: float = 5) -> bytes:
    """Everything the server sends until it closes; a reset counts as 'nothing more'."""
    out = b""
    try:
        while True:
            chunk = await asyncio.wait_for(r.read(65536), timeout)
            if not chunk:
                return out
            out += chunk
    except (ConnectionResetError, BrokenPipeError):
        return out


async def decode_all(raw: bytes) -> list[wy.Event]:
    r = asyncio.StreamReader(limit=wy.MAX_HEADER_BYTES + 1)
    r.feed_data(raw)
    r.feed_eof()
    evs = []
    while (ev := await wy.read_event(r)) is not None:
        evs.append(ev)
    return evs


async def quiet_disconnect(c: AsyncTcpClient) -> None:
    try:
        await c.disconnect()
    except (ConnectionError, OSError):
        pass


async def wait_until(cond, timeout=3.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not cond():
        assert asyncio.get_running_loop().time() < deadline, "condition not reached"
        await asyncio.sleep(0.01)


class FakeEngine:
    def __init__(self, text="hello there"):
        self.text, self.calls = text, []

    async def transcribe(self, req):
        self.calls.append(req)
        return EngineResult(text=self.text, language=req.language or "en", model=req.model, worker_name="fake",
                            audio_sec=len(req.pcm) / SR)


class SlowEngine(FakeEngine):
    """Blocks until `release` is set (an engine call in flight)."""

    def __init__(self):
        super().__init__()
        self.release = asyncio.Event()
        self.started = asyncio.Event()
        self.cancelled = False

    async def transcribe(self, req):
        self.calls.append(req)
        self.started.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise
        return EngineResult(text=self.text, language="en", model=req.model, worker_name="fake")


@pytest.fixture
async def listen():
    started = []

    async def make(engine, *, cfg=None, **kw) -> ListenerServer:
        base = {"id": "l-qa", "name": "Assist QA", "port": 0, "language": "en"}
        srv = ListenerServer(ListenerConfig(**{**base, **(cfg or {})}), engine, host="127.0.0.1", **kw)
        await srv.start()
        assert srv.state == "listening"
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


def wy_tmp_files(h) -> list[str]:
    return [f for f in os.listdir(h.svc.tmp) if f.startswith("wy-")]


# ---------------------------------------------------------------- access: denied before anything is read
async def test_denied_client_that_writes_first_gets_zero_bytes(listen):
    """A denied peer that pushes a whole HA request before reading still gets nothing back, and no engine call."""
    eng = FakeEngine()
    srv = await listen(eng, peer_of=lambda w: "192.168.1.99")
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        try:
            w.write(lib_bytes(Describe().event()) + lib_bytes(Transcribe(language="en").event())
                    + lib_bytes(AudioStart(rate=SR, width=2, channels=1).event())
                    + lib_bytes(AudioChunk(rate=SR, width=2, channels=1, audio=tone(0.5)).event())
                    + lib_bytes(AudioStop().event()))
            await w.drain()
        except (ConnectionResetError, BrokenPipeError):
            pass
        assert await read_all(r) == b""
    finally:
        w.close()
    assert eng.calls == [] and srv.connections == 0
    assert srv.recent.list() == [] and srv.denied == 1          # MW1 fix 6a: counted, not in the ring


async def test_denied_library_client_reads_none(listen):
    eng = FakeEngine()
    srv = await listen(eng, peer_of=lambda w: "192.168.1.99")
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        try:
            await c.write_event(Describe().event())
        except (ConnectionResetError, BrokenPipeError):
            pass
        try:
            ev = await asyncio.wait_for(c.read_event(), 5)
        except (ConnectionResetError, BrokenPipeError):
            ev = None
        assert ev is None
    finally:
        await quiet_disconnect(c)
    assert eng.calls == []


# ---------------------------------------------------------------- caps mid-stream
async def test_payload_over_cap_mid_utterance_is_refused_and_closed(listen):
    eng = FakeEngine()
    srv = await listen(eng)
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        w.write(lib_bytes(Transcribe(language="en").event())
                + lib_bytes(AudioStart(rate=SR, width=2, channels=1).event())
                + lib_bytes(AudioChunk(rate=SR, width=2, channels=1, audio=tone(0.5)).event())
                # a header announcing a payload 1 byte over the cap; the body is never sent
                + json.dumps({"type": "audio-chunk", "payload_length": wy.MAX_PAYLOAD_BYTES + 1}).encode() + b"\n")
        await w.drain()
        raw = await read_all(r)
    finally:
        w.close()
    evs = await decode_all(raw)
    assert [e.type for e in evs] == ["error"] and evs[0].data["code"] == "payload_too_large"
    assert eng.calls == []
    await wait_until(lambda: srv.connections == 0)


async def test_data_over_cap_mid_stream(listen):
    srv = await listen(FakeEngine())
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        w.write(lib_bytes(Describe().event())
                + json.dumps({"type": "transcribe", "data_length": wy.MAX_DATA_BYTES + 1}).encode() + b"\n")
        await w.drain()
        raw = await read_all(r)
    finally:
        w.close()
    evs = await decode_all(raw)
    assert [e.type for e in evs] == ["info", "error"] and evs[1].data["code"] == "data_too_large"


async def test_endless_header_line_mid_stream_is_refused_without_newline(listen):
    """A header that never ends: refused once the buffer passes the cap, without waiting for a newline."""
    srv = await listen(FakeEngine())
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        w.write(lib_bytes(Describe().event()) + b'{"type": "' + b"a" * (wy.MAX_HEADER_BYTES + 100))
        await w.drain()
        t0 = time.monotonic()
        raw = await read_all(r)
        assert time.monotonic() - t0 < 3
    finally:
        w.close()
    evs = await decode_all(raw)
    assert [e.type for e in evs] == ["info", "error"] and evs[1].data["code"] == "header_too_large"


# ---------------------------------------------------------------- connection cap with real held utterances
async def test_fifth_connection_refused_while_four_hold_utterances(listen):
    eng = SlowEngine()
    srv = await listen(eng)
    held = []
    try:
        for _ in range(4):
            c = AsyncTcpClient("127.0.0.1", srv.port)
            await c.connect()
            await c.write_event(Transcribe(language="en").event())
            await c.write_event(AudioStart(rate=SR, width=2, channels=1).event())
            await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=tone(0.5)).event())
            held.append(c)
        await wait_until(lambda: srv.connections == 4)
        # the 5th writes a describe first and still gets nothing
        r, w = await asyncio.open_connection("127.0.0.1", srv.port)
        try:
            w.write(lib_bytes(Describe().event()))
            await w.drain()
        except (ConnectionResetError, BrokenPipeError):
            pass
        assert await read_all(r) == b""
        w.close()
        assert srv.connections == 4 and srv.budget.in_use == 4
        # the held ones finish normally
        eng.release.set()
        for c in held:
            await c.write_event(AudioStop().event())
            ev = await asyncio.wait_for(c.read_event(), 5)
            assert ev.type == "transcript"
    finally:
        for c in held:
            await quiet_disconnect(c)
    await wait_until(lambda: srv.connections == 0 and srv.budget.in_use == 0)


# ---------------------------------------------------------------- framing over TCP
async def test_whole_request_in_one_tcp_write(wh, listen):
    srv = await listen(whisper(wh))
    pcm = tone(1.5)
    blob = (lib_bytes(Transcribe(language="en").event())
            + lib_bytes(AudioStart(rate=SR, width=2, channels=1, timestamp=0).event())
            + b"".join(lib_bytes(AudioChunk(rate=SR, width=2, channels=1, audio=pcm[i:i + 2048]).event())
                       for i in range(0, len(pcm), 2048))
            + lib_bytes(AudioStop().event()) + lib_bytes(Describe().event()))
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    try:
        w.write(blob)
        await w.drain()
        got = [await asyncio.wait_for(wy.read_event(r), 5) for _ in range(2)]
    finally:
        w.close()
    assert [e.type for e in got] == ["transcript", "info"]
    assert got[0].data["text"] == "turn on the kitchen light"
    assert wh.worker.calls[-1]["bytes"] == len(pcm) // 2 * 4


async def test_home_assistant_style_sequence(wh, listen):
    """describe; transcribe{en}; audio-start 16000/2/1; 100 x 1024-sample chunks; audio-stop -> transcript."""
    srv = await listen(whisper(wh))
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(Describe().event())
        info = Info.from_event(await asyncio.wait_for(c.read_event(), 5))
        assert info.asr[0].installed and info.asr[0].models[0].languages == ["en"]
        assert info.asr[0].models[0].name == "large-v3-turbo"
        await c.write_event(Transcribe(language="en").event())
        await c.write_event(AudioStart(rate=SR, width=2, channels=1, timestamp=0).event())
        pcm = tone(100 * 1024 / SR)
        for i in range(100):
            await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=pcm[i * 2048:(i + 1) * 2048],
                                           timestamp=i * 64).event())
        await c.write_event(AudioStop(timestamp=6400).event())
        ev = await asyncio.wait_for(c.read_event(), 10)
        assert ev.type == "transcript"
        t = Transcript.from_event(ev)
        assert t.text == "turn on the kitchen light" and t.language == "en"
    finally:
        await quiet_disconnect(c)
    call = wh.worker.calls[-1]
    assert call["bytes"] == 100 * 1024 * 4 and call["audio_sec"] == pytest.approx(6.4) and call["language"] == "en"
    assert wy_tmp_files(wh) == []


async def test_arabic_transcript_round_trips_utf8(listen):
    text = "شغّل ضوء المطبخ"
    srv = await listen(FakeEngine(text), cfg={"language": "ar"})
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(Transcribe(language="ar").event())
        await c.write_event(AudioStart(rate=SR, width=2, channels=1).event())
        await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=tone(0.5)).event())
        await c.write_event(AudioStop().event())
        t = Transcript.from_event(await asyncio.wait_for(c.read_event(), 5))
    finally:
        await quiet_disconnect(c)
    assert t.text == text and t.language == "ar"


async def test_chunks_without_audio_start_and_stop_without_audio(listen):
    eng = FakeEngine()
    srv = await listen(eng)
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        # chunk with no audio-start: its own format is used
        await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=tone(0.5)).event())
        await c.write_event(AudioStop().event())
        assert (await asyncio.wait_for(c.read_event(), 5)).type == "transcript"
        assert len(eng.calls[-1].pcm) == SR // 2
        # a bare audio-stop: empty utterance, still answered
        await c.write_event(AudioStop().event())
        assert (await asyncio.wait_for(c.read_event(), 5)).type == "transcript"
        assert len(eng.calls[-1].pcm) == 0
    finally:
        await quiet_disconnect(c)


async def test_slow_loris_header_hits_the_idle_timeout(listen):
    """A peer trickling one header byte at a time cannot hold the connection past idle_sec."""
    srv = await listen(FakeEngine(), idle_sec=0.3)
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    t0 = time.monotonic()
    try:
        for b in b'{"type": "describe", "data": {"x": "' + b"a" * 50:
            if r.at_eof():
                break
            try:
                w.write(bytes([b]))
                await w.drain()
            except (ConnectionResetError, BrokenPipeError):
                break
            await asyncio.sleep(0.02)
        assert await read_all(r, timeout=3) == b""
    finally:
        w.close()
    assert time.monotonic() - t0 < 2.0
    await wait_until(lambda: srv.connections == 0)


# ---------------------------------------------------------------- disconnects and shutdown
async def test_client_disconnects_mid_stream_no_engine_call(wh, listen):
    srv = await listen(whisper(wh))
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    await c.write_event(Transcribe(language="en").event())
    await c.write_event(AudioStart(rate=SR, width=2, channels=1).event())
    await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=tone(1.0)).event())
    await quiet_disconnect(c)
    await wait_until(lambda: srv.connections == 0)
    assert wh.worker.calls == [] and wy_tmp_files(wh) == []
    # the listener still serves
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(Describe().event())
        assert (await asyncio.wait_for(c.read_event(), 5)).type == "info"
    finally:
        await quiet_disconnect(c)


async def test_client_disconnects_while_worker_transcribes(wh, listen):
    """audio-stop sent, then the peer goes away before the transcript: no crash, gate released, no temp file."""
    wh.worker.gate = asyncio.Event()
    srv = await listen(whisper(wh))
    gate = wh.svc.pool.gate(wh.svc.workers.default()["id"])
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    await c.write_event(Transcribe(language="en").event())
    await c.write_event(AudioStart(rate=SR, width=2, channels=1).event())
    await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=tone(1.0)).event())
    await c.write_event(AudioStop().event())
    await wait_until(lambda: len(wh.worker.calls) == 1)
    assert gate._lock.locked() and len(wy_tmp_files(wh)) == 1
    await quiet_disconnect(c)
    wh.worker.gate.set()                                   # the worker answers into a closed socket
    await wait_until(lambda: srv.connections == 0)
    await wait_until(lambda: not gate._lock.locked())
    assert wy_tmp_files(wh) == [] and srv.budget.in_use == 0
    # still serving, the worker is usable
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(Transcribe(language="en").event())
        await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=tone(1.0)).event())
        await c.write_event(AudioStop().event())
        assert (await asyncio.wait_for(c.read_event(), 5)).type == "transcript"
    finally:
        await quiet_disconnect(c)


async def test_stop_during_engine_call_releases_gate_and_temp_file(wh, listen):
    wh.worker.gate = asyncio.Event()
    srv = await listen(whisper(wh))
    gate = wh.svc.pool.gate(wh.svc.workers.default()["id"])
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=tone(1.0)).event())
        await c.write_event(AudioStop().event())
        await wait_until(lambda: len(wh.worker.calls) == 1)
        await asyncio.wait_for(srv.stop(), 5)
        assert srv.state == "off" and srv.connections == 0 and srv.budget.in_use == 0
        assert not gate._lock.locked() and wy_tmp_files(wh) == []
    finally:
        await quiet_disconnect(c)
        wh.worker.gate.set()


async def test_stop_while_temp_file_is_being_written_leaks_nothing(wh, listen, monkeypatch):
    """Cancellation landing during the to_thread write must not leave a wy-*.f32 behind."""
    srv_engine = whisper(wh)
    real_write = WhisperEngine._write
    entered = asyncio.Event()
    loop = asyncio.get_running_loop()

    def slow_write(path, a):
        loop.call_soon_threadsafe(entered.set)
        time.sleep(0.4)
        real_write(path, a)

    monkeypatch.setattr(WhisperEngine, "_write", staticmethod(slow_write))
    srv = await listen(srv_engine)
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=tone(1.0)).event())
        await c.write_event(AudioStop().event())
        await asyncio.wait_for(entered.wait(), 5)
        await asyncio.wait_for(srv.stop(), 5)
        await asyncio.sleep(0.8)                              # let the worker thread finish its write
        assert wh.worker.calls == []
        assert wy_tmp_files(wh) == [], "temp audio file leaked after stop()"
    finally:
        await quiet_disconnect(c)


async def test_restart_on_same_port_after_stop(listen):
    srv = await listen(FakeEngine())
    port = srv.port
    await srv.stop()
    again = await listen(FakeEngine(), cfg={"id": "l-again", "port": port})
    assert again.port == port and again.state == "listening"


# ---------------------------------------------------------------- MW1 fix-round re-check (QA)
import logging  # noqa: E402

from whisper_app.utterance import EngineError  # noqa: E402
from whisper_app.wyoming_server import ConnBudget, _PeerLogLimiter  # noqa: E402


def _req(pcm_sec: float = 1.0):
    from whisper_app.utterance import EngineRequest
    a = (0.1 * np.sin(2 * np.pi * 440 * np.arange(int(pcm_sec * SR)) / SR)).astype(np.float32)
    return EngineRequest(pcm=a, language="en", model="turbo", worker_id=None, vocabulary=False)


async def test_denied_flood_gives_one_log_line_counts_all_and_leaves_ring_empty(listen, caplog):
    caplog.set_level(logging.INFO, logger="whisper_app.wyoming")
    srv = await listen(FakeEngine(), peer_of=lambda w: "192.168.1.99")

    async def hit():
        r, w = await asyncio.open_connection("127.0.0.1", srv.port)
        assert await read_all(r) == b""
        w.close()

    await asyncio.gather(*(hit() for _ in range(60)))
    await wait_until(lambda: srv.denied == 60)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("wyoming")]
    assert lines == [f"wyoming deny listener=l-qa port={srv.port} peer=192.168.1.99 suppressed=0"]
    assert srv.recent.list() == [] and srv.connections == 0 and srv.budget.in_use == 0
    assert srv.last_denied["peer"] == "192.168.1.99" and srv.last_denied["at"]


async def test_deny_log_reports_suppressed_count_after_the_window(listen, caplog, monkeypatch):
    caplog.set_level(logging.INFO, logger="whisper_app.wyoming")
    now = [1000.0]
    monkeypatch.setattr("whisper_app.wyoming_server.time.monotonic", lambda: now[0])
    srv = await listen(FakeEngine(), peer_of=lambda w: "192.168.1.99")
    for i in range(5):
        if i == 4:
            now[0] += 61                                     # past DENY_LOG_SEC
        r, w = await asyncio.open_connection("127.0.0.1", srv.port)
        assert await read_all(r) == b""
        w.close()
    await wait_until(lambda: srv.denied == 5)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("wyoming deny")]
    assert [ln.rsplit(" ", 1)[1] for ln in lines] == ["suppressed=0", "suppressed=3"]


def test_peer_log_limiter_memory_is_bounded_and_kinds_are_separate():
    lim = _PeerLogLimiter(every=60, max_peers=8)
    for i in range(1000):                                    # spoof-like spread of peers
        assert lim.allow(("deny", f"10.0.{i // 256}.{i % 256}")) == 0
    assert len(lim._seen) <= 8
    assert lim.allow(("deny", "192.168.1.99")) == 0 and lim.allow(("deny", "192.168.1.99")) is None
    assert lim.allow(("cap", "192.168.1.99")) == 0          # a cap line is not hidden by a deny line


async def test_cap_flood_is_counted_rate_limited_and_not_in_the_ring(listen, caplog):
    caplog.set_level(logging.INFO, logger="whisper_app.wyoming")
    srv = await listen(FakeEngine(), max_conn=1)
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(Describe().event())
        assert (await asyncio.wait_for(c.read_event(), 5)).type == "info"
        for _ in range(25):
            r, w = await asyncio.open_connection("127.0.0.1", srv.port)
            assert await read_all(r) == b""
            w.close()
        assert srv.refused_cap == 25 and srv.connections == 1 and srv.budget.in_use == 1
    finally:
        await quiet_disconnect(c)
    await wait_until(lambda: srv.connections == 0 and srv.budget.in_use == 0)
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("wyoming cap")]
    assert lines == [f"wyoming cap listener=l-qa port={srv.port} peer=127.0.0.1 scope=listener suppressed=0"]
    assert srv.recent.list() == [] and srv.denied == 0


async def test_global_budget_refusal_does_not_leak_a_budget_slot(listen):
    budget = ConnBudget(total=1)
    a = await listen(FakeEngine(), budget=budget)
    b = await listen(FakeEngine(), cfg={"id": "l-b"}, budget=budget)
    c = AsyncTcpClient("127.0.0.1", a.port)
    await c.connect()
    try:
        await c.write_event(Describe().event())
        assert (await asyncio.wait_for(c.read_event(), 5)).type == "info"
        for _ in range(10):
            r, w = await asyncio.open_connection("127.0.0.1", b.port)
            assert await read_all(r) == b""
            w.close()
        assert budget.in_use == 1 and b.refused_cap == 10 and b.connections == 0
    finally:
        await quiet_disconnect(c)
    await wait_until(lambda: budget.in_use == 0)


async def test_gate_wait_is_bounded_by_the_engine_timeout(wh):
    gate = wh.svc.pool.gate(wh.svc.workers.default()["id"])
    await gate.acquire_live()                                # another live call holds the worker
    try:
        eng = whisper(wh, timeout_sec=0.3)
        t0 = time.monotonic()
        with pytest.raises(EngineError) as ei:
            await asyncio.wait_for(eng.transcribe(_req()), 5)
        elapsed = time.monotonic() - t0
        assert ei.value.code == "timeout"
        assert 0.25 <= elapsed < 1.5, elapsed
        assert gate.live_waiting == 0 and gate.holder == "live" and wh.worker.calls == []
        assert wy_tmp_files(wh) == []
    finally:
        gate.release()
    assert not gate._lock.locked()


async def test_timeout_shorter_than_the_temp_write_leaks_nothing(wh, monkeypatch):
    real_write = WhisperEngine._write

    def slow_write(path, a):
        time.sleep(0.4)
        real_write(path, a)

    monkeypatch.setattr(WhisperEngine, "_write", staticmethod(slow_write))
    eng = whisper(wh, timeout_sec=0.1)
    with pytest.raises(EngineError) as ei:
        await eng.transcribe(_req())
    assert ei.value.code == "timeout"
    await asyncio.sleep(0.7)                                 # the write thread finishes; its callback removes the file
    assert wy_tmp_files(wh) == [] and wh.worker.calls == []
    assert not wh.svc.pool.gate(wh.svc.workers.default()["id"])._lock.locked()


async def test_temp_write_failure_leaves_no_partial_file(wh, monkeypatch):
    def bad_write(path, a):
        with open(path, "wb") as f:
            f.write(b"\0" * 16)
        raise OSError("disk full")

    monkeypatch.setattr(WhisperEngine, "_write", staticmethod(bad_write))
    with pytest.raises(EngineError) as ei:
        await whisper(wh).transcribe(_req())
    assert str(ei.value) == "error" and isinstance(ei.value.__cause__, OSError)
    assert wy_tmp_files(wh) == [] and wh.worker.calls == []


async def test_temp_write_failure_is_an_error_event_over_a_socket(wh, listen, monkeypatch):
    def bad_write(path, a):
        raise OSError("disk full")

    monkeypatch.setattr(WhisperEngine, "_write", staticmethod(bad_write))
    srv = await listen(whisper(wh))
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=tone(1.0)).event())
        await c.write_event(AudioStop().event())
        ev = await asyncio.wait_for(c.read_event(), 5)
        assert ev.type == "error" and ev.data["code"] == "error"
    finally:
        await quiet_disconnect(c)
    assert wy_tmp_files(wh) == []


async def test_many_successful_requests_leave_no_temp_files(wh, listen):
    srv = await listen(whisper(wh))
    for _ in range(5):
        c = AsyncTcpClient("127.0.0.1", srv.port)
        await c.connect()
        try:
            await c.write_event(AudioChunk(rate=SR, width=2, channels=1, audio=tone(1.0)).event())
            await c.write_event(AudioStop().event())
            ev = await asyncio.wait_for(c.read_event(), 5)
            assert ev.type == "transcript"
        finally:
            await quiet_disconnect(c)
    assert wy_tmp_files(wh) == []
