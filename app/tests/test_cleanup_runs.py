"""#46 (approved 2026-10-26): one cleaned copy + a metadata-only run log.

Covers the backend half of 46c–46g: a per-run text model that never writes the saved setting, the run log
and its attribution (a failed re-run never claims the copy), a non-destructive cancel, the three stale
reasons, the additive migration, and the invariant that no clean-up path ever writes `segments`.

The text model is always a fake (no network, no paid call); the job is a real upload through the FakeWorker.
"""
import asyncio
import hashlib
import json
import re

import httpx

from whisper_app.cleanup import CleanupService, FAILED_MESSAGE, STALE_EDITS, STALE_FILTER, STALE_TRANSCRIPT
from whisper_app.db import Database
from whisper_app.jobs import JobStore
from whisper_app.models import MODELS
from whisper_app.text_models import TextModelError
from whisper_app.worker_client import WorkerOffline


# ---------------------------------------------------------------- helpers
def set_segments(h, lines):
    """Deterministic transcript lines for the FakeWorker (one segment per line)."""
    h.worker.segments = [{"start": float(i), "end": i + 0.5, "text": text} for i, text in enumerate(lines)]


def text_model(transform=lambda text: text, record=None, fail=False):
    """A fake text model: re-numbers the lines it received, after `transform`, and records its call kwargs."""
    async def generate(system, user, max_tokens=None, timeout=None, **kw):
        if record is not None:
            record.append(kw)
        if fail:
            raise TextModelError(502, "the text model stopped answering")
        out = []
        for line in user.splitlines():
            m = re.match(r"^\[(\d+)\] (.*)$", line)
            if m:
                out.append(f"[{m.group(1)}] {transform(m.group(2))}")
        return "\n".join(out)
    return generate


def blocked(gate):
    async def generate(system, user, max_tokens=None, timeout=None, **kw):
        await gate.wait()
        return "[1] never stored"
    return generate


def local_server(*models):
    """A mock LM Studio/Ollama `/v1/models` answer (the override's probe). No network."""
    def handler(request):
        return httpx.Response(200, json={"data": [{"id": m} for m in models]})
    return httpx.MockTransport(handler)


async def finished_job(h, wav, lines, language="en"):
    set_segments(h, lines)
    job = await h.upload(wav, language=language)
    return await h.wait_status(job["id"])


async def run_cleanup(h, job_id, body=None, expect=202):
    r = await h.client.post(f"/api/jobs/{job_id}/cleanup", json=body)
    assert r.status_code == expect, r.text
    if expect != 202:
        return r
    return await h.svc.cleanup.wait(job_id)


async def saved_model(h, model="qwen2.5-7b-instruct", source="lmstudio"):
    r = await h.client.put("/api/textmodel", json={"source": source, "model": model})
    assert r.status_code == 200, r.text


def gpu_block_missing_7b(h):
    """The owner's 8 GB card: the default Mac block, as VRAM, with the 7B row refused by the worker."""
    block = dict(h.worker._text_block())
    block.update(total_mb=8188, mem_kind="vram", band="swap", gpu_name="NVIDIA GeForce RTX 4070 Laptop GPU")
    block["models"] = [dict(m) for m in block["models"]]
    block["models"].append({"id": "text-qwen2.5-7b-q4", "label": "qwen2.5-7b-instruct", "quant": "Q4_K_M",
                            "default": False, "allowed": False, "min_total_mb": 16000, "installed": False,
                            "download": {"status": "idle", "bytes": 0, "total": None, "error": None}})
    return block


# ---------------------------------------------------------------- 46c: the per-run model
async def test_a_per_run_model_is_used_and_never_saved(h, wav, monkeypatch):
    """46c: the override is what the run calls, and `GET /api/textmodel` is byte-identical afterwards."""
    job = await finished_job(h, wav, ["hello GoDaddy", "the budget line"])
    await saved_model(h)                                     # saved: LM Studio · qwen2.5-7b-instruct
    before = await h.client.get("/api/textmodel")
    assert before.json()["model"] == "qwen2.5-7b-instruct"
    monkeypatch.setattr(h.svc.text_models, "http_transport",
                        local_server("qwen2.5-7b-instruct", "qwen2.5-3b-instruct"))
    calls = []
    monkeypatch.setattr(h.svc.text_models, "generate", text_model(str.upper, record=calls))

    done = await run_cleanup(h, job["id"], {"source": "lmstudio", "model": "qwen2.5-3b-instruct"})
    assert done["cleanup"]["status"] == "done"
    # the run really called the picked model
    assert calls and calls[0]["config"]["source"] == "lmstudio"
    assert calls[0]["config"]["model"] == "qwen2.5-3b-instruct"
    detail = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert detail["cleanup"]["copy"]["model"] == "qwen2.5-3b-instruct"
    runs = (await h.client.get(f"/api/jobs/{job['id']}/cleanup")).json()["runs"]
    assert runs[0]["model"] == "qwen2.5-3b-instruct" and runs[0]["status"] == "done"
    # ... and the saved choice was never touched (byte-identical answer, no write)
    after = await h.client.get("/api/textmodel")
    assert after.json() == before.json()


