"""P10 MP — independent QA (qa-engineer, 2026-10-30). Regressions for defects found in the live isolated run plus
edge probes. A fake LM Studio only (httpx.MockTransport); no real LM Studio, no real token or key.

QA-MP-1: the proxy's shared upstream httpx client keeps a cookie jar, so a `Set-Cookie` from LM Studio (or a
         gateway in front of it) is replayed on every later upstream request, whoever the caller is. The contract
         says cookies are dropped and headers are built from scratch.
QA-MP-2: a body with a lone surrogate escape (valid JSON text) is a 500 proxy_error instead of a 4xx.
QA-MP-3: NaN/Infinity in a body are accepted (Python json) and forwarded as non-JSON tokens.
QA-MP-4: (info) a Base URL with user:pass@ becomes Basic auth upstream, replacing the token/local-key header.

All four fixed in the MP fix round (2026-10-30); the xfail markers are gone, so these are plain regressions now.
"""
import json

import pytest

from lmstudio_fakes import AUTH, FakeLmStudio, asgi_client, make_proxy


# ---------------------------------------------------------------- QA-MP-1: cookie jar
async def test_upstream_set_cookie_is_never_replayed_to_lm_studio():
    fake = FakeLmStudio()                      # its /v1/models answer carries `set-cookie: s=1`
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 200
        assert (await c.get("/v1/models", headers=AUTH)).status_code == 200
        r = await c.post("/v1/chat/completions", headers=AUTH,
                         json={"model": "qwen3.8-4b", "messages": [{"role": "user", "content": "hi"}]})
        assert r.status_code == 200
    await proxy.aclose()
    sent = [{k.lower() for k in req["headers"]} for req in fake.requests]
    assert all("cookie" not in names for names in sent), [("cookie" in n) for n in sent]


async def test_caller_cookie_never_reaches_lm_studio():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        await c.get("/v1/models", headers={**AUTH, "Cookie": "session=caller-secret"})
    await proxy.aclose()
    assert "cookie" not in {k.lower() for k in fake.requests[0]["headers"]}


# ---------------------------------------------------------------- body edge probes
async def test_lone_surrogate_in_body_is_a_client_error_not_a_500():
    """`"\\ud800"` is valid JSON text that Python decodes to a lone surrogate; re-encoding it as UTF-8 must not
    become a 500 proxy_error (and must never reach LM Studio)."""
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    raw = b'{"model": "qwen3.8-4b", "messages": [{"role": "user", "content": "\\ud800"}]}'
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers={**AUTH, "content-type": "application/json"}, content=raw)
    await proxy.aclose()
    assert r.status_code < 500, (r.status_code, r.text[:200])
    assert fake.requests == [] or r.status_code == 200


async def test_nan_body_is_not_forwarded_as_invalid_json():
    """Python's json accepts NaN/Infinity; whatever the proxy does, what it sends upstream must be strict JSON."""
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    raw = b'{"model": "qwen3.8-4b", "temperature": NaN, "messages": []}'
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/chat/completions", headers={**AUTH, "content-type": "application/json"}, content=raw)
    await proxy.aclose()
    if fake.requests:
        upstream = fake.requests[0]["raw"].decode()
        json.loads(upstream, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))   # strict
    else:
        assert r.status_code == 400


# ---------------------------------------------------------------- MCP strip edge probes
async def test_mcp_type_case_variants_are_stripped():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    body = {"model": "qwen3.8-4b", "input": "x",
            "tools": [{"type": "MCP", "server_url": "http://a"}, {"type": "Mcp_server", "server_url": "http://b"},
                      {"type": "function", "name": "f"}]}
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/responses", headers=AUTH, json=body)
    await proxy.aclose()
    assert r.headers.get("x-proxy-mcp-removed") == "2"
    assert [t["type"] for t in fake.requests[0]["body"]["tools"]] == ["function"]


# ---------------------------------------------------------------- Base URL with credentials
async def test_base_url_userinfo_does_not_replace_the_lm_studio_auth_header():
    """A Base URL typed as http://user:pass@host:1234/v1: the proxy must not send the userinfo as Basic auth in place
    of the LM Studio key/token header (and never logs it)."""
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, base="http://user:secret-pass@lmstudio.test:1234/v1")
    async with asgi_client(proxy) as c:
        await c.get("/v1/models", headers=AUTH)
    await proxy.aclose()
    if fake.requests:
        auth = fake.requests[0]["headers"].get("authorization", "")
        assert not auth.lower().startswith("basic "), "userinfo became Basic auth upstream"
