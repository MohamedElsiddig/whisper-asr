"""P3.8 S5: the selectable text model (design change 37) — four sources, detection on demand only, no network.

Every HTTP call goes through an injected `httpx.MockTransport`; cloud generation uses a fake ProviderClients,
so no test reaches LM Studio/Ollama or a paid provider.
"""
import asyncio
import json

import httpx
import pytest

from conftest import CUSTOM_ID
from whisper_app import lmstudio
from whisper_app.db import Database
from whisper_app.providers import ProviderStore
from whisper_app.text_models import (BUILTIN_CTX_SENTENCE, BUILTIN_DOWNLOAD_FIRST, BUILTIN_NO_BLOCK,
                                     BUILTIN_NO_DOWNLOAD, BUILTIN_OFFLINE, BUILTIN_RUNTIME, CLOUD_TEST_CONFIRM,
                                     CUSTOM_LICENCE_REQUIRED, CUSTOM_NO_ROUTE, CUSTOM_TIMEOUT, DEFAULT_BASE_URL,
                                     NO_MODEL, NO_PROVIDER, TextModelError, TextModelService)
from whisper_app.worker_client import WorkerOffline

DEFAULTS = {"text_model_source": "lmstudio", "text_model_base_url": "", "text_model_name": "",
            "text_model_provider_id": None, "text_model_cloud_allowed": False, "cleanup_auto": False,
            "builtin_model": None, "unload_whisper": None, "builtin_n_ctx": None}


class FakeSettings:
    def __init__(self, **kw):
        self.data = {**DEFAULTS, **kw}
        self.writes = []                       # every write_setting call, in order (the #47 migration asserts it)

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.writes.append((key, value))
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


def urls(calls) -> list[str]:
    """Every recorded request URL, in order (`recorder`) or the plain URLs (`router`)."""
    return [c["url"] if isinstance(c, dict) else c for c in calls]


def v1_list_calls(calls) -> list[str]:
    """Only the OpenAI-compatible list calls (`…/v1/models`) — #54 adds one `/api/v1/models` residency read to
    every LM Studio probe and every self-managed LM Studio call, so counts here name what they count."""
    return [u for u in urls(calls) if u.endswith("/v1/models") and "/api/v1/" not in u]


def lmstudio_v1(rows=None, *, loaded=()):
    """A MockTransport for LM Studio's own `/api/v1` API (#54): the model list, `load` and `unload`.

    `rows` = the model keys it offers (default: whatever `loaded` names); `loaded` = the keys that already have a
    `loaded_instances` entry (i.e. the owner's own model). Records every call as `("list" | "load" | "unload",
    payload)`. One `load` per model key is remembered, so a test sees the real ownership question (a model we
    loaded is loaded on the next read), and an `unload` forgets one of that key's instances."""
    state = {"loaded": {k: [f"inst-{k}"] for k in loaded}}
    calls = []

    def handler(request):
        path = request.url.path
        if path.endswith("/api/v1/models"):
            calls.append(("list", None))
            return httpx.Response(200, json={"models": [
                {"key": k, "format": "gguf", "max_context_length": 32768,
                 "loaded_instances": [{"id": i, "config": {"context_length": 4096}}
                                      for i in state["loaded"].get(k, [])]}
                for k in (rows if rows is not None else state["loaded"])]})
        body = json.loads(request.content or b"{}")
        if path.endswith("/models/load"):
            calls.append(("load", body))
            state["loaded"].setdefault(body["model"], []).append(f"new-{body['model']}")
            return httpx.Response(200, json={"instance_id": f"new-{body['model']}", "status": "loaded",
                                             "load_time_seconds": 1.2})
        if path.endswith("/models/unload"):
            calls.append(("unload", body))
            for ids in state["loaded"].values():
                if body.get("instance_id") in ids:
                    ids.remove(body["instance_id"])
            return httpx.Response(200, json={"instance_id": body.get("instance_id")})
        calls.append(("other", path))
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler), calls


def chat_transport(models=None, loaded=(), *, status=200, content="cleaned"):
    """A whole LM Studio: the OpenAI-compatible API the app calls, plus its own `/api/v1` residency API (#54).

    `models` = the keys it offers (default: whatever `loaded` names), `loaded` = the instances the **owner**
    already has in memory. Answers `/v1/models`, `/v1/chat/completions` and `/api/v1/models|load|unload`."""
    keys = list(models) if models is not None else list(loaded)
    residency, res_calls = lmstudio_v1(rows=keys, loaded=loaded)
    chat_calls = []

    def handler(request):
        path = request.url.path
        if path.startswith("/api/"):
            return residency.handler(request)
        if path.endswith("/chat/completions"):
            chat_calls.append({"url": str(request.url), "json": json.loads(request.content or b"{}")})
            return httpx.Response(status, json={"choices": [{"message": {"content": content}}]})
        if path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": k, "context_length": 32768} for k in keys]})
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler), chat_calls, res_calls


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


def _registry_row(id, key, label, **over) -> dict:
    """One #47 registry row: the worker's own facts for a model on the 8 GB laptop card."""
    row = {"id": id, "key": key, "label": label, "quant": "Q4_K_M", "size_bytes": 2_000_000_000,
           "peak_mb": 2518, "need_mb": 3938, "kv_mb": 768, "kv_mb_per_1k": 48, "disk_mb": 1207,
           "min_total_mb": 6000, "suggest_min_total_mb": 0, "community": False, "experimental": False,
           "languages": None, "thinking_default": False, "requires_strip": False, "installed": False,
           "default": False, "allowed": True, "suggested": False,
           "download": {"status": "idle", "bytes": 0, "total": None, "error": None}}
    row.update(over)
    return row


def registry_block(**over) -> dict:
    """A #47 registry block, as the worker publishes it on the owner's 8 GB laptop card.

    Five rows in the worker's display order, `suggested` only on the 2B (47i/Q1), a custom context range
    (47g) and the two 9B rows refused by the card's VRAM. This is the shape the app must forward untouched.
    """
    block = {
        "supported": True, "band": "swap", "reason": "8.0 GB VRAM · fits if Whisper is unloaded",
        "mem_kind": "vram", "gpu_name": "NVIDIA GeForce RTX 4070 Laptop GPU",
        "total_mb": 8188, "free_mb": 7694, "used_mb": 196, "need_mb": 2518, "min_total_mb": 6000,
        "tight_total_mb": 11500, "large_total_mb": 12000, "headroom_mb": 4500,
        "whisper_mb": None, "whisper_worst_mb": 2944,
        "n_ctx": 16384, "n_ctx_min": 8192, "n_ctx_max": 65536, "n_ctx_step": 256,
        "max_fitting_n_ctx": 32768, "max_input_chars": 31744, "safe_batch_chars": 15104,
        "context_options": [],
        "runtime": {"name": "llama.cpp", "installed": True, "error": None, "n_ctx": 16384,
                    "n_ctx_options": [8192, 16384, 32768], "max_input_chars": 31744, "safe_batch_chars": 15104},
        "model": "text-qwen3.5-2b-q4", "loaded": None, "evicted_whisper": False,
        "unload_whisper": True, "unload_default": True,
        "models": [
            _registry_row("text-qwen3.5-2b-q4", "3.5-2b", "qwen3.5-2b-instruct",
                          default=True, suggested=True, installed=True, suggest_min_total_mb=6000),
            _registry_row("text-qwen3.5-4b-q4", "3.5-4b", "qwen3.5-4b-instruct",
                          peak_mb=4194, min_total_mb=6000, suggest_min_total_mb=11500,
                          kv_mb=1024, kv_mb_per_1k=64, disk_mb=2617),
            _registry_row("text-qwen3.5-9b-q4", "3.5-9b", "qwen3.5-9b-instruct",
                          peak_mb=6700, kv_mb=1536, kv_mb_per_1k=96, disk_mb=5340,
                          min_total_mb=12000, allowed=False),
            _registry_row("text-qwen3.8-4b-distill-q4", "3.8-4b", "qwen3.8-4b-distill",
                          peak_mb=4194, kv_mb=1024, kv_mb_per_1k=64, disk_mb=2550, min_total_mb=11500,
                          community=True, experimental=True, languages="en", thinking_default=True,
                          requires_strip=True),
            _registry_row("text-qwen3.8-9b-distill-q4", "3.8-9b", "qwen3.8-9b-distill",
                          peak_mb=6700, kv_mb=1536, kv_mb_per_1k=96, disk_mb=5300, min_total_mb=12000,
                          community=True, experimental=True, languages="en", thinking_default=True,
                          requires_strip=True, allowed=False),
        ],
    }
    block.update(over)
    return block


def legacy_block(**over) -> dict:
    """A worker that publishes the **pre-#47** rows only (`3b`/`7b`, nothing called `3.5-2b`): the owner's Mac
    (`worker/worker.py` publishes its one row without a `key`, so `_builtin_key` reads it as `3b`) and a CUDA
    worker that has not been rebuilt. `PUT /api/textmodel` still takes these keys there (C1)."""
    block = cuda_block(**over)
    block["models"] = [
        {"id": "text-qwen2.5-3b-q4", "key": "3b", "label": "qwen2.5-3b-instruct", "quant": "Q4_K_M",
         "size_bytes": 2104932768, "peak_mb": 3212, "need_mb": 4912, "kv_mb": 1152, "min_total_mb": 6000,
         "installed": True, "default": True, "allowed": True,
         "download": {"status": "idle", "bytes": 0, "total": None, "error": None}},
        {"id": "text-qwen2.5-7b-q4", "key": "7b", "label": "qwen2.5-7b-instruct", "quant": "Q4_K_M",
         "size_bytes": 4683073632, "peak_mb": 6874, "need_mb": 8574, "kv_mb": 1792, "min_total_mb": 16000,
         "installed": False, "default": False,
         "allowed": (over.get("total_mb") or 8188) >= 16000,
         "download": {"status": "idle", "bytes": 0, "total": None, "error": None}},
    ]
    return block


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
    # the OpenAI-compatible list, then the `/api/v1` read that tells the card the model's state (#54)
    assert urls(calls[-2:]) == ["http://a.local:1/v1/models", "http://a.local:1/api/v1/models"]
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
    assert calls[0] == expected + "/models"                              # one list call, no doubled /v1
    # #54: the residency read (`…/api/v1/models`) is asked from the same server, never from a doubled path
    assert urls(calls)[1] == lmstudio.api_root(expected) + "/models"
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
    # an LM Studio with no `/api/v1` (a 404 here) is left as it was before #54: one chat call, no ttl, no load
    assert calls == ["http://192.168.1.50:1234/api/v1/models",       # the residency read, refused: nothing to do
                     "http://192.168.1.50:1234/v1/chat/completions"]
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
    assert svc.ready() == (False, "Cloud clean-up is off (turn it on in System → Text model).")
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
    assert again["cached"] is True and len(v1_list_calls(calls)) == 1     # the /api/v1 read is cached with it
    await svc.probe("lmstudio", refresh=True)
    assert len(v1_list_calls(calls)) == 2
    assert await svc.models("lmstudio") == [{"id": "a", "name": "a", "context_tokens": None, "loaded": None,
                                             "size_bytes": None}]     # #61c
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
    """A MockTransport for an LM Studio that thinks: each chat request takes the next `answers` entry, which is
    `("reasoning", text)`, `("content", text)` or `("status", code, body)`. Records every chat request body.

    #54: LM Studio's own `/api/v1` residency read answers 404 here (a server older than 0.4.0), so these tests
    keep exercising exactly the chat calls they name; only chat bodies are recorded."""
    calls = []

    def handler(request):
        if request.url.path.endswith("/api/v1/models") or not request.content:
            return httpx.Response(404, json={"error": "not found"})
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
    """A server that thinks on the first chat and then fails the retry with `failure` (an httpx exception).

    #54: its own `/api/v1` residency API answers 404 (a server from before 0.4.0), and only chat bodies are
    recorded — the residency read is not a chat."""
    calls = []

    def handler(request):
        if request.url.path.startswith("/api/"):
            return httpx.Response(404, json={"error": "not found"})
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
    # a registry key: the saved key resolves to that row's own worker id (the display label is the row's)
    big = registry_block(band="room", total_mb=24576, reason="24.0 GB VRAM · both models fit")
    big["models"] = [{**m, "installed": True} for m in big["models"]]
    svc_big, s_big, _store_b, db_b = with_block(tmp_path / "big", big, builtin_fn=builtin)
    s_big.set("text_model_source", "builtin")
    s_big.set("builtin_model", "3.5-4b")
    s_big.set("unload_whisper", False)
    await svc_big.generate("s", "u")
    assert calls[-1]["model"] == "text-qwen3.5-4b-q4" and calls[-1]["unload_whisper"] is False
    assert svc_big.state()["builtin"]["model"] == "3.5-4b"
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


