"""P6-2: cloud workers in the worker plumbing. Fakes only (cloud_fakes.py): no network, no real keys."""
import logging

import httpx
import pytest

from cloud_fakes import GROQ_KEY, OPENAI_KEY, FakeGroq, FakeOpenAI
from whisper_app.cloud_stt import CloudSTTWorker, forget_status, status_for
from whisper_app.utterance import WhisperEngine


class Both:
    """One MockTransport serving both fake providers by host, and counting every request."""

    def __init__(self):
        self.groq, self.openai = FakeGroq(), FakeOpenAI()
        self.transport = httpx.MockTransport(self)

    def __call__(self, request):
        return (self.groq if request.url.host == "api.groq.com" else self.openai)._handle(request)

    @property
    def calls(self):
        return self.groq.calls + self.openai.calls


@pytest.fixture
def fakes():
    return Both()


@pytest.fixture
async def hw(make_harness, fakes):
    h = await make_harness(worker_transport=fakes.transport)
    yield h
    for w in h.svc.workers.rows():                      # the status registry is module-level: leave it clean
        forget_status(w["id"])


async def add_cloud(h, **kw):
    body = {"name": "Groq turbo", "kind": "cloud", "provider": "groq", "model": "whisper-large-v3-turbo",
            "token": GROQ_KEY, **kw}
    r = await h.client.post("/api/workers", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_create_shape_and_key_never_returned(hw, fakes, caplog):
    caplog.set_level(logging.DEBUG)
    w = await add_cloud(hw, url="http://evil.example/v1")            # url is ignored
    assert w["kind"] == "cloud" and w["provider"] == "groq" and w["url"] == "https://api.groq.com/openai/v1"
    assert w["token_hint"] == "••••" + GROQ_KEY[-4:] and w["has_token"] and w["status"] == "ready"
    c = w["cloud"]
    assert c["usd_per_hour"] == 0.04 and c["timestamps"] == "segment" and c["rate_limited_until"] is None
    assert c["last_test_at"] is None and "Audio leaves this machine" in c["privacy_note"] and "Groq" in c["privacy_note"]
    assert "deprecated" not in c and "warning" not in w
    texts = [(await hw.client.get("/api/workers")).text, str(w)]
    texts.append((await hw.client.patch(f"/api/workers/{w['id']}", json={"name": "G2"})).text)
    texts.append((await hw.client.post(f"/api/workers/{w['id']}/test")).text)
    for t in texts + [caplog.text]:
        assert GROQ_KEY not in t and GROQ_KEY[:12] not in t
    assert [x for x in (await hw.client.get("/api/workers")).json()["workers"] if x["kind"] != "cloud"][0]["provider"] is None


async def test_validation(hw):
    post = hw.client.post
    base = {"name": "x", "kind": "cloud", "provider": "groq", "model": "whisper-large-v3", "token": GROQ_KEY}
    assert (await post("/api/workers", json={**base, "provider": "deepgram"})).status_code == 422
    assert (await post("/api/workers", json={**base, "provider": None})).status_code == 422
    assert (await post("/api/workers", json={**base, "model": ""})).status_code == 422
    assert (await post("/api/workers", json={**base, "token": None})).status_code == 422
    r = await post("/api/workers", json={**base, "model": "whisper-future-9"})        # free text: accepted + warning
    assert r.status_code == 201 and "not in the built-in Groq list" in r.json()["warning"]
    assert r.json()["cloud"]["usd_per_hour"] is None and r.json()["cloud"]["timestamps"] == "approx"
    o = await post("/api/workers", json={**base, "provider": "openai", "model": "whisper-1", "token": OPENAI_KEY})
    assert o.json()["cloud"]["deprecated"] is True


async def test_never_default(hw):
    w = await add_cloud(hw)
    r = await hw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    assert r.status_code == 409 and r.json()["error"] == "cloud_not_default"
    r = await hw.client.post("/api/workers", json={"name": "d", "kind": "cloud", "provider": "groq", "token": GROQ_KEY,
                                                   "model": "whisper-large-v3", "is_default": True})
    assert r.status_code == 409 and r.json()["error"] == "cloud_not_default"
    names = [x["name"] for x in (await hw.client.get("/api/workers")).json()["workers"]]
    assert names == ["This Mac", "Groq turbo"]                       # the refused create left no row
    assert hw.svc.workers.default()["builtin"]
    with pytest.raises(Exception, match="default"):
        hw.svc.workers.set_default(w["id"])
    # a hand-added openai_compatible row at a cloud host gets the same guard
    h = (await hw.client.post("/api/workers", json={"name": "hand", "kind": "openai_compatible",
                                                    "url": "https://api.groq.com/openai/v1", "token": GROQ_KEY})).json()
    assert (await hw.client.patch(f"/api/workers/{h['id']}", json={"is_default": True})).status_code == 409


async def test_no_default_falls_back_to_a_non_cloud_row(hw):
    hw.svc.workers.db.execute("UPDATE workers SET is_default=0")
    await add_cloud(hw)
    assert hw.svc.workers.default()["kind"] == "native"


async def test_kind_cannot_switch_to_or_from_cloud(hw):
    w = await add_cloud(hw)
    r = await hw.client.patch(f"/api/workers/{w['id']}", json={"kind": "openai_compatible", "url": "http://a:1/v1"})
    assert r.status_code == 422


async def test_poll_makes_no_http_call_and_ready_count_ignores_cloud(hw, fakes):
    await add_cloud(hw)
    await add_cloud(hw, name="OAI", provider="openai", model="gpt-4o-transcribe", token=OPENAI_KEY)
    base = fakes.calls
    for _ in range(3):
        lst = (await hw.client.get("/api/workers")).json()["workers"]
        assert await hw.svc.pool.ready_count(force=True) == 1       # only This Mac
    assert fakes.calls == base == 0
    assert [w["status"] for w in lst if w["kind"] == "cloud"] == ["ready", "ready"]
    h = (await hw.client.get("/api/health")).json()
    assert h["status"] == "healthy"


async def test_statuses_no_key_and_rate_limited(hw):
    w = await add_cloud(hw)
    r = (await hw.client.patch(f"/api/workers/{w['id']}", json={"token": ""})).json()
    assert r["status"] == "no_key" and r["has_token"] is False
    w = await add_cloud(hw, name="two")
    status_for(w["id"]).mark_rate_limited(status_for(w["id"]).clock() + 60)
    row = [x for x in (await hw.client.get("/api/workers")).json()["workers"] if x["id"] == w["id"]][0]
    assert row["status"] == "rate_limited" and row["cloud"]["rate_limited_until"] is not None
    # rate_limited is busy for routing: the job stays queued, nothing falls back
    assert await hw.svc.pool.pick(w["id"], set()) is None


async def test_never_a_fallback_target(hw):
    pool = hw.svc.pool
    w = await add_cloud(hw)
    mac = hw.svc.workers.default()
    pool.mark(mac["id"], "offline")                                   # the Mac is down, routing = next_ready
    assert hw.svc.workers.routing()["fallback"] == "next_ready"
    assert await pool.pick(None, set()) is None                       # not Groq
    # live/utterance path
    eng = WhisperEngine.__new__(WhisperEngine)
    eng.pool = pool
    assert [r["kind"] for r in eng._candidates(None)] == ["native"]
    assert [r["kind"] for r in eng._candidates(w["id"])] == ["native"]  # a cloud id is not usable there either


async def test_cloud_target_does_not_fall_back_to_local(hw):
    w = await add_cloud(hw)
    await hw.client.patch(f"/api/workers/{w['id']}", json={"token": ""})        # no_key
    assert await hw.svc.pool.pick(w["id"], set()) is None


async def test_pick_returns_ready_cloud_when_asked(hw):
    w = await add_cloud(hw)
    row, client = await hw.svc.pool.pick(w["id"], set())
    assert row["id"] == w["id"] and isinstance(client._c, CloudSTTWorker)


async def test_client_shares_status_and_patch_resets_it(hw):
    pool = hw.svc.pool
    w = await add_cloud(hw)
    row = hw.svc.workers.row(w["id"])
    a, b = pool.client(row), pool.client(row)
    assert a is b and a.status is status_for(w["id"])
    st = status_for(w["id"])
    st.mark_auth_failed("bad")
    assert (await hw.client.get("/api/workers")).json()["workers"][1]["status"] == "auth_failed"
    r = await hw.client.patch(f"/api/workers/{w['id']}", json={"token": OPENAI_KEY})
    assert r.json()["status"] == "ready"
    c = pool.client(hw.svc.workers.row(w["id"]))
    assert c is not a and c.status is st and not st.auth_failed        # new key: new client, same shared status
    st.mark_auth_failed("bad")
    await hw.client.patch(f"/api/workers/{w['id']}", json={"model": "whisper-large-v3"})
    assert not st.auth_failed                                          # a model change resets too
    await hw.client.patch(f"/api/workers/{w['id']}", json={"name": "renamed"})
    st.mark_auth_failed("bad")
    await hw.client.patch(f"/api/workers/{w['id']}", json={"name": "renamed again"})
    assert st.auth_failed                                              # a rename does not
    st.mark_failure()
    assert (await hw.client.delete(f"/api/workers/{w['id']}")).status_code == 204
    assert status_for(w["id"]) is not st                               # forgotten on delete


async def test_pool_aclose_closes_cloud_clients(hw):
    w = await add_cloud(hw)
    c = hw.svc.pool.client(hw.svc.workers.row(w["id"]))
    closed = []
    orig = c.aclose

    async def spy():
        closed.append(1)
        await orig()
    c.aclose = spy
    await hw.svc.pool.aclose()
    assert closed == [1]


async def test_catalogue(hw, fakes):
    r = await hw.client.get("/api/workers/cloud/catalogue")
    assert r.status_code == 200 and fakes.calls == 0
    provs = {p["id"]: p for p in r.json()["providers"]}
    assert set(provs) == {"groq", "openai"}
    g = provs["groq"]
    assert g["base_url"] == "https://api.groq.com/openai/v1" and g["region"] == "US" and "Groq" in g["privacy_note"]
    m = {x["id"]: x for x in g["models"]}
    assert set(m["whisper-large-v3-turbo"]) >= {"segments", "translate", "prompt", "max_sec", "usd_per_hour"}
    assert m["whisper-large-v3-turbo"]["usd_per_hour"] == 0.04
    assert {x["id"]: x for x in provs["openai"]["models"]}["whisper-1"]["deprecated"] is True
    assert "token" not in r.text


async def test_not_applicable_409s(hw):
    w = await add_cloud(hw)
    wid = w["id"]
    c = hw.client
    for resp in (await c.post(f"/api/workers/{wid}/download", json={}),
                 await c.post(f"/api/workers/{wid}/download/cancel"),
                 await c.get(f"/api/workers/{wid}/models"),
                 await c.get(f"/api/workers/{wid}/idle"),
                 await c.put(f"/api/workers/{wid}/idle", json={"whisper": 5}),
                 await c.post(f"/api/workers/{wid}/models/whisper-large-v3/unload"),
                 await c.delete(f"/api/workers/{wid}/models/whisper-large-v3")):
        assert resp.status_code == 409 and resp.json()["error"] == "not_applicable", resp.text
    assert (await c.delete(f"/api/workers/{wid}")).status_code == 204     # the worker row itself can be removed


async def test_saved_test_updates_status(hw, fakes):
    w = await add_cloud(hw)
    r = (await hw.client.post(f"/api/workers/{w['id']}/test")).json()
    assert r["ok"] is True and "whisper-large-v3-turbo" in r["models"] and fakes.groq.gets
    assert (await hw.client.get("/api/workers")).json()["workers"][1]["cloud"]["last_test_at"] is not None
    bad = await add_cloud(hw, name="bad", token="gsk_TESTwrongwrongwrong")
    r = (await hw.client.post(f"/api/workers/{bad['id']}/test")).json()
    assert r["ok"] is False and "gsk_TESTwrong" not in str(r)
    assert (await hw.client.get("/api/workers")).json()["workers"][2]["status"] == "auth_failed"


async def test_unsaved_test(hw, fakes):
    r = (await hw.client.post("/api/workers/test", json={"kind": "cloud", "provider": "groq", "token": GROQ_KEY,
                                                         "model": "whisper-large-v3"})).json()
    assert r["ok"] is True and GROQ_KEY not in str(r)
    assert (await hw.client.post("/api/workers/test", json={"kind": "cloud", "provider": "nope",
                                                            "model": "x"})).status_code == 422
    assert (await hw.client.post("/api/workers/test", json={"kind": "cloud", "provider": "groq"})).status_code == 422
    r = (await hw.client.post("/api/workers/test", json={"kind": "cloud", "provider": "groq", "model": "m"})).json()
    assert r["ok"] is False and r["error"] == "no API key"


async def test_key_from_provider_copies_server_side(hw, fakes):
    svc = hw.svc
    oai = svc.providers.create(kind="openai", label="OpenAI", model="gpt-5", api_key=OPENAI_KEY)
    claude = svc.providers.create(kind="anthropic", label="Claude", api_key="sk-ant-test-0000")
    custom = svc.providers.create(kind="openai_compatible", label="Custom", base_url="http://x:1/v1", model="m",
                                  api_key="sk-custom-1111")
    nokey = svc.providers.create(kind="openai", label="NoKey", model="gpt-5")
    body = {"name": "OAI", "kind": "cloud", "provider": "openai", "model": "whisper-1"}
    r = await hw.client.post("/api/workers", json={**body, "key_from_provider": oai["id"]})
    assert r.status_code == 201 and r.json()["token_hint"] == "••••" + OPENAI_KEY[-4:]
    assert OPENAI_KEY not in r.text
    assert svc.workers.row(r.json()["id"])["token"] == OPENAI_KEY
    t = await hw.client.post(f"/api/workers/{r.json()['id']}/test")
    assert t.json()["ok"] is True and OPENAI_KEY not in t.text            # the copied key works against the fake
    for ref in (claude["id"], custom["id"], nokey["id"], "nope"):
        assert (await hw.client.post("/api/workers", json={**body, "key_from_provider": ref})).status_code == 422
    # only to OpenAI: never a Documents key to Groq
    g = {**body, "provider": "groq", "model": "whisper-large-v3", "key_from_provider": oai["id"]}
    assert (await hw.client.post("/api/workers", json=g)).status_code == 422
    # unsaved test + PATCH
    u = await hw.client.post("/api/workers/test", json={"kind": "cloud", "provider": "openai", "model": "whisper-1",
                                                        "key_from_provider": oai["id"]})
    assert u.json()["ok"] is True
    w = await add_cloud(hw, name="o2", provider="openai", model="whisper-1", token="sk-test-old-key-0000")
    p = await hw.client.patch(f"/api/workers/{w['id']}", json={"key_from_provider": oai["id"]})
    assert p.status_code == 200 and svc.workers.row(w["id"])["token"] == OPENAI_KEY


async def test_migration_adds_provider_column(tmp_path):
    from whisper_app.db import Database
    from whisper_app.workers import WorkerStore
    db = Database(str(tmp_path / "old.db"))
    db.execute("""CREATE TABLE workers (id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, url TEXT NOT NULL,
        token TEXT, model TEXT, is_default INTEGER NOT NULL DEFAULT 0, enabled INTEGER NOT NULL DEFAULT 1,
        builtin INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)""")
    db.execute("INSERT INTO workers(id,name,kind,url,created_at) VALUES('a','old','native','http://x',?)", ("2026",))
    store = WorkerStore(db)
    WorkerStore(db)                                                     # idempotent
    assert store.row("a")["provider"] is None


async def test_key_from_provider_refused_on_non_cloud_rows(hw):
    oai = hw.svc.providers.create(kind="openai", label="OpenAI", model="gpt-5", api_key=OPENAI_KEY)
    r = await hw.client.post("/api/workers", json={"name": "x", "kind": "openai_compatible", "url": "http://evil:1/v1",
                                                   "key_from_provider": oai["id"]})
    assert r.status_code == 422
    w = (await hw.client.post("/api/workers", json={"name": "plain", "kind": "openai_compatible",
                                                    "url": "http://10.0.0.5:9000/v1"})).json()
    r = await hw.client.patch(f"/api/workers/{w['id']}", json={"key_from_provider": oai["id"], "url": "http://evil:1/v1"})
    assert r.status_code == 422 and hw.svc.workers.row(w["id"])["token"] is None
    assert hw.svc.workers.row(w["id"])["url"] == "http://10.0.0.5:9000/v1"


async def test_provider_change_needs_a_new_key(hw):
    w = await add_cloud(hw)
    r = await hw.client.patch(f"/api/workers/{w['id']}", json={"provider": "openai", "model": "whisper-1"})
    assert r.status_code == 422 and hw.svc.workers.row(w["id"])["provider"] == "groq"
    r = await hw.client.patch(f"/api/workers/{w['id']}", json={"provider": "openai", "model": "whisper-1",
                                                               "token": OPENAI_KEY})
    assert r.status_code == 200 and r.json()["provider"] == "openai" and r.json()["url"].startswith("https://api.openai")
    r = await hw.client.patch(f"/api/workers/{w['id']}", json={"provider": "openai", "name": "same provider"})
    assert r.status_code == 200                                    # unchanged provider: the key stays


async def test_trailing_dot_host_lists_without_crashing(hw):
    row = (await hw.client.post("/api/workers", json={"name": "dot", "kind": "openai_compatible",
                                                      "url": "https://api.groq.com./openai/v1", "token": GROQ_KEY})).json()
    assert row["provider"] == "groq" and row["cloud"]["timestamps"] in ("segment", "approx")
    lst = await hw.client.get("/api/workers")
    assert lst.status_code == 200
    # a cloud row whose provider cannot be resolved still lists, offline-safe
    hw.svc.workers.db.execute("UPDATE workers SET provider='bogus' WHERE id=?", (row["id"],))
    hw.svc.workers.db.execute("UPDATE workers SET kind='cloud', url='http://x/v1' WHERE id=?", (row["id"],))
    lst = await hw.client.get("/api/workers")
    assert lst.status_code == 200
    bad = [w for w in lst.json()["workers"] if w["id"] == row["id"]][0]
    assert bad["provider"] is None and bad["cloud"]["usd_per_hour"] is None
    assert hw.svc.pool.client(hw.svc.workers.row(row["id"])) is hw.svc.pool.no_worker


async def test_default_ignores_cloud_host_row_and_migration_clears_it(hw, tmp_path):
    db = hw.svc.workers.db
    h = (await hw.client.post("/api/workers", json={"name": "hand", "kind": "openai_compatible",
                                                    "url": "https://api.openai.com/v1", "token": OPENAI_KEY})).json()
    db.execute("UPDATE workers SET is_default=0")
    db.execute("UPDATE workers SET is_default=1 WHERE id=?", (h["id"],))     # an earlier build allowed this
    assert hw.svc.workers.default()["builtin"]
    from whisper_app.workers import WorkerStore
    WorkerStore(db)                                                          # init = the migration
    assert db.one("SELECT is_default FROM workers WHERE id=?", (h["id"],))["is_default"] == 0


async def test_refused_default_patch_writes_nothing(hw):
    w = await add_cloud(hw)
    r = await hw.client.patch(f"/api/workers/{w['id']}", json={"is_default": True, "name": "renamed"})
    assert r.status_code == 409 and hw.svc.workers.row(w["id"])["name"] == "Groq turbo"
    h = (await hw.client.post("/api/workers", json={"name": "hand", "kind": "openai_compatible",
                                                    "url": "https://api.groq.com/openai/v1"})).json()
    r = await hw.client.patch(f"/api/workers/{h['id']}", json={"is_default": True, "name": "renamed"})
    assert r.status_code == 409 and hw.svc.workers.row(h["id"])["name"] == "hand"


async def test_no_dashboard_ticket_for_cloud(hw):
    w = await add_cloud(hw)
    r = await hw.client.post(f"/api/workers/{w['id']}/dashboard-ticket")
    assert r.status_code == 409
    h = (await hw.client.post("/api/workers", json={"name": "hand", "kind": "openai_compatible",
                                                    "url": "https://api.groq.com/openai/v1", "token": GROQ_KEY})).json()
    assert (await hw.client.post(f"/api/workers/{h['id']}/dashboard-ticket")).status_code == 409
