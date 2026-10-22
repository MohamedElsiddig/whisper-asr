#!/usr/bin/env python3
"""Native MLX Whisper worker (runs on the macOS host, Metal GPU).

Run with:  ~/whisper-env/bin/python worker/worker.py
Stdlib + mlx + mlx_whisper + numpy only. Binds 127.0.0.1 and requires X-Worker-Token.

Endpoints (see docs/API-CONTRACT.md, "Worker"):
  GET  /health      model/memory state
  POST /transcribe  body = little-endian float32 mono 16 kHz PCM, header X-Options (JSON)
  POST /unload      free the model now
  POST /config      {"idle_unload_min": number}

The model is loaded on the first job and unloaded after MODEL_IDLE_UNLOAD_MIN idle minutes.
Prompt shaping (Arabic lead-in) and the repeat-collapse filter live in the app, so the
worker only runs the model with the skill's decoding settings.
"""
import gc
import hmac
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import mlx.core as mx
import numpy as np

HOST = os.environ.get("WORKER_HOST", "127.0.0.1")
PORT = int(os.environ.get("WORKER_PORT", "9001"))
TOKEN = os.environ.get("WORKER_TOKEN", "")
MODELS_ROOT = os.path.expanduser(os.environ.get("MODELS_ROOT", "~/.lmstudio/models"))  # LM Studio folder
MODEL_NAME = "large-v3-turbo"
MODEL_ID = os.environ.get("MODEL_ID", "mlx-community/whisper-large-v3-turbo")
MODEL_PATH = os.path.expanduser(os.environ.get("MODEL_PATH", os.path.join(MODELS_ROOT, MODEL_ID)))
# Only these repos may be downloaded via POST /download (exact repo ids).
DOWNLOAD_ALLOWLIST = tuple(x.strip() for x in os.environ.get(
    "WORKER_DOWNLOAD_ALLOWLIST", "mlx-community/whisper-large-v3-turbo").split(",") if x.strip())
SUGGESTED_SIZE = 1_613_977_880
# Test hook for the app's watchdog (never set for the default worker): the first /transcribe after start hangs,
# once per marker file, so a supervised restart doesn't stall again.
DEBUG_STALL_ONCE = os.environ.get("WORKER_DEBUG_STALL_ONCE") == "1"
STALL_MARKER = os.environ.get("WORKER_DEBUG_STALL_MARKER",
                              os.path.join(os.environ.get("TMPDIR", "/tmp"), f"whisper-worker-stalled-{os.environ.get('WORKER_PORT', '9001')}"))  # config.json + weights.safetensors of mlx-community/whisper-large-v3-turbo
BACKEND = "mlx"
SAMPLE_RATE = 16000
# 6 h of float32 PCM; anything larger is rejected before reading the body.
MAX_BODY_BYTES = int(os.environ.get("WORKER_MAX_BODY_BYTES", str(6 * 3600 * SAMPLE_RATE * 4)))
MAX_PROMPT_CHARS = 2000

log = logging.getLogger("worker")


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def model_present(path=MODEL_PATH):
    """True if the model folder has config.json and a weights file."""
    return os.path.isfile(os.path.join(path, "config.json")) and any(
        os.path.isfile(os.path.join(path, w)) for w in ("weights.safetensors", "weights.npz"))


