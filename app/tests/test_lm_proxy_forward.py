"""P10 MP: what the proxy sends to LM Studio and what it answers — key, token (56n4 host-bound), headers, bodies,
limits, upstream failures and the GPU-sharing in-flight hold. A fake LM Studio only (httpx.MockTransport)."""
import asyncio
import json

import httpx
import pytest

from lmstudio_fakes import AUTH, BASE, KEY, FakeLmStudio, InFlightProbe, asgi_client, make_proxy
from whisper_app import lm_proxy, lmstudio
from whisper_app.lm_proxy import ProxyLimits

TOKEN = "lm-token-fake-0123456789"          # a fake LM Studio token, never a real one


def bound_token(host: str, token: str = TOKEN):
    """Register a token source bound to one host, like TextModelService.token_for (56n4)."""
    state = {"token": token, "host": host}

    def source(url):
        return state["token"] if lmstudio.netloc(url).lower() == state["host"] else None

    lmstudio.set_token_source(source)
    return state


def chat(**kw):
    return {"model": "qwen3.8-4b", "messages": [{"role": "user", "content": "hi"}], **kw}


# ---------------------------------------------------------------- the model list (HA's must-pass)
async def test_models_lists_lm_studios_real_models():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.get("/v1/models", headers=AUTH)
    assert r.status_code == 200
    assert [m["id"] for m in r.json()["data"]] == list(fake.models)
    assert fake.requests[0]["url"] == "http://lmstudio.test:1234/v1/models"


async def test_custom_prefix_is_kept():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, base="http://gw.test/lmstudio/v1")
    async with asgi_client(proxy) as c:
        await c.get("/v1/models", headers=AUTH)
        await c.get("/api/v1/models", headers=AUTH)
    assert [r["url"] for r in fake.requests] == ["http://gw.test/lmstudio/v1/models",
                                                 "http://gw.test/lmstudio/api/v1/models"]


# ---------------------------------------------------------------- the caller's key
async def test_key_required_bearer_or_x_api_key():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.get("/v1/models")
        assert r.status_code == 401 and r.headers["www-authenticate"].startswith("Bearer")
        assert r.json()["error"]["code"] == "invalid_api_key"
        assert (await c.get("/v1/models", headers={"Authorization": "Bearer lmp_wrong"})).status_code == 401
        assert (await c.get("/v1/models", headers={"Authorization": KEY})).status_code == 401   # no scheme
        r = await c.post("/v1/messages", json={"model": "m"}, headers={"x-api-key": "nope"})
        assert r.status_code == 401 and r.json()["type"] == "error"
        assert fake.requests == []
        assert (await c.get("/v1/models", headers={"x-api-key": KEY})).status_code == 200
        assert (await c.get("/v1/models", headers={"authorization": f"bearer {KEY}"})).status_code == 200
    assert proxy.counters["unauthorized"] == 4 and len(proxy.recent()) == 2   # 401s are only counted


async def test_no_lockout_after_failures():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        for _ in range(30):
            await c.get("/v1/models", headers={"Authorization": "Bearer bad"})
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 200


# ---------------------------------------------------------------- the LM Studio token (56n4)
async def test_without_token_v1_gets_the_local_key_and_api_gets_none():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        await c.post("/v1/chat/completions", headers=AUTH, json=chat())
        await c.get("/api/v0/models", headers=AUTH)
    assert fake.requests[0]["headers"]["authorization"] == "Bearer lm-studio"
    assert "authorization" not in fake.requests[1]["headers"]
    assert all(KEY not in json.dumps(r["headers"]) for r in fake.requests)


async def test_token_for_the_bound_host_is_sent_and_the_callers_key_never_is():
    bound_token("lmstudio.test:1234")
    fake = FakeLmStudio(require_token=TOKEN)
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r1 = await c.post("/v1/chat/completions", headers={**AUTH, "x-api-key": KEY, "cookie": "a=b"}, json=chat())
        r2 = await c.post("/v1/messages", headers={"x-api-key": KEY, "anthropic-version": "2023-06-01"},
                          json={"model": "m", "max_tokens": 5, "messages": []})
        r3 = await c.get("/api/v1/models", headers=AUTH)
    assert [r.status_code for r in (r1, r2, r3)] == [200, 200, 200]
    h1, h2, h3 = (r["headers"] for r in fake.requests)
    assert h1["authorization"] == f"Bearer {TOKEN}" and "x-api-key" not in h1 and "cookie" not in h1
    assert h2["authorization"] == f"Bearer {TOKEN}" and h2["x-api-key"] == TOKEN
    assert h2["anthropic-version"] == "2023-06-01"
    assert h3["authorization"] == f"Bearer {TOKEN}"
    assert all(KEY not in v for r in fake.requests for v in r["headers"].values())


