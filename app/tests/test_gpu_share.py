"""GS-1: Smart GPU sharing — the pure plan, the settings migration, domains, footprints, events, and the base wired
into the #54 residency with a fake worker (scripted VRAM numbers) and a fake LM Studio. No real model is loaded,
nothing leaves the process, no paid call is made.
"""
import asyncio
import json

import httpx
import pytest

from whisper_app import gpu_share as gs
from whisper_app.db import Database
from whisper_app.gpu_share import (GpuShare, GpuShareError, InFlight, LmInstance, MemorySnapshot, Need, Whisper,
                                   build_snapshot, event_line, plan, same_machine)
from whisper_app.providers import ProviderStore
from whisper_app.text_models import TextModelService
from whisper_app.worker_client import OpenAICompatWorker, WorkerBusy

LM_URL = "http://host.docker.internal:1234/v1"
GB = 1024


# ---------------------------------------------------------------- plan(): the table
def snap(free=2000, *, kind="vram", whisper=(), lm=(), busy=False):
    return MemorySnapshot(kind, 8188 if kind else None, free, 100.0, list(whisper), list(lm), worker_busy=busy,
                          lm_rows=[])


W_LARGE = Whisper("large-v3", 3900, name="large-v3")
W_TURBO = Whisper("large-v3-turbo", 2500, name="large-v3-turbo")
OURS = LmInstance("qwen-2b", "i-ours", 2200, ours=True)
OWNERS = LmInstance("hermes-4b", "i-owner", 3400, ours=False)
NEED_TEXT = Need("text", "qwen-4b", 3300)
NEED_SPEECH = Need("speech", "large-v3", 3900)


def ids(p):
    return [a.instance_id or a.model for a in p.actions]


CASES = [
    # (name, snapshot, need, policy, allow, claims, expected actions, outcome, fits)
    ("off never acts", snap(0, whisper=[W_LARGE]), NEED_TEXT, "off", (), (), [], "off", None),
    ("resident target fits", snap(0, whisper=[W_LARGE]), Need("text", "qwen-4b", 0, resident=True), "smart",
     (), (), [], "fit", True),
    ("smart: fits, nothing done", snap(5000, whisper=[W_LARGE]), NEED_TEXT, "smart", (), (), [], "fit", True),
    ("smart: frees whisper first", snap(2000, whisper=[W_LARGE], lm=[OURS]), NEED_TEXT, "smart", (), (),
     ["large-v3"], "freed", True),
    ("smart: whisper, then ours, then allowlisted", snap(0, whisper=[W_TURBO], lm=[OWNERS, OURS]),
     Need("text", "qwen-4b", 7000), "smart", ("hermes-4b",), (), ["large-v3-turbo", "i-ours", "i-owner"], "freed",
     True),
    ("smart: a foreign model is kept without the allowlist", snap(0, lm=[OWNERS]), NEED_TEXT, "smart", (), (),
     [], "kept:not-allowed", False),
    ("smart: an instance in flight is never evicted", snap(0, lm=[LmInstance("hermes-4b", "i-owner", 3400,
                                                                               in_flight=1)]),
     NEED_TEXT, "smart", ("hermes-4b",), (), [], "kept:answering", False),
    ("smart: a claimed model is kept", snap(0, lm=[OURS]), NEED_TEXT, "smart", (), {("lm", "qwen-2b")}, [],
     "didnt-fit", False),
    ("smart: a claimed whisper is kept", snap(0, whisper=[W_LARGE]), NEED_TEXT, "smart", (),
     {("whisper", "large-v3")}, [], "didnt-fit", False),
    ("smart: the worker is busy", snap(0, whisper=[W_LARGE], busy=True), NEED_TEXT, "smart", (), (), [],
     "kept:worker-busy", False),
    ("smart: frees what it can, still short", snap(0, whisper=[W_TURBO]), Need("text", "qwen-4b", 9000), "smart",
     (), (), ["large-v3-turbo"], "didnt-fit", False),
    ("smart unknown memory: our whisper only", snap(None, kind=None, whisper=[W_LARGE], lm=[OURS]), NEED_TEXT,
     "smart", ("qwen-2b",), (), ["large-v3"], "unknown-memory", None),
    ("smart unknown size: nothing on a guess", snap(0, whisper=[W_LARGE]), Need("text", "qwen-4b", None), "smart",
     (), (), [], "unknown-memory", None),
    ("smart speech: never touches whisper, frees ours", snap(2400, whisper=[W_TURBO], lm=[OURS]), NEED_SPEECH,
     "smart", (), (), ["i-ours"], "freed", True),
    ("smart speech unknown memory: nothing", snap(None, kind=None, lm=[OURS]), NEED_SPEECH, "smart", (), (), [],
     "unknown-memory", None),
    ("always text: every whisper even when it fits", snap(9000, whisper=[W_LARGE, W_TURBO], lm=[OURS]),
     NEED_TEXT, "always", (), (), ["large-v3", "large-v3-turbo"], "freed", True),
    ("always speech: idle ours + allowlisted, never in flight",
     snap(9000, lm=[OURS, OWNERS, LmInstance("busy-1b", "i-busy", 900, ours=True, in_flight=2)]), NEED_SPEECH,
     "always", ("hermes-4b",), (), ["i-ours", "i-owner"], "freed", True),
]


