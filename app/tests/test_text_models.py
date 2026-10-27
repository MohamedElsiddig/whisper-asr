"""P3.8 S5: the selectable text model (design change 37) — four sources, detection on demand only, no network.

Every HTTP call goes through an injected `httpx.MockTransport`; cloud generation uses a fake ProviderClients,
so no test reaches LM Studio/Ollama or a paid provider.
"""
import json

import httpx
import pytest

from whisper_app.db import Database
from whisper_app.providers import ProviderStore
from whisper_app.text_models import (BUILTIN_DOWNLOAD_FIRST, BUILTIN_NO_BLOCK, BUILTIN_NO_DOWNLOAD, BUILTIN_OFFLINE,
                                     BUILTIN_RUNTIME, CLOUD_TEST_CONFIRM, DEFAULT_BASE_URL, NO_MODEL, NO_PROVIDER,
                                     TextModelError, TextModelService)

DEFAULTS = {"text_model_source": "lmstudio", "text_model_base_url": "", "text_model_name": "",
            "text_model_provider_id": None, "text_model_cloud_allowed": False, "cleanup_auto": False,
            "builtin_model": None, "unload_whisper": None, "builtin_n_ctx": None}


class FakeSettings:
    def __init__(self, **kw):
        self.data = {**DEFAULTS, **kw}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


class FakeClients:
    """Stands in for ProviderClients: only the cloud path uses it."""

    def __init__(self, text="OK", models=None, fail=None):
        self.text, self.models, self.fail = text, models or [], fail
        self.calls = []

    async def generate(self, p, system, user, session=None):
        self.calls.append({"provider": p["id"], "system": system, "user": user, "session": session})
        if self.fail:
            raise self.fail
        return self.text

    async def list_models(self, p, refresh=False):
        return {"models": self.models, "fetched_at": "2026-10-23T00:00:00Z", "source": "live"}


def recorder(body, status=200):
    """A MockTransport that records requests and always answers `body`."""
    calls = []

    def handler(request):
        calls.append({"method": request.method, "url": str(request.url),
                      "json": json.loads(request.content) if request.content else None,
                      "headers": dict(request.headers)})
        return httpx.Response(status, json=body)

    return httpx.MockTransport(handler), calls


def router(routes):
    """A MockTransport that answers per URL path (everything else 404) and records each request URL."""
    calls = []

    def handler(request):
        calls.append(str(request.url))
        status, body = routes.get(request.url.path, (404, {"error": "not found"}))
        return httpx.Response(status, json=body)

    return httpx.MockTransport(handler), calls


def service(tmp_path, settings=None, transport=None, clients=None, **kw):
    db = Database(str(tmp_path / "app.db"))
    store = ProviderStore(db)
    s = settings or FakeSettings()
    svc = TextModelService(lambda: s.data, store, clients or FakeClients(), write_setting=s.set,
                           read_setting=lambda k, d=None: s.data.get(k, d),
                           http_transport=transport, **kw)
    return svc, s, store, db


# ---------------------------------------------------------------- #44: the worker's text_model block
def cuda_block(**over) -> dict:
    """The CUDA worker's `/health` `text_model` block, as the live worker sends it on the 8 GB laptop card
    (3B/7B rows, 16K context, nothing downloaded). `over` replaces top-level keys, `models` the rows."""
    block = {
        "supported": True, "band": "swap", "reason": "8.0 GB VRAM · fits if Whisper is unloaded",
        "mem_kind": "vram", "gpu_name": "NVIDIA GeForce RTX 4070 Laptop GPU",
        "total_mb": 8188, "free_mb": 7694, "used_mb": 196, "need_mb": 4912, "min_total_mb": 6000,
        "tight_total_mb": 11500, "large_total_mb": 16000, "headroom_mb": 4500,
        "whisper_mb": None, "whisper_worst_mb": 2944, "n_ctx": 16384, "max_input_chars": 31744,
        "safe_batch_chars": 15104,
        "context_options": [
            {"n_ctx": 8192, "kv_mb": 576, "total_mb": 2636, "default": False, "active": False},
            {"n_ctx": 16384, "kv_mb": 1152, "total_mb": 3212, "default": True, "active": True},
            {"n_ctx": 32768, "kv_mb": 2304, "total_mb": 4364, "default": False, "active": False}],
        "runtime": {"name": "llama.cpp", "installed": True, "error": None, "n_ctx": 16384,
                    "n_ctx_options": [8192, 16384, 32768], "max_input_chars": 31744, "safe_batch_chars": 15104},
        "model": "text-qwen2.5-3b-q4", "loaded": None, "evicted_whisper": False,
        "unload_whisper": True, "unload_default": True,
        "models": [{"id": "text-qwen2.5-3b-q4", "label": "qwen2.5-3b-instruct", "quant": "Q4_K_M",
                    "size_bytes": 2104932768, "peak_mb": 3212, "need_mb": 4912, "kv_mb": 1152,
                    "min_total_mb": 6000, "installed": False, "default": True, "allowed": True,
                    "download": {"status": "idle", "bytes": 0, "total": None, "error": None}},
                   {"id": "text-qwen2.5-7b-q4", "label": "qwen2.5-7b-instruct", "quant": "Q4_K_M",
                    "size_bytes": 4683073632, "peak_mb": 6874, "need_mb": 8574, "kv_mb": 1792,
                    "min_total_mb": 16000, "installed": False, "default": False,
                    "allowed": over.get("total_mb", 8188) >= 16000,
                    "download": {"status": "idle", "bytes": 0, "total": None, "error": None}}],
    }
    block.update(over)
    return block


def installed_block(**over) -> dict:
    """The same block with the 3B downloaded (the clean-up can run)."""
    base = cuda_block(**over)
    base["models"] = [{**m, "installed": True} if m["default"] else m for m in base["models"]]
    return base


def with_block(tmp_path, block, **kw):
    return service(tmp_path, builtin_block=(lambda: block), **kw)


class FakeActions:
    """Stands in for the worker's lifecycle routes: records the calls, raises whatever a test sets."""

    def __init__(self, fail=None):
        self.calls = []
        self.fail = fail
        self.refreshed = 0

    async def action(self, name, model_id=None):
        self.calls.append((name, model_id))
        if self.fail:
            raise self.fail
        return {"ok": True}

    async def refresh(self):
        self.refreshed += 1



# ---------------------------------------------------------------- configuration + sources
def test_state_makes_no_request(tmp_path):
    def boom(request):
        raise AssertionError(f"detection must not run on page load: {request.url}")

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(boom))
    state = svc.state()
    assert state["source"] == "lmstudio" and state["base_url"] == DEFAULT_BASE_URL["lmstudio"]
    assert state["model"] == "" and state["ready"] is False and state["reason"] == NO_MODEL
    assert [x["id"] for x in state["sources"]] == ["lmstudio", "ollama", "builtin", "cloud"]
    # #44: with no block (this service has no worker callback at all) Built-in is unavailable, honestly
    builtin = next(x for x in state["sources"] if x["id"] == "builtin")
    assert builtin["available"] is False and builtin["reason"] == BUILTIN_OFFLINE
    assert state["builtin"]["available"] is False and state["builtin"]["band"] == "unknown"
    # cloud needs a saved provider with a key
    cloud = next(x for x in state["sources"] if x["id"] == "cloud")
    assert cloud["available"] is False and cloud["reason"] == NO_PROVIDER
    db.close()


def test_sources_and_ready_with_a_builtin_worker(tmp_path):
    svc, s, _store, db = with_block(tmp_path, installed_block())
    builtin = next(x for x in svc.sources() if x["id"] == "builtin")
    assert builtin["available"] is True and builtin["reason"] is None
    assert svc.ready() == (False, NO_MODEL)          # LM Studio is selected but no model is chosen
    s.set("text_model_source", "builtin")
    assert svc.config()["base_url"] is None          # not a local-source field
    assert svc.ready() == (True, None)
    assert svc.features()["builtin_text_model"] is True
    db.close()


def test_builtin_state_names_why_there_is_no_block(tmp_path):
    """The band is the worker's; when it sends no block the app says why instead of guessing a platform."""
    svc, s, _store, db = service(tmp_path, builtin_state=lambda: (False, BUILTIN_OFFLINE))
    assert svc.ready() == (False, NO_MODEL)          # LM Studio is selected; Built-in is not the current source
    s.set("text_model_source", "builtin")
    assert svc.ready() == (False, BUILTIN_OFFLINE)
    builtin = next(x for x in svc.sources() if x["id"] == "builtin")
    assert builtin["available"] is False and builtin["reason"] == BUILTIN_OFFLINE
    assert svc.features()["builtin_text_model"] is False
    # online, but a worker that predates #44: its own honest reason, never the old "runs on the Mac" line
    svc2, s2, _store2, db2 = service(tmp_path / "old", builtin_state=lambda: (False, BUILTIN_NO_BLOCK))
    s2.set("text_model_source", "builtin")
    assert svc2.ready() == (False, BUILTIN_NO_BLOCK)
    db.close()
    db2.close()


