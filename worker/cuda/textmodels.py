"""The built-in clean-up / translation text model for the CUDA worker: registry + VRAM policy.

Design change #44 (approved 2026-10-24). The card decides from **this card's** memory, not the platform:

    off    total < 6000 MB, or total - Whisper < 4500 MB   not available on this card
    swap   6000-11499 MB                                   only with "Unload Whisper while cleaning up"
    room   total >= 11500 MB                               Whisper and the text model both stay resident
    7B     total >= 16000 MB                               below that the option is listed but not allowed

`total` is the GPU's own total memory in MB (nvidia-smi reports MiB; the card renders it as GB with
`/ 1024`). The thresholds are the owner's approved numbers and are overridable with the `TEXT_*_MB`
environment variables, so a machine that needs different bands can be tuned without a rebuild.

Everything here is pure: no GPU, no llama.cpp import, no filesystem writes. The weights themselves live in
`TEXT_MODELS_DIR` (`/models/text` in the container = `worker/cuda/models/text` on the host, a volume), so a
rebuild never re-downloads them. The runtime is `llama-cpp-python` (llama.cpp) inside the worker image, not
on the host: the owner's rule is that a feature runs in Docker (2026-10-24).

This file is the decision, the registry and the files on disk. Loading and generation live in
`textruntime.py`; the downloader in `textdownloader.py`; the routes in `server.py` (`/text/*`, stage 2).
"""
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

import models

log = logging.getLogger("asr-api.textmodels")

MB = 1024 * 1024

# What a text download reports when there is none (same shape as the Whisper downloader's state).
IDLE_DOWNLOAD = {"status": "idle", "model_id": None, "bytes": 0, "total": None, "error": None}

# Context sizes this worker offers for the built-in model (LM-Studio-style 8K / 16K / 32K), and the one it
# uses unless `TEXT_N_CTX` says otherwise. The KV cache is the only part of the footprint that grows with the
# context, so every option is costed per model (`kv_mb`) and published to the console (`context_options`).
# Owner decision 2026-10-24: 16 384 by default (a 6 000-character Arabic batch is ~3 000 prompt tokens and
# asks for ~4 000 back, which 8 192 cannot hold once the reply is counted), never a hard-coded one-off.
CTX_OPTIONS = (8192, 16384, 32768)
DEFAULT_N_CTX = 16384

# `TEXT_N_CTX` may pick any of the three options; anything else is ignored with one warning.
_warned_ctx: set[str] = set()

# Owner-approved band constants (#44a, decisions 2026-10-24), in MB (= MiB, as nvidia-smi reports).
MIN_TOTAL_MB = 6000        # below this the card cannot run a clean-up at all
TIGHT_TOTAL_MB = 11500     # at or above this Whisper and the text model both stay resident ("room")
LARGE_TOTAL_MB = 16000     # at or above this the 7B model is allowed (#44b)
HEADROOM_MB = 4500         # `total - Whisper` must leave at least this much, else the card is "off"
RUNTIME_RESERVE_MB = 1700  # llama.cpp's CUDA context + the desktop's share, on top of the weights

# Exact copy from the approved mockup (`p44-textmodel.md` §4). The card renders `reason` verbatim.
UNKNOWN_REASON = "The GPU worker does not report its memory, so the clean-up model can't be sized."
REASON_VERDICT = {
    "room": "{size} · both models fit",
    "swap": "{size} · fits if Whisper is unloaded",
    "off": "{size} · too small for the clean-up model",
}


