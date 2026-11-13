"""P10 MP: /api/lm-proxy (state, PATCH, key, self-test) on the full app, the listener's lifecycle (port refusals,
needs_allowlist, port in use, disable frees the port), the access password never applying to the proxy port, the
GPU-sharing in-flight count and the env/NetConfig wiring. LM Studio is a fake (lm_proxy_transport)."""
import asyncio
import base64
import json
import logging
import socket

import httpx
import pytest

from conftest import Lifespan, no_local_text_server
from lmstudio_fakes import FakeLmStudio
from whisper_app.config import Settings
from whisper_app.lm_proxy import bind_socket
from whisper_app.main import create_app
from whisper_app.text_models import TOKEN_HOST_SETTING, TOKEN_SETTING
from whisper_app.wyoming_listeners import NetConfig

EVIL = {"Origin": "http://evil.example"}
PASSWORD = "let-me-in-42"
WORDING = "http://host.docker.internal:1234/v1"      # the default LM Studio Base URL


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class App:
    def __init__(self, app, client, fake, port):
        self.app, self.client, self.fake, self.port = app, client, fake, port
        self.svc = app.state.services

    def proxy(self, key: str | None = None) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        return httpx.AsyncClient(base_url=f"http://127.0.0.1:{self.port}", headers=headers, timeout=10)

    async def enable(self, **extra) -> dict:
        r = await self.client.patch("/api/lm-proxy", json={"enabled": True, **extra})
        assert r.status_code == 200, r.text
        return r.json()


@pytest.fixture
async def make_app(settings, fake_worker):
    opened = []

    async def make(fake: FakeLmStudio | None = None, port: int | None = None, **overrides) -> App:
        settings.wyoming_listen_host = "127.0.0.1"
        settings.lm_proxy_port = port or free_port()
        for k, v in overrides.items():
            setattr(settings, k, v)
        fake = fake or FakeLmStudio()
        app = create_app(settings, worker=fake_worker, text_transport=httpx.MockTransport(no_local_text_server),
                         lm_proxy_transport=fake.transport)
        life = await Lifespan(app).__aenter__()
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:9000")
        opened.append((life, client))
        return App(app, client, fake, settings.lm_proxy_port)

    yield make
    for life, client in reversed(opened):
        await client.aclose()
        await life.__aexit__(None, None, None)


async def test_default_state_is_off(make_app):
    a = await make_app()
    st = (await a.client.get("/api/lm-proxy")).json()
    assert st["enabled"] is False and st["state"] == "off" and st["reason"] is None
    assert st["port"] == a.port and st["bind"] == "127.0.0.1" and st["url_hint"] == f"http://127.0.0.1:{a.port}/v1"
    assert st["key"] == {"set": False, "hint": None, "created_at": None}
    assert st["model_mode"] == "passthrough" and st["model"] is None and st["allow"] == [] and not st["allow_any"]
    assert st["allow_mcp"] is False and st["allow_load"] is False
    assert "GET /v1/models" in st["routes"]["always"] and "POST /v1/messages" in st["routes"]["always"]
    assert st["routes"]["switch_load"] == ["POST /api/v1/models/load", "POST /api/v1/models/unload",
                                           "POST /api/v1/models/download"]
    assert "POST /api/v1/chat" in st["routes"]["always"] and "POST /v1/embeddings" in st["routes"]["always"]
    assert "POST /v1/responses/{id}/cancel" in st["routes"]["always"]
    assert "GET /api/v0/… and /api/v1/… (any read)" in st["routes"]["always"]
    assert "DELETE /v1/responses/{id}" in st["routes"]["blocked"] and "POST /api/v1/chat" not in st["routes"]["blocked"]
    assert st["upstream"] == {"base_url": "host.docker.internal:1234", "token_set": False, "token_applies": False}
    assert st["limits"]["max_concurrent"] == 4 and st["limits"]["max_body_mb"] == 8
    assert set(st["counters"]) == {"requests", "denied", "unauthorized", "blocked", "busy", "mcp_removed",
                                   "upstream_errors"}
    assert st["recent"] == []
    with pytest.raises(OSError):                                  # nothing listens
        await asyncio.open_connection("127.0.0.1", a.port)