def test_base_url_is_kept_per_source(tmp_path):
    """Switching LM Studio ↔ Ollama and back must not lose a custom URL (finding 8)."""
    svc, s, _store, db = service(tmp_path)
    svc.update({"base_url": "http://host.docker.internal:4321/v1"})       # LM Studio, custom
    svc.update({"source": "ollama"})
    assert svc.config()["base_url"] == DEFAULT_BASE_URL["ollama"]        # Ollama was never customised
    svc.update({"base_url": "http://host.docker.internal:11435/v1"})
    assert s.data["text_model_base_urls"] == {"lmstudio": "http://host.docker.internal:4321/v1",
                                              "ollama": "http://host.docker.internal:11435/v1"}
    svc.update({"source": "lmstudio"})
    assert svc.config()["base_url"] == "http://host.docker.internal:4321/v1"   # the custom URL came back
    svc.update({"source": "ollama"})
    assert svc.config()["base_url"] == "http://host.docker.internal:11435/v1"
    # "" restores the current source's default, and leaves the other one alone
    svc.update({"base_url": ""})
    assert svc.config()["base_url"] == DEFAULT_BASE_URL["ollama"]
    assert s.data["text_model_base_urls"] == {"lmstudio": "http://host.docker.internal:4321/v1"}
    # cloud/builtin keep the local URLs for when a local source is selected again
    svc.update({"source": "cloud"})
    assert svc.config()["base_url"] is None
    svc.update({"source": "lmstudio"})
    assert svc.config()["base_url"] == "http://host.docker.internal:4321/v1"
    db.close()


async def test_probe_uses_the_saved_url_of_each_source(tmp_path):
    transport, calls = recorder({"data": []})
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"base_url": "http://a.local:1/v1"})                       # LM Studio, custom
    svc.update({"source": "ollama", "base_url": "http://b.local:2/v1"})   # Ollama, custom
    svc.update({"source": "lmstudio"})
    await svc.probe("ollama")
    assert calls[-1]["url"] == "http://b.local:2/v1/models"
    await svc.probe("lmstudio")
    assert calls[-1]["url"] == "http://a.local:1/v1/models"
    db.close()


# ---------------------------------------------------------------- /v1 normalisation (live bug 2026-10-24)
@pytest.mark.parametrize("typed", ["http://192.168.1.50:1234", "http://192.168.1.50:1234/",
                                   "http://192.168.1.50:1234/v1", "http://192.168.1.50:1234/v1/",
                                   "http://192.168.1.50:1234/api/v1", "http://192.168.1.50:1234/api/v1/"])
async def test_base_url_without_v1_lists_the_models_and_is_never_doubled(tmp_path, typed):
    """LM Studio shows `http://host:1234` but serves `/v1/models`: the pasted URL must still list models."""
    transport, calls = router({"/v1/models": (200, {"data": [{"id": "qwen2.5-7b-instruct"}]}),
                               "/api/v1/models": (200, {"data": [{"id": "qwen2.5-7b-instruct"}]})})
    svc, s, _store, db = service(tmp_path, transport=transport)
    expected = "http://192.168.1.50:1234" + ("/api/v1" if "/api" in typed else "/v1")
    assert svc.update({"base_url": typed})["base_url"] == expected        # state shows the normalised URL
    assert s.data["text_model_base_urls"] == {"lmstudio": expected}       # and the stored map holds it
    out = await svc.probe("lmstudio")
    assert out["base_url"] == expected
    assert out["running"] is True and out["detail"] is None
    assert [m["id"] for m in out["models"]] == ["qwen2.5-7b-instruct"]
    assert calls == [expected + "/models"]                               # one call, no doubled /v1
    db.close()


async def test_a_legacy_saved_url_without_v1_is_normalised_on_read(tmp_path):
    """A URL saved before this rule (the live bug) is fixed without re-saving it."""
    transport, calls = recorder({"data": [{"id": "qwen2.5-7b-instruct"}]})
    svc, s, _store, db = service(tmp_path, transport=transport)
    s.set("text_model_base_urls", {"lmstudio": "http://192.168.1.50:1234"})
    assert svc.config()["base_url"] == "http://192.168.1.50:1234/v1"
    assert svc.state()["base_url"] == "http://192.168.1.50:1234/v1"
    out = await svc.probe("lmstudio")
    assert calls[0]["url"] == "http://192.168.1.50:1234/v1/models"
    assert out["running"] is True and len(out["models"]) == 1
    # the legacy single-value setting is normalised too
    s.data.pop("text_model_base_urls")
    s.set("text_model_base_url", "http://192.168.1.50:1234/")
    assert svc.config()["base_url"] == "http://192.168.1.50:1234/v1"
    db.close()


async def test_a_wrong_path_is_reported_when_the_server_answers_at_its_root(tmp_path):
    transport, calls = router({"/": (200, {"ok": True})})          # the server is up; only its root answers
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"base_url": "http://192.168.1.50:1234/wrong"})
    out = await svc.probe("lmstudio")
    assert out["running"] is True and out["models"] == []          # not a silent empty list
    assert "is running" in out["detail"] and "404" in out["detail"] and "/v1" in out["detail"]
    assert out["base_url"] == "http://192.168.1.50:1234/wrong/v1"
    assert calls == ["http://192.168.1.50:1234/wrong/v1/models", "http://192.168.1.50:1234/"]
    db.close()


async def test_a_server_that_answers_nowhere_is_not_running(tmp_path):
    transport, _calls = router({})                                 # 404 everywhere
    svc, _s, _store, db = service(tmp_path, transport=transport)
    out = await svc.probe("lmstudio")
    assert out["running"] is False and out["models"] == []
    assert out["detail"] == "host.docker.internal:1234 answered 404"
    db.close()


async def test_generate_uses_the_normalised_v1_url(tmp_path):
    transport, calls = router({"/v1/chat/completions": (200, {"choices": [{"message": {"content": "ok"}}]})})
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"base_url": "http://192.168.1.50:1234", "model": "qwen2.5-7b-instruct"})
    assert await svc.generate("s", "u") == "ok"
    assert calls == ["http://192.168.1.50:1234/v1/chat/completions"]
    db.close()


def test_update_validates_and_saves(tmp_path):
    svc, s, store, db = service(tmp_path)
    out = svc.update({"source": "ollama", "model": "qwen2.5:7b"})
    assert out["source"] == "ollama" and out["model"] == "qwen2.5:7b"
    assert out["base_url"] == DEFAULT_BASE_URL["ollama"] and s.data["text_model_name"] == "qwen2.5:7b"
    with pytest.raises(TextModelError) as e:
        svc.update({"source": "not-a-source"})
    assert e.value.status == 422
    with pytest.raises(TextModelError):
        svc.update({"base_url": "ftp://host/models"})
    with pytest.raises(TextModelError) as e:
        svc.update({"provider_id": "nope"})
    assert e.value.status == 422
    with pytest.raises(TextModelError):
        svc.update({"cloud_allowed": "yes"})
    # the chosen provider must exist; clearing it is allowed
    p = store.create(kind="openai_compatible", base_url="http://p.local/v1", model="m", api_key="k")
    svc.update({"source": "cloud", "provider_id": p["id"], "cloud_allowed": True})
    assert svc.config()["cloud_allowed"] is True and svc.ready() == (True, None)
    svc.update({"provider_id": ""})
    assert svc.config()["provider_id"] is None
    db.close()


def test_cloud_is_ready_only_when_allowed(tmp_path):
    svc, s, store, db = service(tmp_path)
    store.create(kind="openai_compatible", base_url="http://p.local/v1", model="m", api_key="k")
    s.set("text_model_source", "cloud")
    assert svc.ready() == (False, "Cloud clean-up is off (turn it on in System → Wording).")
    s.set("text_model_cloud_allowed", True)
    assert svc.ready() == (True, None)
    db.close()


# ---------------------------------------------------------------- detection (on demand)
async def test_probe_reports_a_running_local_server(tmp_path):
    transport, calls = recorder({"data": [{"id": "qwen2.5-7b-instruct", "context_length": 32768},
                                          {"id": "llama-3.1-8b"}]})
    svc, _s, _store, db = service(tmp_path, transport=transport)
    out = await svc.probe("lmstudio")
    assert out["running"] is True and out["detail"] is None
    assert [m["id"] for m in out["models"]] == ["llama-3.1-8b", "qwen2.5-7b-instruct"]
    assert out["models"][1]["context_tokens"] == 32768
    assert calls[0]["url"] == DEFAULT_BASE_URL["lmstudio"] + "/models"
    assert calls[0]["headers"]["authorization"] == "Bearer lm-studio"
    # Ollama has no key
    calls.clear()
    await svc.probe("ollama")
    assert calls[0]["url"] == DEFAULT_BASE_URL["ollama"] + "/models"
    assert "authorization" not in calls[0]["headers"]
    db.close()


async def test_probe_not_running_is_reported_not_raised(tmp_path):
    def down(request):
        raise httpx.ConnectError("connection refused")

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(down))
    out = await svc.probe("lmstudio")
    assert out["running"] is False and out["models"] == []
    assert out["detail"] == "No answer from host.docker.internal:1234 — is the local server on?"
    db.close()


