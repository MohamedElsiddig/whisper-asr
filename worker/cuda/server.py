#!/usr/bin/env python3
"""OpenAI-compatible transcription API + dashboard, backed by faster-whisper on the GPU.

OpenAI surface (unchanged, Hermes STT depends on this):
  GET  /health
  GET  /v1/models
  POST /v1/audio/transcriptions
  POST /v1/audio/translations

Model management (this worker's own, at the origin):
  POST /download                    -> {"model_id": id} start a Hugging Face snapshot download
  POST /download/cancel             -> stop it and remove the partial files
  POST /config                      -> {"idle_unload_min": n}

Built-in text model (#44, stage 1): the decision lives in the additive `text_model` block of `/health`
and `/api/system` (band `off|swap|room|unknown`, the card's exact `reason`, the thresholds, the runtime
probe and the model rows). `textmodels.policy()` owns the bands; the app only renders them. Loading and
`POST /text/generate` are stage 2 (`textruntime.py` has the hooks; its `WIRED` flag keeps
`text_model.supported` false until the route exists).

Dashboard surface:
  GET    /                          -> dashboard (static/index.html)
  POST   /api/jobs                  -> upload a recording, queue a transcription
  GET    /api/jobs?limit=50         -> request log (newest first)
  GET    /api/jobs/{id}             -> one job incl. segments
  GET    /api/jobs/{id}/export      -> ?fmt=txt|srt|vtt
  DELETE /api/jobs/{id}             -> forget a record (audio is never retained)
  GET    /api/stats                 -> KPI strip + chart series
  GET    /api/system                -> GPU / model / queue / uptime

Two models (decision 24 semantics): `large-v3-turbo` serves live transcription, `large-v3` final
transcripts, picked per request by the `model` form field. Unknown names such as `whisper-1` are served
by the default (Hermes never sees an error); a known model whose files are missing is 404
`model_not_installed`. Up to WHISPER_MAX_LOADED models stay in VRAM (LRU), each unloaded after
WHISPER_IDLE_UNLOAD_MIN idle minutes.

One GPU: every transcription serialises behind a single lock, and `queue` reports
what is genuinely waiting rather than pretending concurrency.
"""
import asyncio
import json
import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone

import uvicorn
from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

import modelcache
import models
import textmodels
import textruntime
from downloader import DownloadBusy, DownloadNotAllowed, Downloader
from modelcache import ModelCache, VRAMInsufficient

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("asr-api")

DEFAULT_MODEL = models.default_id()                  # `WHISPER_MODEL`, as a known id (`large-v3-turbo`)
DEVICE = os.environ.get("WHISPER_DEVICE", "cuda")
COMPUTE = os.environ.get("WHISPER_COMPUTE", "float16")
BEAM = int(os.environ.get("WHISPER_BEAM", "5"))
PRELOAD = os.environ.get("WHISPER_PRELOAD", "1") != "0"
MAX_LOADED = int(os.environ.get("WHISPER_MAX_LOADED", "1"))   # 1 = never two CUDA models resident; >=2 is
                                                             # opt-in and needs the free VRAM for both
IDLE_UNLOAD_MIN = float(os.environ.get("WHISPER_IDLE_UNLOAD_MIN", "5"))
TEXT_IDLE_UNLOAD_MIN = float(os.environ.get("TEXT_IDLE_UNLOAD_MIN", "5"))
PORT = int(os.environ.get("PORT", "9000"))
VAD = os.environ.get("WHISPER_VAD", "1") != "0"
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "200"))
DATA_DIR = os.environ.get("DATA_DIR", "/data")
JOBS_FILE = os.path.join(DATA_DIR, "jobs.jsonl")
JOBS_MAX = int(os.environ.get("JOBS_MAX", "500"))
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

STARTED_AT = time.time()

app = FastAPI(title="local-whisper-api", version="1.2")
_model_lock = threading.Lock()      # one GPU, so loads and transcriptions serialise
CACHE = ModelCache(_model_lock, DEVICE, COMPUTE, max_loaded=MAX_LOADED, idle_unload_min=IDLE_UNLOAD_MIN)
DOWNLOAD = Downloader()
# Built-in clean-up model (#44): shares `_model_lock` with Whisper, so the two are never running at once.
TEXT_RUNTIME = textruntime.TextRuntime(_model_lock, idle_unload_min=TEXT_IDLE_UNLOAD_MIN)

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