async def test_a_removed_cloud_provider_falls_back_to_the_saved_one(tmp_path):
    svc, s, store, db = service(tmp_path)
    p = store.create(kind="openai_compatible", base_url="http://p.local/v1", model="m", api_key="k")
    s.set("text_model_source", "cloud")
    s.set("text_model_cloud_allowed", True)
    s.set("text_model_provider_id", "01GONE00000000000000000000")    # chosen once, then removed
    assert svc.cloud_provider()["id"] == p["id"]
    assert svc.ready() == (True, None)
    db.close()


async def test_test_reports_a_result_never_raises_a_call_error(tmp_path):
    transport, calls = recorder({"choices": [{"message": {"content": "OK"}}]})
    svc, _s, _store, db = service(tmp_path, transport=transport)
    out = await svc.test()
    assert out["ok"] is False and out["error"] == NO_MODEL and calls == []      # nothing configured: no call
    svc.update({"model": "qwen2.5-7b-instruct"})
    out = await svc.test()
    assert out["ok"] is True and out["source"] == "lmstudio" and out["model"] == "qwen2.5-7b-instruct"
    chat = [c for c in calls if c["url"].endswith("/chat/completions")]
    assert len(chat) == 1 and chat[0]["json"]["max_tokens"] == 8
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


# ---------------------------------------------------------------- #54: LM Studio model residency
async def until(check, tries: int = 300):
    """Wait (short sleeps) until `check()` is true — the only timing these residency tests need."""
    for _ in range(tries):
        if check():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the app did not reach the expected state in time")


async def test_an_already_loaded_model_is_never_loaded_unloaded_nor_given_a_ttl(tmp_path):
    """A model the owner loaded himself is read, never touched: no load, no unload, and no `ttl` either."""
    transport, chats, res = chat_transport(loaded=("lfm3-1.7b",))
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    assert await svc.generate("s", "u") == "cleaned"
    assert res == [("list", None)]                 # one read of the list, nothing else
    assert len(chats) == 1 and "ttl" not in chats[0]["json"]
    db.close()


async def test_our_own_load_is_unloaded_once_and_the_chat_carries_the_ttl(tmp_path):
    """Loaded only because it was not loaded: the instance is ours, so it goes when the call ends, and the
    chat carries `ttl` (the idle setting, in seconds) as the safety net."""
    transport, chats, res = chat_transport(models=["lfm3-1.7b"])
    svc, s, _store, db = service(tmp_path, transport=transport)
    s.set("model_idle_unload_min", 5)
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    assert await svc.generate("s", "u") == "cleaned"
    assert [c[0] for c in res] == ["list", "load", "unload"]
    assert res[1][1] == {"model": "lfm3-1.7b"}
    assert res[2][1] == {"instance_id": "new-lfm3-1.7b"}
    assert chats[0]["json"]["ttl"] == 300
    db.close()


@pytest.mark.parametrize("minutes,ttl", [(0, None), (1, 60), (5, 300), (12.5, 750)])
async def test_the_ttl_is_the_idle_unload_setting_and_absent_when_it_is_zero(tmp_path, minutes, ttl):
    transport, chats, _res = chat_transport(models=["lfm3-1.7b"])
    svc, s, _store, db = service(tmp_path, transport=transport)
    s.set("model_idle_unload_min", minutes)
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    await svc.generate("s", "u")
    assert chats[0]["json"].get("ttl") == ttl
    db.close()


async def test_a_load_the_server_refuses_is_one_sentence_and_nothing_is_unloaded(tmp_path):
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path.endswith("/api/v1/models"):
            return httpx.Response(200, json={"models": [{"key": "lfm3-1.7b", "loaded_instances": []}]})
        return httpx.Response(400, json={"error": "failed to load model (out of memory)"})

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler))
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 502
    assert str(e.value) == ("LM Studio at host.docker.internal:1234 could not load lfm3-1.7b: "
                            "failed to load model (out of memory)")
    assert "/api/v1/models/unload" not in paths and "/v1/chat/completions" not in paths
    db.close()


async def test_an_unload_that_fails_does_not_fail_the_call(tmp_path):
    def handler(request):
        if request.url.path.endswith("/api/v1/models"):
            return httpx.Response(200, json={"models": [{"key": "lfm3-1.7b", "loaded_instances": []}]})
        if request.url.path.endswith("/models/load"):
            return httpx.Response(200, json={"instance_id": "inst-1", "status": "loaded"})
        if request.url.path.endswith("/models/unload"):
            return httpx.Response(500, json={"error": "busy"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "cleaned"}}]})

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler))
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    assert await svc.generate("s", "u") == "cleaned"     # the answer stands; `ttl` frees it later
    db.close()


async def test_two_concurrent_runs_share_one_load_and_the_last_one_unloads(tmp_path):
    transport, _chats, res = chat_transport(models=["lfm3-1.7b"])
    svc, _s, _store, db = service(tmp_path, transport=transport)
    cfg = {**svc.config(), "source": "lmstudio", "model": "lfm3-1.7b"}
    first, second = await asyncio.gather(svc.begin_run(cfg), svc.begin_run(cfg))
    assert [c[0] for c in res] == ["list", "load"]        # one load for both runs
    assert first["key"] == second["key"] == ("http://host.docker.internal:1234/v1", "lfm3-1.7b")
    # S5: the token carries the scope and nothing else (no dead `ttl` field); the ttl itself is on the chat
    await svc.end_run(first)
    assert [c[0] for c in res] == ["list", "load"]        # the second run still holds it: nothing unloaded
    await svc.end_run(second)
    assert [c[0] for c in res] == ["list", "load", "unload"]
    db.close()


async def test_a_different_model_is_never_waited_on_by_another(tmp_path):
    """A run on one model never touches (or unloads) another model's instance."""
    transport, _chats, res = chat_transport(models=["lfm3-1.7b", "qwen3.5-2b"], loaded=("qwen3.5-2b",))
    svc, _s, _store, db = service(tmp_path, transport=transport)
    ours = {**svc.config(), "source": "lmstudio", "model": "lfm3-1.7b"}
    theirs = {**svc.config(), "model": "qwen3.5-2b"}
    a = await svc.begin_run(ours)
    b = await svc.begin_run(theirs)
    assert [c[0] for c in res] == ["list", "load", "list"]      # the owner's model is read, never loaded
    await svc.end_run(a)
    assert [c[0] for c in res] == ["list", "load", "list", "unload"]
    assert res[-1][1] == {"instance_id": "new-lfm3-1.7b"}        # only the instance we created
    await svc.end_run(b)
    assert [c[0] for c in res] == ["list", "load", "list", "unload"]    # the owner's model stays loaded
    db.close()


async def test_a_second_run_of_the_same_model_does_not_read_the_list_again(tmp_path):
    """The model is already held by the first run, so its batches (and a second run) never probe again."""
    transport, _chats, res = chat_transport(models=["lfm3-1.7b"])
    svc, _s, _store, db = service(tmp_path, transport=transport)
    cfg = {**svc.config(), "source": "lmstudio", "model": "lfm3-1.7b"}
    token = await svc.begin_run(cfg)
    assert await svc._generate_local("s", "u", cfg, 64, 30) == "cleaned"     # a batch inside the run
    assert [c[0] for c in res] == ["list", "load"]
    await svc.end_run(token)
    assert [c[0] for c in res] == ["list", "load", "unload"]
    db.close()


async def test_an_old_lm_studio_is_left_alone_and_the_probe_says_unsupported(tmp_path):
    def handler(request):
        if request.url.path.startswith("/api/"):
            return httpx.Response(404, json={"error": "Not Found"})
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "lfm3-1.7b"}]})
        return httpx.Response(200, json={"choices": [{"message": {"content": "cleaned"}}]})

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler))
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    out = await svc.probe("lmstudio")
    assert out["residency"] == {"supported": False, "loaded": None, "model": "lfm3-1.7b"}
    # today's behaviour: the call goes out unchanged, no load, no unload, no ttl
    assert await svc.generate("s", "u") == "cleaned"
    db.close()


async def test_the_probe_says_whether_the_saved_model_is_loaded(tmp_path):
    transport, _chats, _res = chat_transport(models=["lfm3-1.7b", "qwen3.5-2b"], loaded=("qwen3.5-2b",))
    svc, _s, _store, db = service(tmp_path, transport=transport)
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    assert (await svc.probe("lmstudio"))["residency"] == {"supported": True, "loaded": False,
                                                          "model": "lfm3-1.7b"}
    svc.update({"model": "qwen3.5-2b"})
    assert (await svc.probe("lmstudio", refresh=True))["residency"] == {"supported": True, "loaded": True,
                                                                        "model": "qwen3.5-2b"}
    db.close()


async def test_an_unreachable_server_leaves_the_residency_unknown(tmp_path):
    def down(request):
        raise httpx.ConnectError("connection refused")

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(down))
    out = await svc.probe("lmstudio")                 # the probe's own sentence, never a raise
    assert out["running"] is False
    assert out["residency"] == {"supported": None, "loaded": None, "model": None}
    db.close()


async def test_a_cancel_during_the_load_never_unloads_an_instance_the_owner_loaded_meanwhile(tmp_path):
    """F3: the cancel path still has the load's answer, so exactly **our** instance goes — the owner may load
    the same model by hand while our load is in flight, and that one must survive."""
    calls: list = []
    loaded: list[str] = []
    answering = asyncio.Event()

    async def handler(request):
        path = request.url.path
        if path.endswith("/api/v1/models"):
            calls.append("list")
            return httpx.Response(200, json={"models": [
                {"key": "lfm3-1.7b", "loaded_instances": [{"id": i} for i in loaded]}]})
        body = json.loads(request.content or b"{}")
        if path.endswith("/models/load"):
            calls.append(("load", body))
            loaded.append("inst-ours")              # our load
            loaded.append("inst-owner")             # and the owner loads the same model meanwhile
            await answering.wait()
            return httpx.Response(200, json={"instance_id": "inst-ours", "status": "loaded"})
        calls.append(("unload", body))
        loaded.remove(body["instance_id"])
        return httpx.Response(200, json={"instance_id": body["instance_id"]})

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler))
    cfg = {**svc.config(), "source": "lmstudio", "model": "lfm3-1.7b"}
    task = asyncio.create_task(svc.begin_run(cfg))
    await until(lambda: ("load" in [c[0] for c in calls if isinstance(c, tuple)]))
    task.cancel()
    answering.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    # exactly one unload, of the id our load answered with — no second list, no set difference
    assert [c for c in calls if isinstance(c, tuple)] == [("load", {"model": "lfm3-1.7b"}),
                                                          ("unload", {"instance_id": "inst-ours"})]
    assert loaded == ["inst-owner"]                 # the owner's instance is untouched
    db.close()


async def test_a_lost_load_answer_never_unloads_an_instance_that_was_there_before(tmp_path):
    """F3: without an id (a timeout, an answer naming nothing) the list is all we have — and it must not touch
    an id that was already loaded before our call."""
    calls: list = []
    loaded = ["inst-owner", "inst-ours"]

    async def handler(request):
        path = request.url.path
        if path.endswith("/api/v1/models"):
            calls.append("list")
            return httpx.Response(200, json={"models": [
                {"key": "lfm3-1.7b", "loaded_instances": [{"id": i} for i in loaded]}]})
        body = json.loads(request.content or b"{}")
        calls.append(("unload", body))
        loaded.remove(body["instance_id"])
        return httpx.Response(200, json={"instance_id": body["instance_id"]})

    client = lmstudio.LmStudioClient("http://host.docker.internal:1234/v1",
                                     transport=httpx.MockTransport(handler))
    svc, _s, _store, db = service(tmp_path, transport=client.transport)
    # the pre-load list held the owner's instance: it must never be the one we unload
    await svc._recover_load(client, "lfm3-1.7b", before={"inst-owner"})
    assert loaded == ["inst-owner"] and calls[-1] == ("unload", {"instance_id": "inst-ours"})
    db.close()