async def test_enable_creates_the_key_once_and_serves_lm_studios_models(make_app):
    a = await make_app()
    st = await a.enable()
    key = st["key"]
    assert isinstance(key, str) and key.startswith("lmp_") and len(key) > 40
    assert st["state"] == "listening" and st["key"] == key
    again = (await a.client.get("/api/lm-proxy")).json()
    assert again["key"] == {"set": True, "hint": key[-4:], "created_at": again["key"]["created_at"]}
    assert key not in json.dumps(again)
    assert isinstance((await a.enable())["key"], dict)            # the key itself is never shown again
    async with a.proxy(key) as c:
        r = await c.get("/v1/models")
    assert r.status_code == 200 and [m["id"] for m in r.json()["data"]] == list(a.fake.models)
    st = (await a.client.get("/api/lm-proxy")).json()
    assert st["counters"]["requests"] == 1 and st["recent"][0]["route"] == "models"


async def test_rotate_key_invalidates_the_old_one(make_app):
    a = await make_app()
    old = (await a.enable())["key"]
    r = await a.client.post("/api/lm-proxy/key")
    assert r.status_code == 200
    new = r.json()
    assert new["key"].startswith("lmp_") and new["key"] != old and new["key_hint"] == new["key"][-4:]
    assert r.headers["cache-control"] == "no-store"
    assert new["created_at"]
    async with a.proxy(old) as c:
        assert (await c.get("/v1/models")).status_code == 401
    async with a.proxy(new["key"]) as c:
        assert (await c.get("/v1/models")).status_code == 200
    assert new["key"] not in json.dumps((await a.client.get("/api/lm-proxy")).json())


async def test_disable_frees_the_port(make_app):
    a = await make_app()
    await a.enable()
    st = (await a.client.patch("/api/lm-proxy", json={"enabled": False})).json()
    assert st["state"] == "off"
    s = bind_socket("127.0.0.1", a.port)                          # free again
    s.close()
    st = await a.enable()
    assert st["state"] == "listening" and isinstance(st["key"], dict)   # the key survives a disable, never re-shown


async def test_settings_change_without_restart(make_app):
    a = await make_app()
    key = (await a.enable())["key"]
    async with a.proxy(key) as c:
        r1 = await c.get("/v1/models")
        await a.client.patch("/api/lm-proxy", json={"model_mode": "fixed", "model": "qwen3.8-4b",
                                                    "allow_load": True, "allow_mcp": True})
        r2 = await c.post("/v1/chat/completions", json={"model": "x", "messages": []})
        r3 = await c.post("/api/v1/models/unload", json={"instance_id": "inst-1"})
    assert [r.status_code for r in (r1, r2, r3)] == [200, 200, 200]
    assert next(r for r in a.fake.requests if r["path"] == "/v1/chat/completions")["body"]["model"] == "qwen3.8-4b"
    st = (await a.client.get("/api/lm-proxy")).json()
    assert st["model_mode"] == "fixed" and st["model"] == "qwen3.8-4b" and st["allow_load"] and st["allow_mcp"]


@pytest.mark.parametrize("body,code,field", [
    ({"enabled": "yes"}, "bad_value", "enabled"),
    ({"allow_any": 1}, "bad_value", "allow_any"),
    ({"allow_mcp": None}, "bad_value", "allow_mcp"),
    ({"model_mode": "SECRETX"}, "bad_model_mode", "model_mode"),
    ({"model_mode": "fixed"}, "model_required", "model"),
    ({"model": "bad model SECRETX!"}, "bad_model", "model"),
    ({"model": 5}, "bad_model", "model"),
    ({"allow": ["not-an-ip-SECRETX"]}, "bad_allow", "allow"),
    ({"allow": "10.0.0.1"}, "bad_allow", "allow"),
    ({"key_hash": "SECRETX"}, "unknown_field", "key_hash"),
])
async def test_patch_validation_never_echoes(make_app, body, code, field):
    a = await make_app()
    r = await a.client.patch("/api/lm-proxy", json=body)
    assert r.status_code == 422
    out = r.json()
    assert out["code"] == code and out["field"] == field and out["error"] == out["detail"]
    assert "SECRETX" not in r.text
    assert (await a.client.get("/api/lm-proxy")).json()["enabled"] is False     # nothing was saved


