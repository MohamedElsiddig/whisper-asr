"""The built-in clean-up / translation text model for the CUDA worker: registry + VRAM policy.

Design change #44 (approved 2026-10-24), registry refreshed by #47 (2026-10-26). The card decides from
**this card's** memory, not the platform:

    off    total < 6000 MB, or total - Whisper < 4500 MB   not available on this card
    swap   6000-11499 MB                                   only with "Unload Whisper while cleaning up"
    room   total >= 11500 MB                               Whisper and the text model both stay resident

Each registry row is gated by a band, so a row can be listed while it is not usable:

    2B     min_total_mb 6000        suggested from 6000 MB (the default, and the owner's 8 GB card)
    4B     min_total_mb 6000        suggested from 11500 MB (both models can stay resident)
    9B     large_total_mb 12000     never suggested: picked by hand on a card that can run it

`total` is the GPU's own total memory in MB (nvidia-smi reports MiB; the card renders it as GB with
`/ 1024`). The thresholds are the owner's approved numbers and are overridable with the `TEXT_*_MB`
environment variables, so a machine that needs different bands can be tuned without a rebuild.

Everything here is pure: no GPU, no llama.cpp import, no filesystem writes. The weights themselves live in
`TEXT_MODELS_DIR` (`/models/text` in the container = `worker/cuda/models/text` on the host, a volume), so a
rebuild never re-downloads them. The runtime is llama.cpp's `llama-server` (a supervised child, L13) inside the worker image, not
on the host: the owner's rule is that a feature runs in Docker (2026-10-24).

This file is the decision, the registry and the files on disk. Loading and generation live in
`textruntime.py`; the downloader in `textdownloader.py`; the routes in `server.py` (`/text/*`, stage 2).

#49 (owner-approved 2026-10-26) adds a second source of rows: the **custom** GGUF models the owner adds from
Hugging Face. They live in `custom.json` next to the weights (`textcustom.py` owns that file, its caps and its
Hugging Face calls) and are merged in here through `registry()`, so every lookup site (`get`, `installed`,
`path`, `ids`, the downloader, the routes) sees one list. A custom row is always `custom=True`,
`vram_unknown=True` (llama.cpp's KV cost is not derivable for every architecture, so no peak is invented),
`suggest_min_total_mb=0` (never Suggested: the owner picked it), and its `min_total_mb` is its own file size
(a lower bound), never a threshold from the band table.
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

# The full context range the worker accepts (#47g, owner 2026-10-26): a custom context is a whole number
# of 256-token blocks between 8K and the model's 64K window. The presets above stay the quick choices; a
# typed value is snapped **down** to a block (never rounded up past what the card can hold).
N_CTX_MIN = 8192
N_CTX_MAX = 65536
N_CTX_STEP = 256
N_CTX_SENTENCE = "n_ctx must be between 8192 and 65536 tokens, in steps of 256"

# Owner-approved band constants (#44a, decisions 2026-10-24), in MB (= MiB, as nvidia-smi reports).
MIN_TOTAL_MB = 6000        # below this the card cannot run a clean-up at all
TIGHT_TOTAL_MB = 11500     # at or above this Whisper and the text model both stay resident ("room")
LARGE_TOTAL_MB = 12000     # at or above this the 9B rows are allowed (#47, the "12 GB" gate)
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
    only part that grows with `n_ctx`: `kv_mb_per_1k` is the cost of 1 024 tokens (the 2B's slope is measured
    on this card, 2026-10-28; the other rows are estimates). `need_mb` is what the pre-flight trusts, so an
    optimistic slope would under-state a 32K load by hundreds of MB.

    `key` is the short name the app and the download route use (`"3.5-2b"`), explicit so nothing has to
    parse a label to find the generation. The trailing fields are what the card shows about a row:
    `community`/`experimental` mark a community distill, `languages` its honest language coverage,
    `thinking_default`/`requires_strip` a reasoning model (blocked until the clean-up drops the thinking
    block), and `suggest_min_total_mb` the card size from which this row may be Suggested (0 = never).

    #49 adds the custom rows' fields: `custom`/`group` (the list's `Custom` group), `revision` (the pinned
    commit), `arch`/`context_length` (read from the GGUF header), `licence_name`/`licence_url` (the Hub's
    `license_name`/`license_link`), `vram_estimated`/`vram_unknown` (no peak is published for a custom row),
    and `blocked_reason` (the sentence that says why this worker can't load it, e.g. an architecture its
    llama.cpp does not support). Built-in rows keep every default here, so nothing about them changes.
    """

    id: str
    label: str                 # what the card's select shows
    quant: str
    repo: str                  # Hugging Face repo (download allowlist)
    files: tuple[tuple[str, int, str], ...]   # (filename, bytes, sha256 from the Hub's LFS oid)
    base_mb: int               # weights + CUDA context/workspace, no KV cache
    kv_mb_per_1k: int          # KV cache MB per 1 024 tokens (registry figure)
    licence: str
    key: str = ""              # short registry key (`3.5-2b`); empty for ad-hoc/test models
    min_band: str = "min_total_mb"   # which threshold gates it: the 9B rows use `large_total_mb`
    runtime: str = "llama.cpp"
    community: bool = False    # a community GGUF build (the card says `Community distill · English only`)
    experimental: bool = False # usable, but not trusted silently (`experimental` chip)
    languages: str | None = None      # the honest coverage, e.g. "English only"; None = as advertised
    thinking_default: bool = False    # writes a reasoning block before the answer
    requires_strip: bool = False      # needs the thinking block dropped before the text is usable
    suggest_min_total_mb: int = 0     # card size from which this row may be Suggested; 0 = never
    # --- #49: custom rows only (a built-in row keeps every default) -------------------------------
    custom: bool = False              # added by the owner from Hugging Face (textcustom.py)
    revision: str | None = None       # the pinned commit sha (`main` was resolved at add time)
    arch: str | None = None           # `general.architecture` from the GGUF header
    context_length: int | None = None # the model's trained context (GGUF `<arch>.context_length`)
    licence_name: str | None = None   # the Hub's `license_name` (`other` + qwen-research, e.g.)
    licence_url: str | None = None    # the Hub's `license_link`
    vram_estimated: bool = False      # the footprint is an estimate (custom rows: no KV slope known)
    vram_unknown: bool = False        # no peak can be published at all (peak/need/kv are null)
    blocked_reason: str | None = None # why this worker cannot load it, in the approved words (or None)
    group: str | None = None          # the list group the card renders (`Custom`), None = built-in
    # The margin kept above `peak_mb` in `need_mb`. None = `RUNTIME_RESERVE_MB`. A row whose peak was measured as
    # the whole `llama-server` child (its own CUDA context included) needs only a small safety margin.
    reserve_mb: int | None = None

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
        reserve = RUNTIME_RESERVE_MB if self.reserve_mb is None else self.reserve_mb
        return self.peak_mb(n_ctx) + _env_mb("TEXT_RUNTIME_RESERVE_MB", reserve)


