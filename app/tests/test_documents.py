"""Document generation with mocked Anthropic/OpenAI clients (no live calls), sanitiser, PDF, providers API."""
import asyncio
import json
import os
from types import SimpleNamespace as NS

import anthropic
import openai
import pytest

from whisper_app.docs_gen.prompts import INSTRUCTIONS, template_body
from whisper_app.docs_gen.render import extract_body, sanitize
from whisper_app.providers import ProviderClients

SRS_BODY = """<!-- title: Data Access Request & Governance Tool -->
<div class="runhead">System Requirements — v0.1 DRAFT</div>
<h1>Data Access Request &amp; Governance Tool</h1>
<p class="subtitle">System requirements specification</p>
<script>alert(1)</script>
<h2>1. Purpose</h2><p onclick="steal()">Build a <b>governance layer</b>.</p>
<img src="https://evil.example/pixel.png">
<div class="table-wrap"><table><tr><th>ID</th><th>Requirement</th><th>Pri</th></tr>
<tr><td class="id">FR-01</td><td>The system shall route requests.</td><td class="pri">M</td></tr></table></div>"""

TRANSLATION_BODY = """<!-- title: Data access tool scoping -->
<h1>Meeting Transcript — English Translation</h1>
<h2>1. The request flow <span class="range">00:00 – 00:03</span></h2>
<p>Someone wants access to GoDaddy. <span dir="rtl" lang="ar">مرحبا بالجميع</span></p>"""


def message(text, stop_reason="end_turn", stop_details=None):
    return NS(stop_reason=stop_reason, stop_details=stop_details,
              content=[NS(type="thinking", thinking="..."), NS(type="text", text=text)],
              usage=NS(input_tokens=10, output_tokens=20, cache_read_input_tokens=0, cache_creation_input_tokens=5))


class FakeAnthropic:
    def __init__(self, respond):
        self.respond = respond
        self.stream_calls, self.create_calls, self.keys = [], [], []
        self.beta = NS(messages=NS(stream=self._stream))
        self.messages = NS(create=self._create)
        self.models = NS(list=self._list)

    def factory(self, key):
        self.keys.append(key)
        return self

    def _stream(self, **kw):
        self.stream_calls.append(kw)
        respond = self.respond

        class Stream:
            async def __aenter__(self):
                r = respond(kw)
                if isinstance(r, Exception):
                    raise r
                self.msg = r
                return self

            async def __aexit__(self, *a):
                return False

            async def get_final_message(self):
                return self.msg
        return Stream()

    async def _create(self, **kw):
        self.create_calls.append(kw)
        return NS(content=[])

    async def _list(self, **kw):
        self.list_calls = getattr(self, "list_calls", 0) + 1
        for m, name, ctx in (("claude-sonnet-5", "Claude Sonnet 5", 1000000), ("claude-opus-5-5", "Claude Opus 5.5", 1000000)):
            yield NS(id=m, display_name=name, max_input_tokens=ctx)


def kind_of(kw) -> str:
    return "srs" if "## Task: Document A" in kw["system"][0]["text"] else "translation"


def good_response(kw):
    return message(SRS_BODY if kind_of(kw) == "srs" else TRANSLATION_BODY)


def http_response(status):
    import httpx as hx
    for mod in ("httpx2", "httpx"):  # the SDKs build on httpx2 in this version
        try:
            hx = __import__(mod)
            break
        except ImportError:
            continue
    return hx.Response(status, request=hx.Request("POST", "https://api.example/v1/messages"))