@pytest.mark.parametrize("name,s,need,policy,allow,claims,expected,outcome,fits", CASES, ids=[c[0] for c in CASES])
def test_plan_table(name, s, need, policy, allow, claims, expected, outcome, fits):
    p = plan(s, need, policy, allow=allow, claims=claims, now=100.0, margin_mb=600, min_resident_sec=10)
    assert ids(p) == expected
    assert p.outcome == outcome
    assert p.fits is fits


def test_min_residency_stops_smart_but_not_always():
    recent = Whisper("large-v3", 3900, loaded_at=95.0)          # 5 s ago, the minimum is 10 s
    s = snap(0, whisper=[recent])
    smart = plan(s, NEED_TEXT, "smart", now=100.0, min_resident_sec=10)
    assert smart.actions == [] and {"target": "whisper", "model": "large-v3", "who": "ours", "why": "recent"} \
        in smart.kept
    assert ids(plan(s, NEED_TEXT, "always", now=100.0, min_resident_sec=10)) == ["large-v3"]
    assert ids(plan(s, NEED_TEXT, "smart", now=106.0, min_resident_sec=10)) == ["large-v3"]
    assert ids(plan(s, NEED_TEXT, "smart", now=100.0, min_resident_sec=0)) == ["large-v3"]


def test_the_margin_is_part_of_the_fit():
    s = snap(3500, whisper=[W_LARGE])
    assert plan(s, NEED_TEXT, "smart", now=0, margin_mb=600).actions            # 3500 - 600 < 3300
    assert plan(s, NEED_TEXT, "smart", now=0, margin_mb=100).actions == []      # 3500 - 100 >= 3300


def test_the_text_target_is_never_its_own_victim():
    target = LmInstance("qwen-4b", "i-target", 3000, ours=True)
    assert plan(snap(0, lm=[target]), NEED_TEXT, "smart", now=0).actions == []


def test_a_blanket_whisper_that_says_nothing_is_loaded_is_only_freed_by_always():
    w = Whisper("whisper", None, blanket=True, maybe=True)
    s = snap(None, kind=None, whisper=[w])
    assert plan(s, NEED_TEXT, "smart", now=0).actions == []
    assert [a.blanket for a in plan(s, NEED_TEXT, "always", now=0).actions] == [True]


# ---------------------------------------------------------------- snapshots (pure)
def no_seen(kind, ident):
    return 0.0


def test_a_cuda_snapshot_reads_free_vram_and_the_workers_need_mb():
    health = {"backend": "cuda", "mem_kind": "vram", "vram_free_mb": 1800, "total_mem_bytes": 8188 << 20,
              "loaded_models": ["large-v3"], "busy": False,
              "models": [{"id": "large-v3", "name": "large-v3", "size_bytes": 3_087_000_000, "need_mb": 3844,
                          "last_load_ms": 2600}]}
    rows = [{"key": "qwen-4b", "size_bytes": 2_500_000_000, "loaded_instances": []},
            {"key": "hermes", "size_bytes": 1_000_000_000,
             "loaded_instances": [{"id": "h1", "config": {"context_length": 16384}}]}]
    s = build_snapshot(health, rows, now=1.0, ours=set(), in_flight=lambda k: 0, footprint=lambda k, c: None,
                       seen=no_seen)
    assert (s.kind, s.free_mb, s.total_mb) == ("vram", 1800, 8188)
    assert [(w.id, w.mb, w.reload_ms) for w in s.whisper] == [("large-v3", 3844, 2600)]
    hermes = s.lm[0]
    assert hermes.key == "hermes" and hermes.ours is False
    assert hermes.mb == int(1_000_000_000 / 2**20 * 1.1) + 1024              # > 8K context: 1 GB of KV


def test_a_unified_snapshot_is_a_budget_not_raw_free_pages():
    health = {"backend": "mlx", "mem_kind": "unified", "total_mem_bytes": 36 << 30, "active_mem_bytes": 1600 << 20,
              "loaded_models": ["mlx-community/whisper-large-v3-turbo"],
              "models": [{"id": "mlx-community/whisper-large-v3-turbo", "size_bytes": 1_600_000_000}]}
    rows = [{"key": "gemma", "size_bytes": 15_641_333_028, "loaded_instances": [{"id": "g1"}]}]
    s = build_snapshot(health, rows, now=1.0, ours={"g1"}, in_flight=lambda k: 0, footprint=lambda k, c: None,
                       seen=no_seen)
    gemma = gs.estimate_text_mb(15_641_333_028)
    assert s.kind == "unified"
    assert s.free_mb == int(36 * 1024 * 0.75) - 1600 - gemma
    assert s.whisper[0].mb == int(1_600_000_000 / 2**20) + 300                # the MLX estimate
    assert s.lm[0].ours is True
    # without LM Studio's list the unified figure cannot be computed
    assert build_snapshot(health, None, now=1, ours=set(), in_flight=lambda k: 0, footprint=lambda k, c: None,
                          seen=no_seen).free_mb is None