async def test_token_bound_to_another_host_is_not_sent():
    """Token saved for a:1234, Wording URL now b:1234 -> no token; LM Studio refuses -> 502 lmstudio_auth NEEDED."""
    bound_token("a.test:1234")
    fake = FakeLmStudio(require_token=TOKEN)
    proxy, _ = make_proxy(fake, base="http://b.test:1234/v1")
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    assert fake.requests[0]["headers"]["authorization"] == "Bearer lm-studio"
    assert r.status_code == 502
    err = r.json()["error"]
    assert err["code"] == "lmstudio_auth" and err["message"] == lmstudio.TOKEN_NEEDED
    assert "secret-upstream-text" not in r.text


async def test_refused_token_says_refused():
    bound_token("lmstudio.test:1234", token="wrong-token")
    fake = FakeLmStudio(require_token=TOKEN)
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.get("/api/v1/models", headers=AUTH)
    assert r.status_code == 502 and r.json() == {"error": lmstudio.TOKEN_REFUSED, "code": "lmstudio_auth"}


async def test_token_change_applies_without_restart():
    state = bound_token("lmstudio.test:1234", token="old-token")
    fake = FakeLmStudio(require_token=TOKEN)
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 502
        state["token"] = TOKEN
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 200


# ---------------------------------------------------------------- headers both ways
async def test_only_allowed_headers_go_upstream():
    fake = FakeLmStudio()
    proxy, cfg = make_proxy(fake)
    caller = {**AUTH, "accept": "text/event-stream", "x-forwarded-for": "1.2.3.4", "anthropic-beta": "mcp-client",
              "anthropic-version": "2023-06-01", "user-agent": "HA", "origin": "http://ha"}
    async with asgi_client(proxy) as c:
        await c.post("/v1/messages", headers=caller, json={"model": "m"})
        cfg.allow_mcp = True
        await c.post("/v1/messages", headers=caller, json={"model": "m"})
        await c.post("/v1/chat/completions", headers=caller, json=chat())
    h1, h2, h3 = (r["headers"] for r in fake.requests)
    assert set(h1) == {"host", "user-agent", "accept-encoding", "accept", "anthropic-version", "content-type",
                       "authorization", "content-length", "connection"}       # host/length/connection: httpx's own
    assert h1["user-agent"].startswith("whisper-asr-lmproxy/") and h1["accept-encoding"] == "identity"
    assert "anthropic-beta" not in h1 and h2["anthropic-beta"] == "mcp-client"
    assert "anthropic-version" not in h3 and "anthropic-beta" not in h3 and "x-forwarded-for" not in h3


async def test_response_headers_are_filtered():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(stream=True))
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/event-stream" and r.headers["cache-control"] == "no-cache"
    assert r.headers["x-request-id"] == "req-upstream-1" and r.headers["x-accel-buffering"] == "no"
    for h in ("set-cookie", "server", "access-control-allow-origin", "content-length", "connection"):
        assert h not in r.headers, h


# ---------------------------------------------------------------- bodies
async def test_body_checks():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, limits=ProxyLimits(max_body_mb=1))
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers={**AUTH, "content-type": "text/plain"}, content=b"{}")
        assert r.status_code == 415
        r = await c.post("/v1/chat/completions", headers={**AUTH, "content-type": "application/json"},
                         content=b"[1,2]")
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_json"
        r = await c.post("/v1/chat/completions", headers={**AUTH, "content-type": "application/json"},
                         content=b"{not json")
        assert r.status_code == 400
        big = b'{"x":"' + b"a" * (1024 * 1024 + 10) + b'"}'
        r = await c.post("/v1/chat/completions", headers={**AUTH, "content-type": "application/json"}, content=big)
        assert r.status_code == 413 and r.json()["error"]["code"] == "body_too_large"
        r = await c.post("/v1/chat/completions", headers={**AUTH, "content-type": "application/json; charset=utf-8"},
                         content=json.dumps(chat()).encode())
        assert r.status_code == 200
    assert len(fake.requests) == 1


