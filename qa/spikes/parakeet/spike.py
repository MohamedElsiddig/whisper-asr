#!/usr/bin/env python3
"""P11 S0-L Parakeet spike: measure Parakeet v2 (onnx-asr) on this image's execution providers.

Stage: `docs/plans/LAPTOP-GUIDE.md` §L1, plan `docs/plans/PARAKEET-PLAN.md` §2.3-2.5, §3.3, §8 (S0-L).

Contract:

* **stdout is exactly one JSON object** of numbers, booleans, ids and nulls. No transcript text
  and no file name ever leaves this process: recognition is reported as a character count, clips
  by the generic ids `clip-01..clip-04`, models by `int8` / `fp32`.
* progress goes to **stderr**.
* exit status: **0** measured, **2** a required clip is missing, **3** the CUDA execution provider
  is not usable (the JSON is still printed, with `env.cuda_ep_available = false`).
  **3** is the answer to an *explicit* CUDA request (`--phase fp32-cuda` / `int8-cuda` / `long-vad`).
  `--phase all` is the umbrella phase and must stay usable on the CPU-only image: with no usable
  CUDA EP it lists the CUDA phases under `skipped` (`reason: cuda_ep_unavailable`) and still
  measures and prints the CPU numbers with exit **0** (QA finding F3, check 1). A later CUDA phase
  dropped because an earlier one already failed is listed as `prior_phase_failed`, never omitted.

Phases (QA finding F3): `all` (the default) runs `env`, `download`, the short-clip runs and the
int8-CUDA probe, and runs `long-vad` **only** when `clip-04` exists and `--skip-long` was not
passed. A missing long clip in an `all` run is not an error — the JSON carries
`"long": {"skipped": "no_clip"}` and the exit status stays 0. Asking for `--phase long-vad`
explicitly is a precondition: exit 2 without `clip-04`.

CPU-only measurement (the `cpu` image, no GPU — this is the documented command):

    python3 /spike/spike.py --clips /clips --models /models \
        --phase env --phase download --phase int8-cpu

RELIABILITY — read this before trusting a number (QA finding F2): onnx-asr's Parakeet transducer
decoding returns an **empty transcript** (0 characters, no exception, no warning) on most non-VAD
inputs of ~4 s and longer. Measured 2026-10-29: 3 s → 28 chars, 4 s → 0, 5 s → 35, 6/7/8/9/10 s → 0,
on int8-CPU **and** fp32-CUDA; the same 10 s clip through Silero VAD yields 47 chars. So a
zero-token result is a known ORT/onnx-asr decoding failure, **not silence**, and L1 / S1a must
always run with VAD. Every measurement run reports `vad_enabled`, and any run on audio of 5 s or
more without VAD carries `"reliability": "no_vad_unreliable"`. Decoding itself is unchanged.

What it measures, per provider:

* `int8` on `CPUExecutionProvider` (the expected decision-4 winner: no VRAM, no swap),
* `fp32` on `CUDAExecutionProvider`,
* a short **probe** of `int8` on `CUDAExecutionProvider` with an ORT profile session, which answers
  whether int8 falls back to the CPU (`nodes_by_provider`, `cpu_fallback_ratio`),
* `long-vad`: a 900 s clip through `with_vad(load_vad("silero"))` for both engines, as an
  x-realtime number.

Nothing is installed on the host and nothing is measured on it: everything runs in this
container. Weights and the VAD ONNX file are downloaded into `HF_HOME` (`/models`, a scratch
volume) at run time and are never baked into an image.

Usage:
    python3 /spike/spike.py --clips /clips --models /models \
        [--phase env|download|int8-cpu|fp32-cuda|int8-cuda|long-vad|all] \
        [--skip-long] [--repeats 10] [--cold 1] [--sample-rate 16000]

`--phase` may be repeated; the default is `all`. The VAD always runs on the CPU EP so the two
`long-vad` runs differ only in the ASR engine. Adapters are cached per (quantization, providers)
for the life of the process, so `load_seconds` is the cost of the first load.

`download` fetches only what the other requested phases will actually load — the int8 files for
`int8-cpu` / `int8-cuda` / `long-vad`, the 2.5 GB fp32 files for `fp32-cuda` / `long-vad` — plus
the Silero VAD, and reports all of them there (`models{*}.bytes`, `vad{repo_id, files, bytes,
load_seconds}`). A CPU-only run therefore never touches the fp32 weights (QA finding F5), and the
first `long-vad` no longer downloads the VAD inside the measured phase (QA finding F4).
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import time
import wave
from contextlib import contextmanager
from importlib import metadata
from pathlib import Path

MODEL_NAME = "nemo-parakeet-tdt-0.6b-v2"
MODEL_REPO_FALLBACK = "istupakov/parakeet-tdt-0.6b-v2-onnx"
VAD_NAME = "silero"
VAD_REPO_FALLBACK = "istupakov/silero-vad-onnx"

CLIP_SECONDS = {"clip-01": 3.0, "clip-02": 5.0, "clip-03": 10.0, "clip-04": 900.0}
SHORT_CLIPS = ("clip-01", "clip-02", "clip-03")
LONG_CLIP = "clip-04"

PHASE_ORDER = ("env", "download", "int8-cpu", "fp32-cuda", "int8-cuda", "long-vad")
CUDA_PHASES = ("fp32-cuda", "int8-cuda", "long-vad")
SHORT_CLIP_PHASES = ("int8-cpu", "fp32-cuda", "int8-cuda")

# A later CUDA phase dropped because an earlier one already failed: a skip, not silence
# (QA suggestion 8). The exit status is already non-zero from the failing phase.
PRIOR_PHASE_FAILED = "prior_phase_failed"

# QA F2: without VAD the onnx-asr Parakeet transducer silently returns 0 characters from ~4 s up.
# Any no-VAD run at or above this length is marked unreliable instead of being read as "silence".
NO_VAD_UNRELIABLE_SECONDS = 5.0
NO_VAD_UNRELIABLE = "no_vad_unreliable"

# Which quantizations a phase set will actually load (QA F5: `download` must not fetch fp32 for a
# CPU-only run). `long-vad` runs both engines, so it needs both file sets.
QUANTIZATION_PHASES = {
    "int8": ("int8-cpu", "int8-cuda", "long-vad"),
    "fp32": ("fp32-cuda", "long-vad"),
}

CPU_PROVIDER = "CPUExecutionProvider"
CUDA_PROVIDER = "CUDAExecutionProvider"

# onnx-asr selects a file set by `quantization` only: `"int8"`, or None for the fp32 files
# (there is no "fp32" quantization name — `encoder-model.onnx`, not `encoder-model.fp32.onnx`).
ORT_QUANTIZATION = {"int8": "int8", "fp32": None}

_SONAME = re.compile(r"([A-Za-z0-9_.+-]+\.so(?:\.[0-9]+)*)")

# The CUDA provider library is dlopen'ed in a *child* process. On an image whose CUDA stack does
# not match the host driver the load dies inside C (SIGSEGV, exit 139) before Python can raise, and
# no `except OSError` in this process can catch that — the run printed no JSON at all. The child
# prints one marked JSON object; a dead, silent or timed-out child maps to `load_failed`, so
# `--phase env` always prints its object (QA warning 3).
_PROBE_MARKER = "cuda-probe:"
_PROBE_TIMEOUT_SECONDS = 20.0
_PROBE_CODE = r"""
import ctypes, json, os, re, sys

