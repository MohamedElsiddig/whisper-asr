"""P3.7 (decisions 24/26): model choice per job / live / setting, A/B compare variants, worker setup status."""
import asyncio
import json
import os

import pytest

from whisper_app.models import MODELS, ModelInvalid, check_model, lenient, repo_for, retired, used_name
from whisper_app.variants import word_diff

TURBO = MODELS["turbo"]
OTHER = "large-v3-turbo-ar"             # the second model a Mac can run


def by_model(audio_sec, model):
    """The fake worker 'hears' slightly differently per model (a name and one word)."""
    if model == OTHER:
        return [{"start": 0.0, "end": 1.5, "text": "Sami wants access"}, {"start": 1.5, "end": 2.9, "text": "to GoDaddy now"}]
    return [{"start": 0.0, "end": 1.5, "text": "Salmon wants access"}, {"start": 1.5, "end": 2.9, "text": "to GoDaddy"}]


@pytest.fixture
async def mh(make_harness, fake_worker):
    fake_worker.segments_fn = by_model
    fake_worker.ar_listed = True
    fake_worker.installed = {TURBO, OTHER}
    return await make_harness()


async def done(h, wav, **form):
    job = await h.upload(wav, **form)
    return await h.wait_status(job["id"])


# ---------------------------------------------------------------- choice
RETIRED_NAMES = ["large-v3", "Large-V3", "whisper-large-v3", "mlx-community/whisper-large-v3-mlx",
                 "Systran/faster-whisper-large-v3", "parakeet", "parakeet-v2", "parakeet-tdt-0.6b-v2",
                 "istupakov/parakeet-tdt-0.6b-v2-onnx", "mlx-community/parakeet-tdt-0.6b-v2",
                 "nvidia/parakeet-tdt-0.6b-v2"]


@pytest.mark.parametrize("name", RETIRED_NAMES)
def test_retired_names_run_cohere_or_turbo(name):
    assert retired(name) and retired(f" {name} ")
    assert check_model(name, allow_cohere=True) == "cohere" and check_model(name) == "turbo"
    assert lenient(name, "turbo", allow_cohere=True) == "cohere"


def test_model_names():
    for v in ("large-v3-turbo", "whisper-large-v3-turbo", "large-v3-turbo-ar",
              "oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2", None, 3, ""):
        assert not retired(v), v
    assert check_model("", "turbo") == "turbo" and check_model("large-v3-turbo") == "turbo"
    assert check_model("large-v3-turbo-ar", allow_ar=True) == "turbo-ar"
    with pytest.raises(ModelInvalid):
        check_model("large-v2", "turbo")
    assert lenient("whisper-1", "turbo") == "turbo"
    native, oai = {"kind": "native", "model": None}, {"kind": "openai_compatible", "model": "whisper-large-v3"}
    assert repo_for(native, "turbo") == TURBO and repo_for(oai, "turbo") is None
    assert used_name(native, "turbo") == "turbo" and used_name(oai, "turbo") == "whisper-large-v3"


async def test_settings_models(h):
    s = (await h.client.get("/api/settings")).json()
    assert s["final_model"] == "turbo" and s["live_model"] == "turbo" and "parakeet_fallback_model" not in s
    r = await h.client.put("/api/settings", json={"final_model": "cohere", "live_model": "cohere"})
    assert r.json()["final_model"] == "cohere" and r.json()["live_model"] == "cohere"
    for bad in ({"final_model": "tiny"}, {"live_model": None}, {"final_model": None},
                {"final_model": "large-v3"}, {"live_model": "parakeet-v2"}):
        assert (await h.client.put("/api/settings", json=bad)).status_code == 422, bad