async def test_no_override_keeps_the_saved_model_and_adds_no_probe(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    calls = []
    probes = []
    monkeypatch.setattr(h.svc.text_models, "generate", text_model(lambda t: t.upper(), record=calls))
    monkeypatch.setattr(h.svc.text_models, "probe",
                        lambda source, refresh=False: probes.append(source))   # any probe would be a test failure
    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "done" and probes == []
    assert calls and "config" not in calls[0]                # today's call shape, the saved settings decide
    assert done["cleanup"]["copy"]["model"] == "qwen2.5-7b-instruct"


async def test_the_per_run_body_is_validated(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    calls = []
    monkeypatch.setattr(h.svc.text_models, "generate", text_model(record=calls))
    # a base URL is never overridable per run (it is changed in System → Text & documents)
    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup", json={"base_url": "http://h:1234/v1"})
    assert r.status_code == 422 and "base_url" in r.json()["error"]
    assert (await h.client.post(f"/api/jobs/{job['id']}/cleanup", json={"source": "nope"})).status_code == 422
    # an unknown provider, a provider on a non-cloud source, and an unknown built-in key
    assert (await h.client.post(f"/api/jobs/{job['id']}/cleanup",
                                json={"source": "cloud", "provider_id": "nope"})).status_code == 422
    assert (await h.client.post(f"/api/jobs/{job['id']}/cleanup",
                                json={"source": "lmstudio", "provider_id": "x"})).status_code == 422
    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup", json={"source": "builtin", "model": "9b"})
    assert r.status_code == 422 and "unknown built-in model" in r.json()["error"]
    assert calls == [] and h.worker.text_calls == []        # nothing ran, nothing left the machine


async def test_a_local_model_the_server_does_not_offer_is_409(h, wav, monkeypatch):
    """The override is checked against the server's own model list before the run starts."""
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    monkeypatch.setattr(h.svc.text_models, "http_transport", local_server("qwen2.5-7b-instruct"))
    calls = []
    monkeypatch.setattr(h.svc.text_models, "generate", text_model(record=calls))
    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup",
                            json={"source": "lmstudio", "model": "not-there"})
    assert r.status_code == 409 and "doesn't list" in r.json()["error"]
    assert calls == []
    detail = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert detail["cleanup"] is None                          # no row, no run


async def test_cloud_consent_follows_the_resolved_source(h, wav, monkeypatch):
    """46c: the cloud is confirmed for the source the run will actually use, never for the saved one."""
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)                                      # saved: LM Studio
    row = h.svc.providers.create(kind="openai_compatible", base_url="http://p.local/v1", model="deepseek",
                                 api_key="k")
    calls = []
    monkeypatch.setattr(h.svc.text_models, "generate", text_model(record=calls))

    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup", json={"source": "cloud"})
    assert r.status_code == 409 and "off" in r.json()["error"]          # the switch is still off
    await h.client.put("/api/textmodel", json={"cloud_allowed": True})
    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup", json={"source": "cloud"})
    assert r.status_code == 409 and "Confirm" in r.json()["error"]      # the resolved source is cloud
    assert calls == []                                                  # nothing left the machine
    done = await run_cleanup(h, job["id"], {"source": "cloud", "provider_id": row["id"], "confirm_cloud": True})
    assert done["cleanup"]["copy"]["source"] == "cloud"
    assert done["cleanup"]["copy"]["provider_id"] == row["id"]
    assert done["cleanup"]["copy"]["model"] == "deepseek"
    # the saved source is still LM Studio, and no consent was written anywhere
    assert (await h.client.get("/api/textmodel")).json()["source"] == "lmstudio"


async def test_builtin_seven_b_is_refused_with_the_cards_sentence(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    block = gpu_block_missing_7b(h)
    # a #47 registry key on the refused row: this block lists no `3.5-2b`, so nothing is migrated here (C1);
    # the row carries the key a registry-aware worker publishes
    block["models"][-1] = {**block["models"][-1], "key": "3.5-9b"}
    h.worker.text_block = block
    await h.svc.health.refresh()               # the app reads the worker's last /health block
    # #47/Q2 = A: the blocked row can be **saved** (with its warning); the clean-up that uses the saved choice
    # refuses it, while an explicit per-run pick is the worker's own call (`run_config` adds `risk`/`warning`).
    r = await h.client.put("/api/textmodel", json={"source": "builtin", "builtin_model": "3.5-9b"})
    assert r.status_code == 200, r.text
    assert r.json()["builtin"]["model"] == "3.5-9b"
    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup")
    assert r.status_code == 409
    # #47c: the sentence names the row's label (never an upper-cased key) and says `at least`
    assert r.json()["error"] == "qwen2.5-7b-instruct needs at least 16 GB VRAM — this card has 8.0 GB."
    # the 3B is installed on this fake worker: that pick runs, and it is the worker's own model id
    h.worker.text_reply = "[1] Hello GoDaddy"
    done = await run_cleanup(h, job["id"], {"source": "builtin", "model": "3b"})
    assert done["cleanup"]["copy"]["model"] == "qwen2.5-3b-instruct"
    assert h.worker.text_calls[0]["model"] == h.worker.text_model


async def test_a_legacy_saved_key_still_runs_on_a_worker_that_lists_it(h, wav):
    """C1 (the Mac, and a CUDA worker that has not been rebuilt): the worker publishes `3b` and no `3.5-2b`, so
    the saved `3b` is kept **and written nowhere** — the clean-up that follows really runs instead of dying on
    `The saved clean-up model (3.5-2b) is not offered by this worker`."""
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)                                     # saved: LM Studio, no built-in choice yet
    r = await h.client.put("/api/textmodel", json={"source": "builtin", "builtin_model": "3b"})
    assert r.status_code == 200, r.text
    b = r.json()["builtin"]
    assert b["model"] == "3b" and b["model_missing"] is False and b["migrated_from"] is None
    assert (await h.client.get("/api/settings")).json()["builtin_model"] == "3b"   # untouched, not migrated
    h.worker.text_reply = "[1] Hello GoDaddy"
    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "done"
    assert done["cleanup"]["copy"]["model"] == "qwen2.5-3b-instruct"
    assert h.worker.text_calls[0]["model"] == h.worker.text_model


async def test_the_picker_can_test_a_row_without_saving_it(h, monkeypatch):
    """The card's Test uses the same `run_config`: one pick, one call, and nothing is stored (#46c)."""
    await saved_model(h)
    before = (await h.client.get("/api/textmodel")).json()
    monkeypatch.setattr(h.svc.text_models, "http_transport",
                        local_server("qwen2.5-7b-instruct", "qwen2.5-3b-instruct"))
    calls = []

    async def ping(system, user, max_tokens=None, timeout=None, **kw):
        calls.append(kw)
        return "OK"
    monkeypatch.setattr(h.svc.text_models, "generate", ping)
    r = await h.client.post("/api/textmodel/test",
                            json={"source": "lmstudio", "model": "qwen2.5-3b-instruct"})
    assert r.status_code == 200 and r.json()["ok"] is True
    assert r.json()["model"] == "qwen2.5-3b-instruct"
    assert calls[0]["config"]["model"] == "qwen2.5-3b-instruct"
    assert (await h.client.get("/api/textmodel")).json() == before


