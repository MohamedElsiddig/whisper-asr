"""GS-1: `/api/gpu-share*` — the GPU sharing card's routes (docs/API-CONTRACT.md "GPU sharing (shared base)").

The worker is the conftest fake (a Mac, unified memory); LM Studio is a MockTransport on the text model's seam. No
model is loaded and nothing leaves the process.
"""
import asyncio
import json

import httpx


def lm_studio(loaded=None, models=("hermes-4b", "qwen-4b")):
    state = {"loaded": {k: list(v) for k, v in (loaded or {}).items()}, "unloads": []}

    def handler(request):
        path = request.url.path
        if path.endswith("/api/v1/models"):
            return httpx.Response(200, json={"models": [
                {"key": k, "display_name": k.upper(), "type": "llm", "size_bytes": 3_000_000_000,
                 "loaded_instances": [{"id": i, "config": {}} for i in state["loaded"].get(k, [])]} for k in models]})
        if path.endswith("/api/v1/models/load"):
            key = json.loads(request.content)["model"]
            state["loaded"].setdefault(key, []).append(f"new-{key}")
            return httpx.Response(200, json={"instance_id": f"new-{key}"})
        if path.endswith("/api/v1/models/unload"):
            body = json.loads(request.content)
            state["unloads"].append(body["instance_id"])
            for ids in state["loaded"].values():
                if body["instance_id"] in ids:
                    ids.remove(body["instance_id"])
            return httpx.Response(200, json=body)
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler), state


async def test_get_reports_the_migrated_policy_the_domain_and_memory(h, monkeypatch):
    transport, _ = lm_studio()
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    body = (await h.client.get("/api/gpu-share")).json()
    assert body["policy"] == "smart" and body["may_unload"] == [] and body["worker"] == "auto"
    assert body["margin_mb"] == 600 and body["min_resident_sec"] == 10
    assert body["domain"]["shared"] is True and body["domain"]["why"] == "same machine"
    assert body["memory"]["kind"] == "unified" and body["memory"]["total_mb"] == 36 * 1024
    assert body["memory"]["free_mb"] > 0 and body["events"] == [] and body["footprints"] == []
    assert h.svc.db.get_setting("gpu_share_policy") == "smart"                 # migrated and persisted


async def test_a_saved_unload_whisper_true_migrates_to_always(h):
    # an upgrade: the old key is saved and the new one was never written
    h.svc.db.execute("DELETE FROM settings WHERE key='gpu_share_policy'")
    h.svc.db.set_setting("unload_whisper", True)
    assert (await h.client.get("/api/gpu-share")).json()["policy"] == "always"
    assert (await h.client.get("/api/textmodel")).json()["unload_whisper"] is True


async def test_put_saves_and_keeps_the_alias_in_step(h):
    r = await h.client.put("/api/gpu-share", json={"policy": "off", "may_unload": ["hermes-4b"], "margin_mb": 800})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["policy"] == "off" and body["may_unload"] == ["hermes-4b"] and body["margin_mb"] == 800
    assert (await h.client.get("/api/textmodel")).json()["unload_whisper"] is False
    # and the old field still drives the new one (one release)
    await h.client.put("/api/textmodel", json={"unload_whisper": True})
    assert (await h.client.get("/api/gpu-share")).json()["policy"] == "always"
    await h.client.put("/api/textmodel", json={"unload_whisper": None})
    assert (await h.client.get("/api/gpu-share")).json()["policy"] == "smart"


async def test_put_refuses_bad_values(h):
    for bad in ({"policy": "sometimes"}, {"margin_mb": 99999}, {"margin_mb": "600"}, {"min_resident_sec": -1},
                {"worker": "no-such-worker"}, {"may_unload": [""]}, {"surprise": 1}):
        r = await h.client.put("/api/gpu-share", json=bad)
        assert r.status_code == 422, (bad, r.text)
    assert (await h.client.get("/api/gpu-share")).json()["policy"] == "smart"