async def test_job_model_per_upload_and_default(mh, wav):
    w = mh.worker
    j = await done(mh, wav, model="turbo-ar")
    assert j["model"] == "turbo-ar" and j["model_requested"] == "turbo-ar"
    assert {c["model"] for c in w.calls} == {OTHER}
    j = await done(mh, wav)
    assert j["model"] == "turbo" and w.calls[-1]["model"] == TURBO
    msg = mh.svc.docs.user_message(mh.svc.store.row(j["id"]), "srs")
    assert "Transcribed by: Whisper large-v3-turbo · Apple M5 Max (MLX)" in msg      # documents' machine label
    await mh.client.put("/api/settings", json={"final_model": "cohere"})             # the Mac has no Cohere
    j = await done(mh, wav)
    assert j["model"] == "turbo" and j["model_requested"] == "cohere" and "isn't available" in j["model_note"]
    j = await done(mh, wav, model="large-v3")                                       # a retired name: same route
    assert j["model"] == "turbo" and "isn't available" in j["model_note"]
    with open(wav, "rb") as f:
        r = await mh.client.post("/api/jobs", files={"file": ("x.wav", f, "audio/wav")}, data={"model": "tiny"})
    assert r.status_code == 422


async def test_retry_keeps_model(mh, wav):
    j = await done(mh, wav, model="turbo-ar")
    r = await mh.client.post(f"/api/jobs/{j['id']}/retry")
    assert r.json()["model_requested"] == "turbo-ar"


async def test_v1_and_mcp_retired_names_run_turbo_on_the_mac(mh, wav, host):
    for name in ("large-v3", "parakeet", "whisper-1"):
        with open(wav, "rb") as f:
            r = await mh.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                     data={"model": name, "response_format": "verbose_json"})
        assert r.status_code == 200 and mh.worker.calls[-1]["model"] == TURBO, name
    from whisper_app.mcp_tools import LocalBackend
    (host / "Downloads" / "m.wav").write_bytes(open(wav, "rb").read())
    out = await LocalBackend(mh.svc)._transcribe(path="~/Downloads/m.wav", language="auto", prompt="", ctx=None,
                                                 model="large-v3")
    assert out["model"] == "turbo" and mh.worker.calls[-1]["model"] == TURBO


async def test_live_model_setting_and_override(mh):
    import numpy as np
    pcm = np.full(4 * 16000, 0.1, dtype="<f4").tobytes()
    r = await mh.client.post("/api/live/sessions", json={"channels": 1, "language": "en"})
    assert r.json()["model"] == "turbo"
    await mh.client.post(f"/api/live/sessions/{r.json()['session_id']}/audio?t0=0", content=pcm)
    assert mh.worker.calls[-1]["model"] == TURBO
    await mh.client.put("/api/settings", json={"live_model": "cohere"})
    r = await mh.client.post("/api/live/sessions", json={})
    assert r.status_code == 201 and r.json()["model"] == "turbo"        # a default, not a pick: Turbo, no error
    r = await mh.client.post("/api/live/sessions", json={"model": "large-v3"})
    assert r.status_code == 409 and r.json()["reason"] == "model_missing"        # an explicit pick: no swap
    assert (await mh.client.post("/api/live/sessions", json={"model": "x"})).status_code == 422


async def test_native_worker_models_endpoint(h):
    wid = h.svc.workers.default()["id"]
    r = (await h.client.get(f"/api/workers/{wid}/models")).json()
    assert r["models"] == [TURBO] and r["detail"][0]["present"] is True and r["models_root_kind"] == "lmstudio"
    h.worker.installed = {TURBO}
    h.svc.pool.forget_probe(wid)
    assert (await h.client.get(f"/api/workers/{wid}/models")).json()["models"] == [TURBO]


