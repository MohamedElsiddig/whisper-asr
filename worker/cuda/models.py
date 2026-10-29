"""Known models for the CUDA worker: HF repo, engine, presence on disk, download allowlist.

Two engines share this registry:

  * `whisper` — faster-whisper / ctranslate2 (`large-v3-turbo`, `large-v3`): every language;
  * `parakeet` — onnx-asr / ONNX Runtime (`parakeet-tdt-0.6b-v2`): **English only** (P11 S1a).

Models live in the Hugging Face cache at MODELS_ROOT (`/models` in the container, `worker/cuda/models`
on the host), so a present model looks like:

    models--<org>--<name>/snapshots/<rev>/{config.json,tokenizer.json,model.bin,...}  (symlinks)
    models--<org>--<name>/blobs/<sha>                                               (the real bytes)

`present()` is the single source of truth for "can this be loaded": the snapshot has the files the engine
needs — for Whisper the three faster-whisper wants plus a `model.bin` within 2% of the Hub's size, for
Parakeet the provider's file set plus the Silero VAD — which catches a partial or truncated download.

`remove()` is the other direction (#48): `DELETE /models/{id}` deletes exactly one `models--<org>--<name>`
folder and nothing else — never the cache root, never `models/text` beside it, never `DATA_DIR`.
"""
import logging
import os
import shutil
from pathlib import Path
from typing import NamedTuple

log = logging.getLogger("asr-api.models")

MODELS_ROOT = (os.environ.get("WHISPER_MODELS_ROOT") or os.environ.get("WHISPER_MODEL_DIR")
               or os.environ.get("HF_HOME") or "/models")

REQUIRED_FILES = ("config.json", "tokenizer.json", "model.bin")     # what faster-whisper needs
SIZE_TOLERANCE = 0.02          # a model.bin this far off the Hub's size is a broken download

DEFAULT_ID = "large-v3-turbo"


class Model(NamedTuple):
    """One registry row.

    The first four fields keep the pre-P11 tuple's order, so `row[0]`, `row[2]` and plain unpacking keep
    working everywhere they are used; the engine fields are additive (PARAKEET-PLAN §5/§6).
    """

    repo: str
    label: str
    bytes: int                                   # what a download fetches
    weights: int                                 # the heavy file(s): what a load holds
    engine: str = "whisper"
    languages: tuple[str, ...] | None = None     # None = unrestricted, ["en"] = English only
    licence: str = ""


# ---------------------------------------------------------------- Parakeet (P11 S1a)
PARAKEET_ID = "parakeet-tdt-0.6b-v2"
PARAKEET_REPO = "istupakov/parakeet-tdt-0.6b-v2-onnx"      # a CUDA/numpy conversion of nvidia/parakeet-tdt-0.6b-v2

# The Silero VAD every Parakeet call runs in front of it (PARAKEET-PLAN §3.3): without it onnx-asr
# silently returns empty transcripts from ~4 s up. Same cache, downloaded *with* the model — the engine
# must never fetch anything at transcription time.
VAD_REPO = "istupakov/silero-vad-onnx"
VAD_FILES = (("config.json", 30), ("silero_vad.onnx", 2_327_524))     # 2,327,554 B together

# onnx-asr's own file sets (`Resolver._get_model_files` + its `?data` external-weights pattern), with the
# sizes measured on disk from the L1 download. `PARAKEET_PATTERNS` are the allow patterns a download uses,
# so what we fetch is exactly what onnx-asr's resolver then requires — nothing more, nothing less.
PARAKEET_FILES = {
    "int8": (("config.json", 97), ("encoder-model.int8.onnx", 652_184_014),
             ("decoder_joint-model.int8.onnx", 8_998_286), ("vocab.txt", 9_384)),          # 661,191,781 B
    "fp32": (("config.json", 97), ("encoder-model.onnx", 41_770_866),
             ("encoder-model.onnx.data", 2_435_420_160),
             ("decoder_joint-model.onnx", 35_792_059), ("vocab.txt", 9_384)),               # 2,512,992,566 B
}
PARAKEET_PATTERNS = {
    "int8": ("config.json", "encoder-model?int8.onnx", "decoder_joint-model?int8.onnx", "vocab.txt"),
    "fp32": ("config.json", "encoder-model.onnx", "encoder-model.onnx.data",
             "decoder_joint-model.onnx", "vocab.txt"),
}

