"""API keys per client (api_keys.py, api_keys_api.py, the gate in auth.py, the LM Studio proxy's shared keys).

Unit tests use a real SQLite file and no app; the gate tests run the full app with an ASGI client whose address is
a LAN one (and one on loopback), AUTH_TRUST_LOOPBACK left on. The probe route is `POST /v1/audio/speech` with an
unknown model: 401 = the gate/handler refused, 404 = it let the request in.
"""
import base64
import hashlib
import json
import logging

import httpx
import pytest

from lmstudio_fakes import FakeLmStudio, asgi_client, make_proxy
from whisper_app import api_keys as ak
from whisper_app.api_keys import ApiKeyError, ApiKeys, hash_key
from whisper_app.db import Database
from whisper_app.events import TABLE_TOPIC, topic_for_setting
from whisper_app.lm_proxy import key_hash as proxy_hash

PASSWORD = "let-me-in-42"
BODY = {"model": "nope", "input": "hi"}


def _keys(tmp_path, env=""):
    db = Database(str(tmp_path / "keys.db"))
    return ApiKeys(db, env_api_key=env), db


def _lan(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("192.168.1.50", 40000)),
                             base_url="http://192.168.1.50:9000")


def _loop(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("127.0.0.1", 40000)),
                             base_url="http://127.0.0.1:9000")


# ---------------------------------------------------------------- verify
def test_key_format_and_hash_only_at_rest(tmp_path):
    keys, db = _keys(tmp_path)
    item, key = keys.create("Hermes", ["v1"])
    assert ak.KEY_RE.match(key) and key.startswith("wak_") and len(key.split("_", 2)[1]) == 8
    row = db.one("SELECT * FROM api_keys WHERE id=?", (item["id"],))
    assert row["key_hash"] == hashlib.sha256(key.encode()).hexdigest() and row["prefix"] == key[:12]
    assert key not in json.dumps(dict(row)) and row["legacy"] == 0 and len(item["id"]) == 26


def test_verify_right_wrong_secret_prefix_revoked_scope(tmp_path):
    keys, _ = _keys(tmp_path)
    item, key = keys.create("Hermes", ["v1"])
    assert keys.verify(key, "v1") == {"id": item["id"], "name": "Hermes"}
    assert keys.verify(key[:-1] + ("A" if key[-1] != "A" else "B"), "v1") is None          # wrong secret
    assert keys.verify("wak_zzzzzzzz_" + key.split("_", 2)[2], "v1") is None               # unknown prefix
    assert keys.verify(key, "mcp") is None and keys.verify(key, "lm_proxy") is None         # wrong scope
    assert keys.verify("", "v1") is None and keys.verify(None, "v1") is None
    keys.revoke(item["id"])
    assert keys.verify(key, "v1") is None                                                    # revoked


def test_unknown_prefix_still_costs_a_dummy_compare(tmp_path, monkeypatch):
    keys, _ = _keys(tmp_path)
    _, key = keys.create("a", ["v1"])
    calls = []
    real = ak.hmac.compare_digest
    monkeypatch.setattr(ak.hmac, "compare_digest", lambda a, b: calls.append(1) or real(a, b))
    assert keys.verify("wak_zzzzzzzz_" + key.split("_", 2)[2], "v1") is None
    assert len(calls) == 1
    calls.clear()
    assert keys.verify(key, "v1") is not None
    assert len(calls) == 1
    calls.clear()
    assert keys.verify("not-a-wak-token", "v1") is None                                      # no legacy rows: dummy
    assert len(calls) == 1


def test_verify_does_no_db_io_and_cache_follows_writes(tmp_path):
    keys, db = _keys(tmp_path)
    item, key = keys.create("a", ["v1"])
    reads = []
    for name in ("one", "all", "execute"):
        real = getattr(db, name)
        setattr(db, name, lambda *a, _r=real, _n=name, **k: reads.append(_n) or _r(*a, **k))
    for _ in range(5):
        assert keys.verify(key, "v1")
    assert reads == []                                                                      # the cache, no DB
    keys.update(item["id"], scopes=["mcp"])                                                 # a write reloads it
    assert keys.verify(key, "v1") is None and keys.verify(key, "mcp")
    keys.revoke(item["id"])
    assert keys.verify(key, "mcp") is None
    new_item, new_key = keys.create("b", ["v1"])
    assert keys.verify(new_key, "v1")


