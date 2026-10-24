"""The built-in text model's runtime (llama.cpp via `llama-cpp-python`) — stage-1 skeleton.

Design #44, owner decision 2026-10-24: the runtime lives **inside the CUDA worker image** (the pinned
prebuilt CUDA wheel in `Dockerfile.api`), never on the host. Weights are GGUF files under
`TEXT_MODELS_DIR` (`/models/text` = `worker/cuda/models/text`, a volume).

What exists here (stage 1): capability probe, lazy load/unload hooks, the idle unload, and the one GPU
lock the text model shares with faster-whisper — so the two can never be running at the same time. There
are **no routes** yet: `POST /text/generate` (and the download routes) are stage 2, which is why
`WIRED` is False and `/health` reports `text_model.supported: false` even when the wheel is installed.
Flipping `WIRED` without the route would make the app offer Built-in and then fail, so it is a one-line
change made together with the route, never on its own.
"""
import gc
import logging
import threading
import time

import textmodels

log = logging.getLogger("asr-api.textruntime")

PACKAGE = "llama-cpp-python"
RUNTIME_NAME = "llama.cpp"

# Stage 2 flips this when `POST /text/generate` (and the download routes) are registered on the app.
WIRED = False


class TextRuntime:
    """Holds the loaded GGUF. `gpu` is the *same* lock `ModelCache` uses: one GPU, one model at a time.

    Callers that touch the GPU must hold `gpu`; `_meta` only guards this object's own fields so
    `/health` stays answerable while a model loads (same split as `modelcache.ModelCache`).
    """

    def __init__(self, gpu_lock: threading.Lock, idle_unload_min: float = 5.0, loader=None):
        self.gpu = gpu_lock
        self.idle_unload_min = float(idle_unload_min)
        self._meta = threading.Lock()
        self._model = None
        self._model_id: str | None = None
        self._used: float | None = None
        self._error: str | None = None
        self._caps: dict | None = None
        self._caps_lock = threading.Lock()
        self._loader = loader or self._load
        self.evicted_whisper = False        # set by stage 2 when a request had to release Whisper

    # ---------------------------------------------------------------- capabilities
    def _probe(self) -> dict:
        """Import the wheel once and report what it can do. Never raises, never loads a model."""
        try:
            import llama_cpp
            version = getattr(llama_cpp, "__version__", None)
            offload = bool(llama_cpp.llama_supports_gpu_offload())
            caps = {"installed": True, "version": version, "gpu_offload": offload}
            log.info("text runtime: %s %s, gpu_offload=%s", PACKAGE, version, offload)
        except Exception as exc:  # noqa: BLE001 - a missing/broken wheel is a state, not a crash
            log.warning("text runtime unavailable: %s: %s", type(exc).__name__, exc)
            caps = {"installed": False, "version": None, "gpu_offload": None,
                    "error": f"{type(exc).__name__}: {exc}"[:300]}
        return caps

    def capabilities(self, refresh: bool = False) -> dict:
        """Cached probe: `/health` is polled, and importing the wheel costs a second the first time."""
        with self._caps_lock:
            if self._caps is None or refresh:
                self._caps = self._probe()
            return dict(self._caps)

    def ready(self) -> bool:
        """True only when the wheel can offload to the GPU **and** the routes exist (stage 2)."""
        caps = self.capabilities()
        return bool(caps.get("installed") and caps.get("gpu_offload") and WIRED)

    def info(self) -> dict:
        caps = self.capabilities()
        return {
            "name": RUNTIME_NAME,
            "package": PACKAGE,
            "version": caps.get("version"),
            "installed": bool(caps.get("installed")),
            "gpu_offload": caps.get("gpu_offload"),
            "wired": WIRED,
            "error": caps.get("error"),
        }

    # ---------------------------------------------------------------- lifecycle
    def _load(self, model_id: str):
        """Open the GGUF on the GPU. Blocking (seconds); caller holds `self.gpu`."""
        from llama_cpp import Llama
        path = textmodels.path(model_id)
        t0 = time.time()
        model = Llama(model_path=str(path), n_gpu_layers=-1, n_ctx=4096, verbose=False)
        log.info("text model %s loaded from %s in %.1fs", model_id, path, time.time() - t0)
        return model

    def load(self, model_id: str):
        """The loaded model, loading it first. Caller must hold `self.gpu`."""
        with self._meta:
            if self._model is not None and self._model_id == model_id:
                self._used = time.time()
                return self._model
            other = self._model_id if self._model is not None else None
        if other is not None:
            # Drop the previous GGUF *before* the new one allocates: two llama.cpp models resident at
            # once is the one thing this class exists to prevent (a 3B→7B switch would need +5.5 GB).
            self.unload(f"switching to {model_id}")
        if not textmodels.installed(model_id):
            raise FileNotFoundError(f"text_model_not_found: {textmodels.path(model_id)}")
        try:
            model = self._loader(model_id)
        except Exception as exc:  # noqa: BLE001 - recorded for /health, then reported to the caller
            with self._meta:
                self._error = f"{type(exc).__name__}: {exc}"[:300]
            raise
        with self._meta:
            self._model, self._model_id, self._used, self._error = model, model_id, time.time(), None
        return model

    def unload(self, reason: str = "requested") -> bool:
        """Drop the model and hand its VRAM back. Caller must hold `self.gpu` (or nothing, when idle)."""
        with self._meta:
            if self._model is None:
                return False
            model_id = self._model_id
            self._model = self._model_id = self._used = None
        gc.collect()                       # llama.cpp frees the CUDA buffers on destruction
        try:
            import llama_cpp
            free_backend = getattr(llama_cpp, "llama_backend_free", None)
            if callable(free_backend):
                free_backend()
        except Exception:  # noqa: BLE001 - releasing VRAM must never raise out of a request
            log.debug("llama_backend_free failed", exc_info=True)
        log.info("text model %s unloaded (%s)", model_id, reason)
        return True

    def maybe_idle_unload(self) -> bool:
        """Unload after `idle_unload_min` without a generation; skipped while a request holds the GPU."""
        if self.idle_unload_min <= 0:
            return False
        with self._meta:
            if self._model is None or self._used is None:
                return False
            idle_s = time.time() - self._used
        if idle_s < self.idle_unload_min * 60:
            return False
        if not self.gpu.acquire(blocking=False):
            return False
        try:
            with self._meta:                       # a request may have run while we waited for the lock
                if self._model is None or self._used is None:
                    return False
                idle_s = time.time() - self._used
                if idle_s < self.idle_unload_min * 60:
                    return False
            return self.unload(f"idle {idle_s / 60:.1f} min")
        finally:
            self.gpu.release()

    # ---------------------------------------------------------------- info
    @property
    def loaded(self) -> bool:
        with self._meta:
            return self._model is not None

    def stats(self) -> dict:
        with self._meta:
            model_id = self._model_id
            used = self._used
            error = self._error
        return {
            "loaded": model_id is not None,
            "model": model_id,
            "idle_unload_min": self.idle_unload_min,
            "last_used_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(used)) if used else None,
            # stage 2 owns this flag's lifecycle: it is set per request that had to release Whisper
            "evicted_whisper": bool(self.evicted_whisper),
            "error": error,
        }
