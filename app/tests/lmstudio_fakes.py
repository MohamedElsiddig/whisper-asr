"""P10 MP: a fake LM Studio for the proxy tests (httpx.MockTransport) — never a real LM Studio, never a real token.

`FakeLmStudio` records every request it receives (method, path, query, headers, JSON body) and answers like LM
Studio's OpenAI-compatible, Anthropic and native routes. `mode` switches the failure it plays: "401", "403", "404",
"500", "redirect", "connect_error", "timeout" (never answers). `require_token` makes it a server with "Require
Authentication" on. Streams are `FakeStream`s, so a test can gate, slow, break or count each chunk and see when the
proxy closed it.
"""
import asyncio
import contextlib
import json

import httpx

from whisper_app.lm_proxy import LmProxy, ProxyLimits, ProxyServer, ProxySettings, bind_socket, key_hash

MODELS = ("qwen3.8-4b", "liquid/lfm2-1.2b", "qwen/qwen3-8b@q4_k_m")


def sse(obj) -> bytes:
    return b"data: " + json.dumps(obj).encode() + b"\n\n"


def sse_event(name: str, obj) -> bytes:
    return f"event: {name}\n".encode() + sse(obj)


def chat_chunks(text: str = "Turning on the kitchen light.", tool_args: str = '{"name":"light.kitchen"}') -> list[bytes]:
    """An OpenAI chat stream with one tool call split over two chunks, then text, then [DONE]."""
    base = {"id": "chatcmpl-1", "object": "chat.completion.chunk", "model": MODELS[0]}
    half = len(tool_args) // 2
    return [
        sse({**base, "choices": [{"index": 0, "delta": {"role": "assistant", "tool_calls": [
            {"index": 0, "id": "call_1", "type": "function",
             "function": {"name": "HassTurnOn", "arguments": tool_args[:half]}}]}}]}),
        sse({**base, "choices": [{"index": 0, "delta": {"tool_calls": [
            {"index": 0, "function": {"arguments": tool_args[half:]}}]}}]}),
        sse({**base, "choices": [{"index": 0, "delta": {"content": text}}]}),
        sse({**base, "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]}),
        b"data: [DONE]\n\n",
    ]


def responses_chunks(text: str = "Done.", tool_args: str = '{"name":"light.kitchen"}') -> list[bytes]:
    """An OpenAI Responses stream: created, a function_call item with argument deltas, text, completed."""
    return [
        sse_event("response.created", {"type": "response.created", "response": {"id": "resp_1"}}),
        sse_event("response.output_item.added", {"type": "response.output_item.added", "item": {
            "type": "function_call", "id": "fc_1", "call_id": "call_1", "name": "HassTurnOn", "arguments": ""}}),
        sse_event("response.function_call_arguments.delta",
                  {"type": "response.function_call_arguments.delta", "item_id": "fc_1", "delta": tool_args}),
        sse_event("response.output_text.delta", {"type": "response.output_text.delta", "delta": text}),
        sse_event("response.completed", {"type": "response.completed", "response": {"id": "resp_1"}}),
    ]


def messages_chunks(text: str = "On it.", tool_args: str = '{"name":"light.kitchen"}') -> list[bytes]:
    """An Anthropic Messages stream with a tool_use block and input_json deltas."""
    return [
        sse_event("message_start", {"type": "message_start", "message": {"id": "msg_1", "role": "assistant"}}),
        sse_event("content_block_start", {"type": "content_block_start", "index": 0, "content_block": {
            "type": "tool_use", "id": "toolu_1", "name": "HassTurnOn", "input": {}}}),
        sse_event("content_block_delta", {"type": "content_block_delta", "index": 0,
                                          "delta": {"type": "input_json_delta", "partial_json": tool_args}}),
        sse_event("content_block_delta", {"type": "content_block_delta", "index": 1,
                                          "delta": {"type": "text_delta", "text": text}}),
        sse_event("message_stop", {"type": "message_stop"}),
    ]


def native_chat_chunks(text: str = "On it.") -> list[bytes]:
    """LM Studio's own /api/v1/chat stream: named events (chat.start, message.delta, chat.end)."""
    return [
        sse_event("chat.start", {"type": "chat.start", "model_instance_id": MODELS[0]}),
        sse_event("message.delta", {"type": "message.delta", "content": text}),
        sse_event("chat.end", {"type": "chat.end", "result": {"response_id": "resp_fake1"}}),
    ]


class FakeStream(httpx.AsyncByteStream):
    """Yields `chunks`; `gate[i]` (an asyncio.Event) is awaited before chunk i; `delay` before each chunk;
    `break_after` raises a read error after that many chunks; `forever` keeps yielding the last chunk (or waits
    forever when `hang`). Records how many chunks were pulled and whether the proxy closed it."""

    def __init__(self, chunks, *, gates=None, delay: float = 0.0, break_after: int | None = None,
                 forever: bool = False, hang_after: int | None = None):
        self.chunks, self.gates, self.delay = list(chunks), dict(gates or {}), delay
        self.break_after, self.forever, self.hang_after = break_after, forever, hang_after
        self.pulled = 0
        self.closed = asyncio.Event()
        self.cancelled = False

    async def __aiter__(self):
        i = 0
        try:
            while True:
                if self.break_after is not None and i >= self.break_after:
                    raise httpx.ReadError("upstream went away")
                if self.hang_after is not None and i >= self.hang_after:
                    await asyncio.Event().wait()
                if i >= len(self.chunks) and not self.forever:
                    return
                if i in self.gates:
                    await self.gates[i].wait()
                if self.delay:
                    await asyncio.sleep(self.delay)
                chunk = self.chunks[min(i, len(self.chunks) - 1)]
                self.pulled += 1
                i += 1
                yield chunk
        except asyncio.CancelledError:
            self.cancelled = True
            raise

    async def aclose(self):
        self.closed.set()


class FakeLmStudio:
    def __init__(self, *, models=MODELS, require_token: str | None = None):
        self.models = list(models)
        self.types: dict[str, str] = {}      # model id -> "embedding" (shown as `type` in the native list; default llm)
        self.require_token = require_token
        self.mode: str | None = None
        self.requests: list[dict] = []
        self.stream_factory = None          # callable(path, body) -> FakeStream for streamed answers
        self.last_stream: FakeStream | None = None
        self.hold: asyncio.Event | None = None   # set: every answer waits for it (in-flight tests)
        self.transport = httpx.MockTransport(self.handler)

    def paths(self) -> list[str]:
        return [r["path"] for r in self.requests]

    async def handler(self, request: httpx.Request) -> httpx.Response:
        try:
            body = json.loads(request.content) if request.content else None
        except ValueError:
            body = "<not json>"
        self.requests.append({"method": request.method, "path": request.url.path, "query": request.url.query,
                              "url": str(request.url), "headers": dict(request.headers), "body": body,
                              "raw": request.content})
        if self.mode == "connect_error":
            raise httpx.ConnectError("refused", request=request)
        if self.mode == "timeout":
            await asyncio.Event().wait()
        if self.hold is not None:
            await self.hold.wait()
        if self.require_token is not None:
            auth = request.headers.get("authorization")
            if auth != f"Bearer {self.require_token}":
                return httpx.Response(401, json={"error": "Invalid API token (secret-upstream-text)"},
                                      headers={"www-authenticate": "Bearer"})
        if self.mode in ("401", "403"):
            return httpx.Response(int(self.mode), json={"error": "no"})
        if self.mode == "redirect":
            return httpx.Response(302, headers={"location": "http://evil.example/steal"})
        if self.mode == "404":
            return httpx.Response(404, json={"error": {"message": "model not found", "code": "model_not_found"}})
        if self.mode == "500":
            return httpx.Response(500, json={"error": "boom"})
        path = request.url.path
        common = {"x-request-id": "req-upstream-1", "set-cookie": "s=1", "server": "lmstudio",
                  "access-control-allow-origin": "*"}
        if path.endswith("/v1/models") and request.method == "GET":
            return httpx.Response(200, json={"object": "list", "data": [{"id": m, "object": "model"}
                                                                        for m in self.models]}, headers=common)
        if "/v1/models/" in path and not path.startswith("/api") and "/api/" not in path:
            return httpx.Response(200, json={"id": path.split("/v1/models/", 1)[1], "object": "model"})
        if path.endswith("/api/v0/models") or path.endswith("/api/v1/models"):
            return httpx.Response(200, json={"models": [
                {"key": m, "loaded_instances": [], **({"type": self.types[m]} if m in self.types else {})}
                for m in self.models]})
        if "/api/v0/models/" in path:
            return httpx.Response(200, json={"id": path.rsplit("/api/v0/models/", 1)[1], "max_context_length": 8192})
        if "/api/v1/models/download/status/" in path:
            return httpx.Response(200, json={"status": "completed"})
        if path.endswith("/api/v1/models/load"):
            return httpx.Response(200, json={"instance_id": "inst-1", "status": "loaded"})
        if path.endswith("/api/v1/models/unload"):
            return httpx.Response(200, json={"instance_id": "inst-1"})
        if path.endswith("/embeddings") and request.method == "POST":
            return httpx.Response(200, json={"object": "list", "model": (body or {}).get("model"),
                                             "data": [{"object": "embedding", "index": 0, "embedding": [0.1, 0.2]}]},
                                  headers=common)
        if path.endswith("/api/v1/models/download") and request.method == "POST":
            return httpx.Response(200, json={"job_id": "job_1", "status": "downloading"})
        if path.endswith("/api/v1/chat") and request.method == "POST":
            if isinstance(body, dict) and body.get("stream") is True:
                stream = self.stream_factory(path, body) if self.stream_factory else FakeStream(native_chat_chunks())
                self.last_stream = stream
                return httpx.Response(200, stream=stream, headers={
                    **common, "content-type": "text/event-stream", "cache-control": "no-cache"})
            return httpx.Response(200, json={"model_instance_id": (body or {}).get("model"), "response_id": "resp_fake1",
                                             "output": [{"type": "message", "content": "ok"}]}, headers=common)
        if "/v1/responses/" in path:
            if request.method == "GET":
                return httpx.Response(200, json={"id": path.rsplit("/", 1)[1], "object": "response",
                                                 "status": "completed"}, headers=common)
            if path.endswith("/cancel") and request.method == "POST":
                return httpx.Response(200, json={"id": path.split("/")[-2], "status": "cancelled"}, headers=common)
            return httpx.Response(200, json={"deleted": True})      # a DELETE: the proxy must never get this far
        if path.endswith(("/v1/chat/completions", "/v0/chat/completions", "/v1/completions", "/v0/completions",
                          "/v1/responses", "/v1/messages")):
            if isinstance(body, dict) and body.get("stream") is True:
                if self.stream_factory is not None:
                    stream = self.stream_factory(path, body)
                elif path.endswith("/v1/responses"):
                    stream = FakeStream(responses_chunks())
                elif path.endswith("/v1/messages"):
                    stream = FakeStream(messages_chunks())
                else:
                    stream = FakeStream(chat_chunks())
                self.last_stream = stream
                return httpx.Response(200, stream=stream, headers={
                    **common, "content-type": "text/event-stream", "cache-control": "no-cache",
                    "content-length": "999", "connection": "keep-alive"})
            return httpx.Response(200, json={"id": "chatcmpl-1", "model": (body or {}).get("model"),
                                             "choices": [{"message": {"content": "ok"}}]}, headers=common)
        if request.method == "GET" and path.startswith(("/api/v0/", "/api/v1/")):
            return httpx.Response(200, json={"read": path}, headers=common)       # any other native read
        return httpx.Response(404, json={"error": "unknown route"})


# ---------------------------------------------------------------- proxy builders shared by the test files
KEY = "lmp_test-key-0123456789abcdefghijklmnopqrstu"     # a fake proxy key
BASE = "http://lmstudio.test:1234/v1"                     # the Wording LM Studio Base URL in these tests
AUTH = {"Authorization": f"Bearer {KEY}"}


class InFlightProbe:
    """Stands in for GpuShare.in_flight: counts live holds per (base, model)."""

    def __init__(self):
        self.live: dict[tuple, int] = {}
        self.seen: list[tuple] = []

    @contextlib.contextmanager
    def __call__(self, base, model):
        key = (base, model)
        self.seen.append(key)
        self.live[key] = self.live.get(key, 0) + 1
        try:
            yield
        finally:
            self.live[key] -= 1


def make_proxy(fake: FakeLmStudio, *, base=BASE, limits: ProxyLimits | None = None, in_flight=None,
               extra=None, **cfg) -> tuple[LmProxy, ProxySettings]:
    """An LmProxy over the fake, with a mutable ProxySettings (change it in a test: read per request)."""
    settings = ProxySettings(enabled=True, key_hash=key_hash(KEY), key_hint=KEY[-4:], **cfg)
    holder = {"base": base}
    proxy = LmProxy(settings_fn=lambda: settings, limits=limits or ProxyLimits(), base_url_fn=lambda: holder["base"],
                    in_flight=in_flight, extra_allowed_fn=lambda: list(extra or []), transport=fake.transport)
    proxy.base_holder = holder
    return proxy, settings


def asgi_client(proxy, peer: str = "127.0.0.1") -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=proxy, client=(peer, 50000)),
                             base_url="http://proxy.test:10320")


@contextlib.asynccontextmanager
async def serve(proxy):
    """The proxy on a real ProxyServer bound to 127.0.0.1:0; yields the port."""
    sock = bind_socket("127.0.0.1", 0)
    server = ProxyServer(proxy)
    task = asyncio.create_task(server.serve(sockets=[sock]))
    for _ in range(500):
        if server.started or task.done():
            break
        await asyncio.sleep(0.01)
    assert server.started
    try:
        yield sock.getsockname()[1]
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, 10)
        sock.close()
        await proxy.aclose()