async def test_detection_is_cached_and_refresh_bypasses_the_cache(tmp_path):
    transport, calls = recorder({"data": [{"id": "a"}]})
    svc, _s, _store, db = service(tmp_path, transport=transport)
    await svc.probe("lmstudio")
    again = await svc.probe("lmstudio")
    assert again["cached"] is True and len(calls) == 1
    await svc.probe("lmstudio", refresh=True)
    assert len(calls) == 2
    assert await svc.models("lmstudio") == [{"id": "a", "name": "a", "context_tokens": None, "loaded": None}]
    db.close()


async def test_probe_cloud_lists_provider_models(tmp_path):
    clients = FakeClients(models=[{"id": "gpt-x", "display_name": "GPT X", "context_tokens": 128000}])
    svc, s, store, db = service(tmp_path, clients=clients)
    store.create(kind="openai_compatible", base_url="http://p.local/v1", model="gpt-x", api_key="k")
    s.set("text_model_source", "cloud")
    out = await svc.probe("cloud")
    assert out["running"] is True and out["models"] == [
        {"id": "gpt-x", "name": "GPT X", "context_tokens": 128000, "loaded": None}]
    db.close()


async def test_probe_builtin_uses_the_worker_health(tmp_path):
    svc, s, _store, db = with_block(tmp_path, installed_block())
    out = await svc.probe("builtin")
    assert out["available"] is True and out["running"] is True and out["band"] == "swap"
    assert out["models"][0]["id"] == "text-qwen2.5-3b-q4" and out["models"][0]["loaded"] is False
    assert out["models"][1]["key"] == "7b" and out["models"][1]["installed"] is False
    s.set("text_model_source", "builtin")
    assert svc.ready() == (True, None)
    db.close()


# ---------------------------------------------------------------- generation + test
async def test_generate_local_sends_the_configured_model(tmp_path):
    transport, calls = recorder({"choices": [{"message": {"content": "cleaned"}}]})
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"source": "ollama", "base_url": "http://host.docker.internal:11434/v1", "model": "qwen2.5:7b"})
    text = await svc.generate("system text", "user text", max_tokens=123, timeout=30)
    assert text == "cleaned"
    body = calls[0]["json"]
    assert body["model"] == "qwen2.5:7b" and body["max_tokens"] == 123 and body["temperature"] == 0
    assert body["messages"] == [{"role": "system", "content": "system text"},
                                {"role": "user", "content": "user text"}]
    assert calls[0]["url"] == "http://host.docker.internal:11434/v1/chat/completions"
    db.close()


async def test_generate_local_errors_are_friendly(tmp_path):
    svc, _s, _store, db = service(tmp_path, transport=recorder({"error": {"message": "bad model"}}, status=400)[0])
    svc.update({"model": "nope"})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 502 and "400" in str(e.value) and "bad model" in str(e.value)
    # nothing configured: 409 before any request
    svc.update({"model": ""})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 409 and str(e.value) == NO_MODEL
    db.close()


def thinking_server(answers):
    """A MockTransport for an LM Studio that thinks: each request takes the next `answers` entry, which is
    `("reasoning", text)`, `("content", text)` or `("status", code, body)`. Records every request body."""
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        step = answers[min(len(calls) - 1, len(answers) - 1)]
        if step[0] == "status":
            return httpx.Response(step[1], json=step[2])
        if step[0] == "reasoning":
            # what LM Studio's qwen3.5-2b really answers: 200, every token in reasoning_content, empty content
            return httpx.Response(200, json={"choices": [{"message": {"content": "",
                                                                     "reasoning_content": step[1]},
                                                         "finish_reason": "length"}],
                                             "usage": {"completion_tokens_details": {"reasoning_tokens": 64}}})
        return httpx.Response(200, json={"choices": [{"message": {"content": step[1]},
                                                     "finish_reason": "stop"}]})

    return httpx.MockTransport(handler), calls


async def test_a_reasoning_only_answer_is_retried_with_reasoning_off(tmp_path):
    """Measured on the owner's LM Studio (2026-10-27): HTTP 200, content "", finish_reason "length" and every
    token in reasoning_content. One retry with `reasoning_effort: "none"` makes that model answer."""
    transport, calls = thinking_server([("reasoning", "The user wants the lines cleaned. Let me think…"),
                                        ("content", "[1] Hello\n[2] world")])
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"model": "qwen3.5-2b"})
    assert await svc.generate("s", "[1] hello\n[2] world", max_tokens=64) == "[1] Hello\n[2] world"
    assert len(calls) == 2
    assert "reasoning_effort" not in calls[0]          # a server that doesn't know the field never sees it
    assert calls[1]["reasoning_effort"] == "none"
    assert calls[1]["model"] == "qwen3.5-2b" and calls[1]["messages"] == calls[0]["messages"]
    db.close()


async def test_a_model_that_only_ever_thinks_fails_with_a_sentence_that_names_it(tmp_path):
    transport, calls = thinking_server([("reasoning", "thinking…")])
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"model": "qwen3.5-2b"})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u", max_tokens=64)
    assert e.value.status == 502
    message = str(e.value)
    assert message == ("qwen3.5-2b returned only reasoning text and no answer. Turn thinking off in LM Studio "
                       "(or pick a model that answers without reasoning) and try again.")
    assert len(calls) == 1 + 1                          # exactly one retry, never a loop
    # Ollama names itself, not LM Studio
    svc.http_transport = thinking_server([("reasoning", "thinking…")])[0]
    svc.update({"source": "ollama", "model": "qwen3.5:2b"})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert "Turn thinking off in Ollama" in str(e.value) and "qwen3.5:2b" in str(e.value)
    db.close()


async def test_a_normal_answer_sends_no_reasoning_effort(tmp_path):
    transport, calls = thinking_server([("content", "cleaned")])
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"model": "qwen3.5-2b"})
    assert await svc.generate("s", "u") == "cleaned"
    assert len(calls) == 1 and "reasoning_effort" not in calls[0]
    db.close()


async def test_a_retry_the_server_refuses_reports_the_reasoning_problem(tmp_path):
    """A 400 on the retry (a server that rejects the field) must not replace the real cause with a status."""
    transport, calls = thinking_server([("reasoning", "thinking…"),
                                        ("status", 400, {"error": {"message": "unknown field reasoning_effort"}})])
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"model": "qwen3.5-2b"})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 502
    assert "returned only reasoning text and no answer" in str(e.value)
    assert "400" not in str(e.value) and "unknown field" not in str(e.value)
    assert e.value.remote_status is None            # our own status, not the server's
    assert len(calls) == 2
    db.close()


def flaky_retry_server(failure):
    """A server that thinks on the first request and then fails the retry with `failure` (an httpx exception)."""
    calls = []

    def handler(request):
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return httpx.Response(200, json={"choices": [{"message": {"content": "",
                                                                     "reasoning_content": "thinking…"},
                                                         "finish_reason": "length"}]})
        raise failure

    return httpx.MockTransport(handler), calls


async def test_a_timed_out_retry_keeps_its_own_timeout_sentence(tmp_path):
    """W1: a retry that times out is a 504 about the timeout, not "turn thinking off in LM Studio"."""
    transport, calls = flaky_retry_server(httpx.ReadTimeout("timed out"))
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"model": "qwen3.5-2b"})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u", timeout=300)
    assert e.value.status == 504
    # the retry is capped at 60 s, so the sentence names that, not the batch's 300 s
    assert str(e.value) == "host.docker.internal:1234 did not answer within 60 s"
    assert "thinking" not in str(e.value)
    assert len(calls) == 2
    db.close()


async def test_a_retry_that_cannot_connect_keeps_its_connection_sentence(tmp_path):
    transport, calls = flaky_retry_server(httpx.ConnectError("refused"))
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"model": "qwen3.5-2b"})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 502
    assert str(e.value) == ("No answer from host.docker.internal:1234 — is the local server on? (ConnectError)")
    assert "thinking" not in str(e.value)
    assert len(calls) == 2
    db.close()


async def test_a_token_starved_answer_is_retried_and_named_in_its_failure(tmp_path):
    """`finish_reason: "length"` with nothing in content (and no reasoning key) is the same dead end: retry
    once, then say the reply ran out of room instead of blaming reasoning text."""
    transport, calls = thinking_server([("status", 200, {"choices": [{"message": {"content": ""},
                                                                     "finish_reason": "length"}]})])
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"model": "m"})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert len(calls) == 2 and calls[1]["reasoning_effort"] == "none"
    assert "m ran out of room before it wrote an answer" in str(e.value)
    db.close()


async def test_an_empty_answer_without_reasoning_is_not_retried(tmp_path):
    """The retry is for a thinking model only: a plain empty answer keeps the old sentence, one request."""
    transport, calls = thinking_server([("content", "   ")])
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"model": "m"})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert str(e.value) == "the model returned no text" and len(calls) == 1
    db.close()


