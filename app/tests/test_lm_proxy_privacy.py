"""P10 MP: the proxy never logs (at any level) or exposes a prompt, a completion, tool arguments, the proxy key, the
LM Studio token, a query string or LM Studio's error text. The ring holds counts and model ids only; the state
never carries the key or the token. Unique markers in every one of those places, caplog at DEBUG."""
import json
import logging

import pytest

from lmstudio_fakes import FakeLmStudio, FakeStream, asgi_client, chat_chunks, make_proxy, serve
from whisper_app import lmstudio
from whisper_app.lm_proxy import LmProxyManager, ProxyLimits, key_hash
from whisper_app.wyoming_listeners import NetConfig

import httpx

PROMPT = "PROMPT-MARKER-7f3a"
COMPLETION = "COMPLETION-MARKER-91bd"
TOOL_ARGS = '{"entity":"TOOLARG-MARKER-c0de"}'
PROXY_KEY = "lmp_PROXYKEY-MARKER-5e5e5e5e5e5e5e5e5e5e5e5e5e5e5e"
LM_TOKEN = "LMTOKEN-MARKER-a11ce"
QUERY = "QUERY-MARKER-b0b"
UPSTREAM_TEXT = "secret-upstream-text"
MARKERS = (PROMPT, COMPLETION, "TOOLARG-MARKER-c0de", PROXY_KEY, LM_TOKEN, QUERY, UPSTREAM_TEXT)


def all_log_text(caplog, *, own_client: bool = False) -> str:
    """Every record's text. `own_client=False` leaves out the test's own httpx/httpcore client (it calls the proxy
    with the markers in its URL); the proxy's upstream client is checked separately (`no_upstream_http_logs`)."""
    parts = []
    for r in caplog.records:
        if not own_client and r.name.split(".")[0] in ("httpx", "httpcore"):
            continue
        parts.append(r.getMessage())
        if r.exc_info:
            parts.append(logging.Formatter().formatException(r.exc_info))
        if r.exc_text:
            parts.append(r.exc_text)
    return "\n".join(parts)


@pytest.fixture(autouse=True)
def debug_logs(caplog):
    caplog.set_level(logging.DEBUG)


def token_for_lmstudio_test():
    lmstudio.set_token_source(lambda url: LM_TOKEN if lmstudio.netloc(url) == "lmstudio.test:1234" else None)


async def test_nothing_sensitive_in_logs_ring_or_errors(caplog):
    token_for_lmstudio_test()
    fake = FakeLmStudio()
    fake.stream_factory = lambda path, body: FakeStream(chat_chunks(text=COMPLETION, tool_args=TOOL_ARGS))
    proxy, cfg = make_proxy(fake)
    cfg.key_hash = key_hash(PROXY_KEY)
    auth = {"Authorization": f"Bearer {PROXY_KEY}"}
    msgs = [{"role": "user", "content": PROMPT}]
    tools = [{"type": "function", "function": {"name": "HassTurnOn", "parameters": {"description": TOOL_ARGS}}},
             {"type": "mcp", "server_url": f"http://{PROMPT}.example"}]
    async with serve(proxy) as port, httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}") as c:
        r = await c.post(f"/v1/chat/completions?k={QUERY}", headers=auth,
                         json={"model": "qwen3.8-4b", "stream": True, "messages": msgs, "tools": tools})
        assert COMPLETION.encode() in r.content and r.headers["x-proxy-mcp-removed"] == "1"
        await c.post("/v1/responses", headers=auth, json={"model": "m", "input": PROMPT, "stream": True})
        await c.post("/v1/messages", headers={"x-api-key": PROXY_KEY}, json={"model": "m", "messages": msgs})
        await c.get(f"/v1/models/{QUERY}?x={QUERY}", headers=auth)
        await c.get(f"/api/v1/chat?{QUERY}", headers=auth)                                   # blocked
        await c.get("/v1/models", headers={"Authorization": f"Bearer {PROXY_KEY}x"})        # 401
        await c.post("/v1/chat/completions", headers={**auth, "content-type": "application/json"},
                     content=f'{{"bad json {PROMPT}'.encode())                              # 400
        fake.require_token = "something-else"                                               # upstream 401
        r = await c.post("/v1/chat/completions", headers=auth, json={"model": "m", "messages": msgs})
        assert r.status_code == 502 and UPSTREAM_TEXT not in r.text and LM_TOKEN not in r.text
        fake.require_token = None
        fake.mode = "500"
        await c.post("/v1/chat/completions", headers=auth, json={"model": "m", "messages": msgs})
        fake.mode = None
        fake.stream_factory = lambda path, body: FakeStream([b"data: " + COMPLETION.encode()], break_after=1)
        with pytest.raises(httpx.RemoteProtocolError):                                     # aborted mid-answer
            await c.post("/v1/chat/completions", headers=auth, json={"model": "m", "stream": True, "messages": msgs})
    # the token really went upstream (so the test would see a leak) — and the proxy key never did
    assert any(r["headers"].get("authorization") == f"Bearer {LM_TOKEN}" for r in fake.requests)
    assert all(PROXY_KEY not in json.dumps(r["headers"]) for r in fake.requests)
    text = all_log_text(caplog)
    assert "lmproxy req=" in text                                  # the per-request line exists
    # the proxy's own upstream client logs nothing (httpx would log every URL at INFO, httpcore headers at DEBUG)
    assert "lmstudio.test" not in all_log_text(caplog, own_client=True)
    for marker in MARKERS:
        assert marker not in text, marker
    ring = json.dumps(proxy.recent())
    for marker in MARKERS:
        assert marker not in ring, marker
    assert all(set(e) == {"at", "peer", "route", "method", "model", "model_from", "stream", "status", "outcome",
                          "first_byte_ms", "duration_ms", "bytes_in", "bytes_out", "mcp_removed"}
               for e in proxy.recent())
    assert "/v1" not in ring                                       # never a path


