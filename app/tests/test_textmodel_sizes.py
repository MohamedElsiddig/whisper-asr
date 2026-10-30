"""#61c: model sizes in `GET /api/textmodel/models` — the Mac pop-up shows `loaded · 15.6 GB · 128K`.

LM Studio's OpenAI list (`/v1/models`) has no sizes; its own `/api/v1/models` rows do, and the probe already reads
them once for the residency check. These tests use a fake LM Studio (`httpx.MockTransport`) — no network."""
import httpx

from test_text_models import FakeSettings, service
from whisper_app.text_models import _models_from_payload


def fake_lmstudio(rows, *, openai=None, api_status=200):
    """`/v1/models` answers `openai` (default: just the ids of `rows`); `/api/v1/models` answers `rows`."""
    calls = []

    def handler(request):
        path = request.url.path
        calls.append(path)
        if path.endswith("/api/v1/models"):
            if api_status != 200:
                return httpx.Response(api_status, json={"error": "nope"})
            return httpx.Response(200, json={"models": rows})
        if path.endswith("/v1/models"):
            data = openai if openai is not None else [{"id": r["key"], "object": "model"} for r in rows]
            return httpx.Response(200, json={"data": data})
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler), calls


ROWS = [
    {"key": "gemma-4-26b-a4b-qat", "size_bytes": 15_600_000_000, "max_context_length": 131072,
     "loaded_instances": [{"id": "gemma-4-26b-a4b-qat", "config": {}}]},
    {"key": "lfm3-1.7b", "size_bytes": 1_200_000_000, "max_context_length": 32768, "loaded_instances": []},
    {"key": "odd", "size_bytes": True, "max_context_length": "lots"},
]


def test_payload_forwards_size_bytes_null_safe():
    out = _models_from_payload({"data": [{"id": "a", "size_bytes": 2_000_000_000}, {"id": "b", "size_bytes": -1},
                                         {"id": "c", "size_bytes": "9"}, {"id": "d", "size_bytes": False}, "e"]})
    assert [(m["id"], m["size_bytes"]) for m in out] == [("a", 2_000_000_000), ("b", None), ("c", None),
                                                          ("d", None), ("e", None)]


async def test_lmstudio_probe_carries_sizes_and_context_without_a_second_request(tmp_path):
    transport, calls = fake_lmstudio(ROWS)
    svc, _s, _store, db = service(tmp_path, settings=FakeSettings(text_model_name="lfm3-1.7b"), transport=transport)
    out = await svc.probe("lmstudio", refresh=True)
    by_id = {m["id"]: m for m in out["models"]}
    assert by_id["gemma-4-26b-a4b-qat"]["size_bytes"] == 15_600_000_000
    assert by_id["gemma-4-26b-a4b-qat"]["context_tokens"] == 131072
    assert by_id["lfm3-1.7b"]["size_bytes"] == 1_200_000_000
    assert by_id["odd"]["size_bytes"] is None and by_id["odd"]["context_tokens"] is None
    # W3: every row's loaded state from the same read; a row without `loaded_instances` stays unknown
    assert by_id["gemma-4-26b-a4b-qat"]["loaded"] is True and by_id["lfm3-1.7b"]["loaded"] is False
    assert by_id["odd"]["loaded"] is None
    assert by_id["lfm3-1.7b"]["context_source"] == "max"
    # the residency answer is unchanged and the rows were read exactly once
    assert out["residency"] == {"supported": True, "loaded": False, "model": "lfm3-1.7b"}
    assert [c for c in calls if c.endswith("/api/v1/models")] == ["/api/v1/models"]
    db.close()


async def test_openai_context_wins_and_old_lmstudio_keeps_nulls(tmp_path):
    transport, _calls = fake_lmstudio(ROWS, openai=[{"id": "lfm3-1.7b", "context_length": 8192}])
    svc, _s, _store, db = service(tmp_path, transport=transport)
    out = await svc.probe("lmstudio", refresh=True)
    assert out["models"] == [{"id": "lfm3-1.7b", "name": "lfm3-1.7b", "context_tokens": 8192, "loaded": False,
                              "size_bytes": 1_200_000_000}]
    db.close()
    # LM Studio < 0.4.0: no /api/v1 — the list still works, sizes stay null
    transport, _calls = fake_lmstudio(ROWS, api_status=404)
    svc, _s, _store, db = service(tmp_path, transport=transport)
    out = await svc.probe("lmstudio", refresh=True)
    assert out["residency"]["supported"] is False
    assert all(m["size_bytes"] is None for m in out["models"])
    db.close()