def test_rotate_name_scope_limits(tmp_path):
    keys, _ = _keys(tmp_path)
    item, key = keys.create("a", ["v1", "v1"])
    assert item["scopes"] == ["v1"]
    rotated, key2 = keys.rotate(item["id"])
    assert key2 != key and keys.verify(key, "v1") is None and keys.verify(key2, "v1")
    assert keys.update(item["id"], name="  b ")["name"] == "b"
    for bad in ("", "  ", "x" * 65, None, 5):
        with pytest.raises(ApiKeyError) as e:
            keys.create(bad, ["v1"])
        assert e.value.status == 422
    for bad in ([], ["admin"], "v1", None, [1]):
        with pytest.raises(ApiKeyError):
            keys.create("n", bad)
    keys.create("x" * 64, ["mcp", "v1"])
    keys.revoke(item["id"])
    with pytest.raises(ApiKeyError) as e:
        keys.rotate(item["id"])
    assert e.value.code == "revoked"
    with pytest.raises(ApiKeyError) as e:
        keys.purge(keys.create("live", ["v1"])[0]["id"])
    assert e.value.code == "not_revoked"
    keys.purge(item["id"])
    assert sorted(k["name"] for k in keys.list()) == ["live", "x" * 64]      # created in the same second: order is not defined
    with pytest.raises(ApiKeyError) as e:
        keys.get(item["id"])
    assert e.value.status == 404


def test_fifty_key_limit(tmp_path):
    keys, _ = _keys(tmp_path)
    for i in range(ak.MAX_KEYS):
        keys.create(f"k{i}", ["v1"])
    with pytest.raises(ApiKeyError) as e:
        keys.create("one too many", ["v1"])
    assert e.value.status == 409 and e.value.code == "too_many_keys"


# ---------------------------------------------------------------- legacy API_KEY
def test_legacy_seed_idempotent_revoke_and_changed_env(tmp_path):
    keys, db = _keys(tmp_path, env="old-env-key")
    rows = keys.list()
    assert len(rows) == 1 and rows[0]["name"] == "Legacy API_KEY (.env)" and rows[0]["legacy"] and rows[0]["scopes"] == ["v1"]
    assert keys.verify("old-env-key", "v1") and keys.verify("old-env-key", "mcp") is None
    keys.seed_env()
    assert ApiKeys(db, env_api_key="old-env-key").list()[0]["id"] == rows[0]["id"]          # a reboot seeds nothing new
    assert len(keys.list()) == 1
    keys.revoke(rows[0]["id"])
    assert keys.verify("old-env-key", "v1") is None                                         # revoke kills the env value
    again = ApiKeys(db, env_api_key="old-env-key")
    assert again.verify("old-env-key", "v1") is None and again.list()[0]["revoked_at"]      # and a reboot keeps it dead
    changed = ApiKeys(db, env_api_key="new-env-key")                                        # a changed env re-seeds
    assert len(changed.list()) == 1 and changed.list()[0]["revoked_at"] is None
    assert changed.verify("new-env-key", "v1") and changed.verify("old-env-key", "v1") is None
    with pytest.raises(ApiKeyError):
        changed.rotate(changed.list()[0]["id"])
    with pytest.raises(ApiKeyError):
        changed.update(changed.list()[0]["id"], scopes=["mcp"])
    changed.revoke(changed.list()[0]["id"])
    with pytest.raises(ApiKeyError) as e:
        changed.purge(changed.list()[0]["id"])
    assert e.value.code == "legacy_key"


def test_require_switch_and_env_interaction(tmp_path):
    keys, _ = _keys(tmp_path)
    assert keys.required("v1") is False and keys.required("mcp") is False
    assert keys.require_state()["v1"] == {"on": False, "source": "default"}
    keys.set_required("v1", True)
    assert keys.required("v1") and keys.require_state()["v1"] == {"on": True, "source": "setting"}
    env, db = _keys(tmp_path / "e", env="k")
    assert env.required("v1") and env.require_state()["v1"] == {"on": True, "source": "env"}
    env.set_required("v1", False)                                                           # an explicit off beats the env
    assert env.required("v1") is False and env.require_state()["v1"]["source"] == "setting"
    with pytest.raises(ApiKeyError):
        env.set_required("v1", "yes")
    with pytest.raises(ApiKeyError):
        env.set_required("other", True)


# ---------------------------------------------------------------- usage buffer and #69
def test_usage_buffer_flush_and_bump_debounce(tmp_path):
    keys, db = _keys(tmp_path)
    item, key = keys.create("a", ["v1"])
    writes = []
    db.on_write = lambda table, k: writes.append(table)
    for _ in range(7):
        assert keys.verify(key, "v1")
    assert writes == [] and db.one("SELECT COUNT(*) AS n FROM api_key_usage")["n"] == 0     # no DB write per request
    live = keys.get(item["id"])
    assert live["uses_24h"] == 7 and live["uses_7d"] == 7 and live["last_used_at"]          # the buffer is visible
    assert keys.flush() == 1
    assert [topic for topic in map(lambda t: TABLE_TOPIC.get(t), writes) if topic] == ["api_keys"]   # one bump
    assert "api_key_usage" in writes and TABLE_TOPIC.get("api_key_usage") is None
    assert db.one("SELECT count FROM api_key_usage WHERE key_id=?", (item["id"],))["count"] == 7
    assert db.one("SELECT last_used_at FROM api_keys WHERE id=?", (item["id"],))["last_used_at"]
    writes.clear()
    assert keys.flush() == 0 and writes == []                                               # nothing changed: no bump
    keys.verify(key, "v1")
    keys.flush()
    assert db.one("SELECT count FROM api_key_usage WHERE key_id=?", (item["id"],))["count"] == 8
    assert keys.get(item["id"])["uses_24h"] == 8
    assert topic_for_setting("api_require_key_v1") == "api_keys"