# Sizes and sha256s are the Hub's own numbers (`/api/models/<repo>/tree/main?blobs=true`), so a truncated
# or swapped file is caught by size now and by checksum after a download. `base_mb` and `kv_mb_per_1k` are the
# registry-refresh figures (single-file Q4_K_M).
#
# L13 (2026-11-01, live QA, RTX 4070 Laptop): the 2B served by the `llama-server` child (`-b 2048 -ub 512`, fully on
# the GPU, `nvidia-smi` for the child process) holds 1 538 / 1 642 / 1 850 MB at 8K / 16K / 32K. The 2B row below is
# calibrated from those figures (`base_mb` 1 450, 14 MB per 1 024 tokens: 1 562 / 1 674 / 1 898 predicted, always a
# little above the measurement) with a 300 MB margin (`reserve_mb`). The older table that follows was measured on the
# removed in-process wheel and is kept only as history.
#
# Measured 2026-10-28 (RTX 4070 Laptop, 8 188 MB, 205 MB idle): llama.cpp (llama-cpp-python 0.3.36, removed in L13) loading the
# 2B and answering one clean-up batch used this much above idle, total from `nvidia-smi`:
#
#     n_ctx   8 192   16 384   32 768   65 536
#     used    1 840    1 936    2 234    3 194 MB     (8K -> 64K adds 1 354 MB, ~24 MB per 1 024 tokens)
#
# so the 2B carries `kv_mb_per_1k = 24`. Its `base_mb` stays 1 750 although the measured intercept is ~1 647:
# the conservative intercept keeps `peak_mb` above the real load at every context (1 942 / 2 134 / 2 518 / 3 286
# predicted vs 1 840 / 1 936 / 2 234 / 3 194 measured, i.e. +100 to +290 MB of headroom). The 4B, 9B and 3.8
# rows are **unmeasured estimates, deliberately conservative, and their slopes are not scaled from the 2B's**:
# only the 2B has been loaded on a real GPU, so a real load of one of them should replace its figures here.
#
# #47 (owner 2026-10-26): no Qwen2.5 row is offered any more. Their names stay in `ALIASES` so an existing
# setting still resolves, but to the 2B — the old 2.5 files are never loaded again.
MODELS: dict[str, TextModel] = {
    "text-qwen3.5-2b-q4": TextModel(
        id="text-qwen3.5-2b-q4",
        key="3.5-2b",
        label="qwen3.5-2b-instruct",
        quant="Q4_K_M",
        repo="unsloth/Qwen3.5-2B-GGUF",
        files=(("Qwen3.5-2B-Q4_K_M.gguf", 1_280_835_840,
                "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223"),),
        base_mb=1450,
        kv_mb_per_1k=14,       # 2B on the llama-server child: 112 / 224 / 448 MB at 8K / 16K / 32K (L13 QA)
        reserve_mb=300,
        licence="Apache-2.0",
        community=True,
        suggest_min_total_mb=MIN_TOTAL_MB,     # the smallest card that can run a clean-up at all
    ),
    "text-qwen3.5-4b-q4": TextModel(
        id="text-qwen3.5-4b-q4",
        key="3.5-4b",
        label="qwen3.5-4b-instruct",
        quant="Q4_K_M",
        repo="unsloth/Qwen3.5-4B-GGUF",
        files=(("Qwen3.5-4B-Q4_K_M.gguf", 2_740_937_888,
                "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4"),),
        base_mb=3170,
        kv_mb_per_1k=64,
        licence="Apache-2.0",
        community=True,
        # Suggested only where Whisper and the text model can both stay resident; below that it is
        # listed and selectable with its real cost, never Suggested (owner answer 47i).
        suggest_min_total_mb=TIGHT_TOTAL_MB,
    ),
    "text-qwen3.5-9b-q4": TextModel(
        id="text-qwen3.5-9b-q4",
        key="3.5-9b",
        label="qwen3.5-9b-instruct",
        quant="Q4_K_M",
        repo="unsloth/Qwen3.5-9B-GGUF",
        files=(("Qwen3.5-9B-Q4_K_M.gguf", 5_680_522_464,
                "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8"),),
        base_mb=5600,
        kv_mb_per_1k=96,
        licence="Apache-2.0",
        community=True,
        min_band="large_total_mb",             # the 12 GB gate (12000 MB)
        # 0 = never Suggested: the card lists it once a 12 GB card can run it, the owner picks it.
        suggest_min_total_mb=0,
    ),
    "text-qwen3.8-4b-q4": TextModel(
        id="text-qwen3.8-4b-q4",
        key="3.8-4b",
        label="qwen3.8-4b-distill",
        quant="Q4_K_M",
        repo="empero-ai/Qwen3.8-4B-Distill-GGUF",
        files=(("Qwen3.8-4B-Q4_K_M.gguf", 2_783_446_304,
                "dec96e8cf2e11b613bb46513dec485377f9ca5a351e71712ee0e244f287c6790"),),
        base_mb=3170,
        kv_mb_per_1k=64,
        licence="Apache-2.0",
        community=True,
        experimental=True,
        languages="English only",
        thinking_default=True,
        requires_strip=True,
        # A reasoning distill is never Suggested, and its own floor is 0 for the same reason.
        suggest_min_total_mb=0,
    ),
    "text-qwen3.8-9b-q4": TextModel(
        id="text-qwen3.8-9b-q4",
        key="3.8-9b",
        label="qwen3.8-9b-distill",
        quant="Q4_K_M",
        repo="empero-ai/Qwen3.8-9B-Distill-GGUF",
        files=(("Qwen3.8-9B-Q4_K_M.gguf", 5_780_090_176,
                "df13d66021cef676f82be74053220fd75af6bf2a6a7fb77f5222ab9e50744a7a"),),
        base_mb=5600,
        kv_mb_per_1k=96,
        licence="Apache-2.0",
        community=True,
        experimental=True,
        languages="English only",
        thinking_default=True,
        requires_strip=True,
        min_band="large_total_mb",
        suggest_min_total_mb=0,
    ),
}