def _append_job_locked(rec: dict) -> None:
    """`_append_job` under the store lock, so an async handler can run it off the event loop."""
    with _store_lock:
        _append_job(rec)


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


def resolve_requested(requested: str) -> tuple[str, str | None]:
    """Request `model` -> (id to serve, note).

    Unknown names (Hermes and other OpenAI clients send `whisper-1`) fall back to the default and get a
    note so the job record shows what happened. A known model that is not on disk raises
    `models.NotInstalled` (404 `model_not_installed`), which only fails that request.
    """
    value = (requested or "").strip()
    model_id = models.resolve(value)
    note = None
    if model_id is None:
        if value:
            note = f"served by {DEFAULT_MODEL} (requested {value})"
        model_id = DEFAULT_MODEL
    if models.resolve(model_id) is not None and not models.present(model_id):
        raise models.NotInstalled(model_id)
    return model_id, note


def _models_info(stats: dict | None = None) -> list[dict]:
    """One row per known model for /health and /api/system (same shape as the native worker)."""
    stats = stats or CACHE.stats()
    loaded = set(stats["loaded_models"])
    out = []
    for model_id in models.ids():
        present = models.present(model_id)
        expected = models.size_bytes(model_id)
        out.append({
            "id": model_id,
            "name": models.name(model_id),
            "present": present,
            "loaded": model_id in loaded,
            "size_bytes": (models.installed_bytes(model_id) if present else expected) or expected,
            "default": model_id == DEFAULT_MODEL,
            "downloadable": models.downloadable(model_id),
        })
    return out


def _model_not_installed(exc: models.NotInstalled) -> JSONResponse:
    """OpenAI-shaped 404; the app looks for the `model_not_installed: <id>` string."""
    return JSONResponse(
        {"error": {"message": str(exc), "type": "invalid_request_error", "code": "model_not_installed"}},
        status_code=404,
    )


def _vram_insufficient(exc: VRAMInsufficient) -> JSONResponse:
    return JSONResponse(exc.payload(), status_code=507)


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
    queued = True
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
            queued = False
            _update_job(job_id, status="running", started_at=_now())
            t0 = time.time()
            wm = CACHE.acquire(DEFAULT_MODEL)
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
            if CACHE.idle_unload_min == 0:
                CACHE.unload(DEFAULT_MODEL, "idle_unload_min=0")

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
            "job %s ok dur=%.1fs lang=%s segs=%d in %.1fs (%.1fx) model=%s",
            job_id, info.duration, info.language, len(segments), elapsed,
            (info.duration / elapsed) if elapsed else 0, DEFAULT_MODEL,
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("job %s failed", job_id)
        try:
            _update_job(job_id, status="failed", finished_at=_now(), error=str(exc))
        except KeyError:
            pass
    finally:
        if queued:
            _waiting -= 1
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
            [exe, "--query-gpu=name,memory.used,memory.total,memory.free,utilization.gpu,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=4, check=True,
        ).stdout.strip().splitlines()[0]
        name, used, total, free, util, temp = [p.strip() for p in out.split(",")]
        return {
            "gpu": name,
            "vram_used_mb": int(float(used)),
            "vram_total_mb": int(float(total)),
            "vram_free_mb": int(float(free)),
            "util_pct": int(float(util)),
            "temp_c": int(float(temp)),
        }
    except Exception:  # noqa: BLE001
        return {"gpu": None, "vram_used_mb": None, "vram_total_mb": None, "vram_free_mb": None,
                "util_pct": None, "temp_c": None}


def _sys() -> dict:
    """The GPU block, cached for 3 s: nvidia-smi is not free and /health is polled."""
    if time.time() - _sys_cache["at"] > 3:
        _sys_cache["data"] = _gpu()
        _sys_cache["at"] = time.time()
    return _sys_cache["data"] or _gpu()


# ---------------------------------------------------------------- built-in text model (#44)


