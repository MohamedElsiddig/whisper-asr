"""#61c QA (independent verification): `size_bytes` in `GET /api/textmodel/models`.

Covers what the implementer's tests do not: the 60 s cache means a poll costs no LM Studio request at all; every
probe reads `/api/v1/models` at most once; nothing reaches `/api/v1` when `/v1/models` failed; odd `/api/v1` rows are
null-safe; a size the OpenAI list already has is not overwritten; Ollama is never asked `/api/v1`, cached or not; and
the route forwards the field. Fake LM Studio only (`httpx.MockTransport`) — no network, no real model."""
import httpx
import pytest

from test_text_models import FakeSettings, service
from whisper_app.text_models import _merge_lmstudio_rows, _models_from_payload


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def fake(rows=None, *, openai=None, api_status=200, api_body=None, v1_status=200, down=False):
    calls = []

    def handler(request):
        path = request.url.path
        calls.append(path)
        if down:
            raise httpx.ConnectError("refused", request=request)
        if path.endswith("/api/v1/models"):
            if api_status != 200:
                return httpx.Response(api_status, json={"error": "nope"})
            return httpx.Response(200, json=api_body if api_body is not None else {"models": rows or []})
        if path.endswith("/v1/models"):
            if v1_status != 200:
                return httpx.Response(v1_status, json={"error": "nope"})
            data = openai if openai is not None else [{"id": r["key"]} for r in rows or [] if isinstance(r, dict)]
            return httpx.Response(200, json={"data": data})
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler), calls


ROWS = [{"key": "gemma", "size_bytes": 15_600_000_000, "max_context_length": 131072,
         "loaded_instances": [{"id": "gemma"}]},
        {"key": "lfm", "size_bytes": 1_200_000_000, "max_context_length": 32768, "loaded_instances": []}]


def api_v1(calls):
    return [c for c in calls if c.endswith("/api/v1/models")]


async def test_a_poll_inside_the_cache_window_costs_no_lmstudio_request(tmp_path):
    transport, calls = fake(ROWS)
    clock = Clock()
    svc, _s, _st, db = service(tmp_path, settings=FakeSettings(text_model_name="gemma"), transport=transport,
                               clock=clock)
    first = await svc.probe("lmstudio")
    n = len(calls)
    assert n == 2 and len(api_v1(calls)) == 1
    for _ in range(5):                        # the Mac page polls; the app answers from its 60 s cache
        clock.t += 10
        again = await svc.probe("lmstudio")
        assert again["cached"] is True
        assert [m["size_bytes"] for m in again["models"]] == [m["size_bytes"] for m in first["models"]]
    assert len(calls) == n, "no LM Studio request while the cache is fresh"
    clock.t += 60                             # expired: one /v1 + one /api/v1, never more
    await svc.probe("lmstudio")
    assert len(calls) == n + 2 and len(api_v1(calls)) == 2
    db.close()


async def test_refresh_bypasses_the_cache_and_still_reads_api_v1_once(tmp_path):
    transport, calls = fake(ROWS)
    svc, _s, _st, db = service(tmp_path, transport=transport)
    for i in range(3):
        out = await svc.probe("lmstudio", refresh=True)
        assert out["cached"] is False
        assert len(api_v1(calls)) == i + 1
    assert {m["id"]: m["size_bytes"] for m in out["models"]} == {"gemma": 15_600_000_000, "lfm": 1_200_000_000}
    db.close()


@pytest.mark.parametrize("kind", ["down", "v1_500", "v1_401"])
async def test_no_api_v1_read_when_the_openai_list_failed(tmp_path, kind):
    kw = {"down": {"down": True}, "v1_500": {"v1_status": 500}, "v1_401": {"v1_status": 401}}[kind]
    transport, calls = fake(ROWS, **kw)
    svc, _s, _st, db = service(tmp_path, transport=transport)
    out = await svc.probe("lmstudio", refresh=True)
    assert out["models"] == []
    assert api_v1(calls) == [], kind
    db.close()


