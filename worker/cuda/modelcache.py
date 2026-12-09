"""Loaded models for the CUDA worker: LRU, idle unload and a VRAM pre-flight.

Two engines (`models.engine()`), two kinds of memory:

* **GPU models** (Whisper, and Parakeet when `PARAKEET_PROVIDER=cuda`) share `self.gpu`, the process-wide
  lock: every load and every inference holds it, which keeps two models from being loaded or run at the
  same time. `_meta` only guards the dicts, so `/health` stays answerable while a model loads. Capacity:
  `max_loaded` models stay resident and a load always evicts the LRU *before* it starts, so the owner's
  rule "never two CUDA models at once" (`WHISPER_MAX_LOADED=1`) also holds during the load itself.
* **CPU models** (Parakeet on the CPU provider) hold RAM, not VRAM. They live in their own single-slot
  `_cpu_cache` behind their own lock (`self.cpu`) and are invisible to everything that describes the card:
  never in `loaded_models`/`loaded_bytes`, never a victim of the pre-flight, never evicting Whisper — and
  never waiting behind a Whisper chunk, which is what makes an English dictation command answer while a
  meeting chunk is still running.

Sizing: Whisper's weights plus a CUDA context / ctranslate2 workspace; Parakeet's measured fp32 peaks.
Before a load we ask `nvidia-smi` for the free VRAM, evict the least recently used model when it is short,
and only then raise `VRAMInsufficient` (HTTP 507) instead of letting CUDA abort the process.
"""
import gc
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import traceback
from collections import OrderedDict
from datetime import datetime, timezone

from faster_whisper import WhisperModel

import cohere
import models
import parakeet

log = logging.getLogger("asr-api.models")

VRAM_OVERHEAD_MB = 900          # CUDA context + ctranslate2 workspace on top of the weights
# Bug batch (BUG-11): the CUDA context (~550 MB) is paid once per process, so while a Whisper model is resident
# a second load only needs weights + the workspace. The credit is learned from a load (free before/after minus
# the weights; the smallest value ever seen is kept, so a concurrent allocation cannot inflate it) and capped
# well below VRAM_OVERHEAD_MB. It applies ONLY while a Whisper model is resident: after an idle unload the process
# holds ~136 MiB, not the learned context, so the credit is 0 (QA W2: crediting it caused a CUDA OOM).
# `WHISPER_CUDA_CONTEXT_MB` overrides the learned value (0 turns it off).
CONTEXT_CREDIT_CAP_MB = VRAM_OVERHEAD_MB - 300
CONTEXT_LEARN_FLOOR_MB = 200   # a smaller reading is the context already being there, never a learned size
MB = 1024 * 1024
# Parakeet's own peaks, measured in L1 with `nvidia-smi` on the owner's 8,188 MB card: fp32 on the CUDA
# EP peaked at 3,767 MiB for a 5 s clip and 5,361 MiB for a 900 s one. The second figure is why a long
# Parakeet run is planned apart from a command: next to a resident large-v3 the same clip OOMed at 7,663.
PARAKEET_CUDA_MB = 3_800
PARAKEET_LONG_MB = 5_450
PARAKEET_LONG_AUDIO_S = 120.0
# Cohere Transcribe 2 (q8_0 GGUF, a CrispASR child per request): the 2.2 GB weights plus the encoder/KV
# workspace and the child's own CUDA context. Measured: about +2.4 GB on short clips and about +3.1 GB peak
# on an 80-min Arabic file (79 s wall); 3,600 keeps a margin.
COHERE_MB = 3_600
# How many times the VRAM pre-flight may ask the sibling chain (text model, then an idle TTS child) to step
# aside; one model per call, so this is "every sibling once" with a margin, never an endless loop.
SIBLING_STEPS = 3
# Load failures that mean "the GPU could not take this model" rather than "the model files are wrong".
_CUDA_MARKERS = ("cuda", "cublas", "cudnn", "cufft", "curand", "nccl", "out of memory", "out-of-memory",
                 "device-side", "no kernel image", "invalid device")


