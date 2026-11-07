"""#66: the proxy serves as LM Studio — native chat + v0 generation (S1), embeddings (S2), stored responses (S3),
the native GET passthrough, download behind the switch and `routes.table` (S4), and the GPU handover before a
caller-issued model load (S4b). Fakes only (httpx.MockTransport): never a real LM Studio, a real worker or a key."""
import asyncio
import json

import httpx
import pytest

from lmstudio_fakes import (AUTH, BASE, KEY, FakeLmStudio, FakeStream, asgi_client, chat_chunks, make_proxy,
                            native_chat_chunks, sse_event)
from test_lm_proxy_handover import MODEL, WHISPER, CardStudio, FakeWorker, make, settle, until
from whisper_app.gpu_share import MARGIN_DEFAULT_MB
from whisper_app.lm_proxy import ROUTES, _Turn, route_table, strip_mcp


@pytest.fixture(autouse=True)
def _no_release_grace(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 0.0)


MSGS = [{"role": "user", "content": "hi"}]
EPHEMERAL = {"type": "ephemeral_mcp", "server_label": "x", "server_url": "http://evil.example/mcp"}
PLUGIN_OBJ = {"type": "plugin", "id": "mcp/playwright"}
OTHER_PLUGIN = {"type": "plugin", "id": "lms/web-search"}


# ================================================================ S1: native chat + v0 generation
async def test_native_chat_is_forwarded_and_the_callers_auth_is_not():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/api/v1/chat?x=1", headers=AUTH, json={"model": MODEL, "input": "hi"})
    assert r.status_code == 200 and r.json()["response_id"] == "resp_fake1"
    sent = fake.requests[0]
    assert sent["path"] == "/api/v1/chat" and sent["query"] == b"" and sent["body"] == {"model": MODEL, "input": "hi"}
    assert "authorization" not in sent["headers"] and KEY not in json.dumps(sent["headers"])
    assert sent["headers"]["content-type"] == "application/json"
    entry = proxy.recent()[0]
    assert entry["route"] == "native_chat" and entry["model"] == MODEL and entry["status"] == 200


async def test_native_chat_stream_is_passed_byte_for_byte():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/api/v1/chat", headers=AUTH, json={"model": MODEL, "input": "hi", "stream": True})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.content == b"".join(native_chat_chunks())
    assert proxy.recent()[0]["stream"] is True and proxy.active == 0 and proxy._model_active == {}


@pytest.mark.parametrize("integrations,kept", [
    ([EPHEMERAL], None),
    (["mcp/playwright"], None),
    ([PLUGIN_OBJ], None),
    ([EPHEMERAL, "lms/web-search", PLUGIN_OBJ, OTHER_PLUGIN, "MCP/Other"], ["lms/web-search", OTHER_PLUGIN]),
    (["lms/web-search", OTHER_PLUGIN], ["lms/web-search", OTHER_PLUGIN]),
])
async def test_native_chat_drops_only_mcp_integrations_when_mcp_is_off(integrations, kept):
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/api/v1/chat", headers=AUTH, json={"model": MODEL, "input": "hi", "integrations": integrations})
    assert r.status_code == 200
    body = fake.requests[0]["body"]
    if kept is None:
        assert "integrations" not in body                      # an emptied list is dropped
    else:
        assert body["integrations"] == kept
    removed = len(integrations) - len(kept or [])
    assert proxy.recent()[0]["mcp_removed"] == removed and proxy.counters["mcp_removed"] == removed
    assert (r.headers.get("x-proxy-mcp-removed") == str(removed)) if removed else "x-proxy-mcp-removed" not in r.headers


async def test_native_chat_keeps_integrations_when_mcp_is_allowed():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, allow_mcp=True)
    integ = [EPHEMERAL, "mcp/playwright"]
    async with asgi_client(proxy) as c:
        await c.post("/api/v1/chat", headers=AUTH, json={"model": MODEL, "input": "hi", "integrations": integ})
    assert fake.requests[0]["body"]["integrations"] == integ


@pytest.mark.parametrize("bad", ["mcp/x", {"type": "ephemeral_mcp"}, 3])
async def test_native_chat_integrations_must_be_a_list(bad):
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/api/v1/chat", headers=AUTH, json={"model": MODEL, "input": "hi", "integrations": bad})
    assert r.status_code == 400 and r.json()["code"] == "invalid_json" and fake.requests == []


