import asyncio
import json
import shutil
import socket

import pytest
import uvicorn
from mcp import Client

from whisper_app.main import create_app
from whisper_app.mcp_tools import ProxyBackend, build_mcp

TOOLS = {"transcribe", "get_transcript", "list_jobs", "generate_documents", "health", "get_document_instructions",
         "save_document"}

BODY = ('<!-- title: Scoping Tool -->\n<div class="runhead">System Requirements — v0.1 DRAFT</div>'
        '<h1>Scoping Tool</h1><p onmouseover="x()">Purpose.</p><script>fetch("//evil")</script>')


@pytest.fixture
def recording(host, wav):
    dst = host / "Downloads" / "recording.wav"
    shutil.copyfile(wav, dst)
    return dst


async def test_list_tools(h):
    async with Client(h.app.state.mcp) as c:
        tools = {t.name: t for t in (await c.list_tools()).tools}
    assert set(tools) == TOOLS
    props = tools["transcribe"].input_schema["properties"]
    assert set(props) == {"path", "language", "prompt", "worker_id", "model"}                    # ctx is not exposed
    assert props["language"]["default"] == "auto"
    assert "get_document_instructions" in tools["transcribe"].description
    assert set(tools["generate_documents"].input_schema["properties"]) == {"job_id", "provider"}


async def test_health_and_transcribe_flow(h, recording):
    async with Client(h.app.state.mcp) as c:
        r = await c.call_tool("health", {})
        assert not r.is_error and r.structured_content["status"] == "healthy"
        r = await c.call_tool("transcribe", {"path": "~/Downloads/recording.wav", "prompt": "Omar"})
        assert not r.is_error, r.content
        out = r.structured_content
        assert out["status"] == "done" and out["duration_sec"] == 3.0
        assert out["transcript"] == "[00:00] مرحبا\n[00:01] access to GoDaddy\n"
        job_id = out["job_id"]
        r = await c.call_tool("get_transcript", {"job_id": job_id, "format": "srt"})
        assert r.structured_content["result"].startswith("1\n00:00:00,000")
        r = await c.call_tool("list_jobs", {"limit": 5})
        assert r.structured_content["jobs"][0]["id"] == job_id
    job = h.svc.store.public(job_id)
    assert job["source"] == "mcp" and job["filename"] == "recording.wav"


async def test_transcribe_rejects_paths(h, host):
    (host / "Library" / "x.wav").write_bytes(b"x")
    async with Client(h.app.state.mcp) as c:
        for path, msg in [("~/Library/x.wav", "outside the allowed folders"), ("/etc/passwd", "outside"),
                          ("~/Downloads/none.wav", "not found")]:
            r = await c.call_tool("transcribe", {"path": path})
            assert r.is_error and msg in r.content[0].text, r.content
    assert h.svc.store.list()[0] == []


async def test_document_instructions_and_save(h, recording):
    async with Client(h.app.state.mcp) as c:
        r = await c.call_tool("get_document_instructions", {"kind": "srs"})
        ins = r.structured_content
        assert "Document A" in ins["instructions"] and ins["template_html"].startswith("<!DOCTYPE html>")
        assert "record-transcripting" in ins["rules"]
        job_id = (await c.call_tool("transcribe", {"path": str(recording)})).structured_content["job_id"]
        r = await c.call_tool("save_document", {"job_id": job_id, "kind": "srs", "html": BODY})
        assert not r.is_error, r.content
        files = r.structured_content["files"]
    assert [f["format"] for f in files] == ["html", "pdf"]
    assert files[0]["name"] == "Scoping-Tool-System-Requirements.html"
    assert files[0]["host_path"].startswith("/Users/test/Downloads/whisper-asr/")
    job = h.svc.store.public(job_id)
    assert job["documents"]["status"] == "done" and job["documents"]["provider_label"] == "MCP client"
    assert len(job["documents"]["files"]) == 2
    html = (await h.client.get(job["documents"]["files"][0]["url"])).text
    assert "<script" not in html and "onmouseover" not in html and "evil" not in html
    pdf = (await h.client.get(job["documents"]["files"][1]["url"])).content
    assert pdf.startswith(b"%PDF")


async def test_save_document_errors(h, recording):
    async with Client(h.app.state.mcp) as c:
        r = await c.call_tool("save_document", {"job_id": "NOPE", "kind": "srs", "html": "<p>x</p>"})
        assert r.is_error and "job not found" in r.content[0].text
        job_id = (await c.call_tool("transcribe", {"path": str(recording)})).structured_content["job_id"]
        r = await c.call_tool("save_document", {"job_id": job_id, "kind": "srs", "html": "<script>x</script>"})
        assert r.is_error and "empty after sanitising" in r.content[0].text
        r = await c.call_tool("generate_documents", {"job_id": job_id})
        assert r.is_error and "API key" in r.content[0].text


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_streamable_http_and_stdio_proxy(settings, fake_worker, recording):
    """Real HTTP: uvicorn serves /mcp; the stdio server's ProxyBackend forwards to it."""
    app = create_app(settings, worker=fake_worker)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    try:
        url = f"http://127.0.0.1:{port}/mcp"
        async with Client(url) as c:                                  # raw Streamable HTTP
            assert {t.name for t in (await c.list_tools()).tools} == TOOLS
            assert (await c.call_tool("health", {})).structured_content["status"] == "healthy"
        proxy = build_mcp(ProxyBackend(url))                          # what mcp_stdio serves
        async with Client(proxy) as c:
            tools = {t.name: t for t in (await c.list_tools()).tools}
            assert set(tools) == TOOLS
            r = await c.call_tool("transcribe", {"path": "~/Downloads/recording.wav"})
            assert not r.is_error and r.structured_content["status"] == "done"
            r = await c.call_tool("get_transcript", {"job_id": r.structured_content["job_id"], "format": "json"})
            assert json.loads(r.structured_content["result"])["segment_count"] == 2
            r = await c.call_tool("transcribe", {"path": "/etc/passwd"})
            assert r.is_error and "outside the allowed folders" in r.content[0].text
            assert "Error executing tool transcribe: Error executing" not in r.content[0].text
    finally:
        server.should_exit = True
        await task