def test_estimates_and_the_learned_footprint_win():
    assert gs.estimate_text_mb(None) is None
    assert gs.estimate_text_mb(2 * 2**30, 4096) == int(2048 * 1.1) + 512
    rows = [{"key": "m", "size_bytes": 2 * 2**30, "loaded_instances": []}]
    s = MemorySnapshot("vram", 8188, 100, 0, lm_rows=rows)
    assert gs.text_need(s, "m").mb == int(2048 * 1.1) + 512
    assert gs.text_need(s, "m", footprint=1234).mb == 1234
    assert gs.text_need(s, "unknown").mb is None
    # a model whose saved context is large is costed with the large KV tier (LM Studio loads at its own context)
    big = MemorySnapshot("vram", 8188, 100, 0, lm_rows=[{**rows[0], "max_context_length": 262144}])
    assert gs.text_need(big, "m").mb == int(2048 * 1.1) + 1024


# ---------------------------------------------------------------- domains
@pytest.mark.parametrize("worker,lm,shared", [
    ("http://host.docker.internal:9001", "http://host.docker.internal:1234/v1", True),
    ("http://127.0.0.1:9001", "http://localhost:1234/v1", True),
    ("http://192.168.1.50:9000/v1", "http://192.168.1.50:1234/v1", True),
    ("http://host.docker.internal:9001", "http://192.168.1.50:1234/v1", False),
    ("http://gpu-laptop:9000/v1", "http://host.docker.internal:1234/v1", False),
    (None, LM_URL, False),
])
def test_same_machine(worker, lm, shared):
    assert same_machine(worker, lm) is shared


# ---------------------------------------------------------------- fakes for the service
class Settings:
    def __init__(self, **kw):
        self.data = dict(kw)
        self.writes = []

    def read(self, key, default=None):
        return self.data.get(key, default)

    def write(self, key, value):
        self.writes.append((key, value))
        self.data[key] = value


class Workers:
    def __init__(self, url="http://host.docker.internal:9001"):
        self.rows = {"w1": {"id": "w1", "name": "This Mac", "url": url, "kind": "native", "is_default": 1}}

    def row(self, wid):
        return self.rows.get(wid)

    def default(self):
        return next(iter(self.rows.values()), None)


class FakeCuda:
    """A CUDA worker's `/health` with a scripted free-VRAM sequence (a lagging release) and per-id unloads."""

    def __init__(self, free=(2000,), loaded=("large-v3",), need_mb=3900, busy=False):
        self.free = list(free)
        self.loaded = list(loaded)
        self.need = need_mb
        self.busy_unload = busy
        self.unloads: list[str] = []
        self.health_calls = 0
        self.fresh_calls = 0

    async def health(self, fresh: bool = False):
        self.health_calls += 1
        if fresh:
            self.fresh_calls += 1           # a decision read (2026-10-30): never the worker's ≤3 s cache
        free = self.free.pop(0) if len(self.free) > 1 else self.free[0]
        return {"backend": "cuda", "mem_kind": "vram", "vram_free_mb": free, "total_mem_bytes": 8188 << 20,
                "loaded_models": list(self.loaded),
                "models": [{"id": m, "name": m, "need_mb": self.need, "last_load_ms": 2400} for m in self.loaded]}

    async def unload_model(self, model_id):
        if self.busy_unload:
            raise WorkerBusy("busy: transcribing")
        self.unloads.append(model_id)
        self.loaded.remove(model_id)
        return {"ok": True, "freed_mb": self.need}


class Pool:
    def __init__(self, client):
        self.c = client

    def client(self, row):
        return self.c


class FakeLm:
    """LM Studio: `/api/v1/models|load|unload` and `/v1/chat/completions` (optionally gated, to hold a call)."""

    def __init__(self, models, loaded=None):
        self.models = dict(models)                     # key -> size_bytes
        self.loaded = {k: list(v) for k, v in (loaded or {}).items()}
        self.calls: list[tuple] = []
        self.chat_gate: asyncio.Event | None = None
        self.chat_started = asyncio.Event()
        self.load_gate: asyncio.Event | None = None

    async def handler(self, request):
        path = request.url.path
        body = json.loads(request.content or b"{}")
        if path.endswith("/api/v1/models"):
            self.calls.append(("list",))
            return httpx.Response(200, json={"models": [
                {"key": k, "size_bytes": size, "loaded_instances": [{"id": i, "config": {}}
                                                                    for i in self.loaded.get(k, [])]}
                for k, size in self.models.items()]})
        if path.endswith("/api/v1/models/load"):
            self.calls.append(("load", body["model"]))
            if self.load_gate is not None:
                await self.load_gate.wait()
            iid = f"new-{body['model']}"
            self.loaded.setdefault(body["model"], []).append(iid)
            return httpx.Response(200, json={"instance_id": iid, "status": "loaded"})
        if path.endswith("/api/v1/models/unload"):
            self.calls.append(("unload", body["instance_id"]))
            for ids_ in self.loaded.values():
                if body["instance_id"] in ids_:
                    ids_.remove(body["instance_id"])
            return httpx.Response(200, json={"instance_id": body["instance_id"]})
        if path.endswith("/chat/completions"):
            self.calls.append(("chat", body["model"]))
            self.chat_started.set()
            if self.chat_gate is not None:
                await self.chat_gate.wait()
            return httpx.Response(200, json={"choices": [{"message": {"content": "cleaned"}}]})
        return httpx.Response(404, json={"error": "not found"})

    def unloads(self):
        return [c[1] for c in self.calls if c[0] == "unload"]


