"""#56n4: the optional LM Studio token (System → Text & documents, LM Studio source only).

One write-only setting, shared by Wording, Clean up and GPU sharing: sent as `Authorization: Bearer <token>` on every
LM Studio call (the OpenAI-compatible `/v1` and LM Studio's own `/api/v1`) instead of the fixed "lm-studio" key; never
answered by any API, never logged; a 401 turns into the card's "refused the token" sentence.

Every call goes to a fake LM Studio (`httpx.MockTransport`) — no network, no real key, no paid call.
"""
import json
import logging

import httpx
import pytest

from whisper_app.lmstudio import TOKEN_NEEDED, TOKEN_REFUSED, LmStudioAuthError, LmStudioClient
from whisper_app.text_models import TOKEN_BAD, TOKEN_HOST_SETTING, TOKEN_SETTING, TextModelError

from test_text_models import FakeSettings, service

TOKEN = "sk-lm-fake-0123456789abcdef"          # a fake, never a real key
HOST = "host.docker.internal:1234"             # the default LM Studio Base URL's host


def fake_lmstudio(token: str | None = None, models=("qwen2.5-7b-instruct",)):
    """A whole LM Studio that, when `token` is set, answers 401 to any call without `Bearer <token>`.
    Records `(path, authorization header)` for every request."""
    seen = []

    def handler(request):
        auth = request.headers.get("authorization")
        seen.append((request.url.path, auth))
        if token is not None and auth != f"Bearer {token}":
            return httpx.Response(401, json={"error": "Invalid API token"})
        path = request.url.path
        if path.endswith("/api/v1/models"):
            return httpx.Response(200, json={"models": [{"key": m, "loaded_instances": []} for m in models]})
        if path.endswith("/api/v1/models/load"):
            body = json.loads(request.content or b"{}")
            return httpx.Response(200, json={"instance_id": f"new-{body['model']}"})
        if path.endswith("/api/v1/models/unload"):
            return httpx.Response(200, json={})
        if path.endswith("/chat/completions"):
            return httpx.Response(200, json={"choices": [{"message": {"content": "cleaned"}}]})
        if path.endswith("/v1/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in models]})
        return httpx.Response(404, json={"error": "not found"})

    return httpx.MockTransport(handler), seen


def lm(tmp_path, token_saved=None, server_token=None, model="qwen2.5-7b-instruct"):
    transport, seen = fake_lmstudio(server_token)
    s = FakeSettings(text_model_name=model)
    if token_saved is not None:
        s.data[TOKEN_SETTING] = token_saved
        s.data[TOKEN_HOST_SETTING] = HOST
    svc, s, _store, _db = service(tmp_path, settings=s, transport=transport)
    return svc, s, seen


# ---------------------------------------------------------------- the setting: write-only, validated, cleared
def test_state_says_only_whether_a_token_is_set(tmp_path):
    svc, s, _ = lm(tmp_path)
    assert svc.state()["lmstudio_token_set"] is False
    st = svc.update({"lmstudio_token": f"  {TOKEN}  "})
    assert st["lmstudio_token_set"] is True
    assert s.data[TOKEN_SETTING] == TOKEN                      # stored stripped
    assert s.data[TOKEN_HOST_SETTING] == HOST                   # bound to the LM Studio host it was saved for
    assert st["lmstudio_token_host"] == HOST and st["lmstudio_token_applies"] is True
    assert TOKEN not in json.dumps(st)                          # never answered, not even in part
    assert TOKEN not in json.dumps(svc.state())
    assert TOKEN not in json.dumps(svc.config())


@pytest.mark.parametrize("clear", ["", "   ", None])
def test_empty_or_null_clears_it(tmp_path, clear):
    svc, s, _ = lm(tmp_path, token_saved=TOKEN)
    assert svc.state()["lmstudio_token_set"] is True
    st = svc.update({"lmstudio_token": clear})
    assert st["lmstudio_token_set"] is False
    assert s.data[TOKEN_SETTING] is None


@pytest.mark.parametrize("bad", ["two words", "tab\there", "ü-umlaut", "x" * 513, 12345, True])
def test_a_bad_token_is_refused_with_a_fixed_sentence_and_nothing_written(tmp_path, bad):
    svc, s, _ = lm(tmp_path, token_saved=TOKEN)
    with pytest.raises(TextModelError) as e:
        svc.update({"lmstudio_token": bad})
    assert e.value.status == 422
    assert str(e.value) == TOKEN_BAD
    assert isinstance(bad, str) is False or bad not in str(e.value)
    assert s.data[TOKEN_SETTING] == TOKEN                       # the old one is untouched


def test_an_unrelated_save_never_touches_the_token(tmp_path):
    svc, s, _ = lm(tmp_path, token_saved=TOKEN)
    svc.update({"model": "qwen2.5-3b-instruct"})
    assert s.data[TOKEN_SETTING] == TOKEN
    assert all(k != TOKEN_SETTING for k, _v in s.writes)


# ---------------------------------------------------------------- the header on every LM Studio call
async def test_without_a_token_the_old_fixed_key_goes_out(tmp_path):
    svc, _s, seen = lm(tmp_path)
    await svc.probe("lmstudio", refresh=True)
    await svc.generate("system", "user line", max_tokens=16, timeout=5)
    v1 = [a for p, a in seen if not p.startswith("/api/")]
    rest = [a for p, a in seen if p.startswith("/api/")]
    assert v1 and set(v1) == {"Bearer lm-studio"}
    assert rest and set(rest) == {None}                         # /api/v1 never had a header: unchanged


async def test_a_saved_token_goes_on_every_call_v1_and_api_v1(tmp_path):
    svc, _s, seen = lm(tmp_path, token_saved=TOKEN, server_token=TOKEN)
    probe = await svc.probe("lmstudio", refresh=True)
    assert probe["running"] is True and probe["models"]
    assert probe["residency"]["supported"] is True
    assert await svc.generate("system", "user line", max_tokens=16, timeout=5) == "cleaned"
    paths = {p for p, _a in seen}
    assert any(p.endswith("/chat/completions") for p in paths)
    assert any(p.endswith("/api/v1/models/load") for p in paths) and any(p.endswith("/unload") for p in paths)
    assert {a for _p, a in seen} == {f"Bearer {TOKEN}"}


async def test_a_token_saved_while_running_is_used_at_once(tmp_path):
    svc, _s, seen = lm(tmp_path, server_token=TOKEN)
    first = await svc.probe("lmstudio", refresh=True)
    assert first["auth"] == "required" and first["detail"] == TOKEN_NEEDED
    svc.update({"lmstudio_token": TOKEN})
    second = await svc.probe("lmstudio")                         # no refresh: the 401 answer was dropped
    assert second["running"] is True and second["models"] and "auth" not in second


async def test_gpu_sharing_clients_read_the_same_saved_token(tmp_path):
    """GPU sharing builds its own `LmStudioClient(base_url, transport=…)` — it must send the token too."""
    svc, _s, seen = lm(tmp_path, token_saved=TOKEN, server_token=TOKEN)
    rows = await LmStudioClient("http://host.docker.internal:1234/v1", transport=svc.http_transport).list_models()
    assert rows and seen[-1] == ("/api/v1/models", f"Bearer {TOKEN}")
    svc.update({"lmstudio_token": ""})
    with pytest.raises(LmStudioAuthError) as e:
        await LmStudioClient("http://host.docker.internal:1234/v1", transport=svc.http_transport).list_models()
    assert str(e.value) == TOKEN_NEEDED and e.value.status == 401
    assert seen[-1] == ("/api/v1/models", None)


# ---------------------------------------------------------------- 401: the card's red field
async def test_a_refused_token_reads_refused_on_the_probe(tmp_path):
    svc, _s, _seen = lm(tmp_path, token_saved="wrong-token", server_token=TOKEN)
    p = await svc.probe("lmstudio", refresh=True)
    assert p["running"] is True and p["models"] == []
    assert p["auth"] == "refused" and p["detail"] == TOKEN_REFUSED
    assert p["residency"]["supported"] is None                   # never "too old" on a 401


async def test_the_rest_api_says_refused_too(tmp_path):
    transport, _seen = fake_lmstudio(TOKEN)
    client = LmStudioClient("http://h:1234/v1", transport=transport, token="wrong-token")
    with pytest.raises(LmStudioAuthError) as e:
        await client.list_models()
    assert str(e.value) == TOKEN_REFUSED
    res = await client.residency("m")
    assert res == {"supported": None, "loaded": None, "model": "m", "auth": "refused", "detail": TOKEN_REFUSED}


async def test_a_refused_chat_names_the_token_setting_and_never_the_token(tmp_path):
    svc, _s, _seen = lm(tmp_path, token_saved="wrong-token", server_token=TOKEN)
    with pytest.raises(TextModelError) as e:
        await svc._chat_once("http://host.docker.internal:1234/v1",
                             svc._local_headers("lmstudio", "http://host.docker.internal:1234/v1"),
                             {"model": "m", "messages": []}, 5)
    assert e.value.status == 502 and "check the LM Studio token in System → Text model" in str(e.value)
    assert "wrong-token" not in str(e.value)


async def test_the_token_never_reaches_a_log_line(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    svc, _s, _seen = lm(tmp_path, server_token=TOKEN)
    svc.update({"lmstudio_token": TOKEN})
    await svc.probe("lmstudio", refresh=True)
    await svc.generate("system", "user line", max_tokens=16, timeout=5)
    svc.update({"lmstudio_token": "wrong-token"})
    await svc.probe("lmstudio", refresh=True)
    text = caplog.text
    assert TOKEN not in text and "wrong-token" not in text
    assert "LM Studio token saved" in text


# ---------------------------------------------------------------- the route: write-only end to end
async def test_put_and_get_never_echo_the_token(make_harness):
    transport, seen = fake_lmstudio(TOKEN)
    h = await make_harness(text_transport=transport)
    r = await h.client.put("/api/textmodel", json={"source": "lmstudio", "model": "qwen2.5-7b-instruct",
                                                   "lmstudio_token": TOKEN})
    assert r.status_code == 200, r.text
    assert r.json()["lmstudio_token_set"] is True and TOKEN not in r.text
    g = await h.client.get("/api/textmodel")
    assert g.json()["lmstudio_token_set"] is True and TOKEN not in g.text
    m = await h.client.get("/api/textmodel/models?source=lmstudio&refresh=1")
    assert m.json()["running"] is True and m.json()["models"] and TOKEN not in m.text
    gs = await h.client.get("/api/gpu-share/lmstudio")
    assert gs.status_code == 200 and TOKEN not in gs.text
    assert seen and {a for _p, a in seen} == {f"Bearer {TOKEN}"}
    bad = await h.client.put("/api/textmodel", json={"lmstudio_token": "has space " + TOKEN})
    assert bad.status_code == 422 and TOKEN not in bad.text
    s = await h.client.get("/api/settings")
    assert TOKEN not in s.text
    cleared = await h.client.put("/api/textmodel", json={"lmstudio_token": ""})
    assert cleared.json()["lmstudio_token_set"] is False


# ---------------------------------------------------------------- review W3: the token is bound to its host
async def test_a_base_url_on_another_host_never_receives_the_token(tmp_path):
    svc, s, seen = lm(tmp_path)
    svc.update({"lmstudio_token": TOKEN})
    assert s.data[TOKEN_HOST_SETTING] == HOST
    st = svc.update({"base_url": "http://192.168.1.50:1234/v1"})
    assert st["lmstudio_token_set"] is True and st["lmstudio_token_applies"] is False
    assert st["lmstudio_token_host"] == HOST
    await svc.probe("lmstudio", refresh=True)
    await LmStudioClient("http://192.168.1.50:1234/v1", transport=svc.http_transport).list_models()
    other = [a for p, a in seen]
    assert other and f"Bearer {TOKEN}" not in other              # neither /v1 nor /api/v1 got it
    assert svc._local_headers("lmstudio", "http://192.168.1.50:1234/v1") == {"Authorization": "Bearer lm-studio"}
    # the same host on another path still gets it; back on the saved host it applies again
    assert svc.token_for("http://HOST.docker.internal:1234/api/v1") == TOKEN
    st = svc.update({"base_url": "http://host.docker.internal:1234/v1"})
    assert st["lmstudio_token_applies"] is True


def test_a_token_saved_with_a_new_base_url_in_the_same_request_is_bound_to_the_new_host(tmp_path):
    svc, s, _ = lm(tmp_path)
    st = svc.update({"base_url": "http://192.168.1.50:1234/v1", "lmstudio_token": TOKEN})
    assert s.data[TOKEN_HOST_SETTING] == "192.168.1.50:1234"
    assert st["lmstudio_token_applies"] is True
    assert svc.token_for("http://host.docker.internal:1234/v1") is None


def test_a_token_without_a_saved_host_is_never_sent(tmp_path):
    svc, s, _ = lm(tmp_path)
    s.data[TOKEN_SETTING] = TOKEN                                # no host row (written by hand / an older build)
    assert svc.token_for("http://host.docker.internal:1234/v1") is None
    assert svc.state()["lmstudio_token_applies"] is False


def test_clearing_drops_the_host_too(tmp_path):
    svc, s, _ = lm(tmp_path, token_saved=TOKEN)
    st = svc.update({"lmstudio_token": ""})
    assert s.data[TOKEN_HOST_SETTING] is None and st["lmstudio_token_host"] is None


async def test_review_s1_a_refused_ollama_call_does_not_mention_the_lm_studio_token(tmp_path):
    svc, _s, _seen = lm(tmp_path, server_token=TOKEN)
    with pytest.raises(TextModelError) as e:
        await svc._chat_once("http://host.docker.internal:11434/v1", {}, {"model": "m", "messages": []}, 5)
    assert "LM Studio token" not in str(e.value) and "authentication" in str(e.value)