async def test_one_info_line_per_request(caplog):
    fake = FakeLmStudio()
    proxy, cfg = make_proxy(fake)
    cfg.key_hash = key_hash(PROXY_KEY)
    async with asgi_client(proxy) as c:
        await c.get("/v1/models", headers={"Authorization": f"Bearer {PROXY_KEY}"})
    lines = [r for r in caplog.records if r.name == "whisper_app.lmproxy" and r.getMessage().startswith("lmproxy req=")]
    assert len(lines) == 1 and lines[0].levelno == logging.INFO
    msg = lines[0].getMessage()
    for field in ("peer=", "route=models", "model=", "stream=", "status=200", "outcome=ok", "in=", "out=",
                  "mcp_removed=", "first_byte_ms=", "ms="):
        assert field in msg


async def test_denied_and_unauthorized_logs_are_rate_limited(caplog):
    proxy, cfg = make_proxy(FakeLmStudio())
    async with asgi_client(proxy, peer="192.168.1.60") as c:
        for _ in range(5):
            await c.get("/v1/models")
    async with asgi_client(proxy) as c:
        for _ in range(5):
            await c.get("/v1/models", headers={"Authorization": "Bearer nope"})
    text = all_log_text(caplog)
    assert text.count("lmproxy deny peer=192.168.1.60") == 1 and text.count("lmproxy unauthorized") == 1
    assert proxy.counters["denied"] == 5 and proxy.counters["unauthorized"] == 5 and proxy.recent() == []


class FakeTextModels:
    def __init__(self, base="http://lmstudio.test:1234/v1"):
        self.base = base

    def lmstudio_base_url(self):
        return self.base

    def lmstudio_token(self):
        return LM_TOKEN

    def token_for(self, url):
        return LM_TOKEN if lmstudio.netloc(url) == "lmstudio.test:1234" else None

    def config(self):
        return {"source": "lmstudio"}


async def test_state_never_carries_the_key_or_the_token(caplog):
    store = {}
    m = LmProxyManager(read_setting=lambda k, d=None: store.get(k, d), write_setting=store.__setitem__,
                       net=NetConfig(), limits=ProxyLimits(port=0), text_models=FakeTextModels(),
                       transport=FakeLmStudio().transport)
    key = await m.update({"enabled": True})
    rotated = (await m.rotate_key())["key"]
    st = json.dumps(m.state())
    assert key not in st and rotated not in st and LM_TOKEN not in st
    assert key not in json.dumps(store) and rotated not in json.dumps(store)   # only the hash + last 4
    assert store["lm_proxy_key_hash"] == key_hash(rotated) and store["lm_proxy_key_hint"] == rotated[-4:]
    text = all_log_text(caplog)
    assert key not in text and rotated not in text and LM_TOKEN not in text


async def test_the_httpx_quieting_is_scoped_to_the_proxy(caplog):
    """The app's other httpx clients keep their INFO request lines; only the proxy's upstream calls are quiet."""
    other = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200)))
    async with other:
        await other.get("http://elsewhere.test/ok")
    assert "elsewhere.test" in all_log_text(caplog, own_client=True)
