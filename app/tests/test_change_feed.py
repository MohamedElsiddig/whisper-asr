"""#69 live screen updates (S1 + S2): `change` and `hello` on /api/events.

The feed is told by the database's commit hook and by a few runtime sources; these tests read the real SSE
stream through ASGI (httpx's transport buffers a whole response, so the app is driven directly)."""
import asyncio
import json
import os

import pytest

from test_voice_models import Hub, fake_model, wait_done
from whisper_app import events
from whisper_app.db import Database
from whisper_app.events import Broker, ChangeFeed, topic_for_setting
from whisper_app.voice_models import VoiceDownloader

WAIT = 1.5      # longer than the 250 ms coalesce
QUIET = 0.5     # how long "nothing arrives" is watched for


class Sse:
    """One console's /api/events stream, read straight from the ASGI app."""

    def __init__(self, app, headers=None):
        self.app, self.raw, self.events, self._consumed = app, "", [], ""
        self.disconnect = asyncio.Event()
        self.headers = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        self.task: asyncio.Task | None = None

    async def __aenter__(self):
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
                 "path": "/api/events", "raw_path": b"/api/events", "query_string": b"", "root_path": "",
                 "scheme": "http", "headers": self.headers, "client": ("127.0.0.1", 50000),
                 "server": ("127.0.0.1", 9000)}

        async def receive():
            await self.disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(msg):
            if msg["type"] == "http.response.body":
                self.raw += msg.get("body", b"").decode()
                while "\n\n" in self.raw:
                    block, rest = self.raw.split("\n\n", 1)
                    self._parse(block)
                    self._consumed += block + "\n\n"
                    self.raw = rest

        self.task = asyncio.create_task(self.app(scope, receive, send))
        await self.until(lambda: self.named("hello"))
        return self

    async def __aexit__(self, *exc):
        self.disconnect.set()
        if not self.task.done():
            self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)

    def _parse(self, block: str) -> None:
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = line[6:]
        if name:
            self.events.append((name, json.loads(data) if data else None))

    @property
    def everything(self) -> str:
        return self._consumed + self.raw

    def named(self, name: str) -> list[dict]:
        return [d for n, d in self.events if n == name]

    def changes(self, topic: str | None = None) -> list[dict]:
        return [d for d in self.named("change") if topic is None or d["topic"] == topic]

    async def until(self, pred, timeout: float = WAIT):
        deadline = asyncio.get_running_loop().time() + timeout
        while not pred():
            assert asyncio.get_running_loop().time() < deadline, f"timed out; got {self.events}"
            await asyncio.sleep(0.02)

    async def quiet(self, topic: str | None = None, seconds: float = QUIET) -> list[dict]:
        before = len(self.changes(topic))
        await asyncio.sleep(seconds)
        return self.changes(topic)[before:]


@pytest.fixture
async def h(make_harness):
    """The usual harness, settled: Smart GPU sharing writes its policy once on the first read of a fresh database
    (a real, once-only change); read it here so no test sees that write as noise."""
    harness = await make_harness()
    harness.svc.gpu_share.policy()
    await asyncio.sleep(0.4)
    return harness


# ---------------------------------------------------------------- what is a topic
@pytest.mark.parametrize("key,topic", [
    ("gpu_share_policy", "gpu_share"), ("lm_proxy_enabled", "lm_proxy"), ("text_model_source", "textmodel"), ("text_model_thinking", "textmodel"),
    ("builtin_model", "textmodel"), ("lmstudio_token", "textmodel"), ("unload_whisper", "textmodel"),
    ("worker_fallback", "workers"), ("wyoming_ar_switch", "wyoming"), ("access_password", "auth"),
    ("default_language", "settings"), ("filler_filter", "settings"), ("search_semantic", "settings"),
    ("worker_ever_seen", None), ("worker_restarts", None), ("providers_seeded", None),
    ("host_applied_actions", None), ("wyoming_network_pending", None), ("gpu_share_footprints", None)])