async def add_provider(h, **body):
    r = await h.client.post("/api/providers", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def done_job(h, wav):
    return await h.wait_status((await h.upload(wav))["id"])


async def wait_docs(h, job_id):
    for _ in range(1500):
        j = (await h.client.get(f"/api/jobs/{job_id}")).json()
        if j["documents"]["status"] in ("done", "failed"):
            return j
        await asyncio.sleep(0.02)
    raise AssertionError("documents did not finish")


# ------------------------------------------------------------------ sanitiser
def test_sanitizer_strips_malicious_html():
    evil = """<p class="x" onclick="a()" style="color:red">ok</p><script>alert(1)</script>
<SCRIPT src=//evil.js></SCRIPT><img src=x onerror=alert(1)><iframe src="https://evil"></iframe>
<a href="javascript:alert(1)">link</a><svg onload=alert(1)><circle/></svg><style>body{background:url(//e)}</style>
<link rel=stylesheet href=//evil.css><object data=x></object><form action=//e><input></form>
<div class="callout&quot; onmouseover=&quot;x">t</div><p>&lt;script&gt; stays text</p><td colspan="2;x">c</td>
<template><script>x</script></template><b>bold <i>open"""
    out = sanitize(evil)
    low = out.lower()
    for bad in ("<script", "onerror", "onclick", "onload", "onmouseover", "style=", "<img", "<iframe", "<svg",
                "<link", "<object", "<form", "<input", "javascript:", "href", "evil", "<style", "<a", "alert"):
        assert bad not in low, (bad, out)
    assert '<p class="x">ok</p>' in out
    assert "link" in out                       # anchor text kept, anchor dropped
    assert "&lt;script&gt; stays text" in out
    assert "<td>c</td>" in out                 # invalid colspan dropped
    assert out.endswith("<b>bold <i>open</i></b>")  # unclosed tags balanced


def test_extract_body_accepts_full_document_and_fences():
    full = ("```html\n<!DOCTYPE html><html><head><title>t</title><style>x</style></head><body>"
            '<div class="doc"><h1>My System</h1><p>x</p></div></body></html>\n```')
    title, body = extract_body(full)
    assert title == "My System" and body.startswith("<h1>My System</h1>") and "<style>" not in body


def test_system_prompts_are_byte_stable_and_contain_template():
    assert "{{" not in INSTRUCTIONS["srs"].split("## Template")[0]
    assert template_body("srs") in INSTRUCTIONS["srs"]
    assert template_body("translation") in INSTRUCTIONS["translation"]
    import importlib
    from whisper_app.docs_gen import prompts
    before = dict(prompts.INSTRUCTIONS)
    importlib.reload(prompts)
    assert prompts.INSTRUCTIONS == before


# ------------------------------------------------------------------ anthropic provider
async def test_generate_with_claude_end_to_end(make_harness, wav, tmp_path):
    fake = FakeAnthropic(good_response)
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    await add_provider(h, kind="anthropic", api_key="sk-ant-test-a1b2")
    job = await done_job(h, wav)
    r = await h.client.post(f"/api/jobs/{job['id']}/documents")
    assert r.status_code == 200 and r.json()["documents"]["status"] == "running"
    j = await wait_docs(h, job["id"])
    d = j["documents"]
    assert d["status"] == "done", d
    assert d["provider_label"] == "Claude" and d["model"] == "claude-opus-5-5"
    names = sorted(f["name"] for f in d["files"])
    assert names == ["Conversation-" + names[0][13:23] + "-EN.html", "Conversation-" + names[0][13:23] + "-EN.pdf",
                     "Data-Access-Request-Governance-Tool-System-Requirements.html",
                     "Data-Access-Request-Governance-Tool-System-Requirements.pdf"]
    srs = next(f for f in d["files"] if f["kind"] == "srs" and f["format"] == "html")
    assert srs["host_path"].startswith("/Users/test/Downloads/whisper-asr/recording_")
    assert srs["url"] == f"/api/jobs/{job['id']}/documents/{srs['name']}"

    # exactly the requested call shape, two separate calls, cached byte-stable system prompt
    assert len(fake.stream_calls) == 2 and fake.keys == ["sk-ant-test-a1b2"] * 2
    for kw in fake.stream_calls:
        assert kw["model"] == "claude-opus-5-5" and kw["max_tokens"] == 64000
        assert kw["betas"] == ["server-side-fallback-2026-07-01"] and kw["fallbacks"] == "default"
        assert kw["thinking"] == {"type": "adaptive"} and kw["output_config"] == {"effort": "high"}
        assert kw["system"][0]["cache_control"] == {"type": "ephemeral"}
        assert kw["system"][0]["text"] == INSTRUCTIONS[kind_of(kw)]
        assert job["id"] not in kw["system"][0]["text"]
        assert "[00:01] access to GoDaddy" in kw["messages"][0]["content"]

    # served HTML: template CSS, sanitised body, CSP header
    r = await h.client.get(srs["url"])
    assert r.status_code == 200 and "default-src 'none'" in r.headers["content-security-policy"]
    html = r.text
    assert html.startswith("<!DOCTYPE html>") and "@page{size:A4" in html
    assert "<title>Data Access Request &amp; Governance Tool — System Requirements</title>" in html
    for bad in ("<script", "onclick", "<img", "evil.example"):
        assert bad not in html
    assert '<td class="id">FR-01</td>' in html
    # files on disk: /data/docs/<job>/ and OUTPUT_DIR copy
    out_dir = os.path.join(h.svc.settings.output_dir, os.path.basename(os.path.dirname(srs["host_path"])))
    assert sorted(os.listdir(out_dir)) == names
    pdf = next(f for f in d["files"] if f["kind"] == "translation" and f["format"] == "pdf")
    data = (await h.client.get(pdf["url"])).content
    assert data.startswith(b"%PDF") and len(data) > 5000
    assert b"Arabic" in data          # an Arabic-coverage Noto font is embedded for the Arabic span

    # a second job reuses the identical system prompts (cache-friendly)
    job2 = await done_job(h, wav)
    await h.client.post(f"/api/jobs/{job2['id']}/documents")
    await wait_docs(h, job2["id"])
    systems = {c["system"][0]["text"] for c in fake.stream_calls}
    assert len(systems) == 2


async def test_failed_copy_to_output_dir_is_reported_in_the_job(make_harness, wav, monkeypatch):
    """BUG-13: a root-owned ~/Downloads/whisper-asr made the copy fail silently (host_path ""). The job now carries
    the reason, so the Documents panel can show it; the documents themselves still open in the console."""
    import shutil
    fake = FakeAnthropic(good_response)
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    await add_provider(h, kind="anthropic", api_key="sk-ant-test-a1b2")
    job = await done_job(h, wav)

    def denied(src, dst, *a, **kw):
        raise PermissionError(13, "Permission denied", dst)
    monkeypatch.setattr(shutil, "copyfile", denied)
    await h.client.post(f"/api/jobs/{job['id']}/documents")
    d = (await wait_docs(h, job["id"]))["documents"]
    assert d["status"] == "done" and len(d["files"]) == 4
    for f in d["files"]:
        assert f["host_path"] == ""
        assert "not allowed to write" in f["copy_error"] and "make fix-output-owner" in f["copy_error"]
        assert (await h.client.get(f["url"])).status_code == 200      # still served from /data
        assert "Permission denied" not in f["copy_error"] and "/" not in f["copy_error"].replace("`make", "")


async def test_pdf_is_made_when_home_is_not_writable(tmp_path, monkeypatch):
    """BUG-13: a pulled image run as the host uid has no passwd entry and HOME=/ (unwritable); chromium's crash
    handler then fails ("--database is required") and no PDF is made. html_to_pdf gives chromium its own HOME."""
    from whisper_app.docs_gen.render import html_to_pdf
    for var in ("HOME", "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
        monkeypatch.setenv(var, "/proc/no-such-home")
    html = tmp_path / "d.html"
    html.write_text("<!DOCTYPE html><html><body><h1>Hello</h1></body></html>")
    pdf = tmp_path / "d.pdf"
    await html_to_pdf("/usr/bin/chromium", str(html), str(pdf))
    assert pdf.read_bytes().startswith(b"%PDF")


def test_copy_error_text_reasons():
    import errno
    from whisper_app.docs_gen.service import copy_error_text
    assert "disk is full" in copy_error_text(OSError(errno.ENOSPC, "No space"))
    assert "read-only" in copy_error_text(OSError(errno.EROFS, "ro"))
    assert copy_error_text(OSError(errno.EIO, "I/O error")) == "OSError: I/O error"
    assert copy_error_text(OSError("odd /private/path")) == "OSError"      # never str(e): it can hold a path


async def test_successful_copy_has_no_copy_error(make_harness, wav):
    fake = FakeAnthropic(good_response)
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    await add_provider(h, kind="anthropic", api_key="sk-ant-test-a1b2")
    job = await done_job(h, wav)
    await h.client.post(f"/api/jobs/{job['id']}/documents")
    d = (await wait_docs(h, job["id"]))["documents"]
    assert all(f["host_path"] and "copy_error" not in f for f in d["files"])


@pytest.mark.parametrize("response, expect", [
    (lambda kw: message("", "refusal", NS(category="cyber", explanation="not allowed")), "declined to write this document (cyber, not allowed)"),
    (lambda kw: message("<p>half", "max_tokens"), "cut off (max_tokens)"),
    (lambda kw: anthropic.AuthenticationError("bad key", response=http_response(401), body=None), "API key rejected"),
    (lambda kw: anthropic.RateLimitError("slow down", response=http_response(429), body=None), "rate limited"),
    (lambda kw: anthropic.InternalServerError("oops", response=http_response(500),
                                              body={"error": {"message": "overloaded"}}), "API error 500: overloaded"),
    (lambda kw: anthropic.APIConnectionError(request=http_response(200).request), "could not reach"),
])
async def test_claude_failures_map_to_documents_error(make_harness, wav, response, expect):
    fake = FakeAnthropic(response)
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    await add_provider(h, kind="anthropic", api_key="sk-ant-x")
    job = await done_job(h, wav)
    await h.client.post(f"/api/jobs/{job['id']}/documents")
    d = (await wait_docs(h, job["id"]))["documents"]
    assert d["status"] == "failed" and expect in d["error"], d
    assert d["files"] == []


async def test_no_provider_key_returns_409(h, wav):
    job = await done_job(h, wav)
    r = await h.client.post(f"/api/jobs/{job['id']}/documents")
    assert r.status_code == 409 and "API key" in r.json()["error"]
    await add_provider(h, kind="openai", api_key="sk-x")            # key but no model
    r = await h.client.post(f"/api/jobs/{job['id']}/documents")
    assert r.status_code == 409 and "model" in r.json()["error"]


async def test_documents_require_finished_job(h, wav):
    await add_provider(h, kind="anthropic", api_key="k")
    h.worker.gate = asyncio.Event()
    job = await h.upload(wav)
    r = await h.client.post(f"/api/jobs/{job['id']}/documents")
    assert r.status_code == 409
    h.worker.gate.set()


# ------------------------------------------------------------------ openai-compatible providers
class FakeOpenAI:
    def __init__(self, finish="stop", refusal=None):
        self.calls, self.inits = [], []
        self.finish, self.refusal = finish, refusal
        self.chat = NS(completions=NS(create=self._create))
        self.models = NS(list=self._list)

    def factory(self, key, base_url):
        self.inits.append((key, base_url))
        return self

    async def _create(self, **kw):
        self.calls.append(kw)
        if not kw.get("stream"):
            return NS(choices=[])
        body = SRS_BODY if "## Task: Document A" in kw["messages"][0]["content"] else TRANSLATION_BODY
        finish, refusal = self.finish, self.refusal

        async def gen():
            for i in range(0, len(body), 50):
                yield NS(choices=[NS(delta=NS(content=body[i:i + 50], refusal=None), finish_reason=None)])
            if refusal:
                yield NS(choices=[NS(delta=NS(content=None, refusal=refusal), finish_reason=None)])
            yield NS(choices=[NS(delta=NS(content=None, refusal=None), finish_reason=finish)])
            yield NS(choices=[])  # usage chunk
        return gen()

    async def _list(self):
        for m in ("gpt-5", "text-embedding-3-large", "tts-1", "whisper-1", "gpt-image-1", "omni-moderation-latest",
                  "gpt-4.1"):
            yield NS(id=m)


@pytest.mark.parametrize("kind, base_url, expect_url", [
    ("openai", None, None),
    ("opencode_zen", None, "https://opencode.ai/zen/v1"),
    ("opencode_go", None, "https://opencode.ai/zen/go/v1"),
    ("openai_compatible", "http://192.168.1.5:1234/v1/", "http://192.168.1.5:1234/v1"),
])
async def test_generate_with_openai_sdk_kinds(make_harness, wav, kind, base_url, expect_url):
    fake = FakeOpenAI()
    h = await make_harness(provider_clients=ProviderClients(openai_factory=fake.factory))
    p = await add_provider(h, kind=kind, base_url=base_url, model="m-1", api_key="key-1234")
    assert p["base_url"] == expect_url
    job = await done_job(h, wav)
    r = await h.client.post(f"/api/jobs/{job['id']}/documents", json={"provider_id": p["id"]})
    assert r.status_code == 200
    d = (await wait_docs(h, job["id"]))["documents"]
    assert d["status"] == "done" and len(d["files"]) == 4 and d["model"] == "m-1"
    assert fake.inits == [("key-1234", expect_url)] * 2
    systems = sorted(c["messages"][0]["content"] for c in fake.calls)
    assert systems == sorted(INSTRUCTIONS.values())          # the same frozen prompts as Claude
    assert all(c["stream"] is True and c["model"] == "m-1" for c in fake.calls)


@pytest.mark.parametrize("fake, expect", [(FakeOpenAI(finish="length"), "cut off"),
                                          (FakeOpenAI(refusal="I can't"), "document: I can't"),
                                          (FakeOpenAI(finish="content_filter"), "content filter")])
async def test_openai_failures(make_harness, wav, fake, expect):
    h = await make_harness(provider_clients=ProviderClients(openai_factory=fake.factory))
    await add_provider(h, kind="openai", model="gpt-5", api_key="k")
    job = await done_job(h, wav)
    await h.client.post(f"/api/jobs/{job['id']}/documents")
    d = (await wait_docs(h, job["id"]))["documents"]
    assert d["status"] == "failed" and expect in d["error"]


# ------------------------------------------------------------------ providers API
async def test_provider_crud_never_returns_key(make_harness):
    fake_a, fake_o = FakeAnthropic(good_response), FakeOpenAI()
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake_a.factory,
                                                            openai_factory=fake_o.factory))
    secret = "sk-ant-api03-SECRET-a1b2"
    a = await add_provider(h, kind="anthropic", api_key=secret)
    assert a == {**a, "label": "Claude", "base_url": None, "model": "claude-opus-5-5", "has_key": True,
                 "key_hint": "••••a1b2", "is_default": True, "enabled": True, "last_test": None}
    o = await add_provider(h, kind="opencode_zen", api_key="oc-key-9999", is_default=True)
    listing = await h.client.get("/api/providers")
    assert secret not in listing.text and "oc-key-9999" not in listing.text
    assert [p["is_default"] for p in listing.json()] == [False, True]

    r = await h.client.patch(f"/api/providers/{o['id']}", json={"model": "qwen3-coder", "label": "Zen"})
    assert r.json()["model"] == "qwen3-coder" and r.json()["label"] == "Zen"
    r = await h.client.patch(f"/api/providers/{a['id']}", json={"api_key": ""})
    assert r.json()["has_key"] is False and r.json()["key_hint"] is None
    assert (await h.client.patch(f"/api/providers/{a['id']}", json={"base_url": "http://x"})).status_code == 422
    assert (await h.client.post("/api/providers", json={"kind": "openai_compatible", "model": "m"})).status_code == 422
    assert (await h.client.post("/api/providers", json={"kind": "bogus"})).status_code == 422

    # test + models
    r = await h.client.post(f"/api/providers/{o['id']}/test")
    assert r.json()["last_test"]["ok"] is True and fake_o.calls[-1]["max_tokens"] == 1
    r = await h.client.post(f"/api/providers/{a['id']}/test")
    assert r.json()["last_test"] == {**r.json()["last_test"], "ok": False, "error": "no API key set"}

    # delete default -> another provider is promoted
    assert (await h.client.delete(f"/api/providers/{o['id']}")).status_code == 204
    assert (await h.client.get("/api/providers")).json()[0]["is_default"] is True
    assert (await h.client.delete(f"/api/providers/{o['id']}")).status_code == 404