DEFAULT_ID = "text-qwen3.5-2b-q4"

# What the app may send (the card's keys, the labels, the repos, the full ids, and the retired 2.5 names).
# A legacy name resolves to the 2B id: the 2.5 registry rows are gone, so nothing can be "dead-selected",
# and no 2.5 file is ever loaded (the old file on disk is only offered for removal by the app).
ALIASES = {
    # 3.5-2B (the default)
    "3.5-2b": "text-qwen3.5-2b-q4",
    "qwen3.5-2b": "text-qwen3.5-2b-q4",
    "qwen3.5-2b-instruct": "text-qwen3.5-2b-q4",
    "text-qwen3.5-2b-q4": "text-qwen3.5-2b-q4",
    "unsloth/qwen3.5-2b-gguf": "text-qwen3.5-2b-q4",
    # 3.5-4B
    "3.5-4b": "text-qwen3.5-4b-q4",
    "qwen3.5-4b": "text-qwen3.5-4b-q4",
    "qwen3.5-4b-instruct": "text-qwen3.5-4b-q4",
    "text-qwen3.5-4b-q4": "text-qwen3.5-4b-q4",
    "unsloth/qwen3.5-4b-gguf": "text-qwen3.5-4b-q4",
    # 3.5-9B
    "3.5-9b": "text-qwen3.5-9b-q4",
    "qwen3.5-9b": "text-qwen3.5-9b-q4",
    "qwen3.5-9b-instruct": "text-qwen3.5-9b-q4",
    "text-qwen3.5-9b-q4": "text-qwen3.5-9b-q4",
    "unsloth/qwen3.5-9b-gguf": "text-qwen3.5-9b-q4",
    # 3.8-4B distill (experimental, English only)
    "3.8-4b": "text-qwen3.8-4b-q4",
    "qwen3.8-4b": "text-qwen3.8-4b-q4",
    "qwen3.8-4b-distill": "text-qwen3.8-4b-q4",
    "text-qwen3.8-4b-q4": "text-qwen3.8-4b-q4",
    "empero-ai/qwen3.8-4b-distill-gguf": "text-qwen3.8-4b-q4",
    # 3.8-9B distill
    "3.8-9b": "text-qwen3.8-9b-q4",
    "qwen3.8-9b": "text-qwen3.8-9b-q4",
    "qwen3.8-9b-distill": "text-qwen3.8-9b-q4",
    "text-qwen3.8-9b-q4": "text-qwen3.8-9b-q4",
    "empero-ai/qwen3.8-9b-distill-gguf": "text-qwen3.8-9b-q4",
    # Retired 2.5 names (kept so an old saved setting still resolves) -> the 2B
    "2.5-3b": "text-qwen3.5-2b-q4",
    "2.5-7b": "text-qwen3.5-2b-q4",
    "3b": "text-qwen3.5-2b-q4",
    "7b": "text-qwen3.5-2b-q4",
    "qwen2.5-3b": "text-qwen3.5-2b-q4",
    "qwen2.5-3b-instruct": "text-qwen3.5-2b-q4",
    "qwen2.5-7b": "text-qwen3.5-2b-q4",
    "qwen2.5-7b-instruct": "text-qwen3.5-2b-q4",
    "text-qwen2.5-3b-q4": "text-qwen3.5-2b-q4",
    "text-qwen2.5-7b-q4": "text-qwen3.5-2b-q4",
    "qwen/qwen2.5-3b-instruct-gguf": "text-qwen3.5-2b-q4",
    "qwen/qwen2.5-7b-instruct-gguf": "text-qwen3.5-2b-q4",
}