def build(tmp_path, *, worker=None, lm=None, policy="smart", model="qwen-4b", **settings):
    st = Settings(**{"text_model_source": "lmstudio", "text_model_name": model, "model_idle_unload_min": 5,
                     "gpu_share_min_resident_sec": 0, **settings})
    if policy is not None:
        st.data["gpu_share_policy"] = policy
    worker = worker or FakeCuda()
    lm = lm or FakeLm({model: 2_500_000_000})
    share = GpuShare(read_setting=st.read, write_setting=st.write, workers=Workers(), pool=Pool(worker),
                     sleep=lambda s: asyncio.sleep(0))
    db = Database(str(tmp_path / "app.db"))
    tm = TextModelService(lambda: st.data, ProviderStore(db), None, write_setting=st.write, read_setting=st.read,
                          http_transport=httpx.MockTransport(lm.handler), gpu_share=share)
    share.attach(tm)
    return share, tm, worker, lm, st


# ---------------------------------------------------------------- settings + the unload_whisper migration
@pytest.mark.parametrize("legacy,policy", [(True, "always"), (False, "off"), (None, "smart"), ("absent", "smart"),
                                           (1, "always"), (0, "off")])
def test_unload_whisper_migrates_once_and_is_persisted(tmp_path, legacy, policy):
    st = Settings() if legacy == "absent" else Settings(unload_whisper=legacy)
    share = GpuShare(read_setting=st.read, write_setting=st.write, workers=Workers(), pool=Pool(FakeCuda()))
    assert share.policy() == policy
    assert st.data["gpu_share_policy"] == policy
    writes = len(st.writes)
    assert share.policy() == policy and len(st.writes) == writes           # once: the next read writes nothing


def test_the_alias_round_trip_through_the_text_model_card(tmp_path):
    share, tm, *_ , st = build(tmp_path, policy=None)
    assert tm.config()["unload_whisper"] is None and share.policy() == "smart"
    tm.update({"unload_whisper": True})
    assert share.policy() == "always" and st.data["unload_whisper"] is True
    assert tm.config()["unload_whisper"] is True and tm._builtin_settings()["unload"] is True
    tm.update({"unload_whisper": False})
    assert share.policy() == "off" and tm.config()["unload_whisper"] is False
    share.update({"policy": "smart"})
    assert st.data["unload_whisper"] is None and tm.config()["unload_whisper"] is None
    share.update({"policy": "always"})
    assert tm.state()["unload_whisper"] is True                              # the old card still reads it


@pytest.mark.parametrize("fields", [{"policy": "sometimes"}, {"margin_mb": 5000}, {"margin_mb": -1},
                                    {"margin_mb": True}, {"min_resident_sec": 121}, {"worker": "nope"},
                                    {"may_unload": ["ok", ""]}, {"may_unload": "qwen"},
                                    {"may_unload": ["k"] * 51},
                                    # one explicit wildcard token only: no other pattern
                                    {"may_unload": ["**"]}, {"may_unload": ["qwen*"]}, {"may_unload": ["a", "b*"]}])
def test_bad_settings_are_refused_and_nothing_is_written(tmp_path, fields):
    share, *_, st = build(tmp_path)
    before = dict(st.data)
    with pytest.raises(GpuShareError) as e:
        share.update({"policy": "always", **fields} if "policy" not in fields else fields)
    assert e.value.status == 422
    assert st.data == before


def test_good_settings_are_saved(tmp_path):
    share, *_, st = build(tmp_path)
    share.update({"may_unload": ["hermes-4b", "hermes-4b", " qwen "], "margin_mb": 0, "min_resident_sec": 30,
                  "worker": "w1"})
    assert share.settings() == {"policy": "smart", "may_unload": ["hermes-4b", "qwen"], "rule": "allow_list",
                                "protected": [], "worker": "w1", "margin_mb": 0, "min_resident_sec": 30}


def test_the_wildcard_is_saved_and_read_back_raw(tmp_path):
    """`may_unload: ["*"]` (the owner's "auto unload all") is stored as that one token and shown as such — the API
    and the card never see it expanded into a list of models."""
    share, *_, st = build(tmp_path)
    share.update({"may_unload": ["*"]})
    assert st.data["gpu_share_may_unload"] == ["*"] and share.settings()["may_unload"] == ["*"]
    share.update({"may_unload": [gs.WILDCARD, "hermes-4b"]})
    assert share.may_unload() == ["*", "hermes-4b"]


def test_domains_follow_the_worker_setting(tmp_path):
    share, *_, st = build(tmp_path)
    d = share.domain_for(None, LM_URL)
    assert d.shared and d.why == "same machine" and d.worker_id == "w1"
    assert share.domain_for(None, "http://192.168.1.50:1234/v1").shared is False
    st.data["gpu_share_worker"] = "none"
    assert share.domain_for(None, LM_URL).shared is False
    st.data["gpu_share_worker"] = "w1"
    far = share.domain_for(None, "http://192.168.1.50:1234/v1")
    assert far.shared and far.why == "chosen on the card"
    assert share.domain_for(None, None) is None


