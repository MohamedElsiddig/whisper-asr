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

Stage 1 (this file) is the decision and the contract. Loading, downloading and `POST /text/generate` come
with stage 2 (`textruntime.py` holds the hooks; `GENERATE_WIRED` keeps `supported` false until then).
"""
import logging
import os
from dataclasses import dataclass
from pathlib import Path

import models

log = logging.getLogger("asr-api.textmodels")

MB = 1024 * 1024

# What a text download reports when there is none (same shape as the Whisper downloader's state).
IDLE_DOWNLOAD = {"status": "idle", "model_id": None, "bytes": 0, "total": None, "error": None}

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
    """One downloadable GGUF. `files` is what a download must produce and what `installed()` checks."""

    id: str
    label: str                 # what the card's select shows
    quant: str
    repo: str                  # Hugging Face repo (download allowlist)
    files: tuple[tuple[str, int, str], ...]   # (filename, bytes, sha256 from the Hub's LFS oid)
    peak_mb: int               # weights + KV cache + CUDA context while it is loaded
    licence: str
    min_band: str = "min_total_mb"   # which threshold gates it: the 7B uses `large_total_mb`
    runtime: str = "llama.cpp"

    @property
    def size_bytes(self) -> int:
        return sum(size for _name, size, _sha in self.files)

    def need_mb(self) -> int:
        """Free VRAM a load needs on top of nothing else: the weights' peak plus the runtime reserve."""
        return self.peak_mb + RUNTIME_RESERVE_MB


# Sizes and sha256s are the Hub's own numbers (`/api/models/<repo>/tree/main?blobs=true`), so a truncated
# or swapped file is caught by size now and by checksum after a download (stage 2).
MODELS: dict[str, TextModel] = {
    "text-qwen2.5-3b-q4": TextModel(
        id="text-qwen2.5-3b-q4",
        label="qwen2.5-3b-instruct",
        quant="Q4_K_M",
        repo="Qwen/Qwen2.5-3B-Instruct-GGUF",
        files=(("qwen2.5-3b-instruct-q4_k_m.gguf", 2_104_932_768,
                "626b4a6678b86442240e33df819e00132d3ba7dddfe1cdc4fbb18e0a9615c62d"),),
        peak_mb=2867,          # 2.0 GB of weights + ~0.8 GB of context/workspace: the card's "2.8 GB"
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
        peak_mb=5530,          # 4.4 GB of weights + ~1.0 GB of context/workspace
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


def need_mb(model_id: str | None = None) -> int:
    return get(model_id).need_mb()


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


def policy(total_mb, whisper_worst_mb=None, mem_kind: str = "vram", model_id: str | None = None) -> dict:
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
        "need_mb": known.need_mb(),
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


def allowed(model_id: str, total_mb, whisper_worst_mb=None) -> bool:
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
    return policy(total, whisper_worst_mb, model_id=model_id)["band"] in ("swap", "room")


def models_info(total_mb=None, loaded=(), download: dict | None = None,
                whisper_worst_mb=None) -> list[dict]:
    """One row per model for `/health` and `/api/system` (`download` is the text downloader's state)."""
    out = []
    for model_id in ids():
        known = get(model_id)
        present = installed(model_id)
        out.append({
            "id": known.id,
            "label": known.label,
            "quant": known.quant,
            "repo": known.repo,
            "size_bytes": size_on_disk(model_id) if present else known.size_bytes,
            "peak_mb": known.peak_mb,
            "need_mb": known.need_mb(),
            "min_total_mb": min_total_mb(model_id),
            "licence": known.licence,
            "runtime": known.runtime,
            "installed": present,
            # `verified` = every file is at its pinned size; the sha256 is only read after a download,
            # so stage 2 sets `checksum_checked` once it has hashed the file ("checksum verified" is
            # never claimed from sizes alone).
            "verified": present,
            "checksum_checked": False,
            "loaded": model_id in set(loaded or ()),
            "default": model_id == default_id(),
            "allowed": allowed(model_id, total_mb, whisper_worst_mb),
            "path": str(path(model_id)),
            "download": dict(download or IDLE_DOWNLOAD),
        })
    return out
