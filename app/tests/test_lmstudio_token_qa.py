"""#56n4 independent QA (qa-engineer): edges the implementer's test_lmstudio_token.py does not cover.

Every call goes to a fake LM Studio / Ollama (`httpx.MockTransport`) — no network, no real key, no paid call.
"""
import json

import httpx
import pytest

from whisper_app import lmstudio
from whisper_app.lmstudio import TOKEN_NEEDED, TOKEN_REFUSED, LmStudioAuthError, LmStudioClient
from whisper_app.text_models import TOKEN_BAD, TOKEN_SETTING, TextModelError

from test_lmstudio_token import TOKEN, fake_lmstudio, lm
from test_text_models import FakeSettings, service


@pytest.fixture(autouse=True)
def _reset_token_source():
    yield
    lmstudio.set_token_source(None)


# ---------------------------------------------------------------- 403 behaves like 401
async def test_403_on_the_probe_is_auth_too(tmp_path):
    def handler(request):
        return httpx.Response(403, json={"error": "forbidden"})
    s = FakeSettings(text_model_name="m")
    svc, *_ = service(tmp_path, settings=s, transport=httpx.MockTransport(handler))
    svc.update({"lmstudio_token": TOKEN})            # saved through the service (binds it to the LM Studio host)
    p = await svc.probe("lmstudio", refresh=True)
    assert p["auth"] == "refused" and p["detail"] == TOKEN_REFUSED and p["running"] is True
    assert TOKEN not in json.dumps(p)


async def test_403_on_the_rest_api_raises_auth_error_with_status():
    client = LmStudioClient("http://h:1234/v1", transport=httpx.MockTransport(
        lambda r: httpx.Response(403, json={})), token=None)
    with pytest.raises(LmStudioAuthError) as e:
        await client.list_models()
    assert e.value.status == 403 and str(e.value) == TOKEN_NEEDED


# ---------------------------------------------------------------- the token stays on LM Studio
async def test_ollama_never_receives_the_lmstudio_token(tmp_path):
    seen = []

    def handler(request):
        seen.append((request.url.path, request.headers.get("authorization")))
        if request.url.path.endswith("/v1/models"):
            return httpx.Response(200, json={"data": [{"id": "llama3"}]})
        if request.url.path.endswith("/chat/completions"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})
        return httpx.Response(404, json={})
    s = FakeSettings(text_model_source="ollama", text_model_name="llama3")
    s.data[TOKEN_SETTING] = TOKEN
    svc, *_ = service(tmp_path, settings=s, transport=httpx.MockTransport(handler))
    await svc.probe("ollama", refresh=True)
    assert seen and all(a is None for _p, a in seen), seen
    assert svc._local_headers("ollama") == {}


async def test_explicit_none_token_client_sends_no_header_even_when_one_is_saved(tmp_path):
    svc, _s, seen = lm(tmp_path, token_saved=TOKEN)
    await LmStudioClient("http://host.docker.internal:1234/v1", transport=svc.http_transport,
                         token=None).list_models()
    assert seen[-1] == ("/api/v1/models", None)


# ---------------------------------------------------------------- header injection / odd values
@pytest.mark.parametrize("bad", ["abc\r\nX-Evil: 1", "a\x00b", "a\x7fb", "токен"])
def test_header_unsafe_tokens_are_refused(tmp_path, bad):
    svc, s, _ = lm(tmp_path)
    with pytest.raises(TextModelError) as e:
        svc.update({"lmstudio_token": bad})
    assert e.value.status == 422 and str(e.value) == TOKEN_BAD
    assert s.data.get(TOKEN_SETTING) is None


def test_exactly_512_chars_is_accepted(tmp_path):
    svc, s, _ = lm(tmp_path)
    svc.update({"lmstudio_token": "x" * 512})
    assert s.data[TOKEN_SETTING] == "x" * 512


def test_a_stored_non_string_setting_reads_as_no_token(tmp_path):
    svc, s, _ = lm(tmp_path, token_saved=12345)
    assert svc.lmstudio_token() is None and svc.state()["lmstudio_token_set"] is False


# ---------------------------------------------------------------- the route never echoes the token
async def test_a_non_string_token_body_is_not_echoed_by_the_422(make_harness):
    """FastAPI's RequestValidationError handler returns `exc.errors()`, whose `input` repeats the value."""
    transport, _seen = fake_lmstudio(TOKEN)
    h = await make_harness(text_transport=transport)
    r = await h.client.put("/api/textmodel", json={"lmstudio_token": [TOKEN]})
    assert r.status_code == 422
    assert TOKEN not in r.text, f"422 body echoes the token: {r.text}"


async def test_null_clears_through_the_route(make_harness):
    transport, _seen = fake_lmstudio(TOKEN)
    h = await make_harness(text_transport=transport)
    await h.client.put("/api/textmodel", json={"lmstudio_token": TOKEN})
    r = await h.client.put("/api/textmodel", json={"lmstudio_token": None})
    assert r.status_code == 200 and r.json()["lmstudio_token_set"] is False


async def test_gpu_share_state_never_contains_the_token(make_harness):
    transport, _seen = fake_lmstudio(TOKEN)
    h = await make_harness(text_transport=transport)
    await h.client.put("/api/textmodel", json={"source": "lmstudio", "lmstudio_token": TOKEN})
    for path in ("/api/gpu-share", "/api/health", "/api/settings", "/api/textmodel"):
        r = await h.client.get(path)
        assert TOKEN not in r.text, path


# ---------------------------------------------------------------- wording
async def test_ollama_401_does_not_blame_the_lm_studio_token(tmp_path):
    """An Ollama behind an auth proxy answering 401 is told to check *the LM Studio token* (wrong setting)."""
    s = FakeSettings(text_model_source="ollama", text_model_name="llama3")
    svc, *_ = service(tmp_path, settings=s, transport=httpx.MockTransport(
        lambda r: httpx.Response(401, json={"error": "unauthorized"})))
    with pytest.raises(TextModelError) as e:
        await svc._chat_once("http://host.docker.internal:11434/v1", svc._local_headers("ollama"),
                             {"model": "llama3", "messages": []}, 5)
    assert "LM Studio token" not in str(e.value), str(e.value)


# ---------------------------------------------------------------- residency-only 401
async def test_rest_api_401_with_v1_open_is_reported_on_residency(tmp_path):
    """LM Studio can gate /api/v1 while /v1 answers: the probe carries it only inside `residency.auth`."""
    def handler(request):
        if request.url.path.startswith("/api/v1"):
            return httpx.Response(401, json={})
        return httpx.Response(200, json={"data": [{"id": "m"}]})
    s = FakeSettings(text_model_name="m")
    svc, *_ = service(tmp_path, settings=s, transport=httpx.MockTransport(handler))
    p = await svc.probe("lmstudio", refresh=True)
    assert p["residency"]["auth"] == "required"
    assert "auth" not in p          # documents: the card's red field keys on top-level `auth` only
