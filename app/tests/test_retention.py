import json
import os
import shutil
from datetime import datetime, timedelta, timezone

from whisper_app import retention

LATER = lambda days: datetime.now(timezone.utc) + timedelta(days=days)  # noqa: E731


async def _job_with_docs(h, wav):
    """A finished job with fake generated docs in /data/docs and a copy in OUTPUT_DIR."""
    job = await h.wait_status((await h.upload(wav))["id"])
    ddir = os.path.join(h.svc.settings.data_dir, "docs", job["id"])
    os.makedirs(ddir)
    open(os.path.join(ddir, "x.html"), "w").write("<p>x</p>")
    out = os.path.join(h.svc.settings.output_dir, "folder")
    os.makedirs(out, exist_ok=True)
    open(os.path.join(out, "x.html"), "w").write("<p>x</p>")
    files = [{"kind": "srs", "format": "html", "name": "x.html", "url": "", "host_path": ""}]
    h.svc.store.update(job["id"], docs_files=json.dumps(files), docs_status="done")
    return job, ddir, os.path.join(out, "x.html")


def windows(audio=None, transcript=None, document=None):
    return {"audio_retention_days": audio, "transcript_retention_days": transcript,
            "document_retention_days": document}


def sweep(h, w, now):
    return retention.sweep(h.svc.store, w, data_dir=h.svc.settings.data_dir, delete_job=h.svc.delete,
                           publish=h.svc.runner.publish, now=now)


async def test_defaults(h):
    s = (await h.client.get("/api/settings")).json()
    assert s["audio_retention_days"] == 7 and s["transcript_retention_days"] is None
    assert s["document_retention_days"] is None


async def test_null_keeps_forever(h, wav):
    job, ddir, out_copy = await _job_with_docs(h, wav)
    assert sweep(h, windows(), LATER(100000)) == {"transcripts": [], "audio": [], "documents": []}
    j = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert j["audio_available"] and j["documents"]["status"] == "done" and os.path.isdir(ddir)


async def test_audio_window_only(h, wav):
    job, ddir, out_copy = await _job_with_docs(h, wav)
    queued = h.svc.store.create(filename="q.wav", source="upload", size_bytes=1, audio_sec=1, language_req="ar",
                                prompt="", audio_path=str(wav), audio_mime="audio/wav")
    h.svc.store.update(queued, created_at="2000-01-01T00:00:00.000Z")
    path = h.svc.store.row(job["id"])["audio_path"]
    assert sweep(h, windows(audio=7), LATER(1))["audio"] == []                    # too recent
    assert sweep(h, windows(audio=7), LATER(8))["audio"] == [job["id"]]           # queued job never touched
    assert not os.path.exists(path) and os.path.exists(wav)
    j = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert j["audio_available"] is False and len(j["segments"]) == 2 and j["documents"]["status"] == "done"
    assert (await h.client.get(f"/api/jobs/{job['id']}/audio")).status_code == 410
    assert (await h.client.post(f"/api/jobs/{job['id']}/retry")).status_code == 409


async def test_document_window_only(h, wav):
    job, ddir, out_copy = await _job_with_docs(h, wav)
    res = sweep(h, windows(document=3), LATER(4))
    assert res == {"transcripts": [], "audio": [], "documents": [job["id"]]}
    j = (await h.client.get(f"/api/jobs/{job['id']}")).json()
    assert j["documents"]["status"] == "none" and j["documents"]["files"] == []
    assert not os.path.exists(ddir)
    assert os.path.exists(out_copy)                                              # OUTPUT_DIR untouched
    assert j["audio_available"] and len(j["segments"]) == 2


async def test_transcript_window_deletes_whole_job(h, wav, host):
    src = host / "Downloads" / "src.wav"
    shutil.copyfile(wav, src)
    job = await h.svc.ingest_path(str(src), language="ar", prompt="")              # MCP-style source path
    await h.wait_status(job["id"])
    job2, ddir, out_copy = await _job_with_docs(h, wav)
    audio = h.svc.store.row(job2["id"])["audio_path"]
    res = sweep(h, windows(audio=1, transcript=30, document=1), LATER(31))
    assert sorted(res["transcripts"]) == sorted([job["id"], job2["id"]])
    assert res["audio"] == [] and res["documents"] == []                         # not double counted
    assert (await h.client.get(f"/api/jobs/{job2['id']}")).status_code == 404
    assert not os.path.exists(audio) and not os.path.exists(ddir)
    assert os.path.exists(out_copy) and os.path.exists(src)                      # owner files and sources kept


async def test_safe_remove_refuses_outside_data(tmp_path, settings):
    outside = tmp_path / "keep.txt"
    outside.write_text("x")
    retention.safe_remove(str(outside), settings.data_dir)
    assert outside.exists()


async def test_dry_run_counts_and_changes_nothing(h, wav):
    job, ddir, out_copy = await _job_with_docs(h, wav)
    h.svc.store.update(job["id"], finished_at="2000-01-01T00:00:00.000Z", docs_at="2000-01-01T00:00:00.000Z")
    r = await h.client.put("/api/settings", params={"dry_run": 1},
                           json={"audio_retention_days": 1, "document_retention_days": 1})
    assert r.json() == {"would_delete": {"transcripts": 0, "audio": 1, "documents": 1}}
    r = await h.client.put("/api/settings", params={"dry_run": 1}, json={"transcript_retention_days": 1})
    assert r.json() == {"would_delete": {"transcripts": 1, "audio": 0, "documents": 0}}
    assert (await h.client.get("/api/settings")).json()["document_retention_days"] is None
    assert os.path.isdir(ddir) and h.svc.store.row(job["id"])["audio_available"] == 1
    # applying the change sweeps immediately
    r = await h.client.put("/api/settings", json={"document_retention_days": 1})
    assert r.json()["document_retention_days"] == 1 and not os.path.exists(ddir)
    r = await h.client.put("/api/settings", json={"document_retention_days": None})
    assert r.json()["document_retention_days"] is None                            # back to keep-forever
    assert (await h.client.put("/api/settings", json={"default_language": None})).status_code == 422


async def test_zero_audio_days_deletes_right_after_transcription(h, wav):
    await h.client.put("/api/settings", json={"audio_retention_days": 0})
    job = await h.wait_status((await h.upload(wav))["id"])
    assert job["status"] == "done" and job["audio_available"] is False
    assert not os.path.exists(h.svc.store.row(job["id"])["audio_path"])


async def test_null_survives_restart(make_harness, settings):
    h = await make_harness()
    await h.client.put("/api/settings", json={"audio_retention_days": None})
    h2 = await make_harness()
    assert (await h2.client.get("/api/settings")).json()["audio_retention_days"] is None