def test_flush_failure_keeps_the_counts(tmp_path, monkeypatch):
    keys, db = _keys(tmp_path)
    item, key = keys.create("a", ["v1"])
    keys.verify(key, "v1")
    monkeypatch.setattr(db, "transaction", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("disk")))
    with pytest.raises(RuntimeError):
        keys.flush()
    monkeypatch.undo()
    assert keys.flush() == 1
    assert db.one("SELECT count FROM api_key_usage WHERE key_id=?", (item["id"],))["count"] == 1


async def test_shutdown_flushes(settings, make_harness):
    h = await make_harness()
    item, key = h.svc.api_keys.create("a", ["v1"])
    h.svc.api_keys.verify(key, "v1")
    await h.svc.stop()
    assert h.svc.api_keys._pending == {}


# ---------------------------------------------------------------- the gate
@pytest.fixture
async def gate(settings, make_harness):
    settings.auth_pbkdf2_iterations = 1000
    settings.auth_max_failures = 3
    h = await make_harness()
    async with _lan(h.app) as lan, _loop(h.app) as loop:
        yield h, lan, loop


async def post(client, token=None, basic=None):
    headers = {}
    if token:
        headers["authorization"] = f"Bearer {token}"
    if basic:
        headers["authorization"] = "Basic " + base64.b64encode(basic.encode()).decode()
    return (await client.post("/v1/audio/speech", json=BODY, headers=headers)).status_code


async def test_default_is_open_exactly_as_before(gate):
    h, lan, loop = gate
    assert await post(lan) == 404 and await post(lan, "anything") == 404 and await post(lan, "wak_bad00000_x") == 404
    assert (await lan.get("/api/jobs")).status_code == 200


async def test_switch_on_without_password(gate):
    h, lan, loop = gate
    keys = h.svc.api_keys
    v1, v1_key = keys.create("hermes", ["v1"])
    _, mcp_key = keys.create("agent", ["mcp"])
    dead, dead_key = keys.create("old", ["v1"])
    keys.revoke(dead["id"])
    keys.set_required("v1", True)
    assert await post(lan) == 401 and await post(lan, "wak_bad00000_x") == 401
    assert await post(lan, v1_key) == 404                       # in
    assert await post(lan, mcp_key) == 401                      # wrong scope
    assert await post(lan, dead_key) == 401                     # revoked
    assert await post(lan, basic=f"x:{v1_key}") == 404          # a key pasted into a password field
    assert await post(loop) == 404                              # loopback stays trusted
    assert (await lan.get("/v1/models")).status_code == 200     # the healthcheck path stays exempt
    assert (await lan.get("/api/jobs")).status_code == 200      # /api is not gated by this switch
    body = (await lan.post("/v1/audio/speech", json=BODY)).json()
    assert body["error"]["code"] == "invalid_api_key" and "API key" in body["error"]["message"]
    keys.set_required("v1", False)
    assert await post(lan) == 404


async def test_switch_on_with_password_and_password_off_switch(gate):
    h, lan, loop = gate
    keys = h.svc.api_keys
    _, key = keys.create("hermes", ["v1"])
    h.svc.auth.set_password(PASSWORD)                           # the password gates everything, switch or not
    assert await post(lan) == 401 and await post(lan, key) == 404 and await post(lan, PASSWORD) == 404
    assert await post(lan, basic=f"anyone:{PASSWORD}") == 404   # the dictation apps' password
    keys.set_required("v1", True)
    assert await post(lan) == 401 and await post(lan, key) == 404 and await post(lan, PASSWORD) == 404
    assert await post(loop) == 404


async def test_no_key_ever_opens_api(gate):
    h, lan, loop = gate
    _, key = h.svc.api_keys.create("everything", ["v1", "mcp", "lm_proxy"])
    h.svc.auth.set_password(PASSWORD)
    for path in ("/api/jobs", "/api/keys", "/api/settings"):
        assert (await lan.get(path, headers={"authorization": f"Bearer {key}"})).status_code == 401
        assert (await lan.get(path, headers={"authorization": f"Bearer {PASSWORD}"})).status_code == 200