@dataclass(frozen=True)
class TextModel:
    """One downloadable GGUF. `files` is what a download must produce and what `installed()` checks.

    The footprint is `base_mb` (weights + llama.cpp's CUDA context/workspace) **plus** the KV cache, the
    only part that grows with `n_ctx`. The KV figure is **measured, not the textbook one**: Qwen2.5 is GQA
    at f16, so two tensors cost 2 × layers × kv-heads × head-dim × 2 bytes per token — 36 KB/token for the
    3B (36 layers, 2 KV heads, head_dim 128) and 56 KB for the 7B (28 × 4 × 128) — but llama.cpp really
    allocates ~71 KB/token for the 3B (it keeps a transposed V buffer and pads the KV width). Measured on
    the real GGUF at 8K / 16K / 32K: 2623 / 3171 / 4291 MB above the idle card, one straight line with a
    71 KB/token slope. Publishing the textbook number would have under-stated a 32K load by ~850 MB, and
    `need_mb` is what the 507 pre-flight trusts, so the measured slope is the one that ships.
    """

    id: str
    label: str                 # what the card's select shows
    quant: str
    repo: str                  # Hugging Face repo (download allowlist)
    files: tuple[tuple[str, int, str], ...]   # (filename, bytes, sha256 from the Hub's LFS oid)
    base_mb: int               # weights + CUDA context/workspace, no KV cache (measured, rounded up)
    kv_mb_per_1k: int          # KV cache MB per 1 024 tokens: measured 3B, derived 7B (1.556x its KV)
    licence: str
    min_band: str = "min_total_mb"   # which threshold gates it: the 7B uses `large_total_mb`
    runtime: str = "llama.cpp"

    @property
    def size_bytes(self) -> int:
        return sum(size for _name, size, _sha in self.files)

    def kv_mb(self, n_ctx: int = DEFAULT_N_CTX) -> int:
        return (self.kv_mb_per_1k * int(n_ctx) + 1023) // 1024

    def peak_mb(self, n_ctx: int = DEFAULT_N_CTX) -> int:
        """Everything the model holds while it is loaded at this context."""
        return self.base_mb + self.kv_mb(n_ctx)

    def need_mb(self, n_ctx: int = DEFAULT_N_CTX) -> int:
        """Free VRAM a load needs on top of nothing else: this context's peak plus the runtime reserve."""
        return self.peak_mb(n_ctx) + RUNTIME_RESERVE_MB


# Sizes and sha256s are the Hub's own numbers (`/api/models/<repo>/tree/main?blobs=true`), so a truncated
# or swapped file is caught by size now and by checksum after a download (stage 2). `base_mb` and
# `kv_mb_per_1k` are the measured 3B footprint written as `base + slope x n_ctx`; the 7B is an estimate.
MODELS: dict[str, TextModel] = {
    "text-qwen2.5-3b-q4": TextModel(
        id="text-qwen2.5-3b-q4",
        label="qwen2.5-3b-instruct",
        quant="Q4_K_M",
        repo="Qwen/Qwen2.5-3B-Instruct-GGUF",
        files=(("qwen2.5-3b-instruct-q4_k_m.gguf", 2_104_932_768,
                "626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d"),),
        # 2 008 MB of weights + the CUDA context and workspace, from the measured 8K footprint
        # (2623 MB) minus 8 × 72 MB of KV. Rounded up, so every published peak is >= the measured one.
        base_mb=2060,
        kv_mb_per_1k=72,       # measured 71 KB/token on the real GGUF (see the class docstring)
        licence="Apache-2.0",
    ),
    "text-qwen2.5-7b-q4": TextModel(
        id="text-qwen2.5-7b-q4",
        label="qwen2.5-7b-instruct",
        quant="Q4_K_M",
        repo="Qwen/Qwen2.5-7B-Instruct-GGUF",
        files=(("qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf", 3_993_201_344,
                "dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db"),
               ("qwen2.5-7b-instruct-q4_k_m-00002-of-00002.gguf", 689_872_288,
                "539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a")),
        # 4 466 MB of weights + ~0.6 GB of context/workspace (stage-1 estimate, rounded up; this model is
        # not on the owner's disk, so it is an estimate and the card says so).
        base_mb=5082,
        # 72 x (28 layers x 4 KV heads x 128) / (36 x 2 x 128) = 72 x 1.556 = 112: the same measured
        # per-KV-element cost. Estimated, not measured (the 7B weights are not downloaded here).
        kv_mb_per_1k=112,
        licence="Apache-2.0",
        min_band="large_total_mb",
    ),
}

DEFAULT_ID = "text-qwen2.5-3b-q4"