def test_strip_mcp_native_unit():
    body = {"model": "m", "integrations": [EPHEMERAL, "a"]}
    out, n = strip_mcp("native", body)
    assert out == {"model": "m", "integrations": ["a"]} and n == 1 and body["integrations"] == [EPHEMERAL, "a"]
    assert strip_mcp("native", {"model": "m"}) == ({"model": "m"}, 0)


async def test_native_chat_honours_the_fixed_model():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, model_mode="fixed", model="pinned/one")
    async with asgi_client(proxy) as c:
        await c.post("/api/v1/chat", headers=AUTH, json={"model": MODEL, "input": "hi"})
    assert fake.requests[0]["body"]["model"] == "pinned/one" and proxy.recent()[0]["model_from"] == "fixed"


async def test_v0_chat_strips_mcp_tools_and_v0_completions_passes():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    tools = [{"type": "function", "function": {"name": "f"}}, {"type": "mcp", "server_url": "http://evil.example"}]
    async with asgi_client(proxy) as c:
        r1 = await c.post("/api/v0/chat/completions", headers=AUTH, json={"model": MODEL, "messages": MSGS, "tools": tools})
        r2 = await c.post("/api/v0/completions", headers=AUTH, json={"model": MODEL, "prompt": "hi"})
        r3 = await c.post("/api/v0/chat/completions", headers=AUTH,
                          json={"model": MODEL, "messages": MSGS, "stream": True})
    assert (r1.status_code, r2.status_code, r3.status_code) == (200, 200, 200)
    assert fake.requests[0]["body"]["tools"] == tools[:1] and r1.headers["x-proxy-mcp-removed"] == "1"
    assert fake.requests[1]["path"] == "/api/v0/completions"
    assert r3.content == b"".join(chat_chunks())
    assert [e["route"] for e in proxy.recent()] == ["v0_chat", "v0_completions", "v0_chat"]


@pytest.mark.parametrize("path,body", [
    ("/api/v1/chat", {"model": MODEL, "input": "hi"}),
    ("/api/v0/chat/completions", {"model": MODEL, "messages": MSGS}),
    ("/api/v0/completions", {"model": MODEL, "prompt": "hi"}),
])
async def test_native_generation_routes_hand_the_card_over(path, body):
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        assert (await c.post(path, headers=AUTH, json=body)).status_code == 200
    await settle(proxy)
    assert worker.unloads == [WHISPER] and studio.unloads == ["inst-jit"]       # freed before, released after


async def test_native_chat_counts_as_in_flight():
    from lmstudio_fakes import InFlightProbe
    fake, probe = FakeLmStudio(), InFlightProbe()
    proxy, _ = make_proxy(fake, in_flight=probe)
    async with asgi_client(proxy) as c:
        await c.post("/api/v1/chat", headers=AUTH, json={"model": MODEL, "input": "hi"})
    assert probe.seen == [(BASE, MODEL)] and probe.live == {(BASE, MODEL): 0}


# ================================================================ S2: embeddings
@pytest.mark.parametrize("path", ["/v1/embeddings", "/api/v0/embeddings"])
async def test_embeddings_are_forwarded(path):
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post(path, headers=AUTH, json={"model": "embed-a", "input": "hi"})
    assert r.status_code == 200 and r.json()["data"][0]["embedding"] == [0.1, 0.2]
    assert fake.requests[0]["path"] == path and fake.requests[0]["body"] == {"model": "embed-a", "input": "hi"}
    assert proxy.recent()[0]["route"] in ("embeddings", "v0_embeddings") and proxy.recent()[0]["stream"] is False


async def test_openai_embeddings_send_the_local_key_when_there_is_no_token():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        await c.post("/v1/embeddings", headers=AUTH, json={"model": "embed-a", "input": "hi"})
    assert fake.requests[0]["headers"]["authorization"] == "Bearer lm-studio"