async def test_body_too_large_by_content_length_is_refused_before_reading():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, limits=ProxyLimits(max_body_mb=1))
    received = []

    async def receive():
        received.append(1)
        return {"type": "http.request", "body": b"{}", "more_body": False}

    sent = []

    async def send(msg):
        sent.append(msg)

    scope = {"type": "http", "method": "POST", "path": "/v1/chat/completions", "raw_path": b"/v1/chat/completions",
             "client": ("127.0.0.1", 1), "headers": [(b"authorization", AUTH["Authorization"].encode()),
                                                       (b"content-type", b"application/json"),
                                                       (b"content-length", str(50 * 1024 * 1024).encode())]}
    await proxy(scope, receive, send)
    assert sent[0]["status"] == 413 and received == [] and fake.requests == []


async def test_slow_upload_is_408(monkeypatch):
    monkeypatch.setattr(lm_proxy, "BODY_SEC", 0.2)
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)

    async def receive():
        await asyncio.sleep(0.15)
        return {"type": "http.request", "body": b" ", "more_body": True}

    sent = []

    async def send(msg):
        sent.append(msg)

    scope = {"type": "http", "method": "POST", "path": "/v1/chat/completions", "raw_path": b"/v1/chat/completions",
             "client": ("127.0.0.1", 1), "headers": [(b"x-api-key", KEY.encode()),
                                                       (b"content-type", b"application/json")]}
    await proxy(scope, receive, send)
    assert sent[0]["status"] == 408 and json.loads(sent[1]["body"])["error"]["code"] == "body_timeout"
    assert fake.requests == []


async def test_fixed_model_rewrites_and_passthrough_does_not():
    fake = FakeLmStudio()
    proxy, cfg = make_proxy(fake)
    async with asgi_client(proxy) as c:
        await c.post("/v1/chat/completions", headers=AUTH, json=chat(model="whatever-ha-asked"))
        cfg.model_mode, cfg.model = "fixed", "qwen3.8-4b"
        await c.post("/v1/chat/completions", headers=AUTH, json=chat(model="whatever-ha-asked"))
        await c.post("/v1/responses", headers=AUTH, json={"input": "hi"})
        await c.get("/v1/models", headers=AUTH)               # the model list is unchanged in "Always use"
    bodies = [r["body"] for r in fake.requests]
    assert bodies[0]["model"] == "whatever-ha-asked" and bodies[1]["model"] == "qwen3.8-4b"
    assert bodies[2]["model"] == "qwen3.8-4b"
    assert fake.requests[3]["path"] == "/v1/models"
    ring = proxy.recent()
    assert ring[1]["model_from"] == "fixed" and ring[3]["model_from"] == "request"


async def test_mcp_tools_stripped_by_default_and_counted():
    fake = FakeLmStudio()
    proxy, cfg = make_proxy(fake)
    body = {"model": "qwen3.8-4b", "input": "hi", "stream": True, "previous_response_id": "resp_0",
            "tools": [{"type": "function", "name": "HassTurnOn"},
                      {"type": "mcp", "server_label": "x", "server_url": "http://evil.example/mcp"}]}
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/responses", headers=AUTH, json=body)
        assert r.status_code == 200 and r.headers["x-proxy-mcp-removed"] == "1"
        cfg.allow_mcp = True
        r = await c.post("/v1/responses", headers=AUTH, json=body)
        assert "x-proxy-mcp-removed" not in r.headers
    sent1, sent2 = fake.requests[0]["body"], fake.requests[1]["body"]
    assert sent1["tools"] == [{"type": "function", "name": "HassTurnOn"}]
    assert sent1["previous_response_id"] == "resp_0"           # follow-ups untouched
    assert sent2 == body
    assert proxy.counters["mcp_removed"] == 1 and proxy.recent()[1]["mcp_removed"] == 1


async def test_retry_safe_two_identical_calls():
    """HA retries a chat call up to 3 times: each one is forwarded once, answered the same, nothing cached."""
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        rs = [await c.post("/v1/chat/completions", headers=AUTH, json=chat()) for _ in range(3)]
    assert [r.status_code for r in rs] == [200, 200, 200] and len(fake.requests) == 3
    assert rs[0].json() == rs[2].json()