# ---------------------------------------------------------------- 46d/46f: run log + attribution
async def test_a_failed_rerun_never_claims_the_previous_copy(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy", "the budget line"])
    await saved_model(h)
    monkeypatch.setattr(h.svc.text_models, "generate", text_model(lambda t: t.replace("budget", "budgeting")))
    first = await run_cleanup(h, job["id"])
    copy_before = first["cleanup"]["copy"]
    segments_before = (await h.client.get(f"/api/jobs/{job['id']}")).json()["segments_cleaned"]
    assert copy_before["model"] == "qwen2.5-7b-instruct"

    monkeypatch.setattr(h.svc.text_models, "generate", text_model(fail=True))
    done = await run_cleanup(h, job["id"], {"source": "builtin", "model": "3b"})
    assert done["cleanup"]["status"] == "failed" and FAILED_MESSAGE in done["cleanup"]["error"]
    detail = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    # the copy below is still the LM Studio one — status, text, attribution and view switch alike
    assert detail["cleanup"]["copy"] == copy_before
    assert detail["cleanup"]["provider"] == "lmstudio" and detail["cleanup"]["model"] == "qwen2.5-7b-instruct"
    assert detail["segments_cleaned"] == segments_before
    assert detail["cleanup"]["failed_batches"] == 0        # the copy's own count, not the failed attempt's
    assert detail["cleanup"]["mode"] == "original"
    # the failed attempt is its own run row, naming the model that failed
    body = (await h.client.get(f"/api/jobs/{job['id']}/cleanup")).json()
    assert body["runs_total"] == 2
    assert [r["status"] for r in body["runs"]] == ["failed", "done"]
    assert body["runs"][0]["source"] == "builtin" and body["runs"][0]["model"] == "qwen2.5-3b-instruct"
    assert body["runs"][0]["error"]
    assert body["runs"][1]["id"] == copy_before["run_id"]


async def test_the_run_log_is_newest_first_and_never_pruned(h, wav, monkeypatch):
    """A3: every run is kept for the life of the job; the API returns the newest 10 and the total."""
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    monkeypatch.setattr(h.svc.text_models, "generate", text_model())
    for _ in range(12):
        await run_cleanup(h, job["id"])
    body = (await h.client.get(f"/api/jobs/{job['id']}/cleanup")).json()
    assert body["runs_total"] == 12
    assert len(body["runs"]) == 10
    assert all(r["status"] == "done" for r in body["runs"])
    assert body["runs"][0]["id"] == body["copy"]["run_id"]       # the newest run made the copy on screen
    assert [r["started_at"] for r in body["runs"]] == sorted((r["started_at"] for r in body["runs"]),
                                                             reverse=True)
    # the list endpoint stays cheap: no `copy`, no `runs` (one cleanups query, no run queries)
    item = (await h.client.get("/api/jobs")).json()["items"][0]
    assert "copy" not in item["cleanup"] and "runs" not in item["cleanup"]
    # the runs are metadata of the job: they go with it
    assert (await h.client.delete(f"/api/jobs/{job['id']}")).status_code == 204
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM cleanup_runs WHERE job_id=?", (job["id"],))["n"] == 0


# ---------------------------------------------------------------- #47 A: the per-run warning
def blocked_9b(h):
    """The owner's 8 GB card with the 9B row **installed** but refused by the worker's own block: an explicit
    per-run pick of it is the owner's call and carries the worker's sentence (#47/Q2 = A)."""
    block = dict(h.worker._text_block())
    block.update(total_mb=8188, mem_kind="vram", band="swap")
    block["models"] = [dict(m) for m in block["models"]]
    block["models"].append({"id": "text-qwen3.5-9b-q4", "key": "3.5-9b", "label": "qwen3.5-9b-instruct",
                            "default": False, "allowed": False, "min_total_mb": 12000, "installed": True,
                            "download": {"status": "idle", "bytes": 0, "total": None, "error": None}})
    return block


NINE_B_WARNING = "qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB."
NINE_B_PICK = {"source": "builtin", "model": "3.5-9b"}


async def risky_9b(h):
    """The owner's 8 GB card with the 9B row installed but refused, and the worker's sentence it carries."""
    h.worker.text_block = blocked_9b(h)
    await h.svc.health.refresh()
    return NINE_B_WARNING


async def test_a_per_run_warning_is_published_and_a_later_safe_run_clears_it(h, wav, monkeypatch):
    """#47 A: the per-run `risk`/`warning` reach every single-job read (the POST answer, a fresh job read and the
    pair page's poll), a later safe run clears the line (the newest run wins), and the list stays cheap."""
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    sentence = await risky_9b(h)
    h.worker.text_reply = "[1] Hello GoDaddy"

    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup", json={"source": "builtin", "model": "3.5-9b"})
    assert r.status_code == 202, r.text
    posted = r.json()["cleanup"]
    assert (posted["risk"], posted["warning"]) == (True, sentence)
    done = await h.svc.cleanup.wait(job["id"])
    assert done["cleanup"]["status"] == "done"
    assert (done["cleanup"]["risk"], done["cleanup"]["warning"]) == (True, sentence)
    # a reloaded page reads it from the job, and the poll the pair page runs every 1.5 s carries it too
    fresh = (await h.client.get(f"/api/jobs/{job['id']}")).json()["cleanup"]
    assert (fresh["risk"], fresh["warning"]) == (True, sentence)
    poll = (await h.client.get(f"/api/jobs/{job['id']}/cleanup")).json()
    assert (poll["risk"], poll["warning"]) == (True, sentence)
    # the list endpoint stays cheap: no per-job run query, so no `risk`/`warning`/`run` there
    item = (await h.client.get("/api/jobs")).json()["items"][0]
    assert "risk" not in item["cleanup"] and "warning" not in item["cleanup"]
    assert "run" not in item["cleanup"]

    # a later run on a row this card can hold clears the sentence
    h.worker.text_reply = "[1] Hello Godaddy"
    safe = await run_cleanup(h, job["id"], {"source": "builtin", "model": "3b"})
    assert (safe["cleanup"]["risk"], safe["cleanup"]["warning"]) == (False, None)
    fresh = (await h.client.get(f"/api/jobs/{job['id']}")).json()["cleanup"]
    assert (fresh["risk"], fresh["warning"]) == (False, None)
    # ... and deleting the clean-up leaves nothing behind (the runs go with the copy)
    assert (await h.client.delete(f"/api/jobs/{job['id']}/cleanup")).status_code == 204
    assert (await h.client.get(f"/api/jobs/{job['id']}")).json()["cleanup"] is None


async def test_a_normal_run_publishes_no_warning(h, wav, monkeypatch):
    """The normal case is always present: `risk: false, warning: null`, never absent."""
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    monkeypatch.setattr(h.svc.text_models, "generate", text_model())
    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup")
    assert r.status_code == 202, r.text
    assert (r.json()["cleanup"]["risk"], r.json()["cleanup"]["warning"]) == (False, None)
    done = await h.svc.cleanup.wait(job["id"])
    assert "risk" in done["cleanup"] and "warning" in done["cleanup"]
    assert (done["cleanup"]["risk"], done["cleanup"]["warning"]) == (False, None)
    # the newest run is always published with its own model and status (stage A1, W1)
    assert done["cleanup"]["run"] == {"model": "qwen2.5-7b-instruct", "provider": "lmstudio",
                                      "status": "done"}


def test_a_cleanup_row_without_a_run_publishes_the_empty_run_shape(tmp_path):
    """W1: `run` is always present on a single-job read — the empty shape when this job has no run row."""
    db = Database(str(tmp_path / "e.db"))
    svc = CleanupService(db, JobStore(db, 1.0), None, lambda _jid: None)
    db.execute("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, model, created_at)"
               " VALUES('J3','a.wav','upload',10,'en','done','turbo','2026-10-20T10:00:00Z')")
    db.execute("INSERT INTO cleanups(job_id, status, created_at, updated_at)"
               " VALUES('J3','failed','2026-10-20T10:00:00Z','2026-10-20T10:00:00Z')")
    c = svc.summary("J3")
    assert c["run"] == {"model": None, "provider": None, "status": None}
    assert (c["risk"], c["warning"]) == (False, None)
    db.close()


async def test_a_failed_risky_run_publishes_no_warning(h, wav, monkeypatch):
    """W2: a risky attempt that fails keeps its row (and its own error) but never leaves the sentence on the
    page for ever — `risk: false, warning: null`, while `run.status` still reports the attempt as failed."""
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    await risky_9b(h)
    monkeypatch.setattr(h.svc.text_models, "generate", text_model(fail=True))

    done = await run_cleanup(h, job["id"], NINE_B_PICK)
    c = done["cleanup"]
    assert c["status"] == "failed" and FAILED_MESSAGE in c["error"]
    assert (c["risk"], c["warning"]) == (False, None)      # the failed run's own error tells that story
    assert c["run"] == {"model": "qwen3.5-9b-instruct", "provider": "builtin", "status": "failed"}
    # a reloaded page reads the same thing, and the attempt is still named in the run log
    fresh = (await h.client.get(f"/api/jobs/{job['id']}")).json()["cleanup"]
    assert (fresh["risk"], fresh["warning"]) == (False, None)
    assert fresh["run"]["status"] == "failed"
    runs = (await h.client.get(f"/api/jobs/{job['id']}/cleanup")).json()["runs"]
    assert [r["status"] for r in runs] == ["failed"]
    assert runs[0]["model"] == "qwen3.5-9b-instruct"


async def test_a_cancelled_risky_run_publishes_no_warning(h, wav, monkeypatch):
    """W2: the sentence is published while the risky attempt runs, and gone the moment it is stopped — the
    cancelled run's own row says it was stopped. `run.status` keeps reporting the real status."""
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    sentence = await risky_9b(h)
    gate = asyncio.Event()
    monkeypatch.setattr(h.svc.text_models, "generate", blocked(gate))

    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup", json=NINE_B_PICK)
    assert r.status_code == 202, r.text
    posted = r.json()["cleanup"]
    assert (posted["status"], posted["risk"], posted["warning"]) == ("running", True, sentence)
    assert posted["run"] == {"model": "qwen3.5-9b-instruct", "provider": "builtin", "status": "running"}

    c = (await h.client.post(f"/api/jobs/{job['id']}/cleanup/cancel")).json()["cleanup"]
    gate.set()
    await asyncio.sleep(0.02)
    assert c["status"] == "cancelled"                       # no copy was ever made
    assert (c["risk"], c["warning"]) == (False, None)
    assert c["run"] == {"model": "qwen3.5-9b-instruct", "provider": "builtin", "status": "cancelled"}


async def test_keep_copy_the_run_names_its_own_model(h, wav, monkeypatch):
    """W1: once a copy exists `start()` keeps its `provider`/`model` (the picker's label, `keep_copy`), so the
    newest run publishes its own — a 9B attempt must never read as the 7B copy underneath it."""
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    monkeypatch.setattr(h.svc.text_models, "generate", text_model())
    first = await run_cleanup(h, job["id"])
    assert first["cleanup"]["copy"]["model"] == "qwen2.5-7b-instruct"
    assert first["cleanup"]["run"] == {"model": "qwen2.5-7b-instruct", "provider": "lmstudio",
                                       "status": "done"}

    sentence = await risky_9b(h)
    gate = asyncio.Event()
    monkeypatch.setattr(h.svc.text_models, "generate", blocked(gate))
    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup", json=NINE_B_PICK)
    assert r.status_code == 202, r.text
    c = r.json()["cleanup"]
    # the copy on screen is still the LM Studio one — unchanged behaviour (`keep_copy`), picker label included
    assert c["status"] == "running"
    assert (c["provider"], c["model"]) == ("lmstudio", "qwen2.5-7b-instruct")
    assert c["copy"]["model"] == "qwen2.5-7b-instruct"
    # ... while the newest run names its own model and source, beside that run's own sentence
    assert c["run"] == {"model": "qwen3.5-9b-instruct", "provider": "builtin", "status": "running"}
    assert (c["risk"], c["warning"]) == (True, sentence)
    # a freshly reloaded page reads the same pair
    fresh = (await h.client.get(f"/api/jobs/{job['id']}")).json()["cleanup"]
    assert (fresh["provider"], fresh["model"]) == ("lmstudio", "qwen2.5-7b-instruct")
    assert fresh["run"]["model"] == "qwen3.5-9b-instruct"
    gate.set()
    await h.svc.cleanup.wait(job["id"])


# ---------------------------------------------------------------- the additive migration
def test_the_migration_backfills_one_run_and_is_idempotent(tmp_path):
    """An old DB (no copy_run_id / stale columns / cleanup_runs) gets its copy named once, not twice."""
    path = str(tmp_path / "old.db")
    db = Database(path)
    store = JobStore(db, 1.0)
    CleanupService(db, store, None, lambda _jid: None)
    db.execute("DROP TABLE cleanup_runs")
    for col in ("copy_run_id", "stale_reason", "stale_count"):
        db.execute(f"ALTER TABLE cleanups DROP COLUMN {col}")
    db.execute("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, model, created_at)"
               " VALUES('J1','a.wav','upload',10,'en','done','turbo','2026-10-20T10:00:00Z')")
    db.execute("INSERT INTO cleanups(job_id, status, segments, provider, model, batches, batches_done,"
               " failed_batches, lines_changed, words_changed, error, sec, created_at, updated_at)"
               " VALUES('J1','done',?, 'lmstudio','qwen2.5-7b-instruct',2,2,0,3,5,NULL,4.2,"
               " '2026-10-20T10:01:00Z','2026-10-20T10:02:00Z')",
               (json.dumps([{"idx": 0, "start": 0.0, "end": 1.0, "text": "Hello"}]),))
    db.close()

    db = Database(path)
    store = JobStore(db, 1.0)
    svc = CleanupService(db, store, None, lambda _jid: None)
    row = db.one("SELECT * FROM cleanups WHERE job_id='J1'")
    assert row["copy_run_id"] and row["stale_reason"] is None and row["stale_count"] == 0
    runs = db.all("SELECT * FROM cleanup_runs WHERE job_id='J1'")
    assert len(runs) == 1 and runs[0]["status"] == "done" and runs[0]["id"] == row["copy_run_id"]
    assert runs[0]["model"] == "qwen2.5-7b-instruct" and runs[0]["started_at"] == "2026-10-20T10:01:00Z"
    assert runs[0]["transcript_model"] == "turbo"        # frozen from the job it was aligned to
    assert svc.summary("J1")["copy"]["run_id"] == row["copy_run_id"]
    assert svc.summary("J1")["copy"]["transcript_model"] == "turbo"
    db.close()

    db = Database(path)                                  # a second boot adds nothing
    CleanupService(db, JobStore(db, 1.0), None, lambda _jid: None)
    assert db.one("SELECT COUNT(*) AS n FROM cleanup_runs WHERE job_id='J1'")["n"] == 1
    db.close()


def test_the_run_warning_columns_are_added_to_an_old_db_once(tmp_path):
    """#47 A: an existing `cleanup_runs` (from before the per-run warning) gains `risk`/`warning` with the
    additive migration; an old run reads as the normal case, keeps every other column it had, and a second
    boot changes nothing."""
    path = str(tmp_path / "old.db")
    db = Database(path)
    CleanupService(db, JobStore(db, 1.0), None, lambda _jid: None)
    for col in ("risk", "warning"):                      # the table as a pre-#47 build left it
        db.execute(f"ALTER TABLE cleanup_runs DROP COLUMN {col}")
    db.execute("INSERT INTO jobs(id, filename, source, size_bytes, language_req, status, model, created_at)"
               " VALUES('J2','a.wav','upload',10,'en','done','turbo','2026-10-20T10:00:00Z')")
    db.execute("INSERT INTO cleanup_runs(id, job_id, status, source, model, model_label, batches,"
               " batches_done, failed_batches, lines_changed, words_changed, error, sec, started_at,"
               " finished_at) VALUES('R-old','J2','done','lmstudio','qwen2.5-7b-instruct',"
               " 'qwen2.5-7b-instruct',3,3,1,7,19,'kept',4.5,'2026-10-20T10:00:00Z',"
               " '2026-10-20T10:01:00Z')")
    db.close()

    db = Database(path)
    CleanupService(db, JobStore(db, 1.0), None, lambda _jid: None)
    cols = {r["name"]: r for r in db.all("PRAGMA table_info(cleanup_runs)")}
    assert cols["risk"]["notnull"] == 1 and cols["risk"]["dflt_value"] == "0"
    assert cols["warning"]["notnull"] == 0
    old = db.one("SELECT * FROM cleanup_runs WHERE id='R-old'")
    assert (old["risk"], old["warning"]) == (0, None)    # not a risky run: the line is empty
    # the additive ALTER keeps the row's own values in every other column, exactly as they were
    assert (old["status"], old["source"], old["model"]) == ("done", "lmstudio", "qwen2.5-7b-instruct")
    assert (old["batches"], old["batches_done"], old["failed_batches"]) == (3, 3, 1)
    assert (old["lines_changed"], old["words_changed"], old["error"], old["sec"]) == (7, 19, "kept", 4.5)
    assert (old["started_at"], old["finished_at"]) == ("2026-10-20T10:00:00Z", "2026-10-20T10:01:00Z")
    db.close()

    db = Database(path)                                  # a second boot adds nothing (and keeps the row)
    CleanupService(db, JobStore(db, 1.0), None, lambda _jid: None)
    again = db.all("SELECT * FROM cleanup_runs WHERE id='R-old'")
    assert len(again) == 1 and again[0]["model"] == "qwen2.5-7b-instruct"
    assert (again[0]["risk"], again[0]["warning"]) == (0, None)
    assert {r["name"] for r in db.all("PRAGMA table_info(cleanup_runs)")} >= {"risk", "warning"}
    db.close()


# ---------------------------------------------------------------- 46d/46g: stale reasons
async def test_editing_a_line_marks_stale_and_undo_clears_it(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy", "the budget line"])
    await saved_model(h)
    monkeypatch.setattr(h.svc.text_models, "generate", text_model(lambda t: t.replace("budget", "budgeting")))
    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "done" and done["cleanup"]["stale_reason"] is None

    r = await h.client.patch(f"/api/jobs/{job['id']}/segments/1", json={"text": "the budget items"})
    assert r.status_code == 200, r.text
    detail = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert detail["cleanup"]["status"] == "stale"
    assert detail["cleanup"]["stale_reason"] == STALE_EDITS
    assert detail["cleanup"]["stale_count"] == 1 and detail["cleanup"]["lines_edited"] == 1
    assert detail["cleanup"]["edited_idx"] == [1]        # the pair page marks this row amber (46d)
    assert detail["segments_cleaned"]                           # the copy stays readable
    assert h.svc.store.row(job["id"])["cleanup_status"] == "stale"
    # the list endpoint carries neither the copy nor the line marks
    item = (await h.client.get("/api/jobs")).json()["items"][0]
    assert "copy" not in item["cleanup"] and "edited_idx" not in item["cleanup"]

    r = await h.client.patch(f"/api/jobs/{job['id']}/segments/1", json={"text": "the budget line"})
    assert r.status_code == 200
    detail = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert detail["cleanup"]["status"] == "done"
    assert detail["cleanup"]["stale_reason"] is None and detail["cleanup"]["stale_count"] == 0
    assert detail["cleanup"]["edited_idx"] == []
    assert h.svc.store.row(job["id"])["cleanup_status"] == "done"


async def test_showing_filtered_lines_marks_stale_and_a_rerun_clears_it(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy", "Thank you."])
    assert job["filtered_count"] == 1                    # the filler is hidden at transcription time
    await saved_model(h)
    monkeypatch.setattr(h.svc.text_models, "generate", text_model())
    await run_cleanup(h, job["id"])
    await h.client.put("/api/settings", json={"filler_filter": False})
    r = (await h.client.post(f"/api/jobs/{job['id']}/refilter")).json()
    assert [x["text"] for x in r["restored"]] == ["Thank you."]
    detail = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert detail["cleanup"]["status"] == "stale"
    assert detail["cleanup"]["stale_reason"] == STALE_FILTER and detail["cleanup"]["stale_count"] == 1
    # a refilter that changes nothing clears nothing
    await h.client.post(f"/api/jobs/{job['id']}/refilter")
    assert (await h.client.get(f"/api/jobs/{job['id']}")).json()["cleanup"]["stale_reason"] == STALE_FILTER
    # a successful re-run clears the reason
    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "done" and done["cleanup"]["stale_reason"] is None
    assert done["cleanup"]["stale_count"] == 0


async def test_swapping_the_transcript_marks_the_copy_stale(h, wav, monkeypatch):
    """46g: a variant swap rewrites the segments, so the copy's lines no longer line up — banner it."""
    h.worker.ar_listed = True
    h.worker.installed.add("large-v3-turbo-ar")
    job = await finished_job(h, wav, ["hello GoDaddy", "the budget line"], language="ar")
    await saved_model(h)
    monkeypatch.setattr(h.svc.text_models, "generate", text_model())
    first = await run_cleanup(h, job["id"])
    copy_before = first["cleanup"]["copy"]
    assert copy_before["transcript_model"] == job["model"]  # frozen: the transcript it was aligned to

    h.worker.segments_fn = lambda audio_sec, model: (
        [{"start": 0.0, "end": 1.5, "text": "Sami wants access"},
         {"start": 1.5, "end": 2.9, "text": "to GoDaddy now"}]
        if model == "large-v3-turbo-ar" else
        [{"start": 0.0, "end": 1.5, "text": "hello GoDaddy"},
         {"start": 1.5, "end": 2.9, "text": "the budget line"}])
    assert (await h.client.post(f"/api/jobs/{job['id']}/compare", json={"model": "turbo-ar"})).status_code == 202
    deadline = asyncio.get_running_loop().time() + 10
    while True:
        v = (await h.client.get(f"/api/jobs/{job['id']}/variants")).json()
        if not v["runs"] and any(x["status"] == "done" for x in v["variants"]):
            break
        assert asyncio.get_running_loop().time() < deadline, v
        await asyncio.sleep(0.02)
    r = await h.client.post(f"/api/jobs/{job['id']}/variants/turbo-ar/use")
    assert r.status_code == 200, r.text

    detail = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert [s["text"] for s in detail["segments"]][0] == "Sami wants access"    # the swap really happened
    assert detail["cleanup"]["status"] == "stale"
    assert detail["cleanup"]["stale_reason"] == STALE_TRANSCRIPT
    assert detail["cleanup"]["copy"] == copy_before          # the old copy keeps its own attribution
    # the banner still names the Whisper model the copy was aligned to, not the job's new one
    assert detail["model"] == "turbo-ar"
    assert detail["cleanup"]["copy"]["transcript_model"] == job["model"] == "turbo"
    assert detail["segments_cleaned"]                        # still there for the banner's explanation
    assert h.svc.store.row(job["id"])["cleanup_status"] == "stale"


async def test_copy_ready_follows_the_model_that_made_it(h, wav, monkeypatch):
    """`copy.ready`/`reason` use only what a job read can see (the worker's block, the saved providers)."""
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    # LM Studio: a job read never probes the local server, so the copy stays ready rather than guessing
    monkeypatch.setattr(h.svc.text_models, "generate", text_model())
    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["copy"]["ready"] is True and done["cleanup"]["copy"]["reason"] is None

    # Built-in · 3B installed when it ran: ready
    h.worker.text_reply = "[1] Hello GoDaddy"
    done = await run_cleanup(h, job["id"], {"source": "builtin", "model": "3b"})
    copy = done["cleanup"]["copy"]
    assert copy["source"] == "builtin" and copy["ready"] is True and copy["reason"] is None

    # the model is deleted from the worker: not ready, and the sentence names exactly that
    block = h.worker._text_block()
    block["models"] = [{**m, "installed": False} for m in block["models"]]
    h.worker.text_block = block
    await h.svc.health.refresh()
    copy = (await h.client.get(f"/api/jobs/{job['id']}")).json()["cleanup"]["copy"]
    assert copy["ready"] is False
    assert copy["reason"] == "qwen2.5-3b-instruct isn't on this machine any more."

    # a worker that is offline is a different cause: report what was read, never "the model is gone"
    h.worker.online = False
    await h.svc.health.refresh()
    copy = (await h.client.get(f"/api/jobs/{job['id']}")).json()["cleanup"]["copy"]
    assert copy["ready"] is False and "not answering" in copy["reason"]


# ---------------------------------------------------------------- 46e: cancel
async def test_cancel_keeps_the_copy_byte_identical(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy", "the budget line"])
    await saved_model(h)
    monkeypatch.setattr(h.svc.text_models, "generate", text_model(lambda t: t.upper()))
    await run_cleanup(h, job["id"])
    before = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    copy = json.dumps(before["segments_cleaned"], sort_keys=True, ensure_ascii=False)

    gate = asyncio.Event()
    monkeypatch.setattr(h.svc.text_models, "generate", blocked(gate))
    assert (await h.client.post(f"/api/jobs/{job['id']}/cleanup")).status_code == 202
    assert (await h.client.get(f"/api/jobs/{job['id']}")).json()["cleanup"]["status"] == "running"
    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup/cancel")
    assert r.status_code == 202, r.text
    job_after = r.json()
    assert job_after["cleanup"]["status"] == "done"           # back to the copy it already had (46e)
    assert job_after["cleanup"]["error"] is None              # nothing claims the stopped run
    assert job_after["cleanup"]["mode"] == "original"
    gate.set()
    await asyncio.sleep(0.02)

    after = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert json.dumps(after["segments_cleaned"], sort_keys=True, ensure_ascii=False) == copy
    assert after["cleanup"]["copy"] == before["cleanup"]["copy"]
    body = (await h.client.get(f"/api/jobs/{job['id']}/cleanup")).json()
    assert body["runs_total"] == 2 and [x["status"] for x in body["runs"]] == ["cancelled", "done"]
    assert body["runs"][1]["id"] == body["copy"]["run_id"]
    # nothing is running any more
    assert (await h.client.post(f"/api/jobs/{job['id']}/cleanup/cancel")).status_code == 409


async def test_cancelling_a_rerun_restores_the_stale_copy(h, wav, monkeypatch):
    """46e: a stopped re-run's `status` is the copy's own (stale/done), never `cancelled` — only runs[0] says
    the attempt was stopped."""
    job = await finished_job(h, wav, ["hello GoDaddy", "the budget line"])
    await saved_model(h)
    monkeypatch.setattr(h.svc.text_models, "generate", text_model())
    await run_cleanup(h, job["id"])
    await h.client.patch(f"/api/jobs/{job['id']}/segments/1", json={"text": "the budget items"})

    gate = asyncio.Event()
    monkeypatch.setattr(h.svc.text_models, "generate", blocked(gate))
    assert (await h.client.post(f"/api/jobs/{job['id']}/cleanup")).status_code == 202
    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup/cancel")
    assert r.status_code == 202
    c = r.json()["cleanup"]
    assert c["status"] == "stale" and c["stale_reason"] == STALE_EDITS
    assert c["error"] is None and c["edited_idx"] == [1]
    gate.set()
    await asyncio.sleep(0.02)
    body = (await h.client.get(f"/api/jobs/{job['id']}/cleanup")).json()
    assert [x["status"] for x in body["runs"]] == ["cancelled", "done"]
    assert body["runs"][1]["id"] == body["copy"]["run_id"]   # the copy is still the earlier run's


async def test_cancel_without_a_copy_leaves_none(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h)
    gate = asyncio.Event()
    monkeypatch.setattr(h.svc.text_models, "generate", blocked(gate))
    assert (await h.client.post(f"/api/jobs/{job['id']}/cleanup")).status_code == 202
    r = await h.client.post(f"/api/jobs/{job['id']}/cleanup/cancel")
    assert r.status_code == 202 and r.json()["cleanup"]["status"] == "cancelled"
    gate.set()
    await asyncio.sleep(0.02)
    detail = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert detail["cleanup"]["status"] == "cancelled" and "segments_cleaned" not in detail
    assert detail["cleanup"]["copy"] is None
    assert h.svc.store.row(job["id"])["cleanup_status"] == "cancelled"


# ---------------------------------------------------------------- the copy is never the original
async def test_no_cleanup_path_writes_the_original_segments(h, wav, monkeypatch):
    """The invariant of the whole feature: every path (success, failure, cancel, remove) leaves `segments`."""
    def digest(job_id):
        segs = h.svc.store.segments(job_id)
        return hashlib.sha256(json.dumps(segs, sort_keys=True).encode()).hexdigest()

    job = await finished_job(h, wav, ["hello GoDaddy", "the budget line"])
    await saved_model(h)
    original = digest(job["id"])

    monkeypatch.setattr(h.svc.text_models, "generate", text_model(lambda t: t.replace("budget", "budgeting")))
    await run_cleanup(h, job["id"])
    assert digest(job["id"]) == original

    monkeypatch.setattr(h.svc.text_models, "generate", text_model(fail=True))
    await run_cleanup(h, job["id"])
    assert digest(job["id"]) == original

    gate = asyncio.Event()
    monkeypatch.setattr(h.svc.text_models, "generate", blocked(gate))
    assert (await h.client.post(f"/api/jobs/{job['id']}/cleanup")).status_code == 202
    assert (await h.client.post(f"/api/jobs/{job['id']}/cleanup/cancel")).status_code == 202
    gate.set()
    await asyncio.sleep(0.02)
    assert digest(job["id"]) == original

    assert (await h.client.delete(f"/api/jobs/{job['id']}/cleanup")).status_code == 204
    assert digest(job["id"]) == original


# ---------------------------------------------------------------- #54: the LM Studio model's residency
def lm_studio(models, *, loaded=(), reply="[1] fixed line\n", gate=None):
    """A whole LM Studio on one mock transport: the OpenAI-compatible API the run calls, plus its own
    `/api/v1/models|load|unload` (#54). Records every call as `("list"|"load"|"unload"|"chat", payload)`.

    `loaded` = the models the owner already has in memory; `gate` (an `asyncio.Event`) holds every chat answer
    until it is set, so a test can look at a run that is in flight. No network: this is the only server.
    """
    state = {"loaded": {k: [f"inst-{k}"] for k in loaded}}
    calls = []

    async def handler(request):
        path = request.url.path
        if path.startswith("/api/"):
            if path.endswith("/api/v1/models"):
                calls.append(("list", None))
                return httpx.Response(200, json={"models": [
                    {"key": k, "loaded_instances": [{"id": i, "config": {}} for i in state["loaded"].get(k, [])]}
                    for k in models]})
            body = json.loads(request.content or b"{}")
            if path.endswith("/models/load"):
                calls.append(("load", body))
                state["loaded"].setdefault(body["model"], []).append(f"new-{body['model']}")
                return httpx.Response(200, json={"instance_id": f"new-{body['model']}", "status": "loaded"})
            calls.append(("unload", body))
            for ids in state["loaded"].values():
                if body.get("instance_id") in ids:
                    ids.remove(body["instance_id"])
            return httpx.Response(200, json={"instance_id": body.get("instance_id")})
        if path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": m} for m in models]})
        calls.append(("chat", json.loads(request.content or b"{}")))
        if gate is not None:
            await gate.wait()
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}]})

    return httpx.MockTransport(handler), calls