def test_setting_topic_mapping(key, topic):
    assert topic_for_setting(key) == topic


async def test_set_setting_emits_with_the_key(h):
    async with Sse(h.app) as sse:
        hello = sse.named("hello")[0]
        h.svc.db.set_setting("default_language", "ar")
        await sse.until(lambda: sse.changes("settings"))
        ev = sse.changes("settings")[0]
        assert ev["keys"] == ["default_language"] and ev["boot"] == hello["boot"]
        assert ev["v"] == hello["versions"]["settings"] + 1 and ev["origin"] is None
        h.svc.db.set_setting("default_language", "ar")        # the same value again: nothing changed
        assert await sse.quiet("settings") == []


async def test_prefix_topics_and_table_topics_arrive(h):
    async with Sse(h.app) as sse:
        h.svc.db.set_setting("gpu_share_policy", "always")
        h.svc.db.set_setting("lm_proxy_allow_mcp", True)
        h.svc.db.set_setting("text_model_name", "x")
        h.svc.db.set_setting("worker_fallback", "wait")
        await sse.until(lambda: {c["topic"] for c in sse.named("change")} >= {"gpu_share", "lm_proxy", "textmodel",
                                                                              "workers"})
        r = await h.client.post("/api/vocabulary", json={"term": "Nawaf"})
        assert r.status_code in (200, 201)
        await sse.until(lambda: sse.changes("vocabulary"))
        # the owner's own provider row and prompts too
        await h.client.put("/api/prompts/srs", json={"text": "my prompt"})
        await sse.until(lambda: sse.changes("prompts"))


async def test_quiet_keys_and_job_writes_emit_nothing(h, wav):
    async with Sse(h.app) as sse:
        for key in ("worker_ever_seen", "worker_restarts", "providers_seeded", "gpu_share_footprints",
                    "wyoming_network_pending", "host_applied_actions"):
            h.svc.db.set_setting(key, [key, "changed"])
        h.svc.db.execute("INSERT INTO metrics(ts, active_mem_bytes, peak_mem_bytes, model_loaded) VALUES('t',1,2,1)")
        job = await h.upload(wav)
        await h.wait_status(job["id"])
        # the worker loading its model for the job is a real change (a later probe says so); nothing else is
        assert {c["topic"] for c in await sse.quiet()} <= {"workers", "models", "notes"}
        assert any(n.startswith("job") for n, _ in sse.events)       # jobs keep their own events


async def test_50_vocabulary_inserts_make_one_event(h):
    async with Sse(h.app) as sse:
        for i in range(50):
            h.svc.db.execute("INSERT INTO vocabulary(id, term, term_key) VALUES(?,?,?)", (f"v{i}", f"term{i}",
                                                                                          f"term{i}"))
        await sse.until(lambda: sse.changes("vocabulary"))
        await asyncio.sleep(QUIET)
        assert len(sse.changes("vocabulary")) == 1
        h.svc.db.executemany("INSERT INTO vocabulary(id, term, term_key) VALUES(?,?,?)",
                             [(f"w{i}", f"word{i}", f"word{i}") for i in range(50)])
        await sse.until(lambda: len(sse.changes("vocabulary")) == 2)
        await asyncio.sleep(QUIET)
        assert len(sse.changes("vocabulary")) == 2


async def test_a_bump_from_a_thread_is_delivered(h):
    async with Sse(h.app) as sse:
        await asyncio.to_thread(h.svc.db.set_setting, "default_language", "en")
        await sse.until(lambda: sse.changes("settings"))
        await asyncio.to_thread(h.svc.changes.bump, "voices")
        await sse.until(lambda: sse.changes("voices"))


