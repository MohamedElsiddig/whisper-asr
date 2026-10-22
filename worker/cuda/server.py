#!/usr/bin/env python3
"""OpenAI-compatible transcription API + dashboard, backed by faster-whisper on the GPU.

OpenAI surface (unchanged, Hermes STT depends on this):
  GET  /health
  GET  /v1/models
  POST /v1/audio/transcriptions
  POST /v1/audio/translations

Dashboard surface:
  GET    /                          -> dashboard (static/index.html)
  POST   /api/jobs                  -> upload a recording, queue a transcription
  GET    /api/jobs?limit=50         -> request log (newest first)
  GET    /api/jobs/{id}             -> one job incl. segments
  GET    /api/jobs/{id}/export      -> ?fmt=txt|srt|vtt
  DELETE /api/jobs/{id}             -> forget a record (audio is never retained)
  GET    /api/stats                 -> KPI strip + chart series
  GET    /api/system                -> GPU / model / queue / uptime

One GPU: every transcription serialises behind a single lock, and `queue` reports
what is genuinely waiting rather than pretending concurrency.
"""
import json
import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Optional

import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from faster_whisper import WhisperModel

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("asr-api")

MODEL_NAME = os.environ.get("WHISPER_MODEL", "large-v3-turbo")
MODEL_DIR = os.environ.get("WHISPER_MODEL_DIR", "")
DEVICE = os.environ.get("WHISPER_DEVICE", "cuda")
COMPUTE = os.environ.get("WHISPER_COMPUTE", "float16")
BEAM = int(os.environ.get("WHISPER_BEAM", "5"))
PRELOAD = os.environ.get("WHISPER_PRELOAD", "1") != "0"
PORT = int(os.environ.get("PORT", "9000"))
VAD = os.environ.get("WHISPER_VAD", "1") != "0"
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "200"))
DATA_DIR = os.environ.get("DATA_DIR", "/data")
JOBS_FILE = os.path.join(DATA_DIR, "jobs.jsonl")
JOBS_MAX = int(os.environ.get("JOBS_MAX", "500"))
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

STARTED_AT = time.time()

app = FastAPI(title="local-whisper-api", version="1.1")
_model: Optional[WhisperModel] = None
_model_lock = threading.Lock()      # one GPU, so transcriptions serialise
_load_lock = threading.Lock()

# ---------------------------------------------------------------- job store