async def test_put_takes_the_wildcard_and_refuses_other_patterns(h):
    """The owner's "auto unload all" is one explicit token: `"*"` is accepted and shown raw; no other pattern is."""
    r = await h.client.put("/api/gpu-share", json={"may_unload": ["*"]})
    assert r.status_code == 200, r.text
    assert r.json()["may_unload"] == ["*"]                       # saved and shown as-is, never expanded
    for bad in ("**", "qwen*", "a*"):
        r = await h.client.put("/api/gpu-share", json={"may_unload": [bad]})
        assert r.status_code == 422, (bad, r.text)
    assert (await h.client.get("/api/gpu-share")).json()["may_unload"] == ["*"]


async def test_writes_refuse_a_cross_site_browser(h):
    r = await h.client.put("/api/gpu-share", json={"policy": "off"}, headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
    r = await h.client.post("/api/gpu-share/lmstudio/unload", json={"instance_id": "x"},
                            headers={"Origin": "http://evil.example"})
    assert r.status_code == 403


async def test_lmstudio_lists_models_and_their_instances(h, monkeypatch):
    transport, _ = lm_studio(loaded={"hermes-4b": ["owner-1"]})
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    rows = (await h.client.get("/api/gpu-share/lmstudio")).json()
    hermes = next(r for r in rows if r["key"] == "hermes-4b")
    assert hermes["loaded"][0]["instance_id"] == "owner-1" and hermes["loaded"][0]["ours"] is False
    assert next(r for r in rows if r["key"] == "qwen-4b")["loaded"] == []


async def test_lmstudio_unreachable_is_a_502(h):
    r = await h.client.get("/api/gpu-share/lmstudio")                         # the harness has no LM Studio
    assert r.status_code == 502 and r.json()["code"] == "lmstudio_unreachable"


async def test_unload_force_needs_confirm_and_answering_is_refused(h, monkeypatch):
    transport, state = lm_studio(loaded={"hermes-4b": ["owner-1"]})
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    url = "/api/gpu-share/lmstudio/unload"
    assert (await h.client.post(url, json={"instance_id": "gone"})).status_code == 404
    r = await h.client.post(url, json={"instance_id": "owner-1", "force": True})
    assert r.status_code == 422 and r.json()["code"] == "confirm_required"
    assert (await h.client.post(url, json={"instance_id": "owner-1", "force": "yes", "confirm": True})
            ).status_code == 422                                                # a real boolean only
    with h.svc.gpu_share.in_flight("http://host.docker.internal:1234/v1", "hermes-4b"):
        r = await h.client.post(url, json={"instance_id": "owner-1"})
        assert r.status_code == 409 and r.json()["code"] == "answering"
    assert state["unloads"] == []
    r = await h.client.post(url, json={"instance_id": "owner-1"})
    assert r.status_code == 200 and r.json()["forced"] is False and state["unloads"] == ["owner-1"]
    events = (await h.client.get("/api/gpu-share")).json()["events"]
    assert events[0]["task"] == "manual" and events[0]["outcome"] == "freed"


async def test_whisper_is_never_released_while_a_transcription_job_runs(h, wav, monkeypatch):
    """Review W2, end to end: a job holds its worker for all its chunks (also between two, when `/health` is idle).
    A translation decided meanwhile — on Always swap, which releases Whisper otherwise — must leave it alone."""
    transport, _ = lm_studio(models=("qwen-4b",))
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen-4b"})
    await h.client.put("/api/gpu-share", json={"policy": "always"})

    async def generate(system, user, max_tokens=None, timeout=None):
        return "Bonjour"
    monkeypatch.setattr(h.svc.text_models, "generate", generate)

    h.worker.gate = asyncio.Event()                     # the job's chunk stays on the worker until released
    job = await h.upload(wav)
    for _ in range(500):
        if h.worker.calls:
            break
        await asyncio.sleep(0.01)
    assert h.svc.runner.active                           # the job owns its worker
    r = await h.client.post("/v1/text/translate", json={"text": "Hello", "target": "fr", "source": "en"})
    assert r.status_code == 200 and h.worker.unloads == 0
    assert r.json()["gpu"]["outcome"] == "kept:worker-busy"
    h.worker.gate.set()
    assert (await h.wait_status(job["id"]))["status"] == "done"
    await h.client.post("/v1/text/translate", json={"text": "Hello", "target": "fr", "source": "en"})
    assert h.worker.unloads == 1                         # the job is over: Always releases it again
