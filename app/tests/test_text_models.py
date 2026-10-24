"""P3.8 S5: the selectable text model (design change 37) — four sources, detection on demand only, no network.

Every HTTP call goes through an injected `httpx.MockTransport`; cloud generation uses a fake ProviderClients,
so no test reaches LM Studio/Ollama or a paid provider.
"""
import json

import httpx
import pytest

from whisper_app.db import Database
from whisper_app.providers import ProviderStore
from whisper_app.text_models import (BUILTIN_OFFLINE, BUILTIN_UNAVAILABLE, CLOUD_TEST_CONFIRM,
                                     DEFAULT_BASE_URL, NO_MODEL, NO_PROVIDER, TextModelError, TextModelService)

DEFAULTS = {"text_model_source": "lmstudio", "text_model_base_url": "", "text_model_name": "",
            "text_model_provider_id": None, "text_model_cloud_allowed": False, "cleanup_auto": False}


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


# ---------------------------------------------------------------- configuration + sources
def test_state_makes_no_request(tmp_path):
    def boom(request):
        raise AssertionError(f"detection must not run on page load: {request.url}")

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(boom))
    state = svc.state()
    assert state["source"] == "lmstudio" and state["base_url"] == DEFAULT_BASE_URL["lmstudio"]
    assert state["model"] == "" and state["ready"] is False and state["reason"] == NO_MODEL
    assert [x["id"] for x in state["sources"]] == ["lmstudio", "ollama", "builtin", "cloud"]
    # o1: Built-in is unavailable when the worker says so (CUDA), with the reason on the button
    builtin = next(x for x in state["sources"] if x["id"] == "builtin")
    assert builtin["available"] is False and builtin["reason"] == BUILTIN_UNAVAILABLE
    # cloud needs a saved provider with a key
    cloud = next(x for x in state["sources"] if x["id"] == "cloud")
    assert cloud["available"] is False and cloud["reason"] == NO_PROVIDER
    db.close()


def test_sources_and_ready_with_a_builtin_worker(tmp_path):
    svc, s, _store, db = service(tmp_path, builtin_state=lambda: (True, None),
                                 builtin_info=lambda: {"installed": True, "model": "qwen2.5-3b-instruct"})
    builtin = next(x for x in svc.sources() if x["id"] == "builtin")
    assert builtin["available"] is True and builtin["reason"] is None
    assert svc.ready() == (False, NO_MODEL)          # LM Studio is selected but no model is chosen
    s.set("text_model_source", "builtin")
    assert svc.config()["base_url"] is None          # not a local-source field
    assert svc.ready() == (True, None)
    assert svc.features()["builtin_text_model"] is True
    db.close()


def test_builtin_state_reason_distinguishes_cuda_from_offline(tmp_path):
    svc, s, _store, db = service(tmp_path, builtin_state=lambda: (False, BUILTIN_OFFLINE))
    assert svc.ready() == (False, NO_MODEL)          # LM Studio is selected; Built-in is not the current source
    s.set("text_model_source", "builtin")
    assert svc.ready() == (False, BUILTIN_OFFLINE)
    builtin = next(x for x in svc.sources() if x["id"] == "builtin")
    assert builtin["available"] is False and builtin["reason"] == BUILTIN_OFFLINE
    assert svc.features()["builtin_text_model"] is False
    db.close()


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
    svc, s, _store, db = service(
        tmp_path, builtin_state=lambda: (True, None),
        builtin_info=lambda: {"installed": True, "model": "qwen2.5-3b-instruct", "size_bytes": 2_100_000_000,
                              "loaded": False})
    out = await svc.probe("builtin")
    assert out["available"] is True and out["running"] is True
    assert out["models"][0]["id"] == "qwen2.5-3b-instruct" and out["models"][0]["loaded"] is False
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