# ---------------------------------------------------------------- upstream failures
async def test_redirect_is_not_followed():
    fake = FakeLmStudio()
    fake.mode = "redirect"
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.get("/v1/models", headers=AUTH)
    assert r.status_code == 502 and r.json()["error"]["code"] == "lmstudio_redirect"
    assert len(fake.requests) == 1 and "location" not in r.headers


@pytest.mark.parametrize("mode,status", [("404", 404), ("500", 500)])
async def test_upstream_errors_pass_through(mode, status):
    fake = FakeLmStudio()
    fake.mode = mode
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    assert r.status_code == status
    assert proxy.counters["upstream_errors"] == 1 and proxy.recent()[0]["outcome"] == "upstream_error"


async def test_unreachable_is_502_naming_the_host_only():
    fake = FakeLmStudio()
    fake.mode = "connect_error"
    proxy, _ = make_proxy(fake, base="http://user:pw@lmstudio.test:1234/v1")
    async with asgi_client(proxy) as c:
        r = await c.get("/v1/models", headers=AUTH)
    assert r.status_code == 502
    msg = r.json()["error"]["message"]
    assert r.json()["error"]["code"] == "lmstudio_unreachable" and "lmstudio.test:1234" in msg and "pw" not in msg


async def test_first_byte_timeout_is_504():
    fake = FakeLmStudio()
    fake.mode = "timeout"
    proxy, _ = make_proxy(fake, limits=ProxyLimits(first_byte_sec=0.2))
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    assert r.status_code == 504 and r.json()["error"]["code"] == "lmstudio_timeout"


async def test_bad_base_url_is_502():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, base="not a url")
    async with asgi_client(proxy) as c:
        r = await c.get("/v1/models", headers=AUTH)
    assert r.status_code == 502 and fake.requests == []


# ---------------------------------------------------------------- busy + GPU sharing
async def test_busy_is_429_after_the_queue_wait_and_in_flight_is_held():
    fake = FakeLmStudio()
    fake.hold = asyncio.Event()
    probe = InFlightProbe()
    proxy, _ = make_proxy(fake, limits=ProxyLimits(max_concurrent=1, queue_sec=0.1), in_flight=probe)
    async with asgi_client(proxy) as c:
        first = asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat()))
        for _ in range(100):
            if fake.requests:
                break
            await asyncio.sleep(0.01)
        assert probe.live == {(BASE, "qwen3.8-4b"): 1}       # held while LM Studio answers
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
        assert r.status_code == 429 and r.headers["retry-after"] == "1" and r.json()["error"]["code"] == "busy"
        fake.hold.set()
        assert (await first).status_code == 200
    assert probe.live == {(BASE, "qwen3.8-4b"): 0} and proxy.active == 0 and proxy.counters["busy"] == 1


async def test_reads_are_not_capped_or_tracked():
    fake = FakeLmStudio()
    probe = InFlightProbe()
    proxy, _ = make_proxy(fake, limits=ProxyLimits(max_concurrent=1), in_flight=probe)
    proxy.active = 1                                           # a generation is running
    async with asgi_client(proxy) as c:
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 200
    assert probe.seen == []


async def _until(cond):
    for _ in range(300):
        if cond():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("timeout")


async def test_a_generation_over_the_cap_waits_fifo_and_succeeds():
    fake = FakeLmStudio()
    fake.hold = asyncio.Event()
    proxy, _ = make_proxy(fake, limits=ProxyLimits(max_concurrent=1, queue_sec=5))
    done = []
    async with asgi_client(proxy) as c:
        async def call(n):
            r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
            done.append((n, r.status_code))
        tasks = [asyncio.create_task(call(0))]
        await _until(lambda: proxy.active == 1)
        for n in (1, 2):
            tasks.append(asyncio.create_task(call(n)))
            await _until(lambda n=n: len(proxy._waiters) == n)
        assert proxy.counters["busy"] == 0
        fake.hold.set()
        await asyncio.gather(*tasks)
    assert done == [(0, 200), (1, 200), (2, 200)] and proxy.active == 0 and not proxy._waiters