async def test_a_rollback_emits_nothing(h):
    async with Sse(h.app) as sse:
        with pytest.raises(Exception):
            h.svc.db.transaction([("INSERT INTO vocabulary(id, term, term_key) VALUES('r1','a','a')", ()),
                                  ("INSERT INTO no_such_table VALUES(1)", ())])
        with pytest.raises(Exception):
            h.svc.db.executemany("INSERT INTO vocabulary(id, term, term_key) VALUES(?,?,?)",
                                 [("r2", "b", "b"), ("r2", "c", "c")])      # the second row breaks the key
        assert not h.svc.db.one("SELECT 1 FROM vocabulary WHERE id IN ('r1','r2')")
        assert not h.svc.db.transaction_if("UPDATE vocabulary SET term='z' WHERE id='nope'", (), [
            ("INSERT INTO vocabulary(id, term, term_key) VALUES('r3','d','d')", ())])
        assert await sse.quiet() == []


# ---------------------------------------------------------------- hello
async def test_hello_carries_versions_and_a_restart_gets_a_new_boot(h, make_harness):
    h.svc.db.set_setting("default_language", "ar")
    await asyncio.sleep(0.4)
    async with Sse(h.app) as sse:
        first = sse.named("hello")[0]
        assert set(first["versions"]) == set(events.TOPICS) and first["versions"]["settings"] >= 1
        assert sse.events[0][0] == "hello"
    h2 = await make_harness()               # a restart: same database, a fresh process state
    async with Sse(h2.app) as sse2:
        second = sse2.named("hello")[0]
    assert second["boot"] != first["boot"]


async def test_origin_comes_from_x_client_id(h):
    async with Sse(h.app) as sse:
        r = await h.client.put("/api/settings", json={"default_language": "en"}, headers={"X-Client-Id": "tab-7f3a"})
        assert r.status_code == 200, r.text
        await sse.until(lambda: sse.changes("settings"))
        assert sse.changes("settings")[0]["origin"] == "tab-7f3a"
        await h.client.put("/api/settings", json={"default_language": "ar"}, headers={"X-Client-Id": "bad id!!"})
        await sse.until(lambda: len(sse.changes("settings")) == 2)
        assert sse.changes("settings")[1]["origin"] is None


async def test_two_origins_in_one_window_clear_the_origin():
    feed = ChangeFeed(Broker(), coalesce=0.05)
    q = feed.broker.subscribe()
    feed.attach_loop()
    feed.bump("settings", ["a"], origin="one")
    feed.bump("settings", ["b"], origin="two")
    await asyncio.sleep(0.2)
    msg = q.get_nowait()
    data = json.loads(msg.split("data: ", 1)[1])
    assert data["origin"] is None and data["keys"] == ["a", "b"] and data["v"] == 1


# ---------------------------------------------------------------- password
async def test_a_password_change_sends_auth_and_closes_the_streams(h):
    async with Sse(h.app) as a, Sse(h.app) as b:
        r = await h.client.put("/api/settings", json={"access_password": "correct horse battery"})
        assert r.status_code == 200, r.text
        await a.until(lambda: a.changes("auth"))
        await b.until(lambda: b.changes("auth"))
        assert a.changes("auth")[0]["keys"] == []
        await asyncio.wait_for(asyncio.gather(a.task, b.task), WAIT)       # both streams ended
        assert "correct horse" not in a.everything and "access_password" not in a.everything
    async with Sse(h.app) as c:                                            # loopback is trusted: it reconnects
        r = await h.client.put("/api/settings", json={"access_password_clear": True})
        assert r.status_code == 200
        await c.until(lambda: c.changes("auth"))
        await asyncio.wait_for(c.task, WAIT)


async def test_no_values_or_secret_names_ever_appear(h):
    secret = "SECRET-VALUE-123456"
    async with Sse(h.app) as sse:
        for key in ("lmstudio_token", "lm_proxy_key_hash", "lm_proxy_key_hint", "some_api_key", "provider_secret"):
            h.svc.db.set_setting(key, secret)
        h.svc.db.set_setting("default_language", secret)
        h.svc.db.set_setting("text_model_name", secret)
        await sse.until(lambda: {"settings", "textmodel", "lm_proxy"} <= {c["topic"] for c in sse.named("change")})
        await asyncio.sleep(QUIET)
        text = sse.everything
        assert secret not in text
        for name in ("lmstudio_token", "key_hash", "key_hint", "some_api_key", "provider_secret", "access_password"):   # (the `api_keys` topic name is public)
            assert name not in text
        keys = {k for c in sse.named("change") for k in c["keys"]}
        assert keys == {"default_language", "text_model_name"}
        # a provider's key is a column, never a setting name; the topic carries no row data at all
        await h.client.post("/api/providers", json={"kind": "openai", "label": "x", "api_key": secret,
                                                    "model": "m"})
        await sse.until(lambda: sse.changes("providers"))
        assert secret not in sse.everything