async def test_patch_body_must_be_an_object(make_app):
    a = await make_app()
    r = await a.client.patch("/api/lm-proxy", content=b"[1]", headers={"content-type": "application/json"})
    assert r.status_code == 422 and r.json()["code"] == "bad_value"


async def test_fixed_needs_a_model_and_clearing_it_is_refused(make_app):
    a = await make_app()
    st = (await a.client.patch("/api/lm-proxy", json={"model_mode": "fixed", "model": "qwen/qwen3-8b@q4_k_m"})).json()
    assert st["model"] == "qwen/qwen3-8b@q4_k_m"
    r = await a.client.patch("/api/lm-proxy", json={"model": ""})
    assert r.status_code == 422 and r.json()["code"] == "model_required"
    st = (await a.client.patch("/api/lm-proxy", json={"model_mode": "passthrough", "model": None})).json()
    assert st["model_mode"] == "passthrough" and st["model"] is None


async def test_writes_refuse_cross_site(make_app):
    a = await make_app()
    assert (await a.client.patch("/api/lm-proxy", json={"enabled": True}, headers=EVIL)).status_code == 403
    assert (await a.client.post("/api/lm-proxy/key", headers=EVIL)).status_code == 403
    assert (await a.client.post("/api/lm-proxy/test", headers=EVIL)).status_code == 403
    assert (await a.client.get("/api/lm-proxy")).json()["key"]["set"] is False


# ---------------------------------------------------------------- port refusals + bind states
@pytest.mark.parametrize("port,reason", [(1234, "port_is_lmstudio"), (9001, "port_reserved"),
                                         (9000, "port_reserved"),
                                         (10400, "port_reserved"), (10315, "port_reserved")])
async def test_refused_ports(make_app, port, reason):
    a = await make_app(port=port)
    st = await a.enable()
    assert st["state"] == "error" and st["reason"] == reason


@pytest.mark.parametrize("port", [10200, 10201])
async def test_has_ports_10200_10201_are_not_reserved_any_more(make_app, port):
    # 30 Oct (owner): HA's usual Wyoming ports are free; a busy one still fails at bind (port_in_use)
    a = await make_app(port=port)
    assert a.svc.lm_proxy.port_reason() is None


async def test_proxy_port_inside_a_10200_range_is_refused(make_app):
    a = await make_app(port=10205, wyoming_ports="10200-10219")
    assert a.svc.lm_proxy.port_reason() == "port_reserved"


async def test_the_wording_urls_port_is_refused(make_app):
    port = free_port()
    a = await make_app(port=port)
    a.svc.db.set_setting("text_model_base_urls", {"lmstudio": f"http://lmstudio.test:{port}/v1"})
    st = await a.enable()
    assert st["state"] == "error" and st["reason"] == "port_is_lmstudio"


async def test_port_in_use_then_retry(make_app):
    a = await make_app()
    blocker = bind_socket("127.0.0.1", a.port)
    try:
        st = await a.enable()
        assert st["state"] == "error" and st["reason"] == "port_in_use"
    finally:
        blocker.close()
    assert (await a.enable())["state"] == "listening"


async def test_lan_bind_needs_an_allowlist(make_app, caplog):
    a = await make_app(wyoming_bind="192.168.1.50")
    st = await a.enable()
    assert st["state"] == "error" and st["reason"] == "needs_allowlist" and "needs_allowlist" in st["warnings"]
    st = (await a.client.patch("/api/lm-proxy", json={"allow": ["192.168.1.0/24"]})).json()
    assert st["state"] == "listening" and "needs_allowlist" not in st["warnings"]
    st = (await a.client.patch("/api/lm-proxy", json={"allow": [], "allow_any": True})).json()
    assert st["state"] == "listening" and "lan_open" in st["warnings"]
    caplog.set_level(logging.WARNING)
    create_app(a.svc.settings, start_background=False)          # same DB: the proxy is on
    assert any("LM Studio proxy is published on 192.168.1.50" in r.getMessage() for r in caplog.records)


async def test_no_key_state(make_app):
    a = await make_app()
    a.svc.db.set_setting("lm_proxy_enabled", True)
    await a.svc.lm_proxy.apply()
    st = (await a.client.get("/api/lm-proxy")).json()
    assert st["state"] == "error" and st["reason"] == "no_key"