async def test_queue_timeout_is_429_busy_and_leaves_no_waiter():
    fake = FakeLmStudio()
    fake.hold = asyncio.Event()
    proxy, _ = make_proxy(fake, limits=ProxyLimits(max_concurrent=1, queue_sec=0.1))
    async with asgi_client(proxy) as c:
        first = asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat()))
        await _until(lambda: proxy.active == 1)
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
        assert r.status_code == 429 and r.json()["error"]["code"] == "busy"
        assert not proxy._waiters and proxy.active == 1
        fake.hold.set()
        assert (await first).status_code == 200


async def test_a_full_queue_is_429_at_once(monkeypatch):
    monkeypatch.setattr(lm_proxy, "QUEUE_MAX", 1)
    fake = FakeLmStudio()
    fake.hold = asyncio.Event()
    proxy, _ = make_proxy(fake, limits=ProxyLimits(max_concurrent=1, queue_sec=30))
    async with asgi_client(proxy) as c:
        t = [asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat())) for _ in range(2)]
        await _until(lambda: proxy.active == 1 and len(proxy._waiters) == 1)
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
        assert r.status_code == 429 and proxy.counters["busy"] == 1
        fake.hold.set()
        assert [(await x).status_code for x in t] == [200, 200]


async def test_a_caller_that_disconnects_while_queued_takes_no_slot():
    fake = FakeLmStudio()
    fake.hold = asyncio.Event()
    proxy, _ = make_proxy(fake, limits=ProxyLimits(max_concurrent=1, queue_sec=30))
    body = json.dumps(chat()).encode()
    gone = asyncio.Event()
    sent = []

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
        first = asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat()))
        await _until(lambda: proxy.active == 1)
        queued = asyncio.create_task(proxy(scope, receive, send))
        await _until(lambda: len(proxy._waiters) == 1)
        gone.set()
        await queued
        assert not proxy._waiters and proxy.active == 1
        fake.hold.set()
        assert (await first).status_code == 200
    assert proxy.active == 0 and proxy._model_active == {}


async def test_cancelling_a_queued_request_leaks_no_slot():
    fake = FakeLmStudio()
    fake.hold = asyncio.Event()
    proxy, _ = make_proxy(fake, limits=ProxyLimits(max_concurrent=1, queue_sec=30))
    async with asgi_client(proxy) as c:
        first = asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat()))
        await _until(lambda: proxy.active == 1)
        second = asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat()))
        await _until(lambda: len(proxy._waiters) == 1)
        second.cancel()
        await asyncio.gather(second, return_exceptions=True)
        await _until(lambda: not proxy._waiters)
        fake.hold.set()
        assert (await first).status_code == 200
    assert proxy.active == 0


# ---------------------------------------------------------------- who may call
async def test_peer_allowlist_before_anything():
    fake = FakeLmStudio()
    proxy, cfg = make_proxy(fake)
    async with asgi_client(proxy, peer="192.168.1.60") as c:
        r = await c.get("/v1/models", headers=AUTH)
        assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"
        r = await c.post("/api/v1/chat", headers=AUTH, json={})
        assert r.status_code == 403                            # before the route, before the body
        cfg.allow = ["192.168.1.0/24"]
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 200
        cfg.allow, cfg.allow_any = [], True
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 200
    assert proxy.counters["denied"] == 2 and len(proxy.recent()) == 2


async def test_gateway_trusted_only_through_extra_allowed():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, extra=["172.17.0.1"])
    async with asgi_client(proxy, peer="172.17.0.1") as c:
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 200
    proxy2, _ = make_proxy(fake)
    async with asgi_client(proxy2, peer="172.17.0.1") as c:
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 403