async def test_generate_builtin_and_its_unavailability(tmp_path):
    calls = []

    async def builtin(system, user, max_tokens, timeout, model=None, unload_whisper=None):
        calls.append({"system": system, "user": user, "max_tokens": max_tokens, "model": model,
                      "unload_whisper": unload_whisper})
        return "built-in answer"

    svc, s, _store, db = with_block(tmp_path, installed_block(), builtin_fn=builtin)
    s.set("text_model_source", "builtin")
    assert await svc.generate("s", "u", max_tokens=64) == "built-in answer"
    # the saved model's worker id and the saved switch go with it (None = the worker's defaults)
    assert calls == [{"system": "s", "user": "u", "max_tokens": 64, "model": "text-qwen2.5-3b-q4",
                      "unload_whisper": None}]
    # a 7B card: the saved key resolves to that row's id (the display label is the row's, not the key)
    big = installed_block(total_mb=24576, band="room", reason="24.0 GB VRAM · both models fit")
    big["models"] = [{**m, "installed": True} for m in big["models"]]
    svc_big, s_big, _store_b, db_b = with_block(tmp_path / "big", big, builtin_fn=builtin)
    s_big.set("text_model_source", "builtin")
    s_big.set("builtin_model", "7b")
    s_big.set("unload_whisper", False)
    await svc_big.generate("s", "u")
    assert calls[-1]["model"] == "text-qwen2.5-7b-q4" and calls[-1]["unload_whisper"] is False
    assert svc_big.state()["builtin"]["model"] == "7b"
    db_b.close()
    # a card with no room: refused with the worker's own verdict, and the worker is never called
    svc2, s2, _store2, db2 = with_block(tmp_path / "small", cuda_block(
        band="off", total_mb=4000, reason="4.0 GB VRAM · too small for the clean-up model"), builtin_fn=builtin)
    s2.set("text_model_source", "builtin")
    with pytest.raises(TextModelError) as e:
        await svc2.generate("s", "u")
    assert e.value.status == 409 and "too small" in str(e.value)
    assert len(calls) == 2
    db.close()
    db2.close()


async def test_builtin_needs_the_model_downloaded(tmp_path):
    svc, s, _store, db = with_block(tmp_path, cuda_block())      # nothing installed yet
    s.set("text_model_source", "builtin")
    assert svc.ready() == (False, BUILTIN_DOWNLOAD_FIRST)
    assert svc.sources()[2]["available"] is True                 # the card may still be chosen (to download)
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 409 and str(e.value) == BUILTIN_DOWNLOAD_FIRST
    db.close()


async def test_builtin_needs_a_runtime_the_worker_can_load(tmp_path):
    """`supported:false` (the live image without the llama wheel): the card is eligible, a clean-up is not."""
    svc, s, _store, db = with_block(tmp_path, installed_block(
        supported=False, runtime={"name": "llama.cpp", "installed": False,
                                  "error": "ModuleNotFoundError: No module named 'llama_cpp'"}))
    s.set("text_model_source", "builtin")
    assert svc.ready() == (False, BUILTIN_RUNTIME)
    assert svc.sources()[2]["available"] is True                 # download still works without the runtime
    db.close()


async def test_builtin_busy_is_a_409_not_a_502(tmp_path):
    """The worker is transcribing: it answers 409 and the card says to retry, not "the model failed"."""
    from whisper_app.worker_client import WorkerBusy

    async def busy(system, user, max_tokens, timeout, model=None, unload_whisper=None):
        raise WorkerBusy("busy: a transcription is running")

    svc, s, _store, db = with_block(tmp_path, installed_block(), builtin_fn=busy)
    s.set("text_model_source", "builtin")
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 409 and "transcribing right now" in str(e.value)
    db.close()


async def test_builtin_vram_507_keeps_the_numbers_and_the_card_error(tmp_path):
    """#44d: a worker 507 is surfaced with its numbers and remembered, so the card's red block can show them."""
    from whisper_app.worker_client import WorkerStatusError

    body = {"error": "vram_insufficient", "need_mb": 4912, "free_mb": 700,
            "holders": [{"name": "large-v3-turbo", "mb": 1546}],
            "message": "Not enough VRAM to load the clean-up model. Whisper holds 1.5 GB of this card's 8.0 GB."}

    async def short(system, user, max_tokens, timeout, model=None, unload_whisper=None):
        raise WorkerStatusError("worker 507: vram_insufficient", 507, body)

    svc, s, _store, db = with_block(tmp_path, installed_block(), builtin_fn=short)
    s.set("text_model_source", "builtin")
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 507 and e.value.payload["need_mb"] == 4912
    assert "Whisper holds 1.5 GB" in str(e.value)
    state = svc.state()
    assert state["builtin"]["error"].startswith("Not enough VRAM")
    assert state["builtin"]["error_detail"]["free_mb"] == 700
    assert state["builtin"]["error_detail"]["holders"] == [{"name": "large-v3-turbo", "mb": 1546}]
    # the fix the block asks for (turn the tick on) clears it
    svc.update({"unload_whisper": True})
    assert svc.state()["builtin"]["error"] is None
    db.close()


async def test_generate_cloud_is_opt_in(tmp_path):
    clients = FakeClients(text="cloud answer")
    svc, s, store, db = service(tmp_path, clients=clients)
    p = store.create(kind="openai_compatible", base_url="http://p.local/v1", model="m", api_key="k")
    s.set("text_model_source", "cloud")
    s.set("text_model_provider_id", p["id"])
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 409 and "off" in str(e.value)
    assert clients.calls == []                        # nothing left the machine
    s.set("text_model_cloud_allowed", True)
    assert await svc.generate("s", "u") == "cloud answer"
    assert clients.calls[0]["session"] == "wa-textmodel"
    db.close()


async def test_test_reports_a_result_never_raises_a_call_error(tmp_path):
    transport, calls = recorder({"choices": [{"message": {"content": "OK"}}]})
    svc, _s, _store, db = service(tmp_path, transport=transport)
    out = await svc.test()
    assert out["ok"] is False and out["error"] == NO_MODEL and calls == []      # nothing configured: no call
    svc.update({"model": "qwen2.5-7b-instruct"})
    out = await svc.test()
    assert out["ok"] is True and out["source"] == "lmstudio" and out["model"] == "qwen2.5-7b-instruct"
    assert len(calls) == 1 and calls[0]["json"]["max_tokens"] == 8
    db.close()


async def test_test_failure_is_a_result(tmp_path):
    svc, _s, _store, db = service(tmp_path, transport=recorder({"error": "boom"}, status=500)[0])
    svc.update({"model": "m"})
    out = await svc.test()
    assert out["ok"] is False and "500" in out["error"] and out["sec"] >= 0
    db.close()


async def test_cloud_test_needs_the_confirm(tmp_path):
    """A test against a provider is billed and leaves the machine: the same per-action confirm as a clean-up."""
    calls = []
    clients = FakeClients(text="OK")
    svc, s, store, db = service(tmp_path, clients=clients)
    store.create(kind="openai_compatible", base_url="http://p.local/v1", model="m", api_key="k")
    s.set("text_model_source", "cloud")
    s.set("text_model_cloud_allowed", True)
    with pytest.raises(TextModelError) as e:
        await svc.test()
    assert e.value.status == 409 and str(e.value) == CLOUD_TEST_CONFIRM
    assert clients.calls == []                      # nothing left the machine
    out = await svc.test(confirm_cloud=True)
    assert out["ok"] is True and len(clients.calls) == 1
    db.close()


# ---------------------------------------------------------------- #44: the built-in block (forwards, never recomputes)
def test_the_builtin_block_is_the_workers_forwarded(tmp_path):
    svc, _s, _store, db = with_block(tmp_path, cuda_block())
    b = svc.state()["builtin"]
    assert b["available"] is True and b["supported"] is True
    assert b["band"] == "swap" and b["reason"] == "8.0 GB VRAM · fits if Whisper is unloaded"
    assert (b["mem_kind"], b["total_mb"], b["free_mb"], b["need_mb"]) == ("vram", 8188, 7694, 4912)
    assert b["headroom_mb"] == 4500 and b["whisper_worst_mb"] == 2944
    assert b["gpu_name"] == "NVIDIA GeForce RTX 4070 Laptop GPU"
    assert b["model"] == "3b" and b["unload_whisper"] is True and b["unload_default"] is True
    assert b["risk"] is False and b["evicted_whisper"] is False and b["loaded"] is None
    assert [m["key"] for m in b["models"]] == ["3b", "7b"]
    assert b["models"][0] == {
        "id": "text-qwen2.5-3b-q4", "label": "qwen2.5-3b-instruct", "key": "3b", "default": True,
        "quant": "Q4_K_M", "size_bytes": 2104932768, "peak_mb": 3212, "need_mb": 4912, "kv_mb": 1152,
        "min_total_mb": 6000, "installed": False,
        "download": {"status": "idle", "bytes": 0, "total": None, "error": None}}
    # the 7B is listed but refused by the worker's own `allowed:false`, with the #44b sentence
    assert b["models"][1]["disabled_reason"] == "7B needs 16 GB VRAM — this card has 8.0 GB."
    db.close()