# ---------------------------------------------------------------- in flight, events, footprints
def test_in_flight_counts_per_server_and_model():
    f = InFlight()
    with f.track("http://h:1234/v1", "m"):
        with f.track("http://h:1234/api/v1", "m"):                         # the same server, either root
            assert f.count("http://h:1234/v1", "m") == 2
        assert f.count("http://h:1234/v1", "other") == 0
    assert f.count("http://h:1234/v1", "m") == 0


def test_the_event_line_uses_the_approved_wording():
    ev = {"outcome": "freed", "actions": [{"target": "whisper", "model": "large-v3", "name": "Large-v3", "ok": True,
                                           "gb_freed": 3.1, "unload_sec": 0.6}]}
    assert event_line(ev) == "freed Whisper Large-v3 · 3.1 GB · 0.6 s"
    assert event_line({"outcome": "kept:answering", "actions": []}) == "kept: LM Studio was answering"
    assert event_line({"outcome": "fit", "actions": []}) is None


async def test_the_events_ring_holds_fifty_and_no_text(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(9000,)))
    for _ in range(55):
        await tm.end_run(await tm.begin_run(tm.config(), task="dictation-cleanup"))
    events = share.events(100)
    assert len(events) == 50
    ev = events[0]
    assert set(ev) >= {"at", "task", "domain", "policy", "need", "free_before_mb", "free_after_mb", "actions",
                       "load_sec", "reload_hint_sec", "outcome", "line"}
    assert ev["task"] == "dictation-cleanup" and ev["outcome"] == "fit"
    assert "cleaned" not in json.dumps(events)                               # never a reply or a prompt


async def test_footprints_are_learned_from_a_real_vram_reading_and_bounded(tmp_path, monkeypatch):
    monkeypatch.setattr(gs, "LEARN_MIN_LOAD_SEC", 0)               # the fake load is instant
    # free 1000 → after our load 6000 - 3100 = a measured 2900 MB footprint
    worker = FakeCuda(free=(1000, 6000, 3100), need_mb=5000)
    share, tm, worker, lm, st = build(tmp_path, worker=worker)
    await tm.end_run(await tm.begin_run(tm.config()))
    d = share.domain_for(None, LM_URL)
    assert share.footprint(d.key, "qwen-4b") == 2900
    for i in range(25):
        share.learn(d.key, f"m{i}", 100 + i)
    assert len(st.data["gpu_share_footprints"]) == gs.FOOTPRINTS_MAX
    assert share.footprint(d.key, "m24") == 124 and share.footprint(d.key, "m0") is None


# ---------------------------------------------------------------- the base inside #54 (fake worker + fake LM Studio)
async def test_smart_frees_whisper_by_id_waits_for_the_vram_then_loads(tmp_path):
    # the release lags: /health still says 2000 MB free twice, then 6000
    worker = FakeCuda(free=(2000, 2000, 2000, 6000))
    share, tm, worker, lm, st = build(tmp_path, worker=worker)
    token = await tm.begin_run(tm.config(), task="clean-up")
    assert worker.unloads == ["large-v3"]
    assert [c[0] for c in lm.calls] == ["list", "load"]                     # one list read, then the load
    ev = token["gpu"]
    assert ev["outcome"] == "freed" and ev["free_before_mb"] == 2000 and ev["free_after_mb"] == 6000
    assert ev["actions"][0]["model"] == "large-v3" and ev["actions"][0]["gb_freed"] == 3.8
    assert ev["reload_hint_sec"] == 2.4 and ev["load_sec"] is not None
    assert worker.health_calls >= 4                                         # polled until it was really free
    await tm.end_run(token)
    assert lm.unloads() == ["new-qwen-4b"]                                  # #54 still unloads only ours
    assert "freed Whisper large-v3" in share.events()[0]["line"]


async def test_every_decision_reads_a_fresh_health(tmp_path):
    """2026-10-30: the worker caches `vram_free_mb` for 3 s. A decision must ask for `?fresh=1` — the stale
    figure is what made the proxy skip freeing speech and LM Studio then fail the load."""
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(7000,)))
    await tm.end_run(await tm.begin_run(tm.config()))
    assert worker.health_calls == worker.fresh_calls > 0


async def test_smart_leaves_whisper_warm_when_the_model_fits(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(7000,)))
    token = await tm.begin_run(tm.config())
    assert worker.unloads == [] and token["gpu"]["outcome"] == "fit"
    await tm.end_run(token)


async def test_off_unloads_nothing_and_records_nothing(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(0,)), policy="off")
    token = await tm.begin_run(tm.config())
    assert worker.unloads == [] and token["gpu"] is None and share.events() == []
    assert [c[0] for c in lm.calls] == ["list", "load"]                     # #54 still manages our instance
    await tm.end_run(token)


async def test_always_releases_every_whisper_model_even_when_it_fits(tmp_path):
    worker = FakeCuda(free=(9000,), loaded=("large-v3", "large-v3-turbo"))
    share, tm, worker, lm, st = build(tmp_path, worker=worker, policy="always")
    await tm.end_run(await tm.begin_run(tm.config()))
    assert worker.unloads == ["large-v3", "large-v3-turbo"]                 # by id, the second one too


