"""Known faster-whisper models for the CUDA worker: HF repo, presence on disk, download allowlist.

Models live in the Hugging Face cache at MODELS_ROOT (`/models` in the container, `worker/cuda/models`
on the host), so a present model looks like:

    models--<org>--<name>/snapshots/<rev>/{config.json,tokenizer.json,model.bin,...}  (symlinks)
    models--<org>--<name>/blobs/<sha>                                               (the real bytes)

`present()` is the single source of truth for "can this be loaded": the snapshot has the three files
faster-whisper needs and `model.bin` is within 2% of the size the Hub reports, which catches a partial
or truncated download.

`remove()` is the other direction (#48): `DELETE /models/{id}` deletes exactly one `models--<org>--<name>`
folder and nothing else — never the cache root, never `models/text` beside it, never `DATA_DIR`.
"""
import os
import shutil
from pathlib import Path

MODELS_ROOT = (os.environ.get("WHISPER_MODELS_ROOT") or os.environ.get("WHISPER_MODEL_DIR")
               or os.environ.get("HF_HOME") or "/models")

REQUIRED_FILES = ("config.json", "tokenizer.json", "model.bin")
SIZE_TOLERANCE = 0.02          # a model.bin this far off the Hub's size is a broken download

DEFAULT_ID = "large-v3-turbo"

# id (what the API and the app use) -> (HF repo, label, download bytes, model.bin bytes)
KNOWN: dict[str, tuple[str, str, int, int]] = {
    "large-v3-turbo": ("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "large-v3-turbo",
                       1_621_668_947, 1_617_884_929),
    "large-v3": ("Systran/faster-whisper-large-v3", "large-v3",
                 3_090_839_273, 3_087_284_237),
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


def size_bytes(model_id: str) -> int | None:
    """Expected download size from the Hub (what the UI shows before a model is present)."""
    known = KNOWN.get(model_id)
    return known[2] if known else None


def weights_bytes(model_id: str) -> int | None:
    """Expected `model.bin` size: the number the VRAM pre-flight budgets for."""
    known = KNOWN.get(model_id)
    return known[3] if known else None


def repo_dir(model_id: str) -> Path:
    """The HF cache folder a download of this model writes into."""
    return Path(MODELS_ROOT) / f"models--{(repo(model_id) or model_id).replace('/', '--')}"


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


def _matches(folder: Path, expected: int) -> bool:
    if not all((folder / f).is_file() for f in REQUIRED_FILES):
        return False
    try:
        got = (folder / "model.bin").stat().st_size
    except OSError:
        return False
    return abs(got - expected) <= expected * SIZE_TOLERANCE


def snapshot(model_id: str) -> Path | None:
    """The folder to hand to faster-whisper: the newest matching snapshot, else the repo folder itself
    (so a plain `local_dir` download works too). None when the model is not usable."""
    known = KNOWN.get(model_id)
    if known is None:
        return None
    expected = known[3]
    root = repo_dir(model_id)
    snapshots = root / "snapshots"
    if snapshots.is_dir():
        for rev in sorted(snapshots.iterdir(), reverse=True):
            if rev.is_dir() and _matches(rev, expected):
                return rev
    if root.is_dir() and _matches(root, expected):
        return root
    return None


def present(model_id: str) -> bool:
    return snapshot(model_id) is not None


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


def download_allowlist() -> tuple[str, ...]:
    """Repos `POST /download` may fetch (`WHISPER_DOWNLOAD_ALLOWLIST`, comma separated; both by default)."""
    raw = os.environ.get("WHISPER_DOWNLOAD_ALLOWLIST")
    if raw is None:
        return tuple(v[0] for v in KNOWN.values())
    return tuple(x.strip() for x in raw.split(",") if x.strip())


def downloadable(model_id: str) -> bool:
    """True if the allowlist covers `model_id` (entries may be repos, ids or aliases)."""
    allowed: set[str] = set()
    for entry in download_allowlist():
        allowed.add(entry)
        known = resolve(entry)
        if known:
            allowed.update((known, repo(known) or known))
    return model_id in allowed or (repo(model_id) or model_id) in allowed