def seven_lines():
    return [f"line {i}" for i in range(1, 8)]


async def test_an_lmstudio_run_loads_once_sends_the_ttl_and_unloads_once(h, wav, monkeypatch):
    """The owner's shape: 7 batches, one load, one unload at the very end, `ttl` on every chat request."""
    job = await finished_job(h, wav, seven_lines())
    await saved_model(h, model="lfm3-1.7b")
    h.svc.cleanup.max_chars = 30                       # one line per batch -> exactly 7
    transport, calls = lm_studio(["lfm3-1.7b"])
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)

    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "done" and done["cleanup"]["batches"] == 7
    chats = [c[1] for c in calls if c[0] == "chat"]
    assert len(chats) == 7 and all(c["ttl"] == 300 for c in chats)     # model_idle_unload_min 5 * 60
    assert [c[0] for c in calls].count("load") == 1
    assert [c[0] for c in calls].count("unload") == 1
    assert calls[-1] == ("unload", {"instance_id": "new-lfm3-1.7b"})


async def test_a_model_the_owner_loaded_is_never_loaded_unloaded_or_given_a_ttl(h, wav, monkeypatch):
    job = await finished_job(h, wav, seven_lines())
    await saved_model(h, model="lfm3-1.7b")
    h.svc.cleanup.max_chars = 30
    transport, calls = lm_studio(["lfm3-1.7b"], loaded=("lfm3-1.7b",))
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)

    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "done"
    assert [c[0] for c in calls] == ["list"] + ["chat"] * 7            # read once, never touched
    assert all("ttl" not in c[1] for c in calls if c[0] == "chat")