async def test_a_cancel_during_the_load_unloads_the_instance_it_created(tmp_path):
    """F1: the load keeps running after the cancel, so its instance is found in the list and unloaded — never
    leaked into the next run as "the owner's"."""
    calls: list = []
    loaded: list[str] = []
    answering = asyncio.Event()

    async def handler(request):
        path = request.url.path
        if path.endswith("/api/v1/models"):
            calls.append("list")
            return httpx.Response(200, json={"models": [
                {"key": "lfm3-1.7b", "loaded_instances": [{"id": i} for i in loaded]}]})
        body = json.loads(request.content or b"{}")
        if path.endswith("/models/load"):
            calls.append(("load", body))
            loaded.append("inst-1")                 # the server creates it, then is slow to answer
            await answering.wait()
            return httpx.Response(200, json={"instance_id": "inst-1", "status": "loaded"})
        calls.append(("unload", body))
        loaded.remove(body["instance_id"])
        return httpx.Response(200, json={"instance_id": body["instance_id"]})

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler))
    cfg = {**svc.config(), "source": "lmstudio", "model": "lfm3-1.7b"}
    task = asyncio.create_task(svc.begin_run(cfg))
    await until(lambda: ("load" in [c[0] for c in calls if isinstance(c, tuple)]))
    task.cancel()
    answering.set()                                 # the answer arrives after the cancel
    with pytest.raises(asyncio.CancelledError):
        await task
    assert [c for c in calls if c == ("unload", {"instance_id": "inst-1"})]
    assert loaded == []                             # nothing left on the server
    assert svc._resident == {} and svc._scoped == {}
    db.close()


async def test_a_load_timeout_unloads_the_instance_the_server_created(tmp_path):
    """A timeout has no body, so the list is the only way to find (and free) what the load created."""
    calls: list = []
    loaded: list[str] = []

    def handler(request):
        path = request.url.path
        if path.endswith("/api/v1/models"):
            calls.append("list")
            return httpx.Response(200, json={"models": [
                {"key": "lfm3-1.7b", "loaded_instances": [{"id": i} for i in loaded]}]})
        body = json.loads(request.content or b"{}")
        if path.endswith("/models/load"):
            loaded.append("inst-1")                 # it did load; the client never hears about it
            raise httpx.ReadTimeout("timed out")
        calls.append(("unload", body))
        loaded.clear()
        return httpx.Response(200, json={"instance_id": body["instance_id"]})

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler))
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 502 and "did not answer within 180 s" in str(e.value)
    assert [c for c in calls if c == ("unload", {"instance_id": "inst-1"})]
    assert loaded == []
    db.close()


async def test_a_cancel_while_the_model_is_already_loaded_leaves_the_owners_instance_alone(tmp_path):
    """The owner's own instance is never a candidate: nothing is loaded, so nothing may be unloaded."""
    calls: list[str] = []
    reading = asyncio.Event()

    async def handler(request):
        calls.append(request.url.path)
        await reading.wait()                        # a slow list, with the owner's model already in memory
        return httpx.Response(200, json={"models": [
            {"key": "lfm3-1.7b", "loaded_instances": [{"id": "inst-owner"}]}]})

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler))
    cfg = {**svc.config(), "source": "lmstudio", "model": "lfm3-1.7b"}
    task = asyncio.create_task(svc.begin_run(cfg))
    await until(lambda: bool(calls))
    task.cancel()
    reading.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert calls == ["/api/v1/models"]              # no load, no unload
    db.close()


async def test_a_load_that_names_no_instance_fails_and_is_still_freed(tmp_path):
    """F2: an answer without an `instance_id` fails the run (no chat, so no ttl) — the list still frees it."""
    calls: list = []
    loaded: list[str] = []

    def handler(request):
        path = request.url.path
        if path.endswith("/api/v1/models"):
            calls.append("list")
            return httpx.Response(200, json={"models": [
                {"key": "lfm3-1.7b", "loaded_instances": [{"id": i} for i in loaded]}]})
        body = json.loads(request.content or b"{}")
        if path.endswith("/models/load"):
            loaded.append("inst-1")
            return httpx.Response(200, json={"status": "loaded"})          # no instance_id: nothing to unload by
        calls.append(("unload", body))
        loaded.clear()
        return httpx.Response(200, json={"instance_id": body["instance_id"]})

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler))
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    with pytest.raises(TextModelError) as e:
        await svc.generate("s", "u")
    assert e.value.status == 502
    assert str(e.value) == ("LM Studio at host.docker.internal:1234 loaded lfm3-1.7b but did not name "
                            "the instance, so it may stay loaded until LM Studio frees it.")
    assert not [c for c in calls if c == "chat"]    # no chat was sent: no ttl applies to this instance
    assert [c for c in calls if c == ("unload", {"instance_id": "inst-1"})]
    assert loaded == []
    db.close()


async def test_the_card_test_never_releases_whisper_but_still_loads_and_unloads(tmp_path):
    """#54: a ping must not wipe the owner's warm Whisper model — a Test manages only the LM Studio model."""
    events = []

    async def whisper_unload():
        events.append("worker:/unload")
        return {}

    transport, chats, res = chat_transport(models=["lfm3-1.7b"])
    svc, s, _store, db = service(tmp_path, transport=transport, whisper_unload=whisper_unload)
    s.set("unload_whisper", True)
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    out = await svc.test()
    assert out["ok"] is True
    assert "worker:/unload" not in events                     # no release: a Test is not a run
    assert [c[0] for c in res] == ["list", "load", "unload"]  # the model itself is still handled
    assert chats[0]["json"]["ttl"] == 300
    db.close()


async def test_whisper_is_released_before_the_load_only_when_the_switch_is_on(tmp_path):
    events = []

    async def whisper_unload():
        events.append("worker:/unload")
        return {}

    inner, _chats, _res = chat_transport(models=["lfm3-1.7b"])

    def handler(request):
        events.append(request.url.path)
        return inner.handler(request)

    svc, s, _store, db = service(tmp_path, transport=httpx.MockTransport(handler),
                                 whisper_unload=whisper_unload)
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    cfg = {**svc.config(), "source": "lmstudio", "model": "lfm3-1.7b"}
    await svc.end_run(await svc.begin_run(cfg))
    assert "worker:/unload" not in events                 # None is the built-in's default: not "on" here
    events.clear()
    s.set("unload_whisper", True)
    await svc.end_run(await svc.begin_run(cfg))
    assert events[:2] == ["worker:/unload", "/api/v1/models"]      # released **before** the list and the load
    db.close()


async def test_a_whisper_release_that_fails_never_fails_the_run(tmp_path):
    async def whisper_unload():
        raise WorkerOffline("worker is not answering")

    transport, _chats, res = chat_transport(models=["lfm3-1.7b"])
    svc, s, _store, db = service(tmp_path, transport=transport, whisper_unload=whisper_unload)
    s.set("unload_whisper", True)
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    assert await svc.generate("s", "u") == "cleaned"
    assert [c[0] for c in res] == ["list", "load", "unload"]
    db.close()


def test_the_saved_unload_whisper_switch_is_published_for_any_source(tmp_path):
    """The LM Studio panel renders the same tick the Built-in panel shows: one saved setting, `null` when the
    owner never set it (the Built-in's own effective value stays in `builtin.unload_whisper`)."""
    svc, s, _store, db = service(tmp_path)
    assert svc.state()["unload_whisper"] is None
    svc.update({"unload_whisper": True})
    assert svc.state()["unload_whisper"] is True
    s.set("text_model_source", "lmstudio")
    assert svc.config()["unload_whisper"] is True
    svc.update({"unload_whisper": None})
    assert svc.state()["unload_whisper"] is None
    db.close()


async def test_only_lmstudio_has_a_residency_scope(tmp_path):
    """The built-in releases Whisper inside the worker (its own switch), and Ollama/the cloud have no
    `/api/v1`: `begin_run` answers None and nothing is read or unloaded."""
    def boom(request):
        raise AssertionError("#54 must not make a request for this source")

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(boom))
    for cfg in ({"source": "builtin", "model": "3b", "base_url": None},
                {"source": "ollama", "model": "qwen2.5:7b", "base_url": DEFAULT_BASE_URL["ollama"]},
                {"source": "cloud", "model": "gpt-x", "base_url": None}):
        assert await svc.begin_run(cfg) is None
        await svc.end_run(None)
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
        "min_total_mb": 6000, "installed": False, "allowed": True,
        # #47's additive fields: a pre-#47 worker publishes none of them, so they are empty/false, never invented
        "suggested": False, "suggest_min_total_mb": None, "community": False, "experimental": False,
        "languages": None, "thinking_default": False, "requires_strip": False, "disk_mb": None,
        "kv_mb_per_1k": None, "unverified_on_card": False,
        # #49's additive fields: this worker publishes no `custom` block and no provenance, so every row is a
        # builtin row with nothing custom about it (again: empty/false, never invented)
        "custom": False, "group": "builtin", "repo": None, "revision": None, "licence": None,
        "licence_name": None,
        "licence_url": None, "arch": None, "context_length": None, "blocked_reason": None,
        "vram_estimated": False, "vram_unknown": False,
        "download": {"status": "idle", "bytes": 0, "total": None, "error": None}}
    # the 7B is listed but refused by the worker's own `allowed:false`, with the #47c sentence (the row's
    # label, never an upper-cased key)
    assert b["models"][1]["disabled_reason"] == \
        "qwen2.5-7b-instruct needs at least 16 GB VRAM — this card has 8.0 GB."
    assert b["models"][1]["unverified_on_card"] is True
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


def test_a_row_too_big_for_the_card_is_still_selectable_with_a_warning(tmp_path):
    """#47/Q2 = A: the pick is **recorded** (a 409 would leave the owner unable to keep it); the state carries
    the worker's own sentence and `unverified_on_card` so the card can warn, and the auto-run still refuses."""
    svc, s, _store, db = with_block(tmp_path, registry_block())
    sentence = "qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB."
    row = next(m for m in svc.builtin()["models"] if m["key"] == "3.5-9b")
    assert row["allowed"] is False and row["unverified_on_card"] is True
    assert row["disabled_reason"] == sentence
    out = svc.update({"builtin_model": "3.5-9b"})
    assert s.data["builtin_model"] == "3.5-9b"                  # the choice is kept
    assert out["builtin"]["model"] == "3.5-9b"
    # the auto-run still refuses it: the card says so instead of loading a model this card cannot hold
    s.set("text_model_source", "builtin")
    assert svc.ready() == (False, sentence)
    # a 12 GB card takes it: the sentence disappears with the worker's own verdict (no app-side comparison)
    bigger = registry_block(total_mb=12288, band="room", reason="12.0 GB VRAM · both models fit")
    bigger["models"] = [{**m, "allowed": True} for m in bigger["models"]]
    svc2, s2, _store2, db2 = with_block(tmp_path / "12gb", bigger)
    assert "disabled_reason" not in next(m for m in svc2.builtin()["models"] if m["key"] == "3.5-9b")
    svc2.update({"builtin_model": "3.5-9b"})
    s2.set("text_model_source", "builtin")
    assert s2.data["builtin_model"] == "3.5-9b" and svc2.builtin()["model"] == "3.5-9b"
    db.close()
    db2.close()


async def test_a_saved_key_the_worker_stops_listing_is_never_replaced(tmp_path):
    """W3: the registry drops the row the owner saved. The saved key stays the choice (never the `default`
    row), `model_missing` says so without parsing a sentence, and both readiness and a clean-up refuse it."""
    block = registry_block()
    block["models"] = [m for m in block["models"] if m["key"] != "3.5-4b"]     # the saved row is gone
    svc, s, _store, db = with_block(tmp_path, block, settings=FakeSettings(builtin_model="3.5-4b"))
    b = svc.builtin()
    assert b["model"] == "3.5-4b"                        # not the `default` 3.5-2b, not the first row
    assert b["model_missing"] is True
    assert "3.5-4b" not in [m["key"] for m in b["models"]]
    sentence = "The saved clean-up model (3.5-4b) is not offered by this worker — pick another one."
    assert svc.builtin_ready() == (False, sentence)
    s.set("text_model_source", "builtin")
    assert svc.ready() == (False, sentence)
    assert svc.features()["builtin_text_model"] is False
    # an automatic clean-up (no per-run pick) refuses with the same sentence, not "download it first"
    with pytest.raises(TextModelError) as e:
        await svc.run_config()
    assert e.value.status == 409 and str(e.value) == sentence
    # a per-run override naming a key this worker does not publish keeps its own 422
    with pytest.raises(TextModelError) as e:
        await svc.run_config("builtin", "3.5-4b")
    assert e.value.status == 422 and "unknown built-in model" in str(e.value)
    # picking a row the worker lists is the fix: the state and a run both work again
    svc.update({"builtin_model": "3.5-2b"})
    assert svc.builtin()["model_missing"] is False
    cfg = await svc.run_config()
    assert cfg["builtin_model"] == "3.5-2b" and (cfg["risk"], cfg["warning"]) == (False, None)
    db.close()