class UnknownTextModel(ValueError):
    """Not a model this worker knows (the API answers 400 rather than guessing)."""


def resolve(value) -> str | None:
    """A request's model (`3.5-2b`, `7b`, a label, a repo) -> known id, or None (retired 2.5 -> the 2B)."""
    if not isinstance(value, str):
        return None
    v = value.strip()
    if not v:
        return None
    return ALIASES.get(v) or ALIASES.get(v.lower())


def default_id() -> str:
    raw = (os.environ.get("TEXT_MODEL") or DEFAULT_ID).strip()
    return resolve(raw) or DEFAULT_ID


def _custom_rows() -> list[TextModel]:
    """The custom rows from `custom.json` (#49), or an empty list when there are none.

    Imported **inside** the call: `textcustom` imports this module for `TextModel`/`root()`, so a module-level
    import would be a cycle. A broken or missing store is already answered with `[]` by `textcustom` itself,
    so nothing here can fail `/health` because of a hand-edited JSON file.
    """
    try:
        import textcustom
        return textcustom.custom_models()
    except Exception:  # noqa: BLE001 - a store that cannot be read is "no custom models", never a 500
        log.warning("could not read the custom text models; offering the built-ins only", exc_info=True)
        return []


def registry() -> dict[str, TextModel]:
    """Every model this worker offers: the built-ins, then the owner's custom rows (#49).

    A custom row can never shadow a built-in id (the ids differ by the `custom-` prefix), and the merge is
    ordered so the built-ins keep their published order.
    """
    out = dict(MODELS)
    for known in _custom_rows():
        out.setdefault(known.id, known)
    return out