# `cpu` loads int8 (661 MB, no CUDA stack), `cuda` the fp32 files. L1 (decision 4) chose cuda: 26 ms p50
# on a 5 s clip and 134x realtime on 900 s, where int8 on the CPU EP misses our 15x bar at 9.8x.
PARAKEET_PROVIDER_DEFAULT = "cuda"
_PROVIDER_WARNED: set[str] = set()


def parakeet_provider() -> str:
    """`PARAKEET_PROVIDER` as `cpu` or `cuda` (default `cuda`). An unknown value warns once and uses it."""
    raw = (os.environ.get("PARAKEET_PROVIDER") or PARAKEET_PROVIDER_DEFAULT).strip().lower()
    if raw in ("cpu", "cuda"):
        return raw
    if raw not in _PROVIDER_WARNED:
        _PROVIDER_WARNED.add(raw)
        log.warning("PARAKEET_PROVIDER=%r is not cpu|cuda; using %s", raw, PARAKEET_PROVIDER_DEFAULT)
    return PARAKEET_PROVIDER_DEFAULT


def parakeet_quantization() -> str:
    """The file set this worker downloads and loads: `int8` on the CPU provider, `fp32` on CUDA."""
    return "int8" if parakeet_provider() == "cpu" else "fp32"


def parakeet_files() -> tuple[tuple[str, int], ...]:
    return PARAKEET_FILES[parakeet_quantization()]


def parakeet_patterns() -> tuple[str, ...]:
    return PARAKEET_PATTERNS[parakeet_quantization()]


def parakeet_bytes() -> int:
    return sum(size for _name, size in parakeet_files())


def runs_on_cpu(model_id: str) -> bool:
    """True for a model that holds RAM instead of VRAM (Parakeet on the CPU provider).

    Such a model must never wait for the GPU lock, never appear in the VRAM figures and never be a victim
    of the 507 pre-flight — see `modelcache.ModelCache` and the two locks in `server.py`.
    """
    return engine(model_id) == "parakeet" and parakeet_provider() == "cpu"


KNOWN: dict[str, Model] = {
    "large-v3-turbo": Model("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "large-v3-turbo",
                            1_621_668_947, 1_617_884_929, licence="mit"),
    "large-v3": Model("Systran/faster-whisper-large-v3", "large-v3",
                      3_090_839_273, 3_087_284_237, licence="mit"),
    PARAKEET_ID: Model(PARAKEET_REPO, PARAKEET_ID, parakeet_bytes(), parakeet_bytes(),
                       engine="parakeet", languages=("en",), licence="cc-by-4.0"),
}

# Everything a client may send for a model: short names the app/live UI uses, Whisper's own names and repos.
ALIASES = {
    "large-v3-turbo": "large-v3-turbo",
    "turbo": "large-v3-turbo",
    "whisper-large-v3-turbo": "large-v3-turbo",
    "mobiuslabsgmbh/faster-whisper-large-v3-turbo": "large-v3-turbo",
    "large-v3": "large-v3",
    "whisper-large-v3": "large-v3",
    "systran/faster-whisper-large-v3": "large-v3",
    # Parakeet (P11): its own id, the app's short name and the repo id.
    PARAKEET_ID: PARAKEET_ID,
    "parakeet-v2": PARAKEET_ID,
    "parakeet": PARAKEET_ID,
    PARAKEET_REPO: PARAKEET_ID,
}


class UnknownModel(ValueError):
    """Not a model this worker knows (the API falls back to the default instead of failing)."""


class NotInstalled(LookupError):
    """A known model whose files are not on disk (HTTP 404 `model_not_installed`)."""

    def __init__(self, model_id):
        super().__init__(f"model_not_installed: {model_id}")
        self.model_id = model_id


class NotRemovable(RuntimeError):
    """`remove()` was pointed at something that is not this model's own cache folder (HTTP 500)."""


def default_id() -> str:
    """`WHISPER_MODEL` as a known id (it may hold a repo id); unknown values are used verbatim."""
    raw = (os.environ.get("WHISPER_MODEL") or DEFAULT_ID).strip()
    return resolve(raw) or raw


def ids() -> list[str]:
    """Every model to report: the default first, then the other known ones."""
    return list(dict.fromkeys([default_id(), *KNOWN]))