async def test_an_explicit_pick_of_a_blocked_row_runs_with_a_warning(tmp_path):
    """#47/Q2 = A / W4: an explicit per-run pick of a row this card has no pass for is returned (no 409) with
    `risk` and the worker's own sentence — the worker's 507 is the honest failure, not a made-up refusal."""
    block = registry_block()
    block["models"] = [{**m, "installed": True} if m["key"] == "3.5-9b" else m for m in block["models"]]
    sentence = "qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB."
    svc, _s, _store, db = with_block(tmp_path, block)
    cfg = await svc.run_config("builtin", "3.5-9b")
    assert cfg["override"] is True and cfg["builtin_model"] == "3.5-9b"
    assert (cfg["risk"], cfg["warning"]) == (True, sentence)
    # a row this card can hold carries no warning at all
    plain = await svc.run_config("builtin", "3.5-2b")
    assert (plain["risk"], plain["warning"]) == (False, None)
    db.close()


async def test_a_saved_blocked_row_is_refused_without_an_override(tmp_path):
    """W4: the automatic/background clean-up (no per-run pick) never forces a row the worker refuses; the
    card still gets its own `disabled_reason` sentence, unchanged."""
    block = registry_block()
    block["models"] = [{**m, "installed": True} if m["key"] == "3.5-9b" else m for m in block["models"]]
    sentence = "qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB."
    svc, _s, _store, db = with_block(tmp_path, block, settings=FakeSettings(
        builtin_model="3.5-9b", text_model_source="builtin"))
    assert svc.ready() == (False, sentence)
    with pytest.raises(TextModelError) as e:
        await svc.run_config()
    assert e.value.status == 409 and str(e.value) == sentence
    # W1: `{"source": "builtin"}` names no model, so it is not the explicit pick of Q2 = A — still a 409. It
    # still resolves this run's config (`override`), it just never clears a row the worker refuses here.
    with pytest.raises(TextModelError) as e:
        await svc.run_config("builtin")
    assert e.value.status == 409 and str(e.value) == sentence
    # `cleanup.auto` -> `start(job_id)` with no arguments: the same call, the same refusal
    assert svc.builtin_row(svc.builtin())["disabled_reason"] == sentence
    # only a **named model** is the explicit pick: the worker's own 507 is then the honest failure
    cfg = await svc.run_config("builtin", "3.5-9b")
    assert cfg["picked"] is True and (cfg["risk"], cfg["warning"]) == (True, sentence)
    plain = await svc.run_config("builtin", "3.5-2b")      # a named row this card can hold: no warning
    assert plain["picked"] is True and (plain["risk"], plain["warning"]) == (False, None)
    db.close()


def test_builtin_settings_round_trip_through_the_service(tmp_path):
    svc, s, _store, db = with_block(tmp_path, registry_block())
    out = svc.update({"builtin_model": "3.5-4b", "unload_whisper": False, "builtin_n_ctx": 32768})
    assert (s.data["builtin_model"], s.data["unload_whisper"], s.data["builtin_n_ctx"]) == ("3.5-4b", False, 32768)
    assert out["builtin"]["model"] == "3.5-4b" and out["builtin"]["unload_whisper"] is False
    assert out["builtin"]["n_ctx_saved"] == 32768
    # nulls clear back to the worker's defaults (the default row is the 2B)
    out = svc.update({"builtin_model": None, "unload_whisper": None, "builtin_n_ctx": None})
    assert s.data["builtin_model"] is None and s.data["unload_whisper"] is None
    assert out["builtin"]["model"] == "3.5-2b" and out["builtin"]["unload_whisper"] is True
    for bad in ({"builtin_model": "9b"}, {"unload_whisper": "yes"}, {"builtin_n_ctx": 4096}):
        with pytest.raises(TextModelError) as e:
            svc.update(bad)
        assert e.value.status == 422
    db.close()


# ---------------------------------------------------------------- #47: the registry rows, their keys and the context
def test_a_registry_block_is_forwarded_field_for_field(tmp_path):
    """#47a: the rows, their order, their keys and `suggested` are the worker's — forwarded, never derived."""
    svc, _s, _store, db = with_block(tmp_path, registry_block())
    b = svc.state()["builtin"]
    assert b["available"] is True and b["supported"] is True
    assert [m["key"] for m in b["models"]] == ["3.5-2b", "3.5-4b", "3.5-9b", "3.8-4b", "3.8-9b"]
    assert [m["key"] for m in b["models"] if m["suggested"]] == ["3.5-2b"]       # 47i/Q1: the 2B, not the 4B
    assert b["model"] == "3.5-2b"                          # the row the worker marks `default`
    assert b["model_missing"] is False                     # nothing saved: no saved key to be missing
    assert (b["n_ctx_min"], b["n_ctx_max"], b["n_ctx_step"]) == (8192, 65536, 256)
    assert b["max_fitting_n_ctx"] == 32768 and b["n_ctx"] == 16384
    assert b["migrated_from"] is None
    nine = b["models"][2]
    assert nine["allowed"] is False and nine["unverified_on_card"] is True
    assert nine["disabled_reason"] == "qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB."
    assert (nine["min_total_mb"], nine["disk_mb"], nine["kv_mb_per_1k"]) == (12000, 5340, 96)
    distill = b["models"][3]
    assert (distill["community"], distill["experimental"], distill["languages"], distill["thinking_default"],
            distill["requires_strip"]) == (True, True, "en", True, True)
    assert "disabled_reason" not in distill                # `allowed: true` here: listed, no reason line
    assert b["models"][1]["suggest_min_total_mb"] == 11500
    db.close()


def test_the_block_range_defaults_and_an_old_block_still_works(tmp_path):
    """A worker from before #47g publishes no range: the app's own bounds are the fallback, not a guess."""
    block = cuda_block()
    for key in ("n_ctx_min", "n_ctx_max", "n_ctx_step", "max_fitting_n_ctx"):
        block.pop(key, None)
    svc, _s, _store, db = with_block(tmp_path, block)
    b = svc.builtin()
    assert (b["n_ctx_min"], b["n_ctx_max"], b["n_ctx_step"]) == (8192, 65536, 256)
    assert b["max_fitting_n_ctx"] is None
    db.close()


def test_suggested_is_the_workers_answer_not_the_apps(tmp_path):
    """47a: whatever row the worker marks `suggested` is forwarded as it is — the app never scores the list."""
    block = registry_block()
    block["models"] = [{**m, "suggested": m["key"] == "3.5-4b", "default": m["key"] == "3.5-4b"}
                       for m in block["models"]]
    svc, _s, _store, db = with_block(tmp_path, block)
    b = svc.builtin()
    assert [m["key"] for m in b["models"] if m["suggested"]] == ["3.5-4b"]
    assert b["model"] == "3.5-4b"
    db.close()


@pytest.mark.parametrize("old", ["3b", "7b", "qwen2.5-3b-instruct", "text-qwen2.5-7b-q4"])
def test_a_saved_legacy_key_migrates_to_the_2b_and_is_written_once(tmp_path, old):
    """#47/Q3: every pre-registry key becomes `3.5-2b`, persisted once — the next read sees the new key, and
    `migrated_from` stays available so the card can name the old model that still does the clean-ups."""
    svc, s, _store, db = service(tmp_path, settings=FakeSettings(builtin_model=old),
                                 builtin_block=lambda: registry_block())
    assert [w for w in s.writes if w[0] == "builtin_model"] == []
    # `state()` builds the block more than once: the migration must survive that, or the card never sees it
    first = svc.state()["builtin"]
    assert first["model"] == "3.5-2b"
    assert first["migrated_from"] == old
    assert s.data["builtin_model"] == "3.5-2b"
    second = svc.builtin()
    assert second["model"] == "3.5-2b"
    assert second["migrated_from"] == old            # the old name is kept for this process
    assert [w for w in s.writes if w[0] == "builtin_model"] == [("builtin_model", "3.5-2b")]
    db.close()


def test_a_legacy_key_is_kept_when_the_worker_publishes_no_block(tmp_path):
    """C1: with no block there are no rows to compare against, so the migration is not safe either — the saved
    key stays untouched, nothing is written, and the honest answer is the offline reason (not `model_missing`)."""
    svc, s, _store, db = service(tmp_path, settings=FakeSettings(builtin_model="7b"))
    b = svc.builtin()
    assert b["available"] is False and b["reason"] == BUILTIN_OFFLINE
    assert b["model"] == "7b" and b["migrated_from"] is None and b["model_missing"] is False
    assert (b["n_ctx_min"], b["n_ctx_max"], b["n_ctx_step"]) == (8192, 65536, 256)
    assert b["models"] == [] and b["max_fitting_n_ctx"] is None
    assert s.writes == [] and s.data["builtin_model"] == "7b"
    assert svc.builtin_ready() == (False, BUILTIN_OFFLINE)
    db.close()


async def test_a_worker_that_lists_legacy_keys_keeps_the_saved_legacy_key(tmp_path):
    """C1: a worker that publishes `3b`/`7b` and no `3.5-2b` is **not** migrated. Migrating there would point the
    saved choice at a row that does not exist (every clean-up a 409) and re-migrate on every read, because the
    only listed row writes `3b` back. `3b` against `{"3b"}` is a normal, working choice."""
    svc, s, _store, db = service(tmp_path, settings=FakeSettings(builtin_model="3b", text_model_source="builtin"),
                                 builtin_block=lambda: legacy_block())
    b = svc.builtin()
    assert [m["key"] for m in b["models"]] == ["3b", "7b"]
    assert b["model"] == "3b" and b["model_missing"] is False and b["migrated_from"] is None
    assert [w for w in s.writes if w[0] == "builtin_model"] == []
    assert s.data["builtin_model"] == "3b"
    # the normal ready path, not the "not offered by this worker" refusal
    assert svc.builtin_ready() == (True, None)
    assert svc.ready() == (True, None)
    cfg = await svc.run_config()
    assert (cfg["builtin_model"], cfg["builtin_model_id"]) == ("3b", "text-qwen2.5-3b-q4")
    # and the only listed row is pickable without being re-migrated on the next read
    svc.update({"builtin_model": "3b"})
    assert s.data["builtin_model"] == "3b" and svc.builtin()["model_missing"] is False
    db.close()


async def test_a_keyless_mac_row_still_makes_the_saved_3b_work(tmp_path):
    """C1: the owner's Mac publishes one row with no `key`, so `_builtin_key` reads it as `3b`. The saved `3b`
    must stay exactly that — no migration, no `model_missing`, and a clean-up that resolves the real row."""
    svc, s, _store, db = service(tmp_path, settings=FakeSettings(builtin_model="3b", text_model_source="builtin"),
                                 builtin_block=lambda: native_block())
    b = svc.builtin()
    assert [m["key"] for m in b["models"]] == ["3b"]
    assert b["model"] == "3b" and b["model_missing"] is False and b["migrated_from"] is None
    assert s.writes == []
    assert svc.builtin_ready() == (True, None)
    cfg = await svc.run_config()
    assert (cfg["builtin_model"], cfg["builtin_model_id"]) == (
        "3b", "mlx-community/Qwen2.5-3B-Instruct-4bit")
    db.close()


def test_a_failed_migration_write_never_breaks_the_card(tmp_path):
    """C1: a settings write that raises is logged and retried on the next read — `GET /api/textmodel` must never
    become a 500 over a convenience migration."""
    svc, s, _store, db = service(tmp_path, settings=FakeSettings(builtin_model="3b"),
                                 builtin_block=lambda: registry_block())

    def boom(key, value):
        raise RuntimeError("disk full")

    svc.write_setting = boom
    b = svc.builtin()                                  # no exception
    assert b["model"] == "3.5-2b" and b["migrated_from"] == "3b" and b["model_missing"] is False
    assert s.data["builtin_model"] == "3b"             # not stored: the next read tries again
    assert svc.builtin()["model"] == "3.5-2b"
    db.close()