# What the app may send (the card's `3b`/`7b` values, the label, the repo, the full id).
ALIASES = {
    "3b": "text-qwen2.5-3b-q4",
    "qwen2.5-3b": "text-qwen2.5-3b-q4",
    "qwen2.5-3b-instruct": "text-qwen2.5-3b-q4",
    "text-qwen2.5-3b-q4": "text-qwen2.5-3b-q4",
    "qwen/qwen2.5-3b-instruct-gguf": "text-qwen2.5-3b-q4",
    "7b": "text-qwen2.5-7b-q4",
    "qwen2.5-7b": "text-qwen2.5-7b-q4",
    "qwen2.5-7b-instruct": "text-qwen2.5-7b-q4",
    "text-qwen2.5-7b-q4": "text-qwen2.5-7b-q4",
    "qwen/qwen2.5-7b-instruct-gguf": "text-qwen2.5-7b-q4",
}


class UnknownTextModel(ValueError):
    """Not a model this worker knows (the API answers 400 rather than guessing)."""


def resolve(value) -> str | None:
    """A request's model (`3b`, `7b`, a label, a repo) -> known id, or None."""
    if not isinstance(value, str):
        return None
    v = value.strip()
    if not v:
        return None
    return ALIASES.get(v) or ALIASES.get(v.lower())


def default_id() -> str:
    raw = (os.environ.get("TEXT_MODEL") or DEFAULT_ID).strip()
    return resolve(raw) or DEFAULT_ID


def get(model_id: str | None) -> TextModel:
    known = MODELS.get(model_id or "")
    if known is None:
        raise UnknownTextModel(f"unknown text model: {model_id!r}; known: {', '.join(MODELS)}")
    return known


def ids() -> list[str]:
    """Every model to report: the default first, then the rest."""
    return list(dict.fromkeys([default_id(), *MODELS]))


def need_mb(model_id: str | None = None, n_ctx: int = DEFAULT_N_CTX) -> int:
    """Free VRAM a load of this model needs at this context (peak + the runtime reserve)."""
    return get(model_id).need_mb(n_ctx)


def peak_mb(model_id: str | None = None, n_ctx: int = DEFAULT_N_CTX) -> int:
    """Everything this model holds while it is loaded at this context."""
    return get(model_id).peak_mb(n_ctx)


def context_options(model_id: str | None = None, active_n_ctx: int = DEFAULT_N_CTX) -> list[dict]:
    """The context sizes this worker offers, each costed: `kv_mb` is what the context *adds*.

    Published in `/health`/`/api/system` (`text_model.context_options`), so the console can show the
    LM-Studio-style choice (`16K · +0.6 GB`) from the worker's own numbers instead of a second copy.
    """
    known = get(model_id)
    return [{
        "n_ctx": n_ctx,
        "kv_mb": known.kv_mb(n_ctx),
        "total_mb": known.peak_mb(n_ctx),
        "default": n_ctx == DEFAULT_N_CTX,
        "active": n_ctx == int(active_n_ctx),
    } for n_ctx in CTX_OPTIONS]


def min_total_mb(model_id: str | None = None) -> int:
    """The card total this model needs, from the thresholds in force (the 7B reads `large_total_mb`)."""
    return thresholds()[get(model_id).min_band]


# ---------------------------------------------------------------- files on disk


def root() -> Path:
    """Where the weights live. Read at call time so a test (or a volume) can point it anywhere."""
    raw = os.environ.get("TEXT_MODELS_DIR")
    return Path(raw) if raw else Path(models.MODELS_ROOT) / "text"


def folder(model_id: str) -> Path:
    return root() / model_id


def path(model_id: str) -> Path:
    """The file llama.cpp is handed: the first (or only) shard of the GGUF."""
    return folder(model_id) / get(model_id).files[0][0]


def installed(model_id: str) -> bool:
    """Every pinned file is on disk at its pinned size. Cheap enough for `/health` (no checksum read)."""
    try:
        known = get(model_id)
    except UnknownTextModel:
        return False
    for name, size, _sha in known.files:
        try:
            if (folder(model_id) / name).stat().st_size != size:
                return False
        except OSError:
            return False
    return True