async def test_upload_key_opens_only_post_api_jobs(gate, wav):
    """#95 iPhone share: scope `upload` = exactly POST /api/jobs, also with the LAN password set."""
    h, lan, loop = gate
    item, key = h.svc.api_keys.create("iPhone", ["upload"])
    _, v1key = h.svc.api_keys.create("app", ["v1"])
    h.svc.auth.max_failures = 100                               # the fixture locks out after 3 bad tries
    h.svc.auth.set_password(PASSWORD)
    bearer = {"authorization": f"Bearer {key}"}

    def up(token):
        return lan.post("/api/jobs", files={"file": ("a.wav", wav.read_bytes(), "audio/wav")},
                        data={"language": "en", "source": "upload"}, headers={"authorization": f"Bearer {token}"})
    r = await up(key)
    assert r.status_code == 201 and r.json()["id"]
    assert (await up(v1key)).status_code == 401                 # a v1 key cannot upload
    for method, path in (("GET", "/api/jobs"), ("GET", f"/api/jobs/{r.json()['id']}"), ("POST", "/v1/audio/speech"),
                         ("POST", "/mcp"), ("GET", "/api/keys")):
        assert (await lan.request(method, path, headers=bearer)).status_code == 401, (method, path)
    jid = r.json()["id"]
    for method, path in (("POST", "/api/jobs/"), ("HEAD", "/api/jobs"), ("PUT", "/api/jobs"),
                         ("POST", "/api/jobs/x"), ("POST", f"/api/jobs/{jid}/retry")):
        assert (await lan.request(method, path, headers=bearer)).status_code == 401, (method, path)
    h.svc.api_keys.revoke(item["id"])
    assert (await up(key)).status_code == 401
    assert (await up(PASSWORD)).status_code == 201              # the password still works


async def test_upload_key_form_fields_limited(gate, wav):
    """#95: an upload key sends file + language/task only; the console password keeps every field."""
    h, lan, loop = gate
    _, key = h.svc.api_keys.create("iPhone", ["upload"])
    h.svc.auth.set_password(PASSWORD)

    def up(token, **data):
        return lan.post("/api/jobs", files={"file": ("a.wav", wav.read_bytes(), "audio/wav")},
                        data={"language": "en", **data}, headers={"authorization": f"Bearer {token}"})
    assert (await up(key)).status_code == 201
    for extra in ({"model": "whisper-large-v3"}, {"speakers": "off"}, {"worker_id": "w1"}, {"source": "record"}, {"note_id": "n"}):
        assert (await up(key, **extra)).status_code == 422, extra
    assert (await up(PASSWORD, speakers="off")).status_code == 201


async def test_no_password_revoked_key_on_post_jobs(gate, wav):
    """W2: without a LAN password a dead `wak_` bearer on POST /api/jobs is 401 key_revoked; a live v1 key and no key pass."""
    h, lan, loop = gate
    item, key = h.svc.api_keys.create("iPhone", ["upload"])
    _, v1key = h.svc.api_keys.create("app", ["v1"])
    h.svc.api_keys.revoke(item["id"])

    def up(token=None):
        return lan.post("/api/jobs", files={"file": ("a.wav", wav.read_bytes(), "audio/wav")},
                        headers={"authorization": f"Bearer {token}"} if token else {})
    assert (await up(key)).status_code == 401
    assert (await up(v1key)).status_code == 201
    assert (await up()).status_code == 201


async def test_env_api_key_keeps_todays_rule(settings, make_harness):
    settings.api_key = "env-key-1"
    h = await make_harness()
    async with _lan(h.app) as lan:
        assert await post(lan) == 401 and await post(lan, "wrong") == 401 and await post(lan, "env-key-1") == 404
        _, key = h.svc.api_keys.create("new", ["v1"])
        assert await post(lan, key) == 404                      # a new key is accepted next to it
        h.svc.api_keys.revoke(next(k["id"] for k in h.svc.api_keys.list() if k["legacy"]))   # revoking the legacy row ends the env value
        assert await post(lan, "env-key-1") == 401 and await post(lan, key) == 404
        async with _loop(h.app) as loop:
            assert await post(loop) == 401 and await post(loop, key) == 404   # today's rule: no loopback pass
            h.svc.api_keys.set_required("v1", True)                # an explicit switch: loopback is trusted
            assert await post(loop) == 404
        h.svc.api_keys.set_required("v1", False)                # the owner's explicit off beats the env
        assert await post(lan) == 404


async def test_mcp_scope(gate):
    h, lan, loop = gate
    keys = h.svc.api_keys
    _, mcp_key = keys.create("agent", ["mcp"])
    _, v1_key = keys.create("hermes", ["v1"])

    async def mcp(token=None):
        headers = {"authorization": f"Bearer {token}"} if token else {}
        return (await lan.post("/mcp", json={}, headers=headers)).status_code

    assert await mcp() != 401                                    # off by default: as before
    keys.set_required("mcp", True)
    assert await mcp() == 401 and await mcp(v1_key) == 401
    assert await mcp(mcp_key) not in (401, 429)
    r = await lan.post("/v1/audio/speech", json=BODY, headers={"authorization": f"Bearer {mcp_key}"})
    assert r.status_code == 404                                  # v1 switch is off: open
    keys.set_required("v1", True)
    assert await post(lan, mcp_key) == 401 and await post(lan, v1_key) == 404