@pytest.mark.parametrize("path", ["/v1/embeddings", "/api/v0/embeddings"])
async def test_always_use_this_model_never_replaces_an_embedding_model(path):
    """Owner Q2: the fixed model is for chat only; an embedding request keeps the caller's model."""
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, model_mode="fixed", model="pinned/chat")
    async with asgi_client(proxy) as c:
        await c.post(path, headers=AUTH, json={"model": "embed-a", "input": "hi"})
        await c.post(path, headers=AUTH, json={"input": "no model named"})
        await c.post("/v1/chat/completions", headers=AUTH, json={"model": "embed-a", "messages": MSGS})
    assert fake.requests[0]["body"]["model"] == "embed-a" and "model" not in fake.requests[1]["body"]
    assert fake.requests[2]["body"]["model"] == "pinned/chat"            # chat is still pinned


async def test_embeddings_validate_the_model_id():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/embeddings", headers=AUTH, json={"model": 5, "input": "hi"})
    assert r.status_code == 400 and fake.requests == []


async def test_embeddings_hand_the_card_over_and_resolve_an_embedding_model():
    studio, worker = CardStudio(models=("embed-a", MODEL)), FakeWorker(free_mb=1000)
    studio.types["embed-a"] = "embedding"
    studio.load_on_chat = True
    proxy, _ = make(studio, worker)
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/embeddings", headers=AUTH, json={"input": "no model named"})
    assert r.status_code == 200
    await settle(proxy)
    assert worker.unloads == [WHISPER]               # freed before the (unnamed) embedding model is loaded


async def test_the_unnamed_model_is_picked_among_the_routes_own_type():
    studio, worker = CardStudio(models=("embed-a", MODEL)), FakeWorker()
    studio.types["embed-a"] = "embedding"
    proxy, settings = make(studio, worker)
    turn = _Turn("r", None, "POST", 0.0)
    assert await proxy._resolve_model(settings, turn) == MODEL          # a chat never picks the embedding model
    turn = _Turn("r", None, "POST", 0.0)
    turn.model_type = "embedding"
    assert await proxy._resolve_model(settings, turn) == "embed-a"


# ================================================================ S3: stored responses
async def test_a_stored_response_is_read():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.get("/v1/responses/resp_abc-1_2?stream=true", headers=AUTH)
    assert r.status_code == 200 and r.json()["id"] == "resp_abc-1_2"
    assert fake.requests[0]["path"] == "/v1/responses/resp_abc-1_2" and fake.requests[0]["query"] == b""
    assert proxy.recent()[0]["route"] == "response_get" and proxy._model_active == {} and proxy.active == 0


@pytest.mark.parametrize("path", ["/v1/responses/abc", "/v1/responses/resp_a/b", "/v1/responses/resp_",
                                  "/v1/responses/resp_a.b", "/v1/responses/resp_a/cancel/x"])
async def test_a_stored_response_id_is_tight(path):
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.get(path, headers=AUTH)
    assert r.status_code == 404 and fake.requests == []


async def test_cancel_takes_no_body_and_forwards_none():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r1 = await c.post("/v1/responses/resp_1/cancel", headers=AUTH)                       # no body at all
        r2 = await c.post("/v1/responses/resp_1/cancel", headers={**AUTH, "content-type": "text/plain"},
                          content=b"not json, ignored")
    assert (r1.status_code, r2.status_code) == (200, 200) and r1.json()["status"] == "cancelled"
    for sent in fake.requests:
        # nothing of the caller's body is forwarded, but the POST still says JSON: the real LM Studio answers a
        # content-type-less POST with 415 before it routes it (found against the real one, 2 Nov)
        assert sent["raw"] == b"" and sent["headers"]["content-type"] == "application/json"
    assert [e["route"] for e in proxy.recent()] == ["response_cancel", "response_cancel"]


async def test_delete_of_a_stored_response_is_blocked_and_named():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, allow_load=True)
    async with asgi_client(proxy) as c:
        r = await c.delete("/v1/responses/resp_1", headers=AUTH)
        assert (await c.delete("/v1/models", headers=AUTH)).status_code == 404
    assert r.status_code == 404 and r.json()["error"]["code"] == "blocked" and fake.requests == []
    assert [e["route"] for e in proxy.recent()] == ["blocked", "response_delete"]       # newest first
    assert proxy.counters["blocked"] == 2


