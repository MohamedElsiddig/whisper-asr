"""The model gate: LM Studio fails requests when a different model is requested while one runs, so the proxy
makes a named model other than the one in flight wait for it to drain (FIFO across the switch)."""
import asyncio
import json

import httpx
from lmstudio_fakes import AUTH, FakeLmStudio, asgi_client, make_proxy
from test_lm_proxy_forward import _until, chat
from whisper_app import lm_proxy
from whisper_app.lm_proxy import ProxyLimits

A, B = "qwen3.8-4b", "lfm3-1.7b"


def setup(**limits):
    fake = FakeLmStudio()
    fake.hold = asyncio.Event()
    proxy, _ = make_proxy(fake, limits=ProxyLimits(**{"max_concurrent": 4, "queue_sec": 5, **limits}))
    return fake, proxy


def post(c, model):
    return asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat(model=model)))


def upstream(fake):
    return [r["body"]["model"] for r in fake.requests if r["path"] == "/v1/chat/completions"]


def clean(proxy):
    assert proxy.active == 0 and proxy._model_active == {} and proxy._gate_n == 0
    assert not proxy._waiters and not proxy._want


async def test_overlapping_models_serialize():
    fake, proxy = setup()
    async with asgi_client(proxy) as c:
        a = post(c, A)
        await _until(lambda: upstream(fake) == [A])
        b = post(c, B)
        await _until(lambda: len(proxy._waiters) == 1)
        await asyncio.sleep(0.05)
        assert upstream(fake) == [A]            # B has not reached LM Studio while A runs
        fake.hold.set()
        assert [(await x).status_code for x in (a, b)] == [200, 200]
    assert upstream(fake) == [A, B]
    clean(proxy)


async def test_same_model_stays_concurrent():
    fake, proxy = setup()
    proxy._warm.add(A)                          # warm: same-model requests overlap
    async with asgi_client(proxy) as c:
        t = [post(c, A) for _ in range(3)]
        await _until(lambda: upstream(fake) == [A] * 3)
        assert not proxy._waiters
        fake.hold.set()
        assert [(await x).status_code for x in t] == [200] * 3
    clean(proxy)


async def test_fifo_across_a_switch_newer_same_model_does_not_jump():
    fake, proxy = setup()
    async with asgi_client(proxy) as c:
        a1 = post(c, A)
        await _until(lambda: upstream(fake) == [A])
        b = post(c, B)
        await _until(lambda: len(proxy._waiters) == 1)
        a2 = post(c, A)                          # newer, same model as running: must queue behind B
        await _until(lambda: len(proxy._waiters) == 2)
        await asyncio.sleep(0.05)
        assert upstream(fake) == [A]
        fake.hold.set()
        assert [(await x).status_code for x in (a1, b, a2)] == [200] * 3
    assert upstream(fake) == [A, B, A]
    clean(proxy)


async def test_wait_for_a_switch_times_out_as_429_busy():
    fake, proxy = setup(queue_sec=0.1)
    async with asgi_client(proxy) as c:
        a = post(c, A)
        await _until(lambda: upstream(fake) == [A])
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(model=B))
        assert r.status_code == 429 and r.json()["error"]["code"] == "busy"
        assert not proxy._waiters and proxy.active == 1
        fake.hold.set()
        assert (await a).status_code == 200
    assert upstream(fake) == [A]
    clean(proxy)


async def test_disconnect_while_waiting_for_a_switch_frees_the_line():
    fake, proxy = setup()
    proxy._warm.add(A)                          # warm: same-model requests overlap
    body = json.dumps(chat(model=B)).encode()
    gone, sent = asyncio.Event(), []

    async def receive():
        if not sent:
            sent.append(1)
            return {"type": "http.request", "body": body, "more_body": False}
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(_m):
        pass
    scope = {"type": "http", "method": "POST", "path": "/v1/chat/completions", "raw_path": b"/v1/chat/completions",
             "client": ("127.0.0.1", 1), "headers": [(b"authorization", AUTH["Authorization"].encode()),
                                                     (b"content-type", b"application/json")]}
    async with asgi_client(proxy) as c:
        a1 = post(c, A)
        await _until(lambda: upstream(fake) == [A])
        queued = asyncio.create_task(proxy(scope, receive, send))
        await _until(lambda: len(proxy._waiters) == 1)
        a2 = post(c, A)                          # stuck behind the B waiter ...
        await _until(lambda: len(proxy._waiters) == 2)
        gone.set()
        await queued
        await _until(lambda: upstream(fake) == [A, A])   # ... and released when B leaves
        fake.hold.set()
        assert [(await x).status_code for x in (a1, a2)] == [200, 200]
    assert B not in upstream(fake)
    clean(proxy)


async def test_cancelling_a_switch_waiter_leaks_nothing():
    fake, proxy = setup()
    async with asgi_client(proxy) as c:
        a = post(c, A)
        await _until(lambda: upstream(fake) == [A])
        b = post(c, B)
        await _until(lambda: len(proxy._waiters) == 1)
        b.cancel()
        await asyncio.gather(b, return_exceptions=True)
        await _until(lambda: not proxy._waiters)
        fake.hold.set()
        assert (await a).status_code == 200
        fake.hold = None
        assert (await post(c, B)).status_code == 200    # the gate is open again
    clean(proxy)


