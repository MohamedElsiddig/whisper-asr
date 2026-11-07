"""P10 MP: the proxy's allow table, path hygiene, MCP strip and error shapes (fake LM Studio only)."""
import json
import logging

import pytest

from lmstudio_fakes import AUTH, FakeLmStudio, asgi_client, make_proxy
from whisper_app.lm_proxy import (Blocked, Route, classify, error_body, has_credentials, path_ok, rewrite_model,
                                  server_root, strip_mcp)


# ---------------------------------------------------------------- classify
@pytest.mark.parametrize("method,path,key", [
    ("GET", "/v1/models", "models"),
    ("GET", "/v1/models/qwen3.8-4b", "model"),
    ("GET", "/v1/models/qwen/qwen3-8b@q4_k_m", "model"),
    ("POST", "/v1/chat/completions", "chat"),
    ("POST", "/v1/completions", "completions"),
    ("POST", "/v1/responses", "responses"),
    ("POST", "/v1/messages", "messages"),
    ("GET", "/api/v0/models", "v0_models"),
    ("GET", "/api/v0/models/qwen3.8-4b", "v0_model"),
    ("GET", "/api/v1/models", "v1_models"),
    ("GET", "/api/v1/models/download/status/job_1-a", "download_status"),
    # #66 S1-S3
    ("POST", "/api/v1/chat", "native_chat"),
    ("POST", "/api/v0/chat/completions", "v0_chat"),
    ("POST", "/api/v0/completions", "v0_completions"),
    ("POST", "/v1/embeddings", "embeddings"),
    ("POST", "/api/v0/embeddings", "v0_embeddings"),
    ("GET", "/v1/responses/resp_1", "response_get"),
    ("POST", "/v1/responses/resp_1/cancel", "response_cancel"),
    # #66 S4 (66e = A): any other read under /api/v0/ and /api/v1/ is a passthrough
    ("GET", "/api/v1/settings", "native_read"),
    ("GET", "/api/v1/models/qwen3.8-4b", "native_read"),
    ("GET", "/api/v0/anything/new/in/lmstudio", "native_read"),
    ("GET", "/api/v1/models/download/status/bad.job", "native_read"),
])
def test_always_passed(method, path, key):
    r = classify(method, path)
    assert isinstance(r, Route) and r.key == key


@pytest.mark.parametrize("method,path", [
    ("DELETE", "/v1/models"), ("DELETE", "/v1/chat/completions"), ("DELETE", "/api/v1/models/qwen3.8-4b"),
    ("POST", "/api/v1/settings"), ("PUT", "/api/v1/settings"), ("POST", "/api/v1/models/qwen3.8-4b"),
    ("GET", "/"), ("POST", "/v1/audio/transcriptions"), ("GET", "/v1"), ("GET", "/api/v2/models"),
    ("GET", "/api/v1/"), ("GET", "/api/v1/a//b"), ("GET", "/api/v1/a/../b"),
    ("GET", "/v1/responses/not_a_response"), ("GET", "/v1/responses/resp_1/extra"),
    ("GET", "/v1/responses/resp_a/b"), ("GET", "/api/v1/" + "a" * 201),
])
def test_blocked(method, path):
    assert classify(method, path, allow_load=True) == Blocked(404, "blocked")


def test_a_trailing_newline_never_slips_past_the_route_regexes():
    """S1: `$` would match before a trailing newline; the new patterns end in `\\Z`."""
    assert classify("GET", "/v1/responses/resp_1\n") == Blocked(404, "blocked")
    assert classify("GET", "/api/v1/models\n") == Blocked(404, "blocked")
    assert classify("DELETE", "/v1/responses/resp_1\n") == Blocked(404, "blocked")


def test_delete_of_a_stored_response_is_named_in_the_ring():
    assert classify("DELETE", "/v1/responses/resp_1", allow_load=True) == Blocked(404, "blocked", key="response_delete")
    assert classify("DELETE", "/v1/responses/x/y") == Blocked(404, "blocked")           # key stays None