async def test_a_run_that_cannot_load_fails_with_the_sentence_and_unloads_nothing(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h, model="lfm3-1.7b")

    def handler(request):
        if request.url.path.endswith("/api/v1/models"):
            return httpx.Response(200, json={"models": [{"key": "lfm3-1.7b", "loaded_instances": []}]})
        return httpx.Response(500, json={"error": "failed to load model"})

    monkeypatch.setattr(h.svc.text_models, "http_transport", httpx.MockTransport(handler))
    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "failed"
    assert done["cleanup"]["error"] == ("Clean up failed — the original transcript is unchanged. "
                                        "LM Studio at host.docker.internal:1234 could not load lfm3-1.7b: "
                                        "failed to load model")
    run = (await h.client.get(f"/api/jobs/{job['id']}/cleanup")).json()["runs"][0]
    assert run["status"] == "failed" and "could not load" in run["error"]
    assert done["cleanup"]["copy"] is None                             # nothing was ever stored


async def test_a_failed_run_still_unloads_the_instance_we_loaded(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy", "the budget line"])
    await saved_model(h, model="lfm3-1.7b")
    transport, calls = lm_studio(["lfm3-1.7b"], reply="no numbered lines at all\n")
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "failed"           # every batch was unusable
    assert [c[0] for c in calls].count("load") == 1
    assert [c[0] for c in calls].count("unload") == 1      # the finally ran anyway


async def test_a_cancelled_run_still_unloads_the_instance_we_loaded(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy", "the budget line"])
    await saved_model(h, model="lfm3-1.7b")
    gate = asyncio.Event()
    transport, calls = lm_studio(["lfm3-1.7b"], gate=gate)
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    assert (await h.client.post(f"/api/jobs/{job['id']}/cleanup")).status_code == 202
    await asyncio.sleep(0.05)                              # in flight: loaded, waiting on the first answer
    assert [c[0] for c in calls][:2] == ["list", "load"]
    assert (await h.client.post(f"/api/jobs/{job['id']}/cleanup/cancel")).status_code == 202
    gate.set()
    await asyncio.sleep(0.05)
    assert calls[-1] == ("unload", {"instance_id": "new-lfm3-1.7b"})
    assert [c[0] for c in calls].count("unload") == 1


async def test_an_unload_that_fails_leaves_the_run_done(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h, model="lfm3-1.7b")
    transport, calls = lm_studio(["lfm3-1.7b"])
    inner = transport.handler

    async def handler(request):
        if request.url.path.endswith("/api/v1/models/unload"):
            calls.append(("unload", json.loads(request.content or b"{}")))
            return httpx.Response(503, json={"error": "busy"})
        return await inner(request)

    monkeypatch.setattr(h.svc.text_models, "http_transport", httpx.MockTransport(handler))
    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "done" and done["cleanup"]["error"] is None
    assert [c[0] for c in calls].count("unload") == 1


async def test_whisper_is_released_before_the_load_only_when_the_switch_is_on(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h, model="lfm3-1.7b")
    transport, calls = lm_studio(["lfm3-1.7b"])
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    await run_cleanup(h, job["id"])
    assert h.worker.unloads == 0                           # None is the built-in's default: not "on" here

    await h.client.put("/api/textmodel", json={"unload_whisper": True})
    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "done"
    assert h.worker.unloads == 1                           # released on the worker, before the load
    assert [c[0] for c in calls][-4:] == ["list", "load", "chat", "unload"]


async def test_a_failed_whisper_release_never_fails_the_run(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await saved_model(h, model="lfm3-1.7b")
    transport, calls = lm_studio(["lfm3-1.7b"])
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)

    async def away():
        raise WorkerOffline("worker is away")

    monkeypatch.setattr(h.worker, "unload", away)
    await h.client.put("/api/textmodel", json={"unload_whisper": True})
    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "done"
    assert [c[0] for c in calls].count("load") == 1


async def test_the_builtin_source_never_touches_lm_studios_api(h, wav, monkeypatch):
    job = await finished_job(h, wav, ["hello GoDaddy"])
    await h.client.put("/api/textmodel", json={"source": "builtin"})
    monkeypatch.setattr(h.svc.text_models, "generate", text_model())      # the fake worker's own model

    def boom(request):
        raise AssertionError("a built-in clean-up must not call LM Studio")

    monkeypatch.setattr(h.svc.text_models, "http_transport", httpx.MockTransport(boom))
    done = await run_cleanup(h, job["id"])
    assert done["cleanup"]["status"] == "done"
    assert done["cleanup"]["copy"]["source"] == "builtin"
    assert h.worker.unloads == 0          # the worker releases Whisper itself, with its own switch


async def test_two_runs_of_the_same_model_share_one_load_and_the_last_unloads(h, wav, monkeypatch):
    job_a = await finished_job(h, wav, ["hello GoDaddy"])
    job_b = await finished_job(h, wav, ["hello Nvidia"])
    await saved_model(h, model="lfm3-1.7b")
    gate = asyncio.Event()
    transport, calls = lm_studio(["lfm3-1.7b"], gate=gate)
    monkeypatch.setattr(h.svc.text_models, "http_transport", transport)
    assert (await h.client.post(f"/api/jobs/{job_a['id']}/cleanup")).status_code == 202
    assert (await h.client.post(f"/api/jobs/{job_b['id']}/cleanup")).status_code == 202
    await asyncio.sleep(0.05)
    assert [c[0] for c in calls].count("load") == 1        # one instance, both runs
    gate.set()
    await h.svc.cleanup.wait(job_a["id"])
    await h.svc.cleanup.wait(job_b["id"])
    assert [c[0] for c in calls].count("load") == 1
    assert [c[0] for c in calls].count("unload") == 1      # once, when the second run ended


async def test_swapping_the_transcript_drops_edits_and_vocab_links_of_the_old_lines(h, wav):
    """P4 split review: segment_edits / vocab_candidates are keyed by the old lines' idx, so a swap clears them."""
    h.worker.ar_listed = True
    h.worker.installed.add("large-v3-turbo-ar")
    job = await finished_job(h, wav, ["hello GoDaddy", "the budget line"], language="ar")
    jid = job["id"]
    assert (await h.client.patch(f"/api/jobs/{jid}/segments/0", json={"text": "hello Go Daddy"})).status_code == 200
    h.svc.db.execute("INSERT INTO vocab_candidates(id, term, term_key, from_term, from_key, job_id, idx, created_at,"
                     " updated_at) VALUES('c1','Sam','sam','Som','som',?,0,'x','x')", (jid,))
    h.worker.segments_fn = lambda audio_sec, model: (
        [{"start": 0.0, "end": 1.5, "text": "Sami wants access"}] if model == "large-v3-turbo-ar" else
        [{"start": 0.0, "end": 1.5, "text": "hello GoDaddy"}, {"start": 1.5, "end": 2.9, "text": "the budget line"}])
    assert (await h.client.post(f"/api/jobs/{jid}/compare", json={"model": "turbo-ar"})).status_code == 202
    deadline = asyncio.get_running_loop().time() + 10
    while True:
        v = (await h.client.get(f"/api/jobs/{jid}/variants")).json()
        if not v["runs"] and any(x["status"] == "done" for x in v["variants"]):
            break
        assert asyncio.get_running_loop().time() < deadline, v
        await asyncio.sleep(0.02)
    assert (await h.client.post(f"/api/jobs/{jid}/variants/turbo-ar/use")).status_code == 200
    assert h.svc.db.all("SELECT 1 FROM segment_edits WHERE job_id=?", (jid,)) == []
    assert h.svc.db.all("SELECT 1 FROM vocab_candidates WHERE job_id=?", (jid,)) == []