# ---------------------------------------------------------------- A/B compare
async def wait_variants(h, jid, n=1, timeout=10.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        v = (await h.client.get(f"/api/jobs/{jid}/variants")).json()
        if sum(x["status"] == "done" for x in v["variants"]) >= n and not v["runs"]:
            return v
        assert asyncio.get_running_loop().time() < deadline, v
        await asyncio.sleep(0.02)


async def test_compare_stores_a_variant_without_touching_the_main(mh, wav):
    j = await done(mh, wav)
    main_before = (await mh.client.get(f"/api/jobs/{j['id']}")).json()["segments"]
    n_jobs = len((await mh.client.get("/api/jobs")).json()["items"])
    r = await mh.client.post(f"/api/jobs/{j['id']}/compare", json={"model": "turbo-ar"})
    assert r.status_code == 202 and r.json()["status"] == "queued" and r.json()["model"] == "turbo-ar"
    assert set(r.json()) >= {"model", "status", "progress", "eta_sec", "processing_sec", "speed_x", "error"}
    v = await wait_variants(mh, j["id"])
    assert v["main"]["model"] == "turbo" and v["main"]["is_original"] is True
    var = v["variants"][0]
    assert var["model"] == "turbo-ar" and var["status"] == "done" and var["source"] == "compare"
    assert var["speed_x"] is not None and var["progress"] == 1.0
    assert [s["text"] for s in var["segments"]] == ["Sami wants access", "to GoDaddy now"]
    assert var["transcribed_by"].startswith("Whisper Whisper Turbo · Arabic dialects · ")
    d = var["diff"]
    assert d["words_main"] == 5 and d["words_variant"] == 6 and d["diff_pct"] == pytest.approx(33.3, abs=0.1)
    assert d["names_changed"] == 1 and d["names"][0]["main"] == "Salmon" and d["names"][0]["variant"] == "Sami"
    assert (await mh.client.get(f"/api/jobs/{j['id']}")).json()["segments"] == main_before   # untouched
    assert len((await mh.client.get("/api/jobs")).json()["items"]) == n_jobs                  # run is hidden
    assert mh.svc.db.one("SELECT COUNT(*) AS n FROM jobs WHERE parent_id IS NOT NULL")["n"] == 0  # run removed
    # the compare used the parent's language (fixed) and the large model only
    assert mh.worker.calls[-1]["model"] == OTHER and mh.worker.calls[-1]["language"] == "ar"


async def test_compare_rules(mh, wav):
    c = mh.client
    j = await done(mh, wav)
    assert (await c.post(f"/api/jobs/{j['id']}/compare", json={"model": "turbo"})).status_code == 409
    assert (await c.post(f"/api/jobs/{j['id']}/compare", json={"model": "tiny"})).status_code == 422
    assert (await c.post("/api/jobs/nope/compare", json={"model": "turbo-ar"})).status_code == 404
    mh.worker.gate = asyncio.Event()
    assert (await c.post(f"/api/jobs/{j['id']}/compare", json={"model": "turbo-ar"})).status_code == 202
    r = await c.post(f"/api/jobs/{j['id']}/compare", json={"model": "turbo-ar"})
    assert r.status_code == 409 and "already" in r.json()["error"]
    lst = (await c.get(f"/api/jobs/{j['id']}/variants")).json()
    assert lst["runs"][0]["model"] == "turbo-ar" and lst["runs"][0]["status"] in ("queued", "running")
    assert lst["variants"] == lst["runs"]                                       # in-progress Variant entries
    assert (await c.post(f"/api/jobs/{j['id']}/variants/turbo-ar/use")).status_code == 409   # not finished
    mh.worker.gate.set()
    mh.worker.gate = None
    await wait_variants(mh, j["id"])
    gone = await done(mh, wav)
    mh.svc.store.update(gone["id"], audio_available=0)
    r = await c.post(f"/api/jobs/{gone['id']}/compare", json={"model": "turbo-ar"})
    assert r.status_code == 409 and "audio" in r.json()["error"]


async def test_use_variant_swaps_and_keeps_the_original(mh, wav):
    c = mh.client
    j = await done(mh, wav)
    await c.post(f"/api/jobs/{j['id']}/compare", json={"model": "turbo-ar"})
    await wait_variants(mh, j["id"])
    r = await c.post(f"/api/jobs/{j['id']}/variants/turbo-ar/use")
    assert r.status_code == 200, r.text
    assert r.json()["model"] == "turbo-ar" and r.json()["previous_model"] == "turbo"
    job = (await c.get(f"/api/jobs/{j['id']}")).json()
    assert [s["text"] for s in job["segments"]] == ["Sami wants access", "to GoDaddy now"]
    assert job["transcribed_by"].startswith("Whisper Whisper Turbo · Arabic dialects · ")
    v = (await c.get(f"/api/jobs/{j['id']}/variants")).json()
    assert v["main"]["is_original"] is False
    assert [(x["model"], x["source"], x["is_original"]) for x in v["variants"]] == [("turbo", "previous", True)]
    assert [s["text"] for s in v["variants"][0]["segments"]] == ["Salmon wants access", "to GoDaddy"]
    r = await c.post(f"/api/jobs/{j['id']}/compare", json={"model": "turbo"})
    assert r.status_code == 409 and "original" in r.json()["error"]                # never overwritten
    r = await c.post(f"/api/jobs/{j['id']}/variants/turbo/use")          # and back
    assert r.json()["model"] == "turbo"
    v = (await c.get(f"/api/jobs/{j['id']}/variants")).json()
    assert v["main"]["is_original"] is True and v["variants"][0]["model"] == "turbo-ar"
    assert (await c.post(f"/api/jobs/{j['id']}/variants/turbo/use")).status_code == 404
    assert (await c.post(f"/api/jobs/{j['id']}/variants/tiny/use")).status_code == 422


async def test_use_reapplies_filters(mh, wav):
    """A variant line that is a credit at the chunk end is filtered once it becomes the main transcript."""
    c = mh.client
    j = await done(mh, wav)
    mh.worker.segments_fn = lambda sec, model: [{"start": 0.0, "end": 1.0, "text": "Hello"},
                                                {"start": 1.5, "end": 2.9, "text": "ترجمة نانسي قنقر"}]
    await mh.client.put("/api/settings", json={"filler_filter": False})
    await c.post(f"/api/jobs/{j['id']}/compare", json={"model": "turbo-ar"})
    v = await wait_variants(mh, j["id"])
    assert len(v["variants"][0]["segments"]) == 2                                   # stored with filters off
    await mh.client.put("/api/settings", json={"filler_filter": True})
    r = (await c.post(f"/api/jobs/{j['id']}/variants/turbo-ar/use")).json()
    assert r["refilter"]["filtered"] == 1
    assert [s["text"] for s in (await c.get(f"/api/jobs/{j['id']}")).json()["segments"]] == ["Hello"]


async def test_delete_job_removes_variants_and_runs(mh, wav):
    j = await done(mh, wav)
    await mh.client.post(f"/api/jobs/{j['id']}/compare", json={"model": "turbo-ar"})
    await wait_variants(mh, j["id"])
    mh.worker.gate = asyncio.Event()                       # a second run still queued/running at delete time
    mh.svc.db.execute("UPDATE variants SET model='x' WHERE job_id=?", (j["id"],))
    await mh.client.post(f"/api/jobs/{j['id']}/compare", json={"model": "turbo-ar"})
    assert (await mh.client.delete(f"/api/jobs/{j['id']}")).status_code == 204
    mh.worker.gate.set()
    await asyncio.sleep(0.1)
    db = mh.svc.db
    assert db.one("SELECT COUNT(*) AS n FROM variants")["n"] == 0
    assert db.one("SELECT COUNT(*) AS n FROM jobs WHERE parent_id IS NOT NULL")["n"] == 0


def test_word_diff_summary():
    a = [{"start": 0, "text": "We met Omar at GoDaddy."}, {"start": 5, "text": "The budget is fine."}]
    b = [{"start": 0, "text": "We met Omer at GoDaddy"}, {"start": 5, "text": "The budget is fine"}]
    d = word_diff(a, b)
    assert d["diff_pct"] == pytest.approx(11.1, abs=0.1) and d["changed_words"] == 1
    assert d["names"] == [{"t": 0, "main": "Omar", "variant": "Omer"}] and d["changes"][0]["t"] == 0
    assert word_diff(a, a)["diff_pct"] == 0 and word_diff([], [])["diff_pct"] == 0
    ar = word_diff([{"start": 0, "text": "اجتماع مع سلمان اليوم"}], [{"start": 0, "text": "اجتماع مع سليمان اليوم"}])
    assert ar["names_changed"] == 1                                              # rare token (no capitals in Arabic)


# ---------------------------------------------------------------- fresh-Mac setup status
async def test_setup_status_from_file_and_first_answer(make_harness, settings, fake_worker, tmp_path):
    status = tmp_path / "worker-setup.json"
    fake_worker.online = False                           # a fresh Mac: no worker has ever answered
    h = await make_harness(settings_override=settings.model_copy(update={"worker_setup_file": str(status)}))
    snap = (await h.client.get("/api/health")).json()
    assert snap["setup_detail"]["status"] == "missing" and snap["error"] == "worker_not_setup"
    assert snap["worker"]["setup"] == "missing" and snap["setup_detail"]["steps"] == ["make setup-worker", "make up"]
    # offline: the models are still listed, with their download size (the UI's Models section needs a number)
    assert [(m["key"], m["installed"], m["size_bytes"] > 1e9) for m in snap["worker"]["models"]] == [
        ("turbo", False, True)]
    mac = (await h.client.get("/api/workers")).json()
    mac = mac if isinstance(mac, list) else mac.get("items", mac.get("workers"))
    assert mac[0]["status"] == "not_set_up"
    status.write_text(json.dumps({"status": "missing", "env": "/x/run/worker-env", "reason": "no env",
                                  "checked_at": "2026-10-22T10:00:00Z"}))
    snap = (await h.client.get("/api/health")).json()
    assert snap["setup_detail"]["file_status"] == "missing" and snap["setup_detail"]["reason"] == "no env"
    status.write_text(json.dumps({"status": "ready", "env": "/x/run/worker-env"}))
    fake_worker.online = True
    snap = (await h.client.get("/api/health")).json()
    assert snap["setup_detail"]["status"] == "ready" and snap["setup_detail"]["ever_answered"] is True
    assert snap["worker"]["setup"] == "ready"
    fake_worker.online = False                           # later offline: just offline, not "not set up"
    snap = (await h.client.get("/api/health")).json()
    assert snap["setup_detail"]["status"] != "missing" and snap["error"] == "worker_offline"
    status.write_text("{bad json")
    assert (await h.client.get("/api/health")).status_code == 200
    assert os.path.exists(status)


async def test_app_only_mode(make_harness, settings, fake_worker, tmp_path):
    """Decision 27: SETUP_MODE=app-only: no local worker by choice. Not "setup needed", no error noise on This Mac,
    and healthy as soon as another worker is ready."""
    import httpx
    from test_workers import FakeSTT
    fake_worker.online = False
    h = await make_harness(worker_transport=httpx.MockTransport(FakeSTT()), settings_override=settings.model_copy(
        update={"worker_setup_file": str(tmp_path / "none.json"), "setup_mode": "app-only"}))
    snap = (await h.client.get("/api/health")).json()
    assert snap["setup_detail"]["status"] == "app-only" and snap["setup_detail"]["mode"] == "app-only"
    assert snap["worker"]["setup"] == "app-only" and snap["setup_detail"]["steps"] == []
    assert (snap["status"], snap["error"]) == ("worker_offline", "worker_offline")     # nothing can take jobs yet
    mac = (await h.client.get("/api/workers")).json()
    mac = mac if isinstance(mac, list) else mac.get("items", mac.get("workers"))
    assert (mac[0]["status"], mac[0]["error"], mac[0]["status_note"]) == ("not_set_up", None, "app-only mode")
    r = await h.client.post("/api/workers", json={"name": "Laptop", "kind": "openai_compatible",
                                                  "url": "http://192.168.1.50:9000/v1"})
    assert r.status_code == 201, r.text
    await h.svc.health.tick()
    snap = (await h.client.get("/api/health")).json()
    assert (snap["status"], snap["error"], snap["workers_ready"]) == ("healthy", None, 1)


async def test_app_only_from_status_file(make_harness, settings, fake_worker, tmp_path):
    status = tmp_path / "worker-setup.json"
    status.write_text(json.dumps({"status": "app-only", "env": "/x", "reason": "app-only mode"}))
    fake_worker.online = False
    h = await make_harness(settings_override=settings.model_copy(update={"worker_setup_file": str(status)}))
    snap = (await h.client.get("/api/health")).json()
    assert snap["worker"]["setup"] == "app-only" and snap["error"] != "worker_not_setup"


# ---------------------------------------------------------------- alignment with the UI (P3.7)
async def test_delete_variant_but_never_the_original(mh, wav):
    c = mh.client
    j = await done(mh, wav)
    await c.post(f"/api/jobs/{j['id']}/variants", json={"model": "turbo-ar"})       # the UI's route
    await wait_variants(mh, j["id"])
    assert (await c.delete(f"/api/jobs/{j['id']}/variants/turbo-ar")).status_code == 204
    assert (await c.get(f"/api/jobs/{j['id']}/variants")).json()["variants"] == []
    assert (await c.delete(f"/api/jobs/{j['id']}/variants/turbo-ar")).status_code == 404
    await c.post(f"/api/jobs/{j['id']}/variants", json={"model": "turbo-ar"})
    await wait_variants(mh, j["id"])
    await c.post(f"/api/jobs/{j['id']}/variants/turbo-ar/use")
    r = await c.delete(f"/api/jobs/{j['id']}/variants/turbo")                       # the original
    assert r.status_code == 409 and "original" in r.json()["error"]


async def test_model_not_downloaded(mh, wav):
    w, c = mh.worker, mh.client
    w.installed = {TURBO}
    mh.svc.pool.forget_probe(mh.svc.workers.default()["id"])
    with open(wav, "rb") as f:
        r = await c.post("/api/jobs", files={"file": ("x.wav", f, "audio/wav")}, data={"model": "turbo-ar"})
    assert r.status_code == 409 and "isn't downloaded" in r.json()["error"]
    j = await done(mh, wav)
    r = await c.post(f"/api/jobs/{j['id']}/variants", json={"model": "turbo-ar"})
    assert r.status_code == 409 and "isn't downloaded" in r.json()["error"]
    h = (await c.get("/api/health")).json()
    assert [(m["key"], m["installed"]) for m in h["worker"]["models"]] == [("turbo", True)]
    assert h["status"] == "healthy"                                                  # the worker itself is fine
    # the worker says it isn't installed (e.g. deleted after the probe): the job fails clearly, the worker stays ready
    w.installed = {TURBO, OTHER}
    mh.svc.pool.forget_probe(mh.svc.workers.default()["id"])
    job = await mh.upload(wav, model="turbo-ar")
    w.installed = {TURBO}
    job = await mh.wait_status(job["id"])
    assert job["status"] == "failed" and "isn't downloaded on This Mac" in job["error"]
    assert (await c.get("/api/health")).json()["status"] == "healthy"
    assert (await done(mh, wav))["status"] == "done"


async def test_health_models_shape_and_live_delay(mh):
    import numpy as np
    h = (await mh.client.get("/api/health")).json()["worker"]
    assert h["models_dir"] == "/Users/test/.lmstudio/models" and h["lmstudio"] is True and h["setup"] == "ready"
    m = {x["key"]: x for x in h["models"]}
    assert m["turbo"]["model_id"] == TURBO and m["turbo"]["installed"] and m["turbo"]["live_delay_sec"] is None
    assert set(m["turbo"]) >= {"key", "model_id", "size_bytes", "installed", "download", "live_delay_sec"}
    sid = (await mh.client.post("/api/live/sessions", json={})).json()["session_id"]
    await mh.client.post(f"/api/live/sessions/{sid}/audio?t0=0", content=np.full(64000, 0.1, "<f4").tobytes())
    m = {x["key"]: x for x in (await mh.client.get("/api/health")).json()["worker"]["models"]}
    assert 4.0 <= m["turbo"]["live_delay_sec"] < 5.0                                 # balanced step 4 s


async def test_pre_p37_worker_only_runs_its_own_model(mh, wav):
    """Until the worker is restarted on the P3.7 code it ignores X-Options `model`: other models are refused,
    never silently transcribed with Turbo."""
    mh.worker.legacy = True
    mh.svc.pool.forget_probe(mh.svc.workers.default()["id"])
    with open(wav, "rb") as f:
        r = await mh.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data={"model": "turbo-ar"})
    assert r.status_code == 422 and "isn't available" in r.json()["error"]
    assert (await done(mh, wav, model="turbo"))["status"] == "done"