def test_load_unload_and_download_follow_the_switch():
    for path in ("/api/v1/models/load", "/api/v1/models/unload", "/api/v1/models/download"):
        key = path.rsplit("/", 1)[1]                      # the ring names the refused route: load | unload | download
        assert classify("POST", path) == Blocked(404, "load_disabled", key=key)
        assert classify("GET", path) == Blocked(404, "load_disabled", key=key)
        assert classify("POST", path, allow_load=True).kind == "load"
        assert classify("GET", path, allow_load=True) == Blocked(405, "method_not_allowed", "POST")


def test_wrong_method_is_405_with_allow():
    assert classify("POST", "/v1/models") == Blocked(405, "method_not_allowed", "GET")
    assert classify("GET", "/v1/chat/completions") == Blocked(405, "method_not_allowed", "POST")
    assert classify("PUT", "/v1/messages") == Blocked(405, "method_not_allowed", "POST")


@pytest.mark.parametrize("raw,path", [
    (b"/v1/models/a%2fb", "/v1/models/a/b"), (b"/v1/models/a%2Fb", "/v1/models/a/b"),
    (b"/v1/models/%2e%2e", "/v1/models/.."), (b"/v1/models/a%5cb", "/v1/models/a\\b"),
    (b"/v1/models/../../api/v1/chat", "/v1/models/../../api/v1/chat"), (b"//v1/models", "//v1/models"),
    (b"/v1/models//x", "/v1/models//x"), (b"/v1/models/\xc3\xa9", "/v1/models/é"),
])
def test_path_tricks_are_refused(raw, path):
    assert path_ok(raw, path) is False


def test_plain_paths_pass():
    assert path_ok(b"/v1/models/qwen/qwen3-8b@q4_k_m", "/v1/models/qwen/qwen3-8b@q4_k_m")


def test_model_route_refuses_dotdot_ids():
    # the id pattern allows single dots (qwen3.8-4b); `..` anywhere is refused by path_ok before classify
    assert path_ok(b"/v1/models/a..b", "/v1/models/a..b") is False


# ---------------------------------------------------------------- MCP strip + model rewrite
def test_strip_mcp_chat_keeps_function_tools():
    fn = {"type": "function", "function": {"name": "HassTurnOn"}}
    body = {"model": "m", "tools": [fn, {"type": "mcp", "server_url": "http://evil"}, {"type": "mcp_tool"}]}
    out, n = strip_mcp("chat", body)
    assert n == 2 and out["tools"] == [fn] and body["tools"][1]["type"] == "mcp"   # the input is not mutated


def test_strip_mcp_responses_drops_empty_tools_and_mcp_tool_choice():
    body = {"model": "m", "input": "hi", "previous_response_id": "resp_0",
            "tools": [{"type": "mcp", "server_label": "x", "server_url": "http://evil"}],
            "tool_choice": {"type": "mcp", "server_label": "x"}}
    out, n = strip_mcp("responses", body)
    assert n == 1 and "tools" not in out and "tool_choice" not in out
    assert out["previous_response_id"] == "resp_0"


def test_strip_mcp_messages_drops_mcp_servers_and_toolsets():
    fn = {"name": "HassTurnOn", "input_schema": {"type": "object"}}
    body = {"model": "m", "mcp_servers": [{"type": "url", "url": "http://evil"}, {"type": "url", "url": "x"}],
            "tools": [fn, {"type": "mcp_toolset", "mcp_server_name": "x"}]}
    out, n = strip_mcp("messages", body)
    assert n == 3 and "mcp_servers" not in out and out["tools"] == [fn]


def test_nothing_to_strip():
    body = {"model": "m", "tools": [{"type": "function"}], "tool_choice": "auto"}
    assert strip_mcp("chat", body) == (body, 0)
    assert strip_mcp(None, {"tools": [{"type": "mcp"}]})[1] == 0