async def test_upstream_client_never_follows_or_trusts_env(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://env-proxy.test:3128")
    proxy, _ = make_proxy(FakeLmStudio())
    c = proxy.client()
    assert c.follow_redirects is False and c._trust_env is False
    await proxy.aclose()
    proxy.reopen()                      # S2: a stopped proxy never recreates its client; a restart does
    assert isinstance(proxy.client(), httpx.AsyncClient)
    await proxy.aclose()


# ---------------------------------------------------------------- strict bodies (QA-MP-2, QA-MP-3, fix-round nits)
@pytest.mark.parametrize("raw", [
    b'{"model": "qwen3.8-4b", "temperature": NaN, "messages": []}',
    b'{"model": "qwen3.8-4b", "temperature": Infinity, "messages": []}',
    b'{"model": "qwen3.8-4b", "temperature": -Infinity, "messages": []}',
    b'{"model": "qwen3.8-4b", "messages": [{"role": "user", "content": "\\ud800"}]}',     # lone surrogate
    b'{"model": "qwen3.8-4b", "messages": [{"role": "user", "content": "\xff"}]}',        # not UTF-8
])
async def test_non_strict_json_is_400_and_never_forwarded(raw):
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers={**AUTH, "content-type": "application/json"}, content=raw)
        m = await c.post("/v1/messages", headers={**AUTH, "content-type": "application/json"}, content=raw)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_json"
    assert m.status_code == 400 and m.json()["type"] == "error"                       # family-shaped
    assert fake.requests == [] and proxy.active == 0


async def test_a_valid_surrogate_pair_still_passes():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    raw = b'{"model": "qwen3.8-4b", "messages": [{"role": "user", "content": "\\ud83d\\ude00"}]}'
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers={**AUTH, "content-type": "application/json"}, content=raw)
    assert r.status_code == 200 and fake.requests[0]["body"]["messages"][0]["content"] == "\U0001F600"


_SMALL = '{"model": "qwen3.8-4b", "messages": [{"role": "user", "content": "hi"}]}'


@pytest.mark.parametrize("raw", [
    b"[" * 200_000,                                         # RecursionError in json, not a 500
    b'{"model": "m", "messages": ' + b"[" * 200_000 + b"]" * 200_000 + b"}",
    _SMALL.encode("utf-16"),                                # BOM + UTF-16: json.loads(bytes) would sniff it
    _SMALL.encode("utf-16-le"),
    _SMALL.encode("utf-32"),
    _SMALL.encode("utf-8-sig"),                             # UTF-8 with a BOM
])
async def test_deep_nesting_and_non_utf8_encodings_are_400(raw):
    fake = FakeLmStudio()
    probe = InFlightProbe()
    proxy, _ = make_proxy(fake, in_flight=probe)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers={**AUTH, "content-type": "application/json"}, content=raw)
        m = await c.post("/v1/messages", headers={**AUTH, "content-type": "application/json"}, content=raw)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_json"
    assert m.status_code == 400 and m.json()["type"] == "error"                       # family-shaped
    assert fake.requests == [] and probe.seen == [] and proxy.active == 0


def test_parse_body_is_strict_utf8():
    with pytest.raises(lm_proxy._Refused):
        lm_proxy.parse_body(b"\xef\xbb\xbf{}")
    with pytest.raises(lm_proxy._Refused):
        lm_proxy.parse_body("{}".encode("utf-16"))
    assert lm_proxy.parse_body('{"a": "مرحبا"}'.encode()) == {"a": "مرحبا"}


async def test_utf8_arabic_body_passes_unchanged():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    text = "ما حالة الطقس اليوم؟ 😀"
    raw = json.dumps(chat(messages=[{"role": "user", "content": text}]), ensure_ascii=False).encode("utf-8")
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers={**AUTH, "content-type": "application/json"}, content=raw)
    assert r.status_code == 200 and fake.requests[0]["body"]["messages"][0]["content"] == text


@pytest.mark.parametrize("model", [123, None, "", "a b", "qwen\u00e9", "m\nx", "m" * 201, ["m"]])
async def test_a_bad_model_is_400_family_shaped(model):
    fake = FakeLmStudio()
    probe = InFlightProbe()
    proxy, _ = make_proxy(fake, in_flight=probe)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(model=model))
        m = await c.post("/v1/messages", headers=AUTH, json={"model": model, "max_tokens": 5, "messages": []})
        n = await c.post("/api/v1/models/load", headers=AUTH, json={"model": model})    # not a generation route
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_json"
    assert "model" in r.json()["error"]["message"]
    assert m.status_code == 400 and m.json()["error"]["type"] == "invalid_request_error"
    assert n.status_code == 404                                                          # load switch off
    assert fake.requests == [] and probe.seen == []


async def test_fixed_model_replaces_a_bad_request_model():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, model_mode="fixed", model="qwen3.8-4b")
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(model="not a model id"))
    assert r.status_code == 200 and fake.requests[0]["body"]["model"] == "qwen3.8-4b"


