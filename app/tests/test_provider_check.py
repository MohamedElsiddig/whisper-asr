"""A65: `POST /api/providers/check` — a typed key checked without saving it. Fakes only: no network, never a real key."""
import logging
from types import SimpleNamespace as NS

import anthropic
import httpx
import openai
import pytest

from whisper_app.providers import CheckLimiter, ProviderClients

SECRET = "sk-test-0123456789abcdefSECRET"


class FakeAnthropic:
    def __init__(self, error=None):
        self.error, self.keys, self.create_calls = error, [], []
        self.models = NS(list=self._list)
        self.messages = NS(create=self._create)

    def factory(self, key):
        self.keys.append(key)
        return self

    async def _create(self, **kw):                       # a completion would be a paid call: must never happen
        self.create_calls.append(kw)

    async def _list(self, **kw):
        if self.error:
            raise self.error
        for m in ("claude-opus-5-5", "claude-sonnet-5"):
            yield NS(id=m, display_name=m, max_input_tokens=1)


class FakeOpenAI:
    def __init__(self, error=None):
        self.error, self.inits, self.calls = error, [], []
        self.models = NS(list=self._list)
        self.chat = NS(completions=NS(create=self._create))

    def factory(self, key, base_url):
        self.inits.append((key, base_url))
        return self

    async def _create(self, **kw):
        self.calls.append(kw)

    async def _list(self):
        if self.error:
            raise self.error
        for m in ("gpt-5", "gpt-4.1", "tts-1"):
            yield NS(id=m)


def _status_error(cls, status):
    req = httpx.Request("GET", "https://x.invalid/v1/models")
    return cls("nope " + SECRET, response=httpx.Response(status, request=req), body=None)


async def _post(h, **body):
    return await h.client.post("/api/providers/check", json=body)


async def test_claude_key_works_and_nothing_is_saved_or_cached(make_harness):
    fake = FakeAnthropic()
    clients = ProviderClients(anthropic_factory=fake.factory)
    h = await make_harness(provider_clients=clients)
    before = len((await h.client.get("/api/providers")).json())
    r = await _post(h, kind="anthropic", api_key=SECRET)
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert fake.keys == [SECRET] and fake.create_calls == []                       # a list call only
    assert len((await h.client.get("/api/providers")).json()) == before             # nothing saved
    assert clients._model_cache == {}                                               # nothing cached
    assert SECRET not in r.text


async def test_openai_key_works_chat_models_only(make_harness):
    fake = FakeOpenAI()
    h = await make_harness(provider_clients=ProviderClients(openai_factory=fake.factory))
    r = await _post(h, kind="openai", api_key=SECRET)
    assert r.json() == {"ok": True} and fake.calls == []


async def test_rejected_key_is_key_rejected_without_the_key_in_the_answer(make_harness):
    fake = FakeAnthropic(error=_status_error(anthropic.AuthenticationError, 401))
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    r = await _post(h, kind="anthropic", api_key=SECRET)
    assert r.status_code == 200 and r.json() == {"ok": False, "code": "key_rejected", "message": "key rejected — check the key"}
    assert SECRET not in r.text
    fake2 = FakeOpenAI(error=_status_error(openai.PermissionDeniedError, 403))
    h2 = await make_harness(provider_clients=ProviderClients(openai_factory=fake2.factory))
    assert (await _post(h2, kind="openai", api_key=SECRET)).json()["code"] == "key_rejected"


async def test_unreachable_and_unexpected(make_harness):
    req = httpx.Request("GET", "https://x.invalid")
    fake = FakeOpenAI(error=openai.APIConnectionError(request=req))
    h = await make_harness(provider_clients=ProviderClients(openai_factory=fake.factory))
    r = (await _post(h, kind="openai", api_key=SECRET)).json()
    assert r["ok"] is False and r["code"] == "unreachable" and SECRET not in str(r)
    fake2 = FakeAnthropic(error=_status_error(anthropic.InternalServerError, 500))
    h2 = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake2.factory))
    r2 = (await _post(h2, kind="anthropic", api_key=SECRET)).json()
    assert r2 == r and SECRET not in str(r2)                      # a 5xx answers the same coarse sentence