import onnxruntime  # noqa: F401 - loads libonnxruntime_providers_shared.so RTLD_GLOBAL first,
# exactly the order a real session uses; without it the CUDA provider lib fails to resolve
# Provider_GetHost even on a working box. This import + dlopen is the pair that segfaults.

pattern = re.compile(r"([A-Za-z0-9_.+-]+\.so(?:\.[0-9]+)*)")
library = sys.argv[1]
own_name = os.path.basename(library)
try:
    ctypes.CDLL(library, mode=os.RTLD_NOW | os.RTLD_GLOBAL)
except OSError as exc:
    # The message names the unresolved dependency; never report the library we asked for.
    names = [name for name in pattern.findall(str(exc)) if name != own_name]
    result = {"ok": False, "missing": names[0] if names else None}
else:
    result = {"ok": True, "missing": None}
sys.stdout.write(sys.argv[2] + json.dumps(result))
sys.stdout.flush()
"""


def log(message: str) -> None:
    """Progress line, stderr only."""
    print(f"[parakeet-spike] {message}", file=sys.stderr, flush=True)


def _round(value: float, digits: int = 3) -> float:
    return round(float(value), digits)


def _percentile(values: list[float], quantile: float) -> float | None:
    """Linear-interpolated percentile of a non-empty list."""
    ordered = sorted(values)
    if not ordered:
        return None
    if len(ordered) == 1:
        return _round(ordered[0])
    position = (len(ordered) - 1) * quantile
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    value = ordered[low] + (ordered[high] - ordered[low]) * (position - low)
    return _round(value)


def _resolved_bytes(files: dict[str, Path]) -> int:
    """Bytes of the files the resolver picked, including an `.onnx.data` external-weights sibling.

    Sizes of the resolved files are used instead of an `HF_HOME` growth measurement so a second
    run against a warm cache still reports the real footprint.
    """
    total = 0
    for path in files.values():
        total += path.stat().st_size
        external = path.with_name(path.name + ".data")
        if external.is_file():
            total += external.stat().st_size
    return total


def _dist_version(name: str) -> str | None:
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None


def _wav_seconds(path: Path) -> float:
    with wave.open(str(path), "rb") as handle:
        return _round(handle.getnframes() / float(handle.getframerate()))


def _repo_id(name: str, fallback: str) -> str:
    """The repo the library actually resolves for this model name."""
    try:
        from onnx_asr.resolver import model_repos  # noqa: PLC0415
    except Exception:  # noqa: BLE001 - older/lighter layout: keep the documented fallback
        return fallback
    return model_repos.get(name, fallback)


def _soname_from_exception(exc: BaseException) -> str | None:
    match = _SONAME.search(str(exc))
    return match.group(1) if match else None


def _probe_library_in_child(library: Path) -> tuple[bool, str | None]:
    """`(loadable, missing_soname)` for one library, measured in a throwaway interpreter."""
    try:
        completed = subprocess.run(
            [sys.executable, "-c", _PROBE_CODE, str(library), _PROBE_MARKER],
            capture_output=True,
            text=True,
            timeout=_PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except subprocess.TimeoutExpired:
        log(f"cuda library probe timed out after {_PROBE_TIMEOUT_SECONDS} s")
        return False, "load_failed"
    except OSError as exc:  # noqa: BLE001 - a probe that cannot run is simply not loadable
        log(f"cuda library probe could not start: {type(exc).__name__}")
        return False, "load_failed"
    if completed.returncode != 0:
        # Negative means killed by a signal (SIGSEGV = -11): the load died in C, not in Python.
        log(f"cuda library probe exited {completed.returncode} without a result")
        return False, "load_failed"
    position = completed.stdout.find(_PROBE_MARKER)
    if position < 0:
        log("cuda library probe printed no result")
        return False, "load_failed"
    try:
        result = json.loads(completed.stdout[position + len(_PROBE_MARKER) :].strip())
    except ValueError:
        log("cuda library probe printed an unreadable result")
        return False, "load_failed"
    if result.get("ok"):
        return True, None
    missing = result.get("missing")
    if not missing:
        log("cuda library probe failed without naming a missing library")
    return False, f"missing_{missing}" if missing else "load_failed"


def probe_cuda_libraries() -> tuple[bool, str | None]:
    """Can the CUDA EP provider library be loaded at all?

    This is the cheap check that runs before any model is downloaded: it reports the *missing
    soname* (an id, never a path) instead of the OS error text. The `dlopen` itself runs in a
    child process, because a broken CUDA stack kills this one in C (see `_PROBE_CODE`).
    """
    import onnxruntime as rt  # noqa: PLC0415

    if CUDA_PROVIDER not in rt.get_available_providers():
        return False, "ep_not_built"
    library = Path(rt.__file__).parent / "capi" / "libonnxruntime_providers_cuda.so"
    if not library.is_file():
        return False, "provider_lib_missing"
    return _probe_library_in_child(library)


def environment(cuda_requested: bool) -> dict:
    """`env` block: ORT build and CUDA stack as installed in this image."""
    import onnxruntime as rt  # noqa: PLC0415

    provider_library = Path(rt.__file__).parent / "capi" / "libonnxruntime_providers_cuda.so"
    available = list(rt.get_available_providers())
    cuda_available, cuda_error = probe_cuda_libraries()
    return {
        "ort_version": rt.__version__,
        "ort_build": "gpu" if provider_library.is_file() else "cpu",
        "available_providers": available,
        "cuda_ep_requested": bool(cuda_requested),
        "cuda_ep_available": cuda_available,
        "cuda_ep_error_code": cuda_error,
        "cudnn_version": _dist_version("nvidia-cudnn-cu12"),
        "cublas_version": _dist_version("nvidia-cublas-cu12"),
        "python": platform.python_version(),
        "host_cpus": os.cpu_count(),
    }


class Spike:
    """Holds the scratch state of one spike run (models, adapters, results)."""

    def __init__(self, clips_dir: Path, repeats: int, cold: int, sample_rate: int):
        self.clips_dir = clips_dir
        self.repeats = repeats
        self.cold = cold
        self.sample_rate = sample_rate
        self.models: dict[str, dict] = {}
        self.vad_info: dict | None = None
        self.runs: list[dict] = []
        self.long: list[dict] = []
        self.long_skip: str | None = None
        self.skipped: list[dict] = []
        self.phases: list[dict] = []
        self.errors: list[dict] = []
        self.env: dict | None = None
        self._model_dirs: dict[str, Path] = {}
        self._adapters: dict[tuple, tuple] = {}
        self._vad = None

    # -- phase bookkeeping ---------------------------------------------------------------------

    @contextmanager
    def phase(self, name: str):
        """Context manager recording one phase's epoch window (even when it raises)."""
        started = time.time()
        log(f"phase {name} start")
        try:
            yield
        finally:
            ended = time.time()
            self.phases.append(
                {"name": name, "epoch_start": _round(started), "epoch_end": _round(ended)}
            )
            log(f"phase {name} done in {_round(ended - started)} s")

    def error(self, code: str, phase: str) -> None:
        self.errors.append({"code": code, "phase": phase})
        log(f"error {code} in phase {phase}")

    def skip(self, phase: str, reason: str) -> None:
        """Requested work that will not run: reported as an id, not an error (exit code unchanged)."""
        self.skipped.append({"phase": phase, "reason": reason})
        log(f"skip {phase}: {reason}")

    def skip_long(self, reason: str) -> None:
        """`long-vad` will not run; the payload's `long` member becomes `{"skipped": reason}`."""
        self.long_skip = reason
        self.skip("long-vad", reason)

    # -- models --------------------------------------------------------------------------------

    def download_model(self, quantization: str) -> Path:
        """Resolve (and cache) the model files for one quantization; records `models[...]`."""
        if quantization in self._model_dirs:
            return self._model_dirs[quantization]
        from onnx_asr.loader import create_asr_resolver  # noqa: PLC0415

        started = time.perf_counter()
        files = create_asr_resolver(MODEL_NAME).resolve_model(
            quantization=ORT_QUANTIZATION[quantization]
        )
        elapsed = time.perf_counter() - started
        model_dir = Path(next(iter(files.values()))).parent
        self._model_dirs[quantization] = model_dir
        self.models[quantization] = {
            "repo_id": _repo_id(MODEL_NAME, MODEL_REPO_FALLBACK),
            "bytes": _resolved_bytes(files),
            "download_seconds": _round(elapsed),
        }
        log(f"model {quantization} ready ({self.models[quantization]['bytes']} B)")
        return model_dir

    def vad(self):
        """Fetch + load the Silero VAD (CPU EP, cached); records the `vad` block.

        Also called by the `download` phase (QA finding F4): without that, the first `long-vad`
        run downloaded the ~2.3 MB VAD inside its own measured window.
        """
        import onnx_asr  # noqa: PLC0415
        from onnx_asr.loader import create_vad_resolver  # noqa: PLC0415

        if self._vad is not None:
            return self._vad
        files = create_vad_resolver(VAD_NAME).resolve_model()
        vad_dir = Path(next(iter(files.values()))).parent
        started = time.perf_counter()
        self._vad = onnx_asr.load_vad(VAD_NAME, path=str(vad_dir), providers=[CPU_PROVIDER])
        elapsed = time.perf_counter() - started
        self.vad_info = {
            "requested": VAD_NAME,
            "repo_id": _repo_id(VAD_NAME, VAD_REPO_FALLBACK),
            "files": sorted(path.name for path in files.values()),
            "bytes": sum(path.stat().st_size for path in files.values()),
            "load_seconds": _round(elapsed),
        }
        log(f"vad {VAD_NAME} ready")
        return self._vad

    # -- adapters ------------------------------------------------------------------------------

    def adapter(self, quantization: str, providers: list[str], profile: bool = False):
        """Load (and cache) one ASR adapter; returns `(adapter, load_seconds)`."""
        import onnxruntime as rt  # noqa: PLC0415
        import onnx_asr  # noqa: PLC0415

        key = (quantization, tuple(providers), profile)
        if key in self._adapters:
            return self._adapters[key]
        model_dir = self.download_model(quantization)
        options = rt.SessionOptions()
        if profile:
            options.enable_profiling = True
            options.profile_file_prefix = f"parakeet-{quantization}-{providers[0]}"
        started = time.perf_counter()
        adapter = onnx_asr.load_model(
            MODEL_NAME,
            path=str(model_dir),
            quantization=ORT_QUANTIZATION[quantization],
            providers=list(providers),
            sess_options=options,
        )
        load_seconds = time.perf_counter() - started
        self._adapters[key] = (adapter, load_seconds)
        log(f"loaded {quantization} on {providers[0]} in {_round(load_seconds)} s")
        return self._adapters[key]

    # -- measurement ---------------------------------------------------------------------------

    def recognize_once(self, adapter, clip_path: Path) -> tuple[float, int]:
        """One recognition: `(milliseconds, characters)` of the text (never the text itself)."""
        started = time.perf_counter()
        text = adapter.recognize(str(clip_path), sample_rate=self.sample_rate)
        elapsed = time.perf_counter() - started
        return elapsed * 1000.0, len(text or "")

    def measure(
        self,
        quantization: str,
        providers: list[str],
        clips: tuple[str, ...],
        *,
        tag: str | None = None,
        profile: bool = False,
        warm_runs: int | None = None,
        vad_enabled: bool = False,
    ) -> None:
        """Cold + warm runs for every clip; appends `runs[]` entries."""
        adapter, load_seconds = self.adapter(quantization, providers, profile=profile)
        sessions = asr_sessions(adapter)
        providers_session = sorted({name for session in sessions for name in session.get_providers()})
        provider_tag = "cuda" if providers[0] == CUDA_PROVIDER else "cpu"
        warm_count = self.repeats if warm_runs is None else warm_runs
        entries = []
        for clip in clips:
            clip_path = self.clips_dir / f"{clip}.wav"
            log(f"measure {quantization}/{provider_tag} {clip}: cold {self.cold} + warm {warm_count}")
            cold_ms = None
            chars = 0
            for _ in range(max(self.cold, 0)):
                cold_ms, chars = self.recognize_once(adapter, clip_path)
            warm_ms = []
            for _ in range(warm_count):
                elapsed_ms, chars = self.recognize_once(adapter, clip_path)
                warm_ms.append(_round(elapsed_ms))
            audio_seconds = _wav_seconds(clip_path)
            entry = {
                "id": tag or f"{quantization}-{provider_tag}-{clip}",
                "quantization": quantization,
                "providers_requested": list(providers),
                "providers_session": providers_session,
                "nodes_by_provider": None,
                "cpu_fallback_ratio": None,
                "audio_seconds": audio_seconds,
                "vad_enabled": bool(vad_enabled),
                # QA finding F2: a 0-char no-VAD run from 5 s up is a decoding failure, not silence.
                "reliability": (
                    None
                    if vad_enabled or audio_seconds < NO_VAD_UNRELIABLE_SECONDS
                    else NO_VAD_UNRELIABLE
                ),
                "load_seconds": _round(load_seconds),
                "cold_ms": None if cold_ms is None else _round(cold_ms),
                "warm_ms": warm_ms,
                "p50_ms": _percentile(warm_ms, 0.50),
                "p95_ms": _percentile(warm_ms, 0.95),
                "min_ms": _round(min(warm_ms)) if warm_ms else None,
                "max_ms": _round(max(warm_ms)) if warm_ms else None,
                "text_chars": chars,
            }
            self.runs.append(entry)
            entries.append(entry)
        if profile:
            counts, ratio = self.profile_counts(sessions)
            for entry in entries:
                entry["nodes_by_provider"] = counts
                entry["cpu_fallback_ratio"] = ratio

    def profile_counts(self, sessions) -> tuple[dict, float | None]:
        """Node executions per execution provider, from the sessions' ORT profile files."""
        files = []
        for session in sessions:
            try:
                path = session.end_profiling()
            except Exception:  # noqa: BLE001 - profiling off / already ended: nothing to read
                path = ""
            if path:
                files.append(Path(path))
        counts: dict[str, int] = {}
        for path in files:
            try:
                events = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            for event in events:
                if event.get("cat") != "Node":
                    continue
                provider = (event.get("args") or {}).get("provider") or "unknown"
                counts[provider] = counts.get(provider, 0) + 1
            path.unlink(missing_ok=True)
        total = sum(counts.values())
        ratio = _round(counts.get(CPU_PROVIDER, 0) / total, 4) if total else None
        return counts, ratio

    def measure_long(self, quantization: str, providers: list[str]) -> None:
        """900 s through Silero VAD: wall time and x-realtime (needs `clip-04`)."""
        clip_path = self.clips_dir / f"{LONG_CLIP}.wav"
        adapter, load_seconds = self.adapter(quantization, providers)
        vad = self.vad()
        provider_tag = "cuda" if providers[0] == CUDA_PROVIDER else "cpu"
        log(f"long-vad {quantization}/{provider_tag} {LONG_CLIP} start")
        started = time.perf_counter()
        segments = list(adapter.with_vad(vad).recognize(str(clip_path), sample_rate=self.sample_rate))
        wall_seconds = time.perf_counter() - started
        audio_seconds = _wav_seconds(clip_path)
        chars = sum(len(getattr(segment, "text", "") or "") for segment in segments)
        self.long.append(
            {
                "id": f"{quantization}-{provider_tag}-{LONG_CLIP}",
                "quantization": quantization,
                "providers_requested": list(providers),
                "audio_seconds": audio_seconds,
                "vad_enabled": True,
                "reliability": None,
                "wall_seconds": _round(wall_seconds),
                "x_realtime": _round(audio_seconds / wall_seconds, 2) if wall_seconds else None,
                "vad_segments": len(segments),
                "recognized_chars": chars,
                "cpu_fallback_ratio": None,
                "load_seconds": _round(load_seconds),
            }
        )
        log(f"long-vad {quantization}/{provider_tag} done: {_round(wall_seconds)} s wall")

    # -- output --------------------------------------------------------------------------------

    def payload(self) -> dict:
        # QA F3: a skipped `long-vad` is reported as `long: {"skipped": <reason>}`, not as an error.
        long_records: list[dict] | dict[str, str] = self.long
        if self.long_skip is not None:
            long_records = {"skipped": self.long_skip}
        return {
            "env": self.env,
            "vad": self.vad_info,
            "models": {
                "int8": self.models.get("int8"),
                "fp32": self.models.get("fp32"),
            },
            "runs": self.runs,
            "long": long_records,
            "skipped": self.skipped,
            "phases": self.phases,
            "errors": self.errors,
        }