def _dir_bytes(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


class Downloader:
    """POST /download: huggingface_hub.snapshot_download (already in ~/whisper-env) into MODELS_ROOT/<repo_id>,
    run in a child process of the same interpreter so POST /download/cancel can stop it.
    Progress = bytes on disk under the target folder / total size from the Hub's file metadata."""

    CHILD = ("import sys\nfrom huggingface_hub import snapshot_download\n"
             "snapshot_download(repo_id=sys.argv[1], local_dir=sys.argv[2])\n")

    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.state = {"status": "idle", "model_id": None, "bytes": 0, "total": None, "error": None,
                      "path": None, "started_at": None, "finished_at": None}

    def command(self, model_id, dest):
        return [sys.executable, "-c", self.CHILD, model_id, dest]

    def snapshot(self):
        with self.lock:
            st = dict(self.state)
        if st["status"] == "running" and st["path"]:
            st["bytes"] = _dir_bytes(st["path"])
        return st

    def start(self, model_id):
        if model_id not in DOWNLOAD_ALLOWLIST:
            raise HttpError(403, f"model_id not allowed; allowed: {', '.join(DOWNLOAD_ALLOWLIST)}")
        dest = os.path.realpath(os.path.join(MODELS_ROOT, model_id))
        if not dest.startswith(os.path.realpath(MODELS_ROOT) + os.sep):
            raise HttpError(400, "invalid model_id")
        with self.lock:
            if self.state["status"] == "running":
                raise HttpError(409, f"a download is already running ({self.state['model_id']})")
            if model_present(dest):  # never re-download or touch a model that is already there
                size = _dir_bytes(dest)
                self.state.update(status="done", model_id=model_id, bytes=size, total=size, error=None,
                                  path=dest, started_at=_now_iso(), finished_at=_now_iso())
                return dict(self.state)
            self.state.update(status="running", model_id=model_id, bytes=0, total=None, error=None, path=dest,
                              started_at=_now_iso(), finished_at=None)
        threading.Thread(target=self._run, args=(model_id, dest), daemon=True, name="download").start()
        return self.snapshot()

    def cancel(self):
        with self.lock:
            if self.state["status"] != "running":
                raise HttpError(409, "no download is running")
            self.state["status"] = "cancelled"
            proc, dest = self.proc, self.state["path"]
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
        self._remove_partial(dest)
        with self.lock:
            self.state.update(bytes=0, finished_at=_now_iso())
        log.info("download cancelled, partial files removed: %s", dest)
        return self.snapshot()

    @staticmethod
    def _remove_partial(dest):
        root = os.path.realpath(MODELS_ROOT) + os.sep
        if dest and os.path.realpath(dest).startswith(root) and not model_present(dest):
            shutil.rmtree(dest, ignore_errors=True)

    def _run(self, model_id, dest):
        try:
            from huggingface_hub import HfApi
            info = HfApi().model_info(model_id, files_metadata=True)
            total = sum((s.size or 0) for s in (info.siblings or []))
            os.makedirs(dest, exist_ok=True)
            with self.lock:
                if self.state["status"] != "running":
                    return
                self.state["total"] = total or None
                self.proc = subprocess.Popen(self.command(model_id, dest), stdout=subprocess.DEVNULL,
                                             stderr=subprocess.PIPE, text=True)
                proc = self.proc
            log.info("download %s -> %s (%d MB)", model_id, dest, total >> 20)
            _, err = proc.communicate()
            with self.lock:
                if self.state["status"] == "cancelled":
                    return
                if proc.returncode == 0 and model_present(dest):
                    self.state.update(status="done", bytes=_dir_bytes(dest), finished_at=_now_iso())
                else:
                    self.state.update(status="failed", finished_at=_now_iso(),
                                      error=(err or f"exit {proc.returncode}").strip()[-500:])
            log.info("download %s finished: %s", model_id, self.state["status"])
        except Exception as e:  # network, auth, disk: report, never crash the worker
            log.exception("download %s failed", model_id)
            with self.lock:
                if self.state["status"] == "running":
                    self.state.update(status="failed", error=f"{type(e).__name__}: {e}"[:500],
                                      finished_at=_now_iso())
        finally:
            with self.lock:
                self.proc = None


DOWNLOADER = Downloader()


def _parse_idle(value):
    v = float(value)
    if v < 0 or v > 24 * 60:
        raise ValueError("idle_unload_min must be between 0 and 1440")
    return v


class ModelState:
    """Owns the model lifecycle. One transcription at a time (`busy` lock)."""

    def __init__(self, idle_unload_min):
        self.idle_unload_min = idle_unload_min
        self.busy = threading.Lock()
        self.meta = threading.Lock()  # guards loaded/last_used
        self.loaded = False
        self.last_used = None  # epoch seconds
        self.started = time.time()
        info = mx.device_info()
        self.device = info.get("device_name", "Apple GPU")
        self.total_mem = int(info.get("memory_size", 0))

    def _load(self):
        from mlx_whisper.transcribe import ModelHolder
        t = time.time()
        ModelHolder.get_model(MODEL_PATH, mx.float16)
        self.loaded = True
        log.info("model loaded in %.1fs, active=%d MB", time.time() - t, mx.get_active_memory() >> 20)

    def unload(self, reason):
        """Drop every reference to the model and return GPU memory to the system."""
        with self.meta:
            if not self.loaded:
                return False
            from mlx_whisper import audio
            from mlx_whisper.transcribe import ModelHolder
            ModelHolder.model = None
            ModelHolder.model_path = None
            for fn in ("mel_filters", "hanning"):
                cached = getattr(audio, fn, None)
                if cached is not None and hasattr(cached, "cache_clear"):
                    cached.cache_clear()
            gc.collect()
            mx.clear_cache()
            mx.reset_peak_memory()
            self.loaded = False
        log.info("model unloaded (%s), active=%d MB", reason, mx.get_active_memory() >> 20)
        return True

    def transcribe(self, pcm, language, prompt):
        import mlx_whisper
        if DEBUG_STALL_ONCE and not os.path.exists(STALL_MARKER):
            open(STALL_MARKER, "w").close()
            log.warning("WORKER_DEBUG_STALL_ONCE: simulating a stalled transcription")
            time.sleep(24 * 3600)
        with self.meta:
            if not self.loaded:
                self._load()
        t = time.time()
        try:
            result = mlx_whisper.transcribe(
                pcm,
                path_or_hf_repo=MODEL_PATH,
                language=language,
                condition_on_previous_text=False,  # prevents runaway repetition loops
                initial_prompt=prompt or None,
                verbose=None,
            )
        finally:
            with self.meta:
                self.last_used = time.time()
        segments = [{"start": round(float(s["start"]), 3), "end": round(float(s["end"]), 3),
                     "text": str(s["text"]).strip()} for s in result.get("segments", [])]
        return {
            "language": result.get("language"),
            "segments": segments,
            "processing_sec": round(time.time() - t, 3),
            "audio_sec": round(len(pcm) / SAMPLE_RATE, 3),
        }

    def detect(self, pcm):
        """Language id on (up to) the first 30 s of `pcm`, exactly as mlx_whisper.transcribe does it
        (log-mel with N_SAMPLES padding -> pad_or_trim to N_FRAMES -> model.detect_language), without a prompt."""
        from mlx_whisper.audio import N_FRAMES, N_SAMPLES, log_mel_spectrogram, pad_or_trim
        from mlx_whisper.transcribe import ModelHolder
        with self.meta:
            if not self.loaded:
                self._load()
        t = time.time()
        try:
            model = ModelHolder.get_model(MODEL_PATH, mx.float16)
            mel = log_mel_spectrogram(pcm[:N_SAMPLES], n_mels=model.dims.n_mels, padding=N_SAMPLES)
            segment = pad_or_trim(mel, N_FRAMES, axis=-2).astype(mx.float16)
            _, probs = model.detect_language(segment)
        finally:
            with self.meta:
                self.last_used = time.time()
        lang = max(probs, key=probs.get)
        top = sorted(probs.items(), key=lambda kv: -kv[1])[:3]
        return {"language": lang, "probability": round(float(probs[lang]), 4),
                "top": [{"language": k, "probability": round(float(v), 4)} for k, v in top],
                "processing_sec": round(time.time() - t, 3)}

    def maybe_idle_unload(self):
        with self.meta:
            idle_for = time.time() - self.last_used if self.last_used else 0
            due = self.loaded and idle_for >= self.idle_unload_min * 60
        if due and self.busy.acquire(blocking=False):
            try:
                self.unload(f"idle {idle_for / 60:.1f} min")
            finally:
                self.busy.release()

    def health(self):
        last = self.last_used
        return {
            "online": True,
            "backend": BACKEND,
            "model_loaded": self.loaded,
            "busy": self.busy.locked(),
            "device": self.device,
            "runtime": "metal · mlx",
            "model": MODEL_NAME,
            "model_id": MODEL_ID,
            "model_path": MODEL_PATH,
            "model_present": model_present(),
            "dtype": "fp16",
            "active_mem_bytes": int(mx.get_active_memory()),
            "peak_mem_bytes": int(mx.get_peak_memory()),
            "total_mem_bytes": self.total_mem,
            "idle_unload_min": self.idle_unload_min,
            "last_used_at": datetime.fromtimestamp(last, timezone.utc).isoformat(timespec="seconds")
            .replace("+00:00", "Z") if last else None,
            "uptime_sec": round(time.time() - self.started, 1),
            "pid": os.getpid(), "started_at": datetime.fromtimestamp(self.started, timezone.utc)
            .isoformat(timespec="seconds").replace("+00:00", "Z"),
            "suggested": {"model_id": MODEL_ID, "size_bytes": SUGGESTED_SIZE,
                          "reason": f"{self.device}, {round(self.total_mem / 2**30)} GB unified memory: "
                                    "large-v3-turbo fp16 on MLX"},
            "download": DOWNLOADER.snapshot(),
        }


STATE = None  # set in main()


class HttpError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class Handler(BaseHTTPRequestHandler):
    server_version = "whisper-worker/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        log.info("%s %s", self.address_string(), fmt % args)

    def _send(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _auth(self):
        given = self.headers.get("X-Worker-Token", "")
        if not hmac.compare_digest(given.encode(), TOKEN.encode()):
            raise HttpError(401, "missing or invalid X-Worker-Token")

    def _length(self):
        raw = self.headers.get("Content-Length")
        if raw is None:
            raise HttpError(411, "Content-Length required")
        try:
            n = int(raw)
        except ValueError:
            raise HttpError(400, "invalid Content-Length")
        if n < 0 or n > MAX_BODY_BYTES:
            raise HttpError(413, f"body must be 0..{MAX_BODY_BYTES} bytes")
        return n

    def _read_body(self):
        n = self._length()
        buf = bytearray()
        while len(buf) < n:
            chunk = self.rfile.read(min(1 << 20, n - len(buf)))
            if not chunk:
                raise HttpError(400, "body shorter than Content-Length")
            buf += chunk
        return bytes(buf)

    def _dispatch(self, routes):
        try:
            route = routes.get(self.path.split("?", 1)[0])
            if route is None:
                raise HttpError(404, "not found")
            self._auth()
            status, obj = route()
            self._send(status, obj)
        except HttpError as e:
            self.close_connection = True  # body may be unread
            self._send(e.status, {"error": str(e)})
        except Exception as e:  # never let a bad request kill the server
            log.exception("request failed")
            self.close_connection = True
            try:
                self._send(500, {"error": f"{type(e).__name__}: {e}"})
            except OSError:
                pass

    def do_GET(self):
        self._dispatch({"/health": lambda: (200, STATE.health())})

    def do_POST(self):
        self._dispatch({"/transcribe": self._transcribe, "/unload": self._unload, "/config": self._config,
                        "/download": self._download, "/download/cancel": self._download_cancel,
                        "/detect": self._detect, "/shutdown": self._shutdown})

    # --- routes ---
    def _options(self):
        raw = self.headers.get("X-Options") or "{}"
        try:
            opts = json.loads(raw)
        except ValueError:
            raise HttpError(400, "X-Options must be JSON")
        if not isinstance(opts, dict):
            raise HttpError(400, "X-Options must be a JSON object")
        language = opts.get("language")
        if language == "auto":
            language = None
        if language is not None:
            from mlx_whisper.tokenizer import LANGUAGES
            if not isinstance(language, str) or language not in LANGUAGES:
                raise HttpError(400, f"unsupported language: {language!r}")
        prompt = opts.get("prompt") or ""
        if not isinstance(prompt, str) or len(prompt) > MAX_PROMPT_CHARS:
            raise HttpError(400, f"prompt must be a string of at most {MAX_PROMPT_CHARS} chars")
        return language, prompt

    def _transcribe(self):
        language, prompt = self._options()
        n = self._length()
        if not model_present():
            raise HttpError(503, f"model_not_found: {MODEL_PATH}")
        if n == 0 or n % 4:
            raise HttpError(400, "body must be non-empty float32 PCM (length multiple of 4)")
        if not STATE.busy.acquire(blocking=False):
            raise HttpError(409, "busy: one transcription at a time")
        try:
            pcm = np.frombuffer(self._read_body(), dtype="<f4")
            if not np.isfinite(pcm).all():
                raise HttpError(400, "PCM contains NaN/Inf")
            result = STATE.transcribe(pcm, language, prompt)
            log.info("transcribed %.1fs audio in %.1fs (%.1fx)", result["audio_sec"],
                     result["processing_sec"], result["audio_sec"] / max(result["processing_sec"], 1e-6))
            if STATE.idle_unload_min == 0:
                STATE.unload("idle_unload_min=0")
            return 200, result
        finally:
            STATE.busy.release()

    def _detect(self):
        if not model_present():
            raise HttpError(503, f"model_not_found: {MODEL_PATH}")
        n = self._length()
        if n == 0 or n % 4:
            raise HttpError(400, "body must be non-empty float32 PCM (length multiple of 4)")
        if not STATE.busy.acquire(blocking=False):
            raise HttpError(409, "busy: one request at a time")
        try:
            pcm = np.frombuffer(self._read_body(), dtype="<f4")
            if not np.isfinite(pcm).all():
                raise HttpError(400, "PCM contains NaN/Inf")
            out = STATE.detect(pcm)
            log.info("detected %s (p=%.2f) on %.1fs", out["language"], out["probability"], len(pcm) / SAMPLE_RATE)
            return 200, out
        finally:
            STATE.busy.release()

    def _shutdown(self):
        """Watchdog restart (from the app): answer, then exit the whole process at once, even if a transcription
        thread is stuck inside MLX. The supervisor (worker/supervisor.sh) starts a fresh worker."""
        self._read_body()
        log.warning("shutdown requested (watchdog); exiting for a supervised restart")
        threading.Timer(0.2, lambda: os._exit(3)).start()
        return 202, {"shutting_down": True, "pid": os.getpid()}

    def _unload(self):
        self._read_body()
        if not STATE.busy.acquire(blocking=False):
            raise HttpError(409, "busy: a transcription is running")
        try:
            return 200, {"unloaded": STATE.unload("requested"), **STATE.health()}
        finally:
            STATE.busy.release()

    def _download(self):
        try:
            body = json.loads(self._read_body() or b"{}")
            model_id = body.get("model_id") or MODEL_ID
        except (ValueError, AttributeError):
            raise HttpError(400, 'expected {"model_id": str}')
        if not isinstance(model_id, str):
            raise HttpError(400, "model_id must be a string")
        return 202, {"download": DOWNLOADER.start(model_id)}

    def _download_cancel(self):
        self._read_body()
        return 200, {"download": DOWNLOADER.cancel()}

    def _config(self):
        try:
            body = json.loads(self._read_body() or b"{}")
            STATE.idle_unload_min = _parse_idle(body["idle_unload_min"])
        except (ValueError, KeyError, TypeError) as e:
            raise HttpError(400, f"expected {{\"idle_unload_min\": number}}: {e}")
        log.info("idle_unload_min set to %s", STATE.idle_unload_min)
        return 200, STATE.health()


def _idle_loop():
    while True:
        time.sleep(10)
        try:
            STATE.maybe_idle_unload()
        except Exception:
            log.exception("idle check failed")


def main():
    global STATE
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if len(TOKEN) < 16:
        print("ERROR WORKER_TOKEN must be set (>= 16 chars); run `make init`", file=sys.stderr)
        sys.exit(2)
    if not model_present():
        log.warning("model not found: %s (jobs will fail until it exists)", MODEL_PATH)
    STATE = ModelState(_parse_idle(os.environ.get("MODEL_IDLE_UNLOAD_MIN", "5")))
    threading.Thread(target=_idle_loop, daemon=True, name="idle-unload").start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    log.info("worker on http://%s:%d device=%s model=%s idle_unload_min=%s",
             HOST, PORT, STATE.device, MODEL_PATH, STATE.idle_unload_min)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
