"""Known models for the CUDA worker: HF repo, engine, presence on disk, download allowlist.

Two engines share this registry:

  * `whisper` — faster-whisper / ctranslate2 (`large-v3-turbo` and the Arabic-dialect Turbo);
  * `cohere` — Cohere Transcribe 2 (q8_0 GGUF) through the CrispASR CLI as a child process: 14 languages,
    the language must be given, no translate, no prompt.

Models live in the Hugging Face cache at MODELS_ROOT (`/models` in the container, `worker/cuda/models`
on the host), so a present model looks like:

    models--<org>--<name>/snapshots/<rev>/{config.json,tokenizer.json,model.bin,...}  (symlinks)
    models--<org>--<name>/blobs/<sha>                                               (the real bytes)

`present()` is the single source of truth for "can this be loaded": the snapshot has the files the engine
needs — for Whisper the three faster-whisper wants plus a `model.bin` within 2% of the Hub's size, for
Cohere the GGUF plus its Silero VAD — which catches a partial or truncated download.

`remove()` is the other direction (#48): `DELETE /models/{id}` deletes exactly one `models--<org>--<name>`
folder and nothing else — never the cache root, never `models/text` beside it, never `DATA_DIR`.
"""
import hashlib
import json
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
    working everywhere they are used; the engine fields are additive (P11).
    """

    repo: str
    label: str
    bytes: int                                   # what a download fetches
    weights: int                                 # the heavy file(s): what a load holds
    engine: str = "whisper"
    languages: tuple[str, ...] | None = None     # None = unrestricted, ["en"] = English only
    licence: str = ""
    source: "Source | None" = None               # a Hub checkpoint this worker converts itself (#68)
    promptable: bool = True                      # False: never send the vocabulary `initial_prompt` (#68)


class Source(NamedTuple):
    """A Hub checkpoint that is not a CTranslate2 model: it is downloaded at a pinned revision, hash-checked,
    converted on the CPU into `CONVERTED_DIR` inside the repo folder, and the fp32 source is then deleted (#68)."""

    revision: str
    sha256: str                          # of `file`, the Hub's own `lfs.oid`
    file: str                            # the weights file the hash covers
    allow_patterns: tuple[str, ...]
    quantization: str = "float16"


CONVERTED_DIR = "ct2"                    # the finished CTranslate2 model, inside `models--<org>--<name>`
CONVERTING_DIR = "ct2.tmp"               # the same, while the converter writes it: never `present()`
STAGE_DIR = "stage"                      # the patched copy of the source the converter reads
SOURCE_JSON = "source.json"              # what the output was made from (revision, hashes, versions)

# ---------------------------------------------------------------- Cohere Transcribe 2 (CrispASR CLI)
COHERE_ID = "cohere-transcribe-2"
COHERE_REPO = "cstr/cohere-transcribe-2.0-GGUF"
COHERE_REVISION = "22225efed010d41d55c7b6e188111088fab07be4"
COHERE_FILE = "cohere-transcribe-2-q8_0.gguf"
COHERE_BYTES = 2_313_732_064
COHERE_SHA256 = "4f9e7fa9b5af1f4f993d6984f2218ffa38502a8578dc821f99aecefbea561820"
COHERE_LANGUAGES = ("ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh")
# The Silero VAD GGUF `crispasr -vm` takes: pinned, downloaded with the model, never fetched per job.
COHERE_VAD_REPO = "cstr/silero-vad-GGUF"
COHERE_VAD_REVISION = "baa429e63d02402131ff3ed4369e9b40d4981627"
COHERE_VAD_FILE = "ggml-silero-v6.3.0.bin"
COHERE_VAD_BYTES = 885_098
COHERE_VAD_SHA256 = "93ecafbf3a42360a17ae2149ed24745587ce599d981c386ea48ab6fabcffdbd1"


TURBO_AR_ID = "large-v3-turbo-ar"
TURBO_AR_REPO = "oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2"
TURBO_AR_REVISION = "b12b09bc6601f2116410ccc9716596de0301c24a"
TURBO_AR_PATTERNS = ("config.json", "generation_config.json", "model.safetensors", "processor_config.json",
                     "tokenizer.json", "tokenizer_config.json")      # the 13 sample wavs stay on the Hub


def verify_sha256(model_id: str) -> list[str]:
    """Names of the pinned files whose content does not hash to the pinned sha256 (empty = all good).

    Streams each file (1 MiB reads), so a 2.4 GB blob never sits in memory. Cohere and the converted models are
    pinned; a missing file counts as bad.
    """
    if source(model_id) is not None:
        return _verify_source(model_id)
    if engine(model_id) == "cohere":     # the GGUF is the heavy file; the 885 KB VAD is hashed too
        folder = snapshot(model_id)
        vad = cohere_vad_path()
        bad = []
        for name, path, want in ((COHERE_FILE, folder and folder / COHERE_FILE, COHERE_SHA256),
                                 (COHERE_VAD_FILE, vad, COHERE_VAD_SHA256)):
            try:
                ok = path is not None and _sha256_file(path) == want
            except OSError:
                ok = False
            if not ok:
                bad.append(name)
        return bad
    return []


def _sha256_file(path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _verify_source(model_id: str) -> list[str]:
    """`[file]` when the downloaded checkpoint's weights are missing or do not hash to the pinned sha256."""
    src = source(model_id)
    folder = source_snapshot(model_id)
    try:
        if folder is not None and _sha256_file(folder / src.file) == src.sha256:
            return []
    except OSError:
        pass
    return [src.file]


KNOWN: dict[str, Model] = {
    "large-v3-turbo": Model("mobiuslabsgmbh/faster-whisper-large-v3-turbo", "large-v3-turbo",
                            1_621_668_947, 1_617_884_929, licence="mit"),
    COHERE_ID: Model(COHERE_REPO, "Cohere Transcribe 2", COHERE_BYTES + COHERE_VAD_BYTES, COHERE_BYTES,
                     engine="cohere", languages=COHERE_LANGUAGES, licence="apache-2.0", promptable=False),
    # #68: an Arabic-dialect Turbo fine-tune (Apache-2.0), converted here to CTranslate2 float16. `label` is the
    # display name; `bytes` is the fp32 download, `weights` the converted model.bin (same size as Turbo's).
    TURBO_AR_ID: Model(TURBO_AR_REPO, "Whisper Turbo · Arabic dialects", 3_235_581_408, 1_617_884_929,
                       languages=("ar",), licence="apache-2.0", promptable=False,
                       source=Source(TURBO_AR_REVISION,
                                     "8275bbcf030713296e2c70e596b6495a3b1e96f8279fa3bd59a38b26cc1f0834",
                                     "model.safetensors", TURBO_AR_PATTERNS)),
}

# Everything a client may send for a model: short names the app/live UI uses, Whisper's own names and repos.
ALIASES = {
    "large-v3-turbo": "large-v3-turbo",
    "turbo": "large-v3-turbo",
    "whisper-large-v3-turbo": "large-v3-turbo",
    "mobiuslabsgmbh/faster-whisper-large-v3-turbo": "large-v3-turbo",
    COHERE_ID: COHERE_ID,
    "cohere": COHERE_ID,
    COHERE_REPO: COHERE_ID,
    COHERE_REPO.lower(): COHERE_ID,
    # #68: the Arabic-dialect Turbo.
    TURBO_AR_ID: TURBO_AR_ID,
    "turbo-ar": TURBO_AR_ID,
    TURBO_AR_REPO: TURBO_AR_ID,
    TURBO_AR_REPO.lower(): TURBO_AR_ID,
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
    """`WHISPER_MODEL` as a known id (it may hold a repo id); unset or unknown (a retired model) is `DEFAULT_ID`."""
    return resolve(os.environ.get("WHISPER_MODEL")) or DEFAULT_ID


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
    """`whisper` (default) or `cohere`: which runtime loads and runs this model."""
    known = KNOWN.get(model_id)
    return known.engine if known else "whisper"


def languages(model_id: str) -> tuple[str, ...] | None:
    """The languages this model transcribes, or None for "unrestricted" (every Whisper model)."""
    known = KNOWN.get(model_id)
    return known.languages if known else None


def source(model_id: str) -> Source | None:
    """The pinned checkpoint a model is converted from, or None for a model that is downloaded ready to load."""
    known = KNOWN.get(model_id)
    return known.source if known else None


def promptable(model_id: str) -> bool:
    """False when the vocabulary `initial_prompt` must not be sent to this model (#68)."""
    known = KNOWN.get(model_id)
    return known.promptable if known else True


def licence(model_id: str) -> str | None:
    """The model card's licence (`mit`, `apache-2.0`); None for an id this worker does not know."""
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

    Whisper's `model.bin` is the only sized file faster-whisper needs (`weights_bytes`). `None` means "must exist, size not checked here".
    """
    if engine(model_id) == "cohere":
        return ((COHERE_FILE, COHERE_BYTES),)
    known = KNOWN.get(model_id)
    if known is None:
        return ()
    if known.source is not None:
        # The converted folder: the 128-mel preprocessor config is what makes faster-whisper use the right
        # feature size (without it, it falls back to 80 mels and the transcript is garbage), and `source.json`
        # is written last, so a half-converted folder is never usable.
        return (("config.json", None), ("tokenizer.json", None), ("model.bin", known.weights),
                ("preprocessor_config.json", None), (SOURCE_JSON, None))
    return (("config.json", None), ("tokenizer.json", None), ("model.bin", known.weights))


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


def converted_dir(model_id: str) -> Path:
    """Where a converted model's CTranslate2 files live (#68): inside its own repo folder, so `remove()` takes it."""
    return repo_dir(model_id) / CONVERTED_DIR


def source_snapshot(model_id: str) -> Path | None:
    """The downloaded checkpoint folder (the pinned revision), or None before it arrived."""
    src = source(model_id)
    if src is None:
        return None
    folder = repo_dir(model_id) / "snapshots" / src.revision
    return folder if folder.is_dir() else None


def source_convertible(model_id: str) -> bool:
    """A kept download of a convertible model's checkpoint that is not converted yet (`POST /download/convert` can
    convert it): the weights file is there at the pinned size. Its sha256 is checked again before converting."""
    src = source(model_id)
    folder = source_snapshot(model_id)
    if src is None or folder is None:
        return False
    return _size_matches(folder / src.file, KNOWN[model_id].bytes)


def _source_json_ok(model_id: str, folder: Path) -> bool:
    """`source.json` parses and names the pinned revision, so a folder converted from anything else is not used."""
    try:
        meta = json.loads((folder / SOURCE_JSON).read_text())
    except (OSError, ValueError):
        return False
    return isinstance(meta, dict) and meta.get("revision") == source(model_id).revision


def snapshot(model_id: str) -> Path | None:
    if source(model_id) is not None:
        folder = converted_dir(model_id)
        return folder if _matches(folder, model_id) and _source_json_ok(model_id, folder) else None
    return _newest_snapshot(repo_dir(model_id), model_id)


def cohere_vad_path() -> Path | None:
    """The Silero GGUF under its pinned revision (size-checked), or None when it is not on disk."""
    path = Path(MODELS_ROOT) / f"models--{COHERE_VAD_REPO.replace('/', '--')}" / "snapshots" \
        / COHERE_VAD_REVISION / COHERE_VAD_FILE
    return path if _size_matches(path, COHERE_VAD_BYTES) else None


def present(model_id: str) -> bool:
    """Can this model be loaded right now? For Cohere that includes its GGUF VAD."""
    if snapshot(model_id) is None:
        return False
    if engine(model_id) == "cohere":
        return cohere_vad_path() is not None
    return True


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

    Cohere's Silero VAD is left alone: it is under 1 MB and not a model the UI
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


def drop_source(model_id: str) -> int:
    """Delete everything in a converted model's repo folder except the converted output (the fp32 source, its
    cache blobs and the staging copy), once the output is verified (#68, owner: delete the original). Returns
    the bytes freed. Only direct children of this model's own folder are touched."""
    dest = repo_dir(model_id)
    root = os.path.realpath(MODELS_ROOT)
    real = os.path.realpath(dest)
    if source(model_id) is None or os.path.dirname(real) != root or not os.path.basename(real).startswith("models--"):
        raise NotRemovable(f"refusing to prune {dest}")
    freed = 0
    for child in os.listdir(real):
        if child == CONVERTED_DIR:
            continue
        path = os.path.join(real, child)
        freed += bytes_on_disk(path)
        if os.path.islink(path) or os.path.isfile(path):
            os.unlink(path)
        else:
            shutil.rmtree(path)
    return freed


def download_repos(model_id: str) -> tuple[str, ...]:
    """Every repo one `POST /download` of this model fetches: Cohere brings its Silero VAD along."""
    main = repo(model_id) or model_id
    if engine(model_id) == "cohere":
        return (main, COHERE_VAD_REPO)
    return (main,)


def download_specs(model_id: str) -> list[dict]:
    """What `downloader.Downloader` hands its child: one `snapshot_download` per repo.

    A per-model allow pattern list and pinned revision keep a download to the files this worker loads.
    """
    specs = []
    for index, repo_id in enumerate(download_repos(model_id)):
        spec = {"repo_id": repo_id}
        if engine(model_id) == "cohere":      # one file each, at the pinned revision
            spec["allow_patterns"] = [COHERE_FILE if index == 0 else COHERE_VAD_FILE]
            spec["revision"] = COHERE_REVISION if index == 0 else COHERE_VAD_REVISION
        elif index == 0 and source(model_id) is not None:
            spec["allow_patterns"] = list(source(model_id).allow_patterns)
            spec["revision"] = source(model_id).revision
        specs.append(spec)
    return specs


def download_allowlist() -> tuple[str, ...]:
    """Repos `POST /download` may fetch (`WHISPER_DOWNLOAD_ALLOWLIST`, comma separated).

    The default covers every known model **and** the Silero VAD, because a Cohere download needs both
    (`download_repos`): a list that names only the ASR repo answers 403, which is the honest answer for a
    hand-edited allowlist.
    """
    raw = os.environ.get("WHISPER_DOWNLOAD_ALLOWLIST")
    if raw is None:
        return tuple(dict.fromkeys([*(v[0] for v in KNOWN.values()), COHERE_VAD_REPO]))
    return tuple(x.strip() for x in raw.split(",") if x.strip())


def downloadable(model_id: str) -> bool:
    """True if the allowlist covers **every** repo this model's download needs (repos, ids or aliases).

    A Cohere download also fetches the Silero VAD, so an allowlist that names only the ASR repo refuses
    it (403) instead of silently skipping the VAD and leaving the engine unable to run.
    """
    allowed: set[str] = set()
    for entry in download_allowlist():
        allowed.add(entry)
        known = resolve(entry)
        if known:
            allowed.update((known, repo(known) or known))
    return all(r in allowed for r in download_repos(model_id))