@pytest.mark.parametrize("band", ["off", "swap", "room", "unknown", "nonsense"])
def test_every_band_is_forwarded_never_recomputed(tmp_path, band):
    svc, _s, _store, db = with_block(tmp_path, cuda_block(band=band, reason=f"worker says {band}"))
    b = svc.builtin()
    assert b["band"] == (band if band in ("off", "swap", "room") else "unknown")
    assert b["reason"] == f"worker says {band}"
    assert b["available"] is (band in ("swap", "room"))
    db.close()


def test_risk_is_the_apps_own_answer_on_a_swap_card(tmp_path):
    """44c: the tick off on a `swap` card is accepted, and the state says it may fail."""
    svc, s, _store, db = with_block(tmp_path, installed_block())
    assert svc.builtin()["unload_whisper"] is True          # the band's default, from the worker
    s.set("text_model_source", "builtin")
    s.set("unload_whisper", False)
    b = svc.builtin()
    assert b["unload_whisper"] is False and b["risk"] is True
    assert svc.ready() == (True, None)                      # accepted, not refused
    # on a `room` card the switch is not needed: never a risk
    svc2, s2, _store2, db2 = with_block(tmp_path / "room", installed_block(total_mb=24576, band="room"))
    s2.set("unload_whisper", False)
    assert svc2.builtin()["risk"] is False
    db.close()
    db2.close()


def test_context_options_and_the_16k_default_are_the_workers(tmp_path):
    """44f: the card renders the worker's own n_ctx/options; the app only stores the preference."""
    svc, s, _store, db = with_block(tmp_path, cuda_block())
    b = svc.builtin()
    assert b["n_ctx"] == 16384 and b["n_ctx_saved"] is None
    assert [(o["n_ctx"], o["kv_mb"], o["total_mb"], o["default"], o["active"]) for o in b["context_options"]] == [
        (8192, 576, 2636, False, False), (16384, 1152, 3212, True, True), (32768, 2304, 4364, False, False)]
    assert b["runtime"]["n_ctx"] == 16384 and b["runtime"]["n_ctx_options"] == [8192, 16384, 32768]
    assert b["runtime"]["safe_batch_chars"] == 15104 and b["runtime"]["max_input_chars"] == 31744
    # a worker that can fetch the model has no "can't download" sentence to show
    assert b["download_supported"] is True and b["download_reason"] is None
    # the app saves the owner's choice; `n_ctx` stays what the worker actually runs (TEXT_N_CTX)
    svc.update({"builtin_n_ctx": 8192})
    assert svc.builtin()["n_ctx_saved"] == 8192 and svc.builtin()["n_ctx"] == 16384
    svc.update({"builtin_n_ctx": None})
    assert s.data["builtin_n_ctx"] is None
    with pytest.raises(TextModelError) as e:
        svc.update({"builtin_n_ctx": 4096})
    assert e.value.status == 422
    db.close()


def test_seven_b_is_refused_below_16_gb_with_the_cards_sentence(tmp_path):
    svc, s, _store, db = with_block(tmp_path, cuda_block(total_mb=12288, band="room",
                                                          reason="12.0 GB VRAM · both models fit"))
    with pytest.raises(TextModelError) as e:
        svc.update({"builtin_model": "7b"})
    assert e.value.status == 409
    assert str(e.value) == "7B needs 16 GB VRAM — this card has 12.0 GB."
    assert s.data["builtin_model"] is None                  # nothing was stored
    assert svc.builtin()["models"][1]["disabled_reason"] == "7B needs 16 GB VRAM — this card has 12.0 GB."
    # a 16 GB card takes it
    block = cuda_block(total_mb=16384, band="room")
    svc2, s2, _store2, db2 = with_block(tmp_path / "16gb", block)
    svc2.update({"builtin_model": "7b"})
    assert s2.data["builtin_model"] == "7b" and svc2.builtin()["model"] == "7b"
    # the same saved choice on a smaller card later: not ready, and the sentence names the reason
    block["total_mb"] = 12288
    block["models"][1]["allowed"] = False
    s2.set("text_model_source", "builtin")
    assert svc2.ready() == (False, "7B needs 16 GB VRAM — this card has 12.0 GB.")
    db.close()
    db2.close()


def test_builtin_settings_round_trip_through_the_service(tmp_path):
    svc, s, _store, db = with_block(tmp_path, installed_block())
    out = svc.update({"builtin_model": "3b", "unload_whisper": False, "builtin_n_ctx": 32768})
    assert (s.data["builtin_model"], s.data["unload_whisper"], s.data["builtin_n_ctx"]) == ("3b", False, 32768)
    assert out["builtin"]["model"] == "3b" and out["builtin"]["unload_whisper"] is False
    assert out["builtin"]["n_ctx_saved"] == 32768
    # nulls clear back to the worker's defaults
    out = svc.update({"builtin_model": None, "unload_whisper": None, "builtin_n_ctx": None})
    assert s.data["builtin_model"] is None and s.data["unload_whisper"] is None
    assert out["builtin"]["model"] == "3b" and out["builtin"]["unload_whisper"] is True
    for bad in ({"builtin_model": "9b"}, {"unload_whisper": "yes"}, {"builtin_n_ctx": 4096}):
        with pytest.raises(TextModelError) as e:
            svc.update(bad)
        assert e.value.status == 422
    db.close()


async def test_builtin_actions_reach_the_worker_and_return_the_state(tmp_path):
    acts = FakeActions()
    svc, _s, _store, db = service(tmp_path, builtin_block=(lambda: cuda_block()),
                                  builtin_action=acts.action, builtin_refresh=acts.refresh)
    await svc.builtin_action("download")
    assert acts.calls == [("download", "text-qwen2.5-3b-q4")]     # the saved/default row's worker id
    await svc.builtin_action("download", "7b")
    assert acts.calls[-1] == ("download", "text-qwen2.5-7b-q4")
    await svc.builtin_action("cancel")
    await svc.builtin_action("unload")
    await svc.builtin_action("delete", "3b")
    assert acts.calls[2:] == [("cancel", None), ("unload", None), ("delete", "text-qwen2.5-3b-q4")]
    assert acts.refreshed == 5                                     # every route answers with fresh /health
    with pytest.raises(TextModelError) as e:
        await svc.builtin_action("download", "9b")
    assert e.value.status == 422
    db.close()


async def test_builtin_action_errors_pass_the_workers_code_and_numbers(tmp_path):
    from whisper_app.worker_client import WorkerBusy, WorkerError, WorkerStatusError

    for error, status in ((WorkerBusy("busy: the GPU is transcribing right now"), 409),
                          (WorkerStatusError("worker 404: text model not installed", 404, {"error": "x"}), 404),
                          (WorkerError("worker unreachable"), 502)):
        svc, _s, _store, db = service(tmp_path / f"e{status}", builtin_block=(lambda: cuda_block()),
                                     builtin_action=FakeActions(fail=error).action,
                                     builtin_refresh=FakeActions().refresh)
        with pytest.raises(TextModelError) as e:
            await svc.builtin_action("unload")
        assert e.value.status == status
        db.close()
    body = {"error": "vram_insufficient", "need_mb": 4912, "free_mb": 700, "holders": [],
            "message": "Not enough VRAM to load the clean-up model."}
    svc, _s, _store, db = service(tmp_path / "507", builtin_block=(lambda: installed_block()),
                                  builtin_action=FakeActions(fail=WorkerStatusError("worker 507", 507,
                                                                                   body)).action)
    with pytest.raises(TextModelError) as e:
        await svc.builtin_action("download")
    assert e.value.status == 507 and e.value.payload["need_mb"] == 4912
    db.close()


def test_a_mac_reports_unified_memory_through_the_same_block(tmp_path):
    """Owner decision 8: the Mac keeps the same bands on unified memory (`/health` `text_model`, mem_kind)."""
    mac = cuda_block(band="room", total_mb=24576, mem_kind="unified", gpu_name=None,
                     reason="24.0 GB unified memory · both models fit", unload_default=False,
                     unload_whisper=False)
    svc, s, _store, db = with_block(tmp_path, mac)
    b = svc.builtin()
    assert b["available"] is True and b["band"] == "room" and b["mem_kind"] == "unified"
    assert b["unload_whisper"] is False and b["risk"] is False   # `room`: the switch is not needed
    s.set("unload_whisper", False)
    assert svc.builtin()["risk"] is False
    db.close()