def resolve(value) -> str | None:
    """A request's `model` -> known id, or None when this worker does not know it."""
    if not isinstance(value, str):
        return None
    v = value.strip()
    if not v:
        return None
    return ALIASES.get(v) or ALIASES.get(v.lower())


def repo(model_id: str) -> str | None:
    known = KNOWN.get(model_id)
    return known[0] if known else None


def name(model_id: str) -> str:
    known = KNOWN.get(model_id)
    return known[1] if known else model_id


def engine(model_id: str) -> str:
    """`whisper` (default) or `parakeet`: which runtime loads and runs this model."""
    known = KNOWN.get(model_id)
    return known.engine if known else "whisper"


def languages(model_id: str) -> tuple[str, ...] | None:
    """The languages this model transcribes, or None for "unrestricted" (every Whisper model)."""
    known = KNOWN.get(model_id)
    return known.languages if known else None


def licence(model_id: str) -> str | None:
    """The model card's licence (`mit`, `cc-by-4.0`); None for an id this worker does not know."""
    known = KNOWN.get(model_id)
    if known is None or not known.licence:
        return None
    return known.licence


def size_bytes(model_id: str) -> int | None:
    """Expected download size (what the UI shows before a model is present)."""
    known = KNOWN.get(model_id)
    return known[2] if known else None


def weights_bytes(model_id: str) -> int | None:
    """Expected weight bytes: the file a load holds, and what `loaded_bytes` reports."""
    known = KNOWN.get(model_id)
    return known[3] if known else None


def required_files(model_id: str) -> tuple[tuple[str, int | None], ...]:
    """`(file name, expected size)` a complete download of this model has, for the engine it runs on.

    Whisper's `model.bin` is the only sized file faster-whisper needs (`weights_bytes`); Parakeet's set is
    the provider's (`parakeet_files()`). `None` means "must exist, size not checked here".
    """
    if engine(model_id) == "parakeet":
        return parakeet_files()
    known = KNOWN.get(model_id)
    if known is None:
        return ()
    return (("config.json", None), ("tokenizer.json", None), ("model.bin", known.weights))


def repo_dir(model_id: str) -> Path:
    """The HF cache folder a download of this model writes into."""
    return Path(MODELS_ROOT) / f"models--{(repo(model_id) or model_id).replace('/', '--')}"


def vad_dir() -> Path:
    """The Silero VAD's own cache folder (a companion of the Parakeet model, not a model of its own)."""
    return Path(MODELS_ROOT) / f"models--{VAD_REPO.replace('/', '--')}"


def bytes_on_disk(path) -> int:
    """Real bytes under `path`. Symlinks are skipped: in the cache they point at `blobs/` and would
    otherwise be counted twice (and a half-finished download is what the progress bar wants anyway)."""
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            p = os.path.join(root, f)
            if os.path.islink(p):
                continue
            try:
                total += os.path.getsize(p)
            except OSError:
                pass
    return total


def _size_matches(path: Path, expected: int) -> bool:
    try:
        got = path.stat().st_size
    except OSError:
        return False
    return abs(got - expected) <= max(1.0, expected * SIZE_TOLERANCE)


def _matches(folder: Path, model_id: str) -> bool:
    """A complete download of `model_id` in `folder`, per its engine."""
    files = required_files(model_id)
    if not files:
        return False
    for fname, size in files:
        path = folder / fname
        if not path.is_file():
            return False
        if size is not None and not _size_matches(path, size):
            return False
    return True


def _newest_snapshot(root: Path, model_id: str) -> Path | None:
    """The folder to hand to the engine: the newest matching snapshot, else the repo folder itself
    (so a plain `local_dir` download works too). None when the model is not usable."""
    snapshots = root / "snapshots"
    if snapshots.is_dir():
        for rev in sorted(snapshots.iterdir(), reverse=True):
            if rev.is_dir() and _matches(rev, model_id):
                return rev
    if root.is_dir() and _matches(root, model_id):
        return root
    return None


def snapshot(model_id: str) -> Path | None:
    return _newest_snapshot(repo_dir(model_id), model_id)


def vad_snapshot() -> Path | None:
    """The Silero VAD files, or None when they are not on disk yet (2 MB, never loaded blind)."""
    root = vad_dir()
    snapshots = root / "snapshots"
    candidates = []
    if snapshots.is_dir():
        candidates = [rev for rev in sorted(snapshots.iterdir(), reverse=True) if rev.is_dir()]
    candidates.append(root)
    for folder in candidates:
        if all(_size_matches(folder / fname, size) for fname, size in VAD_FILES):
            return folder
    return None