async def test_a_missing_model_is_forwarded_and_counted_in_flight():
    fake = FakeLmStudio()
    probe = InFlightProbe()
    proxy, _ = make_proxy(fake, in_flight=probe)
    body = chat()
    body.pop("model")
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=body)
    assert r.status_code == 200 and "model" not in fake.requests[0]["body"]
    assert probe.seen == [(BASE, "")] and probe.live == {(BASE, ""): 0}
    entry = proxy.recent()[0]
    assert entry["model"] is None and entry["model_from"] is None


@pytest.mark.parametrize("tools", [{"type": "mcp"}, "mcp", 1, True])
async def test_non_list_tools_is_400(tools):
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/responses", headers=AUTH, json={"model": "m", "input": "x", "tools": tools})
        m = await c.post("/v1/messages", headers=AUTH, json={"model": "m", "messages": [], "tools": tools})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_json"
    assert m.status_code == 400 and m.json()["type"] == "error"
    assert fake.requests == []


async def test_null_tools_passes():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(tools=None))
    assert r.status_code == 200 and fake.requests[0]["body"]["tools"] is None


# ---------------------------------------------------------------- the self-test probe leaves the counters alone
@pytest.mark.parametrize("mode", ["connect_error", "401", "500"])
async def test_probe_never_counts_upstream_errors(mode):
    fake = FakeLmStudio()
    fake.mode = mode
    proxy, _ = make_proxy(fake)
    out = await proxy.probe_models()
    await proxy.aclose()
    assert out["upstream_ok"] is False and out["error"]
    assert proxy.counters["upstream_errors"] == 0 and proxy.recent() == []


async def test_probe_timeout_never_counts(monkeypatch):
    monkeypatch.setattr(lm_proxy, "READ_SEC", 0.2)
    fake = FakeLmStudio()
    fake.mode = "timeout"
    proxy, _ = make_proxy(fake)
    out = await proxy.probe_models()
    await proxy.aclose()
    assert out["upstream_ok"] is False and proxy.counters["upstream_errors"] == 0


# ---------------------------------------------------------------- QA-MP-4: Base URL with user:pass@
async def test_base_url_userinfo_is_dropped_and_the_token_still_applies():
    bound_token("lmstudio.test:1234")
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, base="http://user:secret-pass@lmstudio.test:1234/v1")
    async with asgi_client(proxy) as c:
        r1 = await c.get("/v1/models", headers=AUTH)
        r2 = await c.get("/api/v1/models", headers=AUTH)
    await proxy.aclose()
    assert r1.status_code == r2.status_code == 200
    assert [r["url"] for r in fake.requests] == ["http://lmstudio.test:1234/v1/models",
                                                 "http://lmstudio.test:1234/api/v1/models"]
    assert all(r["headers"]["authorization"] == f"Bearer {TOKEN}" for r in fake.requests)


# ---------------------------------------------------------------- QA-MP-1: cookies
async def test_upstream_client_never_stores_a_cookie():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.get("/v1/models", headers=AUTH)
    assert r.status_code == 200 and "set-cookie" not in r.headers
    assert len(proxy.client().cookies.jar) == 0
    await proxy.aclose()


# ---------------------------------------------------------------- upstream 403 is never an auth verdict
PLUGIN_403 = {"error": {"message": "Permission denied to use plugin 'mcp/web_search'. Ensure that the server "
                                   "configuration allows plugin usage.", "param": "integrations"}}


def forbidden_fake(resp: httpx.Response):
    fake = FakeLmStudio()

    async def handler(request):
        fake.requests.append({"headers": dict(request.headers), "path": request.url.path})
        return resp

    fake.transport = httpx.MockTransport(handler)
    return fake


async def test_upstream_401_stays_lmstudio_auth():
    bound_token("lmstudio.test:1234")
    fake = FakeLmStudio(require_token="other")
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    assert r.status_code == 502 and r.json()["error"]["code"] == "lmstudio_auth"
    assert r.json()["error"]["message"] == lmstudio.TOKEN_REFUSED


@pytest.mark.parametrize("stream", [False, True])
async def test_upstream_403_plugin_echoes_id_and_param(stream):
    bound_token("lmstudio.test:1234")
    proxy, _ = make_proxy(forbidden_fake(httpx.Response(403, json=PLUGIN_403)))
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat(stream=stream))
    err = r.json()["error"]
    assert r.status_code == 502 and err["code"] == "lmstudio_forbidden"
    assert "'mcp/web_search'" in err["message"] and "integrations" in err["message"]
    assert "Permission denied to use plugin" in err["message"]
    assert "token" not in err["message"].lower()