async def test_a_busy_worker_keeps_whisper_and_the_run_goes_on(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(1000,), busy=True))
    token = await tm.begin_run(tm.config())
    assert token["gpu"]["outcome"] == "kept:worker-busy"
    assert ("load", "qwen-4b") in lm.calls                                  # still loads (CPU offload)
    await tm.end_run(token)


async def test_never_unloads_an_instance_while_this_app_is_talking_to_it(tmp_path):
    """A slow chat on model A (our own Test/self-managed call) is in flight; a run on B that does not fit must
    keep A — `kept: LM Studio was answering` — and still run."""
    lm = FakeLm({"a-2b": 2_000_000_000, "qwen-4b": 2_500_000_000})
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(500,), loaded=()), lm=lm, model="qwen-4b")
    st.data["gpu_share_may_unload"] = ["a-2b"]
    lm.chat_gate = asyncio.Event()
    cfg_a = {**tm.config(), "model": "a-2b"}
    slow = asyncio.create_task(tm.generate("s", "u", config=cfg_a))
    await lm.chat_started.wait()
    assert share.inflight.count(LM_URL, "a-2b") == 1
    token = await tm.begin_run(tm.config())
    assert "new-a-2b" not in lm.unloads()
    assert token["gpu"]["outcome"] == "kept:answering"
    assert share.events()[0]["line"] == "kept: LM Studio was answering"
    await tm.end_run(token)
    lm.chat_gate.set()
    assert await slow == "cleaned"
    assert share.inflight.count(LM_URL, "a-2b") == 0


async def test_a_foreign_model_is_never_evicted_unless_allowlisted(tmp_path):
    lm = FakeLm({"hermes-4b": 3_000_000_000, "qwen-4b": 2_500_000_000}, loaded={"hermes-4b": ["owner-1"]})
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(500,), loaded=()), lm=lm)
    st.data["gpu_share_rule"] = "allow_list"                  # the old rule: only what is on the list may go
    token = await tm.begin_run(tm.config())
    assert "owner-1" not in lm.unloads() and token["gpu"]["outcome"] == "kept:not-allowed"
    await tm.end_run(token)
    st.data["gpu_share_may_unload"] = ["hermes-4b"]
    token = await tm.begin_run(tm.config())
    assert lm.unloads()[-1] == "owner-1" and token["gpu"]["outcome"] == "freed"
    await tm.end_run(token)


async def test_the_wildcard_may_unload_any_loaded_model_for_a_text_task(tmp_path):
    """`may_unload: ["*"]` is the owner's "it should auto unload all": the text path frees whatever LM Studio has
    loaded, without the owner naming a model."""
    lm = FakeLm({"hermes-4b": 3_000_000_000, "qwen-4b": 2_500_000_000}, loaded={"hermes-4b": ["owner-1"]})
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(500, 6000), loaded=()), lm=lm)
    st.data["gpu_share_may_unload"] = ["*"]
    token = await tm.begin_run(tm.config())
    assert "owner-1" in lm.unloads() and token["gpu"]["outcome"] == "freed"
    await tm.end_run(token)


async def test_two_runs_on_different_models_do_not_thrash(tmp_path):
    """Run A holds its model (claimed); run B on another model that does not fit next to it evicts nothing of
    A's and proceeds (CPU offload) — and the domain lock serialises the two decisions."""
    lm = FakeLm({"a-2b": 2_000_000_000, "qwen-4b": 2_500_000_000})
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(500,), loaded=()), lm=lm)
    st.data["gpu_share_may_unload"] = ["a-2b", "qwen-4b"]
    cfg_a = {**tm.config(), "model": "a-2b"}
    a, b = await asyncio.gather(tm.begin_run(cfg_a), tm.begin_run(tm.config()))
    assert lm.unloads() == []                                               # neither evicted the other's claim
    assert {a["gpu"]["outcome"], b["gpu"]["outcome"]} <= {"didnt-fit", "unknown-memory"}
    await tm.end_run(a)
    await tm.end_run(b)
    assert sorted(lm.unloads()) == ["new-a-2b", "new-qwen-4b"]              # each scope unloads its own
    assert share.claims_for(share.domain_for(None, LM_URL).key) == set()


async def test_a_cancel_during_the_load_leaves_no_instance_of_ours(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(9000,)))
    lm.load_gate = asyncio.Event()
    task = asyncio.create_task(tm.begin_run(tm.config()))
    for _ in range(100):
        if ("load", "qwen-4b") in lm.calls:
            break
        await asyncio.sleep(0.01)
    task.cancel()
    await asyncio.sleep(0.01)
    lm.load_gate.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert lm.unloads() == ["new-qwen-4b"]                                  # recovered, as #54 does
    assert share.events()[0]["need"]["model"] == "qwen-4b"                  # the decision was still recorded
    assert not tm._scoped and share.claims_for(share.domain_for(None, LM_URL).key) == set()


async def test_another_machines_lm_studio_is_left_alone(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(0,)),
                                      text_model_base_urls={"lmstudio": "http://192.168.1.50:1234/v1"})
    token = await tm.begin_run(tm.config())
    assert worker.unloads == [] and token["gpu"] is None
    await tm.end_run(token)


async def test_the_test_button_never_asks_gpu_sharing(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(0,)), policy="always")
    assert (await tm.test())["ok"] is True
    assert worker.unloads == [] and share.events() == []