async def test_generate_builtin_and_its_unavailability(tmp_path):
    calls = []

    async def builtin(system, user, max_tokens, timeout):
        calls.append({"system": system, "user": user, "max_tokens": max_tokens})
        return "built-in answer"

    svc, s, _store, db = service(tmp_path, builtin_fn=builtin, builtin_state=lambda: (True, None))
    s.set("text_model_source", "builtin")
    assert await svc.generate("s", "u", max_tokens=64) == "built-in answer"
    assert calls == [{"system": "s", "user": "u", "max_tokens": 64}]
    # a CUDA machine: refused with the VRAM reason, and the worker is never called
    svc2, s2, _store2, db2 = service(tmp_path / "cuda", builtin_fn=builtin,
                                     builtin_state=lambda: (False, BUILTIN_UNAVAILABLE))
    s2.set("text_model_source", "builtin")
    with pytest.raises(TextModelError) as e:
        await svc2.generate("s", "u")
    assert e.value.status == 409 and str(e.value) == BUILTIN_UNAVAILABLE
    assert calls == [{"system": "s", "user": "u", "max_tokens": 64}]
    db.close()
    db2.close()


async def test_builtin_busy_is_a_409_not_a_502(tmp_path):
    """The Mac is transcribing: the worker answers 409 and the card says to retry, not "the model failed"."""
    from whisper_app.worker_client import WorkerBusy

    async def busy(system, user, max_tokens, timeout):
        raise WorkerBusy("busy: a transcription is running")

    svc, s, _store, db = service(tmp_path, builtin_fn=busy, builtin_state=lambda: (True, None))
    s.set("text_model_source", "builtin")
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 409 and "transcribing right now" in str(e.value)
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


# The vendored CUDA worker's /health exactly as it answers today (no `backend` key; the device is the string
# "cuda", plus compute_type / vram_free_mb / max_loaded). It must never be read as a machine that can run the
# built-in text model (finding 1).
CUDA_HEALTH = {
    "status": "ok", "model": "large-v3-turbo", "device": "cuda", "compute_type": "float16",
    "loaded": True, "max_loaded": 2, "idle_unload_min": 5, "models_root": "/models",
    "models": [{"id": "large-v3-turbo", "name": "large-v3-turbo", "present": True, "loaded": True,
                "size_bytes": 1_621_668_947, "default": True, "downloadable": True}],
    "loaded_models": ["large-v3-turbo"], "vram_free_mb": 512,
    "download": {"status": "idle", "model_id": None},
}


async def test_builtin_unavailable_with_the_real_cuda_health_shape(h, monkeypatch):
    async def cuda_health():
        return dict(CUDA_HEALTH)

    monkeypatch.setattr(h.worker, "health", cuda_health)
    body = (await h.client.get("/api/health")).json()
    assert body["worker"]["device"] == "cuda"        # the worker's /health has no `backend` key at all
    assert body["features"]["builtin_text_model"] is False
    state = (await h.client.get("/api/textmodel")).json()
    builtin = next(x for x in state["sources"] if x["id"] == "builtin")
    assert builtin["available"] is False and builtin["reason"] == BUILTIN_UNAVAILABLE
    # selecting it is refused with that reason, and the worker is never asked
    await h.client.put("/api/textmodel", json={"source": "builtin"})
    state = (await h.client.get("/api/textmodel")).json()
    assert state["ready"] is False and state["reason"] == BUILTIN_UNAVAILABLE
    assert (await h.client.post("/api/textmodel/test")).json()["error"] == BUILTIN_UNAVAILABLE
    assert h.worker.text_calls == []


async def test_builtin_availability_follows_the_default_worker(h):
    """A CUDA worker (any shape) hides Built-in (D1); only a positive MLX signal enables it."""
    h.svc.health.online, h.svc.health.last = True, {"backend": "cuda"}
    assert h.svc.text_models.builtin_available() is False
    # a worker with no backend key but a CUDA device (the real CUDA shape) is still CUDA
    h.svc.health.last = {k: v for k, v in CUDA_HEALTH.items()}
    assert h.svc.text_models.builtin_available() is False
    assert h.svc.text_models.builtin_state() == (False, BUILTIN_UNAVAILABLE)
    h.svc.health.last = {"backend": "mlx"}
    assert h.svc.text_models.builtin_available() is True
    # a native row that is not answering cannot run it either, and says so
    h.svc.health.last = {}
    assert h.svc.text_models.builtin_state() == (False, BUILTIN_OFFLINE)