async def test_anthropic_test_is_one_token(make_harness):
    fake = FakeAnthropic(good_response)
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    a = await add_provider(h, kind="anthropic", api_key="k")
    r = await h.client.post(f"/api/providers/{a['id']}/test")
    assert r.json()["last_test"]["ok"] is True
    assert fake.create_calls == [{"model": "claude-opus-5-5", "max_tokens": 1,
                                  "messages": [{"role": "user", "content": "ping"}]}]


async def test_env_keys_seed_providers_on_first_boot_only(make_harness, settings, tmp_path):
    settings.anthropic_api_key = "sk-ant-seed"
    settings.opencode_api_key = "oc-seed"
    h = await make_harness()
    kinds = [p["kind"] for p in (await h.client.get("/api/providers")).json()]
    assert kinds == ["anthropic", "opencode_zen", "opencode_go"]
    await h.client.delete(f"/api/providers/{(await h.client.get('/api/providers')).json()[0]['id']}")
    mode = os.stat(settings.db_path).st_mode & 0o777
    assert mode == 0o600
    h2 = await make_harness()                       # second boot: no re-seeding of the deleted provider
    kinds = [p["kind"] for p in (await h2.client.get("/api/providers")).json()]
    assert kinds == ["opencode_zen", "opencode_go"]