async def test_bad_keys_count_toward_the_lockout(gate):
    h, lan, loop = gate
    keys = h.svc.api_keys
    _, key = keys.create("hermes", ["v1"])
    keys.set_required("v1", True)
    for _ in range(3):
        assert await post(lan, "wak_abcdefgh_" + "A" * 43) == 401
    assert await post(lan, key) == 429                           # locked, even for a good key
    assert await post(loop) == 404                               # loopback is never locked out


async def test_api_shapes_never_leak_and_no_store(gate, caplog):
    caplog.set_level(logging.DEBUG)
    h, lan, loop = gate
    r = await lan.post("/api/keys", json={"name": "Hermes", "scopes": ["v1", "mcp"]})
    assert r.status_code == 201 and r.headers["cache-control"] == "no-store"
    created = r.json()
    key, item = created["key"], created["item"]
    assert ak.KEY_RE.match(key) and set(item) == {"id", "name", "prefix", "scopes", "created_at", "last_used_at",
                                                  "revoked_at", "legacy", "uses_24h", "uses_7d", "paired"}
    assert item["scopes"] == ["v1", "mcp"] and item["legacy"] is False and item["prefix"] == key[:12]
    secret = key.split("_", 2)[2]
    digest = hash_key(key)

    def clean(resp):
        assert secret not in resp.text and digest not in resp.text and "key_hash" not in resp.text, resp.text

    r = await lan.get("/api/keys")
    clean(r)
    listing = r.json()
    assert [k["id"] for k in listing["keys"]] == [item["id"]]
    assert listing["require"] == {"v1": {"on": False, "source": "default"}, "mcp": {"on": False, "source": "default"}}
    assert listing["scopes"] == ["v1", "mcp", "lm_proxy", "upload"] and listing["limits"] == {"max_keys": 50, "max_name": 64}
    assert await post(lan, key) == 404
    r = await lan.patch(f"/api/keys/{item['id']}", json={"name": "Hermes 2", "scopes": ["v1"]})
    clean(r)
    assert r.json()["name"] == "Hermes 2" and r.json()["scopes"] == ["v1"] and r.json()["uses_24h"] == 1
    r = await lan.post(f"/api/keys/{item['id']}/rotate")
    assert r.headers["cache-control"] == "no-store" and r.json()["key"] != key
    new_key = r.json()["key"]
    assert await lan.get("/api/keys") and new_key not in (await lan.get("/api/keys")).text
    r = await lan.put("/api/keys/require", json={"v1": True})
    assert r.status_code == 200 and r.json()["require"]["v1"] == {"on": True, "source": "setting"}
    r = await lan.delete(f"/api/keys/{item['id']}")
    assert r.status_code == 200 and r.json()["revoked_at"]
    assert (await lan.delete(f"/api/keys/{item['id']}?purge=1")).json() == {"id": item["id"], "deleted": True}
    assert (await lan.get("/api/keys")).json()["keys"] == []
    # refusals: bodies never repeat the input
    r = await lan.post("/api/keys", json={"name": "x" * 65, "scopes": ["v1"]})
    assert r.status_code == 422 and r.json()["code"] == "bad_name"
    assert (await lan.post("/api/keys", json={"name": "ok", "scopes": ["root"]})).json()["code"] == "bad_scopes"
    assert (await lan.patch("/api/keys/nope", json={"name": "a"})).status_code == 404
    assert (await lan.post("/api/keys", json={"name": "ok", "scopes": ["v1"]},
                           headers={"Origin": "http://evil.example"})).status_code == 403
    text = "\n".join(rec.getMessage() for rec in caplog.records)
    assert key not in text and new_key not in text and secret not in text and "wak_" not in text
    assert "Hermes" in text                                       # ids and names are logged, never keys


async def test_no_key_in_logs_for_requests(gate, caplog):
    caplog.set_level(logging.DEBUG)
    h, lan, loop = gate
    _, key = h.svc.api_keys.create("hermes", ["v1"])
    h.svc.api_keys.set_required("v1", True)
    bad = "wak_abcdefgh_" + "B" * 43
    await post(lan, key)
    await post(lan, bad)
    h.svc.api_keys.flush()
    text = "\n".join(r.getMessage() for r in caplog.records
                     if r.name.split(".")[0] not in ("httpx", "httpcore"))
    assert key not in text and bad not in text and "wak_" not in text and key.split("_", 2)[2] not in text