async def test_custom_endpoint_uses_the_typed_url_and_key(make_harness):
    seen = []

    def handler(request: httpx.Request):
        seen.append((str(request.url), request.headers.get("authorization")))
        if request.headers.get("authorization") == "Bearer bad-key-0123456789":
            return httpx.Response(401)
        return httpx.Response(200, json={"data": [{"id": "m1"}, {"id": "m2"}, {"id": "m3"}]})

    h = await make_harness(provider_clients=ProviderClients(http_transport=httpx.MockTransport(handler)))
    r = await _post(h, kind="openai_compatible", api_key=SECRET, base_url="http://lan:1234/v1/")
    assert r.json() == {"ok": True}
    assert seen == [("http://lan:1234/v1/models", f"Bearer {SECRET}")]
    assert (await _post(h, kind="openai_compatible", api_key="bad-key-0123456789", base_url="http://lan:1234/v1")).json()["code"] == "key_rejected"


async def test_opencode_is_not_checkable_and_makes_no_call(make_harness):
    calls = []
    h = await make_harness(provider_clients=ProviderClients(
        http_transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json={"data": []}))))
    for kind in ("opencode_zen", "opencode_go"):
        r = await _post(h, kind=kind, api_key=SECRET)
        assert r.status_code == 200 and r.json()["ok"] is None and r.json()["code"] == "not_checkable"
    assert calls == []


async def test_bad_input_is_422_and_never_echoes_the_key(make_harness):
    h = await make_harness()
    r = await _post(h, kind="openai_compatible", api_key=SECRET)                    # base_url required
    assert r.status_code == 422
    r = await _post(h, kind="openai_compatible", api_key=SECRET, base_url="ftp://x")
    assert r.status_code == 422
    r = await _post(h, kind="nope", api_key=SECRET)
    assert r.status_code == 422 and SECRET not in r.text
    r = await _post(h, kind="openai", api_key="k" * 513)
    assert r.status_code == 422 and "k" * 50 not in r.text
    assert (await _post(h, kind="openai", api_key="")).status_code == 422
    assert (await _post(h, kind="openai", api_key=SECRET, extra=1)).status_code == 422


async def test_rate_limit_is_10_a_minute_then_429(make_harness):
    fake = FakeOpenAI()
    h = await make_harness(provider_clients=ProviderClients(openai_factory=fake.factory))
    for _ in range(10):
        assert (await _post(h, kind="openai", api_key=SECRET)).status_code == 200
    r = await _post(h, kind="openai", api_key=SECRET)
    assert r.status_code == 429 and SECRET not in r.text
    assert len(fake.inits) == 10                                                      # the 11th never reached the provider


def test_limiter_window_slides():
    now = [0.0]
    lim = CheckLimiter(per_minute=2, clock=lambda: now[0])
    assert lim.allow("a") and lim.allow("a") and not lim.allow("a")
    assert lim.allow("b")                                                             # another client
    now[0] = 61.0
    assert lim.allow("a")


async def test_cross_origin_is_refused(make_harness):
    h = await make_harness(provider_clients=ProviderClients(openai_factory=FakeOpenAI().factory))
    r = await h.client.post("/api/providers/check", json={"kind": "openai", "api_key": SECRET},
                            headers={"origin": "https://evil.example"})
    assert r.status_code == 403


async def test_the_key_is_never_logged(make_harness, caplog):
    caplog.set_level(logging.DEBUG)
    fake = FakeAnthropic(error=_status_error(anthropic.AuthenticationError, 401))
    h = await make_harness(provider_clients=ProviderClients(anthropic_factory=fake.factory))
    await _post(h, kind="anthropic", api_key=SECRET)
    assert SECRET not in caplog.text


# ---------------------------------------------------------------- the reviewed hardening (SSRF, coarse answers)
@pytest.mark.parametrize("url", ["http://169.254.169.254/latest", "http://169.254.0.9:80/v1", "http://[fd00:ec2::254]/v1",
                                 "http://[fe80::1]/v1", "http://metadata.google.internal/v1", "http://0.0.0.0/v1",
                                 "http://user:pw@lan:1234/v1", "ftp://lan/v1", "file:///etc/passwd",
                                 "http://[64:ff9b::a9fe:a9fe]/v1", "http://100.100.100.200/v1"])