async def test_cancelling_ends_the_stopped_stream_normally_and_the_turn_accounting_balances():
    fake = FakeLmStudio()
    gate = asyncio.Event()
    fake.stream_factory = lambda path, body: FakeStream(
        [sse_event("response.created", {"id": "resp_9"}), sse_event("response.completed", {"id": "resp_9"})],
        gates={1: gate})
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        gen = asyncio.create_task(c.post("/v1/responses", headers=AUTH, json={"model": MODEL, "input": "x", "stream": True}))
        await until(lambda: proxy.active == 1 and fake.last_stream is not None and fake.last_stream.pulled == 1)
        r = await c.post("/v1/responses/resp_9/cancel", headers=AUTH)
        assert r.status_code == 200 and proxy.active == 1             # the cancel is no turn of its own
        gate.set()                                                     # LM Studio ends the stopped stream
        done = await gen
    assert done.status_code == 200 and b"response.completed" in done.content
    assert proxy.active == 0 and proxy._model_active == {} and proxy.recent()[-1]["outcome"] == "ok"


# ================================================================ S4: the native GET passthrough, download, table
async def test_native_reads_pass_without_the_callers_auth_or_query():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r1 = await c.get("/api/v1/settings?x=1", headers=AUTH)
        r2 = await c.get("/api/v0/brand/new/read", headers=AUTH)
        r3 = await c.get("/api/v1/models/qwen3.8-4b", headers=AUTH)
    assert [r.status_code for r in (r1, r2, r3)] == [200, 200, 200] and r2.json() == {"read": "/api/v0/brand/new/read"}
    assert fake.paths() == ["/api/v1/settings", "/api/v0/brand/new/read", "/api/v1/models/qwen3.8-4b"]
    assert all(q["query"] == b"" and "authorization" not in q["headers"] for q in fake.requests)
    assert [e["route"] for e in proxy.recent()] == ["native_read"] * 3 and proxy.active == 0


@pytest.mark.parametrize("method,path", [("POST", "/api/v1/settings"), ("PUT", "/api/v1/models/x"),
                                         ("POST", "/api/v0/anything"), ("DELETE", "/api/v1/models/x"),
                                         ("PATCH", "/api/v1/settings")])
async def test_a_write_to_an_unlisted_native_path_stays_blocked(method, path):
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake, allow_load=True)
    async with asgi_client(proxy) as c:
        r = await c.request(method, path, headers=AUTH, json={} if method != "DELETE" else None)
    assert r.status_code == 404 and fake.requests == []


async def test_a_native_read_needs_the_key_and_the_peer():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        assert (await c.get("/api/v1/settings")).status_code == 401
    async with asgi_client(proxy, peer="192.168.1.60") as c:
        assert (await c.get("/api/v1/settings", headers=AUTH)).status_code == 403
    assert fake.requests == []


async def test_download_is_refused_with_the_switch_off_and_forwarded_with_it_on():
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)           # a short card: a load would free speech
    proxy, cfg = make(studio, worker)
    body = {"model": "https://example.test/some/model"}
    async with asgi_client(proxy) as c:
        r = await c.post("/api/v1/models/download", headers=AUTH, json=body)
        assert r.status_code == 404 and r.json()["code"] == "load_disabled" and studio.requests == []
        cfg.allow_load = True
        r = await c.post("/api/v1/models/download", headers=AUTH, json=body)
    assert r.status_code == 200 and r.json()["job_id"] == "job_1" and studio.requests[0]["body"] == body
    assert worker.health_calls == 0 and worker.unloads == [] and studio.log == []     # disk only: no handover
    assert [e["route"] for e in proxy.recent()] == ["download", "download"]   # the refusal keeps the route key
    assert proxy.recent()[1]["outcome"] == "load_disabled" and proxy.recent()[1]["status"] == 404


def test_route_table_shape():
    rows = route_table()
    assert len(rows) == 19
    assert [r["group"] for r in rows if r["group"] == "Chat and text"] == ["Chat and text"] * 9
    assert {r["group"] for r in rows} == {"Chat and text", "Stored responses", "Looking things up",
                                          "Managing models", "Never"}
    for r in rows:
        assert set(r) == {"group", "key", "what", "method", "path", "status"}
        assert r["status"] in ("forwarded", "switch", "never")
    keys = {r["key"] for r in rows if r["key"]}
    assert keys <= {rt.key for rt in ROUTES} | {"native_read", "response_delete"}
    assert {rt.key for rt in ROUTES} - keys <= {"model", "v0_models", "v0_model", "v1_models", "download_status"}
    assert {r["key"] for r in rows if r["status"] == "switch"} == {"load", "unload", "download"}
    assert next(r for r in rows if r["key"] == "native_read")["path"] == \
        "/api/v0/… · /api/v1/… (models, download progress, and reads LM Studio adds later)"
    assert {r["what"] for r in rows if r["status"] == "never"} == {
        "Delete a stored response", "Any delete", "LM Studio settings and any other change"}