# ---------------------------------------------------------------- warnings + upstream block
async def test_warnings_and_upstream(make_app):
    a = await make_app()
    a.svc.db.set_setting(TOKEN_SETTING, "lm-token-fake-SECRETTOKEN")
    a.svc.db.set_setting(TOKEN_HOST_SETTING, "other.test:1234")
    a.svc.db.set_setting("text_model_source", "cloud")
    st = await a.enable()
    assert st["upstream"] == {"base_url": "host.docker.internal:1234", "token_set": True, "token_applies": False}
    assert {"not_published", "token_not_for_this_host", "upstream_not_lmstudio"} <= set(st["warnings"])
    a.svc.db.set_setting(TOKEN_HOST_SETTING, "host.docker.internal:1234")
    st = (await a.client.get("/api/lm-proxy")).json()
    assert st["upstream"]["token_applies"] is True and "token_not_for_this_host" not in st["warnings"]
    assert "SECRETTOKEN" not in json.dumps(st)


async def test_url_never_carries_credentials(make_app):
    a = await make_app()
    a.svc.db.set_setting("text_model_base_urls", {"lmstudio": "http://user:SECRETPW@lm.test:1234/v1"})
    st = (await a.client.get("/api/lm-proxy")).json()
    assert st["upstream"]["base_url"] == "lm.test:1234" and "SECRETPW" not in json.dumps(st)
    assert "upstream_has_credentials" in st["warnings"]                     # QA-MP-4: dropped, and the card says so
    a.svc.db.set_setting("text_model_base_urls", {"lmstudio": "http://lm.test:1234/v1"})
    assert "upstream_has_credentials" not in (await a.client.get("/api/lm-proxy")).json()["warnings"]


async def test_settings_writes_wait_for_the_manager_lock(make_app):
    """A PATCH or a key rotation never interleaves with apply() (or each other): both take the manager's lock."""
    a = await make_app()
    mgr = a.svc.lm_proxy
    async with mgr._lock:
        patch = asyncio.create_task(a.client.patch("/api/lm-proxy", json={"allow_mcp": True}))
        rotate = asyncio.create_task(a.client.post("/api/lm-proxy/key"))
        await asyncio.sleep(0.2)
        assert not patch.done() and not rotate.done()
        assert a.svc.db.get_setting("lm_proxy_allow_mcp", False) is False
        assert a.svc.db.get_setting("lm_proxy_key_hash") is None
    assert (await patch).status_code == 200 and (await rotate).status_code == 200
    assert a.svc.db.get_setting("lm_proxy_allow_mcp") is True and a.svc.db.get_setting("lm_proxy_key_hash")


# ---------------------------------------------------------------- self-test
async def test_self_test(make_app):
    a = await make_app()
    off = (await a.client.post("/api/lm-proxy/test")).json()
    assert off["listening"] is False and off["upstream_ok"] is True
    await a.enable()
    out = (await a.client.post("/api/lm-proxy/test")).json()
    assert out["listening"] is True and out["upstream_ok"] is True and out["models"] == list(a.fake.models)
    assert out["auth"] is None and out["error"] is None and isinstance(out["latency_ms"], int)


async def test_self_test_reports_auth(make_app):
    a = await make_app(fake=FakeLmStudio(require_token="lm-token-fake"))
    out = (await a.client.post("/api/lm-proxy/test")).json()
    assert out["upstream_ok"] is False and out["auth"] == "required" and "System → Text model" in out["error"]
    a.svc.db.set_setting(TOKEN_SETTING, "wrong-token")
    a.svc.db.set_setting(TOKEN_HOST_SETTING, "host.docker.internal:1234")
    out = (await a.client.post("/api/lm-proxy/test")).json()
    assert out["auth"] == "refused"
    a.svc.db.set_setting(TOKEN_SETTING, "lm-token-fake")
    out = (await a.client.post("/api/lm-proxy/test")).json()
    assert out["upstream_ok"] is True and out["auth"] is None
    assert a.fake.requests[-1]["headers"]["authorization"] == "Bearer lm-token-fake"


async def test_self_test_unreachable(make_app):
    fake = FakeLmStudio()
    fake.mode = "connect_error"
    a = await make_app(fake=fake)
    out = (await a.client.post("/api/lm-proxy/test")).json()
    assert out["upstream_ok"] is False and "host.docker.internal:1234" in out["error"]