def test_put_takes_any_key_the_worker_publishes(tmp_path):
    svc, s, _store, db = with_block(tmp_path, registry_block())
    svc.update({"builtin_model": "3.8-4b"})
    assert s.data["builtin_model"] == "3.8-4b" and svc.builtin()["model"] == "3.8-4b"
    with pytest.raises(TextModelError) as e:
        svc.update({"builtin_model": "3.5-8b"})            # registry-shaped, but this worker has no such row
    assert e.value.status == 422 and "does not offer a 3.5-8b model" in str(e.value)
    with pytest.raises(TextModelError) as e:
        svc.update({"builtin_model": "big"})
    assert e.value.status == 422
    with pytest.raises(TextModelError) as e:
        svc.update({"builtin_model": 4})
    assert e.value.status == 422
    assert s.data["builtin_model"] == "3.8-4b"             # no refusal stored anything
    db.close()


def test_put_takes_a_shaped_key_when_the_worker_publishes_no_block(tmp_path):
    svc, s, _store, db = service(tmp_path)
    svc.update({"builtin_model": "3.5-4b"})
    assert s.data["builtin_model"] == "3.5-4b"
    assert svc.builtin()["model"] == "3.5-4b"              # no rows to resolve: the saved key is the answer
    for bad in ("nope", "3.5", "3.5-4"):
        with pytest.raises(TextModelError) as e:
            svc.update({"builtin_model": bad})
        assert e.value.status == 422
    assert s.data["builtin_model"] == "3.5-4b"
    db.close()


async def test_a_custom_context_is_snapped_and_pushed_before_it_is_saved(tmp_path):
    """#47g: `16400` is pushed as `16384` and stored as `16384` — the pushed and stored values never differ."""
    pushed, refreshed = [], []

    async def context(n_ctx):
        pushed.append(n_ctx)
        return {"ok": True, "n_ctx": n_ctx}

    async def refresh():
        refreshed.append(True)

    svc, s, _store, db = with_block(tmp_path, registry_block(), builtin_context=context,
                                    builtin_refresh=refresh)
    out = await svc.save({"builtin_n_ctx": 16400})
    assert pushed == [16384]
    assert s.data["builtin_n_ctx"] == 16384
    assert out["builtin"]["n_ctx_saved"] == 16384
    assert refreshed == [True]
    db.close()


@pytest.mark.parametrize("bad", [70000, 8000, 65536 + 256, True, "16384", 16384.0])
async def test_a_context_out_of_range_is_refused_and_never_clamped(tmp_path, bad):
    pushed = []

    async def context(n_ctx):
        pushed.append(n_ctx)
        return {"ok": True}

    svc, s, _store, db = with_block(tmp_path, registry_block(), builtin_context=context)
    with pytest.raises(TextModelError) as e:
        await svc.save({"builtin_n_ctx": bad})
    assert e.value.status == 422 and str(e.value) == BUILTIN_CTX_SENTENCE
    assert pushed == [] and s.data["builtin_n_ctx"] is None
    db.close()


async def test_the_context_push_names_the_saved_model(tmp_path):
    """#47/W4: the fit is costed for the row the next clean-up will load, so a 9B that cannot hold 64K is
    refused instead of being costed as the 2B. The saved card key travels with the push."""
    pushed = []

    async def context(n_ctx, model=None):
        pushed.append((n_ctx, model))
        return {"ok": True, "n_ctx": n_ctx}

    svc, s, _store, db = with_block(tmp_path, registry_block(), builtin_context=context,
                                    settings=FakeSettings(builtin_model="3.5-4b"))
    await svc.save({"builtin_n_ctx": 32768})
    assert pushed == [(32768, "3.5-4b")]
    assert s.data["builtin_n_ctx"] == 32768
    db.close()


async def test_the_context_push_sends_no_model_when_nothing_is_saved(tmp_path):
    """A card with no saved key has no row to cost: the push is the old `{"n_ctx": …}` shape (and a hook from
    before the argument is called the old way)."""
    pushed = []

    async def context(n_ctx):
        pushed.append(n_ctx)
        return {"ok": True}

    svc, _s, _store, db = with_block(tmp_path, registry_block(), builtin_context=context)
    await svc.save({"builtin_n_ctx": 16384})
    assert pushed == [16384]
    db.close()


def test_the_context_presets_and_every_256_step_are_accepted_unchanged(tmp_path):
    svc, _s, _store, db = with_block(tmp_path, registry_block())
    for value in (8192, 16384, 32768, 65536, 8192 + 256):
        assert svc._check_context(value) == value
    assert svc._check_context(16400) == 16384
    with pytest.raises(TextModelError):
        svc._check_context(70000)                          # refused, never clamped to 65536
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
    # #47/W4: a named model is posted too, so the worker costs the fit for that row (never sent when unnamed)
    assert (await w.text_context(32768, model="3.5-9b"))["n_ctx"] == 32768
    assert seen[-1] == ("POST", "http://w.local:9000/text/context", {"n_ctx": 32768, "model": "3.5-9b"})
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
    # #47/W4: the named card key rides along so the worker costs the fit for that row
    assert (await w.text_context(32768, model="3.5-2b"))["ok"] is True
    assert seen[-1][1] == "/text/context" and seen[-1][2] == {"n_ctx": 32768, "model": "3.5-2b"}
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
    # #54: the probe also answers the card's `residency` (this mock answers the route but lists nothing, and no
    # model is saved yet)
    assert body["residency"] == {"supported": True, "loaded": None, "model": None}
    assert len(v1_list_calls(calls)) == 1
    # the cache: a second call does not hit the server
    assert (await h.client.get("/api/textmodel/models?source=lmstudio")).json()["cached"] is True
    assert len(v1_list_calls(calls)) == 1
    r = await h.client.get("/api/textmodel/models?source=lmstudio&refresh=1")
    assert r.json()["cached"] is False and len(v1_list_calls(calls)) == 2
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
    # #54: the test is one LM Studio call outside a run, so it holds the model for itself (a residency read
    # first) — exactly one chat is sent
    assert [c["url"] for c in calls if c["url"].endswith("/chat/completions")] == [
        DEFAULT_BASE_URL["lmstudio"] + "/chat/completions"]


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


async def test_api_put_takes_a_blocked_registry_row_and_warns(h):
    """#47/Q2 = A through the route: a row this card cannot hold is saved (200) with its reason in the state."""
    h.worker.text_block = registry_block()
    await h.svc.health.refresh()
    r = await h.client.put("/api/textmodel", json={"builtin_model": "3.5-9b"})
    assert r.status_code == 200, r.text
    body = r.json()["builtin"]
    assert body["model"] == "3.5-9b"
    row = next(m for m in body["models"] if m["key"] == "3.5-9b")
    assert row["unverified_on_card"] is True
    assert row["disabled_reason"] == "qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB."
    assert (await h.client.get("/api/settings")).json()["builtin_model"] == "3.5-9b"
    # registry-shaped but not published by this worker, and plain garbage, are both 422
    for bad in ("3.5-8b", "not-a-key"):
        r = await h.client.put("/api/textmodel", json={"builtin_model": bad})
        assert r.status_code == 422, bad
        assert "does not offer" in r.json()["error"] or "model key" in r.json()["error"]
    assert (await h.client.get("/api/settings")).json()["builtin_model"] == "3.5-9b"
    assert (await h.client.put("/api/textmodel", json={"builtin_n_ctx": 4000})).status_code == 422
    assert (await h.client.put("/api/textmodel", json={"unload_whisper": "no"})).status_code == 422
    # the swap tick and the context still round-trip through the API (band `swap`: off is a risk)
    r = await h.client.put("/api/textmodel", json={"unload_whisper": False, "builtin_n_ctx": 8192})
    body = r.json()["builtin"]
    assert body["unload_whisper"] is False and body["n_ctx_saved"] == 8192 and body["risk"] is True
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
    # #47g: a custom size is snapped to a 256-token step in the push and in what is stored
    h.worker.text_context_calls.clear()
    b = (await h.client.put("/api/textmodel", json={"builtin_n_ctx": 16400})).json()["builtin"]
    assert h.worker.text_context_calls == [16384]
    assert b["n_ctx_saved"] == 16384 and b["context_pending"] is False
    assert (await h.client.get("/api/settings")).json()["builtin_n_ctx"] == 16384
    # clearing the preference does not push anything: the worker keeps the context it runs
    h.worker.text_context_calls.clear()
    b = (await h.client.put("/api/textmodel", json={"builtin_n_ctx": None})).json()["builtin"]
    assert h.worker.text_context_calls == []
    assert b["n_ctx_saved"] is None and b["n_ctx"] == 16384
    assert (await h.client.put("/api/textmodel", json={"builtin_n_ctx": 4096})).status_code == 422
    assert (await h.client.put("/api/textmodel", json={"builtin_n_ctx": 70000})).status_code == 422
    assert h.worker.text_context_calls == []
    # #47/W4: the push names the saved card key (the row the next clean-up loads), so the worker costs its fit
    h.worker.text_context_models.clear()
    await h.client.put("/api/textmodel", json={"builtin_model": "3b"})
    h.worker.text_context_calls.clear()
    await h.client.put("/api/textmodel", json={"builtin_n_ctx": 8192})
    assert h.worker.text_context_calls == [8192]
    assert h.worker.text_context_models == ["3b"]


async def test_a_refused_context_is_not_saved(h):
    from whisper_app.worker_client import WorkerBusy, WorkerStatusError

    h.worker.text_context_error = WorkerBusy("busy: a transcription is running")
    r = await h.client.put("/api/textmodel", json={"builtin_n_ctx": 8192})
    assert r.status_code == 409 and "transcription" in r.json()["error"]
    assert (await h.client.get("/api/settings")).json()["builtin_n_ctx"] is None
    # #47g: the 507 keeps the numbers the card needs to offer `Turn on Unload Whisper` / a smaller context
    h.worker.text_context_error = WorkerStatusError(
        "worker 507: vram_insufficient", 507,
        {"error": "vram_insufficient", "need_mb": 4567, "free_mb": 700, "peak_mb": 5230, "whisper_mb": 1500,
         "released_mb": 1500, "band": "swap", "n_ctx": 32768, "max_fitting_n_ctx": 16384, "holders": [],
         "message": "Not enough VRAM to load the clean-up model at 32K."})
    r = await h.client.put("/api/textmodel", json={"builtin_n_ctx": 32768})
    assert r.status_code == 507
    body = r.json()
    assert body["need_mb"] == 4567 and body["free_mb"] == 700
    assert body["max_fitting_n_ctx"] == 16384 and body["peak_mb"] == 5230
    assert body["whisper_mb"] == 1500 and body["released_mb"] == 1500
    assert body["band"] == "swap" and body["n_ctx"] == 32768
    assert body["error"] == "Not enough VRAM to load the clean-up model at 32K."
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


# ---------------------------------------------------------------- #49: custom GGUF models from Hugging Face
def custom_block(**over) -> dict:
    """A #47 registry block plus what #49 adds: the `custom` budget and one installed custom row.

    The custom row is the worker's own shape (`group: "custom"`, its provenance, its estimated peak) so this
    file asserts forwarding, not a second opinion: every number below is one the app must repeat untouched.
    """
    block = registry_block(**over)
    block["custom"] = {"supported": True, "used_mb": 2480, "total_mb": 24576, "models": 1, "max_models": 5,
                       "max_file_mb": 12288, "free_disk_mb": 90000,
                       "supported_architectures": ["qwen35", "qwen2", "llama"]}
    block["models"] = block["models"] + [{
        "id": CUSTOM_ID, "key": CUSTOM_ID, "label": "Qwen3.5-4B-Q4_K_M", "custom": True, "group": "custom",
        "repo": "unsloth/Qwen3.5-4B-GGUF", "revision": "7f3c1a2d4e5f60718293a4b5c6d7e8f901234567",
        "licence": "apache-2.0",
        "licence_name": "Apache-2.0", "licence_url": "https://www.apache.org/licenses/LICENSE-2.0",
        "arch": "qwen35", "context_length": 262144, "blocked_reason": None, "vram_estimated": True,
        "vram_unknown": False, "quant": "Q4_K_M", "size_bytes": 2_600_000_000, "peak_mb": 3700,
        "need_mb": 4912, "kv_mb": 1024, "min_total_mb": None, "installed": True, "default": False,
        "allowed": True, "unverified_on_card": True, "suggested": False,
        "download": {"status": "idle", "bytes": 0, "total": None, "error": None}}]
    return block