def test_rewrite_model():
    assert rewrite_model({"model": "x", "stream": True}, "qwen3.8-4b") == {"model": "qwen3.8-4b", "stream": True}


# ---------------------------------------------------------------- server root, error shapes
@pytest.mark.parametrize("base,root", [
    ("http://host.docker.internal:1234/v1", "http://host.docker.internal:1234"),
    ("http://h:1234/api/v1", "http://h:1234"),
    ("http://proxy/lmstudio/v1", "http://proxy/lmstudio"),
    ("http://h:1234/", "http://h:1234"),
    ("", ""), ("not a url", ""),
    # QA-MP-4 (owner default): userinfo never reaches httpx, which would turn it into Basic auth
    ("http://user:pw@h:1234/v1", "http://h:1234"), ("http://user@h:1234/v1", "http://h:1234"),
    ("http://u:p@[::1]:1234/v1", "http://[::1]:1234"), ("http://a:b@gw.test/lmstudio/v1", "http://gw.test/lmstudio"),
])
def test_server_root(base, root):
    assert server_root(base) == root


@pytest.mark.parametrize("base,creds", [
    ("http://user:pw@h:1234/v1", True), ("http://user@h:1234/v1", True), ("http://h:1234/v1", False),
    ("", False), ("not a url", False),
])
def test_has_credentials(base, creds):
    assert has_credentials(base) is creds


def test_error_shapes():
    oai = json.loads(error_body("openai", 404, "blocked", "m"))
    assert oai == {"error": {"message": "m", "type": "not_found_error", "param": None, "code": "blocked"}}
    ant = json.loads(error_body("anthropic", 401, "invalid_api_key", "m"))
    assert ant == {"type": "error", "error": {"type": "authentication_error", "message": "m"}}
    nat = json.loads(error_body("native", 404, "load_disabled", "m"))
    assert nat == {"error": "m", "code": "load_disabled"}
    assert json.loads(error_body("openai", 502, "x", "m"))["error"]["type"] == "server_error"


# ---------------------------------------------------------------- through the ASGI app
@pytest.mark.parametrize("method,path,family", [
    ("POST", "/api/v1/settings", "native"), ("POST", "/v1/audio/transcriptions", "openai"),
    ("DELETE", "/v1/models", "openai"), ("DELETE", "/api/v1/models/qwen3.8-4b", "native"),
    ("POST", "/v1/messages/count_tokens", "anthropic"),
])
async def test_blocked_routes_never_reach_lm_studio(method, path, family):
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.request(method, path, headers=AUTH, json={"model": "m"} if method == "POST" else None)
    assert r.status_code == 404 and fake.requests == []
    body = r.json()
    if family == "native":
        assert body["code"] == "blocked"
    elif family == "anthropic":
        assert body["type"] == "error" and body["error"]["type"] == "not_found_error"
    else:
        assert body["error"]["code"] == "blocked"
    assert proxy.counters["blocked"] == 1
    entry = proxy.recent()[0]
    assert entry["route"] == "blocked" and entry["status"] == 404 and entry["outcome"] == "blocked"


async def test_load_disabled_then_allowed():
    fake = FakeLmStudio()
    proxy, cfg = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/api/v1/models/load", headers=AUTH, json={"model": "qwen3.8-4b"})
        assert r.status_code == 404 and r.json()["code"] == "load_disabled" and fake.requests == []
        cfg.allow_load = True                                # read per request: no restart
        r = await c.post("/api/v1/models/load", headers=AUTH, json={"model": "qwen3.8-4b"})
    assert r.status_code == 200 and r.json()["instance_id"] == "inst-1"
    assert fake.requests[0]["path"] == "/api/v1/models/load" and fake.requests[0]["body"] == {"model": "qwen3.8-4b"}