# ---------------------------------------------------------------- the worker clients' #44 routes
async def test_openai_compat_worker_forwards_the_block_and_the_text_routes():
    """The CUDA worker dials through `OpenAICompatWorker`: /health keeps its `text_model`, and the four
    lifecycle routes + generate are spoken. No server, no GPU: a MockTransport."""
    from whisper_app.worker_client import OpenAICompatWorker, WorkerStatusError

    seen = []

    def handler(request):
        seen.append((request.method, str(request.url),
                     json.loads(request.content) if request.content else None))
        path = request.url.path
        if path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "large-v3-turbo"}]})
        if path == "/health":
            return httpx.Response(200, json={
                "status": "ok", "backend": "cuda", "device": "cuda", "models_root": "/models",
                "max_loaded": 2, "loaded_models": [], "models": [{"id": "large-v3-turbo", "present": True}],
                "text_model": cuda_block()})
        if path == "/api/system":
            return httpx.Response(200, json={"vram_used_mb": 100, "vram_total_mb": 8188, "gpu": "RTX",
                                             "models_root": "/models", "max_loaded": 2})
        if path == "/text/generate":
            return httpx.Response(200, json={"text": "ok", "model": "text-qwen2.5-3b-q4", "sec": 1.0,
                                             "evicted_whisper": True, "risk": False})
        if path == "/text/download":
            return httpx.Response(202, json={"download": {"status": "running", "bytes": 0, "total": 1}})
        if path == "/text/download/cancel":
            return httpx.Response(200, json={"download": {"status": "cancelled"}})
        if path == "/text/unload":
            return httpx.Response(200, json={"ok": True, "loaded": False})
        if path == "/text/context":
            n_ctx = json.loads(request.content)["n_ctx"]
            return httpx.Response(200, json={"ok": True, "n_ctx": n_ctx, "previous_n_ctx": 16384,
                                             "unloaded": False, "evicted_whisper": False,
                                             "text_model": {"n_ctx": n_ctx}})
        if path == "/text/model":
            return httpx.Response(200, json={"ok": True, "removed": "text-qwen2.5-3b-q4"})
        return httpx.Response(404, json={"error": "not found"})

    w = OpenAICompatWorker("http://w.local:9000/v1", None, "large-v3-turbo",
                           transport=httpx.MockTransport(handler))
    h = await w.health()
    assert h["text_model"]["band"] == "swap"                 # forwarded, not recomputed
    assert await w.text_generate("s", "u", max_tokens=8, model="text-qwen2.5-3b-q4",
                                 unload_whisper=True) == "ok"
    assert seen[-1] == ("POST", "http://w.local:9000/text/generate",
                        {"system": "s", "user": "u", "max_tokens": 8, "model": "text-qwen2.5-3b-q4",
                         "unload_whisper": True})
    assert (await w.text_download("text-qwen2.5-3b-q4"))["download"]["status"] == "running"
    assert (await w.text_cancel_download())["download"]["status"] == "cancelled"
    assert (await w.text_unload())["loaded"] is False
    assert (await w.text_context(8192))["n_ctx"] == 8192
    assert seen[-1] == ("POST", "http://w.local:9000/text/context", {"n_ctx": 8192})
    assert (await w.text_delete("text-qwen2.5-3b-q4"))["removed"] == "text-qwen2.5-3b-q4"
    assert [s[0] for s in seen[-5:]] == ["POST", "POST", "POST", "POST", "DELETE"]
    await w.aclose()

    def short(request):
        return httpx.Response(507, json={"error": "vram_insufficient", "need_mb": 4912, "free_mb": 700,
                                         "holders": [{"name": "large-v3-turbo", "mb": 1546}],
                                         "message": "Not enough VRAM to load the clean-up model."})

    w2 = OpenAICompatWorker("http://w.local:9000/v1", None, "large-v3-turbo",
                            transport=httpx.MockTransport(short))
    with pytest.raises(WorkerStatusError) as e:
        await w2.text_generate("s", "u")
    assert e.value.status == 507 and e.value.body["free_mb"] == 700
    await w2.aclose()


async def test_native_worker_client_text_routes():
    """The Mac's `WorkerClient` speaks the same block and routes (mlx-lm behind them)."""
    from whisper_app.worker_client import WorkerBusy, WorkerClient, WorkerStatusError

    seen = []

    def handler(request):
        seen.append((request.method, request.url.path,
                     json.loads(request.content) if request.content else None))
        if request.url.path == "/text/generate":
            return httpx.Response(200, json={"text": "hello", "model": "mlx-community/x", "sec": 1.0})
        if request.url.path == "/text/download":
            return httpx.Response(202, json={"download": {"status": "running"}})
        if request.url.path == "/text/model":
            return httpx.Response(409, json={"error": "busy: the GPU is transcribing right now", "busy": True})
        return httpx.Response(200, json={"ok": True})

    w = WorkerClient("http://w.local:9001", "token", transport=httpx.MockTransport(handler))
    assert await w.text_generate("s", "u", max_tokens=4) == "hello"
    assert seen[-1][2] == {"system": "s", "user": "u", "max_tokens": 4}     # no model / switch defaults sent
    assert (await w.text_download())["download"]["status"] == "running"
    assert seen[-1][2] == {}                                                # None -> the worker's default
    assert (await w.text_unload())["ok"] is True
    assert (await w.text_context(16384))["ok"] is True
    assert seen[-1][1] == "/text/context" and seen[-1][2] == {"n_ctx": 16384}
    with pytest.raises(WorkerBusy):
        await w.text_delete("text-qwen2.5-3b-q4")
    await w.aclose()

    def boom(request):
        return httpx.Response(413, json={"error": "user is too long for this model's 16384-token context"})

    w2 = WorkerClient("http://w.local:9001", "token", transport=httpx.MockTransport(boom))
    with pytest.raises(WorkerStatusError) as e:
        await w2.text_generate("s", "u")
    assert e.value.status == 413 and "too long" in str(e.value)
    await w2.aclose()