def custom_weather(**over) -> dict:
    """The `custom` block the app returns: the worker's, plus the app's own transient `warning` (null here)."""
    return {"supported": True, "used_mb": 2480, "total_mb": 24576, "models": 1, "max_models": 5,
            "max_file_mb": 12288, "free_disk_mb": 90000,
            "supported_architectures": ["qwen35", "qwen2", "llama"], "warning": None}


async def custom_ready(h):
    """The fake worker's block as a #49 worker publishes it (custom models supported), refreshed into /health."""
    h.worker.text_block = custom_block()
    await h.svc.health.refresh()


def test_a_worker_from_before_49_publishes_an_unsupported_custom_block(tmp_path):
    """No `custom` block (a Mac, or a CUDA worker from before #49): the card hides `Add model…` — never a
    guess at the caps, and never a route the worker does not have."""
    svc, _s, _store, db = with_block(tmp_path, registry_block())
    assert svc.builtin()["custom"] == {
        "supported": False, "used_mb": 0, "total_mb": 0, "models": 0, "max_models": 0, "max_file_mb": 0,
        "free_disk_mb": None, "supported_architectures": [], "warning": None}
    assert svc.custom_supported() is False
    db.close()


def test_no_block_at_all_publishes_the_same_unsupported_custom_block(tmp_path):
    svc, _s, _store, db = service(tmp_path)
    assert svc.builtin()["custom"]["supported"] is False
    assert svc.custom_supported() is False
    db.close()


def test_the_custom_block_and_its_rows_are_forwarded_field_for_field(tmp_path):
    svc, _s, _store, db = with_block(tmp_path, custom_block())
    b = svc.builtin()
    assert svc.custom_supported() is True
    assert b["custom"] == custom_weather()
    custom = next(m for m in b["models"] if m["custom"])
    assert custom["key"] == CUSTOM_ID and len(CUSTOM_ID) == 34
    assert custom["group"] == "custom" and custom["label"] == "Qwen3.5-4B-Q4_K_M"
    assert custom["repo"] == "unsloth/Qwen3.5-4B-GGUF"
    assert custom["revision"] == "7f3c1a2d4e5f60718293a4b5c6d7e8f901234567"
    assert custom["licence"] == "apache-2.0"
    assert custom["licence_name"] == "Apache-2.0"
    assert custom["licence_url"] == "https://www.apache.org/licenses/LICENSE-2.0"
    assert custom["arch"] == "qwen35" and custom["context_length"] == 262144
    assert custom["vram_estimated"] is True and custom["vram_unknown"] is False
    assert custom["blocked_reason"] is None
    # 49c: nothing has measured it on this card, so the worker's own flag is kept even though allowed is True
    assert custom["unverified_on_card"] is True and custom["allowed"] is True
    # a registry row is unchanged: builtin group, no provenance
    row = next(m for m in b["models"] if m["key"] == "3.5-2b")
    assert row["custom"] is False and row["group"] == "builtin" and row["repo"] is None
    db.close()


def test_a_custom_row_keeps_the_licence_id_when_the_hub_names_no_display_name(tmp_path):
    """QA: a repository usually carries the SPDX id (`licence: "apache-2.0"`) but often no display name
    (`licence_name: null`). The card falls back to the id, so a row that dropped it read as having no licence
    at all (`… · llama.cpp`). The id is forwarded exactly as the worker sends it, and a row that publishes none
    stays null — the app never derives one from the name or the repo."""
    block = custom_block()
    raw = next(m for m in block["models"] if m.get("custom"))
    raw.update({"licence": "apache-2.0", "licence_name": None, "licence_url": None})
    svc, _s, _store, db = with_block(tmp_path, block)
    custom = next(m for m in svc.builtin()["models"] if m["custom"])
    assert custom["licence"] == "apache-2.0"
    assert custom["licence_name"] is None and custom["licence_url"] is None
    # an explicit null, then no field at all (a worker from before #49): both are None, never an invented id
    raw["licence"] = None
    assert next(m for m in svc.builtin()["models"] if m["custom"])["licence"] is None
    raw.pop("licence")
    assert next(m for m in svc.builtin()["models"] if m["custom"])["licence"] is None
    db.close()


def test_custom_support_is_read_as_a_real_boolean_and_the_architecture_list_as_a_list(tmp_path):
    """A `"false"` string is not support (a `bool()` made it true), and a bare string is not a list of
    architectures — both are dropped rather than half-forwarded."""
    block = custom_block()
    block["custom"] = {**block["custom"], "supported": "false", "supported_architectures": "qwen35"}
    svc, _s, _store, db = with_block(tmp_path, block)
    assert svc.builtin()["custom"]["supported"] is False
    assert svc.builtin()["custom"]["supported_architectures"] == []
    assert svc.custom_supported() is False
    # the real boolean and a real list pass through untouched
    svc2, _s2, _store2, db2 = with_block(tmp_path, custom_block())
    assert svc2.builtin()["custom"]["supported"] is True
    assert svc2.builtin()["custom"]["supported_architectures"] == ["qwen35", "qwen2", "llama"]
    db.close()
    db2.close()


def test_a_custom_id_is_accepted_by_shape_when_the_worker_publishes_no_block(tmp_path):
    """With no block to check against (a Mac, or a worker from before #49) the shape is the only check — and a
    custom id is ~34 characters, well past the old 32-character bound."""
    svc, s, _store, db = service(tmp_path)
    svc.update({"builtin_model": CUSTOM_ID})
    assert s.data["builtin_model"] == CUSTOM_ID
    for bad in ("custom-../../x", "custom-a/b-01234567", "custom-abc-0123456", "custom-abc-0123456789",
                "/etc/passwd"):
        with pytest.raises(TextModelError) as e:
            svc.update({"builtin_model": bad})
        assert e.value.status == 422, bad
    assert s.data["builtin_model"] == CUSTOM_ID              # a refused value is never stored
    db.close()


async def test_api_put_takes_a_custom_model_and_it_becomes_the_choice(h):
    """The 34-character id round-trips through PUT (it would 422 on the old 32-character bound) and the row is
    a normal, selectable model — a custom row is not second-class once it is installed."""
    await custom_ready(h)
    r = await h.client.put("/api/textmodel", json={"builtin_model": CUSTOM_ID})
    assert r.status_code == 200, r.text
    b = r.json()["builtin"]
    assert b["model"] == CUSTOM_ID and b["model_missing"] is False
    assert (await h.client.get("/api/settings")).json()["builtin_model"] == CUSTOM_ID
    await h.client.put("/api/textmodel", json={"source": "builtin"})
    state = (await h.client.get("/api/textmodel")).json()
    assert state["ready"] is True and state["reason"] is None
    # a custom id this worker does not publish is still 422 (the block is the authority)
    r = await h.client.put("/api/textmodel", json={"builtin_model": "custom-nope-0a1b2c3d"})
    assert r.status_code == 422 and "does not offer" in r.json()["error"]


async def test_api_put_refuses_a_path_like_value(h):
    await custom_ready(h)
    for bad in ("custom-../../x", "custom-a/b-01234567"):
        r = await h.client.put("/api/textmodel", json={"builtin_model": bad})
        assert r.status_code == 422, bad


async def test_api_custom_inspect_forwards_the_repository_and_the_workers_payload(h):
    """49b: the id *and* a huggingface.co URL (with `?revision=`) are forwarded untouched — the worker is the
    only place that normalises them and pins the commit."""
    await custom_ready(h)
    url = "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF"
    r = await h.client.post("/api/textmodel/custom/inspect",
                            json={"repo": url, "revision": "7f3c1a2", "source": "hf"})
    assert r.status_code == 200, r.text
    assert h.worker.custom_inspect_calls == [{"repo": url, "revision": "7f3c1a2"}]
    body = r.json()
    assert body["repo"] == "unsloth/Qwen3.5-4B-GGUF" and body["revision_short"] == "7f3c1a2"
    assert body["licence"]["name"] == "Apache-2.0"
    assert body["files"][0]["name"] == "Qwen3.5-4B-Q4_K_M.gguf"
    assert body["files"][0]["id"] == CUSTOM_ID and body["files"][0]["blocked_reason"] is None
    assert body["disk"]["max_file_mb"] == 12288


async def test_api_custom_inspect_passes_the_workers_errors_through(h):
    """The worker's own status, sentence and `code` reach the card — a 404 for a missing repo is not the
    "worker needs an update" 409, because it carries a `code`."""
    from whisper_app.worker_client import WorkerStatusError

    await custom_ready(h)
    repo_404 = ("Hugging Face has no public x/y — it may not exist, be private, or need signing in, which "
                "this worker doesn't do.")
    h.worker.custom_error = WorkerStatusError("worker 404: no such repo", 404,
                                              {"error": repo_404, "code": "repo_not_found"})
    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x/y"})
    assert r.status_code == 404
    body = r.json()
    assert body["error"] == repo_404 and body["detail"] == repo_404
    assert body["code"] == "repo_not_found"

    bad_id = "That isn't a repository id. Use owner/name, like unsloth/Qwen3.5-4B-GGUF."
    h.worker.custom_error = WorkerStatusError("worker 422: bad id", 422,
                                              {"error": bad_id, "code": "bad_repo"})
    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x"})
    assert r.status_code == 422 and r.json()["error"] == bad_id and r.json()["code"] == "bad_repo"

    cap = "You can add up to 5 custom models — remove one first."
    h.worker.custom_error = WorkerStatusError("worker 409: cap", 409, {"error": cap, "code": "cap_models"})
    r = await h.client.post("/api/textmodel/custom/model",
                            json={"repo": "x/y", "file": "a.gguf", "licence_ack": True})
    assert r.status_code == 409 and r.json()["error"] == cap and r.json()["code"] == "cap_models"


async def test_api_custom_add_answers_202_when_the_download_started(h):
    """W1: 202 is only for a download that really started. 49/Q3: adding a model is not switching — the saved
    choice is untouched and `builtin_model` is never written."""
    await custom_ready(h)
    before = (await h.client.get("/api/settings")).json()["builtin_model"]
    r = await h.client.post("/api/textmodel/custom/model",
                            json={"repo": "unsloth/Qwen3.5-4B-GGUF", "file": "Qwen3.5-4B-Q4_K_M.gguf",
                                  "revision": "7f3c1a2", "licence_ack": True})
    assert r.status_code == 202, r.text
    assert h.worker.custom_add_calls == [{"source": "hf", "repo": "unsloth/Qwen3.5-4B-GGUF",
                                          "file": "Qwen3.5-4B-Q4_K_M.gguf", "licence_ack": True,
                                          "revision": "7f3c1a2"}]
    b = r.json()["builtin"]
    row = next(m for m in b["models"] if m["custom"])
    assert row["key"] == CUSTOM_ID and row["download"]["status"] == "running"
    assert row["installed"] is False
    assert b["custom"]["models"] == 1 and b["custom"]["supported"] is True
    assert b["custom"]["warning"] is None                 # nothing to say: the download is running
    # the effective model is still the worker's default row, and nothing was saved
    assert before is None and b["model"] == "3.5-2b" and b["model_missing"] is False
    assert (await h.client.get("/api/settings")).json()["builtin_model"] == before
    # a custom row is an ordinary row for the built-in routes: `Retry download` and `Remove from disk` name
    # its id, exactly like a registry key
    r = await h.client.post("/api/textmodel/builtin/download", json={"model": CUSTOM_ID})
    assert r.status_code == 202 and h.worker.text_download_calls == [CUSTOM_ID]
    r = await h.client.delete(f"/api/textmodel/builtin/model?model={CUSTOM_ID}")
    assert r.status_code == 200 and h.worker.text_delete_calls == [CUSTOM_ID]


async def test_api_custom_add_answers_200_and_keeps_the_workers_warning(h):
    """W1: a 200 from the worker (another download is running) is a 200 here, with its sentence in
    `builtin.custom.warning` so the card can say why no progress line appeared. The entry is in the list."""
    await custom_ready(h)
    h.worker.custom_add_busy = True
    r = await h.client.post("/api/textmodel/custom/model",
                            json={"repo": "unsloth/Qwen3.5-4B-GGUF", "file": "Qwen3.5-4B-Q4_K_M.gguf",
                                  "licence_ack": True})
    assert r.status_code == 200, r.text
    b = r.json()["builtin"]
    assert b["custom"]["warning"] == "Wait for the download to finish."
    assert next(m for m in b["models"] if m["custom"])["key"] == CUSTOM_ID
    # the warning is the answer to that one call, never stored: the next read has none
    assert (await h.client.get("/api/textmodel")).json()["builtin"]["custom"]["warning"] is None