# ---------------------------------------------------------------- the access password, GPU sharing
async def test_access_password_guards_the_api_but_never_the_proxy_port(make_app):
    a = await make_app()
    key = (await a.enable())["key"]
    a.svc.auth.set_password(PASSWORD)
    remote = httpx.AsyncClient(transport=httpx.ASGITransport(app=a.app, client=("192.168.1.60", 5000)),
                               base_url="http://app.local:9000")
    async with remote:
        assert (await remote.get("/api/lm-proxy")).status_code == 401
        basic = {"Authorization": "Basic " + base64.b64encode(f"u:{PASSWORD}".encode()).decode()}
        assert (await remote.get("/api/lm-proxy", headers=basic)).status_code == 200
    async with a.proxy(key) as c:                                  # its own key only, no password
        assert (await c.get("/v1/models")).status_code == 200
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{a.port}",
                                 headers={"Authorization": "Basic " + base64.b64encode(
                                     f"u:{PASSWORD}".encode()).decode()}) as c:
        assert (await c.get("/v1/models")).status_code == 401      # the password is not a proxy key


async def test_gpu_sharing_sees_the_proxy_turn_in_flight(make_app):
    fake = FakeLmStudio()
    fake.hold = asyncio.Event()
    a = await make_app(fake=fake)
    key = (await a.enable())["key"]
    inflight = a.svc.gpu_share.inflight
    async with a.proxy(key) as c:
        task = asyncio.create_task(c.post("/v1/chat/completions", json={"model": "qwen3.8-4b", "messages": []}))
        for _ in range(200):
            if any(r["path"] == "/v1/chat/completions" for r in fake.requests):
                break
            await asyncio.sleep(0.01)
        assert inflight.count(WORDING, "qwen3.8-4b") == 1
        fake.hold.set()
        assert (await task).status_code == 200
    assert inflight.count(WORDING, "qwen3.8-4b") == 0


async def test_lifespan_stop_closes_the_port(settings, fake_worker):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.lm_proxy_port = free_port()
    app = create_app(settings, worker=fake_worker, text_transport=httpx.MockTransport(no_local_text_server),
                     lm_proxy_transport=FakeLmStudio().transport)
    life = await Lifespan(app).__aenter__()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:9000") as c:
            assert (await c.patch("/api/lm-proxy", json={"enabled": True})).json()["state"] == "listening"
    finally:
        await life.__aexit__(None, None, None)
    bind_socket("127.0.0.1", settings.lm_proxy_port).close()


# ---------------------------------------------------------------- env + NetConfig
def test_env_values_fall_back_to_defaults(monkeypatch, clean_env, caplog):
    for k, v in {"LM_PROXY_PORT": "abc", "LM_PROXY_MAX_BODY_MB": "100", "LM_PROXY_MAX_CONCURRENT": "2",
                 "LM_PROXY_IDLE_SEC": "5", "LM_PROXY_FIRST_BYTE_SEC": "-1", "LM_PROXY_WRITE_STALL_SEC": "nan"}.items():
        monkeypatch.setenv(k, v)
    s = Settings()
    assert s.lm_proxy_port == 10320 and s.lm_proxy_max_body_mb == 8 and s.lm_proxy_max_concurrent == 2
    assert s.lm_proxy_idle_sec == 5.0 and s.lm_proxy_first_byte_sec == 120 and s.lm_proxy_write_stall_sec == 30
    assert any("LM_PROXY_PORT" in r.getMessage() for r in caplog.records)


def test_listener_reserved_ports_follow_lm_proxy_port(monkeypatch, clean_env):
    assert 10320 in NetConfig.from_settings(Settings()).reserved_ports
    monkeypatch.setenv("LM_PROXY_PORT", "10330")
    n = NetConfig.from_settings(Settings())
    assert 10330 in n.reserved_ports and 10320 not in n.reserved_ports


async def test_a_listener_cannot_take_the_proxy_port(make_app):
    a = await make_app(port=47250, wyoming_ports="47200-47299")
    r = await a.client.post("/api/wyoming/listeners", json={"name": "Assist EN", "port": 47250})
    assert r.status_code == 422 and r.json()["code"] == "port_reserved"
    st = await a.enable()                                          # and the proxy refuses a port in the range
    assert st["reason"] == "port_reserved"