# ------------------------------------------------------------------ models catalog
async def test_models_anthropic_cached_and_refresh(make_harness):
    fake = FakeAnthropic(good_response)
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    a = await add_provider(h, kind="anthropic", api_key="k")
    r = (await h.client.get(f"/api/providers/{a['id']}/models")).json()
    assert r["source"] == "live" and r["fetched_at"]
    assert r["models"][0] == {"id": "claude-opus-5-5", "display_name": "Claude Opus 5.5", "context_tokens": 1000000,
                              "recommended": True}
    assert [m["recommended"] for m in r["models"]] == [True, False]
    assert (await h.client.get(f"/api/providers/{a['id']}/models")).json()["source"] == "cache"
    assert fake.list_calls == 1
    assert (await h.client.get(f"/api/providers/{a['id']}/models", params={"refresh": 1})).json()["source"] == "live"
    assert fake.list_calls == 2
    await h.client.patch(f"/api/providers/{a['id']}", json={"api_key": ""})
    r = await h.client.get(f"/api/providers/{a['id']}/models")
    assert r.status_code == 200 and r.json()["source"] == "builtin"                 # no key: built-in Claude list


async def test_models_openai_filters_non_chat(make_harness):
    fake = FakeOpenAI()
    h = await make_harness(provider_clients=ProviderClients(openai_factory=fake.factory))
    o = await add_provider(h, kind="openai", api_key="k")
    ids = [m["id"] for m in (await h.client.get(f"/api/providers/{o['id']}/models")).json()["models"]]
    assert ids == ["gpt-4.1", "gpt-5"]