async def test_a_truthy_non_boolean_licence_tick_is_not_consent(tmp_path):
    """W2: `1`, `"true"` and `"yes"` are all truthy — `bool()` recorded consent nobody gave. Only `True`
    adds, and the check runs before the worker is asked (no hook is wired here)."""
    svc, _s, _store, db = service(tmp_path)
    for bad in (1, "true", "yes", None, False):
        with pytest.raises(TextModelError) as e:
            await svc.custom_add(repo="x/y", file="a.gguf", licence_ack=bad)
        assert e.value.status == 422 and str(e.value) == CUSTOM_LICENCE_REQUIRED, bad
    db.close()


async def test_api_custom_add_writes_no_setting(h, monkeypatch):
    """49/Q3 again, from the database's side: an add must not touch `builtin_model` (or anything else)."""
    await custom_ready(h)
    writes = []
    real = h.svc.db.set_setting

    def spy(key, value):
        writes.append((key, value))
        return real(key, value)

    monkeypatch.setattr(h.svc.db, "set_setting", spy)
    r = await h.client.post("/api/textmodel/custom/model",
                            json={"repo": "unsloth/Qwen3.5-4B-GGUF", "file": "Qwen3.5-4B-Q4_K_M.gguf",
                                  "licence_ack": True})
    assert r.status_code == 202, r.text
    assert [w for w in writes if w[0] == "builtin_model"] == []


async def test_api_custom_remove_drops_the_entry_not_the_file(h):
    """49e: `Remove from list`. The worker's 409 (in memory / downloading / still on disk) is its own
    sentence, passed through with its `code`."""
    from whisper_app.worker_client import WorkerStatusError

    await custom_ready(h)
    await h.client.post("/api/textmodel/custom/model",
                        json={"repo": "unsloth/Qwen3.5-4B-GGUF", "file": "Qwen3.5-4B-Q4_K_M.gguf",
                              "licence_ack": True})
    r = await h.client.delete(f"/api/textmodel/custom/model?model={CUSTOM_ID}")
    assert r.status_code == 200, r.text
    assert h.worker.custom_delete_calls == [CUSTOM_ID]
    assert [m for m in r.json()["builtin"]["models"] if m["custom"]] == []
    assert r.json()["builtin"]["custom"]["models"] == 0

    h.worker.custom_error = WorkerStatusError("worker 409: on disk", 409,
                                              {"error": "Remove it from disk first.", "code": "on_disk"})
    r = await h.client.delete(f"/api/textmodel/custom/model?model={CUSTOM_ID}")
    assert r.status_code == 409 and r.json()["error"] == "Remove it from disk first."
    assert r.json()["code"] == "on_disk"
    # the model id is required, and bounded like the other keys
    assert (await h.client.delete("/api/textmodel/custom/model")).status_code == 422
    assert (await h.client.delete(f"/api/textmodel/custom/model?model={'c' * 65}")).status_code == 422


async def test_api_custom_errors_map_to_the_three_app_sentences(h):
    """A worker with no `/text/custom/*` route (a bare 404/503, no `code`) is a 409 "needs a worker update"; a
    read timeout is a 504 "try again"; an unreachable worker is the Built-in offline sentence. A 400/404 that
    carries no `code` for another reason is the worker's own answer, and a 502 keeps its sentence and `code`."""
    from whisper_app.worker_client import WorkerBusy, WorkerOffline, WorkerStatusError, WorkerTimeout

    await custom_ready(h)
    h.worker.custom_error = WorkerStatusError("worker 404: Not Found", 404, {"detail": "Not Found"})
    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x/y"})
    assert r.status_code == 409 and r.json()["error"] == CUSTOM_NO_ROUTE

    h.worker.custom_error = WorkerStatusError("worker 503: unavailable", 503,
                                              {"detail": "Service Unavailable"})
    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x/y"})
    assert r.status_code == 409 and r.json()["error"] == CUSTOM_NO_ROUTE

    # a 400 without a `code` is a malformed body, not a missing route: the worker's own sentence, status kept
    h.worker.custom_error = WorkerStatusError(
        "worker 400: expected", 400, {"error": 'expected {"repo": "owner/name"}'})
    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x/y"})
    assert r.status_code == 400 and r.json()["error"] == 'expected {"repo": "owner/name"}'
    assert "code" not in r.json()

    # a 503 **with** a code is a real worker answer, not a missing route
    h.worker.custom_error = WorkerStatusError(
        "worker 503: huggingface_unreachable", 503,
        {"error": "Hugging Face didn't answer — check this machine's connection.",
         "code": "huggingface_unreachable"})
    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x/y"})
    assert r.status_code == 503
    assert r.json()["error"] == "Hugging Face didn't answer — check this machine's connection."
    assert r.json()["code"] == "huggingface_unreachable"

    # 502: Hugging Face answered something unusable — the worker's sentence and code, never a 500 of ours
    h.worker.custom_error = WorkerStatusError(
        "worker 502: unreachable", 502,
        {"error": "Hugging Face answered 502.", "code": "unreachable"})
    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x/y"})
    assert r.status_code == 502 and r.json()["error"] == "Hugging Face answered 502."
    assert r.json()["code"] == "unreachable"

    h.worker.custom_error = WorkerTimeout("worker call timed out at w.local/text/custom/inspect")
    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x/y"})
    assert r.status_code == 504 and r.json()["error"] == CUSTOM_TIMEOUT

    h.worker.custom_error = WorkerOffline("worker unreachable at w.local:9001")
    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x/y"})
    assert r.status_code == 503 and r.json()["error"] == BUILTIN_OFFLINE

    h.worker.custom_error = WorkerBusy("busy: a transcription is running")
    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x/y"})
    assert r.status_code == 409 and "transcription" in r.json()["error"]


async def test_api_custom_routes_on_a_pool_with_no_worker_answer_503(h):
    """C1: a fresh app-only install has no worker row at all, so the pool's client is `NoWorker`. The three
    routes must answer the documented 503 — not a 500 AttributeError from a missing method."""
    h.svc.db.execute("DELETE FROM workers")
    h.svc.health.online, h.svc.health.last = False, {}
    assert h.svc.workers.rows() == []
    assert h.svc.text_models.builtin()["custom"]["supported"] is False

    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x/y"})
    assert r.status_code == 503 and r.json()["error"] == BUILTIN_OFFLINE, r.text
    r = await h.client.post("/api/textmodel/custom/model",
                            json={"repo": "x/y", "file": "a.gguf", "licence_ack": True})
    assert r.status_code == 503 and r.json()["error"] == BUILTIN_OFFLINE, r.text
    r = await h.client.delete(f"/api/textmodel/custom/model?model={CUSTOM_ID}")
    assert r.status_code == 503 and r.json()["error"] == BUILTIN_OFFLINE, r.text


async def test_api_custom_routes_validate_the_boundary(h):
    """The app bounds what it forwards and never invents a worker sentence for a repository it cannot parse:
    the id/URL rules stay in the worker, which is also where the licence and the checksum live. Validation
    runs before the capability check, so a bad request is a 422 even on a worker with no custom support."""
    assert (await h.client.post("/api/textmodel/custom/inspect", json={})).status_code == 422
    assert (await h.client.post("/api/textmodel/custom/inspect",
                                json={"repo": "x" * 513})).status_code == 422
    assert (await h.client.post("/api/textmodel/custom/inspect",
                                json={"repo": "x/y", "source": "modelscope"})).status_code == 422
    assert (await h.client.post("/api/textmodel/custom/model",
                                json={"repo": "x/y", "file": "a.gguf",
                                      "licence_ack": "yes"})).status_code == 422
    # W2: a missing tick is refused by the app, before the worker is asked (no support is published here)
    r = await h.client.post("/api/textmodel/custom/model", json={"repo": "x/y", "file": "a.gguf"})
    assert r.status_code == 422 and r.json()["error"] == CUSTOM_LICENCE_REQUIRED
    # W3: the limits match the worker's (a 200-byte file name, a 200-character revision), so the app never
    # 422s a value the worker would take
    assert (await h.client.post("/api/textmodel/custom/model",
                                json={"repo": "x/y", "file": "f" * 257,
                                      "licence_ack": True})).status_code == 422
    assert (await h.client.post("/api/textmodel/custom/inspect",
                                json={"repo": "x/y", "revision": "r" * 257})).status_code == 422
    assert h.worker.custom_inspect_calls == [] and h.worker.custom_add_calls == []


async def test_a_native_mac_worker_refuses_custom_routes_with_the_app_sentence(h):
    """The Mac's path is unchanged: its row still reads as `3b`, Built-in is still available, and the custom
    area says `supported: false`. A custom route is refused with the update sentence **before** the worker is
    asked (it has no such route), never a 500."""
    h.worker.text_block = native_block()
    await h.svc.health.refresh()
    state = (await h.client.get("/api/textmodel")).json()
    b = state["builtin"]
    assert b["available"] is True and b["model"] == "3b"
    assert b["custom"]["supported"] is False
    assert b["models"][0]["custom"] is False and b["models"][0]["group"] == "builtin"
    assert b["models"][0]["installed"] is True and b["models"][0]["label"] == "Qwen2.5-3B-Instruct-4bit"
    assert b["download_supported"] is False and b["download_reason"] == BUILTIN_NO_DOWNLOAD
    assert (await h.client.get("/api/health")).json()["features"]["builtin_text_model"] is True
    r = await h.client.post("/api/textmodel/custom/inspect", json={"repo": "x/y"})
    assert r.status_code == 409 and r.json()["error"] == CUSTOM_NO_ROUTE
    assert h.worker.custom_inspect_calls == []          # the Mac is never sent a route it does not have


async def test_a_context_the_worker_cannot_cost_is_saved_and_pending(h):
    """W4: `POST /text/context` on a `vram_unknown` custom row answers 409 `context_unknown`. That is not a
    failure — the preference is stored and `context_pending` says it is not applied — while a genuine 409
    (busy) is still a failure and saves nothing."""
    from whisper_app.worker_client import WorkerBusy, WorkerStatusError

    block = custom_block()
    block["models"][-1]["vram_unknown"] = True
    block["models"][-1]["kv_mb_per_1k"] = None
    h.worker.text_block = block
    await h.svc.health.refresh()
    await h.client.put("/api/textmodel", json={"builtin_model": CUSTOM_ID})

    h.worker.text_context_error = WorkerStatusError(
        "worker 409: context_unknown", 409,
        {"error": "This model's VRAM cannot be estimated on this card.", "code": "context_unknown",
         "model": CUSTOM_ID})
    r = await h.client.put("/api/textmodel", json={"builtin_n_ctx": 32768})
    assert r.status_code == 200, r.text
    b = r.json()["builtin"]
    # the worker still runs 16K (its block says so): saved, not applied
    assert b["n_ctx_saved"] == 32768 and b["n_ctx"] == 16384 and b["context_pending"] is True
    settings = (await h.client.get("/api/settings")).json()
    assert settings["builtin_n_ctx"] == 32768 and settings["builtin_model"] == CUSTOM_ID

    # a genuine 409 is still a refusal: nothing is saved, and the old preference stays
    h.worker.text_context_error = WorkerBusy("busy: a transcription is running")
    r = await h.client.put("/api/textmodel", json={"builtin_n_ctx": 8192})
    assert r.status_code == 409 and "transcription" in r.json()["error"]
    assert (await h.client.get("/api/settings")).json()["builtin_n_ctx"] == 32768