class VRAMInsufficient(RuntimeError):
    """Not enough free VRAM for this model, even after evicting the others (HTTP 507)."""

    def __init__(self, need_mb, free_mb, holders, detail=None):
        super().__init__(f"vram_insufficient: need {need_mb} MB, {free_mb} MB free")
        self.need_mb = need_mb
        self.free_mb = free_mb
        self.holders = holders
        self.detail = detail

    def payload(self) -> dict:
        out = {"error": "vram_insufficient", "need_mb": self.need_mb, "free_mb": self.free_mb,
               "holders": self.holders}
        if self.detail:
            out["detail"] = self.detail
        return out


def free_vram_mb() -> int | None:
    """Free GPU memory in MB (device 0), or None when nvidia-smi cannot answer."""
    exe = shutil.which("nvidia-smi") or "/usr/bin/nvidia-smi"
    try:
        out = subprocess.run(
            [exe, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=4, check=True,
        ).stdout.strip().splitlines()[0]
        return int(float(out))
    except Exception:  # noqa: BLE001 - no driver, no GPU, odd output: the caller decides
        return None


def _is_cuda_error(exc: Exception) -> bool:
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _CUDA_MARKERS)


# Public name for callers outside this module (the text-model path in server.py maps a CUDA failure to 507).
is_cuda_error = _is_cuda_error