async def test_models_opencode_public_without_key_and_custom(make_harness):
    import httpx
    seen = []

    def handler(request: httpx.Request):
        seen.append((str(request.url), request.headers.get("authorization")))
        if "bad" in str(request.url):
            return httpx.Response(401)
        return httpx.Response(200, json={"object": "list", "data": [
            {"id": "qwen3-coder", "object": "model", "context_length": 262144}, {"id": "kimi-k2", "object": "model"}]})

    h = await make_harness(provider_clients=ProviderClients(http_transport=httpx.MockTransport(handler)))
    zen = await add_provider(h, kind="opencode_zen")                       # no key yet
    go = await add_provider(h, kind="opencode_go")
    custom = await add_provider(h, kind="openai_compatible", base_url="http://lan:1234/v1", api_key="ck")
    bad = await add_provider(h, kind="openai_compatible", base_url="http://bad:1/v1", api_key="x")
    r = (await h.client.get(f"/api/providers/{zen['id']}/models")).json()
    assert [m["id"] for m in r["models"]] == ["kimi-k2", "qwen3-coder"]
    assert r["models"][1]["context_tokens"] == 262144
    await h.client.get(f"/api/providers/{go['id']}/models")
    await h.client.get(f"/api/providers/{custom['id']}/models")
    assert seen == [("https://opencode.ai/zen/v1/models", None), ("https://opencode.ai/zen/go/v1/models", None),
                    ("http://lan:1234/v1/models", "Bearer ck")]
    r = await h.client.get(f"/api/providers/{bad['id']}/models")
    assert r.status_code == 409 and r.json()["error"] == "key rejected — check the key"


