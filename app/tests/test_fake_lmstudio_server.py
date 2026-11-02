"""The ASGI wrapper around the fake LM Studio (QA's sidecar) answers like the fake does, streams included."""
import httpx

from fake_lmstudio_server import app, fake
from lmstudio_fakes import native_chat_chunks


async def test_the_sidecar_answers_native_chat_streams_and_logs_requests():
    fake.requests.clear()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://sidecar") as c:
        r = await c.post("/api/v1/chat", json={"model": "m", "input": "hi", "stream": True})
        assert r.status_code == 200 and r.content == b"".join(native_chat_chunks())
        assert (await c.post("/v1/embeddings", json={"model": "e", "input": "x"})).json()["data"][0]["embedding"]
        assert (await c.get("/v1/responses/resp_1?x=1")).json()["id"] == "resp_1"
        log = (await c.get("/__requests")).json()
    assert [(e["method"], e["path"]) for e in log] == [("POST", "/api/v1/chat"), ("POST", "/v1/embeddings"),
                                                       ("GET", "/v1/responses/resp_1")]
    assert log[2]["query"] == "x=1" and log[0]["body"]["model"] == "m"