class ModelCache:
    """Up to `max_loaded` GPU models (LRU), each unloaded after `idle_unload_min` idle minutes, plus one
    CPU model in `_cpu_cache` (see the module docstring).

    Idle unload (MI, #64n–p): `idle_unload_min` is the owner's whisper setting — minutes, `0` (legacy: unload
    after every request) or `None` ("never": no idle timer; the VRAM pre-flight may still drop an idle model,
    owner Q1 = A). `floor_min` is Live's transient keep-warm floor: while > 0 the timer in force is
    `max(floor, setting)` (`effective_idle_min`). Idle time is measured on `time.monotonic()` from the **end** of
    the last request (`touch`); the wall clock is kept only for `last_used_at`.
    """

    def __init__(self, gpu_lock: threading.Lock, device: str, compute_type: str,
                 max_loaded: int = 1, idle_unload_min: float | None = 5.0,
                 loader=None, free_mb=None, sibling_unload=None,
                 cpu_lock=None, parakeet_loader=None, extra_holders=None, parakeet_cpu_loader=None):
        self.gpu = gpu_lock
        self.device = device
        self.compute_type = compute_type
        self.max_loaded = max(1, int(max_loaded))
        self.idle_unload_min = None if idle_unload_min is None else float(idle_unload_min)
        self.floor_min = 0                      # transient (never persisted): Live's keep-warm floor
        self._clock = time.monotonic            # idle comparisons; a test may swap in a fake clock
        self._wall = time.time                  # display only (`last_used_at`)
        self._meta = threading.Lock()
        self._cache: "OrderedDict[str, object]" = OrderedDict()        # VRAM, least recently used first
        self._cpu_cache: "OrderedDict[str, object]" = OrderedDict()    # RAM, one slot, never a victim
        self._used: dict[str, float] = {}       # model id → `_clock()` at its last use
        self._used_wall: dict[str, float] = {}  # model id → `_wall()` at its last use (display)
        self._load_ms: dict[str, int] = {}     # GS-2: each model's last load time (GPU sharing's reload hint)
        self._loader = loader or self._load
        self._parakeet_loader = parakeet_loader or self._load_parakeet
        # `auto`'s CPU session (`models.cpu_twin` key). A test that injects only `parakeet_loader` gets it here
        # too; the default always builds a CPU/int8 engine, whatever `PARAKEET_PROVIDER` says.
        self._parakeet_cpu_loader = parakeet_cpu_loader or parakeet_loader or self._load_parakeet_cpu
        self._free_mb = free_mb or free_vram_mb
        # A model outside this cache that also holds VRAM and may be dropped when Whisper does not fit (the
        # built-in clean-up model, #44). It must **not** take `gpu`: the pre-flight already holds it, and a
        # sibling that re-acquired the same lock would deadlock. Returns True when it really released a model.
        self._sibling_unload = sibling_unload
        # Models outside this cache that still hold VRAM (a TTS child that is speaking, stage MT): named in this
        # cache's own 507 so it never reads as if Whisper alone filled the card. Returns `[{"name","mb"}]`.
        self._extra_holders = extra_holders
        # The lock that owns a CPU model's inference (`server._parakeet_lock`). Defaults to a private one so
        # a cache built in a test still serialises its CPU model instead of sharing it with nothing.
        self.cpu = cpu_lock or threading.Lock()
        self.started = time.time()
        # The CUDA context credit (see CONTEXT_CREDIT_CAP_MB): None until learned or overridden; only applied
        # once a GPU model has loaded in this process, i.e. once the context really exists.
        self._context_live = False              # a GPU model has loaded in this process (kept for diagnostics)
        self._last_free: int | None = None      # the pre-flight's latest reading (the context credit's "before")
        self._context_mb: int | None = self._context_override()
        self._context_fixed = self._context_mb is not None

    @staticmethod
    def _context_override() -> int | None:
        raw = os.environ.get("WHISPER_CUDA_CONTEXT_MB", "").strip()
        if not raw:
            return None
        try:
            return max(0, min(CONTEXT_CREDIT_CAP_MB, int(float(raw))))
        except ValueError:
            log.warning("WHISPER_CUDA_CONTEXT_MB=%r is not a number; learning the credit instead", raw)
            return None

    def context_credit_mb(self) -> int:
        """MB the CUDA context already holds: the learned value while a Whisper model is resident, else 0."""
        if self._context_mb is None:
            return 0
        with self._meta:
            resident = any(models.engine(mid) == "whisper" for mid in self._cache)
        return self._context_mb if resident else 0

    # ---------------------------------------------------------------- loading
    def _load(self, path: str) -> WhisperModel:
        return WhisperModel(path, device=self.device, compute_type=self.compute_type)

    def _load_parakeet(self, path: str):
        """onnx-asr engine for the files at `path`; the VAD comes from its own cache folder."""
        provider = "cpu" if models.parakeet_provider() == "cpu" else "cuda"      # `auto`'s GPU side is cuda
        return parakeet.ParakeetEngine(path, provider, vad_path=models.vad_snapshot()).load()

    def _load_parakeet_cpu(self, path: str):
        """`auto`'s CPU session: the int8 files on the CPU EP, never touching the card."""
        return parakeet.ParakeetEngine(path, "cpu", vad_path=models.vad_snapshot()).load()

    def need_mb(self, model_id: str, audio_s: float | None = None) -> int:
        """What a load (or a run of `audio_s` seconds) needs free before it starts.

        Whisper: weights plus the CUDA context. Parakeet: **0** on the CPU provider (it holds RAM instead),
        L1's measured fp32 peak on CUDA — 3,800 MB for a normal clip, 5,450 MB for long audio, which is the
        case that OOMed beside a resident large-v3 and therefore has to plan for the whole card.
        """
        if models.engine(model_id) == "cohere":
            return COHERE_MB
        if models.engine(model_id) == "parakeet":
            if models.runs_on_cpu(model_id):
                return 0
            if audio_s is not None and audio_s > PARAKEET_LONG_AUDIO_S:
                return PARAKEET_LONG_MB
            return PARAKEET_CUDA_MB
        weights = models.weights_bytes(model_id) or 0
        return max(0, int(weights / MB) + VRAM_OVERHEAD_MB - self.context_credit_mb())

    def last_load_ms(self, model_id: str) -> int | None:
        """How long the last load of `model_id` took in this process (None before the first one)."""
        with self._meta:
            return self._load_ms.get(model_id)

    def free_mb(self) -> int | None:
        """Free VRAM in MB, or None when the card cannot be read.

        Uses the same injectable seam as the pre-flight, so a caller can decide whether something else on the
        card must step aside *before* asking for a load (the transcription path checks the TTS child this way).
        """
        return self._free_mb()

    def is_loaded(self, model_id: str) -> bool:
        """Resident either way: in VRAM or (Parakeet on the CPU) in RAM."""
        with self._meta:
            return model_id in self._cache or model_id in self._cpu_cache

    def loaded_ids(self) -> list[str]:
        """Every resident model: the VRAM ones first, then the CPU ones.

        `stats()["loaded_models"]` deliberately stays VRAM-only (what the card holds, what the 507 names);
        a row's `loaded` is this list.
        """
        with self._meta:
            return [*self._cache, *self._cpu_cache]

    def holders(self) -> list[dict]:
        """The models currently holding VRAM, largest first (for the 507 body)."""
        with self._meta:
            ids = list(self._cache)
        out = [{"name": mid, "mb": self.need_mb(mid)} for mid in ids]
        return sorted(out, key=lambda h: -h["mb"])

    def _all_holders(self) -> list[dict]:
        """`holders()` plus the siblings' (for a 507 raised here), largest first."""
        out = self.holders()
        if self._extra_holders is not None:
            try:
                out.extend(self._extra_holders())
            except Exception:  # noqa: BLE001 - a broken callback must not turn a 507 into a 500
                log.warning("vram: could not list the other VRAM holders", exc_info=True)
        return sorted(out, key=lambda h: -h["mb"])

    def _lru_victim(self, keep: str) -> str | None:
        with self._meta:
            for mid in self._cache:
                if mid != keep:
                    return mid
        return None

    def _evict_for_capacity(self, incoming: str) -> None:
        """Free a slot *before* loading: drop LRU models while the cache is full. Caller holds `gpu`.

        This is what keeps two CUDA models off the GPU at once: with `max_loaded=1` the resident model is
        gone before `incoming` starts allocating, not after it is already resident.
        """
        while True:
            with self._meta:
                if len(self._cache) < self.max_loaded:
                    return
                victim = next((mid for mid in self._cache if mid != incoming), None)
            if victim is None:
                return
            log.info("max_loaded=%d reached; unloading %s before loading %s", self.max_loaded, victim, incoming)
            self.unload(victim, f"LRU (max {self.max_loaded} loaded, making room for {incoming})")

    def _ensure_free(self, need: int, keep: str, detail: str | None = None) -> None:
        """Free-VRAM pre-flight: evict LRU models until `need` MB is free, or raise 507. Caller holds `gpu`.

        When this cache has nothing left to drop, the optional `sibling_unload` is asked to free the other
        models on the card. It is the defensive half of the swap: a transcription path that forgot to release
        the sibling proactively still cannot OOM because of it. The sibling is a **chain** (stage MT: the
        built-in clean-up model first, then an idle TTS child), and each call releases at most one of them, so
        it is called again while it keeps freeing something — at most `SIBLING_STEPS` times. A sibling that
        frees nothing (or raises) leaves the honest 507 in place.
        """
        need_fn = need if callable(need) else (lambda: need)   # re-read after each eviction (the credit moves)
        if need_fn() <= 0:                     # a CPU model: nothing on the card is involved
            return
        sibling_steps = 0
        while True:
            free = self._free_mb()
            self._last_free = free
            if free is None:                      # no nvidia-smi (CPU/dev): let the load decide
                return
            need = need_fn()
            if free >= need:
                return
            victim = self._lru_victim(keep)
            if victim is not None:
                log.info("vram: %d MB free, %d MB needed for %s; unloading %s", free, need, keep, victim)
                self.unload(victim, "vram pre-flight")
                continue
            if sibling_steps < SIBLING_STEPS and self._sibling_unload is not None:
                sibling_steps += 1
                try:
                    freed = self._sibling_unload()
                except Exception:  # noqa: BLE001 - a broken sibling must not turn a 507 into a crash
                    log.exception("vram pre-flight: the sibling unload failed")
                    freed = False
                    sibling_steps = SIBLING_STEPS
                if freed:
                    log.info("vram: %d MB free, %d MB needed for %s; the sibling was unloaded",
                             free, need, keep)
                    continue
            raise VRAMInsufficient(need, free, self._all_holders(), detail=detail)

    def acquire(self, model_id: str, audio_s: float | None = None):
        """The loaded model, loading it first if needed.

        Caller must hold `self.gpu` for a GPU model, or `self.cpu` for a CPU one (`models.runs_on_cpu`): the
        two locks are disjoint, so an English command on the CPU provider never waits for a Whisper chunk.
        `audio_s` is the clip's length when the caller knows it before loading (Parakeet's long-audio case).
        """
        if models.runs_on_cpu(model_id):
            return self._acquire_cpu(model_id)

        with self._meta:
            wm = self._cache.get(model_id)
            if wm is not None:
                self._cache.move_to_end(model_id)
                self._stamp(model_id)
            else:
                wm = None
        if wm is not None:
            # Resident, but a long clip needs more of the card than the load did: reserve the difference.
            extra = self.need_mb(model_id, audio_s) - self.need_mb(model_id)
            self._ensure_free(extra, model_id, self._detail(model_id, audio_s))
            return wm

        if models.engine(model_id) == "cohere":
            # A child process per request: it never takes a loaded slot (so idle unload has nothing to drop),
            # and Turbo for Live is evicted by the pre-flight only when the card is really short.
            if not models.present(model_id):
                raise models.NotInstalled(model_id)
            if not os.access(cohere.BIN, os.X_OK):      # a bind-mounted newer worker on an old image has no CLI
                raise models.NotInstalled(model_id)
            self._ensure_free(COHERE_MB, model_id)
            return cohere.CohereEngine(models.snapshot(model_id) / models.COHERE_FILE, models.cohere_vad_path())

        path = models.snapshot(model_id)
        if path is None:
            raise models.NotInstalled(model_id)

        detail = self._detail(model_id, audio_s)
        self._evict_for_capacity(model_id)      # a slot first: never load next to a model we must drop anyway
        self._ensure_free(lambda: self.need_mb(model_id, audio_s), model_id, detail)
        need = self.need_mb(model_id, audio_s)      # after the pre-flight: the credit only counts a resident model
        with self._meta:
            cold = not any(models.engine(mid) == "whisper" for mid in self._cache)
        learn = not self._context_fixed and models.engine(model_id) == "whisper" and cold
        free_before = self._last_free if learn else None      # the pre-flight's own reading, no extra probe
        t0 = time.time()
        try:
            wm = self._loader_for(model_id)(str(path))
        except Exception as exc:  # noqa: BLE001 - a CUDA failure must become a 507, not a dead worker
            self._release_failed_load(exc)
            if not _is_cuda_error(exc):
                raise
            free = self._free_mb()
            log.error("loading %s failed on the GPU (%s MB free): %s", model_id, free, exc)
            raise VRAMInsufficient(need, free, self._all_holders(), detail=f"{type(exc).__name__}: {exc}"[:300]) \
                from exc
        log.info("loaded %s from %s in %.1fs", model_id, path, time.time() - t0)
        self._learn_context(model_id, free_before)

        with self._meta:
            self._load_ms[model_id] = int((time.time() - t0) * 1000)
            self._cache[model_id] = wm
            self._cache.move_to_end(model_id)
            self._stamp(model_id)
        return wm

    @staticmethod
    def _release_failed_load(exc: BaseException) -> None:
        """A load that died halfway leaves its half-built model alive in the traceback's frames: drop them and
        empty the allocator's cache so the process does not keep gigabytes with no model resident (QA W2)."""
        traceback.clear_frames(exc.__traceback__)
        gc.collect()
        torch = sys.modules.get("torch")
        try:
            if torch is not None and torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:  # noqa: BLE001 - best effort; the 507 is what matters
            log.debug("vram: empty_cache after a failed load did not work", exc_info=True)

    def _learn_context(self, model_id: str, free_before: int | None) -> None:
        """A cold load (no Whisper resident before it): the context now exists; learn its size from what the card
        lost. `free_before` is only given for such a load, so a second model loaded beside a resident one never
        reaches the minimum below. A reading under `CONTEXT_LEARN_FLOOR_MB` is ignored: the context was already
        there (a reload after every model was unloaded), and `min()` would decay the credit to 0."""
        if models.engine(model_id) != "whisper":
            return
        self._context_live = True
        if free_before is None or self._context_fixed:
            return
        free_after = self._free_mb()
        if free_after is None:
            return
        weights_mb = int((models.weights_bytes(model_id) or 0) / MB)
        learned = max(0, min(CONTEXT_CREDIT_CAP_MB, free_before - free_after - weights_mb))
        if learned < CONTEXT_LEARN_FLOOR_MB:
            log.info("vram: ignored a CUDA context reading of %d MB for %s (the context already existed)", learned,
                     model_id)
            return
        self._context_mb = learned if self._context_mb is None else min(self._context_mb, learned)
        log.info("vram: learned a CUDA context of ~%d MB from loading %s", learned, model_id)

    def _loader_for(self, model_id: str):
        """The injected/default loader for this model's engine (the test seam is Whisper's)."""
        return self._parakeet_loader if models.engine(model_id) == "parakeet" else self._loader

    @staticmethod
    def _detail(model_id: str, audio_s: float | None) -> str | None:
        """The 507's `detail`: names the one case where the card's whole budget was the reason."""
        if models.engine(model_id) == "parakeet" and not models.runs_on_cpu(model_id) \
                and audio_s is not None and audio_s > PARAKEET_LONG_AUDIO_S:
            return "parakeet_long_audio"
        return None

    def _acquire_cpu(self, model_id: str):
        """The CPU model, loading it first if needed. Caller holds `self.cpu`; no VRAM is involved."""
        with self._meta:
            model = self._cpu_cache.get(model_id)
            if model is not None:
                self._cpu_cache.move_to_end(model_id)
                self._stamp(model_id)
                return model

        path = models.snapshot(models.base_id(model_id))
        if path is None:
            raise models.NotInstalled(models.base_id(model_id))
        t0 = time.time()
        loader = self._parakeet_cpu_loader if models.is_cpu_twin(model_id) else self._parakeet_loader
        model = loader(str(path))      # a CPU model is always Parakeet (models.runs_on_cpu)
        elapsed = time.time() - t0
        # One slot: the previous CPU model is dropped before the new one is published, so RAM never holds
        # two copies and `_used` never describes a model that is gone.
        for stale in [mid for mid in self._cpu_cache if mid != model_id]:
            self.unload(stale, f"replaced by {model_id} (one CPU slot)")
        with self._meta:
            self._load_ms[model_id] = int(elapsed * 1000)
            self._cpu_cache[model_id] = model
            self._cpu_cache.move_to_end(model_id)
            self._stamp(model_id)
        log.info("loaded %s (CPU, no VRAM) from %s in %.1fs", model_id, path, elapsed)
        return model

    # ---------------------------------------------------------------- unloading
    def unload(self, model_id: str | None = None, reason: str = "requested") -> bool:
        """Drop one model, or all of them. Caller must hold the model's own lock (or hold nothing, when idle).

        An engine that owns sessions (`ParakeetEngine`) is told to drop them here: dropping our reference
        alone would leave the ORT sessions (and the CUDA arena they hold) alive until gc runs.
        """
        with self._meta:
            ids = [mid for mid in self._cache if model_id in (None, mid)]
            dropped = [self._cache.pop(mid) for mid in ids]
            cpu_ids = [mid for mid in self._cpu_cache if model_id in (None, mid)]
            dropped += [self._cpu_cache.pop(mid) for mid in cpu_ids]
            for mid in [*ids, *cpu_ids]:
                self._used.pop(mid, None)
                self._used_wall.pop(mid, None)
        ids += cpu_ids
        if not ids:
            return False
        for model in dropped:
            release = getattr(model, "unload", None)
            if callable(release):
                try:
                    release()
                except Exception:  # noqa: BLE001 - a broken teardown must not keep the slot
                    log.exception("unloading %s: the engine's own teardown failed", model_id)
        gc.collect()                               # ctranslate2/ORT release their device buffers on destruction
        log.info("unloaded %s (%s)", ", ".join(ids), reason)
        return True

    def _stamp(self, model_id: str) -> None:
        """Record a use of `model_id` now. Caller holds `_meta`."""
        self._used[model_id] = self._clock()
        self._used_wall[model_id] = self._wall()

    def touch(self, model_id: str) -> None:
        """A request on `model_id` just **ended**: its idle time starts now (MI fix).

        `acquire` stamps at the start, so before this a 20-minute file looked idle the moment it finished and
        a 5-minute timer unloaded the model between two chunks. A model that is no longer resident is ignored.
        """
        with self._meta:
            if model_id in self._cache or model_id in self._cpu_cache:
                self._stamp(model_id)

    def effective_idle_min(self) -> float | None:
        """The timer in force: None for "never", else `max(floor, setting)` while Live's floor is set."""
        if self.idle_unload_min is None:
            return None
        return max(float(self.floor_min), self.idle_unload_min) if self.floor_min else self.idle_unload_min

    def maybe_idle_unload(self) -> list[str]:
        """Unload models idle for the timer in force; skipped while a request holds their lock, or for never."""
        done = self._idle_unload(self._cache, self.gpu)
        done += self._idle_unload(self._cpu_cache, self.cpu)
        return done

    def _idle_unload(self, cache: dict, lock: threading.Lock) -> list[str]:
        minutes = self.effective_idle_min()
        if minutes is None:                         # "never": no idle timer (pressure may still evict)
            return []
        idle_s = minutes * 60
        now = self._clock()
        with self._meta:
            due = [mid for mid in cache if now - self._used.get(mid, now) >= idle_s]
        if not due:
            return []
        if not lock.acquire(blocking=False):
            return []
        done = []
        try:
            now = self._clock()
            with self._meta:                       # a request may have run while we waited for the lock
                due = [mid for mid in due if mid in cache and now - self._used.get(mid, now) >= idle_s]
                idle = {mid: now - self._used.get(mid, now) for mid in due}
            for mid in due:
                if self.unload(mid, f"idle {idle[mid] / 60:.1f} min"):
                    done.append(mid)
        finally:
            lock.release()
        return done

    def idle_state(self) -> dict:
        """The whisper kind's facts for `/health` → `idle` (no lock beyond `_meta`, so it never waits for the GPU).

        Counted on the most recently used resident model: with `max_loaded=1` there is only one, and with more it
        says when the last of them goes. `vram_mb` is the card's share (a CPU Parakeet holds RAM, so it counts 0).
        """
        now = self._clock()
        with self._meta:
            ids = [*self._cache, *self._cpu_cache]
            vram_ids = list(self._cache)
            stamps = [(self._used[mid], self._used_wall.get(mid)) for mid in ids if mid in self._used]
        latest = max(stamps, key=lambda p: p[0]) if stamps else None
        return {
            "models": list(dict.fromkeys(models.base_id(mid) for mid in ids)),   # never the internal @cpu key
            "loaded": bool(ids),
            "vram_mb": sum(self.need_mb(mid) for mid in vram_ids),
            "idle_for_s": (now - latest[0]) if latest else None,
            "last_used_at": _iso(latest[1]) if latest and latest[1] else None,
        }

    # ---------------------------------------------------------------- info
    def set_idle_minutes(self, minutes: float | None) -> None:
        """Apply an already validated whisper setting (None = never). The idle clock is **not** reset."""
        self.idle_unload_min = None if minutes is None else float(minutes)
        log.info("whisper idle unload set to %s", "never" if minutes is None else f"{minutes:g} min")

    def set_floor(self, minutes: int) -> None:
        """Live's transient keep-warm floor (0 clears it). Never persisted."""
        self.floor_min = max(0, int(minutes))

    def set_idle_unload_min(self, value) -> float:
        """Legacy setter (`POST /config {idle_unload_min}`): any number 0–1440."""
        if isinstance(value, bool):
            raise ValueError("idle_unload_min must be a number")
        try:
            v = float(value)
        except (TypeError, ValueError):
            raise ValueError("idle_unload_min must be a number")
        if not 0 <= v <= 24 * 60:
            raise ValueError("idle_unload_min must be between 0 and 1440")
        self.idle_unload_min = v
        log.info("idle_unload_min set to %s", v)
        return v

    def stats(self) -> dict:
        """The card's models (`loaded_models`/`loaded_bytes` are VRAM only: see `loaded_ids()`)."""
        with self._meta:
            loaded = list(self._cache)
            last = max(self._used_wall.values()) if self._used_wall else None
        loaded_bytes = sum(models.weights_bytes(mid) or 0 for mid in loaded)
        return {
            "loaded_models": loaded,
            "max_loaded": self.max_loaded,
            "idle_unload_min": self.idle_unload_min,
            "loaded_bytes": loaded_bytes,
            "last_used_at": datetime.fromtimestamp(last, timezone.utc).isoformat(timespec="seconds")
            if last else None,
        }


def _iso(wall: float) -> str:
    """Epoch seconds → `2026-10-31T10:00:00Z` (display only)."""
    return datetime.fromtimestamp(wall, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