# ---------------------------------------------------------------- the API
async def test_api_get_makes_no_request_and_put_saves(h, monkeypatch):
    def boom(request):
        raise AssertionError("GET /api/textmodel must not call a model")

    monkeypatch.setattr(h.svc.text_models, "http_transport", httpx.MockTransport(boom))
    r = await h.client.get("/api/textmodel")
    assert r.status_code == 200
    body = r.json()
    assert body["source"] == "lmstudio" and body["ready"] is False and body["reason"] == NO_MODEL
    assert "sources" in body and "base_url" in body

    r = await h.client.put("/api/textmodel", json={"source": "ollama", "model": "qwen2.5:7b"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "ollama" and body["model"] == "qwen2.5:7b" and body["ready"] is True
    assert (await h.client.get("/api/settings")).json()["text_model_source"] == "ollama"
    assert (await h.client.get("/api/textmodel")).json()["model"] == "qwen2.5:7b"

    assert (await h.client.put("/api/textmodel", json={"source": "nope"})).status_code == 422
    assert (await h.client.put("/api/textmodel", json={"base_url": "not a url"})).status_code == 422
    assert (await h.client.put("/api/textmodel", json={"provider_id": "nope"})).status_code == 422


async def test_api_models_route_detects_on_demand(h, monkeypatch):
    transport, calls = recorder({"data": [{"id": "qwen2.5-7b-instruct"}]})
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    r = await h.client.get("/api/textmodel/models?source=lmstudio")
    assert r.status_code == 200
    body = r.json()
    assert body["running"] is True and body["models"][0]["id"] == "qwen2.5-7b-instruct"
    assert len(calls) == 1
    # the cache: a second call does not hit the server
    assert (await h.client.get("/api/textmodel/models?source=lmstudio")).json()["cached"] is True
    assert len(calls) == 1
    r = await h.client.get("/api/textmodel/models?source=lmstudio&refresh=1")
    assert r.json()["cached"] is False and len(calls) == 2
    assert (await h.client.get("/api/textmodel/models?source=nope")).status_code == 422
    # built-in: from the worker's health, no HTTP
    r = await h.client.get("/api/textmodel/models?source=builtin")
    assert r.status_code == 200 and r.json()["available"] is True
    assert r.json()["models"][0]["id"] == h.worker.text_model
    # cloud with no provider
    r = await h.client.get("/api/textmodel/models?source=cloud")
    assert r.json()["available"] is False and r.json()["detail"] == NO_PROVIDER


async def test_api_test_route(h, monkeypatch):
    transport, calls = recorder({"choices": [{"message": {"content": "OK"}}]})
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    assert (await h.client.post("/api/textmodel/test")).json()["error"] == NO_MODEL
    await h.client.put("/api/textmodel", json={"model": "qwen2.5-7b-instruct"})
    r = await h.client.post("/api/textmodel/test")
    assert r.status_code == 200 and r.json()["ok"] is True
    assert len(calls) == 1


async def test_api_get_carries_the_builtin_block_and_asks_the_worker_nothing(h):
    """The card's whole built-in state comes from the worker's last /health: no generate, no download."""
    h.worker.text_calls.clear()
    h.worker.text_download_calls.clear()
    r = await h.client.get("/api/textmodel")
    assert r.status_code == 200
    b = r.json()["builtin"]
    assert b["available"] is True and b["band"] == "room" and b["mem_kind"] == "unified"
    assert b["model"] == "3b" and b["models"][0]["installed"] is True
    assert h.worker.text_calls == [] and h.worker.text_download_calls == []
    assert h.worker.text_delete_calls == []
    # the same GET twice is still read-only (nothing accumulates)
    await h.client.get("/api/textmodel")
    assert h.worker.text_calls == []


async def test_api_test_with_the_builtin_source_calls_the_workers_generate(h):
    """The card's Test sends `{source:"builtin"}`: that panel is tested, the saved choice is not changed."""
    assert (await h.client.get("/api/textmodel")).json()["source"] == "lmstudio"
    r = await h.client.post("/api/textmodel/test", json={"source": "builtin"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["source"] == "builtin"
    assert body["model"] == "qwen2.5-3b-instruct"           # the worker row's label, not an empty name
    assert len(h.worker.text_calls) == 1
    call = h.worker.text_calls[0]
    assert call["max_tokens"] == 8 and call["user"] == "ping"
    assert call["model"] == h.worker.text_model
    assert (await h.client.get("/api/textmodel")).json()["source"] == "lmstudio"
    assert (await h.client.post("/api/textmodel/test", json={"source": "nope"})).status_code == 422


async def test_api_builtin_download_cancel_unload_and_delete(h):
    r = await h.client.post("/api/textmodel/builtin/download", json={"model": "3b"})
    assert r.status_code == 202
    assert h.worker.text_download_calls == [h.worker.text_model]
    assert r.json()["builtin"]["models"][0]["download"]["status"] == "running"
    r = await h.client.post("/api/textmodel/builtin/download/cancel")
    assert r.status_code == 200
    assert r.json()["builtin"]["models"][0]["download"]["status"] == "cancelled"
    r = await h.client.post("/api/textmodel/builtin/unload")
    assert r.status_code == 200 and h.worker.text_unloads == 1
    assert "builtin" in r.json()
    r = await h.client.delete("/api/textmodel/builtin/model?model=3b")
    assert r.status_code == 200 and h.worker.text_delete_calls == [h.worker.text_model]
    # an unknown card key is a 422, not a worker call
    assert (await h.client.post("/api/textmodel/builtin/download", json={"model": "9b"})).status_code == 422
    assert h.worker.text_download_calls == [h.worker.text_model]


async def test_api_builtin_errors_pass_the_workers_code_and_numbers(h):
    from whisper_app.worker_client import WorkerStatusError

    h.worker.text_route_error = WorkerStatusError(
        "worker 409: busy: the GPU is transcribing right now", 409, {"error": "busy: the GPU is transcribing",
                                                                    "busy": True})
    r = await h.client.post("/api/textmodel/builtin/unload")
    assert r.status_code == 409 and "transcribing" in r.json()["error"]
    h.worker.text_route_error = WorkerStatusError(
        "worker 507: vram_insufficient", 507,
        {"error": "vram_insufficient", "need_mb": 4912, "free_mb": 700, "holders": [],
         "message": "Not enough VRAM to load the clean-up model."})
    r = await h.client.post("/api/textmodel/builtin/download", json={"model": "3b"})
    assert r.status_code == 507
    body = r.json()
    assert body["need_mb"] == 4912 and body["free_mb"] == 700           # the numbers reach the card
    assert body["error"].startswith("Not enough VRAM")


async def test_api_put_refuses_7b_below_16gb_with_the_cards_sentence(h):
    h.worker.text_block = cuda_block(total_mb=12288, band="room", reason="12.0 GB VRAM · both models fit")
    await h.svc.health.refresh()
    r = await h.client.put("/api/textmodel", json={"builtin_model": "7b"})
    assert r.status_code == 409
    assert r.json()["error"] == "7B needs 16 GB VRAM — this card has 12.0 GB."
    assert (await h.client.get("/api/settings")).json()["builtin_model"] is None
    # a 16 GB card takes it, and the state round-trips
    h.worker.text_block = cuda_block(total_mb=16384, band="room", reason="16.0 GB VRAM · both models fit")
    await h.svc.health.refresh()
    r = await h.client.put("/api/textmodel", json={"builtin_model": "7b"})
    assert r.status_code == 200 and r.json()["builtin"]["model"] == "7b"
    assert (await h.client.get("/api/settings")).json()["builtin_model"] == "7b"
    assert (await h.client.put("/api/textmodel", json={"builtin_model": "9b"})).status_code == 422
    assert (await h.client.put("/api/textmodel", json={"builtin_n_ctx": 4000})).status_code == 422
    assert (await h.client.put("/api/textmodel", json={"unload_whisper": "no"})).status_code == 422
    # round trip through the API, then back to the worker's default
    r = await h.client.put("/api/textmodel", json={"unload_whisper": False, "builtin_n_ctx": 8192})
    body = r.json()["builtin"]
    assert body["unload_whisper"] is False and body["n_ctx_saved"] == 8192
    assert body["risk"] is False                       # `room`: the switch is not needed
    h.worker.text_block = cuda_block(band="swap", unload_default=True)      # an 8 GB card: off is a risk
    await h.svc.health.refresh()
    body = (await h.client.get("/api/textmodel")).json()["builtin"]
    assert body["unload_whisper"] is False and body["risk"] is True
    body = (await h.client.put("/api/textmodel", json={"unload_whisper": None,
                                                       "builtin_n_ctx": None})).json()["builtin"]
    assert body["n_ctx_saved"] is None and body["unload_whisper"] is True


async def test_api_cloud_test_needs_the_confirm(h, monkeypatch):
    sent = []

    async def reply(system, user, max_tokens=None, timeout=None):
        sent.append(user)
        return "OK"

    h.svc.providers.create(kind="openai_compatible", base_url="http://p.local/v1", model="m", api_key="k")
    await h.client.put("/api/textmodel", json={"source": "cloud", "cloud_allowed": True})
    monkeypatch.setattr(h.svc.text_models, "generate", reply)
    r = await h.client.post("/api/textmodel/test")
    assert r.status_code == 409 and CLOUD_TEST_CONFIRM in r.json()["error"]
    assert sent == []
    r = await h.client.post("/api/textmodel/test", json={"confirm_cloud": True})
    assert r.status_code == 200 and r.json()["ok"] is True and sent == ["ping"]


async def test_health_features_block(h):
    body = (await h.client.get("/api/health")).json()
    assert body["features"]["builtin_text_model"] is True
    assert body["features"]["cloud_text_model"] is False
    assert body["features"]["text_model_source"] == "lmstudio"


# The vendored CUDA worker's /health before stage 2 of #44 (no `text_model` block at all).
CUDA_HEALTH = {
    "status": "ok", "model": "large-v3-turbo", "device": "cuda", "compute_type": "float16",
    "loaded": True, "max_loaded": 2, "idle_unload_min": 5, "models_root": "/models",
    "models": [{"id": "large-v3-turbo", "name": "large-v3-turbo", "present": True, "loaded": True,
                "size_bytes": 1_621_668_947, "default": True, "downloadable": True}],
    "loaded_models": ["large-v3-turbo"], "vram_free_mb": 512,
    "download": {"status": "idle", "model_id": None},
}


async def test_a_worker_without_the_block_says_so(h, monkeypatch):
    """A worker that predates #44 publishes no `text_model`: Built-in is unavailable, and the reason is honest
    (never the old "Built-in runs on the Mac" platform rule)."""
    async def cuda_health():
        return dict(CUDA_HEALTH)

    monkeypatch.setattr(h.worker, "health", cuda_health)
    body = (await h.client.get("/api/health")).json()
    assert body["worker"]["device"] == "cuda"
    assert body["features"]["builtin_text_model"] is False
    state = (await h.client.get("/api/textmodel")).json()
    builtin = next(x for x in state["sources"] if x["id"] == "builtin")
    assert builtin["available"] is False and builtin["reason"] == BUILTIN_NO_BLOCK
    # selecting it is refused with that reason, and the worker is never asked
    await h.client.put("/api/textmodel", json={"source": "builtin"})
    state = (await h.client.get("/api/textmodel")).json()
    assert state["ready"] is False and state["reason"] == BUILTIN_NO_BLOCK
    assert state["builtin"]["band"] == "unknown" and state["builtin"]["models"] == []
    assert (await h.client.post("/api/textmodel/test")).json()["error"] == BUILTIN_NO_BLOCK
    assert h.worker.text_calls == []


async def test_builtin_availability_follows_the_workers_block(h):
    """#44a: the card (the worker's block) decides, not the platform. No block -> unavailable, honestly."""
    h.svc.health.online, h.svc.health.last = True, {"backend": "cuda"}
    assert h.svc.text_models.builtin_available() is False
    assert h.svc.text_models.builtin_state() == (False, BUILTIN_NO_BLOCK)
    h.svc.health.last = {"backend": "cuda", "text_model": cuda_block()}
    assert h.svc.text_models.builtin_available() is True          # an 8 GB CUDA card is eligible (swap)
    h.svc.health.last = {"backend": "mlx", "text_model": cuda_block(band="room", total_mb=24576)}
    assert h.svc.text_models.builtin_available() is True
    h.svc.health.last = {"backend": "mlx", "text_model": cuda_block(band="off", total_mb=4000)}
    assert h.svc.text_models.builtin_available() is False
    # offline: no snapshot at all, so the reason names that
    h.svc.health.online = False
    assert h.svc.text_models.builtin_state() == (False, BUILTIN_OFFLINE)


# ---------------------------------------------------------------- the owner's Mac (C1: the native worker's block)
def native_block(**over) -> dict:
    """What `worker/worker.py::text_model_block()` publishes (#44 C1) — a 36 GB Mac on unified memory.

    Mirrors the native worker's own test (`worker/test_worker.py`: "health publishes the text_model block"),
    which is where the shape is asserted against the real builder; here it is what the app receives."""
    block = {
        "supported": True, "band": "room", "reason": "36.0 GB unified memory · both models fit",
        "mem_kind": "unified", "gpu_name": "Apple M5 Max",
        "total_mb": 36864, "free_mb": 21_000, "need_mb": None, "min_total_mb": None, "headroom_mb": None,
        "whisper_mb": None, "whisper_worst_mb": None,
        "n_ctx": 16384, "max_input_chars": 31744, "safe_batch_chars": 15104, "context_options": [],
        "runtime": {"name": "mlx-lm", "package": "mlx-lm", "version": "0.28.0", "installed": True,
                    "gpu_offload": None, "wired": True, "n_ctx": 16384, "n_ctx_default": 16384,
                    "n_ctx_options": [8192, 16384, 32768], "max_input_chars": 31744, "safe_batch_chars": 15104,
                    "error": None},
        "model": "mlx-community/Qwen2.5-3B-Instruct-4bit",
        "models": [{"id": "mlx-community/Qwen2.5-3B-Instruct-4bit", "label": "Qwen2.5-3B-Instruct-4bit",
                    "quant": "4bit", "size_bytes": 2_100_000_000, "peak_mb": None, "need_mb": None,
                    "kv_mb": None, "min_total_mb": None, "installed": True, "default": True, "allowed": True,
                    "download": {"status": "idle", "bytes": 0, "total": None, "error": None}}],
        "download_supported": False,
        "download": {"status": "idle", "model_id": None, "bytes": 0, "total": None, "error": None},
        "loaded": None, "evicted_whisper": False, "unload_whisper": False, "unload_default": False,
        "error": None,
    }
    block.update(over)
    return block


async def test_the_native_mac_block_makes_builtin_available_and_ready(h):
    """C1: the owner's Mac publishes `text_model` now, so Built-in is available, not ready:false/409."""
    h.worker.text_block = native_block()
    await h.svc.health.refresh()
    state = (await h.client.get("/api/textmodel")).json()
    b = state["builtin"]
    assert b["available"] is True and b["supported"] is True
    assert b["band"] == "room" and b["mem_kind"] == "unified"
    assert b["reason"] == "36.0 GB unified memory · both models fit"
    assert (b["total_mb"], b["free_mb"]) == (36864, 21_000)
    assert b["model"] == "3b"                                     # the card's key, from the worker's id
    assert b["models"][0]["installed"] is True
    assert b["models"][0]["label"] == "Qwen2.5-3B-Instruct-4bit"
    assert b["n_ctx"] == 16384 and b["n_ctx_saved"] is None
    assert b["runtime"]["n_ctx_options"] == [8192, 16384, 32768]
    assert b["unload_whisper"] is False and b["unload_default"] is False and b["risk"] is False
    assert b["context_pending"] is False and b["download_supported"] is False
    # W2: the card's "why there is no Download button" sentence comes from the app, not from the web
    assert b["download_reason"] == BUILTIN_NO_DOWNLOAD
    # a clean-up can run right now: the health feature, the sources list and the display row all agree
    assert (await h.client.get("/api/health")).json()["features"]["builtin_text_model"] is True
    assert next(s for s in state["sources"] if s["id"] == "builtin")["available"] is True
    info = h.svc._builtin_text_info()
    assert info == {"installed": True, "model": "Qwen2.5-3B-Instruct-4bit", "loaded": None}
    await h.client.put("/api/textmodel", json={"source": "builtin"})
    state = (await h.client.get("/api/textmodel")).json()
    assert state["ready"] is True and state["reason"] is None


async def test_a_native_worker_is_never_asked_to_download_the_model(h):
    """The Mac has no `/text/download`: say that instead of sending the card at a 404."""
    h.worker.text_block = native_block(models=[{**native_block()["models"][0], "installed": False}])
    await h.svc.health.refresh()
    assert (await h.client.get("/api/textmodel")).json()["builtin"]["available"] is True
    r = await h.client.post("/api/textmodel/builtin/download", json={"model": "3b"})
    assert r.status_code == 409
    assert "copy it into the worker's models folder" in r.json()["error"]
    assert h.worker.text_download_calls == []


# ---------------------------------------------------------------- 44f: the context is pushed, not just saved
async def test_api_put_pushes_the_context_to_the_worker(h):
    r = await h.client.put("/api/textmodel", json={"builtin_n_ctx": 32768})
    assert r.status_code == 200, r.text
    assert h.worker.text_context_calls == [32768]
    b = r.json()["builtin"]
    assert b["n_ctx_saved"] == 32768
    assert b["n_ctx"] == 32768                                    # the worker really switched
    assert b["context_pending"] is False
    assert (await h.client.get("/api/settings")).json()["builtin_n_ctx"] == 32768
    # clearing the preference does not push anything: the worker keeps the context it runs
    h.worker.text_context_calls.clear()
    b = (await h.client.put("/api/textmodel", json={"builtin_n_ctx": None})).json()["builtin"]
    assert h.worker.text_context_calls == []
    assert b["n_ctx_saved"] is None and b["n_ctx"] == 32768
    assert (await h.client.put("/api/textmodel", json={"builtin_n_ctx": 4096})).status_code == 422
    assert h.worker.text_context_calls == []


async def test_a_refused_context_is_not_saved(h):
    from whisper_app.worker_client import WorkerBusy, WorkerStatusError

    h.worker.text_context_error = WorkerBusy("busy: a transcription is running")
    r = await h.client.put("/api/textmodel", json={"builtin_n_ctx": 8192})
    assert r.status_code == 409 and "transcription" in r.json()["error"]
    assert (await h.client.get("/api/settings")).json()["builtin_n_ctx"] is None
    h.worker.text_context_error = WorkerStatusError(
        "worker 507: vram_insufficient", 507,
        {"error": "vram_insufficient", "need_mb": 4567, "free_mb": 700, "holders": [],
         "message": "Not enough VRAM to load the clean-up model."})
    r = await h.client.put("/api/textmodel", json={"builtin_n_ctx": 32768})
    assert r.status_code == 507 and r.json()["need_mb"] == 4567
    assert (await h.client.get("/api/settings")).json()["builtin_n_ctx"] is None


async def test_an_unreachable_worker_still_saves_the_context_and_says_so(h):
    from whisper_app.worker_client import WorkerOffline

    h.worker.text_block = native_block()          # a real worker publishes the context it runs
    await h.svc.health.refresh()
    h.worker.text_context_error = WorkerOffline("unreachable at w.local:9001")
    r = await h.client.put("/api/textmodel", json={"builtin_n_ctx": 8192})
    assert r.status_code == 200, r.text
    b = r.json()["builtin"]
    assert b["n_ctx_saved"] == 8192
    assert b["n_ctx"] == 16384                                    # what the worker still runs
    assert b["context_pending"] is True                           # saved, not applied yet
    assert (await h.client.get("/api/settings")).json()["builtin_n_ctx"] == 8192


async def test_a_worker_from_before_the_context_route_keeps_the_preference(h):
    """An app updated before its worker: `POST /text/context` 404s. Save the choice, never a 502 on the card."""
    from whisper_app.worker_client import WorkerStatusError

    h.worker.text_block = native_block()
    await h.svc.health.refresh()
    h.worker.text_context_error = WorkerStatusError("worker 404: not found", 404, {"error": "not found"})
    r = await h.client.put("/api/textmodel", json={"builtin_n_ctx": 8192})
    assert r.status_code == 200, r.text
    b = r.json()["builtin"]
    assert b["n_ctx_saved"] == 8192 and b["n_ctx"] == 16384 and b["context_pending"] is True


async def test_no_worker_row_still_saves_the_context_and_says_pending(h):
    """W1: a fresh Linux install has no worker row. The push must fail like its sibling routes
    (`WorkerOffline`), not with an AttributeError that turns the PUT into a 500."""
    h.svc.db.execute("DELETE FROM workers")
    assert h.svc.workers.rows() == []
    r = await h.client.put("/api/textmodel", json={"builtin_n_ctx": 32768})
    assert r.status_code == 200, r.text
    b = r.json()["builtin"]
    assert b["n_ctx_saved"] == 32768
    assert b["context_pending"] is True                   # saved, with no worker to apply it
    assert (await h.client.get("/api/settings")).json()["builtin_n_ctx"] == 32768


def test_an_unknown_worker_context_is_pending_not_applied(tmp_path):
    """W3: a worker that publishes no `n_ctx` (null) proves nothing, so the saved choice is not "applied"."""
    block = cuda_block(n_ctx=None)
    svc, _s, _store, db = with_block(tmp_path, block, settings=FakeSettings(builtin_n_ctx=32768))
    assert svc.builtin()["n_ctx"] is None
    assert svc.builtin()["context_pending"] is True
    block["n_ctx"] = 32768                                 # the same context: applied
    assert svc.builtin()["context_pending"] is False
    block["n_ctx"] = 16384                                 # another context: not applied
    assert svc.builtin()["context_pending"] is True
    db.close()