def _whisper_sizes() -> tuple[int | None, int | None, int | None]:
    """(resident MB, worst installed MB, worst need MB) for Whisper, or Nones when nothing is installed.

    - `resident`: the weights of the model that is loaded **right now** — what a swap would give back at
      this moment (the card's "Whisper gives back 1.5 GB" sentence).
    - `worst`: the weights of the **largest installed** model. The band is decided from this one so the
      card does not flip between bands depending on which model happens to be resident (owner: no
      flicker), and `large-v3` being installed can never make the owner's 8 GB card say "Not available".
    - `need`: the largest model's `ModelCache.need_mb()` (weights + CUDA context), the 507 pre-flight
      figure, not what a swap releases.
    """
    installed = [mid for mid in models.ids() if models.present(mid)]
    if not installed:
        return None, None, None
    worst = max(installed, key=lambda mid: models.weights_bytes(mid) or 0)
    live = [mid for mid in CACHE.stats()["loaded_models"] if models.present(mid)]
    resident = max((int((models.weights_bytes(mid) or 0) / textmodels.MB) for mid in live), default=None)
    return resident, int((models.weights_bytes(worst) or 0) / textmodels.MB), CACHE.need_mb(worst)


# Last card we could read, so a single timed-out `nvidia-smi` (it has a 4 s timeout and the worker polls
# /health while the GPU is busy) cannot flip the band to "unknown" and disable Built-in mid-session.
_last_card: dict = {"total_mb": None, "gpu_name": None}


def _card(info: dict) -> tuple[int | None, str | None]:
    """This card's total memory (MB) and name, falling back to the last value that was readable."""
    total = info.get("vram_total_mb")
    if total:
        _last_card.update(total_mb=int(total), gpu_name=info.get("gpu"))
        return int(total), info.get("gpu")
    return _last_card["total_mb"], _last_card["gpu_name"] or info.get("gpu")


def _text_model() -> dict:
    """The additive `text_model` block in /health and /api/system (design #44a–c).

    The **worker** owns the thresholds; the app only renders `band`/`reason`, so two copies of the
    numbers can never disagree. `supported` stays false until stage 2 registers `POST /text/generate`
    (`textruntime.WIRED`), because offering Built-in before it can answer would be a dead button.
    """
    info = _sys()
    total, gpu_name = _card(info)
    resident_mb, worst_mb, worst_need = _whisper_sizes()
    stats = TEXT_RUNTIME.stats()
    p = textmodels.policy(total, worst_mb, mem_kind="vram")
    return {
        "supported": TEXT_RUNTIME.ready(),
        "band": p["band"],
        "reason": p["reason"],
        "mem_kind": p["mem_kind"],
        "gpu_name": gpu_name,
        "total_mb": p["total_mb"],
        "free_mb": info.get("vram_free_mb"),
        "used_mb": info.get("vram_used_mb"),
        "min_total_mb": p["min_total_mb"],
        "tight_total_mb": p["tight_total_mb"],
        "large_total_mb": p["large_total_mb"],
        "headroom_mb": p["headroom_mb"],
        "need_mb": p["need_mb"],
        "whisper_mb": resident_mb,               # what a swap releases right now
        "whisper_worst_mb": p["whisper_worst_mb"],   # what the band was decided from (largest installed)
        "whisper_need_mb": worst_need,
        "runtime": TEXT_RUNTIME.info(),
        "model": textmodels.default_id(),
        "models": textmodels.models_info(total, [stats["model"]] if stats["model"] else [],
                                         None, worst_mb),
        "models_root": str(textmodels.root()),
        "download": dict(textmodels.IDLE_DOWNLOAD),      # the text downloader is stage 2
        "loaded": stats["model"],
        "evicted_whisper": stats["evicted_whisper"],
        # what a clean-up would do right now; the saved setting belongs to the app and arrives per
        # request in stage 2, so until then the band's default is the effective value
        "unload_whisper": p["unload_default"],
        "unload_default": p["unload_default"],
    }


