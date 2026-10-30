"""Text-to-speech models for the CUDA worker (stage MT, B1): the pinned registry and the files on disk.

LFM3-Audio 2B (LiquidAI) is served by llama.cpp's own `llama-server` binary as a child process of this worker
(`llamaserver.py`, `ttsruntime.py`); L1c (2026-10-30) measured it on the owner's 8 GB card: Arabic and English
TTS, 24 kHz mono 16-bit, ~3.2 GB of VRAM at `-c 8192` with Q8_0 + the F16 projector, and Q8_0 is the better
Arabic voice at half the VRAM of F16 (owner rule: never Q4).

Mirrors `textmodels.py` on purpose, so `textdownloader.TextDownloader(registry=ttsmodels)` fetches these files
exactly like a GGUF text model (pinned revision in the URL, size ceiling, sha256 before the rename, the
`.verified.json` marker). Everything is pinned: the 40-hex commit and every file's size and sha256 are the Hub's
own numbers for that commit, so a later push to the repository cannot change what this machine downloads.

Pure: no GPU, no subprocess, no writes except `record_checksums` and `sweep_partials`. The weights live in
`TTS_MODELS_DIR` (`/models/tts` in the container = `worker/cuda/models/tts`, a volume), so a rebuild never
re-downloads them.
"""
import json
import logging
import os
import time
from dataclasses import dataclass
from pathlib import Path

import models

log = logging.getLogger("asr-api.ttsmodels")

MB = 1024 * 1024

# What a TTS download reports when there is none (the same shape as the text downloader's state).
IDLE_DOWNLOAD = {"status": "idle", "model_id": None, "bytes": 0, "total": None, "error": None}

# What `POST /tts/speak` accepts. llama-server silently falls back to `female` for any other voice (L1c), so
# the worker validates these itself and answers 422 instead of speaking in a voice nobody asked for.
VOICES = ("male", "female")
LANGS = ("en", "ar")

# Free VRAM a load needs on top of the row's own `vram_mb` (the card's desktop share, a CUDA context jitter).
HEADROOM_MB = 300


@dataclass(frozen=True)
class TtsModel:
    """One downloadable TTS model: the weights GGUF first, then its audio projector (`mmproj`).

    `vram_mb` is the measured peak (L1c: 3,236 MiB loaded, 3,274 MiB while speaking, at `-c 8192`) rounded up;
    `min_total_mb` is the smallest card it is offered on (the download is refused below it). `custom` and
    `blocked_reason` exist only so the shared downloader can treat this row like a built-in text row.
    """

    id: str
    label: str
    repo: str
    revision: str                                # pinned 40-hex commit
    files: tuple[tuple[str, int, str], ...]      # (filename, bytes, sha256); [0] weights, [1] mmproj
    vram_mb: int
    min_total_mb: int
    licence: str
    licence_name: str | None = None
    quant: str = ""
    languages: tuple[str, ...] = LANGS
    voices: tuple[str, ...] = VOICES
    sample_rate: int = 24000
    custom: bool = False
    blocked_reason: str | None = None

    @property
    def size_bytes(self) -> int:
        return sum(size for _name, size, _sha in self.files)

    @property
    def model_file(self) -> str:
        return self.files[0][0]

    @property
    def mmproj_file(self) -> str:
        return self.files[1][0]

    @property
    def need_mb(self) -> int:
        """Free VRAM a load needs before the child is started."""
        return self.vram_mb + HEADROOM_MB