async def test_models_for_unsaved_builtin_rows(make_harness):
    """QA 2026-10-21 (decision 10a): on a fresh install the OpenCode rows aren't saved yet (`new:<kind>` in the UI),
    and their public lists must still load without a key; key-only kinds answer 409, unknown ids 404."""
    import httpx
    seen = []

    def handler(request: httpx.Request):
        seen.append((str(request.url), request.headers.get("authorization")))
        return httpx.Response(200, json={"object": "list", "data": [{"id": "glm-5.1", "object": "model"}]})

    h = await make_harness(provider_clients=ProviderClients(http_transport=httpx.MockTransport(handler)))
    for kind, url in (("opencode_zen", "https://opencode.ai/zen/v1/models"),
                      ("opencode_go", "https://opencode.ai/zen/go/v1/models")):
        r = await h.client.get(f"/api/providers/new:{kind}/models")
        assert r.status_code == 200 and [m["id"] for m in r.json()["models"]] == ["glm-5.1"]
        assert seen[-1] == (url, None)
    r = await h.client.get("/api/providers/new:anthropic/models")                   # owner bug 2026-10-21
    assert r.status_code == 200 and r.json()["source"] == "builtin" and r.json()["models"][0]["id"] == "claude-opus-5-5"
    r = await h.client.get("/api/providers/new:openai/models")
    assert r.status_code == 409 and r.json()["error"] == "add a key to load models"
    assert (await h.client.get("/api/providers/new:openai_compatible/models")).status_code == 409
    assert (await h.client.get("/api/providers/new:nope/models")).status_code == 404
    assert (await h.client.get("/api/providers")).json() == []            # nothing was saved


# ------------------------------------------------------------------ model lists: builtin vs live-with-key
def test_builtin_claude_list_order():
    from whisper_app.providers import ANTHROPIC_BUILTIN
    assert [(m["id"], m["display_name"], m["context_tokens"]) for m in ANTHROPIC_BUILTIN] == [
        ("claude-opus-5-5", "Claude Opus 5.5", 1_000_000), ("claude-fable-5-1", "Claude Fable 5.1", 1_000_000),
        ("claude-sonnet-5-5", "Claude Sonnet 5.5", 1_000_000), ("claude-haiku-4-5", "Claude Haiku 4.5", 200_000),
        ("claude-opus-5", "Claude Opus 5", 1_000_000), ("claude-fable-5", "Claude Fable 5", 1_000_000),
        ("claude-opus-4-8", "Claude Opus 4.8", 1_000_000), ("claude-sonnet-5", "Claude Sonnet 5", 1_000_000)]
    assert [m["recommended"] for m in ANTHROPIC_BUILTIN] == [True] + [False] * 7


class KeyedAnthropic:
    """models.list() answers per key: restricted keys see fewer models; 'bad' keys get 401."""
    def __init__(self):
        self.keys = []

    def factory(self, key):
        outer = self

        class Models:
            async def list(self, **kw):
                outer.keys.append(key)
                if key == "bad":
                    raise anthropic.AuthenticationError("bad", response=http_response(401), body=None)
                if key == "flaky":
                    raise anthropic.InternalServerError("x", response=http_response(500), body=None)
                ids = ["claude-haiku-4-5"] if key.startswith("restricted") else ["claude-opus-5-5", "claude-haiku-4-5"]
                for i in ids:
                    yield NS(id=i, display_name=i, max_input_tokens=200_000)
        return NS(models=Models())


async def test_key_change_invalidates_cache_and_uses_new_key(make_harness):
    fake = KeyedAnthropic()
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    a = await add_provider(h, kind="anthropic", api_key="full-key-0001")
    r = (await h.client.get(f"/api/providers/{a['id']}/models")).json()
    assert r["source"] == "live" and [m["id"] for m in r["models"]] == ["claude-opus-5-5", "claude-haiku-4-5"]
    assert (await h.client.get(f"/api/providers/{a['id']}/models")).json()["source"] == "cache"
    await h.client.patch(f"/api/providers/{a['id']}", json={"api_key": "restricted-0001"})   # same last 4 chars
    r = (await h.client.get(f"/api/providers/{a['id']}/models")).json()
    assert r["source"] == "live" and [m["id"] for m in r["models"]] == ["claude-haiku-4-5"]   # exactly that key's list
    assert fake.keys == ["full-key-0001", "restricted-0001"]