@app.get("/api/system")
def api_system():
    stats = CACHE.stats()
    with _store_lock:
        waiting = _waiting
    return {
        "status": "ok",
        "model": DEFAULT_MODEL,
        "device": DEVICE,
        "compute_type": COMPUTE,
        "beam": BEAM,
        "vad": VAD,
        "loaded": bool(stats["loaded_models"]),
        "uptime_s": round(time.time() - STARTED_AT, 1),
        "queue": max(waiting, 0),
        "max_upload_mb": MAX_UPLOAD_MB,
        "jobs_retained": len(_order),
        "models": _models_info(stats),
        "loaded_models": stats["loaded_models"],
        "max_loaded": stats["max_loaded"],
        "idle_unload_min": stats["idle_unload_min"],
        "models_root": models.MODELS_ROOT,
        "download": DOWNLOAD.snapshot(),
        "text_model": _text_model(),        # #44: additive; every existing key above is unchanged
        **_sys(),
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


# ---------------------------------------------------------------- off-loop helpers


def _write_file(path: str, data: bytes) -> None:
    """Spill an upload to disk. Blocking, so async handlers run it with `asyncio.to_thread`."""
    with open(path, "wb") as fh:
        fh.write(data)


def _infer(served: str, path: str, language: str, task: str, prompt: str, temp_val):
    """Load the model and transcribe one file: the blocking half of the OpenAI path.

    Runs on a worker thread (`asyncio.to_thread`), never on the event loop, so `/health`, `/api/system`
    and `/v1/models` keep answering while a model loads or the GPU is busy. `_waiting` counts the
    requests blocked on the GPU and `path` is removed here, so both still happen if the client
    disconnects and the awaiting request is cancelled.

    Returns `(segments, info, elapsed_s)`; raises `VRAMInsufficient` (507), `models.NotInstalled`
    (404) and anything the loader/transcriber raises.
    """
    global _waiting
    _waiting += 1
    queued = True
    t0 = time.time()
    try:
        with _model_lock:
            _waiting -= 1
            queued = False
            wm = CACHE.acquire(served)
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
            segments = list(segments_iter)
            if CACHE.idle_unload_min == 0:
                CACHE.unload(served, "idle_unload_min=0")
        elapsed = time.time() - t0
    finally:
        if queued:
            _waiting -= 1
        try:
            os.unlink(path)
        except OSError:
            pass
    return segments, info, elapsed


async def _fail_job(job_id: str, error: str) -> None:
    """Mark a job failed without blocking the loop on the jsonl rewrite."""
    try:
        await asyncio.to_thread(_update_job, job_id, status="failed", finished_at=_now(), error=error)
    except KeyError:
        pass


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
    await asyncio.to_thread(_write_file, tmp, raw)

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
        "model": DEFAULT_MODEL,
        "segment_count": None,
        "text": None,
        "error": None,
        "source": "dashboard",
    }
    await asyncio.to_thread(_append_job_locked, rec)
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
    stats = CACHE.stats()
    return {
        "status": "ok",
        # the app's built-in text model is Mac-only: a CUDA worker must say so explicitly, so "no backend key"
        # is never read as "MLX" by an older app build (P3.8 S5, owner decision D1)
        "backend": "cuda",
        "model": DEFAULT_MODEL,
        "device": DEVICE,
        "compute_type": COMPUTE,
        "loaded": bool(stats["loaded_models"]),
        "models": _models_info(stats),
        "loaded_models": stats["loaded_models"],
        "max_loaded": stats["max_loaded"],
        "idle_unload_min": stats["idle_unload_min"],
        "models_root": models.MODELS_ROOT,
        "download": DOWNLOAD.snapshot(),
        "vram_free_mb": _sys().get("vram_free_mb"),
        # #44: the built-in clean-up model's VRAM verdict (additive; existing keys unchanged)
        "text_model": _text_model(),
    }


@app.get("/v1/models")
def models_list():
    """Installed models plus the default, so an OpenAI client sees what it may ask for."""
    data = []
    for model_id in models.ids():
        installed = models.present(model_id)
        if not installed and model_id != DEFAULT_MODEL:
            continue
        data.append({"id": model_id, "object": "model", "owned_by": "local", "installed": installed})
    return {"object": "list", "data": data}


# ---------------------------------------------------------------- models: download + config


@app.post("/download")
def download_model(body: dict | None = Body(default=None)):
    model_id = (body or {}).get("model_id") or DEFAULT_MODEL
    if not isinstance(model_id, str) or not model_id.strip():
        return JSONResponse({"error": "model_id must be a non-empty string"}, status_code=400)
    try:
        state = DOWNLOAD.start(model_id)
    except models.UnknownModel as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except DownloadNotAllowed as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except DownloadBusy as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    return JSONResponse({"download": state}, status_code=202)


@app.post("/download/cancel")
def download_cancel():
    try:
        return {"download": DOWNLOAD.cancel()}
    except DownloadBusy as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@app.post("/config")