async def test_mcp_and_v1_share_the_same_hook(h, host, wav):
    """MCP and /v1 write through the same Services/db objects, so they need no feed code of their own: what they
    change on a console topic emits, and the job rows they create do not."""
    from mcp import Client
    shutil_dst = host / "Downloads" / "recording.wav"
    shutil_dst.write_bytes(wav.read_bytes())
    assert h.svc.db.on_write is not None and h.app.state.services.changes is h.svc.changes
    async with Sse(h.app) as sse:
        async with Client(h.app.state.mcp) as c:
            r = await c.call_tool("transcribe", {"path": "~/Downloads/recording.wav"})
            assert not r.is_error, r.content
        with open(wav, "rb") as f:
            r = await h.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                    data={"model": "whisper-1"})
        assert r.status_code == 200, r.text
        assert {c["topic"] for c in await sse.quiet()} <= {"workers", "models"}     # job rows say nothing
        h.svc.db.set_setting("vocabulary_on", False)
        await sse.until(lambda: sse.changes("settings"))


# ---------------------------------------------------------------- the SSE stream itself
async def test_stream_order_and_unchanged_health_events(h):
    async with Sse(h.app) as sse:
        names = [n for n, _ in sse.events]
        assert names[:2] == ["hello", "health"]
        assert sse.named("hello")[0]["boot"] == h.svc.changes.boot


async def test_a_full_health_tick_emits_no_change(h):
    async with Sse(h.app) as sse:
        for _ in range(3):
            await h.svc.health.tick()
        await h.svc.pool.ready_count(force=True)
        assert await sse.quiet() == []


# ---------------------------------------------------------------- S2: runtime sources
async def test_probe_diff_one_workers_event_for_a_changed_loaded_model(h, fake_worker):
    default = h.svc.workers.default()
    await h.svc.pool.probe(default, force=True)
    async with Sse(h.app) as sse:
        await h.svc.pool.probe(default, force=True)                  # identical: nothing
        assert await sse.quiet() == []
        fake_worker.calls.append({})                                 # the worker now has a model loaded
        await h.svc.pool.probe(default, force=True)
        await sse.until(lambda: sse.changes("workers"))
        await h.svc.pool.probe(default, force=True)                  # and again: unchanged
        await asyncio.sleep(QUIET)
        assert len(sse.changes("workers")) == 1 and len(sse.changes("models")) == 1
        fake_worker.installed.discard("mlx-community/whisper-large-v3-turbo")      # a model was removed
        await h.svc.pool.probe(default, force=True)
        await sse.until(lambda: len(sse.changes("models")) == 2)


async def test_going_offline_is_a_change_but_latency_is_not(h, fake_worker):
    default = h.svc.workers.default()
    await h.svc.pool.probe(default, force=True)
    async with Sse(h.app) as sse:
        h.svc.pool._probes[default["id"]][1]["latency_ms"] = 999     # measurements never matter
        await h.svc.pool.probe(default, force=True)
        assert await sse.quiet() == []
        fake_worker.online = False
        await h.svc.pool.probe(default, force=True)
        await sse.until(lambda: sse.changes("workers"))