# Pins checked against the Hub's own tree for this commit (`/api/models/<repo>/revision/<sha>?blobs=true`,
# 2026-10-30): sizes match the L1c files LM Studio holds byte for byte. The licence is the model card's
# `license: other` + `license_name: lfm1.0` (LiquidAI's "LFM Open License v1.0", `LICENSE` in the repo).
MODELS: dict[str, TtsModel] = {
    "lfm3-audio-2b-q8": TtsModel(
        id="lfm3-audio-2b-q8",
        label="LFM3-Audio 2B (Q8_0)",
        repo="LiquidAI/LFM3-Audio-2B-GGUF",
        revision="02355c1a141e464a064f2ab2c276638dbcb7f38a",
        files=(
            ("LFM3-Audio-2B-Q8_0.gguf", 1_846_236_704,
             "d4e36902ba8f0ee7b333596030a59d650f88ac76660b4d9ba5ff77c3c2258fc0"),
            ("mmproj-LFM3-Audio-2B-F16.gguf", 570_846_400,
             "bd0fce0670c96e405a753f996701dee6568bc6a1318a80091d74fb58f7510d79"),
        ),
        vram_mb=3300,
        min_total_mb=6000,
        licence="other",
        licence_name="lfm1.0",
        quant="Q8_0",
    ),
}

DEFAULT_ID = "lfm3-audio-2b-q8"


class UnknownTtsModel(ValueError):
    """Not a TTS model this worker knows (the API answers 400 rather than guessing)."""


def registry() -> dict[str, TtsModel]:
    return dict(MODELS)


def resolve(value) -> str | None:
    """A request's model id (case-insensitive) -> known id, or None. Empty/None -> the default row."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return DEFAULT_ID if DEFAULT_ID in MODELS else None
    if not isinstance(value, str):
        return None
    wanted = value.strip().lower()
    return next((mid for mid in MODELS if mid.lower() == wanted), None)


def get(model_id: str | None) -> TtsModel:
    known = MODELS.get(model_id or "")
    if known is None:
        raise UnknownTtsModel(f"unknown tts model: {model_id!r}; known: {', '.join(MODELS)}")
    return known


def ids() -> list[str]:
    return list(MODELS)


def min_total_mb(model_id: str | None = None) -> int:
    return get(model_id).min_total_mb


# ---------------------------------------------------------------- files on disk


def root() -> Path:
    """Where the weights live. Read at call time so a test (or a volume) can point it anywhere."""
    raw = os.environ.get("TTS_MODELS_DIR")
    return Path(raw) if raw else Path(models.MODELS_ROOT) / "tts"


def folder(model_id: str) -> Path:
    return root() / model_id


def model_path(model_id: str) -> Path:
    return folder(model_id) / get(model_id).model_file


def mmproj_path(model_id: str) -> Path:
    return folder(model_id) / get(model_id).mmproj_file


def installed(model_id: str) -> bool:
    """Every pinned file is on disk at its pinned size. Cheap enough for `/health` (no checksum read)."""
    try:
        known = get(model_id)
    except UnknownTtsModel:
        return False
    for name, size, _sha in known.files:
        try:
            if (folder(model_id) / name).stat().st_size != size:
                return False
        except OSError:
            return False
    return True


def size_on_disk(model_id: str) -> int | None:
    total = 0
    for name, _size, _sha in get(model_id).files:
        try:
            total += (folder(model_id) / name).stat().st_size
        except OSError:
            pass
    return total or None


def sweep_partials(root_dir=None) -> int:
    """Delete every `*.part` under the TTS root (boot only, when no download can be running)."""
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
                log.warning("could not remove the partial file %s", os.path.join(dirpath, name), exc_info=True)
    if removed:
        log.info("removed %d partial tts-model file(s) under %s", removed, base)
    return removed


# ---------------------------------------------------------------- checksums (same marker as textmodels)

MARKER = ".verified.json"


def marker_path(model_id: str) -> Path:
    return folder(model_id) / MARKER


def record_checksums(model_id: str) -> None:
    """Write the marker after every pinned file has really been hashed and matched (called by the downloader)."""
    known = get(model_id)
    payload = {
        "model_id": model_id,
        "revision": known.revision,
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
    if not installed(model_id):
        return False
    try:
        known = get(model_id)
        payload = json.loads(marker_path(model_id).read_text(encoding="utf-8"))
    except (UnknownTtsModel, OSError, ValueError):
        return False
    if not isinstance(payload, dict) or payload.get("model_id") != model_id:
        return False
    if payload.get("sha256") != {name: sha for name, _size, sha in known.files}:
        return False
    return payload.get("size") == {name: size for name, size, _sha in known.files}
