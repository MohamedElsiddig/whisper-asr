"""#66: the fake LM Studio of `lmstudio_fakes.py` as a small ASGI app, so QA can run it as a sidecar container and
point a throwaway app (Settings → Wording Base URL) at it — never a real LM Studio, never a real token.

    docker run --rm -p 127.0.0.1:1299:1234 -v <repo>/app/tests:/t:ro -w /t -e PYTHONPATH=/app/src:/t \
        <app image> python -m uvicorn fake_lmstudio_server:app --host 0.0.0.0 --port 1234

Same answers as the unit tests' `FakeLmStudio` (OpenAI, Anthropic, native /api/v1/chat, v0, embeddings, stored
responses, models, download, load/unload). `FAKE_LMSTUDIO_EMBEDDING=<id>` adds an embedding model to the lists;
`FAKE_LMSTUDIO_TOKEN=<token>` turns on "Require Authentication". Request log: `GET /__requests` (method, path,
query, JSON body of everything received; not an LM Studio route, only this sidecar's).
"""
import json
import os

import httpx

from lmstudio_fakes import FakeLmStudio

_EMBED = os.environ.get("FAKE_LMSTUDIO_EMBEDDING") or None
fake = FakeLmStudio(require_token=os.environ.get("FAKE_LMSTUDIO_TOKEN") or None)
if _EMBED:
    fake.models.append(_EMBED)
    fake.types[_EMBED] = "embedding"
_HOP = {"content-length", "connection", "transfer-encoding", "keep-alive"}


async def _body(receive) -> bytes:
    chunks = []
    while True:
        msg = await receive()
        if msg["type"] == "http.disconnect":
            break
        chunks.append(msg.get("body", b""))
        if not msg.get("more_body", False):
            break
    return b"".join(chunks)


async def app(scope, receive, send):
    if scope["type"] != "http":
        return
    path = scope["path"]
    if path == "/__requests":
        out = json.dumps([{k: r[k] for k in ("method", "path", "query", "body")} | {"query": r["query"].decode()}
                          for r in fake.requests]).encode()
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
        return await send({"type": "http.response.body", "body": out})
    headers = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in scope["headers"]]
    url = f"http://fake-lmstudio{path}" + (f"?{scope['query_string'].decode()}" if scope["query_string"] else "")
    request = httpx.Request(scope["method"], url, headers=headers, content=await _body(receive))
    try:
        resp = await fake.handler(request)
    except httpx.HTTPError:                                    # the modes that play a refused connection
        await send({"type": "http.response.start", "status": 502, "headers": []})
        return await send({"type": "http.response.body", "body": b""})
    await send({"type": "http.response.start", "status": resp.status_code,
                "headers": [(k.encode(), v.encode()) for k, v in resp.headers.items() if k.lower() not in _HOP]})
    try:
        chunks = [resp.content]                                # a plain answer is already read
    except httpx.ResponseNotRead:
        chunks = resp.aiter_raw()                              # a FakeStream: relayed chunk by chunk
        async for chunk in chunks:
            await send({"type": "http.response.body", "body": chunk, "more_body": True})
        chunks = []
    for chunk in chunks:
        await send({"type": "http.response.body", "body": chunk, "more_body": True})
    await send({"type": "http.response.body", "body": b"", "more_body": False})