_store_lock = threading.Lock()
_jobs: dict[str, dict] = {}
_order: list[str] = []              # newest first
_waiting = 0                        # how many requests are blocked on the GPU


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _load_jobs() -> None:
    if not os.path.exists(JOBS_FILE):
        return
    try:
        with open(JOBS_FILE, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                jid = rec.get("id")
                if jid and jid not in _jobs:
                    _jobs[jid] = rec
                    _order.append(jid)
        _order.sort(key=lambda j: _jobs[j].get("created_at", ""), reverse=True)
        log.info("loaded %d job records", len(_jobs))
    except OSError as exc:
        log.warning("could not read %s: %s", JOBS_FILE, exc)


def _persist_all() -> None:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = JOBS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            for jid in reversed(_order):          # oldest first
                fh.write(json.dumps(_jobs[jid], ensure_ascii=False) + "\n")
        os.replace(tmp, JOBS_FILE)
    except OSError as exc:
        log.warning("could not write %s: %s", JOBS_FILE, exc)


def _append_job(rec: dict) -> None:
    _jobs[rec["id"]] = rec
    _order.insert(0, rec["id"])
    while len(_order) > JOBS_MAX:                   # cap so the file cannot grow forever
        old = _order.pop()
        _jobs.pop(old, None)
    _persist_all()


def _update_job(jid: str, **fields) -> dict:
    with _store_lock:
        rec = _jobs.get(jid)
        if rec is None:
            raise KeyError(jid)
        rec.update(fields)
        _persist_all()
        return rec


def _public(rec: dict, with_segments: bool = False) -> dict:
    out = {k: v for k, v in rec.items() if k != "segments"}
    if with_segments:
        out["segments"] = rec.get("segments", [])
    return out


# ---------------------------------------------------------------- model


def get_model() -> WhisperModel:
    global _model
    if _model is not None:
        return _model
    with _load_lock:
        if _model is None:
            t0 = time.time()
            kwargs = {"device": DEVICE, "compute_type": COMPUTE}
            if MODEL_DIR:
                kwargs["download_root"] = MODEL_DIR
            log.info("loading %s on %s (%s)", MODEL_NAME, DEVICE, COMPUTE)
            _model = WhisperModel(MODEL_NAME, **kwargs)
            log.info("model ready in %.1fs", time.time() - t0)
    return _model


# ---------------------------------------------------------------- formatting


def _fmt_ts(seconds: float, sep: str = ",") -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def _srt(segments) -> str:
    out = []
    for i, seg in enumerate(segments, 1):
        out.append(f"{i}\n{_fmt_ts(seg['start'])} --> {_fmt_ts(seg['end'])}\n{seg['text']}\n")
    return "\n".join(out)


def _vtt(segments) -> str:
    out = ["WEBVTT\n"]
    for seg in segments:
        out.append(f"{_fmt_ts(seg['start'], '.')} --> {_fmt_ts(seg['end'], '.')}\n{seg['text']}\n")
    return "\n".join(out)


def _run(job_id: str, path: str, language: str, task: str, prompt: str, temperature: str):
    """Transcribe one file. Runs on a worker thread; the GPU lock serialises callers."""
    global _waiting
    _waiting += 1
    try:
        _update_job(job_id, status="queued")
        temp_val = None
        try:
            if temperature not in ("", None) and float(temperature) > 0:
                temp_val = [float(temperature)]
        except (TypeError, ValueError):
            temp_val = None

        with _model_lock:
            _waiting -= 1
            _update_job(job_id, status="running", started_at=_now())
            t0 = time.time()
            wm = get_model()
            temp_kwargs = {"temperature": temp_val} if temp_val is not None else {}
            segments_iter, info = wm.transcribe(
                path,
                language=(language or None),
                task=("translate" if task == "translate" else "transcribe"),
                beam_size=BEAM,
                **temp_kwargs,
                initial_prompt=(prompt or None),
                vad_filter=VAD,
                vad_parameters={"min_silence_duration_ms": 500},
                condition_on_previous_text=False,
                compression_ratio_threshold=2.4,
                log_prob_threshold=-1.0,
                no_speech_threshold=0.6,
            )
            segments = [
                {"id": i, "start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()}
                for i, s in enumerate(segments_iter)
            ]
            elapsed = time.time() - t0

        text = " ".join(s["text"] for s in segments).strip()
        _update_job(
            job_id,
            status="done",
            finished_at=_now(),
            duration_s=round(info.duration, 3),
            processing_s=round(elapsed, 2),
            speed=round(info.duration / elapsed, 1) if elapsed else 0.0,
            language=info.language,
            language_probability=round(info.language_probability, 3),
            segments=segments,
            text=text,
            segment_count=len(segments),
        )
        log.info(
            "job %s ok dur=%.1fs lang=%s segs=%d in %.1fs (%.1fx)",
            job_id, info.duration, info.language, len(segments), elapsed,
            (info.duration / elapsed) if elapsed else 0,
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("job %s failed", job_id)
        try:
            _update_job(job_id, status="failed", finished_at=_now(), error=str(exc))
        except KeyError:
            pass
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


# ---------------------------------------------------------------- system info

_sys_cache = {"at": 0.0, "data": {}}


def _gpu() -> dict:
    exe = shutil.which("nvidia-smi") or "/usr/bin/nvidia-smi"
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=4, check=True,
        ).stdout.strip().splitlines()[0]
        name, used, total, util, temp = [p.strip() for p in out.split(",")]
        return {
            "gpu": name,
            "vram_used_mb": int(float(used)),
            "vram_total_mb": int(float(total)),
            "util_pct": int(float(util)),
            "temp_c": int(float(temp)),
        }
    except Exception:  # noqa: BLE001
        return {"gpu": None, "vram_used_mb": None, "vram_total_mb": None,
                "util_pct": None, "temp_c": None}


@app.get("/api/system")
def api_system():
    if time.time() - _sys_cache["at"] > 3:                 # nvidia-smi is not free
        _sys_cache["data"] = _gpu()
        _sys_cache["at"] = time.time()
    with _store_lock:
        waiting = _waiting
    return {
        "status": "ok",
        "model": MODEL_NAME,
        "device": DEVICE,
        "compute_type": COMPUTE,
        "beam": BEAM,
        "vad": VAD,
        "loaded": _model is not None,
        "uptime_s": round(time.time() - STARTED_AT, 1),
        "queue": max(waiting, 0),
        "max_upload_mb": MAX_UPLOAD_MB,
        "jobs_retained": len(_order),
        **(_sys_cache["data"] or _gpu()),
    }


@app.get("/api/stats")
def api_stats():
    today = datetime.now().astimezone().date().isoformat()
    with _store_lock:
        recs = [_jobs[j] for j in _order]
    done = [r for r in recs if r.get("status") == "done"]
    today_recs = [r for r in recs if (r.get("created_at") or "").startswith(today)]
    today_done = [r for r in today_recs if r.get("status") == "done"]
    recent = done[:7]
    speeds = sorted(r.get("speed") or 0 for r in recent)
    median = speeds[len(speeds) // 2] if speeds else 0
    series = list(reversed(done[:24]))
    return {
        "jobs_today": len(today_recs),
        "audio_s_today": round(sum(r.get("duration_s") or 0 for r in today_done), 1),
        "failed_today": len([r for r in today_recs if r.get("status") == "failed"]),
        "median_speed": median,
        "peak_speed": round(max(speeds), 1) if speeds else 0,
        "jobs_total": len(recs),
        "series": [
            {
                "t": r.get("created_at"),
                "speed": r.get("speed") or 0,
                "audio_s": r.get("duration_s") or 0,
                "name": r.get("filename"),
            }
            for r in series
        ],
    }


# ---------------------------------------------------------------- jobs API


@app.post("/api/jobs")
async def api_create_job(
    file: UploadFile = File(...),
    language: str = Form(default=""),
    task: str = Form(default="transcribe"),
    prompt: str = Form(default=""),
    temperature: str = Form(default=""),
):
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="empty file")
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"file exceeds {MAX_UPLOAD_MB} MB")

    job_id = uuid.uuid4().hex[:12]
    suffix = os.path.splitext(file.filename or "in.wav")[1] or ".wav"
    tmp = f"/tmp/asr-job-{job_id}{suffix}"
    with open(tmp, "wb") as fh:
        fh.write(raw)

    rec = {
        "id": job_id,
        "filename": file.filename or f"upload{suffix}",
        "bytes": len(raw),
        "status": "queued",
        "created_at": _now(),
        "started_at": None,
        "finished_at": None,
        "duration_s": None,
        "processing_s": None,
        "speed": None,
        "language": None,
        "language_probability": None,
        "task": "translate" if task == "translate" else "transcribe",
        "segment_count": None,
        "text": None,
        "error": None,
        "source": "dashboard",
    }
    with _store_lock:
        _append_job(rec)
    threading.Thread(
        target=_run, args=(job_id, tmp, language, task, prompt, temperature), daemon=True
    ).start()
    return JSONResponse(_public(rec), status_code=202)


@app.get("/api/jobs")
def api_jobs(limit: int = 50):
    limit = max(1, min(limit, JOBS_MAX))
    with _store_lock:
        recs = [_public(_jobs[j]) for j in _order[:limit]]
    return {"jobs": recs, "total": len(_order)}


@app.get("/api/jobs/{job_id}")
def api_job(job_id: str):
    with _store_lock:
        rec = _jobs.get(job_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="no such job")
        return _public(rec, with_segments=True)


@app.get("/api/jobs/{job_id}/export")
def api_export(job_id: str, fmt: str = "txt"):
    with _store_lock:
        rec = _jobs.get(job_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="no such job")
        rec = dict(rec)
    segs = rec.get("segments") or []
    stem = os.path.splitext(rec.get("filename") or "transcript")[0]
    fmt = fmt.lower()
    if fmt == "txt":
        return PlainTextResponse(rec.get("text") or "")
    if fmt == "srt":
        return PlainTextResponse(_srt(segs), media_type="application/x-subrip",
                                 headers={"Content-Disposition": f'attachment; filename="{stem}.srt"'})
    if fmt == "vtt":
        return PlainTextResponse(_vtt(segs), media_type="text/vtt",
                                 headers={"Content-Disposition": f'attachment; filename="{stem}.vtt"'})
    raise HTTPException(status_code=400, detail="fmt must be txt, srt or vtt")


@app.delete("/api/jobs/{job_id}")
def api_delete_job(job_id: str):
    with _store_lock:
        if job_id not in _jobs:
            raise HTTPException(status_code=404, detail="no such job")
        _jobs.pop(job_id, None)
        if job_id in _order:
            _order.remove(job_id)
        _persist_all()
    return {"deleted": job_id}


# ---------------------------------------------------------------- OpenAI surface


@app.get("/health")
def health():
    return {
        "status": "ok",
        "model": MODEL_NAME,
        "device": DEVICE,
        "compute_type": COMPUTE,
        "loaded": _model is not None,
    }


@app.get("/v1/models")
def models():
    return {"object": "list", "data": [{"id": MODEL_NAME, "object": "model", "owned_by": "local"}]}


@app.post("/v1/audio/transcriptions")
@app.post("/v1/audio/translations")
async def transcribe(
    file: UploadFile = File(...),
    model: str = Form(default=""),
    language: str = Form(default=""),
    prompt: str = Form(default=""),
    response_format: str = Form(default="json"),
    temperature: str = Form(default=""),
    task: str = Form(default="transcribe"),
):
    """Unchanged OpenAI-compatible path. Records one row per request for the dashboard."""
    raw = await file.read()
    if not raw:
        return JSONResponse({"error": {"message": "empty file", "type": "invalid_request_error"}}, 400)
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        return JSONResponse(
            {"error": {"message": f"file exceeds {MAX_UPLOAD_MB} MB", "type": "invalid_request_error"}}, 413
        )

    suffix = os.path.splitext(file.filename or "in.wav")[1] or ".wav"
    job_id = uuid.uuid4().hex[:12]
    tmp = f"/tmp/asr-{job_id}{suffix}"
    with open(tmp, "wb") as fh:
        fh.write(raw)

    requested = (model or "").strip()
    note = None
    if requested and requested != MODEL_NAME:
        note = f"served by {MODEL_NAME} (requested {requested})"

    temp_val = None
    try:
        if temperature not in ("", None) and float(temperature) > 0:
            temp_val = [float(temperature)]
    except (TypeError, ValueError):
        temp_val = None

    rec = {
        "id": job_id,
        "filename": file.filename or f"api{suffix}",
        "bytes": len(raw),
        "status": "running",
        "created_at": _now(),
        "started_at": _now(),
        "finished_at": None,
        "duration_s": None, "processing_s": None, "speed": None,
        "language": None, "language_probability": None,
        "task": "translate" if task == "translate" else "transcribe",
        "segment_count": None, "text": None, "error": None,
        "source": "api",
    }
    with _store_lock:
        _append_job(rec)

    global _waiting
    _waiting += 1
    t0 = time.time()
    try:
        with _model_lock:
            _waiting -= 1
            wm = get_model()
            temp_kwargs = {"temperature": temp_val} if temp_val is not None else {}
            segments_iter, info = wm.transcribe(
                tmp,
                language=(language or None),
                task=("translate" if task == "translate" else "transcribe"),
                beam_size=BEAM,
                **temp_kwargs,
                initial_prompt=(prompt or None),
                vad_filter=VAD,
                vad_parameters={"min_silence_duration_ms": 500},
                condition_on_previous_text=False,
                compression_ratio_threshold=2.4,
                log_prob_threshold=-1.0,
                no_speech_threshold=0.6,
            )
            segments = list(segments_iter)
    except Exception as exc:  # noqa: BLE001
        _waiting -= 1
        log.exception("transcription failed")
        try:
            _update_job(job_id, status="failed", finished_at=_now(), error=str(exc))
        except KeyError:
            pass
        return JSONResponse({"error": {"message": str(exc), "type": "server_error"}}, 500)
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass

    elapsed = time.time() - t0
    text = " ".join(s.text.strip() for s in segments).strip()
    seg_rows = [
        {"id": i, "start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()}
        for i, s in enumerate(segments)
    ]
    try:
        _update_job(
            job_id, status="done", finished_at=_now(),
            duration_s=round(info.duration, 3), processing_s=round(elapsed, 2),
            speed=round(info.duration / elapsed, 1) if elapsed else 0.0,
            language=info.language, language_probability=round(info.language_probability, 3),
            segment_count=len(seg_rows), segments=seg_rows, text=text,
        )
    except KeyError:
        pass

    log.info(
        "ok dur=%.1fs lang=%s p=%.2f segs=%d in %.1fs (%.1fx)",
        info.duration, info.language, info.language_probability, len(segments), elapsed,
        (info.duration / elapsed) if elapsed else 0,
    )

    fmt = (response_format or "json").lower()
    if fmt == "text":
        return PlainTextResponse(text)
    if fmt == "srt":
        return PlainTextResponse(_srt(seg_rows), media_type="application/x-subrip")
    if fmt == "vtt":
        return PlainTextResponse(_vtt(seg_rows), media_type="text/vtt")

    body = {
        "text": text,
        "task": "translate" if task == "translate" else "transcribe",
        "language": info.language,
        "duration": round(info.duration, 3),
        "processing_seconds": round(elapsed, 2),
    }
    if note:
        body["served_by_note"] = note
    if fmt == "verbose_json":
        body["segments"] = [
            {
                "id": s["id"], "start": s["start"], "end": s["end"], "text": s["text"],
                "avg_logprob": round(getattr(segments[i], "avg_logprob", 0.0) or 0.0, 4),
                "no_speech_prob": round(getattr(segments[i], "no_speech_prob", 0.0) or 0.0, 4),
            }
            for i, s in enumerate(seg_rows)
        ]
    return JSONResponse(body)


# ---------------------------------------------------------------- static dashboard

_load_jobs()
if os.path.isdir(STATIC_DIR):
    @app.get("/")
    def index():
        return FileResponse(os.path.join(STATIC_DIR, "index.html"))

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

if PRELOAD:
    threading.Thread(target=get_model, daemon=True).start()

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