def test_the_builtin_follows_the_policy(tmp_path):
    share, tm, *_ , st = build(tmp_path, policy="always")
    assert tm._builtin_settings()["unload"] is True
    share.update({"policy": "off"})
    assert tm._builtin_settings()["unload"] is False
    share.update({"policy": "smart"})
    assert tm._builtin_settings()["unload"] is None                         # the band decides


# ---------------------------------------------------------------- Unload / Force unload (the card)
async def test_manual_unload_force_and_confirm(tmp_path):
    lm = FakeLm({"hermes-4b": 3_000_000_000, "qwen-4b": 2_500_000_000}, loaded={"hermes-4b": ["owner-1"]})
    share, tm, worker, lm, st = build(tmp_path, lm=lm)
    with pytest.raises(GpuShareError) as e:
        await share.unload_lm("nope")
    assert e.value.status == 404
    with pytest.raises(GpuShareError) as e:
        await share.unload_lm("owner-1", force=True)
    assert e.value.status == 422 and e.value.code == "confirm_required"
    with share.in_flight(LM_URL, "hermes-4b"):
        with pytest.raises(GpuShareError) as e:
            await share.unload_lm("owner-1")
        assert e.value.status == 409 and e.value.code == "answering"
        assert lm.unloads() == []
        out = await share.unload_lm("owner-1", force=True, confirm=True)
    assert out["forced"] is True and lm.unloads() == ["owner-1"]
    assert share.events()[0]["outcome"] == "forced" and share.events()[0]["line"] == "force unloaded hermes-4b"


async def test_lm_models_lists_every_model_with_its_instances(tmp_path):
    lm = FakeLm({"hermes-4b": 3_000_000_000, "qwen-4b": 2_500_000_000}, loaded={"hermes-4b": ["owner-1"]})
    share, tm, worker, lm, st = build(tmp_path, lm=lm)
    rows = {r["key"]: r for r in await share.lm_models()}
    assert rows["qwen-4b"]["loaded"] == []
    assert rows["hermes-4b"]["size_bytes"] == 3_000_000_000
    inst = rows["hermes-4b"]["loaded"][0]
    assert inst["instance_id"] == "owner-1" and inst["ours"] is False and inst["in_flight"] == 0


async def test_the_state_reports_domain_memory_and_events(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(4321,)))
    state = await share.state()
    assert state["policy"] == "smart" and state["may_unload"] == []
    assert state["domain"]["shared"] is True and state["domain"]["worker_name"] == "This Mac"
    assert state["memory"] == {"kind": "vram", "total_mb": 8188, "free_mb": 4321}
    assert state["applies"] is True and state["events"] == []


# ---------------------------------------------------------------- worker_client: unload by id, every model
async def test_the_cuda_client_unloads_every_resident_model_by_id():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path))
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "large-v3-turbo"}]})
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok", "backend": "cuda", "models_root": "/m", "max_loaded": 2,
                                             "loaded_models": ["large-v3-turbo", "large-v3"],
                                             "models": [{"id": "large-v3-turbo", "loaded": True, "need_mb": 2400,
                                                         "last_load_ms": 1800},
                                                        {"id": "large-v3", "loaded": True}]})
        if request.url.path.endswith("/unload"):
            return httpx.Response(200, json={"ok": True, "was_loaded": True, "freed_mb": 1500})
        return httpx.Response(404, json={"error": "not found"})

    w = OpenAICompatWorker("http://w.local:9000/v1", None, "large-v3-turbo", transport=httpx.MockTransport(handler))
    out = await w.unload()
    assert ("POST", "/models/large-v3-turbo/unload") in seen and ("POST", "/models/large-v3/unload") in seen
    assert out["freed_mb"] == 3000 and out["unloaded"] == ["large-v3-turbo", "large-v3"]
    row = (await w.health())["models"][0]
    assert row["need_mb"] == 2400 and row["last_load_ms"] == 1800             # passed through for GPU sharing
    await w.aclose()


async def test_the_native_client_unloads_one_model_by_id():
    from whisper_app.worker_client import WorkerClient
    seen = []

    def handler(request):
        seen.append((request.url.path, json.loads(request.content or b"{}")))
        return httpx.Response(200, json={"unloaded": True, "freed_mb": 1600})

    w = WorkerClient("http://127.0.0.1:9001", "t" * 20, transport=httpx.MockTransport(handler))
    assert (await w.unload_model("mlx-community/whisper-large-v3-turbo"))["freed_mb"] == 1600
    assert seen == [("/unload", {"model": "mlx-community/whisper-large-v3-turbo"})]
    await w.aclose()


# ---------------------------------------------------------------- code review fixes (W1–W4, S2)
async def test_a_reloaded_whisper_is_new_again_for_the_minimum_residency(tmp_path):
    """W1: we unload Whisper, a transcription reloads it before any read notices the gap, and the next decision
    must see a fresh resident (10 s minimum) — not the old "age unknown"."""
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(1000, 6000, 1000)),
                                      gpu_share_min_resident_sec=10)
    await tm.end_run(await tm.begin_run(tm.config()))
    assert worker.unloads == ["large-v3"]
    worker.loaded.append("large-v3")                                 # the next transcription reloaded it
    token = await tm.begin_run(tm.config())
    assert worker.unloads == ["large-v3"]                            # not evicted a second time
    assert {"target": "whisper", "model": "large-v3", "who": "ours", "why": "recent"} in token["gpu"]["kept"]
    await tm.end_run(token)