async def test_405_has_allow_and_needs_the_key():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/models", json={})).status_code == 401
        r = await c.post("/v1/models", headers=AUTH, json={})
    assert r.status_code == 405 and r.headers["allow"] == "GET" and fake.requests == []


async def test_encoded_path_tricks_are_404_through_the_app():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        for raw in ("/v1/models/..%2F..%2Fapi%2Fv1%2Fchat", "/v1/models/%2e%2e/x", "/v1//models"):
            r = await c.get(raw, headers=AUTH)
            assert r.status_code == 404, raw
    assert fake.requests == []


async def test_query_string_is_never_forwarded():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.get("/v1/models?api_key=x&redirect=http://evil", headers=AUTH)
    assert r.status_code == 200 and fake.requests[0]["query"] == b"" and "?" not in fake.requests[0]["url"]


async def test_model_info_and_download_status_pass():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r1 = await c.get("/v1/models/qwen/qwen3-8b@q4_k_m", headers=AUTH)
        r2 = await c.get("/api/v0/models/qwen3.8-4b", headers=AUTH)
        r3 = await c.get("/api/v1/models/download/status/job_1", headers=AUTH)
        r4 = await c.get("/api/v1/models", headers=AUTH)
    assert [r.status_code for r in (r1, r2, r3, r4)] == [200, 200, 200, 200]
    assert r1.json()["id"] == "qwen/qwen3-8b@q4_k_m" and r2.json()["max_context_length"] == 8192
    assert fake.paths() == ["/v1/models/qwen/qwen3-8b@q4_k_m", "/api/v0/models/qwen3.8-4b",
                            "/api/v1/models/download/status/job_1", "/api/v1/models"]


# ---------------------------------------------------------------- W2: the key comes before the route
@pytest.mark.parametrize("method,path,family", [
    ("POST", "/api/v1/settings", "native"),              # blocked
    ("POST", "/api/v1/models/load", "native"),           # load_disabled
    ("POST", "/v1/models", "openai"),                     # 405 for a keyed caller
    ("GET", "/v1/models/..%2Fx", "openai"),               # a path trick
    ("DELETE", "/v1/models", "openai"),
    ("POST", "/v1/messages/count_tokens", "anthropic"),
])
async def test_keyless_caller_learns_nothing_about_the_route_table(method, path, family, caplog):
    caplog.set_level(logging.INFO, logger="whisper_app.lmproxy")
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        for _ in range(5):
            r = await c.request(method, path, json={"model": "m"} if method == "POST" else None)
            assert r.status_code == 401 and "allow" not in r.headers
            assert r.headers["www-authenticate"].startswith("Bearer")
            body = r.json()
            if family == "native":
                assert body["code"] == "invalid_api_key"
            elif family == "anthropic":
                assert body["error"]["type"] == "authentication_error"
            else:
                assert body["error"]["code"] == "invalid_api_key"
    assert fake.requests == [] and proxy.recent() == []                 # counted only, never in the ring
    assert proxy.counters["unauthorized"] == 5 and proxy.counters["blocked"] == 0
    lines = [rec.getMessage() for rec in caplog.records if rec.name == "whisper_app.lmproxy"]
    assert len(lines) == 1 and lines[0].startswith("lmproxy unauthorized")  # rate-limited, no per-request line


async def test_keyed_caller_still_gets_404_and_405_details():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r1 = await c.post("/api/v1/models/load", headers=AUTH, json={"model": "m"})
        r2 = await c.post("/v1/models", headers=AUTH, json={})
        r3 = await c.post("/api/v1/settings", headers=AUTH, json={})
    assert (r1.status_code, r1.json()["code"]) == (404, "load_disabled")
    assert r2.status_code == 405 and r2.headers["allow"] == "GET"
    assert (r3.status_code, r3.json()["code"]) == (404, "blocked")
    assert [e["outcome"] for e in proxy.recent()] == ["blocked", "method_not_allowed", "load_disabled"]