async def test_api_v1_auth_refusal_keeps_the_list_with_null_sizes(tmp_path):
    transport, calls = fake(ROWS, api_status=401)
    svc, _s, _st, db = service(tmp_path, settings=FakeSettings(text_model_name="gemma"), transport=transport)
    out = await svc.probe("lmstudio", refresh=True)
    assert [m["id"] for m in out["models"]] == ["gemma", "lfm"]
    assert all(m["size_bytes"] is None for m in out["models"])
    assert out["residency"].get("auth") == "required"
    assert len(api_v1(calls)) == 1
    db.close()


@pytest.mark.parametrize("body", [{"models": "nope"}, {"models": None}, {}, {"models": [1, "x", None]},
                                  {"models": [{"size_bytes": 5}]}, {"models": [{"key": 7, "size_bytes": 5}]}])
async def test_odd_api_v1_answers_are_null_safe(tmp_path, body):
    transport, _calls = fake(openai=[{"id": "gemma"}], api_body=body)
    svc, _s, _st, db = service(tmp_path, transport=transport)
    out = await svc.probe("lmstudio", refresh=True)
    assert out["models"] == [{"id": "gemma", "name": "gemma", "context_tokens": None, "loaded": None,
                              "size_bytes": None}]
    db.close()


@pytest.mark.parametrize("value", [1.5e9, -5, 0, True, "1200", None, [1], {"b": 1}])
def test_merge_rejects_every_non_positive_int(value):
    models = [{"id": "m", "size_bytes": None, "context_tokens": None}]
    _merge_lmstudio_rows(models, [{"key": "m", "size_bytes": value, "max_context_length": value}])
    assert models[0]["size_bytes"] is None and models[0]["context_tokens"] is None


def test_merge_keeps_what_the_openai_list_already_had_and_ignores_unlisted_rows():
    models = _models_from_payload({"data": [{"id": "m", "size_bytes": 7, "context_length": 4096}]})
    _merge_lmstudio_rows(models, [{"key": "m", "size_bytes": 999, "max_context_length": 65536},
                                  {"key": "other", "size_bytes": 1}])
    assert models == [{"id": "m", "name": "m", "context_tokens": 4096, "loaded": None, "size_bytes": 7}]


def test_payload_without_size_has_the_key_as_null():
    out = _models_from_payload({"data": [{"id": "a"}]})
    assert out[0]["size_bytes"] is None and "size_bytes" in out[0]


async def test_ollama_never_asks_api_v1_even_after_the_cache_expires(tmp_path):
    transport, calls = fake(ROWS)
    clock = Clock()
    svc, _s, _st, db = service(tmp_path, settings=FakeSettings(text_model_source="ollama"), transport=transport,
                               clock=clock)
    for _ in range(3):
        await svc.probe("ollama", refresh=True)
        clock.t += 120
        await svc.probe("ollama")
    assert api_v1(calls) == []
    assert all(c.endswith("/v1/models") for c in calls)
    db.close()


async def test_the_route_forwards_size_bytes(tmp_path):
    """`GET /api/textmodel/models?source=lmstudio` through the real router."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from whisper_app.textmodel_api import build_router

    transport, _calls = fake(ROWS)
    svc, _s, _st, db = service(tmp_path, transport=transport)

    class Services:
        text_models = svc

    app = FastAPI()
    app.state.services = Services()
    app.include_router(build_router())
    with TestClient(app) as c:
        r = c.get("/api/textmodel/models", params={"source": "lmstudio", "refresh": 1})
    assert r.status_code == 200
    assert {m["id"]: m["size_bytes"] for m in r.json()["models"]} == {"gemma": 15_600_000_000, "lfm": 1_200_000_000}
    db.close()


async def test_after_a_pick_the_cached_probe_says_whether_the_new_model_is_loaded(tmp_path):
    transport, calls = fake(ROWS)
    s = FakeSettings(text_model_name="gemma")
    svc, s, _st, db = service(tmp_path, settings=s, transport=transport)
    await svc.probe("lmstudio")                       # page open: gemma is loaded
    svc.update({"source": "lmstudio", "model": "lfm"})  # the Mac pop-up's PUT
    out = await svc.probe("lmstudio")                 # the Mac asks the new source's list (no refresh)
    lfm = next(m for m in out["models"] if m["id"] == "lfm")
    known = lfm["loaded"] is not None or out["residency"]["model"] == "lfm"
    assert known, f"residency still about {out['residency']['model']!r}, lfm loaded={lfm['loaded']!r}"
    db.close()