async def test_text_model_download_and_residency_emit_textmodel(h, fake_worker):
    await h.svc.health.refresh()
    async with Sse(h.app) as sse:
        await h.svc.health.refresh()
        assert await sse.quiet("textmodel") == []
        fake_worker.text_download_state = {"status": "running", "model_id": "m", "bytes": 1, "total": 9, "error": None}
        await h.svc.health.refresh()
        await sse.until(lambda: sse.changes("textmodel"))
        fake_worker.text_download_state["bytes"] = 5                 # progress alone is not a change
        await h.svc.health.refresh()
        await sse.quiet("textmodel", 0.4)
        assert len(sse.changes("textmodel")) == 1


async def test_voice_download_done_gives_voices(tmp_path):
    feed = ChangeFeed(Broker(), coalesce=0.05)
    feed.attach_loop()
    q = feed.broker.subscribe()
    dl = VoiceDownloader(str(tmp_path), transport=Hub().transport())
    dl.change_fn = feed.bump
    dl.start(fake_model())
    await wait_done(dl)
    await asyncio.sleep(0.2)
    topics = []
    while not q.empty():
        topics.append(json.loads(q.get_nowait().split("data: ", 1)[1])["topic"])
    assert set(topics) == {"voices"} and feed.hello()["versions"]["voices"] >= 1
    assert dl.state["status"] == "done"


async def test_a_listener_that_cannot_bind_gives_wyoming(h, monkeypatch):
    lid = h.svc.wyoming_listeners.create({"name": "Assist EN", "port": 10311})["id"]
    await asyncio.sleep(0.4)

    async def boom(*_a, **_k):
        raise OSError(98, "in use")

    monkeypatch.setattr(asyncio, "start_server", boom)
    async with Sse(h.app) as sse:
        await h.svc.wyoming.apply(lid)
        await sse.until(lambda: sse.changes("wyoming"))
        assert h.svc.wyoming.state(lid)[0] == "error"


async def test_gpu_share_eviction_gives_gpu_share(h):
    async with Sse(h.app) as sse:
        h.svc.gpu_share._record({"task": "clean", "need": {"model": "m"}, "outcome": "fits", "reason": "r",
                                 "actions": []})
        assert await sse.quiet("gpu_share") == []                    # a decision that moved nothing
        h.svc.gpu_share._record({"task": "clean", "need": {"model": "m"}, "outcome": "freed", "reason": "r",
                                 "actions": [{"target": "lm", "model": "m", "ok": True}]})
        await sse.until(lambda: sse.changes("gpu_share"))


async def test_dictate_and_search_index_sources(h):
    async with Sse(h.app) as sse:
        h.svc.host._note_dictate()                                   # the baseline
        os.makedirs(h.svc.host.dir, exist_ok=True)
        with open(os.path.join(h.svc.host.dir, "dictate.json"), "w", encoding="utf-8") as f:
            json.dump({"installed": True}, f)
        h.svc.host._note_dictate()
        await sse.until(lambda: sse.changes("dictate"))
        h.svc.embeddings._changed()
        await sse.until(lambda: sse.changes("search_index"))


# ---------------------------------------------------------------- the 2 s probe
def add_gpu_worker(svc, enabled=True):
    w = svc.workers.create(name="GPU box", kind="openai_compatible", url="http://127.0.0.1:9/v1", enabled=enabled)
    svc.workers.set_models_capable(w["id"], True)
    return w


async def test_the_fast_probe_runs_only_for_a_gpu_worker_while_a_console_is_connected(h):
    health, pool = h.svc.health, h.svc.pool
    from whisper_app import health as health_mod
    from whisper_app import workers as workers_mod
    mac = h.svc.workers.default()
    assert h.svc.broker.subscriber_count == 0
    assert health.poll_sec == health_mod.POLL_SEC == 10.0 and pool._ttl(mac) == pool.ttl
    async with Sse(h.app):
        assert h.svc.broker.subscriber_count == 1
        assert health.poll_sec == 10.0                           # a console, but no GPU worker: still 10 s
        assert pool._ttl(mac) >= workers_mod.SLOW_TTL
        gpu = add_gpu_worker(h.svc)
        assert health.poll_sec == health_mod.FAST_POLL_SEC == 2.0
        pool.ttl = 5.0
        assert pool._ttl(h.svc.workers.row(gpu["id"])) == workers_mod.FAST_TTL
        assert pool._ttl(mac) == workers_mod.SLOW_TTL            # a native Mac stays at 10 s
        h.svc.workers.update(gpu["id"], {"enabled": False})
        assert health.poll_sec == 10.0                           # a disabled GPU worker is not watched
    await asyncio.sleep(0.1)
    assert h.svc.broker.subscriber_count == 0 and health.poll_sec == 10.0