async def test_the_worker_client_speaks_the_custom_routes():
    """The CUDA worker is an `OpenAICompatWorker`; the Mac's is a `WorkerClient`. Both must send the three
    routes the same way, keep the add's 202/200 answer (W1), and keep a refusal's status **and** body (a 409
    here is not `WorkerBusy`)."""
    from whisper_app.worker_client import (OpenAICompatWorker, WorkerClient, WorkerStatusError,
                                           WorkerTimeout)

    seen = []

    def handler(request):
        seen.append({"method": request.method, "path": request.url.path,
                     "query": request.url.query.decode(),
                     "json": json.loads(request.content) if request.content else None})
        if request.method == "DELETE":
            return httpx.Response(409, json={"error": "Remove it from disk first.", "code": "on_disk"})
        if request.url.path == "/text/custom/model":
            return httpx.Response(200, json={"ok": True, "added": True, "download": {"status": "running"},
                                             "warning": "Wait for the download to finish."})
        return httpx.Response(200, json={"repo": "unsloth/Qwen3.5-4B-GGUF", "files": []})

    for w in (OpenAICompatWorker("http://w.local:9000/v1", None, None,
                                 transport=httpx.MockTransport(handler)),
              WorkerClient("http://w.local:9001", "token", transport=httpx.MockTransport(handler))):
        seen.clear()
        assert (await w.text_custom_inspect("unsloth/Qwen3.5-4B-GGUF", revision="7f3c1a2"))["repo"]             == "unsloth/Qwen3.5-4B-GGUF"
        assert seen[-1]["path"] == "/text/custom/inspect"
        assert seen[-1]["json"] == {"repo": "unsloth/Qwen3.5-4B-GGUF", "revision": "7f3c1a2"}
        # no revision named -> the field is not sent at all (the worker's own default decides)
        await w.text_custom_inspect("unsloth/Qwen3.5-4B-GGUF")
        assert seen[-1]["json"] == {"repo": "unsloth/Qwen3.5-4B-GGUF"}
        # W1: the worker's own 200 and its `warning` come back as they are (never a blanket 202)
        status, body = await w.text_custom_add({"repo": "unsloth/Qwen3.5-4B-GGUF", "file": "a.gguf",
                                                "licence_ack": True})
        assert status == 200 and body["warning"] == "Wait for the download to finish."
        assert seen[-1]["path"] == "/text/custom/model"
        assert seen[-1]["json"] == {"repo": "unsloth/Qwen3.5-4B-GGUF", "file": "a.gguf", "licence_ack": True}
        with pytest.raises(WorkerStatusError) as e:
            await w.text_custom_delete(CUSTOM_ID)
        assert e.value.status == 409 and e.value.body["code"] == "on_disk"
        assert seen[-1]["method"] == "DELETE" and seen[-1]["path"] == "/text/custom/model"
        assert seen[-1]["query"] == f"model={CUSTOM_ID}"
        await w.aclose()

    def slow(request):
        raise httpx.ReadTimeout("too slow", request=request)

    w = OpenAICompatWorker("http://w.local:9000/v1", None, None, transport=httpx.MockTransport(slow))
    with pytest.raises(WorkerTimeout):
        await w.text_custom_inspect("unsloth/Qwen3.5-4B-GGUF")
    await w.aclose()


# ---------------------------------------------------------------- #54 review: the hold, the cancel, the switch
def residency_transport(loaded: list[str], calls: list, *, gate: dict | None = None):
    """A minimal LM Studio `/api/v1` server whose unload can be held open (`gate["unload"]`), for the tests that
    look at a scope while it is being released."""
    gate = gate or {}

    async def handler(request):
        path = request.url.path
        if path.endswith("/api/v1/models"):
            calls.append("list")
            return httpx.Response(200, json={"models": [
                {"key": "lfm3-1.7b", "loaded_instances": [{"id": i} for i in loaded]}]})
        body = json.loads(request.content or b"{}")
        if path.endswith("/models/load"):
            calls.append("load")
            instance = f"inst-{len([c for c in calls if c == 'load'])}"
            loaded.append(instance)
            return httpx.Response(200, json={"instance_id": instance, "status": "loaded"})
        calls.append("unload")
        if gate.get("unload") is not None:
            gate["unload"].set()
            await gate["start"].wait()
        loaded.remove(body["instance_id"])
        return httpx.Response(200, json={"instance_id": body["instance_id"]})

    return httpx.MockTransport(handler)


async def test_a_run_that_starts_during_the_unload_never_adopts_the_dying_instance(tmp_path):
    """W1: the unload lands while the hold and the lock are still in place, so a competing run reads the list
    only afterwards — and then loads its own instance instead of adopting one that is being killed."""
    loaded: list[str] = []
    calls: list = []
    gate = {"unload": asyncio.Event(), "start": asyncio.Event()}
    svc, _s, _store, db = service(tmp_path, transport=residency_transport(loaded, calls, gate=gate))
    cfg = {**svc.config(), "source": "lmstudio", "model": "lfm3-1.7b"}
    first = await svc.begin_run(cfg)
    ending = asyncio.create_task(svc.end_run(first))
    await until(lambda: gate["unload"].is_set())        # the unload is in flight; the lock is still held
    starting = asyncio.create_task(svc.begin_run(cfg))
    await asyncio.sleep(0.05)
    assert calls == ["list", "load", "unload"]          # the new run is waiting, not reading the list
    gate["start"].set()
    await ending
    second = await starting
    assert calls == ["list", "load", "unload", "list", "load"]   # a fresh instance of its own
    await svc.end_run(second)
    assert calls[-1] == "unload" and loaded == []
    db.close()


async def test_a_cancel_during_the_unload_still_releases_the_hold(tmp_path):
    """W2: a second cancel (cancel, then delete) must not leave the refcount raised for ever."""
    loaded: list[str] = []
    calls: list = []
    gate = {"unload": asyncio.Event(), "start": asyncio.Event()}
    svc, _s, _store, db = service(tmp_path, transport=residency_transport(loaded, calls, gate=gate))
    cfg = {**svc.config(), "source": "lmstudio", "model": "lfm3-1.7b"}
    token = await svc.begin_run(cfg)
    ending = asyncio.create_task(svc.end_run(token))
    await until(lambda: gate["unload"].is_set())
    ending.cancel()
    ending.cancel()                                      # the second cancel while the unload waits
    gate["start"].set()
    try:
        await ending
    except asyncio.CancelledError:
        pass
    assert svc._scoped == {} and svc._resident == {}     # the hold is gone, whatever happened
    assert loaded == []                                  # and the instance really went
    again = await svc.begin_run(cfg)                     # that model is not dead for the process
    assert again["key"] is not None
    await svc.end_run(again)
    db.close()


async def test_a_run_joining_the_held_model_still_releases_whisper_once(tmp_path):
    """W4: the card's Test can hold the model first (it never releases Whisper); the clean-up that joins it
    must still release Whisper — once."""
    events: list[str] = []

    async def whisper_unload():
        events.append("whisper")
        return {}

    transport, _chats, res = chat_transport(models=["lfm3-1.7b"])
    svc, s, _store, db = service(tmp_path, transport=transport, whisper_unload=whisper_unload)
    s.set("unload_whisper", True)
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    cfg = {**svc.config(), "source": "lmstudio", "model": "lfm3-1.7b"}
    test_token = await svc._hold(cfg, release_whisper=False)     # what the card's Test does
    assert events == [] and [c[0] for c in res] == ["list", "load"]
    run = await svc.begin_run(cfg)
    assert events == ["whisper"]                                  # the run that joins releases it
    second = await svc.begin_run(cfg)
    assert events == ["whisper"]                                  # a second run does not ask again
    for token in (test_token, run, second):
        await svc.end_run(token)
    assert [c[0] for c in res].count("load") == 1 and [c[0] for c in res].count("unload") == 1
    db.close()


async def test_a_cancel_inside_the_joined_release_does_not_leak_the_hold(tmp_path):
    """W2, the join path: a cancel while the run releases Whisper must give its count back (the Test that holds
    the scope keeps its own, and the last one still unloads)."""
    started = asyncio.Event()

    async def whisper_unload():
        started.set()
        await asyncio.Event().wait()             # never returns: the cancel arrives here

    transport, _chats, res = chat_transport(models=["lfm3-1.7b"])
    svc, s, _store, db = service(tmp_path, transport=transport, whisper_unload=whisper_unload)
    s.set("unload_whisper", True)
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    cfg = {**svc.config(), "source": "lmstudio", "model": "lfm3-1.7b"}
    test_token = await svc._hold(cfg, release_whisper=False)
    joining = asyncio.create_task(svc.begin_run(cfg))
    await until(lambda: started.is_set())
    joining.cancel()
    with pytest.raises(asyncio.CancelledError):
        await joining
    key = test_token["key"]
    assert svc._scoped == {key: 1}               # the run's count is gone; the Test still holds it
    await svc.end_run(test_token)
    assert svc._scoped == {} and svc._resident == {}
    assert [c[0] for c in res].count("unload") == 1
    db.close()


async def test_a_base_url_credential_never_reaches_a_sentence(tmp_path):
    """S6: a password typed into the Base URL stays out of every sentence and log line."""
    assert lmstudio.netloc("http://owner:secret@192.168.1.50:1234/v1") == "192.168.1.50:1234"

    def down(request):
        raise httpx.ConnectError("refused")

    svc, _s, _store, db = service(tmp_path, transport=httpx.MockTransport(down))
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b",
                "base_url": "http://owner:secret@192.168.1.50:1234/v1"})
    out = await svc.probe("lmstudio")
    assert "secret" not in out["detail"] and "owner" not in out["detail"]
    assert out["detail"] == "No answer from 192.168.1.50:1234 — is the local server on?"
    db.close()


# ---------------------------------------------------------------- #54/S1: the worker client's unload
CUDA_HEALTH = {"status": "ok", "backend": "cuda", "device": "cuda", "models_root": "/models", "max_loaded": 2}


def compat_worker(handler):
    from whisper_app.worker_client import OpenAICompatWorker
    return OpenAICompatWorker("http://w.local:9000/v1", None, "large-v3-turbo",
                              transport=httpx.MockTransport(handler))


async def test_unload_frees_the_resident_model_of_a_model_managing_worker():
    """S1: the CUDA worker has no `/unload`; its resident model is unloaded by id, so another model can have the
    VRAM (the worker reloads it on the next transcription)."""
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "large-v3-turbo"}]})
        if request.url.path == "/health":
            return httpx.Response(200, json={**CUDA_HEALTH, "loaded_models": ["large-v3-turbo"],
                                             "models": [{"id": "large-v3-turbo", "loaded": True}]})
        if request.url.path == "/api/system":
            return httpx.Response(200, json={"vram_used_mb": 100, "vram_total_mb": 8188})
        if request.url.path == "/models/large-v3-turbo/unload":
            return httpx.Response(200, json={"ok": True, "was_loaded": True})
        return httpx.Response(404, json={"error": "not found"})

    w = compat_worker(handler)
    assert (await w.unload())["was_loaded"] is True
    assert seen.count(("POST", "/models/large-v3-turbo/unload")) == 1
    await w.aclose()


async def test_unload_sends_nothing_to_a_plain_openai_server():
    """A plain OpenAI-compatible server publishes no model list: there is no route to send and nothing to free."""
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "whisper-1"}]})
        return httpx.Response(404, json={"error": "not found"})

    w = compat_worker(handler)
    assert await w.unload() == {}
    assert [p for _m, p in seen if p.startswith("/models/")] == []
    await w.aclose()


async def test_unload_sends_nothing_when_no_model_is_resident():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "large-v3-turbo"}]})
        if request.url.path == "/health":
            return httpx.Response(200, json={**CUDA_HEALTH, "loaded_models": [],
                                             "models": [{"id": "large-v3-turbo", "loaded": False}]})
        if request.url.path == "/api/system":
            return httpx.Response(200, json={"vram_total_mb": 8188})
        return httpx.Response(404, json={"error": "not found"})

    w = compat_worker(handler)
    assert await w.unload() == {}
    assert [p for _m, p in seen if p.startswith("/models/")] == []
    await w.aclose()


async def test_unload_propagates_the_workers_busy_and_its_offline():
    from whisper_app.worker_client import WorkerBusy, WorkerOffline

    def busy(request):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "large-v3-turbo"}]})
        if request.url.path == "/health":
            return httpx.Response(200, json={**CUDA_HEALTH, "loaded_models": ["large-v3-turbo"],
                                             "models": [{"id": "large-v3-turbo", "loaded": True}]})
        if request.url.path == "/api/system":
            return httpx.Response(200, json={"vram_total_mb": 8188})
        return httpx.Response(409, json={"error": "busy: transcription in progress"})

    w = compat_worker(busy)
    with pytest.raises(WorkerBusy):
        await w.unload()
    await w.aclose()

    def offline(request):
        raise httpx.ConnectError("refused")

    w2 = compat_worker(offline)
    with pytest.raises(WorkerOffline):
        await w2.unload()
    await w2.aclose()
