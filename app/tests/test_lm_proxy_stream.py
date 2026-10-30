"""P10 MP: streaming through a real ProxyServer on 127.0.0.1:0 — bytes identical and incremental, backpressure,
caller disconnect cancels LM Studio, idle / max / mid-stream break, signal handlers untouched. Fake LM Studio only."""
import asyncio
import signal
import socket
import time

import httpx
import pytest

from lmstudio_fakes import (AUTH, BASE, KEY, FakeLmStudio, FakeStream, InFlightProbe, chat_chunks, make_proxy,
                            messages_chunks, responses_chunks, serve)
from whisper_app.lm_proxy import ProxyLimits

BODY = {"model": "qwen3.8-4b", "stream": True, "messages": [{"role": "user", "content": "hi"}]}


async def until(cond, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, "condition not reached"
        await asyncio.sleep(0.01)


def client(port):
    return httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10)


async def read_until_abort(c, path, body) -> tuple[int, bytes]:
    """POST a stream and read it; the proxy must abort it (no terminating chunk), so the client raises
    RemoteProtocolError after the bytes that did arrive. Answers (status, those bytes)."""
    got = b""
    with pytest.raises(httpx.RemoteProtocolError):
        async with c.stream("POST", path, headers=AUTH, json=body) as r:
            status = r.status_code
            async for part in r.aiter_raw():
                got += part
    return status, got


async def test_sse_bytes_identical_and_incremental():
    gate = asyncio.Event()
    chunks = chat_chunks()
    fake = FakeLmStudio()
    fake.stream_factory = lambda path, body: FakeStream(chunks, gates={2: gate})
    proxy, _ = make_proxy(fake)
    async with serve(proxy) as port, client(port) as c:
        async with c.stream("POST", "/v1/chat/completions", headers=AUTH, json=BODY) as r:
            assert r.status_code == 200 and r.headers["content-type"] == "text/event-stream"
            assert r.headers["x-accel-buffering"] == "no"
            got = b""
            it = r.aiter_raw()
            while len(got) < len(chunks[0]) + len(chunks[1]):
                got += await asyncio.wait_for(anext(it), 2)
            assert got == chunks[0] + chunks[1] and not gate.is_set()     # arrived before the rest exists
            gate.set()
            async for part in it:
                got += part
    assert got == b"".join(chunks)
    entry = proxy.recent()[0]
    assert entry["outcome"] == "ok" and entry["bytes_out"] == len(got) and entry["stream"] is True
    assert entry["first_byte_ms"] is not None and entry["route"] == "chat"


async def test_responses_and_messages_streams_pass_unchanged():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with serve(proxy) as port, client(port) as c:
        r1 = await c.post("/v1/responses", headers=AUTH, json={"model": "m", "input": "hi", "stream": True,
                                                                "previous_response_id": "resp_0"})
        r2 = await c.post("/v1/messages", headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                          json={"model": "m", "max_tokens": 50, "stream": True, "messages": []})
    assert r1.content == b"".join(responses_chunks()) and r2.content == b"".join(messages_chunks())
    assert fake.requests[0]["body"]["previous_response_id"] == "resp_0"


async def test_backpressure_never_reads_ahead_and_a_stalled_caller_is_dropped():
    big = b"data: " + b"x" * (64 * 1024) + b"\n\n"
    fake = FakeLmStudio()
    fake.stream_factory = lambda path, body: FakeStream([big], forever=True)
    proxy, _ = make_proxy(fake, limits=ProxyLimits(write_stall_sec=0.5))
    async with serve(proxy) as port:
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
        s.connect(("127.0.0.1", port))
        payload = b'{"model":"m","stream":true,"messages":[]}'
        s.sendall(b"POST /v1/chat/completions HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
                  b"Authorization: Bearer " + KEY.encode() + b"\r\nContent-Length: " + str(len(payload)).encode()
                  + b"\r\n\r\n" + payload)
        try:
            await until(lambda: proxy.recent(), timeout=15)                # never reads from the socket
            stream = fake.last_stream
            pulled = stream.pulled
            assert proxy.recent()[0]["outcome"] == "write_stall"
            # bounded by the socket buffers (a few MB), never the whole (endless) answer
            assert pulled < 300, pulled
            await asyncio.sleep(0.3)
            assert stream.pulled == pulled                                  # nothing more after the drop
            await until(stream.closed.is_set, timeout=2)
        finally:
            s.close()
    assert proxy.active == 0