# ---------------------------------------------------------------- the LM Studio proxy
async def _call(proxy, key):
    async with asgi_client(proxy) as c:
        return (await c.get("/v1/models", headers={"Authorization": f"Bearer {key}"})).status_code


def _proxy_with_keys(tmp_path):
    keys, db = _keys(tmp_path)
    proxy, cfg = make_proxy(FakeLmStudio())
    proxy.keys = keys
    return proxy, keys, db


async def test_proxy_two_keys_and_revoke_one(tmp_path):
    proxy, keys, _ = _proxy_with_keys(tmp_path)
    a, key_a = keys.create("Home Assistant", ["lm_proxy"])
    b, key_b = keys.create("Open WebUI", ["lm_proxy"])
    _, v1_only = keys.create("hermes", ["v1"])
    assert await _call(proxy, key_a) == 200 and await _call(proxy, key_b) == 200
    assert await _call(proxy, v1_only) == 401 and await _call(proxy, "lmp_nope") == 401
    keys.revoke(a["id"])
    assert await _call(proxy, key_a) == 401 and await _call(proxy, key_b) == 200
    assert keys.get(b["id"])["uses_24h"] == 2                      # counted like every other key
    async with asgi_client(proxy) as c:                            # x-api-key works too
        assert (await c.get("/v1/models", headers={"x-api-key": key_b})).status_code == 200


async def test_proxy_with_no_keys_refuses_everything(tmp_path):
    proxy, keys, _ = _proxy_with_keys(tmp_path)
    assert await _call(proxy, "lmp_anything") == 401
    async with asgi_client(proxy) as c:
        assert (await c.get("/v1/models")).status_code == 401


async def test_proxy_without_key_store_is_todays_single_key():
    from lmstudio_fakes import KEY
    proxy, cfg = make_proxy(FakeLmStudio())
    assert await _call(proxy, KEY) == 200 and await _call(proxy, "other") == 401
    cfg.key_hash = None
    assert await _call(proxy, KEY) == 401


async def test_legacy_proxy_key_survives_the_migration(settings, make_harness):
    from whisper_app.db import Database
    import os
    os.makedirs(settings.data_dir, exist_ok=True)
    old = "lmp_old-single-key-" + "z" * 20
    db = Database(settings.db_path)
    db.set_setting("lm_proxy_key_hash", proxy_hash(old))
    db.set_setting("lm_proxy_key_hint", old[-4:])
    db.set_setting("lm_proxy_key_created_at", "2026-10-01T00:00:00.000Z")
    db.close()
    h = await make_harness()
    keys = h.svc.api_keys
    rows = keys.list()
    assert len(rows) == 1 and rows[0]["legacy"] and rows[0]["scopes"] == ["lm_proxy"]
    assert rows[0]["created_at"] == "2026-10-01T00:00:00.000Z"
    assert keys.verify(old, "lm_proxy") and keys.verify(old, "v1") is None
    assert h.svc.lm_proxy.has_key()
    assert h.svc.lm_proxy.state()["key"]["set"] is True
    # rotating through the proxy's own route replaces the legacy row's key; the old one stops at once
    out = await h.svc.lm_proxy.rotate_key()
    assert out["key"].startswith("lmp_") and out["key"] != old
    assert keys.verify(old, "lm_proxy") is None and keys.verify(out["key"], "lm_proxy")
    assert len(keys.list()) == 1
    # revoking the row on the card leaves the proxy with no key unless another exists
    keys.revoke(rows[0]["id"])
    assert not h.svc.lm_proxy.has_key() and h.svc.lm_proxy.state()["key"]["set"] is False
    _, new = keys.create("Open WebUI", ["lm_proxy"])
    assert h.svc.lm_proxy.has_key() and keys.verify(new, "lm_proxy")