async def test_aclose_fails_switch_waiters():
    fake, proxy = setup()
    async with asgi_client(proxy) as c:
        a = post(c, A)
        await _until(lambda: upstream(fake) == [A])
        b = post(c, B)
        await _until(lambda: len(proxy._waiters) == 1)
        await proxy.aclose()
        assert (await b).status_code == 429 and not proxy._waiters and not proxy._want
        fake.hold.set()
        await asyncio.gather(a, return_exceptions=True)


async def test_unnamed_and_named_requests_do_not_overlap():
    fake, proxy = setup()
    nameless = chat()
    del nameless["model"]
    async with asgi_client(proxy) as c:
        u = asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=nameless))
        await _until(lambda: proxy.active == 1)
        b = post(c, B)
        await _until(lambda: len(proxy._waiters) == 1)
        await asyncio.sleep(0.05)
        assert len([r for r in fake.requests if r["path"] == "/v1/chat/completions"]) == 1   # only the nameless one
        fake.hold.set()
        assert [(await x).status_code for x in (u, b)] == [200, 200]
    clean(proxy)


async def test_double_cancel_while_waiting_leaks_nothing():
    fake, proxy = setup()
    async with asgi_client(proxy) as c:
        a = post(c, A)
        await _until(lambda: upstream(fake) == [A])
        b = post(c, B)
        await _until(lambda: len(proxy._waiters) == 1)
        b.cancel()
        await asyncio.sleep(0)
        b.cancel()                               # a second cancel lands while the first is unwinding
        await asyncio.gather(b, return_exceptions=True)
        await _until(lambda: not proxy._waiters)
        fake.hold.set()
        assert (await a).status_code == 200
    clean(proxy)


async def test_a_cold_model_goes_one_request_at_a_time_then_concurrent():
    fake, proxy = setup()
    async with asgi_client(proxy) as c:
        t = [post(c, A) for _ in range(3)]
        await _until(lambda: upstream(fake) == [A])
        await asyncio.sleep(0.05)
        assert upstream(fake) == [A] and len(proxy._waiters) == 2     # cold: single file
        fake.hold.set()
        assert [(await x).status_code for x in t] == [200] * 3
        assert A in proxy._warm
        fake.hold = asyncio.Event()
        t = [post(c, A) for _ in range(3)]
        await _until(lambda: len(upstream(fake)) == 6)                # warm: all three at once
        fake.hold.set()
        assert [(await x).status_code for x in t] == [200] * 3
    clean(proxy)


async def test_switching_models_makes_the_old_one_cold_again():
    fake, proxy = setup()
    fake.hold.set()
    async with asgi_client(proxy) as c:
        for m in (A, B):
            assert (await post(c, m)).status_code == 200
        assert proxy._warm == {B}


def flaky(fake, first):
    """Answer the first chat request with `first` (a Response), then behave like the fake."""
    calls = []

    async def handler(request):
        if request.url.path == "/v1/chat/completions" and not calls:
            calls.append(1)
            return first
        return await fake.handler(request)
    fake.transport = httpx.MockTransport(handler)


async def _retried(monkeypatch, first):
    monkeypatch.setattr(lm_proxy, "RETRY_UNLOADED_WAIT_SEC", 0)
    fake = FakeLmStudio()
    flaky(fake, first)
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(model=A))
    return r, upstream(fake)


async def test_a_500_is_retried_once(monkeypatch):
    r, seen = await _retried(monkeypatch, httpx.Response(500, text="<html>Internal Server Error</html>"))
    assert r.status_code == 200 and seen == [A]


async def test_a_load_race_400_is_retried_once(monkeypatch):
    msg = {"error": "Engine protocol predict stream returned an error: server is shutting down"}
    r, seen = await _retried(monkeypatch, httpx.Response(400, json=msg))
    assert r.status_code == 200 and seen == [A]


async def test_another_400_is_not_retried(monkeypatch):
    r, seen = await _retried(monkeypatch, httpx.Response(400, json={"error": "bad request"}))
    assert r.status_code == 400 and seen == []


async def test_a_first_answer_wakes_the_cold_model_waiters():
    release = asyncio.Event()

    async def body():
        yield b'data: {"x":1}\n\n'              # the first byte: the model is loaded and answering
        await release.wait()
        yield b"data: [DONE]\n\n"
    fake = FakeLmStudio()
    calls = []

    async def handler(request):
        if request.url.path == "/v1/chat/completions" and not calls:
            calls.append(1)
            return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=_Stream(body()))
        return await fake.handler(request)
    fake.transport = httpx.MockTransport(handler)
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        first = post(c, A)
        await _until(lambda: A in proxy._warm)
        rest = [post(c, A) for _ in range(2)]
        assert [(await x).status_code for x in rest] == [200, 200]     # not serial behind the long first answer
        release.set()
        assert (await first).status_code == 200
    clean(proxy)


class _Stream(httpx.AsyncByteStream):
    def __init__(self, it):
        self.it = it

    async def __aiter__(self):
        async for chunk in self.it:
            yield chunk


async def test_a_plain_json_500_is_not_retried(monkeypatch):
    r, seen = await _retried(monkeypatch, httpx.Response(500, json={"error": "boom"}))
    assert r.status_code == 500 and seen == []


async def test_a_request_with_tools_is_not_retried(monkeypatch):
    monkeypatch.setattr(lm_proxy, "RETRY_UNLOADED_WAIT_SEC", 0)
    fake = FakeLmStudio()
    flaky(fake, httpx.Response(500, text="<html>Internal Server Error</html>"))
    proxy, _ = make_proxy(fake)
    tool = {"type": "function", "function": {"name": "f", "parameters": {}}}
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(model=A, tools=[tool]))
    assert r.status_code == 500 and upstream(fake) == []