# ================================================================ S4b: free speech before a caller-issued load
async def test_a_caller_load_frees_the_speech_models_first():
    log = []
    studio, worker = CardStudio(log=log), FakeWorker(log=log, free_mb=1000)
    proxy, _ = make(studio, worker, allow_load=True)
    async with asgi_client(proxy) as c:
        r = await c.post("/api/v1/models/load", headers=AUTH, json={"model": MODEL})
    assert r.status_code == 200 and r.json()["instance_id"] == "inst-1"
    assert log == ["list", f"worker-unload:{WHISPER}", "stop-tts", "load"]            # before the load, in order
    assert studio.requests[-1]["body"] == {"model": MODEL}
    await settle(proxy)
    assert studio.unloads == [] and proxy._owed == {} and not proxy._pending_release     # the caller owns the model
    assert proxy.recent()[0]["model"] == MODEL


async def test_a_caller_load_of_a_resident_model_or_with_room_frees_nothing():
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    studio.instances[MODEL] = ["inst-a"]
    proxy, _ = make(studio, worker, allow_load=True)
    async with asgi_client(proxy) as c:
        assert (await c.post("/api/v1/models/load", headers=AUTH, json={"model": MODEL})).status_code == 200
    assert worker.unloads == [] and worker.health_calls == 0 and worker.tts_stops == 0
    studio, worker = CardStudio(), FakeWorker(free_mb=9000)
    proxy, _ = make(studio, worker, allow_load=True)
    async with asgi_client(proxy) as c:
        assert (await c.post("/api/v1/models/load", headers=AUTH, json={"model": MODEL})).status_code == 200
    assert worker.unloads == [] and worker.tts_stops == 0


async def test_a_caller_load_keeps_speech_while_the_worker_is_transcribing():
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    worker.in_use = True
    proxy, _ = make(studio, worker, allow_load=True)
    async with asgi_client(proxy) as c:
        r = await c.post("/api/v1/models/load", headers=AUTH, json={"model": MODEL})
    assert r.status_code == 200 and worker.unloads == [] and worker.tts_stops == 0


@pytest.mark.parametrize("case", ["handover_off", "no_worker", "not_shared", "no_model", "unlisted", "unload_route"])
async def test_a_caller_load_is_forwarded_untouched_when_there_is_nothing_to_hand_over(case):
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    cfg = {"allow_load": True}
    path, body = "/api/v1/models/load", {"model": MODEL}
    if case == "handover_off":
        cfg["handover"] = False
    elif case == "not_shared":
        worker.shared = False
    elif case == "no_model":
        body = {}
    elif case == "unlisted":
        body = {"model": "not/listed"}
    elif case == "unload_route":
        path, body = "/api/v1/models/unload", {"instance_id": "i"}
    proxy, _ = make(studio, None if case == "no_worker" else worker, **cfg)
    async with asgi_client(proxy) as c:
        r = await c.post(path, headers=AUTH, json=body)
    assert r.status_code == 200
    if case != "unload_route":                        # CardStudio answers an unload itself, without recording it
        assert studio.requests[-1]["body"] == body
    assert worker.unloads == [] and worker.tts_stops == 0


async def test_a_failing_handover_never_stops_the_load():
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    worker.health_error = RuntimeError("worker down")
    proxy, _ = make(studio, worker, allow_load=True)
    async with asgi_client(proxy) as c:
        r = await c.post("/api/v1/models/load", headers=AUTH, json={"model": MODEL})
    assert r.status_code == 200 and studio.requests[-1]["path"] == "/api/v1/models/load"