async def test_rejected_key_is_409_not_a_fallback(make_harness):
    fake = KeyedAnthropic()
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    a = await add_provider(h, kind="anthropic", api_key="bad")
    r = await h.client.get(f"/api/providers/{a['id']}/models")
    assert r.status_code == 409 and r.json()["error"] == "key rejected — check the key"
    await h.client.patch(f"/api/providers/{a['id']}", json={"api_key": "flaky"})        # non-auth failure
    r = await h.client.get(f"/api/providers/{a['id']}/models")
    assert r.status_code == 200 and r.json()["source"] == "builtin"


async def test_opencode_with_key_lists_with_bearer(make_harness):
    import httpx
    seen = []

    def handler(request: httpx.Request):
        seen.append(request.headers.get("authorization"))
        ids = ["glm-5.1", "kimi-k2"] if request.headers.get("authorization") else ["glm-5.1"]
        return httpx.Response(200, json={"data": [{"id": i} for i in ids]})
    h = await make_harness(provider_clients=ProviderClients(http_transport=httpx.MockTransport(handler)))
    z = await add_provider(h, kind="opencode_zen")
    assert [m["id"] for m in (await h.client.get(f"/api/providers/{z['id']}/models")).json()["models"]] == ["glm-5.1"]
    await h.client.patch(f"/api/providers/{z['id']}", json={"api_key": "zen-secret"})
    r = (await h.client.get(f"/api/providers/{z['id']}/models")).json()
    assert r["source"] == "live" and [m["id"] for m in r["models"]] == ["glm-5.1", "kimi-k2"]
    assert seen == [None, "Bearer zen-secret"]


# ------------------------------------------------------------------ OpenCode Zen/Go identification headers
def _wire_openai(seen):
    """A real openai.AsyncOpenAI whose HTTP goes to a mock transport: captures the headers actually sent."""
    import httpx2

    def handler(request):
        seen.append({"path": request.url.path, "ua": request.headers.get("user-agent"),
                     "session": request.headers.get("x-opencode-session")})
        if request.url.path.endswith("/models"):
            return httpx2.Response(200, json={"object": "list", "data": [{"id": "glm-5.1", "object": "model"}]})
        if b'"stream":true' in request.content or b'"stream": true' in request.content:
            body = (SRS_BODY if "Document A" in request.content.decode() else TRANSLATION_BODY).replace("\n", " ")
            chunk = json.dumps({"id": "c", "object": "chat.completion.chunk", "created": 0, "model": "m",
                                "choices": [{"index": 0, "delta": {"content": body}, "finish_reason": "stop"}]})
            return httpx2.Response(200, headers={"content-type": "text/event-stream"},
                                   content=f"data: {chunk}\n\ndata: [DONE]\n\n".encode())
        return httpx2.Response(200, json={"id": "c", "object": "chat.completion", "created": 0, "model": "m",
                                          "choices": [{"index": 0, "finish_reason": "length",
                                                       "message": {"role": "assistant", "content": "p"}}]})

    def factory(key, base_url):
        return openai.AsyncOpenAI(api_key=key, base_url=base_url,
                                  http_client=httpx2.AsyncClient(transport=httpx2.MockTransport(handler)))
    return factory


@pytest.mark.parametrize("kind", ["opencode_go", "opencode_zen"])
async def test_opencode_sends_user_agent_and_session(make_harness, wav, kind):
    from whisper_app import __version__
    seen = []
    h = await make_harness(provider_clients=ProviderClients(openai_factory=_wire_openai(seen)))
    p = await add_provider(h, kind=kind, model="glm-5.1", api_key="oc-key")
    r = await h.client.post(f"/api/providers/{p['id']}/test")                       # 1-token call
    assert r.json()["last_test"]["ok"] is True, r.json()
    assert seen[-1] == {"path": seen[-1]["path"], "ua": f"whisper-asr/{__version__}",
                        "session": f"wa-provider-test-{p['id']}"}
    job = await done_job(h, wav)
    await h.client.post(f"/api/jobs/{job['id']}/documents")
    d = (await wait_docs(h, job["id"]))["documents"]
    assert d["status"] == "done", d
    gen = [x for x in seen if x["path"].endswith("/chat/completions")][1:]
    assert sorted(x["session"] for x in gen) == [f"wa-{job['id']}-srs", f"wa-{job['id']}-translation"]
    assert all(x["ua"] == f"whisper-asr/{__version__}" for x in gen)


async def test_other_kinds_get_no_opencode_headers(make_harness):
    seen = []
    h = await make_harness(provider_clients=ProviderClients(openai_factory=_wire_openai(seen)))
    for kind, extra in (("openai", {}), ("openai_compatible", {"base_url": "http://lan:1234/v1"})):
        p = await add_provider(h, kind=kind, model="m", api_key="k", **extra)
        await h.client.post(f"/api/providers/{p['id']}/test")
        assert seen[-1]["session"] is None and not (seen[-1]["ua"] or "").startswith("whisper-asr/")


def test_long_translation_parts_share_one_session():
    from whisper_app.providers import opencode_headers
    p = {"kind": "opencode_go"}
    assert opencode_headers(p, "wa-J-translation") == opencode_headers(p, "wa-J-translation")
    assert opencode_headers({"kind": "anthropic"}, "x") == {}