async def test_proxy_ring_and_logs_hold_no_key(tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    proxy, keys, _ = _proxy_with_keys(tmp_path)
    item, key = keys.create("Home Assistant", ["lm_proxy"])
    assert await _call(proxy, key) == 200 and await _call(proxy, "lmp_bad-" + "q" * 30) == 401
    ring = json.dumps(proxy.recent())
    text = "\n".join(r.getMessage() for r in caplog.records if r.name.split(".")[0] not in ("httpx", "httpcore"))
    for blob in (ring, text):
        assert key not in blob and key.split("_", 2)[2] not in blob and "wak_" not in blob and "lmp_bad" not in blob


# ---------------------------------------------------------------- review fixes
def test_wak_shaped_legacy_value_falls_through_to_legacy(tmp_path):
    odd = "wak_abcdefgh_" + "Z" * 43                       # an env value that happens to look like a key
    keys, _ = _keys(tmp_path, env=odd)
    assert keys.verify(odd, "v1") and keys.verify(odd, "mcp") is None


def test_two_legacy_rows_sharing_a_hash_pick_the_one_with_the_scope(tmp_path):
    shared = "same-value-for-both"
    for order in (("env", "proxy"), ("proxy", "env")):
        keys, _ = _keys(tmp_path / "-".join(order), env="")
        for which in order:
            if which == "env":
                keys.upsert_legacy(ak.ENV_PREFIX, ak.ENV_NAME, ["v1"], hash_key(shared), "2026-01-01T00:00:00.000Z")
            else:
                keys.upsert_legacy(ak.PROXY_PREFIX, ak.PROXY_NAME, ["lm_proxy"], hash_key(shared),
                                   "2026-01-01T00:00:00.000Z")
        assert keys.verify(shared, "v1") and keys.verify(shared, "lm_proxy") and keys.verify(shared, "mcp") is None


def test_scope_for_path_trailing_slashes():
    from whisper_app.auth import scope_for_path
    assert scope_for_path("/openai/v1/") == "v1" and scope_for_path("/openai/v1/audio/speech") == "v1"
    assert scope_for_path("/v1/") == "v1" and scope_for_path("/mcp/") == "mcp" and scope_for_path("/mcp") == "mcp"
    assert scope_for_path("/api/jobs", "POST") == "upload" and scope_for_path("/api/jobs") is None
    assert scope_for_path("/api/jobs/x", "POST") is None and scope_for_path("/mcpx") is None and scope_for_path("/openai/v1x") is None and scope_for_path("/api/keys") is None


async def test_trailing_slash_paths_are_gated(gate):
    h, lan, loop = gate
    keys = h.svc.api_keys
    keys.set_required("v1", True)
    keys.set_required("mcp", True)
    assert (await lan.post("/openai/v1/audio/speech", json=BODY)).status_code == 401
    assert (await lan.post("/mcp/", json={})).status_code == 401
    _, mcp_key = keys.create("a", ["mcp"])
    _, v1_key = keys.create("b", ["v1"])
    assert (await lan.post("/mcp/", json={}, headers={"authorization": f"Bearer {v1_key}"})).status_code == 401
    h.svc.auth.note_success("192.168.1.50")                  # three refusals are the lockout limit in this fixture
    assert (await lan.post("/mcp/", json={}, headers={"authorization": f"Bearer {mcp_key}"})).status_code != 401
    assert (await lan.post("/openai/v1/audio/speech", json=BODY,
                           headers={"authorization": f"Bearer {v1_key}"})).status_code == 404


async def test_open_gate_counts_legacy_keys_too(settings, make_harness):
    settings.api_key = "env-key-1"
    h = await make_harness()
    h.svc.api_keys.set_required("v1", False)               # gate open: the env value is still counted
    async with _lan(h.app) as lan:
        assert await post(lan, "env-key-1") == 404
    assert h.svc.api_keys.list()[0]["uses_24h"] == 1


def test_purge_then_flush_leaves_no_orphan_usage(tmp_path):
    keys, db = _keys(tmp_path)
    item, key = keys.create("a", ["v1"])
    keys.verify(key, "v1")
    keys.revoke(item["id"])
    with keys._lock:                                        # a flush took its snapshot before the purge ran
        snapshot = (keys._pending, keys._last)
        keys._pending, keys._last = {}, {}
    keys.purge(item["id"])
    keys._pending, keys._last = snapshot
    keys.flush()
    assert db.one("SELECT COUNT(*) AS n FROM api_key_usage")["n"] == 0


def test_flush_after_rotate_does_not_write_a_stale_last_used(tmp_path):
    keys, db = _keys(tmp_path)
    item, key = keys.create("a", ["v1"])
    keys.verify(key, "v1")
    with keys._lock:                                        # the flush's snapshot, taken before the rotate
        snapshot = (keys._pending, keys._last)
        keys._pending, keys._last = {}, {}
    import time
    time.sleep(0.01)
    keys.rotate(item["id"])
    keys._pending, keys._last = snapshot
    keys.flush()
    assert db.one("SELECT last_used_at FROM api_keys WHERE id=?", (item["id"],))["last_used_at"] is None


async def test_oversized_body_is_refused_before_reading(gate):
    h, lan, loop = gate
    r = await lan.post("/api/keys", content=b'{"name":"' + b"x" * 20000 + b'"}',
                       headers={"content-type": "application/json"})
    assert r.status_code == 413 and r.json()["code"] == "body_too_large"
    async def chunks():
        for part in (b'{"name":"', b"x" * 20000, b'"}'):
            yield part

    r = await lan.post("/api/keys", content=chunks(),                                        # chunked, no length
                       headers={"content-type": "application/json"})
    assert r.status_code == 413


async def test_no_password_means_keys_do_not_protect_the_api(gate):
    """Owner decision (accepted): with no console password /api is open, so a LAN host can create keys and switch the
    requirement off. Keys protect the API only together with a password. Pinned so it stays a decision."""
    h, lan, loop = gate
    h.svc.api_keys.set_required("v1", True)
    assert (await lan.post("/api/keys", json={"name": "x", "scopes": ["v1"]})).status_code == 201
    assert (await lan.put("/api/keys/require", json={"v1": False})).status_code == 200
    assert await post(lan) == 404


async def test_env_key_and_password_both_set_trusts_loopback(settings, make_harness):
    settings.api_key = "env-key-1"
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    async with _loop(h.app) as loop, _lan(h.app) as lan:
        assert await post(loop) == 404 and await post(lan) == 401


# ---------------------------------------------------------------- item 6: paired keys, info(), self-unpair
def test_paired_column_is_an_idempotent_migration(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    old = sqlite3.connect(path)                                  # a DB from before item 6: no `paired` column
    old.executescript("""CREATE TABLE api_keys (id TEXT PRIMARY KEY, name TEXT NOT NULL, prefix TEXT NOT NULL UNIQUE,
        key_hash TEXT NOT NULL, scopes TEXT NOT NULL, created_at TEXT NOT NULL, last_used_at TEXT, revoked_at TEXT,
        legacy INTEGER NOT NULL DEFAULT 0);
        INSERT INTO api_keys(id, name, prefix, key_hash, scopes, created_at) VALUES('k1','Old','wak_oldoldol','h','v1','2026-11-01T00:00:00Z');""")
    old.commit()
    old.close()
    for _ in range(2):                                           # opening it twice never fails
        db = Database(path)
        cols = [r["name"] for r in db.all("PRAGMA table_info(api_keys)")]
        assert cols.count("paired") == 1
    keys = ApiKeys(db)
    assert keys.list()[0]["paired"] is None                      # the old row reads as "not paired"


def test_create_with_paired_and_the_listing(tmp_path):
    keys, db = _keys(tmp_path)
    plain, _ = keys.create("by hand", ["v1"])
    paired, secret = keys.create("Whisper Dictate — Studio Mac", ["v1"], paired={"device": "Studio Mac", "client": "mac/0.2.0"})
    assert plain["paired"] is None and paired["paired"] == {"device": "Studio Mac", "client": "mac/0.2.0"}
    by_id = {k["id"]: k["paired"] for k in keys.list()}        # same-second rows have no defined order
    assert by_id == {plain["id"]: None, paired["id"]: {"device": "Studio Mac", "client": "mac/0.2.0"}}
    raw = db.one("SELECT paired FROM api_keys WHERE id=?", (paired["id"],))["paired"]
    assert secret not in raw and json.loads(raw)["device"] == "Studio Mac"
    db.execute("UPDATE api_keys SET paired='not json' WHERE id=?", (paired["id"],))
    assert keys.get(paired["id"])["paired"] is None              # a damaged value never breaks the listing


def test_info_is_memory_only_and_never_has_the_hash(tmp_path):
    keys, _ = _keys(tmp_path, env="legacy-env-key-123")
    item, _ = keys.create("Hermes", ["v1"])
    info = keys.info(item["id"])
    assert info == {"id": item["id"], "name": "Hermes", "prefix": item["prefix"], "legacy": False}
    assert keys.info("nope") is None and keys.info(None) is None
    legacy = next(k for k in keys.list() if k["legacy"])
    assert keys.info(legacy["id"])["legacy"] is True
    keys.revoke(item["id"])
    assert keys.info(item["id"]) is None                         # a revoked key is no longer "calling"


def test_unpair_revokes_a_device_key_and_refuses_the_rest(tmp_path):
    keys, _ = _keys(tmp_path, env="legacy-env-key-123")
    item, key = keys.create("dev", ["v1"])
    assert keys.unpair(item["id"])["revoked_at"] and keys.verify(key, "v1") is None
    for bad in (None, "", "missing", next(k["id"] for k in keys.list() if k["legacy"]), item["id"]):
        with pytest.raises(ApiKeyError) as e:
            keys.unpair(bad)
        assert e.value.status == 409 and e.value.code == "not_a_key"


async def test_api_keys_routes_carry_paired(h):
    created = (await h.client.post("/api/keys", json={"name": "by hand", "scopes": ["v1"]})).json()
    assert created["item"]["paired"] is None
    h.svc.api_keys.create("Whisper Dictate — Mac", ["v1"], paired={"device": "Mac", "client": "mac/0.2.0"})
    rows = (await h.client.get("/api/keys")).json()["keys"]
    assert {r["name"]: r["paired"] for r in rows} == {"by hand": None, "Whisper Dictate — Mac": {"device": "Mac", "client": "mac/0.2.0"}}
    renamed = (await h.client.patch(f"/api/keys/{next(r['id'] for r in rows if r['paired'])}", json={"name": "Renamed"})).json()
    assert renamed["paired"] == {"device": "Mac", "client": "mac/0.2.0"}                   # a rename keeps the mark