def get(model_id: str | None) -> TextModel:
    rows = registry()
    known = rows.get(model_id or "")
    if known is None:
        raise UnknownTextModel(f"unknown text model: {model_id!r}; known: {', '.join(rows)}")
    return known


def ids() -> list[str]:
    """Every model to report: the default first, then the built-ins, then the custom rows by `added_at`."""
    return list(dict.fromkeys([default_id(), *MODELS, *(row.id for row in _custom_rows())]))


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


def snap_n_ctx(value) -> int:
    """A typed context -> the offered value: the whole 256-token blocks of it, never rounded up.

    The range is checked **before** snapping, so 65537 is refused rather than silently becoming 65536
    (#47g: "Never clamp"). Bools are refused too (they are `int`s in Python, but `True` is not a context).
    """
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(N_CTX_SENTENCE)
    if not N_CTX_MIN <= value <= N_CTX_MAX:
        raise ValueError(N_CTX_SENTENCE)
    return value // N_CTX_STEP * N_CTX_STEP


def max_fitting_n_ctx(model_id: str | None = None, available_mb=None) -> int | None:
    """The largest offered context whose `peak_mb` fits in `available_mb`, or None when 8K does not fit.

    `available_mb` is what is really free for this model (after an unload, when the swap is on). None or a
    nonsensical number is answered with None — the card says "can't be sized" rather than guessing. A custom
    row (#49) is always None: its KV slope is unknown, so any context figure would be invented.
    """
    known = get(model_id)
    if known.vram_unknown:
        return None
    if isinstance(available_mb, bool):
        return None
    try:
        available = int(available_mb)
    except (TypeError, ValueError):
        return None
    if available <= 0:
        return None
    best = N_CTX_MAX // N_CTX_STEP * N_CTX_STEP
    for n_ctx in range(best, N_CTX_MIN - 1, -N_CTX_STEP):
        if known.peak_mb(n_ctx) <= available:
            return n_ctx
    return None


def min_total_mb(model_id: str | None = None) -> int:
    """The card total this model needs.

    A built-in row reads its own band (the 9B rows read `large_total_mb`). A custom row (#49) answers with
    its **file size in MB**, rounded up: the weights are the one part of its footprint this worker really
    knows, so it is an honest lower bound the card's band gate can use — a 5 GB GGUF is refused on a 4 GB
    card instead of being offered and dying at load. It is **not** a peak: `peak_mb`/`need_mb`/`kv_mb` stay
    `null` for a custom row (`vram_unknown`), and a context change for it is "can't be checked" (409).
    """
    known = get(model_id)
    if known.custom:
        return max(1, int(known.base_mb))
    return thresholds()[known.min_band]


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