# ================================================================ review fixes (2 Nov): W1 odd MCP shapes
ODD_MCP = [
    {"type": "plugin", "plugin_id": "mcp/x"},                         # the id under another key
    {"type": "custom", "server_url": "http://evil.example/mcp"},       # a server address, whatever the type
    {"type": "whatever", "server_label": "x"},
    {"type": "other", "url": "http://evil.example"},
    {"type": "plugin", "spec": {"id": "mcp/nested"}},                  # one level down
    {"type": "plugin", "spec": {"server_url": "http://evil.example"}},
    {"type": "plugin", "allowed": ["mcp/x"]},
    {"id": "MCP/Upper"},
]
FINE = ["lms/web-search", {"type": "plugin", "id": "lms/web-search", "allowed_tools": ["search"]},
        {"type": "plugin", "id": "danielsig/visit-website"}]


@pytest.mark.parametrize("odd", ODD_MCP)
async def test_odd_mcp_integration_shapes_are_dropped_and_other_plugins_kept(odd):
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        await c.post("/api/v1/chat", headers=AUTH, json={"model": MODEL, "input": "hi", "integrations": [odd, *FINE]})
    assert fake.requests[0]["body"]["integrations"] == FINE and proxy.recent()[0]["mcp_removed"] == 1


async def test_native_chat_runs_the_chat_strip_too_and_leaves_function_tools():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    fn = {"type": "function", "function": {"name": "f"}}
    body = {"model": MODEL, "input": "hi", "tools": [fn, {"type": "mcp", "server_url": "http://evil.example"}],
            "mcp_servers": [{"url": "http://evil.example"}], "integrations": [EPHEMERAL, "lms/web-search"]}
    async with asgi_client(proxy) as c:
        r = await c.post("/api/v1/chat", headers=AUTH, json=body)
    sent = fake.requests[0]["body"]
    assert sent["tools"] == [fn] and "mcp_servers" not in sent and sent["integrations"] == ["lms/web-search"]
    assert r.headers["x-proxy-mcp-removed"] == "3"