def size_on_disk(model_id: str) -> int | None:
    """Bytes actually present (for a download's progress bar), None when nothing is there."""
    total = 0
    for name, _size, _sha in get(model_id).files:
        try:
            total += (folder(model_id) / name).stat().st_size
        except OSError:
            pass
    return total or None


# ---------------------------------------------------------------- checksums
#
# A file's size is checked on every `/health` poll (`installed()`); its sha256 is only read after a download,
# which writes this marker. "Checksum verified" is never claimed from a size alone, and a stale marker (an
# updated registry pin) is ignored rather than trusted.

MARKER = ".verified.json"


def marker_path(model_id: str) -> Path:
    return folder(model_id) / MARKER


def record_checksums(model_id: str) -> None:
    """Write the marker after every pinned file has really been hashed and matched (called by the downloader)."""
    known = get(model_id)
    payload = {
        "model_id": model_id,
        "sha256": {name: sha for name, _size, sha in known.files},
        "size": {name: size for name, size, _sha in known.files},
        "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    dest = marker_path(model_id)
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    os.replace(tmp, dest)


def checksum_checked(model_id: str) -> bool:
    """True only when a marker says every pinned file was hashed and matched these exact pins."""
    if not installed(model_id):          # a marker is no use if a file has since gone or changed size
        return False
    try:
        known = get(model_id)
        payload = json.loads(marker_path(model_id).read_text(encoding="utf-8"))
    except (UnknownTextModel, OSError, ValueError):
        return False
    if not isinstance(payload, dict) or payload.get("model_id") != model_id:
        return False
    if payload.get("sha256") != {name: sha for name, _size, sha in known.files}:
        return False
    if payload.get("size") != {name: size for name, size, _sha in known.files}:
        return False
    return True


# ---------------------------------------------------------------- thresholds


_warned: set[tuple[str, str]] = set()


def _warn_once(name: str, raw: str, message: str, default: int) -> None:
    """Log a bad override once, not on every /health poll (the block reads these on each request)."""
    if (name, raw) in _warned:
        return
    _warned.add((name, raw))
    log.warning(message, name, raw, default)


def _env_mb(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(float(raw))
    except (TypeError, ValueError):
        _warn_once(name, raw, "%s=%r is not a number; using %d MB", default)
        return default
    if value <= 0:
        _warn_once(name, raw, "%s=%r must be positive; using %d MB", default)
        return default
    return value


def thresholds() -> dict:
    """The band constants in force, after the `TEXT_*_MB` overrides (never raises)."""
    return {
        "min_total_mb": _env_mb("TEXT_MIN_TOTAL_MB", MIN_TOTAL_MB),
        "tight_total_mb": _env_mb("TEXT_TIGHT_TOTAL_MB", TIGHT_TOTAL_MB),
        "large_total_mb": _env_mb("TEXT_LARGE_TOTAL_MB", LARGE_TOTAL_MB),
        "headroom_mb": _env_mb("TEXT_HEADROOM_MB", HEADROOM_MB),
        "runtime_reserve_mb": _env_mb("TEXT_RUNTIME_RESERVE_MB", RUNTIME_RESERVE_MB),
    }


# ---------------------------------------------------------------- the decision


def _gb(total_mb: int) -> str:
    return f"{total_mb / 1024:.1f} GB"


def _size_label(total_mb: int, mem_kind: str) -> str:
    return f"{_gb(total_mb)} unified memory" if mem_kind == "unified" else f"{_gb(total_mb)} VRAM"


def policy(total_mb, whisper_worst_mb=None, mem_kind: str = "vram", model_id: str | None = None,
           n_ctx: int = DEFAULT_N_CTX) -> dict:
    """The band for a card, and the sentence the card shows. Pure: same inputs, same answer.

    `total_mb` is the card's total memory (None = the worker cannot read it -> `unknown`).
    `whisper_worst_mb` is the **weights** of the largest installed Whisper model: the part a
    "Unload Whisper" swap actually gives back (its CUDA context is not reclaimed by unloading a model, so
    counting it here would report the owner's 8 GB card as unusable with `large-v3` installed).

    Two numbers, two questions: `headroom_mb` (4500) is the **card-level floor** the approved guard uses —
    "a built-in clean-up needs at least this much of the card" — while `need_mb` is **this model's** own
    need (peak + runtime reserve: 4567 for the 3B, 7230 for the 7B). Both read as "4.5 GB" on the card.
    """
    th = thresholds()
    known = get(model_id or default_id())
    out = {
        "band": "unknown",
        "reason": UNKNOWN_REASON,
        "mem_kind": mem_kind,
        "total_mb": total_mb,
        "min_total_mb": th["min_total_mb"],
        "tight_total_mb": th["tight_total_mb"],
        "large_total_mb": th["large_total_mb"],
        "headroom_mb": th["headroom_mb"],
        "need_mb": known.need_mb(n_ctx),
        "n_ctx": int(n_ctx),
        "whisper_worst_mb": whisper_worst_mb,
        "unload_default": None,          # what the card shows before the owner touches the switch
    }
    try:
        total = int(total_mb)
    except (TypeError, ValueError):
        return out
    if total <= 0:
        return out

    released = int(whisper_worst_mb or 0)
    if total < th["min_total_mb"] or (released and total - released < th["headroom_mb"]):
        band = "off"
    elif total >= th["tight_total_mb"]:
        band = "room"
    else:
        band = "swap"
    out.update(
        band=band,
        reason=REASON_VERDICT[band].format(size=_size_label(total, mem_kind)),
        # swap: on by default (it is what makes an 8 GB card work); room: not needed, shown disabled;
        # off: the switch does not exist on that card
        unload_default={"swap": True, "room": False, "off": None}[band],
    )
    return out


def allowed(model_id: str, total_mb, whisper_worst_mb=None, n_ctx: int = DEFAULT_N_CTX) -> bool:
    """May this model be used on a card with `total_mb` (the 7B needs 16 GB; #44b)?

    False when the card is `off` for any reason (too small, or `total - Whisper` under the headroom) and
    false below the model's own `min_total_mb`, so the card can say "7B needs 16 GB VRAM — this card has
    12.0 GB." instead of failing at load time.
    """
    try:
        total = int(total_mb)
    except (TypeError, ValueError):
        return False
    if total < min_total_mb(model_id):
        return False
    return policy(total, whisper_worst_mb, model_id=model_id, n_ctx=n_ctx)["band"] in ("swap", "room")


def models_info(total_mb=None, loaded=(), download: dict | None = None,
                whisper_worst_mb=None, n_ctx: int = DEFAULT_N_CTX) -> list[dict]:
    """One row per model for `/health` and `/api/system` (`download` is the text downloader's state).

    A row only carries the download state of **its own** model; another model's progress is not this row's.
    """
    out = []
    for model_id in ids():
        known = get(model_id)
        present = installed(model_id)
        state = dict(download or IDLE_DOWNLOAD)
        if state.get("model_id") not in (None, model_id):
            state = dict(IDLE_DOWNLOAD)
        out.append({
            "id": known.id,
            "label": known.label,
            "quant": known.quant,
            "repo": known.repo,
            "size_bytes": size_on_disk(model_id) if present else known.size_bytes,
            "peak_mb": known.peak_mb(n_ctx),
            "need_mb": known.need_mb(n_ctx),
            "kv_mb": known.kv_mb(n_ctx),
            "min_total_mb": min_total_mb(model_id),
            "licence": known.licence,
            "runtime": known.runtime,
            "installed": present,
            # `verified` = every file is at its pinned size; "checksum verified" is never claimed from
            # sizes alone — `checksum_checked` needs the downloader's sha256 marker.
            "verified": present,
            "checksum_checked": checksum_checked(model_id),
            "loaded": model_id in set(loaded or ()),
            "default": model_id == default_id(),
            "allowed": allowed(model_id, total_mb, whisper_worst_mb, n_ctx),
            "path": str(path(model_id)),
            "download": state,
        })
    return out