def present(model_id: str) -> bool:
    """Can this model be loaded right now? For Parakeet that includes its Silero VAD."""
    if snapshot(model_id) is None:
        return False
    return engine(model_id) != "parakeet" or vad_snapshot() is not None


def folder_bytes(model_id: str) -> int | None:
    """Bytes in this model's cache folder — present, partial or stale — or None when there is no folder.

    `present()` answers "can it be loaded"; this answers "how much does it occupy", which is what the UI's
    size column and a Remove button need: a half-written folder still holds GBs and must be removable
    (#48 follow-up).
    """
    folder = repo_dir(model_id)
    return bytes_on_disk(folder) if folder.is_dir() else None


def remove(model_id: str) -> int:
    """Delete this model's own Hugging Face cache folder and return the bytes freed (#48).

    Only `models--<org>--<name>` directly under MODELS_ROOT is ever touched: the check runs on the
    *resolved real* paths, so a crafted id, a symlinked cache or a future layout can never walk out of
    the cache — and `models/text` (the built-in GGUF folder, which lives inside the same root) can
    never be taken with it. **Any** such folder is removable, not only a loadable one: a stale or partial
    folder (files missing, `model.bin` the wrong size) holds the same GBs, so denying it a DELETE left the
    owner no way to reclaim the space; a model with no folder at all is still `NotInstalled`. `shutil.rmtree`
    errors propagate (a read-only volume must not look like a success).

    The Silero VAD is left alone: it is 2 MB, shared by every Parakeet download and not a model the UI
    lists. Removing the model makes `present()` false again, so the next download re-fetches both.
    """
    dest = repo_dir(model_id)
    root = os.path.realpath(MODELS_ROOT)
    real = os.path.realpath(dest)
    if os.path.dirname(real) != root or not os.path.basename(real).startswith("models--"):
        raise NotRemovable(f"refusing to delete {dest}: not a model folder directly in {MODELS_ROOT}")
    if not os.path.isdir(real):
        raise NotInstalled(model_id)
    freed = bytes_on_disk(real)
    shutil.rmtree(real)
    return freed


def download_repos(model_id: str) -> tuple[str, ...]:
    """Every repo one `POST /download` of this model fetches: Parakeet brings its Silero VAD along."""
    main = repo(model_id) or model_id
    return (main, VAD_REPO) if engine(model_id) == "parakeet" else (main,)


def download_specs(model_id: str) -> list[dict]:
    """What `downloader.Downloader` hands its child: one `snapshot_download` per repo.

    A per-model allow pattern list matters: the Parakeet repo holds *both* file sets (661 MB int8 and
    2.51 GB fp32), so a plain `snapshot_download` would fetch 3.17 GB on either provider.
    """
    specs = []
    for index, repo_id in enumerate(download_repos(model_id)):
        spec = {"repo_id": repo_id}
        if index == 0 and engine(model_id) == "parakeet":
            spec["allow_patterns"] = list(parakeet_patterns())
        specs.append(spec)
    return specs


def download_allowlist() -> tuple[str, ...]:
    """Repos `POST /download` may fetch (`WHISPER_DOWNLOAD_ALLOWLIST`, comma separated).

    The default covers every known model **and** the Silero VAD, because a Parakeet download needs both
    (`download_repos`): a list that names only the ASR repo answers 403, which is the honest answer for a
    hand-edited allowlist.
    """
    raw = os.environ.get("WHISPER_DOWNLOAD_ALLOWLIST")
    if raw is None:
        return tuple(dict.fromkeys([*(v[0] for v in KNOWN.values()), VAD_REPO]))
    return tuple(x.strip() for x in raw.split(",") if x.strip())


def downloadable(model_id: str) -> bool:
    """True if the allowlist covers **every** repo this model's download needs (repos, ids or aliases).

    A Parakeet download also fetches the Silero VAD, so an allowlist that names only the ASR repo refuses
    it (403) instead of silently skipping the VAD and leaving the engine unable to run.
    """
    allowed: set[str] = set()
    for entry in download_allowlist():
        allowed.add(entry)
        known = resolve(entry)
        if known:
            allowed.update((known, repo(known) or known))
    return all(r in allowed for r in download_repos(model_id))