async def test_a_typed_url_to_a_metadata_or_odd_address_is_refused_and_costs_no_check(make_harness, url):
    calls = []
    h = await make_harness(provider_clients=ProviderClients(
        http_transport=httpx.MockTransport(lambda r: calls.append(r) or httpx.Response(200, json={"data": []}))))
    for _ in range(12):                                          # refusals are free: the limit is never reached
        r = await _post(h, kind="openai_compatible", api_key=SECRET, base_url=url)
        assert r.status_code == 422 and SECRET not in r.text
    assert calls == []


@pytest.mark.parametrize("url", ["http://127.0.0.1:1234/v1", "http://192.168.1.50:1234/v1", "http://localhost:11434/v1"])
async def test_local_servers_stay_allowed(make_harness, url):
    h = await make_harness(provider_clients=ProviderClients(
        http_transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"data": [{"id": "m"}]}))))
    r = await _post(h, kind="openai_compatible", api_key=SECRET, base_url=url)
    assert r.status_code == 200 and r.json() == {"ok": True}


async def test_a_saved_provider_is_checked_at_its_own_saved_url(make_harness):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"data": []})

    h = await make_harness(provider_clients=ProviderClients(http_transport=httpx.MockTransport(handler)))
    row = (await h.client.post("/api/providers", json={"kind": "openai_compatible", "label": "LM", "base_url": "http://lan:1234/v1",
                                                       "model": "m", "api_key": "k" * 20})).json()
    r = await _post(h, kind="openai_compatible", api_key=SECRET, provider_id=row["id"])
    assert r.json() == {"ok": True} and seen == ["http://lan:1234/v1/models"]
    assert (await _post(h, kind="openai_compatible", api_key=SECRET, provider_id=row["id"], base_url="http://x/v1")).status_code == 422
    assert (await _post(h, kind="openai_compatible", api_key=SECRET, provider_id="nope")).status_code == 422
    assert (await _post(h, kind="openai", api_key=SECRET, base_url="http://x/v1")).status_code == 422


async def test_redirects_are_never_followed_and_read_as_unreachable(make_harness):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(302, headers={"location": "http://169.254.169.254/latest/meta-data"})

    h = await make_harness(provider_clients=ProviderClients(http_transport=httpx.MockTransport(handler)))
    r = await _post(h, kind="openai_compatible", api_key=SECRET, base_url="http://lan:1234/v1")
    assert r.json()["code"] == "unreachable" and seen == ["http://lan:1234/v1/models"]
    import inspect
    from whisper_app import providers
    assert "follow_redirects=False" in inspect.getsource(providers.ProviderClients._http_models)


@pytest.mark.parametrize("response", [httpx.Response(200, text="<html>nope</html>"), httpx.Response(500), httpx.Response(200, content=b"\xff\xfe")])
async def test_non_json_5xx_and_odd_bodies_all_get_the_same_sentence(make_harness, response):
    h = await make_harness(provider_clients=ProviderClients(http_transport=httpx.MockTransport(lambda r: response)))
    r = await _post(h, kind="openai_compatible", api_key=SECRET, base_url="http://lan:1234/v1")
    assert r.json() == {"ok": False, "code": "unreachable", "message": "could not get a model list from the provider"}


def test_limiters_count_by_the_gate_client_address():
    """Q12: the provider-check and LM-token limiters use client_ip.request_client_ip (the gate's verdict: X-Real-IP
    only from the HTTPS proxy), not their own header parsing."""
    from whisper_app.client_ip import request_client_ip
    req = lambda state, peer="172.20.0.9": NS(client=NS(host=peer), scope={"state": state})
    assert request_client_ip(req({"client_ip": "198.51.100.9"}, "172.20.0.5")) == "198.51.100.9"
    assert request_client_ip(req({})) == "172.20.0.9"


@pytest.mark.parametrize("status", [300, 301, 304, 399])
async def test_any_3xx_is_unreachable(make_harness, status):
    h = await make_harness(provider_clients=ProviderClients(http_transport=httpx.MockTransport(lambda r: httpx.Response(status, json={"data": [{"id": "m"}]}))))
    r = await _post(h, kind="openai_compatible", api_key=SECRET, base_url="http://lan:1234/v1")
    assert r.json()["code"] == "unreachable"


async def test_lookups_are_counted_before_resolving_even_when_refused(make_harness):
    h = await make_harness(provider_clients=ProviderClients())
    codes = [(await _post(h, kind="openai_compatible", api_key=SECRET, base_url="http://169.254.169.254/x")).status_code for _ in range(61)]
    assert codes[:60] == [422] * 60 and codes[60] == 429