def set_config(body: dict | None = Body(default=None)):
    value = (body or {}).get("idle_unload_min")
    if value is None:
        return JSONResponse({"error": 'expected {"idle_unload_min": number}'}, status_code=400)
    try:
        idle = CACHE.set_idle_unload_min(value)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"ok": True, "idle_unload_min": idle, **CACHE.stats()}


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
    """OpenAI-compatible path. `model` picks the model per request (turbo for live, large-v3 for finals);
    an unknown name is served by the default with a note (Hermes sends `whisper-1`)."""
    try:
        served, note = resolve_requested(model)
    except models.NotInstalled as exc:
        log.info("request for a model that is not installed: %s", exc)
        return _model_not_installed(exc)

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
    await asyncio.to_thread(_write_file, tmp, raw)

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
        "model": served,
        "segment_count": None, "text": None, "error": None,
        "source": "api",
    }
    await asyncio.to_thread(_append_job_locked, rec)

    # Everything that touches the GPU (and the jsonl store) runs off the event loop: a model load takes
    # seconds, and a blocked loop is what made `/health` time out and the app mark this worker offline.
    try:
        segments, info, elapsed = await asyncio.to_thread(
            _infer, served, tmp, language, task, prompt, temp_val
        )
    except VRAMInsufficient as exc:
        log.error("transcription failed: %s", exc)
        await _fail_job(job_id, str(exc))
        return _vram_insufficient(exc)
    except Exception as exc:  # noqa: BLE001
        log.exception("transcription failed")
        await _fail_job(job_id, str(exc))
        return JSONResponse({"error": {"message": str(exc), "type": "server_error"}}, 500)

    text = " ".join(s.text.strip() for s in segments).strip()
    seg_rows = [
        {"id": i, "start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()}
        for i, s in enumerate(segments)
    ]
    try:
        await asyncio.to_thread(
            _update_job,
            job_id, status="done", finished_at=_now(),
            duration_s=round(info.duration, 3), processing_s=round(elapsed, 2),
            speed=round(info.duration / elapsed, 1) if elapsed else 0.0,
            language=info.language, language_probability=round(info.language_probability, 3),
            segment_count=len(seg_rows), segments=seg_rows, text=text,
        )
    except KeyError:
        pass

    log.info(
        "ok dur=%.1fs lang=%s p=%.2f segs=%d in %.1fs (%.1fx) model=%s",
        info.duration, info.language, info.language_probability, len(segments), elapsed,
        (info.duration / elapsed) if elapsed else 0, served,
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
        "model": served,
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


def _preload() -> None:
    """Warm the default model so the first live request does not pay the load. Safe to fail."""
    with _model_lock:
        try:
            CACHE.acquire(DEFAULT_MODEL)
        except Exception as exc:  # noqa: BLE001 - missing files / no VRAM: the request path reports it
            log.warning("preload of %s failed (%s); the first request will retry", DEFAULT_MODEL, exc)


def _idle_loop() -> None:
    while True:
        time.sleep(10)
        try:
            dropped = CACHE.maybe_idle_unload()
            if dropped:
                log.info("idle unload: %s", ", ".join(dropped))
        except Exception:  # noqa: BLE001 - never let the loop die
            log.exception("idle check failed")
        try:
            if TEXT_RUNTIME.maybe_idle_unload():
                log.info("idle unload: text model")
        except Exception:  # noqa: BLE001 - never let the loop die
            log.exception("text idle check failed")


def _text_probe() -> None:
    """Probe the runtime before the server accepts requests: the first `import llama_cpp` costs ~1 s.

    Called from the startup event (not from `/health`): the app probes the worker with a 3 s timeout, and
    a wheel that cannot import must show up as `runtime.installed: false` rather than as a slow worker.
    """
    try:
        caps = TEXT_RUNTIME.capabilities()
        log.info("built-in text model: runtime=%s installed=%s gpu_offload=%s wired=%s",
                 textruntime.PACKAGE, caps.get("installed"), caps.get("gpu_offload"),
                 textruntime.WIRED)
    except Exception:  # noqa: BLE001 - a broken wheel must not stop the worker
        log.exception("text runtime probe failed")


@app.on_event("startup")
def _startup() -> None:
    threading.Thread(target=_idle_loop, daemon=True, name="idle-unload").start()
    _text_probe()
    if PRELOAD:
        threading.Thread(target=_preload, daemon=True, name="preload").start()
    if models.resolve(DEFAULT_MODEL) is None:
        log.warning("WHISPER_MODEL=%s is not a known model; known: %s", DEFAULT_MODEL,
                    ", ".join(models.KNOWN))
    log.info("models_root=%s default=%s max_loaded=%d idle_unload_min=%s models=%s",
             models.MODELS_ROOT, DEFAULT_MODEL, MAX_LOADED, IDLE_UNLOAD_MIN,
             [m["id"] for m in _models_info()])


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="info")