async def test_the_health_loop_ticks_every_2_s_with_a_console_and_a_gpu_worker(h, monkeypatch):
    ticks = []
    real = h.svc.health.tick

    async def counting():
        ticks.append(1)
        await real()
    monkeypatch.setattr(h.svc.health, "tick", counting)
    from whisper_app import health as health_mod
    monkeypatch.setattr(health_mod, "FAST_POLL_SEC", 0.2)
    monkeypatch.setattr(health_mod, "DOWNLOAD_POLL_SEC", 0.05)
    add_gpu_worker(h.svc)
    await asyncio.sleep(0.6)
    assert not ticks                                                 # nobody connected: the old 10 s cadence
    async with Sse(h.app):
        await asyncio.sleep(0.9)
    assert len(ticks) >= 2


async def test_a_native_default_is_not_probed_at_2_s(h, monkeypatch):
    add_gpu_worker(h.svc)
    from whisper_app import health as health_mod
    monkeypatch.setattr(health_mod, "FAST_POLL_SEC", 0.1)
    refreshes = []
    real = h.svc.health.refresh

    async def counting():
        refreshes.append(1)
        return await real()
    monkeypatch.setattr(h.svc.health, "refresh", counting)
    async with Sse(h.app):
        await asyncio.sleep(1.0)
    assert len(refreshes) <= 1


async def test_metrics_rows_are_gated_to_10_s(h):
    h.svc.health._last_metrics = 0.0
    before = h.svc.db.one("SELECT COUNT(*) AS n FROM metrics")["n"]
    for _ in range(5):
        await h.svc.health.tick()
    after = h.svc.db.one("SELECT COUNT(*) AS n FROM metrics")["n"]
    assert after - before <= 1


async def test_busy_is_not_a_change(h, fake_worker):
    default = h.svc.workers.default()
    await h.svc.pool.probe(default, force=True)
    async with Sse(h.app) as sse:
        h.svc.pool.mark(default["id"], "busy")
        h.svc.pool.mark(default["id"], "ready")
        assert await sse.quiet("workers") == []
        h.svc.pool.mark(default["id"], "offline")
        await sse.until(lambda: sse.changes("workers"))


async def test_a_voice_download_started_in_a_request_finishes_with_no_origin(h):
    h.svc.voice_models.downloader._transport = Hub(status=404).transport()
    async with Sse(h.app) as sse:
        r = await h.client.post("/api/tts/models/paradee-8m-v1.2/download", headers={"X-Client-Id": "tab-1"})
        assert r.status_code in (200, 202), r.text
        await sse.until(lambda: sse.changes("voices"))
        await wait_done(h.svc.voice_models.downloader)
        await asyncio.sleep(QUIET)
        assert h.svc.voice_models.downloader.state["status"] == "failed"
        assert all(c["origin"] is None for c in sse.changes("voices"))
        h.svc.db.set_setting("default_language", "en")        # a request's own write keeps its origin (control)


async def test_a_slow_subscriber_is_ended_not_left_dead():
    broker = Broker(max_queue=2)
    q = broker.subscribe()
    for i in range(5):
        broker.publish("x", {"i": i})
    assert broker.subscriber_count == 0
    items = []
    while not q.empty():
        items.append(q.get_nowait())
    assert items[-1] is None                                          # the stream sees the close marker