def sweep_partials(root_dir=None) -> int:
    """Delete every `*.part` under the text models root; returns how many were removed (#49, boot only).

    A `.part` is a quarantined download: a worker that was killed mid-download left one behind and nothing
    would ever clean it up (the size check ignores it, so the volume would quietly shrink). Called once at
    startup, when no download can be running, so it can never pull a file out from under a live stream.
    """
    base = Path(root_dir) if root_dir else root()
    removed = 0
    for dirpath, _dirs, files in os.walk(base):
        for name in files:
            if not name.endswith(".part"):
                continue
            try:
                os.unlink(os.path.join(dirpath, name))
                removed += 1
            except OSError:
                log.warning("could not remove the partial file %s", os.path.join(dirpath, name),
                            exc_info=True)
    if removed:
        log.info("removed %d partial text-model file(s) under %s", removed, base)
    return removed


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
    counting it here would report the owner's 8 GB card as unusable with a large model installed).

    Two numbers, two questions: `headroom_mb` (4500) is the **card-level floor** the approved guard uses —
    "a built-in clean-up needs at least this much of the card" — while `need_mb` is **this model's** own
    need (peak + runtime reserve: 1974 for the 2B, 8836 for the 9B at the 16K default). Both read as
    "4.5 GB" on the card.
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
    """May this model be used on a card with `total_mb` (the 9B rows need the 12 GB band; #47)?

    False when the card is `off` for any reason (too small, or `total - Whisper` under the headroom) and
    false below the model's own `min_total_mb`, so the card can say "3.5-9B needs at least 12 GB VRAM —
    this card has 8.0 GB." instead of failing at load time.
    """
    try:
        total = int(total_mb)
    except (TypeError, ValueError):
        return False
    if total < min_total_mb(model_id):
        return False
    return policy(total, whisper_worst_mb, model_id=model_id, n_ctx=n_ctx)["band"] in ("swap", "room")


def no_fit_reason(rows=()) -> str:
    """Why no row can be Suggested, naming the smallest card that could run one (#47, honest, no guess).

    The card size is rendered with the same `/ 1024` the card itself uses (`_gb`), so "the smallest needs
    5.9 GB" can never disagree with the card's own "5.9 GB VRAM" for the same threshold.
    """
    smallest = None
    for row in rows or ():
        if row.get("requires_strip") or row.get("custom"):
            continue
        need = int(row.get("min_total_mb") or 0)
        if need and (smallest is None or need < smallest):
            smallest = need
    if smallest:
        return (f"No built-in clean-up model fits this card — the smallest needs "
                f"{_gb(smallest)} of GPU memory.")
    return "No built-in clean-up model fits this card."


def suggestion(rows, total_mb) -> tuple[str | None, str | None]:
    """The row to Suggest on this card: `(key, None)`, or `(None, reason)` when there is none.

    "Suggested" is computed here, never on the card: the largest `size_bytes` among the rows that are
    allowed **and** whose own `suggest_min_total_mb` this card reaches. A row with a floor of 0 is never
    Suggested (the 9B and the reasoning distills: listed, picked by hand), so a bigger model can never
    bury the one the card actually recommends. Unknown memory and a card that fits nothing both get an
    honest sentence instead of a default.
    """
    try:
        total = int(total_mb)
    except (TypeError, ValueError):
        return None, UNKNOWN_REASON
    if total <= 0:
        return None, UNKNOWN_REASON
    best = None
    for row in rows or ():
        floor = int(row.get("suggest_min_total_mb") or 0)
        if (floor <= 0 or floor > total or row.get("requires_strip") or row.get("custom")
                or not row.get("allowed")):
            continue
        if best is None or int(row.get("size_bytes") or 0) > int(best.get("size_bytes") or 0):
            best = row
    if best is None:
        return None, no_fit_reason(rows)
    return (best.get("key") or best.get("id") or None), None