def asr_sessions(adapter) -> list:
    """The adapter's own ASR sessions (preprocessor/resampler sessions are excluded on purpose)."""
    import onnxruntime as rt  # noqa: PLC0415

    model = getattr(adapter, "asr", adapter)
    return [value for value in vars(model).values() if isinstance(value, rt.InferenceSession)]


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="P11 S0-L Parakeet spike (JSON on stdout).")
    parser.add_argument("--clips", default="/clips", help="directory with clip-0N.wav")
    parser.add_argument("--models", default="/models", help="HF_HOME scratch directory")
    parser.add_argument(
        "--phase",
        action="append",
        choices=[*PHASE_ORDER, "all"],
        help="phase to run (repeatable; default all)",
    )
    parser.add_argument("--repeats", type=int, default=10, help="warm runs per clip")
    parser.add_argument("--cold", type=int, default=1, help="cold runs per clip")
    parser.add_argument("--sample-rate", type=int, default=16000, help="clip sample rate")
    parser.add_argument(
        "--skip-long",
        action="store_true",
        help="do not run long-vad even when clip-04 exists (QA finding F3)",
    )
    return parser.parse_args(argv)


def selected_phases(requested: list[str] | None) -> list[str]:
    if not requested or "all" in requested:
        return list(PHASE_ORDER)
    return [name for name in PHASE_ORDER if name in requested]