async def test_doc_titles_generated_at_and_backfill(make_harness, wav):
    fake = FakeAnthropic(good_response)
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    await add_provider(h, kind="anthropic", api_key="k")
    job = await done_job(h, wav)
    await h.client.post(f"/api/jobs/{job['id']}/documents")
    d = (await wait_docs(h, job["id"]))["documents"]
    titles = {(f["kind"], f["format"]): f["title"] for f in d["files"]}
    assert titles[("srs", "html")] == titles[("srs", "pdf")] == "Data Access Request & Governance Tool"
    assert titles[("translation", "html")] == "Data access tool scoping"          # its own title comment
    assert d["generated_at"] and d["generated_at"].endswith("Z")
    # translation without a title comment -> "Conversation · <date>"
    files = await h.svc.docs.save(job["id"], "translation", "<h1>Meeting Transcript — English</h1><p>x</p>")
    assert files[0]["title"].startswith("Conversation · ")
    # jobs saved before titles existed: parsed lazily from the saved HTML, then persisted
    raw = json.loads(h.svc.store.row(job["id"])["docs_files"])
    for f in raw:
        f.pop("title")
    h.svc.store.update(job["id"], docs_files=json.dumps(raw))
    d = (await h.client.get(f"/api/jobs/{job['id']}")).json()["documents"]
    titles = {(f["kind"], f["format"]): f["title"] for f in d["files"]}
    assert titles[("srs", "pdf")] == "Data Access Request & Governance Tool"
    assert titles[("translation", "html")].startswith("Conversation · ")
    assert all("title" in f for f in json.loads(h.svc.store.row(job["id"])["docs_files"]))


# ------------------------------------------------------------------ Arabic notes/requirements document
AR_BODY = """<!-- title: نظام طلبات البيانات -->
<!-- type: notes -->
<div class="runhead">محضر الاجتماع — الإصدار 0.1 مسودة</div>
<h1>نظام طلبات البيانات</h1>
<h2>5. بنود العمل</h2><div class="table-wrap"><table><tr><th>#</th><th>الإجراء</th></tr>
<tr><td>1</td><td>إرسال الأرقام عبر GoDaddy</td></tr></table></div>"""


async def test_arabic_document_beside_the_english_ones(make_harness, wav):
    fake = FakeAnthropic(lambda kw: message(AR_BODY) if "Output language: Arabic" in kw["system"][0]["text"]
                         else good_response(kw))
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    await add_provider(h, kind="anthropic", api_key="sk-ant-test-a1b2")
    job = await done_job(h, wav)
    url = f"/api/jobs/{job['id']}/documents"
    assert (await h.client.post(url, json={"lang": "fr"})).status_code == 422 and not fake.stream_calls

    await h.client.post(url)
    english = (await wait_docs(h, job["id"]))["documents"]["files"]
    assert len(english) == 4 and {f["lang"] for f in english} == {"en"}
    en_type = h.svc.store.row(job["id"])["docs_type"]
    fake.stream_calls.clear()

    for _ in range(2):                                        # a second Arabic run replaces only the Arabic files
        await h.client.post(url, json={"lang": "ar"})
        d = (await wait_docs(h, job["id"]))["documents"]
        assert d["status"] == "done", d
    assert len(fake.stream_calls) == 2                        # one call per run: no translation document
    assert h.svc.store.row(job["id"])["docs_type"] == en_type != "notes"   # the Arabic "notes" never overrides English
    system = fake.stream_calls[0]["system"][0]["text"]
    assert "## Task: Document A" in system and "Write in Arabic." in system
    assert "every document in English" not in system and "Write in English" not in system

    ar = [f for f in d["files"] if f["lang"] == "ar"]
    assert [f for f in d["files"] if f["lang"] == "en"] == english
    assert sorted(f["format"] for f in ar) == ["html", "pdf"] and all(f["kind"] == "srs" for f in ar)
    assert all(f["name"].endswith(("_AR.html", "_AR.pdf")) for f in ar)
    page = (await h.client.get(next(f["url"] for f in ar if f["format"] == "html"))).text
    assert '<html lang="ar" dir="rtl">' in page and 'content:"محضر الاجتماع — الإصدار 0.1 مسودة"' in page
    assert 'content:"صفحة " counter(page) " من "' in page and "{{VERSION}}" not in page.split("<body>")[0]
    pdf = (await h.client.get(next(f["url"] for f in ar if f["format"] == "pdf"))).content
    assert pdf.startswith(b"%PDF") and b"Arabic" in pdf

    # files stored before the field existed are English
    old = [{k: v for k, v in f.items() if k != "lang"} for f in english]
    h.svc.store.update(job["id"], docs_files=json.dumps(old))
    j = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert {f["lang"] for f in j["documents"]["files"]} == {"en"}