async def test_caller_disconnect_cancels_lm_studio_within_2s():
    fake = FakeLmStudio()
    fake.stream_factory = lambda path, body: FakeStream(chat_chunks()[:1], hang_after=1)
    probe = InFlightProbe()
    proxy, _ = make_proxy(fake, in_flight=probe)
    async with serve(proxy) as port:
        async with client(port) as c:
            async with c.stream("POST", "/v1/chat/completions", headers=AUTH, json=BODY) as r:
                await asyncio.wait_for(anext(r.aiter_raw()), 2)
                assert probe.live == {(BASE, "qwen3.8-4b"): 1}             # held for the whole answer
        t0 = time.monotonic()                                               # the caller hung up
        await until(fake.last_stream.closed.is_set, timeout=2)
        assert time.monotonic() - t0 < 2 and fake.last_stream.cancelled
        await until(lambda: proxy.recent(), timeout=2)
    assert proxy.recent()[0]["outcome"] == "cancelled"
    assert probe.live == {(BASE, "qwen3.8-4b"): 0} and proxy.active == 0


async def test_disconnect_while_waiting_for_the_first_byte_cancels_too():
    fake = FakeLmStudio()
    fake.hold = asyncio.Event()                         # LM Studio never sends headers
    proxy, _ = make_proxy(fake)
    async with serve(proxy) as port:
        async with client(port) as c:
            task = asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=BODY))
            await until(lambda: fake.requests)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await until(lambda: proxy.recent(), timeout=2)
    assert proxy.recent()[0]["outcome"] == "cancelled" and proxy.active == 0


async def test_idle_between_chunks_aborts_the_stream():
    fake = FakeLmStudio()
    fake.stream_factory = lambda path, body: FakeStream(chat_chunks()[:1], hang_after=1)
    proxy, _ = make_proxy(fake, limits=ProxyLimits(idle_sec=0.3))
    async with serve(proxy) as port, client(port) as c:
        t0 = time.monotonic()
        status, got = await read_until_abort(c, "/v1/chat/completions", BODY)
    assert status == 200 and got == chat_chunks()[0] and time.monotonic() - t0 < 2
    assert proxy.recent()[0]["outcome"] == "timeout"
    await until(fake.last_stream.closed.is_set, timeout=1)


async def test_no_first_chunk_within_first_byte_aborts_the_stream():
    fake = FakeLmStudio()
    fake.stream_factory = lambda path, body: FakeStream(chat_chunks(), hang_after=0)
    proxy, _ = make_proxy(fake, limits=ProxyLimits(first_byte_sec=0.3, idle_sec=60))
    async with serve(proxy) as port, client(port) as c:
        _status, got = await read_until_abort(c, "/v1/chat/completions", BODY)
    assert got == b"" and proxy.recent()[0]["outcome"] == "timeout"
    assert proxy.recent()[0]["first_byte_ms"] is None


async def test_max_answer_time_aborts_the_stream():
    fake = FakeLmStudio()
    fake.stream_factory = lambda path, body: FakeStream([b"data: {}\n\n"], forever=True, delay=0.05)
    proxy, _ = make_proxy(fake, limits=ProxyLimits(max_sec=0.5, idle_sec=60))
    async with serve(proxy) as port, client(port) as c:
        t0 = time.monotonic()
        status, got = await read_until_abort(c, "/v1/chat/completions", BODY)
    assert status == 200 and got.startswith(b"data: {}") and 0.4 < time.monotonic() - t0 < 2
    assert proxy.recent()[0]["outcome"] == "timeout"


async def test_mid_stream_break_aborts_the_stream():
    """W1: the caller must see an incomplete response (no terminating chunk), never a short one that looks done."""
    chunks = chat_chunks()
    fake = FakeLmStudio()
    fake.stream_factory = lambda path, body: FakeStream(chunks, break_after=2)
    proxy, _ = make_proxy(fake)
    async with serve(proxy) as port, client(port) as c:
        status, got = await read_until_abort(c, "/v1/chat/completions", BODY)
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 200      # the listener is fine after it
    assert status == 200 and got == chunks[0] + chunks[1]
    assert proxy.recent()[1]["outcome"] == "upstream_broke" and proxy.active == 0


async def test_signal_handlers_unchanged_after_start_and_stop():
    before = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    proxy, _ = make_proxy(FakeLmStudio())
    async with serve(proxy) as port, client(port) as c:
        assert {s: signal.getsignal(s) for s in before} == before
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 200
    assert {s: signal.getsignal(s) for s in before} == before


async def test_no_server_header_and_plain_json_answer():
    proxy, _ = make_proxy(FakeLmStudio())
    async with serve(proxy) as port, client(port) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json={**BODY, "stream": False})
        r2 = await c.get("/v1/models", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 200 and r.json()["choices"][0]["message"]["content"] == "ok"
    assert "server" not in r.headers and r2.status_code == 401