async def test_ollama_list_has_the_field_but_no_lmstudio_read(tmp_path):
    transport, calls = fake_lmstudio(ROWS)
    svc, _s, _store, db = service(tmp_path, settings=FakeSettings(text_model_source="ollama"), transport=transport)
    out = await svc.probe("ollama", refresh=True)
    assert all("size_bytes" in m and m["size_bytes"] is None for m in out["models"])
    assert not any(c.endswith("/api/v1/models") for c in calls)
    db.close()


async def test_a_loaded_instance_reports_its_own_context(tmp_path):
    """S2: a loaded model's context is the instance's `config.context_length`, not the model's maximum."""
    rows = [{"key": "gemma", "size_bytes": 1, "max_context_length": 131072,
             "loaded_instances": [{"id": "gemma", "config": {"context_length": 8192}}]}]
    transport, _calls = fake_lmstudio(rows)
    svc, _s, _store, db = service(tmp_path, transport=transport)
    m = (await svc.probe("lmstudio", refresh=True))["models"][0]
    assert m["context_tokens"] == 8192 and m["context_source"] == "loaded" and m["loaded"] is True
    db.close()


async def test_a_new_choice_drops_the_cached_lmstudio_probe(tmp_path):
    """W3/QA-3: after a pick the next (non-refresh) probe asks again, so residency is about the new model."""
    transport, calls = fake_lmstudio(ROWS)
    svc, _s, _store, db = service(tmp_path, settings=FakeSettings(text_model_name="gemma-4-26b-a4b-qat"),
                                  transport=transport)
    await svc.probe("lmstudio")
    n = len(calls)
    svc.update({"source": "lmstudio", "model": "gemma-4-26b-a4b-qat"})     # same choice: cache kept
    assert (await svc.probe("lmstudio"))["cached"] is True and len(calls) == n
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})
    out = await svc.probe("lmstudio")
    assert out["cached"] is False and out["residency"] == {"supported": True, "loaded": False, "model": "lfm3-1.7b"}
    db.close()


async def test_a_probe_in_flight_when_the_choice_changes_is_not_cached(tmp_path):
    """Delta W-b: update() drops the cache while a probe is waiting on LM Studio; that probe answers its caller but
    never writes its stale residency back, so the next (non-refresh) probe asks again about the new model."""
    import asyncio

    release = asyncio.Event()
    calls = []

    async def handler(request):
        path = request.url.path
        calls.append(path)
        if path.endswith("/api/v1/models"):
            if not release.is_set():
                await release.wait()
            return httpx.Response(200, json={"models": ROWS})
        return httpx.Response(200, json={"data": [{"id": r["key"]} for r in ROWS]})

    svc, _s, _store, db = service(tmp_path, settings=FakeSettings(text_model_name="gemma-4-26b-a4b-qat"),
                                  transport=httpx.MockTransport(handler))
    first = asyncio.create_task(svc.probe("lmstudio"))
    while not any(c.endswith("/api/v1/models") for c in calls):
        await asyncio.sleep(0)
    svc.update({"source": "lmstudio", "model": "lfm3-1.7b"})        # the Mac pop-up's PUT, mid-probe
    release.set()
    old = await first
    assert old["residency"]["model"] == "gemma-4-26b-a4b-qat"     # its own caller still gets an answer
    again = await svc.probe("lmstudio")
    assert again["cached"] is False, "the stale answer was not cached"
    assert again["residency"] == {"supported": True, "loaded": False, "model": "lfm3-1.7b"}
    assert (await svc.probe("lmstudio"))["cached"] is True, "a probe that started after the change is cached"
    db.close()