@pytest.mark.parametrize("policy", ["smart", "always"])
async def test_whisper_in_use_by_a_job_or_live_session_is_never_evicted(tmp_path, policy):
    """W2: between two chunks `/health` says idle, but the job still owns Whisper on that worker."""
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(500,)), policy=policy)
    share.whisper_in_use = lambda wid: wid == "w1"
    token = await tm.begin_run(tm.config())
    assert worker.unloads == []
    assert token["gpu"]["outcome"] == "kept:worker-busy"
    await tm.end_run(token)
    share.whisper_in_use = lambda wid: False
    await tm.end_run(await tm.begin_run(tm.config()))
    assert worker.unloads == ["large-v3"]                            # the job is over: it may go now


async def test_a_broken_in_use_hook_never_evicts(tmp_path):
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(500,)), policy="always")

    def boom(wid):
        raise RuntimeError("runner gone")
    share.whisper_in_use = boom
    await tm.end_run(await tm.begin_run(tm.config()))
    assert worker.unloads == []


async def test_no_footprint_is_learned_from_a_cpu_offloaded_or_a_too_fast_load(tmp_path, monkeypatch):
    """W3: a load that did not fit (LM Studio offloads layers to the CPU) uses less VRAM than the model needs; a
    load faster than the worker's 3 s nvidia-smi cache reads a stale figure. Neither teaches anything."""
    lm = FakeLm({"qwen-4b": 2_500_000_000})
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(500, 100), loaded=()), lm=lm)
    monkeypatch.setattr(gs, "LEARN_MIN_LOAD_SEC", 0)
    token = await tm.begin_run(tm.config())
    assert token["gpu"]["fits"] is False                             # nothing to free: it ran partly on CPU
    await tm.end_run(token)
    d = share.domain_for(None, LM_URL)
    assert share.footprint(d.key, "qwen-4b") is None
    monkeypatch.setattr(gs, "LEARN_MIN_LOAD_SEC", 3.0)               # real threshold, instant fake load
    worker.free = [9000, 5000]
    await tm.end_run(await tm.begin_run(tm.config()))
    assert share.footprint(d.key, "qwen-4b") is None


async def test_a_learned_footprint_is_never_below_70_percent_of_the_estimate(tmp_path, monkeypatch):
    monkeypatch.setattr(gs, "LEARN_MIN_LOAD_SEC", 0)
    share, tm, worker, lm, st = build(tmp_path, worker=FakeCuda(free=(9000, 8900), loaded=()))
    await tm.end_run(await tm.begin_run(tm.config()))
    estimate = gs.estimate_text_mb(2_500_000_000)
    assert share.footprint(share.domain_for(None, LM_URL).key, "qwen-4b") == int(estimate * 0.7)


def test_a_stored_unknown_policy_is_not_overwritten(tmp_path):
    """W4: only a truly absent key migrates. A stored odd value (or a stored null) reads as Smart, writes nothing."""
    for stored in ("sometimes", None):
        st = Settings(gpu_share_policy=stored, unload_whisper=True)
        share = GpuShare(read_setting=st.read, write_setting=st.write, workers=Workers(), pool=Pool(FakeCuda()))
        assert share.policy() == "smart" and st.writes == []


def test_a_failing_read_never_writes_the_policy(tmp_path):
    st = Settings(gpu_share_policy="off")

    def broken(key, default=None):
        raise OSError("database is locked")
    share = GpuShare(read_setting=broken, write_setting=st.write, workers=Workers(), pool=Pool(FakeCuda()))
    assert share.policy() == "smart" and st.writes == [] and st.data["gpu_share_policy"] == "off"


async def test_the_wait_for_room_keeps_the_margin(tmp_path):
    """S2: 3500 MB free fits the 3134 MB need, but not with the 600 MB margin — keep polling until it does."""
    worker = FakeCuda(free=(2000, 3500, 6000))
    share, tm, worker, lm, st = build(tmp_path, worker=worker)
    token = await tm.begin_run(tm.config())
    assert token["gpu"]["free_after_mb"] == 6000
    await tm.end_run(token)


async def test_lm_models_says_null_for_an_age_it_never_saw(tmp_path):
    """QA BUG-3: an instance already resident before our first read has no known age — null, not the clock."""
    lm = FakeLm({"hermes-4b": 3_000_000_000}, loaded={"hermes-4b": ["owner-1"]})
    share, tm, worker, lm, st = build(tmp_path, lm=lm)
    rows = await share.lm_models()
    assert rows[0]["loaded"][0]["loaded_sec"] is None
    await share.snapshot(share.domain_for(None, LM_URL))            # the domain has now been read once
    lm.loaded["hermes-4b"].append("owner-2")                         # a new instance appears after that read
    await share.snapshot(share.domain_for(None, LM_URL))
    ages = {i["instance_id"]: i["loaded_sec"] for i in (await share.lm_models())[0]["loaded"]}
    assert ages["owner-1"] is None and isinstance(ages["owner-2"], float) and ages["owner-2"] >= 0