async def test_a_password_changed_out_of_process_is_noticed_on_reload(h):
    guard = h.svc.auth
    guard.password_set                                                # load the record
    async with Sse(h.app) as sse:
        h.svc.db.conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES('access_password', '\"x\"')")
        guard.record_ttl = 0
        guard.password_set
        await sse.until(lambda: sse.changes("auth"))
        await asyncio.wait_for(sse.task, WAIT)


async def test_a_wyoming_recent_entry_or_counter_gives_one_event(h):
    lid = h.svc.wyoming_listeners.create({"name": "Assist EN", "port": 10312})["id"]
    await h.svc.wyoming.apply(lid)
    await asyncio.sleep(0.5)
    ring = h.svc.wyoming._slots[lid].ring
    async with Sse(h.app) as sse:
        ring.add({"at": "t", "peer": "p", "outcome": "ok"})
        ring.touch()                                    # e.g. a denied connection moved a counter
        await sse.until(lambda: sse.changes("wyoming"))
        await asyncio.sleep(QUIET)
        assert len(sse.changes("wyoming")) == 1 and sse.changes("wyoming")[0]["origin"] is None
    await h.svc.wyoming.remove(lid)


async def test_a_proxy_recent_entry_or_counter_gives_one_event(h):
    proxy = h.svc.lm_proxy.proxy
    async with Sse(h.app) as sse:
        proxy.counters["requests"] += 1
        proxy.ring.add({"at": "t", "peer": "p", "route": "/v1/models", "status": 200})
        await sse.until(lambda: sse.changes("lm_proxy"))
        await asyncio.sleep(QUIET)
        assert len(sse.changes("lm_proxy")) == 1 and sse.changes("lm_proxy")[0]["origin"] is None


async def test_the_idle_countdown_reset_after_a_job_gives_one_event(h, fake_worker):
    state = {"t": "2026-11-08T10:00:00Z", "busy": False}
    orig = fake_worker._health

    async def patched():
        out = await orig()
        out["last_used_at"], out["busy"] = state["t"], state["busy"]
        return out
    fake_worker._health = patched
    default = h.svc.workers.default()
    await h.svc.pool.probe(default, force=True)       # the patched health is the new baseline
    await asyncio.sleep(0.5)
    async with Sse(h.app) as sse:
        await h.svc.pool.probe(default, force=True)
        assert await sse.quiet("models") == []
        state.update(busy=True, t="2026-11-08T10:01:00Z")       # a job touches the timer on every chunk
        await h.svc.pool.probe(default, force=True)
        state["t"] = "2026-11-08T10:01:05Z"
        await h.svc.pool.probe(default, force=True)
        assert await sse.quiet("models") == []                  # nothing while the model is busy
        state.update(busy=False)                                 # the job ended: the deadline moved, once
        await h.svc.pool.probe(default, force=True)
        await h.svc.pool.probe(default, force=True)
        await sse.until(lambda: sse.changes("models"))
        await asyncio.sleep(QUIET)
        assert len(sse.changes("models")) == 1


def test_database_hook_never_breaks_a_write(tmp_path):
    db = Database(str(tmp_path / "x.db"))

    def bad(table, key):
        raise RuntimeError("feed down")
    db.on_write = bad
    db.set_setting("a", 1)
    assert db.get_setting("a") == 1


def test_gpu_row_accepts_a_raw_sqlite_row():
    """host.py probes a raw sqlite3.Row (no .get): the 2 s TTL check must not crash /api/host (bug 11 Nov)."""
    import sqlite3
    from whisper_app.workers import WorkerPool
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    row = c.execute("SELECT 'w1' AS id, 1 AS enabled, 'openai_compatible' AS kind").fetchone()

    class Store:
        _models_capable = {"w1": True}
    pool = WorkerPool.__new__(WorkerPool)
    pool.store = Store()
    assert pool.gpu_row(row) is True
    Store._models_capable = {}
    assert pool.gpu_row(row) is False
    assert pool.gpu_row({"id": "w1", "enabled": 1, "kind": "openai_compatible", "models_capable": True}) is True
    assert pool.gpu_row(None) is False