def requested_quantizations(phases: list[str]) -> tuple[str, ...]:
    """Quantizations the requested phases will load — `download` fetches only these (QA F5)."""
    return tuple(
        quantization
        for quantization, names in QUANTIZATION_PHASES.items()
        if any(name in phases for name in names)
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    # HF_HOME must be set before onnx-asr (and huggingface_hub) are imported.
    os.environ["HF_HOME"] = args.models
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")

    clips_dir = Path(args.clips)
    phases = selected_phases(args.phase)
    # CPU-only measurement (documented command, Dockerfile header):
    #   --phase env --phase download --phase int8-cpu
    # `all` is the umbrella phase (the default); naming a phase explicitly asks for exactly that.
    all_mode = not args.phase or "all" in args.phase
    spike = Spike(clips_dir, max(args.repeats, 0), max(args.cold, 0), args.sample_rate)

    # QA finding F3: `long-vad` needs the 900 s clip-04, which is optional in an `all` run — without
    # it the short clips still measure and the JSON says why (`"long": {"skipped": "no_clip"}`).
    # A skip is a report, not an error: the exit status stays 0. An explicit `--phase long-vad`
    # is still a precondition and exits 2 below.
    if "long-vad" in phases:
        reason = None
        if args.skip_long:
            reason = "skip_long"
        elif all_mode and not (clips_dir / f"{LONG_CLIP}.wav").is_file():
            reason = "no_clip"
        if reason is not None:
            phases.remove("long-vad")
            spike.skip_long(reason)

    needed: set[str] = set()
    if any(name in phases for name in SHORT_CLIP_PHASES):
        needed |= set(SHORT_CLIPS)
    if "long-vad" in phases:
        needed.add(LONG_CLIP)
    missing = sorted(clip for clip in needed if not (clips_dir / f"{clip}.wav").is_file())
    if missing:
        for clip in missing:
            spike.error("missing_clip", clip)
        print(json.dumps(spike.payload(), allow_nan=False))
        return 2

    cuda_requested = any(name in phases for name in CUDA_PHASES)
    with spike.phase("env"):
        spike.env = environment(cuda_requested)

    exit_code = 0
    cuda_usable = bool(spike.env and spike.env["cuda_ep_available"])
    if cuda_requested and not cuda_usable:
        if not all_mode:
            # An explicit CUDA phase that cannot run is the documented exit 3.
            spike.error("cuda_ep_unavailable", "env")
            print(json.dumps(spike.payload(), allow_nan=False))
            return 3
        # QA finding F3: `--phase all` must still measure on the CPU-only image. Record the CUDA
        # phases as skipped, drop them, and keep going — the CPU numbers are the decision-4
        # deliverable and must be produced without a GPU window.
        for name in ("fp32-cuda", "int8-cuda"):
            if name in phases:
                phases.remove(name)
                spike.skip(name, "cuda_ep_unavailable")
        log("cuda ep unavailable: `all` continues with the CPU phases only")

    if "download" in phases:
        with spike.phase("download"):
            # QA finding F5: fetch only the file sets the remaining phases will load, so a CPU-only
            # run never pulls the 2.5 GB fp32 weights.
            for quantization in requested_quantizations(phases):
                spike.download_model(quantization)
            # QA finding F4: fetch (and load) the VAD here, not inside the measured `long-vad`.
            spike.vad()

    if "int8-cpu" in phases:
        with spike.phase("int8-cpu"):
            spike.measure("int8", [CPU_PROVIDER], SHORT_CLIPS)

    if "fp32-cuda" in phases:
        with spike.phase("fp32-cuda"):
            try:
                spike.measure("fp32", [CUDA_PROVIDER], SHORT_CLIPS)
            except Exception as exc:  # noqa: BLE001 - reported as a code, no message on stdout
                exit_code = 3
                spike.env["cuda_ep_available"] = False
                missing_lib = _soname_from_exception(exc)
                spike.env["cuda_ep_error_code"] = f"missing_{missing_lib}" if missing_lib else "session_failed"
                spike.error("cuda_ep_unavailable", "fp32-cuda")

    # QA suggestion 8: a later CUDA phase that a prior failure makes unrunnable is listed under
    # `skipped` (reason `prior_phase_failed`) instead of vanishing from the payload.
    if "int8-cuda" in phases and exit_code != 0:
        spike.skip("int8-cuda", PRIOR_PHASE_FAILED)
    if "int8-cuda" in phases and exit_code == 0:
        with spike.phase("int8-cuda"):
            try:
                spike.measure(
                    "int8",
                    [CUDA_PROVIDER],
                    ("clip-01",),
                    tag="int8-cuda-probe-clip-01",
                    profile=True,
                    warm_runs=1,
                )
            except Exception as exc:  # noqa: BLE001 - same contract as the fp32 phase
                exit_code = 3
                spike.env["cuda_ep_available"] = False
                missing_lib = _soname_from_exception(exc)
                spike.env["cuda_ep_error_code"] = f"missing_{missing_lib}" if missing_lib else "session_failed"
                spike.error("cuda_ep_unavailable", "int8-cuda")

    if "long-vad" in phases:
        with spike.phase("long-vad"):
            spike.measure_long("int8", [CPU_PROVIDER])
            if exit_code == 0 and not cuda_usable:
                # Only reachable through `all` on a CPU-only image: the CPU half is still measured.
                spike.skip("long-vad-fp32", "cuda_ep_unavailable")
            elif exit_code != 0:
                # An earlier CUDA phase failed, so the fp32 half cannot run (QA suggestion 8).
                spike.skip("long-vad-fp32", PRIOR_PHASE_FAILED)
            else:
                try:
                    spike.measure_long("fp32", [CUDA_PROVIDER])
                except Exception as exc:  # noqa: BLE001 - the CPU number is still reported
                    exit_code = 3
                    spike.env["cuda_ep_available"] = False
                    missing_lib = _soname_from_exception(exc)
                    spike.env["cuda_ep_error_code"] = (
                        f"missing_{missing_lib}" if missing_lib else "session_failed"
                    )
                    spike.error("cuda_ep_unavailable", "long-vad")

    print(json.dumps(spike.payload(), allow_nan=False))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