def models_info(total_mb=None, loaded=(), download: dict | None = None,
                whisper_worst_mb=None, n_ctx: int = DEFAULT_N_CTX) -> list[dict]:
    """One row per model for `/health` and `/api/system` (`download` is the text downloader's state).

    A row only carries the download state of **its own** model; another model's progress is not this row's.
    `suggested` is set on exactly one row (or none) from `suggestion()`: the worker decides, the card never
    scores the list itself (#47). The suggested row is published **first** (design 47b: the chip belongs on
    the top row, so it can never sit second on a card where a bigger model is the recommendation); every
    other row keeps the registry's stable order. The custom rows (#49) come last, after every built-in.

    A custom row publishes `custom`/`group`/`revision`/`arch`/`context_length`/`licence_name`/`licence_url`
    and `blocked_reason`; its `peak_mb`/`need_mb`/`kv_mb`/`kv_mb_per_1k` are **null** (`vram_unknown`),
    because llama.cpp's KV cost cannot be derived for every architecture and an invented peak on this card is
    worse than "estimated" (#49c). `vram_estimated` is true on those rows for the same reason.
    """
    out = []
    for model_id in ids():
        known = get(model_id)
        present = installed(model_id)
        state = dict(download or IDLE_DOWNLOAD)
        if state.get("model_id") not in (None, model_id):
            state = dict(IDLE_DOWNLOAD)
        size_bytes = size_on_disk(model_id) if present else known.size_bytes
        unknown_vram = bool(known.vram_unknown)
        out.append({
            "id": known.id,
            "key": known.key or known.id,
            "label": known.label,
            "quant": known.quant,
            "repo": known.repo,
            "size_bytes": size_bytes,
            # What the card shows next to "Download"/"Remove from disk": the file on disk when it is
            # installed, else the pinned size (#47f: the size always comes from here, never a client guess).
            # `size_bytes` itself is unchanged; it can be None where `installed()` was stubbed, so the
            # pinned size is the honest fallback rather than a crash in `/health`.
            "disk_mb": int(round((size_bytes or known.size_bytes) / MB)),
            "peak_mb": None if unknown_vram else known.peak_mb(n_ctx),
            "need_mb": None if unknown_vram else known.need_mb(n_ctx),
            "kv_mb": None if unknown_vram else known.kv_mb(n_ctx),
            # The cost of 1 024 more tokens: what the card's "Custom…" context panel extrapolates from.
            # Zero/`None` for a custom row, whose KV slope this worker does not know.
            "kv_mb_per_1k": None if unknown_vram else known.kv_mb_per_1k,
            "min_total_mb": min_total_mb(model_id),
            "suggest_min_total_mb": known.suggest_min_total_mb,
            "licence": known.licence,
            "runtime": known.runtime,
            "community": known.community,
            "experimental": known.experimental,
            "languages": known.languages,
            "thinking_default": known.thinking_default,
            "requires_strip": known.requires_strip,
            # --- #49 (additive; every built-in row answers custom=False / None / False here) -----------
            "custom": known.custom,
            "group": known.group,
            "revision": known.revision,
            "arch": known.arch,
            "context_length": known.context_length,
            "licence_name": known.licence_name,
            "licence_url": known.licence_url,
            "vram_estimated": known.vram_estimated,
            "vram_unknown": unknown_vram,
            "blocked_reason": known.blocked_reason,
            "installed": present,
            # `verified` = every file is at its pinned size; "checksum verified" is never claimed from
            # sizes alone — `checksum_checked` needs the downloader's sha256 marker.
            "verified": present,
            "checksum_checked": checksum_checked(model_id),
            "loaded": model_id in set(loaded or ()),
            "default": model_id == default_id(),
            # The VRAM verdict **and** the load gate: a custom row this worker's llama.cpp cannot load
            # (`blocked_reason`) is never "allowed", so the console cannot offer it as usable.
            "allowed": allowed(model_id, total_mb, whisper_worst_mb, n_ctx) and not known.blocked_reason,
            "path": str(path(model_id)),
            "download": state,
            "suggested": False,
        })
    suggested, _reason = suggestion(out, total_mb)
    for row in out:
        row["suggested"] = row["key"] == suggested
    # 47b: the Suggested row is the card's headline, so it is published first. `sorted` is stable, so the
    # rest keep the registry order and a 2B-suggested card (the owner's) is left exactly as it was.
    out.sort(key=lambda row: 0 if row["suggested"] else 1)
    return out