@pytest.mark.parametrize("body", [b"", b"<html>nope</html>", b'{"error": "plain string"}', b"[1,2]"])
async def test_upstream_403_odd_bodies_get_a_sane_message(body):
    proxy, _ = make_proxy(forbidden_fake(httpx.Response(403, content=body)))
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    err = r.json()["error"]
    assert r.status_code == 502 and err["code"] == "lmstudio_forbidden"
    assert err["message"].startswith("LM Studio refused this request (403).")
    assert "token" not in err["message"].lower() and len(err["message"]) < 700


async def test_upstream_403_secrets_never_leak(caplog):
    bound_token("lmstudio.test:1234")
    leak = {"error": {"message": f"bad Bearer {TOKEN} and sk-lm-abc123:xyz and {KEY} " + "x" * 2000,
                      "param": f"sk-lm-param999 {TOKEN}"}}
    fake = forbidden_fake(httpx.Response(403, json=leak))
    proxy, _ = make_proxy(fake)
    with caplog.at_level("DEBUG"):
        async with asgi_client(proxy) as c:
            r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    err = r.json()["error"]
    assert err["code"] == "lmstudio_forbidden" and fake.requests[0]["headers"]["authorization"] == f"Bearer {TOKEN}"
    for secret in (TOKEN, KEY, "abc123", "xyz", "sk-lm-param999", "Bearer " + TOKEN):
        assert secret not in r.text and secret not in caplog.text
    assert len(err["message"]) < 700


async def test_upstream_403_encoded_secret_and_bearer_with_colon_redacted():
    leak = {"error": {"message": "x sk-lm-aaa%3Abbbsecret and Bearer ccc:ddd-secret"}}
    proxy, _ = make_proxy(forbidden_fake(httpx.Response(403, json=leak)))
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    for part in ("aaa", "bbbsecret", "ccc", "ddd-secret"):
        assert part not in r.text


async def test_upstream_403_oversized_body_is_bounded():
    body = b'{"error": {"message": "' + b"a" * 20000 + b'"}}'
    proxy, _ = make_proxy(forbidden_fake(httpx.Response(403, content=body)))
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers=AUTH, json=chat())
    err = r.json()["error"]
    assert err["code"] == "lmstudio_forbidden" and len(err["message"]) < 700


async def test_upstream_403_stalled_body_is_bounded_by_read_sec(monkeypatch):
    monkeypatch.setattr(lm_proxy, "READ_SEC", 0.2)

    class Stall(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield b'{"error": {"message": "partial'
            await asyncio.Event().wait()

    proxy, _ = make_proxy(forbidden_fake(httpx.Response(403, stream=Stall())))
    async with asgi_client(proxy) as c:
        r = await asyncio.wait_for(c.post("/v1/chat/completions", headers=AUTH, json=chat()), 5)
    assert r.status_code == 502 and r.json()["error"]["code"] == "lmstudio_forbidden"


async def test_a_new_arrival_does_not_jump_the_queue_and_shutdown_fails_the_waiters():
    fake = FakeLmStudio()
    fake.hold = asyncio.Event()
    proxy, _ = make_proxy(fake, limits=ProxyLimits(max_concurrent=2, queue_sec=30))
    proxy._warm.add("qwen3.8-4b")     # a cold model goes one request at a time
    async with asgi_client(proxy) as c:
        t = [asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat())) for _ in range(2)]
        await _until(lambda: proxy.active == 2)
        w = asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat()))
        await _until(lambda: len(proxy._waiters) == 1)
        proxy.active = 1                                    # a slot is free but a waiter is ahead: queue, don't jump
        late = asyncio.create_task(c.post("/v1/chat/completions", headers=AUTH, json=chat()))
        await _until(lambda: len(proxy._waiters) == 2)
        proxy.active = 2
        await proxy.aclose()                                # shutdown: both waiters get 429 busy
        assert [(await x).status_code for x in (w, late)] == [429, 429] and not proxy._waiters
        fake.hold.set()
        await asyncio.gather(*t, return_exceptions=True)