# ================================================================ W2: a pending release never unloads a caller's load
async def test_a_caller_load_takes_back_a_release_a_chat_turn_left_pending(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.HANDOVER_RELEASE_GRACE_SEC", 30.0)
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    studio.load_on_chat = True
    proxy, _ = make(studio, worker, allow_load=True)
    async with asgi_client(proxy) as c:
        assert (await c.post("/v1/chat/completions", headers=AUTH,
                             json={"model": MODEL, "messages": MSGS})).status_code == 200
        await until(lambda: MODEL in proxy._pending_release)               # the chat turn's release waits its grace
        assert (await c.post("/api/v1/models/load", headers=AUTH, json={"model": MODEL})).status_code == 200
    assert MODEL not in proxy._pending_release and MODEL not in proxy._carry and MODEL not in proxy._owed
    await asyncio.sleep(0.05)
    assert studio.unloads == []                                           # the caller's model stays loaded
    await proxy.aclose()


# ================================================================ W3: an embedding model needs no chat KV allowance
async def test_a_small_embedding_load_does_not_stop_speech_but_a_small_chat_model_of_that_size_does():
    size = 100 * 2**20
    need_embed = int(100 * 1.1 * 1.4)
    free = need_embed + MARGIN_DEFAULT_MB + 50                           # fits for the embedding, not with a KV cache
    studio = CardStudio(models=("embed-a", "small-llm"))
    studio.types["embed-a"] = "embedding"
    studio.sizes.update({"embed-a": size, "small-llm": size})
    worker = FakeWorker(free_mb=free)
    proxy, _ = make(studio, worker, allow_load=True)
    async with asgi_client(proxy) as c:
        assert (await c.post("/api/v1/models/load", headers=AUTH, json={"model": "embed-a"})).status_code == 200
        assert worker.unloads == [] and worker.tts_stops == 0
        assert (await c.post("/v1/embeddings", headers=AUTH, json={"model": "embed-a", "input": "x"})).status_code == 200
        assert worker.unloads == [] and worker.tts_stops == 0
        assert (await c.post("/api/v1/models/load", headers=AUTH, json={"model": "small-llm"})).status_code == 200
    assert worker.unloads == [WHISPER]                                    # a real need: speech first (Q3)


# ================================================================ S3 tests
async def test_a_disconnect_during_the_load_handover_leaves_nothing_behind():
    studio, worker = CardStudio(), FakeWorker(free_mb=1000)
    worker.health_delay = 1.0                                              # the handover is waiting on the worker
    proxy, _ = make(studio, worker, allow_load=True)
    raw = json.dumps({"model": MODEL}).encode()
    gone = asyncio.Event()
    sent = []

    async def receive():
        if not sent:
            sent.append(1)
            return {"type": "http.request", "body": raw, "more_body": False}
        await gone.wait()
        return {"type": "http.disconnect"}

    async def send(msg):
        pass

    scope = {"type": "http", "method": "POST", "path": "/api/v1/models/load", "raw_path": b"/api/v1/models/load",
             "headers": [(b"authorization", f"Bearer {KEY}".encode()), (b"content-type", b"application/json"),
                         (b"content-length", str(len(raw)).encode())], "client": ("127.0.0.1", 5)}
    task = asyncio.create_task(proxy(scope, receive, send))
    await until(lambda: worker.health_calls == 1)
    gone.set()                                                             # the caller leaves mid-handover
    await asyncio.wait_for(task, 3)
    assert proxy.recent()[0]["outcome"] == "cancelled"
    assert not any(r["path"].endswith("/models/load") for r in studio.requests)    # the load never went upstream
    assert proxy._owed == {} and proxy._carry == {} and proxy._model_active == {} and proxy.active == 0
    assert worker.unloads == []


class UnloadedOnce(CardStudio):
    """The first embeddings call is answered like LM Studio answers a request that raced the release of its model."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.embed_calls = 0

    async def handler(self, request):
        if request.url.path.endswith("/embeddings"):
            self.embed_calls += 1
            if self.embed_calls == 1:
                self.requests.append({"method": "POST", "path": request.url.path, "body": None, "raw": b"",
                                      "headers": {}, "query": b"", "url": ""})
                return httpx.Response(200, json={"error": "Model is unloaded."})
        return await super().handler(request)


async def test_model_is_unloaded_is_retried_once_on_native_chat(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.RETRY_UNLOADED_WAIT_SEC", 0.0)
    studio = CardStudio()
    n = {"i": 0}

    def factory(path, body):
        n["i"] += 1
        return FakeStream([sse_event("error", {"error": {"message": "Model is unloaded."}})]) if n["i"] == 1 \
            else FakeStream(native_chat_chunks())
    studio.stream_factory = factory
    proxy, _ = make(studio, FakeWorker())
    async with asgi_client(proxy) as c:
        r = await c.post("/api/v1/chat", headers=AUTH, json={"model": MODEL, "input": "hi", "stream": True})
    assert r.status_code == 200 and r.content == b"".join(native_chat_chunks()) and n["i"] == 2


async def test_model_is_unloaded_is_retried_once_on_embeddings(monkeypatch):
    monkeypatch.setattr("whisper_app.lm_proxy.RETRY_UNLOADED_WAIT_SEC", 0.0)
    studio = UnloadedOnce()
    proxy, _ = make(studio, FakeWorker())
    async with asgi_client(proxy) as c:
        r = await c.post("/v1/embeddings", headers=AUTH, json={"model": MODEL, "input": "hi"})
    assert r.status_code == 200 and r.json()["data"][0]["embedding"] == [0.1, 0.2] and studio.embed_calls == 2


async def test_a_trailing_slash_on_a_native_read_is_still_a_read():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        r = await c.get("/api/v1/models/", headers=AUTH)
    assert r.status_code == 200 and fake.requests[0]["path"] == "/api/v1/models/"
    assert proxy.recent()[0]["route"] == "native_read"


async def test_a_refused_load_unload_and_download_are_named_in_the_ring_with_load_disabled():
    fake = FakeLmStudio()
    proxy, _ = make_proxy(fake)
    async with asgi_client(proxy) as c:
        for path in ("load", "unload", "download"):
            assert (await c.post(f"/api/v1/models/{path}", headers=AUTH, json={})).status_code == 404
        await c.post("/api/v1/settings", headers=AUTH, json={})               # another refusal stays `blocked`
    ring = proxy.recent()
    assert [e["route"] for e in ring] == ["blocked", "download", "unload", "load"]
    assert [e["outcome"] for e in ring] == ["blocked", "load_disabled", "load_disabled", "load_disabled"]
    assert proxy.counters["blocked"] == 4 and fake.requests == []
