"""Checkpoint -> CTranslate2 float16 conversion for the CUDA worker (#68).

Run as a **child process** by `downloader.Downloader` (so `POST /download/cancel` can terminate it), on the CPU,
after the pinned download passed its sha256 check:

    python ct2convert.py <snapshot dir> <repo dir> <json: repo, revision, source_sha256, file, quantization>

The Arabic-dialect Turbo is a Hugging Face checkpoint saved by a newer transformers (5.x) than the one in the
image (4.52), so four things are done on the way, all proven in the S1 spike:

  1. `preprocessor_config.json` is written from `processor_config.json`'s `feature_extractor` block. Without it
     faster-whisper falls back to 80 mels, and this model has 128: the transcript would be garbage;
  2. `tokenizer_config.json` is patched in a **staging copy** (`extra_special_tokens` -> `additional_special_tokens`,
     `backend` dropped), never in the download;
  3. the converter's `dtype` keyword is renamed `torch_dtype` (transformers 4.52 does not know `dtype`);
  4. the result must load in faster-whisper with 128 mels before it is accepted.

The output goes to `ct2.tmp/`; `source.json` (revision, source sha256, converter versions, output sha256) is
written last and the folder is renamed to `ct2/` only then, so a killed conversion is never `present()`.
"""
import json
import os
import shutil
import sys
from importlib import metadata
from pathlib import Path

CONVERTED, CONVERTING, STAGE, SOURCE_JSON = "ct2", "ct2.tmp", "stage", "source.json"
COPY_FILES = ["tokenizer.json", "preprocessor_config.json"]
# The only files the converter may read from the download (safetensors only, never a pickle `.bin`/`.pt`): the
# checkpoint is third-party, so anything else in the snapshot is refused, not staged.
STAGE_ALLOWLIST = frozenset({"config.json", "generation_config.json", "model.safetensors",
                             "processor_config.json", "tokenizer.json", "tokenizer_config.json"})
EXPECTED_MELS = 128


class ConversionError(RuntimeError):
    """The checkpoint cannot be converted or the output does not load (reported in `/health.download.error`)."""


def write_preprocessor(folder: Path) -> int:
    """`preprocessor_config.json` from `processor_config.json`'s `feature_extractor`; returns its mel count."""
    try:
        block = json.loads((folder / "processor_config.json").read_text())["feature_extractor"]
    except (OSError, ValueError, KeyError) as exc:
        raise ConversionError(f"processor_config.json has no feature_extractor block: {exc}") from exc
    if not isinstance(block, dict) or not isinstance(block.get("feature_size"), int):
        raise ConversionError("processor_config.json feature_extractor has no feature_size")
    (folder / "preprocessor_config.json").write_text(json.dumps(block, indent=2))
    return block["feature_size"]


def patch_tokenizer_config(config: dict) -> dict:
    """A copy of `tokenizer_config.json` the older transformers can read."""
    out = dict(config)
    extra = out.pop("extra_special_tokens", None)
    current = out.get("additional_special_tokens")
    tokens = current if current is not None else extra if extra is not None else []    # an existing value wins
    if isinstance(tokens, dict):                                    # a 5.x mapping of name -> token: its tokens
        tokens = list(tokens.values())
    out["additional_special_tokens"] = list(tokens)
    out.pop("backend", None)
    return out


def stage_source(snapshot: Path, stage: Path) -> int:
    """A folder the converter can read: symlinks to the download, a copy of config.json (the converter must not
    follow it out of the cache), the patched tokenizer config and the new preprocessor config."""
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    unexpected = sorted(e.name for e in snapshot.iterdir() if e.name not in STAGE_ALLOWLIST)
    if unexpected:
        raise ConversionError(f"unexpected files in the download, refusing to convert: {', '.join(unexpected)[:200]}")
    for entry in snapshot.iterdir():
        if entry.name in ("config.json", "tokenizer_config.json") or not entry.is_file():
            continue
        os.symlink(entry.resolve(), stage / entry.name)
    shutil.copyfile(snapshot / "config.json", stage / "config.json")
    try:
        config = json.loads((snapshot / "tokenizer_config.json").read_text())
    except (OSError, ValueError) as exc:
        raise ConversionError(f"tokenizer_config.json unreadable: {exc}") from exc
    (stage / "tokenizer_config.json").write_text(json.dumps(patch_tokenizer_config(config), indent=2))
    return write_preprocessor(stage)


def versions() -> dict:
    out = {}
    for name in ("ctranslate2", "transformers", "torch", "faster-whisper"):
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = None
    return out


def convert(stage: Path, output: Path, quantization: str) -> None:
    """ct2 `TransformersConverter` with the `dtype` -> `torch_dtype` shim, low memory, tokenizer files copied."""
    from ctranslate2.converters import transformers as T

    original = T.TransformersConverter.load_model

    def load_model(self, model_class, model_name_or_path, **kwargs):
        if "dtype" in kwargs:
            kwargs["torch_dtype"] = kwargs.pop("dtype")
        kwargs["use_safetensors"] = True          # never fall back to a pickled checkpoint
        return original(self, model_class, model_name_or_path, **kwargs)

    T.TransformersConverter.load_model = load_model
    try:
        T.TransformersConverter(str(stage), copy_files=list(COPY_FILES), low_cpu_mem_usage=True) \
            .convert(str(output), quantization=quantization, force=True)
    finally:
        T.TransformersConverter.load_model = original


def verify_loads(output: Path) -> None:
    """The converted folder loads in faster-whisper (CPU, int8: little RAM) with the expected 128 mels."""
    from faster_whisper import WhisperModel

    model = WhisperModel(str(output), device="cpu", compute_type="int8")
    filters = getattr(getattr(model, "feature_extractor", None), "mel_filters", None)
    mels = filters.shape[0] if filters is not None else None
    if mels != EXPECTED_MELS:
        raise ConversionError(f"the converted model uses {mels} mels, expected {EXPECTED_MELS}")


def sha256_file(path: Path) -> str:
    import hashlib
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for block in iter(lambda: fh.read(1 << 22), b""):
            digest.update(block)
    return digest.hexdigest()


def run(snapshot: Path, repo_dir: Path, meta: dict) -> Path:
    """The whole conversion; returns the finished `ct2/` folder."""
    stage, tmp, final = repo_dir / STAGE, repo_dir / CONVERTING, repo_dir / CONVERTED
    for folder in (tmp, final):
        if folder.exists():
            shutil.rmtree(folder)
    mels = stage_source(snapshot, stage)
    if mels != EXPECTED_MELS:
        raise ConversionError(f"feature_size is {mels}, expected {EXPECTED_MELS}")
    convert(stage, tmp, meta.get("quantization", "float16"))
    verify_loads(tmp)
    (tmp / SOURCE_JSON).write_text(json.dumps({
        "repo": meta["repo"], "revision": meta["revision"], "source_sha256": meta["source_sha256"],
        "quantization": meta.get("quantization", "float16"), "converter": versions(),
        "output_sha256": sha256_file(tmp / "model.bin"),
    }, indent=2))
    os.replace(tmp, final)
    return final


def main(argv: list[str]) -> int:
    if len(argv) != 4:
        print("usage: ct2convert.py <snapshot> <repo dir> <meta json>", file=sys.stderr)
        return 2
    try:
        run(Path(argv[1]), Path(argv[2]), json.loads(argv[3]))
    except Exception as exc:  # noqa: BLE001 - one clear line for /health, never a traceback as the error
        print(f"conversion failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
