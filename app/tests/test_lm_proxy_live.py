"""P10 MP: the proxy and a fake LM Studio, both on real uvicorn servers on 127.0.0.1:0, so the upstream side runs the
real httpx/httpcore path (no MockTransport): streaming chunk by chunk, a caller disconnect closing the upstream
connection, an upstream break aborting the caller's response (W1), cookies never replayed (QA-MP-1) and the
httpx/httpcore DEBUG lines for the proxy's own upstream calls dropped. Never a real LM Studio."""
import asyncio
import contextlib
import json
import logging
import time

import httpx
import pytest

from lmstudio_fakes import AUTH, KEY, chat_chunks, serve
from whisper_app.lm_proxy import LmProxy, ProxyLimits, ProxyServer, ProxySettings, bind_socket, key_hash

BODY = {"model": "qwen3.8-4b", "stream": True, "messages": [{"role": "user", "content": "hi"}]}


class LiveLmStudio:
    """A raw ASGI LM Studio: `/v1/models` (with a Set-Cookie) and a streamed chat whose behaviour after the first
    chunk is `mode`: "gate" (wait for `gate`, then finish), "hang" (wait for the caller to leave) or "break" (return
    without the final chunk, so uvicorn cuts the connection mid-body)."""

    def __init__(self):
        self.mode = "gate"
        self.gate = asyncio.Event()
        self.disconnected = asyncio.Event()
        self.requests: list[dict] = []

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        while True:
            msg = await receive()
            if not msg.get("more_body"):
                break
        self.requests.append({"path": scope["path"],
                              "headers": {k.decode().lower(): v.decode() for k, v in scope["headers"]}})
        if scope["path"] == "/v1/models":
            body = json.dumps({"object": "list", "data": [{"id": "qwen3.8-4b", "object": "model"}]}).encode()
            await send({"type": "http.response.start", "status": 200, "headers": [
                (b"content-type", b"application/json"), (b"set-cookie", b"lmsid=1; Path=/")]})
            await send({"type": "http.response.body", "body": body})
            return
        chunks = chat_chunks()
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/event-stream")]})
        await send({"type": "http.response.body", "body": chunks[0], "more_body": True})
        if self.mode == "hang":
            while (await receive())["type"] != "http.disconnect":
                pass
            self.disconnected.set()
            return
        if self.mode == "break":
            return
        await self.gate.wait()
        for c in chunks[1:]:
            await send({"type": "http.response.body", "body": c, "more_body": True})
        await send({"type": "http.response.body", "body": b"", "more_body": False})


@contextlib.asynccontextmanager
async def serve_fake(app):
    sock = bind_socket("127.0.0.1", 0)
    server = ProxyServer(app)
    task = asyncio.create_task(server.serve(sockets=[sock]))
    for _ in range(500):
        if server.started or task.done():
            break
        await asyncio.sleep(0.01)
    assert server.started
    try:
        yield sock.getsockname()[1]
    finally:
        server.should_exit = server.force_exit = True
        await asyncio.wait_for(task, 10)
        sock.close()


async def until(cond, timeout=5.0):
    deadline = time.monotonic() + timeout
    while not cond():
        assert time.monotonic() < deadline, "condition not reached"
        await asyncio.sleep(0.01)


@pytest.fixture
async def live(caplog):
    caplog.set_level(logging.DEBUG)
    fake = LiveLmStudio()
    async with serve_fake(fake) as lm_port:
        settings = ProxySettings(enabled=True, key_hash=key_hash(KEY), key_hint=KEY[-4:])
        proxy = LmProxy(settings_fn=lambda: settings, limits=ProxyLimits(),
                        base_url_fn=lambda: f"http://127.0.0.1:{lm_port}/v1")       # transport=None: real httpcore
        async with serve(proxy) as port:
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=10) as c:
                yield fake, proxy, c, lm_port


async def test_real_stream_is_incremental_and_complete(live):
    fake, proxy, c, _ = live
    chunks = chat_chunks()
    async with c.stream("POST", "/v1/chat/completions", headers=AUTH, json=BODY) as r:
        it = r.aiter_raw()
        got = await asyncio.wait_for(anext(it), 2)
        assert got == chunks[0] and not fake.gate.is_set()             # arrived before the rest exists
        fake.gate.set()
        async for part in it:
            got += part
    assert got == b"".join(chunks) and proxy.recent()[0]["outcome"] == "ok"


async def test_real_disconnect_closes_the_upstream_connection(live):
    fake, proxy, c, _ = live
    fake.mode = "hang"
    async with c.stream("POST", "/v1/chat/completions", headers=AUTH, json=BODY) as r:
        await asyncio.wait_for(anext(r.aiter_raw()), 2)
    t0 = time.monotonic()                                               # the caller hung up
    await until(fake.disconnected.is_set, timeout=2)
    assert time.monotonic() - t0 < 2
    await until(lambda: proxy.recent(), timeout=2)
    assert proxy.recent()[0]["outcome"] == "cancelled" and proxy.active == 0


async def test_real_upstream_break_aborts_the_callers_response(live):
    fake, proxy, c, _ = live
    fake.mode = "break"
    got = b""
    with pytest.raises(httpx.RemoteProtocolError):
        async with c.stream("POST", "/v1/chat/completions", headers=AUTH, json=BODY) as r:
            async for part in r.aiter_raw():
                got += part
    assert got == chat_chunks()[0]
    await until(lambda: proxy.recent(), timeout=2)
    assert proxy.recent()[0]["outcome"] == "upstream_broke"


async def test_real_cookies_are_never_replayed(live):
    fake, _, c, _ = live
    for _ in range(2):
        r = await c.get("/v1/models", headers=AUTH)
        assert r.status_code == 200 and "set-cookie" not in r.headers
    fake.gate.set()
    assert (await c.post("/v1/chat/completions", headers=AUTH, json=BODY)).status_code == 200
    assert len(fake.requests) == 3 and all("cookie" not in req["headers"] for req in fake.requests)


async def test_real_httpcore_debug_lines_are_dropped_for_the_proxy_only(live, caplog):
    fake, _, c, lm_port = live
    fake.gate.set()
    assert (await c.get("/v1/models", headers=AUTH)).status_code == 200
    assert (await c.post("/v1/chat/completions", headers=AUTH, json=BODY)).status_code == 200
    http_lines = [rec.getMessage() for rec in caplog.records if rec.name.split(".")[0] in ("httpx", "httpcore")]
    assert http_lines                                   # DEBUG is on: the test's own client is logged …
    assert not [m for m in http_lines if str(lm_port) in m]             # … the proxy's upstream calls are not
    assert len(fake.requests) == 2
